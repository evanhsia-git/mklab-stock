#!/usr/bin/env python3
"""總經與情緒資料：美國總經（FOMC、CPI）、美股恐懼與貪婪、國發會景氣對策信號（不連網、不寫正式 data/）。"""
import datetime as dt
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "skills", "data"))
import fetch_us_macro as fum  # noqa: E402
import rolling_month  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

_spec = importlib.util.spec_from_file_location("qa_gate_macro", os.path.join(REPO, "skills", "qa-gate", "qa_gate.py"))
qa = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qa
_spec.loader.exec_module(qa)

TAIPEI = fum.market_months.TAIPEI
NOW = dt.datetime(2026, 12, 24, 18, tzinfo=TAIPEI)
DAY = dt.date(2026, 10, 28)
END = " For media inquiries, please email us. Implementation Note issued"
NEW = ("<p>The Federal Open Market Committee approved the following statement for release by a {vote} vote:</p>"
       "<p>The Committee decided to {move} percent, in support of the mandate.</p>{against}" + END)
HOLD = "maintain the target range for the federal funds rate at 3-3/4 to 4"


def statement(vote="12 \u2013 0", move=HOLD, against=""):
    return NEW.format(vote=vote, move=move, against=against)


def meeting(month, days, link="", note=""):
    return (f'<div class="fomc-meeting__month col"><strong>{month}</strong></div>'
            f'<div class="fomc-meeting__date col">{days}{note}</div>'
            + (f'<strong>Statement:</strong><br><a href="/newsevents/pressreleases/monetary{link}a.htm">HTML</a>' if link else ""))


CALENDAR = ("<h4>2027 FOMC Meetings</h4>" + meeting("January", "26-27") + meeting("March", "16-17*")
            + "<h4>2026 FOMC Meetings</h4>" + meeting("Apr/May", "30-1", "20260501") + meeting("August", "22", note=" (notation vote)")
            + meeting("October", "27-28", "20261028") + meeting("December", "8-9*", "20261209"))


def bls(latest="2026-11", missing=("2025-10",), edit=None):
    """每個月指數上升 0.2 的假資料。"""
    series = []
    for sid in [s for pair in fum.CPI_SERIES.values() for s in pair if s]:
        data = []
        for back in range(30):
            month = fum.shift(latest, back)
            value = "-" if month in missing else f"{300 - back * 0.2:.3f}"
            data.append({"year": month[:4], "period": f"M{month[5:]}", "value": value})
        series.append({"seriesID": sid, "data": data})
    doc = {"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": series}}
    if edit:
        edit(doc)
    return doc


def cpi_rows(**kwargs):
    return fum.build_cpi(fum.parse_bls(bls(**kwargs)))


class Fomc(unittest.TestCase):
    def test_calendar(self):
        statements, meetings = fum.parse_calendar(CALENDAR)
        self.assertEqual([str(d) for d in statements], ["2026-05-01", "2026-10-28", "2026-12-09"])
        self.assertEqual([m["end"] for m in meetings], ["2026-05-01", "2026-10-28", "2026-12-09", "2027-01-27", "2027-03-17"])
        self.assertEqual(meetings[0]["start"], "2026-04-30")
        self.assertEqual([m["projections"] for m in meetings], [False, False, True, False, True])
        for page in ("<html></html>", CALENDAR.replace("26-27", "26-29"), CALENDAR.replace("__date", "__day")):
            with self.subTest(page[:40]), self.assertRaises(ValueError):
                fum.parse_calendar(page)

    def test_taipei_time_follows_daylight_saving(self):
        self.assertEqual(fum.taipei_time(dt.date(2027, 1, 27), 14), "2027-01-28T03:00+08:00")
        self.assertEqual(fum.taipei_time(dt.date(2027, 3, 17), 14), "2027-03-18T02:00+08:00")
        self.assertEqual(fum.taipei_time(dt.date(2027, 1, 13), 8, 30), "2027-01-13T21:30+08:00")

    def test_new_statement(self):
        row = fum.parse_statement(statement("10 \u2013 2", against=(
            "<p>Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the "
            "target range for the federal funds rate by 1/4 percentage point at this meeting.</p>")), DAY)
        self.assertEqual(row, {"symbol": "us_fomc", "date": "2026-10-28", "lower": 3.75, "upper": 4.0, "change": 0.0,
                               "votes_for": 10, "votes_against": 2, "dissent": "Cook、Hammack 主張升息 1 碼"})
        row = fum.parse_statement(statement("12-0", "raise the target range for the federal funds rate by 1/4 percentage point "
                                                    "to 4 to 4\u20111/4"), DAY)
        self.assertEqual((row["lower"], row["upper"], row["change"], row["votes_against"], row["dissent"]), (4.0, 4.25, 0.25, 0, None))

    def test_old_statement_counts_names(self):
        page = ("<p>the Committee decided to lower the target range for the federal funds rate by 1/4 percentage point to 3-1/2 to "
                "3\u20113/4 percent.</p><p>Voting for the monetary policy action were Jerome H. Powell, Chair; John C. Williams, Vice "
                "Chair; A. One; B. Two; C. Three; D. Four; E. Five; and F. Six. Voting against this action were Stephen I. "
                "Miran, who preferred to lower the target range for the federal funds rate by 1/2 percentage point at this meeting; and "
                "Austan D. Goolsbee, Neel Kashkari, and Jeffrey R. Schmid, who preferred no change to the target range for the federal "
                "funds rate at this meeting.</p>" + END)
        row = fum.parse_statement(page, DAY)
        self.assertEqual((row["change"], row["votes_for"], row["votes_against"]), (-0.25, 8, 4))
        self.assertEqual(row["dissent"], "Miran 主張降息 2 碼；Goolsbee、Kashkari、Schmid 主張維持利率")

    def test_doubtful_dissent_is_not_shown(self):
        against = "<p>Voting against the monetary policy action was Lisa D. Cook, who {}.</p>"
        self.assertEqual(fum.parse_statement(statement("11-1", against=against.format("did not support the wording")), DAY)["dissent"], "Cook 反對")
        self.assertIsNone(fum.parse_statement(statement("10-2", against=against.format("objected")), DAY)["dissent"])
        self.assertIsNone(fum.parse_statement(statement("10-2"), DAY)["dissent"])

    def test_rejects_doubtful_statement(self):
        for name, page in {
            "沒有利率決定": "<p>Statement on Longer-Run Goals</p>",
            "區間寬度不對": statement(move=HOLD.replace("to 4", "to 4-1/2")),
            "沒有票數": statement().replace("12 \u2013 0 vote", "vote"),
            "票數不合理": statement("3-9"),
        }.items():
            with self.subTest(name), self.assertRaises(ValueError):
                fum.parse_statement(page, DAY)

    def test_rates_must_connect(self):
        row = fum.parse_statement(statement(), DAY)
        with self.assertRaises(ValueError):
            fum.check_meetings([{**row, "date": "2026-09-16", "lower": 3.5, "upper": 3.75}, row])


class Cpi(unittest.TestCase):
    def test_rates_and_missing_month(self):
        self.assertEqual(fum.rate("336.040", "324.122"), 3.7)
        self.assertEqual(fum.rate("339.968", "330.425"), 2.9)
        self.assertEqual(str(fum.rate("99.999", "100")), "0.0", "不可顯示 -0.0")
        self.assertIsNone(fum.rate(None, "1"))
        rows = {(r["symbol"], r["date"][:7]): r for r in cpi_rows()}
        self.assertEqual(len(rows), 13 * len(fum.CPI_SERIES))
        self.assertIsNone(rows["us_cpi", "2026-10"]["yoy"], "前一年同月沒有數據")
        self.assertIsNotNone(rows["us_cpi", "2026-10"]["mom"])
        self.assertIsNone(rows["us_cpi", "2025-11"]["mom"], "前一個月沒有數據")
        self.assertIsNone(rows["us_cpi_energy", "2026-11"]["mom"])

    def test_rejects_doubtful_content(self):
        def drop(doc):
            doc["Results"]["series"].pop()

        def late(doc):
            doc["Results"]["series"][-1]["data"].pop(0)

        def gap(doc):
            doc["Results"]["series"][0]["data"].pop(5)

        def quota(doc):
            doc.update(status="REQUEST_NOT_PROCESSED", Results={})

        for edit in (drop, late, gap, quota):
            with self.subTest(edit.__name__), self.assertRaises(ValueError):
                cpi_rows(edit=edit)
        with self.assertRaises(ValueError):
            cpi_rows(missing=("2026-11",))

    def test_query_only_after_release(self):
        calendar = [{"month": "2026-11", "at": "2026-12-10T21:30+08:00"}, {"month": "2026-12", "at": "2027-01-13T21:30+08:00"},
                    {"month": "2027-01", "at": "2027-02-11T21:30+08:00"}]
        release = dt.datetime(2027, 1, 13, 21, 30, tzinfo=TAIPEI)
        self.assertTrue(fum.cpi_due(None, calendar, NOW))
        self.assertFalse(fum.cpi_due("2026-11", calendar, release - dt.timedelta(minutes=1)))
        self.assertTrue(fum.cpi_due("2026-11", calendar, release))
        self.assertFalse(fum.cpi_due("2026-12", calendar, release))
        self.assertTrue(fum.cpi_due("2027-01", calendar, release + dt.timedelta(days=90)), "時程用完時要繼續查詢")


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="macro_")
        self.addCleanup(shutil.rmtree, self.root)
        self.out = os.path.join(self.root, "data")
        os.makedirs(os.path.join(self.out, "reference"))
        for target, name, value in ((writer, "OUT", self.out), (qa, "ROOT", self.root)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.calendar = {"fomc": [], "cpi": [{"month": "2026-11", "at": "2026-12-10T21:30+08:00"},
                                             {"month": "2026-12", "at": "2027-01-13T21:30+08:00"},
                                             {"month": "2027-01", "at": "2027-02-11T21:30+08:00"}]}
        writer.atomic_write_json(fum.calendar_path(), self.calendar)
        self.pages = {"fomccalendars": CALENDAR, "20260501": statement(move=HOLD.replace("3-3/4 to 4", "3-1/2 to 3-3/4")),
                      "20261028": statement(move="raise the target range for the federal funds rate by 1/4 percentage point to 3-3/4 to 4"),
                      "20261209": statement()}

    def run_main(self, now=NOW, doc=None):
        def get(url, **_):
            page = next(v for k, v in self.pages.items() if k in url)
            return mock.Mock(content=page.encode("utf-8"))
        with mock.patch.object(fum.requests, "get", side_effect=get) as got, \
                mock.patch.object(fum.requests, "post", return_value=mock.Mock(json=lambda: doc or bls())) as posted:
            return fum.main(now), got.call_count, posted.call_count

    def test_update_then_nothing_to_do(self):
        self.assertEqual(self.run_main(), (0, 4, 1))
        self.assertEqual([r["upper"] for r in rolling_month.load_rows("fomc", "2026-12")], [3.75, 4.0, 4.0])
        self.assertEqual(fum.load_calendar()["fomc"][-1]["at"], "2027-03-18T02:00+08:00")
        self.assertEqual(self.run_main(), (0, 1, 0), "已存的聲明與 CPI 不重抓")
        self.assertEqual(qa._us_macro_findings(NOW), ([], []))

    def test_failure_keeps_data(self):
        self.run_main()
        self.pages["fomccalendars"] = "<html>改版</html>"
        later = dt.datetime(2027, 1, 15, 18, tzinfo=TAIPEI)
        self.assertEqual(self.run_main(later, {"status": "REQUEST_NOT_PROCESSED"})[0], 1)
        self.assertEqual(len(rolling_month.load_rows("cpi", "2026-12")), 13 * len(fum.CPI_SERIES))
        self.assertEqual(rolling_month.load_rows("cpi", "2027-01"), [])

    def test_gate(self):
        self.run_main()
        warns = qa._us_macro_findings(dt.datetime(2027, 1, 29, 18, tzinfo=TAIPEI))[1]
        self.assertEqual(warns, ["FOMC 決議停在 2026-12-09", "美國 CPI 停在 2026-11",
                                 "CPI 公布時程快用完，請依勞工統計局時程補登 data/reference/us-macro-calendar.json"])
        for category, column, value in (("fomc", "upper", 5.0), ("cpi", "yoy", 9.9)):
            path = os.path.join(self.out, fum.market_months.month_path("global-market", category, "2026-12"))
            with open(path, encoding="utf-8") as f:
                original = f.read()
            doc = json.loads(original)
            doc[category][-1][doc["columns"].index(column)] = value
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            self.assertTrue(qa._us_macro_findings(NOW)[0], category)
            with open(path, "w", encoding="utf-8") as f:
                f.write(original)
        self.assertEqual(qa._us_macro_findings(NOW)[0], [])


# ═══ 美股恐懼與貪婪（原 test_us_sentiment） ═══
import fetch_us_sentiment as fus  # noqa: E402

LAST = dt.date(2026, 12, 23)
SENTIMENT_NOW = dt.datetime(2026, 12, 24, 18, tzinfo=rolling_month.market_months.TAIPEI)
# 每天的漲幅逐日擴大：股票越漲越快、VIX 越跌越快，最後一天是整段期間最貪婪的一天
RISING = {"^GSPC": 2e-6, "SPY": 2e-6, "RSP": 4e-6, "HYG": 1e-6, "TLT": 0, "LQD": 0, "^VIX": -4e-6}


def make_closes(speed=RISING, count=fus.NEED_DAYS + 5, last=LAST):
    days = [last - dt.timedelta(days=count - 1 - i) for i in range(count)]
    return {t: {d: 100 * 2.718281828 ** (k * i * i) for i, d in enumerate(days)} for t, k in speed.items()}


class Score(unittest.TestCase):
    def test_extremes(self):
        rows = fus.score_rows(make_closes(), LAST)
        self.assertEqual(len(rows), fus.KEEP_DAYS)
        self.assertEqual((rows[-1]["date"], rows[-1]["score"]), ("2026-12-23", 100.0))
        falling = fus.score_rows(make_closes({t: -k for t, k in RISING.items()}), LAST)[-1]
        self.assertEqual({falling[c] for c in fus.COMPONENTS}, {0.4}, "一年最低的一天只贏過自己")

    def test_percentile(self):
        values = list(range(300))
        self.assertEqual(fus.percentile(values, 299), 100)
        self.assertEqual(fus.percentile(values[::-1], 299), 0.4)
        self.assertEqual(fus.percentile([0] * 125 + [2] * 125 + [1], 250), 50.0)

    def test_ignores_sessions_after_last(self):
        closes = make_closes()
        expected = fus.score_rows(closes, LAST)
        for series in closes.values():
            series[LAST + dt.timedelta(days=1)] = 1.0
        self.assertEqual(fus.score_rows(closes, LAST), expected, "尚未收盤的交易日不可計入")

    def test_incomplete_prices_stop(self):
        def drop(ticker, *back):
            closes = make_closes()
            for n in back:
                del closes[ticker][LAST - dt.timedelta(days=n)]
            return closes
        self.assertEqual(len(fus.score_rows(drop("HYG", 40, 41), LAST)), fus.KEEP_DAYS, "偶爾少一兩天可以略過")
        for name, closes in {"最後一天": drop("LQD", 0), "缺太多天": drop("TLT", 30, 31, 32, 33),
                             "歷史太短": make_closes(count=300)}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                fus.score_rows(closes, LAST)

    def test_failure_keeps_file(self):
        with mock.patch.object(fus, "latest_valid_trading_date", side_effect=RuntimeError("x")), \
                mock.patch.object(rolling_month, "save") as save:
            self.assertEqual(fus.main(), 1)
        save.assert_not_called()


class MonthFile(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="us_sentiment_")
        self.addCleanup(shutil.rmtree, self.root)
        for target, name, value in ((rolling_month.writer, "OUT", os.path.join(self.root, "data")), (qa, "ROOT", self.root)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.assertEqual(self.save(LAST, SENTIMENT_NOW), "complete")
        self.file = os.path.join(self.root, "data", rolling_month.market_months.month_path("global-market", "sentiment", "2026-12"))

    def save(self, last, now):
        return rolling_month.save("sentiment", fus.score_rows(make_closes(last=last), last), source="測試", note="測試", now=now)

    def change(self, column, value):
        with open(self.file, encoding="utf-8") as f:
            doc = json.load(f)
        doc["sentiment"][-1][doc["columns"].index(column)] = value
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

    def test_unchanged_and_new_month(self):
        self.assertEqual(self.save(LAST, SENTIMENT_NOW), "unchanged")
        self.assertEqual(self.save(LAST - dt.timedelta(days=1), SENTIMENT_NOW), "failed", "不可退回舊資料")
        self.assertEqual(self.save(LAST, SENTIMENT_NOW.replace(year=2027, month=1, day=1)), "complete")
        self.assertEqual(len(rolling_month.load_rows("sentiment", "2027-01")), fus.KEEP_DAYS)

    def test_gate(self):
        self.assertEqual(qa._sentiment_findings(SENTIMENT_NOW), ([], []))
        self.assertEqual(qa._sentiment_findings(SENTIMENT_NOW + dt.timedelta(days=20)), ([], ["美股恐懼與貪婪停在 2026-12-23"]))
        self.assertTrue(qa._sentiment_findings(SENTIMENT_NOW - dt.timedelta(days=5))[0], "日期在未來")
        self.change("score", 12.3)
        self.assertTrue(qa._sentiment_findings(SENTIMENT_NOW)[0], "分數與各項平均不符")


# ═══ 景氣對策信號（原 test_business_signal） ═══
import io
import re
import zipfile
import fetch_business_signal as fbs  # noqa: E402

SCORES = [30, 35, 37, 38, 39, 41, 39, 40, 39, 41, 41, 40, 41, 40]  # 2025-09～2026-10


def make_zip(scores=SCORES, last="2026-10", edit=lambda lines: lines):
    year, month = map(int, last.split("-"))
    lines = []
    for i, score in enumerate(reversed(scores)):
        n = year * 12 + month - 1 - i
        lines.append(f"{n // 12}{n % 12 + 1:02d},1.0,{score},{fbs.signal_of(score)}")
    text = "\ufeff" + "\n".join(edit(['"Date","領先指標綜合指數","景氣對策信號綜合分數","景氣對策信號"', *reversed(lines)]))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(fbs.CSV_NAME, text)
    return out.getvalue()


class Parse(unittest.TestCase):
    def test_latest_13_months(self):
        rows = fbs.parse_zip(make_zip())
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[0]["date"], "2025-10-01")
        self.assertEqual(rows[-1], {"symbol": "tw_business_signal", "date": "2026-10-01", "score": 40, "signal": "紅"})

    def test_rejects_doubtful_content(self):
        cases = {
            "不是 ZIP": b"<html>",
            "燈號與分數不符": make_zip(edit=lambda x: [*x[:-1], "202610,1.0,40,綠"]),
            "最新月份沒有分數": make_zip(edit=lambda x: [*x[:-1], "202610,1.0,-,-"]),
            "缺一個月": make_zip(edit=lambda x: x[:5] + x[6:] if len(x) > 6 else x, scores=[30, *SCORES]),
            "欄位改名": make_zip(edit=lambda x: [x[0].replace("綜合分數", "總分"), *x[1:]]),
            "月份太少": make_zip(scores=SCORES[-5:]),
        }
        for name, content in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                fbs.parse_zip(content)

    def test_only_official_host(self):
        reply = mock.Mock(json=lambda: {"result": {"distribution": [
            {"resourceDownloadUrl": "https://evil.example/a.zip"}, {"resourceDownloadUrl": "https://ws.ndc.gov.tw/new.zip"}]}})
        with mock.patch.object(fbs.requests, "get", return_value=reply):
            self.assertEqual(fbs.download_urls(), ["https://ws.ndc.gov.tw/new.zip", fbs.FALLBACK_URL])


class Save(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="signal_")
        self.addCleanup(shutil.rmtree, self.out)
        patch = mock.patch.object(writer, "OUT", self.out)
        patch.start()
        self.addCleanup(patch.stop)
        self.now = dt.datetime(2026, 12, 24, 18, tzinfo=fbs.market_months.TAIPEI)

    def path(self, month="2026-12"):
        return os.path.join(self.out, fbs.market_months.month_path("global-market", "economics", month))

    def text(self):
        with open(self.path(), encoding="utf-8") as f:
            return f.read()

    def test_write_revise_and_skip(self):
        rows = fbs.parse_zip(make_zip())
        self.assertEqual(fbs.save(rows, self.now), "complete")
        before = self.text()
        self.assertEqual(fbs.save(rows, self.now + dt.timedelta(hours=3)), "unchanged")
        self.assertEqual(self.text(), before, "內容沒變時不可改寫檔案")
        revised = [30, *SCORES[1:-3], 41, 41, 40]
        self.assertEqual(fbs.save(fbs.parse_zip(make_zip(revised)), self.now), "complete")
        self.assertEqual([r["score"] for r in fbs.load_rows("2026-12")][-3:], [41, 41, 40], "官方回溯修正要更新既有月份")

    def test_older_source_and_new_month(self):
        fbs.save(fbs.parse_zip(make_zip()), self.now)
        self.assertEqual(fbs.save(fbs.parse_zip(make_zip(last="2026-09")), self.now), "failed")
        january = dt.datetime(2027, 1, 4, 18, tzinfo=fbs.market_months.TAIPEI)
        self.assertEqual(fbs.save(fbs.parse_zip(make_zip(last="2026-09")), january), "failed", "跨月也不可退回舊資料")
        self.assertEqual(fbs.save(fbs.parse_zip(make_zip(last="2026-11")), january), "complete")
        self.assertEqual(len(fbs.load_rows("2027-01")), 13)

    def test_failed_fetch_keeps_file(self):
        with mock.patch.object(fbs, "fetch", side_effect=ValueError("x")), mock.patch.object(fbs, "save") as save:
            self.assertEqual(fbs.main(), 1)
        save.assert_not_called()


class Gate(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="signal_qa_")
        self.addCleanup(shutil.rmtree, self.root)
        self.now = dt.datetime(2026, 12, 24, 18, tzinfo=fbs.market_months.TAIPEI)
        with mock.patch.object(writer, "OUT", os.path.join(self.root, "data")):
            fbs.save(fbs.parse_zip(make_zip()), self.now)
        self.file = os.path.join(self.root, "data", fbs.market_months.month_path("global-market", "economics", "2026-12"))
        patch = mock.patch.object(qa, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def change(self, row, column, value):
        with open(self.file, encoding="utf-8") as f:
            doc = json.load(f)
        doc["economics"][row][column] = value
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

    def test_ok_stale_and_missing(self):
        self.assertEqual(qa._economics_findings(self.now), ([], []))
        self.assertEqual(qa._economics_findings(self.now.replace(year=2027, month=1)), ([], ["景氣對策信號停在 2026-10"]))
        os.remove(self.file)
        self.assertEqual(qa._economics_findings(self.now)[0], [])

    def test_wrong_signal_or_month(self):
        self.change(-1, 3, "綠")
        self.assertTrue(qa._economics_findings(self.now)[0])
        self.change(-1, 3, "紅")
        self.change(-1, 1, "2026-12-01")
        self.assertTrue(qa._economics_findings(self.now)[0])


class Shared(unittest.TestCase):
    def test_bands_match_frontend(self):
        with open(os.path.join(REPO, "assets", "js", "business-signal.js"), encoding="utf-8") as f:
            found = re.findall(r"signal: '(.+?)',.*?low: (\d+), high: (\d+)", f.read())
        self.assertEqual(tuple((s, int(a), int(b)) for s, a, b in found), fbs.BANDS)


if __name__ == "__main__":
    unittest.main()

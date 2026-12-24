#!/usr/bin/env python3
"""美股恐懼與貪婪（本站自算）：計分、缺行情時中止、月份檔與 QA 檢查（不連網、不寫正式 data/）。"""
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
import fetch_us_sentiment as fus  # noqa: E402
import rolling_month  # noqa: E402

_spec = importlib.util.spec_from_file_location("qa_gate_us", os.path.join(REPO, "skills", "qa-gate", "qa_gate.py"))
qa = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qa
_spec.loader.exec_module(qa)

LAST = dt.date(2026, 12, 23)
NOW = dt.datetime(2026, 12, 24, 18, tzinfo=rolling_month.market_months.TAIPEI)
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
        self.assertEqual(self.save(LAST, NOW), "complete")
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
        self.assertEqual(self.save(LAST, NOW), "unchanged")
        self.assertEqual(self.save(LAST - dt.timedelta(days=1), NOW), "failed", "不可退回舊資料")
        self.assertEqual(self.save(LAST, NOW.replace(year=2027, month=1, day=1)), "complete")
        self.assertEqual(len(rolling_month.load_rows("sentiment", "2027-01")), fus.KEEP_DAYS)

    def test_gate(self):
        self.assertEqual(qa._sentiment_findings(NOW), ([], []))
        self.assertEqual(qa._sentiment_findings(NOW + dt.timedelta(days=20)), ([], ["美股恐懼與貪婪停在 2026-12-23"]))
        self.assertTrue(qa._sentiment_findings(NOW - dt.timedelta(days=5))[0], "日期在未來")
        self.change("score", 12.3)
        self.assertTrue(qa._sentiment_findings(NOW)[0], "分數與各項平均不符")


if __name__ == "__main__":
    unittest.main()

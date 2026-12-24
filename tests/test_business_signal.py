#!/usr/bin/env python3
"""國發會景氣對策信號：解析、寫入月份檔、QA 檢查與前後端區間一致（不連網、不寫正式 data/）。"""
import datetime as dt
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "skills", "data"))
import fetch_business_signal as fbs  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

_spec = importlib.util.spec_from_file_location("qa_gate_bs", os.path.join(REPO, "skills", "qa-gate", "qa_gate.py"))
qa = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qa
_spec.loader.exec_module(qa)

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

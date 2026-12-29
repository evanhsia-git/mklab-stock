#!/usr/bin/env python3
"""每日摘要回補：找缺日、官方漲跌、只補大盤、失敗不寫入（不連網、不寫正式 data/）。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "skills", "data"))
import backfill_digest as b  # noqa: E402

DAY = "2026-12-14"
TAIEX = {"close": 37028.17, "prev_close": 36814.39, "chg_pct": 0.58, "as_of": DAY,
         "source": "TWSE MI_INDEX", "finalized": True}
ROWS = [
    {"Code": "1101", "ClosingPrice": 11.0, "Change": 1.0},
    {"Code": "1102", "ClosingPrice": 9.0, "Change": -1.0},
    {"Code": "1103", "ClosingPrice": 10.0, "Change": 0.0},
    {"Code": "3040", "ClosingPrice": 17.5, "Change": None},   # 除權息／減資：官方標示無比價
    {"Code": "0050", "ClosingPrice": 50.0, "Change": 5.0},
]
STOCKS = [{"sym": s, "name": s, "security_type": "etf" if s == "0050" else "stock", "ind": ind}
          for s, ind in (("1101", "水泥"), ("1102", "水泥"), ("1103", "其他"), ("3040", "其他"), ("0050", None))]


class Backfill(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        for p in (mock.patch.object(b.bd, "DIGEST_DIR", tmp.name), mock.patch.object(b.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def run_day(self, old=None, taiex=TAIEX, rows=ROWS):
        with mock.patch.object(b.fd, "_fetch_twse_taiex_close", return_value=taiex), \
                mock.patch.object(b.fd, "_mi_index_rows", return_value=rows):
            return b.backfill(DAY, old, STOCKS)

    def saved(self):
        with open(os.path.join(self.dir, "digest-2026-12.json"), encoding="utf-8") as f:
            return json.load(f)["digests"]["20261214"]

    def test_missing_day_rebuilt_from_official_changes(self):
        self.assertTrue(self.run_day())
        d = self.saved()
        self.assertTrue(d["backfilled"])
        self.assertEqual(d["market"]["close"], 37028.17)
        self.assertEqual([(s["sym"], s["chg"]) for s in d["top_gainers"]], [("1101", 10.0), ("1103", 0.0), ("1102", -10.0)])
        self.assertEqual(d["industry_top"], [{"nm": "其他", "chg": 0.0}, {"nm": "水泥", "chg": 0.0}])
        self.assertEqual(d["top_score"], [])

    def test_only_market_filled_when_digest_exists(self):
        old = {"date": DAY, "generated_at": "2026-12-15T00:00:00+00:00", "market": None, "top_gainers": [{"sym": "9999", "chg": 1}]}
        self.assertTrue(self.run_day(old=old))
        d = self.saved()
        self.assertEqual(d["top_gainers"], old["top_gainers"])
        self.assertEqual(d["generated_at"], old["generated_at"])
        self.assertTrue(d["market_backfilled"])
        self.assertNotIn("backfilled", d)

    def test_nothing_written_without_official_data(self):
        for kw in ({"taiex": None}, {"rows": None}, {"taiex": {**TAIEX, "as_of": "2026-12-11"}}):
            with self.subTest(kw):
                self.assertFalse(self.run_day(**kw))
                self.assertEqual(os.listdir(self.dir), [])

    def test_pending_days(self):
        self.run_day()
        cal = ["2026-12-11", DAY, "2026-12-15", "2026-12-16"]
        self.assertEqual([d for d, _ in b.pending_days("2026-12-16", cal)], ["2026-12-15", "2026-12-11"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

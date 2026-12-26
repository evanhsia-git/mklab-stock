#!/usr/bin/env python3
"""PCF 淨值核對：PCF 內嵌的是先前營業日淨值，不得拿當天淨值比出假警示。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_pcf_nav as v  # noqa: E402

HOL = frozenset({"2026-12-25"})


class PublishedNavTests(unittest.TestCase):
    def test_uses_previous_published_navs_not_same_day(self):
        history = {("X", "2026-12-24"): {"nav": "18.21", "prev_nav": "17.81"},
                   ("X", "2026-12-23"): {"nav": "17.81", "prev_nav": "18.56"}}
        self.assertEqual(v.published_navs("X", "2026-12-24", None, history, HOL),
                         [("D-1", 17.81), ("D-2", 18.56)])

    def test_falls_back_to_latest_snapshot_and_skips_when_missing(self):
        latest = {"record_date": "2026-12-24", "nav": 18.21, "prev_nav": 17.81}
        self.assertEqual(v.published_navs("X", "2026-12-24", latest, {}, HOL), [("D-1", 17.81)])
        self.assertEqual(v.published_navs("X", "2026-12-23", latest, {}, HOL), [])

    def test_previous_trading_day_skips_weekend_and_holiday(self):
        self.assertEqual(v.prev_trading_day("2026-12-28", HOL), "2026-12-24")


if __name__ == "__main__":
    unittest.main()

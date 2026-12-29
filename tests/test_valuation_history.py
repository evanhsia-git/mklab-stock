"""skills/data/valuation_history.py：歷史區間彙總與分批補檔。"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data"))
import valuation_history as vh  # noqa: E402


class Bands(unittest.TestCase):
    def test_yearly_low_avg_high_are_averaged_and_adjusted(self):
        samples = {"2025-01-02": {"1111": [100.0, 10.0, 1, 1]}, "2026-01-02": {"1111": [60.0, 20.0, 1, 1]},
                   "2026-02-02": {"1111": [80.0, 90.0, 1, 1]}, "2020-01-02": {"1111": [1.0, 6.0, 1, 1]}}
        got = vh.bands(samples, {"1111": [("2025-06-01", 0.5)]}, "2021-01-01")["1111"]
        self.assertEqual(got["months"], 3)
        self.assertEqual(got["price"], [55.0, 60.0, 65.0])  # 2025：50；2026：60／70／80
        self.assertEqual(got["pe"], [15.0, 15.0, 15.0])     # 超出 5–60 不計

    def test_dates_and_numbers(self):
        self.assertEqual(vh.roc_date("113年01月04日"), "2024-01-04")
        self.assertEqual(vh.roc_date("109/08/17"), "2020-08-17")
        self.assertIsNone(vh.number("-"))


class Backfill(unittest.TestCase):
    def test_stops_quietly_when_refused_and_keeps_what_it_saved(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "data"))
            with open(os.path.join(root, "data", "stocks.json"), "w") as f:
                json.dump({"stocks": [{"sym": "1111"}]}, f)
            answers = [{"stat": "OK", "data": []}] * 3
            added = vh.backfill(root, dt.date(2026, 12, 29), lambda url, timeout: answers.pop() if answers else [], pause=0)
            self.assertEqual(added, 1)
            self.assertTrue(os.path.exists(os.path.join(root, "data", "valuation-history", "events-2026.json")))


if __name__ == "__main__":
    unittest.main()

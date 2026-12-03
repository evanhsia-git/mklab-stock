#!/usr/bin/env python3
"""Regression: 006201 raw closes before 2016/2017 ex-dividend dates and manifest integrity."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Test006201HistoricalRawClose(unittest.TestCase):
    def test_raw_close_before_ex_dividend_dates(self):
        expected = {
            2016: ("2016-11-22", 11.00),
            2017: ("2017-11-22", 15.20),
        }
        for year, (date, close) in expected.items():
            with (ROOT / "data" / "prices" / "tw" / f"{year}.json").open(encoding="utf-8") as f:
                doc = json.load(f)
            row = next(r for r in doc["stocks"]["006201"] if r[0] == date)
            self.assertEqual(row[4], close, f"{year} {date} raw close")

    def test_manifest_size_and_sha256(self):
        with (ROOT / "data" / "manifest.json").open(encoding="utf-8") as f:
            manifest = json.load(f)
        for year in (2016, 2017):
            rel = f"data/prices/tw/{year}.json"
            raw = (ROOT / rel).read_bytes()
            entry = manifest["markets"]["prices"]["tw"][f"{year}.json"]
            self.assertEqual(len(raw), entry["size_bytes"], rel)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), entry["sha256"], rel)


if __name__ == "__main__":
    unittest.main(verbosity=2)

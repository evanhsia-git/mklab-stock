#!/usr/bin/env python3
"""P5 台股 ETF 總表（skills/data/build_summary.py）：每檔一列，指標與舊總表用同一份算法。"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import build_summary  # noqa: E402


class TwEtfSummaryTest(unittest.TestCase):
    def test_one_row_per_fund_with_indicators(self):
        latest, rows = build_summary.tw_etf_rows()
        with open(os.path.join(ROOT, "data", "tw-etf", "tw-etf-info.json"), encoding="utf-8") as f:
            items = json.load(f)["items"]
        self.assertEqual([r["sym"] for r in rows], [i["sym"] for i in items])
        traded = [r for r in rows if r["price"] is not None]
        self.assertTrue(traded)
        self.assertTrue(all(r["price_asof"] == latest for r in traded))
        row = next(r for r in traded if r["sym"] == "0050")
        for key in ("chg", "chg_1y", "ma20", "rsi14", "kd_k", "corporate_action"):
            self.assertIsNotNone(row.get(key), key)


class TwStockSummaryTest(unittest.TestCase):
    def test_one_row_per_listed_stock(self):
        latest, rows = build_summary.tw_stock_rows()
        with open(os.path.join(ROOT, "data", "tw-stock-twse", "tw-stock-twse-info.json"), encoding="utf-8") as f:
            items = json.load(f)["items"]
        self.assertEqual([r["sym"] for r in rows], [i["sym"] for i in items])
        row = next(r for r in rows if r["sym"] == "2330")
        self.assertEqual(row["price_asof"], latest)
        for key in ("price", "pe", "pb", "div", "market_cap", "eps", "chg_1y", "ma20", "rsi14"):
            self.assertIsNotNone(row.get(key), key)


if __name__ == "__main__":
    unittest.main()

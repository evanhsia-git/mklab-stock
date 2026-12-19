#!/usr/bin/env python3
"""Cathay ETF MoneyDJ all-holdings adapter tests."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "skills", "data", "fetch_etf_holdings_cathay.py")
spec = importlib.util.spec_from_file_location("fetch_etf_holdings_cathay", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def page(symbol="00878", rows=None, date="2026/12/18", title="全部持股"):
    rows = rows or [
        ("台積電(2330.TW)", "40.00", "1,000"),
        ("聯發科(2454.TW)", "35.00", "2,000"),
        ("台股期貨 2027/01(FITXN01.TF)", "25.00", "3"),
    ]
    body = "".join(
        f"<tr><td><a>{name}</a></td><td>{weight}</td><td>{shares}</td></tr>"
        for name, weight, shares in rows
    )
    return (
        "<html><body>"
        f"<h1>國泰測試 ETF({symbol}.TW)-{title}</h1>"
        f"<div>資料日期：{date}</div>"
        f"<table>{body}</table>"
        "</body></html>"
    )


class MoneyDJAllHoldingsTests(unittest.TestCase):
    def test_parses_all_holdings_and_maps_futures_to_existing_tx_code(self):
        asof, items, meta = module.parse_moneydj_all(page(), "00878")
        self.assertEqual(asof, "2026-12-18")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0], ["2330", "台積電", 40.0, 1000])
        self.assertEqual(items[2], ["TX", "台股期貨 2027/01", 25.0, 3])
        self.assertEqual(meta["n"], 3)
        self.assertIn("第三方", meta["source_note"])
        self.assertIn("非國泰官方", meta["source_note"])

    def test_rejects_top10_or_non_all_holdings_page(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(title="持股狀況"), "00878")

    def test_rejects_wrong_etf_symbol(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(symbol="00881"), "00878")

    def test_rejects_missing_asof_instead_of_using_system_date(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(date=""), "00878")

    def test_rejects_incomplete_or_unreasonable_weight_total(self):
        rows = [
            ("台積電(2330.TW)", "8.00", "1,000"),
            ("聯發科(2454.TW)", "7.00", "2,000"),
        ]
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(rows=rows), "00878")

    def test_rejects_duplicate_ticker_instead_of_silently_overwriting(self):
        rows = [
            ("台積電(2330.TW)", "50.00", "1,000"),
            ("台積電(2330.TW)", "50.00", "2,000"),
        ]
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(rows=rows), "00878")


if __name__ == "__main__":
    unittest.main()

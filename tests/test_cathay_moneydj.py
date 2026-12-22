#!/usr/bin/env python3
"""Cathay ETF MoneyDJ all-holdings adapter tests."""
import importlib.util
import json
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
    def test_excludes_bond_leveraged_inverse_and_futures_funds(self):
        cases = [
            ("00687B", {"name": "國泰20年美債"}, "債券 ETF"),
            ("00636K", {"name": "國泰中國A50+U"}, "尾碼 K"),
            ("00655L", {"name": "國泰中國A50正2"}, "槓桿／反向 ETF"),
            ("00656R", {"name": "國泰中國A50反1"}, "槓桿／反向 ETF"),
            ("00687C", {"name": "國泰20年美債+櫃U"}, "債券"),
            ("00999", {"name": "國泰股價指數期貨"}, "期貨"),
        ]
        for symbol, entry, expected in cases:
            with self.subTest(symbol=symbol):
                self.assertIn(expected, module.unsupported_reason(symbol, entry))

    def test_keeps_plain_equity_etf(self):
        self.assertIsNone(module.unsupported_reason("00878", {"name": "國泰永續高股息"}))

    def test_failed_symbols_are_permanently_routed_to_manual_holdings(self):
        expected = {"00657", "00736", "00737", "00770", "00875", "00893"}
        self.assertEqual(set(module.MANUAL_HOLDINGS_REQUIRED), expected)
        for symbol in expected:
            with self.subTest(symbol=symbol):
                reason = module.unsupported_reason(symbol, {"name": "國泰一般股票型 ETF"})
                self.assertIn("人工提供成分股", reason)
                self.assertIn("停止自動探測", reason)

    def test_manual_holdings_notes_keep_etf_holdings_json_valid(self):
        path = os.path.join(ROOT, "data", "etf-holdings.json")
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        expected = {"00657", "00736", "00737", "00770", "00875", "00893"}
        holdings = doc.get("holdings") or {}
        for symbol in expected:
            with self.subTest(symbol=symbol):
                entry = holdings[symbol]
                self.assertIn("人工提供成分股", entry["source_note"])
                self.assertIsInstance(entry.get("items"), list)
                self.assertTrue(entry["items"])

    def test_holdings_source_failure_cannot_block_etf_nav_or_publish(self):
        workflow = open(os.path.join(ROOT, ".github", "workflows", "daily-update.yml"),
                        encoding="utf-8").read()
        start = workflow.index("id: holdings")
        end = workflow.index("name: ETF 補充資料與分類", start)
        block = workflow[start:end]
        self.assertIn("continue-on-error: true", block)
        self.assertIn("steps.holdings.outcome == 'success'", block)
        self.assertIn("if: always() && contains(env.RAN_TASKS, 'tw-etf-holdings')", block)
        self.assertIn("保留 ETF 持股來源級結果", workflow)
        # Failure of holdings skips only derived holdings history / PCF checks;
        # NAV and the shared QA/push path remain independent.
        nav = workflow.index("ETF 每日淨值與折溢價")
        holdings = workflow.index("id: holdings", nav)
        self.assertLess(nav, holdings)
        self.assertIn("steps.qa.outcome == 'success'", workflow)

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

    def test_accepts_rounded_zero_weight_only_with_shares(self):
        """實例：00636 因一檔 0.00% 持股（603986.SH）整檔被捨棄。"""
        base = [("台積電(2330.TW)", "99.90", "1,000")]
        _, items, _ = module.parse_moneydj_all(page("00636", rows=base + [("兆易創新(603986.SH)", "0.00", "100")]), "00636")
        self.assertEqual(items[1], ["603986.SH", "兆易創新", 0.0, 100])
        for shares in ("", "0"):
            with self.assertRaises(module.MoneyDJError):
                module.parse_moneydj_all(page("00636", rows=base + [("兆易創新(603986.SH)", "0.00", shares)]), "00636")

    def test_rejects_duplicate_ticker_instead_of_silently_overwriting(self):
        rows = [
            ("台積電(2330.TW)", "50.00", "1,000"),
            ("台積電(2330.TW)", "50.00", "2,000"),
        ]
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(rows=rows), "00878")


if __name__ == "__main__":
    unittest.main()

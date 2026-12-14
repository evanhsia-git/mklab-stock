"""Regression tests for the narrowly scoped U-suffix futures ETF pipeline."""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(ROOT, "skills", "data")
sys.path.insert(0, DATA_DIR)
import scope_rules  # noqa: E402
import backfill_history  # noqa: E402
import fetch_data  # noqa: E402


class FuturesEtfScopeTests(unittest.TestCase):
    def test_six_verified_futures_etfs_are_in_scope_and_classified_as_etf(self):
        expected = {
            "00635U", "00642U", "00682U",
            "00693U", "00738U", "00763U",
        }
        self.assertEqual(scope_rules.FUTURES_ETF_SYMBOLS, expected)
        for sym in expected:
            with self.subTest(sym=sym):
                self.assertTrue(scope_rules.in_scope(sym))
                self.assertFalse(scope_rules.is_excluded_u(sym))
                self.assertEqual(scope_rules.classify_security(sym, set()), "etf")

    def test_other_u_suffix_symbols_are_out_of_scope_and_excluded(self):
        for sym in ("00700U", "7xxxxU", "00677U", "00677u"):
            with self.subTest(sym=sym):
                self.assertTrue(scope_rules.is_excluded_u(sym))
                self.assertFalse(scope_rules.in_scope(sym))
                self.assertEqual(scope_rules.classify_security(sym, {"00677U"}), "other")

    def test_non_u_symbols_keep_existing_scope(self):
        for sym in ("0050", "00631L", "00981A", "2330"):
            with self.subTest(sym=sym):
                self.assertTrue(scope_rules.in_scope(sym))
                self.assertFalse(scope_rules.is_excluded_u(sym))

    def test_classifier_keeps_normal_etf_and_stock_semantics(self):
        official = {"0050"}
        self.assertEqual(scope_rules.classify_security("0050", official), "etf")
        self.assertEqual(scope_rules.classify_security("2330", official), "stock")
        self.assertEqual(scope_rules.classify_security("00631L", official), "unverified")

    def test_newly_listed_active_etfs_are_officially_classified_from_supplement(self):
        path = os.path.join(ROOT, "data", "etf-supplement.json")
        with open(path, encoding="utf-8") as f:
            supplement = json.load(f)
        rows = {row.get("sym"): row for row in supplement.get("etfs", [])}
        for sym, name in (
            ("00423A", "主動聯博全球高息"),
            ("00425A", "主動聯博未來龍頭"),
        ):
            with self.subTest(sym=sym):
                self.assertIn(sym, rows)
                self.assertEqual(rows[sym].get("name"), name)
                self.assertEqual(rows[sym].get("market"), "TWSE")
                self.assertEqual(rows[sym].get("listing_date"), "2026-12-10")
                self.assertEqual(scope_rules.classify_security(sym, set(rows)), "etf")

    def test_newly_listed_active_etfs_use_temporary_official_classification_override(self):
        path = os.path.join(ROOT, "data", "reference", "etf-classification-overrides.json")
        with open(path, encoding="utf-8") as f:
            override = json.load(f)
        rows = {row.get("sym"): row for row in override.get("etfs", [])}
        etf_ref = fetch_data.load_etf_reference()
        for sym, name in (
            ("00423A", "主動聯博全球高息"),
            ("00425A", "主動聯博未來龍頭"),
        ):
            with self.subTest(sym=sym):
                self.assertIn(sym, rows)
                self.assertEqual(rows[sym].get("name"), name)
                self.assertEqual(rows[sym].get("market"), "TWSE")
                self.assertEqual(rows[sym].get("listing_date"), "2026-12-10")
                self.assertIn(sym, etf_ref)
                self.assertEqual(scope_rules.classify_security(sym, etf_ref), "etf")

    def test_backfill_universe_includes_six_even_when_stocks_snapshot_omits_them(self):
        supplement = {"etfs": [
            {"sym": "00635U", "name": "期元大S&P黃金", "market": "TWSE"},
            {"sym": "00642U", "name": "期元大S&P石油", "market": "TWSE"},
            {"sym": "00682U", "name": "期元大美元指數", "market": "TWSE"},
            {"sym": "00693U", "name": "期街口S&P黃豆", "market": "TWSE"},
            {"sym": "00738U", "name": "期元大道瓊白銀", "market": "TWSE"},
            {"sym": "00763U", "name": "期街口道瓊銅", "market": "TWSE"},
            {"sym": "00677U", "name": "not allowed", "market": "TWSE"},
        ]}
        universe = backfill_history.build_symbol_universe(
            {"stocks": [{"sym": "2330", "name": "台積電"}, {"sym": "00677U"}]},
            supplement,
        )
        self.assertTrue(scope_rules.FUTURES_ETF_SYMBOLS.issubset(universe))
        self.assertIn("2330", universe)
        self.assertNotIn("00677U", universe)
        self.assertEqual(universe["00635U"]["name"], "期元大S&P黃金")


if __name__ == "__main__":
    unittest.main()

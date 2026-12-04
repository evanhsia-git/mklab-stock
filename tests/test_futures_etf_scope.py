"""Regression tests for the narrowly scoped U-suffix futures ETF allowlist."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import scope_rules  # noqa: E402


class FuturesEtfScopeTests(unittest.TestCase):
    def test_six_verified_futures_etfs_are_in_scope_and_not_excluded(self):
        expected = {
            "00635U", "00642U", "00682U",
            "00693U", "00738U", "00763U",
        }
        self.assertEqual(scope_rules.FUTURES_ETF_SYMBOLS, expected)
        for sym in expected:
            with self.subTest(sym=sym):
                self.assertTrue(scope_rules.in_scope(sym))
                self.assertFalse(scope_rules.is_excluded_u(sym))

    def test_other_u_suffix_symbols_remain_excluded(self):
        for sym in ("00700U", "7xxxxU", "00677U"):
            with self.subTest(sym=sym):
                self.assertTrue(scope_rules.is_excluded_u(sym))

    def test_non_u_symbols_are_not_excluded(self):
        for sym in ("0050", "00631L", "00981A", "2330"):
            with self.subTest(sym=sym):
                self.assertFalse(scope_rules.is_excluded_u(sym))

    def test_shared_classifier_blocks_unlisted_u_before_etf_shape(self):
        official = set(scope_rules.FUTURES_ETF_SYMBOLS) | {"0050"}
        for sym in official:
            with self.subTest(sym=sym):
                self.assertEqual(scope_rules.classify_security(sym, official), "etf")
        for sym in ("00700U", "7xxxxU", "00677U"):
            with self.subTest(sym=sym):
                self.assertEqual(scope_rules.classify_security(sym, official), "other")
        self.assertEqual(scope_rules.classify_security("0050", official), "etf")
        self.assertEqual(scope_rules.classify_security("2330", official), "stock")
        self.assertEqual(scope_rules.classify_security("00631L", official), "unverified")


if __name__ == "__main__":
    unittest.main()

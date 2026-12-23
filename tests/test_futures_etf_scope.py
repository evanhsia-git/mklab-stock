"""Regression tests for the narrowly scoped U-suffix futures ETF pipeline."""
import json
import os
import sys
import tempfile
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

    def test_tpex_quotes_parse_by_field_name_and_reject_wrong_date(self):
        raw = {"date": "20261214", "tables": [{
            "fields": ["代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低", "成交股數"],
            "data": [["00679B", "元大美債20年", "27.10", "+0.1", "27.00", "27.20", "26.90", "1,234,000"],
                     ["00687C", "國泰20年美債+R", "---", "---", "---", "---", "---", "0"]]}]}
        out = backfill_history.parse_tpex_quotes(raw, "2026-12-14")
        self.assertEqual([out["00679B"][k] for k in ("open", "high", "low", "close", "volume")],
                         [27.0, 27.2, 26.9, 27.1, 1234000.0])
        self.assertIsNone(out["00687C"]["close"])
        self.assertEqual(out["00687C"]["trading_status"], "untraded")
        with self.assertRaises(RuntimeError):
            backfill_history.parse_tpex_quotes(raw, "2026-12-15")


class EtfSharesRefreshTests(unittest.TestCase):
    """上市 ETF 發行單位數由每日更新自行抓取，不依賴外部主機。"""

    def refresh(self, rows):
        etf = {s: {"market": "TWSE", "shares_stock": 1000, "shares": 1} for s in ("0050", "0056")}
        etf["00679B"] = {"market": "TPEx", "shares_stock": None}

        def fetch(url, attempts):
            if isinstance(rows, Exception):
                raise rows
            return [{"基金代號": s, "基金簡稱": s, "發行單位數/轉換數": n} for s, n in rows]

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "etf-shares.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"updated": "2026-11-17", "etf": etf}, f)
            count = fetch_data.refresh_etf_shares(path, fetch)
            with open(path, encoding="utf-8") as f:
                return count, json.load(f)

    def test_updates_units_adds_new_etf_and_keeps_tpex(self):
        count, doc = self.refresh([("0050", "27,059,000"), ("0056", "2000"), ("00419A", "5000"), ("00700U", "9")])
        self.assertEqual(count, 3)
        self.assertEqual(doc["etf"]["0050"]["shares_stock"], 27059000)
        self.assertEqual(doc["etf"]["0050"]["shares"], 27059)
        self.assertEqual(doc["etf"]["00419A"]["shares_stock"], 5000)
        self.assertEqual(doc["etf"]["00679B"], {"market": "TPEx", "shares_stock": None})
        self.assertNotIn("00700U", doc["etf"])
        self.assertNotEqual(doc["updated"], "2026-11-17")

    def test_blank_or_zero_units_are_not_written(self):
        rows = [("0050", "27059000"), ("0056", "3000")] + [("00419A", ""), ("009830", "0")]
        _, doc = self.refresh(rows)
        self.assertNotIn("00419A", doc["etf"])
        self.assertNotIn("009830", doc["etf"])

    def test_source_failure_or_short_list_keeps_file(self):
        for rows in (OSError("offline"), [], [("0050", "27059000")]):
            with self.subTest(rows=rows):
                count, doc = self.refresh(rows)
                self.assertEqual((count, doc["updated"]), (0, "2026-11-17"))
                self.assertEqual(doc["etf"]["0050"]["shares_stock"], 1000)


class TpexEtfMarketCapTests(unittest.TestCase):
    """上櫃 ETF 單位數與市值；殖利率 0 與空白的區分。"""

    def refresh(self, rows, syms=("00679B", "00772B")):
        def fetch():
            if isinstance(rows, Exception):
                raise rows
            return [{"a": s, "b": s, "c": n} for s, n in rows]

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "etf-shares.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"updated": "2026-11-17", "etf": {"0050": {"market": "TWSE", "shares_stock": 1000}}}, f)
            count = fetch_data.refresh_tpex_etf_shares(path, set(syms), fetch)
            with open(path, encoding="utf-8") as f:
                return count, json.load(f)

    def test_updates_only_tpex_symbols_in_any_number_format(self):
        count, doc = self.refresh([("00679B", 5628692000), ("00772B", "3297790000.000000"), ("0050", 9)])
        self.assertEqual(count, 2)
        self.assertEqual(doc["etf"]["00772B"]["shares_stock"], 3297790000)
        self.assertEqual(doc["etf"]["0050"]["shares_stock"], 1000)

    def test_source_failure_or_short_list_keeps_file(self):
        for rows in (OSError("offline"), [], [("00679B", 1000), ("00772B", 0)]):
            with self.subTest(rows=rows):
                count, doc = self.refresh(rows)
                self.assertEqual((count, doc["updated"], "00679B" in doc["etf"]), (0, "2026-11-17", False))

    def test_market_cap_rejects_foreign_currency_and_outliers(self):
        self.assertEqual(fetch_data.etf_market_cap("00679B", 26.0, 1_000_000_000, 250), 26_000_000_000)
        self.assertIsNone(fetch_data.etf_market_cap("00687C", 9.01, 2_000_000, 0.18))
        self.assertIsNone(fetch_data.etf_market_cap("00679B", 26.0, 1_000_000_000, 10))
        self.assertIsNone(fetch_data.etf_market_cap("00679B", None, 1_000_000_000))

    def test_blank_yield_becomes_zero_only_when_report_says_zero(self):
        report = {"fields": ["證券代號", "殖利率(%)"], "data": [["6770", "0.00"], ["1101", "3.38"]]}
        out = {"6770": {"div": None}, "1101": {"div": None}, "9999": {"div": None}, "2330": {"div": 1.03}}
        self.assertEqual(fetch_data.fill_zero_yield(out, "20261222", lambda *a, **k: report), 1)
        self.assertEqual([v["div"] for v in out.values()], [0.0, None, None, 1.03])


if __name__ == "__main__":
    unittest.main()

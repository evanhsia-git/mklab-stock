#!/usr/bin/env python3
"""fee_verified 欄位保留修復回歸測試（P2-5B fee-verify fix）。

涵蓋：HTTPS 有效性過濾／空值不保留／新值優先／同代碼保留／跨代碼不污染／
fee_source_url 與 fee_verified_url 不混淆／其他欄位不受影響。
"""
import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "fem", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "data", "fetch_etf_meta.py"))
fem = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fem)


def mk(sym, **kw):
    d = {"sym": sym, "market": "TWSE", "management_fee": None, "custody_fee": None, "total_fee": None}
    d.update(kw)
    return d


class PreserveVerifiedFieldsTests(unittest.TestCase):
    def test_01_valid_https_url_preserved(self):
        etfs = [mk("00635U")]
        prev = [mk("00635U", fee_verified_url="https://mopsov.twse.com.tw/x",
                   fee_verified_at="2026-12-05", fee_verified_source="發行投信官方")]
        out = fem.preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["fee_verified_url"], "https://mopsov.twse.com.tw/x")
        self.assertEqual(out["fee_verified_at"], "2026-12-05")
        self.assertEqual(out["fee_verified_source"], "發行投信官方")

    def test_02_empty_none_non_https_not_preserved(self):
        for bad in (None, "", "http://insecure.example", "ftp://x", "  "):
            etfs = [mk("00635U")]
            out = fem.preserve_verified_fields(etfs, [mk("00635U", fee_verified_url=bad)])[0]
            self.assertNotIn("fee_verified_url", out, f"bad={bad!r} 不得保留")

    def test_03_no_prev_fields_no_fabrication(self):
        etfs = [mk("00635U")]
        out = fem.preserve_verified_fields(etfs, [mk("00635U")])[0]
        self.assertNotIn("fee_verified_url", out)
        self.assertNotIn("fee_verified_at", out)
        self.assertNotIn("fee_verified_source", out)

    def test_04_new_value_wins_over_old(self):
        etfs = [mk("00635U", fee_verified_url="https://new.official/tw", fee_verified_at="2026-12-06")]
        prev = [mk("00635U", fee_verified_url="https://old.example", fee_verified_at="2026-12-01")]
        out = fem.preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["fee_verified_url"], "https://new.official/tw")
        self.assertEqual(out["fee_verified_at"], "2026-12-06")

    def test_05_no_cross_sym_pollution(self):
        etfs = [mk("00635U")]
        prev = [mk("00642U", fee_verified_url="https://other.example")]
        out = fem.preserve_verified_fields(etfs, prev)[0]
        self.assertNotIn("fee_verified_url", out, "不同代碼不可互相污染")

    def test_06_fee_source_url_not_touched(self):
        # fee_source_url（規則來源）與 fee_verified_url（人工驗證）語義不同——保留機制不得混淆兩者
        etfs = [mk("00635U", fee_source_url=None)]  # 新資料 fee_source_url 由管線管（此處 None=管線產出）
        prev = [mk("00635U", fee_source_url="https://rules.example", fee_verified_url="https://verified.example")]
        out = fem.preserve_verified_fields(etfs, prev)[0]
        self.assertNotIn("fee_source_url", out, "fee_source_url 不在保留清單——不得自 prev 補入")
        self.assertEqual(out["fee_verified_url"], "https://verified.example")

    def test_07_other_fields_unaffected(self):
        etfs = [mk("00635U", net_assets_100m=123.4, name="元大台灣50")]
        prev = [mk("00635U", net_assets_100m=999.9, name="舊名稱", fee_verified_url="https://ok.example")]
        out = fem.preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["net_assets_100m"], 123.4, "其他欄位以新資料為準")
        self.assertEqual(out["name"], "元大台灣50")

    def test_08_prev_missing_sym_safe(self):
        etfs = [mk("00888T")]
        out = fem.preserve_verified_fields(etfs, [])[0]
        self.assertNotIn("fee_verified_url", out)

    def test_09_prev_none_empty_safe(self):
        etfs = [mk("00635U")]
        self.assertEqual(fem.preserve_verified_fields(etfs, None)[0]["sym"], "00635U")
        self.assertEqual(fem.preserve_verified_fields(etfs, [])[0]["sym"], "00635U")


if __name__ == "__main__":
    unittest.main()

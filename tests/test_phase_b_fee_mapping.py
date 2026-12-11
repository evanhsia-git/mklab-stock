#!/usr/bin/env python3
"""Phase B：fee_verified 欄位映射——回歸測試（最終驗收版）。

直接執行正式程式碼：apply_verified_fallback()（共用函式）＋build_meta()（整段正式輸出）。
"""
import importlib.util
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "btb", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "build_tw_etf_b.py"))
assert _spec and _spec.loader, "build_tw_etf_b.py spec 載入失敗"
btb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(btb)


def rule(url=None, verified=True):
    return {"fee_type": "fixed", "management_fee_method": "fixed", "custody_fee_method": "fixed",
            "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
            "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
            "fee_source": "官方說明書", "fee_source_url": url, "fee_verified": verified}


def comp(url=None, vat=None, status="partial"):
    return {"method": "fixed", "rate_pct": 1.0, "tiers": [], "verification_status": status,
            "source_url": url, "source_date": None, "verified_at": vat, "notes": None}


class FallbackFunctionTests(unittest.TestCase):
    """直接呼叫正式 apply_verified_fallback()。"""

    def test_01_rule_url_invalid_verified_url_fallback(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url=None), comp(), {"fee_verified_url": "https://mopsov.twse.com.tw/x",
                                     "fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["source_url"], "https://mopsov.twse.com.tw/x")
        self.assertEqual(mg["verified_at"], "2026-12-05")

    def test_02_valid_rule_source_not_overwritten(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url="https://rules.official/page"), comp(),
            {"fee_verified_url": "https://manual.example"})
        self.assertEqual(mg["source_url"], "https://rules.official/page")

    def test_03_fee_verified_at_mapped(self):
        mg, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["verified_at"], "2026-12-05")

    def test_04_verified_at_invalid_format_not_mapped(self):
        mg, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_at": "05-12-2026"})
        self.assertIsNone(mg["verified_at"], "非 ISO 格式不補")

    def test_05_no_values_no_fabrication(self):
        mg, _ = btb.apply_verified_fallback(
            comp(), comp(), {"fee_verified_url": None, "fee_verified_at": None})
        self.assertIsNone(mg["source_url"])
        self.assertIsNone(mg["verified_at"])

    def test_06_status_not_upgraded(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url=None, status="partial"),
            comp(), {"fee_verified_url": "https://x.example", "fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["verification_status"], "partial", "補值不升級——升級待 fees-ssot 吸收")

    def test_07_fee_source_url_semantics_separate(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url="https://rules.official/page"), comp(),
            {"fee_verified_url": "https://manual.example"})
        self.assertEqual(mg["source_url"], "https://rules.official/page")

    def test_08_cross_sym_no_pollution(self):
        mg_a, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_url": "https://a.example"})
        self.assertEqual(mg_a["source_url"], "https://a.example")
        mg_b, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_url": None})
        self.assertIsNone(mg_b["source_url"], "不同代碼不互相污染")

    def test_09_real_rule_00635U_semantics(self):
        c = btb.fee_component_from_rule(btb.FEE_RULES["00635U"], "management")
        self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/mops/web/t57sb01_q7")
        self.assertEqual(c["verification_status"], "partial", "FEE_RULES 無日期→partial（既有設計）")


class BuildMetaIntegrationTests(unittest.TestCase):
    """整合測試：驗證 fallback 真正進入正式 build_meta() 輸出。"""

    def _meta_doc(self, rows):
        return {"meta": {"count": len(rows)}, "etfs": rows}

    def test_10_fallback_reaches_build_meta_output(self):
        # 無 FEE_RULES 登錄的 sym：fee_component_from_rule 產生無效 component → fallback 觸發
        mk = {"sym": "TEST1X", "name": "測試用未登錄 ETF", "market": "TWSE",
              "fee_verified_url": "https://mopsov.twse.com.tw/q7",
              "fee_verified_at": "2026-12-05",
              "fee_verified_source": "發行投信官方（基金公開說明書）",
              "net_assets_100m": 45.2}
        doc, _ = btb.build_meta(self._meta_doc([mk]))
        fund = doc["funds"]["TEST1X"]
        for c in (fund["management_fee"], fund["custody_fee"]):
            self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/q7",
                             "fallback 必須進入正式 build_meta 輸出")
            self.assertEqual(c["verified_at"], "2026-12-05")
            self.assertEqual(c["verification_status"], "unknown",
                             "無規則 sym 本為 unknown——fallback 補值不更動 status（忠實原則）")

    def test_11_verified_source_lands_in_legacy(self):
        mk = {"sym": "00635U", "name": "元大標普油金", "market": "TWSE",
              "fee_verified_url": "https://mopsov.twse.com.tw/q7",
              "fee_verified_at": "2026-12-05",
              "fee_verified_source": "發行投信官方（基金公開說明書 115年9月版）",
              "net_assets_100m": 45.2}
        doc, _ = btb.build_meta(self._meta_doc([mk]))
        fund = doc["funds"]["00635U"]
        self.assertIn("legacy", fund, "fee_verified_source 無 fee_component 對應欄位→legacy 留痕")
        self.assertEqual(fund["legacy"]["fee_verified_source"], "發行投信官方（基金公開說明書 115年9月版）")
        self.assertEqual(fund["legacy"]["fee_verified_url"], "https://mopsov.twse.com.tw/q7")
        self.assertNotIn("fee_verified_source", fund, "正式欄位區不含 legacy 命名")

    def test_12_no_legacy_when_no_fields(self):
        doc, _ = btb.build_meta(self._meta_doc([{"sym": "00878", "name": "國泰永續高股息", "market": "TWSE",
                                                 "net_assets_100m": 100.0}]))
        self.assertNotIn("legacy", doc["funds"]["00878"], "無驗證欄位不得憑空建立 legacy")

    def test_13_real_meta_doc_00635U_end_to_end(self):
        # 不再依賴 git 歷史（CI checkout 為淺層，cd3415cf 不存在）：改讀 fixture。
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                          "etf-meta-00635U-cd3415cf.json")
        if not os.path.exists(fx):
            self.skipTest("缺 tests/fixtures/etf-meta-00635U-cd3415cf.json（自 commit cd3415cf 匯出 00635U 那一筆）")
        with open(fx, encoding="utf-8") as fh:
            e = next(x for x in json.load(fh)["etfs"] if x["sym"] == "00635U")
        doc, _ = btb.build_meta(self._meta_doc([e]))
        c = doc["funds"]["00635U"]["management_fee"]
        # 規則來源（fee_source_url=...t57sb01_q7）有效 → 優先，不被舊檔 fee_verified_url（..._q）覆蓋
        self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
                         "有效的規則來源不得被覆蓋")
        self.assertEqual(c["verified_at"], "2026-12-05")
        # legacy 留痕：舊檔原始驗證 URL **原值原樣**存查（與規則來源並存、不作為權威）
        self.assertEqual(doc["funds"]["00635U"]["legacy"]["fee_verified_url"], e["fee_verified_url"])
        self.assertEqual(doc["funds"]["00635U"]["legacy"]["fee_verified_source"],
                         "發行投信官方（基金公開說明書 115年9月版；街口含官網產品頁）")

    def test_14_other_metadata_unaffected(self):
        e = {"sym": "0050", "name": "元大台灣50", "market": "TWSE", "issuer": "元大投信",
             "net_assets_100m": 3000.0, "listing_date": "2003-06-30",
             "fee_verified_url": "https://old.example"}
        doc, _ = btb.build_meta(self._meta_doc([e]))
        f = doc["funds"]["0050"]
        self.assertEqual(f["identification"]["name"], "元大台灣50")
        self.assertEqual(f["identification"]["issuer"], "元大投信")
        self.assertEqual(f["identification"]["listing_date"], "2003-06-30")
        self.assertEqual(f["aum"]["net_assets_100m"], 3000.0)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""data/tw-etf-fees.json 唯一權威費率庫測試（2026-12-05 費率集中管理工程）。

涵蓋：母體 370/370、逐項驗證狀態語義、禁 0/0.03 預設填充、第三方不得冒充官方、
級距完整性與邊界、fixed 不依賴 AUM、AUM 缺失不產生有效費率、舊來源不得覆蓋權威值。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from etf_fee_rules import FEE_RULES, compute_fee_fields

FEES_PATH = os.path.join(ROOT, "data", "tw-etf-fees.json")
STOCKS_PATH = os.path.join(ROOT, "data", "stocks.json")


class TwEtfFeesJsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json
        with open(FEES_PATH, encoding="utf-8") as f:
            cls.doc = json.load(f)
        cls.funds = cls.doc.get("funds") or {}
        with open(STOCKS_PATH, encoding="utf-8") as f:
            stocks = json.load(f).get("stocks", [])
        cls.etf_syms = {s["sym"] for s in stocks if s.get("is_etf") or s.get("security_type") == "etf"}
        cls.stocks_by_sym = {s["sym"]: s for s in stocks}
        cls.valid_status = {"verified", "unverified", "unknown", "partial", "not_applicable"}

    def test_01_universe_370_exact(self):
        self.assertEqual(len(self.funds), 370)
        self.assertEqual(set(self.funds), self.etf_syms, "tw-etf-fees.json 與 stocks.json ETF 母體必須完全一致")

    def test_02_symbols_unique_and_schema(self):
        import json
        raw = json.load(open(FEES_PATH, encoding="utf-8"))
        syms = list((raw.get("funds") or {}).keys())
        self.assertEqual(len(syms), len(set(syms)), "代碼必須唯一")
        for sym, fund in self.funds.items():
            for section in ("management_fee", "custody_fee", "aum", "effective_fee"):
                self.assertIn(section, fund, f"{sym} 缺 {section} 區塊")
            self.assertIn("fee_verified", fund, f"{sym} 缺整體驗證旗標")

    def test_03_per_component_verification_status(self):
        for sym, fund in self.funds.items():
            for comp in ("management_fee", "custody_fee"):
                c = fund[comp]
                self.assertIn(c.get("verification_status"), self.valid_status,
                              f"{sym}.{comp} verification_status 非法：{c.get('verification_status')}")
                # 經理費與保管費各自獨立標記，不得互相連動假設
        # 00982T：管理費 verified、保管費 unknown（部分確認不得整體 verified）
        t = self.funds["00982T"]
        self.assertEqual(t["management_fee"]["verification_status"], "verified")
        self.assertEqual(t["custody_fee"]["verification_status"], "unknown")
        self.assertIs(t["fee_verified"], False, "保管費 unknown 時整體不得標 verified")

    def test_04_unknown_never_verified(self):
        for sym, fund in self.funds.items():
            for comp in ("management_fee", "custody_fee"):
                c = fund[comp]
                if c.get("verification_status") in ("unknown", "not_applicable"):
                    self.assertIs(fund["fee_verified"], False,
                                  f"{sym} 含 unknown 元件卻整體 verified")
                    self.assertIsNone(c.get("verified_at"), f"{sym}.{comp} unknown 卻有 verified_at")

    def test_05_no_zero_fill(self):
        for sym, fund in self.funds.items():
            for comp in ("management_fee", "custody_fee"):
                c = fund[comp]
                if c.get("verification_status") in ("unknown",):
                    self.assertIsNone(c.get("rate_pct"), f"{sym}.{comp} unknown 卻有 rate（疑似 0/預設填充）")

    def test_06_verified_requires_official_source(self):
        for sym, fund in self.funds.items():
            for comp in ("management_fee", "custody_fee"):
                c = fund[comp]
                if c.get("verification_status") == "verified":
                    self.assertTrue(c.get("rate_pct") is not None or c.get("tiers"),
                                    f"{sym}.{comp} verified 但無費率")
                    self.assertTrue(str(c.get("source_url") or "").startswith("https"),
                                    f"{sym}.{comp} verified 但缺官方來源 URL（第三方不得冒充官方）")
                    self.assertTrue(c.get("verified_at"), f"{sym}.{comp} verified 但缺驗證日期")

    def test_07_third_party_stays_unverified(self):
        # 無登錄規則的基金：值可保留（MoneyDJ 參考）但驗證狀態不得為 verified
        for sym, fund in self.funds.items():
            if sym not in FEE_RULES:
                for comp in ("management_fee", "custody_fee"):
                    self.assertNotEqual(fund[comp].get("verification_status"), "verified",
                                        f"{sym}.{comp} 無官方規則卻標 verified")

    def test_08_tiers_complete_and_ordered(self):
        for sym, fund in self.funds.items():
            for comp in ("management_fee", "custody_fee"):
                c = fund[comp]
                if c.get("verification_status") != "verified" or c.get("method") == "fixed":
                    continue
                tiers = c.get("tiers") or []
                self.assertTrue(tiers, f"{sym}.{comp} 級距費率缺 tiers")
                prev_max = None
                for t in tiers:
                    lo, hi = t.get("min_aum_100m"), t.get("max_aum_100m")
                    self.assertIsNotNone(lo, f"{sym}.{comp} tier 缺 min")
                    if prev_max is not None:
                        self.assertEqual(lo, prev_max, f"{sym}.{comp} 級距邊界缺口/重疊：{lo} vs 前段上限 {prev_max}")
                    prev_max = hi
                self.assertIsNone(tiers[-1].get("max_aum_100m"), f"{sym}.{comp} 最末級距必須無上限")

    def test_09_fixed_fee_not_aum_dependent(self):
        for sym, fund in self.funds.items():
            mg = fund["management_fee"]
            if mg.get("verification_status") == "verified" and mg.get("method") == "fixed":
                a = compute_fee_fields(sym, None)
                b = compute_fee_fields(sym, 12345)
                self.assertEqual(a["management_fee"], b["management_fee"], sym)
                self.assertEqual(a["management_fee"], mg.get("rate_pct"), sym)

    def test_10_aum_missing_no_effective_for_tiered(self):
        for sym, fund in self.funds.items():
            mg = fund["management_fee"]
            aum = (fund.get("aum") or {}).get("net_assets_100m")
            if mg.get("method") in ("marginal_cumulative", "aum_threshold") and aum is None:
                self.assertIsNone(fund["effective_fee"].get("total_fee_pct"),
                                  f"{sym} 級距類 AUM 缺失卻有有效費率（不得以猜測 AUM 計算）")

    def test_11_marginal_and_threshold_spot_check(self):
        f = compute_fee_fields("0050", 24361.001)
        self.assertEqual(f["management_fee"], 0.068472)
        small = compute_fee_fields("009834", 50)
        self.assertEqual((small["management_fee"], small["custody_fee"]), (0.78, 0.12))
        large = compute_fee_fields("009834", 150)
        self.assertEqual((large["management_fee"], large["custody_fee"]), (0.68, 0.10))

    def test_12_authority_not_overridden_by_legacy(self):
        # 舊 stocks.json 費率不得覆蓋權威值：00919 保管費官方=0.035（舊 stocks=0.03 預設）
        fund = self.funds["00919"]
        self.assertEqual(fund["custody_fee"]["rate_pct"], 0.035)
        self.assertEqual(fund["custody_fee"]["verification_status"], "verified")
        # FEE_RULES 視圖必須與 JSON 契約完全一致（單一來源的可程式化投影）
        for sym in ("0050", "00878", "00919", "009834", "00635U", "00682U"):
            rule, fund = FEE_RULES[sym], self.funds[sym]
            self.assertEqual(rule["management_fee_method"], fund["management_fee"]["method"])
            self.assertEqual(rule["custody_fee_tiers"], fund["custody_fee"]["tiers"])

    def test_13_00982t_partial_not_fake_verified(self):
        t = self.funds["00982T"]
        self.assertEqual(t["management_fee"]["rate_pct"], 0.8)
        self.assertIsNone(t["custody_fee"]["rate_pct"])  # 保管費無官方證據 → null（不補 0.03）
        self.assertIs(t["fee_verified"], False)


if __name__ == "__main__":
    unittest.main()

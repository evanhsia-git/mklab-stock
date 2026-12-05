#!/usr/bin/env python3
"""fetch_etf_meta.build_etfs U 尾六檔保留機制回歸測試（2026-12-05 BLOCK 修復）。

模擬每日 Meta 重建情境，驗證六檔 U 尾 ETF 的官方費率／來源／驗證狀態
不會被排程重建洗掉；端點有回傳時官方新資料為準；一般 ETF 行為不變。
純函式測試——不讀寫任何正式 JSON。
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from fetch_etf_meta import build_etfs
from scope_rules import FUTURES_ETF_SYMBOLS

U6 = sorted(FUTURES_ETF_SYMBOLS)
assert U6 == ["00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]


def make_u6_prev():
    """模擬 PR #40 補齊後的上次 etf-meta.json：六檔含完整官方費率與 provenance。"""
    out = []
    for sym in U6:
        out.append({
            "sym": sym, "name": f"期貨ETF {sym}", "market": "TWSE",
            "issuer": "測試投信", "category": "期貨ETF",
            "management_fee": 1.00 if sym != "00682U" else 0.50,
            "custody_fee": 0.15,
            "total_fee": 1.15 if sym != "00682U" else 0.65,
            "fee_verified": True,
            "fee_verified_source": "公開說明書",
            "fee_verified_url": f"https://example.com/{sym}/prospectus",
            "fee_verified_at": "2026-12-05",
            "official_url": f"https://example.com/{sym}",
            "official_url_type": "issuer_product",
            "listing_date": "2025-01-01",
        })
    return out


def make_endpoint_rows(syms, mgmt=0.99):
    """模擬官方投資篩選器端點回傳（結構性不含 U 尾；可強制塞入以測端點優先）。"""
    return [{"sym": s, "name": f"端點ETF {s}", "market": "TWSE",
             "management_fee": mgmt, "custody_fee": None, "total_fee": None}
            for s in syms]


class U6MetaPreservationTests(unittest.TestCase):
    def test_a_endpoint_missing_u6_fully_preserved(self):
        """測試 A：端點完全沒有回傳六檔 → 上次紀錄完整保留（費率/來源/驗證狀態零損失）。"""
        prev = make_u6_prev() + [{"sym": "0050", "name": "元大台灣50", "market": "TWSE"}]
        endpoints = make_endpoint_rows(["0050", "0056"])  # 端點無任何 U6
        etfs, preserved = build_etfs(endpoints[:1], endpoints[1:], prev)
        by = {e["sym"]: e for e in etfs}
        self.assertEqual(sorted(preserved), U6)
        for sym in U6:
            p = by[sym]
            old = next(x for x in prev if x["sym"] == sym)
            for key in ("management_fee", "custody_fee", "total_fee", "fee_verified",
                        "fee_verified_source", "fee_verified_url", "fee_verified_at",
                        "official_url", "official_url_type", "issuer", "category"):
                self.assertEqual(p[key], old[key], f"{sym}.{key} 保留失敗")
            self.assertEqual(p["meta_scope"], "previous_preserved")

    def test_b_endpoint_present_official_wins(self):
        """測試 B：端點有回傳其中一檔 → 官方新資料為準；其餘五檔保留。"""
        prev = make_u6_prev()
        ep = make_endpoint_rows(["0050"]) + [
            {"sym": "00635U", "name": "官方新名稱", "market": "TWSE",
             "management_fee": 0.95, "custody_fee": None, "total_fee": None}]
        etfs, preserved = build_etfs(ep, [], prev)
        by = {e["sym"]: e for e in etfs}
        self.assertNotIn("00635U", preserved)
        self.assertEqual(by["00635U"]["name"], "官方新名稱")       # 官方更新為準
        self.assertEqual(by["00635U"]["management_fee"], 0.95)
        self.assertNotEqual(by["00635U"].get("meta_scope"), "previous_preserved")
        self.assertEqual(sorted(preserved), [s for s in U6 if s != "00635U"])

    def test_c_normal_etfs_unaffected(self):
        """測試 C：一般 ETF 新增/更新/缺漏行為不變；非 allowlist U 尾與已下架標的不復活。"""
        prev = (make_u6_prev()
                + [{"sym": "0050", "name": "元大台灣50", "market": "TWSE", "management_fee": 0.15},
                   {"sym": "00700U", "name": "已下架權證", "market": "TWSE"}])
        ep = make_endpoint_rows(["0050", "0056", "006208"])  # 0050 更新、0056/006208 新增
        etfs, preserved = build_etfs(ep, [], prev)
        by = {e["sym"]: e for e in etfs}
        self.assertEqual(by["0050"]["name"], "端點ETF 0050")        # 更新為準
        self.assertIn("0056", by)
        self.assertNotIn("00700U", by)                              # 非 allowlist U 尾不保留
        self.assertEqual(sorted(preserved), U6)                     # 只保留 allowlist 六檔

    def test_d_no_duplicates_and_complete_fields(self):
        """測試 D：六檔各出現一次、無重複代碼、必要欄位完整。"""
        prev = make_u6_prev()
        etfs, _ = build_etfs(make_endpoint_rows(["0050"]), [], prev)
        syms = [e["sym"] for e in etfs]
        self.assertEqual(len(syms), len(set(syms)), "不得產生重複代碼")
        for sym in U6:
            self.assertEqual(syms.count(sym), 1, f"{sym} 應恰好出現一次")
            row = next(e for e in etfs if e["sym"] == sym)
            for key in ("sym", "name", "market", "management_fee", "custody_fee",
                        "total_fee", "fee_verified", "fee_verified_url"):
                self.assertIsNotNone(row.get(key), f"{sym}.{key} 缺必要欄位")

    def test_e_idempotent_rebuild(self):
        """測試 E：同樣輸入連續重建兩次 → 結果一致，費率/來源不逐次遺失、無重複。"""
        prev = make_u6_prev()
        ep_twse, ep_tpex = make_endpoint_rows(["0050"]), []
        first, _ = build_etfs(copy.deepcopy(ep_twse), copy.deepcopy(ep_tpex), copy.deepcopy(prev))
        second, preserved2 = build_etfs(copy.deepcopy(ep_twse), copy.deepcopy(ep_tpex), first)
        self.assertEqual(sorted(preserved2), U6)
        f_by = {e["sym"]: e for e in first}
        s_by = {e["sym"]: e for e in second}
        for sym in U6:
            a, b = f_by[sym], s_by[sym]
            for key in ("management_fee", "custody_fee", "total_fee", "fee_verified",
                        "fee_verified_url", "meta_scope"):
                self.assertEqual(a.get(key), b.get(key), f"{sym}.{key} 第二次重建不一致")
        self.assertEqual(len([e for e in second if e["sym"] in U6]), 6)


if __name__ == "__main__":
    unittest.main()

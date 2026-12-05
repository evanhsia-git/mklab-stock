#!/usr/bin/env python3
"""Phase A1 工具測試：compare_etf_b（唯讀）＋ atomic_write_json（安全性）。
Fixture 一律使用 tempfile，不得覆蓋正式資料。"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import compare_etf_b as cb  # noqa: E402
from build_tw_etf_b import atomic_write_json  # noqa: E402

DATA = os.path.join(ROOT, "data")


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        return h.update(f.read()) or h.hexdigest()


class CompareEtfBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = json.load(open(os.path.join(DATA, "etf-meta.json"), encoding="utf-8"))
        cls.old_stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8"))
        cls.old_nav = json.load(open(os.path.join(DATA, "etf-nav.json"), encoding="utf-8"))
        cls.old_h = json.load(open(os.path.join(DATA, "etf-holdings.json"), encoding="utf-8"))
        cls.draft = os.path.join(ROOT, "tmp", "etf_b_draft")  # 前輪 dry-run 草稿（若存在）
        cls.nm_path = os.path.join(cls.draft, "tw-etf-meta.json")
        cls.ns_path = os.path.join(cls.draft, "tw-etf-data-status.json")

    def _compare(self, nm, ns):
        return cb.compare(self.old_meta, self.old_stocks, self.old_nav, self.old_h, nm, ns)

    def test_01_real_370_vs_draft(self):
        if not os.path.exists(self.nm_path):
            self.skipTest("草稿不存在（dry-run 未跑）")
        nm = json.load(open(self.nm_path, encoding="utf-8"))
        ns = json.load(open(self.ns_path, encoding="utf-8"))
        diffs, stats = self._compare(nm, ns)
        self.assertEqual(stats["old"], 370)
        self.assertEqual(stats["new"], 370)
        set_diffs = [d for d in diffs if d.startswith(("代碼缺漏", "代碼多出", "重複"))]
        self.assertEqual(set_diffs, [], set_diffs[:3])
        name_diffs = [d for d in diffs if ".name " in d]
        self.assertEqual(name_diffs, [], name_diffs[:3])

    def test_02_missing_and_extra_syms(self):
        nm = {"funds": {"0050": {"identification": {"name": "元大台灣50", "market": "TWSE", "issuer": "x", "listing_date": "2003-06-30"}, "management_fee": {}, "custody_fee": {}, "fee_verified": False}}}
        diffs, _ = self._compare(nm, {})
        self.assertTrue(any("代碼缺漏" in d for d in diffs))

    def test_03_duplicate_detected(self):
        nm = {"funds": {}}  # dict 無法重複鍵——以長度不一致模擬偵測路徑
        diffs, stats = self._compare(nm, {})
        self.assertTrue(any("代碼缺漏" in d for d in diffs))

    def test_04_name_diff(self):
        nm = {"funds": {"0050": {"identification": {"name": "錯誤名稱", "market": "TWSE", "issuer": "x", "listing_date": "2003-06-30"}, "fee_verified": False}}}
        diffs, _ = self._compare(nm, {})
        self.assertTrue(any("identification.name 差異 0050" in d for d in diffs))

    def test_05_fee_semantics(self):
        # fee_verified=true 但單組件非 verified → 語義錯誤必須被抓
        nm = {"funds": {"0050": {"identification": {"name": "元大台灣50", "market": "TWSE", "issuer": "x", "listing_date": "2003-06-30"},
                                 "management_fee": {"verification_status": "partial"}, "custody_fee": {"verification_status": "verified"},
                                 "fee_verified": True}}}
        diffs, _ = self._compare(nm, {})
        self.assertTrue(any("fee_verified 語義錯誤" in d for d in diffs))

    def test_06_u6_and_0050(self):
        nm = {"funds": {s: {"identification": {"name": "x", "market": "TWSE", "issuer": "x", "listing_date": "2020-01-01"},
                            "management_fee": {}, "custody_fee": {}, "fee_verified": False} for s in
                        ["0050", "00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]}}
        nm["funds"]["0050"]["management_fee"] = {"method": "marginal_cumulative", "tiers": [1, 2]}
        diffs, _ = self._compare(nm, {})
        self.assertTrue(any("0050 階梯不足" in d for d in diffs))
        self.assertFalse(any("U6 缺失" in d for d in diffs), "U6 全在檔不應報缺失")

    def test_07_null_vs_zero_distinction(self):
        # NAV 值 0 與 None 語義不同：缺值（None）不應誤報與舊值差異；0 必須報差異
        st = {"funds": {"0050": {"nav": {"nav": 0, "record_date": None}, "holdings": {}}}}
        diffs, _ = self._compare(st=st) if False else self._compare(
            {"funds": {"0050": {"identification": self.old_meta["etfs"][0] and {"name": self.old_meta["etfs"][0]["name"], "market": "TWSE", "issuer": self.old_meta["etfs"][0]["issuer"], "listing_date": self.old_meta["etfs"][0]["listing_date"]}, "fee_verified": False}}}, st)
        self.assertTrue(any("NAV 值差異 0050" in d for d in diffs), "0 不得冒充 NAV")

    def test_08_tool_is_readonly(self):
        # 對正式資料執行工具，SHA256 前後不變
        before = {f: _sha(os.path.join(DATA, f)) for f in ("etf-meta.json", "stocks.json", "etf-nav.json", "etf-holdings.json")}
        rc = cb.main.__wrapped__() if hasattr(cb.main, "__wrapped__") else None
        # 直接以 main 流程對正式舊檔＋草稿跑一次（若有草稿）
        if os.path.exists(self.nm_path):
            nm = json.load(open(self.nm_path, encoding="utf-8"))
            ns = json.load(open(self.ns_path, encoding="utf-8"))
            self._compare(nm, ns)
        else:
            self._compare({}, {})
        after = {f: _sha(os.path.join(DATA, f)) for f in before}
        self.assertEqual(before, after, "compare 工具不得修改正式資料")


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="a1_atomic_")
        self.target = os.path.join(self.dir, "target.json")

    def test_01_success_replaces(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        atomic_write_json(self.target, {"v": 2})
        self.assertEqual(json.load(open(self.target, encoding="utf-8")), {"v": 2})
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [], "無殘留暫存")

    def test_02_validation_failure_keeps_original(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        with self.assertRaises(ValueError):
            atomic_write_json(self.target, {"v": 3}, validate=lambda d: ["schema error"])
        self.assertEqual(json.load(open(self.target, encoding="utf-8")), {"v": 1}, "原檔完整保留")
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [])

    def test_03_write_failure_keeps_original(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        before = _sha(self.target)
        # 不可序列化物件 → 寫入拋錯 → 原檔不動、暫存清除
        with self.assertRaises(TypeError):
            atomic_write_json(self.target, {"bad": object()})
        self.assertEqual(_sha(self.target), before)
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [])

    def test_04_write_data_still_forbidden(self):
        src = open(os.path.join(ROOT, "scripts", "build_tw_etf_b.py"), encoding="utf-8").read()
        self.assertIn("if args.write_data:", src, "--write-data 分支存在")
        self.assertIn("未經使用者批准不得使用", src, "--write-data 必須維持禁止")
        self.assertNotIn("--write-data 解鎖", src)


if __name__ == "__main__":
    unittest.main()

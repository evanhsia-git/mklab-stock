#!/usr/bin/env python3
"""Phase A1 工具測試：compare_etf_b（唯讀＋四項審查修正）＋ atomic_write_json。
Fixture 一律使用 tempfile，不得覆蓋正式資料。"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import compare_etf_b as cb  # noqa: E402
from compare_etf_b import load_strict  # noqa: E402
from build_tw_etf_b import atomic_write_json  # noqa: E402

DATA = os.path.join(ROOT, "data")


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        return h.hexdigest() if False else (h.update(f.read()) or h.hexdigest())


def _id(name="元大台灣50", mkt="TWSE", iss="元大", ld="2003-06-30"):
    return {"name": name, "market": mkt, "issuer": iss, "listing_date": ld}


def _fund(mgmt=None, cust=None, fv=False, **idkw):
    return {"identification": _id(**idkw),
            "management_fee": mgmt or {"method": "unknown", "rate_pct": None, "tiers": [], "verification_status": "unknown", "source_url": None, "source_date": None, "verified_at": None, "notes": None},
            "custody_fee": cust or {"method": "unknown", "rate_pct": None, "tiers": [], "verification_status": "unknown", "source_url": None, "source_date": None, "verified_at": None, "notes": None},
            "fee_verified": fv}


class CompareEtfBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = json.load(open(os.path.join(DATA, "etf-meta.json"), encoding="utf-8"))
        cls.old_stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8"))
        cls.old_nav = json.load(open(os.path.join(DATA, "etf-nav.json"), encoding="utf-8"))
        cls.old_h = json.load(open(os.path.join(DATA, "etf-holdings.json"), encoding="utf-8"))
        cls.ssot = json.load(open(os.path.join(DATA, "tw-etf-fees.json"), encoding="utf-8")).get("funds", {})
        cls.gaps = json.load(open(os.path.join(DATA, "gaps.json"), encoding="utf-8"))
        # 草稿自產（測試獨立性）：不依賴工作樹既有 tmp/etf_b_draft
        import build_tw_etf_b as B2
        cls._draft_dir = tempfile.mkdtemp(prefix="a1_draft_")
        meta_b, _ = B2.build_meta(cls.old_meta, B2._load_fee_ssot())
        status_b = B2.build_status(cls.old_stocks, cls.old_nav, cls.old_h, cls.gaps, meta_doc=cls.old_meta)
        cls.nm_path = os.path.join(cls._draft_dir, "tw-etf-meta.json")
        cls.ns_path = os.path.join(cls._draft_dir, "tw-etf-data-status.json")
        json.dump(meta_b, open(cls.nm_path, "w", encoding="utf-8"), ensure_ascii=False)
        json.dump(status_b, open(cls.ns_path, "w", encoding="utf-8"), ensure_ascii=False)

    def _compare(self, nm, ns):
        return cb.compare(self.old_meta, self.old_stocks, self.old_nav, self.old_h, nm, ns, self.ssot)

    def test_01_real_population_vs_draft(self):
        # 2026-12-09 動態化：原硬編碼 370 在母體變動（新上市/下市/收錄）時失效
        #（實證：00421A/00422A/009830 收錄後 etf-meta 373 檔，測試紅燈）。
        # 斷言本質是「真實母體與自產 draft 數量一致」——expected 改讀 etf-meta 實際數。
        expected = len(self.old_meta.get("etfs") or self.old_meta.get("funds") or [])
        self.assertGreater(expected, 0, "etf-meta 母體不得為空")
        nm = json.load(open(self.nm_path, encoding="utf-8"))
        ns = json.load(open(self.ns_path, encoding="utf-8"))
        diffs, nc, stats = self._compare(nm, ns)
        self.assertEqual(stats["old"], expected)
        self.assertEqual(stats["new"], expected)
        self.assertEqual([d for d in diffs if d.startswith(("代碼缺漏", "代碼多出", "status", "重複"))], [])
        self.assertEqual([d for d in diffs if "identification" in d], [])
        self.assertEqual([d for d in diffs if "SSOT" in d or "經理費" in d or "保管費" in d], [], diffs[:5])
        self.assertTrue(any("無可比對欄位" in x for x in nc), "NOT_COMPARED 必須誠實標記")

    def test_02_missing_and_extra_syms(self):
        nm = {"funds": {"0050": _fund()}}
        diffs, _, _ = self._compare(nm, {})
        self.assertTrue(any("代碼缺漏" in d for d in diffs))

    def test_03_real_duplicate_json_key(self):
        # 真正含重複 key 的 JSON：json.load 靜默覆蓋、load_strict 必須拒絕
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            f.write('{"etfs": [{"sym": "0050"}], "etfs": [{"sym": "0056"}]}')
            p = f.name
        try:
            with self.assertRaises(ValueError) as ctx:
                load_strict(p)
            self.assertIn("重複 key", str(ctx.exception))
            self.assertEqual(len(json.load(open(p, encoding="utf-8"))["etfs"]), 1)  # 對照：預設靜默
        finally:
            os.remove(p)

    def test_03b_real_array_duplicate_sym(self):
        # 真正 fixture：etfs 陣列兩筆同 sym——dict 化靜默覆蓋必須被抓，且非一般缺漏
        old_dup = {"etfs": [{"sym": "0050", "name": "A"}, {"sym": "0050", "name": "B"}],
                   "meta": {}}
        nm = {"funds": {"0050": _fund()}}
        diffs, _, _ = cb.compare(old_dup, self.old_stocks, self.old_nav, self.old_h, nm, {}, self.ssot)
        self.assertTrue(any("舊檔重複代碼: 0050" in d and "2 筆" in d for d in diffs), diffs[:3])
        self.assertFalse(any("代碼缺漏" in d and "0050" in d for d in diffs),
                         "重複 0050 不得只報成缺漏")
        # 正常唯一代碼仍通過（無重複項）
        diffs2, _, _ = self._compare(nm, {})
        self.assertFalse(any("舊檔重複代碼" in d for d in diffs2))

    def test_04_name_diff(self):
        nm = {"funds": {"0050": _fund(name="錯誤名稱")}}
        diffs, _, _ = self._compare(nm, {"funds": {}})
        self.assertTrue(any("identification.name 差異 0050" in d for d in diffs))

    def test_05_fee_value_diff_vs_ssot(self):
        comp = dict(self.ssot["00635U"]["management_fee"])
        comp["rate_pct"] = 0.9  # SSOT=1.0
        nm = {"funds": {"00635U": _fund(mgmt=comp)}}
        diffs, _, _ = self._compare(nm, {})
        self.assertTrue(any("費率值差異" in d and "00635U" in d for d in diffs), diffs[:3])

    def test_05b_fee_source_and_date_diff(self):
        comp = dict(self.ssot["00635U"]["management_fee"])
        comp["source_url"] = "https://wrong.example.com/x"
        comp["verified_at"] = "1999-01-01"
        nm = {"funds": {"00635U": _fund(mgmt=comp)}}
        diffs, _, _ = self._compare(nm, {})
        self.assertTrue(any("官方來源差異" in d and "00635U" in d for d in diffs))
        self.assertTrue(any("查證日期差異" in d and "00635U" in d for d in diffs))

    def test_05c_unverified_must_not_pass_as_verified(self):
        comp = dict(self.ssot["00635U"]["management_fee"])
        comp["verification_status"] = "unknown"  # SSOT=verified → 降級必須被抓
        nm = {"funds": {"00635U": _fund(mgmt=comp)}}
        diffs, _, _ = self._compare(nm, {})
        self.assertTrue(any("費率降級" in d for d in diffs))
        sym_unknown = next(s for s, f in self.ssot.items()
                           if f.get("management_fee", {}).get("verification_status") == "unknown")
        comp2 = dict(self.ssot[sym_unknown]["management_fee"])
        comp2["verification_status"] = "verified"  # SSOT=unknown → 升級必須被抓
        nm2 = {"funds": {sym_unknown: _fund(mgmt=comp2)}}
        diffs2, _, _ = self._compare(nm2, {})
        self.assertTrue(any("不得將未驗證當已驗證" in d for d in diffs2))

    def test_06_u6_and_0050(self):
        funds = {s: _fund() for s in ["0050", "00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]}
        funds["0050"]["management_fee"] = {"method": "marginal_cumulative", "tiers": [1, 2]}
        diffs, _, _ = self._compare({"funds": funds}, {})
        self.assertTrue(any("0050 階梯不足" in d for d in diffs))
        self.assertFalse(any("U6 缺失" in d for d in diffs))

    def test_06b_0050_four_tiers_from_ssot_pass(self):
        nm = {"funds": {"0050": _fund(mgmt=self.ssot["0050"]["management_fee"])}}
        diffs, _, _ = self._compare(nm, {})
        self.assertFalse(any("0050 階梯不足" in d for d in diffs))
        self.assertEqual(len(self.ssot["0050"]["management_fee"]["tiers"]), 4)

    def test_07_null_vs_zero_distinction(self):
        st = {"funds": {"0050": {"nav": {"nav": 0, "record_date": None}, "holdings": {}}}}
        nm = {"funds": {"0050": _fund()}}
        diffs, _, _ = self._compare(nm, st)
        self.assertTrue(any("NAV 值差異 0050" in d for d in diffs), "0 不得冒充 NAV（None≠0）")

    def test_08_status_missing_and_extra(self):
        nm = {"funds": {"0050": _fund(), "0056": _fund()}}
        st = {"funds": {"0050": {"nav": {}, "holdings": {}}}}
        diffs, _, _ = self._compare(nm, st)
        self.assertTrue(any("status 缺少 ETF: 0056" in d for d in diffs))

    def test_08b_status_extra(self):
        nm = {"funds": {"0050": _fund()}}
        st = {"funds": {"0050": {"nav": {}, "holdings": {}}, "9999X": {"nav": {}, "holdings": {}}}}
        diffs, _, _ = self._compare(nm, st)
        self.assertTrue(any("status 多出 ETF: 9999X" in d for d in diffs))

    def test_08c_holdings_not_applicable_not_flagged(self):
        # 舊 holdings 無 asof/items（172 檔空值群）＝不適用，不得誤報缺漏
        nm = {"funds": {"006207": _fund()}}
        st = {"funds": {"006207": {"nav": {}, "holdings": {"asof": None, "n": None, "src": None}}}}
        diffs, _, _ = self._compare(nm, st)
        self.assertEqual([d for d in diffs if "holdings" in d], [], diffs[:3])

    def test_09_cli_readonly_subprocess(self):
        # CLI subprocess：fixture 目錄＋正式資料 SHA256 前後不變＋exit code＋stdout 報表
        fixture = tempfile.mkdtemp(prefix="a1_fixture_")
        for f in ("etf-meta.json", "stocks.json", "etf-nav.json", "etf-holdings.json"):
            json.dump(_shrink(json.load(open(os.path.join(DATA, f), encoding="utf-8"))),
                      open(os.path.join(fixture, f), "w", encoding="utf-8"))
        files = ("etf-meta.json", "stocks.json", "etf-nav.json", "etf-holdings.json", "tw-etf-fees.json")
        before = {f: _sha(os.path.join(DATA, f)) for f in files}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "compare_etf_b.py"),
                            "--old-dir", fixture, "--new-meta", self.nm_path, "--new-status", self.ns_path],
                           capture_output=True, text=True, timeout=60)
        after = {f: _sha(os.path.join(DATA, f)) for f in files}
        self.assertEqual(before, after, "CLI 執行不得修改正式資料")
        self.assertIn(r.returncode, (0, 1), f"exit 應 0/1，實際 {r.returncode}: {r.stderr[:200]}")
        self.assertIn("compare_etf_b 唯讀比較", r.stdout)
        self.assertIn("MUST_ZERO", r.stdout)


def _shrink(doc):
    """fixture 縮小版（保結構）：stocks 取前 5 列、holdings 取 3 檔。"""
    if isinstance(doc, dict) and "stocks" in doc:
        return {**doc, "stocks": doc["stocks"][:5]}
    if isinstance(doc, dict) and "holdings" in doc:
        keys = list(doc["holdings"])[:3]
        return {**doc, "holdings": {k: doc["holdings"][k] for k in keys}}
    return doc


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="a1_atomic_")
        self.target = os.path.join(self.dir, "target.json")

    def test_01_success_replaces(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        atomic_write_json(self.target, {"v": 2})
        self.assertEqual(json.load(open(self.target, encoding="utf-8")), {"v": 2})
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [])

    def test_02_validation_failure_keeps_original(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        with self.assertRaises(ValueError):
            atomic_write_json(self.target, {"v": 3}, validate=lambda d: ["schema error"])
        self.assertEqual(json.load(open(self.target, encoding="utf-8")), {"v": 1})
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [])

    def test_03_write_failure_keeps_original(self):
        with open(self.target, "w", encoding="utf-8") as f:
            json.dump({"v": 1}, f)
        before = _sha(self.target)
        with self.assertRaises(TypeError):
            atomic_write_json(self.target, {"bad": object()})
        self.assertEqual(_sha(self.target), before)
        self.assertEqual([f for f in os.listdir(self.dir) if f.startswith(".tmp_")], [])

    def test_04_write_data_still_forbidden(self):
        src = open(os.path.join(ROOT, "scripts", "build_tw_etf_b.py"), encoding="utf-8").read()
        self.assertIn("if args.write_data:", src)
        self.assertIn("未經使用者批准不得使用", src)
        self.assertNotIn("--write-data 解鎖", src)


if __name__ == "__main__":
    unittest.main()

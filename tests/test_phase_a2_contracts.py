#!/usr/bin/env python3
"""Phase A2 測試：12 項 QA Contracts＋safe_publish 八步（雙檔一致性/回復/失敗保護）。
全部使用 tempfile fixture，不得覆蓋正式資料。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import build_pages as pages_builder  # noqa: E402
import build_tw_etf_b as B  # noqa: E402
import schema_validator as sv  # noqa: E402
import compare_etf_b as cb  # noqa: E402

DATA = os.path.join(ROOT, "data")


def _load_real(name):
    return json.load(open(os.path.join(DATA, name), encoding="utf-8"))


def _nav_for_meta(meta_doc, nav_doc):
    """測試基準資料固定在同一 ETF 母體快照；孤兒 NAV 另由專項測試驗證。"""
    allowed = {e.get("sym") for e in meta_doc.get("etfs", []) if e.get("sym")}
    doc = json.loads(json.dumps(nav_doc))
    doc["navs"] = {sym: row for sym, row in (doc.get("navs") or {}).items()
                   if sym in allowed}
    return doc


class BuildAuditStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.temp.name, "data")
        os.makedirs(self.data)
        self.now = datetime.fromisoformat("2026-12-14T21:00:00+08:00")
        self.gaps = {
            "generated_at": "2026-12-14T12:27:01+08:00",
            "audit_cutoff": "2026-12-10",
            "gaps": [
                {"status": "open"}, {"status": "pending_verification"},
                {"status": "pending_verification"}, {"status": "resolved"},
            ],
        }
        self.coverage = {
            "audited_at": "2026-12-14T12:27:01+08:00",
            "audit_cutoff": "2026-12-10",
            "coverage": [{"dataset": "fixture"}],
        }

    def tearDown(self):
        self.temp.cleanup()

    def _write(self):
        with open(os.path.join(self.data, "gaps.json"), "w", encoding="utf-8") as f:
            json.dump(self.gaps, f)
        with open(os.path.join(self.data, "coverage.json"), "w", encoding="utf-8") as f:
            json.dump(self.coverage, f)

    def test_attention_keeps_open_and_pending_separate(self):
        self._write()
        result = pages_builder.build_audit_status(Path(self.data), self.now)
        self.assertEqual(result["status"], "attention")
        self.assertEqual((result["open"], result["pending_verification"], result["resolved"]), (1, 2, 1))
        self.assertEqual(result["total"], 4)

    def test_empty_valid_audit_is_clear_not_unknown(self):
        self.gaps["gaps"] = []
        self._write()
        result = pages_builder.build_audit_status(Path(self.data), self.now)
        self.assertEqual(result["status"], "clear")
        self.assertEqual(result["total"], 0)

    def test_old_audit_is_stale(self):
        self.gaps["generated_at"] = "2026-12-01T12:00:00+08:00"
        self.gaps["audit_cutoff"] = "2026-12-01"
        self.coverage["audited_at"] = "2026-12-01T12:00:00+08:00"
        self.coverage["audit_cutoff"] = "2026-12-01"
        self._write()
        self.assertEqual(pages_builder.build_audit_status(Path(self.data), self.now)["status"], "stale")

    def test_malformed_or_mismatched_audit_is_unknown(self):
        self._write()
        self.coverage["audit_cutoff"] = "2026-12-09"
        self._write()
        self.assertEqual(pages_builder.build_audit_status(Path(self.data), self.now)["status"], "unknown")
        with open(os.path.join(self.data, "gaps.json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        self.assertEqual(pages_builder.build_audit_status(Path(self.data), self.now)["status"], "unknown")

    def test_deferred_gap_status_is_counted_and_keeps_attention(self):
        self.gaps["gaps"] = [{ "status": "deferred" }, { "status": "resolved" }]
        self._write()
        result = pages_builder.build_audit_status(Path(self.data), self.now)
        self.assertEqual(result["status"], "attention")
        self.assertEqual(result["deferred"], 1)
        self.assertEqual(result["resolved"], 1)
        self.assertEqual(result["total"], 2)

    def test_unknown_gap_status_fails_closed(self):
        self.gaps["gaps"] = [{"status": "maybe"}]
        self._write()
        self.assertEqual(pages_builder.build_audit_status(Path(self.data), self.now)["status"], "unknown")


class ContractsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = _load_real("etf-meta.json")
        cls.old_stocks = _load_real("stocks.json")
        cls.old_nav = _nav_for_meta(cls.old_meta, _load_real("etf-nav.json"))
        cls.old_h = _load_real("etf-holdings.json")
        cls.gaps = _load_real("gaps.json")
        cls.ssot = B._load_fee_ssot()
        cls.meta, _ = B.build_meta(cls.old_meta, cls.ssot)
        cls.status = B.build_status(cls.old_stocks, cls.old_nav, cls.old_h, cls.gaps, meta_doc=cls.old_meta)

    def test_01a_orphan_nav_not_in_status(self):
        """母體外 NAV 代號不得污染 status（2026-12-10 Ivan：daily-update #387/#388）。

        新上市 ETF：etf-nav.json 先收到（NAV 班），etf-meta.json 母體未收錄——
        build_status 原實作以 set 聯集把 NAV 代號直接併入 status.funds（375≠373），
        炸 TW_B_SET_CONSISTENCY。修正後：meta.funds 為唯一母體，孤兒記錄在
        status.orphan_sources.syms 供追蹤，新 ETF 須先進 meta 才進正式 status。

        使用不存在於 etf-meta.json 的虛擬代號，避免與已登錄代號衝突。
        """
        import copy
        m = copy.deepcopy(self.meta)
        # 在 NAV 文件中加入母體外代號（模擬 NAV 班先收到新上市 ETF）
        # 使用不在 etf-meta.json 的虛擬代號，避免與已登錄代號衝突
        nav_doc = copy.deepcopy(self.old_nav)
        nav_doc.setdefault("navs", {})["99999Z"] = {"nav": 10.0, "record_date": "2026-12-09", "source": "TWSE"}
        nav_doc["navs"]["99999Y"] = {"nav": 10.0, "record_date": "2026-12-09", "source": "TWSE"}
        st = B.build_status(self.old_stocks, nav_doc, self.old_h, self.gaps, meta_doc=self.old_meta)
        # ① 孤兒不得進正式 funds
        self.assertNotIn("99999Z", st["funds"])
        self.assertNotIn("99999Y", st["funds"])
        # ② 孤兒必須留下可追蹤診斷
        self.assertIn("99999Z", (st.get("orphan_sources") or {}).get("syms", []))
        self.assertIn("99999Y", (st.get("orphan_sources") or {}).get("syms", []))
        # ③ 母體集合不變（TW_B_SET_CONSISTENCY 不會被污染炸掉）
        self.assertEqual(set(st["funds"]), set(m["funds"]))
        # ④ contracts 對含孤兒 NAV 的輸入應全過（正式 status 未被污染）
        f = B.qa_contract_failures(m, st, self.old_meta, nav_doc, self.old_h, self.ssot)
        self.assertEqual(f, [])

    def test_01_clean_docs_pass_all_contracts(self):
        self.assertEqual(B.qa_contract_failures(self.meta, self.status, self.old_meta,
                                                self.old_nav, self.old_h, self.ssot), [])

    def test_02_u6_missing(self):
        m = json.loads(json.dumps(self.meta))
        m["funds"].pop("00635U")
        f = B.qa_contract_failures(m, self.status, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_U6_PRESENT" in x for x in f))

    def test_03_0050_tiers(self):
        m = json.loads(json.dumps(self.meta))
        m["funds"]["0050"]["management_fee"]["tiers"] = m["funds"]["0050"]["management_fee"]["tiers"][:2]
        f = B.qa_contract_failures(m, self.status, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_0050_TIERS" in x for x in f))

    def test_04_fee_evidence_missing_date(self):
        m = json.loads(json.dumps(self.meta))
        m["funds"]["00635U"]["management_fee"]["verified_at"] = None
        f = B.qa_contract_failures(m, self.status, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_FEE_EVIDENCE" in x for x in f))

    def test_05_fee_semantics(self):
        m = json.loads(json.dumps(self.meta))
        m["funds"]["0050"]["fee_verified"] = True
        m["funds"]["0050"]["management_fee"]["verification_status"] = "partial"
        f = B.qa_contract_failures(m, self.status, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_FEE_SEMANTICS" in x for x in f))

    def test_06_no_zero_fill(self):
        s = json.loads(json.dumps(self.status))
        s["funds"]["0050"]["nav"]["nav"] = 0
        f = B.qa_contract_failures(self.meta, s, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_NO_ZERO_FILL" in x and "0050" in x for x in f))

    def test_07_holdings_na_group_protected(self):
        # 172 檔空值群（舊無 asof）不得被標記有資料
        old_h = json.loads(json.dumps(self.old_h))
        old_h["holdings"]["006207"] = {"asof": "", "n": None, "src": "CMONEY", "items": []}
        s = json.loads(json.dumps(self.status))
        s["funds"]["006207"]["holdings"] = {"asof": "2026-12-05", "n": 50, "src": "CMONEY", "complete": True}
        f = B.qa_contract_failures(self.meta, s, self.old_meta, self.old_nav, old_h, self.ssot)
        self.assertTrue(any("TW_B_HOLDINGS_NA" in x and "006207" in x for x in f))
        # 正常（asof=None/complete 非 true）不誤報
        s2 = json.loads(json.dumps(self.status))
        s2["funds"]["006207"]["holdings"] = {"asof": None, "n": None, "src": None, "complete": False}
        self.assertEqual([x for x in B.qa_contract_failures(self.meta, s2, self.old_meta, self.old_nav, old_h, self.ssot)
                          if "HOLDINGS_NA" in x], [])

    def test_08_set_consistency(self):
        s = json.loads(json.dumps(self.status))
        s["funds"].pop("0050")
        f = B.qa_contract_failures(self.meta, s, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_SET_CONSISTENCY" in x for x in f))

    def test_09_orphan_nav_is_isolated_and_diagnosable(self):
        """母體外 NAV 不污染正式 funds，但必須保留診斷；正式集合合約仍通過。"""
        nav = json.loads(json.dumps(self.old_nav))
        nav["navs"]["ORPHAN_TEST_99999Z"] = {"nav": 10.0, "record_date": "2026-12-10"}
        status = B.build_status(self.old_stocks, nav, self.old_h,
                                self.gaps, meta_doc=self.old_meta)
        self.assertNotIn("ORPHAN_TEST_99999Z", status["funds"])
        self.assertIn("ORPHAN_TEST_99999Z", (status.get("orphan_sources") or {}).get("syms", []))
        failures = B.qa_contract_failures(self.meta, status, self.old_meta,
                                          nav, self.old_h, self.ssot)
        self.assertEqual(failures, [], "母體外 NAV 應隔離，不應污染正式母體合約")


class SafePublishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = _load_real("etf-meta.json")
        cls.old_stocks = _load_real("stocks.json")
        cls.old_h = _load_real("etf-holdings.json")
        cls.old_nav = _nav_for_meta(cls.old_meta, _load_real("etf-nav.json"))

    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="a2_out_")
        self.src = tempfile.mkdtemp(prefix="a2_src_")
        for f in ("etf-meta.json", "stocks.json", "etf-nav.json", "etf-holdings.json", "gaps.json"):
            doc = _load_real(f)
            if f == "etf-nav.json":
                doc = _nav_for_meta(_load_real("etf-meta.json"), doc)
            json.dump(doc, open(os.path.join(self.src, f), "w", encoding="utf-8"))
        self.ssot_path = os.path.join(DATA, "tw-etf-fees.json")

    def _sp(self, **kw):
        return B.safe_publish(old_dir=self.src, ssot_path=self.ssot_path, out_dir=self.out, **kw)

    def test_01_dual_publish_success_and_post_check(self):
        rep = self._sp()
        self.assertTrue(rep["ok"])
        m = json.load(open(os.path.join(self.out, "tw-etf-meta.json"), encoding="utf-8"))
        s = json.load(open(os.path.join(self.out, "tw-etf-data-status.json"), encoding="utf-8"))
        expected_syms = {e["sym"] for e in self.old_meta["etfs"]}
        self.assertEqual(set(m["funds"]), expected_syms)
        self.assertEqual(set(s["funds"]), expected_syms)
        self.assertEqual(len(m["funds"]["0050"]["management_fee"]["tiers"]), 4)

    def _sha(self, p):
        import hashlib
        return hashlib.sha256(open(p, "rb").read()).hexdigest()

    def _valid_prior(self):
        """產生符合 Schema 的有效舊版兩檔（首次成功發布的產物），回傳 (sha_m, sha_s)。"""
        rep = self._sp()
        self.assertTrue(rep["ok"])
        mp, sp = (os.path.join(self.out, f) for f in ("tw-etf-meta.json", "tw-etf-data-status.json"))
        return self._sha(mp), self._sha(sp)

    def test_02_second_file_fail_restores_both_nonexistent(self):
        # 原始兩檔均不存在：第二檔發布失敗 → 兩檔恢復「不存在」
        real = B.atomic_write_json
        def flaky(path, doc, validate=None):
            if path.endswith("tw-etf-data-status.json"):
                raise OSError("模擬磁碟寫入失敗")
            return real(path, doc, validate=validate)
        B.atomic_write_json = flaky
        try:
            with self.assertRaises(SystemExit):
                self._sp()
        finally:
            B.atomic_write_json = real
        for f in ("tw-etf-meta.json", "tw-etf-data-status.json"):
            self.assertFalse(os.path.exists(os.path.join(self.out, f)), f"{f} 須恢復不存在")

    def test_03_second_file_fail_restores_valid_prior_bytes(self):
        # 原始兩檔為符合 Schema 的有效舊版：第二檔失敗 → 兩檔恢復原始 bytes（SHA 一致）＋Schema 通過
        sha_m, sha_s = self._valid_prior()
        mp, sp = (os.path.join(self.out, f) for f in ("tw-etf-meta.json", "tw-etf-data-status.json"))
        real = B.atomic_write_json
        def flaky(path, doc, validate=None):
            if path.endswith("tw-etf-data-status.json"):
                raise OSError("模擬第二檔失敗")
            return real(path, doc, validate=validate)
        B.atomic_write_json = flaky
        try:
            with self.assertRaises(SystemExit):
                self._sp()
        finally:
            B.atomic_write_json = real
        self.assertTrue(os.path.exists(mp) and os.path.exists(sp))
        self.assertEqual(self._sha(mp), sha_m, "meta 須恢復原始 bytes")
        self.assertEqual(self._sha(sp), sha_s, "status 須恢復原始 bytes")
        self.assertEqual(B.validate_doc(json.load(open(mp, encoding="utf-8"))), [])
        self.assertEqual(B.validate_doc(json.load(open(sp, encoding="utf-8"))), [])

    def test_07_post_validate_meta_fail_restores_both(self):
        # 兩檔發布成功、第一檔寫後驗證失敗（mock 重讀內容不符）→ 兩檔完整回復
        sha_m, sha_s = self._valid_prior()
        mp, sp = (os.path.join(self.out, f) for f in ("tw-etf-meta.json", "tw-etf-data-status.json"))
        real = B._load
        calls = {"n": 0}
        def flaky_load(path):
            calls["n"] += 1
            doc = real(path)
            if calls["n"] == 1:  # 第一次＝meta 重讀 → 給不一致內容
                doc = dict(doc)
                doc["funds"] = dict(doc["funds"])
                doc["funds"]["0050"] = dict(doc["funds"]["0050"])
                doc["funds"]["0050"]["identification"] = dict(doc["funds"]["0050"]["identification"])
                doc["funds"]["0050"]["identification"]["name"] = "被竄改"
            return doc
        B._load = flaky_load
        try:
            with self.assertRaises(SystemExit):
                self._sp()
        finally:
            B._load = real
        self.assertEqual(self._sha(mp), sha_m)
        self.assertEqual(self._sha(sp), sha_s)

    def test_08_post_validate_status_fail_restores_both(self):
        # 兩檔發布成功、第二檔寫後驗證失敗 → 兩檔完整回復
        sha_m, sha_s = self._valid_prior()
        mp, sp = (os.path.join(self.out, f) for f in ("tw-etf-meta.json", "tw-etf-data-status.json"))
        real = B._load
        calls = {"n": 0}
        def flaky_load(path):
            calls["n"] += 1
            doc = real(path)
            if calls["n"] == 2:  # 第二次＝status 重讀 → 內容不一致
                doc = dict(doc)
                doc["generated_at"] = "1999-01-01"
            return doc
        B._load = flaky_load
        try:
            with self.assertRaises(SystemExit):
                self._sp()
        finally:
            B._load = real
        self.assertEqual(self._sha(mp), sha_m)
        self.assertEqual(self._sha(sp), sha_s)

    def test_09_restore_meta_fail_hard_error(self):
        # 既有有效舊版＋發布第二檔失敗＋回復第一檔失敗（_atomic_bytes 拋錯）→「回復程序失敗」非零退出
        self._valid_prior()  # 確保兩檔存在（回復走 _atomic_bytes 路徑）
        real_w, real_r = B.atomic_write_json, B._atomic_bytes
        def fail_write(path, doc, validate=None):
            if path.endswith("tw-etf-data-status.json"):
                raise OSError("模擬第二檔發布失敗")
            return real_w(path, doc, validate=validate)
        def bad_restore(path, data):
            if path.endswith("tw-etf-meta.json"):
                raise OSError("模擬回復第一檔失敗")
            return real_r(path, data)
        B.atomic_write_json, B._atomic_bytes = fail_write, bad_restore
        try:
            with self.assertRaises(SystemExit) as ctx:
                self._sp()
        finally:
            B.atomic_write_json, B._atomic_bytes = real_w, real_r
        self.assertIn("回復程序失敗", str(ctx.exception))
        self.assertIn("禁止", str(ctx.exception))

    def test_10_restore_status_fail_hard_error(self):
        # 既有有效舊版＋發布第二檔失敗＋回復第二檔失敗 →「回復程序失敗」非零退出
        self._valid_prior()
        real_w, real_r = B.atomic_write_json, B._atomic_bytes
        def fail_write(path, doc, validate=None):
            if path.endswith("tw-etf-data-status.json"):
                raise OSError("模擬第二檔發布失敗")
            return real_w(path, doc, validate=validate)
        def bad_restore(path, data):
            if path.endswith("tw-etf-data-status.json"):
                raise OSError("模擬回復第二檔失敗")
            return real_r(path, data)
        B.atomic_write_json, B._atomic_bytes = fail_write, bad_restore
        try:
            with self.assertRaises(SystemExit) as ctx:
                self._sp()
        finally:
            B.atomic_write_json, B._atomic_bytes = real_w, real_r
        self.assertIn("回復程序失敗", str(ctx.exception))

    def test_04_mustzero_nonzero_aborts_before_write(self):
        # MUST_ZERO 閘：mock compare 回報差異 → ⑤中止，零寫入
        real = cb.compare
        def dirty(*a, **kw):
            return ["NAV 值差異 0050: 舊=22.76 新=999.99"], [], {"old": 370, "new": 370,
                                                              "status": 370, "set_old_vs_new": 370,
                                                              "must_zero_diffs": 1, "nav_covered": 369}
        cb.compare = dirty
        try:
            with self.assertRaises(SystemExit) as ctx:
                self._sp()
        finally:
            cb.compare = real
        self.assertIn("MUST_ZERO", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.out, "tw-etf-meta.json")), "寫入前中止")

    def test_05_schema_fail_aborts_before_write(self):
        # 非法 sym（propertyNames 拒絕）→ ②Schema 失敗 → 寫入前中止
        m = json.loads(json.dumps(self.old_meta))
        m["etfs"][0]["sym"] = "BAD!"
        json.dump(m, open(os.path.join(self.src, "etf-meta.json"), "w", encoding="utf-8"))
        with self.assertRaises(SystemExit) as ctx:
            self._sp()
        self.assertIn("②Schema", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.out, "tw-etf-meta.json")))

    def test_11_dup_key_sources_rejected(self):
        # DUP_KEY：各來源檔重複 key → 解析層立即拒絕（含路徑），未進入寫入階段
        def poison(fname, text):
            open(os.path.join(self.src, fname), "w", encoding="utf-8").write(text)
        # 舊 etf-meta：etf 內重複 key（含重複 sym 語義）
        poison("etf-meta.json", '{"etfs":[{"sym":"0050","name":"A","sym":"0056"}],"meta":{}}')
        with self.assertRaises(ValueError) as cm:
            self._sp()
        self.assertIn("etf-meta.json", str(cm.exception))
        self.assertIn("重複 key", str(cm.exception))
        # stocks / nav / holdings / gaps
        for fn, text in (("stocks.json", '{"stocks":[],"stocks":[]}'),
                         ("etf-nav.json", '{"navs":{},"navs":{}}'),
                         ("etf-holdings.json", '{"holdings":{"0050":{"asof":null,"asof":"x"}}}'),
                         ("gaps.json", '{"gaps":[],"gaps":[]}')):
            self.setUp()  # 重置 fixture
            poison(fn, text)
            with self.assertRaises(ValueError) as cm2:
                self._sp()
            self.assertIn(fn, str(cm2.exception))
        # tw-etf-fees（SSOT）重複 key
        self.setUp()
        bad_ssot = os.path.join(self.src, "bad-fees.json")
        open(bad_ssot, "w", encoding="utf-8").write('{"funds":{"0050":{},"0050":{}}}')
        with self.assertRaises(ValueError) as cm3:
            B.safe_publish(old_dir=self.src, ssot_path=bad_ssot, out_dir=self.out)
        self.assertIn("重複 key", str(cm3.exception))
        # 巢狀 object 重複 key
        self.setUp()
        poison("etf-nav.json", '{"navs":{"0050":{"nav":1,"nav":2}}}')
        with self.assertRaises(ValueError):
            self._sp()
        # 全程未進入寫入階段：正式輸出不應存在
        for f in ("tw-etf-meta.json", "tw-etf-data-status.json"):
            self.assertFalse(os.path.exists(os.path.join(self.out, f)))

    def test_13_new_prelisting_etf_dynamic_universe_safe_publish(self):
        # 模擬尚未上市的新 ETF；測試代碼必須避開正式資料中的既有代碼。
        meta_path = os.path.join(self.src, "etf-meta.json")
        source = json.load(open(meta_path, encoding="utf-8"))
        existing = {item.get("sym") for item in source.get("etfs", [])}
        test_sym = next(
            (f"{number:05d}Z" for number in range(99999, 89999, -1)
             if f"{number:05d}Z" not in existing),
            None,
        )
        self.assertIsNotNone(test_sym, "找不到不與正式 ETF 母體衝突的測試代碼")
        source["etfs"].append({
            "sym": test_sym, "name": "測試用未上市 ETF", "market": "TWSE",
            "listing_date": "2099-12-31",
            "issuer": "測試用投信",
        })
        json.dump(source, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False)
        rep = self._sp()
        self.assertTrue(rep["ok"], rep)
        m = json.load(open(os.path.join(self.out, "tw-etf-meta.json"), encoding="utf-8"))
        s = json.load(open(os.path.join(self.out, "tw-etf-data-status.json"), encoding="utf-8"))
        self.assertIn(test_sym, m["funds"])
        self.assertIn(test_sym, s["funds"])
        self.assertEqual(s["funds"][test_sym]["quality_grade"], "unknown")
        self.assertIsNone(s["funds"][test_sym]["nav"]["nav"])
        self.assertEqual(set(m["funds"]), set(s["funds"]))

    def test_12_dup_key_normal_json_ok(self):
        # 正常 JSON（含巢狀）不受影響：嚴格解析＝標準解析結果
        d = B._j(os.path.join(DATA, "etf-meta.json"))
        self.assertEqual(d["etfs"][0]["sym"], "00400A")
        self.assertEqual(len(d["etfs"]), len({e["sym"] for e in d["etfs"]}),
                         "ETF metadata 代碼不得重複；數量採動態母體")
        self.assertIn("funds", B._load(os.path.join(DATA, "tw-etf-fees.json")))

    def test_06_no_unauthorized_write_data(self):
        src = open(os.path.join(ROOT, "scripts", "build_tw_etf_b.py"), encoding="utf-8").read()
        self.assertIn("if args.write_data:", src)
        self.assertIn("未經使用者批准不得使用", src)


class SchemaContractAlignmentTests(unittest.TestCase):
    """Schema 契約對齊：stocks 與 ETF metadata 使用專屬 Schema；
    尚無契約的資料集明確標 NO_SCHEMA（SKIPPED），不得美化為 PASS／不得靜默。
    全部以正式資料唯讀驗證＋fixture 注入異常，不覆蓋任何正式檔案。"""

    @classmethod
    def setUpClass(cls):
        import mklab_db_quality as q
        cls.q = q
        cls.sv = B.sv
        cls.master = json.load(open(os.path.join(DATA, "schema", "master.schema.json"),
                                    encoding="utf-8"))
        cls.stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8"))
        cls.etf_meta = json.load(open(os.path.join(DATA, "etf-meta.json"), encoding="utf-8"))

    def _validate(self, doc):
        return self.sv.validate(doc, self.master)

    def test_01_real_stocks_pass(self):
        errs = self._validate(self.stocks)
        self.assertEqual(errs, [], f"正式 stocks.json 應 0 錯（實得 {errs[:3]}）")

    def test_02_missing_required_sym_fails(self):
        doc = json.loads(json.dumps(self.stocks))
        doc["stocks"][0].pop("sym", None)
        errs = self._validate(doc)
        self.assertTrue(any("sym" in e for e in errs), "缺 sym 必須被正確辨識")

    def test_03_wrong_type_price_fails(self):
        doc = json.loads(json.dumps(self.stocks))
        doc["stocks"][0]["price"] = "123.4"  # 字串型價格（qa_gate 舊缺口）
        errs = self._validate(doc)
        self.assertTrue(any("price" in e for e in errs), "字串型價格必須 FAIL（型別把關）")

    def test_04_null_price_allowed(self):
        doc = json.loads(json.dumps(self.stocks))
        doc["stocks"][0]["price"] = None  # 停牌／無成交語義
        self.assertEqual(self._validate(doc), [], "null 價格屬合法語義，不得誤判")

    def test_04a_unverified_security_type_allowed(self):
        """security_type='unverified'（新掛牌 ETF 待人工確認，fetch_data.py 既有設計）
        必須合法通過 schema——正式 stocks.json 的 00425A 即此值（PR #107 契約對齊）。"""
        doc = json.loads(json.dumps(self.stocks))
        doc["stocks"][0]["security_type"] = "unverified"
        self.assertEqual(self._validate(doc), [],
                         "'unverified' 是系統設計的合法暫存分類，不得誤判")

    def test_04b_illegal_security_type_still_rejected(self):
        """enum 修正只納入 'unverified'——其他非法值仍必須拒絕（不得放寬）。"""
        doc = json.loads(json.dumps(self.stocks))
        for bad in ("hacked", "verified", "equity", "ACTIVE_ETF"):
            doc["stocks"][0]["security_type"] = bad
            errs = self._validate(doc)
            self.assertTrue(any("security_type" in e for e in errs),
                            f"非法值 {bad!r} 必須被拒絕")

    def test_05_missing_schema_file_is_unverified_not_silent(self):
        """schema 檔缺失 → load_schema raise → UNVERIFIED『執行失敗』（明確回報，不可靜默略過）。"""
        import types
        doc_cache = {"stocks.json": self.stocks}
        real_sv = sys.modules.get("schema_validator")

        def _boom(name):
            raise FileNotFoundError(name)

        fake = types.ModuleType("schema_validator")
        fake.load_schema = _boom
        fake.validate = lambda *a, **k: []
        sys.modules["schema_validator"] = fake
        try:
            msgs = self.q.check_schemas(doc_cache)
        finally:
            if real_sv is not None:
                sys.modules["schema_validator"] = real_sv
            else:
                sys.modules.pop("schema_validator", None)
        self.assertTrue(any("執行失敗" in m for m in msgs["UNVERIFIED"]),
                        f"schema 檔缺失必須明確回報 UNVERIFIED（實得 {msgs}）")

    def test_06_no_schema_datasets_are_skipped_not_pass(self):
        doc_cache = {"stocks.json": self.stocks, "etf-meta.json": self.etf_meta}
        msgs = self.q.check_schemas(doc_cache)
        joined = "\n".join(msgs["SKIPPED"])
        self.assertNotIn("etf-meta.json", joined)
        self.assertIn("tw-etf-fees.json", joined)
        self.assertIn("NO_SCHEMA", joined)
        # 有專屬契約的 ETF metadata 必須 PASS；仍無契約的 fees 不得美化為 PASS。
        self.assertTrue(any("etf-meta.json" in m for m in msgs["PASS"]),
                        "etf-meta.json 應使用專屬 Schema 並 PASS")
        self.assertFalse(any("tw-etf-fees" in m for m in msgs["PASS"]),
                         "無契約 tw-etf-fees 不得顯示為 PASS")
        self.assertFalse(any("etf-meta" in m for m in msgs["UNVERIFIED"]),
                         "etf-meta schema 不得殘留 UNVERIFIED")
        self.assertTrue(any("stocks.json" in m for m in msgs["PASS"]),
                        "對齊後 stocks.json 應 PASS")



class StocksTypeContractPhase2Tests(unittest.TestCase):
    """Phase 2 型別契約（PR #103 計畫）：master.schema 型別把關＋qa_gate 整合。
    驗證器對正式資料唯讀（不修改）；Schema 載入失敗經 qa_gate helper 明確
    fail-closed（不得靜默 PASS）。"""

    @classmethod
    def setUpClass(cls):
        cls.schema_path = os.path.join(DATA, "schema", "master.schema.json")
        cls.master = json.load(open(cls.schema_path, encoding="utf-8"))
        cls.stocks = _load_real("stocks.json")
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "qa_gate_p2", os.path.join(ROOT, "skills", "qa-gate", "qa_gate.py"))
        cls.qa_gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.qa_gate)

    def _copy(self):
        return json.loads(json.dumps(self.stocks))

    def test_p2_01_real_doc_pass_and_unmodified(self):
        doc = self._copy()
        before = json.dumps(doc, sort_keys=True)
        self.assertEqual(sv.validate(doc, self.master), [])
        self.assertEqual(json.dumps(doc, sort_keys=True), before,
                         "驗證器不得修改正式資料文件")

    def test_p2_02_illegal_null_sym_fails(self):
        doc = self._copy()
        doc["stocks"][0]["sym"] = None
        errs = sv.validate(doc, self.master)
        self.assertTrue(any("$.stocks[0].sym" in e for e in errs), errs[:2])

    def test_p2_03_illegal_null_is_etf_fails(self):
        doc = self._copy()
        doc["stocks"][0]["is_etf"] = None
        errs = sv.validate(doc, self.master)
        self.assertTrue(any("$.stocks[0].is_etf" in e for e in errs), errs[:2])

    def test_p2_04_legal_nulls_pass(self):
        doc = self._copy()
        for f in ("price", "open", "high", "low", "volume", "chg", "pe", "pb", "eps"):
            doc["stocks"][0][f] = None  # 停牌/缺值語義合法
        self.assertEqual(sv.validate(doc, self.master), [])

    def test_p2_05_wrong_types_fail_with_path(self):
        for field, bad in (("chg", "1.2"), ("is_etf", "yes"),
                           ("price_asof", "2026/12/11"), ("volume", -1),
                           ("pe", [1]), ("trading_status", "open")):
            doc = self._copy()
            doc["stocks"][0][field] = bad
            errs = sv.validate(doc, self.master)
            self.assertTrue(any(f".{field}" in e for e in errs),
                            f"{field}={bad!r} 應 FAIL 且指出欄位（實得 {errs[:2]}）")

    def test_p2_06_qa_gate_helper_pass_on_real(self):
        errs = self.qa_gate._validate_stocks_schema(self.stocks, self.schema_path)
        self.assertEqual(errs, [])

    def test_p2_07_qa_gate_helper_missing_schema_failclosed(self):
        errs = self.qa_gate._validate_stocks_schema(
            self.stocks, os.path.join(DATA, "schema", "no_such_schema_xyz.json"))
        self.assertEqual(len(errs), 1)
        self.assertIn("fail-closed", errs[0])

    def test_p2_08_qa_gate_helper_bad_data_fails_with_path(self):
        doc = self._copy()
        doc["stocks"][0]["price"] = "123.4"
        errs = self.qa_gate._validate_stocks_schema(doc, self.schema_path)
        self.assertTrue(any("$.stocks[0].price" in e for e in errs), errs[:2])


# --- 以下自 test_schema_validator_extensions.py 整併（schema_validator 擴充，2026-12-11 tests 瘦身 PR-1）---

class ValidatorExtensionTests(unittest.TestCase):
    def test_oneof_exact_match(self):
        s = {"oneOf": [{"const": "a"}, {"const": "b"}]}
        self.assertEqual(sv.validate("a", s), [])
        self.assertTrue(sv.validate("c", s))

    def test_allof_composition(self):
        s = {"allOf": [{"type": "object", "required": ["a"]},
                       {"properties": {"b": {"type": "integer"}}}]}
        self.assertEqual(sv.validate({"a": 1, "b": 2}, s), [])
        self.assertTrue(sv.validate({"a": 1, "b": "x"}, s))
        self.assertTrue(sv.validate({"b": 2}, s))

    def test_if_then_else(self):
        s = {"if": {"properties": {"k": {"const": "verified"}}},
             "then": {"required": ["src"]},
             "else": {"required": ["note"]}}
        self.assertEqual(sv.validate({"k": "verified", "src": "x"}, s), [])
        self.assertEqual(sv.validate({"k": "other", "note": "n"}, s), [])
        self.assertTrue(sv.validate({"k": "verified"}, s))
        self.assertTrue(sv.validate({"k": "other"}, s))

    def test_property_names_pattern(self):
        s = {"type": "object", "propertyNames": {"pattern": "^[0-9]{4,6}[A-Z]?$"}}
        self.assertEqual(sv.validate({"0050": 1, "00635U": 2}, s), [])
        self.assertTrue(sv.validate({"bad!": 1}, s))

    def test_exclusive_minimum(self):
        s = {"type": "number", "exclusiveMinimum": 0}
        self.assertEqual(sv.validate(0.1, s), [])
        self.assertTrue(sv.validate(0, s))

    def test_fail_closed_still_enforced(self):
        # 未實作的關鍵字維持 fail-closed（raise），不得靜默通過
        with self.assertRaises(sv.SchemaUnsupportedKeywordError):
            sv.validate({"x": 1}, {"not": {"const": 1}})

    def test_existing_schemas_still_load(self):
        for name in ("master.schema.json", "manifest.schema.json", "price.schema.json"):
            sch = sv.load_schema(name)
            self.assertIsInstance(sch, dict, name)


class EtfSchemaPhase3Tests(unittest.TestCase):
    """Phase 3 ETF 主檔與費率 SSOT Schema；只對正式文件唯讀驗證。"""

    @classmethod
    def setUpClass(cls):
        cls.meta = _load_real("etf-meta.json")
        cls.fees = _load_real("tw-etf-fees.json")
        cls.meta_schema = sv.load_schema("etf-meta.schema.json")
        cls.fees_schema = sv.load_schema("tw-etf-fees.schema.json")

    def test_p3_01_real_etf_meta_passes(self):
        self.assertEqual(sv.validate(self.meta, self.meta_schema), [])

    def test_p3_02_real_tw_etf_fees_passes(self):
        self.assertEqual(sv.validate(self.fees, self.fees_schema), [])

    def test_p3_03_etf_meta_wrong_type_fails_with_path(self):
        doc = json.loads(json.dumps(self.meta))
        doc["etfs"][0]["net_assets_100m"] = "not-a-number"
        errs = sv.validate(doc, self.meta_schema)
        self.assertTrue(any("net_assets_100m" in e for e in errs), errs[:5])

    def test_p3_04_tw_etf_fees_wrong_type_fails_with_path(self):
        doc = json.loads(json.dumps(self.fees))
        sym = next(iter(doc["funds"]))
        doc["funds"][sym]["fee_verified"] = "false"
        errs = sv.validate(doc, self.fees_schema)
        self.assertTrue(any(f"funds.{sym}.fee_verified" in e for e in errs), errs[:5])

    def test_p3_05_documented_nullable_values_are_allowed(self):
        meta = json.loads(json.dumps(self.meta))
        meta["etfs"][0]["tracking_index"] = None
        meta["etfs"][0]["management_fee"] = None
        fees = json.loads(json.dumps(self.fees))
        sym = next(iter(fees["funds"]))
        fees["funds"][sym]["management_fee"]["rate_pct"] = None
        fees["funds"][sym]["management_fee"]["source_url"] = None
        fees["funds"][sym]["aum"]["net_assets_100m"] = None
        self.assertEqual(sv.validate(meta, self.meta_schema), [])
        self.assertEqual(sv.validate(fees, self.fees_schema), [])

    def test_p3_06_missing_schema_is_fail_closed(self):
        import sys
        qa_dir = os.path.join(ROOT, "skills", "qa-gate")
        if qa_dir not in sys.path:
            sys.path.insert(0, qa_dir)
        import qa_gate
        errs = qa_gate._validate_json_schema(
            self.meta, os.path.join(DATA, "schema", "missing-phase3-schema.json")
        )
        self.assertTrue(errs and "fail-closed" in errs[0], errs)



class UsEdgarSchemaPhase3BTests(unittest.TestCase):
    """US EDGAR 資料契約：動態財報日期鍵、可選欄位與合法缺值。"""

    @classmethod
    def setUpClass(cls):
        cls.doc = _load_real(os.path.join("us", "us-edgar.json"))
        cls.schema = sv.load_schema("us-edgar.schema.json")

    def _copy(self):
        return json.loads(json.dumps(self.doc))

    def test_p3b_01_real_us_edgar_document_passes(self):
        before = json.dumps(self.doc, sort_keys=True)
        self.assertEqual(sv.validate(self.doc, self.schema), [])
        self.assertEqual(json.dumps(self.doc, sort_keys=True), before,
                         "Schema 驗證不得修改正式 US EDGAR 文件")

    def test_p3b_02_dynamic_fiscal_period_date_key_is_allowed(self):
        doc = self._copy()
        doc["stocks"][0]["years"]["2027-09-30"] = {"TotalAssets": 123.0}
        self.assertEqual(sv.validate(doc, self.schema), [])

    def test_p3b_03_malformed_period_key_is_rejected(self):
        doc = self._copy()
        doc["stocks"][0]["years"]["FY2027"] = {"TotalAssets": 123.0}
        errs = sv.validate(doc, self.schema)
        self.assertTrue(any("FY2027" in e for e in errs), errs[:5])

    def test_p3b_04_nullable_score_and_optional_metrics_are_allowed(self):
        doc = self._copy()
        scores = doc["stocks"][0]["scores"]
        scores["ebit"] = None
        scores.pop("altman_z", None)
        scores.pop("sloan_accruals", None)
        detail = scores.get("piotroski_detail")
        if isinstance(detail, dict):
            detail[next(iter(detail))] = None
        self.assertEqual(sv.validate(doc, self.schema), [])

    def test_p3b_05_wrong_financial_value_type_is_rejected(self):
        doc = self._copy()
        period = next(iter(doc["stocks"][0]["years"]))
        doc["stocks"][0]["years"][period]["TotalAssets"] = "not-a-number"
        errs = sv.validate(doc, self.schema)
        self.assertTrue(any("TotalAssets" in e for e in errs), errs[:5])

    def test_p3b_06_missing_schema_fails_loudly(self):
        with self.assertRaises(FileNotFoundError):
            sv.load_schema("missing-us-edgar-schema.json")


class UsEdgarQaGateIntegrationTests(unittest.TestCase):
    """US EDGAR 正式 QA Gate 整合；只讀正式資料，異常情境使用暫存 fixture。"""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        qa_dir = os.path.join(ROOT, "skills", "qa-gate")
        if qa_dir not in sys.path:
            sys.path.insert(0, qa_dir)
        spec = importlib.util.spec_from_file_location(
            "qa_gate_us_edgar_test", os.path.join(qa_dir, "qa_gate.py"))
        cls.qa_gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.qa_gate)
        cls.dataset_path = os.path.join(DATA, "us", "us-edgar.json")
        cls.schema_path = os.path.join(DATA, "schema", "us-edgar.schema.json")

    def setUp(self):
        self.qa_gate.checks.clear()
        self.qa_gate.executed_names.clear()

    def _last_check(self):
        self.assertEqual(self.qa_gate.executed_names, {"us-edgar.json Schema"})
        self.assertEqual(len(self.qa_gate.checks), 1)
        return self.qa_gate.checks[0]

    def test_real_us_edgar_document_passes_read_only(self):
        before = open(self.dataset_path, encoding="utf-8").read()
        self.qa_gate._sec_us_edgar_schema(self.dataset_path, self.schema_path)
        self.assertEqual(self._last_check().status, "PASS")
        self.assertEqual(open(self.dataset_path, encoding="utf-8").read(), before,
                         "QA Gate 驗證不得修改正式 US EDGAR 資料")

    def test_wrong_financial_value_type_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = json.load(open(self.dataset_path, encoding="utf-8"))
            period = next(iter(doc["stocks"][0]["years"]))
            doc["stocks"][0]["years"][period]["TotalAssets"] = "not-a-number"
            bad_path = os.path.join(tmp, "us-edgar.json")
            with open(bad_path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            self.qa_gate._sec_us_edgar_schema(bad_path, self.schema_path)
            check = self._last_check()
            self.assertEqual(check.status, "ERROR")
            self.assertIn("契約違反", check.detail)

    def test_missing_schema_blocks(self):
        self.qa_gate._sec_us_edgar_schema(
            self.dataset_path, os.path.join(DATA, "schema", "missing-us-edgar.schema.json"))
        check = self._last_check()
        self.assertEqual(check.status, "ERROR")
        self.assertIn("Schema 載入失敗", check.detail)

    def test_missing_data_file_blocks(self):
        self.qa_gate._sec_us_edgar_schema(
            os.path.join(DATA, "us", "missing-us-edgar.json"), self.schema_path)
        check = self._last_check()
        self.assertEqual(check.status, "ERROR")
        self.assertIn("檢查失敗", check.detail)

    def _assert_fixture_blocks(self, doc, expected_text):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = os.path.join(tmp, "us-edgar.json")
            with open(bad_path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            self.qa_gate._sec_us_edgar_schema(bad_path, self.schema_path)
            check = self._last_check()
            self.assertEqual(check.status, "ERROR")
            self.assertIn(expected_text, check.detail)

    def test_non_finite_json_constant_blocks(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        row = next(s for s in doc["stocks"] if s.get("years"))
        period = next(iter(row["years"]))
        row["years"][period]["TotalAssets"] = float("nan")
        self._assert_fixture_blocks(doc, "非標準數值常數")

    def test_all_non_finite_json_constants_are_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "constant.json")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write('{"value": ' + token + '}')
                with self.assertRaisesRegex(ValueError, "非標準數值常數"):
                    self.qa_gate._read_us_edgar_json(path)

    def test_overflow_float_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "overflow.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"value": 1e999}')
            with self.assertRaisesRegex(ValueError, "非有限數值"):
                self.qa_gate._read_us_edgar_json(path)

    def test_piotroski_score_must_equal_detail_sum(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        row = next(s for s in doc["stocks"] if "piotroski_f" in s.get("scores", {}))
        row["scores"]["piotroski_f"] += 1
        self._assert_fixture_blocks(doc, "detail 加總")

    def test_piotroski_detail_only_allows_zero_one_or_null(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        row = next(s for s in doc["stocks"] if "piotroski_detail" in s.get("scores", {}))
        row["scores"]["piotroski_detail"]["ROA>0"] = 2
        self._assert_fixture_blocks(doc, "僅允許 0、1、null")

    def test_piotroski_coverage_must_match_detail(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        row = next(s for s in doc["stocks"] if "piotroski_covered" in s.get("scores", {}))
        row["scores"]["piotroski_covered"] = "0/9"
        self._assert_fixture_blocks(doc, "有效項目")

    def test_piotroski_fields_must_be_present_together(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        row = next(s for s in doc["stocks"] if "piotroski_detail" in s.get("scores", {}))
        row["scores"].pop("piotroski_detail")
        self._assert_fixture_blocks(doc, "欄位不完整")


class UsStocksQaGateIntegrationTests(unittest.TestCase):
    """US-stocks 正式資料 Schema 整合；正式檔唯讀，異常情境使用暫存 fixture。"""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        qa_dir = os.path.join(ROOT, "skills", "qa-gate")
        if qa_dir not in sys.path:
            sys.path.insert(0, qa_dir)
        spec = importlib.util.spec_from_file_location(
            "qa_gate_us_stocks_test", os.path.join(qa_dir, "qa_gate.py"))
        cls.qa_gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.qa_gate)
        cls.dataset_path = os.path.join(DATA, "us", "us-stocks.json")
        cls.schema_path = os.path.join(DATA, "schema", "us-stocks.schema.json")

    def setUp(self):
        self.qa_gate.checks.clear()
        self.qa_gate.executed_names.clear()

    def _last_check(self):
        self.assertEqual(self.qa_gate.executed_names, {"us-stocks.json Schema"})
        self.assertEqual(len(self.qa_gate.checks), 1)
        return self.qa_gate.checks[0]

    def _assert_fixture_blocks(self, doc, expected_text):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = os.path.join(tmp, "us-stocks.json")
            with open(bad_path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            self.qa_gate._sec_us_stocks_schema(bad_path, self.schema_path)
            check = self._last_check()
            self.assertEqual(check.status, "ERROR")
            self.assertIn(expected_text, check.detail)

    def test_real_us_stocks_document_passes_read_only(self):
        before = open(self.dataset_path, encoding="utf-8").read()
        self.qa_gate._sec_us_stocks_schema(self.dataset_path, self.schema_path)
        self.assertEqual(self._last_check().status, "PASS")
        self.assertEqual(open(self.dataset_path, encoding="utf-8").read(), before,
                         "QA Gate 驗證不得修改正式 US-stocks 資料")

    def test_legal_null_and_optional_return_fields_pass(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        doc["stocks"][0]["pb"] = None
        doc["stocks"][0].pop("chg_1m", None)
        self._assert_fixture_passes(doc)

    def _assert_fixture_passes(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "us-stocks.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            self.qa_gate._sec_us_stocks_schema(path, self.schema_path)
            self.assertEqual(self._last_check().status, "PASS")

    def test_wrong_numeric_type_blocks(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        doc["stocks"][0]["price"] = "not-a-number"
        self._assert_fixture_blocks(doc, "契約違反")

    def test_duplicate_symbol_blocks(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        doc["stocks"][1]["sym"] = doc["stocks"][0]["sym"]
        self._assert_fixture_blocks(doc, "symbol 重複")

    def test_meta_count_mismatch_blocks(self):
        doc = json.load(open(self.dataset_path, encoding="utf-8"))
        doc["meta"]["count"] += 1
        self._assert_fixture_blocks(doc, "meta.count")

    def test_missing_schema_blocks(self):
        self.qa_gate._sec_us_stocks_schema(
            self.dataset_path, os.path.join(DATA, "schema", "missing-us-stocks.schema.json"))
        check = self._last_check()
        self.assertEqual(check.status, "ERROR")
        self.assertIn("Schema 載入失敗", check.detail)

    def test_missing_data_file_blocks(self):
        self.qa_gate._sec_us_stocks_schema(
            os.path.join(DATA, "us", "missing-us-stocks.json"), self.schema_path)
        check = self._last_check()
        self.assertEqual(check.status, "ERROR")
        self.assertIn("檢查失敗", check.detail)


if __name__ == "__main__":
    unittest.main()


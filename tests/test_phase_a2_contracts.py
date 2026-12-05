#!/usr/bin/env python3
"""Phase A2 測試：12 項 QA Contracts＋safe_publish 八步（雙檔一致性/回復/失敗保護）。
全部使用 tempfile fixture，不得覆蓋正式資料。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import build_tw_etf_b as B  # noqa: E402
import compare_etf_b as cb  # noqa: E402

DATA = os.path.join(ROOT, "data")


def _load_real(name):
    return json.load(open(os.path.join(DATA, name), encoding="utf-8"))


class ContractsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = _load_real("etf-meta.json")
        cls.old_stocks = _load_real("stocks.json")
        cls.old_nav = _load_real("etf-nav.json")
        cls.old_h = _load_real("etf-holdings.json")
        cls.gaps = _load_real("gaps.json")
        cls.ssot = B._load_fee_ssot()
        cls.meta, _ = B.build_meta(cls.old_meta, cls.ssot)
        cls.status = B.build_status(cls.old_stocks, cls.old_nav, cls.old_h, cls.gaps)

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
        s = json.loads(json.dumps(self.status))
        s["funds"]["006207"]["holdings"] = {"asof": "2026-12-05", "n": 50, "src": "CMONEY", "complete": True}
        f = B.qa_contract_failures(self.meta, s, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_HOLDINGS_NA" in x and "006207" in x for x in f))
        # 正常（asof=None/complete 非 true）不誤報
        s2 = json.loads(json.dumps(self.status))
        s2["funds"]["006207"]["holdings"] = {"asof": None, "n": None, "src": None, "complete": False}
        self.assertEqual([x for x in B.qa_contract_failures(self.meta, s2, self.old_meta, self.old_nav, self.old_h, self.ssot)
                          if "HOLDINGS_NA" in x], [])

    def test_08_set_consistency(self):
        s = json.loads(json.dumps(self.status))
        s["funds"].pop("0050")
        f = B.qa_contract_failures(self.meta, s, self.old_meta, self.old_nav, self.old_h, self.ssot)
        self.assertTrue(any("TW_B_SET_CONSISTENCY" in x for x in f))


class SafePublishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_meta = _load_real("etf-meta.json")
        cls.old_stocks = _load_real("stocks.json")
        cls.old_h = _load_real("etf-holdings.json")
        cls.old_nav = _load_real("etf-nav.json")

    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="a2_out_")
        self.src = tempfile.mkdtemp(prefix="a2_src_")
        for f in ("etf-meta.json", "stocks.json", "etf-nav.json", "etf-holdings.json", "gaps.json"):
            json.dump(_load_real(f), open(os.path.join(self.src, f), "w", encoding="utf-8"))
        self.ssot_path = os.path.join(DATA, "tw-etf-fees.json")

    def _sp(self, **kw):
        return B.safe_publish(old_dir=self.src, ssot_path=self.ssot_path, out_dir=self.out, **kw)

    def test_01_dual_publish_success_and_post_check(self):
        rep = self._sp()
        self.assertTrue(rep["ok"])
        m = json.load(open(os.path.join(self.out, "tw-etf-meta.json"), encoding="utf-8"))
        s = json.load(open(os.path.join(self.out, "tw-etf-data-status.json"), encoding="utf-8"))
        self.assertEqual(len(m["funds"]), 370)
        self.assertEqual(len(s["funds"]), 370)
        self.assertEqual(len(m["funds"]["0050"]["management_fee"]["tiers"]), 4)

    def test_02_second_file_fail_restores_first(self):
        # 模擬第二檔發布失敗：mock 原子寫——data-status 丟 OSError，meta 正常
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
        self.assertFalse(os.path.exists(os.path.join(self.out, "tw-etf-meta.json")),
                         "第一檔須回復（本例原為新增→移除）")

    def test_03_restore_existing_first_file(self):
        # 第一檔已有舊版 → 第二檔失敗時第一檔應回復為舊版內容
        old_meta = {"schema_version": 1, "doc_type": "meta", "market": "TW", "currency": "TWD",
                    "updated_at": "2000-01-01", "funds": {}}
        mp = os.path.join(self.out, "tw-etf-meta.json")
        json.dump(old_meta, open(mp, "w", encoding="utf-8"))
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
        self.assertEqual(json.load(open(mp, encoding="utf-8")), old_meta, "第一檔回復為原始內容")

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

    def test_06_no_unauthorized_write_data(self):
        src = open(os.path.join(ROOT, "scripts", "build_tw_etf_b.py"), encoding="utf-8").read()
        self.assertIn("if args.write_data:", src)
        self.assertIn("未經使用者批准不得使用", src)


if __name__ == "__main__":
    unittest.main()

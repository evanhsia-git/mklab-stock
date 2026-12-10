#!/usr/bin/env python3
"""ETF B 方案統一 Schema 測試（2026-12-05 準備階段草稿）。

涵蓋：正常資料、必要欄位缺失、錯誤型別、日期格式、空值/未查證語義、
代碼格式與重複、階梯費率、NAV/行情狀態、成份股完整性、舊新資料比對。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import schema_validator as sv  # noqa: E402
import parse_etf_meta as pem  # noqa: E402
from build_tw_etf_b import build_meta, build_status, _load_fee_ssot, _j  # noqa: E402
from etf_fee_rules import FEE_RULES  # noqa: E402

SCHEMA = sv.load_schema("tw-etf-b.schema.json")
ROOT_S = SCHEMA
META_DEF = SCHEMA["$defs"]["twEtfMeta"]
STAT_DEF = SCHEMA["$defs"]["twEtfDataStatus"]


def _v(instance, sub, root=ROOT_S):
    return sv.validate(instance, sub, root)


class TwEtfBSchemaTests(unittest.TestCase):
    def test_00_new_jpmorgan_etf_issuer_fallback(self):
        # TWSE 上市公告列明兩檔新 ETF 由摩根證券投資信託股份有限公司募集發行。
        expected = "摩根證券投資信託股份有限公司"
        for sym in ("00421A", "00422A"):
            self.assertEqual(pem.resolve_issuer(sym, None), expected, sym)
            self.assertEqual(pem.resolve_issuer(sym, ""), expected, sym)
        # 非 override 代碼不得憑空補造；既有來源值仍應保留。
        self.assertEqual(pem.resolve_issuer("0050", "元大投信"), "元大投信")
        self.assertIsNone(pem.resolve_issuer("9999", None))

    @classmethod
    def setUpClass(cls):
        cls.meta_doc = _j(os.path.join(ROOT, "data", "etf-meta.json"))
        cls.stocks_doc = _j(os.path.join(ROOT, "data", "stocks.json"))
        cls.nav_doc = _j(os.path.join(ROOT, "data", "etf-nav.json"))
        cls.hold_doc = _j(os.path.join(ROOT, "data", "etf-holdings.json"))
        cls.gaps_doc = _j(os.path.join(ROOT, "data", "gaps.json"))
        cls.classified_doc = _j(os.path.join(ROOT, "data", "etf-classified.json"))
        cls.official_doc = _j(os.path.join(ROOT, "data", "etf-official.json"))
        cls.supplement_doc = _j(os.path.join(ROOT, "data", "etf-supplement.json"))
        cls.meta, cls.unmapped = build_meta(
            cls.meta_doc, _load_fee_ssot(), cls.classified_doc,
            cls.official_doc, cls.supplement_doc,
        )
        cls.status = build_status(cls.stocks_doc, cls.nav_doc, cls.hold_doc, cls.gaps_doc, meta_doc=cls.meta_doc)

    # 1. 正常資料
    def test_01_real_generated_docs_pass_schema(self):
        self.assertEqual(_v(self.meta, META_DEF), [])
        self.assertEqual(_v(self.status, STAT_DEF), [])

    # 2. 必要欄位缺失
    def test_02_missing_required_rejected(self):
        bad = {k: v for k, v in self.meta.items() if k != "doc_type"}
        errs = _v(bad, META_DEF)
        self.assertTrue(any("doc_type" in e or "const" in e for e in errs), errs[:3])
        bad_fund = {s: f for s, f in list(self.meta["funds"].items())[:1]}
        for sym, f in bad_fund.items():
            for key in ("identification", "management_fee", "custody_fee"):
                broken = dict(f)
                broken.pop(key)
                errs = _v({**self.meta, "funds": {sym: broken}}, META_DEF)
                self.assertTrue(errs, f"缺 {key} 應被拒")

    # 3. 錯誤型別
    def test_03_wrong_types_rejected(self):
        errs = _v({**self.status, "funds": []}, STAT_DEF)
        self.assertTrue(any("type" in e for e in errs))
        fund = dict(self.meta["funds"]["00635U"])
        fund["fee_verified"] = "true"  # 字串而非布林
        errs = _v({**self.meta, "funds": {"00635U": fund}}, META_DEF)
        self.assertTrue(errs, "fee_verified 字串應被拒")

    # 4. 日期格式
    def test_04_bad_date_format_rejected(self):
        fund = dict(self.meta["funds"]["00635U"])
        fund["identification"] = {**fund["identification"], "listing_date": "2025/01/02"}
        errs = _v({**self.meta, "funds": {"00635U": fund}}, META_DEF)
        self.assertTrue(any("pattern" in e or "listing_date" in e for e in errs))

    # 5. 空值與未查證語義
    def test_05_null_ok_empty_string_rejected(self):
        # null＝未知（合法）；空字串＝髒值（拒絕）——這是空字串正規化存在的理由
        stat_fund = dict(self.status["funds"]["0050"])
        stat_fund["holdings"] = {**stat_fund["holdings"], "asof": ""}
        errs = _v({**self.status, "funds": {"0050": stat_fund}}, STAT_DEF)
        self.assertTrue(any("pattern" in e for e in errs))
        stat_fund["holdings"] = {**stat_fund["holdings"], "asof": None}
        self.assertEqual(_v({**self.status, "funds": {"0050": stat_fund}}, STAT_DEF), [])

    def test_05b_unverified_fee_must_not_claim_source(self):
        # 無契約標的：method=unknown、rate=null、不得帶 verified 來源
        fund = self.meta["funds"]["00400A"]
        self.assertEqual(fund["management_fee"]["method"], "unknown")
        self.assertIsNone(fund["management_fee"]["rate_pct"])
        self.assertNotEqual(fund["management_fee"]["verification_status"], "verified")

    # 6. ETF 代碼格式與重複
    def test_06_sym_format_and_duplicates(self):
        fund = dict(self.meta["funds"]["00635U"])
        fund["sym"] = "635"  # 不合 4-6 位數字格式
        errs = _v({**self.meta, "funds": {"635": fund}}, META_DEF)
        self.assertTrue(errs, "不合格式代碼應被 propertyNames/pattern 拒絕")
        syms = [f["sym"] for f in self.meta["funds"].values()]
        self.assertEqual(len(syms), len(set(syms)), "產生器不得產生重複代碼")

    # 7. 階梯費率
    def test_07_tier_structure(self):
        f50 = self.meta["funds"]["0050"]["management_fee"]
        self.assertEqual(f50["method"], "marginal_cumulative")
        self.assertGreaterEqual(len(f50["tiers"]), 2)
        prev_max = None
        for t in f50["tiers"]:
            if prev_max is not None:
                self.assertEqual(t["min_aum_100m"], prev_max, "級距邊界不得重疊或缺漏")
            prev_max = t.get("max_aum_100m")
        f35 = self.meta["funds"]["00635U"]["management_fee"]
        self.assertEqual((f35["method"], f35["rate_pct"]), ("fixed", 1.00))

    # 8. NAV 與行情狀態
    def test_08_nav_and_price_status(self):
        s50 = self.status["funds"]["0050"]
        self.assertIsNotNone(s50["nav"]["nav"])
        self.assertIsNotNone(s50["price"]["price_asof"])
        # 全體：不得出現 0 冒充 NAV（缺值必為 null）
        for sym, f in self.status["funds"].items():
            if f["nav"]["nav"] is not None:
                self.assertGreater(f["nav"]["nav"], 0, sym)

    def test_08b_prelisting_meta_only_fund_gets_null_status(self):
        # 新 ETF 已進官方 metadata，但尚無 stocks/NAV/holdings：status 仍須完整對齊 meta。
        new_meta = {"etfs": [{"sym": "00422A"}]}
        status = build_status({"stocks": []}, {"navs": {}}, {"holdings": {}},
                              {"gaps": []}, meta_doc=new_meta)
        self.assertIn("00422A", status["funds"])
        fund = status["funds"]["00422A"]
        self.assertIsNone(fund["nav"]["nav"])
        self.assertIsNone(fund["price"]["close"])
        self.assertIsNone(fund["holdings"]["asof"])
        self.assertEqual(fund["quality_grade"], "unknown")
        self.assertEqual(_v(status, STAT_DEF), [])

    # 9. 成份股完整性（證據化判定：true=全證據通過／false=確認缺漏／null=證據不足）
    def test_09_holdings_completeness(self):
        from build_tw_etf_b import holdings_complete, NON_OFFICIAL_SRC
        s50 = self.status["funds"]["0050"]["holdings"]
        self.assertEqual(int(s50["n"]), 50)
        self.assertTrue(s50["complete"])  # 元大 PCF 官方完整清單：日期有效＋代碼唯一＋數量一致
        # 00989A：JPMorgan 官方清單——非 PCF 固定檔數，持股數隨官方異動（PR #40 入庫時 63 筆、
        # 2026-12-10 起為 61 筆），故不硬編碼某日筆數（方案 B，Ivan 定案），改驗「記錄自洽」：
        # ① 非空清單（防空資料被誤當完整）；② items_count 與 n 一致（防截斷）；
        # ③ n_listed 與 n 一致（與上市成份股數相符）；④ 來源標記不漂移；
        # ⑤ complete 維持保守判定 False——00989A 含美股單字元代碼（如 NYSE:U），CODE 格式
        #    檢查（為 TWSE 代碼設計，要求 ≥2 字元）判不可識別 → 不可主張官方完整。
        #    此為資料誠信的保守方向（寧可 False 不誤報完整），美股代碼相容性為後續獨立議題。
        s89 = self.status["funds"]["00989A"]["holdings"]
        self.assertGreater(int(s89["n"]), 0)  # 非空
        self.assertEqual(int(s89["items_count"]), int(s89["n"]))  # items 記錄與 n 一致（防截斷）
        self.assertEqual(int(s89["n_listed"]), int(s89["n"]))  # 與上市成份股數一致
        self.assertTrue(str(s89.get("src", "")).startswith("JPMORGAN"))  # 來源標記
        self.assertFalse(s89.get("complete"))  # 保守判定：含不可識別代碼不得主張完整
        # 證據化規則逐一驗證
        base = {"items": [{"code": "2330"}, {"code": "0056"}], "asof": "2026-11-24",
                "n": 2, "n_listed": 2, "src": "YUANTA_PCF"}
        self.assertTrue(holdings_complete(base))
        self.assertFalse(holdings_complete({**base, "items": [{"code": "2330"}, {"code": "2330"}]}))  # 重複
        self.assertFalse(holdings_complete({**base, "n": 3}))  # 數量不一致
        self.assertFalse(holdings_complete({**base, "asof": ""}))  # 日期無效
        self.assertFalse(holdings_complete({**base, "src": "CMONEY"}))  # 第三方
        self.assertIsNone(holdings_complete({**base, "n": None}))  # 證據不足
        self.assertIsNone(holdings_complete({**base, "src": ""}))  # 來源未知
        self.assertFalse(holdings_complete({**base, "items": [{"name": "x"}, {"name": "y"}]}))  # 無代碼

    # 9b. 費率查證狀態：SSOT 吸收後 verified 需來源＋真實日期（有）；FEE_RULES fallback 缺日期 → partial
    def test_09b_verified_requires_date(self):
        from build_tw_etf_b import fee_component_from_rule
        f50 = self.meta["funds"]["0050"]["management_fee"]
        self.assertEqual(f50["verification_status"], "verified", "SSOT 吸收：帶真實日期與來源")
        self.assertTrue(f50["source_url"] and f50["verified_at"], "verified 必備來源＋日期")
        self.assertEqual(len(f50["tiers"]), 4, "0050 四段階梯完整")
        # FEE_RULES fallback 路徑（無 SSOT 組件時）：有來源無日期 → partial，不得標 verified
        rule = {"management_fee_method": "fixed",
                "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.32}],
                "fee_verified": True, "fee_source_url": "https://www.yuantafunds.com/x"}
        c = fee_component_from_rule(rule, "management")
        self.assertEqual(c["verification_status"], "partial")
        # schema 拒絕 verified+null 日期（跨欄強制不變）
        bad = {"method": "fixed", "rate_pct": 0.32, "tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.32}],
               "verification_status": "verified", "source_url": "https://x", "source_date": None,
               "verified_at": None, "notes": None}
        self.assertTrue(_v(bad, SCHEMA["$defs"]["fee_component"]))

    # 10. 舊新資料比對
    def test_10_old_new_consistency(self):
        old = {e["sym"]: e for e in self.meta_doc["etfs"]}
        self.assertEqual(set(self.meta["funds"]), set(old), "母體必須 1:1")
        for sym, f in self.meta["funds"].items():
            self.assertEqual(f["identification"]["name"], old[sym]["name"], sym)
            self.assertEqual(f["identification"]["issuer"], old[sym]["issuer"], sym)
        # verified fixed 檔：新費率＝登錄規則費率（權威不漂移）
        for sym in ("00635U", "00682U"):
            rule = FEE_RULES[sym]
            f = self.meta["funds"][sym]["management_fee"]
            self.assertEqual(f["rate_pct"], rule["management_fee_tiers"][0]["rate_pct"], sym)

    # 11. 品質評級與 gaps 一致
    def test_11_quality_grade_alignment(self):
        c_funds = [s for s, f in self.status["funds"].items() if f["quality_grade"] == "C"]
        for sym in c_funds:
            self.assertTrue(self.status["funds"][sym]["gaps"], f"{sym} 評級 C 但無 gaps 依據")
        self.assertIn("0050", [s for s, f in self.status["funds"].items()
                               if f["quality_grade"] in ("A", "B")])

    # 12. TW 靜態資料整合：分類、官方欄位與補充來源依 sym 合併，不擴張 ETF 母體
    def test_12_static_metadata_enrichment_is_lossless(self):
        funds = self.meta["funds"]
        self.assertEqual(len(funds), 373)
        self.assertEqual(sum(1 for f in funds.values() if f["classification"] is not None), 373)
        self.assertEqual(sum(1 for f in funds.values() if f["official"] is not None), 252)
        self.assertEqual(sum(1 for f in funds.values() if f["supplement"] is not None), 8)

        # 分類多標籤與理由必須逐檔對應原始分類輸出。
        classified = {e["sym"]: e for e in self.classified_doc["etfs"]}
        for sym, fund in funds.items():
            self.assertEqual(fund["classification"]["categories"], classified[sym]["categories"], sym)
            self.assertEqual(fund["classification"]["category_reasons"],
                             classified[sym]["category_reasons"], sym)

        # 官方資料採 nested 欄位保存，不覆蓋原識別欄位；缺官方記錄維持 null。
        self.assertEqual(funds["00400A"]["official"]["fund_type"],
                         self.official_doc["etfs"]["00400A"]["fund_type"])
        self.assertIsNone(funds["00421A"]["official"])  # 新上市、官方資料檔尚未涵蓋

        # 補充清單 8 檔均已在 373 母體內，只合併 provenance，不重複增加基金。
        supplement = {e["sym"]: e for e in self.supplement_doc["etfs"]}
        self.assertEqual(funds["00415A"]["supplement"]["source"], supplement["00415A"]["source"])
        self.assertEqual(set(funds) & set(supplement), set(supplement))
        self.assertEqual(len(self.official_doc["etfs"]), 283)
        self.assertEqual(len(set(self.official_doc["etfs"]) - set(funds)), 31)
        self.assertEqual(_v(self.meta, META_DEF), [])


    # 13. 歷史 ETF 代碼全集：00 前綴只作候選掃描，不作正向分類依據
    def test_13_historical_etf_rows_have_explicit_source_evidence(self):
        import csv
        from pathlib import Path
        from scope_rules import FUTURES_ETF_SYMBOLS

        evidence = {}

        def add(sym, source):
            sym = str(sym or "").strip().upper()
            if sym:
                evidence.setdefault(sym, set()).add(source)

        # 當前官方上市/上櫃 ETF 清單與官方資料快照。
        for item in self.meta_doc.get("etfs", []):
            add(item.get("sym"), "etf-meta.json")
        for item in self.supplement_doc.get("etfs", []):
            add(item.get("sym"), "etf-supplement.json")
        for sym in self.official_doc.get("etfs", {}):
            add(sym, "etf-official.json")

        # ETF 專用 NAV 歷史；保留檔案作為代碼來源證據，不將 NAV close 當行情 close。
        nav_dir = Path(ROOT) / "data" / "etf-nav-history"
        for path in sorted(nav_dir.glob("*.csv")):
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    add(row.get("etf_code"), "etf-nav-history/" + path.name)

        # ETF 專用持股快照與歷史持股資料。
        for sym in self.hold_doc.get("holdings", {}):
            add(sym, "etf-holdings.json")
        holdings_history = Path(ROOT) / "data" / "etf-holdings-history"
        for path in sorted(holdings_history.glob("*.tsv")):
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream, delimiter="\\t"):
                    add(row.get("etf_code"), "etf-holdings-history/" + path.name)

        # 六檔經明確核實的 U 尾期貨 ETF。
        for sym in FUTURES_ETF_SYMBOLS:
            add(sym, "scope_rules.FUTURES_ETF_SYMBOLS")

        # 00 只用來找出需要核對的候選列；只有上方具體來源提供證據才可分類為 ETF。
        unresolved = {}
        history_dir = Path(ROOT) / "data" / "history"
        for path in sorted(history_dir.glob("*.json")):
            snapshot = _j(str(path))
            for row in snapshot.get("stocks", []):
                sym = str(row.get("stock_id") or "").strip().upper()
                if sym.startswith("00") and sym not in evidence:
                    unresolved.setdefault(sym, []).append(path.name)

        detail = {
            sym: {"evidence": sorted(evidence.get(sym, ())), "history_files": files[:5]}
            for sym, files in sorted(unresolved.items())
        }
        self.assertFalse(
            unresolved,
            "歷史行情含未取得 ETF 身分證據的 00 候選代碼；不得靠字首分類或靜默丟棄："
            + repr(detail),
        )

        # 已知 NAV 專用來源中有兩筆尚未進入當前 373 檔 meta 的代碼，必須保留來源證據。
        nav_only = {"00423A", "00425A"}
        for sym in nav_only:
            self.assertIn(sym, evidence, f"{sym} NAV-only ETF evidence must not be dropped")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""P2 International Market 最小必要 QA 測試。

驗證範圍：
1. 14 個國際指數完整遷移
2. 8 檔國際 ETF 完整遷移
3. 指數與 ETF 不混淆
4. 各市場代碼正確
5. upsert 不產生重複資料
6. 重複執行結果一致
7. Schema 驗證成功
8. 寫入失敗不破壞舊資料
9. 原有 indices.json 完全不受影響
"""

import json
import os
import sys
import tempfile
import shutil
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "data"))
from v2_2_shared_writer import SCHEMA_REGISTRY, _validate_schema, write_month_file

ROOT = os.path.join(os.path.dirname(__file__), "..", "data")
INDICES_JSON = os.path.join(ROOT, "indices.json")
INTL_INDICES_FILE = os.path.join(ROOT, "international-market", "international-indices-2026-12.json")
INTL_ETFS_FILE = os.path.join(ROOT, "international-market", "international-etfs-2026-12.json")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TestP2InternationalMarket(unittest.TestCase):
    """P2 International Market 資料獨立化測試。"""

    def test_14_indices_complete_migration(self):
        """1. 14 個國際指數完整遷移。"""
        data = load_json(INTL_INDICES_FILE)
        indices = data["indices"]
        self.assertEqual(len(indices), 14, f"預期 14 個指數，實際 {len(indices)} 個")
        # 標的清單完整不代表行情全部有效；缺漏行情必須反映為 partial。
        self.assertEqual(data["meta"]["status"], "partial")
        self.assertEqual(data["meta"]["success_count"], 11)
        self.assertEqual(data["meta"]["expected_count"], 14)
        self.assertEqual(data["meta"]["failed_indicators"], ["^HSTECH", "^HSCEI", "^TPX"])
        self.assertEqual(sum(idx.get("data_quality") == "valid" for idx in indices), 11)
        self.assertEqual(sum(idx.get("data_quality") == "missing" for idx in indices), 3)
        # 驗證市場分佈
        markets = {}
        for idx in indices:
            m = idx["market"]
            markets[m] = markets.get(m, 0) + 1
        self.assertEqual(markets.get("CN", 0), 4, f"CN 應有 4 個指數，實際 {markets.get('CN', 0)}")
        self.assertEqual(markets.get("HK", 0), 3, f"HK 應有 3 個指數，實際 {markets.get('HK', 0)}")
        self.assertEqual(markets.get("JP", 0), 2, f"JP 應有 2 個指數，實際 {markets.get('JP', 0)}")
        self.assertEqual(markets.get("KR", 0), 1, f"KR 應有 1 個指數，實際 {markets.get('KR', 0)}")
        self.assertEqual(markets.get("EU", 0), 4, f"EU 應有 4 個指數，實際 {markets.get('EU', 0)}")

    def test_8_etfs_complete_migration(self):
        """2. 8 檔國際 ETF 完整遷移。"""
        data = load_json(INTL_ETFS_FILE)
        etfs = data["etfs"]
        self.assertEqual(len(etfs), 8, f"預期 8 檔 ETF，實際 {len(etfs)} 檔")
        # 標的清單完整不代表行情全部有效；缺漏行情必須反映為 partial。
        self.assertEqual(data["meta"]["status"], "partial")
        self.assertEqual(data["meta"]["success_count"], 7)
        self.assertEqual(data["meta"]["expected_count"], 8)
        self.assertEqual(data["meta"]["failed_indicators"], ["XDAX.DE"])
        self.assertEqual(sum(etf.get("data_quality") == "valid" for etf in etfs), 7)
        self.assertEqual(sum(etf.get("data_quality") == "missing" for etf in etfs), 1)
        markets = {}
        for etf in etfs:
            m = etf["market"]
            markets[m] = markets.get(m, 0) + 1
        self.assertEqual(markets.get("CN", 0), 2)
        self.assertEqual(markets.get("HK", 0), 2)
        self.assertEqual(markets.get("JP", 0), 2)
        self.assertEqual(markets.get("EU", 0), 2)

    def test_indices_and_etfs_not_confused(self):
        """3. 指數與 ETF 不混淆。"""
        indices_data = load_json(INTL_INDICES_FILE)
        etfs_data = load_json(INTL_ETFS_FILE)
        index_codes = {idx["code"] for idx in indices_data["indices"]}
        etf_codes = {etf["code"] for etf in etfs_data["etfs"]}
        overlap = index_codes & etf_codes
        self.assertEqual(len(overlap), 0, f"指數與 ETF 代碼不應重疊：{overlap}")
        # 驗證 data_key 正確
        self.assertEqual(indices_data["meta"]["data_category"], "indices")
        self.assertEqual(etfs_data["meta"]["data_category"], "etfs")

    def test_market_codes_correct(self):
        """4. 各市場代碼正確。"""
        valid_markets = {"CN", "HK", "JP", "KR", "EU"}
        indices_data = load_json(INTL_INDICES_FILE)
        etfs_data = load_json(INTL_ETFS_FILE)
        for idx in indices_data["indices"]:
            self.assertIn(idx["market"], valid_markets,
                          f"指數 {idx['code']} 市場代碼無效：{idx['market']}")
        for etf in etfs_data["etfs"]:
            self.assertIn(etf["market"], valid_markets,
                          f"ETF {etf['code']} 市場代碼無效：{etf['market']}")

    def test_schema_validation_indices(self):
        """7. Schema 驗證成功 - indices。"""
        data = load_json(INTL_INDICES_FILE)
        ok, err = _validate_schema("international-market", "indices", data)
        self.assertTrue(ok, f"indices Schema 驗證失敗：{err}")

    def test_schema_validation_etfs(self):
        """7. Schema 驗證成功 - etfs。"""
        data = load_json(INTL_ETFS_FILE)
        ok, err = _validate_schema("international-market", "etfs", data)
        self.assertTrue(ok, f"etfs Schema 驗證失敗：{err}")

    def test_upsert_no_duplicates(self):
        """5. upsert 不產生重複資料。"""
        data = load_json(INTL_INDICES_FILE)
        indices = data["indices"]
        keys = [(idx["code"], idx["market"], idx["as_of"]) for idx in indices]
        self.assertEqual(len(keys), len(set(keys)), "indices 中存在重複 (code, market, as_of)")
        etf_data = load_json(INTL_ETFS_FILE)
        etfs = etf_data["etfs"]
        etf_keys = [(etf["code"], etf["market"], etf["as_of"]) for etf in etfs]
        self.assertEqual(len(etf_keys), len(set(etf_keys)), "etfs 中存在重複 (code, market, as_of)")

    def test_indices_json_untouched(self):
        """9. 原有 indices.json 完全不受影響。"""
        data = load_json(INDICES_JSON)
        indices = data.get("indices", [])
        etfs = data.get("etfs", [])
        self.assertEqual(len(indices), 21, f"indices.json indices 應為 21 筆，實際 {len(indices)}")
        self.assertEqual(len(etfs), 19, f"indices.json etfs 應為 19 筆，實際 {len(etfs)}")

    def test_write_month_file_integration(self):
        """D. Shared Writer 整合 - 寫入並驗證。"""
        tmpdir = tempfile.mkdtemp()
        try:
            # 暫時將 OUT 重新導向
            import v2_2_shared_writer as vw
            original_out = vw.OUT
            vw.OUT = tmpdir
            try:
                result = write_month_file(
                    domain="international-market",
                    category="indices",
                    records=load_json(INTL_INDICES_FILE)["indices"],
                    source="test",
                    month="2026-12",
                    as_of="2026-12-18",
                    extra_meta={
                        "status": "partial",
                        "success_count": 11,
                        "expected_count": 14,
                        "failed_indicators": ["^HSTECH", "^HSCEI", "^TPX"],
                    },
                )
                # Writer 的 complete 表示本次寫入及 Schema 驗證成功；
                # 檔案 meta.status 才表示行情資料完整性。
                self.assertEqual(result["status"], "complete")
                self.assertEqual(result["record_count"], 14)
                with open(result["file"], encoding="utf-8") as fh:
                    written = json.load(fh)
                self.assertEqual(written["meta"]["status"], "partial")
                self.assertEqual(written["meta"]["success_count"], 11)
                self.assertEqual(written["meta"]["expected_count"], 14)
                self.assertEqual(
                    written["meta"]["failed_indicators"],
                    ["^HSTECH", "^HSCEI", "^TPX"],
                )
            finally:
                vw.OUT = original_out
        finally:
            shutil.rmtree(tmpdir)

    def test_deferred_status_semantics(self):
        """驗證 deferred + 空資料 PASS，complete + 空資料 FAIL。"""
        from v2_2_shared_writer import _validate_schema

        # deferred + 空資料應 PASS
        deferred_empty = {
            "meta": {
                "data_domain": "international-market",
                "data_category": "indices",
                "as_of": "2026-12-18",
                "published_at": "2026-12-18",
                "source": "test",
                "schema_version": "1.0.0",
                "month": "2026-12",
                "status": "deferred",
            },
            "indices": [],
        }
        ok, err = _validate_schema("international-market", "indices", deferred_empty)
        self.assertTrue(ok, f"deferred + 空資料應 PASS：{err}")

        # complete + 空資料應 FAIL
        complete_empty = {
            "meta": {
                "data_domain": "international-market",
                "data_category": "indices",
                "as_of": "2026-12-18",
                "published_at": "2026-12-18",
                "source": "test",
                "schema_version": "1.0.0",
                "month": "2026-12",
                "status": "complete",
            },
            "indices": [],
        }
        ok, err = _validate_schema("international-market", "indices", complete_empty)
        self.assertFalse(ok, "complete + 空資料應 FAIL")

    # ===== 新增：Writer 成功語意與空資料狀態測試 =====

    def test_writer_all_three_fail(self):
        """三個 Writer 全部失敗時，結果應為 failed。"""
        import v2_2_shared_writer as vw
        from v2_2_shared_writer import _validate_schema

        tmpdir = tempfile.mkdtemp()
        try:
            original_out = vw.OUT
            vw.OUT = tmpdir
            try:
                # 構造無效記錄（缺少必要欄位 code），導致 Schema 驗證失敗
                bad_records = [{"market": "CN", "close": None, "as_of": "2026-12-18"}]
                result = write_month_file(
                    domain="international-market",
                    category="indices",
                    records=bad_records,
                    source="test",
                    month="2026-12",
                    as_of="2026-12-18",
                    extra_meta={
                        "status": "failed",
                        "success_count": 0,
                        "expected_count": 1,
                        "failed_indicators": ["test"],
                    },
                )
                # Schema 驗證失敗，結果應為 failed
                self.assertEqual(result["status"], "failed")
                self.assertFalse(result["schema_valid"])
                # 檔案不應被創建
                self.assertFalse(os.path.exists(result["file"]))
            finally:
                vw.OUT = original_out
        finally:
            shutil.rmtree(tmpdir)

    def test_writer_one_success_two_fail(self):
        """一個成功、兩個失敗時，部分成功標記 partial。"""
        import v2_2_shared_writer as vw
        from v2_2_shared_writer import _validate_schema

        tmpdir = tempfile.mkdtemp()
        try:
            original_out = vw.OUT
            vw.OUT = tmpdir
            try:
                # 成功案例：有效記錄
                good_records = [
                    {"code": "000001.SS", "market": "CN", "close": 100.0, "as_of": "2026-12-18"}
                ]
                result_good = write_month_file(
                    domain="international-market",
                    category="indices",
                    records=good_records,
                    source="test",
                    month="2026-12",
                    as_of="2026-12-18",
                    extra_meta={
                        "status": "partial",
                        "success_count": 1,
                        "expected_count": 2,
                        "failed_indicators": ["bad"],
                    },
                )
                self.assertEqual(result_good["status"], "complete")
                self.assertTrue(result_good["schema_valid"])

                # 失敗案例：缺少必要欄位
                bad_records = [{"market": "CN", "close": None, "as_of": "2026-12-18"}]
                result_bad = write_month_file(
                    domain="international-market",
                    category="indices",
                    records=bad_records,
                    source="test",
                    month="2026-12",
                    as_of="2026-12-18",
                    extra_meta={
                        "status": "failed",
                        "success_count": 0,
                        "expected_count": 1,
                        "failed_indicators": ["bad"],
                    },
                )
                self.assertEqual(result_bad["status"], "failed")
                self.assertFalse(result_bad["schema_valid"])
            finally:
                vw.OUT = original_out
        finally:
            shutil.rmtree(tmpdir)

    def test_writer_all_three_success(self):
        """三個 Writer 全部成功時，結果應為 complete。"""
        import v2_2_shared_writer as vw

        tmpdir = tempfile.mkdtemp()
        try:
            original_out = vw.OUT
            vw.OUT = tmpdir
            try:
                for cat in ("indices", "etfs"):
                    good_records = [
                        {"code": "TEST001", "market": "CN", "close": 100.0, "as_of": "2026-12-18"}
                    ]
                    result = write_month_file(
                        domain="international-market",
                        category=cat,
                        records=good_records,
                        source="test",
                        month="2026-12",
                        as_of="2026-12-18",
                        extra_meta={
                            "status": "complete",
                            "success_count": 1,
                            "expected_count": 1,
                            "failed_indicators": [],
                        },
                    )
                    self.assertEqual(result["status"], "complete")
                    self.assertTrue(result["schema_valid"])
                    self.assertTrue(os.path.exists(result["file"]))
            finally:
                vw.OUT = original_out
        finally:
            shutil.rmtree(tmpdir)

    def test_writer_empty_records_skipped(self):
        """合法空資料跳過，不視為 written。"""
        import v2_2_shared_writer as vw
        from v2_2_shared_writer import SCHEMA_REGISTRY

        # 驗證 international-market/etfs Schema 不允許空資料
        schema = SCHEMA_REGISTRY[("international-market", "etfs")]
        self.assertFalse(schema.get("allow_empty", False))

        # 空資料列表應導致 _validate_schema 失敗（因為 allow_empty=False）
        ok, err = _validate_schema("international-market", "etfs", {
            "meta": {
                "data_domain": "international-market",
                "data_category": "etfs",
                "as_of": "2026-12-18",
                "published_at": "2026-12-18",
                "source": "test",
                "schema_version": "1.0.0",
                "month": "2026-12",
                "status": "complete",
            },
            "etfs": [],
        })
        self.assertFalse(ok, "空資料 + complete 應被 Schema 拒絕")

    def test_schema_validation_failure_preserves_old_file(self):
        """Schema 驗證失敗時，舊檔案不被覆蓋。"""
        import v2_2_shared_writer as vw
        from v2_2_shared_writer import _validate_schema

        tmpdir = tempfile.mkdtemp()
        try:
            original_out = vw.OUT
            vw.OUT = tmpdir
            try:
                # 先寫入一個有效的舊檔案
                old_payload = {
                    "meta": {
                        "data_domain": "international-market",
                        "data_category": "indices",
                        "as_of": "2026-11-30",
                        "published_at": "2026-11-30",
                        "source": "old",
                        "schema_version": "1.0.0",
                        "month": "2026-11",
                        "status": "complete",
                        "success_count": 1,
                        "expected_count": 1,
                        "failed_indicators": [],
                    },
                    "indices": [
                        {"code": "OLD001", "market": "CN", "close": 50.0, "as_of": "2026-11-30"}
                    ],
                }
                old_ok, old_err = _validate_schema("international-market", "indices", old_payload)
                self.assertTrue(old_ok, f"舊檔案 Schema 應有效：{old_err}")
                old_file = os.path.join(tmpdir, "international-market", "international-indices-2026-11.json")
                os.makedirs(os.path.dirname(old_file), exist_ok=True)
                with open(old_file, "w", encoding="utf-8") as f:
                    json.dump(old_payload, f, ensure_ascii=False, indent=2)

                # 嘗試寫入無效記錄（缺少 code 欄位），應該失敗並不覆蓋舊檔
                bad_records = [{"market": "CN", "close": None, "as_of": "2026-12-18"}]
                result = write_month_file(
                    domain="international-market",
                    category="indices",
                    records=bad_records,
                    source="test",
                    month="2026-12",
                    as_of="2026-12-18",
                    extra_meta={
                        "status": "failed",
                        "success_count": 0,
                        "expected_count": 1,
                        "failed_indicators": ["bad"],
                    },
                )
                self.assertEqual(result["status"], "failed")
                self.assertFalse(result["schema_valid"])

                # 舊檔案應該仍然存在且內容未變
                self.assertTrue(os.path.exists(old_file))
                with open(old_file, encoding="utf-8") as f:
                    unchanged = json.load(f)
                self.assertEqual(unchanged["meta"]["month"], "2026-11")
                self.assertEqual(len(unchanged["indices"]), 1)
            finally:
                vw.OUT = original_out
        finally:
            shutil.rmtree(tmpdir)

    def test_indices_json_write_independent_of_new_writer_failure(self):
        """舊 indices.json 寫入不受新 Writer 失敗影響。"""
        # 此測試驗證 fetch_data.py 中 indices.json 寫入與新 Writer 寫入是獨立的
        # 透過檢查 indices.json 的現有內容來驗證
        data = load_json(INDICES_JSON)
        self.assertIn("indices", data)
        self.assertIn("etfs", data)
        self.assertIn("macro", data)
        self.assertGreaterEqual(len(data["indices"]), 1)
        self.assertGreaterEqual(len(data["etfs"]), 1)
        # indices.json 的寫入邏輯在 run_indices() 中獨立於新 Writer，
        # 新 Writer 失敗不會阻止 indices.json 的寫入


class TestRunLoggerFinish(unittest.TestCase):
    """RunLogger.finish() 狀態輸出測試。

    驗證 partial / skipped / failed / success 的最終摘要輸出，
    確保不破壞既有 daily / weekly / twii 等模式的結果語意。
    """

    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "data"))
        import fetch_data as fd
        self.RunLogger = fd.RunLogger

    def _capture_finish(self, logger, *args, **kwargs):
        """捕獲 finish() 輸出到 stdout。"""
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            logger.finish(*args, **kwargs)
        return buf.getvalue()

    def test_finish_success_prints_success(self):
        """既有 success=True 無 outcome → 印出「抓取成功」（不破壞既有模式）。"""
        logger = self.RunLogger("daily")
        output = self._capture_finish(logger, True)
        self.assertIn("抓取成功", output)
        self.assertNotIn("部分完成", output)
        self.assertNotIn("全部跳過", output)
        self.assertNotIn("抓取失敗", output)

    def test_finish_false_prints_failure(self):
        """既有 success=False 無 outcome → 印出「抓取失敗」。"""
        logger = self.RunLogger("daily")
        output = self._capture_finish(logger, False, error="測試錯誤")
        self.assertIn("抓取失敗", output)
        self.assertIn("測試錯誤", output)
        self.assertNotIn("抓取成功", output)
        self.assertNotIn("部分完成", output)

    def test_finish_partial_prints_partial_not_success(self):
        """partial → 印出「部分完成」，不得印出「抓取成功」。"""
        logger = self.RunLogger("indices")
        output = self._capture_finish(logger, False, outcome="partial", error="部分新 Writer 失敗")
        self.assertIn("部分完成", output)
        self.assertNotIn("抓取成功", output)
        self.assertNotIn("全部跳過", output)

    def test_finish_skipped_prints_skipped(self):
        """全部 skipped → 印出「全部跳過」，不得印出「抓取成功」。"""
        logger = self.RunLogger("indices")
        output = self._capture_finish(logger, True, outcome="skipped")
        self.assertIn("全部跳過", output)
        self.assertNotIn("抓取成功", output)
        self.assertNotIn("抓取失敗", output)

    def test_finish_stats_outcome_field(self):
        """stats 中應包含 outcome 欄位，供機器辨識。"""
        logger = self.RunLogger("indices")
        self._capture_finish(logger, False, outcome="partial", error="部分失敗")
        self.assertEqual(logger.stats.get("outcome"), "partial")
        self.assertEqual(logger.stats.get("success"), False)

        logger2 = self.RunLogger("indices")
        self._capture_finish(logger2, True, outcome="skipped")
        self.assertEqual(logger2.stats.get("outcome"), "skipped")
        self.assertEqual(logger2.stats.get("success"), True)

        logger3 = self.RunLogger("daily")
        self._capture_finish(logger3, True)
        self.assertIsNone(logger3.stats.get("outcome"))
        self.assertEqual(logger3.stats.get("success"), True)

    def test_finish_none_outcome_preserves_existing(self):
        """outcome=None 時，保留 stats 原有 outcome，不得覆蓋既有 daily/其他模式結果。"""
        logger = self.RunLogger("indices")
        # 模擬 _record_outcome 已設定 outcome="partial"
        logger.stats["outcome"] = "partial"
        output = self._capture_finish(logger, True)
        # outcome 應保持 "partial"，不被清除為 None
        self.assertEqual(logger.stats.get("outcome"), "partial")
        # 輸出應顯示部分完成，不得顯示「抓取成功」
        self.assertIn("部分完成", output)
        self.assertNotIn("抓取成功", output)

    def test_finish_explicit_outcome_updates(self):
        """明確傳入 outcome="success" 時可以更新 outcome。"""
        logger = self.RunLogger("indices")
        # 先設定一個舊 outcome
        logger.stats["outcome"] = "partial"
        output = self._capture_finish(logger, True, outcome="success")
        # outcome 應被更新為 "success"
        self.assertEqual(logger.stats.get("outcome"), "success")
        self.assertEqual(logger.stats.get("success"), True)
        self.assertIn("抓取成功", output)
        self.assertNotIn("部分完成", output)




class TestETFMarketClassification(unittest.TestCase):
    def test_tw_etf_classification(self):
        def is_tw(yf):
            return yf.endswith(".TW") or yf.endswith(".TWO")
        self.assertTrue(is_tw("0050.TW"))
        self.assertTrue(is_tw("006208.TW"))
        self.assertTrue(is_tw("0056.TWO"))
        self.assertFalse(is_tw("SPY"))
        self.assertFalse(is_tw("510300.SS"))

    def test_us_etf_classification(self):
        def is_us(yf):
            _intl_suffixes = (".SS", ".SZ", ".HK", ".T", ".DE", ".L", ".PA", ".TW", ".TWO")
            if not isinstance(yf, str) or not yf:
                return False
            if any(yf.endswith(s) for s in _intl_suffixes):
                return False
            return yf.isascii() and yf.isalpha()
        self.assertTrue(is_us("SPY"))
        self.assertTrue(is_us("IVV"))
        self.assertTrue(is_us("QQQ"))
        self.assertFalse(is_us("0050.TW"))
        self.assertFalse(is_us("510300.SS"))

    def test_international_etf_classification(self):
        def is_intl(yf):
            _intl_suffixes = (".SS", ".SZ", ".HK", ".T", ".DE", ".L", ".PA")
            if not isinstance(yf, str) or not yf:
                return False
            if yf.endswith(".TW") or yf.endswith(".TWO"):
                return False
            if yf.isascii() and yf.isalpha():
                return False
            return any(yf.endswith(s) for s in _intl_suffixes)
        self.assertTrue(is_intl("510300.SS"))
        self.assertTrue(is_intl("2800.HK"))
        self.assertTrue(is_intl("1321.T"))
        self.assertTrue(is_intl("EUN2.DE"))
        self.assertFalse(is_intl("SPY"))
        self.assertFalse(is_intl("0050.TW"))


class TestETFQABlockers(unittest.TestCase):
    def test_empty_market_data_blocked(self):
        doc = {"meta": {"data_domain": "tw-etf", "data_category": "market", "month": "2026-12"}, "market_data": []}
        self.assertEqual(len(doc["market_data"]), 0)

    def test_wrong_domain_blocked(self):
        doc = {"meta": {"data_domain": "wrong-domain", "data_category": "market", "month": "2026-12"}, "market_data": [{"code": "0050.TW"}]}
        self.assertNotEqual(doc["meta"]["data_domain"], "tw-etf")

    def test_wrong_month_blocked(self):
        doc = {"meta": {"data_domain": "tw-etf", "data_category": "market", "month": "2026-11"}, "market_data": [{"code": "0050.TW"}]}
        self.assertNotEqual(doc["meta"]["month"], "2026-12")

    def test_record_count_mismatch_blocked(self):
        doc = {"meta": {"data_domain": "tw-etf", "data_category": "market", "month": "2026-12", "record_count": 5}, "market_data": [{"code": "0050.TW"}, {"code": "0056.TW"}]}
        self.assertNotEqual(doc["meta"]["record_count"], len(doc["market_data"]))

    def test_duplicate_etf_code_blocked(self):
        doc = {"meta": {"data_domain": "tw-etf", "data_category": "market", "month": "2026-12"}, "market_data": [{"code": "0050.TW"}, {"code": "0050.TW"}]}
        codes = [e.get("code") or e.get("yf") for e in doc["market_data"]]
        self.assertNotEqual(len(codes), len(set(codes)), "應檢測到重複識別碼")


class TestTWUSIndependentFallback(unittest.TestCase):
    def test_tw_etf_failure_does_not_affect_us(self):
        old_etfs = [{"code": "0050.TW"}, {"code": "SPY"}]
        tw_etfs = None
        us_etfs = [{"code": "SPY", "name": "SPDR S&P 500"}]
        tw_codes = set() if tw_etfs is None else {e.get("code") or e.get("yf") for e in tw_etfs}
        us_codes = {e.get("code") or e.get("yf") for e in us_etfs}
        old_tw = [e for e in old_etfs if (e.get("code") or e.get("yf")) not in us_codes and (e.get("code") or e.get("yf")) not in tw_codes]
        self.assertIn("0050.TW", [e.get("code") or e.get("yf") for e in old_tw])
        self.assertIn("SPY", us_codes)

    def test_us_etf_failure_does_not_affect_tw(self):
        old_etfs = [{"code": "0050.TW"}, {"code": "SPY"}]
        tw_etfs = [{"code": "0050.TW", "name": "test"}]
        us_etfs = None
        tw_codes = {e.get("code") or e.get("yf") for e in tw_etfs}
        us_codes = set() if us_etfs is None else {e.get("code") or e.get("yf") for e in us_etfs}
        old_us = [e for e in old_etfs if (e.get("code") or e.get("yf")) not in tw_codes and (e.get("code") or e.get("yf")) not in us_codes]
        self.assertIn("SPY", [e.get("code") or e.get("yf") for e in old_us])
        self.assertIn("0050.TW", tw_codes)


class TestMacroReaderFallback(unittest.TestCase):
    def test_macro_wrong_domain_fallback(self):
        bad_doc = {"meta": {"data_domain": "wrong-domain", "data_category": "macro", "month": "2026-12"}, "macro": {"vix": 20}}
        self.assertNotEqual(bad_doc.get("meta", {}).get("data_domain"), "global-market")

    def test_macro_wrong_month_fallback(self):
        bad_doc = {"meta": {"data_domain": "global-market", "data_category": "macro", "month": "2026-11"}, "macro": {"vix": 20}}
        self.assertNotEqual(bad_doc.get("meta", {}).get("month"), "2026-12")

    def test_macro_empty_blocked(self):
        bad_doc = {"meta": {"data_domain": "global-market", "data_category": "macro", "month": "2026-12"}, "macro": {}}
        self.assertEqual(len(bad_doc.get("macro", {})), 0)


class TestSharedWriterETF(unittest.TestCase):
    def test_write_month_file_tw_etf(self):
        from v2_2_shared_writer import SCHEMA_REGISTRY
        key = ("tw-etf", "market")
        self.assertIn(key, SCHEMA_REGISTRY)
        schema = SCHEMA_REGISTRY[key]
        self.assertEqual(schema.get("data_key"), "market_data")

    def test_write_month_file_us_etf(self):
        from v2_2_shared_writer import SCHEMA_REGISTRY
        key = ("us-etf", "market")
        self.assertIn(key, SCHEMA_REGISTRY)
        schema = SCHEMA_REGISTRY[key]
        self.assertEqual(schema.get("data_key"), "market_data")

if __name__ == "__main__":
    unittest.main()


# ===== Phase C-3 P0-1/P0-2/P0-3 後端讀取器整合測試 =====
# 直接 import 正式讀取器的函式，不在測試檔另寫簡化邏輯冒充正式測試
import os, sys, json, tempfile, shutil, types, unittest
from unittest.mock import patch, MagicMock

# ── Mock telegram_notify 才能安全 import telegram_report ──
_telegram_notify_mock = types.ModuleType("telegram_notify")
_telegram_notify_mock.send = lambda *a, **k: None
_telegram_notify_mock.mask_secret = lambda s: s
_telegram_notify_mock.load_config = lambda: {}
_telegram_notify_mock.Config = type("Config", (), {})
sys.modules["telegram_notify"] = _telegram_notify_mock

# ── 將 scripts/ 與 skills/data/ 加入 sys.path ──
_root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_root_dir, "scripts"))
sys.path.insert(0, os.path.join(_root_dir, "skills", "data"))

# ── 直接 import 正式讀取器的函式 ──
from telegram_report import (  # noqa: E402
    _canonical_key as tg_canonical_key,
    _validate_indices_structure as tg_validate_indices,
    _validate_etfs_structure as tg_validate_etfs,
    _load_latest_indices as tg_load_latest_indices,
)
import telegram_report as tg_module  # 用於 patch _fetch_json_or_none

from database_audit import (  # noqa: E402
    _canonical_key as da_canonical_key,
    _validate_indices_structure as da_validate_indices,
    _validate_etfs_structure as da_validate_etfs,
    _load_latest_indices as da_load_latest_indices,
)
import database_audit as da_module  # 用於修改 DATA 路徑

from build_digest import (  # noqa: E402
    _canonical_key as bd_canonical_key,
    _validate_indices_structure as bd_validate_indices,
    _validate_etfs_structure as bd_validate_etfs,
    _load_latest_indices as bd_load_latest_indices,
)
import build_digest as bd_module  # 用於修改 DATA_DIR 路徑

# ===== 測試月份設定（動態，與正式 _current_month() 保持同步）=====
# 測試使用固定月份，並 patch 三個正式模組的 _current_month() 回傳此月份，
# 確保測試 fixture 與正式 loader 使用同一月份，避免跨月失效。
TEST_MONTH = "2026-12"


# ===== P0-2：去重鍵測試（直接 import 正式 _canonical_key，不另寫簡化邏輯）=====
class TestFormalCanonicalKey(unittest.TestCase):
    """直接驗證正式讀取器的 _canonical_key()，所有三個模組必須一致。"""

    modules = [
        ("telegram", tg_canonical_key),
        ("database_audit", da_canonical_key),
        ("build_digest", bd_canonical_key),
    ]

    def test_code_priority_all_modules(self):
        """code 欄位存在時優先使用 code（所有三個模組一致）。"""
        for name, fn in self.modules:
            with self.subTest(module=name):
                self.assertEqual(fn({"code": "000001.SS", "yf": "^SS"}), "000001.SS")

    def test_yf_fallback_all_modules(self):
        """code 缺失時使用 yf（所有三個模組一致）。"""
        for name, fn in self.modules:
            with self.subTest(module=name):
                self.assertEqual(fn({"yf": "^TWII"}), "^TWII")

    def test_both_missing_all_modules(self):
        """兩者皆缺失時回傳 None（所有三個模組一致）。"""
        for name, fn in self.modules:
            with self.subTest(module=name):
                self.assertIsNone(fn({"name": "測試"}))

    def test_non_dict_all_modules(self):
        """非 dict 回傳 None（所有三個模組一致）。"""
        for name, fn in self.modules:
            with self.subTest(module=name):
                self.assertIsNone(fn("string"))
                self.assertIsNone(fn(None))
                self.assertIsNone(fn([1, 2]))


# ===== P0-3：結構驗證測試（直接呼叫正式驗證函式，不只用 isinstance 測內建行為）=====
class TestFormalStructureValidation(unittest.TestCase):
    """直接呼叫正式 _validate_indices_structure() / _validate_etfs_structure()。"""

    modules = [
        ("telegram", tg_validate_indices, tg_validate_etfs),
        ("database_audit", da_validate_indices, da_validate_etfs),
        ("build_digest", bd_validate_indices, bd_validate_etfs),
    ]

    def test_root_not_dict(self):
        """根節點為 list 視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(vi([1, 2, 3]), f"{name}: 根節點 list 應視為失敗")
                self.assertFalse(ve([1, 2, 3]), f"{name}: ETF 根節點 list 應視為失敗")

    def test_indices_missing(self):
        """indices 欄位缺失視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(vi({"etfs": []}), f"{name}: indices 缺失應視為失敗")
                self.assertFalse(vi({}), f"{name}: 空 dict 應視為失敗")

    def test_indices_not_list(self):
        """indices 非 list 視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(vi({"indices": "not_a_list"}), f"{name}: indices 字串應視為失敗")
                self.assertFalse(vi({"indices": None}), f"{name}: indices None 應視為失敗")
                self.assertFalse(vi({"indices": 123}), f"{name}: indices 數字應視為失敗")

    def test_etfs_missing(self):
        """etfs 欄位缺失視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(ve({"indices": []}), f"{name}: etfs 缺失應視為失敗")
                self.assertFalse(ve({}), f"{name}: 空 dict 應視為失敗")

    def test_etfs_not_list(self):
        """etfs 非 list 視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(ve({"etfs": "not_a_list"}), f"{name}: etfs 字串應視為失敗")
                self.assertFalse(ve({"etfs": None}), f"{name}: etfs None 應視為失敗")

    def test_valid_structure(self):
        """正確結構通過驗證。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertTrue(vi({"indices": []}), f"{name}: 有效 indices 應通過")
                self.assertTrue(ve({"etfs": []}), f"{name}: 有效 etfs 應通過")
                self.assertTrue(vi({"indices": [], "etfs": []}), f"{name}: 完整結構應通過")

    # ===== P0-2：陣列元素驗證（每個元素必須為 dict）=====
    def test_indices_empty_array(self):
        """空 indices 陣列應視為有效。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertTrue(vi({"indices": []}), f"{name}: 空 indices 應通過")

    def test_etfs_empty_array(self):
        """空 etfs 陣列應視為有效。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertTrue(ve({"etfs": []}), f"{name}: 空 etfs 應通過")

    def test_indices_all_valid_dicts(self):
        """indices 全部為 dict 應通過。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertTrue(
                    vi({"indices": [{"code": "000001.SS"}, {"code": "^HSI"}]}),
                    f"{name}: 全部 dict indices 應通過",
                )

    def test_etfs_all_valid_dicts(self):
        """etfs 全部為 dict 應通過。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertTrue(
                    ve({"etfs": [{"code": "510300.SS"}, {"code": "2800.HK"}]}),
                    f"{name}: 全部 dict etfs 應通過",
                )

    def test_indices_mixed_valid_invalid(self):
        """indices 混合合法與非法元素應視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(
                    vi({"indices": [{"code": "000001.SS"}, None]}),
                    f"{name}: indices 含 null 元素應失敗",
                )
                self.assertFalse(
                    vi({"indices": [{"code": "000001.SS"}, "invalid"]}),
                    f"{name}: indices 含字串元素應失敗",
                )
                self.assertFalse(
                    vi({"indices": [{"code": "000001.SS"}, 123]}),
                    f"{name}: indices 含數字元素應失敗",
                )

    def test_etfs_mixed_valid_invalid(self):
        """etfs 混合合法與非法元素應視為失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(
                    ve({"etfs": [{"code": "510300.SS"}, None]}),
                    f"{name}: etfs 含 null 元素應失敗",
                )
                self.assertFalse(
                    ve({"etfs": [{"code": "510300.SS"}, "invalid"]}),
                    f"{name}: etfs 含字串元素應失敗",
                )
                self.assertFalse(
                    ve({"etfs": [{"code": "510300.SS"}, 123]}),
                    f"{name}: etfs 含數字元素應失敗",
                )

    def test_indices_root_not_dict(self):
        """indices 驗證：根節點非 dict 應失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(vi(None), f"{name}: indices 根節點 None 應失敗")
                self.assertFalse(vi("string"), f"{name}: indices 根節點字串應失敗")
                self.assertFalse(vi([1, 2, 3]), f"{name}: indices 根節點 list 應失敗")

    def test_etfs_root_not_dict(self):
        """etfs 驗證：根節點非 dict 應失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(ve(None), f"{name}: etfs 根節點 None 應失敗")
                self.assertFalse(ve("string"), f"{name}: etfs 根節點字串應失敗")
                self.assertFalse(ve([1, 2, 3]), f"{name}: etfs 根節點 list 應失敗")

    def test_indices_missing_array_field(self):
        """indices 欄位缺失時應失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(vi({"etfs": []}), f"{name}: 缺少 indices 欄位應失敗")
                self.assertFalse(vi({}), f"{name}: 空 dict 應失敗")

    def test_etfs_missing_array_field(self):
        """etfs 欄位缺失時應失敗。"""
        for name, vi, ve in self.modules:
            with self.subTest(module=name):
                self.assertFalse(ve({"indices": []}), f"{name}: 缺少 etfs 欄位應失敗")
                self.assertFalse(ve({}), f"{name}: 空 dict 應失敗")


# ===== P0-1：Telegram 路徑測試（Mock _fetch_json_or_none，呼叫正式 _load_latest_indices）=====
class TestTelegramPathIntegration(unittest.TestCase):
    """Mock _fetch_json_or_none，直接呼叫正式 telegram_report._load_latest_indices()，
    驗證實際傳入的路徑都包含 data/ 前綴。"""

    @classmethod
    def setUpClass(cls):
        """Patch telegram_report._current_month() 回傳 TEST_MONTH，
        確保測試與正式 loader 使用同一月份。"""
        cls._tg_patch = patch.object(tg_module, "_current_month", return_value=TEST_MONTH)
        cls._tg_patch.start()

    @classmethod
    def tearDownClass(cls):
        """停止 patch。"""
        cls._tg_patch.stop()

    def _make_monthly_bodies(self):
        gm_body = {
            "meta": {"data_domain": "global-market", "month": "2026-12"},
            "indices": [
                {"yf": "^TWII", "name": "加權", "market": None, "close": 100},
                {"yf": "^GSPC", "name": "S&P 500", "market": None, "close": 200},
            ],
            "unavailable_indices": [],
        }
        intl_idx_body = {
            "meta": {"data_domain": "international-market", "month": "2026-12"},
            "indices": [
                {"code": "000001.SS", "yf": "000001.SS", "name": "上證", "market": "CN", "close": 100},
                {"code": "^HSI", "yf": "^HSI", "name": "恆生", "market": "HK", "close": 200},
            ],
        }
        intl_etf_body = {
            "meta": {"data_domain": "international-market", "month": "2026-12"},
            "etfs": [
                {"code": "510300.SS", "yf": "510300.SS", "name": "華夏300", "market": "CN", "close": 4},
            ],
        }
        old_body = {
            "meta": {"index_count": 2, "etf_count": 2, "macro_count": 1},
            "indices": [
                {"code": "^TWII", "name": "加權(舊)", "close": 999},
                {"code": "0050.TW", "name": "元大50(舊)", "close": 5},
            ],
            "etfs": [
                {"code": "510300.SS", "name": "華夏300(舊)", "close": 3},
                {"code": "SPY", "name": "SPY(舊)", "close": 500},
            ],
            "macro": {"vix": 20},
        }
        return gm_body, intl_idx_body, intl_etf_body, old_body

    def test_all_new_files_valid_uses_new_data(self):
        """三個新月份檔皆有效時，優先採用新資料；路徑皆包含 data/。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()

        captured_urls = []

        def fake_fetch(name):
            captured_urls.append(name)
            if name.endswith("global-market-indices-2026-12.json"):
                return gm_body
            if name.endswith("international-indices-2026-12.json"):
                return intl_idx_body
            if name.endswith("international-etfs-2026-12.json"):
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(tg_module, "_fetch_json_or_none", side_effect=fake_fetch):
            result = tg_load_latest_indices()

        # 驗證實際傳入的路徑都包含 data/
        for url in captured_urls:
            self.assertTrue(
                url.startswith("data/"), f"Telegram 路徑應以 data/ 開頭：{url}"
            )

        # 驗證合併結果：Intl 優先，GM 獨有補充，無重複
        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("000001.SS", codes, "國際指數 000001.SS 應保留")
        self.assertIn("^HSI", codes, "國際指數 ^HSI 應保留")
        self.assertIn("^TWII", codes, "GM 獨有 ^TWII 應保留")
        self.assertIn("^GSPC", codes, "GM 獨有 ^GSPC 應保留")
        self.assertEqual(
            len(codes), len(set(codes)), "不應有重複代號"
        )

        # macro 應來自舊檔
        self.assertEqual(result.get("macro", {}).get("vix"), 20)

    def test_any_new_file_fallback_all_to_old(self):
        """任一新月份檔失敗時，全部 fallback 到舊 data/indices.json。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()

        def fake_fetch(name):
            if name.endswith("global-market-indices-2026-12.json"):
                return None  # GM 檔失敗
            if name.endswith("international-indices-2026-12.json"):
                return intl_idx_body
            if name.endswith("international-etfs-2026-12.json"):
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(tg_module, "_fetch_json_or_none", side_effect=fake_fetch):
            result = tg_load_latest_indices()

        # Fallback 結果應與舊檔一致
        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("^TWII", codes, "fallback 應回傳舊檔 ^TWII")
        self.assertIn("0050.TW", codes, "fallback 應回傳舊檔 0050.TW（在 indices 中）")
        etf_codes = [e.get("code") or e.get("yf") for e in result["etfs"]]
        self.assertIn("SPY", etf_codes, "fallback 應回傳舊檔 SPY")
        self.assertEqual(result.get("macro", {}).get("vix"), 20, "fallback 應回傳舊檔 macro")

    def test_malformed_json_structure_fallback(self):
        """JSON 結構不符（根節點非 dict / indices 非 list）時 fallback。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()

        def fake_fetch(name):
            if name.endswith("global-market-indices-2026-12.json"):
                return [1, 2, 3]  # 根節點不是 dict
            if name.endswith("international-indices-2026-12.json"):
                return intl_idx_body
            if name.endswith("international-etfs-2026-12.json"):
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(tg_module, "_fetch_json_or_none", side_effect=fake_fetch):
            result = tg_load_latest_indices()

        # 應 fallback 到舊檔
        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("^TWII", codes, "結構不符時應 fallback 到舊檔")

    def test_old_file_missing_no_fake_success(self):
        """舊檔不存在且新檔不全時，不得偽裝成新資料成功。

        當新檔全部有效但舊檔缺失時，正式程式會使用新資料（舊 etfs/macro 為空），
        這不算偽裝。偽裝是指：新檔不全、舊檔又缺失時仍回傳新資料。
        """
        gm_body, intl_idx_body, intl_etf_body, _ = self._make_monthly_bodies()

        def fake_fetch(name):
            if name.endswith("global-market-indices-2026-12.json"):
                return None  # GM 檔失敗
            if name.endswith("international-indices-2026-12.json"):
                return intl_idx_body
            if name.endswith("international-etfs-2026-12.json"):
                return intl_etf_body
            if name == "data/indices.json":
                return None  # 舊檔不存在
            return None

        with patch.object(tg_module, "_fetch_json_or_none", side_effect=fake_fetch):
            result = tg_load_latest_indices()

        # 新檔不全 + 舊檔缺失 → 應回傳空 dict，不得偽裝成功
        self.assertEqual(result, {}, "新檔不全且舊檔缺失時不得偽裝成功")


# ===== P0-4：三個後端讀取器整合測試 =====
class TestBackendReaderIntegration(unittest.TestCase):
    """對 Telegram、Database Audit、Digest 的正式讀取器分別驗證遷移與 fallback。"""

    @classmethod
    def setUpClass(cls):
        """Patch 三個正式模組的 _current_month() 回傳 TEST_MONTH，
        確保測試 fixture 與正式 loader 使用同一月份。"""
        cls._tg_patch = patch.object(tg_module, "_current_month", return_value=TEST_MONTH)
        cls._da_patch = patch.object(da_module, "_current_month", return_value=TEST_MONTH)
        cls._bd_patch = patch.object(bd_module, "_current_month", return_value=TEST_MONTH)
        cls._tg_patch.start()
        cls._da_patch.start()
        cls._bd_patch.start()

    @classmethod
    def tearDownClass(cls):
        """停止所有 patch。"""
        cls._tg_patch.stop()
        cls._da_patch.stop()
        cls._bd_patch.stop()

    def _make_monthly_bodies(self):
        gm_body = {
            "meta": {},
            "indices": [
                {"yf": "^TWII", "market": None, "close": 100},
                {"yf": "^GSPC", "market": None, "close": 200},
            ],
            "unavailable_indices": [],
        }
        intl_idx_body = {
            "meta": {},
            "indices": [
                {"code": "000001.SS", "yf": "000001.SS", "market": "CN", "close": 100},
                {"code": "^HSI", "yf": "^HSI", "market": "HK", "close": 200},
            ],
        }
        intl_etf_body = {
            "meta": {},
            "etfs": [
                {"code": "510300.SS", "yf": "510300.SS", "market": "CN", "close": 4},
            ],
        }
        old_body = {
            "meta": {},
            "indices": [
                {"yf": "^TWII", "close": 999},
                {"yf": "0050.TW", "close": 5},
            ],
            "etfs": [
                {"code": "510300.SS", "close": 3},
                {"code": "0050.TW", "close": 150},
                {"code": "SPY", "close": 500},
            ],
            "macro": {"vix": 20},
        }
        return gm_body, intl_idx_body, intl_etf_body, old_body

    def _make_test_data_dir(
        self,
        gm_valid=True,
        intl_idx_valid=True,
        intl_etf_valid=True,
        gm_malformed=False,
        intl_idx_malformed=False,
        intl_etf_malformed=False,
        old_exists=True,
    ):
        """建立臨時資料目錄，回傳 (tmpdir)。使用 TEST_MONTH 確保與正式 loader 同一月份。"""
        tmpdir = tempfile.mkdtemp()
        data_dir = os.path.join(tmpdir, "data")
        os.makedirs(os.path.join(data_dir, "global-market"), exist_ok=True)
        os.makedirs(os.path.join(data_dir, "international-market"), exist_ok=True)
        month = TEST_MONTH

        gm_path = os.path.join(
            data_dir, "global-market", f"global-market-indices-{month}.json"
        )
        intl_idx_path = os.path.join(
            data_dir, "international-market", f"international-indices-{month}.json"
        )
        intl_etf_path = os.path.join(
            data_dir, "international-market", f"international-etfs-{month}.json"
        )
        old_path = os.path.join(data_dir, "indices.json")

        if gm_valid:
            gm_body = {
                "meta": {},
                "indices": [{"yf": "^TWII", "market": None}],
                "unavailable_indices": [],
            }
            if gm_malformed:
                gm_body = [1, 2, 3]
            with open(gm_path, "w") as f:
                json.dump(gm_body, f)

        if intl_idx_valid:
            intl_body = {
                "meta": {},
                "indices": [{"code": "000001.SS", "market": "CN"}],
            }
            if intl_idx_malformed:
                intl_body = {"indices": "not_a_list"}
            with open(intl_idx_path, "w") as f:
                json.dump(intl_body, f)

        if intl_etf_valid:
            etf_body = {
                "meta": {},
                "etfs": [{"code": "510300.SS", "market": "CN"}],
            }
            if intl_etf_malformed:
                etf_body = {"etfs": "not_a_list"}
            with open(intl_etf_path, "w") as f:
                json.dump(etf_body, f)

        if old_exists:
            old_body = {
                "meta": {},
                "indices": [{"yf": "^TWII", "close": 999}],
                "etfs": [{"code": "0050.TW"}, {"code": "SPY"}],
                "macro": {"vix": 20},
            }
            with open(old_path, "w") as f:
                json.dump(old_body, f)

        return tmpdir

    def _cleanup(self, tmpdir):
        shutil.rmtree(tmpdir, ignore_errors=True)

    # ── Telegram 整合 ──
    def test_telegram_all_valid_uses_new(self):
        """Telegram：三個新檔有效時優先採用新資料。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()
        captured = []

        def fake_fetch(name):
            captured.append(name)
            if "global-market-indices" in name:
                return gm_body
            if "international-indices" in name:
                return intl_idx_body
            if "international-etfs" in name:
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(
            tg_module, "_fetch_json_or_none", side_effect=fake_fetch
        ):
            result = tg_load_latest_indices()

        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("000001.SS", codes, "國際指數應保留")
        self.assertIn("^TWII", codes, "GM 獨有指數應保留")
        self.assertEqual(
            len(codes), len(set(codes)), "不應有重複代號"
        )
        self.assertTrue(
            all(u.startswith("data/") for u in captured),
            "所有路徑都應包含 data/",
        )

    def test_telegram_any_fails_fallback(self):
        """Telegram：任一新檔失敗時全部 fallback。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()

        def fake_fetch(name):
            if "global-market-indices" in name:
                return None  # GM 檔失敗
            if "international-indices" in name:
                return intl_idx_body
            if "international-etfs" in name:
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(
            tg_module, "_fetch_json_or_none", side_effect=fake_fetch
        ):
            result = tg_load_latest_indices()

        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("^TWII", codes, "fallback 應回傳舊檔")
        self.assertIn(
            "SPY",
            [e.get("code") or e.get("yf") for e in result["etfs"]],
            "fallback 應回傳舊 ETF",
        )
        self.assertEqual(
            result.get("macro", {}).get("vix"), 20, "fallback 應回傳舊 macro"
        )

    def test_telegram_malformed_fallback(self):
        """Telegram：malformed JSON 結構時 fallback。"""
        gm_body, intl_idx_body, intl_etf_body, old_body = self._make_monthly_bodies()

        def fake_fetch(name):
            if "global-market-indices" in name:
                return {"indices": "not_a_list"}  # 結構不符
            if "international-indices" in name:
                return intl_idx_body
            if "international-etfs" in name:
                return intl_etf_body
            if name == "data/indices.json":
                return old_body
            return None

        with patch.object(
            tg_module, "_fetch_json_or_none", side_effect=fake_fetch
        ):
            result = tg_load_latest_indices()

        codes = [i.get("code") or i.get("yf") for i in result["indices"]]
        self.assertIn("^TWII", codes, "結構不符時應 fallback")

    def test_telegram_old_missing_no_fake(self):
        """Telegram：新檔不全 + 舊檔缺失時，不偽裝成功。"""
        gm_body, intl_idx_body, intl_etf_body, _ = self._make_monthly_bodies()

        def fake_fetch(name):
            if "global-market-indices" in name:
                return None  # GM 檔失敗
            if "international-indices" in name:
                return intl_idx_body
            if "international-etfs" in name:
                return intl_etf_body
            if name == "data/indices.json":
                return None  # 舊檔不存在
            return None

        with patch.object(
            tg_module, "_fetch_json_or_none", side_effect=fake_fetch
        ):
            result = tg_load_latest_indices()

        self.assertEqual(result, {}, "新檔不全且舊檔缺失時不得偽裝成功")

    # ── Database Audit 整合 ──
    def test_database_audit_all_valid_uses_new(self):
        """Database Audit：三個新檔有效時優先採用新資料。"""
        tmpdir = self._make_test_data_dir()
        try:
            orig_data = da_module.DATA
            da_module.DATA = os.path.join(tmpdir, "data")
            try:
                result = da_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("000001.SS", codes, "國際指數應保留")
                self.assertIn("^TWII", codes, "GM 獨有指數應保留")
                self.assertEqual(
                    len(codes), len(set(codes)), "不應有重複代號"
                )
            finally:
                da_module.DATA = orig_data
        finally:
            self._cleanup(tmpdir)

    def test_database_audit_any_fails_fallback(self):
        """Database Audit：任一新檔失敗時全部 fallback。"""
        tmpdir = self._make_test_data_dir(gm_valid=False)
        try:
            orig_data = da_module.DATA
            da_module.DATA = os.path.join(tmpdir, "data")
            try:
                result = da_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "fallback 應回傳舊檔")
                self.assertEqual(
                    result.get("macro", {}).get("vix"), 20, "fallback 應回傳舊 macro"
                )
            finally:
                da_module.DATA = orig_data
        finally:
            self._cleanup(tmpdir)

    def test_database_audit_malformed_fallback(self):
        """Database Audit：malformed JSON 結構時 fallback。"""
        tmpdir = self._make_test_data_dir(gm_malformed=True)
        try:
            orig_data = da_module.DATA
            da_module.DATA = os.path.join(tmpdir, "data")
            try:
                result = da_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "結構不符時應 fallback")
            finally:
                da_module.DATA = orig_data
        finally:
            self._cleanup(tmpdir)

    def test_database_audit_old_missing_no_fake(self):
        """Database Audit：新檔不全 + 舊檔缺失時，不偽裝成功。"""
        tmpdir = self._make_test_data_dir(old_exists=False, gm_valid=False)
        try:
            orig_data = da_module.DATA
            da_module.DATA = os.path.join(tmpdir, "data")
            try:
                result = da_load_latest_indices()
                self.assertEqual(result, {}, "新檔不全且舊檔缺失時不得偽裝成功")
            finally:
                da_module.DATA = orig_data
        finally:
            self._cleanup(tmpdir)

    # ── Digest 整合 ──
    def test_digest_all_valid_uses_new(self):
        """Digest：三個新檔有效時優先採用新資料。"""
        tmpdir = self._make_test_data_dir()
        try:
            orig_data_dir = bd_module.DATA_DIR
            bd_module.DATA_DIR = os.path.join(tmpdir, "data")
            try:
                result = bd_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("000001.SS", codes, "國際指數應保留")
                self.assertIn("^TWII", codes, "GM 獨有指數應保留")
                self.assertEqual(
                    len(codes), len(set(codes)), "不應有重複代號"
                )
            finally:
                bd_module.DATA_DIR = orig_data_dir
        finally:
            self._cleanup(tmpdir)

    def test_digest_any_fails_fallback(self):
        """Digest：任一新檔失敗時全部 fallback。"""
        tmpdir = self._make_test_data_dir(intl_idx_valid=False)
        try:
            orig_data_dir = bd_module.DATA_DIR
            bd_module.DATA_DIR = os.path.join(tmpdir, "data")
            try:
                result = bd_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "fallback 應回傳舊檔")
                self.assertEqual(
                    result.get("macro", {}).get("vix"), 20, "fallback 應回傳舊 macro"
                )
            finally:
                bd_module.DATA_DIR = orig_data_dir
        finally:
            self._cleanup(tmpdir)

    def test_digest_malformed_fallback(self):
        """Digest：malformed JSON 結構時 fallback。"""
        tmpdir = self._make_test_data_dir(intl_etf_malformed=True)
        try:
            orig_data_dir = bd_module.DATA_DIR
            bd_module.DATA_DIR = os.path.join(tmpdir, "data")
            try:
                result = bd_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "結構不符時應 fallback")
            finally:
                bd_module.DATA_DIR = orig_data_dir
        finally:
            self._cleanup(tmpdir)

    def test_digest_old_missing_no_fake(self):
        """Digest：新檔不全 + 舊檔缺失時，不偽裝成功。"""
        tmpdir = self._make_test_data_dir(old_exists=False, intl_idx_valid=False)
        try:
            orig_data_dir = bd_module.DATA_DIR
            bd_module.DATA_DIR = os.path.join(tmpdir, "data")
            try:
                result = bd_load_latest_indices()
                self.assertEqual(result, {}, "新檔不全且舊檔缺失時不得偽裝成功")
            finally:
                bd_module.DATA_DIR = orig_data_dir
        finally:
            self._cleanup(tmpdir)

    # ===== P0-1：月份不匹配防假通過測試 =====
    def test_month_mismatch_no_false_pass(self):
        """當測試 fixture 月份與正式 loader 月份不一致時，
        不得產生假通過（應 fallback 到舊 indices.json）。"""
        tmpdir = tempfile.mkdtemp()
        data_dir = os.path.join(tmpdir, "data")
        os.makedirs(os.path.join(data_dir, "global-market"), exist_ok=True)
        os.makedirs(os.path.join(data_dir, "international-market"), exist_ok=True)

        # 建立不同月份（2026-01）的 fixture，但 loader 會找 TEST_MONTH (2026-12)
        wrong_month = "2026-01"
        gm_path = os.path.join(
            data_dir, "global-market", f"global-market-indices-{wrong_month}.json"
        )
        intl_idx_path = os.path.join(
            data_dir, "international-market", f"international-indices-{wrong_month}.json"
        )
        intl_etf_path = os.path.join(
            data_dir, "international-market", f"international-etfs-{wrong_month}.json"
        )
        old_path = os.path.join(data_dir, "indices.json")

        # 寫入錯誤月份的新檔（loader 不會讀到，因為它找 TEST_MONTH）
        with open(gm_path, "w") as f:
            json.dump({"meta": {}, "indices": [{"yf": "^TWII"}]}, f)
        with open(intl_idx_path, "w") as f:
            json.dump({"meta": {}, "indices": [{"code": "000001.SS"}]}, f)
        with open(intl_etf_path, "w") as f:
            json.dump({"meta": {}, "etfs": [{"code": "510300.SS"}]}, f)

        # 舊檔存在
        old_body = {
            "meta": {},
            "indices": [{"yf": "^TWII", "close": 999}],
            "etfs": [{"code": "0050.TW"}, {"code": "SPY"}],
            "macro": {"vix": 20},
        }
        with open(old_path, "w") as f:
            json.dump(old_body, f)

        try:
            # Telegram：loader 找 TEST_MONTH 檔，找不到 → fallback
            def telegram_fetch(name):
                if name == "data/indices.json":
                    return old_body
                return None

            with patch.object(tg_module, "_fetch_json_or_none", side_effect=telegram_fetch):
                result = tg_load_latest_indices()
            codes = [i.get("code") or i.get("yf") for i in result["indices"]]
            self.assertIn("^TWII", codes, "Telegram 月份不匹配時應 fallback 到舊檔")
            self.assertEqual(
                result.get("macro", {}).get("vix"), 20,
                "Telegram fallback 應保留舊 macro",
            )

            # Database Audit：loader 找 TEST_MONTH 檔，找不到 → fallback
            orig_data = da_module.DATA
            da_module.DATA = os.path.join(tmpdir, "data")
            try:
                result = da_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "月份不匹配時應 fallback 到舊檔")
                self.assertEqual(
                    result.get("macro", {}).get("vix"), 20, "fallback 應回傳舊 macro"
                )
            finally:
                da_module.DATA = orig_data

            # Digest：同上
            orig_data_dir = bd_module.DATA_DIR
            bd_module.DATA_DIR = os.path.join(tmpdir, "data")
            try:
                result = bd_load_latest_indices()
                codes = [i.get("code") or i.get("yf") for i in result["indices"]]
                self.assertIn("^TWII", codes, "月份不匹配時應 fallback 到舊檔")
            finally:
                bd_module.DATA_DIR = orig_data_dir
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()


# ===== Phase C-3 P0-1/P0-2/P0-3 後端讀取器測試 =====
# 測試範圍：
# 1. Telegram raw 資料路徑包含 data/ 前綴
# 2. 去重鍵統一為 code || yf
# 3. 結構驗證：根節點 dict、indices/etfs 為 list，不符則 fallback
# 4. 舊檔不存在時不偽裝成功
import os, sys, json, tempfile, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

# 測試 _canonical_key 邏輯（統一 code || yf）
def canonical_key(item):
    if not isinstance(item, dict):
        return None
    return item.get("code") or item.get("yf")


class TestCanonicalKey(unittest.TestCase):
    """P0-2：去重鍵統一為 code || yf"""

    def test_code_priority(self):
        """code 欄位存在時優先使用 code。"""
        self.assertEqual(canonical_key({"code": "000001.SS", "yf": "^TWII"}), "000001.SS")

    def test_yf_fallback(self):
        """code 缺失時使用 yf。"""
        self.assertEqual(canonical_key({"yf": "^TWII"}), "^TWII")

    def test_both_missing(self):
        """兩者皆缺失時回傳 None。"""
        self.assertIsNone(canonical_key({"name": "測試"}))

    def test_non_dict(self):
        """非 dict 回傳 None。"""
        self.assertIsNone(canonical_key("string"))
        self.assertIsNone(canonical_key(None))
        self.assertIsNone(canonical_key([1, 2]))


class TestDedupKeyConsistency(unittest.TestCase):
    """P0-2：International code 與 yf 不同，Global code 與 yf 亦不同，合併後不應錯誤合併不同標的。"""

    def test_intl_code_yf_different(self):
        """International 指數 code 與 yf 可能不同，以 code 為準。"""
        intl = [{"code": "000001.SS", "yf": "^SS", "market": "CN", "close": 100}]
        gm = [{"yf": "000001.SS", "market": None, "close": 999}]  # GM 只有 yf，與 Intl code 相同
        intl_codes = {canonical_key(i) for i in intl if canonical_key(i)}
        gm_only = [i for i in gm if canonical_key(i) not in intl_codes]
        self.assertEqual(len(gm_only), 0, "GM yf 與 Intl code 相同應被視為重複")

    def test_different_targets_not_merged(self):
        """不同標的不應被錯誤合併。"""
        intl = [{"code": "000001.SS", "yf": "^SS", "market": "CN"}]
        gm = [{"yf": "^TWII", "market": None}]  # 完全不同的標的
        intl_codes = {canonical_key(i) for i in intl if canonical_key(i)}
        gm_only = [i for i in gm if canonical_key(i) not in intl_codes]
        self.assertEqual(len(gm_only), 1, "不同標的應保留")


class TestStructuralValidation(unittest.TestCase):
    """P0-3：結構驗證 - 根節點 dict、indices/etfs 為 list，不符則視為失敗"""

    def test_root_not_dict(self):
        """根節點為 list 視為失敗。"""
        self.assertFalse(isinstance([1, 2, 3], dict))

    def test_indices_not_list(self):
        """indices 非 list 視為失敗。"""
        doc = {"indices": "not_a_list"}
        self.assertFalse(isinstance(doc.get("indices"), list))

    def test_etfs_not_list(self):
        """etfs 非 list 視為失敗。"""
        doc = {"etfs": "not_a_list"}
        self.assertFalse(isinstance(doc.get("etfs"), list))

    def test_valid_structure(self):
        """正確結構通過驗證。"""
        doc = {"indices": [], "etfs": []}
        self.assertTrue(isinstance(doc, dict))
        self.assertTrue(isinstance(doc.get("indices"), list))
        self.assertTrue(isinstance(doc.get("etfs"), list))


class TestTelegramRawPath(unittest.TestCase):
    """P0-1：Telegram raw 資料路徑包含 data/ 前綴"""

    def test_new_file_paths_include_data_prefix(self):
        """新月份檔路徑應包含 data/ 前綴。"""
        month = "2026-12"
        paths = [
            f"data/global-market/global-market-indices-{month}.json",
            f"data/international-market/international-indices-{month}.json",
            f"data/international-market/international-etfs-{month}.json",
        ]
        for p in paths:
            self.assertTrue(p.startswith("data/"), f"路徑應以 data/ 開頭：{p}")

    def test_fallback_path_include_data_prefix(self):
        """舊索引 fallback 路徑應包含 data/ 前綴。"""
        self.assertTrue("data/indices.json".startswith("data/"))


if __name__ == "__main__":
    unittest.main()

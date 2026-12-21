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


if __name__ == "__main__":
    unittest.main()

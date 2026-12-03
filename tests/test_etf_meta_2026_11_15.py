#!/usr/bin/env python3
"""ETF 補充資料官方自動化（2026-11-15 導入）的單元測試。

重點：
  1. TPEx `api/etfFilter` 的欄位對應（含 `rorYTD` 是**數字**而非字串的實測坑）
  2. 官方抓取失敗時的備援順序（人工 CSV → 上次結果）與「不覆寫」護欄
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))


def _load(name):
    path = os.path.join(ROOT, "skills", "data", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, path
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fme = _load("fetch_etf_meta")
pem = _load("parse_etf_meta")


def tpex_row(**over):
    base = {"issuerID": "A00009", "listingDate": "20260826", "issuerLink": "https://www.ezmoney.com.tw/",
            "stockName": "主動統一前沿科技", "totalAv": "43.78", "holders": "23,869",
            "indexName": "", "valueYTD": "171.2", "volumeYTD": "17,140,520",
            "rorYTD": 0, "stockNo": "00411A", "issuer": "統一投信"}
    base.update(over)
    return base


class TpexJsonParsing(unittest.TestCase):
    def test_field_mapping(self):
        out = fme.parse_tpex_json({"data": [tpex_row()]})
        self.assertEqual(len(out), 1)
        r = out[0]
        self.assertEqual(r["sym"], "00411A")
        self.assertEqual(r["name"], "主動統一前沿科技")
        self.assertEqual(r["market"], "TPEx")
        self.assertEqual(r["listing_date"], "2026-08-26")
        self.assertIsNone(r["tracking_index"])           # 空字串 → None（不補值）
        self.assertEqual(r["net_assets_100m"], 43.78)
        self.assertEqual(r["beneficiaries"], 23869.0)    # "23,869" 去千分位
        self.assertEqual(r["avg_value_1m"], 171.2)
        self.assertEqual(r["avg_volume"], 17140520.0)
        self.assertEqual(r["ytd_return_pct"], 0)
        self.assertEqual(r["issuer"], "統一投信")
        self.assertIsNone(r["close"])                    # 此 API 無收盤價，不重複存

    def test_numeric_ror_ytd_does_not_crash(self):
        """實測坑：rorYTD 是 int/float，不是字串。

        第一版直接把每個欄位丟給 pem._num（內部做 raw.strip()）→
        TypeError: 'int' object has no attribute 'strip'，導致 TPEx 自動抓取整批失敗。
        """
        for v in (0, 171.2, -3):
            out = fme.parse_tpex_json({"data": [tpex_row(rorYTD=v)]})
            self.assertEqual(out[0]["ytd_return_pct"], v, v)

    def test_non_code_rows_dropped(self):
        """標題／合計／空代號一律排除（沿用 parse_etf_meta._is_code 的既有語意）。

        註：6 碼數字（如權證 030123）**會**通過 `_is_code`（該函式接受 4~6 碼數字），
        但 TPEx 這支 ETF 專用 API 只會回 ETF，實務上不會出現權證，故不額外過濾。
        """
        payload = {"data": [tpex_row(), tpex_row(stockNo=""), tpex_row(stockNo="合計"),
                            tpex_row(stockNo="999")]}
        self.assertEqual([r["sym"] for r in fme.parse_tpex_json(payload)], ["00411A"])

    def test_empty_payload(self):
        for p in ({}, {"data": []}, {"data": None}, None):
            self.assertEqual(fme.parse_tpex_json(p), [])

    def test_bad_listing_date(self):
        for v in ("", "2026826", "abcdefgh"):
            out = fme.parse_tpex_json({"data": [tpex_row(listingDate=v)]})
            self.assertIsNone(out[0]["listing_date"], v)


class IndividualFeeRules(unittest.TestCase):
    def test_only_registered_symbol_receives_tiered_fee(self):
        fields = fme.compute_etf_fees(24361.001, "0050")
        self.assertEqual(fields, (0.068472, 0.027052, 0.095524))
        self.assertEqual(fme.compute_etf_fees(24361.001, "0056"), (0.300739, 0.035, 0.335739))
        self.assertEqual(fme.compute_etf_fees(24361.001, "99999"), (None, None, None))

    def test_legacy_call_without_symbol_does_not_apply_generic_rate(self):
        self.assertEqual(fme.compute_etf_fees(24361.001), (None, None, None))


class TypeHelpers(unittest.TestCase):
    def test_official_product_url_only_for_twse(self):
        self.assertEqual(
            pem.official_product_url({"market": "TWSE", "sym": "0050"}),
            "https://www.twse.com.tw/zh/ETFortune/etfInfo/0050",
        )
        self.assertIsNone(
            pem.official_product_url({"market": "TPEx", "sym": "00888"})
        )
        self.assertEqual(
            pem.official_product_url({
                "market": "TPEx", "sym": "00888",
                "source_url": "https://www.ezmoney.com.tw/",
            }),
            "https://www.ezmoney.com.tw/",
        )
        self.assertIsNone(
            pem.official_product_url({"market": "TWSE", "sym": "bad"})
        )

    def test_merge_existing_metadata_preserves_verified_fields(self):
        record = {
            "sym": "0050",
            "market": "TWSE",
            "official_url": "https://www.twse.com.tw/zh/ETFortune/etfInfo/0050",
            "official_url_type": "exchange_product",
        }
        previous = {
            "official_url": "https://www.yuantafunds.com/active/ETF0050/index.html",
            "official_url_type": "issuer_product",
            "distribution_frequency": "半年配息",
            "distribution_months": "1,7",
            "custodian_bank": "中國信託商業銀行",
            "distribution_policy_raw": "不分級別/分配(半年配)",
            "distribution_frequency_source_url": "https://www.yuantafunds.com/active/ETF0050/index.html",
            "distribution_frequency_asof": "2026-12-03",
        }
        pem.merge_existing_metadata(record, previous)
        self.assertEqual(record["official_url"], previous["official_url"])
        self.assertEqual(record["official_url_type"], "issuer_product")
        self.assertEqual(record["distribution_frequency"], "半年配息")
        self.assertEqual(record["distribution_months"], "1,7")
        self.assertEqual(record["custodian_bank"], "中國信託商業銀行")
        self.assertEqual(record["distribution_policy_raw"], "不分級別/分配(半年配)")
        self.assertEqual(record["distribution_frequency_source_url"], previous["distribution_frequency_source_url"])
        self.assertEqual(record["distribution_frequency_asof"], "2026-12-03")

    def test_merge_existing_metadata_uses_latest_tpex_issuer_link(self):
        record = {
            "sym": "00888",
            "market": "TPEx",
            "source_url": "https://www.sinopac.com/etf",
        }
        previous = {
            "official_url": "https://old-issuer.example/",
            "official_url_type": "issuer_site",
        }
        pem.merge_existing_metadata(record, previous)
        self.assertNotIn("official_url", record)
        self.assertEqual(
            pem.official_product_url(record), "https://www.sinopac.com/etf"
        )

    def test_sitca_distribution_policy_parser(self):
        html = """
        <table>
          <tr><td>1</td><td>AH11</td><td>0050</td><td>元大台灣50</td>
              <td>98764389</td><td>元大台灣卓越50基金</td>
              <td>不分級別/分配(半年配)</td></tr>
          <tr><td>2</td><td>AH21</td><td>006205</td><td>富邦上証</td>
              <td>26334740</td><td>富邦上証180基金</td>
              <td>不分級別/不分配</td></tr>
          <tr><td>3</td><td>AH11</td><td>009804</td><td>聯邦台精彩50</td>
              <td>00572518</td><td>聯邦台灣精彩50ETF基金</td>
              <td>不分級別/分配(一年兩次配息)</td></tr>
        </table>
        """
        result = fme.parse_sitca_distribution_html(html)
        self.assertEqual(result["0050"]["distribution_frequency"], "半年配息")
        self.assertEqual(result["006205"]["distribution_frequency"], "不配息")
        self.assertEqual(result["009804"]["distribution_frequency"], "半年配息")
        self.assertEqual(result["0050"]["distribution_frequency_asof"], "2026-05")
        self.assertEqual(fme._normalize_sitca_distribution("不分級別/分配(月配)"), "月配息")
        self.assertEqual(fme._normalize_sitca_distribution("不分級別/分配(季配)"), "季配息")
        self.assertEqual(fme._normalize_sitca_distribution("不分級別/分配(年配)"), "年配息")
        self.assertEqual(fme._normalize_sitca_distribution("不分級別/分配(其他)"), "其他（官方未分類）")

    def test_num_safe(self):
        self.assertEqual(fme._n("1,234.5"), 1234.5)
        self.assertEqual(fme._n(7), 7)
        self.assertIsNone(fme._n(None))
        self.assertIsNone(fme._n(True))
        self.assertIsNone(fme._n(float("nan")))
        self.assertIsNone(fme._n("-"))

    def test_str_safe(self):
        self.assertEqual(fme._s("  x "), "x")
        self.assertIsNone(fme._s(""))
        self.assertIsNone(fme._s(None))
        self.assertEqual(fme._s(123), "123")


class GuardsAndFallback(unittest.TestCase):
    """以臨時目錄驗證護欄與備援（不動到真的 data/）。"""

    # 注意：必須 patch `fme.pem`（fetch_etf_meta 實際使用的那個模組物件），
    # 不能 patch 測試檔自行載入的 pem —— 那是**另一份模組實例**，改了不會生效
    # （第一版就是這樣寫，結果測試偷偷讀了真的 data/raw/*.csv，看起來「通過」但沒測到東西）。
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="etfmeta_")
        self._saved = (fme.OUT_PATH, fme.RAW, fme.http_get,
                       fme.pem.TWSE_CSV, fme.pem.TPEX_CSV, fme.pem.parse_tpex)
        fme.OUT_PATH = os.path.join(self.tmp, "etf-meta.json")
        fme.RAW = self.tmp
        fme.pem.TWSE_CSV = os.path.join(self.tmp, "twse_etf.csv")
        fme.pem.TPEX_CSV = os.path.join(self.tmp, "tpex_etf.csv")

    def tearDown(self):
        (fme.OUT_PATH, fme.RAW, fme.http_get,
         fme.pem.TWSE_CSV, fme.pem.TPEX_CSV, fme.pem.parse_tpex) = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    # 必須含真實表頭關鍵字（fetch_twse 會擋掉不含「受益人數」的回應，避免把錯誤頁存成 CSV）
    TWSE_CSV_BODY = ("ETF 投資篩選器\n"
                     "\"股票代號\",\"ETF名稱\",\"上市日期\",\"標的指數\",\"資產規模(億元)\",\"收盤價\","
                     "\"年初至今日均成交值(百萬元)\",\"年初至今日均成交量(股)\",\"受益人數(人)\","
                     "\"發行人\",\"\"\n"
                     "=\"0050\",\"元大台灣50\",\"2003.06.25\",\"\",\"1\",\"100\",\"1\",\"1\",\"1\","
                     "\"元大投信\",\"\"\n")

    def _write_prev(self, twse_n, tpex_n):
        etfs = ([{"sym": f"{1000 + i:04d}", "market": "TWSE", "name": "t"} for i in range(twse_n)]
                + [{"sym": f"{2000 + i:04d}", "market": "TPEx", "name": "p"} for i in range(tpex_n)])
        doc = {"meta": {"as_of": "2026-11-02", "count": len(etfs)}, "etfs": etfs}
        json.dump(doc, open(fme.OUT_PATH, "w", encoding="utf-8"), ensure_ascii=False)
        return doc

    def test_all_sources_fail_falls_back_to_previous(self):
        """官方與人工 CSV 皆失敗 → 沿用上次結果（e0397e11 引入的三層 fallback）。

        Phase 10.2 對齊現行語意：來源全掛時管線不中斷（rc=0），但 etfs 內容必須
        完全沿用上次結果（資料不丟），且 provenance 必須誠實標記 previous。
        （原版期望 rc=2 中止——該行為已被「沿用上次結果」分支取代。）
        """
        prev = self._write_prev(100, 100)
        fme.http_get = lambda *a, **k: (_ for _ in ()).throw(OSError("boom"))
        fme.pem.parse_tpex = lambda: []  # 人工 CSV 也無效（setUp 已將 CSV 路徑指到空 tmp）
        rc = fme.main()
        self.assertEqual(rc, 0, "沿用上次結果時管線不中斷")
        doc = json.load(open(fme.OUT_PATH, encoding="utf-8"))
        # 沿用紀錄會補齊 schema 欄位（如 management_fee=None）→ 以標的集合＋market 驗證「資料不丟」
        self.assertEqual(sorted(e["sym"] for e in doc["etfs"]),
                         sorted(e["sym"] for e in prev["etfs"]), "沿用上次結果：標的集合不得變")
        old_by_sym = {e["sym"]: e["market"] for e in prev["etfs"]}
        for e in doc["etfs"]:
            self.assertEqual(e.get("market"), old_by_sym.get(e["sym"]), f"{e['sym']} market 不得變")
        self.assertEqual(doc["meta"]["provenance"]["TWSE"], "previous")
        self.assertEqual(doc["meta"]["provenance"]["TPEx"], "previous")

    def test_per_market_guard_catches_one_sided_failure(self):
        """逐市場護欄：來源全掛時，不可寫出 TWSE 空掉的檔（沿用上次而非空檔）。

        這是第一版的漏洞——只看總數的話，「TWSE 0 檔 + TPEx 118 檔」會通過，
        前端會整批少掉上市 ETF。現行為：TWSE 失敗 → 沿用上次 100 檔（不為空）。
        """
        prev = self._write_prev(100, 100)
        fme.http_get = lambda *a, **k: (_ for _ in ()).throw(OSError("twse only down"))
        rc = fme.main()
        self.assertEqual(rc, 0)
        doc = json.load(open(fme.OUT_PATH, encoding="utf-8"))
        twse = [e for e in doc["etfs"] if e.get("market") == "TWSE"]
        self.assertEqual(len(twse), 100, "TWSE 必須沿用上次 100 檔，不得寫出空檔")
        self.assertEqual([e["sym"] for e in twse], [e["sym"] for e in prev["etfs"] if e.get("market") == "TWSE"])

    def test_tpex_falls_back_to_previous_result(self):
        """TPEx 掛掉但上次結果可用 → 沿用上次（provenance=previous），TWSE 正常 → 可寫入。"""
        self._write_prev(1, 1)
        fme.http_get = (lambda url, *a, **k: self.TWSE_CSV_BODY.encode("cp950")
                        if "etfExcel" in url else (_ for _ in ()).throw(OSError("tpex down")))
        rc = fme.main()
        self.assertEqual(rc, 0)
        doc = json.load(open(fme.OUT_PATH, encoding="utf-8"))
        self.assertEqual(doc["meta"]["provenance"], {"TWSE": "auto", "TPEx": "previous"})
        self.assertTrue(any("沿用上次結果" in n for n in doc["meta"]["log"]), doc["meta"]["log"])
        self.assertEqual(doc["meta"]["counts"], {"TWSE": 1, "TPEx": 1})

    def test_points_to_expected_endpoints(self):
        self.assertIn("ETFortune/etfExcel", fme.TWSE_CSV_URL)
        self.assertIn("info.tpex.org.tw/api/etfFilter", fme.TPEX_API_URL)


if __name__ == "__main__":
    unittest.main()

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
from unittest.mock import patch
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import csv
from etf_fee_rules import FEE_RULES, calculate_effective_fee, compute_fee_fields
import schema_validator as sv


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
        self.assertEqual(fme.compute_etf_fees(24361.001, "0056"), (0.3, 0.035, 0.335))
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


# ── 合併自 test_etf_fee_rules.py（PR-4）──
class TieredFeeTests(unittest.TestCase):
    def test_0050_cumulative_rate_at_current_aum(self):
        # 試算規模 24,361.001 億元；每級距分別計算後除以基金總規模。
        fields = compute_fee_fields("0050", 24361.001, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.068472)
        self.assertEqual(fields["custody_fee"], 0.027052)
        self.assertEqual(fields["total_fee"], 0.095524)
        self.assertEqual(fields["fee_type"], "tiered")
        self.assertIs(fields["fee_verified"], True)
        self.assertEqual(fields["fee_calculation_basis_aum_100m"], 24361.001)

    def test_0050_thresholds_are_marginal(self):
        mgmt = compute_fee_fields("0050", 1000)["management_fee"]
        self.assertEqual(mgmt, 0.15)
        mgmt_above = compute_fee_fields("0050", 5000)["management_fee"]
        self.assertEqual(mgmt_above, 0.11)
        mgmt_10000 = compute_fee_fields("0050", 10000)["management_fee"]
        self.assertEqual(mgmt_10000, 0.095)

    def test_009808_official_tiered_rule(self):
        fields = compute_fee_fields("009808", 10, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.15)
        self.assertEqual(fields["custody_fee"], 0.035)
        self.assertEqual(fields["total_fee"], 0.185)
        self.assertEqual(fields["fee_type"], "tiered")
        self.assertIs(fields["fee_verified"], True)

    def test_00878_and_00919_official_fee_rules(self):
        a = compute_fee_fields("00878", 3000, "2026-12-03")
        # 2026-12-23 依公開說明書更正：逾 50 億元時整體適用 0.25%（非分段累進），保管費 0.035%
        self.assertEqual(a["management_fee"], 0.25)
        self.assertEqual(a["custody_fee"], 0.035)
        self.assertEqual(a["total_fee"], 0.285)
        self.assertEqual(a["fee_type"], "tiered")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("00919", 6000, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.3)
        self.assertEqual(b["custody_fee"], 0.035)
        self.assertEqual(b["total_fee"], 0.335)
        self.assertEqual(b["fee_type"], "fixed")
        self.assertIs(b["fee_verified"], True)

    def test_0056_and_00713_yuanta_tiered_fees(self):
        # 公開說明書（2026-09）寫「逾…億元時，按…計算」：整體適用該級費率，不是分段累進
        a = compute_fee_fields("0056", 7550, "2026-12-03")
        self.assertEqual(a["management_fee"], 0.30)
        self.assertEqual(a["custody_fee"], 0.035)
        self.assertEqual(a["total_fee"], 0.335)
        self.assertEqual(a["fee_type"], "tiered")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("00713", 1003.38, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.30)
        self.assertEqual(b["custody_fee"], 0.035)
        self.assertEqual(b["total_fee"], 0.335)
        self.assertEqual(b["fee_type"], "tiered")
        self.assertIs(b["fee_verified"], True)

    def test_006204_sinopac_fixed_fees(self):
        fields = compute_fee_fields("006204", 3, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.32)
        self.assertEqual(fields["custody_fee"], 0.035)
        self.assertEqual(fields["total_fee"], 0.355)
        self.assertEqual(fields["fee_type"], "fixed")
        self.assertIs(fields["fee_verified"], True)

    def test_00401a_and_009818_fixed_fees(self):
        a = compute_fee_fields("00401A", 43, "2026-12-03")
        self.assertEqual(a["management_fee"], 0.6)
        self.assertEqual(a["custody_fee"], 0.045)
        self.assertEqual(a["total_fee"], 0.645)
        self.assertEqual(a["fee_type"], "fixed")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("009818", 8, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.3)
        self.assertEqual(b["custody_fee"], 0.17)
        self.assertEqual(b["total_fee"], 0.47)

    def test_00982t_unknown_custody_fee_remains_null(self):
        fields = compute_fee_fields("00982T", 2, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.8)
        self.assertIsNone(fields["custody_fee"])
        self.assertIsNone(fields["total_fee"])

    def test_new_official_fixed_fee_rules(self):
        expected = {
            "00419A": (0.80, 0.04, 0.84),
            "00420A": (0.99, 0.15, 1.14),
            "009833": (0.60, 0.15, 0.75),
        }
        for sym, values in expected.items():
            fields = compute_fee_fields(sym, 5, "2026-12-03")
            self.assertEqual(
                (fields["management_fee"], fields["custody_fee"], fields["total_fee"]),
                values)
            self.assertIs(fields["fee_verified"], True)
            self.assertTrue(fields["fee_source_url"].startswith("https://"))

    def test_blackrock_aum_threshold_is_not_marginal_cumulative(self):
        for sym in ("009834", "009835"):
            small = compute_fee_fields(sym, 5, "2026-12-03")
            self.assertEqual(
                (small["management_fee"], small["custody_fee"], small["total_fee"]),
                (0.78, 0.12, 0.90))
            self.assertEqual(small["management_fee_method"], "aum_threshold")
            self.assertEqual(small["custody_fee_method"], "aum_threshold")
            large = compute_fee_fields(sym, 150, "2026-12-03")
            self.assertEqual(
                (large["management_fee"], large["custody_fee"], large["total_fee"]),
                (0.68, 0.10, 0.78))

        self.assertEqual(compute_fee_fields("009834", 100)["management_fee"], 0.78)
        self.assertEqual(compute_fee_fields("009834", 100.001)["management_fee"], 0.68)

    def test_009830_custody_fee_aum_threshold_boundary(self):
        # 官方規則（中信投信商品頁）：保管費 ≤100 億 0.15%、>100 億 0.12%；
        # 經理費固定 0.65%。邊界含 100 億（官方「含/不含」用字）。
        cases = [(99.99, 0.15), (100, 0.15), (100.01, 0.12)]
        for aum, expected_custody in cases:
            fields = compute_fee_fields("009830", aum)
            self.assertEqual(fields["management_fee"], 0.65)
            self.assertEqual(fields["custody_fee"], expected_custody)
            self.assertEqual(fields["custody_fee_method"], "aum_threshold")

    def test_unknown_etf_does_not_inherit_0050_rule(self):
        fields = compute_fee_fields("99999", 24361.001)
        self.assertIsNone(fields["management_fee"])
        self.assertIsNone(fields["custody_fee"])
        self.assertIsNone(fields["total_fee"])
        self.assertEqual(fields.get("fee_type", "unknown"), "unknown")
        self.assertIsNone(fields.get("fee_tiers"))

    def test_missing_or_invalid_aum_stays_null(self):
        for aum in (None, 0, -1, "not-a-number"):
            fields = compute_fee_fields("0050", aum)
            self.assertIsNone(fields["management_fee"])
            self.assertIsNone(fields["custody_fee"])
            self.assertIsNone(fields["total_fee"])

    def test_empty_tiers_stay_null(self):
        self.assertIsNone(calculate_effective_fee(1000, []))


class FixedFeeNoAumTests(unittest.TestCase):
    """2026-12-05：fixed 單一固定費率不依賴 AUM（U 尾六檔實證修復）。

    修復前：_calculate_rule_fee 的 fixed 落入 calculate_effective_fee，AUM=None
    使已驗證固定費率三欄全 null（fee_verified=true 卻無費率的矛盾狀態）。
    """

    U6_EXPECTED = {
        "00635U": (1.00, 0.15, 1.15),
        "00642U": (1.00, 0.15, 1.15),
        "00682U": (0.50, 0.15, 0.65),
        "00693U": (1.00, 0.15, 1.15),
        "00738U": (1.00, 0.15, 1.15),
        "00763U": (1.00, 0.15, 1.15),
    }

    def test_fixed_fee_works_without_aum(self):
        for sym, values in self.U6_EXPECTED.items():
            fields = compute_fee_fields(sym, None)
            self.assertEqual(
                (fields["management_fee"], fields["custody_fee"], fields["total_fee"]),
                values, sym)

    def test_fixed_fee_independent_of_aum(self):
        for sym, values in self.U6_EXPECTED.items():
            for aum in (1, 100, 99999.5):
                fields = compute_fee_fields(sym, aum)
                self.assertEqual(
                    (fields["management_fee"], fields["custody_fee"], fields["total_fee"]),
                    values, f"{sym} aum={aum}")

    def test_aum_threshold_still_requires_aum(self):
        # aum_threshold 原有邏輯不變：無 AUM 無法選級距 → null（不得跟著 fixed 一起放寬）
        for sym in ("009834", "009835"):
            fields = compute_fee_fields(sym, None)
            self.assertIsNone(fields["management_fee"])
            self.assertIsNone(fields["custody_fee"])
            self.assertIsNone(fields["total_fee"])

    def test_marginal_cumulative_still_requires_aum(self):
        # 邊際累進原有邏輯不變
        fields = compute_fee_fields("0050", None)
        self.assertIsNone(fields["management_fee"])
        self.assertIsNone(fields["total_fee"])

    def test_u6_meta_and_csv_fee_fields_consistent(self):
        # 資料檔回歸防護：六檔 Meta 與 CSV 費率欄位須一致、非空、且等於登錄規則
        meta = {e["sym"]: e for e in json.load(open(
            os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8"))["etfs"]}
        with open(os.path.join(ROOT, "data", "etf-fees.csv"), encoding="utf-8-sig") as f:
            rows = {r["sym"]: r for r in csv.DictReader(f)}
        for sym, values in self.U6_EXPECTED.items():
            m, r = meta[sym], rows[sym]
            self.assertEqual(
                (m["management_fee"], m["custody_fee"], m["total_fee"]), values, sym)
            self.assertEqual(
                (float(r["current_mgmt"]), float(r["current_cust"]), float(r["current_total"])),
                values, sym)
            self.assertTrue(m.get("fee_verified"), sym)
            self.assertTrue(str(m.get("fee_verified_url", "")).startswith("https://"), sym)

    def test_fee_verified_requires_registered_rule_and_source(self):
        # fee_verified=true 必須有登錄規則、來源 URL 與非 null 費率（不可空頭驗證）
        etfs = json.load(open(
            os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8"))["etfs"]
        checked = 0
        for e in etfs:
            if e.get("fee_verified"):
                sym = e["sym"]
                self.assertIn(sym, FEE_RULES, f"{sym} fee_verified=true 但無登錄規則")
                self.assertTrue(FEE_RULES[sym].get("fee_source_url"), f"{sym} 規則缺來源 URL")
                self.assertIsNotNone(e.get("total_fee"), f"{sym} fee_verified=true 但 total_fee=null")
                checked += 1
        self.assertGreaterEqual(checked, 20)  # 既有 15−00982T（custody 未確認降級）＋U6 6


# ── 合併自 test_phase_b_fee_mapping.py（PR-4）──
_spec = importlib.util.spec_from_file_location(
    "btb", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "build_tw_etf_b.py"))
assert _spec and _spec.loader, "build_tw_etf_b.py spec 載入失敗"
btb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(btb)
def rule(url=None, verified=True):
    return {"fee_type": "fixed", "management_fee_method": "fixed", "custody_fee_method": "fixed",
            "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
            "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
            "fee_source": "官方說明書", "fee_source_url": url, "fee_verified": verified}


def comp(url=None, vat=None, status="partial"):
    return {"method": "fixed", "rate_pct": 1.0, "tiers": [], "verification_status": status,
            "source_url": url, "source_date": None, "verified_at": vat, "notes": None}


class FallbackFunctionTests(unittest.TestCase):
    """直接呼叫正式 apply_verified_fallback()。"""

    def test_01_rule_url_invalid_verified_url_fallback(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url=None), comp(), {"fee_verified_url": "https://mopsov.twse.com.tw/x",
                                     "fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["source_url"], "https://mopsov.twse.com.tw/x")
        self.assertEqual(mg["verified_at"], "2026-12-05")

    def test_02_valid_rule_source_not_overwritten(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url="https://rules.official/page"), comp(),
            {"fee_verified_url": "https://manual.example"})
        self.assertEqual(mg["source_url"], "https://rules.official/page")

    def test_03_fee_verified_at_mapped(self):
        mg, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["verified_at"], "2026-12-05")

    def test_04_verified_at_invalid_format_not_mapped(self):
        mg, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_at": "05-12-2026"})
        self.assertIsNone(mg["verified_at"], "非 ISO 格式不補")

    def test_05_no_values_no_fabrication(self):
        mg, _ = btb.apply_verified_fallback(
            comp(), comp(), {"fee_verified_url": None, "fee_verified_at": None})
        self.assertIsNone(mg["source_url"])
        self.assertIsNone(mg["verified_at"])

    def test_06_status_not_upgraded(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url=None, status="partial"),
            comp(), {"fee_verified_url": "https://x.example", "fee_verified_at": "2026-12-05"})
        self.assertEqual(mg["verification_status"], "partial", "補值不升級——升級待 fees-ssot 吸收")

    def test_07_fee_source_url_semantics_separate(self):
        mg, _ = btb.apply_verified_fallback(
            comp(url="https://rules.official/page"), comp(),
            {"fee_verified_url": "https://manual.example"})
        self.assertEqual(mg["source_url"], "https://rules.official/page")

    def test_08_cross_sym_no_pollution(self):
        mg_a, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_url": "https://a.example"})
        self.assertEqual(mg_a["source_url"], "https://a.example")
        mg_b, _ = btb.apply_verified_fallback(comp(), comp(), {"fee_verified_url": None})
        self.assertIsNone(mg_b["source_url"], "不同代碼不互相污染")

    def test_09_real_rule_00635U_semantics(self):
        c = btb.fee_component_from_rule(btb.FEE_RULES["00635U"], "management")
        self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/mops/web/t57sb01_q7")
        self.assertEqual(c["verification_status"], "partial", "FEE_RULES 無日期→partial（既有設計）")


class BuildMetaIntegrationTests(unittest.TestCase):
    """整合測試：驗證 fallback 真正進入正式 build_meta() 輸出。"""

    def _meta_doc(self, rows):
        return {"meta": {"count": len(rows)}, "etfs": rows}

    def test_10_fallback_reaches_build_meta_output(self):
        # 無 FEE_RULES 登錄的 sym：fee_component_from_rule 產生無效 component → fallback 觸發
        mk = {"sym": "TEST1X", "name": "測試用未登錄 ETF", "market": "TWSE",
              "fee_verified_url": "https://mopsov.twse.com.tw/q7",
              "fee_verified_at": "2026-12-05",
              "fee_verified_source": "發行投信官方（基金公開說明書）",
              "net_assets_100m": 45.2}
        doc, _ = btb.build_meta(self._meta_doc([mk]))
        fund = doc["funds"]["TEST1X"]
        for c in (fund["management_fee"], fund["custody_fee"]):
            self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/q7",
                             "fallback 必須進入正式 build_meta 輸出")
            self.assertEqual(c["verified_at"], "2026-12-05")
            self.assertEqual(c["verification_status"], "unknown",
                             "無規則 sym 本為 unknown——fallback 補值不更動 status（忠實原則）")

    def test_11_verified_source_lands_in_legacy(self):
        mk = {"sym": "00635U", "name": "元大標普油金", "market": "TWSE",
              "fee_verified_url": "https://mopsov.twse.com.tw/q7",
              "fee_verified_at": "2026-12-05",
              "fee_verified_source": "發行投信官方（基金公開說明書 115年9月版）",
              "net_assets_100m": 45.2}
        doc, _ = btb.build_meta(self._meta_doc([mk]))
        fund = doc["funds"]["00635U"]
        self.assertIn("legacy", fund, "fee_verified_source 無 fee_component 對應欄位→legacy 留痕")
        self.assertEqual(fund["legacy"]["fee_verified_source"], "發行投信官方（基金公開說明書 115年9月版）")
        self.assertEqual(fund["legacy"]["fee_verified_url"], "https://mopsov.twse.com.tw/q7")
        self.assertNotIn("fee_verified_source", fund, "正式欄位區不含 legacy 命名")

    def test_12_no_legacy_when_no_fields(self):
        doc, _ = btb.build_meta(self._meta_doc([{"sym": "00878", "name": "國泰永續高股息", "market": "TWSE",
                                                 "net_assets_100m": 100.0}]))
        self.assertNotIn("legacy", doc["funds"]["00878"], "無驗證欄位不得憑空建立 legacy")

    def test_13_real_meta_doc_00635U_end_to_end(self):
        # 不再依賴 git 歷史（CI checkout 為淺層，cd3415cf 不存在）：改讀 fixture。
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                          "etf-meta-00635U-cd3415cf.json")
        if not os.path.exists(fx):
            self.skipTest("缺 tests/fixtures/etf-meta-00635U-cd3415cf.json（自 commit cd3415cf 匯出 00635U 那一筆）")
        with open(fx, encoding="utf-8") as fh:
            e = next(x for x in json.load(fh)["etfs"] if x["sym"] == "00635U")
        doc, _ = btb.build_meta(self._meta_doc([e]))
        c = doc["funds"]["00635U"]["management_fee"]
        # 規則來源（fee_source_url=...t57sb01_q7）有效 → 優先，不被舊檔 fee_verified_url（..._q）覆蓋
        self.assertEqual(c["source_url"], "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
                         "有效的規則來源不得被覆蓋")
        self.assertEqual(c["verified_at"], "2026-12-05")
        # legacy 留痕：舊檔原始驗證 URL **原值原樣**存查（與規則來源並存、不作為權威）
        self.assertEqual(doc["funds"]["00635U"]["legacy"]["fee_verified_url"], e["fee_verified_url"])
        self.assertEqual(doc["funds"]["00635U"]["legacy"]["fee_verified_source"],
                         "發行投信官方（基金公開說明書 115年9月版；街口含官網產品頁）")

    def test_14_other_metadata_unaffected(self):
        e = {"sym": "0050", "name": "元大台灣50", "market": "TWSE", "issuer": "元大投信",
             "net_assets_100m": 3000.0, "listing_date": "2003-06-30",
             "fee_verified_url": "https://old.example"}
        doc, _ = btb.build_meta(self._meta_doc([e]))
        f = doc["funds"]["0050"]
        self.assertEqual(f["identification"]["name"], "元大台灣50")
        self.assertEqual(f["identification"]["issuer"], "元大投信")
        self.assertEqual(f["identification"]["listing_date"], "2003-06-30")
        self.assertEqual(f["aum"]["net_assets_100m"], 3000.0)


class HoldingsStatusDerivation(unittest.TestCase):
    def test_full_partial_stale_and_pending_states(self):
        etfs = [
            {"sym": "009834", "issuer": "貝萊德投信"},
            {"sym": "009804", "issuer": "聯邦投信"},
            {"sym": "009822", "issuer": "華南永昌投信"},
            {"sym": "009818", "issuer": "華南永昌投信"},
            {"sym": "009830", "issuer": "中信投信"},
        ]
        holdings = {
            "009834": {"src": "BLACKROCK", "asof": "2026-12-10", "n": 2,
                       "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
            "009804": {"src": "USITC", "asof": "2026-12-16", "n": 2,
                       "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
            "009822": {"src": "HUA NAN", "asof": "2026-05-22", "n": 2,
                       "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
            "009818": {"src": "MONEYDJ_ALL", "asof": "2026-12-17", "n": 2,
                       "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
        }
        counts = fme.apply_holdings_status(
            etfs, {"holdings": holdings}, {"update_state": {}}, today="2026-12-20"
        )
        actual = {row["sym"]: (row["holdings_status"], row["holdings_asof"]) for row in etfs}
        self.assertEqual(actual["009834"], ("available", "2026-12-10"))
        self.assertEqual(actual["009804"], ("available_partial", "2026-12-16"))
        self.assertEqual(actual["009822"], ("stale", "2026-05-22"))
        self.assertEqual(actual["009818"], ("available_partial", "2026-12-17"))
        self.assertEqual(actual["009830"], ("pending_disclosure", None))
        self.assertEqual(counts, {
            "available": 1, "available_partial": 2, "stale": 1, "pending_disclosure": 1
        })

    def test_source_failure_is_current_period_and_issuer_scoped(self):
        etfs = [
            {"sym": "00636", "issuer": "國泰投信"},
            {"sym": "0050", "issuer": "元大投信"},
            {"sym": "009830", "issuer": "中信投信"},
        ]
        holdings = {"holdings": {
            "00636": {"src": "CATHAY", "asof": "2026-12-03", "n": 2,
                      "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
            "0050": {"src": "BLACKROCK", "asof": "2026-12-10", "n": 2,
                     "n_listed": 2, "items": [["AAA", "A", 50], ["BBB", "B", 50]]},
        }}
        fetch_log = {"update_state": {"tw-etf-holdings": {
            "period": "2026-12-H2", "status": "partial", "failed_sources": ["cathay"],
            "sources": {"cathay": {"period": "2026-12-H2", "status": "failed"}}
        }}}
        fme.apply_holdings_status(etfs, holdings, fetch_log, today="2026-12-20")
        actual = {row["sym"]: row["holdings_status"] for row in etfs}
        self.assertEqual(actual, {
            "00636": "source_failed", "0050": "available", "009830": "pending_disclosure"
        })

    def test_source_failure_ignored_when_other_source_kept_data_fresh(self):
        etfs = [{"sym": "00899", "issuer": "富蘭克林華美"}, {"sym": "00905", "issuer": "富蘭克林華美"}]
        entry = {"src": "MONEYDJ_ALL", "n": None, "n_listed": 1, "items": [["AAA", "A", 100]]}
        holdings = {"holdings": {"00899": {**entry, "asof": "2026-12-18"}, "00905": {**entry, "asof": "2026-12-01"}}}
        fetch_log = {"update_state": {"tw-etf-holdings": {
            "period": "2026-12-H2", "failed_sources": ["ftft"],
            "sources": {"ftft": {"period": "2026-12-H2", "status": "failed"}}
        }}}
        fme.apply_holdings_status(etfs, holdings, fetch_log, today="2026-12-20")
        self.assertEqual([e["holdings_status"] for e in etfs], ["available_partial", "source_failed"])

    def test_cathay_partial_failure_marks_only_failed_symbols(self):
        def entry(**extra):
            return dict({"src": "MONEYDJ_ALL", "asof": "2026-12-18", "n": 1,
                         "n_listed": 1, "items": [["AAA", "A", 100]]}, **extra)
        etfs = [{"sym": "00636", "issuer": "國泰投信"}, {"sym": "00878", "issuer": "國泰投信"}]
        holdings = {"holdings": {"00636": entry(stale=True), "00878": entry()}}
        fetch_log = {"update_state": {"tw-etf-holdings": {
            "period": "2026-12-H2", "failed_sources": ["cathay"],
            "sources": {"cathay": {"period": "2026-12-H2", "status": "failed", "failed_symbols": ["00636"]}}
        }}}
        fme.apply_holdings_status(etfs, holdings, fetch_log, today="2026-12-20")
        self.assertEqual(etfs[0]["holdings_status"], "source_failed")
        self.assertNotEqual(etfs[1]["holdings_status"], "source_failed")

    def test_active_failure_marks_only_reported_symbols(self):
        etfs = [
            {"sym": "00419A", "issuer": "施羅德投信"},
            {"sym": "00420A", "issuer": "其他投信"},
        ]
        fetch_log = {"update_state": {"tw-etf-holdings": {
            "period": "2026-12-H2", "sources": {
                "active": {"period": "2026-12-H2", "status": "failed",
                           "failed_symbols": ["00419A"]}
            }
        }}}
        fme.apply_holdings_status(
            etfs, {"holdings": {}}, fetch_log, today="2026-12-20"
        )
        actual = {row["sym"]: row["holdings_status"] for row in etfs}
        self.assertEqual(actual, {
            "00419A": "source_failed", "00420A": "pending_disclosure"
        })

    def test_suspended_override_requires_official_evidence(self):
        etfs = [
            {"sym": "009830", "issuer": "中信投信"},
            {"sym": "009831", "issuer": "中信投信"},
        ]
        previous = [
            {"sym": "009830", "holdings_status": "suspended_not_applicable",
             "holdings_status_evidence_url": "https://issuer.example/fund-status",
             "holdings_status_note": "投信官方公告確認停止編製持股"},
            {"sym": "009831", "holdings_status": "suspended_not_applicable",
             "holdings_status_evidence_url": "http://example.invalid/no-proof",
             "holdings_status_note": "無效證據"},
        ]
        fme.apply_holdings_status(
            etfs, {"holdings": {}}, {"update_state": {}},
            today="2026-12-20", previous_etfs=previous
        )
        actual = {row["sym"]: row["holdings_status"] for row in etfs}
        self.assertEqual(actual, {
            "009830": "suspended_not_applicable", "009831": "pending_disclosure"
        })
        self.assertEqual(etfs[0]["holdings_status_evidence_url"],
                         "https://issuer.example/fund-status")

    def test_current_etf_meta_validates_against_dedicated_schema(self):
        with open(os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8") as f:
            doc = json.load(f)
        schema = sv.load_schema("etf-meta.schema.json")
        self.assertEqual(sv.validate(doc, schema), [])
        bad = json.loads(json.dumps(doc))
        bad["etfs"][0]["holdings_status"] = "unknown_status"
        self.assertTrue(sv.validate(bad, schema))


    def test_moneydj_fallback_records_remain_partial_and_sync_all_projections(self):
        expected = ("00419A", "009808", "009818", "009822")
        with open(os.path.join(ROOT, "data", "etf-holdings.json"), encoding="utf-8") as f:
            holdings = json.load(f)["holdings"]
        with open(os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8") as f:
            meta = {row["sym"]: row for row in json.load(f)["etfs"]}
        with open(os.path.join(ROOT, "data", "tw-etf-data-status.json"), encoding="utf-8") as f:
            status = json.load(f)["funds"]
        for sym in expected:
            row = holdings[sym]
            if str(row.get("src", "")).startswith("MONEYDJ"):
                self.assertIsNone(row["n"])
                self.assertEqual(row["n_listed"], len(row["items"]))
                self.assertIn("MoneyDJ", row["source_note"])
                self.assertEqual(meta[sym]["holdings_status"], "available_partial")
                self.assertEqual(meta[sym]["holdings_asof"], row["asof"])
                self.assertEqual(status[sym]["holdings"]["asof"], row["asof"])
                # ETF B complete semantics: true=verified complete, false=known incomplete,
                # null=insufficient evidence. MoneyDJ fallback must never be marked complete.
                self.assertIsNot(status[sym]["holdings"]["complete"], True)


    def test_status_only_refreshes_dynamic_fields_without_refetching_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = os.path.join(tmp, "data")
            os.makedirs(data_dir)
            out_path = os.path.join(data_dir, "etf-meta.json")
            original = {"meta": {"count": 1, "fetched_at": "2026-12-01T00:00:00+08:00"},
                        "etfs": [{"sym": "0050", "issuer": "元大投信", "market": "TWSE"}]}
            holdings = {"holdings": {"0050": {
                "src": "BLACKROCK", "asof": "2026-12-10", "n": 1, "n_listed": 1,
                "items": [["2330", "台積電", 100.0, 100]]
            }}}
            fetch_log = {"update_state": {}}
            for path, value in ((out_path, original),
                                (os.path.join(data_dir, "etf-holdings.json"), holdings),
                                (os.path.join(data_dir, "fetch-log.json"), fetch_log)):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(value, f, ensure_ascii=False)
            with patch.object(fme, "OUT_PATH", out_path), patch.object(fme, "DATA", data_dir):
                rc = fme.update_holdings_status_only(today="2026-12-20")
            self.assertEqual(rc, 0)
            with open(out_path, encoding="utf-8") as f:
                updated = json.load(f)
            self.assertEqual(updated["meta"]["fetched_at"], original["meta"]["fetched_at"])
            self.assertEqual(updated["etfs"][0]["holdings_status"], "available")
            self.assertEqual(updated["etfs"][0]["holdings_asof"], "2026-12-10")
            self.assertFalse(os.path.exists(out_path + ".tmp"))


# ============================================================
# U 尾六檔基本資料保留（原 test_etf_meta_preservation.py）
# ============================================================
# fetch_etf_meta.build_etfs U 尾六檔保留機制回歸測試（2026-12-05 BLOCK 修復）。
#
# 模擬每日 Meta 重建情境，驗證六檔 U 尾 ETF 的官方費率／來源／驗證狀態
# 不會被排程重建洗掉；端點有回傳時官方新資料為準；一般 ETF 行為不變。
# 純函式測試——不讀寫任何正式 JSON。

import copy


from fetch_etf_meta import build_etfs, preserve_verified_fields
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


def _mk_fee_meta(sym, **kw):
    """fee_verified 保留測試的最小 ETF 列（自 test_etf_meta_preserve 整併）。"""
    d = {"sym": sym, "market": "TWSE", "management_fee": None, "custody_fee": None, "total_fee": None}
    d.update(kw)
    return d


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

    def test_pending_new_etf_preserved_until_listed(self):
        """官方已公告上市、篩選器尚未收錄的新 ETF 要保留；篩選器收錄後改用官方資料。"""
        prev = [{"sym": "00423A", "name": "舊名稱", "market": "TWSE", "total_fee": 1.2},
                {"sym": "00999Z", "name": "已下市", "market": "TWSE"}]
        etfs, preserved = build_etfs(make_endpoint_rows(["0050"]), [], prev, None, {"00423A"})
        by = {e["sym"]: e for e in etfs}
        self.assertEqual(preserved, ["00423A"])
        self.assertEqual(by["00423A"]["total_fee"], 1.2)
        self.assertNotIn("00999Z", by)  # 未登錄者不保留
        etfs, preserved = build_etfs(make_endpoint_rows(["0050", "00423A"]), [], prev, None, {"00423A"})
        self.assertEqual(preserved, [])
        self.assertEqual(sum(e["sym"] == "00423A" for e in etfs), 1)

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


# --- 以下自 test_etf_meta_preserve.py 整併（fee_verified 欄位保留，2026-12-11 tests 瘦身 PR-1）---

class PreserveVerifiedFieldsTests(unittest.TestCase):
    def test_01_valid_https_url_preserved(self):
        etfs = [_mk_fee_meta("00635U")]
        prev = [_mk_fee_meta("00635U", fee_verified_url="https://mopsov.twse.com.tw/x",
                   fee_verified_at="2026-12-05", fee_verified_source="發行投信官方")]
        out = preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["fee_verified_url"], "https://mopsov.twse.com.tw/x")
        self.assertEqual(out["fee_verified_at"], "2026-12-05")
        self.assertEqual(out["fee_verified_source"], "發行投信官方")

    def test_02_empty_none_non_https_not_preserved(self):
        for bad in (None, "", "http://insecure.example", "ftp://x", "  "):
            etfs = [_mk_fee_meta("00635U")]
            out = preserve_verified_fields(etfs, [_mk_fee_meta("00635U", fee_verified_url=bad)])[0]
            self.assertNotIn("fee_verified_url", out, f"bad={bad!r} 不得保留")

    def test_03_no_prev_fields_no_fabrication(self):
        etfs = [_mk_fee_meta("00635U")]
        out = preserve_verified_fields(etfs, [_mk_fee_meta("00635U")])[0]
        self.assertNotIn("fee_verified_url", out)
        self.assertNotIn("fee_verified_at", out)
        self.assertNotIn("fee_verified_source", out)

    def test_04_new_value_wins_over_old(self):
        etfs = [_mk_fee_meta("00635U", fee_verified_url="https://new.official/tw", fee_verified_at="2026-12-06")]
        prev = [_mk_fee_meta("00635U", fee_verified_url="https://old.example", fee_verified_at="2026-12-01")]
        out = preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["fee_verified_url"], "https://new.official/tw")
        self.assertEqual(out["fee_verified_at"], "2026-12-06")

    def test_05_no_cross_sym_pollution(self):
        etfs = [_mk_fee_meta("00635U")]
        prev = [_mk_fee_meta("00642U", fee_verified_url="https://other.example")]
        out = preserve_verified_fields(etfs, prev)[0]
        self.assertNotIn("fee_verified_url", out, "不同代碼不可互相污染")

    def test_06_fee_source_url_not_touched(self):
        # fee_source_url（規則來源）與 fee_verified_url（人工驗證）語義不同——保留機制不得混淆兩者
        etfs = [_mk_fee_meta("00635U", fee_source_url=None)]  # 新資料 fee_source_url 由管線管（此處 None=管線產出）
        prev = [_mk_fee_meta("00635U", fee_source_url="https://rules.example", fee_verified_url="https://verified.example")]
        out = preserve_verified_fields(etfs, prev)[0]
        self.assertIsNone(out.get("fee_source_url"), "fee_source_url 不在保留清單——不得自 prev 補入")
        self.assertEqual(out["fee_verified_url"], "https://verified.example")

    def test_07_other_fields_unaffected(self):
        etfs = [_mk_fee_meta("00635U", net_assets_100m=123.4, name="元大台灣50")]
        prev = [_mk_fee_meta("00635U", net_assets_100m=999.9, name="舊名稱", fee_verified_url="https://ok.example")]
        out = preserve_verified_fields(etfs, prev)[0]
        self.assertEqual(out["net_assets_100m"], 123.4, "其他欄位以新資料為準")
        self.assertEqual(out["name"], "元大台灣50")

    def test_08_prev_missing_sym_safe(self):
        etfs = [_mk_fee_meta("00888T")]
        out = preserve_verified_fields(etfs, [])[0]
        self.assertNotIn("fee_verified_url", out)

    def test_09_prev_none_empty_safe(self):
        etfs = [_mk_fee_meta("00635U")]
        self.assertEqual(preserve_verified_fields(etfs, None)[0]["sym"], "00635U")
        self.assertEqual(preserve_verified_fields(etfs, [])[0]["sym"], "00635U")


if __name__ == "__main__":
    unittest.main()

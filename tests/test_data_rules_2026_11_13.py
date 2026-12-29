"""
2026-11-13 資料品質修正的回歸測試。
執行：python3 -m unittest tests/test_data_rules_2026_11_13.py -v
每個測試對應 docs/superpowers/plans/2026-11-13-data-quality-fix-plan.md 的一項根因。
"""
import copy
import json
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import data_rules as dr  # noqa: E402
import hashlib
from pathlib import Path


def _load(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


class EtfHoldingsTargetSelection(unittest.TestCase):
    def test_metadata_issuer_selects_supported_missing_etfs_only(self):
        stocks = {"stocks": [
            {"sym": "00420A", "name": "主動野村亞洲科技", "is_etf": True},
            {"sym": "009833", "name": "野村韓國科技30", "is_etf": True},
            {"sym": "0050", "name": "元大台灣50", "is_etf": True},
            {"sym": "00419A", "name": "主動施羅德AI台股", "is_etf": True},
            {"sym": "009834", "name": "貝萊德世界黃金", "is_etf": True},
            {"sym": "009835", "name": "貝萊德世界礦業", "is_etf": True},
        ]}
        holdings = {"holdings": {"0050": {"issuer": "元大投信"}}}
        meta = {"etfs": [
            {"sym": "00420A", "issuer": "野村證券投資信託股份有限公司"},
            {"sym": "009833", "issuer": "野村證券投資信託股份有限公司"},
            {"sym": "00419A", "issuer": "施羅德證券投資信託股份有限公司"},
            {"sym": "009834", "issuer": "貝萊德證券投資信託股份有限公司"},
            {"sym": "009835", "issuer": "貝萊德證券投資信託股份有限公司"},
        ]}
        issuer_map = [("野村", "NOMURA"), ("施羅德", "MONEYDJ_TOP10"), ("貝萊德", "BLACKROCK")]
        supported = {"NOMURA", "MONEYDJ_TOP10", "BLACKROCK"}
        targets, unsupported = dr.select_etf_holding_targets(
            stocks, holdings, meta, re.compile(r"^00[0-9]{3}A$"), issuer_map, supported)
        self.assertEqual({t[0] for t in targets}, {"00420A", "009833", "00419A", "009834", "009835"})
        self.assertEqual({t[1] for t in targets},
                         {"NOMURA", "MONEYDJ_TOP10", "BLACKROCK"})
        self.assertEqual(unsupported, [])


class TaiwanCapitalAndMarketCap(unittest.TestCase):
    def test_balance_unit_thousand_to_twd(self):
        # 台積電 股本 259,303,804 仟元 → 2,593.04 億元
        self.assertEqual(dr.balance_capital_to_twd(259303804), 259303804 * 1000)

    def test_balance_zero_or_invalid_is_none(self):
        for bad in (0, -5, None, "", "abc", float("nan")):
            self.assertIsNone(dr.balance_capital_to_twd(bad), bad)

    def test_market_cap_tsmc_order_of_magnitude(self):
        cap = dr.balance_capital_to_twd(259303804)
        mc = dr.market_cap_from_capital(2395, cap)
        # 2395 × 25.93 億股 ≈ 6.2 兆元
        self.assertAlmostEqual(mc / 1e12, 62.1, delta=0.5)

    def test_market_cap_never_zero(self):
        self.assertIsNone(dr.market_cap_from_capital(0, 1e11))
        self.assertIsNone(dr.market_cap_from_capital(10, 0))
        self.assertIsNone(dr.market_cap_from_capital(None, 1e11))


class PeAndEps(unittest.TestCase):
    def test_negative_eps_drops_pe(self):
        # 福懋油 1225：EPS -1.3、PE 120.48 → PE 必須為 null
        self.assertIsNone(dr.sanitize_pe(120.48, -1.3))

    def test_zero_eps_drops_pe(self):
        self.assertIsNone(dr.sanitize_pe(50, 0))

    def test_positive_eps_keeps_pe(self):
        self.assertEqual(dr.sanitize_pe(14.2, 2.3), 14.2)

    def test_pe_out_of_range_dropped(self):
        self.assertIsNone(dr.sanitize_pe(1452.5, None))

    def test_mismatch_detection(self):
        # 微星 2377：價 145、EPS 15.18 → 價/EPS ≈ 9.55；PE 12.58 偏差 ≈ 24%（門檻 25% 以下）
        self.assertFalse(dr.pe_eps_mismatch(12.58, 145.0, 15.18))
        # 憶聲 3024：價 11.7、EPS 0.1 → 117；PE 195 明顯不一致
        self.assertTrue(dr.pe_eps_mismatch(195, 11.7, 0.1))
        # 無 EPS 時不判斷
        self.assertFalse(dr.pe_eps_mismatch(12, 10, None))


class UsUnits(unittest.TestCase):
    def test_ytd_not_scaled(self):
        # yfinance ytdReturn = 11.735（已是百分比）→ 11.74，不可變成 1173.5
        self.assertEqual(dr.us_ytd_pct(11.735), 11.73)  # float 四捨五入結果

    def test_ytd_out_of_range_none(self):
        self.assertIsNone(dr.us_ytd_pct(9999))
        self.assertIsNone(dr.us_ytd_pct(None))

    def test_dividend_from_rate_over_price(self):
        # AAPL：年股息 1.04 美元、價 354.88 → 約 0.29%，不可是 30
        info = {"currentPrice": 354.88, "dividendRate": 1.04, "dividendYield": 0.3}
        self.assertAlmostEqual(dr.us_dividend_yield_pct(info), 0.29, places=2)

    def test_dividend_fallback_and_cap(self):
        self.assertEqual(dr.us_dividend_yield_pct({"dividendYield": 0.30}), 0.3)
        self.assertIsNone(dr.us_dividend_yield_pct({"dividendYield": 58}))  # 超過 30% → None

    def test_pb_prefers_book_value(self):
        # BRK-B 類情況：priceToBook 失真（0.0011），用 price/bookValue
        info = {"currentPrice": 589.83, "bookValue": 400.0, "priceToBook": 0.0011}
        self.assertAlmostEqual(dr.us_price_to_book(info), 1.4746, places=3)

    def test_pb_absurd_is_none(self):
        self.assertIsNone(dr.us_price_to_book({"priceToBook": -113.5}))
        # 每股淨值為外幣時不可與美元股價相除
        adr = {"currentPrice": 347.09, "bookValue": 5.206, "currency": "USD"}
        self.assertIsNone(dr.us_price_to_book({**adr, "financialCurrency": "TWD"}))
        self.assertIsNotNone(dr.us_price_to_book({**adr, "financialCurrency": "USD"}))


class SnapshotSanitizeIdempotent(unittest.TestCase):
    def test_us_stock_div_batch_fix_once(self):
        doc = {"stocks": [{"sym": "AAPL", "div": 30.0}, {"sym": "AMZN", "div": 0.0}]}
        dr.sanitize_us_stocks_doc(doc)
        self.assertEqual(doc["stocks"][0]["div"], 0.3)
        self.assertEqual(doc["meta"]["units"]["div"], "pct")
        # 第二次執行不得再除一次
        dr.sanitize_us_stocks_doc(doc)
        self.assertEqual(doc["stocks"][0]["div"], 0.3)

    def test_us_etf_ytd_batch_fix_once(self):
        doc = {"etfs": [{"sym": "VOO", "ytd_return": 1173.5}, {"sym": "BND", "ytd_return": -42.84}]}
        dr.sanitize_us_etfs_doc(doc)
        self.assertEqual(doc["etfs"][0]["ytd_return"], 11.73)
        self.assertEqual(doc["etfs"][1]["ytd_return"], -0.43)
        dr.sanitize_us_etfs_doc(doc)
        self.assertEqual(doc["etfs"][0]["ytd_return"], 11.73)

    def test_stock_pe_sanitize_record(self):
        s = {"sym": "1225", "pe": 120.48, "eps": -1.3}
        dr.sanitize_stock_record(s)
        self.assertIsNone(s["pe"])


class ValidateSnapshotRules(unittest.TestCase):
    def _codes(self, issues):
        return {i["code"] for i in issues}

    def test_clean_synthetic_snapshot_has_no_errors(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 2.6e11,
                          "price": 2395, "eps": 98.66, "pe": 24.28, "source": "TWSE",
                          "price_asof": "2026-11-12", "market_cap": 6.2e13}]}
        us = {"stocks": [{"sym": "AAPL", "div": 0.29, "pb": 46.0}]}
        ue = {"etfs": [{"sym": "VOO", "ytd_return": 11.73, "expense_ratio": 0.03}]}
        errs = [i for i in dr.validate_snapshot(st, us, ue) if i["level"] == "ERROR"]
        self.assertEqual(errs, [])

    def test_zero_capital_is_error(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 0, "price": 1}]}
        self.assertIn("CAPITAL_ZERO", self._codes(dr.validate_snapshot(st)))

    def test_new_listing_without_capital_is_warning_until_grace_ends(self):
        # 實例：7874 於 2026-12-22 掛牌，官方公司基本資料當日尚未收錄，整班台股更新被擋下。
        def codes(as_of, n=1, since="2026-12-22"):
            rows = [{"sym": f"78{i:02d}", "security_type": "stock", "capital_stock": None,
                     "capital_pending_since": since} for i in range(n)]
            return self._codes(dr.validate_snapshot({"meta": {"as_of": as_of}, "stocks": rows}))
        self.assertEqual(codes("2026-12-22") & {"CAPITAL_ZERO", "CAPITAL_PENDING"}, {"CAPITAL_PENDING"})
        self.assertIn("CAPITAL_ZERO", codes("2026-12-25"))          # 滿 3 天仍缺
        self.assertIn("CAPITAL_ZERO", codes("2026-12-22", n=11))    # 大量缺漏＝來源異常
        self.assertIn("CAPITAL_ZERO", codes("2026-12-22", since=None))

    def test_capital_pending_only_for_symbols_absent_from_previous_snapshot(self):
        f = dr.capital_pending_since
        self.assertEqual(f(None, {}, True, "2026-12-22"), "2026-12-22")
        self.assertEqual(f(None, {"capital_pending_since": "2026-12-22"}, True, "2026-12-24"), "2026-12-22")
        self.assertIsNone(f(None, {"sym": "2330"}, True, "2026-12-22"))  # 既有個股遺失股本仍擋下
        self.assertIsNone(f(None, {}, False, "2026-12-22"))              # 沒有前次快照無從判斷
        self.assertIsNone(f(1e9, {}, True, "2026-12-22"))

    def test_new_listing_without_official_industry_gets_same_grace(self):
        # 實例 2026-12-23：7874 已由資產負債表取得股本，但公司基本資料未收錄、缺產業別，整班台股更新被擋下
        src = (Path(__file__).resolve().parents[1] / "skills/data/fetch_data.py").read_text(encoding="utf-8")
        self.assertIn('capital_stock and ex.get("ind"), ex, bool(existing), trade_date', src)
        since = dr.capital_pending_since(1e9 and None, {}, True, "2026-12-22")
        self.assertTrue(dr.is_capital_pending({"capital_pending_since": since}, "2026-12-24"))
        self.assertFalse(dr.is_capital_pending({"capital_pending_since": since}, "2026-12-25"), "滿 3 天仍缺即擋下")

    def test_company_info_fills_missing_industry_after_listing(self):
        # 實例：公司基本資料在 12-24 才收錄 7874，前次快照仍缺產業別，寬限到期後會擋下更新
        import ast
        src = (Path(__file__).resolve().parents[1] / "skills/data/fetch_data.py").read_text(encoding="utf-8")
        fn = next(n for n in ast.parse(src).body if getattr(n, "name", "") == "fill_company_basics")
        ns = {}
        exec(compile(ast.Module([fn], []), "fetch_data", "exec"), ns)
        fill, info = ns["fill_company_basics"], {"ind_code": "20", "listed": "20261222"}
        row = {"sym": "7874", "ind": None, "listing_date": None}
        got = fill(row, info, {"20": "其他"}, "其他等")
        self.assertEqual((got["ind"], got["listing_date"], row["ind"]), ("其他", "2026-12-22", None))
        self.assertEqual(fill({}, info, {}, "其他等"), {})
        self.assertEqual(fill({"ind": "半導體業"}, info, {}, "其他等")["ind"], "半導體業")
        self.assertIsNone(fill(row, {}, {}, "其他等")["ind"])

    def test_unverified_etf_without_trade_is_kept(self):
        # 實例 2026-12-22：00986B 連兩日無成交，因官方 ETF 清單未收錄而整檔消失
        row = {"sym": "00986B", "security_type": "unverified", "price_asof": "2026-12-16"}
        self.assertTrue(dr.keep_unverified_etf(row, "2026-12-22", set()))
        self.assertFalse(dr.keep_unverified_etf(row, "2026-12-22", {"00986B"}), "已下市不沿用")
        self.assertFalse(dr.keep_unverified_etf(row, "2027-02-01", set()), "過久無行情不沿用")
        self.assertFalse(dr.keep_unverified_etf(dict(row, security_type="stock"), "2026-12-22", set()), "一般股票仍依官方清單")

    def test_neg_eps_with_pe_is_error(self):
        st = {"stocks": [{"sym": "1225", "security_type": "stock", "eps": -1.3, "pe": 120.48,
                          "capital_stock": 1, "price": 25}]}
        self.assertIn("NEG_EPS_PE", self._codes(dr.validate_snapshot(st)))

    def test_twse_lag_one_session_is_warning_only(self):
        # TWSE STOCK_DAY_ALL 結構上只發 T-1、TPEX 發 T-0，落後 1 個交易日屬預期行為
        st = {"stocks": [
            {"sym": "2330", "source": "TWSE", "price_asof": "2026-11-11", "security_type": "stock", "capital_stock": 1, "price": 1},
            {"sym": "6488", "source": "TPEX", "price_asof": "2026-11-12", "security_type": "stock", "capital_stock": 1, "price": 1},
        ]}
        issues = dr.validate_snapshot(st)
        codes = self._codes(issues)
        self.assertIn("TWSE_T_MINUS_1", codes)
        self.assertNotIn("TWSE_STALE", codes)
        self.assertNotIn("ERROR", {i["level"] for i in issues})

    def test_twse_lag_two_sessions_is_error(self):
        # 落後 ≥2 個交易日才是真的沒更新（交易日曆取自快照內出現過的 price_asof）
        st = {"stocks": [
            {"sym": "2330", "source": "TWSE", "price_asof": "2026-11-10", "security_type": "stock", "capital_stock": 1, "price": 1},
            {"sym": "6488", "source": "TPEX", "price_asof": "2026-11-11", "security_type": "stock", "capital_stock": 1, "price": 1},
            {"sym": "6489", "source": "TPEX", "price_asof": "2026-11-12", "security_type": "stock", "capital_stock": 1, "price": 1},
        ]}
        self.assertIn("TWSE_STALE", self._codes(dr.validate_snapshot(st)))

    def test_same_date_not_stale(self):
        st = {"stocks": [
            {"sym": "2330", "source": "TWSE", "price_asof": "2026-11-12", "security_type": "stock", "capital_stock": 1, "price": 1},
            {"sym": "6488", "source": "TPEX", "price_asof": "2026-11-12", "security_type": "stock", "capital_stock": 1, "price": 1},
        ]}
        self.assertNotIn("TWSE_STALE", self._codes(dr.validate_snapshot(st)))

    def test_us_etf_unit_batch_detected(self):
        ue = {"etfs": [{"sym": s, "ytd_return": v} for s, v in
                       [("VOO", 1173.5), ("VTI", 1176.88), ("BND", -42.84), ("GLD", -946.29)]]}
        self.assertIn("US_YTD_UNIT", self._codes(dr.validate_snapshot({"stocks": []}, None, ue)))

    def test_us_div_unit_batch_detected(self):
        us = {"stocks": [{"sym": s, "div": v} for s, v in
                         [("KO", 217.0), ("PG", 260.0), ("JNJ", 191.0), ("AAPL", 30.0), ("MSFT", 75.0)]]}
        self.assertIn("US_DIV_UNIT", self._codes(dr.validate_snapshot({"stocks": []}, us, None)))


class EtfIssuerMetadataSource(unittest.TestCase):
    """ETF 發行商欄位以 etf-meta.json 為權威來源，不要求重複寫入 stocks.json。"""

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    def test_stock_snapshot_without_issuer_uses_etf_meta(self):
        stocks = {"stocks": [{"sym": "0050", "security_type": "etf"}]}
        meta = {"etfs": [{"sym": "0050", "issuer": "元大投信"}]}
        issues = dr.validate_snapshot(stocks, etf_meta_doc=meta)
        self.assertNotIn("ETF_ISSUER_MISSING", self._codes(issues))
        self.assertNotIn("ETF_META_UNAVAILABLE", self._codes(issues))

    def test_missing_issuer_in_authoritative_etf_meta_is_warning(self):
        stocks = {"stocks": [{"sym": "0050", "security_type": "etf"}]}
        meta = {"etfs": [{"sym": "0050", "issuer": ""}]}
        issues = dr.validate_snapshot(stocks, etf_meta_doc=meta)
        self.assertIn("ETF_ISSUER_MISSING", self._codes(issues))
        self.assertNotIn("ERROR", {i["level"] for i in issues})

    def test_missing_etf_meta_is_explicit_warning(self):
        stocks = {"stocks": [{"sym": "0050", "security_type": "etf"}]}
        issues = dr.validate_snapshot(stocks)
        self.assertIn("ETF_META_UNAVAILABLE", self._codes(issues))


class RealSnapshotRegression(unittest.TestCase):
    """用 repo 內真實快照驗證：修正前一定有錯；套用確定性修正後，美股單位錯誤必須消失。

    2026-11-13 更新：股本與 TWSE 日期同日已用實抓資料修正（股本 1099/1099、TWSE 為 T-1），
    所以「股本為 0」的斷言改用固定的修正前樣本，不再耦合 data/stocks.json 的當下狀態
    （否則資料修好後測試會反過來失敗，變成「修好=壞掉」的假訊號）。
    """

    # 修正前的台股樣本（股本全為 0）：固定驗證 CAPITAL_ZERO 規則，不依賴線上快照狀態。
    PRE_FIX_TW = {"stocks": [
        {"sym": "2330", "source": "TWSE", "security_type": "stock", "capital_stock": 0,
         "price": 2395.0, "price_asof": "2026-11-11"},
        {"sym": "6488", "source": "TPEX", "security_type": "stock", "capital_stock": 0,
         "price": 100.0, "price_asof": "2026-11-12"},
    ]}

    @classmethod
    def setUpClass(cls):
        cls.stocks = _load("data/stocks.json")
        cls.us = _load("data/us/us-stocks.json")
        cls.ue = _load("data/us/us-etfs.json")

    def test_before_fix_units_are_flagged(self):
        # 使用修正前的原始快照（固定 fixture ＋ 固定台股樣本），確保回歸測試不隨資料變動而失效
        us_pre = _load("tests/fixtures/us-stocks-pre-2026-11-13.json")
        ue_pre = _load("tests/fixtures/us-etfs-pre-2026-11-13.json")
        codes = {i["code"] for i in dr.validate_snapshot(self.PRE_FIX_TW, us_pre, ue_pre)}
        self.assertIn("US_DIV_UNIT", codes)
        self.assertIn("US_YTD_UNIT", codes)
        self.assertIn("CAPITAL_ZERO", codes)

    def test_after_sanitize_us_units_clean(self):
        st, us, ue = copy.deepcopy(self.stocks), copy.deepcopy(self.us), copy.deepcopy(self.ue)
        dr.sanitize_us_stocks_doc(us)
        dr.sanitize_us_etfs_doc(ue)
        for r in st["stocks"]:
            dr.sanitize_stock_record(r)
        codes = {i["code"] for i in dr.validate_snapshot(st, us, ue) if i["level"] == "ERROR"}
        self.assertNotIn("US_DIV_UNIT", codes)
        self.assertNotIn("US_YTD_UNIT", codes)
        self.assertNotIn("US_DIV_RANGE", codes)
        self.assertNotIn("NEG_EPS_PE", codes)
        # 股本（已由官方實抓補齊）與 TWSE 日期（T-1 屬預期行為）都不應再是 ERROR
        self.assertNotIn("CAPITAL_ZERO", codes)
        self.assertNotIn("TWSE_STALE", codes)

    def test_sanitize_cannot_fix_capital_zero(self):
        # 快照確定性修正「不可能」修好股本（需要重抓官方資料）→ 修正後仍必須 ERROR，
        # 避免有人以為跑一下 sanitize_snapshot.py（或任何快照後處理）就沒事——
        # 該檔 2026-11-29 Phase 3 評估後決定保留獨立（不合併入 data_rules.py）。
        st = copy.deepcopy(self.PRE_FIX_TW)
        for r in st["stocks"]:
            dr.sanitize_stock_record(r)
        codes = {i["code"] for i in dr.validate_snapshot(st) if i["level"] == "ERROR"}
        self.assertIn("CAPITAL_ZERO", codes)


class MarketCapFromShares(unittest.TestCase):
    """2026-11-13 事故：市值用 股本÷10 推股數，對面額非 10 元／無面額的 32 檔算錯，
    最嚴重（6919 康霈*，面額 0.5 元）差 20 倍。改用官方「已發行普通股數」。"""

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    def test_market_cap_from_shares_basic(self):
        self.assertEqual(dr.market_cap_from_shares(2340, 25932370067), round(2340 * 25932370067))

    def test_market_cap_from_shares_invalid_is_none(self):
        for p, s in ((0, 100), (100, 0), (None, 100), (100, None), (-1, 100)):
            self.assertIsNone(dr.market_cap_from_shares(p, s), (p, s))

    def test_par_value_variants_shares_is_authoritative(self):
        # 康霈* 面額 0.5 元：股本 7.79 億 ÷ 10 = 7,786 萬股（錯），官方已發行 15.57 億股（對）
        capital_twd, shares, price = 778_600_430, 1_557_200_860, 69.5
        wrong = dr.market_cap_from_capital(price, capital_twd)
        right = dr.market_cap_from_shares(price, shares)
        self.assertAlmostEqual(right / wrong, 20.0, places=1)  # 差 20 倍

    def test_market_cap_mismatch_is_error(self):
        st = {"stocks": [
            {"sym": "6919", "security_type": "stock", "price": 69.5,
             "shares": 1_557_200_860, "market_cap": 5_408_000_000, "capital_stock": 778_600_430},
        ]}
        self.assertIn("MARKET_CAP_MISMATCH", self._codes(dr.validate_snapshot(st)))

    def test_market_cap_consistent_is_clean(self):
        st = {"stocks": [
            {"sym": "2330", "security_type": "stock", "price": 2340.0,
             "shares": 25_932_370_067, "market_cap": round(2340.0 * 25_932_370_067)},
        ]}
        self.assertNotIn("MARKET_CAP_MISMATCH", self._codes(dr.validate_snapshot(st)))


class UsEtfPriceMustBeMarketPrice(unittest.TestCase):
    """2026-11-13 事故：ETF price 取 navPrice（淨值），16/30 檔與市場收盤差 >0.5%。"""

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    def test_price_equal_to_nav_is_error(self):
        ue = {"etfs": [{"sym": "GLD", "price": 367.82397, "nav": 367.82397}]}
        self.assertIn("US_ETF_PRICE_IS_NAV", self._codes(dr.validate_snapshot({"stocks": []}, None, ue)))

    def test_price_different_from_nav_is_clean(self):
        ue = {"etfs": [{"sym": "GLD", "price": 354.89, "nav": 367.82397}]}
        self.assertNotIn("US_ETF_PRICE_IS_NAV", self._codes(dr.validate_snapshot({"stocks": []}, None, ue)))


class EtfHoldingsCountSemantics(unittest.TestCase):
    """2026-11-13 事故：n 被當成「成份股總數」顯示，但 299/363 檔只存前 10 大（0050 顯示 10、實際 50）。"""

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    def test_ten_items_from_cmoney_is_unknown(self):
        self.assertIsNone(dr.etf_holdings_n(10, "CMONEY"))
        self.assertIsNone(dr.etf_holdings_n(10, "YUANTA+CMONEY"))
        # FUBON+CMONEY = 富邦頁面取不到、退回 CMoney 前 10 大 → 仍是被截斷的，不可當完整清單
        self.assertIsNone(dr.etf_holdings_n(10, "FUBON+CMONEY"))

    def test_official_full_list_keeps_count(self):
        self.assertEqual(dr.etf_holdings_n(50, "FUBON"), 50)
        self.assertEqual(dr.etf_holdings_n(10, "FUBON"), 10)

    def test_short_list_is_not_truncated(self):
        # 截斷只發生在「權重前 10 大」這個切點 → 少於 10 檔不可能是被截斷的結果
        for n in (1, 2, 3, 6, 8, 9):
            self.assertEqual(dr.etf_holdings_n(n, "CMONEY"), n)

    def test_sanitize_never_promotes_moneydj_rows_to_verified_total(self):
        # 實例 2026-12-23：009818（MONEYDJ_ALL、47 筆）的 n 由 null 被補成 47，台股更新因此被測試擋下
        doc = {"meta": {}, "holdings": {
            "009818": {"src": "MONEYDJ_ALL", "n": None, "items": [["2330", "台積電", 1.0]] * 47},
            "00636": {"src": "MONEYDJ_ALL", "n": 50, "items": [["600519", "貴州茅台", 1.0]] * 50}}}
        dr.sanitize_etf_holdings_doc(doc)
        self.assertIsNone(doc["holdings"]["009818"]["n"])
        self.assertEqual(doc["holdings"]["009818"]["n_listed"], 47)
        self.assertEqual(doc["holdings"]["00636"]["n"], 50)

    def test_sanitize_sets_n_listed_and_is_idempotent(self):
        doc = {"meta": {}, "holdings": {
            "0050": {"src": "YUANTA+CMONEY", "n": 10, "items": [["2330", "台積電", 58.0]] * 10},
            "006208": {"src": "FUBON", "n": 50, "items": [["2330", "台積電", 1.0]] * 50},
        }}
        dr.sanitize_etf_holdings_doc(doc)
        self.assertIsNone(doc["holdings"]["0050"]["n"])
        self.assertEqual(doc["holdings"]["0050"]["n_listed"], 10)
        self.assertEqual(doc["holdings"]["006208"]["n"], 50)
        self.assertEqual(doc["holdings"]["006208"]["n_listed"], 50)
        # 冪等：再跑一次不再變更
        self.assertEqual(dr.sanitize_etf_holdings_doc(doc), [])

    def test_truncated_count_is_warning_not_error(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "price": 1, "shares": 1,
                          "capital_stock": 1, "market_cap": 1}]}
        # Phase 9：原樣本同一列複製 10 次（[["2330",...]]*10）會被新加入的
        # ETF_HOLDING_DUP（成份股同名重複）判為 ERROR——改為 10 檔不同代碼，
        # 測試行為（truncation→WARNING）不變。
        _top10 = [["2330", "台積電", 40.0], ["2317", "鴻海", 5.5], ["2454", "聯發科", 4.8],
                  ["2308", "台達電", 3.2], ["2382", "廣達", 2.9], ["2891", "中信金", 2.5],
                  ["2882", "國泰金", 2.4], ["1216", "統一", 2.0], ["3131", "懿德", 1.8],
                  ["006208", "富邦台50", 1.7]]
        hold = {"holdings": {"0050": {"n": 10, "items": _top10}}}
        issues = dr.validate_snapshot(st, None, None, hold)
        codes = self._codes(issues)
        self.assertIn("ETF_HOLDINGS_TRUNCATED", codes)
        self.assertNotIn("ERROR", {i["level"] for i in issues})


class SecondPhaseFixes(unittest.TestCase):
    """第二階段：PE 口徑統一、美股 ETF 費用率來源、停牌標的保留。"""

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    # --- PE 口徑統一（pe = 收盤 ÷ EPS）---
    def test_price_eps_consistent_pe(self):
        self.assertEqual(dr.price_eps_consistent_pe(2340.0, 98.66), round(2340.0 / 98.66, 2))

    def test_price_eps_consistent_pe_invalid_is_none(self):
        for p, e in ((100, 0), (100, -1.5), (None, 5), (100, None), (0, 5)):
            self.assertIsNone(dr.price_eps_consistent_pe(p, e), (p, e))

    def test_computed_pe_has_no_mismatch(self):
        # 舊版 pe 取自 TWSE、eps 取自 MOPS 年化 → 251 檔「價/EPS 與 pe 差 >25%」。
        # 新口徑下兩者必然一致，PE_EPS_MISMATCH 不應再出現。
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 1,
                          "price": 2340.0, "eps": 98.66,
                          "pe": dr.price_eps_consistent_pe(2340.0, 98.66),
                          "shares": 25_932_370_067, "market_cap": round(2340.0 * 25_932_370_067)}]}
        self.assertNotIn("PE_EPS_MISMATCH", self._codes(dr.validate_snapshot(st)))

    # --- 美股 ETF 費用率 ---
    def test_expense_ratio_prefers_net_expense_ratio(self):
        # 實測 VOO 0.03 / SPY 0.0945 / QQQ 0.18，單位已是百分比，不可再乘 100
        self.assertEqual(dr.us_expense_ratio_pct({"netExpenseRatio": 0.03}), 0.03)
        self.assertEqual(dr.us_expense_ratio_pct({"netExpenseRatio": 0.18}), 0.18)

    def test_expense_ratio_falls_back_and_converts_fraction(self):
        # annualReportExpenseRatio 歷史上為小數（0.0003 = 0.03%）
        self.assertEqual(dr.us_expense_ratio_pct({"annualReportExpenseRatio": 0.0003}), 0.03)

    def test_expense_ratio_out_of_range_is_none(self):
        for v in (0, -1, 99, None):
            self.assertIsNone(dr.us_expense_ratio_pct({"netExpenseRatio": v}), v)

    # --- 停牌標的保留 ---
    def test_suspended_is_warning_and_visible(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 1,
                          "price": 1, "shares": 1, "market_cap": 1},
                         {"sym": "1808", "security_type": "stock", "capital_stock": 1,
                          "price": 31.0, "shares": 1, "market_cap": 31,
                          "price_asof": "2026-11-11", "trading_status": "suspended"}]}
        issues = dr.validate_snapshot(st)
        self.assertIn("SUSPENDED_HELD", self._codes(issues))
        self.assertNotIn("ERROR", {i["level"] for i in issues})

    def test_active_records_do_not_trigger_suspended(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 1, "price": 1,
                          "shares": 1, "market_cap": 1, "trading_status": "active"}]}
        self.assertNotIn("SUSPENDED_HELD", self._codes(dr.validate_snapshot(st)))


class FinancialSectorPeFallback(unittest.TestCase):
    """第三階段：金融保險類在免費官方管道拿不到 EPS（金控端點空、MOPS 被 WAF 擋），
    pe 只能退回交易所公告值（pe_src='official'）。這不是錯誤，但必須可見、不可悄悄變多。

    實測（2026-11-14）：TWSE t187ap06_L_fh 只回 1 筆全空資料；
    mopsfin t187ap06_L_fh.csv 只有表頭；MOPS 舊 API 回 WAF 阻擋頁。
    yfinance 的台股金融 EPS 為 FY2025 過期值（2881=8.14，會讓 PE 由 15.09 虛高到 19.84），
    因此不可拿來填本站 eps。
    """

    @staticmethod
    def _codes(issues):
        return {i["code"] for i in issues}

    def test_official_pe_src_is_reported_as_warning(self):
        st = {"stocks": [{"sym": "2881", "security_type": "stock", "capital_stock": 1,
                          "price": 161.5, "shares": 1, "market_cap": 161,
                          "eps": None, "pe": 15.09, "pe_src": "official", "pe_official": 15.09}]}
        issues = dr.validate_snapshot(st)
        self.assertIn("PE_OFFICIAL_FALLBACK", self._codes(issues))
        self.assertNotIn("ERROR", {i["level"] for i in issues})

    def test_computed_pe_src_is_not_reported(self):
        st = {"stocks": [{"sym": "2330", "security_type": "stock", "capital_stock": 1,
                          "price": 2350.0, "shares": 1, "market_cap": 2350,
                          "eps": 98.66, "pe": 23.82, "pe_src": "computed"}]}
        self.assertNotIn("PE_OFFICIAL_FALLBACK", self._codes(dr.validate_snapshot(st)))

    # --- 由官方 PE 反推 EPS（選項 1）---
    def test_eps_from_official_pe_fuh_bon(self):
        # 富邦金：收盤 161.5、官方 PE 15.09 → TTM EPS 10.70
        self.assertEqual(dr.eps_from_official_pe(161.5, 15.09), 10.7)

    def test_eps_from_official_pe_invalid_is_none(self):
        for p, pe in ((0, 15), (161.5, 0), (None, 15), (161.5, None), (161.5, -3)):
            self.assertIsNone(dr.eps_from_official_pe(p, pe), (p, pe))

    def test_implied_eps_round_trips_to_official_pe(self):
        # 反推後 pe = 收盤 ÷ eps 必須回到官方 PE（同一列不再自相矛盾）
        price, pe_off = 161.5, 15.09
        eps = dr.eps_from_official_pe(price, pe_off)
        rec = {"price": price, "eps": eps, "pe_official": pe_off, "pe": None, "pe_src": None}
        dr.apply_pe_from_eps(rec)
        self.assertEqual(rec["pe_src"], "computed")
        self.assertAlmostEqual(rec["pe"], pe_off, places=2)

    def test_implied_eps_is_reported_as_warning(self):
        st = {"stocks": [{"sym": "2881", "security_type": "stock", "capital_stock": 1,
                          "price": 161.5, "shares": 1, "market_cap": 161,
                          "eps": 10.7, "eps_src": dr.EPS_SRC_PE_IMPLIED,
                          "pe": 15.09, "pe_src": "computed", "pe_official": 15.09}]}
        issues = dr.validate_snapshot(st)
        codes = self._codes(issues)
        self.assertIn("PE_EPS_IMPLIED", codes)
        self.assertNotIn("PE_OFFICIAL_FALLBACK", codes)
        self.assertNotIn("ERROR", {i["level"] for i in issues})
        self.assertNotIn("PE_EPS_MISMATCH", codes)

    def test_apply_pe_from_eps_falls_back_to_official(self):
        rec = {"price": 161.5, "eps": None, "pe_official": 15.09, "pe": None, "pe_src": None}
        dr.apply_pe_from_eps(rec)
        self.assertEqual((rec["pe"], rec["pe_src"]), (15.09, "official"))


# ── 合併自 test_us_valuation_fields.py（PR-4）──
class UsValuationInputs(unittest.TestCase):
    def test_units_are_millions(self):
        info = {"freeCashflow": 99_584_000_000, "totalCash": 61_000_000_000,
                "totalDebt": 98_000_000_000, "sharesOutstanding": 14_776_353_000}
        v = dr.us_valuation_inputs(info)
        self.assertEqual(v["fcf_musd"], 99584.0)
        self.assertEqual(v["cash_musd"], 61000.0)
        self.assertEqual(v["debt_musd"], 98000.0)
        self.assertAlmostEqual(v["shares_mln"], 14776.353, places=3)

    def test_missing_fields_are_none_not_zero(self):
        v = dr.us_valuation_inputs({})
        self.assertEqual(v, {"fcf_musd": None, "cash_musd": None, "debt_musd": None,
                             "shares_mln": None, "fcf_source": None, "cash_source": None,
                             "debt_source": None, "shares_source": "yfinance_info_sharesOutstanding",
                             "shares_is_estimated": False})

    def test_zero_or_bad_shares_rejected(self):
        self.assertIsNone(dr.us_valuation_inputs({"sharesOutstanding": 0})["shares_mln"])
        self.assertIsNone(dr.us_valuation_inputs({"sharesOutstanding": "x"})["shares_mln"])

    def test_negative_fcf_kept_as_is(self):
        # 負的自由現金流是真實資料，不應被清成 null（DCF 端會以 ok=false 說明原因）
        v = dr.us_valuation_inputs({"freeCashflow": -5_000_000})
        self.assertEqual(v["fcf_musd"], -5.0)


# ── 合併自 test_historical_prices_006201.py（PR-4）──
class Test006201HistoricalRawClose(unittest.TestCase):
    def test_raw_close_before_ex_dividend_dates(self):
        expected = {
            2016: ("2016-11-22", 11.00),
            2017: ("2017-11-22", 15.20),
        }
        for year, (date, close) in expected.items():
            with open(os.path.join(ROOT, "data", "prices", "tw", f"{year}.json"), encoding="utf-8") as f:
                doc = json.load(f)
            row = next(r for r in doc["stocks"]["006201"] if r[0] == date)
            self.assertEqual(row[4], close, f"{year} {date} raw close")

    def test_manifest_size_and_sha256(self):
        with open(os.path.join(ROOT, "data", "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        for year in (2016, 2017):
            rel = f"data/prices/tw/{year}.json"
            raw = open(os.path.join(ROOT, rel), "rb").read()
            entry = manifest["markets"]["prices"]["tw"][f"{year}.json"]
            self.assertEqual(len(raw), entry["size_bytes"], rel)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), entry["sha256"], rel)


if __name__ == "__main__":
    unittest.main()


class CapitalUnitFuse(unittest.TestCase):
    def test_thousand_twd_unit_is_plausible(self):
        caps = [dr.balance_capital_to_twd(x) for x in [259303804, 3000000, 500000, 120000] * 15]
        self.assertTrue(dr.capital_unit_plausible(caps))

    def test_wrong_unit_is_rejected(self):
        # 若來源其實已是元（不是仟元），換算後股數會爆表 → 必須拒絕
        caps = [dr.balance_capital_to_twd(x) for x in [3e9, 5e8, 1.2e8, 2.6e11] * 15]
        self.assertFalse(dr.capital_unit_plausible(caps))

    def test_too_few_rows_rejected(self):
        self.assertFalse(dr.capital_unit_plausible([1e10] * 10))


class RecomputeMetaUnified(unittest.TestCase):
    """Phase 10.2：recompute_meta 統一（sanitize_snapshot.py:154 與 fetch_data.py:195 兩份
    重複實作合併至 data_rules.recompute_meta，None→'null' 鍵正規化＝#313 同規則）。"""

    @staticmethod
    def _doc(rows):
        return {"meta": {"count": 999, "sources": {"STALE": 1}, "price_asof_counts": {"1999-01-01": 9}},
                "stocks": rows}

    def test_source_none_normalized(self):
        meta = dr.recompute_meta(self._doc([{"source": None, "price_asof": None}]))["meta"]
        self.assertEqual(meta["sources"], {"null": 1})
        self.assertEqual(meta["price_asof_counts"], {"null": 1})

    def test_source_empty_string_kept_as_is(self):
        meta = dr.recompute_meta(self._doc([{"source": "", "price_asof": "2026-11-27"}]))["meta"]
        self.assertEqual(meta["sources"], {"": 1})

    def test_normal_source(self):
        meta = dr.recompute_meta(self._doc([{"source": "TWSE", "price_asof": "2026-11-27"}]))["meta"]
        self.assertEqual(meta, {"count": 1, "sources": {"TWSE": 1}, "price_asof_counts": {"2026-11-27": 1}})

    def test_multi_source_mixed(self):
        rows = [{"source": "TWSE", "price_asof": "2026-11-27"},
                {"source": "TPEX", "price_asof": "2026-11-27"},
                {"source": "TWSE", "price_asof": "2026-11-26"},
                {"source": None, "price_asof": None}]
        meta = dr.recompute_meta(self._doc(rows))["meta"]
        self.assertEqual(meta["count"], 4)
        self.assertEqual(meta["sources"], {"TWSE": 2, "TPEX": 1, "null": 1})
        self.assertEqual(meta["price_asof_counts"], {"2026-11-27": 2, "2026-11-26": 1, "null": 1})

    def test_empty_dataset(self):
        meta = dr.recompute_meta({"meta": {}, "stocks": []})["meta"]
        self.assertEqual(meta, {"count": 0, "sources": {}, "price_asof_counts": {}})

    def test_idempotent(self):
        doc = self._doc([{"source": "TWSE", "price_asof": "2026-11-27"},
                         {"source": None, "price_asof": None}])
        m1 = dict(dr.recompute_meta(doc)["meta"])
        m2 = dict(dr.recompute_meta(doc)["meta"])
        self.assertEqual(m1, m2)
        self.assertNotIn("STALE", m1["sources"])  # 不沿用舊值

    def test_fetch_and_sanitize_output_identical(self):
        # 兩端別名指向同一 data_rules 實作；對相同輸入必須產出相同 meta
        import importlib.util as _ilu
        spec = _ilu.spec_from_file_location("ss", os.path.join(ROOT, "skills", "data", "sanitize_snapshot.py"))
        ss = _ilu.module_from_spec(spec)
        spec.loader.exec_module(ss)
        doc_a = self._doc([{"source": "TWSE", "price_asof": "2026-11-27"},
                           {"source": None, "price_asof": None}])
        doc_b = copy.deepcopy(doc_a)
        m_a = dr.recompute_meta(doc_a)["meta"]
        ss.recompute_meta(doc_b)
        self.assertEqual(m_a, doc_b["meta"])

    def test_qa_gate_accepts_correct_meta(self):
        # qa_gate 對 meta.price_asof_counts 的驗證端與 #313 同規則：'null' 字串鍵可被接受
        doc = dr.recompute_meta(self._doc([{"source": None, "price_asof": None}]))
        counts = doc["meta"]["price_asof_counts"]
        self.assertIn("null", counts)
        self.assertNotIn(None, counts)

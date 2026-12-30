#!/usr/bin/env python3
"""P1／P2 月檔逐日累積、alternatives 拆分、國際個股預存的回歸測試（不連網、不寫正式 data/）。"""
import datetime as dt
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "skills", "data"))
import fetch_data  # noqa: E402
import market_months as mm  # noqa: E402
import session_prices as sp  # noqa: E402
import v2_2_shared_writer as shared_writer  # noqa: E402

_spec = importlib.util.spec_from_file_location("qa_gate_mm", os.path.join(REPO, "skills", "qa-gate", "qa_gate.py"))
qa = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qa
_spec.loader.exec_module(qa)

ALTERNATIVES = {"vix", "gold", "oil", "btc", "copper"}
MACRO = {"usd_twd", "us10y", "dxy"}


def _raw(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return json.load(f)


def _load(*parts):
    """讀取 JSON；P1／P2 月檔展開為程式內的物件格式。"""
    return mm.expand_month(_raw(*parts))


class Base(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="months_")
        self.addCleanup(shutil.rmtree, self.out)
        shutil.copy(os.path.join(REPO, "data", "indices-config.json"), self.out)

    def run_until(self, end, bump=0.0, official=None, empty=()):
        """跑一次 run_indices()；來源提供到 end 為止 40 個工作日，最後一天的收盤價加上 bump。"""
        calls = self.calls = {}

        class Ticker:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, auto_adjust=True, keepna=False):
                calls[self.sym] = auto_adjust
                if self.sym in empty or "*" in empty:
                    return pd.DataFrame()
                idx = pd.bdate_range(end=end, periods=40)
                close = [100.0 + d.toordinal() % 50 for d in idx]
                close[-1] += bump
                return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                                     "Adj Close": [c * 0.9 for c in close[:-1]] + close[-1:],
                                     "Volume": [1000] * 40}, index=idx)

        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=Ticker)}), \
                mock.patch.object(fetch_data, "OUT", self.out), mock.patch.object(shared_writer, "OUT", self.out), \
                mock.patch.object(fetch_data, "_expected_trade_day", return_value=end), \
                mock.patch.object(fetch_data, "_fetch_twse_taiex_close", return_value=official), \
                mock.patch.object(fetch_data, "_official_taiex_bars", return_value={}), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history", return_value={}):
            fetch_data.run_indices()

    def month(self, domain, category, month):
        return _load(self.out, mm.month_path(domain, category, month))

    def intl(self, kind, month):
        return self.month("international-market", kind, month)[kind]

    def days(self, rows, code):
        return [r["as_of"] for r in rows if r.get("code", r.get("yf")) == code]


class Accumulate(Base):
    def test_rows_accumulate_and_split_by_trading_month(self):
        self.run_until("2026-10-30")
        first = self.days(self.intl("indices", "2026-10"), "^HSI")
        self.assertEqual(len(first), fetch_data.ACCUMULATE_SESSIONS)
        self.run_until("2026-11-03")
        october, november = (self.days(self.intl("indices", m), "^HSI") for m in ("2026-10", "2026-11"))
        self.assertEqual(october, first, "跨月後上個月的資料必須完整保留")
        self.assertEqual(november, ["2026-11-02", "2026-11-03"])
        for doc, rows in ((self.month("global-market", "indices", "2026-11"), "indices"),
                          (self.month("international-market", "etfs", "2026-11"), "etfs")):
            self.assertEqual(doc["meta"]["record_count"], len(doc[rows]))
            self.assertEqual(doc["meta"]["as_of"], "2026-11-03")

    def test_missed_days_are_filled_on_next_run(self):
        self.run_until("2026-11-10")
        self.run_until("2026-11-17")
        self.assertEqual(self.days(self.intl("etfs", "2026-11"), "2800.HK")[-6:],
                         ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17"])

    def test_intraday_value_is_corrected_next_run(self):
        with mock.patch.object(mm, "session_final", side_effect=lambda m, d, now=None: d < "2026-11-17"):
            self.run_until("2026-11-17", bump=5)
        row = [r for r in self.intl("indices", "2026-11") if r["code"] == "^GDAXI"][-1]
        intraday = row["close"]
        self.assertFalse(row["finalized"])
        self.run_until("2026-11-18")
        rows = {r["as_of"]: r for r in self.intl("indices", "2026-11") if r["code"] == "^GDAXI"}
        self.assertEqual(rows["2026-11-17"]["close"], intraday - 5)
        self.assertTrue(rows["2026-11-17"]["finalized"])

    def test_official_taiex_is_not_overwritten_by_yahoo(self):
        official = {"close": 9999.99, "prev_close": 9000.0, "chg_pct": 11.11, "as_of": "2026-11-17",
                    "source": "TWSE MI_INDEX", "finalized": True}
        self.run_until("2026-11-17", official=official)
        self.run_until("2026-11-18")
        rows = {r["as_of"]: r for r in self.month("global-market", "indices", "2026-11")["indices"]
                if r["yf"] == "^TWII"}
        self.assertEqual((rows["2026-11-17"]["close"], rows["2026-11-17"]["source"]), (9999.99, "TWSE MI_INDEX"))
        self.assertFalse(rows["2026-11-18"]["finalized"], "沒有官方證據的當日值不可標為定稿")

    def test_failed_symbol_keeps_history_and_is_reported(self):
        self.run_until("2026-11-17")
        before = self.days(self.intl("indices", "2026-11"), "^HSI")
        self.run_until("2026-11-18", empty=("^HSI",))
        doc = self.month("international-market", "indices", "2026-11")
        self.assertEqual(self.days(doc["indices"], "^HSI"), before)
        self.assertEqual((doc["meta"]["status"], doc["meta"]["failed_indicators"]), ("partial", ["^HSI"]))

    def test_legacy_rows_are_migrated_without_losing_data(self):
        legacy = [
            {"market": "CN", "name": "A", "code": "000001.SS", "yf": "000001.SS", "desc": "x", "close": 1.0, "prev_close": 1.0,
             "chg_pct": 0, "chg_20d": None, "as_of": "2026-11-03", "source": "yfinance", "data_quality": "valid"},
            {"code": "^TPX", "market": "JP", "close": None, "as_of": "2026-11-03", "data_quality": "missing"}]
        rows = mm.merge_rows(legacy, [{"code": "000001.SS", "market": "CN", "close": 2.0, "as_of": "2026-11-04"}], "code")
        self.assertEqual([(r["as_of"], r["close"]) for r in rows], [("2026-11-03", 1.0), ("2026-11-04", 2.0)])
        self.assertIsNone(rows[0]["chg_pct"], "舊程式以當日收盤冒充前收的 0% 必須改為 null")
        self.assertFalse({"desc", "yf", "source", "data_quality"} & set(rows[0]))

    def test_past_month_backfill_with_close_only(self):
        """日後轉入舊資料：任意過去月份、只有收盤價，且不影響已有的日子。"""
        with mock.patch.object(shared_writer, "OUT", self.out):
            for rows in ([{"yf": "^DJI", "close": 5.0, "as_of": "2020-03-02"}], [{"yf": "^DJI", "close": 6.0, "as_of": "2020-03-03"}]):
                result = shared_writer.write_month_file(
                    "global-market", "indices", rows, source="t", month="2020-03", as_of="2020-03-03",
                    merge=lambda old, new: mm.merge_rows(old, new, "yf"))
                self.assertEqual(result["status"], "complete", result["error"])
        self.assertEqual([r["close"] for r in self.month("global-market", "indices", "2020-03")["indices"]], [5.0, 6.0])


class PlaceholderBars(unittest.TestCase):
    def test_zero_volume_flat_bar_is_dropped_and_removed_from_existing_file(self):
        """實例：3188.HK 在 2026-12-18 無成交、開高低收同為 41.5，被當成單日下跌 14%。"""
        idx = pd.to_datetime(["2026-12-16", "2026-12-17", "2026-12-18"])
        h = pd.DataFrame({"Open": [48.1, 48.5, 41.5], "High": [48.7, 48.7, 41.5], "Low": [48.0, 48.3, 41.5],
                          "Close": [48.44, 48.38, 41.5], "Volume": [604420, 1057800, 0]}, index=idx)
        self.assertEqual(fetch_data._placeholder_days(h), ["2026-12-18"])
        self.assertEqual(fetch_data._placeholder_days(h.drop(columns="Volume")), [])

        out = tempfile.mkdtemp(prefix="placeholder_")
        self.addCleanup(shutil.rmtree, out)

        def write(day, close, drop=()):
            row = {"code": "3188.HK", "market": "HK", "name": "x", "close": close, "as_of": day, "finalized": True}
            with mock.patch.object(shared_writer, "OUT", out):
                self.assertTrue(fetch_data._accumulate_month_files(
                    "international-market", "etfs", [row], ["3188.HK"], "2026-12-23", "n", drop=drop)["ok"])
            return [(r["as_of"], r["close"]) for r in
                    _load(out, "international-market", "etfs", "international-etfs-2026-12.json")["etfs"]]
        write("2026-12-18", 41.5)
        self.assertEqual(write("2026-12-17", 48.38, {("3188.HK", "2026-12-18")}), [("2026-12-17", 48.38)])


class MissingCloses(unittest.TestCase):
    """實例：2026-12-23 的 2800.HK 以 12-17 收盤當昨收，寫成單日 +3.36%，實際為 +1.52%。"""
    NAN = float("nan")

    def frame(self, closes, start="2026-12-15"):
        idx = pd.bdate_range(start, periods=len(closes), tz="Asia/Hong_Kong")
        return pd.DataFrame({"Close": closes, "Adj Close": closes, "Dividends": 0.0, "Stock Splits": 0.0}, index=idx)

    @staticmethod
    def quote(price, change, at):
        return {"regularMarketPrice": price, "fulldayChange": change, "regularMarketTime": pd.Timestamp(at, tz="Asia/Hong_Kong")}

    def rows(self, h, meta=None):
        filled = {}
        quote = sp.quote_previous(h, meta)
        h = sp.fill_from_quote(h, quote, filled)
        return [(r["as_of"][8:], r["close"], r["prev_close"], r["chg_pct"], r.get("source"))
                for r in fetch_data._daily_rows(h, "HK", quote=quote, filled=filled)]

    def test_missing_previous_session_is_left_blank_or_taken_from_quote(self):
        h = self.frame([100.0, 102.0, self.NAN, 110.0])
        self.assertEqual(self.rows(h)[-1], ("18", 110.0, None, None, None))
        rows = self.rows(h, self.quote(110.0, 5.0, "2026-12-18 16:08"))
        self.assertEqual(rows[-2:], [("17", 105.0, 102.0, 2.94, sp.QUOTE_SOURCE), ("18", 110.0, 105.0, 4.76, None)])

    def test_ambiguous_or_unusable_quote_is_not_assigned_to_a_day(self):
        at = "2026-12-18 16:08"
        two_missing = self.frame([100.0, self.NAN, self.NAN, 110.0])
        self.assertEqual([r[0] for r in self.rows(two_missing, self.quote(110.0, 5.0, at))], ["15", "18"])
        h = self.frame([100.0, 102.0, self.NAN, 110.0])
        self.assertEqual([r[0] for r in self.rows(h, self.quote(110.0, 8.0, at))], ["15", "16", "18"], "昨收等於再前一日：可能是休市")
        self.assertIsNone(sp.quote_previous(h, self.quote(110.0, 5.0, "2026-12-17 16:08")), "報價不是最新交易日")
        self.assertIsNone(sp.quote_previous(h, {"regularMarketPrice": 110.0}))
        h.iloc[-1, h.columns.get_loc("Dividends")] = 1.0
        self.assertIsNone(sp.quote_previous(h, self.quote(110.0, 5.0, at)), "除息日的昨收口徑不同")

    def test_weekend_blank_rows_are_not_sessions(self):
        idx = pd.to_datetime(["2026-12-18", "2026-12-20", "2026-12-21"])
        h = sp.sessions_only(pd.DataFrame({"Close": [100.0, self.NAN, 101.0]}, index=idx))
        self.assertEqual(self.rows(h)[-1][1:4], (101.0, 100.0, 1.0))

    def test_moneydj_fills_only_when_every_shared_day_matches(self):
        page = "".join(f"<tr><td>2026/12/{d}</td><td>22.1</td><td>{p}</td><td>-0.1</td></tr>" for d, p in
                       (("15", "1,001.0"), ("16", "1,002.0"), ("17", "1,003.0"), ("18", "1,004.0"), ("21", "1,005.0"), ("22", "1,006.0")))
        page = "<tr><td>2026/12/23</td><td>N/A</td><td>1,007.0</td><td>N/A</td></tr>" + page
        prices = sp.parse_moneydj(page)
        self.assertEqual((len(prices), prices["2026-12-23"], prices["2026-12-22"]), (7, 1007.0, 1006.0))
        h, filled = self.frame([1001.0, 1002.0, 1003.0, 1004.0, self.NAN, 1006.0]), {}
        self.assertEqual(sp.fill_from_moneydj(h, prices, 10, filled)["Close"].iloc[4], 1005.0)
        self.assertEqual(filled, {"2026-12-21": sp.MONEYDJ_SOURCE})
        self.assertTrue(pd.isna(sp.fill_from_moneydj(h, {**prices, "2026-12-16": 999.0}, 10, {})["Close"].iloc[4]))

    def test_stored_rows_are_relinked_or_cleared(self):
        def row(day, close, prev, final=True, code="^HSI"):
            return {"code": code, "market": "HK", "name": "x", "close": close, "prev_close": prev, "chg_pct": 9.99,
                    "chg_20d": 1.0, "as_of": f"2026-12-{day}", "finalized": final}
        sessions = {"HK": {f"2026-12-{d}" for d in (17, 18, 21, 22, 23)}}
        stored = [row(17, 100.0, 99.0), row(18, 101.0, 100.0), row(22, 110.0, 101.0), row(23, 111.0, 101.0)]
        out = {r["as_of"][8:]: r for r in mm.merge_rows(stored, [], "code", sessions)}
        self.assertEqual((out["22"]["prev_close"], out["22"]["chg_pct"]), (None, None), "12-21 沒有收盤價")
        self.assertEqual((out["23"]["prev_close"], out["23"]["chg_pct"]), (110.0, 0.91))
        self.assertEqual((out["18"]["prev_close"], out["18"]["chg_pct"]), (100.0, 9.99), "正確的列不變")
        self.assertEqual(mm.skipped_previous([*stored, row(21, 5.0, 4.0, code="0700.HK")]), ["^HSI 2026-12-22"])
        # 本輪昨收取自更早一天，但同交易所其他標的證實中間有開市
        fresh = {**row(22, 110.0, 101.0), "prev_day": "2026-12-18"}
        self.assertIsNone(mm.merge_rows([], [fresh], "code", sessions)[0]["prev_close"])

    def test_unconfirmed_intraday_row_is_removed_after_next_session(self):
        base = {"code": "000300.SS", "market": "CN", "name": "x", "prev_close": None, "chg_pct": None, "chg_20d": None}
        old = {**base, "close": 3990.7, "as_of": "2026-12-18", "finalized": False}
        new = {**base, "close": 3956.55, "as_of": "2026-12-22", "finalized": True}
        self.assertEqual([r["as_of"] for r in mm.merge_rows([old], [new], "code", {"CN": {"2026-12-22"}})], ["2026-12-22"])


class Alternatives(Base):
    def _legacy_macro(self):
        os.makedirs(os.path.join(self.out, "global-market", "macro"))
        entry = {"label": "L", "unit": "", "value": 7.0, "as_of": "2026-11-02", "yf": "X", "desc": "D"}
        doc = {"meta": {"data_domain": "global-market", "data_category": "macro", "as_of": "2026-11-02", "published_at": "2026-11-02",
                        "source": "t", "schema_version": "1.0.0", "month": "2026-11", "record_count": 8},
               "macro": {k: dict(entry) for k in ALTERNATIVES | MACRO}}
        with open(os.path.join(self.out, "global-market", "macro", "global-market-macro-2026-11.json"), "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def test_split_moves_five_indicators(self):
        self._legacy_macro()
        self.run_until("2026-11-20")
        macro = self.month("global-market", "macro", "2026-11")["macro"]
        alternatives = self.month("global-market", "alternatives", "2026-11")["alternatives"]
        self.assertEqual((set(macro), set(alternatives)), (MACRO, ALTERNATIVES))
        history = macro["usd_twd"]["history"]
        self.assertEqual((history[0]["as_of"], history[0]["value"]), ("2026-11-02", 7.0), "舊格式的那一天要保留")
        self.assertEqual(macro["usd_twd"]["as_of"], history[-1]["as_of"])
        self.assertEqual(set(_load(self.out, "indices.json")["macro"]), ALTERNATIVES | MACRO, "備援檔維持 8 項")

    def test_failed_alternatives_write_does_not_drop_old_values(self):
        self._legacy_macro()
        real = fetch_data.write_month_file

        def fail(**kw):
            return {"status": "failed", "error": "x"} if kw["category"] == "alternatives" else real(**kw)
        with mock.patch.object(fetch_data, "write_month_file", side_effect=fail):
            self.run_until("2026-11-20")
        self.assertEqual(set(self.month("global-market", "macro", "2026-11")["macro"]), ALTERNATIVES | MACRO)

    def test_total_failure_keeps_files(self):
        self.run_until("2026-11-20")
        path = os.path.join(self.out, "global-market")

        def files():
            return {f: _load(folder, f) for folder, _, names in os.walk(path) for f in names}

        before = files()
        self.assertTrue(before)
        self.run_until("2026-11-23", empty=("*",))
        self.assertEqual(before, files())


class Stocks(Base):
    def test_stocks_are_stored_but_not_published_to_indices_json(self):
        self.run_until("2026-11-20")
        rows = self.intl("stocks", "2026-11")
        codes = {r["code"] for r in rows}
        info = {i["code"]: i for i in _load(REPO, "data", "international-market", "international-stocks-info.json")["items"]}
        self.assertEqual(codes, set(info))
        self.assertEqual(len(codes), 15)
        self.assertEqual({r["market"] for r in rows}, {"HK", "JP", "KR", "EU"})
        self.assertTrue(all({"open", "high", "low", "close", "volume"} <= set(r) for r in rows))
        legacy = _load(self.out, "indices.json")
        self.assertFalse(codes & {r["yf"] for r in legacy["indices"] + legacy["etfs"]})

    def test_accumulated_prices_are_unadjusted_but_site_keeps_adjusted_change(self):
        self.run_until("2026-11-20")
        self.assertFalse(self.calls["7203.T"] or self.calls["2800.HK"])
        self.assertTrue(self.calls["SPY"] and self.calls["0050.TW"] and self.calls["^HSI"])
        row = [r for r in self.intl("etfs", "2026-11") if r["code"] == "2800.HK"][-2]
        self.assertEqual(row["close"], 100.0 + dt.date(2026, 11, 19).toordinal() % 50)
        old = next(e for e in _load(self.out, "indices.json")["etfs"] if e["yf"] == "2800.HK")
        self.assertAlmostEqual(old["prev_close"], row["close"] * 0.9, places=2)


class CompactFormat(Base):
    def test_written_files_match_schema_and_round_trip(self):
        self.run_until("2026-11-20")
        for (domain, category), schema in shared_writer.SCHEMA_REGISTRY.items():
            if "symbol_fields" not in schema:
                continue
            with self.subTest(f"{domain} {category}"):
                raw = _raw(self.out, mm.month_path(domain, category, "2026-11"))
                self.assertEqual(shared_writer._validate_schema(domain, category, raw), (True, None))
                self.assertEqual(raw["columns"][:6], shared_writer.MARKET_COLUMNS)
                self.assertEqual((raw["meta"]["schema_version"], raw["meta"]["record_count"]), ("2.0.0", len(raw[category])))
                again = mm.pack_month(mm.expand_month(raw), schema["columns"], schema["symbol_fields"])
                self.assertEqual(again, raw)

    def test_damaged_file_is_rejected(self):
        self.run_until("2026-11-20")
        raw = _raw(self.out, "global-market", "indices", "global-market-indices-2026-11.json")
        symbols = dict(raw["symbols"])
        symbols.pop("^GSPC")
        for label, change in (("欄位順序", {"columns": raw["columns"][::-1]}), ("少一欄", {"indices": [raw["indices"][0][:-1]]}),
                              ("代號沒有 symbols", {"symbols": symbols}), ("沒有 symbols", {"symbols": None}),
                              ("未定義的固定欄位", {"symbols": {**raw["symbols"], "^GSPC": {"name": "x", "desc": "y"}}})):
            with self.subTest(label):
                self.assertFalse(shared_writer._validate_schema("global-market", "indices", {**raw, **change})[0])
        self.assertIsNone(mm.try_expand_month({**raw, "symbols": symbols}))
        self.assertIsNone(mm.try_expand_month({**raw, "indices": [[1]]}))

    def test_unknown_field_is_not_dropped_silently(self):
        with mock.patch.object(shared_writer, "OUT", self.out):
            row = {"code": "^HSI", "market": "HK", "close": 1.0, "as_of": "2026-11-20", "surprise": 1}
            result = shared_writer.write_month_file("international-market", "indices", [row], source="t", month="2026-11")
        self.assertEqual(result["status"], "failed")
        self.assertIn("surprise", result["error"])


class SessionFinal(unittest.TestCase):
    def test_close_times(self):
        def at(text):
            return dt.datetime.fromisoformat(text + "+08:00")
        for market, day, now, expected in (
                ("JP", "2026-12-22", "2026-12-22T17:30", True), ("HK", "2026-12-22", "2026-12-22T16:30", False),
                ("EU", "2026-12-22", "2026-12-22T17:30", False), ("EU", "2026-12-22", "2026-12-23T02:00", True),
                ("US", "2026-12-21", "2026-12-22T04:30", False), ("US", "2026-12-21", "2026-12-22T06:30", True),
                (None, "2026-12-22", "2026-12-22T23:00", False), (None, "2026-12-21", "2026-12-22T17:30", True)):
            self.assertEqual(mm.session_final(market, day, at(now)), expected, (market, now))


class Readers(Base):
    NOW = dt.datetime(2026, 12, 2, 9, 0, tzinfo=mm.TAIPEI)

    def _read(self, rel):
        return _load(self.out, rel)

    def test_latest_row_per_code_and_rollover(self):
        self.run_until("2026-11-30")
        # 12 月初只有部分市場開市：其餘標的取上個月最後一天
        self.run_until("2026-12-01", empty=("^GDAXI", "^GSPC"))
        core = mm.read_core(self._read, "2026-12", self.NOW)
        latest = {r["yf"]: r["as_of"] for r in core["indices"]}
        self.assertEqual((latest["^HSI"], latest["^GDAXI"], latest["^GSPC"]), ("2026-12-01", "2026-11-30", "2026-11-30"))
        self.assertEqual(len(core["indices"]), len(latest))
        self.assertIn("^TWIIE", latest, "沒有來源的指數仍要列出，缺漏才看得到")
        self.assertIsNone(mm.read_core(self._read, "2027-02", self.NOW), "沒有月檔時交由 indices.json 備援")

    def test_macro_merges_alternatives_and_falls_back_per_indicator(self):
        self.run_until("2026-12-01")
        result = mm.read_macro(self._read, "2026-12", self.NOW)
        self.assertEqual((set(result["macro"]), result["_source"]), (ALTERNATIVES | MACRO, "new-monthly"))
        for m in ("2026-11", "2026-12"):
            os.remove(os.path.join(self.out, "global-market", "alternatives", f"global-market-alternatives-{m}.json"))
        self.assertEqual(set(mm.read_macro(self._read, "2026-12", self.NOW)["macro"]), ALTERNATIVES | MACRO)


class QaFindings(Base):
    def _findings(self, now):
        link = tempfile.mkdtemp(prefix="months_root_")
        self.addCleanup(shutil.rmtree, link)
        os.symlink(self.out, os.path.join(link, "data"))
        with mock.patch.object(qa, "ROOT", link):
            return qa._p1p2_findings(dt.datetime.fromisoformat(now + "T18:00+08:00"))

    def test_month_file_outside_its_category_folder_is_an_error(self):
        self.run_until("2026-11-20")
        name = "global-market-indices-2026-11.json"
        shutil.copy(os.path.join(self.out, "global-market", "indices", name), os.path.join(self.out, "global-market", name))
        self.assertIn(f"月份檔沒有放在類別子資料夾：['{name}']", self._findings("2026-11-20")[0])

    def _rewrite(self, name, change, legacy=False):
        path = os.path.join(self.out, "international-market", name.split("-")[1], name)
        doc = _load(path)
        change(doc)
        if not legacy:
            schema = shared_writer.SCHEMA_REGISTRY[("international-market", doc["meta"]["data_category"])]
            doc = mm.pack_month(doc, schema["columns"], schema["symbol_fields"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def test_month_rollover_does_not_block_other_jobs(self):
        self.run_until("2026-11-30")
        # 12/1 尚未寫檔，以及只有部分類別產生本月檔，都不可擋下其他領域
        self.assertEqual(self._findings("2026-12-01")[0], [])
        self.assertTrue(self._findings("2026-12-15")[0], "過了月初仍沒有本月檔必須報錯")

    def test_duplicate_and_wrong_month_are_errors(self):
        self.run_until("2026-11-20")
        self._rewrite("international-indices-2026-11.json", lambda d: d["indices"].append(d["indices"][0]))
        self._rewrite("international-etfs-2026-11.json", lambda d: d["etfs"][0].update(as_of="2026-10-30"))
        errors = "；".join(self._findings("2026-11-20")[0])
        self.assertIn("重複資料", errors)
        self.assertIn("日期不屬於 2026-11", errors)

    def test_legacy_file_is_reported_then_converted_on_next_write(self):
        """舊的逐列格式（含 close、as_of 皆為 null 的佔位列）不符 Schema；下一次更新自動轉換並移除佔位列。"""
        self.run_until("2026-11-20", empty=("^TPX",))

        def legacy(d):
            d["indices"].append({"code": "^TPX", "yf": "^TPX", "market": "JP", "close": None, "as_of": None})
            d["meta"].update(record_count=len(d["indices"]), failed_indicators=[])
        before = len(self.intl("indices", "2026-11"))
        self._rewrite("international-indices-2026-11.json", legacy, legacy=True)
        self.assertIn("不符 v2.2 Schema", "；".join(self._findings("2026-11-20")[0]))
        self.run_until("2026-11-23", empty=("^TPX",))
        self.assertEqual(self._findings("2026-11-23")[0], [])
        self.assertGreater(len(self.intl("indices", "2026-11")), before)
        self.assertNotIn("^TPX", {r["code"] for r in self.intl("indices", "2026-11")}, "下一次更新時移除佔位列")

    def test_few_missing_symbols_warn_and_most_missing_fail(self):
        self.run_until("2026-11-20")

        def keep(n):
            def change(d):
                codes = sorted({r["code"] for r in d["indices"]})[:n]
                d["indices"] = [r for r in d["indices"] if r["code"] in codes]
                d["meta"]["record_count"] = len(d["indices"])
            return change
        self._rewrite("international-indices-2026-11.json", keep(12))
        errors, warns, _ = self._findings("2026-11-20")
        self.assertEqual(errors, [])
        self.assertIn("international-indices 缺少", "；".join(warns))
        self._rewrite("international-indices-2026-11.json", keep(3))
        self.assertTrue(self._findings("2026-11-20")[0])


class TaiexBars(unittest.TestCase):
    def test_official_bars_fill_ohlc_and_replace_unofficial_close(self):
        bar = {"open": 9.0, "high": 12.0, "low": 8.0, "close": 11.0}
        rows = [{"as_of": "2026-11-02", "close": 10.0, "source": "TWSE MI_INDEX"},
                {"as_of": "2026-11-03", "close": 10.9, "prev_close": 10.0, "chg_pct": 9.0, "source": "yfinance"}]
        out = fetch_data._apply_taiex_bars(rows, {"2026-11-02": {**bar, "close": 10.0}, "2026-11-03": bar})
        self.assertEqual((out[0]["close"], out[0]["high"], out[0]["source"]), (10.0, 12.0, "TWSE MI_INDEX"))
        self.assertEqual((out[1]["close"], out[1]["chg_pct"], out[1]["source"]), (11.0, 10.0, "TWSE MI_5MINS_HIST"))


class TelegramCounts(Base):
    def test_report_counts_come_from_merged_data(self):
        sys.path.insert(0, os.path.join(REPO, "scripts"))
        import telegram_report
        self.run_until("2026-11-20", empty=("^TPX",))
        with mock.patch.object(telegram_report, "_current_month", return_value="2026-11"), \
                mock.patch.object(telegram_report, "_fetch_json_or_none", side_effect=lambda p: (
                    _load(self.out, *p.split("/")[1:]) if os.path.exists(os.path.join(self.out, *p.split("/")[1:])) else None)):
            meta = telegram_report._load_latest_indices()["meta"]
        # 20 個指數扣除測試中沒有資料的兩個台股類股；^TPX 已不在設定中
        self.assertEqual((meta["index_count"], meta["etf_count"], meta["macro_count"]), (18, 20, 8))


# ============================================================
# P1／P2 收尾驗收（原 test_p1p2_acceptance.py）
# ============================================================
# P1 Global Market／P2 International Market 收尾驗收回歸測試（不連網、不寫正式 data/）。
#
# 重點：用正式的 data/indices-config.json 跑 run_indices()。先前的測試都自備帶有 market 的設定，
# 因此沒發現正式設定的標的沒有 market 欄位，P2 月檔其實從未被排程寫入。

import fetch_global_history as gh  # noqa: E402

TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
LAST_BDAY = pd.bdate_range(end=TODAY, periods=1)[0]


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


class RunIndicesWithRealConfig(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="p1p2_")
        self.addCleanup(shutil.rmtree, self.out)
        shutil.copy(os.path.join(REPO, "data", "indices-config.json"), self.out)

    def _run(self, closes_for):
        class Ticker:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, auto_adjust=True, keepna=False):
                closes = closes_for(self.sym)
                return pd.DataFrame({"Close": closes}, index=pd.bdate_range(end=TODAY, periods=len(closes)))

        sector = {n: {"close": 1.0, "prev_close": 1.0, "chg_pct": 0.0, "chg_20d": 0.0,
                      "as_of": TODAY.isoformat(), "source": "TWSE MI_INDEX type=IND"} for n in ("電子工業類指數", "金融保險類指數")}
        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=Ticker)}), \
                mock.patch.object(fetch_data, "OUT", self.out), \
                mock.patch.object(shared_writer, "OUT", self.out), \
                mock.patch.object(fetch_data, "_fetch_twse_taiex_close", return_value=None), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history", return_value=sector), \
                mock.patch.object(sp, "fetch_moneydj", side_effect=OSError("測試不連網")):
            fetch_data.run_indices()

    def _intl(self, kind):
        return os.path.join(self.out, mm.month_path("international-market", kind, f"{LAST_BDAY:%Y-%m}"))

    def test_scheduled_writer_produces_international_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        idx, etf = _load(self._intl("indices")), _load(self._intl("etfs"))
        self.assertEqual(len({r["code"] for r in idx["indices"]}), 13)
        self.assertEqual({r["market"] for r in idx["indices"]}, {"CN", "HK", "JP", "KR", "EU"})
        self.assertEqual(len({r["code"] for r in etf["etfs"]}), 9)
        self.assertEqual({r["market"] for r in etf["etfs"]}, {"CN", "HK", "JP", "EU"})
        # 領域邊界：台、美標的不得混入 P2
        codes = {r["code"] for r in idx["indices"] + etf["etfs"]}
        self.assertFalse(codes & {"^TWII", "^GSPC", "SPY", "0050.TW"})

    def test_excluded_source_dates_are_left_blank_without_fake_jump(self):
        """1306.T 分割當週 Yahoo 重複還原：設定列出的日期不入庫，隔天昨收留空，不以更早的收盤價代替。"""
        path = os.path.join(self.out, "indices-config.json")
        cfg = _load(path)
        item = next(e for m in cfg["markets"] for e in m.get("etfs", []) if e["yf"] == "1306.T")
        self.assertEqual(item["excluded_dates"], ["2026-03-30", "2026-03-31"])
        bad = [d.date().isoformat() for d in pd.bdate_range(end=TODAY, periods=4)[1:3]]
        item["excluded_dates"] = bad
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        self._run(lambda sym: [380.0] * 27 + [38.0, 37.0, 383.8] if sym == "1306.T" else [100.0 + i for i in range(30)])
        month = _load(self._intl("etfs"))["etfs"]
        rows = [r for r in month if r["code"] == "1306.T"]
        self.assertFalse({r["as_of"] for r in rows} & set(bad))
        self.assertEqual((rows[-1]["close"], rows[-1]["prev_close"], rows[-1]["chg_pct"]), (383.8, None, None))

    def test_fallback_symbol_is_recorded_and_code_is_stable(self):
        self._run(lambda sym: [] if sym == "^HSCEI" else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "^HSCEI")
        self.assertEqual(row["source_symbol"], "^HSCE")

    def test_total_failure_keeps_last_good_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        before = {k: _bytes(self._intl(k)) for k in ("indices", "etfs")}
        self._run(lambda sym: [])
        self.assertEqual(before, {k: _bytes(self._intl(k)) for k in ("indices", "etfs")})

    def test_single_close_is_not_reported_as_zero_change(self):
        self._run(lambda sym: [100.0] if sym in ("000300.SS", "BTC-USD") else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "000300.SS")
        self.assertEqual((row["close"], row["prev_close"], row["chg_pct"]), (100.0, None, None))
        month = f"{LAST_BDAY:%Y-%m}"
        gm = _load(self.out, "global-market", "indices", f"global-market-indices-{month}.json")
        self.assertIn("000300.SS", {r["yf"] for r in gm["indices"]})
        self.assertIn("btc", _load(self.out, "global-market", "alternatives", f"global-market-alternatives-{month}.json")["alternatives"])


class GlobalHistoryLegacyNaN(unittest.TestCase):
    def test_existing_nan_row_does_not_block_new_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "h.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"month":"2026-12","rows":[{"date":"2026-12-14",'
                        '"close":{"^KS11":{"name":"K","close":NaN},"^HSI":{"name":"H","close":5.0}},"missing":[]}]}')
            gh.upsert(path, "2026-12-21", {"^KS11": {"name": "K", "close": 1.0}}, [], "t")
            old, new = _load(path)["rows"]
            self.assertIsNone(old["close"]["^KS11"]["close"])
            self.assertEqual(old["close"]["^HSI"]["close"], 5.0)
            self.assertEqual(old["missing"], ["^KS11"])
            self.assertEqual(new["date"], "2026-12-21")

    def test_repository_files_are_strict_json(self):
        def reject(token):
            raise AssertionError(f"非標準 JSON 數值：{token}")
        folder = os.path.join(REPO, "data", "global-history-2026")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                json.load(f, parse_constant=reject)


class InternationalInfo(unittest.TestCase):
    def test_info_matches_config(self):
        markets = _load(REPO, "data", "indices-config.json")["markets"]
        for kind in ("indices", "etfs", "stocks"):
            expected = {i["yf"]: m["market"] for m in markets if m["market"] not in ("TW", "US") for i in m.get(kind, [])}
            doc = _load(REPO, "data", "international-market", f"international-{kind}-info.json")
            self.assertEqual({i["code"]: i["market"] for i in doc["items"]}, expected)
            self.assertEqual(doc["record_count"], len(doc["items"]))
            for item in doc["items"]:
                self.assertTrue(item["name"] and item["currency"] and item["timezone"], item["code"])


class QaGate(unittest.TestCase):
    def test_p1p2_error_is_not_masked_by_later_checks(self):
        real = qa._load_json_file

        def broken(path):
            doc = real(path)
            if "international-indices-" in path:
                doc["indices"] = []
            return doc
        with mock.patch.object(qa, "checks", []), mock.patch.object(qa, "executed_names", set()), \
                mock.patch.object(qa, "_load_json_file", side_effect=broken), \
                mock.patch.object(qa, "_past_market_errors", return_value=[]):  # 舊月份另由閘門掃描把關
            qa._sec_p1p2_monthly_files()
            qa._sec_tw_etf_us_stock_monthly_files()
            self.assertEqual(qa.checks[0].status, "ERROR")

    def _run(self, section, *args, **patches):
        with mock.patch.object(qa, "checks", []), mock.patch.object(qa, "executed_names", set()), \
                mock.patch.multiple(qa, **patches):
            section(*args)
            return {c.name: c for c in qa.checks}

    def test_later_ok_does_not_mask_error_or_warning(self):
        c = qa.Check("Data", "x").warn("w1")
        self.assertEqual((c.ok("fine").status, c.detail), ("WARNING", "w1"))
        self.assertEqual((c.error("e1").error("e2").ok("fine").status, c.detail), ("ERROR", "e1；e2"))

    def test_dead_value_run_compares_consecutive_snapshots(self):
        def status(volumes):
            with tempfile.TemporaryDirectory() as root:
                os.makedirs(os.path.join(root, "data", "history"))
                for i, v in enumerate(volumes):
                    bar = dict.fromkeys(("open", "high", "low", "close"), 10.0)
                    with open(os.path.join(root, "data", "history", f"2026120{i + 1}.json"), "w") as f:
                        json.dump({"stocks": [{"stock_id": "2330", "volume": v, **bar}]}, f)
                out = self._run(qa._sec_corporate_actions, [], os.path.join(root, "none.json"), ROOT=root)
                return out["歷史快照死值列 (DEAD_VALUE_RUN)"].status
        self.assertEqual(status([500, 500, 500]), "WARNING")
        self.assertEqual(status([500, 500, 501]), "PASS")
        self.assertEqual(status([0, 0, 0]), "PASS")  # 無成交不是死值


if __name__ == "__main__":
    unittest.main()

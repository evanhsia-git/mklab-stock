#!/usr/bin/env python3
"""美股月份檔（P3 ETF、P4 個股）：行情、持股、財務與公司事件、到期判斷、讀取端與 QA。"""
import copy
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("skills/data", "skills/qa-gate", "scripts"):
    sys.path.insert(0, os.path.join(ROOT, *sub.split("/")))

import build_digest  # noqa: E402
import database_audit  # noqa: E402
import fetch_index_holdings as holdings  # noqa: E402
import fetch_us_data  # noqa: E402
import fetch_us_etf_market as market  # noqa: E402
import qa_gate  # noqa: E402
import telegram_report  # noqa: E402
import update_state  # noqa: E402
import market_months  # noqa: E402
import us_month_repair  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

UTC = dt.timezone.utc


def etf(sym="SPY", price=101.0, chg=1.0, prev=100.0, date="2026-12-21", **extra):
    return {"sym": sym, "name": sym, "price": price, "chg": chg, "prev_close": prev,
            "trade_date": date, "category": "Large Blend", **extra}


def source(etfs, as_of="2026-12-21 22:30:00 UTC", **meta):
    return {"meta": {"as_of": as_of, "trade_date": "2026-12-21", "finalized": True, **meta}, "etfs": etfs}


def month_doc(rows, month="2026-12", category="market"):
    key = "market_data" if category == "market" else "holdings"
    return {"meta": {"data_domain": "us-etf", "data_category": category, "month": month,
                     "record_count": len(rows)}, key: rows}


def row(sym="SPY", date="2026-12-21", close=101.0, prev=100.0, chg=1.0):
    return {"symbol": sym, "yf": sym, "date": date, "close": close, "prev_close": prev, "chg_pct": chg}


class TempRepo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.data = os.path.join(self.root, "data")
        for name in ("us", "us-etf", "index-holdings", "global-market"):
            os.makedirs(os.path.join(self.data, name))

    def write(self, rel, doc):
        os.makedirs(os.path.dirname(os.path.join(self.data, rel)), exist_ok=True)
        with open(os.path.join(self.data, rel), "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def read(self, rel):
        with open(os.path.join(self.data, rel), encoding="utf-8") as f:
            return market_months.expand_rows(json.load(f))

    def patch(self, target, **attrs):
        for name, value in attrs.items():
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)


class MarketWriter(TempRepo):
    def run_writer(self, doc):
        self.patch(market, US_ETFS_PATH=os.path.join(self.data, "us", "us-etfs.json"),
                   US_ETF_DIR=os.path.join(self.data, "us-etf"))
        self.patch(writer, OUT=self.data)
        self.patch(us_month_repair, PRICES_DIR=self.data, fill_ohlcv=mock.Mock(return_value=0))  # 不連網
        self.write("us/us-etfs.json", doc)
        return market.main()

    def test_chg_is_percent_and_date_is_trade_date(self):
        self.assertEqual(self.run_writer(source([etf(price=354.71, chg=3.17, prev=343.82)])), 0)
        r = self.read("us-etf/market/us-etf-market-2026-12.json")["market_data"][0]
        self.assertEqual((r["chg_pct"], r["prev_close"], r["date"], r["finalized"]),
                         (3.17, 343.82, "2026-12-21", True))

    def test_second_day_accumulates_and_rerun_is_idempotent(self):
        self.run_writer(source([etf(date="2026-12-18")]))
        for _ in range(2):
            self.run_writer(source([etf(price=102.0)]))
        rows = self.read("us-etf/market/us-etf-market-2026-12.json")["market_data"]
        self.assertEqual([(r["date"], r["close"]) for r in rows], [("2026-12-18", 101.0), ("2026-12-21", 102.0)])

    def test_new_year_morning_goes_to_previous_month_file(self):
        self.run_writer(source([etf(date="2026-12-31")], as_of="2026-12-31 22:30:00 UTC"))
        self.assertEqual(os.listdir(os.path.join(self.data, "us-etf", "market")).count("us-etf-market-2026-12.json"), 1)
        self.assertFalse(os.path.exists(os.path.join(self.data, "us-etf", "market", "us-etf-market-2027-01.json")))

    def test_missing_price_keeps_last_valid_row(self):
        self.run_writer(source([etf(), etf("VGSH")]))
        self.run_writer(source([etf(), etf("VGSH", price=None, chg=None)]))
        doc = self.read("us-etf/market/us-etf-market-2026-12.json")
        self.assertEqual(doc["meta"]["missing_symbols"], ["VGSH"])
        self.assertEqual([r["close"] for r in doc["market_data"] if r["symbol"] == "VGSH"], [101.0])

    def test_intraday_quote_is_not_finalized(self):
        self.run_writer(source([etf()], as_of="2026-12-21 16:00:00 UTC"))
        self.assertIs(self.read("us-etf/market/us-etf-market-2026-12.json")["market_data"][0]["finalized"], False)

    def test_legacy_source_without_trade_date(self):
        legacy = {"as_of": "2026-12-18 02:43:05 UTC"}
        self.assertEqual(market._default_trade_date(legacy), "2026-12-17")
        self.assertEqual(market._default_trade_date({"as_of": "2026-12-21 13:00:00 UTC"}), "2026-12-18")


class EtfFetch(TempRepo):
    def run_fetch(self, symbols, failing=()):
        self.patch(fetch_us_data, OUT_DIR=os.path.join(self.data, "us"), SLEEP_SEC=0, US_ETF_CANDIDATES=symbols)
        self.patch(fetch_us_data, _fetch_one_etf=lambda _yf, s: None if s in failing else etf(s, net_assets=1))
        with mock.patch.dict(sys.modules, {"yfinance": mock.Mock()}):
            return fetch_us_data.run_etfs()

    def test_source_outage_keeps_previous_file(self):
        symbols = [f"E{c}" for c in "ABCDEFGHIJ"]
        self.assertTrue(self.run_fetch(symbols))
        before = self.read("us/us-etfs.json")
        self.assertEqual(before["meta"]["trade_date"], "2026-12-21")
        self.assertFalse(self.run_fetch(symbols, failing=symbols[:5]))
        self.assertEqual(self.read("us/us-etfs.json"), before)

    def test_quote_trade_date_uses_new_york(self):
        ts = dt.datetime(2026, 12, 22, 0, 30, tzinfo=UTC).timestamp()
        self.assertEqual(fetch_us_data._quote_trade_date({"regularMarketTime": ts}), "2026-12-21")
        self.assertIsNone(fetch_us_data._quote_trade_date({}))


class DueGate(TempRepo):
    def due(self, task, now):
        self.patch(update_state, ROOT=self.root, _now=lambda: now, _today=lambda: now.strftime("%Y-%m-%d"))
        return update_state.check_due(task, {})[0]

    def test_premarket_fetch_does_not_hide_next_session(self):
        # 台北 12-21 21:00 抓到的是 12-18 收盤；12-21 收盤後必須再到期
        self.write("us/us-etfs.json", source([], as_of="2026-12-21 13:00:00 UTC", trade_date="2026-12-18"))
        now = dt.datetime(2026, 12, 22, 6, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        self.assertTrue(self.due("us-etf-daily", now))
        self.write("us/us-etfs.json", source([]))
        self.assertFalse(self.due("us-etf-daily", now))
        self.write("us/us-etfs.json", source([], finalized=False))
        self.assertTrue(self.due("us-etf-daily", now))

    def test_intraday_indices_are_refetched_after_close(self):
        """實例：12/23 01:22 抓到 S&P 500 盤中價，之後兩班都判定已更新，盤中價留了一整天。"""
        tz = dt.timezone(dt.timedelta(hours=8))
        night, morning = dt.datetime(2026, 12, 23, 1, 30, tzinfo=tz), dt.datetime(2026, 12, 23, 6, 30, tzinfo=tz)
        self.write("indices.json", {"meta": {"as_of": "2026-12-23"}, "indices": [{"yf": "^TWII", "as_of": "2026-12-22"}]})

        def month_file(finalized, as_of="2026-12-22"):
            self.write("global-market/indices/global-market-indices-2026-12.json", {"indices": [
                {"yf": "^GSPC", "market": "US", "as_of": as_of, "finalized": finalized}]})
        month_file(False)
        self.assertFalse(self.due("global-indices", night), "美股還沒收盤")
        self.assertTrue(self.due("global-indices", morning))
        month_file(True)
        self.assertFalse(self.due("global-indices", morning))
        month_file(False, "2026-12-10")
        self.assertFalse(self.due("global-indices", morning), "來源長期沒補上的舊資料不應一直重跑")

    def test_morning_index_update_does_not_hide_taiwan_close(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        doc = {"meta": {"as_of": "2026-12-23"}, "indices": [{"yf": "^TWII", "as_of": "2026-12-22"}]}
        self.write("indices.json", doc)
        self.assertTrue(self.due("global-indices", dt.datetime(2026, 12, 23, 21, tzinfo=tz)))
        self.assertEqual(update_state._auto_data_as_of("global-indices"), "2026-12-22")
        doc["indices"][0]["as_of"] = "2026-12-23"
        self.write("indices.json", doc)
        self.assertFalse(self.due("global-indices", dt.datetime(2026, 12, 23, 21, tzinfo=tz)))

    def test_holdings_due_once_per_month(self):
        self.write("index-proxy.json", {"funds": [{"key": "VOO"}, {"key": "DIA"}]})
        for key in ("VOO", "DIA"):
            self.write(f"index-holdings/{key}.json", {"fetched_at": "2026-12-01T09:51:15+08:00",
                                                      "holdings_asof": "2026-10-31"})
        tz = dt.timezone(dt.timedelta(hours=8))
        self.assertFalse(self.due("us-etf-holdings", dt.datetime(2026, 12, 22, 21, tzinfo=tz)))
        self.assertFalse(self.due("us-etf-holdings", dt.datetime(2027, 1, 1, 21, tzinfo=tz)))
        self.assertTrue(self.due("us-etf-holdings", dt.datetime(2027, 1, 2, 21, tzinfo=tz)))


class HoldingsWriter(TempRepo):
    NOW = dt.datetime(2026, 12, 5, 21, tzinfo=dt.timezone(dt.timedelta(hours=8)))

    def setUp(self):
        super().setUp()
        self.patch(holdings, OUT_DIR=os.path.join(self.data, "index-holdings"))
        self.patch(writer, OUT=self.data)

    def fund(self, key, **extra):
        self.write(f"index-holdings/{key}.json", {
            "fund": key, "fetched_at": "2026-12-02T09:00:00+08:00", "weight_total_pct": 100.0, "source": "x",
            "holdings": [{"ticker": "AAPL", "name": "Apple", "weight_pct": 60.0},
                         {"ticker": "MSFT", "name": "", "weight_pct": 40.0}], **extra})

    def test_report_dates_and_pending(self):
        cite = "holdings from SEC Form N-PORT for the period ended 2026-06-30, filed 2026-08-28"
        self.fund("VOO", holdings_asof="2026-10-31")
        self.fund("QQQ", holdings_asof="2026-11-27", attribution=cite)
        self.fund("DIA")
        self.fund("SOXX", fetched_at="2026-11-30T09:00:00+08:00")
        cfg = {"funds": [{"key": k} for k in ("VOO", "DIA", "QQQ", "SOXX")]}
        for _ in range(2):
            self.assertEqual(holdings.write_us_etf_holdings_month(cfg, self.NOW), 0)
        doc = self.read("us-etf/holdings/us-etf-holdings-2026-12.json")
        self.assertEqual({k: (v["report_date"], v["report_date_basis"]) for k, v in doc["meta"]["funds"].items()},
                         {"VOO": ("2026-10-31", "source"), "QQQ": ("2026-06-30", "source"),
                          "DIA": ("2026-12-02", "fetched_at")})
        self.assertEqual(doc["meta"]["pending_funds"], ["SOXX"])
        self.assertEqual(len(doc["holdings"]), 6)
        self.assertEqual(qa_gate._us_etf_month_errors(doc, "holdings", "2026-12"), [])
        self.assertEqual(qa_gate._us_etf_holdings_errors(doc["holdings"]), [])

    def test_tickerinside_uses_holdings_date_not_page_date(self):
        doc = {"as_of": "2026-12-21", "holdings_as_of": "2026-12-18", "holdings": {"AMD": 9.0}}
        self.assertEqual(holdings.source_asof(json.dumps(doc).encode()), "2026-12-18")

    def test_nothing_fetched_this_month_writes_nothing(self):
        self.fund("VOO", fetched_at="2026-11-02T09:00:00+08:00")
        self.assertEqual(holdings.write_us_etf_holdings_month({"funds": [{"key": "VOO"}]}, self.NOW), 0)
        self.assertEqual(os.listdir(os.path.join(self.data, "us-etf")), [])

    def test_manual_file_age_uses_report_date_not_mtime(self):
        self.patch(holdings, ROOT=ROOT, source_asof=lambda _data: "2020-01-31")
        reason = holdings.manual_source_stale(
            "manual_upload:data/raw/official/SOXX_holdings.xls", {"max_age_days": 45})
        self.assertIn("跳過", reason or "")


class Readers(TempRepo):
    def test_accumulated_month_file_gives_latest_overview(self):
        rows = [row(s, d, close=c) for d, c in (("2026-12-18", 1.0), ("2026-12-21", 2.0))
                for s in ("SPY", "QQQ", "VTI")]
        doc = month_doc(rows)
        for mod in (database_audit, telegram_report, build_digest):  # 三個讀取端共用同一份規則
            self.assertIs(mod.market_months, market_months)
        self.assertTrue(market_months.valid_etf_month(doc, "us-etf", "2026-12"))
        self.assertEqual({e["yf"]: e["close"] for e in market_months.us_etf_overview(doc["market_data"])},
                         {"SPY": 2.0, "QQQ": 2.0})
        self.assertFalse(market_months.valid_etf_month(month_doc(rows + [rows[0]]), "us-etf", "2026-12"))
        self.assertFalse(market_months.valid_etf_month(month_doc([row("0050.TW")]), "us-etf", "2026-12"))


class CompactFormat(TempRepo):
    REL = "us-stock/market/us-stock-market-2026-12.json"

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.data, "us-stock"))
        self.patch(writer, OUT=self.data)

    def write_month(self, rows):
        return writer.write_month_file("us-stock", "market", rows, source="x", month="2026-12",
                                       as_of="2026-12-21", extra_meta={"market": "US"})

    def raw(self):
        with open(os.path.join(self.data, self.REL), encoding="utf-8") as f:
            return json.load(f)

    def legacy(self, **extra):
        rows = [{**row("AAPL", d), "market": "US", "name": "Apple", "tracks": "Technology", "since": None,
                 "as_of": d, "source": "x", "finalized": None, "stale": None, "chg_20d": 1.5, **extra}
                for d in ("2026-12-17", "2026-12-18")]
        meta = {"data_domain": "us-stock", "data_category": "market", "month": "2026-12", "record_count": 2,
                "as_of": "2026-12-18", "published_at": "p", "source": "x", "schema_version": "1.0.0", "market": "US"}
        self.write(self.REL, {"meta": meta, "market_data": rows})

    def test_verbose_file_is_converted_on_next_write_without_losing_rows(self):
        self.legacy()
        blank = [None] * 7  # 估值與開高低量
        self.assertEqual(self.write_month([row("AAPL")])["status"], "complete")
        self.assertEqual(self.raw()["market_data"], [
            ["AAPL", "2026-12-17", 101.0, 100.0, 1.0, None, 1.5, *blank],
            ["AAPL", "2026-12-18", 101.0, 100.0, 1.0, None, 1.5, *blank],
            ["AAPL", "2026-12-21", 101.0, 100.0, 1.0, None, None, *blank]])

    def test_conversion_refuses_to_drop_unknown_or_conflicting_values(self):
        for extra in ({"turnover": 5}, {"as_of": "2026-12-01"}, {"yf": "MSFT"}, {"market": "TW"}):
            with self.subTest(extra):
                self.legacy(**extra)
                before = self.raw()
                self.assertEqual(self.write_month([row("AAPL")])["status"], "failed")
                self.assertEqual(self.raw(), before)

    def test_schema_rejects_bad_columns_width_and_types(self):
        self.write_month([row("AAPL")])
        good = self.raw()
        self.assertEqual(writer._validate_schema("us-stock", "market", good), (True, None))
        swapped = ["symbol", "date", "prev_close", "close", *good["columns"][4:]]
        rest = [None] * (len(good["columns"]) - 6)
        for label, change in {
            "欄位順序": {"columns": swapped},
            "列寬": {"market_data": [good["market_data"][0][:-1]]},
            "型別": {"market_data": [["AAPL", "2026-12-21", "101", 100.0, 1.0, None, *rest]]},
            "日期": {"market_data": [["AAPL", "12/21", 101.0, 100.0, 1.0, None, *rest]]},
            "缺收盤": {"market_data": [["AAPL", "2026-12-21", None, 100.0, 1.0, None, *rest]]},
        }.items():
            with self.subTest(label):
                self.assertFalse(writer._validate_schema("us-stock", "market", {**good, **change})[0])
        verbose = {k: v for k, v in good.items() if k != "columns"}
        self.assertFalse(writer._validate_schema("us-stock", "market", verbose)[0])

    def test_file_written_before_a_column_was_appended_stays_valid(self):
        self.write_month([row("AAPL")])
        old = self.raw()
        full = len(old["columns"])
        old["columns"].pop()
        old["market_data"][0].pop()
        self.write(self.REL, old)
        self.assertTrue(writer._validate_schema("us-stock", "market", old)[0])
        self.assertEqual(self.write_month([row("MSFT")])["status"], "complete")
        self.assertEqual([len(r) for r in self.raw()["market_data"]], [full, full])

    def test_readers_expand_compact_and_reject_corrupt_files(self):
        self.write_month([row("AAPL")])
        doc = self.raw()
        self.assertEqual(market_months.expand_rows(doc)["market_data"][0]["yf"], "AAPL")
        self.assertIsNone(market_months.try_expand_rows({**doc, "market_data": [["AAPL"]]}))
        self.assertIsNone(market_months.try_expand_rows(None))

    def test_spec_file_is_the_only_source_of_rules(self):
        for domain in ("us-etf", "us-stock", "tw-stock-twse"):
            self.assertEqual(writer.SCHEMA_REGISTRY[(domain, "market")]["columns"][:6],
                             ["symbol", "date", "close", "prev_close", "chg_pct", "finalized"])
        with open(writer.SCHEMA_PATH, encoding="utf-8") as f:
            spec = json.load(f)
        self.assertEqual([d["phase"] for d in spec["domains"].values()], ["P1", "P2", "P3", "P4", "P5", "P6"])
        rule = spec["domains"]["us-stock"]["files"]["us-stock-market-YYYY-MM.json"]
        rule["extra_columns"]["turnover"] = ["number", "null"]
        self.write("spec.json", spec)
        registry, _ = writer._load_registry(os.path.join(self.data, "spec.json"))
        self.assertEqual(registry[("us-stock", "market")]["columns"][-2:], ["volume", "turnover"])
        del rule["data_key"]
        self.write("spec.json", spec)
        with self.assertRaises(KeyError):
            writer._load_registry(os.path.join(self.data, "spec.json"))


class MonthRepair(TempRepo):
    """漏抓的交易日與盤中價由日線補上。日線格式：(日期, 收盤, 還原收盤, 股利, 分割比例)。"""
    REL = "us-stock/market/us-stock-market-2026-12.json"

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.data, "us-stock"))
        self.patch(writer, OUT=self.data)
        self.patch(us_month_repair, PRICES_DIR=self.data)
        days = ("2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21")
        self.write("2026.json", {"stocks": {"AAPL": [[d] for d in days]}})

    def write_rows(self, *rows):
        result = writer.write_month_file("us-stock", "market", list(rows), source="x", month="2026-12",
                                         as_of="2026-12-21", extra_meta={"market": "US"})
        self.assertEqual(result["status"], "complete")

    def rows(self):
        return {r["date"]: r for r in self.read(self.REL)["market_data"]}

    BARS = [("2026-12-16", 98.0, 98.0, 0.0, 0.0), ("2026-12-17", 100.0, 100.0, 0.0, 0.0),
            ("2026-12-18", 101.0, 101.0, 2.0, 0.0), ("2026-12-21", 105.0, 105.0, 0.0, 0.0)]

    def repair(self, through="2026-12-21"):
        return us_month_repair.repair("us-stock", through, fetch=lambda *_: {"AAPL": self.BARS})

    def test_missing_day_and_intraday_row_are_filled_in_date_order(self):
        self.write_rows({**row("AAPL", "2026-12-17", close=99.5, prev=97.0), "finalized": False},
                        {**row("AAPL", "2026-12-21", close=105.0, prev=101.0), "finalized": True})
        self.assertEqual(self.repair(), 2)
        rows = self.rows()
        self.assertEqual(list(rows), ["2026-12-17", "2026-12-18", "2026-12-21"])  # 12-16 早於累積起始日
        self.assertEqual((rows["2026-12-17"]["close"], rows["2026-12-17"]["prev_close"]), (100.0, 97.0))
        # 除息日昨收先扣股利：101 ÷ (100 − 2) − 1
        self.assertEqual((rows["2026-12-18"]["prev_close"], rows["2026-12-18"]["chg_pct"]), (98.0, 3.06))
        self.assertTrue(all(r["finalized"] is True for r in rows.values()))
        self.assertEqual(self.repair(), 0)

    def test_repair_keeps_valuation_in_line_with_the_final_close(self):
        self.write_rows({**row("AAPL", "2026-12-17", close=80.0, prev=97.0), "finalized": False,
                         "pe": 20.0, "pb": None, "market_cap_musd": 4000},
                        {**row("AAPL", "2026-12-21", close=105.0, prev=101.0), "finalized": True})
        self.repair()
        got = {d: (r["pe"], r["pb"], r["market_cap_musd"]) for d, r in self.rows().items()}
        self.assertEqual(got["2026-12-17"], (25.0, None, 5000))        # 收盤價 80 更正為 100
        self.assertEqual(got["2026-12-18"], (None, None, None))        # 當天沒有抓到，不推算

    def test_price_is_restored_to_the_pre_split_level(self):
        bars = [("2026-12-17", 50.0, 50.0, 0.0, 0.0), ("2026-12-18", 51.0, 51.0, 0.0, 0.0),
                ("2026-12-21", 52.0, 52.0, 0.0, 2.0)]
        r = us_month_repair.build_row("AAPL", "2026-12-18", bars)
        self.assertEqual((r["close"], r["prev_close"], r["chg_pct"]), (102.0, 100.0, 2.0))
        self.assertIsNone(us_month_repair.build_row("AAPL", "2026-12-17", bars))

    def fill(self, *bars, through="2026-12-21"):
        return us_month_repair.fill_ohlcv("us-stock", through, fetch=lambda *_: {"AAPL": list(bars)})

    def ohlcv(self, day="2026-12-21"):
        return [self.rows()[day][k] for k in us_month_repair.OHLCV]

    def test_ohlcv_is_filled_corrected_and_never_lost(self):
        self.write_rows({**row("AAPL", close=105.0), "finalized": True, "pe": 20.0})
        self.assertEqual(self.fill(("2026-12-21", 105.0, 105.0, 0.0, 0.0, 101.0, 106.0, 100.0, 900.0)), 1)
        self.assertEqual(self.ohlcv(), [101.0, 106.0, 100.0, 900])
        final = ("2026-12-21", 105.0, 105.0, 0.0, 0.0, 101.0, 106.0, 100.0, 1000.0)
        self.assertEqual((self.fill(final), self.fill(final)), (1, 0), "當晚的成交量之後要更正，相同就不重寫")
        self.assertEqual(self.fill(), 0)
        self.assertEqual((self.ohlcv(), self.rows()["2026-12-21"]["pe"]), ([101.0, 106.0, 100.0, 1000], 20.0))

    def test_ohlcv_that_disagrees_with_the_saved_close_is_not_stored(self):
        self.write_rows({**row("AAPL", close=105.0), "finalized": True})
        nan = float("nan")
        for bar in ((104.0, 101.0, 106.0, 100.0, 9.0), (105.0, 101.0, 104.0, 100.0, 9.0), (105.0, nan, 106.0, 100.0, 9.0)):
            with self.subTest(bar):
                self.assertEqual(self.fill(("2026-12-21", bar[0], bar[0], 0.0, 0.0, *bar[1:])), 0)
        self.assertEqual(self.ohlcv(), [None] * 4)

    def test_ohlcv_is_restored_to_the_pre_split_level(self):
        self.write_rows({**row("AAPL", close=105.0), "finalized": True})
        self.fill(("2026-12-21", 52.5, 52.5, 0.0, 0.0, 50.0, 53.0, 49.0, 200.0), ("2026-12-22", 53.0, 53.0, 0.0, 2.0, 53.0, 53.0, 53.0, 1.0))
        self.assertEqual(self.ohlcv(), [100.0, 106.0, 98.0, 100])

    def test_qa_rejects_prices_outside_the_day_range(self):
        good = {"symbol": "A", "date": "2026-12-21", "close": 5, "open": 4, "high": 6, "low": 3, "volume": 1}
        self.assertEqual(qa_gate._ohlc_errors([good, {**good, "open": None, "high": None, "low": None, "volume": None}]), [])
        for change in ({"open": 7}, {"close": 2}, {"volume": -1}):
            self.assertTrue(qa_gate._ohlc_errors([{**good, **change}]))

    def test_intraday_price_cannot_replace_a_final_close(self):
        final = {**row("AAPL", close=105.0), "finalized": True}
        self.write_rows(final)
        self.write_rows({**row("AAPL", close=104.0), "finalized": False})
        self.assertEqual(self.rows()["2026-12-21"]["close"], 105.0)

    def test_daily_run_survives_source_failure(self):
        self.write_rows({**row("AAPL", "2026-12-21"), "finalized": True})
        self.patch(us_month_repair, repair=mock.Mock(side_effect=OSError("down")))
        self.assertEqual(us_month_repair.repair_quietly("us-stock", "2026-12-21"), 0)

    def test_quote_right_after_the_bell_is_not_final(self):
        def at(hour, minute):
            return dt.datetime(2026, 12, 22, hour, minute, tzinfo=UTC)
        self.assertFalse(fetch_us_data.session_finalized("2026-12-22", at(21, 0)))
        self.assertTrue(fetch_us_data.session_finalized("2026-12-22", at(22, 0)))
        self.assertTrue(fetch_us_data.session_finalized("2026-12-21", at(15, 0)))


class QaGate(unittest.TestCase):
    def test_structure_errors(self):
        good = month_doc([row(), row(date="2026-12-18")])
        self.assertEqual(qa_gate._us_etf_month_errors(good, "market", "2026-12"), [])
        for label, rows in {"重複": [row(), row()], "日期無效": [row(date="2026-11-30")],
                            "混入非美股": [row("0050.TW")]}.items():
            with self.subTest(label):
                self.assertIn(label, "；".join(qa_gate._us_etf_month_errors(month_doc(rows), "market", "2026-12")))
        wrong = copy.deepcopy(good)
        wrong["meta"]["record_count"] = 1
        self.assertTrue(qa_gate._us_etf_month_errors(wrong, "market", "2026-12"))

    def test_value_reconciliation_and_isolation(self):
        src = source([etf()])
        self.assertEqual(qa_gate._us_etf_market_errors([row()], src, {"AAPL"}), [])
        # 舊寫入器把漲跌幅當成漲跌金額：354.71、+3.17% 被寫成昨收 351.54、+0.9%
        self.assertTrue(qa_gate._us_etf_market_errors([row(chg=0.9)], source([]), set()))
        self.assertTrue(qa_gate._us_etf_market_errors([row(close=102.0, chg=2.0)], src, set()))
        self.assertTrue(qa_gate._us_etf_market_errors([row("AAPL")], source([]), {"AAPL"}))

    def test_repo_data_passes_and_domains_do_not_overlap(self):
        def load(rel):
            with open(os.path.join(ROOT, "data", rel), encoding="utf-8") as f:
                return json.load(f)
        ours = {i["sym"] for i in load("us-etf/us-etf-info.json")["items"]}
        self.assertFalse(ours & {s["sym"] for s in load("us-stock/us-stock-info.json")["items"]})
        self.assertFalse(any("." in s for s in ours))

    def test_only_p3_job_writes_us_etf_domain(self):
        with open(os.path.join(ROOT, "skills", "data", "fetch_data.py"), encoding="utf-8") as f:
            self.assertNotIn('domain="us-etf"', f.read())


# ============================================================
# P4 美股個股行情月檔（原 test_us_stock_market.py）
# ============================================================
# P4 US Stock 行情月檔回歸：漲跌幅口徑、昨收來源與美東交易日。

sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import fetch_us_stock_market as market_stock  # noqa: E402


def stock(sym="AAPL", price=328.73, chg=0.66, prev=326.57, date="2026-12-17", **extra):
    return {"sym": sym, "name": sym, "sector": "Technology", "chg_20d": -7.43,
            "price": price, "chg": chg, "prev_close": prev, "trade_date": date, **extra}


class FixedNow(dt.datetime):
    current = dt.datetime(2026, 12, 18, 0, 0, tzinfo=dt.timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz)


class MarketWriter_stock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tmp.name
        self.source = os.path.join(self.data, "us-stocks.json")
        self.out = os.path.join(self.data, "us-stock")
        os.makedirs(self.out)
        for target, name, value in ((market_stock, "US_STOCKS_PATH", self.source),
                                    (market_stock, "datetime", FixedNow), (writer, "OUT", self.data),
                                    (us_month_repair, "PRICES_DIR", self.data),
                                    (us_month_repair, "fill_ohlcv", lambda *_: 0)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_writer(self, stocks, now="2026-12-18T00:00:00+00:00", as_of="2026-12-18 01:44:53 UTC"):
        with open(self.source, "w", encoding="utf-8") as f:
            json.dump({"meta": {"as_of": as_of, "returns_as_of": "2026-12-18"}, "stocks": stocks}, f)
        with mock.patch.object(FixedNow, "current", dt.datetime.fromisoformat(now)):
            return market_stock.main()

    def month(self, month="2026-12"):
        with open(os.path.join(self.out, "market", f"us-stock-market-{month}.json"), encoding="utf-8") as f:
            return market_months.expand_rows(json.load(f))

    def test_chg_is_percent_and_prev_close_comes_from_source(self):
        self.assertEqual(self.run_writer([stock()]), 0)
        r = self.month()["market_data"][0]
        self.assertEqual((r["close"], r["prev_close"], r["chg_pct"]), (328.73, 326.57, 0.66))

    def test_date_is_new_york_trade_date_not_fetch_date(self):
        self.run_writer([stock()])
        doc = self.month()
        r = doc["market_data"][0]
        self.assertEqual({r["date"], doc["meta"]["as_of"], doc["meta"]["source_date"]}, {"2026-12-17"})

    def test_file_is_compact_with_one_line_per_row(self):
        self.run_writer([stock(), stock("MSFT")])
        with open(os.path.join(self.out, "market", "us-stock-market-2026-12.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(json.loads(text)["columns"],
                         ["symbol", "date", "close", "prev_close", "chg_pct", "finalized", "chg_20d",
                          "pe", "pb", "market_cap_musd", "open", "high", "low", "volume"])
        self.assertIn('\n["AAPL","2026-12-17",328.73,326.57,0.66,true,-7.43,null,null,null,null,null,null,null],\n', text)

    def test_valuation_is_saved_every_day(self):
        self.run_writer([stock(pe=36.60690, pb=42.62012, market_cap=4777123456789), stock("LOSS", pe="Infinity")])
        a, loss = self.month()["market_data"]
        self.assertEqual((a["pe"], a["pb"], a["market_cap_musd"]), (36.61, 42.62, 4777123))
        self.assertEqual((loss["pe"], loss["pb"], loss["market_cap_musd"]), (None, None, None))

    def test_days_accumulate_and_rerun_is_idempotent(self):
        self.run_writer([stock()])
        for _ in range(2):
            self.run_writer([stock(price=337.76, chg=2.75, prev=328.73, date="2026-12-18")],
                            now="2026-12-19T00:00:00+00:00")
        doc = self.month()
        self.assertEqual([(r["date"], r["close"]) for r in doc["market_data"]],
                         [("2026-12-17", 328.73), ("2026-12-18", 337.76)])
        self.assertEqual(doc["meta"]["record_count"], 2)

    def test_new_year_morning_goes_to_previous_month_file(self):
        self.run_writer([stock(date="2026-12-31")], now="2026-12-31T22:30:00+00:00")
        self.assertEqual(sorted(os.listdir(self.out)), ["market", "us-stock-info.json"])
        self.assertEqual(os.listdir(os.path.join(self.out, "market")), ["us-stock-market-2026-12.json"])

    def test_stock_without_trade_date_is_not_given_the_batch_date(self):
        self.assertEqual(self.run_writer([stock(), stock("AES", price=15.04, chg=0.0, prev=15.04, date=None)]), 0)
        self.assertEqual([r["symbol"] for r in self.month()["market_data"]], ["AAPL"])

    def test_suspended_stock_does_not_touch_an_older_month_file(self):
        self.run_writer([stock(), stock("OLD", date="2026-11-20")])
        self.assertEqual(sorted(os.listdir(self.out)), ["market", "us-stock-info.json"])
        self.assertEqual(os.listdir(os.path.join(self.out, "market")), ["us-stock-market-2026-12.json"])

    def test_no_trade_date_at_all_fails_without_writing(self):
        self.assertEqual(self.run_writer([stock(date=None)]), 1)
        self.assertEqual(os.listdir(self.out), [])

    def test_legacy_source_uses_last_closed_session_and_leaves_prev_close_empty(self):
        old = stock()
        del old["trade_date"], old["prev_close"]
        self.run_writer([old])
        r = self.month()["market_data"][0]
        self.assertEqual((r["date"], r["prev_close"], r["chg_pct"]), ("2026-12-17", None, 0.66))
        self.assertEqual(market_stock._legacy_trade_date({"as_of": "2026-12-21 13:00:00 UTC"}), "2026-12-18")
        self.assertIsNone(market_stock._legacy_trade_date({}))


class StockFetch(unittest.TestCase):
    def test_trade_date_uses_new_york_time(self):
        close = dt.datetime(2026, 12, 17, 21, 0, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(fetch_us_data._quote_trade_date({"regularMarketTime": close}), "2026-12-17")
        # 台北與 UTC 已是隔天，美東仍是 12-17
        late = dt.datetime(2026, 12, 18, 1, 0, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(fetch_us_data._quote_trade_date({"regularMarketTime": late}), "2026-12-17")
        self.assertIsNone(fetch_us_data._quote_trade_date({}))

    def test_fetch_keeps_prev_close_and_trade_date(self):
        close = dt.datetime(2026, 12, 17, 21, 0, tzinfo=dt.timezone.utc).timestamp()
        yf = mock.Mock()
        yf.Ticker.return_value = mock.Mock(cashflow=None, balance_sheet=None, info={
            "currentPrice": 328.73, "previousClose": 326.57, "regularMarketTime": close, "marketCap": 1})
        row = fetch_us_data._fetch_one_stock(yf, "AAPL")
        self.assertEqual((row["chg"], row["prev_close"], row["trade_date"]), (0.66, 326.57, "2026-12-17"))


# ═══ 美股個股財務與公司事件（原 test_us_stock_p4） ═══
for sub in ("skills/data", "skills/qa-gate"):
    sys.path.insert(0, os.path.join(ROOT, *sub.split("/")))

import fetch_us_stock_corporate as corporate  # noqa: E402
import us_stock_filings as filings  # noqa: E402

TODAY = "2026-12-23"
QUARTER, HALF, YEAR = ("2026-04-01", "2026-06-30"), ("2026-01-01", "2026-06-30"), ("2025-01-01", "2025-12-31")


def facts(form, filed, accn, *items, fy=2026, fp="Q2"):
    """items：(概念, 單位, 起日或 None, 迄日, 數值)。"""
    return [(c, u, {"end": e, "val": v, "accn": accn, "fy": fy, "fp": fp, "form": form, "filed": filed,
                    **({"start": s} if s else {})}) for c, u, s, e, v in items]


def company(*groups):
    gaap = {}
    for concept, unit, fact in (f for g in groups for f in g):
        gaap.setdefault(concept, {"units": {}})["units"].setdefault(unit, []).append(fact)
    return {"facts": {"us-gaap": gaap}}


def quarter(filed="2026-08-01", accn="q2", form="10-Q", income=30):
    return facts(form, filed, accn,
                 ("NetIncomeLoss", "USD", *HALF, 55), ("NetIncomeLoss", "USD", *QUARTER, income),
                 ("NetIncomeLoss", "USD", "2025-04-01", "2025-06-30", 20),
                 ("Revenues", "USD", *QUARTER, 200), ("Revenues", "USD", *HALF, 390),
                 ("EarningsPerShareDiluted", "USD/shares", *QUARTER, 1.5),
                 ("NetCashProvidedByUsedInOperatingActivities", "USD", *HALF, 70),
                 ("Assets", "USD", None, "2026-06-30", 1000), ("Assets", "USD", None, "2025-12-31", 900),
                 # 會計準則採用日晚於期末，不可被當成財報期末
                 ("StockholdersEquity", "USD", None, "2026-07-01", 1), ("StockholdersEquity", "USD", None, "2026-06-30", 400),
                 ("CommonStockSharesOutstanding", "shares", None, "2026-06-30", 713))


def annual(filed="2026-02-10", form="10-K", equity=500):
    return facts(form, filed, "fy25",
                 ("NetIncomeLoss", "USD", *YEAR, 100), ("NetIncomeLoss", "USD", "2025-10-01", "2025-12-31", 25),
                 ("NetCashProvidedByUsedInOperatingActivities", "USD", *YEAR, 130),
                 ("Assets", "USD", None, "2025-12-31", 900), ("StockholdersEquity", "USD", None, "2025-12-31", equity),
                 fy=2025, fp="FY")


class FilingRows(unittest.TestCase):
    def rows(self, *groups):
        return filings.filing_rows("AAA", company(*groups), today=TODAY)

    def test_quarter_uses_single_quarter_income_and_year_to_date_cash_flow(self):
        [r] = self.rows(quarter())
        self.assertEqual((r["report_date"], r["form"], r["filed"], r["fiscal_period"]), ("2026-06-30", "10-Q", "2026-08-01", "Q2"))
        self.assertEqual((r["net_income"], r["revenue"], r["eps_diluted"], r["operating_cash_flow"]), (30, 200, 1.5, 70))
        self.assertEqual((r["total_assets"], r["equity"], r["currency"]), (1000, 400, "USD"))
        self.assertIsNone(r["shares_outstanding"])  # 713 股是申報單位錯誤
        self.assertIsNone(r["roe"])                 # 單季不算 ROE
        self.assertIsNone(r["goodwill"])            # 未申報留 null

    def test_revenue_reported_under_industry_specific_concepts(self):
        for concept in ("RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
                        "RegulatedAndUnregulatedOperatingRevenue"):
            only = facts("10-Q", "2026-08-01", "q2", ("NetIncomeLoss", "USD", *QUARTER, 30), (concept, "USD", *QUARTER, 80))
            self.assertEqual(self.rows(only)[0]["revenue"], 80)
            self.assertEqual(self.rows(quarter(), facts("10-Q", "2026-08-01", "q2", (concept, "USD", *QUARTER, 80)))[0]["revenue"], 200)

    def test_equity_excludes_noncontrolling_interest_when_only_the_total_is_reported(self):
        total = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
        def only(*more):
            return facts("10-K", "2026-02-10", "fy25", ("NetIncomeLoss", "USD", *YEAR, 100),
                         (total, "USD", None, "2025-12-31", 520), *more, fy=2025, fp="FY")
        [r] = self.rows(only(("MinorityInterest", "USD", None, "2025-12-31", 20)))
        self.assertEqual((r["equity"], r["roe"]), (500, 20.0))
        self.assertEqual(self.rows(only())[0]["equity"], 520)
        self.assertEqual(self.rows(only(("StockholdersEquity", "USD", None, "2025-12-31", 400)))[0]["equity"], 400)

    def test_annual_uses_full_year_and_roe_needs_positive_equity(self):
        [r] = self.rows(annual())
        self.assertEqual((r["net_income"], r["operating_cash_flow"], r["roe"]), (100, 130, 20.0))
        self.assertIsNone(self.rows(annual(equity=-5))[0]["roe"])

    def test_scope_and_amendments(self):
        self.assertEqual(self.rows(annual(filed="2025-07-13")), [])           # 早於保存起始日
        self.assertEqual(self.rows(quarter(filed="2026-12-24")), [])          # 晚於今天
        self.assertEqual(self.rows(quarter(form="8-K")), [])
        both = self.rows(quarter(), quarter("2026-09-01", "fix", "10-Q/A", income=31))
        self.assertEqual([(r["form"], r["net_income"]) for r in both], [("10-Q", 30), ("10-Q/A", 31)])
        exhibits = facts("10-K/A", "2026-03-01", "x", ("Assets", "USD", None, "2025-12-31", 900))
        self.assertEqual(len(self.rows(annual(), exhibits)), 1)               # 只補附件的更正沒有財報內容

    def test_foreign_company_uses_reporting_currency(self):
        local = [(c, "CNY" if u == "USD" else u, f) for c, u, f in annual(form="20-F")]
        translated = facts("20-F", "2026-02-10", "fy25", ("NetIncomeLoss", "USD", *YEAR, 14))
        prior = facts("20-F", "2026-02-10", "fy25", ("Assets", "CNY", None, "2024-12-31", 800))
        [r] = self.rows(translated, local, prior)
        self.assertEqual((r["currency"], r["net_income"]), ("CNY", 100))


class TempUsStock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = os.path.join(tmp.name, "data")
        os.makedirs(os.path.join(self.data, "us-stock"))
        os.makedirs(os.path.join(self.data, "us"))
        self.patch(writer, OUT=self.data)
        self.patch(qa_gate, ROOT=tmp.name)

    def patch(self, target, **attrs):
        p = mock.patch.multiple(target, **attrs)
        p.start()
        self.addCleanup(p.stop)

    def path(self, category, month):
        return os.path.join(self.data, market_months.month_path("us-stock", category, month))

    def read(self, category, month):
        with open(self.path(category, month), encoding="utf-8") as f:
            doc = json.load(f)
        key = writer.SCHEMA_REGISTRY[("us-stock", category)]["data_key"]
        return [dict(zip(doc["columns"], r)) for r in doc[key]]


class FinancialMonths(TempUsStock):
    def test_filings_are_split_by_filing_month_and_unchanged_files_are_not_rewritten(self):
        rows = filings.filing_rows("AAA", company(annual(), quarter()), today=TODAY)
        self.assertEqual(filings.write_financials(rows), 2)
        self.assertEqual([r["report_date"] for r in self.read("financial", "2026-02")], ["2025-12-31"])
        self.assertEqual([r["report_date"] for r in self.read("financial", "2026-08")], ["2026-06-30"])
        self.assertEqual(qa_gate._event_month_errors("us-stock", "financial", "filed"), [])
        before = os.stat(self.path("financial", "2026-08")).st_mtime_ns
        self.assertEqual(filings.write_financials(rows), 0)
        self.assertEqual(os.stat(self.path("financial", "2026-08")).st_mtime_ns, before)

    def test_incomplete_response_does_not_erase_saved_values(self):
        [row] = filings.filing_rows("AAA", company(quarter()), today=TODAY)
        filings.write_financials([row])
        filings.write_financials([{**row, "revenue": None, "net_income": 31}])
        [saved] = self.read("financial", "2026-08")
        self.assertEqual((saved["revenue"], saved["net_income"]), (200, 31))

    def test_failures_never_stop_the_daily_job(self):
        out = []
        filings.collect(out, "AAA", {"facts": {"us-gaap": {"Assets": {"units": {"USD": [{"end": 1}]}}}}})
        filings.collect(out, "BBB", {"facts": []})
        self.assertEqual(out, [])
        os.makedirs(os.path.dirname(self.path("financial", "2026-08")), exist_ok=True)
        with open(self.path("financial", "2026-08"), "w", encoding="utf-8") as f:
            f.write("{broken")
        rows = filings.filing_rows("AAA", company(quarter()), today=TODAY)
        self.assertIsNone(filings.write_financials(rows))
        with open(self.path("financial", "2026-08"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")  # 損壞的檔案保留原狀，不覆蓋


class CorporateMonths(TempUsStock):
    NOW = dt.datetime(2026, 12, 23, 6, 30)
    BARS = [(day, 1, 1, dividend, split, 1, 1, 1, 100) for day, dividend, split in (
        ("2025-08-11", 0.5, 0.0), ("2026-11-10", 0.25, 0.0), ("2026-12-01", 0.0, 4.0), ("2026-12-10", 0.3, 0.0))]

    def setUp(self):
        super().setUp()
        self.patch(corporate, US_DIR=os.path.join(self.data, "us"))
        for name, key, sym in (("us-stocks.json", "stocks", "AAA"), ("us-etfs.json", "etfs", "ZZZ")):
            with open(os.path.join(self.data, "us", name), "w", encoding="utf-8") as f:
                json.dump({key: [{"sym": sym}]}, f)
        self.starts = []

    def fetch(self, symbols, start, end):
        self.starts.append(start)
        return {s: [b for b in self.BARS if b[0] >= start] for s in symbols}

    def test_dividends_keep_the_amount_paid_at_the_time(self):
        events = corporate.events_from_bars("AAA", self.BARS, "2025-07-14")
        self.assertEqual([(e["event_date"], e["event_type"], e["value"]) for e in events], [
            ("2025-08-11", "dividend", 2.0), ("2026-11-10", "dividend", 1.0),
            ("2026-12-01", "split", 4.0), ("2026-12-10", "dividend", 0.3)])

    def test_spin_off_adjustment_is_not_reported_as_a_split(self):
        for ratio in (4.0, 1.5, 1.25, 0.2, 0.333333, 25.0):
            self.assertEqual(corporate.split_type(ratio), "split", ratio)
        for ratio in (1.061, 2.39, 1.241, 0.9535, 1.118):
            self.assertEqual(corporate.split_type(ratio), "adjustment", ratio)

    def test_first_run_starts_from_the_retention_date_then_only_recent_months(self):
        self.assertEqual(corporate.main(self.fetch, self.NOW), 0)
        self.assertEqual(self.starts, ["2025-07-14"])
        self.assertEqual([r["value"] for r in self.read("corporate", "2026-12")], [4.0, 0.3])
        self.assertEqual(qa_gate._event_month_errors("us-stock", "corporate", "event_date"), [])
        month = "2025-07"
        while month <= "2026-12":  # 每個月都有股利時，只檢查上個月與本月
            filings.write_months("corporate", [{"symbol": "BBB", "event_date": f"{month}-20", "event_type": "dividend",
                                               "ref": "yahoo", "value": 1.0}], "x")
            y, m = map(int, month.split("-"))
            month = f"{y + m // 12}-{m % 12 + 1:02d}"
        self.assertEqual(corporate.start_date(TODAY), "2026-11-01")
        os.remove(self.path("corporate", "2026-05"))
        self.assertEqual(corporate.start_date(TODAY), "2026-05-01")

    def test_etf_events_use_the_same_steps_in_their_own_folder(self):
        self.assertEqual(corporate.main(self.fetch, self.NOW, "us-etf"), 0)
        self.assertEqual(self.starts, ["2025-07-14"])
        self.assertTrue(os.path.isfile(os.path.join(self.data, market_months.month_path("us-etf", "corporate", "2026-12"))))
        self.assertFalse(os.path.isdir(os.path.join(self.data, "us-stock", "corporate")))
        self.assertEqual(qa_gate._event_month_errors("us-etf", "corporate", "event_date"), [])

    def test_source_failure_writes_nothing(self):
        self.assertEqual(corporate.main(lambda *_: {}, self.NOW), 1)
        self.assertEqual(os.listdir(os.path.join(self.data, "us-stock")), [])

    def test_qa_reports_wrong_month_duplicates_and_etfs(self):
        corporate.main(self.fetch, self.NOW)
        with open(self.path("corporate", "2026-12"), encoding="utf-8") as f:
            doc = json.load(f)
        doc["events"].append(["SPY", "2026-11-30", "dividend", "yahoo", 1.0, None])
        doc["events"].append(doc["events"][0])
        with open(self.path("corporate", "2026-12"), "w", encoding="utf-8") as f:
            json.dump(doc, f)
        with open(os.path.join(self.data, "us", "us-etfs.json"), "w", encoding="utf-8") as f:
            json.dump({"etfs": [{"sym": "SPY"}]}, f)
        text = "；".join(qa_gate._event_month_errors("us-stock", "corporate", "event_date"))
        for word in ("筆數", "重複", "日期", "混入 ETF"):
            self.assertIn(word, text)


class PastMarketMonths(TempUsStock):
    def write(self, **changes):
        columns = writer.SCHEMA_REGISTRY[("us-stock", "market")]["columns"]
        row = {**dict.fromkeys(columns), "symbol": "AAPL", "date": "2026-10-01", "close": 102.0, "prev_close": 100.0,
               "chg_pct": 2.0, "finalized": True, "open": 101.0, "high": 103.0, "low": 99.0, "volume": 10, **changes}
        result = writer.write_month_file("us-stock", "market", [row], source="test", month="2026-10",
                                         as_of="2026-10-31", merge=lambda _old, new: new)
        self.assertEqual(result["status"], "complete", result)

    def test_history_months_are_checked_every_time(self):
        self.write()
        self.assertEqual(qa_gate._past_market_errors("us-stock", "2026-12"), [])
        for wrong in ({"high": 101.5}, {"chg_pct": 5.0}, {"close": 0.0}):
            self.write(**wrong)
            self.assertEqual(len(qa_gate._past_market_errors("us-stock", "2026-12")), 1, wrong)
        self.assertEqual(qa_gate._past_market_errors("us-stock", "2026-10"), [])  # 當月由各領域的檢查負責

    def test_parallel_check_matches_one_by_one(self):
        self.write(high=101.5)
        with open(self.path("market", "2026-10"), encoding="utf-8") as f:
            text = f.read()
        # 九個月：超過行程數才會分行程；每個月檔的月份都不符檔名，錯誤順序必須與月份一致
        months = [f"2026-{m:02d}" for m in range(1, 10)]
        for month in months:
            with open(self.path("market", month), "w", encoding="utf-8") as f:
                f.write(text)
        parallel = qa_gate._past_market_errors("us-stock", "2026-12")
        with mock.patch.object(qa_gate.os, "cpu_count", return_value=1):
            self.assertEqual(qa_gate._past_market_errors("us-stock", "2026-12"), parallel)
        self.assertEqual([e[:7] for e in parallel], months + ["2026-10"])

    def test_fast_path_rejects_what_row_checks_reject(self):
        schema = writer.SCHEMA_REGISTRY[("us-stock", "market")]
        types, required = schema["field_types"]["market_data"], schema["required_fields"]
        known = set(types) | set(required) | set(schema["optional_fields"])
        good = {"symbol": "AAPL", "date": "2026-10-01", "close": 102.0}
        self.assertTrue(writer._all_rows_valid([good], types, required, known))
        for wrong in ({"date": "20261001"}, {"date": None}, {"close": True}, {"close": "1"}, {"extra": 1}):
            self.assertFalse(writer._all_rows_valid([good, {**good, **wrong}], types, required, known), wrong)


class Announcements(TempUsStock):
    @staticmethod
    def page(*rows):
        return dict(zip(("form", "filingDate", "accessionNumber", "items"), map(list, zip(*rows))))

    def test_8k_from_all_needed_pages(self):
        pages = {
            "CIK0000000007.json": {"filings": {
                "recent": self.page(("8-K", "2026-12-01", "a1", "2.02,9.01"), ("10-Q", "2026-12-01", "a2", "")),
                "files": [{"name": "p1.json", "filingTo": "2026-01-31"}, {"name": "p2.json", "filingTo": "2025-01-31"}]}},
            "p1.json": self.page(("8-K", "2026-01-05", "b1", "5.02"), ("8-K", "2025-07-01", "b2", "5.02"))}
        rows = []
        filings.collect_announcements(rows, "AAA", 7, pages.__getitem__, filings.START)  # 不需要的 p2 不抓
        self.assertEqual([(r["event_date"], r["ref"], r["detail"]) for r in rows],
                         [("2026-12-01", "a1", "2.02,9.01"), ("2026-01-05", "b1", "5.02")])
        filings.collect_announcements(rows, "BBB", 8, pages.__getitem__, filings.START)
        self.assertEqual(len(rows), 2)
        self.assertEqual(filings.write_announcements(rows), 2)
        self.assertEqual(qa_gate._event_month_errors("us-stock", "corporate", "event_date"), [])
        starts = filings.announcement_starts(TODAY)
        self.assertEqual((starts("AAA"), starts("BBB")), ("2026-11-01", filings.START))

    def test_contact_goes_only_to_sec_and_missing_secret_skips(self):
        import fetch_sec_edgar as sec
        seen = []

        def opened(req, timeout):
            seen.append(req.get_header("User-agent"))
            raise ValueError
        with mock.patch.object(sec, "CONTACT", "someone@example.com"), \
                mock.patch.object(sec.urllib.request, "urlopen", opened):
            for url in ("https://data.sec.gov/x", sec.TICKERS_MIRROR):
                with self.assertRaises(ValueError):
                    sec.http_json(url)
        self.assertEqual(seen, ["mklab-stock someone@example.com", "mklab-stock"])
        with mock.patch.object(sec, "CONTACT", ""), mock.patch.object(sec, "get_tickers") as tickers:
            self.assertEqual(sec.main(), 0)
            tickers.assert_not_called()



class FactsEveryFifteenDays(TempUsStock):
    """財報每家每 15 天抓一次；8-K 公告與評分每次執行都更新。"""
    CIKS = {"AAA": 1, "BBB": 2, "CCC": 3, "DDD": 4, "EEE": 5}

    def run_sec(self, rows, today, *args, broken=(), written=0):
        import fetch_sec_edgar as sec
        out, stocks = os.path.join(self.data, "us-stock", "us-stock-financial-annual.json"), os.path.join(self.data, "us", "us-stocks.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        os.makedirs(os.path.dirname(stocks), exist_ok=True)
        for path, doc in ((out, {"stocks": rows}),
                          (stocks, {"stocks": [{"sym": s, "price": 10.0} for s in self.CIKS]})):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f)
        fetched, announced = [], []

        def companyfacts(cik):
            fetched.append(cik)
            return company() if cik in broken else company(annual())

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromisoformat(f"{today}T09:00:00+08:00")
        with mock.patch.multiple(sec, CONTACT="x@example.com", OUT=out, US_STOCKS=stocks, SLEEP=0,
                                 get_tickers=lambda: self.CIKS, fetch_companyfacts=companyfacts), \
                mock.patch.object(sec.dt, "datetime", Clock), \
                mock.patch.object(sys, "argv", ["fetch_sec_edgar.py", *args]), \
                mock.patch.multiple(filings, write_financials=lambda rows: written, write_announcements=lambda rows: 0,
                                    collect_announcements=lambda rows, sym, *a: announced.append(sym)):
            self.assertEqual(sec.main(), 0)
        self.assertEqual(announced, list(self.CIKS))
        with open(out, encoding="utf-8") as f:
            return fetched, {s["sym"]: s for s in json.load(f)["stocks"]}

    @staticmethod
    def row(sym, cik, day):
        return {"sym": sym, "cik": cik, "src": "SEC_EDGAR", "fetched_at": f"{day}T09:00:00+08:00",
                "years": {"2025-12-31": {"NetIncome": 7}}, "scores": {}, "missing_inputs": []}

    def test_only_due_companies_are_fetched(self):
        # AAA 滿 15 天、BBB 14 天、CCC CIK 變更、DDD 在解析規則改變前抓的、EEE 新加入
        rows = [self.row("AAA", 1, "2027-01-05"), self.row("BBB", 2, "2027-01-06"),
                self.row("CCC", 9, "2027-01-19"), self.row("DDD", 4, "2026-12-23")]
        fetched, stocks = self.run_sec(rows, "2027-01-20")
        self.assertEqual(fetched, [1, 3, 4, 5])
        self.assertEqual(stocks["AAA"]["fetched_at"][:10], "2027-01-20")
        self.assertEqual(stocks["BBB"]["fetched_at"][:10], "2027-01-06")
        self.assertEqual(stocks["BBB"]["years"], {"2025-12-31": {"NetIncome": 7}})
        self.assertTrue(stocks["BBB"]["missing_inputs"])  # 沒重抓的公司仍重算評分
        self.assertEqual(self.run_sec(rows, "2027-01-20", "--full")[0], [1, 2, 3, 4, 5])

    def test_failures_are_retried_on_the_next_run(self):
        rows = [self.row(s, c, "2027-01-01") for s, c in self.CIKS.items()]
        _, stocks = self.run_sec(rows, "2027-01-20", broken={2})
        self.assertEqual((stocks["BBB"]["fetched_at"][:10], stocks["BBB"]["years"]),
                         ("2027-01-01", {"2025-12-31": {"NetIncome": 7}}))
        _, stocks = self.run_sec(rows, "2027-01-20", written=None)  # 財務月份檔寫入失敗
        self.assertEqual({s["fetched_at"][:10] for s in stocks.values()}, {"2027-01-01"})


class StockReader(TempUsStock):
    """網頁、資料稽核與 Telegram 共用的個股清單。"""
    OLD = {"meta": {}, "stocks": [{"sym": "OLD"}]}

    def setUp(self):
        super().setUp()
        self.save("us/us-stocks.json", self.OLD)
        stocks = [{"sym": s, "name": s, "pe": 9, "price": 1.0, "chg": 1.0, "trade_date": "2026-12-22"} for s in ("AAA", "BBB", "CCC")]
        market_stock.write_info(stocks, {"as_of": "2026-12-22 21:00:25 UTC"}, "2026-12-22", "stamp")

    def save(self, rel, doc):
        with open(os.path.join(self.data, rel), "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def load(self, rel):
        with open(os.path.join(self.data, rel), encoding="utf-8") as f:
            return json.load(f)

    def month(self, *rows):
        result = writer.write_month_file("us-stock", "market", [
            {"symbol": s, "date": d, "close": c, "prev_close": None, "chg_pct": 2.0, "finalized": f, "chg_20d": None}
            for s, d, c, f in rows], source="x", month=rows[0][1][:7], as_of=rows[-1][1], extra_meta={"market": "US"})
        self.assertEqual(result["status"], "complete")

    def get(self, month, day):
        return market_months.read_us_stocks(self.load, month, dt.datetime.fromisoformat(f"{month}-{day}"))

    def test_latest_quote_joins_basic_data(self):
        self.month(("AAA", "2026-12-21", 10.0, True), ("AAA", "2026-12-22", 11.0, True), ("BBB", "2026-12-04", 5.0, None))
        doc = self.get("2026-12", "23")
        self.assertEqual([(s["price"], s["trade_date"], s["pe"]) for s in doc["stocks"]],
                         [(11.0, "2026-12-22", 9), (5.0, "2026-12-04", 9), (None, None, 9)])
        self.assertEqual((doc["meta"]["trade_date"], doc["meta"]["finalized"], doc["meta"]["count"]), ("2026-12-22", True, 3))
        self.assertNotIn("price", self.load("us-stock/us-stock-info.json")["items"][0])

    def test_start_of_month_also_reads_the_previous_month(self):
        self.month(("AAA", "2026-12-31", 10.0, True), ("BBB", "2026-12-31", 5.0, True))
        self.assertEqual(self.get("2027-01", "02")["stocks"][0]["price"], 10.0)
        self.month(("AAA", "2027-01-04", 12.0, False))
        doc = self.get("2027-01", "05")
        self.assertEqual([s["price"] for s in doc["stocks"]], [12.0, 5.0, None])
        self.assertFalse(doc["meta"]["finalized"])

    def test_missing_or_corrupt_new_files_fall_back(self):
        self.assertEqual(self.get("2026-12", "23"), self.OLD)
        self.month(("AAA", "2026-12-22", 11.0, True))
        doc = self.load("us-stock/market/us-stock-market-2026-12.json")
        self.save("us-stock/market/us-stock-market-2026-12.json", {**doc, "market_data": [["AAA"]]})
        self.assertEqual(self.get("2026-12", "23"), self.OLD)


if __name__ == "__main__":
    unittest.main()

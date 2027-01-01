#!/usr/bin/env python3
"""台股月份檔（P5 ETF、P6 上市個股）：行情、持股、配息與分割、財務與公司事件、讀取與 QA。不連網。"""
import copy
import datetime as dt
import gzip
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("skills/data", "skills/qa-gate"):
    sys.path.insert(0, os.path.join(ROOT, *sub.split("/")))

import data_rules  # noqa: E402
import fetch_tdcc_shareholders as tdcc  # noqa: E402
import market_months  # noqa: E402
import qa_gate  # noqa: E402
import tw_etf_months as p5  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

NOW = dt.datetime(2026, 12, 23, 18, 0, tzinfo=market_months.TAIPEI)


def quote(symbol, close, **extra):
    return {"stock_id": symbol, "close": close, "open": close, "high": close, "low": close, "volume": 1000.0, **extra}


class TempData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = tmp.name
        self.actions = []
        for patch in (mock.patch.object(writer, "OUT", self.out),
                      mock.patch.object(p5.corporate_actions, "load_actions", lambda **_: self.actions),
                      mock.patch.object(p5, "print", lambda *a, **k: None, create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.margins = {}
        self.otc_margins = {}

        def quotes(day, markets=None):
            path = os.path.join(self.out, "history", day.replace("-", "") + ".json")
            if not os.path.exists(path):
                return {}
            with open(path, encoding="utf-8") as f:
                return {r["stock_id"]: r for r in json.load(f)["stocks"]}
        for patch in (mock.patch.object(p5, "official_quotes", quotes),
                      mock.patch.object(p5, "fetch_margins", lambda day: self.margins.get(day, {})),
                      mock.patch.object(p5, "fetch_tpex_margins",
                                        lambda day: self.otc_margins.get(day, {"9999B": (0, 0)})),
                      mock.patch.object(p5.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, rel, doc):
        path = os.path.join(self.out, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False))

    def snapshot(self, day, *rows):
        self.put(f"history/{day}.json", {"stocks": list(rows)})

    def rows(self, category, month="2026-12"):
        return p5._month_rows(category, month)


class Market(TempData):
    def row(self, symbol, day):
        return self.rows("market").get((symbol, day))

    def test_prev_close_skips_no_trade_days_and_excludes_stocks(self):
        self.assertEqual(p5.writer.write_month_file(
            "tw-etf", "market", [{"symbol": "0050", "date": "2026-11-30", "close": 100, "prev_close": None,
                                  "chg_pct": None, "finalized": True}],
            source="t", month="2026-11", as_of="2026-11-30", extra_meta={"market": "TW"})["status"], "complete")
        self.snapshot("20261201", quote("0050", None), quote("2330", 1010))
        self.snapshot("20261202", quote("0050", 102), quote("2330", 1020))
        self.assertEqual(p5.write_market(NOW), [])
        self.assertEqual({k[0] for k in self.rows("market")}, {"0050"})
        self.assertIsNone(self.row("0050", "2026-12-01"), "沒有成交不可寫列")
        row = self.row("0050", "2026-12-02")
        self.assertEqual((row["prev_close"], row["chg_pct"], row["volume"], row["finalized"]), (100, 2.0, 1000, True))

    def test_margin_balances_are_kept_once_saved(self):
        self.snapshot("20261201", quote("0050", 100), quote("00679B", 26))
        self.margins["2026-12-01"] = {"0050": (13519, 23)}
        self.assertEqual(p5.write_market(NOW), [])
        self.assertEqual((self.row("0050", "2026-12-01")["margin_bal"], self.row("0050", "2026-12-01")["short_bal"]),
                         (13519, 23))
        self.assertIsNone(self.row("00679B", "2026-12-01")["margin_bal"])
        self.margins.clear()  # 已存過的日期不再查詢
        p5.write_market(NOW)
        self.assertEqual(self.row("0050", "2026-12-01")["margin_bal"], 13519)

    def test_etf_margin_waits_for_both_exchanges(self):
        self.snapshot("20261201", quote("0050", 100), quote("00679B", 26))
        self.margins["2026-12-01"] = {"0050": (13519, 23)}
        self.otc_margins["2026-12-01"] = {}
        p5.write_market(NOW)
        self.assertIsNone(self.row("0050", "2026-12-01")["margin_bal"])
        self.otc_margins["2026-12-01"] = {"00679B": (2863, 26)}
        p5.write_market(NOW)
        self.assertEqual(self.row("0050", "2026-12-01")["margin_bal"], 13519)
        self.assertEqual(self.row("00679B", "2026-12-01")["short_bal"], 26)

    def test_info_keeps_name_and_units_when_official_sources_are_down(self):
        self.put("etf-meta.json", {"meta": {"as_of": "2026-12-01", "source": "s"},
                                   "etfs": [{"sym": "0050", "market": "TWSE"}]})
        self.put("tw-etf-meta.json", {"funds": {}})
        self.put("etf-classified.json", {"etfs": []})
        self.put("tw-etf-fees.json", {"funds": {"0050": {"fee_verified": True, "effective_fee": {"total_fee_pct": 0.1}, "aum": {}}}})
        with mock.patch.object(p5, "official_units", lambda etfs, old: {"0050": old.get("0050", {}).get("units", 5)}), \
                mock.patch.object(p5, "official_short_names", lambda day: {"0050": "元大台灣50"}):
            self.snapshot("20261201", quote("0050", 100))
            p5.write_market(NOW)
            self.assertEqual(p5.write_info(NOW), [])
        with mock.patch.object(p5, "official_units", lambda etfs, old: {"0050": old["0050"]["units"]}), \
                mock.patch.object(p5, "official_short_names", lambda day: {}):
            self.assertEqual(p5.write_info(NOW), [])
        item = p5._load("tw-etf/tw-etf-info.json")["items"][0]
        self.assertEqual((item["short_name"], item["units"]), ("元大台灣50", 5))
        self.assertEqual(item["fee"]["effective_fee"]["total_fee_pct"], 0.1)
        self.assertNotIn("aum", item["fee"])

    def test_split_adjusts_prev_close(self):
        self.actions = [{"sym": "0053", "ratio": 8, "halt_from": "2026-12-02", "resume_date": "2026-12-04"}]
        self.snapshot("20261201", quote("0053", 200), quote("0050", 1))
        self.snapshot("20261202", quote("0050", 1))
        self.snapshot("20261204", quote("0053", 26))
        p5.write_market(NOW)
        row = self.row("0053", "2026-12-04")
        self.assertEqual((row["prev_close"], row["chg_pct"]), (25, 4.0))

    def test_missing_snapshot_row_means_unknown_prev_close(self):
        self.snapshot("20261201", quote("00635U", 41))
        self.snapshot("20261202", quote("0050", 1))
        self.snapshot("20261203", quote("00635U", 37))
        p5.write_market(NOW)
        row = self.row("00635U", "2026-12-03")
        self.assertEqual((row["prev_close"], row["chg_pct"]), (None, None))

    def test_nav_only_from_official_source_at_close(self):
        self.snapshot("20261201", *(quote(s, 10) for s in ("0050", "0056", "00690")))
        self.put("etf-nav-history/2026-12.csv", "record_date,etf_code,nav,close,premium_discount_pct,prev_nav,source\n"
                 "2026-12-01,0050,9.9,10.0,1.01,9,TWSE_MIS\n"
                 "2026-12-01,0056,9.9,9.8,-1.0,9,TWSE_MIS\n"     # 盤中擷取
                 "2026-12-01,00690,9.9,10.0,1.01,,MONEYDJ\n")
        p5.write_market(NOW)
        self.assertEqual([self.row(s, "2026-12-01")["nav_est"] for s in ("0050", "0056", "00690")], [9.9, None, None])

    def test_rerun_keeps_uncovered_rows_and_drops_removed_ones(self):
        self.snapshot("20261201", quote("0050", 10), quote("0056", 20), quote("00690", 30))
        p5.write_market(NOW)
        path = os.path.join(self.out, "tw-etf", "market", "tw-etf-market-2026-12.json")
        before = os.stat(path).st_mtime_ns
        p5.write_market(NOW)
        self.assertEqual(os.stat(path).st_mtime_ns, before, "沒有變動不可重寫")
        # 已存的日期不再向交易所查詢；只有登記為移出的列不保留
        self.snapshot("20261201", quote("0052", 5))
        self.put("history-repair-log.json", {"removed_cells": [["20261201", "0056"]]})
        p5.write_market(NOW)
        self.assertEqual({k[0] for k in self.rows("market")}, {"0050", "00690"})

    def test_failed_query_stops_at_that_day(self):
        def quotes(day, markets=None):
            if day == "2026-12-02":
                raise RuntimeError("307")
            return {"0050": quote("0050", 10)} if day in ("2026-12-01", "2026-12-03") else {}
        with mock.patch.object(p5, "official_quotes", quotes):
            errors = p5.write_market(NOW)
        self.assertEqual({k[1] for k in self.rows("market")}, {"2026-12-01"})
        self.assertIn("2026-12-02", errors[0])

    def test_history_before_start_month_is_not_converted(self):
        self.snapshot("20261130", quote("0050", 10))
        self.snapshot("20261201", quote("0050", 10))
        p5.write_market(NOW.replace(day=5))
        self.assertEqual(os.listdir(os.path.join(self.out, "tw-etf", "market")), ["tw-etf-market-2026-12.json"])


class Holdings(TempData):
    def write(self, **funds):
        self.put("etf-holdings.json", {"holdings": {k.lstrip("s"): v for k, v in funds.items()}})
        self.assertEqual(p5.write_holdings(NOW), [])

    @staticmethod
    def fund(*items, day="2026-12-22", n=None, src="A"):
        return {"asof": day, "n": len(items) if n is None else n or None, "src": src, "items": list(items)}

    def test_problems(self):
        cases = {
            "正常": ("0050", self.fund(["2330", "台積電", 60, 1], ["RP", "RP", None]), False),
            "槓桿": ("00631L", self.fund(["TX", "期貨", 199]), False),
            "反向": ("00632R", self.fund(["TX", "期貨", 101]), False),
            "單位錯誤": ("00663L", self.fund(["TX", "期貨", 3471]), True),
            "國泰期貨口數": ("00664R", self.fund(["TX", "台股期貨", 41, None], src="CATHAY"), True),
            "超過上限": ("00736", self.fund(["2330", "台積電", 120.2]), True),
            "負權重": ("0050", self.fund(["2330", "台積電", -5]), True),
            "重複": ("0050", self.fund(["2330", "台積電", 5], ["2330", "台積電", 5]), True),
            "沒有權重": ("0050", self.fund(["RP", "RP", None]), True),
            "反向 ETF 以負權重列空方部位（00651R）": ("00651R", self.fund(["HSI", "恆生指數期貨", -101.89, -41]), False),
            "一般 ETF 權重合計為負": ("0050", self.fund(["2330", "台積電", -50]), True),
            "沒有日期": ("0050", self.fund(["2330", "台積電", 5], day=None), True),
            "未來日期": ("0050", self.fund(["2330", "台積電", 5], day="2026-12-24"), True),
        }
        for label, (symbol, entry, bad) in cases.items():
            with self.subTest(label):
                self.assertEqual(p5.holdings_problem(symbol, entry, "2026-12-23") is not None, bad)

    def test_cathay_futures_contracts_are_not_weights(self):
        self.write(s00893=self.fund(["TSLA", "TESLA", 98.9, 100], ["NQ", "小型那斯達克100指數", 9, None], src="CATHAY"))
        self.assertEqual([r["weight_pct"] for r in self.rows("holdings").values()], [98.9, None])

    def test_known_wrong_weights_are_removed_from_website_file(self):
        doc = {"holdings": {
            "00893": self.fund(["NQ", "小型那斯達克100指數", 9, None], ["TSLA", "TESLA", 98.9, 100], src="CATHAY"),
            "00633L": self.fund(["SFCX6F", "2026/11富時中國A50指數", 189.3], ["202611SFCX6F", "富時中國A50指數", 189.3],
                                ["202611WOAFX6F", "富邦上証ETF期貨", 4.6], ["RP_NTD", "RP", None], src="FUBON+CMONEY"),
            "0050": self.fund(["2330", "台積電", 60, 1], ["RP", "RP", None], src="MONEYDJ_ALL")}}
        kept = json.loads(json.dumps(doc["holdings"]["0050"]["items"]))
        self.assertTrue(data_rules.sanitize_etf_holdings_doc(doc))
        self.assertEqual(data_rules.sanitize_etf_holdings_doc(doc), [])
        items = {k: v["items"] for k, v in doc["holdings"].items()}
        self.assertEqual(items["00893"], [["TSLA", "TESLA", 98.9, 100], ["NQ", "小型那斯達克100指數", None, None]])
        self.assertEqual([i[0] for i in items["00633L"]], ["SFCX6F", "202611WOAFX6F", "RP_NTD"])
        self.assertEqual(doc["holdings"]["00633L"]["n_listed"], 3)
        self.assertEqual(items["0050"], kept)

    def test_top10_with_duplicate_removed_is_not_reported_as_total(self):
        rows = [[f"S{i}", f"股{i}", 1.0 + i] for i in range(8)] + [["NQZ6F", "期貨", 5.5], ["202612NQZ6F", "期貨", 5.5]]
        doc = {"holdings": {"00783": self.fund(*rows, n=0, src="FUBON+CMONEY")}}
        for _ in range(2):
            data_rules.sanitize_etf_holdings_doc(doc)
            self.assertEqual((doc["holdings"]["00783"]["n"], doc["holdings"]["00783"]["n_listed"]), (None, 9))

    def test_group_is_replaced_whole_and_partial_never_overwrites_complete(self):
        self.write(s0050=self.fund(["2330", "台積電", 50, 1], ["2454", "聯發科", 5, 1]))
        self.write(s0050=self.fund(["2330", "台積電股份", 51, 1], src="B"))
        self.assertEqual([k[3] for k in self.rows("holdings")], ["台積電股份"], "換來源時不可兩份並存")
        self.write(s0050=self.fund(["2330", "台積電", 9], n=0, src="C"))
        self.assertEqual([r["weight_pct"] for r in self.rows("holdings").values()], [51])
        self.write(s0050=self.fund(["2330", "台積電", 9], day="2026-12-23", n=0, src="C"))
        meta = p5._load("tw-etf/holdings/tw-etf-holdings-2026-12.json")["meta"]
        self.assertEqual(meta["sources"], {"0050": {"2026-12-22": "B", "2026-12-23": "C"}})
        self.assertEqual(meta["partial"], {"0050": ["2026-12-23"]})


class Corporate(TempData):
    TWSE = {"stat": "OK", "fields": ["資料日期", "股票代號", "權值+息值", "權/息"],
            "data": [["115年12月16日", "00919", "1.250000", "息"], ["115年12月16日", "2330", "5.0", "權息"]]}
    TPEX = {"tables": [{"fields": ["除權息日期", "代號", "權值+息值", "權/息"],
                        "data": [["115/12/03", "00959B ", "0.048000", "除息"]]}]}
    SPLIT = {"stat": "OK", "fields": ["恢復買賣日期", "ETF代號", "停止買賣前收盤價格", "恢復買賣參考價"],
             "data": [["115/12/08", "0053", "214.75", "26.84"], ["115/12/10", "00715L", "10.43", "20.86"]]}

    def run_with(self, **docs):
        docs = {"TWSE": self.TWSE, "TPEX": self.TPEX, "SPLIT": self.SPLIT, **docs}
        with mock.patch.object(p5, "start_date", return_value="2026-12-01"), mock.patch.object(p5.time, "sleep"):
            return p5.write_corporate(NOW, lambda url: docs["TPEX" if "tpex" in url else "SPLIT" if "TWTCAU" in url else "TWSE"])

    def test_events(self):
        self.assertEqual(self.run_with(), [])
        self.assertEqual({(k[0], k[1], k[2], k[3]): r["value"] for k, r in self.rows("corporate").items()}, {
            ("00919", "2026-12-16", "dividend", "TWSE"): 1.25, ("00959B", "2026-12-03", "dividend", "TPEX"): 0.048,
            ("0053", "2026-12-08", "split", "TWSE"): 8, ("00715L", "2026-12-10", "split", "TWSE"): 0.5})

    def test_any_failed_or_unexpected_source_writes_nothing(self):
        rights = copy.deepcopy(self.TWSE)
        rights["data"][0][3] = "權"
        for docs in ({"TPEX": []}, {"TWSE": []}, {"SPLIT": {"stat": "查詢過於頻繁"}}, {"TWSE": rights}):
            with self.subTest(docs):
                self.assertTrue(self.run_with(**docs))
                self.assertEqual(self.rows("corporate"), {})
        self.assertEqual(self.run_with(TWSE={"stat": "很抱歉，沒有符合條件的資料!"}), [], "查無資料不是失敗")

    def test_months_cover_range_without_overlap(self):
        spans = list(p5._months(dt.date(2025, 7, 14), dt.date(2026, 1, 5)))
        self.assertEqual((spans[0], spans[-1]), ((dt.date(2025, 7, 14), dt.date(2025, 7, 31)), (dt.date(2026, 1, 1), dt.date(2026, 1, 5))))
        self.assertTrue(all(b[0] - a[1] == dt.timedelta(days=1) for a, b in zip(spans, spans[1:])))


class ReaderAndQa(unittest.TestCase):
    def test_tw_etf_codes(self):
        self.assertTrue(all(map(market_months.is_tw_etf, ("0050", "006208", "00679B", "009816", "00400A"))))
        self.assertFalse(any(map(market_months.is_tw_etf, ("2330", "SPY", "0050.TW", "020000", None))))

    def test_overview_uses_latest_row_with_yahoo_symbol(self):
        rows = [{"symbol": s, "yf": s, "date": d, "close": c} for s, d, c in
                (("0050", "2026-12-21", 1), ("0050", "2026-12-22", 2), ("00679B", "2026-12-22", 3))]
        out = market_months.tw_etf_overview(rows)
        self.assertEqual([(r["yf"], r["close"], r["name"]) for r in out], [("0050.TW", 2, "元大台灣50")])

    def check(self, edit=lambda doc: None):
        month = max(n[-12:-5] for n in os.listdir(os.path.join(ROOT, "data", "tw-etf", "market")))
        real = qa_gate._load_json_file

        def load(path):
            doc = real(path)
            if path.endswith(f"tw-etf-market-{month}.json"):
                edit(doc)
            return doc
        with mock.patch.object(qa_gate, "_load_json_file", side_effect=load):
            c = qa_gate.Check("Data", "x")
            qa_gate._check_tw_etf(c, month)
        return c

    def test_qa_accepts_real_files_and_rejects_bad_market_rows(self):
        self.assertNotEqual(self.check().status, "ERROR", self.check().detail)
        edits = {
            "收盤價與快照不符": lambda d: d["market_data"][-1].__setitem__(2, 1.23),
            "混入個股": lambda d: d["market_data"][-1].__setitem__(0, "2330"),
            "日期不屬於該月": lambda d: d["market_data"][0].__setitem__(1, "2020-01-02"),
            "重複列": lambda d: d["market_data"].__setitem__(0, d["market_data"][1]),
            "筆數不符": lambda d: d["market_data"].pop(),
            "欄位順序改變": lambda d: d["columns"].reverse(),
        }
        # 以下只改當月資料；舊月份上面已檢查過一次，不必每一案重驗
        with mock.patch.object(qa_gate, "_past_market_errors", return_value=[]):
            for label, edit in edits.items():
                with self.subTest(label):
                    self.assertEqual(self.check(edit).status, "ERROR")


# ═══ 上市個股行情與基本資料（原 test_tw_stock_p6） ═══
import tw_stock_months as p6  # noqa: E402  檔頭已把 skills/data 加入路徑


class StockMarket(TempData):
    def setUp(self):
        super().setUp()
        self.official, self.asked = {}, []
        for patch in (mock.patch.object(p6, "fetch_json", self.fetch), mock.patch.object(p6.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self, url):
        day = url.split("date=")[1][:8]
        self.asked.append(day)
        if day not in self.official:
            return {"stat": "很抱歉，沒有符合條件的資料!"}
        return {"stat": "OK", "date": day, "fields": ["證券代號", "證券名稱", "收盤價", "殖利率(%)", "股利年度", "本益比", "股價淨值比"],
                "data": self.official[day]}

    def row(self, symbol, day):
        return p6.tw_etf_months._month_rows("market", "2026-12", p6.DOMAIN).get((symbol, day))

    def test_official_valuation_is_used_only_when_the_close_matches(self):
        self.snapshot("20261201", quote("2330", 1010, pe_ratio=20.4), quote("1101", 25), quote("1102", 30), quote("0050", 9))
        self.official["20261201"] = [["2330", "", "1,010.00", "0.96", 114, "23.21", "8.45"],
                                     ["1101", "", "25.00", "0.00", 114, "-", "0.81"], ["1102", "", "31.00", "1", 114, "2", "3"]]
        self.assertEqual(p6.write_market(NOW), [])
        got = {s: [self.row(s, "2026-12-01")[k] for k in ("pe", "pb", "yield_pct")] for s in ("2330", "1101", "1102")}
        self.assertEqual(got, {"2330": [23.21, 8.45, 0.96], "1101": [None, 0.81, 0.0], "1102": [None, None, None]})
        self.assertIsNone(self.row("0050", "2026-12-01"), "ETF 不可混入個股月檔")

    def test_saved_days_are_not_asked_again_and_missing_days_are_retried(self):
        self.snapshot("20261201", quote("2330", 1000))
        self.snapshot("20261202", quote("2330", 1010))
        self.official["20261201"] = [["2330", "", "1,000.00", "1", 114, "2", "3"]]
        p6.write_market(NOW)
        self.assertEqual((self.row("2330", "2026-12-02")["pb"], self.row("2330", "2026-12-02")["chg_pct"]), (None, 1.0))
        self.asked.clear()
        self.official["20261202"] = [["2330", "", "1,010.00", "1", 114, "2", "4"]]
        p6.write_market(NOW)
        self.assertEqual(self.asked, ["20261202"])
        self.assertEqual([self.row("2330", d)["pb"] for d in ("2026-12-01", "2026-12-02")], [3.0, 4.0])

    def test_answer_for_another_day_is_ignored(self):
        with mock.patch.object(p6, "fetch_json", return_value={"stat": "OK", "date": "20261130", "fields": [], "data": []}):
            self.assertEqual(p6.fetch_valuations("2026-12-01"), {})

    def test_info_holds_listed_stocks_and_refuses_sudden_loss(self):
        stocks = [{"sym": str(1101 + i), "name": "甲", "ind": "水泥工業", "price": 9} for i in range(40)]
        self.put("stocks.json", {"stocks": stocks + [{"sym": "0050"}]})
        self.assertEqual(p6.write_info(NOW), [])
        items = p6.tw_etf_months._load(f"{p6.DOMAIN}/{p6.DOMAIN}-info.json")["items"]
        self.assertEqual((len(items), items[0]["industry"], "price" in items[0]), (40, "水泥工業", False))
        self.put("stocks.json", {"stocks": stocks[:20]})
        self.assertTrue(p6.write_info(NOW))


class StockQa(unittest.TestCase):
    def test_real_file_passes_and_wrong_symbols_are_rejected(self):
        c = qa_gate.Check("Data", "x")
        month = qa_gate.market_months.current_month()
        with mock.patch.object(qa_gate, "_past_market_errors", return_value=[]):  # 舊月份另由閘門掃描把關
            qa_gate._check_tw_stock(c, month)
        self.assertNotEqual(c.status, "ERROR", c.detail)
        doc = {"meta": {}, "market_data": [{"symbol": "0050", "date": "2026-12-01"}]}
        self.assertIn("混入非台灣上市個股", "；".join(qa_gate._month_errors(doc, "tw-stock-twse", "market", "2026-12")))


# ═══ 上市個股財務與公司事件（原 test_tw_stock_filings） ═══
import tw_stock_filings as tw_filings  # noqa: E402  檔頭已把 skills/data 加入路徑


def table(headers, *rows):
    head = "".join(f"<th>{h}</th>" for h in ("公司<br>代號", "公司名稱", *headers))
    body = "".join("<tr class='even'>" + "".join(f"<td>{v}</td>" for v in (r[0], "甲", *r[1:])) + "</tr>" for r in rows)
    return f"<table class='hasBorder' x><tr class='tblHead'>{head}</tr>{body}</table>"


class Temp(TempData):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(tw_filings.time, "sleep"), mock.patch.object(tw_filings, "print", lambda *a, **k: None, create=True),
                      mock.patch.object(tw_filings.us_stock_filings, "print", lambda *a, **k: None, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def saved(self, category, month="2026-12"):
        return tw_filings.months._month_rows(category, month, tw_filings.DOMAIN)


class Statements(unittest.TestCase):
    def test_every_industry_table_is_read(self):
        page = (table(["營業收入", "營業毛利（毛損）淨額", "稅前淨利（淨損）", "所得稅費用（利益）", "本期淨利（淨損）",
                       "淨利（淨損）歸屬於母公司業主", "基本每股盈餘（元）"], ["2330", "1,000", "600", "500", "100", "400", "399", "15.5"],
                      ["9105", "1", "1", "1", "1", "1", "1", "1"])
                + table(["利息淨收益", "利息以外淨損益", "本期稅後淨利（淨損）", "淨利（損）歸屬於非控制權益"], ["2801", "10", "-3", "4", "--"])
                + table(["淨收益", "繼續營業單位稅前損益", "所得稅（費用）利益", "本期稅後淨利（淨損）"],
                        ["2880", "61", "31", "5", "26"], ["2881", "61", "31", "-5", "26"], ["2882", "61", "31", "9", "26"])
                + table(["保險服務結果", "本期淨利（淨損）", "基本每股盈餘"], ["2816", "15", "22", "10.12"]))
        rows = {r["symbol"]: r for r in tw_filings.statement_rows("t163sb04", "2026-09", page)}
        self.assertEqual(set(rows), {"2330", "2801", "2880", "2881", "2882", "2816"}, "存託憑證不收錄")
        self.assertEqual([rows["2330"][k] for k in ("report_date", "revenue_ytd", "tax_ytd", "net_income_parent_ytd", "eps_ytd")],
                         ["2026-09-30", 1000, 100, 399, 15.5])
        self.assertEqual((rows["2801"]["revenue_ytd"], rows["2801"]["net_income_parent_ytd"]), (7, 4))
        self.assertEqual([rows[s]["tax_ytd"] for s in ("2880", "2881", "2882")], [5, 5, None], "金控的稅額依稅前稅後判斷")
        self.assertEqual((rows["2816"]["revenue_ytd"], rows["2816"]["eps_ytd"]), (None, 10.12), "保險服務結果不是營收")

    def test_roe_is_annual_and_needs_positive_equity(self):
        def row(day, equity):
            return {"symbol": "1101", "report_date": day, "net_income_parent_ytd": 10, "equity_parent": equity}
        rows = tw_filings.with_roe([row("2025-12-31", 80), row("2025-12-31", -5), row("2026-03-31", 80)])
        self.assertEqual([r["roe"] for r in rows], [12.5, None, None])

    def test_due_quarters_follow_filing_deadlines(self):
        self.assertEqual(tw_filings.due_quarters(dt.date(2025, 11, 10)), [("2025-06", True), ("2025-09", False)])
        self.assertEqual(tw_filings.due_quarters(dt.date(2027, 1, 5))[-1], ("2026-09", True))
        self.assertEqual(tw_filings.due_quarters(dt.date(2027, 3, 25))[-1], ("2026-12", False))


class Financial(Temp):
    HEAD = ("出表日期,資料年月,公司代號,營業收入-當月營收,營業收入-去年同月增減(%),累計營業收入-當月累計營收,累計營業收入-前期比較增減(%)\n")

    def setUp(self):
        super().setUp()
        self.asked = []
        for patch in (mock.patch.object(tw_filings, "ENOUGH", 1), mock.patch.object(tw_filings, "START", "2026-08-14"),
                      mock.patch.object(tw_filings, "FIRST_QUARTER", "2026-09"),
                      mock.patch.object(tw_filings.official, "post_mops", self.post), mock.patch.object(tw_filings.official, "download_mops_summary", self.page)):
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, path, form):
        month = form["fileName"][8:-4].replace("_", "/")
        self.asked.append(month)
        return (self.HEAD + f"115/12/17,{month},2330,100,12.345,900,-3.4567\n").encode("utf-8-sig")

    def page(self, statement, year, quarter):
        self.asked.append((statement, year, quarter))
        return {"t163sb04": table(["本期淨利（淨損）"], ["2330", "9"]),
                "t163sb05": table(["資產總計", "負債總計", "權益總計"], ["2330", "50", "20", "30"]),
                "t163sb20": table(["營業活動之淨現金流入（流出）"], ["2330", "7"])}[statement]

    def test_revenue_and_statements_share_one_row_and_saved_periods_are_not_asked_again(self):
        self.assertEqual(tw_filings.write_financial(NOW), [])
        self.assertEqual(self.asked, ["115/11", "115/10", "115/9", "115/8", *((s, 115, 3) for s in tw_filings.STATEMENTS)])
        row = self.saved("financial", "2026-09")[("2330", "2026-09-30")]
        self.assertEqual([row[k] for k in ("revenue_month", "revenue_month_yoy_pct", "revenue_cum_yoy_pct", "net_income_ytd",
                                           "total_assets", "operating_cash_flow_ytd")], [100, 12.35, -3.46, 9, 50, 7])
        self.asked.clear()
        tw_filings.write_financial(NOW)
        self.assertEqual(self.asked, ["115/11"], "上個月的營收每次更新")
        self.asked.clear()
        tw_filings.write_financial(NOW, refresh=True)
        self.assertEqual(len(self.asked), 4)

    def test_roe_is_computed_when_statements_arrive_separately(self):
        end = {"symbol": "2330", "report_date": "2025-12-31"}
        for found in ({"net_income_parent_ytd": 20, "net_income_ytd": 20}, {"equity_parent": 80, "total_assets": 90}):
            with mock.patch.object(tw_filings, "financial_jobs", return_value=[("x", lambda f=found: [{**end, **f}], True)]):
                self.assertEqual(tw_filings.write_financial(NOW), [])
        self.assertEqual(self.saved("financial", "2025-12")[("2330", "2025-12-31")]["roe"], 25)

    def test_wrong_month_or_too_few_companies_are_not_written(self):
        with self.assertRaises(ValueError):
            tw_filings.revenue_rows(self.HEAD + "115/12/17,115/10,2330,1,1,1,1\n", "2026-11")
        with mock.patch.object(tw_filings, "ENOUGH", 2):
            errors = tw_filings.write_financial(NOW)
        self.assertEqual(len(errors), 7)
        self.assertEqual(self.saved("financial", "2026-09"), {})


RIGHTS_FIELDS = ["股票代號", "(每股配發現金股利)除息", "A. 按普通股股東持股比例每千股無償配股", "B. 員工紅利轉增資",
                 "C. (有償) 現金增資", "每股認購金額", "按股東持股比例每千股認購"]
REDUCTION_FIELDS = ["停止買賣日期：", "每壹仟股換發新股票：", "每股退還股款：", "原股每股配發現金股利：", "減資並(有償)現金增資："]


class StockCorporate(Temp):
    def docs(self):
        ok = {"stat": "OK"}
        return {
            "TWT49U?": {**ok, "fields": ["資料日期", "股票代號", "除權息前收盤價", "除權息參考價", "權值+息值", "權/息", "詳細資料"], "data": [
                ["115年12月03日", "2330", "100", "95", "5.000000", "息", "2330,20261203"],
                ["115年12月03日", "0050", "100", "95", "5.000000", "息", "0050,20261203"],
                ["115年12月04日", "1609", "38.00", "36.69", "1.300493", "權息", "1609,20261204"],
                ["115年12月07日", "6191", "91.90", "88.19", "3.707792", "權息", "6191,20261207"]]},
            "STK_NO=1609": {**ok, "fields": RIGHTS_FIELDS, "data": [["1609", "0.75 元／股", "15 股", "0 股", "0 股", "0 元／股", "0.0 股"]]},
            "STK_NO=6191": {**ok, "fields": RIGHTS_FIELDS, "data": [
                ["6191", "3.010103 元／股", "0 股", "0 股", "25,000,000 股", "75 元／股", "42.30914871 股"]]},
            "TWTAUU": {**ok, "fields": ["恢復買賣日期", "股票代號", "停止買賣前收盤價格", "恢復買賣參考價", "減資原因", "詳細資料"],
                       "data": [["115/12/14", "2101", "40.00", "44.08", "退還股款", "2101  ,20261202"]]},
            "TWTAVUDetail": {**ok, "fields": REDUCTION_FIELDS, "data": [["115/12/04", "880.08656400 股", "1.199134 元/股", "0 元/股", "0 股"]]},
            "TWTB8U": {**ok, "fields": ["恢復買賣日期", "股票代號", "停止買賣前收盤價格", "恢復買賣參考價"],
                       "data": [["115/12/07", "6919", "1,215.00", "121.50"]]},
            "TWTAWU": {**ok, "fields": ["證券代號", "暫停交易日期", "恢復交易日期"],
                       "data": [["030131", "115/12/16", "115/12/17"], ["6957", "115/12/16", "115/12/17"], ["2314", "115/12/18", ""]]},
        }

    def write(self, docs):
        self.asked = []

        def fetch(url):
            self.asked.append(url)
            return next(v for k, v in docs.items() if k in url)
        with mock.patch.object(tw_filings, "start_date", return_value="2026-12-01"):
            return tw_filings.write_corporate(NOW, fetch)

    def test_events(self):
        self.assertEqual(self.write(self.docs()), [])
        self.assertEqual({k[:3]: (r["value"], r["detail"]) for k, r in self.saved("corporate").items()}, {
            ("2330", "2026-12-03", "dividend"): (5, None),
            ("1609", "2026-12-04", "dividend"): (0.75, None), ("1609", "2026-12-04", "stock_dividend"): (1.015, None),
            ("6191", "2026-12-07", "dividend"): (3.010103, None), ("6191", "2026-12-07", "rights"): (75, "per_1000=42.30914871"),
            ("6919", "2026-12-07", "split"): (10, None),
            ("2101", "2026-12-14", "capital_reduction"): (0.880086564, "halt_from=2026-12-04;cash_refund=1.199134;reason=退還股款"),
            ("6957", "2026-12-16", "halt"): (None, "resume=2026-12-17"), ("2314", "2026-12-18", "halt"): (None, None)})
        self.write(self.docs())
        self.assertFalse([u for u in self.asked if "Detail" in u], "已保存的明細不再查詢")

    def test_detail_that_contradicts_reference_price_is_left_out_and_retried(self):
        docs = self.docs()
        docs["STK_NO=1609"]["data"][0][2] = "150 股"
        docs["TWTAVUDetail"]["data"][0][1] = "500 股"
        self.assertEqual(len(self.write(docs)), 2)
        self.assertEqual({k[0] for k in self.saved("corporate")}, {"2330", "6191", "6919", "6957", "2314"})
        self.assertEqual(self.write(self.docs()), [])
        self.assertIn("1609", {k[0] for k in self.saved("corporate")})

    def test_months_without_exchange_events_are_checked_again(self):
        with mock.patch.object(tw_filings, "START", "2026-09-14"):
            for month, ref in (("2026-09", "TWSE"), ("2026-10", "090000"), ("2026-11", "TWSE")):
                tw_filings.us_stock_filings.write_months("corporate", [tw_filings._event("1101", f"{month}-20", "halt", None, None, ref)], "x", tw_filings.DOMAIN, "TW")
            self.assertEqual(tw_filings.start_date(NOW.date()), "2026-10-01", "只有重大訊息的月份還要查事件")
            tw_filings.us_stock_filings.write_months("corporate", [tw_filings._event("1101", "2026-10-20", "halt", None)], "x", tw_filings.DOMAIN, "TW")
            self.assertEqual(tw_filings.start_date(NOW.date()), "2026-11-01")

    def test_failed_list_does_not_block_other_kinds(self):
        self.assertEqual(len(self.write({**self.docs(), "TWTAUU": []})), 1)
        self.assertIn("2330", {k[0] for k in self.saved("corporate")})


def filing_page(*items):
    return "".join("<form action='x'>" + "".join(
        f"<input type='hidden' name='h{i}{n}' value='{v}'>" for n, v in ((1, s), (2, d), (3, t), (6, rule))) + "</form>"
        for i, (s, d, t, rule) in enumerate(items, 9))


class Filings(Temp):
    def setUp(self):
        super().setUp()
        self.put(f"{tw_filings.DOMAIN}/{tw_filings.DOMAIN}-info.json", {"items": [{"sym": "2330"}, {"sym": "1101"}]})

    def test_page_keeps_only_that_day(self):
        page = filing_page(["2330", "20261222", "63512", "20"], ["1101", "20261221", "180000", "51"], ["1101", "20261222", "63512", "2"])
        self.assertEqual([(e["symbol"], e["ref"], e["detail"]) for e in tw_filings.filing_events(page, "2026-12-22")],
                         [("1101", "063512", "第2款"), ("2330", "063512", "第20款")])
        self.assertEqual(tw_filings.filing_events("查無資料", "2026-12-22"), [])
        with self.assertRaises(ValueError):
            tw_filings.filing_events("FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED", "2026-12-22")

    def test_missing_days_are_filled_and_not_asked_again(self):
        asked = []

        def fetch(day):
            asked.append(day)
            if day == "2026-12-19" and len(asked) < 6:
                raise ValueError("被拒絕")
            return [tw_filings._event(s, day, "filing", None, "第1款", "090000") for s in ("2330", "9999")]
        with mock.patch.object(tw_filings, "FILING_DAYS_PER_RUN", 4), mock.patch.object(tw_filings, "START", "2026-12-18"):
            self.assertEqual(len(tw_filings.write_filings(NOW, fetch)), 1)
            self.assertEqual(asked, ["2026-12-22", "2026-12-21", "2026-12-20", "2026-12-19"])
            tw_filings.us_stock_filings.write_months("corporate", [tw_filings._event("1101", "2026-12-01", "dividend", 1.0)], "x", tw_filings.DOMAIN, "TW")
            asked.clear()
            asked.extend([""] * 6)
            self.assertEqual(tw_filings.write_filings(NOW, fetch), [])
        self.assertEqual(asked[6:], ["2026-12-19", "2026-12-18"])
        self.assertEqual({k[0] for k in self.saved("corporate")}, {"2330", "1101"}, "上櫃公司不收錄，其他事件保留")
        self.assertEqual(len(tw_filings._filing_days("2026-12")), 5)


class StockFilingQa(unittest.TestCase):
    def test_wrong_columns_and_ratios_are_reported(self):
        row = {"symbol": "2330", "report_date": "2026-01-31", "total_assets": 5, "total_liabilities": 2, "equity": 3,
               "revenue_month": 1, "revenue_cum": 1}
        self.assertEqual(qa_gate._tw_financial_errors([row]), [])
        self.assertTrue(qa_gate._tw_financial_errors([{**row, "equity": 9}]))
        self.assertTrue(qa_gate._tw_financial_errors([{**row, "revenue_cum": 9}]))
        actions = {"actions": [{"sym": "2597", "resume_date": "2025-08-01", "type": "stock_dividend", "ratio": 1.2, "status": "done"}]}
        event = {"symbol": "2597", "event_date": "2025-08-01", "event_type": "stock_dividend", "value": 1.2}
        with mock.patch.object(qa_gate, "_load_json_file", return_value=actions):
            self.assertEqual(qa_gate._tw_action_findings([event]), ([], []))
            self.assertTrue(qa_gate._tw_action_findings([{**event, "value": 1.3}])[0])
            self.assertEqual(qa_gate._tw_action_findings([{**event, "symbol": "1101"}])[1], ["1101 2025-08-01 stock_dividend"])


def tdcc_rows(symbol, day="20261224"):
    """一檔的 17 級資料：1～15 級各 100 股（第 15 級 8600 股），合計 10000 股。"""
    shares = {n: 100 for n in range(1, 16)} | {15: 8600, 16: 0, 17: 10000}
    return [{"\ufeff資料日期": day, "證券代號": symbol, "持股分級": str(n), "人數": "2" if n != 17 else "30",
             "股數": str(v), "占集保庫存數比例%": "0"} for n, v in shares.items()]


class Shareholders(TempData):
    def test_summary_is_written_and_passes_qa_schema(self):
        day, data = tdcc.parse(tdcc_rows("2330"))
        self.assertEqual((day, tdcc.check(data, {"2330"})), ("2026-12-24", ["2330"]))
        rows = tdcc.summary_rows(data, ["2330"], day)
        self.assertEqual((rows[0]["holders"], rows[0]["pct_1000up"], rows[0]["pct_400up"], rows[0]["pct_10down"],
                          rows[0]["holders_1000up"]), (30, 86.0, 89.0, 3.0, 2))
        result = writer.write_month_file("tw-stock-twse", "shareholders", rows, source=tdcc.SOURCE,
                                         month="2026-12", as_of=day)
        self.assertEqual(result["status"], "complete", result["error"])
        data_dir = os.path.join(self.out, "data")
        os.rename(os.path.join(self.out, "tw-stock-twse"), self._moved(data_dir))
        with mock.patch.object(qa_gate, "ROOT", self.out):
            self.assertEqual(qa_gate._event_month_errors("tw-stock-twse", "shareholders", "date"), [])

    def _moved(self, data_dir):
        os.makedirs(data_dir, exist_ok=True)
        return os.path.join(data_dir, "tw-stock-twse")

    def test_incomplete_or_inconsistent_response_is_rejected(self):
        _, data = tdcc.parse(tdcc_rows("2330"))
        with self.assertRaises(SystemExit):
            tdcc.check(data, {"2330", "1101"})  # 涵蓋不到九成
        data["2330"][17] = (30, 99999)
        with self.assertRaises(SystemExit):
            tdcc.check(data, {"2330"})
        with self.assertRaises(SystemExit):
            tdcc.parse(tdcc_rows("2330") + tdcc_rows("1101", "20261217"))

    def test_raw_file_is_deterministic_and_keeps_all_levels(self):
        _, data = tdcc.parse(tdcc_rows("2330"))
        blob = tdcc.raw_bytes(data, ["2330"])
        self.assertEqual(blob, tdcc.raw_bytes(data, ["2330"]))
        header, row = gzip.decompress(blob).decode().splitlines()
        self.assertEqual(len(header.split(",")), len(row.split(",")))
        self.assertEqual(row.split(",")[-1], "10000")


class StockList(unittest.TestCase):
    def test_default_reads_new_files_unless_old_or_stale(self):
        import build_summary
        import stock_list
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "data"))
            with open(os.path.join(root, "data", "stocks.json"), "w", encoding="utf-8") as f:
                json.dump({"meta": {"as_of": "2026-12-01"}, "stocks": [{"sym": "2330"}]}, f)
            with mock.patch.dict(os.environ, {stock_list.ENV: "old"}):
                self.assertEqual(stock_list.load(root)["stocks"], [{"sym": "2330"}])
            with mock.patch.dict(os.environ, {stock_list.ENV: ""}), \
                    mock.patch.object(build_summary, "tw_etf_rows", lambda r: ("2026-12-02", [{"sym": "0050", "market_cap": 9, "pe": None}])), \
                    mock.patch.object(build_summary, "tw_stock_rows", lambda r: ("2026-12-01", [{"sym": "2330", "market_cap": 5}])):
                doc = stock_list.load(root)
                with open(os.path.join(root, "data", "stocks.json"), "w", encoding="utf-8") as f:
                    json.dump({"meta": {"as_of": "2026-12-02"}, "stocks": [{"sym": "2330"}]}, f)
                stale = stock_list.load(root)
        self.assertEqual(doc["meta"]["as_of"], "2026-12-01")
        self.assertEqual(doc["stocks"], [{"sym": "0050", "market_cap": 9}, {"sym": "2330", "market_cap": 5}])
        self.assertEqual(stale["stocks"], [{"sym": "2330"}])

    def test_verify_no_close_lists_absent_symbols_from_months(self):
        import stock_list
        import verify_no_close
        rows = {"2026-12-01": {"1101": {"close": 1.0}, "2330": {"close": 2.0}}, "2026-12-02": {"2330": {"close": 3.0}}}
        with mock.patch.dict(os.environ, {stock_list.ENV: "new"}), \
                mock.patch.object(stock_list, "snapshots", lambda start, root: rows), \
                mock.patch.object(stock_list, "load", lambda root: {"stocks": [{"sym": "1101"}, {"sym": "2330"}]}):
            days = verify_no_close.load_snapshots()
        self.assertEqual(days, [("2026-12-01", {"1101": 1.0, "2330": 2.0}), ("2026-12-02", {"2330": 3.0, "1101": None})])

    def test_daily_rebuild_keeps_official_ratios(self):
        import fetch_data
        self.assertLessEqual({"gross_margin", "net_margin", "debt_ratio"}, set(fetch_data.OFFICIAL_KEYS))

class WebFromMonths(unittest.TestCase):
    def test_site_files_come_from_months_and_keep_other_sections(self):
        import web_from_months as w
        data = {"indices": [{"symbol": "^TWII", "date": "2026-12-01", "open": 1, "high": 3, "low": 1, "close": 2},
                            {"symbol": "^DJI", "date": "2026-12-01", "open": 9, "high": 9, "low": 9, "close": 9}],
                "financials": [{"symbol": "1101", "report_date": "2026-11-30", "revenue_month": 5,
                                "revenue_month_yoy_pct": 1.5, "revenue_cum_yoy_pct": 2}],
                "market_data": [{"symbol": "1101", "date": "2026-12-01", "margin_bal": 7, "short_bal": 0}]}
        with tempfile.TemporaryDirectory() as out:
            os.makedirs(os.path.join(out, "data"))
            with open(os.path.join(out, "data", "market-extras.json"), "w", encoding="utf-8") as f:
                json.dump({"halts": {"1": {}}, "margin": {"9926": {"fin_bal": 4}}}, f)
            with mock.patch.object(w, "_rows", lambda root, domain, category, key: iter(data[key])):
                counts = w.write_site(out)
            with open(os.path.join(out, "data", "market-extras.json"), encoding="utf-8") as f:
                extras = json.load(f)
            with open(os.path.join(out, "data", "twii_kdata.js"), encoding="utf-8") as f:
                kline = f.read()
        self.assertEqual(counts, {"twii": 1, "revenue": 1, "margin": 1})
        self.assertEqual(extras["halts"], {"1": {}})
        self.assertEqual(extras["revenue"]["1101"], {"ym": "2026-11", "month": 5, "yoy": 1.5, "ytd_yoy": 2})
        self.assertEqual(extras["margin"], {"9926": {"fin_bal": 4}, "1101": {"fin_bal": 7, "sec_bal": 0}})
        self.assertTrue(kline.startswith('const TWII_KDATA=[{"time":"2026-12-01","open":1,'))

class IndicatorSeries(unittest.TestCase):
    def test_series_come_from_months_unless_history_is_newer(self):
        import compute_indicators as ci
        import stock_list
        months = {"2026-12-01": {"2330": {"stock_id": "2330", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 5}}}
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {stock_list.ENV: ""}):
            history = os.path.join(root, "data", "history")
            os.makedirs(history)
            with mock.patch.object(ci, "HISTORY_DIR", history), \
                    mock.patch.object(stock_list, "snapshots", lambda start, r: months):
                self.assertEqual(ci.load_series()["2330"], [("20261201", 1, 1, 1, 1)])
                with open(os.path.join(history, "20261202.json"), "w", encoding="utf-8") as f:
                    json.dump({"stocks": [{"stock_id": "2330", "close": 2}]}, f)
                self.assertEqual(ci.load_series()["2330"], [("20261202", 2, 2, 2, 2)])


if __name__ == "__main__":
    unittest.main()

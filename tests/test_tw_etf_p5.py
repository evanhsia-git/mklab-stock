#!/usr/bin/env python3
"""P5 台灣 ETF 月份檔回歸：行情、持股、配息與分割、總覽讀取與 QA。"""
import copy
import datetime as dt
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
        self.snapshot("20261130", quote("0050", 100), quote("2330", 1000))
        self.snapshot("20261201", quote("0050", None), quote("2330", 1010))
        self.snapshot("20261202", quote("0050", 102), quote("2330", 1020))
        self.assertEqual(p5.write_market(NOW), [])
        self.assertEqual({k[0] for k in self.rows("market")}, {"0050"})
        self.assertIsNone(self.row("0050", "2026-12-01"), "沒有成交不可寫列")
        row = self.row("0050", "2026-12-02")
        self.assertEqual((row["prev_close"], row["chg_pct"], row["volume"], row["finalized"]), (100, 2.0, 1000, True))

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
        # 0056 移出待核對、00690 改為無成交；0050 只是快照沒有收錄
        self.snapshot("20261201", quote("00690", None), quote("0052", 5))
        self.put("history-repair-log.json", {"removed_cells": [["20261201", "0056"]]})
        p5.write_market(NOW)
        self.assertEqual({k[0] for k in self.rows("market")}, {"0050", "0052"})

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


if __name__ == "__main__":
    unittest.main()

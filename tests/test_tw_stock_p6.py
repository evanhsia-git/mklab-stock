#!/usr/bin/env python3
"""P6 台灣上市個股月份檔：行情、官方估值、基本資料與 QA。不連網。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_tw_etf_p5 as base  # noqa: E402
import tw_stock_months as p6  # noqa: E402  base 已把 skills/data 加入路徑

NOW, quote, qa_gate = base.NOW, base.quote, base.qa_gate


class Market(base.TempData):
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


class Qa(unittest.TestCase):
    def test_real_file_passes_and_wrong_symbols_are_rejected(self):
        c = qa_gate.Check("Data", "x")
        month = qa_gate.market_months.current_month()
        with mock.patch.object(qa_gate, "_past_market_errors", return_value=[]):  # 舊月份另由閘門掃描把關
            qa_gate._check_tw_stock(c, month)
        self.assertNotEqual(c.status, "ERROR", c.detail)
        doc = {"meta": {}, "market_data": [{"symbol": "0050", "date": "2026-12-01"}]}
        self.assertIn("混入非台灣上市個股", "；".join(qa_gate._month_errors(doc, "tw-stock-twse", "market", "2026-12")))


if __name__ == "__main__":
    unittest.main()

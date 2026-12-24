#!/usr/bin/env python3
"""P6 台灣上市個股的財務、公司事件與重大訊息月份檔。不連網。"""
import datetime as dt
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_tw_etf_p5 as base  # noqa: E402
import tw_stock_filings as p6  # noqa: E402  base 已把 skills/data 加入路徑

NOW, qa_gate = base.NOW, base.qa_gate


def table(headers, *rows):
    head = "".join(f"<th>{h}</th>" for h in ("公司<br>代號", "公司名稱", *headers))
    body = "".join("<tr class='even'>" + "".join(f"<td>{v}</td>" for v in (r[0], "甲", *r[1:])) + "</tr>" for r in rows)
    return f"<table class='hasBorder' x><tr class='tblHead'>{head}</tr>{body}</table>"


class Temp(base.TempData):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(p6.time, "sleep"), mock.patch.object(p6, "print", lambda *a, **k: None, create=True),
                      mock.patch.object(p6.us_stock_filings, "print", lambda *a, **k: None, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def saved(self, category, month="2026-12"):
        return p6.months._month_rows(category, month, p6.DOMAIN)


class Statements(unittest.TestCase):
    def test_every_industry_table_is_read(self):
        page = (table(["營業收入", "營業毛利（毛損）淨額", "稅前淨利（淨損）", "所得稅費用（利益）", "本期淨利（淨損）",
                       "淨利（淨損）歸屬於母公司業主", "基本每股盈餘（元）"], ["2330", "1,000", "600", "500", "100", "400", "399", "15.5"],
                      ["9105", "1", "1", "1", "1", "1", "1", "1"])
                + table(["利息淨收益", "利息以外淨損益", "本期稅後淨利（淨損）", "淨利（損）歸屬於非控制權益"], ["2801", "10", "-3", "4", "--"])
                + table(["淨收益", "繼續營業單位稅前損益", "所得稅（費用）利益", "本期稅後淨利（淨損）"],
                        ["2880", "61", "31", "5", "26"], ["2881", "61", "31", "-5", "26"], ["2882", "61", "31", "9", "26"])
                + table(["保險服務結果", "本期淨利（淨損）", "基本每股盈餘"], ["2816", "15", "22", "10.12"]))
        rows = {r["symbol"]: r for r in p6.statement_rows("t163sb04", "2026-09", page)}
        self.assertEqual(set(rows), {"2330", "2801", "2880", "2881", "2882", "2816"}, "存託憑證不收錄")
        self.assertEqual([rows["2330"][k] for k in ("report_date", "revenue_ytd", "tax_ytd", "net_income_parent_ytd", "eps_ytd")],
                         ["2026-09-30", 1000, 100, 399, 15.5])
        self.assertEqual((rows["2801"]["revenue_ytd"], rows["2801"]["net_income_parent_ytd"]), (7, 4))
        self.assertEqual([rows[s]["tax_ytd"] for s in ("2880", "2881", "2882")], [5, 5, None], "金控的稅額依稅前稅後判斷")
        self.assertEqual((rows["2816"]["revenue_ytd"], rows["2816"]["eps_ytd"]), (None, 10.12), "保險服務結果不是營收")

    def test_roe_is_annual_and_needs_positive_equity(self):
        def row(day, equity):
            return {"symbol": "1101", "report_date": day, "net_income_parent_ytd": 10, "equity_parent": equity}
        rows = p6.with_roe([row("2025-12-31", 80), row("2025-12-31", -5), row("2026-03-31", 80)])
        self.assertEqual([r["roe"] for r in rows], [12.5, None, None])

    def test_due_quarters_follow_filing_deadlines(self):
        self.assertEqual(p6.due_quarters(dt.date(2025, 11, 10)), [("2025-06", True), ("2025-09", False)])
        self.assertEqual(p6.due_quarters(dt.date(2027, 1, 5))[-1], ("2026-09", True))
        self.assertEqual(p6.due_quarters(dt.date(2027, 3, 25))[-1], ("2026-12", False))


class Financial(Temp):
    HEAD = ("出表日期,資料年月,公司代號,營業收入-當月營收,營業收入-去年同月增減(%),累計營業收入-當月累計營收,累計營業收入-前期比較增減(%)\n")

    def setUp(self):
        super().setUp()
        self.asked = []
        for patch in (mock.patch.object(p6, "ENOUGH", 1), mock.patch.object(p6, "START", "2026-08-14"),
                      mock.patch.object(p6, "FIRST_QUARTER", "2026-09"),
                      mock.patch.object(p6.official, "post_mops", self.post), mock.patch.object(p6.official, "download_mops_summary", self.page)):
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
        self.assertEqual(p6.write_financial(NOW), [])
        self.assertEqual(self.asked, ["115/11", "115/10", "115/9", "115/8", *((s, 115, 3) for s in p6.STATEMENTS)])
        row = self.saved("financial", "2026-09")[("2330", "2026-09-30")]
        self.assertEqual([row[k] for k in ("revenue_month", "revenue_month_yoy_pct", "revenue_cum_yoy_pct", "net_income_ytd",
                                           "total_assets", "operating_cash_flow_ytd")], [100, 12.35, -3.46, 9, 50, 7])
        self.asked.clear()
        p6.write_financial(NOW)
        self.assertEqual(self.asked, ["115/11"], "上個月的營收每次更新")
        self.asked.clear()
        p6.write_financial(NOW, refresh=True)
        self.assertEqual(len(self.asked), 4)

    def test_roe_is_computed_when_statements_arrive_separately(self):
        end = {"symbol": "2330", "report_date": "2025-12-31"}
        for found in ({"net_income_parent_ytd": 20, "net_income_ytd": 20}, {"equity_parent": 80, "total_assets": 90}):
            with mock.patch.object(p6, "financial_jobs", return_value=[("x", lambda f=found: [{**end, **f}], True)]):
                self.assertEqual(p6.write_financial(NOW), [])
        self.assertEqual(self.saved("financial", "2025-12")[("2330", "2025-12-31")]["roe"], 25)

    def test_wrong_month_or_too_few_companies_are_not_written(self):
        with self.assertRaises(ValueError):
            p6.revenue_rows(self.HEAD + "115/12/17,115/10,2330,1,1,1,1\n", "2026-11")
        with mock.patch.object(p6, "ENOUGH", 2):
            errors = p6.write_financial(NOW)
        self.assertEqual(len(errors), 7)
        self.assertEqual(self.saved("financial", "2026-09"), {})


RIGHTS_FIELDS = ["股票代號", "(每股配發現金股利)除息", "A. 按普通股股東持股比例每千股無償配股", "B. 員工紅利轉增資",
                 "C. (有償) 現金增資", "每股認購金額", "按股東持股比例每千股認購"]
REDUCTION_FIELDS = ["停止買賣日期：", "每壹仟股換發新股票：", "每股退還股款：", "原股每股配發現金股利：", "減資並(有償)現金增資："]


class Corporate(Temp):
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
        with mock.patch.object(p6, "start_date", return_value="2026-12-01"):
            return p6.write_corporate(NOW, fetch)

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
        with mock.patch.object(p6, "START", "2026-09-14"):
            for month, ref in (("2026-09", "TWSE"), ("2026-10", "090000"), ("2026-11", "TWSE")):
                p6.us_stock_filings.write_months("corporate", [p6._event("1101", f"{month}-20", "halt", None, None, ref)], "x", p6.DOMAIN, "TW")
            self.assertEqual(p6.start_date(NOW.date()), "2026-10-01", "只有重大訊息的月份還要查事件")
            p6.us_stock_filings.write_months("corporate", [p6._event("1101", "2026-10-20", "halt", None)], "x", p6.DOMAIN, "TW")
            self.assertEqual(p6.start_date(NOW.date()), "2026-11-01")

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
        self.put(f"{p6.DOMAIN}/{p6.DOMAIN}-info.json", {"items": [{"sym": "2330"}, {"sym": "1101"}]})

    def test_page_keeps_only_that_day(self):
        page = filing_page(["2330", "20261222", "63512", "20"], ["1101", "20261221", "180000", "51"], ["1101", "20261222", "63512", "2"])
        self.assertEqual([(e["symbol"], e["ref"], e["detail"]) for e in p6.filing_events(page, "2026-12-22")],
                         [("1101", "063512", "第2款"), ("2330", "063512", "第20款")])
        self.assertEqual(p6.filing_events("查無資料", "2026-12-22"), [])
        with self.assertRaises(ValueError):
            p6.filing_events("FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED", "2026-12-22")

    def test_missing_days_are_filled_and_not_asked_again(self):
        asked = []

        def fetch(day):
            asked.append(day)
            if day == "2026-12-19" and len(asked) < 6:
                raise ValueError("被拒絕")
            return [p6._event(s, day, "filing", None, "第1款", "090000") for s in ("2330", "9999")]
        with mock.patch.object(p6, "FILING_DAYS_PER_RUN", 4), mock.patch.object(p6, "START", "2026-12-18"):
            self.assertEqual(len(p6.write_filings(NOW, fetch)), 1)
            self.assertEqual(asked, ["2026-12-22", "2026-12-21", "2026-12-20", "2026-12-19"])
            p6.us_stock_filings.write_months("corporate", [p6._event("1101", "2026-12-01", "dividend", 1.0)], "x", p6.DOMAIN, "TW")
            asked.clear()
            asked.extend([""] * 6)
            self.assertEqual(p6.write_filings(NOW, fetch), [])
        self.assertEqual(asked[6:], ["2026-12-19", "2026-12-18"])
        self.assertEqual({k[0] for k in self.saved("corporate")}, {"2330", "1101"}, "上櫃公司不收錄，其他事件保留")
        self.assertEqual(len(p6._filing_days("2026-12")), 5)


class Qa(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

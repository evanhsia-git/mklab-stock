#!/usr/bin/env python3
"""P4 美股個股財務與公司事件月份檔回歸。"""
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

import fetch_us_stock_corporate as corporate  # noqa: E402
import fetch_us_stock_market as market  # noqa: E402
import market_months  # noqa: E402
import qa_gate  # noqa: E402
import us_stock_filings as filings  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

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
        out, stocks = os.path.join(self.data, "us", "us-edgar.json"), os.path.join(self.data, "us", "us-stocks.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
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
        market.write_info(stocks, {"as_of": "2026-12-22 21:00:25 UTC"}, "2026-12-22", "stamp")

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

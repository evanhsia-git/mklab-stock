#!/usr/bin/env python3
"""由行情月份檔產生個股檔，以及與舊日線的逐筆比對（price_history）。"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path[:0] = [os.path.join(ROOT, "skills", "data"), os.path.join(ROOT, "scripts")]

import build_pages  # noqa: E402
import fetch_global_history  # noqa: E402
import fetch_total_return  # noqa: E402
import market_months  # noqa: E402
import price_history  # noqa: E402

COLUMNS = ["symbol", "date", "close", "open", "high", "low", "volume"]


class PriceHistory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.market("tw-etf", "2026-11", [["0050", "2026-11-30", 100, 99, 101, 98, 10]])
        self.market("tw-etf", "2026-12", [["0050", "2026-12-02", 26, 25, 27, 24, 40], ["0050", "2026-12-01", 25, 25, 25, 25, 40]])
        self.market("us-stock", "2026-12", [["SPLT", "2026-12-01", 400, 390, 410, 380, 5], ["SPLT", "2026-12-02", 101, 100, 102, 99, 20]])
        self.write(market_months.month_path("us-stock", "corporate", "2026-12"), {
            "columns": ["symbol", "event_date", "event_type", "ref", "value", "detail"],
            "events": [["SPLT", "2026-12-02", "split", "yahoo", 4.0, None], ["SPLT", "2026-12-02", "dividend", "yahoo", 1.0, None]]})
        self.write("corporate-actions.json", {"actions": [
            {"sym": "0050", "type": "split", "ratio": 4, "resume_date": "2026-12-01", "status": "done", "source": "TWSE"}]})
        self.write("kline/0050.json", {"rows": [["2026-11-30", 99, 101, 98, 100], ["2026-12-01", 25, 25, 25, 25], ["2026-12-02", 25, 27, 24, 26]]})
        self.write("prices/us/2026.json", {"stocks": {"SPLT": [
            ["2026-12-01", 97.5, 102.5, 95, 100, 20, 99], ["2026-12-02", 100, 102, 99, 101, 20, 101]]}})
        self.write("us-etf/us-etf-info.json", {"items": [{"sym": "VOO"}]})

    def write(self, rel, doc):
        path = os.path.join(self.root, "data", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def market(self, domain, month, rows):
        self.write(market_months.month_path(domain, "market", month), {"columns": COLUMNS, "market_data": rows})

    def read(self, rel):
        with open(os.path.join(self.root, "site", "data", rel), encoding="utf-8") as f:
            return json.load(f)

    def test_all_domains_share_one_format_with_actual_prices_and_actions(self):
        counts = price_history.write_site(os.path.join(self.root, "site"), self.root)
        self.assertEqual(counts, {"tw-stock-twse": 0, "tw-etf": 1, "us-stock": 1, "us-etf": 0})
        tw, us = self.read("tw-etf/history/0050.json"), self.read("us-stock/history/SPLT.json")
        self.assertEqual(list(tw), list(us))
        self.assertEqual(tw["fields"], ["date", "open", "high", "low", "close", "volume"])
        self.assertEqual(tw["rows"], [["2026-11-30", 99, 101, 98, 100, 10], ["2026-12-01", 25, 25, 25, 25, 40], ["2026-12-02", 25, 27, 24, 26, 40]])
        self.assertEqual((tw["asof"], tw["currency"], us["currency"]), ("2026-12-02", "TWD", "USD"))
        self.assertEqual([(a["ratio"], a["resume_date"]) for a in tw["actions"]], [(4, "2026-12-01")])
        self.assertEqual((tw["dividends"], us["dividends"]), ([], [["2026-12-02", 1.0]]))
        self.assertEqual(us["actions"], [{"type": "split", "ratio": 4.0, "pre_close": 400, "resume_date": "2026-12-02",
                                          "status": "done", "source": "yahoo"}])

    def test_market_closes_come_from_the_same_months_and_actions(self):
        self.write("stocks.json", {"stocks": [{"sym": "0050", "name": "元大台灣50"}]})
        with mock.patch.object(build_pages, "ROOT", Path(self.root)):
            self.assertEqual(build_pages.write_market_closes(Path(self.root, "site")), {"tw": 1, "us": 1})
        tw, us = self.read("market-closes/tw.json"), self.read("market-closes/us.json")
        self.assertEqual((tw["dates"], tw["stocks"]), (["2026-11-30", "2026-12-01", "2026-12-02"], {"0050": [100, 25, 26]}))
        self.assertEqual((tw["etf"], tw["names"], us["etf"], us["names"]), (["0050"], {"0050": "元大台灣50"}, [], {}))
        self.assertEqual((us["stocks"], us["actions"]["SPLT"][0]["ratio"], tw["actions"]["0050"][0]["ratio"]), ({"SPLT": [400, 101]}, 4.0, 4))

    def test_benchmarks_prefer_index_months_and_skip_unfinal_rows(self):
        self.write("us-history-2026/us-history-2026-10.json", {"rows": [
            {"date": "2026-10-30", "close": {"^GSPC": {"close": 7000.0}}},
            {"date": "2026-11-02", "close": {"^GSPC": {"close": 1.0}}}]})
        self.write(market_months.month_path("global-market", "indices", "2026-11"), {
            "columns": ["symbol", "date", "close", "open", "finalized"],
            "indices": [["^GSPC", "2026-11-02", 7100.0, 7050.0, True], ["^TWII", "2026-11-02", 30000.0, 29900.0, True],
                        ["^TWII", "2026-11-03", 30500.0, 30100.0, False]]})
        self.write("benchmark-tr.json", {"tw": [["2026-11-02", 60000.0]]})
        price_history.write_site(os.path.join(self.root, "site"), self.root)
        bench = self.read("benchmark.json")
        self.assertEqual((bench["tw"]["tr"]["rows"], bench["us"]["tr"]["rows"]), ([["2026-11-02", None, 60000.0]], []))
        self.assertEqual(bench["tw"]["rows"], [["2026-11-02", 29900.0, 30000.0]])
        self.assertEqual(bench["us"]["rows"], [["2026-10-30", None, 7000.0], ["2026-11-02", 7050.0, 7100.0]])

    def test_index_history_is_filled_only_when_it_starts_too_late(self):
        calls = []
        fill = lambda start, end: calls.append((start.isoformat(), end.isoformat()))
        with mock.patch.object(fetch_global_history, "ROOT", self.root):
            fetch_global_history.ensure_history(fill=fill)  # 沒有任何月檔
            self.write("us-history-2026/us-history-2026-11.json", {"rows": [{"date": "2026-11-02", "close": {}}]})
            fetch_global_history.ensure_history(fill=fill)
            self.write("us-history-2025/us-history-2025-11.json", {"rows": [{"date": "2025-11-24", "close": {}}]})
            fetch_global_history.ensure_history(fill=fill)
        self.assertEqual(calls, [("2025-11-24", "2026-11-01")])

    def test_total_return_index_parses_official_dates_and_keeps_old_values(self):
        doc = {"stat": "OK", "data": [["115/11/02", "60,000.50"], ["115/11/03", "--"]]}
        self.assertEqual(fetch_total_return.parse_twse(doc), {"2026-11-02": 60000.5})
        self.assertEqual(fetch_total_return.parse_twse({"stat": "查無資料"}), {})
        asked = []

        def fetch(url):
            asked.append(url[-8:])
            if url.endswith("20260801"):
                raise RuntimeError("timeout")
            return {"stat": "OK", "data": []}

        have = {"2025-07-01": 1.0, "2026-07-31": 2.0}
        out = fetch_total_return.fetch_tw(have, datetime.date(2026, 9, 10), fetch=fetch, pause=0)
        self.assertEqual(out, have)
        self.assertNotIn("20260701", asked)  # 已有且不是本月、上月
        self.assertEqual(asked[-2:], ["20260801", "20260901"])

    def test_total_return_file_survives_one_market_failing(self):
        path = os.path.join(self.root, "data", "benchmark-tr.json")

        def broken(have):
            raise RuntimeError("yahoo down")

        counts = fetch_total_return.run(path, datetime.date(2026, 11, 2), lambda have, today: {"2026-11-02": 1.5}, broken)
        self.assertEqual(counts, {"tw": 1, "us": 0})
        us = fetch_total_return.fetch_us({}, fetch=lambda s, a, b: {"^SP500TR": {datetime.date(2026, 11, 2): 9.0,
                                         datetime.date(2026, 11, 3): 10.0}}, last_session=datetime.date(2026, 11, 2))
        self.assertEqual(us, {"2026-11-02": 9.0})
        fetch_total_return.run(path, datetime.date(2026, 11, 2), lambda have, today: have, lambda have: us)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"tw": [["2026-11-02", 1.5]], "us": [["2026-11-02", 9.0]]})

    def test_month_change_continues_the_same_series(self):
        self.market("tw-etf", "2027-01", [["0050", "2027-01-04", 27, 26, 28, 26, 50]])
        price_history.write_site(os.path.join(self.root, "site"), self.root)
        self.assertEqual([r[0] for r in self.read("tw-etf/history/0050.json")["rows"]][-2:], ["2026-12-02", "2027-01-04"])

    def test_compare_restores_splits_and_reports_every_difference(self):
        self.assertEqual(price_history.compare("tw-etf", self.root), (3, [], [], []))
        self.assertEqual(price_history.compare("us-stock", self.root), (2, [], [], []))
        self.market("tw-etf", "2026-12", [["0050", "2026-12-01", 25.5, 25, 25.5, 25, 40]])
        self.assertEqual(price_history.compare("tw-etf", self.root), (1, ["0050 2026-12-02"], ["0050 2026-12-01"], []))
        self.market("us-stock", "2026-12", [["SPLT", "2026-12-01", 400, 390, 420, 380, 5], ["SPLT", "2026-12-02", 101, None, None, None, None]])
        self.assertEqual(price_history.compare("us-stock", self.root), (1, [], [], ["SPLT 2026-12-01"]))


if __name__ == "__main__":
    unittest.main()

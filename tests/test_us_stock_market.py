#!/usr/bin/env python3
"""P4 US Stock 行情月檔回歸：漲跌幅口徑、昨收來源與美東交易日。"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import data_rules  # noqa: E402
import fetch_us_data  # noqa: E402
import fetch_us_stock_market as market  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

ROW_FIELDS = {"market", "name", "yf", "tracks", "since", "close", "prev_close", "chg_pct", "chg_20d",
              "as_of", "symbol", "date", "source", "finalized", "stale"}


def stock(sym="AAPL", price=328.73, chg=0.66, prev=326.57, date="2026-12-17", **extra):
    return {"sym": sym, "name": sym, "sector": "Technology", "chg_1m": -7.43,
            "price": price, "chg": chg, "prev_close": prev, "trade_date": date, **extra}


class FixedNow(dt.datetime):
    current = dt.datetime(2026, 12, 18, 0, 0, tzinfo=dt.timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz)


class MarketWriter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tmp.name
        self.source = os.path.join(self.data, "us-stocks.json")
        self.out = os.path.join(self.data, "us-stock")
        os.makedirs(self.out)
        for target, name, value in ((market, "US_STOCKS_PATH", self.source),
                                    (market, "datetime", FixedNow), (writer, "OUT", self.data)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_writer(self, stocks, now="2026-12-18T00:00:00+00:00", as_of="2026-12-18 01:44:53 UTC"):
        with open(self.source, "w", encoding="utf-8") as f:
            json.dump({"meta": {"as_of": as_of, "returns_as_of": "2026-12-18"}, "stocks": stocks}, f)
        with mock.patch.object(FixedNow, "current", dt.datetime.fromisoformat(now)):
            return market.main()

    def month(self, month="2026-12"):
        with open(os.path.join(self.out, f"us-stock-market-{month}.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_chg_is_percent_and_prev_close_comes_from_source(self):
        self.assertEqual(self.run_writer([stock()]), 0)
        r = self.month()["market_data"][0]
        self.assertEqual((r["close"], r["prev_close"], r["chg_pct"]), (328.73, 326.57, 0.66))

    def test_date_is_new_york_trade_date_not_fetch_date(self):
        self.run_writer([stock()])
        doc = self.month()
        r = doc["market_data"][0]
        self.assertEqual({r["date"], r["as_of"], doc["meta"]["as_of"], doc["meta"]["source_date"]}, {"2026-12-17"})

    def test_row_format_is_unchanged(self):
        self.run_writer([stock()])
        self.assertEqual(set(self.month()["market_data"][0]), ROW_FIELDS)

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
        self.assertEqual(os.listdir(self.out), ["us-stock-market-2026-12.json"])

    def test_stock_without_trade_date_is_not_given_the_batch_date(self):
        self.assertEqual(self.run_writer([stock(), stock("AES", price=15.04, chg=0.0, prev=15.04, date=None)]), 0)
        self.assertEqual([r["symbol"] for r in self.month()["market_data"]], ["AAPL"])

    def test_suspended_stock_does_not_touch_an_older_month_file(self):
        self.run_writer([stock(), stock("OLD", date="2026-11-20")])
        self.assertEqual(os.listdir(self.out), ["us-stock-market-2026-12.json"])

    def test_no_trade_date_at_all_fails_without_writing(self):
        self.assertEqual(self.run_writer([stock(date=None)]), 1)
        self.assertEqual(os.listdir(self.out), [])

    def test_legacy_source_uses_last_closed_session_and_leaves_prev_close_empty(self):
        old = stock()
        del old["trade_date"], old["prev_close"]
        self.run_writer([old])
        r = self.month()["market_data"][0]
        self.assertEqual((r["date"], r["prev_close"], r["chg_pct"]), ("2026-12-17", None, 0.66))
        self.assertEqual(market._legacy_trade_date({"as_of": "2026-12-21 13:00:00 UTC"}), "2026-12-18")
        self.assertIsNone(market._legacy_trade_date({}))


class StockFetch(unittest.TestCase):
    def test_trade_date_uses_new_york_time(self):
        close = dt.datetime(2026, 12, 17, 21, 0, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(data_rules.us_quote_trade_date({"regularMarketTime": close}), "2026-12-17")
        # 台北與 UTC 已是隔天，美東仍是 12-17
        late = dt.datetime(2026, 12, 18, 1, 0, tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(data_rules.us_quote_trade_date({"regularMarketTime": late}), "2026-12-17")
        self.assertIsNone(data_rules.us_quote_trade_date({}))

    def test_fetch_keeps_prev_close_and_trade_date(self):
        close = dt.datetime(2026, 12, 17, 21, 0, tzinfo=dt.timezone.utc).timestamp()
        yf = mock.Mock()
        yf.Ticker.return_value = mock.Mock(cashflow=None, balance_sheet=None, info={
            "currentPrice": 328.73, "previousClose": 326.57, "regularMarketTime": close, "marketCap": 1})
        row = fetch_us_data._fetch_one_stock(yf, "AAPL")
        self.assertEqual((row["chg"], row["prev_close"], row["trade_date"]), (0.66, 326.57, "2026-12-17"))


if __name__ == "__main__":
    unittest.main()

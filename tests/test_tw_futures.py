#!/usr/bin/env python3
"""台指期、富台指抓取與月檔（skills/data/fetch_tw_futures.py）。"""
import datetime as dt
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data"))
import fetch_tw_futures as ftf  # noqa: E402


def tx(month, volume, last, session="一般"):
    return {"Date": "20261224", "Contract": "TX", "ContractMonth(Week)": month, "Volume": volume, "Last": last,
            "Change": "942", "SettlementPrice": "38287", "TradingSession": session}


def sgx(base, price, volume=100):
    return {"base-date": base, "record-date": "1999-01-01", "daily-settlement-price-abs": price, "total-volume": volume}


class FuturesTest(unittest.TestCase):
    def test_tx_uses_front_month_day_session(self):
        rows = ftf.tx_from_openapi([
            tx("202702", "100", "38438"), tx("202701", "46609", "38306"), tx("202701", "36025", "38162", "盤後"),
            tx("202612", "0", "-"), tx("202701/202702", "2", "145")])
        self.assertEqual(rows, [{"symbol": "TX", "date": "2026-12-24", "contract": "202701", "close": 38306.0,
                                 "change": 942.0, "settlement": 38287.0}])

    def test_twn_uses_base_date_and_rolls_after_expiry(self):
        rows = ftf.twn_from_histories({
            "202611": [sgx("20261126", 100.0), sgx("20261127", 110.0)],
            "202612": [sgx("20261126", 101.0), sgx("20261127", 112.0), sgx("20261130", 120.0), sgx("20261201", 0)]})
        self.assertEqual([(r["date"], r["contract"], r["close"], r["change"]) for r in rows],
                         [("2026-11-26", "202611", 100.0, None), ("2026-11-27", "202611", 110.0, 10.0),
                          ("2026-11-30", "202612", 120.0, 8.0)])

    def test_save_accumulates_by_month_and_skips_unchanged(self):
        root = tempfile.mkdtemp(prefix="futures_")
        self.addCleanup(shutil.rmtree, root)
        with mock.patch.object(ftf.writer, "OUT", os.path.join(root, "data")):
            row = {"symbol": "TX", "date": "2026-11-30", "contract": "202612", "close": 1.0, "change": None,
                   "settlement": None}
            later = dict(row, date="2026-12-01")
            now = dt.datetime(2026, 12, 2, tzinfo=ftf.market_months.TAIPEI)
            self.assertEqual(ftf.save([row, later], now), [])
            self.assertEqual(ftf.save([dict(row, symbol="TWN")], now), [])
            self.assertEqual([r["symbol"] for r in ftf.load_month("2026-11")], ["TX", "TWN"])
            with mock.patch.object(ftf.writer, "write_month_file") as write:
                ftf.save([row, later], now)
            write.assert_not_called()


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""上市融資融券合計抓取（skills/data/fetch_tw_margin.py）。"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data"))
import fetch_tw_margin as ftm  # noqa: E402


def payload(prev, today):
    return {"stat": "OK", "tables": [{"fields": ["項目", "買進", "賣出", "現金(券)償還", "前日餘額", "今日餘額"], "data": [
        [label, "1", "1", "1", prev, today] for label in ("融資(交易單位)", "融券(交易單位)", "融資金額(仟元)")]}]}


class MarginTest(unittest.TestCase):
    def test_parse_and_holiday(self):
        row = ftm.parse(payload("8,542,123", "8,543,195"), dt.date(2026, 12, 28))
        self.assertEqual((row["margin_lots"], row["margin_lots_prev"], row["short_lots"], row["margin_amount"]),
                         (8543195, 8542123, 8543195, 8543195))
        self.assertIsNone(ftm.parse({"stat": "很抱歉，沒有符合條件的資料!"}, dt.date(2027, 1, 1)))

    def test_next_day_previous_balance_revises_earlier_row(self):
        rows = ftm.revise([ftm.parse(payload("90", "100"), dt.date(2026, 12, 28)),
                           ftm.parse(payload("101", "110"), dt.date(2026, 12, 29))])
        self.assertEqual([r["margin_amount"] for r in rows], [101, 110])


if __name__ == "__main__":
    unittest.main()

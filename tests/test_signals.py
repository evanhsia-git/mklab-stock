#!/usr/bin/env python3
"""compute_signals.py：還原價、百分位、趨勢模板、成績單與寬度。python3 tests/test_signals.py"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "data"))

import compute_signals as cs  # noqa: E402

DAYS = [(dt.date(2025, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(300)]


def bars(closes):
    return [(d, c, c) for d, c in zip(DAYS, closes)]


class AdjustTest(unittest.TestCase):
    def test_reference_factor(self):
        self.assertAlmostEqual(cs.reference_factor(100, [("dividend", 4, None)]), 0.96)
        self.assertAlmostEqual(cs.reference_factor(100, [("split", 4, None)]), 0.25)
        self.assertAlmostEqual(cs.reference_factor(100, [("dividend", 2, None), ("stock_dividend", 1.1, None)]),
                               98 / 1.1 / 100)
        # 減資退還股款：（前收 − 退款）÷ 倍率
        self.assertAlmostEqual(
            cs.reference_factor(40, [("capital_reduction", 0.8, "halt_from=x;cash_refund=2;reason=y")]),
            (40 - 2) / 0.8 / 40)
        self.assertEqual(cs.reference_factor(100, [("rights", 150, "per_1000=100")]), 1.0)

    def test_adjust_applies_only_to_earlier_bars_including_halt_gap(self):
        rows = [("2026-01-02", 100, 100), ("2026-01-05", 100, 100), ("2026-01-12", 25, 26)]
        dates, opens, closes = cs.adjust(rows, {"2026-01-08": {("split", 4, None)}})
        self.assertEqual(closes, [25, 25, 26])
        self.assertEqual(opens, [25, 25, 25])

    def test_rights_on_wrong_date_is_ignored(self):
        event = [("rights", 10, "per_1000=800")]
        self.assertEqual(cs.event_factor(44.4, 48.8, event), 1.0)


class RatingTest(unittest.TestCase):
    def test_percentile_range_and_ties(self):
        self.assertEqual(cs.percentile({"a": 1, "b": 2, "c": 3}), {"a": 1, "b": 50, "c": 99})
        self.assertEqual(cs.percentile({"a": 1, "b": 1}), {"a": 50, "b": 50})

    def test_template(self):
        up = cs.Stock(bars([50 + i * 0.5 for i in range(300)]), None)
        failed, info = cs.template(up, 299, 90)
        self.assertEqual(failed, [])
        self.assertAlmostEqual(info["from_high"], 0)
        failed, info = cs.template(up, 299, 65)
        self.assertEqual(failed, ["rs"])
        self.assertEqual(info["gap"]["rs"], 5)


class BuildTest(unittest.TestCase):
    def setUp(self):
        # A 一路上漲、B 持平、C 一路下跌
        self.series = {"A": bars([50 + i * 0.5 for i in range(300)]), "B": bars([50] * 300),
                       "C": bars([300 - i * 0.5 for i in range(300)])}
        self.doc = cs.build(self.series, {}, {"A": {"name": "甲", "ind": "測試"}})

    def test_lists_and_rows(self):
        self.assertEqual(self.doc["meta"]["as_of"], DAYS[-1])
        self.assertEqual(self.doc["meta"]["first_signal_date"], DAYS[252])
        rows = [dict(zip(self.doc["stocks"]["columns"], r)) for r in self.doc["stocks"]["rows"]]
        a = rows[0]
        self.assertEqual((a["name"], a["rs"], a["failed"], a["since"]), ("甲", 99, [], DAYS[252]))
        self.assertEqual(self.doc["meta"]["passed"], 1)
        self.assertEqual(len(self.doc["changes"]["rows"]), cs.CHANGE_DAYS)

    def test_first_day_is_baseline_not_an_entry(self):
        self.assertEqual(self.doc["scoreboard"]["5"]["closed"], 0)
        self.assertTrue(self.doc["scoreboard"]["5"]["thin"])

    def test_scoreboard_enters_next_open_and_skips_overlap(self):
        stocks = {s: cs.Stock(b, None) for s, b in self.series.items()}
        days = DAYS[260:280]
        lists = {d: [] for d in days}
        for d in (days[1], days[3], days[10]):  # days[3] 仍在第一筆持有期間
            lists[d] = ["A"]
        board = cs.scoreboard(stocks, days, lists)["5"]
        self.assertEqual(board["closed"], 2)
        first = (stocks["A"].closes[266] / stocks["A"].opens[262] - 1) * 100
        second = (stocks["A"].closes[275] / stocks["A"].opens[271] - 1) * 100
        self.assertAlmostEqual(board["median"], round((first + second) / 2, 2))
        self.assertEqual(board["win_rate"], 100.0)

    def test_scoreboard_compares_with_the_index_over_the_same_dates(self):
        stocks = {s: cs.Stock(b, None) for s, b in self.series.items()}
        days = DAYS[260:280]
        lists = {d: [] for d in days}
        lists[days[1]] = ["A"]
        x = stocks["A"]
        index = {x.dates[262]: (100.0, 101.0), x.dates[266]: (105.0, 110.0)}  # 同期大盤 +10%
        board = cs.scoreboard(stocks, days, lists, index)["5"]
        mine = (x.closes[266] / x.opens[262] - 1) * 100
        self.assertAlmostEqual(board["median_index_excess"], round(mine - 10, 2))
        self.assertIsNone(cs.scoreboard(stocks, days, lists, {})["5"]["beat_index_rate"])

    def test_breadth(self):
        rows = [dict(zip(self.doc["breadth"]["columns"], r)) for r in self.doc["breadth"]["rows"]]
        last = rows[-1]
        self.assertEqual((last["stocks"], last["new_high"], last["new_low"]), (3, 2, 2))
        self.assertEqual(last["above200"], 33.3)
        early = rows[0]
        self.assertEqual(early["date"], DAYS[-cs.BREADTH_DAYS])
        self.assertIsNone(early["above200"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""ETF 指標與 ETF Score v1.0（skills/data/compute_etf_score.py）。"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import compute_etf_score as es  # noqa: E402


def rec(sym, closes, asset="equity", market="TW", day="20261224", volume=1000):
    n = len(closes)
    dates = [day] * n
    return es._record(sym, market, sym, asset, dates, closes, closes, [volume] * n)


def series(step, n=260, start=100.0):
    return [start + step * i for i in range(n)]


class DividendAdjust(unittest.TestCase):
    RAW = [("20260101", 100.0), ("20260102", 100.0), ("20260105", 90.0)]

    def test_removes_ex_dividend_drop(self):
        out = es.dividend_adjust(self.RAW, self.RAW, [("20260105", 10.0)])
        self.assertEqual([round(v, 4) for v in out], [90.0, 90.0, 90.0])

    def test_factor_uses_raw_price_when_split_adjusted(self):
        split = [(d, c / 5) for d, c in self.RAW]
        out = es.dividend_adjust(split, self.RAW, [("20260105", 10.0)])
        self.assertEqual([round(v, 4) for v in out], [18.0, 18.0, 18.0])

    def test_future_or_invalid_events_are_ignored(self):
        closes = [c for _, c in self.RAW]
        for events in ([("20260201", 10.0)], [("20250101", 10.0)], [("20260105", 200.0)],
                       [("20260105", None)], []):
            self.assertEqual(es.dividend_adjust(self.RAW, self.RAW, events), closes)


class Indicators(unittest.TestCase):
    def test_short_history_is_null_not_filled(self):
        m = es.indicators(series(1, 30), series(1, 30), [1] * 30)
        for key in ("ret_60d", "ret_250d", "ma50", "ma200", "mdd_1y", "macd_hist"):
            self.assertIsNone(m[key], key)
        for key in ("ret_20d", "ma20", "rsi14", "vol_20d", "avg_amount_20d"):
            self.assertIsNotNone(m[key], key)

    def test_missing_volume_blocks_turnover_only(self):
        m = es.indicators(series(1), series(1), [1] * 259 + [None])
        self.assertIsNone(m["avg_amount_20d"])
        self.assertIsNotNone(m["ma200"])

    def test_period_return_matches_site_definition(self):
        closes = series(1)
        m = es.indicators(closes, closes, [1] * len(closes))
        self.assertEqual(m["ret_20d"], round((closes[-1] / closes[-20] - 1) * 100, 2))

    def test_max_drawdown(self):
        closes = [100.0] * 100 + [50.0] + [100.0] * 150
        self.assertEqual(es.indicators(closes, closes, [1] * len(closes))["mdd_1y"], -50.0)


class Scoring(unittest.TestCase):
    def test_weights_total_100(self):
        total = (sum(p for _, p in es.TREND) + sum(es.MOMENTUM.values())
                 + es.LIQUIDITY + es.VOL_POINTS + es.MDD_POINTS)
        self.assertEqual(total, 100)

    def test_percentile(self):
        self.assertEqual(es.percentile(3, [1, 2, 3]), 1)
        self.assertEqual(es.percentile(1, [1, 2, 3]), 0)
        self.assertEqual(es.percentile(2, [2, 2, 2]), 0.5)

    def test_grades_and_range(self):
        records = [rec(f"T{i}", series(i * 0.1 + 0.1), volume=1000 * (i + 1)) for i in range(10)]
        es.score(records)
        self.assertTrue(all(r["status"] == "ok" and 0 <= r["score"] <= 100 for r in records))
        ordered = sorted(records, key=lambda r: r["rank"])
        self.assertEqual(ordered[0]["grade"], "A")
        self.assertEqual(ordered[-1]["grade"], "E")
        self.assertEqual({r["group_size"] for r in records}, {10})

    def test_markets_and_asset_classes_rank_separately(self):
        records = ([rec(f"E{i}", series(0.1 * (i + 1))) for i in range(5)]
                   + [rec(f"B{i}", series(0.01 * (i + 1)), asset="bond") for i in range(6)]
                   + [rec(f"U{i}", series(0.1 * (i + 1)), market="US") for i in range(7)])
        es.score(records)
        sizes = {r["sym"][0]: r["group_size"] for r in records}
        self.assertEqual(sizes, {"E": 5, "B": 6, "U": 7})

    def test_no_total_for_excluded_short_stale_or_gapped(self):
        records = [rec(f"T{i}", series(0.1 * (i + 1))) for i in range(5)]
        records += [rec("LEV", series(1), asset="leveraged"), rec("NEW", series(1, 100)),
                    rec("OLD", series(1), day="20261101")]
        gapped = rec("GAP", series(1))
        gapped["price_gaps"] = ["2026-01-21"]
        records.append(gapped)
        es.score(records)
        got = {r["sym"]: (r["status"], r["score"]) for r in records[5:]}
        self.assertEqual(got, {"LEV": ("not_scored", None), "NEW": ("insufficient", None),
                               "OLD": ("stale", None), "GAP": ("price_gap", None)})

    def test_small_group_is_not_ranked(self):
        records = [rec(f"T{i}", series(0.1 * (i + 1))) for i in range(es.MIN_GROUP - 1)]
        es.score(records)
        self.assertEqual({r["status"] for r in records}, {"not_scored"})

    def test_asset_classes(self):
        self.assertEqual(es.tw_asset_class("00635U", ["market_cap"]), "futures")
        self.assertEqual(es.tw_asset_class("00625K", ["fx", "market_cap"]), "fx")
        self.assertEqual(es.tw_asset_class("00679B", ["bond"]), "bond")
        self.assertEqual(es.us_asset_class("Ultrashort Bond"), "bond")
        self.assertEqual(es.us_asset_class("Commodities Focused"), "commodity")
        self.assertEqual(es.us_asset_class("Large Blend"), "equity")
        self.assertEqual(es.us_asset_class(None), "unknown")


class RepositoryData(unittest.TestCase):
    def test_build_covers_both_universes_and_serializes(self):
        doc = json.loads(es.dump(es.build(ROOT)))
        with open(os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8") as f:
            tw = len(json.load(f)["etfs"])
        with open(os.path.join(ROOT, "data", "us", "us-etfs.json"), encoding="utf-8") as f:
            us = len(json.load(f)["etfs"])
        self.assertEqual(len(doc["etfs"]), tw + us)
        for r in doc["etfs"]:
            self.assertEqual(r["score"] is not None, r["status"] == "ok", r["sym"])
            self.assertFalse([k for k in r["missing"] if r[k] is not None], r["sym"])


if __name__ == "__main__":
    unittest.main()

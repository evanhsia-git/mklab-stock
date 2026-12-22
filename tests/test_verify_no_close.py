#!/usr/bin/env python3
"""未成交候選官方核對、交易日曆延伸與稽核套用的回歸測試（不連網）。"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build_pages  # noqa: E402
import database_audit as audit  # noqa: E402
import verify_no_close as v  # noqa: E402

TPE = dt.timezone(dt.timedelta(hours=8))


def twse_raw(date, rows, filler=1000):
    data = [[f"F{i}", "1.0"] for i in range(filler)] + rows
    return {"stat": "OK", "date": date, "tables": [{"fields": ["證券代號", "收盤價"], "data": data}]}


class ParseTest(unittest.TestCase):
    def test_close_marker_and_number(self):
        t = v.parse_table("TWSE", twse_raw("20261112", [["1101", "--"], ["2330", "2,340.00"]]), "2026-11-12")
        self.assertIsNone(t["1101"])
        self.assertEqual(t["2330"], 2340.0)

    def test_rejects_wrong_date_short_table_and_junk(self):
        for raw in (twse_raw("20261111", []), twse_raw("20261112", [], filler=10),
                    twse_raw("20261112", [["2330", "N/A"]])):
            with self.assertRaises(ValueError):
                v.parse_table("TWSE", raw, "2026-11-12")

    def test_holiday_is_not_an_error(self):
        with self.assertRaises(v.NoTrading):
            v.parse_table("TWSE", {"stat": "很抱歉，沒有符合條件的資料!"}, "2026-01-01")


class ClassifyTest(unittest.TestCase):
    def test_three_way_split_and_missing_table_stays_pending(self):
        pending = {"A": {"2026-11-11", "2026-11-12"}, "B": {"2026-11-12"}, "C": {"2026-11-12"}}
        tables = {("TPEX", "2026-11-12"): {"A": None, "B": 9.15}}
        updates, traded = v.classify(pending, dict.fromkeys("ABC", "TPEX"), tables)
        self.assertEqual(updates["A"]["no_close"], ["2026-11-12"])  # 11-11 沒有官方表，不登錄
        self.assertEqual(updates["C"]["no_row"], ["2026-11-12"])
        self.assertEqual(updates["B"], {"market": "TPEX", "no_close": [], "no_row": [], "traded": ["2026-11-12"]})
        self.assertEqual(traded, {"2026-11-12": ["B"]})

    def test_merge_and_dump_are_idempotent(self):
        up = {"A": {"market": "TPEX", "no_close": ["2026-11-12"], "no_row": ["2026-11-13"]}}
        doc = v.merge_registry({}, up, "2026-12-22")
        self.assertEqual(v.merge_registry(doc, up, "2026-12-22"), doc)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "r.json")
            v.dump_registry(doc, path)
            self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), doc)


class CalendarTest(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 25, 7, 0, tzinfo=TPE)

    def extend(self, probe, now=NOW):
        doc = {"tw": {"trading_days": ["2026-12-18"]}}
        return v.extend_calendar(doc, now, probe)

    def test_skips_weekend_and_official_holiday(self):
        self.assertEqual(self.extend(lambda d: d != "2026-12-23"), ["2026-12-21", "2026-12-22", "2026-12-24"])

    def test_waits_for_next_day_six_am(self):
        before = dt.datetime(2026, 12, 22, 5, 59, tzinfo=TPE)
        self.assertEqual(self.extend(lambda d: True, before), [])
        self.assertEqual(self.extend(lambda d: True, before + dt.timedelta(minutes=1)), ["2026-12-21"])

    def test_stops_at_unconfirmed_day(self):
        def probe(day):
            if day == "2026-12-22":
                raise RuntimeError("timeout")
            return True
        self.assertEqual(self.extend(probe), ["2026-12-21"])


class AuditTest(unittest.TestCase):
    def registry(self, **changes):
        doc = v.merge_registry({}, {"A": {"market": "TPEX", "no_close": ["2026-11-12"], "no_row": []}}, "2026-12-22")
        doc.update(changes)
        with mock.patch.object(audit, "_load", return_value=doc):
            return audit.load_official_daily_registry()

    def test_registry_resolves_only_covered_dates(self):
        usable, meta, errors = self.registry()
        self.assertEqual(errors, [])
        done, left = audit.split_officially_verified(
            {"close_null": ["2026-11-12"], "snapshot_absent": ["2026-11-13"]}, usable["A"]["no_close"])
        entry = audit.daily_verified_entry("A", done, False, usable["A"], meta)
        self.assertEqual((entry["status"], entry["missing_date"]), ("resolved", ["2026-11-12"]))
        self.assertEqual(audit.untraded_gap_entry("A", left, False)["status"], "pending_verification")

    def test_registry_fails_closed(self):
        self.assertEqual(self.registry(sources={"TWSE": "https://example.com"})[0], {})
        bad = {"A": {"market": "TPEX", "no_close": ["2026-11-12"], "no_row": ["2026-11-12"]}}
        usable, _, errors = self.registry(symbols=bad)
        self.assertEqual(usable, {})
        self.assertTrue(errors)

    def test_unverified_is_not_an_ordinary_stock(self):
        rows = [{"sym": "2330", "security_type": "stock"}, {"sym": "00986B", "security_type": "unverified"}]
        self.assertEqual(audit._stock_universe_symbols(rows, set()), {"2330"})

    def test_pending_disclosure_expires(self):
        doc = {"etfs": [{"sym": "009830", "holdings_status": "pending_disclosure", "listing_date": "2026-12-10"}]}
        self.assertEqual(audit.pending_disclosure_symbols(doc, dt.date(2027, 1, 24)), {"009830"})
        self.assertEqual(audit.pending_disclosure_symbols(doc, dt.date(2027, 1, 25)), set())


class DomainStatusTest(unittest.TestCase):
    def test_states_come_from_file_contents(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td, "tw-etf")
            root.mkdir()
            Path(root, "tw-etf-info.json").write_text('{"meta":{"status":"active"},"items":[]}', encoding="utf-8")
            for month, n in (("2026-11", 1), ("2026-12", 2)):
                Path(root, f"tw-etf-market-{month}.json").write_text(
                    json.dumps({"meta": {"as_of": f"{month}-18"}, "market_data": [{}] * n}), encoding="utf-8")
            Path(root, "tw-etf-holdings-2026-12.json").write_text("{", encoding="utf-8")
            tw = next(d for d in build_pages.build_domain_status(Path(td)) if d["domain"] == "tw-etf")
        self.assertEqual([f["state"] for f in tw["files"]], ["empty", "ready", "invalid", "missing"])
        self.assertEqual((tw["files"][1]["records"], tw["files"][1]["as_of"]), (2, "2026-12-18"))
        self.assertEqual(tw["ready"], 1)


if __name__ == "__main__":
    unittest.main()

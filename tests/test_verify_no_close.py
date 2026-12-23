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
            for folder in ("market", "holdings"):
                Path(root, folder).mkdir(parents=True)
            Path(root, "tw-etf-info.json").write_text('{"meta":{"status":"active"},"items":[]}', encoding="utf-8")
            for month, n in (("2026-11", 1), ("2026-12", 2)):
                Path(root, "market", f"tw-etf-market-{month}.json").write_text(
                    json.dumps({"meta": {"as_of": f"{month}-18"}, "market_data": [{}] * n}), encoding="utf-8")
            Path(root, "holdings", "tw-etf-holdings-2026-12.json").write_text("{", encoding="utf-8")
            tw = next(d for d in build_pages.build_domain_status(Path(td)) if d["domain"] == "tw-etf")
        self.assertEqual([f["state"] for f in tw["files"]], ["empty", "ready", "invalid", "missing"])
        self.assertEqual((tw["files"][1]["records"], tw["files"][1]["as_of"]), (2, "2026-12-18"))
        self.assertEqual(tw["ready"], 1)


# ============================================================
# 官方證實有成交的日期（原 test_confirmed_trades.py）
# ============================================================
# 官方證實有成交的格子不得被死值／離群值規則刪改；ETF 判別與持股來源回歸測試（不連網）。

import re
from types import SimpleNamespace


import compute_indicators as ci  # noqa: E402
import corporate_actions as ca  # noqa: E402
import data_rules as dr  # noqa: E402
import fetch_etf_holdings_active as active  # noqa: E402
import repair_history as rh  # noqa: E402


class ConfirmedTradesTest(unittest.TestCase):
    def test_registry_records_traded_and_overrides_no_row(self):
        updates, traded = v.classify({"A": {"2026-11-12"}}, {"A": "TWSE"}, {("TWSE", "2026-11-12"): {"A": 3.64}})
        self.assertEqual(updates["A"]["traded"], ["2026-11-12"])
        self.assertEqual(traded, {"2026-11-12": ["A"]})
        old = {"symbols": {"A": {"market": "TWSE", "no_close": [], "no_row": ["2026-11-12"]}}}
        doc = v.merge_registry(old, updates, "2026-12-22")
        self.assertEqual(doc["symbols"]["A"], {"market": "TWSE", "no_close": [], "no_row": [], "traded": ["2026-11-12"]})
        # 之後的核對不得遺失既有 traded
        self.assertEqual(v.merge_registry(doc, {"A": {"market": "TWSE", "no_close": [], "no_row": []}}, "2026-12-23"
                                          )["symbols"]["A"]["traded"], ["2026-11-12"])

    def test_loader_reads_registry_and_tolerates_absence(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(ca.load_confirmed_trades(td), set())
            path = Path(td, "data", "reference")
            path.mkdir(parents=True)
            (path / "official-no-close-daily.json").write_text(
                json.dumps({"symbols": {"A": {"traded": ["2026-11-12"]}, "B": {"no_row": ["2026-11-12"]}}}),
                encoding="utf-8")
            self.assertEqual(ca.load_confirmed_trades(td), {("20261112", "A")})

    def _repair(self, days, no_trades=(), traded=(), calendar=(), cells=(), held=(), stocks=None, **bar):
        """對暫存快照執行 repair_history → (各日剩餘列數或 None＝檔案已刪, 紀錄檔)。held＝先前已移出的日期。"""
        with tempfile.TemporaryDirectory() as td:
            hist, log = Path(td, "history"), Path(td, "log.json")
            hist.mkdir()
            row = {"stock_id": "00687C", "open": 9.16, "high": 9.16, "low": 9.16, "close": 9.16, "volume": 25000, **bar}
            for d in days:
                (hist / f"{d}.json").write_text(json.dumps({"stocks": [] if d in held else [row]}), encoding="utf-8")
            log.write_text(json.dumps({"removed_cells": list(cells), "quarantined_rows": {d: [row] for d in held}}),
                           encoding="utf-8")
            quotes = Path(td, "stocks.json")
            quotes.write_text(json.dumps({"meta": {}, "stocks": stocks or []}), encoding="utf-8")
            with mock.patch.multiple(rh, HIST=str(hist), LOG=str(log), STOCKS=str(quotes), load_trading_days=lambda: set(calendar)), \
                    mock.patch.object(rh.ca, "load_official_no_trades", return_value={(d, "00687C") for d in no_trades}), \
                    mock.patch.object(rh.ca, "load_confirmed_trades", return_value={(d, "00687C") for d in traded}), \
                    mock.patch.object(sys, "argv", ["repair_history.py"]), mock.patch("builtins.print"):
                rh.main()
            left = {d: len(json.loads(f.read_text(encoding="utf-8"))["stocks"]) if f.exists() else None
                    for d in days for f in [hist / f"{d}.json"]}
            self.quotes = json.loads(quotes.read_text(encoding="utf-8"))["stocks"]
            return left, json.loads(log.read_text(encoding="utf-8"))

    def test_repair_removes_only_officially_untraded_rows(self):
        days = ["20260827", "20260828", "20260831", "20260901"]
        left, log = self._repair(days, no_trades=days[1:3], traded=days[:1],
                                 cells=[["2026-08-27", "00687C"], ["2026-08-28", "00687C"]])
        self.assertEqual(left, {"20260827": 1, "20260828": 0, "20260831": 0, "20260901": 0})
        self.assertEqual(list(log["quarantined_rows"]), ["20260901"])
        self.assertNotIn(["2026-08-27", "00687C"], log["removed_cells"])  # 非官方證實者不得留在 K 線剔除清單

    def test_untraded_null_rows_are_records_not_padding(self):
        """00625K 2025-08-01 起官方無成交（收盤價 null）：是官方紀錄，不是補值，不得刪除。"""
        def snaps(**bar):
            row = {"stock_id": "00625K", "open": None, "high": None, "low": None, "close": None, "volume": 0, **bar}
            return [(f"2025080{d}.json", {}, [row]) for d in range(4, 9)]
        self.assertEqual(rh.find_padded_rows(snaps()), (set(), []))
        self.assertEqual(len(rh.find_padded_rows(snaps(open=9, high=9, low=9, close=9, volume=7))[0]), 5)  # 真補值仍抓得到

    def test_009816_genuine_day_survives_fake_row_rule(self):
        """偽行是開高低收全為 15.0；2026-06-26 官方真的收 15.00 且同成交量，不得誤刪。"""
        fake = {"stock_id": "009816", "open": 15.0, "high": 15.0, "low": 15.0, "close": 15.0, "volume": 367256179}
        self.assertEqual(self._repair(["20250801"], **fake)[0], {"20250801": 0})
        self.assertEqual(self._repair(["20260626"], **{**fake, "open": 15.38, "high": 15.44, "low": 14.98})[0], {"20260626": 1})

    def test_unverified_rows_are_parked_then_restored(self):
        """使用者原則：未證實先移出、原始列保存；官方證實有成交（00687C、00750B 實例）後原樣補回。"""
        days = ["20260827", "20260828", "20260831"]
        left, log = self._repair(days)
        self.assertEqual(set(left.values()), {0})
        self.assertEqual(log["removed_cells"], [])
        self.assertEqual([log["quarantined_rows"][d][0]["close"] for d in days], [9.16] * 3)
        # 仍未核對 → 續存；第四天同價同量也要一起移出，不因前三天已移出而漏判
        left, log = self._repair(days + ["20260901"], held=days)
        self.assertEqual((set(left.values()), len(log["quarantined_rows"])), ({0}, 4))
        left, log = self._repair(days, held=days, traded=days[:2], no_trades=days[2:])
        self.assertEqual(left, {"20260827": 1, "20260828": 1, "20260831": 0})
        self.assertEqual((log["quarantined_rows"], log["removed_cells"]), ({}, [["20260831", "00687C"]]))

    def test_unverified_latest_quote_is_blank(self):
        days = ["20260826", "20260827", "20260828", "20260831"]
        quote = {"sym": "00687C", "price": 9.16, "volume": 25000, "price_asof": "2026-08-31", "source": "TPEX"}
        self._repair(days, traded=days[:3], stocks=[quote, {**quote, "sym": "0050"}])
        q, other = self.quotes
        self.assertEqual((q["price"], q["last_close"], q["price_asof"], q["suspended_reason"]),
                         (None, 9.16, "2026-08-28", "unverified_quote"))
        self.assertEqual(other["price"], 9.16)

    def test_repair_keeps_july_2025_and_trading_day_files(self):
        days = ["20250714", "20250715"]
        self.assertEqual(set(self._repair(days)[0].values()), {1})
        left, _ = self._repair(days, calendar=days[:1], high=None)
        self.assertEqual(left, {"20250714": 1, "20250715": None})  # 交易日保留、非交易日刪檔

    def test_suspects_are_verified_and_registered(self):
        rows = [{"stock_id": "00687C", "open": 9.16, "high": 9.16, "low": 9.16, "close": 9.16, "volume": 25000}]
        snaps = [(f"/x/{d}.json", {}, rows) for d in ("20260827", "20260828", "20260831")]
        tables = {"2026-08-27": {"00687C": 9.19}, "2026-08-28": {"00687C": 9.16}, "2026-08-31": {}}
        saved, fixed = [], []
        with mock.patch.object(rh, "load_all", return_value=snaps), \
                mock.patch.object(ca, "load_official_no_trades", return_value=set()), \
                mock.patch.object(ca, "load_confirmed_trades", return_value=set()), \
                mock.patch.object(v, "_load", side_effect=lambda rel: {"stocks": [{"sym": "00687C", "source": "TPEX"}]}
                                  if rel == "stocks.json" else {}), \
                mock.patch.object(v, "fetch_table", side_effect=lambda m, d, cache=None: tables[d]), \
                mock.patch.object(v.time, "sleep"), mock.patch.object(v, "dump_registry", side_effect=saved.append), \
                mock.patch.object(v, "correct_rows", side_effect=fixed.append), mock.patch("builtins.print"):
            self.assertEqual(v.main(["--suspects"]), 0)
        self.assertEqual(saved[0]["symbols"]["00687C"], {"market": "TPEX", "no_close": [], "no_row": ["2026-08-31"],
                                                         "traded": ["2026-08-27", "2026-08-28"]})
        self.assertEqual(fixed, [{("00687C", "2026-08-27"): 9.19}])

    def test_wrong_rows_become_official_values(self):
        """錯誤數據不得留在資料庫：採官方整列；取不到開高低量時留空，不沿用站內舊值。"""
        bar = {"open": 9.2, "high": 9.3, "low": 9.1, "close": 9.19, "volume": 25000.0}
        blank = dict(bar, open=None, high=None, low=None, volume=None)
        for found, want in ((bar, bar), (None, blank), (dict(bar, close=9.5), blank)):
            with tempfile.TemporaryDirectory() as td:
                path = Path(td, "history", "20260827.json")
                path.parent.mkdir()
                old = {"open": 9.16, "high": 9.16, "low": 9.16, "close": 9.16, "volume": 1.0}
                path.write_text(json.dumps({"stocks": [{"stock_id": "00687C", **old}, {"stock_id": "0050", **old}]}),
                                encoding="utf-8")
                with mock.patch.object(v, "DATA", td), mock.patch("builtins.print"):
                    v.correct_rows({("00687C", "2026-08-27"): 9.19}, bars=lambda d, s: {"00687C": found} if found else {})
                rows = json.loads(path.read_text(encoding="utf-8"))["stocks"]
            self.assertEqual(rows, [{"stock_id": "00687C", **want}, {"stock_id": "0050", **old}])

    def test_kline_prefix_rule_never_drops_history_rows(self):
        import ast
        tree = ast.parse(Path(ROOT, "skills/data/build_kline.py").read_text(encoding="utf-8"))
        ns = {}
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "strip_padded_prefix")
        exec(compile(ast.Module([fn], []), "build_kline", "exec"), ns)
        rows = [[f"2026-08-2{i}", 9.16, 9.16, 9.16, 9.16] for i in range(3)]
        self.assertEqual(ns["strip_padded_prefix"](rows), [])
        self.assertEqual(ns["strip_padded_prefix"](rows, keep={r[0] for r in rows}), rows)

    def test_spike_filter_skips_confirmed_day_only(self):
        rows = [("20261123", 5.7, 6.28, 5.66, 6.28), ("20261124", 7.55, 8.45, 7.55, 8.05), ("20261125", 6.47, 6.65, 6.03, 6.21)]
        self.assertEqual(ci.clean_spikes(rows)[1][4], 6.25)
        self.assertEqual(ci.clean_spikes(rows, {"20261124"}), rows)

    def test_repository_prices_match_official(self):
        def close(sym, day):
            rows = json.loads(Path(ROOT, "data", "kline", f"{sym}.json").read_text(encoding="utf-8"))["rows"]
            return {r[0]: r[4] for r in rows}.get(day)
        for sym, day, want in (("009828", "2026-11-24", 8.05), ("00643K", "2025-09-12", 3.64), ("00643K", "2025-09-25", 3.83),
                               ("00643K", "2025-10-27", 3.8), ("00643K", "2025-10-31", 3.8), ("00625K", "2025-12-05", 8.7)):
            self.assertEqual(close(sym, day), want, (sym, day))


class HoldingsSourceTest(unittest.TestCase):
    def test_targets_found_without_is_etf_flag_and_with_full_issuer_name(self):
        stocks = {"stocks": [{"sym": "00406A", "security_type": "etf"}, {"sym": "00993B", "security_type": "etf"},
                             {"sym": "2330", "security_type": "stock"}]}
        meta = {"etfs": [{"sym": "00406A", "issuer": "中國信託證券投資信託股份有限公司"},
                         {"sym": "00993B", "issuer": "東方匯理證券投資信託股份有限公司"}]}
        targets, unsupported = dr.select_etf_holding_targets(
            stocks, {"holdings": {"00406A": {}}}, meta, re.compile(r"^00\d{3}A$"), active.ISSUER_TO_SRC, set(active.FETCHERS))
        self.assertEqual([(t[0], t[1]) for t in targets], [("00406A", "CTBC"), ("00993B", "MONEYDJ_ALL")])
        self.assertEqual(unsupported, [])

    def test_ctbc_token_request_omits_empty_token(self):
        with mock.patch.object(active, "_post") as post, mock.patch.object(active, "is_bot_challenge", return_value=False):
            post.return_value = SimpleNamespace(json=lambda: {"ResultCode": 0})
            active._ctbc_post("u", "", {})
            self.assertNotIn("params", post.call_args.kwargs)
            active._ctbc_post("u", "t", {})
            self.assertEqual(post.call_args.kwargs["params"], {"token": "t"})

    PAGE = ('<div>匯理A級公司債(00993B.TW)-全部持股<div>資料日期：2026/12/18</div></div>'
            '<table class="datalist" id="ctl00_stable3"><thead><tr><th>個股名稱</th></tr></thead><tbody>'
            '<tr><td>META PLATFORM 6.3% May56</td><td>52.20</td><td>630,000</td></tr>'
            '<tr><td>Alcoa(AA.US)</td><td>40.5</td><td>10</td></tr></tbody></table>'
            '<table id="hot"><tr><td>0050</td><td>93.15</td><td>3.5</td></tr></table>')

    def fetch(self, page):
        with mock.patch.object(active, "_get", return_value=SimpleNamespace(text=page, encoding=None)):
            return active.fetch_moneydj_all("00993B", "")

    def test_moneydj_all_reads_only_holdings_table(self):
        asof, items, meta = self.fetch(self.PAGE)
        self.assertEqual(asof, "2026-12-18")
        self.assertEqual(items, [["META PLATFORM 6.3% MAY56", "META PLATFORM 6.3% May56", 52.2, 630000], ["AA", "Alcoa", 40.5, 10]])
        self.assertIsNone(meta["n"])

    def test_moneydj_all_leveraged_duplicate_and_unpriced_rows(self):
        merged = self.PAGE.replace("Alcoa(AA.US)", "META PLATFORM 6.3% May56")
        self.assertEqual(self.fetch(merged)[1], [["META PLATFORM 6.3% MAY56", "META PLATFORM 6.3% May56", 92.7, 630010]])
        unpriced = self.fetch(self.PAGE.replace("40.5", "N/A").replace("52.20", "90"))[1]
        self.assertEqual(unpriced[-1], ["AA", "Alcoa", None, 10])
        short = self.PAGE.replace("00993B", "00632R").replace("52.20", "100.6").replace("630,000", "-3,530").replace("40.5", "0")
        with mock.patch.object(active, "_get", return_value=SimpleNamespace(text=short, encoding=None)):
            self.assertEqual(active.fetch_moneydj_all("00632R", "")[1][0][2:], [100.6, -3530])

    def test_outdated_holdings(self):
        row = lambda asof, w=5: {"asof": asof, "items": [["1", "a", w]]}  # noqa: E731
        for entry, expected in ((None, True), (row(""), True), (row("2026-12-20", None), True),
                                (row("2026-12-12"), True), (row("2026-12-13"), False)):
            self.assertEqual(dr.is_holding_outdated(entry, "2026-12-23"), expected, entry)

    def test_moneydj_all_fails_closed(self):
        for page in (self.PAGE.replace("00993B", "00994B"), self.PAGE.replace("資料日期", ""),
                     self.PAGE.replace("stable3", "x"), self.PAGE.replace("52.20", "5.0")):
            with self.assertRaises(active.AdapterError):
                self.fetch(page)


class SnapshotCandidateTests(unittest.TestCase):
    def test_latest_null_close_and_pre_delisting_absence(self):
        snaps = [("2026-12-17", {"A": 1.0, "X": 2.0, "N": None}), ("2026-12-18", {"A": 1.0}),
                 ("2026-12-21", {"A": None, "B": None, "C": 3.0})]
        registry = {"symbols": {"B": {"no_close": ["2026-12-21"], "no_row": []}}}
        got = v.snapshot_candidates(snaps, registry, {"X": {"delisting_date": "2026-12-21"},
                                                      "Y": {"delisting_date": "2026-12-21"}})
        self.assertEqual(got, {"A": {"2026-12-21"}, "X": {"2026-12-18"}})


if __name__ == "__main__":
    unittest.main()

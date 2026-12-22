#!/usr/bin/env python3
"""官方證實有成交的格子不得被死值／離群值規則刪改；ETF 判別與持股來源回歸測試（不連網）。"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import compute_indicators as ci  # noqa: E402
import corporate_actions as ca  # noqa: E402
import data_rules as dr  # noqa: E402
import fetch_etf_holdings_active as active  # noqa: E402
import repair_history as rh  # noqa: E402
import verify_no_close as v  # noqa: E402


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

    def test_repair_keeps_confirmed_row_and_removes_the_rest(self):
        days = ["20250912", "20250915", "20250916", "20250917"]
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td, "history")
            hist.mkdir()
            for d in days:
                row = {"stock_id": "00643K", "open": 3.64, "high": 3.64, "low": 3.64, "close": 3.64, "volume": 1000}
                (hist / f"{d}.json").write_text(json.dumps({"stocks": [row]}), encoding="utf-8")
            log = Path(td, "log.json")
            log.write_text(json.dumps({"removed_cells": [["2025-09-12", "00643K"]]}), encoding="utf-8")
            with mock.patch.multiple(rh, HIST=str(hist), LOG=str(log)), \
                    mock.patch.object(rh.ca, "load_confirmed_trades", return_value={("20250912", "00643K")}), \
                    mock.patch.object(sys, "argv", ["repair_history.py"]), mock.patch("builtins.print"):
                rh.main()
            left = {d: len(json.loads((hist / f"{d}.json").read_text(encoding="utf-8"))["stocks"]) for d in days}
            cells = json.loads(log.read_text(encoding="utf-8"))["removed_cells"]
        self.assertEqual(left, {"20250912": 1, "20250915": 0, "20250916": 0, "20250917": 0})
        self.assertEqual(cells, [["20250915", "00643K"], ["20250916", "00643K"], ["20250917", "00643K"]])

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

    def test_moneydj_all_fails_closed(self):
        for page in (self.PAGE.replace("00993B", "00994B"), self.PAGE.replace("資料日期", ""),
                     self.PAGE.replace("stable3", "x"), self.PAGE.replace("52.20", "5.0")):
            with self.assertRaises(active.AdapterError):
                self.fetch(page)


if __name__ == "__main__":
    unittest.main()

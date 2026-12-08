#!/usr/bin/env python3
"""回歸測試：ETF holdings active source 逐檔失敗狀態與選擇性重試。"""
import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("update_state_test", ROOT / "scripts" / "update_state.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class TestDailyMarketDueGate(unittest.TestCase):
    def test_same_day_success_does_not_hide_stale_market_data(self):
        now = mod.datetime(2026, 12, 7, 23, 23, tzinfo=mod._TPEI)
        state = {"tw-stock-daily": {
            "status": "succeeded",
            "last_success": "2026-12-07T17:30:00+08:00",
            "data_as_of": "2026-12-04",
        }}
        with patch.object(mod, "_today", return_value="2026-12-07"), \
             patch.object(mod, "_now", return_value=now), \
             patch.object(mod, "_read_meta_date", return_value="2026-12-04"):
            due, reason = mod.check_due("tw-stock-daily", state)
        self.assertTrue(due)
        self.assertIn("2026-12-07", reason)

    def test_fresh_market_data_is_not_due_even_if_last_success_is_old(self):
        now = mod.datetime(2026, 12, 7, 23, 23, tzinfo=mod._TPEI)
        state = {"tw-stock-daily": {
            "status": "failed",
            "last_success": "2026-12-04T17:30:00+08:00",
        }}
        with patch.object(mod, "_today", return_value="2026-12-07"), \
             patch.object(mod, "_now", return_value=now), \
             patch.object(mod, "_read_meta_date", return_value="2026-12-07"):
            due, reason = mod.check_due("tw-stock-daily", state)
        self.assertFalse(due)
        self.assertIn("最近交易日", reason)


class TestActiveSourceRetry(unittest.TestCase):
    def test_legacy_success_is_rechecked_then_only_failed_symbols_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            state_path.write_text(json.dumps({
                "update_state": {
                    "tw-etf-holdings": {
                        "period": "2026-12-H1",
                        "status": "succeeded",
                        "sources": {
                            "active": {"period": "2026-12-H1", "status": "succeeded"}
                        }
                    }
                }
            }), encoding="utf-8")
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                if len(calls) == 1:
                    result = {"schema_version": 1, "requested_symbols": ["00419A", "00420A"], "succeeded_symbols": ["00420A"], "failed_symbols": ["00419A"]}
                    return SimpleNamespace(returncode=1, stdout="RESULT_JSON=" + json.dumps(result), stderr="")
                result = {"schema_version": 1, "requested_symbols": ["00419A"], "succeeded_symbols": ["00419A"], "failed_symbols": []}
                return SimpleNamespace(returncode=0, stdout="RESULT_JSON=" + json.dumps(result), stderr="")

            with patch.object(mod, "STATE_PATH", str(state_path)), \
                 patch.object(mod, "_today", return_value="2026-12-04"), \
                 patch.object(mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(mod.cmd_holdings_run(args), 0)
                first = json.loads(state_path.read_text(encoding="utf-8"))
                active = first["update_state"]["tw-etf-holdings"]["sources"]["active"]
                self.assertEqual(active["status"], "partial")
                self.assertEqual(active["failed_symbols"], ["00419A"])
                self.assertEqual(active["result_schema_version"], 1)

                self.assertEqual(mod.cmd_holdings_run(args), 0)
                second = json.loads(state_path.read_text(encoding="utf-8"))
                active = second["update_state"]["tw-etf-holdings"]["sources"]["active"]
                self.assertEqual(active["status"], "succeeded")
                self.assertEqual(active["failed_symbols"], [])
                self.assertIn(["--only", "00419A"], [calls[1][i:i+2] for i in range(len(calls[1])-1)])

                self.assertEqual(mod.cmd_holdings_run(args), 0)
                self.assertEqual(len(calls), 2)


    def test_all_sources_skipped_preserves_successful_cycle_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            original = {
                "update_state": {
                    "tw-etf-holdings": {
                        "period": "2026-12-H1",
                        "status": "succeeded",
                        "failed_sources": [],
                        "last_success": "2026-12-04T22:00:00+08:00",
                        "sources": {
                            "active": {
                                "period": "2026-12-H1",
                                "status": "succeeded",
                                "result_schema_version": 1,
                                "failed_symbols": [],
                            }
                        },
                    }
                }
            }
            state_path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(mod, "STATE_PATH", str(state_path)), \
                 patch.object(mod, "_today", return_value="2026-12-04"), \
                 patch.object(mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(mod.subprocess, "run") as run, \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(mod.cmd_holdings_run(args), 0)
            run.assert_not_called()
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), original)


class TestHoldingsRetryWindow(unittest.TestCase):
    def test_partial_failure_only_allows_same_day_retry(self):
        state = {"tw-etf-holdings": {
            "period": "2026-12-H1",
            "status": "succeeded",
            "failed_sources": ["active"],
            "last_attempt": "2026-12-08T17:30:00+08:00",
            "last_success": "2026-12-08T17:35:00+08:00",
        }}
        with patch.object(mod, "_today", return_value="2026-12-08"):
            due, _ = mod.check_due("tw-etf-holdings", state)
            self.assertFalse(due, "same-day second attempt must not run without explicit retry window")
            due, _ = mod.check_due("tw-etf-holdings", state, allow_retry=True)
            self.assertTrue(due, "21:00 explicit retry window may retry remaining failed sources")
        with patch.object(mod, "_today", return_value="2026-12-09"):
            due, reason = mod.check_due("tw-etf-holdings", state, allow_retry=True)
            self.assertFalse(due, "allow-retry must not enable cross-day automatic retries")
            self.assertIn("跨日暫停", reason)

    def test_new_half_month_period_can_run_again(self):
        state = {"tw-etf-holdings": {
            "period": "2026-12-H1",
            "status": "succeeded",
            "failed_sources": ["active"],
            "last_attempt": "2026-12-15T21:00:00+08:00",
        }}
        with patch.object(mod, "_today", return_value="2026-12-16"):
            due, _ = mod.check_due("tw-etf-holdings", state)
        self.assertTrue(due, "H2 is a new update cycle")


if __name__ == "__main__":
    unittest.main(verbosity=2)

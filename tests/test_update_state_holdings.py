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
                    result = {"schema_version": 1, "failed_symbols": ["00419A"]}
                    return SimpleNamespace(returncode=1, stdout="RESULT_JSON=" + json.dumps(result), stderr="")
                result = {"schema_version": 1, "failed_symbols": []}
                return SimpleNamespace(returncode=0, stdout="RESULT_JSON=" + json.dumps(result), stderr="")

            with patch.object(mod, "STATE_PATH", str(state_path)), \
                 patch.object(mod, "_today", return_value="2026-12-04"), \
                 patch.object(mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(mod.cmd_holdings_run(args), 1)
                first = json.loads(state_path.read_text(encoding="utf-8"))
                active = first["update_state"]["tw-etf-holdings"]["sources"]["active"]
                self.assertEqual(active["status"], "failed")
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


class TestActivePartialSuccess(unittest.TestCase):
    def test_partial_symbol_failures_do_not_fail_job_or_lose_retry_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            state_path.write_text(json.dumps({"update_state": {
                "tw-etf-holdings": {
                    "period": "2026-12-H1",
                    "sources": {}
                }
            }}), encoding="utf-8")
            result = {
                "schema_version": 1,
                "requested_symbols": ["00401A", "00402A", "00419A", "009834"],
                "succeeded_symbols": ["00401A", "00402A"],
                "failed_symbols": ["00419A", "009834"],
                "unsupported_symbols": []
            }
            def run(command, **kwargs):
                return SimpleNamespace(
                    returncode=1,
                    stdout="RESULT_JSON=" + json.dumps(result),
                    stderr=""
                )

            with patch.object(mod, "STATE_PATH", str(state_path)), \
                 patch.object(mod, "_today", return_value="2026-12-09"), \
                 patch.object(mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(mod.cmd_holdings_run(args), 0)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                rec = saved["update_state"]["tw-etf-holdings"]
                self.assertEqual(rec["status"], "partial")
                self.assertEqual(rec["failed_sources"], ["active"])
                active = rec["sources"]["active"]
                self.assertEqual(active["status"], "failed")
                self.assertEqual(active["failed_symbols"], ["00419A", "009834"])
                self.assertEqual(active["result_schema_version"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

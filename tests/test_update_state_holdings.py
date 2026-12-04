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


if __name__ == "__main__":
    unittest.main(verbosity=2)

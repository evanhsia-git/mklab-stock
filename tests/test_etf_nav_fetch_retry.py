#!/usr/bin/env python3
"""回歸測試：TWSE MIS ETF NAV 暫時性連線錯誤重試。"""
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "fetch_etf_nav_test", ROOT / "skills" / "data" / "fetch_etf_nav.py"
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def response(status=200):
    return SimpleNamespace(
        status_code=status,
        json=lambda: {"a1": [{"msgArray": [{
            "a": "0050", "f": "100.5", "e": "100.2",
            "g": "-0.30", "h": "100.0", "i": "20261208",
        }]}]},
    )


class TestMisRequestRetry(unittest.TestCase):
    def test_connection_reset_then_success(self):
        with patch.object(
            mod.requests, "get",
            side_effect=[mod.requests.exceptions.ConnectionError("reset"), response()],
        ) as get, patch.object(mod.time, "sleep") as sleep:
            records = mod.fetch_all()
        self.assertIn("0050", records)
        self.assertEqual(records["0050"]["nav"], 100.5)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_temporary_http_error_then_success(self):
        with patch.object(mod.requests, "get", side_effect=[response(503), response()]) as get, \
             patch.object(mod.time, "sleep") as sleep:
            records = mod.fetch_all()
        self.assertIn("0050", records)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_connection_errors_exhaust_retries_without_data(self):
        with patch.object(
            mod.requests, "get",
            side_effect=mod.requests.exceptions.ConnectionError("reset"),
        ) as get, patch.object(mod.time, "sleep") as sleep:
            records = mod.fetch_all()
        self.assertEqual(records, {})
        self.assertEqual(get.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])

    def test_non_retryable_http_error_fails_immediately(self):
        with patch.object(mod.requests, "get", return_value=response(403)) as get, \
             patch.object(mod.time, "sleep") as sleep:
            records = mod.fetch_all()
        self.assertEqual(records, {})
        get.assert_called_once()
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Regression tests for partial upstream failure in market extras."""
import importlib.util
import json
import os
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "fetch_market_extras", os.path.join("skills", "data", "fetch_market_extras.py")
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MarketExtrasFailureTests(unittest.TestCase):
    def test_failed_margin_endpoint_preserves_last_good_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_out = MODULE.OUT
            MODULE.OUT = os.path.join(tmp, "market-extras.json")
            previous = {
                "meta": {"counts": {"revenue": 1, "margin": 2, "profitability": 1, "eps_official": 1}},
                "revenue": {"2330": {"ym": "2026-11"}},
                "margin": {"2330": {"fin_bal": 12345}},
                "profitability": {"2330": {"period": "2026Q3"}},
                "eps_official": {"2330": {"period": "2026Q3"}},
                "halts": {}, "holidays": [],
            }
            with open(MODULE.OUT, "w", encoding="utf-8") as fp:
                json.dump(previous, fp)

            responses = {
                MODULE.TWSE_REVENUE: [{"公司代號": "2330", "資料年月": "11511"}],
                MODULE.TWSE_MARGIN: None,
                MODULE.TWSE_PROFIT: [{"公司代號": "2330"}],
                MODULE.TWSE_EPS: [{"公司代號": "2330"}],
                MODULE.TWSE_HALT: [],
                MODULE.TWSE_HOLIDAY: [],
            }

            try:
                with patch.object(MODULE, "http_json", side_effect=lambda url: responses[url]):
                    self.assertEqual(MODULE.main(), 0)
                with open(MODULE.OUT, encoding="utf-8") as fp:
                    actual = json.load(fp)
                self.assertEqual(actual["margin"], previous["margin"])
                self.assertEqual(actual["meta"]["failed"], ["margin"])
                self.assertEqual(actual["meta"]["counts"]["margin"], 1)
            finally:
                MODULE.OUT = old_out

    def test_successful_endpoint_regressing_to_empty_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_out = MODULE.OUT
            MODULE.OUT = os.path.join(tmp, "market-extras.json")
            previous = {
                "meta": {"counts": {"revenue": 1, "margin": 1, "profitability": 0, "eps_official": 0}},
                "revenue": {"2330": {}}, "margin": {"2330": {}},
                "profitability": {}, "eps_official": {}, "halts": {}, "holidays": [],
            }
            with open(MODULE.OUT, "w", encoding="utf-8") as fp:
                json.dump(previous, fp)
            responses = {
                MODULE.TWSE_REVENUE: [],
                MODULE.TWSE_MARGIN: [{"股票代號": "2330"}],
                MODULE.TWSE_PROFIT: [], MODULE.TWSE_EPS: [],
                MODULE.TWSE_HALT: [], MODULE.TWSE_HOLIDAY: [],
            }
            try:
                with patch.object(MODULE, "http_json", side_effect=lambda url: responses[url]):
                    self.assertEqual(MODULE.main(), 2)
                with open(MODULE.OUT, encoding="utf-8") as fp:
                    actual = json.load(fp)
                self.assertEqual(actual["revenue"], previous["revenue"])
            finally:
                MODULE.OUT = old_out


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""ETF 個別費率規則與邊際累進計算測試。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from etf_fee_rules import calculate_effective_fee, compute_fee_fields


class TieredFeeTests(unittest.TestCase):
    def test_0050_cumulative_rate_at_current_aum(self):
        # 試算規模 24,361.001 億元；每級距分別計算後除以基金總規模。
        fields = compute_fee_fields("0050", 24361.001, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.068472)
        self.assertEqual(fields["custody_fee"], 0.027052)
        self.assertEqual(fields["total_fee"], 0.095524)
        self.assertEqual(fields["fee_type"], "tiered")
        self.assertIs(fields["fee_verified"], True)
        self.assertEqual(fields["fee_calculation_basis_aum_100m"], 24361.001)

    def test_0050_thresholds_are_marginal(self):
        mgmt = compute_fee_fields("0050", 1000)["management_fee"]
        self.assertEqual(mgmt, 0.15)
        mgmt_above = compute_fee_fields("0050", 5000)["management_fee"]
        self.assertEqual(mgmt_above, 0.11)
        mgmt_10000 = compute_fee_fields("0050", 10000)["management_fee"]
        self.assertEqual(mgmt_10000, 0.095)

    def test_009808_official_tiered_rule(self):
        fields = compute_fee_fields("009808", 10, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.15)
        self.assertEqual(fields["custody_fee"], 0.035)
        self.assertEqual(fields["total_fee"], 0.185)
        self.assertEqual(fields["fee_type"], "tiered")
        self.assertIs(fields["fee_verified"], True)

    def test_00878_and_00919_official_fee_rules(self):
        a = compute_fee_fields("00878", 3000, "2026-12-03")
        self.assertEqual(a["management_fee"], 0.250833)
        self.assertEqual(a["custody_fee"], 0.03)
        self.assertEqual(a["total_fee"], 0.280833)
        self.assertEqual(a["fee_type"], "tiered")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("00919", 6000, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.3)
        self.assertEqual(b["custody_fee"], 0.035)
        self.assertEqual(b["total_fee"], 0.335)
        self.assertEqual(b["fee_type"], "fixed")
        self.assertIs(b["fee_verified"], True)

    def test_0056_and_00713_yuanta_tiered_fees(self):
        a = compute_fee_fields("0056", 7550, "2026-12-03")
        self.assertEqual(a["management_fee"], 0.302384)
        self.assertEqual(a["custody_fee"], 0.035)
        self.assertEqual(a["total_fee"], 0.337384)
        self.assertEqual(a["fee_type"], "tiered")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("00713", 1003.38, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.304485)
        self.assertEqual(b["custody_fee"], 0.035)
        self.assertEqual(b["total_fee"], 0.339485)
        self.assertEqual(b["fee_type"], "tiered")
        self.assertIs(b["fee_verified"], True)

    def test_006204_sinopac_fixed_fees(self):
        fields = compute_fee_fields("006204", 3, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.32)
        self.assertEqual(fields["custody_fee"], 0.035)
        self.assertEqual(fields["total_fee"], 0.355)
        self.assertEqual(fields["fee_type"], "fixed")
        self.assertIs(fields["fee_verified"], True)

    def test_00401a_and_009818_fixed_fees(self):
        a = compute_fee_fields("00401A", 43, "2026-12-03")
        self.assertEqual(a["management_fee"], 0.6)
        self.assertEqual(a["custody_fee"], 0.045)
        self.assertEqual(a["total_fee"], 0.645)
        self.assertEqual(a["fee_type"], "fixed")
        self.assertIs(a["fee_verified"], True)

        b = compute_fee_fields("009818", 8, "2026-12-03")
        self.assertEqual(b["management_fee"], 0.3)
        self.assertEqual(b["custody_fee"], 0.17)
        self.assertEqual(b["total_fee"], 0.47)

    def test_00982t_unknown_custody_fee_remains_null(self):
        fields = compute_fee_fields("00982T", 2, "2026-12-03")
        self.assertEqual(fields["management_fee"], 0.8)
        self.assertIsNone(fields["custody_fee"])
        self.assertIsNone(fields["total_fee"])

    def test_new_official_fixed_fee_rules(self):
        expected = {
            "00419A": (0.80, 0.04, 0.84),
            "00420A": (0.99, 0.15, 1.14),
            "009833": (0.60, 0.15, 0.75),
        }
        for sym, values in expected.items():
            fields = compute_fee_fields(sym, 5, "2026-12-03")
            self.assertEqual(
                (fields["management_fee"], fields["custody_fee"], fields["total_fee"]),
                values)
            self.assertIs(fields["fee_verified"], True)
            self.assertTrue(fields["fee_source_url"].startswith("https://"))

    def test_blackrock_aum_threshold_is_not_marginal_cumulative(self):
        for sym in ("009834", "009835"):
            small = compute_fee_fields(sym, 5, "2026-12-03")
            self.assertEqual(
                (small["management_fee"], small["custody_fee"], small["total_fee"]),
                (0.78, 0.12, 0.90))
            self.assertEqual(small["management_fee_method"], "aum_threshold")
            self.assertEqual(small["custody_fee_method"], "aum_threshold")
            large = compute_fee_fields(sym, 150, "2026-12-03")
            self.assertEqual(
                (large["management_fee"], large["custody_fee"], large["total_fee"]),
                (0.68, 0.10, 0.78))

        self.assertEqual(compute_fee_fields("009834", 100)["management_fee"], 0.78)
        self.assertEqual(compute_fee_fields("009834", 100.001)["management_fee"], 0.68)

    def test_unknown_etf_does_not_inherit_0050_rule(self):
        fields = compute_fee_fields("99999", 24361.001)
        self.assertIsNone(fields["management_fee"])
        self.assertIsNone(fields["custody_fee"])
        self.assertIsNone(fields["total_fee"])
        self.assertEqual(fields.get("fee_type", "unknown"), "unknown")
        self.assertIsNone(fields.get("fee_tiers"))

    def test_missing_or_invalid_aum_stays_null(self):
        for aum in (None, 0, -1, "not-a-number"):
            fields = compute_fee_fields("0050", aum)
            self.assertIsNone(fields["management_fee"])
            self.assertIsNone(fields["custody_fee"])
            self.assertIsNone(fields["total_fee"])

    def test_empty_tiers_stay_null(self):
        self.assertIsNone(calculate_effective_fee(1000, []))


if __name__ == "__main__":
    unittest.main()

"""skills/data/valuation_history.py：配股與減資的還原、年度彙總。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data"))
import valuation_history as vh  # noqa: E402


class Bands(unittest.TestCase):
    def test_prices_eps_dividends_use_current_share_basis(self):
        samples = {"2025-01-02": {"1111": [100.0, 10.0, 2.0, 4.0]}, "2025-07-01": {"1111": [50.0, 80.0, 2.0, 4.0]}}
        events = {2025: {"cash": [["1111", "2025-03-01", 4.0]], "factor": [["1111", "2025-06-01", 0.5]]}}
        year, price, pe, pb, eps, div = vh.bands(samples, events, {2025})["1111"][0]
        self.assertEqual(price, [50.0, 50.0, 50.0])
        self.assertEqual(pe, [10.0, 10.0, 10.0])  # 超出 5–60 的本益比不計
        self.assertEqual(pb, [2.0, 2.0, 2.0])
        self.assertEqual(eps, round((5 + 50 / 80) / 2, 2))
        self.assertEqual(div, 2.0)

    def test_mixed_rights_split_into_cash_and_factor(self):
        samples = {"2025-07-01": {"1111": [80.0, 10.0, 1.0, 5.0]}}  # 殖利率 5% × 80 = 4 元
        events = {2025: {"cash": [], "factor": [], "mixed": [["1111", "2025-06-01", 104.0, 80.0]]}}
        cash, factor = vh.split_mixed(samples, events)
        self.assertEqual(cash, [["1111", "2025-06-01", 4.0]])
        self.assertEqual(factor, [["1111", "2025-06-01", 0.8]])

    def test_dates_and_numbers(self):
        self.assertEqual(vh.roc_date("113年01月04日"), "2024-01-04")
        self.assertEqual(vh.roc_date("109/08/17"), "2020-08-17")
        self.assertEqual(vh.number("7.5 元／股"), 7.5)
        self.assertIsNone(vh.number("-"))


if __name__ == "__main__":
    unittest.main()

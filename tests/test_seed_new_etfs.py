import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import fetch_etf_meta as meta  # noqa: E402
import seed_new_etfs as seed  # noqa: E402


def fund(sym, listed="1151223"):
    return {"基金代號": sym, "基金簡稱": "測試" + sym, "上市日期": listed, "標的指數/追蹤指數名稱": "", "保管機構": "台灣企銀"}


class SeedNewEtfTests(unittest.TestCase):
    def test_only_traded_unknown_and_not_delisted(self):
        funds = [fund("009836"), fund("0050"), fund("0054"), fund("00999"), fund("00998", "")]
        stocks = [{"sym": s} for s in ("009836", "0050", "00999", "00998")]
        out = seed.new_entries(funds, stocks, [{"sym": "0050"}], {"00999"})
        self.assertEqual([e["sym"] for e in out], ["009836"])
        self.assertEqual(out[0]["listing_date"], "2026-12-23")
        self.assertIsNone(out[0]["net_assets_100m"])
        self.assertNotIn("beneficiaries", out[0])
        self.assertNotIn("tracking_index", out[0])

    def test_seeded_entry_survives_until_screener_lists_it(self):
        prev = [{"sym": "009836", "market": "TWSE", "seeded_from": seed.SEED_MARK}]
        kept, preserved = meta.build_etfs([{"sym": "0050"}], [], prev)
        self.assertEqual(preserved, ["009836"])
        self.assertEqual(kept[-1]["seeded_from"], seed.SEED_MARK)
        listed, preserved = meta.build_etfs([{"sym": "009836"}], [], prev)
        self.assertEqual(preserved, [])
        self.assertEqual(len(listed), 1)


if __name__ == "__main__":
    unittest.main()

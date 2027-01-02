"""舊總表由新檔產生（materialize_sources）：缺檔才寫、美股 ETF 由月檔與基本資料組回。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "data"))
import market_months  # noqa: E402


class ReadUsEtfs(unittest.TestCase):
    def test_rows_come_from_info_and_latest_month(self):
        files = {
            "us-etf/us-etf-info.json": {"meta": {"fetched_at": "x"}, "items": [{"sym": "SPY"}]},
            market_months.month_path("us-etf", "market", "2026-12"): {"market_data": [
                {"symbol": "SPY", "date": "2026-12-30", "close": 1.0}, {"symbol": "SPY", "date": "2026-12-31", "close": 2.0}]},
        }

        def load(rel):
            if rel not in files:
                raise FileNotFoundError(rel)
            return json.loads(json.dumps(files[rel]))

        doc = market_months.read_us_etfs(load, "2027-01")
        self.assertEqual((doc["etfs"][0]["price"], doc["meta"]["trade_date"]), (2.0, "2026-12-31"))
        self.assertEqual(market_months.read_us_etfs(lambda rel: load("missing"), "2027-01"), {})

    def test_materialize_keeps_existing_files(self):
        import materialize_sources
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "data", "us"))
            for rel in ("stocks.json", "us/us-stocks.json", "us/us-etfs.json"):
                with open(os.path.join(root, "data", rel), "w", encoding="utf-8") as f:
                    f.write("{}")
            self.assertEqual(materialize_sources.materialize(root), [])


if __name__ == "__main__":
    unittest.main()

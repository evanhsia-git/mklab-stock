import datetime as dt
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data"))
import update_market_holidays as u  # noqa: E402

TODAY = dt.date(2027, 12, 1)
# 2028 年平日：1/3 起連續 10 個週一
TW_DAYS = [(dt.date(2028, 1, 3) + dt.timedelta(weeks=i)).isoformat() for i in range(10)]


def twse(url):
    year = url.split("date=")[1][:4]
    rows = [[d, "節日", ""] for d in TW_DAYS if d.startswith(year)]
    if rows:
        rows += [["2028-01-04", "國曆新年開始交易日", ""], ["2028-01-08", "週六節日", ""]]
    return json.dumps({"stat": "ok", "data": rows})


NYSE = """<table><tr><th>Holiday</th><th>2028</th></tr>
<tr><td>New Year's Day</td><td>&mdash;<sup>2</sup></td></tr>
<tr><td>Juneteenth</td><td>(Juneteenth observed) Monday, June 19<sup>4</sup></td></tr>
<tr><td>Independence Day</td><td>Tuesday, July 5</td></tr></table>"""


class HolidayTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(u.parse_twse(json.loads(twse("date=20280101")), 2028), set(TW_DAYS))
        self.assertEqual(u.parse_nyse(NYSE), {2028: {"2028-06-19"}})

    def test_adds_only_and_keeps_manual_days(self):
        doc = {"tw": {"holidays": ["2027-01-01", "2027-07-21"]}, "us": {"holidays": ["2027-01-01"]}}
        added = u.update(doc, TODAY, lambda url: twse(url) if "twse" in url else NYSE)
        self.assertEqual(added, {"tw": TW_DAYS})  # NYSE 只有 1 天，不合理，不採用
        self.assertIn("2027-07-21", doc["tw"]["holidays"])
        self.assertEqual(u.missing_next_year(doc, TODAY), ["us"])

    def test_failure_keeps_data(self):
        doc = {"tw": {"holidays": ["2027-01-01"]}, "us": {"holidays": ["2027-01-01"]}}
        self.assertEqual(u.update(doc, TODAY, lambda url: "<html>blocked</html>"), {})
        self.assertEqual(doc["tw"]["holidays"], ["2027-01-01"])

    def test_output_round_trip(self):
        doc = {"tw": {"holidays": TW_DAYS}, "us": {"holidays": []}}
        self.assertEqual(json.loads(u.dumps(doc)), doc)


if __name__ == "__main__":
    unittest.main()

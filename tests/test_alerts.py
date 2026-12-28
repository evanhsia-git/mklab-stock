"""自選股示警（scripts/alerts.py）的測試：不連網、不寄信。"""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import alerts  # noqa: E402

TODAY = dt.date(2026, 1, 9)


def rules_text(price):
    return json.dumps({"v": 1, "salt": "s", "price": price})


class AlertsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "data" / "kline").mkdir(parents=True)

    def bars(self, *rows):
        # (日, 高, 低, 收)
        doc = {"rows": [[f"2026-01-{d:02d}", c, h, l, c] for d, h, l, c in rows]}
        (self.root / "data" / "kline" / "2330.json").write_text(json.dumps(doc))

    def eval(self, price, state):
        rules = alerts.parse_rules(rules_text(price))
        return alerts.evaluate(rules, state, root=self.root, today=TODAY)

    def test_notifies_once_then_again_after_leaving(self):
        price = {"2330": {"target": 100, "stop": None}}
        self.bars((5, 101, 90, 95))
        lines, state = self.eval(price, {})
        self.assertEqual(len(lines), 1)
        self.assertIn("達目標價 100", lines[0])
        self.assertEqual(self.eval(price, state)[0], [])          # 同一天重跑
        self.bars((5, 101, 90, 95), (6, 105, 99, 104))
        lines, state = self.eval(price, state)                    # 仍在條件內
        self.assertEqual(lines, [])
        self.bars((5, 101, 90, 95), (6, 105, 99, 104), (7, 99, 90, 92), (8, 100, 95, 99))
        self.assertEqual(len(self.eval(price, state)[0]), 1)      # 離開後再達到（含漏跑補看）

    def test_stop_uses_low_and_ignores_unreached(self):
        self.bars((8, 110, 89, 100))
        lines, _ = self.eval({"2330": {"target": 120, "stop": 90}}, {})
        self.assertEqual(len(lines), 1)
        self.assertIn("觸停損價 90", lines[0])

    def test_stale_or_missing_data_is_skipped(self):
        self.bars((1, 200, 1, 100))
        rules = alerts.parse_rules(rules_text({"2330": {"target": 100}, "9999": {"target": 1}}))
        self.assertEqual(alerts.evaluate(rules, {}, root=self.root, today=dt.date(2026, 3, 1))[0], [])

    def test_bad_rules_rejected(self):
        for text in ("x", "[]", '{"v":2}', rules_text({"../x": {"target": 1}}),
                     rules_text({"2330": {"target": -1}}), rules_text({"2330": {"target": "9"}})):
            with self.assertRaises(alerts.RulesError, msg=text):
                alerts.parse_rules(text)

    def test_log_never_shows_rules_and_state_has_no_symbols(self):
        self.bars((8, 101, 90, 95))
        state = self.root / "state.json"
        env = {"ALERT_RULES": rules_text({"2330": {"target": 100}})}
        out = io.StringIO()
        real = alerts.evaluate_all
        with mock.patch.object(alerts, "deliver", return_value={"telegram": "SENT"}), \
                mock.patch.object(alerts, "evaluate_all", lambda r, s, root: real(r, s, root=root, today=TODAY)), \
                redirect_stdout(out):
            alerts.run(["--state", str(state)], env=env, root=self.root)
        self.assertNotIn("2330", out.getvalue())
        self.assertNotIn("2330", state.read_text())

    def test_failed_delivery_keeps_state_for_retry(self):
        state = self.root / "state.json"
        with mock.patch.object(alerts, "evaluate_all", return_value=(["x"], {"k": 1})), \
                mock.patch.object(alerts, "deliver", return_value={"telegram": "FAILED", "email": "SKIPPED"}), \
                redirect_stdout(io.StringIO()):
            code = alerts.run(["--state", str(state)], env={"ALERT_RULES": rules_text({})}, root=self.root)
        self.assertEqual(code, 0)
        self.assertFalse(state.exists())

    def test_unset_rules_is_silent(self):
        with mock.patch.object(alerts, "deliver") as deliver, redirect_stdout(io.StringIO()):
            self.assertEqual(alerts.run([], env={}), 0)
        deliver.assert_not_called()

    def test_strategy_signal_uses_site_javascript(self):
        # 均線交叉：前幾日下跌、最後一日急漲，2 日線由下往上穿越 3 日線
        closes = [10, 9, 8, 7, 6, 12]
        self.bars(*[(d + 1, c, c, c) for d, c in enumerate(closes)])
        text = json.dumps({"v": 1, "salt": "s", "strategy": [{"sym": "2330", "key": "ma", "params": {"fast": 2, "slow": 3}},
                                                             {"sym": "2330", "key": "dip", "params": {}}],
                           "daily": {"strategy": True}})
        rules = alerts.parse_rules(text)
        lines, state = alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)
        self.assertIn("買進訊號：均線交叉（2／3）", lines[0])
        self.assertIn("每日策略結果・台股（2026-01-06）", lines[1])
        self.assertEqual(alerts.evaluate_all(rules, state, root=self.root, today=TODAY)[0], [])

    def test_screen_reports_only_new_members(self):
        def stocks(date, rows):
            doc = {"stocks": [{"sym": s, "pe": pe, "price_asof": date} for s, pe in rows]}
            (self.root / "data" / "stocks.json").write_text(json.dumps(doc))
        f = {"pe": 12, "pb": 20, "div": 0, "roe": 0, "roa": 0, "rsi": 0, "chg": -10, "cap": 0, "ma": "any", "ind": "any"}
        rules = alerts.parse_rules(json.dumps({"v": 1, "salt": "s", "screen": [{"name": "PE≤12", "f": f}]}))
        stocks("2026-01-07", [("1101", 10), ("2330", 20)])
        lines, state = alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)
        self.assertIn("目前符合 1 檔", lines[0])
        self.assertNotIn("1101", json.dumps(state))
        stocks("2026-01-08", [("1101", 10), ("2330", 11)])
        lines, _ = alerts.evaluate_all(rules, state, root=self.root, today=TODAY)
        self.assertIn("新符合 1 檔", lines[0])
        self.assertIn("2330", lines[0])
        self.assertNotIn("1101", lines[0])

    def test_watch_only_screen_reports_leaving(self):
        def stocks(date, rows):
            doc = {"stocks": [{"sym": s, "pe": pe, "price_asof": date} for s, pe in rows]}
            (self.root / "data" / "stocks.json").write_text(json.dumps(doc))
        f = {"pe": 12, "pb": 20, "div": 0, "roe": 0, "roa": 0, "rsi": 0, "chg": -10, "cap": 0, "ma": "any", "ind": "any"}
        rules = alerts.parse_rules(json.dumps({"v": 1, "salt": "s", "watch": ["2330"],
                                               "screen": [{"name": "PE≤12", "f": f, "scope": "watch"}]}))
        stocks("2026-01-07", [("1101", 10), ("2330", 10)])
        lines, state = alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)
        self.assertIn("（自選股）目前符合 1 檔", lines[0])
        self.assertNotIn("1101", lines[0])
        stocks("2026-01-08", [("1101", 10), ("2330", 30)])
        lines, _ = alerts.evaluate_all(rules, state, root=self.root, today=TODAY)
        self.assertEqual(len(lines), 1)
        self.assertIn("不再符合 1 檔", lines[0])

    def test_risk_holding_and_digest(self):
        rows = [(d, 100, 100, 100) for d in range(1, 8)] + [(8, 100, 80, 80)]
        self.bars(*rows)
        text = json.dumps({"v": 1, "salt": "s", "watch": ["2330"], "holdings": [{"sym": "2330", "cost": 100}],
                           "daily": {"risk": True, "watch": True}})
        rules = alerts.parse_rules(text)
        lines, state = alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)
        body = "\n".join(lines)
        for expected in ("單日大跌 -20.0%", "虧損 20.0%", "高點回落 20.0%", "關注清單摘要・台股（2026-01-08）"):
            self.assertIn(expected, body)
        self.assertNotIn("2330", json.dumps(state))
        self.assertEqual(alerts.evaluate_all(rules, state, root=self.root, today=TODAY)[0], [])

    def test_etf_changes_only_compare_same_source(self):
        folder = self.root / "data" / "tw-etf" / "holdings"
        folder.mkdir(parents=True)

        def write(src_new):
            cols = ["etf_symbol", "report_date", "holding_symbol", "holding_name", "weight_pct", "shares"]
            data = [["0050", "2026-01-07", "2330", "台積電", 50, 1], ["0050", "2026-01-07", "2317", "鴻海", 5, 1],
                    ["0050", "2026-01-08", "2330", "台積電", 52, 1], ["0050", "2026-01-08", "2454", "聯發科", 5, 1]]
            meta = {"sources": {"0050": {"2026-01-07": "A", "2026-01-08": src_new}}}
            (folder / "tw-etf-holdings-2026-01.json").write_text(json.dumps({"meta": meta, "columns": cols, "holdings": data}))
        rules = alerts.parse_rules(json.dumps({"v": 1, "salt": "s", "watch": ["0050"], "daily": {"etf": True}}))
        write("A")
        body = alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)[0][0]
        for expected in ("新增：聯發科", "剔除：鴻海", "權重變動：台積電 50%→52%"):
            self.assertIn(expected, body)
        write("B")
        self.assertEqual(alerts.evaluate_all(rules, {}, root=self.root, today=TODAY)[0], [])

    def test_email(self):
        smtp = mock.MagicMock()
        self.assertEqual(alerts.send_email("t", "b", {}, smtp), "SKIPPED")
        env = {"ALERT_EMAIL_USER": "a@example.com", "ALERT_EMAIL_PASSWORD": "ab cd"}
        self.assertEqual(alerts.send_email("t", "b", env, smtp), "SENT")
        server = smtp.return_value.__enter__.return_value
        server.login.assert_called_once_with("a@example.com", "abcd")
        smtp.side_effect = OSError("a@example.com")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(alerts.send_email("t", "b", env, smtp), "FAILED")
        self.assertNotIn("example.com", out.getvalue())


if __name__ == "__main__":
    unittest.main()

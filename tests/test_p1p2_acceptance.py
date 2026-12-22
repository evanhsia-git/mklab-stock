#!/usr/bin/env python3
"""P1 Global Market／P2 International Market 收尾驗收回歸測試（不連網、不寫正式 data/）。

重點：用正式的 data/indices-config.json 跑 run_indices()。先前的測試都自備帶有 market 的設定，
因此沒發現正式設定的標的沒有 market 欄位，P2 月檔其實從未被排程寫入。
"""
import datetime as dt
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "skills", "data"))
import fetch_data  # noqa: E402
import fetch_global_history as gh  # noqa: E402
import v2_2_shared_writer as shared_writer  # noqa: E402

_spec = importlib.util.spec_from_file_location("qa_gate_p1p2", os.path.join(REPO, "skills", "qa-gate", "qa_gate.py"))
qa = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = qa
_spec.loader.exec_module(qa)


TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
LAST_BDAY = pd.bdate_range(end=TODAY, periods=1)[0]


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _load(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return json.load(f)


class RunIndicesWithRealConfig(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="p1p2_")
        self.addCleanup(shutil.rmtree, self.out)
        shutil.copy(os.path.join(REPO, "data", "indices-config.json"), self.out)

    def _run(self, closes_for):
        class Ticker:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, auto_adjust=True):
                closes = closes_for(self.sym)
                return pd.DataFrame({"Close": closes}, index=pd.bdate_range(end=TODAY, periods=len(closes)))

        sector = {n: {"close": 1.0, "prev_close": 1.0, "chg_pct": 0.0, "chg_20d": 0.0,
                      "as_of": TODAY.isoformat(), "source": "TWSE MI_INDEX type=IND"} for n in ("電子工業類指數", "金融保險類指數")}
        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=Ticker)}), \
                mock.patch.object(fetch_data, "OUT", self.out), \
                mock.patch.object(shared_writer, "OUT", self.out), \
                mock.patch.object(fetch_data, "_fetch_twse_taiex_close", return_value=None), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history", return_value=sector):
            fetch_data.run_indices()

    def _intl(self, kind):
        return os.path.join(self.out, "international-market", f"international-{kind}-{LAST_BDAY:%Y-%m}.json")

    def test_scheduled_writer_produces_international_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        idx, etf = _load(self._intl("indices")), _load(self._intl("etfs"))
        self.assertEqual(len({r["code"] for r in idx["indices"]}), 13)
        self.assertEqual({r["market"] for r in idx["indices"]}, {"CN", "HK", "JP", "KR", "EU"})
        self.assertEqual(len({r["code"] for r in etf["etfs"]}), 9)
        self.assertEqual({r["market"] for r in etf["etfs"]}, {"CN", "HK", "JP", "EU"})
        # 領域邊界：台、美標的不得混入 P2
        codes = {r["code"] for r in idx["indices"] + etf["etfs"]}
        self.assertFalse(codes & {"^TWII", "^GSPC", "SPY", "0050.TW"})

    def test_excluded_source_dates_are_left_blank_without_fake_jump(self):
        """1306.T 分割當週 Yahoo 重複還原：設定列出的日期不入庫，前後日漲跌幅直接銜接。"""
        path = os.path.join(self.out, "indices-config.json")
        cfg = _load(path)
        item = next(e for m in cfg["markets"] for e in m.get("etfs", []) if e["yf"] == "1306.T")
        self.assertEqual(item["excluded_dates"], ["2026-03-30", "2026-03-31"])
        bad = [d.date().isoformat() for d in pd.bdate_range(end=TODAY, periods=4)[1:3]]
        item["excluded_dates"] = bad
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        self._run(lambda sym: [380.0] * 27 + [38.0, 37.0, 383.8] if sym == "1306.T" else [100.0 + i for i in range(30)])
        month = _load(self._intl("etfs"))["etfs"]
        rows = [r for r in month if r["code"] == "1306.T"]
        self.assertFalse({r["as_of"] for r in rows} & set(bad))
        self.assertEqual((rows[-1]["close"], rows[-1]["prev_close"], rows[-1]["chg_pct"]), (383.8, 380.0, 1.0))

    def test_fallback_symbol_is_recorded_and_code_is_stable(self):
        self._run(lambda sym: [] if sym == "^HSCEI" else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "^HSCEI")
        self.assertEqual(row["source_symbol"], "^HSCE")

    def test_total_failure_keeps_last_good_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        before = {k: _bytes(self._intl(k)) for k in ("indices", "etfs")}
        self._run(lambda sym: [])
        self.assertEqual(before, {k: _bytes(self._intl(k)) for k in ("indices", "etfs")})

    def test_single_close_is_not_reported_as_zero_change(self):
        self._run(lambda sym: [100.0] if sym in ("000300.SS", "BTC-USD") else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "000300.SS")
        self.assertEqual((row["close"], row["prev_close"], row["chg_pct"]), (100.0, None, None))
        month = f"{LAST_BDAY:%Y-%m}"
        gm = _load(self.out, "global-market", f"global-market-indices-{month}.json")
        self.assertIn("000300.SS", {r["yf"] for r in gm["indices"]})
        self.assertIn("btc", _load(self.out, "global-market", f"global-market-alternatives-{month}.json")["alternatives"])


class GlobalHistoryLegacyNaN(unittest.TestCase):
    def test_existing_nan_row_does_not_block_new_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "h.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"month":"2026-12","rows":[{"date":"2026-12-14",'
                        '"close":{"^KS11":{"name":"K","close":NaN},"^HSI":{"name":"H","close":5.0}},"missing":[]}]}')
            gh.upsert(path, "2026-12-21", {"^KS11": {"name": "K", "close": 1.0}}, [], "t")
            old, new = _load(path)["rows"]
            self.assertIsNone(old["close"]["^KS11"]["close"])
            self.assertEqual(old["close"]["^HSI"]["close"], 5.0)
            self.assertEqual(old["missing"], ["^KS11"])
            self.assertEqual(new["date"], "2026-12-21")

    def test_repository_files_are_strict_json(self):
        def reject(token):
            raise AssertionError(f"非標準 JSON 數值：{token}")
        folder = os.path.join(REPO, "data", "global-history-2026")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                json.load(f, parse_constant=reject)


class InternationalInfo(unittest.TestCase):
    def test_info_matches_config(self):
        markets = _load(REPO, "data", "indices-config.json")["markets"]
        for kind in ("indices", "etfs", "stocks"):
            expected = {i["yf"]: m["market"] for m in markets if m["market"] not in ("TW", "US") for i in m.get(kind, [])}
            doc = _load(REPO, "data", "international-market", f"international-{kind}-info.json")
            self.assertEqual({i["code"]: i["market"] for i in doc["items"]}, expected)
            self.assertEqual(doc["record_count"], len(doc["items"]))
            for item in doc["items"]:
                self.assertTrue(item["name"] and item["currency"] and item["timezone"], item["code"])


class QaGate(unittest.TestCase):
    def test_p1p2_error_is_not_masked_by_later_checks(self):
        real = qa._load_json_file

        def broken(path):
            doc = real(path)
            if "international-indices-" in path:
                doc["indices"] = []
            return doc
        with mock.patch.object(qa, "checks", []), mock.patch.object(qa, "executed_names", set()), \
                mock.patch.object(qa, "_load_json_file", side_effect=broken):
            qa._sec_p1p2_monthly_files()
            qa._sec_tw_etf_us_stock_monthly_files()
            self.assertEqual(qa.checks[0].status, "ERROR")


if __name__ == "__main__":
    unittest.main()

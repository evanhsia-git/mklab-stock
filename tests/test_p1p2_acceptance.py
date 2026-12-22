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

            def history(self, period=None, interval=None):
                closes = closes_for(self.sym)
                return pd.DataFrame({"Close": closes}, index=pd.bdate_range("2026-09-01", periods=len(closes)))

        sector = {n: {"close": 1.0, "prev_close": 1.0, "chg_pct": 0.0, "chg_20d": 0.0,
                      "as_of": "2026-12-21", "source": "TWSE"} for n in ("電子工業類指數", "金融保險類指數")}
        with mock.patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=Ticker)}), \
                mock.patch.object(fetch_data, "OUT", self.out), \
                mock.patch.object(shared_writer, "OUT", self.out), \
                mock.patch.object(fetch_data, "_fetch_twse_taiex_close", return_value=None), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history", return_value=sector):
            fetch_data.run_indices()

    def _intl(self, kind):
        month = dt.datetime.now(fetch_data.dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m")
        return os.path.join(self.out, "international-market", f"international-{kind}-{month}.json")

    def test_scheduled_writer_produces_international_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        idx, etf = _load(self._intl("indices")), _load(self._intl("etfs"))
        self.assertEqual(len(idx["indices"]), 14)
        self.assertEqual({r["market"] for r in idx["indices"]}, {"CN", "HK", "JP", "KR", "EU"})
        self.assertEqual(len(etf["etfs"]), 8)
        self.assertEqual({r["market"] for r in etf["etfs"]}, {"CN", "HK", "JP", "EU"})
        # 領域邊界：台、美標的不得混入 P2
        codes = {r["code"] for r in idx["indices"] + etf["etfs"]}
        self.assertFalse(codes & {"^TWII", "^GSPC", "SPY", "0050.TW"})

    def test_fallback_symbol_is_recorded_and_code_is_stable(self):
        self._run(lambda sym: [] if sym == "^HSCEI" else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "^HSCEI")
        self.assertEqual((row["source_symbol"], row["data_quality"]), ("^HSCE", "valid"))

    def test_total_failure_keeps_last_good_files(self):
        self._run(lambda sym: [100.0 + i for i in range(30)])
        before = {k: _bytes(self._intl(k)) for k in ("indices", "etfs")}
        self._run(lambda sym: [])
        self.assertEqual(before, {k: _bytes(self._intl(k)) for k in ("indices", "etfs")})

    def test_single_close_is_not_reported_as_zero_change(self):
        self._run(lambda sym: [100.0] if sym in ("000300.SS", "BTC-USD") else [100.0 + i for i in range(30)])
        row = next(r for r in _load(self._intl("indices"))["indices"] if r["code"] == "000300.SS")
        self.assertEqual((row["close"], row["prev_close"], row["chg_pct"]), (100.0, None, None))
        month = self._intl("x")[-12:-5]
        gm = _load(self.out, "global-market", f"global-market-indices-{month}.json")
        self.assertIn("000300.SS", {r["yf"] for r in gm["indices"]})
        self.assertIn("btc", _load(self.out, "global-market", f"global-market-macro-{month}.json")["macro"])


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
        for kind in ("indices", "etfs"):
            expected = {i["yf"]: m["market"] for m in markets if m["market"] not in ("TW", "US") for i in m[kind]}
            doc = _load(REPO, "data", "international-market", f"international-{kind}-info.json")
            self.assertEqual({i["code"]: i["market"] for i in doc["items"]}, expected)
            self.assertEqual(doc["record_count"], len(doc["items"]))
            for item in doc["items"]:
                self.assertTrue(item["name"] and item["currency"] and item["timezone"], item["code"])


class QaGate(unittest.TestCase):
    TZ = dt.timezone(dt.timedelta(hours=8))

    def _month(self, day, files=()):
        with mock.patch.object(qa.os.path, "isfile", side_effect=lambda p: os.path.basename(p) in files):
            return qa._monthly_files_month(dt.datetime(2027, 1, day, 6, 30, tzinfo=self.TZ))

    def test_month_rollover_uses_previous_month_until_first_write(self):
        self.assertEqual(self._month(1), "2026-12")
        self.assertEqual(self._month(5), "2026-12")

    def test_rollover_grace_is_bounded(self):
        self.assertEqual(self._month(6), "2027-01")
        self.assertEqual(self._month(2, {"global-market-indices-2027-01.json"}), "2027-01")

    def test_p1p2_error_is_not_masked_by_later_checks(self):
        real = qa._load_json_file

        def broken(path):
            doc = real(path)
            if "international-indices-" in path:
                doc["indices"] = doc["indices"][:3]
            return doc
        with mock.patch.object(qa, "checks", []), mock.patch.object(qa, "executed_names", set()), \
                mock.patch.object(qa, "_monthly_files_month", return_value="2026-12"), \
                mock.patch.object(qa, "_load_json_file", side_effect=broken):
            qa._sec_p1p2_monthly_files()
            self.assertIn("ERROR", {c.status for c in qa.checks})


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""回歸測試：BlackRock 官方完整 holdings CSV 與 MoneyDJ 前十大部分持股。"""
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    import requests as _requests  # noqa: F401
except ImportError:
    class _SessionStub:
        def request(self, *args, **kwargs):
            raise AssertionError("測試不應發出網路請求")
    sys.modules["requests"] = types.SimpleNamespace(Session=_SessionStub, RequestException=Exception)

spec = importlib.util.spec_from_file_location(
    "fetch_etf_holdings_active_test", os.path.join(ROOT, "skills", "data", "fetch_etf_holdings_active.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)




class TestActiveMainFailurePropagation(unittest.TestCase):
    def _run_main(self, fail_symbols=()):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            hp = root / "data" / "etf-holdings.json"
            hp.write_text(json.dumps({"meta": {}, "holdings": {}}), encoding="utf-8")
            (root / "data" / "stocks.json").write_text('{"stocks":[]}', encoding="utf-8")
            (root / "data" / "etf-meta.json").write_text('{"etfs":[]}', encoding="utf-8")
            targets = [("00419A", "MONEYDJ_TOP10", "施羅德AI台股", "施羅德投信"),
                       ("00420A", "NOMURA", "野村亞洲科技", "野村投信")]
            def fake_fetch(sym, name):
                if sym in fail_symbols:
                    raise mod.AdapterError("fixture failure")
                return "2026-12-03", [["2330", "台積電", 60.0, 100]], {"n": 1}
            out = io.StringIO()
            with (
                patch.object(mod, "ROOT", root),
                patch.object(mod, "HOLDINGS_PATH", hp),
                patch.object(mod._dr, "select_etf_holding_targets", return_value=(targets, [])),
                patch.dict(mod.FETCHERS, {"MONEYDJ_TOP10": fake_fetch, "NOMURA": fake_fetch}),
                patch.object(mod.time, "sleep"),
                patch.object(sys, "argv", ["fetch_etf_holdings_active.py"]),
                patch("sys.stdout", out),
            ):
                rc = mod.main()
            line = next(x[len("RESULT_JSON="):] for x in out.getvalue().splitlines()
                        if x.startswith("RESULT_JSON="))
            return rc, json.loads(line), json.loads(hp.read_text(encoding="utf-8"))

    def test_partial_failure_is_nonzero_and_symbol_is_reported(self):
        rc, result, doc = self._run_main({"00419A"})
        self.assertEqual(rc, 1)
        self.assertEqual(result["failed_symbols"], ["00419A"])
        self.assertEqual(result["succeeded_symbols"], ["00420A"])
        self.assertIn("00420A", doc["holdings"])

    def test_all_success_is_zero_and_versioned(self):
        rc, result, _ = self._run_main()
        self.assertEqual(rc, 0)
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["failed_symbols"], [])


class _FakeExcelValues:
    def __init__(self, rows):
        self._rows = rows

    def tolist(self):
        return self._rows


class _FakeExcel:
    def __init__(self, rows):
        self.values = _FakeExcelValues(rows)

    def astype(self, _dtype):
        return self


class TestJPMorganExcelParser(unittest.TestCase):
    def _fetch(self, code, rows):
        fake_pandas = types.SimpleNamespace(
            read_excel=lambda *_args, **_kwargs: _FakeExcel(rows))
        response = types.SimpleNamespace(content=b"x" * 2500)
        with (
            patch.dict(sys.modules, {"pandas": fake_pandas}),
            patch.object(mod, "_get", return_value=response),
            patch.object(mod, "_backoff_days",
                         return_value=[types.SimpleNamespace(strftime=lambda _fmt: "2026-12-04")]),
            patch.object(mod, "isin_for", return_value="TW0000000000"),
        ):
            return mod.fetch_jpmorgan(code, "摩根 ETF 測試")

    def _rows(self, include_title_date=True):
        title = "基金資產 - 股票 (2026-11-30)" if include_title_date else "基金資產 - 股票"
        return [
            [title, "", "", ""],
            ["", "", "", ""],
            ["股票代碼", "股票名稱", "股數", "權重(%)"],
            ["2330", "台積電", "1,000", "4.41%"],
            ["2454", "聯發科", "2,000", "55.59"],
        ]

    def test_00989a_percent_weight_and_row_zero_date(self):
        asof, items, _ = self._fetch("00989A", self._rows())
        self.assertEqual(asof, "2026-11-30")
        self.assertEqual(items[0], ["2330", "台積電", 4.41, 1000])
        self.assertEqual(sum(item[2] for item in items), 60.0)

    def test_00401a_percent_weight_and_row_zero_date(self):
        asof, items, _ = self._fetch("00401A", self._rows())
        self.assertEqual(asof, "2026-11-30")
        self.assertEqual(items[0][2], 4.41)
        self.assertEqual(len(items), 2)

    def test_missing_sheet_date_fails_closed_instead_of_using_request_date(self):
        with self.assertRaisesRegex(mod.AdapterError, "缺少可驗證的資料日期"):
            self._fetch("00989A", self._rows(include_title_date=False))

    def test_invalid_sheet_date_fails_closed(self):
        rows = self._rows()
        rows[0][0] = "基金資產 - 股票 (2026-02-30)"
        with self.assertRaisesRegex(mod.AdapterError, "工作表日期格式無效"):
            self._fetch("00989A", rows)


class TestBlackRockOfficialCSV(unittest.TestCase):
    def test_full_csv_must_match_official_count_and_date(self):
        page = """<html><div>投資標的數</div><div>截至 2026年12月2日</div><div>2</div></html>"""
        # Asset Class 值依真實 CSV（GHA 取證 run #48712966149）：中文「指數股票型」＝
        # 頁面「投資標的數」同口徑；FX/現金行為非投資標的，會被排除
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares
AAA US,Alpha Corp,Materials,指數股票型,100,30.0,1000
BBB US,Beta Corp,Materials,指數股票型,80,25.0,2000
"""
        with patch.object(mod, "_get", side_effect=[
            types.SimpleNamespace(text=page, status_code=200),
            types.SimpleNamespace(text=csv_text, status_code=200),
        ]):
            asof, items, extra = mod.fetch_blackrock("009834", "貝萊德世界黃金")
        self.assertEqual(asof, "2026-12-02")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], ["AAA US", "Alpha Corp", 30.0, 1000])
        self.assertEqual(extra["n"], 2)
        self.assertIn("官方", extra["source_note"])

    def test_blackrock_count_mismatch_fails_closed(self):
        page = """<div>投資標的數 截至 2026年12月2日 3</div>"""
        # 指數股票型 2 檔＋FX 避險 1 行＝3 行——新口徑下 FX 不計入標的，
        # 證券 2 ≠ 頁面 3 → 仍必須 fail-closed（不得因口徑修正放寬檔數驗證）
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares
AAA US,Alpha Corp,Materials,指數股票型,100,30.0,1000
BBB US,Beta Corp,Materials,指數股票型,80,25.0,2000
FX01 USD,FX Forward,,FX,5,5.0,
"""
        with patch.object(mod, "_get", side_effect=[
            types.SimpleNamespace(text=page, status_code=200),
            types.SimpleNamespace(text=csv_text, status_code=200),
        ]):
            with self.assertRaises(mod.AdapterError):
                mod.fetch_blackrock("009835", "貝萊德世界礦業")


class TestMoneyDJTopTen(unittest.TestCase):
    def test_top_ten_keeps_unknown_total_count_null(self):
        rows = [
            ("奇鋐", "3017", 6.12, "6,000.00"),
            ("台光電", "2383", 5.84, "4,000.00"),
            ("欣興", "3037", 5.77, "21,000.00"),
            ("健策", "3653", 5.60, "3,000.00"),
            ("台燿", "6274", 4.92, "17,000.00"),
            ("台積電", "2330", 4.81, "6,000.00"),
            ("金像電", "2368", 4.52, "13,000.00"),
            ("聯發科", "2454", 4.39, "3,000.00"),
            ("創意", "3443", 4.33, "2,000.00"),
            ("信驊", "5274", 3.94, "1,000.00"),
        ]
        trs = "".join(
            f"<tr><td><a>{name}({code}.TW)</a></td><td>{weight}</td><td>{shares}</td></tr>"
            for name, code, weight, shares in rows)
        page = f"<div>資料日期：2026/12/01</div><table>{trs}</table>"
        with patch.object(mod, "_get", return_value=types.SimpleNamespace(
                text=page, status_code=200)):
            asof, items, extra = mod.fetch_moneydj_top10("00419A", "主動施羅德AI台股")
        self.assertEqual(asof, "2026-12-01")
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0], ["3017", "奇鋐", 6.12, 6000])
        self.assertIsNone(extra["n"])
        self.assertIn("前十大", extra["source_note"])


# ── 合併自 test_update_state_holdings.py（PR-4）──
us_spec = importlib.util.spec_from_file_location("update_state_test", os.path.join(ROOT, "scripts", "update_state.py"))
us_mod = importlib.util.module_from_spec(us_spec)
us_spec.loader.exec_module(us_mod)
class TestDailyMarketDueGate(unittest.TestCase):
    def test_same_day_success_does_not_hide_stale_market_data(self):
        now = us_mod.datetime(2026, 12, 7, 23, 23, tzinfo=us_mod._TPEI)
        state = {"tw-stock-daily": {
            "status": "succeeded",
            "last_success": "2026-12-07T17:30:00+08:00",
            "data_as_of": "2026-12-04",
        }}
        with patch.object(us_mod, "_today", return_value="2026-12-07"), \
             patch.object(us_mod, "_now", return_value=now), \
             patch.object(us_mod, "_read_meta_date", return_value="2026-12-04"):
            due, reason = us_mod.check_due("tw-stock-daily", state)
        self.assertTrue(due)
        self.assertIn("2026-12-07", reason)

    def test_fresh_market_data_is_not_due_even_if_last_success_is_old(self):
        now = us_mod.datetime(2026, 12, 7, 23, 23, tzinfo=us_mod._TPEI)
        state = {"tw-stock-daily": {
            "status": "failed",
            "last_success": "2026-12-04T17:30:00+08:00",
        }}
        with patch.object(us_mod, "_today", return_value="2026-12-07"), \
             patch.object(us_mod, "_now", return_value=now), \
             patch.object(us_mod, "_read_meta_date", return_value="2026-12-07"):
            due, reason = us_mod.check_due("tw-stock-daily", state)
        self.assertFalse(due)
        self.assertIn("最近交易日", reason)


class TestActiveSourceRetry(unittest.TestCase):
    def test_legacy_success_is_rechecked_then_only_failed_symbols_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            state_path.write_text(json.dumps({
                "update_state": {
                    "tw-etf-holdings": {
                        "period": "2026-12-H1",
                        "status": "succeeded",
                        "sources": {
                            "active": {"period": "2026-12-H1", "status": "succeeded"}
                        }
                    }
                }
            }), encoding="utf-8")
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                if len(calls) == 1:
                    result = {"schema_version": 1, "failed_symbols": ["00419A"]}
                    return SimpleNamespace(returncode=1, stdout="RESULT_JSON=" + json.dumps(result), stderr="")
                result = {"schema_version": 1, "failed_symbols": []}
                return SimpleNamespace(returncode=0, stdout="RESULT_JSON=" + json.dumps(result), stderr="")

            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-04"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(us_mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(us_mod.cmd_holdings_run(args), 1)
                first = json.loads(state_path.read_text(encoding="utf-8"))
                active = first["update_state"]["tw-etf-holdings"]["sources"]["active"]
                self.assertEqual(active["status"], "failed")
                self.assertEqual(active["failed_symbols"], ["00419A"])
                self.assertEqual(active["result_schema_version"], 1)

                self.assertEqual(us_mod.cmd_holdings_run(args), 0)
                second = json.loads(state_path.read_text(encoding="utf-8"))
                active = second["update_state"]["tw-etf-holdings"]["sources"]["active"]
                self.assertEqual(active["status"], "succeeded")
                self.assertEqual(active["failed_symbols"], [])
                self.assertIn(["--only", "00419A"], [calls[1][i:i+2] for i in range(len(calls[1])-1)])

                self.assertEqual(us_mod.cmd_holdings_run(args), 0)
                self.assertEqual(len(calls), 2)


class TestHoldingsMetaDate(unittest.TestCase):
    def test_refresh_meta_uses_entry_dates_and_reports_outdated(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path, path = Path(tmp) / "fetch-log.json", Path(tmp) / "etf-holdings.json"
            state_path.write_text('{"update_state": {}}', encoding="utf-8")
            path.write_text(json.dumps({
                "meta": {"as_of": "2026-11-05", "count": 4},
                "holdings": {"A": {"asof": "2026-12-18"}, "B": {"asof": "2026/11/04"},
                             "C": {"asof": ""}, "D": {"asof": "2026-12-01"}}}), encoding="utf-8")
            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "HOLDINGS_PATH", str(path)), \
                 patch.object(us_mod, "_now", return_value=us_mod.datetime(2026, 12, 22, tzinfo=us_mod._TPEI)), \
                 redirect_stdout(StringIO()):
                self.assertEqual(us_mod.cmd_holdings_refresh_meta(None), 0)
            meta = json.loads(path.read_text(encoding="utf-8"))["meta"]
            self.assertEqual(meta, {"as_of": "2026-12-18", "as_of_oldest": "2026-11-04", "count": 4,
                                    "outdated_count": 1, "undated_count": 1})
            rec = json.loads(state_path.read_text(encoding="utf-8"))["update_state"]["tw-etf-holdings"]
            self.assertEqual(rec["data_as_of"], "2026-12-18")


class TestCathayPartialFailure(unittest.TestCase):
    def run_cathay(self, writes):
        with tempfile.TemporaryDirectory() as tmp:
            state_path, path = Path(tmp) / "fetch-log.json", Path(tmp) / "etf-holdings.json"
            state_path.write_text('{"update_state": {}}', encoding="utf-8")
            path.write_text(json.dumps({"holdings": {
                "00636": {"issuer": "國泰投信", "stale": True}, "00878": {"issuer": "國泰投信"},
                "0050": {"issuer": "元大投信", "stale": True}}}), encoding="utf-8")

            def run(command, **kwargs):
                if writes:
                    stat = path.stat()
                    us_mod.os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
                return SimpleNamespace(returncode=1)

            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "HOLDINGS_PATH", str(path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-22"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [("cathay", "cathay.py")]), \
                 patch.object(us_mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                us_mod.cmd_holdings_run(SimpleNamespace(dry_run=False, force=False))
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            return saved["update_state"]["tw-etf-holdings"]["sources"]["cathay"]

    def test_partial_failure_lists_only_failed_symbols(self):
        self.assertEqual(self.run_cathay(writes=True)["failed_symbols"], ["00636"])

    def test_total_failure_keeps_whole_source_failed(self):
        record = self.run_cathay(writes=False)
        self.assertEqual(record["status"], "failed")
        self.assertNotIn("failed_symbols", record)


class TestActivePartialSuccess(unittest.TestCase):
    def test_partial_symbol_failures_do_not_fail_job_or_lose_retry_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            state_path.write_text(json.dumps({"update_state": {
                "tw-etf-holdings": {
                    "period": "2026-12-H1",
                    "sources": {}
                }
            }}), encoding="utf-8")
            result = {
                "schema_version": 1,
                "requested_symbols": ["00401A", "00402A", "00419A", "009834"],
                "succeeded_symbols": ["00401A", "00402A"],
                "failed_symbols": ["00419A", "009834"],
                "unsupported_symbols": []
            }
            def run(command, **kwargs):
                return SimpleNamespace(
                    returncode=1,
                    stdout="RESULT_JSON=" + json.dumps(result),
                    stderr=""
                )

            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-09"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [("active", "active.py")]), \
                 patch.object(us_mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False)
                self.assertEqual(us_mod.cmd_holdings_run(args), 0)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                rec = saved["update_state"]["tw-etf-holdings"]
                self.assertEqual(rec["status"], "partial")
                self.assertEqual(rec["failed_sources"], ["active"])
                active = rec["sources"]["active"]
                self.assertEqual(active["status"], "failed")
                self.assertEqual(active["failed_symbols"], ["00419A", "009834"])
                self.assertEqual(active["result_schema_version"], 1)



class TestHoldingsQaFinalization(unittest.TestCase):
    def _seed(self, path, source_statuses):
        period = "2026-12-H2"
        doc = {"update_state": {"tw-etf-holdings": {
            "period": period,
            "status": "pending_qa",
            "sources": {
                name: {"period": period, "status": status}
                for name, status in source_statuses.items()
            }
        }}}
        path.write_text(json.dumps(doc), encoding="utf-8")

    def test_deferred_run_does_not_mark_task_succeeded_before_qa(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            self._seed(state_path, {"cathay": "succeeded"})
            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-18"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [("cathay", "cathay.py")]), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False, defer_final_status=True)
                # An empty run is valid when all sources were already collected this period.
                self.assertEqual(us_mod.cmd_holdings_run(args), 0)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                rec = saved["update_state"]["tw-etf-holdings"]
                self.assertEqual(rec["status"], "pending_qa")
                self.assertNotIn("last_success", rec)
                self.assertEqual(us_mod.cmd_holdings_finalize(SimpleNamespace()), 0)
                finalized = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(finalized["update_state"]["tw-etf-holdings"]["status"], "succeeded")

    def test_single_failed_retry_keeps_prior_successes_and_returns_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            period = "2026-12-H2"
            sources = {
                name: {"period": period, "status": "succeeded"}
                for name in ("usitc", "uobam", "ftft", "active")
            }
            # Active adapter success is only trusted when its result schema and
            # failed-symbol list prove that the period was fully collected.
            sources["active"].update({
                "result_schema_version": 1,
                "failed_symbols": [],
            })
            doc = {"update_state": {"tw-etf-holdings": {
                "period": period,
                "status": "succeeded",
                "sources": sources,
            }}}
            state_path.write_text(json.dumps(doc), encoding="utf-8")
            def run(_command, **_kwargs):
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTPError: 403 Forbidden")
            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-18"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [
                     ("cathay", "cathay.py"), ("usitc", "usitc.py"),
                     ("uobam", "uobam.py"), ("ftft", "ftft.py"), ("active", "active.py")
                 ]), \
                 patch.object(us_mod.subprocess, "run", side_effect=run), \
                 redirect_stdout(StringIO()):
                args = SimpleNamespace(dry_run=False, force=False, defer_final_status=True)
                self.assertEqual(us_mod.cmd_holdings_run(args), 0)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                rec = saved["update_state"]["tw-etf-holdings"]
                self.assertEqual(rec["status"], "pending_qa")
                self.assertEqual(rec["failed_sources"], ["cathay"])
                self.assertEqual(
                    [name for name, value in rec["sources"].items()
                     if value.get("status") == "succeeded"],
                    ["usitc", "uobam", "ftft", "active"]
                )
                self.assertEqual(us_mod.cmd_holdings_finalize(SimpleNamespace()), 0)
                finalized = json.loads(state_path.read_text(encoding="utf-8"))
                final_rec = finalized["update_state"]["tw-etf-holdings"]
                self.assertEqual(final_rec["status"], "partial")
                self.assertEqual(final_rec["failed_sources"], ["cathay"])

    def test_qa_finalization_keeps_partial_and_failed_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            self._seed(state_path, {"cathay": "succeeded", "usitc": "failed"})
            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2026-12-18"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES",
                              [("cathay", "cathay.py"), ("usitc", "usitc.py")]), \
                 redirect_stdout(StringIO()):
                self.assertEqual(us_mod.cmd_holdings_finalize(SimpleNamespace()), 0)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                rec = saved["update_state"]["tw-etf-holdings"]
                self.assertEqual(rec["status"], "partial")
                self.assertEqual(rec["failed_sources"], ["usitc"])
                self.assertNotIn("last_success", rec)



if __name__ == "__main__":
    unittest.main(verbosity=2)

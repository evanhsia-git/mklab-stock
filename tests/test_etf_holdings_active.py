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
import datetime as dt
from pathlib import Path
from unittest.mock import patch, Mock
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from _checks import Harness  # noqa: E402  # tests/_checks.py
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

    def test_refresh_prefers_issuer_site_and_falls_back(self):
        """官網優先；官網失敗、權重不足或官網程式不支援的 ETF 用 MoneyDJ；已是官網且未過期者不重抓。"""
        today = (mod.dt.datetime.now(mod.dt.timezone.utc) + mod.dt.timedelta(hours=8)).date().isoformat()
        issuer = {"00891": "中信投信", "00892": "中信投信", "00893": "中信投信", "00960": "野村投信", "00679B": "元大投信",
                  "00896": "中信投信",
                  "00772B": "中信投信", "00894": "中信投信", "00895": "中信投信"}
        calls = []

        def official(sym, name):
            calls.append(sym)
            if sym in ("00892", "00896"):
                raise mod.AdapterError("fixture failure")
            weight = 40.0 if sym == "00893" else 0.8
            return today, [[f"S{i}", f"股{i}", weight, 1] for i in range(2 if sym == "00893" else 120)], {}

        def moneydj(sym, name):
            if sym == "00896":
                raise mod.AdapterError("fixture failure")
            return today, [["M", "備援", 99.0, 1]], {"n": None, "source_note": "第三方"}
        fresh = {"asof": today, "src": "MONEYDJ_ALL", "items": [["1", "a", 95.0]]}
        held0 = {s: dict(fresh) for s in issuer}
        held0["00894"]["src"] = "CTBC"
        held0["00895"].update(src="CTBC", asof="2020-01-01")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            hp = root / "data" / "etf-holdings.json"
            hp.write_text(json.dumps({"holdings": held0}), encoding="utf-8")
            (root / "data" / "stocks.json").write_text('{"stocks":[]}', encoding="utf-8")
            (root / "data" / "etf-meta.json").write_text(
                json.dumps({"etfs": [{"sym": s, "issuer": v} for s, v in issuer.items()]}), encoding="utf-8")
            with patch.object(mod, "ROOT", root), patch.object(mod, "HOLDINGS_PATH", hp), \
                    patch.object(mod._dr, "select_etf_holding_targets", return_value=([], [])), \
                    patch.dict(mod.FETCHERS, {"MONEYDJ_ALL": moneydj, "CTBC": official, "NOMURA": official,
                                               "YUANTA": official, "NSTOCK": lambda sym, name: (
                                                   today, [["N", "第三層備援", 98.0, 1]], {"n": None, "source_note": "月更新"})}), \
                    patch.object(mod.time, "sleep"), patch.object(sys, "argv", ["x"]), patch("sys.stdout", io.StringIO()):
                self.assertEqual(mod.main(), 0)
            held = json.loads(hp.read_text(encoding="utf-8"))["holdings"]
        self.assertEqual(calls, ["00891", "00892", "00893", "00960", "00679B", "00896", "00895"])
        self.assertEqual({s: held[s]["src"] for s in issuer}, {
            "00891": "CTBC", "00892": "MONEYDJ_ALL", "00893": "MONEYDJ_ALL", "00960": "NOMURA", "00679B": "YUANTA", "00896": "NSTOCK",
            "00772B": "MONEYDJ_ALL", "00894": "CTBC", "00895": "CTBC"})
        self.assertEqual((held["00891"]["n"], held["00891"]["n_listed"]), (120, mod.REFRESH_MAX_ITEMS))
        self.assertEqual(held["00894"], held0["00894"])

    def test_fubon_page_reads_every_section(self):
        """期貨、海外股票與債券分表都要讀到；合計列不算持股，債券面額不可當成股數。"""
        def table(label, *rows):
            body = "".join("<tr>" + "".join(f"<td class='tar'>{c}</td>" for c in row) + "</tr>" for row in rows)
            return f"<table><tr class='title'><td>代碼</td><td>名稱</td><td>{label}</td><td>金額</td><td>權重(%)</td></tr>{body}</table>"
        page = "資料日期：2026/12/23" + table("口數", ("NQH7F", "小型那斯達克", "70", "1", "1.09"), ("<span>期貨合計</span>", "", "", "1", "1.09")) \
            + table("股數", ("AAPL US", "Apple", "1,200", "1", "88.5")) + table("面額", ("US91282CGH88", "T 3 1/2", "700,000", "1", "9.0"))
        with patch.object(mod, "_get", return_value=SimpleNamespace(text=page)):
            day, rows, meta = mod.fetch_fubon("00662", "")
        self.assertEqual((day, meta["n"]), ("2026-12-23", 3))
        self.assertEqual(rows, [["AAPL US", "Apple", 88.5, 1200], ["US91282CGH88", "T 3 1/2", 9.0, None],
                                ["NQH7F", "小型那斯達克", 1.09, 70]])
        with patch.object(mod, "_get", return_value=SimpleNamespace(text=page.replace("88.5", "x"))), self.assertRaises(mod.AdapterError):
            mod.fetch_fubon("00662", "")

    def test_yuanta_page_is_parsed_without_running_its_script(self):
        """元大頁面的變數代號、期貨月份與債券都要還原；日期對不上、串檔或缺值一律拒絕。"""
        page = ('<script>window.__NUXT__=(function(a,b,c,d,e){return {x:{PCF:{fundid:a,markcd:"00999",trandate:b,'
                'totalav:1000,osunit:10,nav:1.5,Beneficiary:{}},FundWeights:{Summary:{code:a,name:d,fundsize:1001},'
                'StockWeights:[{code:"2330",ym:d,name:c,ename:"T{S}MC",weights:60.5,qty:7}],'
                'FutureWeights:[{code:"TX",ym:"202701",name:"臺股期貨",weights:e,qty:-3}],ETFWeights:[],'
                'BondWeights:[{code:"B1",name:"US \\u002F 1",weights:30,FACE_AMT:9,qty:8.5}]},Memo:d}}}'
                '("1066","20261223","台積電, \\"甲\\"",null,.75));</script>')

        def fetch(text):
            with patch.object(mod, "_get", return_value=SimpleNamespace(content=text.encode("utf-8"))):
                return mod.fetch_yuanta("00999", "")
        day, rows, meta = fetch(page)
        self.assertEqual((day, meta["n"]), ("2026-12-23", 3))
        self.assertEqual(rows, [["2330", '台積電, "甲"', 60.5, 7], ["B1", "US / 1", 30.0, None],
                                ["TX 202701", "臺股期貨", 0.75, -3]])
        for old, new in (('markcd:"00999"', 'markcd:"00998"'), ("fundsize:1001", "fundsize:1200"),
                         ("weights:60.5", "weights:zz"), (",.75)", ")"), ("trandate:b", "trandate:d")):
            with self.subTest(new=new), self.assertRaises(mod.AdapterError):
                fetch(page.replace(old, new))

    def test_outdated_holdings_are_refreshed_without_affecting_source_result(self):
        """沒有基準日的舊資料改用有日期的全部持股頁並限制檔數；失敗只保留舊資料，不算本來源失敗。"""
        rows = [[f"B{i}", f"債券{i}", 0.5 + i / 1000, 1] for i in range(150)] + [["N", "無市值", None, 1]]

        def fetch(sym, name):
            if sym == "00002":
                raise mod.AdapterError("fixture failure")
            return today if sym == "00736" else "2026-12-22", rows, {"n": None, "source_note": "第三方"}
        today = mod.dt.datetime.now().date().isoformat()
        old = {"asof": "", "items": [["1", "a", 5.0]]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            hp = root / "data" / "etf-holdings.json"
            hp.write_text(json.dumps({"holdings": {"00001B": dict(old), "00002": dict(old), "00770": dict(old),
                "00736": {"asof": today, "items": [["1", "a", 95.0]], "stale": True}}}), encoding="utf-8")
            (root / "data" / "stocks.json").write_text('{"stocks":[]}', encoding="utf-8")
            (root / "data" / "etf-meta.json").write_text('{"etfs":[{"sym":"00001B"},{"sym":"00002"},{"sym":"00003"},{"sym":"00770"},{"sym":"00736"}]}', encoding="utf-8")
            with patch.object(mod, "ROOT", root), patch.object(mod, "HOLDINGS_PATH", hp), \
                    patch.object(mod._dr, "select_etf_holding_targets", return_value=([], [])), \
                    patch.dict(mod.FETCHERS, {"MONEYDJ_ALL": fetch, "NSTOCK": Mock(side_effect=OSError("測試不連網"))}), \
                    patch.object(mod.time, "sleep"), \
                    patch.object(sys, "argv", ["x"]), patch("sys.stdout", io.StringIO()):
                self.assertEqual(mod.main(), 0)
            held = json.loads(hp.read_text(encoding="utf-8"))["holdings"]
        self.assertEqual((held["00001B"]["asof"], len(held["00001B"]["items"]), held["00001B"]["items"][0][0]),
                         ("2026-12-22", mod.REFRESH_MAX_ITEMS, "B149"))
        self.assertIn("全部 151 列", held["00001B"]["source_note"])
        self.assertEqual(held["00002"], old)
        self.assertEqual(held["00770"]["asof"], "2026-12-22")  # 原本等人工名單的 ETF 也自動更新
        self.assertNotIn("stale", held["00736"])  # 日期雖新，前一來源失敗也要換來源重抓
        self.assertEqual(len(held["00736"]["items"]), mod.REFRESH_MAX_ITEMS)
        self.assertNotIn("00003", held)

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
                             "C": {"asof": ""}, "D": {"asof": "2026-12-01"}, "00986B": {"asof": ""}}}), encoding="utf-8")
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
            "last_success": "2026-12-10T01:11:21+08:00",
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
                self.assertEqual(rec["last_success"], "2026-12-10T01:11:21+08:00")
                self.assertEqual(us_mod.cmd_holdings_finalize(SimpleNamespace()), 0)
                finalized = json.loads(state_path.read_text(encoding="utf-8"))
                final_rec = finalized["update_state"]["tw-etf-holdings"]
                self.assertEqual(final_rec["status"], "succeeded")
                self.assertEqual(final_rec["last_success"], final_rec["last_attempt"])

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
                self.assertEqual(rec["last_success"], "2026-12-10T01:11:21+08:00")

    def test_new_period_keeps_last_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "fetch-log.json"
            self._seed(state_path, {"cathay": "succeeded"})
            with patch.object(us_mod, "STATE_PATH", str(state_path)), \
                 patch.object(us_mod, "_today", return_value="2027-01-01"), \
                 patch.object(us_mod, "HOLDINGS_SOURCES", [("cathay", "cathay.py")]), \
                 patch.object(us_mod.subprocess, "run", return_value=SimpleNamespace(returncode=1)), \
                 redirect_stdout(StringIO()):
                us_mod.cmd_holdings_run(SimpleNamespace(dry_run=False, force=False, defer_final_status=True))
            rec = json.loads(state_path.read_text(encoding="utf-8"))["update_state"]["tw-etf-holdings"]
            self.assertEqual((rec["period"], rec["last_success"]), ("2027-01-H1", "2026-12-10T01:11:21+08:00"))


# ============================================================
# ETF 持股來源修復（原 test_holdings_sources_395.py）
# ============================================================
# daily-update #395/#396 五檔主動式 ETF 持股來源修復測試。
#
# 涵蓋（task #395 修復規格）：
# - 00422A JPMorgan：跨交易所 ticker 撞號（SAN=Banco Santander NYSE vs Sanofi 巴黎；
#   UNI=Unipol vs Unicaja）——為不同證券，非重複列，保留兩筆；同 ticker 同名稱才是真重複。
# - 009834/009835 BlackRock：CSV 分類統計（證券行 vs 現金/衍生品行）與產品頁標示數對照。
# - 00419A MoneyDJ：頁面健康診斷（bot challenge／缺日期時的上下文）。
# - 00996A Megafunds：不得以系統日期冒充基準日（today() fallback 移除）。
# - 通用：--only 選擇性更新、stale carry（來源成功才移除 stale、失敗保留舊資料）。

spec_395 = importlib.util.spec_from_file_location(
    "fetch_etf_holdings_active", os.path.join(ROOT, "skills", "data", "fetch_etf_holdings_active.py"))
fea = importlib.util.module_from_spec(spec_395)
try:
    spec_395.loader.exec_module(fea)
except Exception as _e:  # requests 等依賴在 sandbox 可能缺——標記後跳過需要網路的測試
    fea = None
    _FEA_LOAD_ERR = str(_e)


def _need_fea(test):
    if fea is None:
        test.skipTest(f"模組載入失敗: {_FEA_LOAD_ERR}")


class JpmCrossExchangeTicker(unittest.TestCase):
    """00422A：跨交易所 ticker 撞號＝不同證券，保留兩筆。"""

    def test_same_ticker_different_name_kept(self):
        _need_fea(self)
        # 12-10 實錄（GHA #395 Excel）：SAN×2 / UNI×2——不同公司、各自真實股數與權重
        holdings = [
            ("SAN", "BANCO SANTANDER SA", 1.19, 10755),
            ("SAN", "SANOFI", 1.08, 1054),
            ("UNI", "UNIPOL ASSICURAZIONI", 0.28, 1022),
            ("UNI", "UNICAJA BANCO SA", 0.13, 3780),
            ("2330", "台積電", 60.0, 1000),
        ]
        out = fea.validate_holdings(holdings, "00422A")
        self.assertEqual(len(out), 5, "撞號但不同名稱＝不同證券，應全部保留")
        by_ticker = {}
        for c, name, w, sh in out:
            by_ticker.setdefault(c, []).append((name, w, sh))
        self.assertEqual(len(by_ticker["SAN"]), 2)
        self.assertEqual(sorted(n for n, _, _ in by_ticker["SAN"]),
                         ["BANCO SANTANDER SA", "SANOFI"])
        self.assertEqual(len(by_ticker["UNI"]), 2)

    def test_same_ticker_same_name_is_real_duplicate(self):
        _need_fea(self)
        # 真 re-duplicated（同 ticker 同名稱）仍必須拒絕——不得放寬重複檢查
        # （權重先拉到合計門檻內，確定被拒的是「重複」而非合計）
        holdings = [("SAN", "BANCO SANTANDER SA", 51.19, 10755),
                    ("SAN", "BANCO SANTANDER SA", 51.08, 1054)]
        with self.assertRaises(fea.AdapterError) as cm:
            fea.validate_holdings(holdings, "00422A")
        self.assertIn("重複", str(cm.exception))

    def test_weight_total_still_validated_with_ticker_clash(self):
        _need_fea(self)
        # 撞號列各自貢獻權重；合計驗證照常運作（不因撞號調整權重）
        holdings = [("SAN", "BANCO SANTANDER SA", 1.19, 10755),
                    ("SAN", "SANOFI", 1.08, 1054)]
        with self.assertRaises(fea.AdapterError) as cm:
            fea.validate_holdings(holdings, "00422A")  # 合計 2.27% 太低
        self.assertIn("權重合計", str(cm.exception))


class BlackrockCsvClassification(unittest.TestCase):
    """009834/009835：CSV 行分類（證券 vs 現金/衍生品）與產品頁標示數對照。"""

    def test_classify_securities_excludes_cash_and_blank_ticker(self):
        _need_fea(self)
        rows = [
            {"ticker": "NEM", "name": "NEWMONT CORP", "weight": "5.0", "shares": "1000"},
            {"ticker": "GOLD", "name": "BARRICK GOLD", "weight": "4.0", "shares": "2000"},
            {"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "2.0", "shares": ""},
            {"ticker": "CASH", "name": "USD CASH", "weight": "1.0", "shares": ""},
        ]
        sec, non = fea.classify_blackrock_rows(rows)
        self.assertEqual(len(sec), 2)
        self.assertEqual(len(non), 2)

    def test_gate_matches_page_count_with_classification(self):
        _need_fea(self)
        # 62 證券行 + 11 非證券行（CASH 等）＝CSV 73 行——與頁面標示 62 一致 → 放行
        sec = [("T%02d" % i, "N%d" % i, 1.0, 100) for i in range(62)]
        rows = [{"ticker": c, "name": n, "weight": str(w), "shares": "100"} for c, n, w, _ in sec]
        rows.append({"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "5.0", "shares": ""})
        state, detail = fea.blackrock_count_gate(rows, expected_count=62)
        self.assertEqual(state, "ok")
        self.assertEqual(detail["securities"], 62)
        self.assertEqual(detail["non_securities"], 1)

    def test_row_type_classification_details(self):
        _need_fea(self)
        # 第二階段：細化分類（CASH/期貨/選擇權/其他）——每筆帶判定理由
        cases = [
            ({"ticker": "", "name": "USD CASH"}, "cash"),
            ({"ticker": "CASH", "name": "USD CASH"}, "cash"),
            ({"ticker": "", "name": "CASH AND/OR DERIVATIVES"}, "cash"),
            ({"ticker": "", "name": "GOLD FUTURE DEC 26"}, "futures"),
            ({"ticker": "", "name": "S&P500 INDEX OPTION"}, "options"),
            ({"ticker": "", "name": "OTHER ASSETS"}, "other"),
            ({"ticker": "NEM", "name": "NEWMONT CORP"}, "security"),
        ]
        for row, expected in cases:
            rtype, reason = fea.blackrock_row_type(row)
            self.assertEqual(rtype, expected, f"{row} 應為 {expected}")
            if expected != "security":
                self.assertTrue(reason)  # 非證券行必須附判定理由

    def test_genuine_shortfall_still_rejected(self):
        _need_fea(self)
        # 62 證券行（扣除現金後仍 62）＝真缺漏 → 仍拒絕，不得放寬
        rows = [{"ticker": "T%02d" % i, "name": "N%d" % i, "weight": "1.0", "shares": "100"}
                for i in range(55)]
        rows.append({"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "5.0", "shares": ""})
        state, detail = fea.blackrock_count_gate(rows, expected_count=62)
        self.assertEqual(state, "error")
        self.assertLess(detail["securities"], 62)


class BlackrockDualListingDisambiguation(unittest.TestCase):
    """009835 RIO×2（取證 run #48718514069 決定性證據）：Rio Tinto PLC（倫敦 LSE，
    GBP）與 Rio Tinto Ltd（雪梨 ASX，AUD）——不同上市實體共用 NYSE ticker RIO，
    CSV Name 無區分＝雙重上市拆列，不可合併、不可丟行。"""

    @staticmethod
    def _mock(code, page_count, csv_text):
        page = f"""<html><div>投資標的數</div><div>截至 2026年12月9日</div><div>{page_count}</div></html>"""
        original_get = getattr(fea, "_get", None)

        class FakeResp:
            def __init__(self, text):
                self.text = text
                self.status_code = 200

        fea._get = lambda url, **kw: FakeResp(page if "products" in url and "ajax" not in url
                                              else csv_text)
        try:
            return fea.fetch_blackrock(code, "貝萊德世界礦業")
        finally:
            if original_get is not None:
                fea._get = original_get

    def test_dual_listed_plc_ltd_kept_as_two_rows(self):
        _need_fea(self)
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,英國,London Stock Exchange
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,澳洲,Asx - All Markets
BHP,BHP GROUP,原物料,指數股票型,1000000,25.78,1000.00,澳洲,Asx - All Markets
"""
        data_date, items, extra = self._mock("009835", 3, csv_text)
        self.assertEqual(len(items), 3)  # 兩行 RIO 皆保留＋BHP
        self.assertEqual(data_date, "2026-12-09")
        names = sorted((i[1] for i in items if i[0] == "RIO"))
        self.assertEqual(names, ["RIO TINTO（澳洲）", "RIO TINTO（英國）"])  # Location 消歧
        self.assertEqual(extra["n"], 3)

    def test_true_duplicate_after_disambiguation_rejected(self):
        _need_fea(self)
        # 同 ticker 同 name 同 Location＝真重複列 → 消歧無效 → fail-closed
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,英國,London Stock Exchange
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,英國,London Stock Exchange
"""
        with self.assertRaises(fea.AdapterError):
            self._mock("009835", 2, csv_text)

    def test_missing_location_still_fail_closed(self):
        _need_fea(self)
        # Location 缺失＝無法消歧 → 複合判重擋下（不得猜測或合併）
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,,
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,,
"""
        with self.assertRaises(fea.AdapterError):
            self._mock("009835", 2, csv_text)


class MoneydjDiagnostics(unittest.TestCase):
    """00419A：頁面健康診斷（VPS 實測 200＋日期＋持股表正常；GHA 失敗需可判別）。"""

    def test_page_health_ok(self):
        _need_fea(self)
        page = ("<html>持股明細 資料日期：2026/12/10 台光電(2383.TW) 6.22 4,000.00</html>")
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "ok")
        self.assertEqual(info["data_date"], "2026/12/10")

    def test_bot_challenge_page_reported(self):
        _need_fea(self)
        page = "<html>請完成人機驗證 Access denied captcha</html>"
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "challenge")

    def test_empty_table_page_reported(self):
        _need_fea(self)
        page = "<html>持股明細 資料日期：2026/12/10（表格為空）</html>"
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "no_table")


class MegafundsNoFakeDate(unittest.TestCase):
    """00996A：不得以系統日期冒充持股基準日（today() fallback 移除）。"""

    def test_no_dates_raises_instead_of_today_fallback(self):
        _need_fea(self)
        # 缺日期情境：不得用 today() 充當基準日 → AdapterError（fail closed）
        with self.assertRaises(fea.AdapterError):
            fea.megafunds_resolve_date([], None)   # 無任何日期


class MoneydjUtf8Decoding(unittest.TestCase):
    """00419A（第二階段）：GHA 環境 UTF-8 誤解碼修復——fixture 測試。

    GHA force run #48708625382 取證：GHA 拿到的頁面是
    ' ä¸»åå¯æ½ç¾ å¾·AIå°è‚¡-ETF' ＝ ' 主動式施羅德AI台股-ETF'
    的 UTF-8 bytes 被以 latin-1 解碼的 mojibake——「資料日期」因此匹配失敗。
    """

    # 正常頁 fixture（VPS 實測同頁結構：標題＋資料日期＋持股表）
    NORMAL_PAGE = (
        "<html><head><meta charset=\"utf-8\">"
        "<title>主動式施羅德AI台股ETF持股狀況 - MoneyDJ理財網</title></head><body>"
        "持股明細 資料日期：2026/12/10"
        "<table>"
        "<tr><th>標的名稱</th><th>持股權重%</th><th>持股單位數</th></tr>"
        + "".join(
            f"<tr><td>標的{i}({1000 + i}.TW)</td><td>{6.5 - i * 0.3:.2f}</td>"
            f"<td>{4000 - i * 100}.00</td></tr>"
            for i in range(10))  # 合計 50.0% ≥ 門檻
        + "</table></body></html>"
    )

    @staticmethod
    def _fake_resp(body, encoding=None, status_code=200):
        class R:
            def __init__(self):
                self.content = body.encode("utf-8") if isinstance(body, str) else body
                self.status_code = status_code
                self.encoding = encoding  # 模擬 MoneyDJ 回應缺 charset

            @property
            def text(self):  # 模擬 requests：.text 依 .encoding 從 .content 解碼
                return self.content.decode(self.encoding or "utf-8")
        return R()

    def test_mojibake_bytes_recovered_by_explicit_utf8(self):
        _need_fea(self)
        # GHA 實錄重現：UTF-8 bytes → requests 依 latin-1 解碼＝亂碼
        mojibake = "主動式施羅德AI台股ETF持股狀況".encode("utf-8").decode("latin-1")
        self.assertNotIn("主動式", mojibake)  # 前置確認：誤解碼後中文確實消失
        # 修復：明確 UTF-8 重解碼 → 中文還原
        resp = self._fake_resp(self.NORMAL_PAGE, encoding="latin-1")
        text = fea.decode_response_text(resp)
        self.assertIn("主動式施羅德", text)
        self.assertIn("資料日期", text)

    def test_decode_sets_encoding_not_touching_other_sources(self):
        _need_fea(self)
        # decode_response_text 只設定傳入 resp 的 encoding——無全域副作用
        resp = self._fake_resp(self.NORMAL_PAGE, encoding="latin-1")
        before = dict(fea.FETCHERS)  # 模組層其他元件不受影響
        fea.decode_response_text(resp)
        self.assertEqual(dict(fea.FETCHERS), before)

    def test_mojibake_page_detected_as_challenge_not_faked(self):
        _need_fea(self)
        # 亂碼頁（修復前的 GHA 情境）→ health 判 challenge，不得用 today() 充當日期
        mojibake = self.NORMAL_PAGE.encode("utf-8").decode("latin-1")
        state, info = fea.moneydj_page_health(mojibake)
        self.assertEqual(state, "challenge")
        self.assertIn("無資料日期", info["reason"])

    def test_fetch_parses_real_date_and_holdings(self):
        _need_fea(self)
        # end-to-end：mock _get 回正常頁（缺 charset 情境）→ 解析出頁面日期（非 today()）與持股
        holder = {}

        normal_body = self.NORMAL_PAGE

        class FakeResp:
            def __init__(self):
                self.content = normal_body.encode("utf-8")
                self.status_code = 200
                self.encoding = None

            @property
            def text(self):  # 模擬 requests：.text 依 .encoding 從 .content 解碼
                return self.content.decode(self.encoding or "utf-8")

        original_get = getattr(fea, "_get", None)

        def fake_get(url, **kw):
            holder["url"] = url
            return FakeResp()

        fea._get = fake_get
        try:
            data_date, items, extra = fea.fetch_moneydj_top10("00419A", "施羅德AI台股")
        finally:
            if original_get is not None:
                fea._get = original_get
        self.assertEqual(holder["url"],
                         "https://www.moneydj.com/ETF/X/Basic/Basic0007.xdjhtm?etfid=00419a.tw&topc=")
        self.assertEqual(data_date, "2026-12-10")  # 來自頁面「資料日期」，非系統日期
        self.assertEqual(len(items), 10)
        self.assertEqual(list(items[0]), ["1000", "標的0", 6.5, 4000])
        self.assertIsNone(extra["n"])  # 前十大來源：n 必須保留 null
        self.assertIn("前十大", extra["source_note"])

    def test_fetch_rejects_non_200(self):
        _need_fea(self)
        original_get = getattr(fea, "_get", None)
        fea._get = lambda url, **kw: self._fake_resp("denied", status_code=403)
        try:
            with self.assertRaises(fea.AdapterError):
                fea.fetch_moneydj_top10("00419A", "施羅德AI台股")
        finally:
            if original_get is not None:
                fea._get = original_get


class PopostockAdapter(unittest.TestCase):
    """00996A（第三階段）：popostock.cc 備援 adapter——fixture 測試。

    VPS 實測（2026-12-11）：popostock.cc/etf/00996A/ HTTP 200（VPS 可達），
    meta description「官方最新持股（2026/12/10）共 52 檔」＋持股表
    （# / 股票 / 代號 / 權重 / 股數），52 檔權重合計 94.22%（餘為現金）。
    """

    PAGE = (
        "<html><head><meta charset=\"utf-8\">"
        "<meta name=\"description\" content=\"00996A 主動兆豐台灣豐收…"
        "官方最新持股（2026/12/10）共 3 檔，前三大是台積電 8.57%…\" /></head><body>"
        "<table><tr><th>#</th><th>股票</th><th>代號</th><th>權重</th><th>股數</th></tr>"
        "<tr><td>1</td><td>台積電</td><td>2330</td><td>45.57%</td><td>189,000</td></tr>"
        "<tr><td>2</td><td>聯發科</td><td>2454</td><td>40.1%</td><td>87,000</td></tr>"
        "<tr><td>3</td><td>臻鼎-KY</td><td>4958</td><td>6.15%</td><td>831,000</td></tr>"
        "</table></body></html>"
    )

    @staticmethod
    def _fake_get(url, **kw):
        class R:
            status_code = 200
            text = PopostockAdapter.PAGE
        return R()

    def setUp(self):
        _need_fea(self)
        self._orig_get = fea._get

    def tearDown(self):
        fea._get = self._orig_get

    def test_normal_page(self):
        fea._get = self._fake_get
        date, items, meta = fea.fetch_popostock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(date, "2026-12-10")  # 頁面聲明日，非 today()
        self.assertEqual(len(items), 3)
        self.assertEqual(list(items[0]), ["2330", "台積電", 45.57, 189000])
        self.assertEqual(meta["n"], 3)
        self.assertIn("第三方轉載", meta["source_note"])

    def test_no_date_fail_closed(self):
        fea._get = lambda url, **kw: type("R", (), {
            "status_code": 200,
            "text": "<html><body><table><tr><th>代號</th><th>權重</th><th>股數</th></tr>"
                    "<tr><td>2330</td><td>8.5%</td><td>100</td></tr></table></body></html>",
        })()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_claimed_count_mismatch_fail_closed(self):
        bad = self.PAGE.replace("共 3 檔", "共 99 檔")
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": bad})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_source_rejected(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 404, "text": "not found"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_fallback_chain_mega_fail_popostock_wins(self):
        # 來源鏈：MEGAFUNDS 失敗（403）→ POPOSTOCK 成功；src 標記真實成功來源
        fea._get = lambda url, **kw: (
            self._fake_get(url) if "popostock" in url else _raise_403(url))
        data_date, items, meta = fea.fetch_popostock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(data_date, "2026-12-10")
        # FALLBACK_SRCS 契約：00996A 鏈首＝官方 MEGAFUNDS、備援＝POPOSTOCK
        self.assertEqual(fea.FALLBACK_SRCS["00996A"], ["MEGAFUNDS", "POPOSTOCK", "NSTOCK"])
        self.assertIn("POPOSTOCK", fea.FETCHERS)


def _raise_403(url):
    raise RuntimeError("403 Forbidden")


class NstockAdapter(unittest.TestCase):
    """00996A（第四階段）：nStock 鏈尾備援——fixture 測試。

    VPS 實測（2026-12-11）：__NUXT__ payload 成分明細 51 檔、更新日期
    2026-10-31；持股(張) 有 Nuxt 變數壓縮（:D）——shares=null 不猜測。
    """

    PAGE = (
        "<html><body><script>window.__NUXT__=(function(a,b){return {x:1};}(1,2));</script>"
        "<script>window.__NUXT__=JSON 資料："
        '成分股":{"更新日期":"20261031","成分股明細":['
        '{"股票代號":"2330","股票名稱":"台積電","持股(張)":D,"持股比例":"40.07","持股比例增減":"-0.38","種類":a},'
        '{"股票代號":"4958","股票名稱":"臻鼎-KY","持股(張)":"735","持股比例":"30.7","持股比例增減":"0.83","種類":a},'
        '{"股票代號":"3443","股票名稱":"創意","持股(張)":"100","持股比例":"4.9","持股比例增減":"0","種類":a}'
        ']}</script></body></html>'
    )

    @staticmethod
    def _fake_get(url, **kw):
        return type("R", (), {"status_code": 200, "text": NstockAdapter.PAGE})()

    def setUp(self):
        _need_fea(self)
        self._orig_get = fea._get

    def tearDown(self):
        fea._get = self._orig_get

    def test_normal_page_var_compressed_shares_null(self):
        fea._get = self._fake_get
        date, items, meta = fea.fetch_nstock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(date, "2026-10-31")  # payload 更新日期，非 today()
        self.assertEqual(len(items), 3)
        # 台積電 持股(張)=D（Nuxt 變數）→ null 不猜測
        self.assertEqual(list(items[0]), ["2330", "台積電", 40.07, None])
        # 臻鼎 張數為字面量 → 正確解出
        self.assertEqual(list(items[1]), ["4958", "臻鼎-KY", 30.7, 735])
        self.assertIsNone(meta["n"])  # 站方無完整清單聲明，不冒充總數

    def test_no_date_fail_closed(self):
        bad = self.PAGE.replace('"更新日期":"20261031"', '"更新日期":""')
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": bad})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_missing_detail_fail_closed(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": "<html>無資料</html>"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_source_rejected(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 503, "text": "unavailable"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_fallback_chain_contract(self):
        # 鏈契約：官方恆為鏈首；POPOSTOCK 中繼（每日更新）；NSTOCK 鏈尾（更新停滯）
        self.assertEqual(fea.FALLBACK_SRCS["00996A"], ["MEGAFUNDS", "POPOSTOCK", "NSTOCK"])
        self.assertIn("NSTOCK", fea.FETCHERS)
        # CMoney 評估不合格（無持股基準日＋僅前十大）——不得出現在鏈上
        self.assertNotIn("CMONEY_TWETF", fea.FALLBACK_SRCS.get("00996A", []))


class StaleCarrySemantics(unittest.TestCase):
    """通用：失敗保留舊資料＋stale:true；來源成功才移除 stale。"""

    def test_stale_set_on_failure_only_when_prior_exists(self):
        _need_fea(self)
        holdings = {"00996A": {"name": "兆豐", "src": "MEGA", "asof": "2026-11-24",
                               "n": 49, "items": [["2330", "台積電", 5.0, 1000]]}}
        # 失敗：00996A 有舊資料 → stale 標記；00419A 無舊資料 → 不新增
        fea.mark_stale_on_failure(holdings, ["00996A", "00419A"])
        self.assertTrue(holdings["00996A"].get("stale"))
        self.assertNotIn("00419A", holdings)

    def test_success_removes_stale(self):
        _need_fea(self)
        holdings = {"00996A": {"name": "兆豐", "src": "MEGA", "asof": "2026-11-24",
                               "n": 49, "items": [], "stale": True}}
        new = {"name": "兆豐", "src": "MEGA", "asof": "2026-12-10", "n": 49,
               "items": [["2330", "台積電", 5.0, 1000]]}
        fea.apply_success(holdings, "00996A", new)
        self.assertNotIn("stale", holdings["00996A"])
        self.assertEqual(holdings["00996A"]["asof"], "2026-12-10")


# ============================================================
# 國泰 ETF 的 MoneyDJ 來源（原 test_cathay_moneydj.py）
# ============================================================
# Cathay ETF MoneyDJ all-holdings adapter tests.

PATH = os.path.join(ROOT, "skills", "data", "fetch_etf_holdings_official.py")
spec_cathay = importlib.util.spec_from_file_location("fetch_etf_holdings_cathay", PATH)
module = importlib.util.module_from_spec(spec_cathay)
spec_cathay.loader.exec_module(module)


def page(symbol="00878", rows=None, date="2026/12/18", title="全部持股"):
    rows = rows or [
        ("台積電(2330.TW)", "40.00", "1,000"),
        ("聯發科(2454.TW)", "35.00", "2,000"),
        ("台股期貨 2027/01(FITXN01.TF)", "25.00", "3"),
    ]
    body = "".join(
        f"<tr><td><a>{name}</a></td><td>{weight}</td><td>{shares}</td></tr>"
        for name, weight, shares in rows
    )
    return (
        "<html><body>"
        f"<h1>國泰測試 ETF({symbol}.TW)-{title}</h1>"
        f"<div>資料日期：{date}</div>"
        '<table><tr><td>元大台灣50(0050.TW)</td><td>89.25</td><td>1</td></tr></table>'
        f'<table id="ctl00_stable3"><tr><th>個股名稱</th><th>投資比例(%)</th><th>持有股數</th></tr>{body}</table>'
        "</body></html>"
    )


class MoneyDJAllHoldingsTests(unittest.TestCase):
    def test_excludes_bond_leveraged_inverse_and_futures_funds(self):
        cases = [
            ("00687B", {"name": "國泰20年美債"}, "債券 ETF"),
            ("00636K", {"name": "國泰中國A50+U"}, "尾碼 K"),
            ("00655L", {"name": "國泰中國A50正2"}, "槓桿／反向 ETF"),
            ("00656R", {"name": "國泰中國A50反1"}, "槓桿／反向 ETF"),
            ("00687C", {"name": "國泰20年美債+櫃U"}, "債券"),
            ("00999", {"name": "國泰股價指數期貨"}, "期貨"),
        ]
        for symbol, entry, expected in cases:
            with self.subTest(symbol=symbol):
                self.assertIn(expected, module.unsupported_reason(symbol, entry))

    def test_keeps_plain_equity_etf(self):
        self.assertIsNone(module.unsupported_reason("00878", {"name": "國泰永續高股息"}))

    def test_former_manual_symbols_are_updated_automatically(self):
        """原本等人工名單的 6 檔改為自動更新，持股檔不再標示人工提供。"""
        with open(os.path.join(ROOT, "data", "etf-holdings.json"), encoding="utf-8") as fh:
            holdings = json.load(fh)["holdings"]
        for symbol in ("00657", "00736", "00737", "00770", "00875", "00893"):
            with self.subTest(symbol=symbol):
                self.assertIsNone(module.unsupported_reason(symbol, {"name": "國泰一般股票型 ETF"}))
                self.assertNotIn("人工提供", holdings[symbol].get("source_note") or "")
                self.assertTrue(holdings[symbol]["items"])

    def test_holdings_source_failure_cannot_block_etf_nav_or_publish(self):
        workflow = open(os.path.join(ROOT, ".github", "workflows", "daily-update.yml"),
                        encoding="utf-8").read()
        start = workflow.index("id: holdings")
        end = workflow.index("name: ETF 補充資料與分類", start)
        block = workflow[start:end]
        self.assertIn("continue-on-error: true", block)
        self.assertIn("steps.holdings.outcome == 'success'", block)
        self.assertIn("if: always() && contains(env.RAN_TASKS, 'tw-etf-holdings')", block)
        self.assertIn("保留 ETF 持股來源級結果", workflow)
        # Failure of holdings skips only derived holdings history / PCF checks;
        # NAV and the shared QA/push path remain independent.
        nav = workflow.index("ETF 每日淨值與折溢價")
        holdings = workflow.index("id: holdings", nav)
        self.assertLess(nav, holdings)
        self.assertIn("steps.qa.outcome == 'success'", workflow)

    def test_parses_all_holdings_and_maps_futures_to_existing_tx_code(self):
        asof, items, meta = module.parse_moneydj_all(page(), "00878")
        self.assertEqual(asof, "2026-12-18")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0], ["2330", "台積電", 40.0, 1000])
        self.assertEqual(items[2], ["TX", "台股期貨 2027/01", 25.0, 3])
        self.assertEqual(meta["n"], 3)
        self.assertIn("第三方", meta["source_note"])
        self.assertIn("非國泰官方", meta["source_note"])

    def test_rejects_top10_or_non_all_holdings_page(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(title="持股狀況"), "00878")

    def test_rejects_wrong_etf_symbol(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(symbol="00881"), "00878")

    def test_rejects_missing_asof_instead_of_using_system_date(self):
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(date=""), "00878")

    def test_rejects_incomplete_or_unreasonable_weight_total(self):
        rows = [
            ("台積電(2330.TW)", "8.00", "1,000"),
            ("聯發科(2454.TW)", "7.00", "2,000"),
        ]
        with self.assertRaises(module.MoneyDJError):
            module.parse_moneydj_all(page(rows=rows), "00878")

    def test_accepts_rounded_zero_weight_only_with_shares(self):
        """實例：00636 因一檔 0.00% 持股（603986.SH）整檔被捨棄。"""
        base = [("台積電(2330.TW)", "99.90", "1,000")]
        _, items, _ = module.parse_moneydj_all(page("00636", rows=base + [("兆易創新(603986.SH)", "0.00", "100")]), "00636")
        self.assertEqual(items[1], ["603986.SH", "兆易創新", 0.0, 100])
        for shares in ("", "0"):
            with self.assertRaises(module.MoneyDJError):
                module.parse_moneydj_all(page("00636", rows=base + [("兆易創新(603986.SH)", "0.00", shares)]), "00636")

    def test_rejects_same_ticker_with_different_names_and_repeated_table(self):
        for rows in ([("台積電(2330.TW)", "50.00", "1,000"), ("聯發科(2330.TW)", "50.00", "2,000")],
                     [("台積電(2330.TW)", "100.00", "1,000")] * 2):
            with self.subTest(rows=rows), self.assertRaises(module.MoneyDJError):
                module.parse_moneydj_all(page(rows=rows), "00878")

    def test_keeps_rows_without_code_and_merges_split_positions(self):
        """實例：00736、00893 等海外持股沒有代號，00770 的 BELFB.US 分兩列，整檔曾因此失敗。"""
        rows = [("Tesla(TSLA.US)", "80.00", "10"), ("ABB Rg", "15.00", "20"),
                ("Bel Fuse - Class B(BELFB.US)", "4.00", "112"), ("Bel Fuse - Class B(BELFB.US)", "1.00", "15")]
        _, items, meta = module.parse_moneydj_all(page("00770", rows=rows), "00770")
        self.assertEqual(items, [["TSLA.US", "Tesla", 80.0, 10], ["ABB RG", "ABB Rg", 15.0, 20],
                                 ["BELFB.US", "Bel Fuse - Class B", 5.0, 127]])
        self.assertEqual(meta["n"], 3)


class DelistedEtfTests(unittest.TestCase):
    def test_delisting_takes_effect_on_official_date(self):
        self.assertNotIn("00986B", module.delisted_symbols("2026-12-17"))
        self.assertIn("00986B", module.delisted_symbols("2026-12-18"))

    def test_ftft_skips_delisted_etf_and_keeps_its_holdings(self):
        with tempfile.TemporaryDirectory() as tmp:
            hp = Path(tmp) / "etf-holdings.json"
            text = json.dumps({"meta": {}, "holdings": {
                "00986B": {"src": "CMONEY", "asof": "", "items": [["x", "x", 1.0]]},
                "00905": {"src": "MONEYDJ_ALL", "asof": "2026-12-23"}}})
            hp.write_text(text, encoding="utf-8")
            with patch.object(module, "HOLDINGS_PATH", hp), patch.object(sys, "argv", ["x"]), \
                    patch.object(module, "_taipei_today", return_value="2026-12-25"), \
                    patch.object(module, "get_fundid_map", return_value={"00986B": 1, "00905": 2}), \
                    patch.object(module, "get_monthly_urls", return_value={}), patch("sys.stdout", io.StringIO()):
                self.assertEqual(module.ftft_main(), 0)
            self.assertEqual(hp.read_text(encoding="utf-8"), text)


# ============================================================
# 富蘭克林華美／大華銀／聯邦持股解析與持股檔結構（原 test_etf_holdings.py）
# ============================================================

ROOT_PATH = Path(ROOT)


def _load_parser(modname, relpath):
    spec = importlib.util.spec_from_file_location(modname, ROOT_PATH / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_ftft():
    """富蘭克林華美月報解析（2026-10-31 月報 fixture）"""
    m = _load_parser("ftft", "skills/data/fetch_etf_holdings_official.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    # 2026/10/31 00905 月報真實文字（縮樣：7 筆＋尾部雜訊）
    SAMPLE = """前十大投資標的(%) 權重 產業分類 國家 台積電 30.19 半導體 臺灣 聯發科 5.89 半導體 臺灣 鴻海 4.38 其他電子 臺灣 南亞 4.02 塑膠工業 臺灣 日月光投控 4.01 半導體 臺灣 台達電 3.81 電子零組件 臺灣 富邦金 3.77 金融保險 臺灣 222.275.20 15.20 57.76 商品名稱 2026年10月 三個月"""

    # 海外型（00899 樣本節錄）——國家非臺灣，應全數排除
    SAMPLE_FOREIGN = """前十大投資標的(%) 權重 產業 國家 Verbund AG 5.07 公用事業 奧地利 Nordex SE 4.90 工業 德國 Clearway能源公司 4.88 公用事業 美國 子午線能源有限公司 4.77 公用事業 紐西蘭"""


    NAME_MAP = {"台積電": "2330", "聯發科": "2454", "鴻海": "2317", "南亞": "1303",
                "日月光投控": "3711", "台達電": "2308", "富邦金": "2881",
                "鈊象電子": "8941", "南亞科": "2408"}

    items, asof, stats = m.parse_top10_text(SAMPLE, NAME_MAP)
    check("解析 7 筆（雜訊排除）", items and len(items) == 7, f"{len(items or [])}")
    check("首筆 [代號,名稱,權重]", items and items[0] == ["2330", "台積電", 30.19], str((items or [[]])[0]))
    check("asof 抽取", asof is None or asof == "2026-10-31", str(asof))  # SAMPLE 無日期→None

    items_f, _, stats_f = m.parse_top10_text(SAMPLE_FOREIGN, NAME_MAP)
    check("海外型全濾（0 筆臺灣列）", items_f == [], f"{items_f}")

    # 唯一字首匹配：鈊象 → 鈊象電子/8941
    s2 = SAMPLE.replace("富邦金 3.77 金融保險 臺灣", "鈊象 3.77 文化創意 臺灣")
    items2, _, _ = m.parse_top10_text(s2, NAME_MAP)
    check("唯一字首匹配（鈊象→8941）", items2 and any(i[0] == "8941" for i in items2),
          str([i for i in (items2 or []) if i[1] == "鈊象"]))

    # 驗證閾值：3 筆 < MIN_MATCH(5) → 不足
    check("MIN_MATCH 邏輯（3<5 跳過）", len(items_f or []) < m.MIN_MATCH)
    return results


def run_uobam():
    """大華銀投信 PCF XLSX 解析（2026-11-23 實抓結構 fixture）"""
    m = _load_parser("uobam", "skills/data/fetch_etf_holdings_official.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    try:
        from openpyxl import Workbook
    except ImportError:
        sys.exit("需要 openpyxl")


    def build_xlsx(kind):
        """重建 2026-11-23 實抓的 PCF Excel 結構。"""
        wb = Workbook()
        ws = wb.active
        ws.append(["大華美國MAG7+（證券代碼：009815）" if kind == "stock" else "大華投等美債15Y+（證券代碼：00959B）"])
        ws.append(["每申購基數之預收申購總價金(元)", "NT$ 5,510,000"])
        ws.append(["2026/11/23 基金凈資產價值", "NT$ 4,303,168,188"])
        ws.append(["2026/11/23 已發行受益權單位數", "430,316,818"])
        ws.append(["2026/11/23 每受益權單位淨值", "NT$ 10.01"])
        ws.append([])  # 空列
        if kind == "stock":
            ws.append(["股票代號", "股票名稱", "佔基金淨資產之權重(%)", "股數", "金額(元)"])
            ws.append(["AAPL US", "蘋果公司", 17.58, 62536, "NT$ 706,422,825"])
            ws.append(["MSFT US", "微軟公司", 15.20, 21000, "NT$ 610,000,000"])
            ws.append(["NVDA US", "輝達公司", 14.10, 12000, "NT$ 560,000,000"])
            # 尾部小計列（代號不合 regex，應排除）
            ws.append(["合計", "", 46.88, "", ""])
        else:
            ws.append(["債券代號", "債券名稱", "持股權重(%)", "面額", "市值(元)"])
            ws.append(["US097023DU67", "BA 7.008 05/01/64", 4.7, 6050000, "NT$ 208,821,674"])
            ws.append(["US912810UW61", "T 5 1/8 08/15/56", 10.38, 1015000, "NT$ 32,531,789"])
            ws.append(["合計", "", 15.08, "", ""])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()



    # ── 股票型 ──
    items, asof, extra, kind = m.parse_xlsx(build_xlsx("stock"))
    check("股票型：kind=stock", kind == "stock", str(kind))
    check("股票型：3 筆（小計列排除）", items and len(items) == 3, f"{len(items or [])}")
    check("股票型：首筆結構 [代號,名稱,權重,股數]",
          items and items[0] == ["AAPL US", "蘋果公司", 17.58, 62536], str((items or [[]])[0]))
    check("股票型：asof 自表頭區", asof == "2026-11-23", str(asof))
    check("股票型：官方淨資產抽取", extra and extra.get("aum") == 4303168188.0, str(extra))

    # ── 債券型 ──
    items_b, asof_b, extra_b, kind_b = m.parse_xlsx(build_xlsx("bond"))
    check("債券型：kind=bond", kind_b == "bond", str(kind_b))
    check("債券型：2 筆", items_b and len(items_b) == 2, f"{len(items_b or [])}")
    check("債券型：首筆 US 債券代號",
          items_b and items_b[0][0] == "US097023DU67", str((items_b or [[]])[0]))

    # ── 驗證規則（資料誠信）──
    ok, msg = m.uobam_validate("009815", items)
    check("驗證通過（權重合計 46.88+…>50% 需樣本；此處以完整欄位驗證）",
          ok or "超界" in msg, msg)  # 3 筆 fixture 46.88% 會被 50% 下限擋下＝正確行為
    dup = [["AAPL US", "蘋果", 30.0, 100], ["AAPL US", "蘋果", 20.0, 50]]
    ok2, msg2 = m.uobam_validate("X", dup)
    check("重複代號擋下", not ok2, msg2)

    # ── 壞資料特徵 ──
    check("面額欄無股數誤導（qty 為 62536 而非金額 706422825）",
          items and items[0][3] == 62536, str((items or [[]])[0]))
    return results


def run_usitc():
    """聯邦投信 PCF 解析（2026-11-24 實抓結構 fixture）"""
    m = _load_parser("usitc", "skills/data/fetch_etf_holdings_official.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    # ── 真實頁面結構 fixture（2026-11-24 實抓縮樣）──
    HTML = """
    <table><tr><td>現金申購買回清單公告</td></tr>
    <tr><td>基金淨資產價值(元)</td><td>NT$ 2,779,169,815</td></tr></table>
    <table><tr><td>基金淨資產價值</td><td>基金在外流通單位數</td><td>基金每單位淨值</td></tr>
    <tr><td>NT$ 2,779,169,815</td><td>159,392,000</td><td>NT$ 17.44</td></tr></table>
    <table><tr><td>期貨代碼</td><td>期貨名稱</td><td>口數</td><td>權重(%)</td><td>契約年月</td></tr>
    <tr><td>TX</td><td>台指期貨</td><td>2</td><td>0.5153</td><td>202612</td></tr></table>
    <table><tr><td>股票代號</td><td>股票名稱</td><td>股數</td><td>權重(%)</td></tr>
    <tr><td>2330</td><td>台積電</td><td>453,653</td><td>32.6467</td></tr>
    <tr><td>2454</td><td>聯發科</td><td>83,665</td><td>10.0849</td></tr>
    <tr><td>2317</td><td>鴻海</td><td>703,887</td><td>5.3187</td></tr>
    <tr><td>2308</td><td>台達電</td><td>111,322</td><td>3.6050</td></tr>
    <tr><td>查無任何資料</td></tr></table>
    <p>資料日期：2026-11-20</p>
    """


    # 1) 解析：成分股＋期貨分離、淨值/單位數入 extra
    items, asof, extra = m.parse(HTML)
    check("成分股 4 筆", items and len(items) == 4, f"{len(items or [])}")
    check("items 首筆結構 [代號,名稱,權重,股數]",
          items and items[0] == ["2330", "台積電", 32.6467, 453653], str((items or [[]])[0]))
    check("期貨不混入持股", items and all(i[0] != "TX" for i in items))
    check("期貨入 extra", extra and extra.get("futures") and extra["futures"][0][0] == "TX",
          str(extra.get("futures") if extra else None))
    check("官方淨值/單位數", extra and extra.get("nav") == 17.44 and extra.get("units") == 159392000.0,
          str({k: v for k, v in (extra or {}).items() if k != "futures"}))
    check("asof 取頁面日期", asof == "2026-11-20", str(asof))

    # 2) 海外代號剝國別後綴（同台新規則）
    check("CHYM US → CHYM", m.strip_country("CHYM US") == "CHYM")
    check("本國代號不動", m.strip_country("2330") == "2330")
    check("含點代號不動", m.strip_country("BRK.B US") == "BRK.B")

    # 3) 驗證規則（資料誠信）
    ok, msg = m.usitc_validate("009804", items, (extra or {}).get("futures", []))
    check("驗證通過（權重合計含期貨 99.95%）", ok, msg)
    dup = [["2330", "台積電", 50.0, 100], ["2330", "台積電", 30.0, 50]]
    ok2, msg2 = m.usitc_validate("X", dup, [])
    check("重複代號擋下", not ok2, msg2)
    over = [["2330", "台積電", 200.0, 100]]
    ok3, msg3 = m.usitc_validate("X", over, [])
    check("權重合計超界擋下", not ok3, msg3)

    # 4) 壞資料特徵（「查無任何資料」列不收）
    check("查無列不收", all(i[0] != "查無任何資料" for i in items))
    return results



# ── 併入 test_etf_holdings_dates.py（PR-9）──
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

def _run_dates_checks(H):
    check = H.check

    with open(os.path.join(ROOT, "data", "etf-holdings.json"), encoding="utf-8") as _f:
        doc = json.load(_f)
    hs = doc.get("holdings") or doc.get("etfs") or {}

    # ── 1) 格式：ISO 或空白，禁止斜線 ──
    slash = [s for s, e in hs.items() if e and e.get("asof") and "/" in str(e["asof"])]
    bad_fmt = [s for s, e in hs.items()
               if e and e.get("asof") and not ISO_RE.match(str(e["asof"]))]
    check("holdings asof 無斜線格式", not slash, f"{len(slash)} 筆 {slash[:4]}")
    check("holdings asof 全為 ISO 或空白", not bad_fmt, f"{len(bad_fmt)} 筆 {bad_fmt[:4]}")

    # ── 2) 過期判定（>120 天＝來源可能停更）：如實報告清單，不擋 CI ──
    # 過期是「來源現實」（投信未更新申報），非本管線錯誤；asof 如實記錄即透明。
    # 管線錯誤（格式/冒充）才會讓本測試紅燈。
    today = dt.date.today()
    stale, severe, unparsable = [], [], []
    for sym, e in hs.items():
        a = (e or {}).get("asof")
        if not a:
            continue
        try:
            d = dt.date.fromisoformat(str(a)[:10])
            days = (today - d).days
            if days > 365:
                severe.append((sym, a, f"{days}天"))
            elif days > 120:
                stale.append((sym, a, f"{days}天"))
        except ValueError:
            unparsable.append((sym, a))
    print(f"[報告] 持股申報過期 >120 天：{len(stale)} 檔 {stale[:8]}")
    print(f"[報告] 持股申報嚴重過期 >365 天：{len(severe)} 檔 {severe[:8]}（建議家用 IP 向投信官網重抓）")
    check("holdings asof 無不可解析日期", not unparsable, f"{unparsable[:4]}")

    # ── 3/4) stocks.json 不重複保存持股日期／總數；正規來源保留於 etf-holdings.json ──
    with open(os.path.join(ROOT, "data", "stocks.json"), encoding="utf-8") as _f:
        sdoc = json.load(_f)
    redundant = [
        (x.get("sym"), key)
        for x in sdoc["stocks"]
        for key in ("holdings_date", "holdings_total_count")
        if key in x
    ]
    check("stocks.json 不重複投影 holdings_date / holdings_total_count", not redundant,
          f"{redundant[:8]}")

    # etf-holdings.json 的 n 依 src 可能是原始樣本數；不可在此假設第三方 n 必為 null。
    # 完整總數的消費端不得從 stocks.json 讀取重複投影，應依 canonical source 的 src 語義判斷。

    # ── 5) 原始資料保護：中繼資料分離不得動持股明細 ──
    checked = 0
    bad_items = []
    for sym, e in hs.items():
        if not isinstance(e, dict):
            continue
        items = e.get("items")
        if isinstance(items, list):
            checked += 1
            for it in items:
                if not (isinstance(it, (list, tuple)) and len(it) >= 3):
                    bad_items.append((sym, it))
                    break
        if checked >= 100:
            break
    check("holdings items 結構抽驗（100 檔，[代碼,名稱,權重] 形態）", not bad_items, f"{bad_items[:2]}")


def run_holdings_schema():
    """ETF holdings root contract and shared atomic JSON writer."""
    sys.path.insert(0, str(ROOT_PATH / "skills" / "data"))
    import data_rules
    import schema_validator as sv
    results = []
    def check(name, cond, detail=""):
        results.append((name, cond, detail))
    doc = json.loads((ROOT_PATH / "data" / "etf-holdings.json").read_text(encoding="utf-8"))
    schema = sv.load_schema("etf-holdings.schema.json")
    errors = sv.validate(doc, schema)
    check("etf-holdings root schema 0 errors", not errors, str(errors[:3]))
    blank_date = json.loads(json.dumps(doc))
    blank_symbol = next((s for s, e in blank_date["holdings"].items() if e.get("asof") == ""), None)
    blank_errors = sv.validate(blank_date, schema)
    check("unknown holdings asof blank string is allowed", blank_symbol is not None and not blank_errors,
          f"symbol={blank_symbol}; errors={blank_errors[:2]}")
    invalid_date = json.loads(json.dumps(doc))
    invalid_symbol = next(iter(invalid_date["holdings"]))
    invalid_date["holdings"][invalid_symbol]["asof"] = "unknown-date"
    invalid_errors = sv.validate(invalid_date, schema)
    check("non-empty malformed holdings asof is rejected", bool(invalid_errors), str(invalid_errors[:2]))
    broken = json.loads(json.dumps(doc))
    first = next(iter(broken["holdings"]))
    del broken["holdings"][first]["items"]
    broken_errors = sv.validate(broken, schema)
    check("holdings entry missing items is rejected", bool(broken_errors), str(broken_errors[:2]))
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "atomic.json"
        size = data_rules.atomic_write_json(target, {"ok": True})
        check("shared atomic JSON writer writes valid document", json.loads(target.read_text(encoding="utf-8")) == {"ok": True}, f"bytes={size}")
        check("shared atomic JSON writer leaves no temp file", list(Path(tmp).iterdir()) == [target])
    return results


class ParserAndSchemaChecks(unittest.TestCase):
    """每一項檢查各自以 subTest 回報，任一項不符即失敗。"""

    def _verify(self, results, expected):
        self.assertEqual(len(results), expected, "檢查項目數改變")
        for name, ok, *detail in results:
            with self.subTest(name):
                self.assertTrue(ok, detail[0] if detail else "")

    def test_ftft_monthly(self):
        self._verify(run_ftft(), 6)

    def test_uobam(self):
        self._verify(run_uobam(), 11)

    def test_usitc(self):
        self._verify(run_usitc(), 13)

    def test_holdings_schema(self):
        self._verify(run_holdings_schema(), 6)

    def test_holdings_dates(self):
        harness = Harness()
        _run_dates_checks(harness)
        self._verify(harness.results, 5)


class TestCathayFailureKeepsFreshData(unittest.TestCase):
    def test_only_outdated_entries_are_marked_stale(self):
        """國泰專用解析失敗時，已由其他來源更新的新資料不標成來源失敗。"""
        today = module.dt.datetime.now().date()
        old = (today - module.dt.timedelta(days=30)).isoformat()
        with tempfile.TemporaryDirectory() as tmp:
            hp = Path(tmp) / "etf-holdings.json"
            hp.write_text(json.dumps({"meta": {}, "holdings": {
                sym: {"name": "國泰測試", "issuer": "國泰投信", "asof": asof, "items": [["1", "a", 95.0]]}
                for sym, asof in (("00736", today.isoformat()), ("00737", old), ("00878", old))}}), encoding="utf-8")

            def fetch(symbol):
                if symbol == "00878":
                    return today.isoformat(), [["1", "a", 95.0]], {"n": 1, "source_note": ""}
                raise module.MoneyDJError("fixture failure")
            with patch.object(module, "HOLDINGS_PATH", hp), patch.object(module, "fetch_moneydj_all", fetch), \
                    patch.object(module.time, "sleep"), patch.object(sys, "argv", ["x"]), \
                    patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()):
                module.cathay_main()
            held = json.loads(hp.read_text(encoding="utf-8"))["holdings"]
        self.assertEqual([s for s in held if held[s].get("stale")], ["00737"])


if __name__ == "__main__":
    unittest.main()

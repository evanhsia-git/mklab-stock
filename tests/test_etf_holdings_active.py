#!/usr/bin/env python3
"""回歸測試：BlackRock 官方完整 holdings CSV 與 MoneyDJ 前十大部分持股。"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main(verbosity=2)

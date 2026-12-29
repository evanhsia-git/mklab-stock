#!/usr/bin/env python3
"""ETF NAV：官方 MIS 優先、MoneyDJ 缺漏備援與來源日期標記；PCF 淨值核對日期。"""
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import types

# QA runner 不一定安裝 requests；以可替換的 stub 測試 parser，不新增依賴。
try:
    import requests as _requests  # noqa: F401
except ImportError:
    # stub 必須含 exceptions 命名空間：fetch_etf_nav 以
    # requests.exceptions.RequestException 判斷重試（ConnectionError 為其子類）
    class _StubRequestException(Exception):
        pass

    class _StubConnectionError(_StubRequestException):
        pass

    sys.modules["requests"] = types.SimpleNamespace(
        get=None,
        exceptions=types.SimpleNamespace(
            RequestException=_StubRequestException,
            ConnectionError=_StubConnectionError))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import fetch_etf_nav as nav  # noqa: E402


class TestMoneyDJParser(unittest.TestCase):
    @patch.object(nav.requests, "get")
    def test_parse_na_row_and_valid_rows_without_fabricating_nav(self, get):
        response = Mock(status_code=200, text="""<html><table>
          <tr><th>日期</th><th>淨值</th><th>市價</th><th>折溢價(%)</th></tr>
          <tr><td>2026/12/02</td><td>N/A</td><td>64.45</td><td>N/A</td></tr>
          <tr><td>2026/12/01</td><td>66.04</td><td>65.90</td><td>-0.21</td></tr>
        </table></html>""")
        get.return_value = response
        rows = nav.fetch_moneydj_30d("00690")
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["nav"])
        self.assertEqual(rows[1]["nav"], 66.04)
        self.assertEqual(rows[1]["date"], "2026-12-01")

    @patch.object(nav.requests, "get")
    def test_parser_rejects_non_finite_nav_values(self, get):
        response = Mock(status_code=200, text="""<html><table>
          <tr><td>2026/12/03</td><td>NaN</td><td>64.45</td><td>0</td></tr>
          <tr><td>2026/12/02</td><td>Infinity</td><td>64.45</td><td>0</td></tr>
          <tr><td>2026/12/01</td><td>-Infinity</td><td>64.45</td><td>0</td></tr>
        </table></html>""")
        get.return_value = response
        rows = nav.fetch_moneydj_30d("00911")
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row["nav"] is None for row in rows))





class TestMoneyDJDiagnostics(unittest.TestCase):
    @patch.object(nav.requests, "get")
    def test_http_error_is_reported_not_silently_discarded(self, get):
        get.return_value = Mock(status_code=403, text="")
        diagnostics = {}
        rows = nav.fetch_moneydj_30d("00913", diagnostics)
        self.assertEqual(rows, [])
        self.assertEqual(diagnostics["00913"]["status"], "HTTP_ERROR")
        self.assertEqual(diagnostics["00913"]["http_status"], 403)

    def test_stale_nav_is_classified_without_fabricating_snapshot(self):
        diagnostics = {}
        records, _ = nav.build_moneydj_fallback(
            {"0050": {"record_date": "2026-12-03", "nav": 100}},
            {"etfs": [{"sym": "00911", "issuer": "兆豐投信"}]},
            fetcher=lambda _: [{"date": "2026-11-17", "nav": 45.0, "close": 44.0, "premium_pct": None}],
            diagnostics=diagnostics,
        )
        self.assertEqual(records, {})
        self.assertEqual(diagnostics["00911"]["status"], "STALE_OR_FUTURE")
        self.assertEqual(diagnostics["00911"]["latest_valid_date"], "2026-11-17")

    def test_nav_not_published_is_distinct_from_request_error(self):
        diagnostics = {}
        records, _ = nav.build_moneydj_fallback(
            {"0050": {"record_date": "2026-12-03", "nav": 100}},
            {"etfs": [{"sym": "00957B", "issuer": "兆豐投信"}]},
            fetcher=lambda _: [{"date": "2026-12-03", "nav": None, "close": 12.9, "premium_pct": None}],
            diagnostics=diagnostics,
        )
        self.assertEqual(records, {})
        self.assertEqual(diagnostics["00957B"]["status"], "NAV_NOT_PUBLISHED")

    @patch.object(nav.requests, "get")
    def test_http_200_with_unparseable_page_is_classified(self, get):
        get.return_value = Mock(status_code=200, text="<html>changed layout</html>")
        diagnostics = {}
        self.assertEqual(nav.fetch_moneydj_30d("00913", diagnostics), [])
        self.assertEqual(diagnostics["00913"]["status"], "PARSE_EMPTY")


class TestFallbackSelection(unittest.TestCase):
    def test_only_missing_mega_symbols_and_latest_valid_non_stale_nav(self):
        official = {
            "0050": {"record_date": "2026-12-03", "nav": 100, "source": "TWSE_MIS"},
            "00690": {"record_date": "2026-12-03", "nav": 60, "source": "TWSE_MIS"},
        }
        meta = {"etfs": [
            {"sym": "00690", "issuer": "兆豐國際證券投資信託股份有限公司"},
            {"sym": "00911", "issuer": "兆豐國際證券投資信託股份有限公司"},
            {"sym": "00420A", "issuer": "野村證券投資信託股份有限公司"},
        ]}
        calls = []
        def fake_fetch(sym):
            calls.append(sym)
            if sym == "00911":
                return [
                    {"date": "2026-12-02", "nav": None, "close": 44.07, "premium_pct": None},
                    {"date": "2026-12-01", "nav": 45.34, "close": 43.32, "premium_pct": -4.46},
                ]
            return []
        records, history = nav.build_moneydj_fallback(official, meta, fetcher=fake_fetch)
        self.assertEqual(calls, ["00911"])
        self.assertEqual(records["00911"]["nav"], 45.34)
        self.assertEqual(records["00911"]["record_date"], "2026-12-01")
        self.assertEqual(records["00911"]["source"], "MONEYDJ")
        self.assertEqual(records["00911"]["source_url"],
                         "https://www.moneydj.com/etf/x/basic/basic0003.xdjhtm?etfid=00911.tw")
        self.assertIn("00911", history)

    def test_reject_future_or_stale_rows_and_preserve_mis_precedence(self):
        official = {"00690": {"record_date": "2026-12-03", "nav": 60}}
        meta = {"etfs": [{"sym": "00911", "issuer": "兆豐投信"}]}
        records, _ = nav.build_moneydj_fallback(
            official, meta,
            fetcher=lambda _: [
                {"date": "2026-12-04", "nav": 70, "close": 70, "premium_pct": 0},
                {"date": "2026-11-20", "nav": 65, "close": 65, "premium_pct": 0},
            ],
            max_age_days=7)
        self.assertEqual(records, {})

    def test_no_official_baseline_does_not_infer_fallback_freshness(self):
        records, history = nav.build_moneydj_fallback(
            {}, {"etfs": [{"sym": "00911", "issuer": "兆豐投信"}]},
            fetcher=lambda _: [{"date": "2026-12-03", "nav": 45, "close": 45, "premium_pct": 0}])
        self.assertEqual(records, {})
        self.assertEqual(history, {})


class TestMoneyDJNonFiniteFallback(unittest.TestCase):
    def test_non_finite_nav_values_are_not_accepted_as_snapshot(self):
        diagnostics = {}
        records, history = nav.build_moneydj_fallback(
            {"0050": {"record_date": "2026-12-03", "nav": 100}},
            {"etfs": [{"sym": "00911", "issuer": "兆豐投信"}]},
            fetcher=lambda _: [
                {"date": "2026-12-03", "nav": float("nan")},
                {"date": "2026-12-02", "nav": float("inf")},
                {"date": "2026-12-01", "nav": float("-inf")},
            ],
            diagnostics=diagnostics,
        )
        self.assertEqual(records, {})
        self.assertEqual(history, {})
        self.assertEqual(diagnostics["00911"]["status"], "NAV_NOT_PUBLISHED")

    def test_history_upsert_skips_non_finite_and_non_positive_nav(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = nav.HISTORY_DIR
            nav.HISTORY_DIR = __import__("pathlib").Path(tmp)
            try:
                written = nav.upsert_moneydj("00911", [
                    {"date": "2026-12-03", "nav": float("nan")},
                    {"date": "2026-12-02", "nav": float("inf")},
                    {"date": "2026-12-01", "nav": float("-inf")},
                    {"date": "2026-11-30", "nav": 0},
                    {"date": "2026-11-29", "nav": -1},
                    {"date": "2026-11-28", "nav": 45.6, "close": 45.0, "premium_pct": -1.3},
                ])
                self.assertEqual(len(written), 1)
                csv_path = nav.HISTORY_DIR / "2026-11.csv"
                rows = csv_path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(rows), 2)
                self.assertIn("45.6", rows[1])
                self.assertIn("MONEYDJ", rows[1])
            finally:
                nav.HISTORY_DIR = old_dir


class TestHistoryProvenance(unittest.TestCase):
    def test_moneydj_upsert_keeps_source_and_does_not_overwrite_existing_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = nav.HISTORY_DIR
            nav.HISTORY_DIR = __import__("pathlib").Path(tmp)
            try:
                nav.HISTORY_DIR.mkdir(parents=True, exist_ok=True)
                p = nav.HISTORY_DIR / "2026-12.csv"
                p.write_text("record_date,etf_code,nav,close,premium_discount_pct,prev_nav,source\n"
                             "2026-12-01,00911,44,43,0,43.5,TWSE_MIS\n", encoding="utf-8")
                written = nav.upsert_moneydj("00911", [
                    {"date": "2026-12-01", "nav": 45, "close": 44, "premium_pct": 0.1},
                    {"date": "2026-12-02", "nav": 46, "close": 45, "premium_pct": 0.2},
                ])
                rows = p.read_text(encoding="utf-8").splitlines()
                self.assertEqual(rows[1].split(",")[-1], "TWSE_MIS")
                self.assertEqual(rows[2].split(",")[-1], "MONEYDJ")
                self.assertIn("+1", written[0])
            finally:
                nav.HISTORY_DIR = old_dir



def _mis_response(status=200):
    """TWSE MIS 重試測試的假回應（自 test_etf_nav_fetch_retry 整併）。"""
    return types.SimpleNamespace(
        status_code=status,
        json=lambda: {"a1": [{"msgArray": [{
            "a": "0050", "f": "100.5", "e": "100.2",
            "g": "-0.30", "h": "100.0", "i": "20261208",
        }]}]},
    )


# --- 以下自 test_etf_nav_fetch_retry.py 整併（MIS 暫時性錯誤重試，2026-12-11 tests 瘦身 PR-1）---

class TestMisRequestRetry(unittest.TestCase):
    def test_connection_reset_then_success(self):
        with patch.object(
            nav.requests, "get",
            side_effect=[nav.requests.exceptions.ConnectionError("reset"), _mis_response()],
        ) as get, patch.object(nav.time, "sleep") as sleep:
            records = nav.fetch_all()
        self.assertIn("0050", records)
        self.assertEqual(records["0050"]["nav"], 100.5)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_temporary_http_error_then_success(self):
        with patch.object(nav.requests, "get", side_effect=[_mis_response(503), _mis_response()]) as get, \
             patch.object(nav.time, "sleep") as sleep:
            records = nav.fetch_all()
        self.assertIn("0050", records)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_connection_errors_exhaust_retries_without_data(self):
        with patch.object(
            nav.requests, "get",
            side_effect=nav.requests.exceptions.ConnectionError("reset"),
        ) as get, patch.object(nav.time, "sleep") as sleep:
            records = nav.fetch_all()
        self.assertEqual(records, {})
        self.assertEqual(get.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])

    def test_non_retryable_http_error_fails_immediately(self):
        with patch.object(nav.requests, "get", return_value=_mis_response(403)) as get, \
             patch.object(nav.time, "sleep") as sleep:
            records = nav.fetch_all()
        self.assertEqual(records, {})
        get.assert_called_once()
        sleep.assert_not_called()


# ═══ PCF 淨值核對日期（原 test_verify_pcf_nav） ═══
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_pcf_nav as v  # noqa: E402

HOL = frozenset({"2026-12-25"})


class PublishedNavTests(unittest.TestCase):
    def test_uses_previous_published_navs_not_same_day(self):
        history = {("X", "2026-12-24"): {"nav": "18.21", "prev_nav": "17.81"},
                   ("X", "2026-12-23"): {"nav": "17.81", "prev_nav": "18.56"}}
        self.assertEqual(v.published_navs("X", "2026-12-24", None, history, HOL),
                         [("D-1", 17.81), ("D-2", 18.56)])

    def test_falls_back_to_latest_snapshot_and_skips_when_missing(self):
        latest = {"record_date": "2026-12-24", "nav": 18.21, "prev_nav": 17.81}
        self.assertEqual(v.published_navs("X", "2026-12-24", latest, {}, HOL), [("D-1", 17.81)])
        self.assertEqual(v.published_navs("X", "2026-12-23", latest, {}, HOL), [])

    def test_previous_trading_day_skips_weekend_and_holiday(self):
        self.assertEqual(v.prev_trading_day("2026-12-28", HOL), "2026-12-24")


if __name__ == "__main__":
    unittest.main()

"""global 指數 chg_20d 窗口修正測試（2026-12-09，Ivan 授權 PR #67；同日第二輪補強）。

背景：2026-12-08 實查 indices.json——21 檔指數僅 FTSE 100 有 chg_20d，其餘（含 Nikkei 225）全 null。
根因：fetch_one 使用 yfinance history(period="1mo")——月初/含假日市場窗口常不足 21 個交易日，
     而 chg_20d 需要 >=21 筆（valid.iloc[-21]）。
修正：period 1mo→3mo（窗深足夠；chg_pct 仍取最後兩筆，不受影響）。

第二輪補強（2026-12-09 Ivan 指示）：
1. 正式程式提供可獨立測試的計算函式 fetch_data.calc_chg_20d()，fetch_one() 呼叫它——
   測試直接呼叫正式函式，不再複製計算公式。
2. yfinance 呼叫以 unittest.mock 驗證（period="3mo", interval="1d"），不連真實 Yahoo；
   覆蓋空資料／全 NaN／有效資料不足／fallback_yf 備援，且不影響 close/prev_close/chg_pct/as_of。
3. macro/indices 失敗分支補 chg_20d: None——每筆資料結構一致。
"""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import fetch_data  # noqa: E402
import v2_2_shared_writer as shared_writer  # noqa: E402
import importlib.util

FETCH = os.path.join(ROOT, "skills", "data", "fetch_data.py")


class CalcChg20dOfficialTests(unittest.TestCase):
    """直接驗證正式計算函式 fetch_data.calc_chg_20d（fetch_one 呼叫的同一個函式）。

    Phase 2（2026-12-09 Ivan 定案）：語意切換為 compute_periods.calc_chg_td_closes——
    基準=含最新在內的第 20 筆有效收盤（不再是第 21 筆）；<=0/NaN/Infinity 不佔有效筆數。"""

    def test_01_19_valid_closes_returns_none(self):
        # 19 筆有效收盤 < 20 → None（窗口不足，不得用 19 筆冒充）
        self.assertIsNone(fetch_data.calc_chg_20d([100.0 + i for i in range(19)]))

    def test_02_20_valid_closes_calculated(self):
        # 20 筆→有值（新語意）：基準=含最新在內的第 20 筆=closes[-20]=100，latest=119 → +19.0%
        self.assertEqual(fetch_data.calc_chg_20d([100.0 + i for i in range(20)]), 19.0)

    def test_03_21_valid_closes_calculated(self):
        # 21 筆→有值：基準=closes[-20]=100（第 2 筆），latest=120 → +20.0%
        self.assertEqual(fetch_data.calc_chg_20d([100.0] * 20 + [120.0]), 20.0)

    def test_04_22_valid_closes_uses_index_minus20(self):
        # 22 筆→基準為第 -20 筆（index 2）＝100（首筆 50 在 -22 位置）→ (110-100)/100 = +10.0%
        self.assertEqual(fetch_data.calc_chg_20d([50.0] + [100.0] * 20 + [110.0]), 10.0)

    def test_05_63_valid_closes_calculated(self):
        # 63 筆（3mo 窗口典型長度）→ 基準=第 -20 筆（90 段末位附近）＝90
        closes = [100.0] * 42 + [90.0] * 20 + [110.0]
        self.assertEqual(fetch_data.calc_chg_20d(closes), round((110.0 - 90.0) / 90.0 * 100, 2))

    def test_06_zero_base_excluded(self):
        # 基準收盤價為 0 → 0 不佔有效筆數（有效性規則排除 <=0）——有效序列只剩 1 筆 <20 → None
        self.assertIsNone(fetch_data.calc_chg_20d([0.0] * 20 + [110.0]))

    def test_07_nan_and_none_excluded(self):
        # 有 NaN/None 夾雜 → 排除後以有效序列計算
        closes = [50.0] + [None] * 5 + [float("nan")] + [100.0] * 20 + [110.0]
        # 有效序列＝50 + 100*20 + 110＝22 筆 → 基準為第 -20 筆有效值＝100
        self.assertEqual(fetch_data.calc_chg_20d(closes), 10.0)

    def test_08_none_or_empty_input_returns_none(self):
        self.assertIsNone(fetch_data.calc_chg_20d(None))
        self.assertIsNone(fetch_data.calc_chg_20d([]))

    def test_09_no_zero_filling(self):
        # 不得把缺失值填成 0：NaN 在序列開頭時被跳過，基準是第一筆有效值（若誤填 0 基準會變 0→None）
        closes = [float("nan")] + [100.0] * 20 + [110.0]
        self.assertEqual(fetch_data.calc_chg_20d(closes), 10.0)


class _FakeLog:
    """fetch_data.LOG 的最小替身（避免測試寫正式 fetch-log.json）。

    Phase 3 補強：warn 記錄訊息供洞偵測斷言（warnings 列表）。"""

    def __init__(self):
        self.stats = {"details": {}}
        self.warnings = []

    def info(self, *a, **k):
        pass

    def warn(self, *a, **k):
        self.warnings.append(" ".join(str(x) for x in a))

    def error(self, *a, **k):
        pass

    def finish(self, *a, **k):
        pass


def _mk_hist(closes, dates=None):
    """以收盤序列造 yfinance 風格 DataFrame（DatetimeIndex，Close 欄）。"""
    if dates is None:
        idx = pd.bdate_range("2026-09-01", periods=len(closes))
    else:
        idx = pd.to_datetime(dates)
    return pd.DataFrame({"Close": closes, "Open": closes, "High": closes, "Low": closes}, index=idx)


class FetchOneMockTests(unittest.TestCase):
    """以 mock 驗證 fetch_one/run_indices 的 yfinance 呼叫與 graceful degradation（不連真實 Yahoo）。"""

    def _run(self, ticker_cls, capture_log=False):
        """在 fake yfinance 環境跑 run_indices，回傳 (indices.json 內容, history 呼叫記錄)。"""
        calls = []

        class RecordingTicker(ticker_cls):
            def history(self, period=None, interval=None, keepna=False):
                calls.append((self.sym, period, interval))
                return super().history(period=period, interval=interval)

        fake_yf = types.SimpleNamespace(Ticker=RecordingTicker)
        tmp = tempfile.mkdtemp(prefix="idx20d_")
        cfg = {
            "markets": [{
                "indices": [
                    {"market": "JP", "name": "日經225", "yf": "^N225", "fallback_yf": "1329.T"},
                    {"market": "US", "name": "S&P500", "yf": "^GSPC"},
                ],
                "etfs": [],
            }],
            "macro": [
                {"id": "vix", "label": "VIX", "unit": "", "yf": "^VIX"},
                {"id": "usdjpy", "label": "美元日圓", "unit": "", "yf": "USDJPY=X", "fallback_yf": "JPY=X"},
            ],
        }
        with open(os.path.join(tmp, "indices-config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        log = _FakeLog()
        with mock.patch.dict(sys.modules, {"yfinance": fake_yf}), \
                mock.patch.object(fetch_data, "OUT", tmp), \
                mock.patch.object(shared_writer, "OUT", tmp), \
                mock.patch.object(fetch_data, "LOG", log):
            self.assertEqual(shared_writer.OUT, tmp, "Shared Writer 輸出目錄必須與 fetch_data.OUT 同步隔離")
            fetch_data.run_indices()
        out = json.load(open(os.path.join(tmp, "indices.json"), encoding="utf-8"))
        return (out, calls, log) if capture_log else (out, calls)

    def test_01_history_called_with_3mo_1d_no_real_network(self):
        # 正式程式必須以 period="3mo", interval="1d" 呼叫 history（mock 環境下不會連真實 Yahoo）
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist([100.0 + i for i in range(63)])

        out, calls = self._run(T)
        self.assertTrue(calls, "history 必須被呼叫")
        for sym, period, interval in calls:
            self.assertEqual((period, interval), ("3mo", "1d"),
                             f"{sym} 的 history 參數必須是 period=3mo, interval=1d")

    def test_02_success_fields_complete_including_chg_20d(self):
        # 63 筆有效：close/prev_close/chg_pct/chg_20d/as_of 全部存在——chg_pct 仍取最後兩筆不受影響
        closes = [100.0] * 42 + [90.0] * 20 + [110.0]

        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist(closes)

        out, _ = self._run(T)
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        self.assertEqual(row["close"], 110.0)
        self.assertEqual(row["prev_close"], 90.0)
        self.assertEqual(row["chg_pct"], 22.22)
        self.assertEqual(row["chg_20d"], 22.22)
        self.assertTrue(row["as_of"])

    def test_03_empty_history_falls_back(self):
        # 主代號空資料 → 嘗試 fallback_yf（備援機制不得破壞）→ 以 fallback 資料出值
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                if self.sym == "^N225":
                    return _mk_hist([])  # empty
                return _mk_hist([100.0] * 20 + [120.0])  # fallback 1329.T

        out, calls = self._run(T)
        syms = [c[0] for c in calls]
        self.assertIn("^N225", syms)
        self.assertIn("1329.T", syms, "主代號失敗必須嘗試 fallback_yf")
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        self.assertEqual(row["close"], 120.0)
        self.assertEqual(row["chg_20d"], 20.0)

    def test_04_all_nan_history_fallback_also_fails_structure_consistent(self):
        # 全 NaN → fallback 也失敗 → 失敗分支必須含 chg_20d: None（結構與成功分支一致）
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                if self.sym == "USDJPY=X":
                    return _mk_hist([float("nan")] * 30)  # 全 NaN
                return _mk_hist([])  # 其餘 empty

        out, _ = self._run(T)
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        for k in ("close", "prev_close", "chg_pct", "chg_20d", "as_of"):
            self.assertIn(k, row, f"失敗分支缺欄位 {k}")
            self.assertIsNone(row[k], f"失敗分支 {k} 必須為 None")
        m = out["macro"]["usdjpy"]
        self.assertIn("chg_20d", m, "macro 失敗分支必須含 chg_20d 欄位")
        self.assertIsNone(m["chg_20d"])

    def test_05_insufficient_bars_graceful_degradation(self):
        # 來源成功但有效資料不足 20 筆（Phase 2 語意：需含最新在內的 20 筆）：
        # close/chg_pct 有值、chg_20d=None——不得補 0、不得殘留舊值
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist([100.0 + i for i in range(19)])

        out, _ = self._run(T)
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        self.assertEqual(row["close"], 118.0)
        self.assertEqual(row["chg_pct"], round((118.0 - 117.0) / 117.0 * 100, 2))
        self.assertIsNone(row["chg_20d"], "有效筆數不足 20（Phase 2 語意）時 chg_20d 必須為 None")

    def test_06_macro_success_branch_carries_chg_20d(self):
        # macro 成功分支結構：chg_20d 由 rec 帶入
        closes = [100.0] * 42 + [50.0] * 20 + [40.0]

        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                if self.sym == "^VIX":
                    return _mk_hist(closes)
                return _mk_hist([])

        out, _ = self._run(T)
        m = out["macro"]["vix"]
        self.assertEqual(m["value"], 40.0)
        self.assertIn("chg_20d", m)
        self.assertEqual(m["chg_20d"], round((40.0 - 50.0) / 50.0 * 100, 2))


    # ── Phase 3 補強（Ivan）：洞偵測三條件＋有效收盤筆數口徑 ──

    def test_10_hole_detect_warns_when_close_chgpt_valid_chg20d_none(self):
        # close 有效＋chg_pct 有效＋chg_20d=None（19 筆有效 <20）→ 必須警告
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist([100.0 + i for i in range(19)])

        out, _calls, log = self._run(T, capture_log=True)
        # mock 環境 4 個標的共用同一 ticker——過濾 ^N225 的警告恰 1 筆
        n225 = [w for w in log.warnings if "^N225" in w]
        self.assertEqual(len(n225), 1, f"warnings={log.warnings}")
        self.assertIn("19 筆", n225[0], "警告必須含有效收盤筆數")

    def test_11_hole_detect_silent_when_chg20d_has_value(self):
        # chg_20d 已有值（63 筆足額）→ 不警告
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist([100.0 + i for i in range(63)])

        out, _calls, log = self._run(T, capture_log=True)
        self.assertEqual(log.warnings, [], f"warnings={log.warnings}")

    def test_12_hole_detect_real_hole_scenario(self):
        # 真實洞場景（日經 12-09 實例）：63 筆序列中段 44 筆 NaN 洞——dropna 後 19 筆有效
        # → close/chg_pct 有效（dropna 保證）＋chg_20d=None → 警告且筆數=19
        # （註：close=NaN/inf 在實際資料流會被 dropna(subset=["Close"]) 排除，close 恆為
        #   有效 float——「無效行情不觸發警告」由 is_valid_price/is_finite_number 語意釘死於案 13）
        closes = [100.0 + i for i in range(63)]
        for i in range(19, 63):
            closes[i] = float("nan")
        cls = type("T", (), {"__init__": lambda s, sym: setattr(s, "sym", sym),
                             "history": lambda s, period=None, interval=None, keepna=False: _mk_hist(closes)})
        out, _calls, log = self._run(cls, capture_log=True)
        n225 = [w for w in log.warnings if "^N225" in w]
        self.assertEqual(len(n225), 1, f"warnings={log.warnings}")
        self.assertIn("19 筆", n225[0], "洞場景筆數必須與報酬計算口徑一致（排除 NaN 洞）")

    def test_13_valid_count_excludes_infinity_and_junk(self):
        # 有效收盤筆數口徑＝cp._valid_closes_only（None/NaN/±inf/0/負/字串全排除）→ 3 筆
        from compute_periods import _valid_closes_only, is_finite_number, is_valid_price
        closes = [100, 101, None, 0, -1, float("nan"), float("inf"), float("-inf"), "invalid", 102]
        self.assertEqual(len(_valid_closes_only(closes)), 3)
        # 與 is_valid_price/is_finite_number 口徑一致（價格>0 判定、漲跌幅有限判定）
        self.assertTrue(all(is_valid_price(c) for c in _valid_closes_only(closes)))
        self.assertTrue(is_finite_number(-5.0) and not is_valid_price(-5.0), "chg_pct 可為負、price 不可")

    def test_14_hole_detect_no_data_rewrite(self):
        # 警告路徑不重抓、不改寫資料：chg_20d 維持 None、其他欄位照常寫入
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None, keepna=False):
                return _mk_hist([100.0 + i for i in range(19)])

        out, _calls, log = self._run(T, capture_log=True)
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        self.assertIsNone(row["chg_20d"])
        self.assertEqual(row["close"], 118.0)
        n225 = [w for w in log.warnings if "^N225" in w]
        self.assertEqual(len(n225), 1)



class TwseSectorIndexTests(unittest.TestCase):
    """TWSE MI_INDEX type=IND：精確價格指數解析、無狀態 21 交易日抓取與異常防護。"""

    @staticmethod
    def _raw(close_e="2,268.16", close_f="2,987.35", sign="-", points="138.08"):
        return {
            "stat": "OK",
            "tables": [
                {
                    "title": "價格指數(臺灣證券交易所)",
                    "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數",
                               "漲跌百分比(%)", "特殊處理註記"],
                    "data": [
                        ["電子工業類指數", close_e, f"<p>{sign}</p>", points, "-5.74", ""],
                        ["金融保險類指數", close_f, "<p>-</p>", "87.51", "-2.85", ""],
                    ],
                },
                {
                    "title": "報酬指數(臺灣證券交易所)",
                    "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"],
                    "data": [["電子工業類指數", "4700.27", "<p>+</p>", "10.0"]],
                },
            ],
        }

    def test_exact_price_table_and_signed_change(self):
        parsed = fetch_data._parse_twse_mi_index_ind(self._raw(), "2026-12-11")
        self.assertEqual(parsed["電子工業類指數"]["close"], 2268.16)
        self.assertEqual(parsed["電子工業類指數"]["prev_close"], 2406.24)
        self.assertEqual(parsed["電子工業類指數"]["chg_pct"], -5.74)
        self.assertEqual(parsed["金融保險類指數"]["close"], 2987.35)
        self.assertEqual(parsed["金融保險類指數"]["prev_close"], 3074.86)

    def test_excludes_return_index_and_requires_exact_table_title(self):
        raw = self._raw()
        raw["tables"][0]["title"] = "其他統計表"
        self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11"), {})

    def test_non_ok_and_empty_holiday_payload_fail_closed(self):
        raw = self._raw()
        raw["stat"] = "查詢日期大於今日，請重新查詢!"
        self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-12"), {})
        self.assertEqual(
            fetch_data._parse_twse_mi_index_ind({"stat": "OK", "tables": [
                {"title": "價格指數(臺灣證券交易所)",
                 "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"], "data": []}
            ]}, "2026-12-12"),
            {},
        )

    def test_rejects_historical_magnitude_anomaly(self):
        parsed = fetch_data._parse_twse_mi_index_ind(
            self._raw(close_e="1,685,421.00"), "2026-12-11")
        self.assertNotIn("電子工業類指數", parsed)
        self.assertIn("金融保險類指數", parsed)

    def test_daily_stateless_fetch_stops_after_21_valid_trading_days(self):
        from datetime import date
        raw = self._raw(sign="+", points="1.00")
        with mock.patch.object(fetch_data, "fetch_json", return_value=raw) as get, \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertEqual(get.call_count, 21)
        self.assertEqual(result["電子工業類指數"]["as_of"], "2026-12-11")
        self.assertIsNotNone(result["電子工業類指數"]["chg_20d"])
        self.assertIsNotNone(result["金融保險類指數"]["chg_20d"])


    def test_official_failure_preserves_only_reasonable_existing_sector_closes(self):
        from pathlib import Path
        tmp = tempfile.mkdtemp(prefix="twse_sector_fallback_")
        cfg = {
            "markets": [{
                "indices": [
                    {"market": "TW", "name": "電子指數", "yf": "^TWIIE",
                     "source": "twse_mi_index_ind", "official_name": "電子工業類指數"},
                    {"market": "TW", "name": "金融指數", "yf": "^TWIIF",
                     "source": "twse_mi_index_ind", "official_name": "金融保險類指數"},
                ],
                "etfs": [],
            }],
            "macro": [],
        }
        with open(os.path.join(tmp, "indices-config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with open(os.path.join(tmp, "indices.json"), "w", encoding="utf-8") as f:
            json.dump({"indices": [
                {"yf": "^TWIIE", "close": 2268.16, "prev_close": 2406.24,
                 "chg_pct": -5.74, "chg_20d": 1.2, "as_of": "2026-12-11"},
                {"yf": "^TWIIF", "close": 1685421.0, "prev_close": None,
                 "chg_pct": None, "chg_20d": None, "as_of": "2026-12-11"},
            ]}, f)

        fake_yf = types.SimpleNamespace(Ticker=lambda _sym: None)
        with mock.patch.dict(sys.modules, {"yfinance": fake_yf}), \
                mock.patch.object(fetch_data, "OUT", tmp), \
                mock.patch.object(shared_writer, "OUT", tmp), \
                mock.patch.object(fetch_data, "LOG", _FakeLog()), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history", return_value={}):
            self.assertEqual(shared_writer.OUT, tmp, "Shared Writer 輸出目錄必須與 fetch_data.OUT 同步隔離")
            fetch_data.run_indices()

        with open(os.path.join(tmp, "indices.json"), encoding="utf-8") as f:
            out = json.load(f)
        rows = {r["yf"]: r for r in out["indices"]}
        self.assertEqual(rows["^TWIIE"]["close"], 2268.16)
        self.assertEqual(rows["^TWIIE"]["chg_20d"], 1.2)
        self.assertIsNone(rows["^TWIIF"]["close"])
        self.assertIsNone(rows["^TWIIF"]["chg_20d"])



    def test_config_binds_only_two_sector_indices_to_official_source(self):
        with open(os.path.join(ROOT, "data", "indices-config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        tw = next(m for m in cfg["markets"] if m["market"] == "TW")
        mapped = {i["yf"]: i for i in tw["indices"]}
        self.assertEqual(mapped["^TWIIE"]["source"], "twse_mi_index_ind")
        self.assertEqual(mapped["^TWIIE"]["official_name"], "電子工業類指數")
        self.assertEqual(mapped["^TWIIF"]["source"], "twse_mi_index_ind")
        self.assertEqual(mapped["^TWIIF"]["official_name"], "金融保險類指數")
        self.assertNotIn("source", mapped["^TWII"])



class TwseSectorHardeningTests(unittest.TestCase):
    """第二輪補強（2026-12-12）：真實 title 前綴、warn 原因、備援端點、stale/provenance。"""

    @staticmethod
    def _raw_real(title="115年12月11日 價格指數(臺灣證券交易所)",
                  close_e="2,268.16", close_f="2,987.35", sign="-", points="138.08"):
        """真實 API 形狀（2026-12-12 實測）：title 帶民國日期前綴、另含報酬指數表。"""
        return {
            "stat": "OK",
            "tables": [
                {
                    "title": title,
                    "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數",
                               "漲跌百分比(%)", "特殊處理註記"],
                    "data": [
                        ["電子工業類指數", close_e, f"<p>{sign}</p>", points, "-5.74", ""],
                        ["金融保險類指數", close_f, "<p>-</p>", "87.51", "-2.85", ""],
                    ],
                },
                {
                    "title": "115年12月11日 報酬指數(臺灣證券交易所)",
                    "fields": ["報酬指數", "收盤指數", "漲跌(+/-)", "漲跌點數",
                               "漲跌百分比(%)", "特殊處理註記"],
                    "data": [["電子類報酬指數", "4,700.27", "<p>+</p>", "10.00", "0.21", ""]],
                },
            ],
        }

    # ── P0-1：真實 title 前綴 ──
    def test_01_real_roc_date_prefixed_title_is_parsed(self):
        parsed = fetch_data._parse_twse_mi_index_ind(self._raw_real(), "2026-12-11")
        self.assertEqual(parsed["電子工業類指數"]["close"], 2268.16)
        self.assertEqual(parsed["電子工業類指數"]["prev_close"], 2406.24)
        self.assertEqual(parsed["電子工業類指數"]["chg_pct"], -5.74)
        self.assertEqual(parsed["金融保險類指數"]["close"], 2987.35)

    def test_02_plain_title_still_parsed(self):
        parsed = fetch_data._parse_twse_mi_index_ind(
            self._raw_real(title="價格指數(臺灣證券交易所)"), "2026-12-11")
        self.assertEqual(parsed["電子工業類指數"]["close"], 2268.16)

    def test_03_return_index_table_with_roc_prefix_never_used(self):
        raw = self._raw_real()
        # 把價格表換成報酬指數表（真實 API 有同名前綴的報酬表）
        raw["tables"][0] = {
            "title": "115年12月11日 報酬指數(臺灣證券交易所)",
            "fields": ["報酬指數", "收盤指數", "漲跌(+/-)", "漲跌點數"],
            "data": [["電子類報酬指數", "4,700.27", "<p>+</p>", "10.00"]],
        }
        self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11"), {})

    def test_04_cross_market_price_table_not_used(self):
        raw = self._raw_real(title="價格指數(跨市場)")
        self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11"), {})

    # ── P3-1：異常必須有可辨識 warn ──
    def test_05_non_ok_stat_logs_identifiable_warning(self):
        log = _FakeLog()
        raw = self._raw_real()
        raw["stat"] = "查詢日期大於今日，請重新查詢!"
        with mock.patch.object(fetch_data, "LOG", log):
            self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-20"), {})
        self.assertTrue(any("stat" in w for w in log.warnings), log.warnings)

    def test_06_missing_table_logs_warning_with_titles(self):
        log = _FakeLog()
        raw = self._raw_real(title="價格指數(臺灣指數公司)")
        with mock.patch.object(fetch_data, "LOG", log):
            self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11"), {})
        self.assertTrue(any("價格指數" in w for w in log.warnings), log.warnings)

    def test_07_missing_required_field_logs_warning(self):
        log = _FakeLog()
        raw = self._raw_real()
        raw["tables"][0]["fields"] = ["指數", "漲跌(+/-)", "漲跌點數"]
        raw["tables"][0]["data"] = [["電子工業類指數", "<p>-</p>", "138.08"]]
        with mock.patch.object(fetch_data, "LOG", log):
            self.assertEqual(fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11"), {})
        self.assertTrue(any("欄位" in w for w in log.warnings), log.warnings)

    def test_08_unparsable_close_logs_warning(self):
        log = _FakeLog()
        raw = self._raw_real(close_e="--")
        with mock.patch.object(fetch_data, "LOG", log):
            parsed = fetch_data._parse_twse_mi_index_ind(raw, "2026-12-11")
        self.assertNotIn("電子工業類指數", parsed)
        self.assertTrue(any("電子工業類指數" in w for w in log.warnings), log.warnings)

    # ── P2-1：備援端點（主失敗才打備援）──
    def test_09_backup_endpoint_used_only_after_primary_failure(self):
        from datetime import date
        raw = self._raw_real()
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            if "rwd/zh/afterTrading" in url:
                return raw
            raise IOError("primary down")

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch) as get, \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertTrue(result, "備援端點成功時應有資料")
        self.assertTrue(any("rwd/zh/afterTrading" in u for u in calls), calls[:3])
        self.assertTrue(any("exchangeReport/MI_INDEX" in u for u in calls), calls[:3])

    def test_10_backup_not_called_when_primary_succeeds(self):
        from datetime import date
        raw = self._raw_real()
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            return raw

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertTrue(result)
        self.assertFalse(any("rwd/zh/afterTrading" in u for u in calls),
                         "主端點成功時不得呼叫備援（避免重複請求）")

    # ── P2-2：attempts 與回溯窗口 ──
    def test_11_history_fetch_uses_limited_retry_and_wider_window(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("attempts=2", src,
                      "官方來源每個日期應做有限重試（attempts=2）")
        self.assertIn("TWSE_SECTOR_LOOKBACK_DAYS = 60", src,
                      "回溯窗口應由 45 日曆日擴為 60 日曆日（春節連假餘裕）")

    def test_12_history_fetch_uses_trade_calendar_to_skip_holidays(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("_load_trade_calendar_days()", src,
                      "應重用既有交易日曆機制跳過休市日（避免白打 API）")

    # ── P3-2：歷史不足 21 筆 → chg_20d 必須 null（不得沿用舊值）──
    def test_13_insufficient_history_sets_chg_20d_null(self):
        from datetime import date
        raw = self._raw_real()

        def fake_fetch(url, **kw):
            return raw

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            # 只讓 5 個日期有資料（其餘回空表）→ 有效收盤不足 21 筆
            state = {"n": 0}

            def fake_fetch2(url, **kw):
                state["n"] += 1
                if state["n"] > 5:
                    return {"stat": "OK", "tables": [{
                        "title": "115年12月11日 價格指數(臺灣證券交易所)",
                        "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"],
                        "data": []}]}
                return raw

            with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch2):
                result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertIn("電子工業類指數", result)
        self.assertEqual(result["電子工業類指數"]["chg_20d"], None)
        self.assertIsNotNone(result["電子工業類指數"]["close"])

    def test_14_partial_history_does_not_reuse_old_chg_20d(self):
        """歷史不足時新 close 可更新，但 chg_20d 必須為 null，不得沿用舊 chg_20d。"""
        tmp = tempfile.mkdtemp(prefix="twse_partial_hist_")
        cfg = {"markets": [{"indices": [
            {"market": "TW", "name": "電子指數", "yf": "^TWIIE",
             "source": "twse_mi_index_ind", "official_name": "電子工業類指數"}],
            "etfs": []}], "macro": []}
        with open(os.path.join(tmp, "indices-config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with open(os.path.join(tmp, "indices.json"), "w", encoding="utf-8") as f:
            json.dump({"indices": [{"yf": "^TWIIE", "close": 2268.16, "prev_close": 2406.24,
                                    "chg_pct": -5.74, "chg_20d": 99.99,
                                    "as_of": "2026-12-10", "source": "舊值"}]}, f)
        fake_yf = types.SimpleNamespace(Ticker=lambda _sym: None)
        # 官方來源成功但 chg_20d=None（歷史不足）
        partial = {"電子工業類指數": {"close": 2406.24, "prev_close": 2419.03,
                                      "chg_pct": -0.55, "chg_20d": None,
                                      "as_of": "2026-12-11",
                                      "source": "TWSE MI_INDEX type=IND"}}
        with mock.patch.dict(sys.modules, {"yfinance": fake_yf}), \
                mock.patch.object(fetch_data, "OUT", tmp), \
                mock.patch.object(shared_writer, "OUT", tmp), \
                mock.patch.object(fetch_data, "LOG", _FakeLog()), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history",
                                  return_value=partial):
            self.assertEqual(shared_writer.OUT, tmp, "Shared Writer 輸出目錄必須與 fetch_data.OUT 同步隔離")
            fetch_data.run_indices()
        with open(os.path.join(tmp, "indices.json"), encoding="utf-8") as f:
            out = json.load(f)
        row = next(r for r in out["indices"] if r["yf"] == "^TWIIE")
        self.assertEqual(row["close"], 2406.24)
        self.assertIsNone(row["chg_20d"], "歷史不足時不得沿用舊 chg_20d")


class TwseSectorRound3Tests(unittest.TestCase):
    """第三輪補強（2026-12-12）：備援依解析結果啟動、meta.source 逐檔五情境、
    交易日曆/重試實際行為（非字串檢查）。"""

    @staticmethod
    def _raw(close_e="2,268.16", close_f="2,987.35", sign_e="-", pts_e="138.08",
             sign_f="-", pts_f="87.51"):
        return {
            "stat": "OK",
            "tables": [{
                "title": "115年12月11日 價格指數(臺灣證券交易所)",
                "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"],
                "data": [
                    ["電子工業類指數", close_e, f"<p>{sign_e}</p>", pts_e],
                    ["金融保險類指數", close_f, f"<p>{sign_f}</p>", pts_f],
                ],
            }],
        }

    @staticmethod
    def _dates_of(calls):
        import re
        dates = []
        for u in calls:
            m = re.search(r"date=(\d{8})", u)
            assert m is not None, f"URL 缺 date 參數：{u}"
            dates.append(m.group(1))
        return dates

    # ── 備援端點依解析結果啟動：主端點 HTTP 200 但解析無效 → 備援 ──
    def _assert_backup_adopted(self, primary_payload):
        from datetime import date
        backup_raw = self._raw(close_e="2,300.50", close_f="2,900.00",
                               sign_e="+", pts_e="5.00", sign_f="+", pts_f="2.50")
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            if "afterTrading" in url:
                return backup_raw
            return primary_payload

        log = _FakeLog()
        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"), \
                mock.patch.object(fetch_data, "LOG", log):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertTrue(any("afterTrading" in u for u in calls), calls[:3])
        self.assertEqual(result["電子工業類指數"]["close"], 2300.50, "應採用備援端點結果")
        self.assertEqual(result["金融保險類指數"]["close"], 2900.00)
        self.assertTrue(any("備援" in w for w in log.warnings), log.warnings)
        return log

    def test_r3_01_primary_bad_stat_uses_backup(self):
        log = self._assert_backup_adopted(
            {"stat": "查詢日期大於今日，請重新查詢!", "tables": []})
        self.assertTrue(any("stat" in w for w in log.warnings), log.warnings)

    def test_r3_02_primary_missing_price_table_uses_backup(self):
        log = self._assert_backup_adopted({
            "stat": "OK",
            "tables": [{
                "title": "115年12月11日 報酬指數(臺灣證券交易所)",
                "fields": ["報酬指數", "收盤指數"],
                "data": [["電子類報酬指數", "4,700.27"]],
            }],
        })
        self.assertTrue(any("找不到價格指數表" in w for w in log.warnings), log.warnings)

    def test_r3_03_primary_empty_tables_uses_backup(self):
        self._assert_backup_adopted({"stat": "OK", "tables": []})

    def test_r3_04_both_valid_primary_backup_never_called(self):
        from datetime import date
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            return self._raw()

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertEqual(result["電子工業類指數"]["close"], 2268.16)
        self.assertFalse(any("afterTrading" in u for u in calls),
                         "主端點兩指數皆有效時不得呼叫備援")

    def test_r3_05_single_valid_primary_preserved_backup_fills_missing(self):
        """主端點只有電子有效：不得以備援覆蓋已成功者；缺漏的金融以備援補齊。"""
        from datetime import date
        primary_raw = self._raw(close_f="--")  # 金融收盤不可解析 → 主端點只剩電子有效
        backup_raw = self._raw(close_e="3,000.00", pts_e="10.00", close_f="2,987.35")
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            if "afterTrading" in url:
                return backup_raw
            return primary_raw

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertTrue(any("afterTrading" in u for u in calls), "缺漏時應嘗試備援補齊")
        self.assertEqual(result["電子工業類指數"]["close"], 2268.16,
                         "主端點已成功取得的電子不得被備援值覆蓋")
        self.assertEqual(result["金融保險類指數"]["close"], 2987.35,
                         "主端點缺漏的金融應由備援補齊")

    # ── meta.source 逐檔判定五情境 ──
    _REC_E = {"close": 2268.16, "prev_close": 2406.24, "chg_pct": -5.74,
              "chg_20d": -9.71, "as_of": "2026-12-11", "source": "TWSE MI_INDEX type=IND"}
    _REC_F = {"close": 2987.35, "prev_close": 3074.86, "chg_pct": -2.85,
              "chg_20d": -17.42, "as_of": "2026-12-11", "source": "TWSE MI_INDEX type=IND"}
    _OLD_E = {"yf": "^TWIIE", "close": 2406.24, "prev_close": 2419.03, "chg_pct": -0.55,
              "chg_20d": 1.23, "as_of": "2026-12-10", "source": "TWSE MI_INDEX type=IND"}
    _OLD_F = {"yf": "^TWIIF", "close": 3074.86, "prev_close": 3100.00, "chg_pct": -0.81,
              "chg_20d": -17.0, "as_of": "2026-12-10", "source": "TWSE MI_INDEX type=IND"}

    def _run_meta(self, sector_return, prev_indices):
        tmp = tempfile.mkdtemp(prefix="twse_meta_")
        cfg = {"markets": [{"indices": [
            {"market": "TW", "name": "電子指數", "yf": "^TWIIE",
             "source": "twse_mi_index_ind", "official_name": "電子工業類指數"},
            {"market": "TW", "name": "金融指數", "yf": "^TWIIF",
             "source": "twse_mi_index_ind", "official_name": "金融保險類指數"},
        ], "etfs": []}], "macro": []}
        with open(os.path.join(tmp, "indices-config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with open(os.path.join(tmp, "indices.json"), "w", encoding="utf-8") as f:
            json.dump({"indices": prev_indices}, f)
        fake_yf = types.SimpleNamespace(Ticker=lambda _sym: None)
        with mock.patch.dict(sys.modules, {"yfinance": fake_yf}), \
                mock.patch.object(fetch_data, "OUT", tmp), \
                mock.patch.object(shared_writer, "OUT", tmp), \
                mock.patch.object(fetch_data, "LOG", _FakeLog()), \
                mock.patch.object(fetch_data, "_fetch_twse_sector_history",
                                  return_value=sector_return):
            self.assertEqual(shared_writer.OUT, tmp, "Shared Writer 輸出目錄必須與 fetch_data.OUT 同步隔離")
            fetch_data.run_indices()
        with open(os.path.join(tmp, "indices.json"), encoding="utf-8") as f:
            out = json.load(f)
        rows = {r["yf"]: r for r in out["indices"]}
        return out["meta"]["source"], rows

    def test_r3_06_meta_both_fresh(self):
        src, rows = self._run_meta(
            {"電子工業類指數": self._REC_E, "金融保險類指數": self._REC_F},
            [self._OLD_E, self._OLD_F])
        self.assertIn("電子／金融類股指數，已更新", src)
        self.assertIs(rows["^TWIIE"].get("stale"), False)
        self.assertIs(rows["^TWIIF"].get("stale"), False)

    def test_r3_07_meta_fresh_plus_stale(self):
        src, rows = self._run_meta(
            {"電子工業類指數": self._REC_E}, [self._OLD_E, self._OLD_F])
        self.assertIn("部分指數沿用舊值", src)
        self.assertIs(rows["^TWIIE"].get("stale"), False)
        self.assertIs(rows["^TWIIF"].get("stale"), True)
        self.assertEqual(rows["^TWIIF"]["as_of"], "2026-12-10")

    def test_r3_08_meta_fresh_plus_missing(self):
        """迴歸案例：一個 fresh、一個無資料，不得宣稱兩個都已更新。"""
        src, rows = self._run_meta(
            {"電子工業類指數": self._REC_E}, [self._OLD_E])
        self.assertIn("部分指數已更新，另一指數本次無資料", src)
        self.assertNotIn("電子／金融類股指數，已更新", src)
        self.assertIsNone(rows["^TWIIF"]["close"])

    def test_r3_09_meta_both_stale(self):
        src, rows = self._run_meta({}, [self._OLD_E, self._OLD_F])
        self.assertIn("本次未更新，沿用舊值", src)
        self.assertIs(rows["^TWIIE"].get("stale"), True)
        self.assertIs(rows["^TWIIF"].get("stale"), True)

    def test_r3_10_meta_both_missing(self):
        src, rows = self._run_meta({}, [])
        self.assertIn("本次無資料", src)
        self.assertNotIn("，已更新", src)
        self.assertIsNone(rows["^TWIIE"]["close"])
        self.assertIsNone(rows["^TWIIF"]["close"])

    def test_r3_16_meta_stale_plus_missing(self):
        """stale + missing：電子沿用舊值（stale）、金融無可用舊資料（missing）。

        驗證：meta.source 不得宣稱兩檔已更新、不得把 missing 誤判成 stale；
        沿用列的 as_of/source 原封保留；missing 列不得出現虛構收盤價。
        """
        old_e = dict(self._OLD_E, source="舊值來源")
        src, rows = self._run_meta({}, [old_e])
        # 電子：沿用舊資料，stale=True，as_of/source 未被覆寫
        self.assertIs(rows["^TWIIE"].get("stale"), True)
        self.assertEqual(rows["^TWIIE"]["close"], 2406.24)
        self.assertEqual(rows["^TWIIE"]["as_of"], "2026-12-10")
        self.assertEqual(rows["^TWIIE"]["source"], "舊值來源")
        # 金融：無可用舊資料 → missing，沒有虛構收盤價，也未被誤標 stale
        self.assertIsNone(rows["^TWIIF"]["close"])
        self.assertIsNone(rows["^TWIIF"]["prev_close"])
        self.assertIsNone(rows["^TWIIF"]["chg_pct"])
        self.assertIsNone(rows["^TWIIF"]["chg_20d"])
        self.assertIsNone(rows["^TWIIF"]["as_of"])
        self.assertFalse(rows["^TWIIF"].get("stale"), "missing 不得被標示為 stale")
        # meta.source：不得宣稱兩檔已更新，須如實反映一檔沿用、一檔無資料
        self.assertNotIn("電子／金融類股指數，已更新", src)
        self.assertIn("沿用舊值", src)
        self.assertIn("無資料", src)

    # ── 交易日曆 / 回溯 / 重試實際行為 ──
    @staticmethod
    def _weekday_cal(start, end, exclude=frozenset()):
        from datetime import timedelta
        out, d = [], start
        while d <= end:
            if d.weekday() < 5 and d not in exclude:
                out.append(d.isoformat())
            d += timedelta(days=1)
        return out

    def test_r3_11_calendar_holiday_not_fetched_trade_day_fetched(self):
        from datetime import date
        today = date(2026, 12, 11)
        cal = self._weekday_cal(date(2026, 10, 13), today, frozenset({date(2026, 12, 8)}))
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            return self._raw()

        with mock.patch.object(fetch_data, "_load_trade_calendar_days", return_value=cal), \
                mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=today)
        dates = self._dates_of(calls)
        self.assertNotIn("20261208", dates, "交易日曆內的休市日不得呼叫 API")
        self.assertIn("20261211", dates, "交易日曆內的交易日應正常抓取")
        self.assertTrue(all(d in {c.replace("-", "") for c in cal} for d in dates))
        self.assertTrue(result)

    def test_r3_12_out_of_calendar_weekend_skipped(self):
        from datetime import date
        today = date(2026, 12, 7)  # 週一，超出日曆範圍（cal_max=12-04 週五）
        cal = self._weekday_cal(date(2026, 10, 5), date(2026, 12, 4))
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            return self._raw()

        with mock.patch.object(fetch_data, "_load_trade_calendar_days", return_value=cal), \
                mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=today)
        dates = self._dates_of(calls)
        self.assertIn("20261207", dates, "範圍外的工作日應抓取")
        self.assertNotIn("20261206", dates, "範圍外的週日應跳過")
        self.assertNotIn("20261205", dates, "範圍外的週六應跳過")
        self.assertTrue(result)

    def test_r3_13_sixty_day_window_crosses_long_holiday(self):
        from datetime import date, timedelta
        today = date(2026, 2, 20)
        block = {date(2026, 1, 30) + timedelta(days=i) for i in range(21)}  # 01-30~02-19 長假
        cal = self._weekday_cal(date(2025, 12, 22), today, frozenset(block))
        calls = []

        def fake_fetch(url, **kw):
            calls.append(url)
            return self._raw()

        with mock.patch.object(fetch_data, "_load_trade_calendar_days", return_value=cal), \
                mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=today)
        dates = self._dates_of(calls)
        self.assertTrue(dates)
        self.assertFalse(any(d in {b.strftime("%Y%m%d") for b in block} for d in dates),
                         "長假期間不得呼叫 API")
        self.assertLessEqual(min(dates), "20260129", "必須跨越長假回溯到假前交易日")
        self.assertEqual(result["電子工業類指數"]["close"], 2268.16)
        self.assertIsNotNone(result["電子工業類指數"]["chg_20d"],
                             "跨長假仍應集滿足夠歷史算出 chg_20d")

    def test_r3_14_attempts2_transport_retry_executes(self):
        """傳輸層真實重試：urlopen 首呼失敗 → fetch_json(attempts=2) 同 URL 再試成功。"""
        from datetime import date
        raw = self._raw()
        body = json.dumps(raw).encode("utf-8")
        state = {"n": 0}
        attempt_urls = []

        def fake_urlopen(req, timeout=None):
            state["n"] += 1
            attempt_urls.append(req.full_url)
            if state["n"] == 1:
                raise IOError("transient blip")
            resp = mock.MagicMock()
            resp.read.return_value = body
            resp.headers.get.return_value = str(len(body))
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        with mock.patch.object(fetch_data.urllib.request, "urlopen", side_effect=fake_urlopen), \
                mock.patch.object(fetch_data.time, "sleep"), \
                mock.patch.object(fetch_data, "LOG", _FakeLog()):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertEqual(attempt_urls[0], attempt_urls[1], "應以同 URL 重試")
        self.assertEqual(attempt_urls.count(attempt_urls[0]), 2)
        self.assertFalse(any("afterTrading" in u for u in attempt_urls))
        self.assertEqual(result["電子工業類指數"]["close"], 2268.16)

    def test_r3_15_insufficient_history_no_fabrication(self):
        """只有最新一日有官方資料：close 採用官方值、chg_20d 留 null，不推算/填補。"""
        from datetime import date
        empty = {"stat": "OK", "tables": [{
            "title": "115年12月11日 價格指數(臺灣證券交易所)",
            "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"], "data": []}]}

        def fake_fetch(url, **kw):
            if "exchangeReport" in url and "date=20261211" in url:
                return self._raw()
            return empty

        with mock.patch.object(fetch_data, "fetch_json", side_effect=fake_fetch), \
                mock.patch.object(fetch_data.time, "sleep"):
            result = fetch_data._fetch_twse_sector_history(today=date(2026, 12, 11))
        self.assertEqual(result["電子工業類指數"]["close"], 2268.16)
        self.assertEqual(result["電子工業類指數"]["as_of"], "2026-12-11")
        self.assertIsNone(result["電子工業類指數"]["chg_20d"])


class SourceContractTests(unittest.TestCase):
    """源碼契約：計算必須走正式函式、窗口必須 3mo、失敗分支結構一致。"""

    def test_01_fetch_one_calls_official_calc(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("chg_20d = calc_chg_20d(", src,
                      "fetch_one 必須呼叫正式函式 calc_chg_20d，不得內聯複製公式")
        self.assertNotIn("valid.iloc[-21]", src,
                         "fetch_one 不得殘留內聯計算（必須走 calc_chg_20d）")

    def test_02_fetch_one_uses_3mo_window(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn('t.history(period="3mo", interval="1d", keepna=True)', src,
                      "fetch_one 必須使用 3mo 窗口（1mo 在月初/含假日市場不足 21 個交易日）")
        self.assertNotIn('period="1mo"', src,
                         "不得殘留 1mo 窗口（會讓 chg_20d 在月初幾乎全數為 None）")

    def test_03_failure_branches_have_chg_20d_field(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertGreaterEqual(src.count('row["chg_20d"] = None'), 1,
                                "indices/etfs 失敗分支必須補 chg_20d: None")
        self.assertGreaterEqual(src.count('"chg_20d": None'), 1,
                                "macro 失敗分支必須補 chg_20d: None")

    def test_04_comment_documents_rationale(self):
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("1mo→3mo", src)
        self.assertIn("FTSE", src)


# ── 合併自 test_market_extras_2026_11_14.py（PR-4）──
def _load(name):
    path = os.path.join(ROOT, "skills", "data", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, path
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fme = _load("fetch_market_extras")
ime = _load("fetch_market_extras")


class RocDate(unittest.TestCase):
    def test_date_7digit(self):
        self.assertEqual(fme.roc_to_iso("1151110"), "2026-11-10")
        self.assertEqual(fme.roc_to_iso("1160101"), "2027-01-01")

    def test_month_5digit(self):
        self.assertEqual(fme.roc_to_iso("11510", "month"), "2026-10")
        # 5 碼傳成 date 模式、7 碼傳成 month 模式 → 一律 None，不猜
        self.assertIsNone(fme.roc_to_iso("11510"))
        self.assertIsNone(fme.roc_to_iso("1151110", "month"))

    def test_garbage_is_none(self):
        for v in ("", None, "abc", "115111", "11511100", "註"):
            self.assertIsNone(fme.roc_to_iso(v), v)


class NumParsing(unittest.TestCase):
    def test_blank_forms_are_null_not_zero(self):
        # 資料鐵律：官方沒給就是 null，不得變成 0
        for v in ("", "-", "--", "註", "N/A", None, "nan"):
            self.assertIsNone(fme.num(v), repr(v))

    def test_numbers(self):
        self.assertEqual(fme.num("1,234.5"), 1234.5)
        self.assertEqual(fme.num("12.34%"), 12.34)
        self.assertEqual(fme.num(-5), -5.0)


class ParseRevenue(unittest.TestCase):
    ROW = {"資料年月": "11510", "公司代號": "2330", "公司名稱": "台積電",
           "營業收入-當月營收": "586890319", "營業收入-上月營收": "511857399",
           "營業收入-去年當月營收": "367473051", "營業收入-上月比較增減(%)": "14.66",
           "營業收入-去年同月增減(%)": "59.71",
           "累計營業收入-當月累計營收": "4485617293", "累計營業收入-去年累計營收": "3130436902",
           "累計營業收入-前期比較增減(%)": "43.29"}

    def test_parse(self):
        out = fme.parse_revenue([self.ROW])["2330"]
        self.assertEqual(out["ym"], "2026-10")
        self.assertEqual(out["month"], 586890319.0)
        self.assertEqual(out["yoy"], 59.71)
        self.assertEqual(out["ytd_yoy"], 43.29)

    def test_out_of_scope_dropped(self):
        rows = [self.ROW, {**self.ROW, "公司代號": "030123"}]  # 權證（範圍外）
        self.assertEqual(list(fme.parse_revenue(rows)), ["2330"])

    def test_blank_fields_stay_null(self):
        out = fme.parse_revenue([{**self.ROW, "營業收入-本月營收": "",
                                 "營業收入-去年同月增減(%)": "-"}])["2330"]
        self.assertIsNone(out["yoy"])
        self.assertNotEqual(out["yoy"], 0)


class ParseMargin(unittest.TestCase):
    ROW = {"股票代號": "2330", "股票名稱": "台積電", "融資買進": "680", "融資賣出": "477",
           "融資現金償還": "83", "融資前日餘額": "32256", "融資今日餘額": "32376",
           "融資限額": "6483092", "融券買進": "20", "融券賣出": "5", "融券現券償還": "9",
           "融券前日餘額": "74", "融券今日餘額": "50", "融券限額": "6483092", "資券互抵": "3"}

    def test_parse(self):
        o = fme.parse_margin([self.ROW])["2330"]
        self.assertEqual(o["fin_bal"], 32376.0)
        self.assertEqual(o["sec_bal"], 50.0)
        self.assertEqual(o["offset"], 3.0)

    def test_etf_included(self):
        # MI_MARGN 含 ETF（可融資券），ETF 在站內範圍內 → 應保留
        self.assertIn("0050", fme.parse_margin([{**self.ROW, "股票代號": "0050"}]))


class ParseProfitabilityAndEps(unittest.TestCase):
    def test_profit_period(self):
        row = {"年度": "115", "季別": "3", "出表日期": "1151114", "公司代號": "2330",
               "營業收入(百萬元)": "3898726.97",
               "毛利率(%)(營業毛利)/(營業收入)": "66.79",
               "營業利益率(%)(營業利益)/(營業收入)": "59.05",
               "稅前純益率(%)(稅前純益)/(營業收入)": "63.13",
               "稅後純益率(%)(稅後純益)/(營業收入)": "52.40"}
        o = fme.parse_profitability([row])["2330"]
        self.assertEqual(o["period"], "2026Q3")
        self.assertEqual(o["gross_pct"], 66.79)
        self.assertEqual(o["asof"], "2026-11-14")

    def test_eps_is_cumulative_marked(self):
        row = {"年度": "115", "季別": "3", "出表日期": "1151114", "公司代號": "2330",
               "基本每股盈餘(元)": "78.75"}
        self.assertEqual(fme.parse_official_eps([row])["2330"]["eps_cum"], 78.75)


class HaltSemantics(unittest.TestCase):
    """TWTAWU 可能含『已恢復』的紀錄 → 只有仍在停止期間才算停牌。"""

    def test_past_halt_is_not_suspended(self):
        h = {"halt_date": "2026-11-10", "resume_date": "2026-11-11"}
        self.assertFalse(ime.is_halted_on(h, "2026-11-14"))  # 2314 台揚實例

    def test_ongoing_halt(self):
        h = {"halt_date": "2026-11-10", "resume_date": None}
        self.assertTrue(ime.is_halted_on(h, "2026-11-14"))

    def test_resume_day_counts_as_resumed(self):
        # 恢復日當天即已恢復交易（官方給的是恢復時點，如 08:00），
        # 因此 resume_date == today ⇒ 不算停牌。錯了會讓已恢復的股票一直被標停牌。
        h = {"halt_date": "2026-11-10", "resume_date": "2026-11-14"}
        self.assertFalse(ime.is_halted_on(h, "2026-11-14"))

    def test_future_halt_is_not_yet(self):
        h = {"halt_date": "2026-11-20", "resume_date": None}
        self.assertFalse(ime.is_halted_on(h, "2026-11-14"))

    def test_none(self):
        self.assertFalse(ime.is_halted_on(None, "2026-11-14"))


class MergeRecord(unittest.TestCase):
    EX = {"revenue": {"2330": {"ym": "2026-10", "month": 586890319.0, "mom": 14.66,
                               "yoy": 59.71, "ytd": 4485617293.0, "ytd_yoy": 43.29}},
          "margin": {"2330": {"fin_bal": 32376.0, "sec_bal": 50.0, "fin_prev": 32256.0,
                              "sec_prev": 74.0}},
          "profitability": {"2330": {"gross_pct": 66.79, "op_pct": 59.05, "net_pct": 52.4,
                                     "period": "2026Q3", "asof": "2026-11-14"}},
          "halts": {}}

    def test_does_not_embed_heavy_extras(self):
        """體積預算：月營收／融資融券／三率**不得**寫進 stocks.json（會讓單檔爆到 1,751 KB）。

        資料本體在 data/market-extras.json，由前端按需載入。
        """
        rec = {"sym": "2330", "trading_status": "active"}
        ime.merge_record(rec, self.EX, "2026-11-14")
        for k in ("rev_month", "rev_ym", "rev_yoy", "rev_ytd", "margin_fin", "margin_sec",
                  "gross_margin_off", "operating_margin_off", "net_margin_off", "profit_period"):
            self.assertNotIn(k, rec, k)
        # 未停牌者只多了兩個停牌欄位（且為 null）
        self.assertIsNone(rec["halt_date"])
        self.assertIsNone(rec["halt_resume"])
        self.assertEqual(rec["trading_status"], "active")

    def test_no_halt_gives_null_not_date(self):
        rec = {"sym": "9999"}
        ime.merge_record(rec, self.EX, "2026-11-14")
        self.assertIsNone(rec["halt_date"])
        self.assertIsNone(rec["halt_resume"])

    def test_idempotent(self):
        rec = {"sym": "2330"}
        ime.merge_record(rec, self.EX, "2026-11-14")
        first = dict(rec)
        ime.merge_record(rec, self.EX, "2026-11-14")
        self.assertEqual(first, rec)

    def test_ongoing_halt_marks_suspended(self):
        ex = {**self.EX, "halts": {"2330": {"halt_date": "2026-11-10", "resume_date": None}}}
        rec = {"sym": "2330", "trading_status": "active"}
        ime.merge_record(rec, ex, "2026-11-14")
        self.assertEqual(rec["trading_status"], "suspended")
        self.assertEqual(rec["suspended_reason"], "halt")
        self.assertEqual(rec["halt_date"], "2026-11-10")

    def test_halt_ended_resumes_only_own_suspension(self):
        ex = {**self.EX, "halts": {"2330": {"halt_date": "2026-11-10", "resume_date": "2026-11-11"}}}
        # 由本檔造成的停牌 → 應解除
        rec = {"sym": "2330", "trading_status": "suspended", "suspended_reason": "halt"}
        ime.merge_record(rec, ex, "2026-11-14")
        self.assertEqual(rec["trading_status"], "active")
        self.assertNotIn("suspended_reason", rec)

    def test_other_suspension_untouched(self):
        ex = {**self.EX, "halts": {"2330": {"halt_date": "2026-11-10", "resume_date": "2026-11-11"}}}
        # 別的原因造成的停牌（例如無當日成交價）不得被本檔解除
        rec = {"sym": "2330", "trading_status": "suspended"}
        ime.merge_record(rec, ex, "2026-11-14")
        self.assertEqual(rec["trading_status"], "suspended")


class CatalogConsistency(unittest.TestCase):
    """解析出的欄位名稱必須與整合腳本的對應表一致（防止改名後半邊失效）。"""

    def test_keys_align(self):
        rev_row = {"資料年月": "11510", "公司代號": "1101", "營業收入-當月營收": "1",
                   "營業收入-上月營收": "1", "營業收入-去年當月營收": "1",
                   "營業收入-上月比較增減(%)": "1", "營業收入-去年同月增減(%)": "1",
                   "累計營業收入-當月累計營收": "1", "累計營業收入-去年累計營收": "1",
                   "累計營業收入-前期比較增減(%)": "1"}
        parsed = fme.parse_revenue([rev_row])["1101"]
        self.assertEqual(set(parsed), {"ym", "month", "prev_month", "last_year_month",
                                       "mom", "yoy", "ytd", "ytd_last_year", "ytd_yoy"})


# ============================================================
# 市場補充資料抓取（原 test_fetch_market_extras.py）
# ============================================================
# Regression tests for partial upstream failure in market extras.

from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "fetch_market_extras", os.path.join("skills", "data", "fetch_market_extras.py")
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MarketExtrasFailureTests(unittest.TestCase):
    def test_failed_margin_endpoint_preserves_last_good_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_out = MODULE.OUT
            MODULE.OUT = os.path.join(tmp, "market-extras.json")
            previous = {
                "meta": {"counts": {"revenue": 1, "margin": 2, "profitability": 1, "eps_official": 1}},
                "revenue": {"2330": {"ym": "2026-11"}},
                "margin": {"2330": {"fin_bal": 12345}},
                "profitability": {"2330": {"period": "2026Q3"}},
                "eps_official": {"2330": {"period": "2026Q3"}},
                "halts": {}, "holidays": [],
            }
            with open(MODULE.OUT, "w", encoding="utf-8") as fp:
                json.dump(previous, fp)

            responses = {
                MODULE.TWSE_REVENUE: [{"公司代號": "2330", "資料年月": "11511"}],
                MODULE.TWSE_MARGIN: None,
                MODULE.TWSE_PROFIT: [{"公司代號": "2330"}],
                MODULE.TWSE_EPS: [{"公司代號": "2330"}],
                MODULE.TWSE_HALT: [],
                MODULE.TWSE_HOLIDAY: [],
            }

            try:
                with patch.object(MODULE, "http_json", side_effect=lambda url: responses[url]):
                    self.assertEqual(MODULE.main(), 0)
                with open(MODULE.OUT, encoding="utf-8") as fp:
                    actual = json.load(fp)
                self.assertEqual(actual["margin"], previous["margin"])
                self.assertEqual(actual["meta"]["failed"], ["margin"])
                self.assertEqual(actual["meta"]["counts"]["margin"], 1)
            finally:
                MODULE.OUT = old_out

    def test_successful_endpoint_regressing_to_empty_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_out = MODULE.OUT
            MODULE.OUT = os.path.join(tmp, "market-extras.json")
            previous = {
                "meta": {"counts": {"revenue": 1, "margin": 1, "profitability": 0, "eps_official": 0}},
                "revenue": {"2330": {}}, "margin": {"2330": {}},
                "profitability": {}, "eps_official": {}, "halts": {}, "holidays": [],
            }
            with open(MODULE.OUT, "w", encoding="utf-8") as fp:
                json.dump(previous, fp)
            responses = {
                MODULE.TWSE_REVENUE: [],
                MODULE.TWSE_MARGIN: [{"股票代號": "2330"}],
                MODULE.TWSE_PROFIT: [], MODULE.TWSE_EPS: [],
                MODULE.TWSE_HALT: [], MODULE.TWSE_HOLIDAY: [],
            }
            try:
                with patch.object(MODULE, "http_json", side_effect=lambda url: responses[url]):
                    self.assertEqual(MODULE.main(), 2)
                with open(MODULE.OUT, encoding="utf-8") as fp:
                    actual = json.load(fp)
                self.assertEqual(actual["revenue"], previous["revenue"])
            finally:
                MODULE.OUT = old_out


if __name__ == "__main__":
    unittest.main()

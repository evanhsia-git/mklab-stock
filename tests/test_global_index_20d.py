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
            def history(self, period=None, interval=None):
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
                mock.patch.object(fetch_data, "LOG", log):
            fetch_data.run_indices()
        out = json.load(open(os.path.join(tmp, "indices.json"), encoding="utf-8"))
        return (out, calls, log) if capture_log else (out, calls)

    def test_01_history_called_with_3mo_1d_no_real_network(self):
        # 正式程式必須以 period="3mo", interval="1d" 呼叫 history（mock 環境下不會連真實 Yahoo）
        class T:
            def __init__(self, sym):
                self.sym = sym

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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

            def history(self, period=None, interval=None):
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
                             "history": lambda s, period=None, interval=None: _mk_hist(closes)})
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

            def history(self, period=None, interval=None):
                return _mk_hist([100.0 + i for i in range(19)])

        out, _calls, log = self._run(T, capture_log=True)
        row = next(r for r in out["indices"] if r["yf"] == "^N225")
        self.assertIsNone(row["chg_20d"])
        self.assertEqual(row["close"], 118.0)
        n225 = [w for w in log.warnings if "^N225" in w]
        self.assertEqual(len(n225), 1)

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
        self.assertIn('t.history(period="3mo", interval="1d")', src,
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


if __name__ == "__main__":
    unittest.main(verbosity=2)

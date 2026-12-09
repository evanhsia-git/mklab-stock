"""global 指數 chg_20d 窗口修正測試（2026-12-09，Ivan 授權 PR）。

背景：2026-12-08 實查 indices.json——21 檔指數僅 FTSE 100 有 chg_20d，其餘（含 Nikkei 225）全 null。
根因：fetch_one 使用 yfinance history(period="1mo")——月初/含假日市場窗口常不足 21 個交易日，
     而 chg_20d 需要 >=21 筆（valid.iloc[-21]）。
修正：period 1mo→3mo（窗深足夠；chg_pct 仍取最後兩筆，不受影響）。

本測試：
1. 源碼防回退斷言：fetch_one 區段必須使用 period="3mo"，且不得殘留 "1mo" 於該呼叫。
2. 21 筆閾值計算驗證：20 筆→None、21 筆→有值、22 筆→以第 -21 筆為基準（與源碼同式）。
"""
import io
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

FETCH = os.path.join(ROOT, "skills", "data", "fetch_data.py")


class GlobalIndex20dWindowTests(unittest.TestCase):
    def test_01_fetch_one_uses_3mo_window(self):
        """防回退：fetch_one 的 history 呼叫必須是 period="3mo"。"""
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn('t.history(period="3mo", interval="1d")', src,
                      "fetch_one 必須使用 3mo 窗口（1mo 在月初/含假日市場不足 21 個交易日）")
        self.assertNotIn('period="1mo"', src,
                         "不得殘留 1mo 窗口（會讓 chg_20d 在月初幾乎全數為 None）")

    def test_02_threshold_20_vs_21_bars(self):
        """21 筆閾值：20 筆→None；21 筆→有值（與 fetch_one 同式驗證）。"""
        def calc(closes):
            # 與 fetch_data.py fetch_one 相同的表達式（源碼同式）
            chg_20d = None
            if len(closes) >= 21 and float(closes[-21]):
                chg_20d = round((float(closes[-1]) - float(closes[-21])) / float(closes[-21]) * 100, 2)
            return chg_20d

        # 20 筆（1mo 窗口在含假日市場的典型長度）→ None
        self.assertIsNone(calc([100.0 + i for i in range(20)]))
        # 21 筆→有值：close=120，基準=closes[-21]=100 → +20.0%
        self.assertEqual(calc([100.0] * 20 + [120.0]), 20.0)
        # 22 筆→基準為第 -21 筆（index 1）
        self.assertEqual(calc([50.0] + [100.0] * 20 + [110.0]), 10.0)

    def test_03_comment_documents_rationale(self):
        """註解必須記錄修正原因（可追溯）。"""
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("1mo→3mo", src)
        self.assertIn("FTSE", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

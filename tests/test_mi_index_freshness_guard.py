#!/usr/bin/env python3
"""MI_INDEX 快照滯後備援「定稿防護」測試（3B-2B-5 前置②；12-04 事件 2454 成交量差 10.4%）。

防護語義：備援迴圈不採信「今日」資料（官方 data.gov.tw dataset 11549 僅承諾每 1 日
更新、未公布定稿時刻——不得自訂時刻當標準）；今日行情等隔日班次以快照/隔日備援取得。

測法說明（真碼測試，非人工推論）：
- 日期掃描語義：從 skills/data/fetch_data.py **字面提取**備援片段（_snap_d 至 _td_compact 前）
  以 exec 在受控 namespace 執行——測的是源碼本體，非測試端複製品。
- _mi_index_rows 行為：importlib 載入真模組，mock fetch_json（零網路）。
- 源碼級防回歸斷言：>= 條件與 LOG.warn 防護行存在。
"""
import importlib.util
import json
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FETCH = os.path.join(HERE, "..", "skills", "data", "fetch_data.py")


def _load_module():
    spec = importlib.util.spec_from_file_location("fetch_data_guard_test", FETCH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("fetch_data_guard_test", mod)
    spec.loader.exec_module(mod)
    return mod


def _extract_snippet():
    """從源碼字面提取備援片段（_snap_d 行至 _td_compact 行之前）——測真碼。

    片段原本是 daily() 內的 4 縮排語句——exec 為頂層語句需 textwrap.dedout 統一去縮排
    （行內若有 if/for 巢狀相對縮排會保留）。
    """
    import textwrap
    src = open(FETCH, encoding="utf-8").read()
    start = src.index("    _snap_d = dt.date.fromisoformat(trade_date)")
    end = src.index("    _td_compact")
    return textwrap.dedent(src[start:end])


def _run_snippet(trade_date, today, mi_rows_by_date, latest_hist=None):
    """在受控 namespace 執行提取片段；mi_rows_by_date: {iso: rows_or_None}（None=拋例外）。

    回傳 dict：queried(查詢的日期清單)、trade_date(採用的交易日)、twse_raw(採用的資料)、
    logs(warn 訊息清單)。today 注入：datetime.date 不可 setattr——以 FakeDate 子類
    （today() 回指定日）組受控 dt namespace（fromisoformat/timedelta 走真實實作）。
    """
    import datetime as dt
    import types
    snippet = _extract_snippet()

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return today

    class FakeDateTime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(today.year, today.month, today.day, 0, 9, tzinfo=tz)

    fake_dt = types.SimpleNamespace(date=FakeDate, datetime=FakeDateTime, timedelta=dt.timedelta)
    logs = []
    ns = {"dt": fake_dt, "_taipei_today": lambda: FakeDateTime.now(dt.timezone(dt.timedelta(hours=8))).date(), "trade_date": trade_date, "twse_raw": None, "__logs": logs,
          "LOG": type("L", (), {"warn": staticmethod(lambda m: logs.append(m)),
                                "stats": {"details": {}}})()}  # LOG.stats 為 dict 訪問（源碼語義）

    def fake_mi(d_iso):
        logs.append(f"QUERY:{d_iso}")
        v = mi_rows_by_date.get(d_iso)
        if v is Exception:
            raise RuntimeError("官方來源異常")
        return v

    ns["_mi_index_rows"] = fake_mi
    if latest_hist is not None:
        ns["_latest_hist"] = latest_hist
    exec(snippet, ns)
    return {"queried": [m.split(":", 1)[1] for m in logs if m.startswith("QUERY:")],
            "trade_date": ns.get("trade_date"), "twse_raw": ns.get("twse_raw"),
            "logs": [m for m in logs if not m.startswith("QUERY:")]}


class FallbackDateScanTests(unittest.TestCase):
    """備援日期掃描語義（源碼字面片段執行）。"""

    def test_1_morning_late_snapshot_yesterday_fetched(self):
        # 情境 1＋8（38c07c02 回歸）：12-04 02:30、快照停在 12-02——昨日（12-03，已定稿）
        # 必須成功補抓；今日（12-04）被定稿防護跳過。
        rows = [{"ok": "12-03 定稿資料"}]
        r = _run_snippet("2026-12-02", __import__("datetime").date(2026, 12, 4),
                         {"2026-12-03": rows, "2026-12-04": rows})
        self.assertIn("2026-12-03", r["queried"], "昨日（定稿）必須補抓")
        self.assertNotIn("2026-12-04", r["queried"], "今日不得被備援查詢（未定稿）")
        self.assertEqual(r["trade_date"], "2026-12-03")
        self.assertEqual(r["twse_raw"], rows)

    def test_2_intraday_today_skipped_not_abort(self):
        # 情境 2：14:01 班次、快照落後——12-02/12-03 皆無資料（如休市/未公告）→掃描抵達
        # 今日 12-04：未定稿跳過＋留紀錄＋break（不虛構 trade_date，且不例外中止）。
        rows = [{"d": 1}]
        r = _run_snippet("2026-12-01", __import__("datetime").date(2026, 12, 4),
                         {"2026-12-02": None, "2026-12-03": None, "2026-12-04": rows})
        self.assertEqual([d for d in r["queried"] if d == "2026-12-04"], [], "今日不得查詢")
        self.assertIn("2026-12-02", r["queried"])
        self.assertIn("2026-12-03", r["queried"], "其他歷日備援不受影響（12-02 無資料仍掃 12-03）")
        self.assertEqual(r["trade_date"], "2026-12-01", "今日跳過後不得虛構交易日")
        self.assertIsNone(r["twse_raw"], "今日未定稿不得寫入任何資料")
        # 跳過原因必須留紀錄（核准書：清楚的跳過原因紀錄）
        self.assertTrue(any("定稿防護" in m for m in r["logs"]), "缺跳過原因紀錄")

    def test_2b_intraday_found_earlier_day_short_circuits(self):
        # 情境 2 變體：前面歷日已有資料（12-03）→原語義「找到即用」break，今日根本不到達
        # ——防護不影響既有補抓成功路徑。
        rows = [{"d": 1}]
        r = _run_snippet("2026-12-01", __import__("datetime").date(2026, 12, 4),
                         {"2026-12-02": None, "2026-12-03": rows, "2026-12-04": rows})
        self.assertEqual(r["trade_date"], "2026-12-03")
        self.assertEqual(r["twse_raw"], rows)

    def test_3_next_day_refetch_today_becomes_fetched(self):
        # 情境 3：定稿後重跑＝隔日班次視角（today=12-05）：原「今日」12-04 已是歷日＝定稿。
        # 快照仍滯後（12-02）且 12-03 無資料（休市）時，備援掃到 12-04 並成功補抓。
        rows = [{"ok": "12-04 定稿"}]
        r = _run_snippet("2026-12-02", __import__("datetime").date(2026, 12, 5),
                         {"2026-12-03": None, "2026-12-04": rows})
        self.assertIn("2026-12-04", r["queried"], "隔日視角下原「今日」已是歷日，必須可補抓")
        self.assertEqual(r["trade_date"], "2026-12-04")

    def test_4_holiday_no_data_no_false_positive(self):
        # 情境 4：休市日 MI_INDEX 自然回 None——不得判定為應有行情、不得中止後續。
        rows = [{"ok": "x"}]
        r = _run_snippet("2026-12-04", __import__("datetime").date(2026, 12, 7),
                         {"2026-12-05": None, "2026-12-06": None, "2026-12-07": rows})  # 五/六休、七補
        self.assertIn("2026-12-05", r["queried"])
        self.assertIn("2026-12-06", r["queried"], "休市日 None 不得中止迴圈")
        self.assertEqual(r["trade_date"], "2026-12-04", "全 None 時不得虛構交易日")
        self.assertIsNone(r["twse_raw"])

    def test_7_scan_cap_three_days(self):
        # 迴圈上限 3 歷日（原 38c07c02 語義保留）：掃描順序＝快照日往後逐日（非最靠近今日 3 天）。
        rows = [{"ok": "x"}]
        r = _run_snippet("2026-11-25", __import__("datetime").date(2026, 12, 7),
                         {"2026-11-28": rows})  # 快照後第 3 天才有資料
        self.assertEqual(r["queried"], ["2026-11-26", "2026-11-27", "2026-11-28"], "上限 3＋順序＝快照日往後")
        self.assertEqual(r["trade_date"], "2026-11-28")

    def test_8_taipei_date_after_utc_midnight(self):
        # Runner UTC 日期仍為 12/07，但台北已是 12/08 00:09；
        # 保護邏輯必須以台北日期判斷，12/07 已是昨日（定稿），可進行 MI_INDEX 備援。
        rows = [{"ok": "2026-12-07 finalized"}]
        r = _run_snippet("2026-12-04", __import__("datetime").date(2026, 12, 8),
                         {"2026-12-05": None, "2026-12-06": None, "2026-12-07": rows})
        self.assertEqual(r["queried"], ["2026-12-05", "2026-12-06", "2026-12-07"])
        self.assertEqual(r["trade_date"], "2026-12-07")
        self.assertEqual(r["twse_raw"], rows)

    def test_source_level_guard(self):
        # 源碼級防回歸：>= 條件與定稿防護 LOG 必須存在（防止被改回 > 或移除）。
        src = open(FETCH, encoding="utf-8").read()
        self.assertRegex(src, r"if _d >= _today_d.*今日未定稿")
        self.assertIn("定稿防護：跳過今日", src)
        self.assertIn("_today_d = _taipei_today()", src)
        self.assertNotIn("_today_d = dt.date.today()", src)


class MiIndexRowsBehaviorTests(unittest.TestCase):
    """_mi_index_rows 行為（真模組＋mock fetch_json，零網路）——官方延遲/異常不誤寫。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def _rows(self):
        # 個股表形狀：len(data) > 500 才被採信（_mi_index_rows 內部檢查）
        return [[str(i), "測試", None, None, None, None, "10.0", "10.5", "9.5", "+", "0.1"] for i in range(600)]

    def test_5a_incomplete_rows_rejected(self):
        # 情境 5：官方延遲（資料不完整 <500 列）→ None，不得以不完整資料覆蓋舊資料。
        with mock.patch.object(self.mod, "fetch_json",
                               return_value={"stat": "OK", "tables": [{"data": self._rows()[:100]}]}):
            self.assertIsNone(self.mod._mi_index_rows("2026-12-04"))

    def test_5b_stat_not_ok_rejected(self):
        with mock.patch.object(self.mod, "fetch_json",
                               return_value={"stat": "Attention", "tables": [{"data": self._rows()}]}):
            self.assertIsNone(self.mod._mi_index_rows("2026-12-04"))

    def test_5c_non_json_rejected(self):
        with mock.patch.object(self.mod, "fetch_json", return_value="blocked"):
            self.assertIsNone(self.mod._mi_index_rows("2026-12-04"))

    def test_6_source_exception_propagates_as_none(self):
        # 情境 6：官方來源異常——備援呼叫處 try/except 既有結構（源碼斷言）＋本函式例外會被
        # daily() 的 except 接住記 warn 並 continue（不寫入任何資料）。
        with mock.patch.object(self.mod, "fetch_json", side_effect=RuntimeError("503")):
            with self.assertRaises(RuntimeError):
                self.mod._mi_index_rows("2026-12-04")
        # 呼叫處的 try/except 保留（源碼級）
        src = open(FETCH, encoding="utf-8").read()
        seg = src[src.index("_mi = _mi_index_rows"):]
        self.assertIn("except Exception", seg[:400], "呼叫處必須保留例外降級（不誤寫入）")

    def test_ok_rows_converted(self):
        # 正常定稿資料：>500 列個股表 → STOCK_DAY_ALL 同構 dict。
        with mock.patch.object(self.mod, "fetch_json",
                               return_value={"stat": "OK", "tables": [{"data": self._rows()}]}):
            out = self.mod._mi_index_rows("2026-12-03")
        self.assertIsInstance(out, list)
        self.assertTrue(len(out) > 0)

    def test_7_idempotent_existing_logic_untouched(self):
        # 情境 7：同日冪等與 stale gate 為 38c07c02 後既有邏輯——防護修改不得觸碰。
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("stale gate", src)
        self.assertIn("_latest_hist", src)
        self.assertIn("同日重複 run", src, "同日冪等（skip/補齊）邏輯原樣保留")


if __name__ == "__main__":
    unittest.main(verbosity=2)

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


def _rows(src, date, n, price=100.0, sec="stock", status="active", listing=None):
    return [{"source": src, "price_asof": date, "price": price,
             "security_type": sec, "trading_status": status,
             "listing_date": listing}] * n


class TradeDayOutcomeTests(unittest.TestCase):
    """Phase A：_trade_day_outcome 依資料最終狀態分級（與 written 筆數無關）。"""

    T = "2026-12-11"
    OLD = "2026-12-10"

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def outcome(self, stocks, **kw):
        return self.mod._trade_day_outcome(stocks, self.T, **kw)

    def _complete_stocks(self):
        # TWSE 須上市個股＋上市ETF 皆達標（snapshot_completeness 政策），TPEX 個股達標
        return (_rows("TWSE", self.T, 2) + _rows("TWSE", self.T, 1, sec="etf")
                + _rows("TPEX", self.T, 2))

    def test_complete_both_markets(self):
        outcome, markets = self.outcome(self._complete_stocks())
        self.assertEqual(outcome, "complete")
        self.assertEqual(markets["TWSE"]["rows_on_target"], 3)
        self.assertEqual(markets["TPEX"]["rows_on_target"], 2)
        self.assertEqual(markets["TWSE"]["data_as_of"], self.T)
        self.assertEqual(markets["TWSE"]["pending_rows"], 0)
        self.assertEqual(markets["TWSE"]["excluded_suspended"], 0)

    def test_deferred_neither_market_finalized(self):
        # 兩市場皆無目標日資料＋官方未發布證據（official_pending）→ deferred；
        # 市場層級：來源最新日期落後目標日、零達標 → deferred（B1 詞彙取代 pending）
        stocks = _rows("TWSE", self.OLD, 3) + _rows("TPEX", self.OLD, 2)
        outcome, markets = self.outcome(stocks, official_pending=True)
        self.assertEqual(outcome, "deferred")
        self.assertEqual(markets["TWSE"]["status"], "deferred")
        self.assertEqual(markets["TPEX"]["rows_on_target"], 0)

    def test_zero_hits_without_evidence_conservative_partial(self):
        # 同上但無官方未定稿證據 → 不得虛構 deferred，保守列 partial
        stocks = _rows("TWSE", self.OLD, 3) + _rows("TPEX", self.OLD, 2)
        outcome, _markets = self.outcome(stocks)
        self.assertEqual(outcome, "partial")
        _o, reason = self.mod._classify_outcome(_markets)
        self.assertIn("保守", reason)

    def test_both_markets_partial_hits_not_deferred(self):
        # 兩市場都有部分目標日資料、但各有 pending → partial 不得 deferred
        # （even official_pending 證據成立也不得降級為 deferred）
        stocks = (_rows("TWSE", self.T, 2) + _rows("TWSE", self.OLD, 3)
                  + _rows("TPEX", self.T, 1) + _rows("TPEX", self.OLD, 2))
        outcome, markets = self.outcome(stocks, official_pending=True)
        self.assertEqual(markets["TWSE"]["rows_on_target"], 2)
        self.assertEqual(markets["TPEX"]["rows_on_target"], 1)
        self.assertEqual(outcome, "partial")

    def test_partial_only_twse_complete(self):
        stocks = (_rows("TWSE", self.T, 2) + _rows("TWSE", self.T, 1, sec="etf")
                  + _rows("TPEX", self.OLD, 2))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(outcome, "partial")
        self.assertEqual(markets["TWSE"]["status"], "complete")
        # TPEX 已嘗試但來源最新日期落後目標日、零達標 → deferred
        self.assertEqual(markets["TPEX"]["status"], "deferred")

    def test_failed_flag_and_blocked(self):
        stocks = _rows("TWSE", self.T, 1) + _rows("TPEX", self.T, 1)
        self.assertEqual(self.outcome(stocks, failed=True)[0], "failed")
        self.assertEqual(self.outcome(stocks, blocked=True)[0], "failed")

    def test_rerun_complete_state_still_complete(self):
        # written=0 情境：outcome 只看資料狀態——完整 stocks 再判一次仍 complete，
        # 不得因「本次沒寫入」誤判 failed/deferred。
        stocks = self._complete_stocks()
        self.assertEqual(self.outcome(stocks)[0], "complete")
        self.assertEqual(self.outcome(list(stocks))[0], "complete")

    def test_twse_single_hit_not_complete(self):
        # P0：TWSE 僅 1 檔達標、其餘舊日期有價 → 絕不可 complete（市場層級 partial）
        stocks = (_rows("TWSE", self.T, 1) + _rows("TWSE", self.OLD, 9)
                  + _rows("TWSE", self.OLD, 2, sec="etf")
                  + _rows("TPEX", self.T, 2))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["status"], "partial")
        self.assertEqual(markets["TWSE"]["pending_rows"], 11)
        self.assertEqual(outcome, "partial")

    def test_tpex_few_hits_not_complete(self):
        # P0：TPEX 118 檔僅少數達標 → 不可 complete
        stocks = (_rows("TWSE", self.T, 2) + _rows("TWSE", self.T, 1, sec="etf")
                  + _rows("TPEX", self.T, 2) + _rows("TPEX", self.OLD, 116))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TPEX"]["status"], "partial")
        self.assertEqual(markets["TPEX"]["pending_rows"], 116)
        self.assertEqual(outcome, "partial")

    def test_suspended_rows_excluded_not_pending(self):
        # 明確停牌證據（trading_status="suspended"、price=None、保留 last_close
        # 語意）→ 合理排除，不進待補、市場仍可 complete
        stocks = (self._complete_stocks()
                  + _rows("TWSE", self.OLD, 3, price=None, status="suspended"))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["excluded_suspended"], 3)
        self.assertEqual(markets["TWSE"]["pending_rows"], 0)
        self.assertEqual(outcome, "complete")

    def test_price_null_without_suspended_not_excluded(self):
        # price=None 但無 suspended 狀態 → 不得自動排除，列待補（市場層級 partial）
        stocks = (self._complete_stocks()
                  + _rows("TWSE", self.OLD, 2, price=None))  # status=active
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["excluded_suspended"], 0)
        self.assertEqual(markets["TWSE"]["pending_rows"], 2)
        self.assertEqual(markets["TWSE"]["status"], "partial")
        self.assertEqual(outcome, "partial")

    def test_target_date_null_price_not_counted(self):
        # price_asof 是目標日但 price=null → 不得算入 rows_on_target，列待補
        stocks = (self._complete_stocks()
                  + _rows("TWSE", self.T, 1, price=None,
                          listing="2001-01-01"))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["rows_on_target"], 3)  # 僅原 2 個股+1 ETF
        self.assertEqual(markets["TWSE"]["pending_rows"], 1)
        self.assertEqual(outcome, "partial")

    def test_new_listing_no_history_excluded(self):
        # 新上市無歷史：具備 listing_date 證據（掛牌當日、尚無價格）才可排除
        stocks = (self._complete_stocks()
                  + _rows("TWSE", None, 2, price=None, listing=self.T)
                  + _rows("TPEX", None, 1, price=None, listing=self.T))
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["excluded_no_history"], 2)
        self.assertEqual(markets["TPEX"]["excluded_no_history"], 1)
        self.assertEqual(outcome, "complete")

    def test_no_history_without_listing_evidence_not_excluded(self):
        # 無 listing_date 證據（僅 price/asof 缺漏）→ 不得自動排除，列待補
        stocks = (self._complete_stocks()
                  + _rows("TWSE", None, 2, price=None))  # listing=None
        outcome, markets = self.outcome(stocks)
        self.assertEqual(markets["TWSE"]["excluded_no_history"], 0)
        self.assertEqual(markets["TWSE"]["pending_rows"], 2)
        self.assertEqual(outcome, "partial")

    def test_holiday_resolved_by_calendar(self):
        cal = ["2026-12-09", "2026-12-10", "2026-12-14"]
        resolved, source = self.mod._resolve_trade_day("2026-12-11", cal)
        self.assertEqual((resolved, source), ("2026-12-10", "trade-calendar"))
        # 日曆未涵蓋（候選日 > 末日）：退工作日推導並明示來源，不假裝已知
        resolved, source = self.mod._resolve_trade_day("2026-12-15", cal)
        self.assertEqual((resolved, source), ("2026-12-15", "weekday-fallback"))

    def test_expected_day_holiday_via_calendar(self):
        import datetime as _dt
        cal = ["2026-12-09", "2026-12-10", "2026-12-14"]
        now = _dt.datetime(2026, 12, 11, 15, 0,
                           tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
        with mock.patch.object(self.mod, "_load_trade_calendar_days",
                               return_value=cal):
            self.assertEqual(self.mod._expected_trade_day(now), "2026-12-10")

    def test_empty_stocks_not_failed(self):
        # 空清單：無硬失敗、無官方證據 → 保守 partial（不得虛構 deferred/failed）
        outcome, markets = self.outcome([])
        self.assertEqual(outcome, "partial")
        self.assertIsNone(markets["TWSE"]["data_as_of"])
        # 空清單＋官方未發布證據 → deferred
        outcome2, _m2 = self.outcome([], official_pending=True)
        self.assertEqual(outcome2, "deferred")


    def test_workflow_summary_runs_after_failure_and_marks_unrecorded(self):
        # 失敗後摘要仍執行：summary step 須 always()；fetch-log 無本次 outcome
        # 時明確顯示「未記錄」不沿用舊結果；且不得用 continue-on-error 洗白失敗。
        wf_path = os.path.normpath(os.path.join(
            HERE, "..", ".github/workflows/daily-update.yml"))
        wf = open(wf_path, encoding="utf-8").read()
        i = wf.index("交易日完整性摘要（outcome Job Summary）")
        seg = wf[i:wf.index("# ── append_prices", i)]
        self.assertIn("if: always() && contains(env.RAN_TASKS, 'tw-stock-daily')", seg)
        self.assertIn("outcome-summary", seg)
        self.assertIn("未記錄", seg)
        self.assertNotIn("continue-on-error", seg)

    def test_record_outcome_safe_max_failed_with_reason(self):
        # 出口①：TWSE 筆數超過 SAFE_MAX → outcome=failed 且原因辨識來源異常
        self.mod._record_outcome(
            [], failed=True,
            reason=f"TWSE 筆數超過安全閥 {self.mod.SAFE_MAX}，疑似來源異常")
        self.assertEqual(self.mod.LOG.stats["outcome"], "failed")
        self.assertIn("來源異常", self.mod.LOG.stats["outcome_reason"])

    def test_record_outcome_blocked_failed_with_reason(self):
        # 出口②：首次 run_if_pre_write_passed 失敗 → _record_outcome(blocked=True)
        # outcome=failed 且原因辨識品質阻擋（即使 stocks 資料本身完整）
        self.mod._record_outcome(
            self._complete_stocks(), blocked=True,
            reason="寫入前品質檢查 BLOCK 阻擋寫入")
        self.assertEqual(self.mod.LOG.stats["outcome"], "failed")
        self.assertIn("寫入前品質檢查", self.mod.LOG.stats["outcome_reason"])

    def test_early_exit_sources_record_before_finish(self):
        # 源碼級防回歸：兩出口都必須在 LOG.finish 前呼叫 _record_outcome
        src = open(FETCH, encoding="utf-8").read()
        i = src.index("len(twse_filtered) > SAFE_MAX")
        seg = src[i:i + 500]
        self.assertIn("_record_outcome([], failed=True", seg)
        self.assertLess(seg.index("_record_outcome"), seg.index("LOG.finish"))
        j = src.index("run_if_pre_write_passed(_precheck, _write_stocks_snapshot)")
        seg2 = src[j:j + 500]
        self.assertIn("_record_outcome(stocks, blocked=True", seg2)
        self.assertLess(seg2.index("_record_outcome"), seg2.index("LOG.finish"))

    def test_twse_failed_tpex_unattempted_not_complete(self):
        # B1：TWSE 硬失敗出口（TPEX 尚未嘗試）→ TWSE=failed、TPEX=unattempted，
        # 整體必為 failed，不得判定 complete
        outcome, markets = self.mod._trade_day_outcome(
            [], self.T, failed=True, failed_market="TWSE", unattempted=("TPEX",))
        self.assertEqual(outcome, "failed")
        self.assertEqual(markets["TWSE"]["status"], "failed")
        self.assertEqual(markets["TPEX"]["status"], "unattempted")

    def test_unattempted_market_blocks_complete_classify(self):
        # B1：任一市場 unattempted → 不得 complete（兩市場 complete 才能 complete）
        markets = {"TWSE": {"status": "complete", "rows_on_target": 1345},
                   "TPEX": {"status": "unattempted", "rows_on_target": 0}}
        outcome, _reason = self.mod._classify_outcome(markets)
        self.assertNotEqual(outcome, "complete")
        markets["TPEX"] = {"status": "complete", "rows_on_target": 118}
        self.assertEqual(self.mod._classify_outcome(markets)[0], "complete")

    def test_record_outcome_unattempted_plumbing(self):
        # B1：_record_outcome 透傳 failed_market/unattempted 至 LOG.stats markets
        self.mod._record_outcome([], failed=True, failed_market="TWSE",
                                 unattempted=("TPEX",))
        m = self.mod.LOG.stats["markets"]
        self.assertEqual(m["TWSE"]["status"], "failed")
        self.assertEqual(m["TPEX"]["status"], "unattempted")
        self.assertEqual(self.mod.LOG.stats["outcome"], "failed")

    def test_early_exits_mark_tpex_unattempted(self):
        # B1 源碼防回歸：TWSE 三出口呼叫須標記 TPEX unattempted（執行隔離證據）
        src = open(FETCH, encoding="utf-8").read()
        for anchor in ("TWSE 抓取失敗", "TWSE 回傳空（休市）", "超過安全閥"):
            self.assertIn(anchor, src)
        i = src.index("def run_daily():")
        seg = src[i:i + 4000]
        self.assertIn('unattempted=("TPEX",)', seg)
        self.assertIn('failed_market="TWSE"', seg)

    def test_rerun_record_outcome_idempotent(self):
        # 同日重跑冪等（outcome 層級）：完整狀態重判兩次結果一致、不降級；
        # 寫入層冪等由既有 _prev_asof 守衛負責（B1 不改變其語意）
        stocks = self._complete_stocks()
        o1 = self.mod._record_outcome(stocks)
        m1 = dict(self.mod.LOG.stats["markets"])
        o2 = self.mod._record_outcome(list(stocks))
        self.assertEqual(o1, "complete")
        self.assertEqual(o2, "complete")
        self.assertEqual(m1, self.mod.LOG.stats["markets"])


class UpdateStateOutcomeTests(unittest.TestCase):
    """Phase A：update_state record 彙總 outcome/markets＋舊 fetch-log 相容。"""

    def _load_us(self, tmpdir):
        state_path = os.path.join(tmpdir, "fetch-log.json")
        os.environ["UPDATE_STATE_PATH"] = state_path
        us_path = os.path.join(HERE, "..", "scripts", "update_state.py")
        spec = importlib.util.spec_from_file_location("update_state_outcome_test", us_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["update_state_outcome_test"] = mod
        spec.loader.exec_module(mod)
        return mod, state_path

    def test_record_merges_outcome_markets(self):
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            mod, path = self._load_us(td)
            markets = {"TWSE": {"data_as_of": "2026-12-11", "rows_on_target": 1345,
                                "rows_total": 1345, "status": "complete"},
                       "TPEX": {"data_as_of": "2026-12-10", "rows_on_target": 0,
                                "rows_total": 118, "status": "deferred"}}
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"update_state": {}, "outcome": "partial",
                           "target_trade_date": "2026-12-11", "markets": markets}, f)
            rc = mod.cmd_record(SimpleNamespace(task="tw-stock-daily",
                                                status="failed", failed_sources=""))
            self.assertEqual(rc, 0)
            doc = json.load(open(path, encoding="utf-8"))
            rec = doc["update_state"]["tw-stock-daily"]
            self.assertEqual(rec["outcome"], "partial")
            self.assertEqual(rec["markets"]["TWSE"]["rows_on_target"], 1345)
            # B1：outcome 綁定目標日後真正參與到期判斷——partial 綁定 lw → due，
            # 即使資料日期已達 lw（取代 Phase A「子狀態不改變 due」前提）；
            # 移除綁定欄位 → 退回既有資料日期規則（已達 lw → not-due）
            import datetime as _dt
            cal_path = os.path.join(td, "trade-calendar.json")
            with open(cal_path, "w", encoding="utf-8") as f:
                json.dump({"tw": {"trading_days": ["2026-12-09", "2026-12-10",
                                                  "2026-12-11"]}}, f)
            mod.TRADE_CALENDAR_PATH = cal_path
            mod._now = lambda: _dt.datetime(2026, 12, 11, 16, 0, tzinfo=mod._TPEI)
            mod._read_meta_date = lambda _p: "2026-12-11"
            due_with, _ = mod.check_due("tw-stock-daily", doc["update_state"])
            self.assertTrue(due_with)
            doc2 = json.loads(json.dumps(doc))
            for _k in ("outcome", "markets", "outcome_target_date", "attempts",
                       "last_attempt_at", "last_attempt_result"):
                doc2["update_state"]["tw-stock-daily"].pop(_k, None)
            due_without, _ = mod.check_due("tw-stock-daily", doc2["update_state"])
            self.assertFalse(due_without)

    def test_old_fetch_log_no_crash(self):
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            mod, path = self._load_us(td)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"update_state": {}}, f)  # 舊版：無 outcome/markets
            rc = mod.cmd_record(SimpleNamespace(task="tw-stock-daily",
                                                status="failed", failed_sources=""))
            self.assertEqual(rc, 0)
            doc = json.load(open(path, encoding="utf-8"))
            self.assertNotIn("outcome", doc["update_state"]["tw-stock-daily"])
            lines = mod.outcome_summary_lines(doc)
            self.assertTrue(any("未記錄" in x for x in lines))

    def test_last_workday_holiday_from_calendar(self):
        # P1：國定假日（涵蓋範圍內）不可誤判為應有交易日；範圍外退工作日推導
        import datetime as _dt
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _path = self._load_us(td)
            cal_path = os.path.join(td, "trade-calendar.json")
            with open(cal_path, "w", encoding="utf-8") as f:
                json.dump({"tw": {"trading_days": ["2026-12-09", "2026-12-10",
                                                  "2026-12-14"]}}, f)
            mod.TRADE_CALENDAR_PATH = cal_path
            fri_holiday = _dt.datetime(2026, 12, 11, 15, 0, tzinfo=mod._TPEI)
            self.assertEqual(mod._last_workday("tw", now=fri_holiday), "2026-12-10")
            beyond = _dt.datetime(2026, 12, 15, 15, 0, tzinfo=mod._TPEI)
            self.assertEqual(mod._last_workday("tw", now=beyond), "2026-12-15")

    def test_summary_lines_include_evidence(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _path = self._load_us(td)
            doc = {"outcome": "deferred", "target_trade_date": "2026-12-11",
                   "outcome_reason": "官方資料尚未發布（來源最新日期早於目標交易日）",
                   "target_source": "trade-calendar",
                   "markets": {"TWSE": {"data_as_of": "2026-12-10", "rows_on_target": 0,
                                        "rows_total": 1345, "status": "deferred",
                                        "pending_rows": 1345, "excluded_suspended": 0,
                                        "excluded_no_history": 0},
                               "TPEX": {"data_as_of": "2026-12-10", "rows_on_target": 0,
                                        "rows_total": 118, "status": "deferred"}},
                   "update_state": {"tw-stock-daily": {
                       "status": "stale", "stale_reason": "資料日期落後"}}}
            lines = mod.outcome_summary_lines(doc)
            joined = "\n".join(lines)
            self.assertIn("deferred", joined)
            self.assertIn("官方資料尚未發布", joined)
            self.assertIn("TWSE", joined)
            self.assertIn("trade-calendar", joined)
            self.assertIn("待補=1345", joined)
            self.assertIn("待補原因", joined)

    def test_summary_uses_top_level_outcome_only(self):
        # 本次頂層 outcome 優先：complete/partial/failed 顯示本次狀態，
        # 不被 update_state 歷史 complete 蓋過
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _path = self._load_us(td)
            for oc in ("complete", "partial", "failed"):
                doc = {"outcome": oc, "target_trade_date": "2026-12-11",
                       "update_state": {"tw-stock-daily": {"outcome": "complete"}}}
                joined = "\n".join(mod.outcome_summary_lines(doc))
                self.assertIn(f"**{oc}**", joined)
                if oc != "complete":
                    self.assertNotIn("全市場完成", joined)

    def test_summary_unrecorded_when_only_historical_outcome(self):
        # 頂層無本次 outcome（已被清除）、僅 update_state 留舊 complete
        # → 必須顯示未記錄，不得冒充本次結果
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _path = self._load_us(td)
            doc = {"update_state": {"tw-stock-daily": {
                "outcome": "complete", "status": "succeeded",
                "markets": {"TWSE": {"status": "complete"}}}}}
            joined = "\n".join(mod.outcome_summary_lines(doc))
            self.assertIn("未記錄", joined)
            self.assertNotIn("全市場完成", joined)

    def test_workflow_clears_stale_top_outcome_before_daily(self):
        # 新鮮度邊界：行情步驟前清除舊頂層 outcome（保留 update_state 與
        # 其他狀態）；fetch_data 未啟動時摘要讀到清除後 doc → 未記錄
        import subprocess
        import tempfile
        wf_path = os.path.normpath(os.path.join(
            HERE, "..", ".github/workflows/daily-update.yml"))
        wf = open(wf_path, encoding="utf-8").read()
        ic = wf.index("清除 fetch-log 舊 outcome 證據")
        id_ = wf.index("每日行情與指標＋市場摘要")
        self.assertLess(ic, id_)
        self.assertIn('doc.pop(k, None)', wf[ic:id_])
        # 實際執行 workflow 內嵌清除腳本驗證保留行為
        body = wf.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
        body = "\n".join(line[10:] if line.startswith(" " * 10) else line
                         for line in body.splitlines())
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "data"))
            p = os.path.join(td, "data", "fetch-log.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"outcome": "complete", "markets": {},
                           "written": 5,
                           "update_state": {"tw-stock-daily":
                                            {"outcome": "complete"}}}, f)
            script = os.path.join(td, "clear.py")
            with open(script, "w", encoding="utf-8") as f:
                f.write(body)
            subprocess.run([sys.executable, script], cwd=td, check=True)
            doc = json.load(open(p, encoding="utf-8"))
            self.assertNotIn("outcome", doc)
            self.assertNotIn("markets", doc)
            self.assertEqual(doc["written"], 5)
            self.assertEqual(doc["update_state"]["tw-stock-daily"]["outcome"],
                             "complete")
            with tempfile.TemporaryDirectory() as td2:
                mod, _path = self._load_us(td2)
                joined = "\n".join(mod.outcome_summary_lines(doc))
                self.assertIn("未記錄", joined)

    def test_clear_script_protects_corrupt_and_missing(self):
        # 清除腳本安全寫入：JSON 損壞／最外層非 dict → 明確失敗且原檔
        # 內容完全不變；檔案不存在 → 安全建立空物件後續流程
        import subprocess
        import tempfile
        wf_path = os.path.normpath(os.path.join(
            HERE, "..", ".github/workflows/daily-update.yml"))
        wf = open(wf_path, encoding="utf-8").read()
        body = wf.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0]
        body = "\n".join(line[10:] if line.startswith(" " * 10) else line
                         for line in body.splitlines())

        def _run(td, raw):
            os.makedirs(os.path.join(td, "data"), exist_ok=True)
            p = os.path.join(td, "data", "fetch-log.json")
            if raw is not None:
                with open(p, "wb") as f:
                    f.write(raw)
            script = os.path.join(td, "clear.py")
            with open(script, "w", encoding="utf-8") as f:
                f.write(body)
            r = subprocess.run([sys.executable, script], cwd=td,
                               capture_output=True, text=True)
            return r, p

        with tempfile.TemporaryDirectory() as td:
            # 檔案不存在：建立空物件（清除指定欄位後為 {}）
            r, p = _run(td, None)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.load(open(p, encoding="utf-8")), {})
        with tempfile.TemporaryDirectory() as td:
            # JSON 損壞：失敗且原檔 bytes 完全不變
            raw = b'{"outcome": "complete", BROKEN'
            r, p = _run(td, raw)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(open(p, "rb").read(), raw)
        with tempfile.TemporaryDirectory() as td:
            # 最外層非 dict：失敗且原檔不變
            raw = b'[1, 2, 3]'
            r, p = _run(td, raw)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(open(p, "rb").read(), raw)


class ValidIsoDateTests(unittest.TestCase):
    """Phase B1 驗收：_valid_iso_date 必須完整驗證日期字串，不得截斷接受。

    駱駛案例：v[:10] 截斷會讓 "2026-12-12-invalid"／"2026-12-12T00:00:00"／
    "2026-12-12 " 全部被誤判為合法綁定日 → 舊 outcome 可能冒充新交易日證據。
    """

    def _mod(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            os.environ["UPDATE_STATE_PATH"] = os.path.join(td, "fetch-log.json")
            us_path = os.path.join(HERE, "..", "scripts", "update_state.py")
            spec = importlib.util.spec_from_file_location("update_state_iso_test", us_path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["update_state_iso_test"] = mod
            spec.loader.exec_module(mod)
            return mod

    def test_accepts_plain_iso_date(self):
        mod = self._mod()
        self.assertEqual(mod._valid_iso_date("2026-12-12"), "2026-12-12")

    def test_rejects_impossible_calendar_date(self):
        # 2026-02-30 不存在（strptime 驗證日曆合法性）→ 拒絕
        mod = self._mod()
        self.assertIsNone(mod._valid_iso_date("2026-02-30"))

    def test_rejects_suffix_text(self):
        mod = self._mod()
        self.assertIsNone(mod._valid_iso_date("2026-12-12-invalid"))

    def test_rejects_iso_datetime(self):
        mod = self._mod()
        self.assertIsNone(mod._valid_iso_date("2026-12-12T00:00:00"))

    def test_rejects_leading_whitespace(self):
        mod = self._mod()
        self.assertIsNone(mod._valid_iso_date(" 2026-12-12"))

    def test_rejects_trailing_whitespace(self):
        mod = self._mod()
        self.assertIsNone(mod._valid_iso_date("2026-12-12 "))

    def test_rejects_none_and_non_string(self):
        mod = self._mod()
        for v in (None, 20261212, 2026.12, ["2026-12-12"], {"d": "2026-12-12"},
                  True, b"2026-12-12"):
            self.assertIsNone(mod._valid_iso_date(v), repr(v))

    def test_rejects_malformed_shapes(self):
        mod = self._mod()
        for v in ("", "2026-12", "20261212", "2026/12/12", "26-12-12",
                  "2026-13-01", "2026-00-10", "2026-12-00", "2026-12-32"):
            self.assertIsNone(mod._valid_iso_date(v), repr(v))

    def test_binding_rejects_appended_text_via_check_due(self):
        # 端到端：outcome_target_date 附加文字 → 視為無有效綁定，
        # 不得因舊 complete 判定 not-due（退回資料日期規則）
        import datetime as _dt
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            os.environ["UPDATE_STATE_PATH"] = os.path.join(td, "fetch-log.json")
            us_path = os.path.join(HERE, "..", "scripts", "update_state.py")
            spec = importlib.util.spec_from_file_location("update_state_iso_due_test",
                                                          us_path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["update_state_iso_due_test"] = mod
            spec.loader.exec_module(mod)
            cal_path = os.path.join(td, "trade-calendar.json")
            with open(cal_path, "w", encoding="utf-8") as f:
                json.dump({"tw": {"trading_days": ["2026-12-10", "2026-12-11"]}}, f)
            mod.TRADE_CALENDAR_PATH = cal_path
            fixed = _dt.datetime(2026, 12, 11, 16, 0, tzinfo=mod._TPEI)
            mod._now = lambda: fixed
            mod._read_meta_date = lambda _p: "2026-12-11"
            state = {"tw-stock-daily": {"status": "succeeded",
                                        "outcome": "complete",
                                        "outcome_target_date": "2026-12-11T00:00:00"}}
            due, reason = mod.check_due("tw-stock-daily", state)
            # 退回日期規則（資料已達 lw → not-due），但理由不得宣稱 outcome 綁定生效
            self.assertFalse(due)
            self.assertNotIn("outcome=complete", reason)


class PhaseBDueBindingTests(unittest.TestCase):
    """Phase B1：check_due outcome 綁定目標日＋最小重試軌跡（attempts）。

    固定 now＝2026-12-11（週五）16:00 台北（收盤後）→ lw=2026-12-11；
    交易日曆指向暫存檔，資料日期以 _read_meta_date mock 控制——
    全程不依賴執行當下的真實日期與正式資料檔。
    """

    LW = "2026-12-11"
    OLD = "2026-12-10"

    def _load_us(self, tmpdir):
        state_path = os.path.join(tmpdir, "fetch-log.json")
        os.environ["UPDATE_STATE_PATH"] = state_path
        us_path = os.path.join(HERE, "..", "scripts", "update_state.py")
        spec = importlib.util.spec_from_file_location("update_state_b1_test", us_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["update_state_b1_test"] = mod
        spec.loader.exec_module(mod)
        return mod, state_path

    def _setup(self, td, *, now_day=11, data_date=LW):
        import datetime as _dt
        mod, path = self._load_us(td)
        cal_path = os.path.join(td, "trade-calendar.json")
        with open(cal_path, "w", encoding="utf-8") as f:
            json.dump({"tw": {"trading_days": ["2026-12-09", "2026-12-10",
                                              "2026-12-11", "2026-12-14"]}}, f)
        mod.TRADE_CALENDAR_PATH = cal_path
        fixed = _dt.datetime(2026, 12, now_day, 16, 0, tzinfo=mod._TPEI)
        mod._now = lambda: fixed
        mod._read_meta_date = lambda _p: data_date
        return mod, path

    def _state(self, outcome=None, target=None):
        rec = {"status": "succeeded", "last_success": "2026-12-11T17:40:00+08:00"}
        if outcome is not None:
            rec["outcome"] = outcome
        if target is not None:
            rec["outcome_target_date"] = target
        return {"tw-stock-daily": rec}

    def test_complete_bound_to_lw_not_due(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td)
            due, _r = mod.check_due("tw-stock-daily",
                                    self._state("complete", self.LW))
            self.assertFalse(due)

    def test_partial_bound_to_lw_due_even_if_data_fresh(self):
        # 關鍵 B1 行為：資料日期已達 lw 但 outcome=partial → 仍到期（舊邏輯會略過）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td, data_date=self.LW)
            due, reason = mod.check_due("tw-stock-daily",
                                        self._state("partial", self.LW))
            self.assertTrue(due)
            self.assertIn("partial", reason)

    def test_deferred_and_failed_bound_to_lw_due(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td)
            for oc in ("deferred", "failed"):
                due, _r = mod.check_due("tw-stock-daily", self._state(oc, self.LW))
                self.assertTrue(due, oc)

    def test_old_complete_does_not_block_new_trade_day(self):
        # 舊日期 complete 不得阻止新交易日執行（綁定日 < lw → 退回日期規則）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td, data_date=self.OLD)
            due, _r = mod.check_due("tw-stock-daily",
                                    self._state("complete", self.OLD))
            self.assertTrue(due)

    def test_missing_target_falls_back_to_date_rule(self):
        # 缺 outcome_target_date：不得由 outcome 推定 complete；
        # 資料達 lw → 日期規則 not-due（理由不得宣稱 outcome=complete）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td, data_date=self.LW)
            due, reason = mod.check_due("tw-stock-daily", self._state("complete"))
            self.assertFalse(due)
            self.assertNotIn("outcome=complete", reason)

    def test_invalid_target_format_conservative(self):
        # 目標日期格式錯誤 → 視為無有效綁定，退回日期規則（保守不推定 complete）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td, data_date=self.OLD)
            due, _r = mod.check_due("tw-stock-daily",
                                    self._state("complete", "2026-13-45"))
            self.assertTrue(due)  # 資料落後 → 到期（非因 outcome 判定）
            mod._read_meta_date = lambda _p: self.LW
            due2, reason2 = mod.check_due("tw-stock-daily",
                                          self._state("complete", "2026-13-45"))
            self.assertFalse(due2)  # 日期規則：已達 lw
            self.assertNotIn("outcome=complete", reason2)

    def test_weekend_lw_binding_preserved(self):
        # 週末：now=週六 2026-12-12 → lw 仍為週五 12-11；
        # complete 綁定週五 → not-due，partial 綁定週五 → due（週末班可補抓）
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            mod, _ = self._setup(td, now_day=12, data_date=self.LW)
            due, _ = mod.check_due("tw-stock-daily",
                                   self._state("complete", self.LW))
            self.assertFalse(due)
            due2, _ = mod.check_due("tw-stock-daily",
                                    self._state("partial", self.LW))
            self.assertTrue(due2)

    def test_attempts_tracked_per_target_and_reset(self):
        # 最小重試軌跡：同目標日累計、跨目標日重置；last_attempt_* 隨綁定寫入
        import tempfile
        from types import SimpleNamespace

        def _write_doc(path, outcome, target):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"update_state": {}, "outcome": outcome,
                           "target_trade_date": target,
                           "markets": {"TWSE": {"status": "partial"}}}, f)

        with tempfile.TemporaryDirectory() as td:
            mod, path = self._setup(td)
            args = SimpleNamespace(task="tw-stock-daily", status="failed",
                                   failed_sources="")
            _write_doc(path, "partial", self.LW)
            mod.cmd_record(args)
            rec = json.load(open(path, encoding="utf-8"))["update_state"]["tw-stock-daily"]
            self.assertEqual(rec["attempts"], 1)
            self.assertEqual(rec["outcome_target_date"], self.LW)
            self.assertEqual(rec["last_attempt_result"], "partial")
            self.assertIn("last_attempt_at", rec)
            # 第二次執行：新頂層證據（outcome/target）＋保留既有 rec → 同目標日累計
            doc = json.load(open(path, encoding="utf-8"))
            doc["outcome"] = "partial"
            doc["target_trade_date"] = self.LW
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            mod.cmd_record(args)
            rec = json.load(open(path, encoding="utf-8"))["update_state"]["tw-stock-daily"]
            self.assertEqual(rec["attempts"], 2)
            # 換目標日 → attempts 重置為 1（舊交易日嘗試不得污染新目標日）
            doc = json.load(open(path, encoding="utf-8"))
            doc["target_trade_date"] = "2026-12-14"
            json.dump(doc, open(path, "w", encoding="utf-8"))
            mod.cmd_record(args)
            rec = json.load(open(path, encoding="utf-8"))["update_state"]["tw-stock-daily"]
            self.assertEqual(rec["attempts"], 1)
            self.assertEqual(rec["outcome_target_date"], "2026-12-14")

    def test_complete_not_overwritten_by_old_partial(self):
        # 同目標日先 partial 後 complete：最新綁定覆蓋舊 outcome，
        # check_due 判 not-due（complete 後不得因舊 partial 歷史持續重跑）
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            mod, path = self._setup(td, data_date=self.LW)
            args = SimpleNamespace(task="tw-stock-daily", status="failed",
                                   failed_sources="")
            for oc in ("partial", "complete"):
                doc = {"update_state": {}, "outcome": oc,
                       "target_trade_date": self.LW,
                       "markets": {"TWSE": {"status": oc}}}
                # 模擬 fetch_data 每次執行重寫頂層證據、保留 update_state
                if os.path.exists(path):
                    prev = json.load(open(path, encoding="utf-8"))
                    doc["update_state"] = prev.get("update_state", {})
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
                mod.cmd_record(args)
            doc = json.load(open(path, encoding="utf-8"))
            rec = doc["update_state"]["tw-stock-daily"]
            self.assertEqual(rec["outcome"], "complete")
            self.assertEqual(rec["attempts"], 2)
            due, _ = mod.check_due("tw-stock-daily", doc["update_state"])
            self.assertFalse(due)

    def test_record_without_valid_binding_clears_fields(self):
        # 本次頂層無有效 outcome 綁定（舊 fetch-log）→ 清除整組綁定欄位，
        # 不殘留舊 attempts/日期冒充本次（向下相容）
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            mod, path = self._setup(td)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"update_state": {"tw-stock-daily": {
                    "outcome": "partial", "outcome_target_date": self.LW,
                    "attempts": 3}}}, f)
            mod.cmd_record(SimpleNamespace(task="tw-stock-daily",
                                           status="failed", failed_sources=""))
            rec = json.load(open(path, encoding="utf-8"))["update_state"]["tw-stock-daily"]
            for k in ("outcome", "outcome_target_date", "attempts",
                      "last_attempt_at", "last_attempt_result"):
                self.assertNotIn(k, rec, k)


if __name__ == "__main__":
    unittest.main(verbosity=2)

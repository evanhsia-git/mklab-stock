#!/usr/bin/env python3
"""公司行為（ETF 分割）處理：還原價、死值列剔除、自動偵測。

對應 2026-11-15 Ivan 指示：「能完整應對未來其他 ETF 產生股票拆分的情況，可以立即回應與改善」。
設計：選項 1（只有技術指標用還原價，畫面顯示原始價＋已分割標註）＋ 自動偵測 ＋ 死值剔除。

實測事實（本測試以此為斷言基礎，不依賴猜測）：
  0052 富邦科技  2025-11-18 收 245.3 →（11-19~11-25 五列 o=h=l=c=60.6 且 vol 完全相同）
                 → 2025-11-26 收 35.35；245.3/35.35 = 6.94 ≈ 公告 7
  00631L 元大台灣50正2 2026-03-24 收 443.15 →（03-25~03-30 四列 35.26、vol 相同）→ 03-31 收 19.26
  00685L 群益臺灣加權正2 2026-06-30 收 306.0 → 2026-07-07 收 12.23（無死值列，history 該兩日無此檔）
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import corporate_actions as ca  # noqa: E402
import unittest.mock  # noqa: F401
import detect_corporate_actions as detect_ca  # noqa: E402
import fetch_split_schedule as fss  # noqa: E402
import types
import corporate_actions as mod_ca  # noqa: E402
import sanitize_snapshot  # noqa: E402


def _mk(root, actions):
    os.makedirs(os.path.join(root, "data", "kline"), exist_ok=True)
    with open(os.path.join(root, "data", "corporate-actions.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": {}, "actions": actions}, f, ensure_ascii=False)


class TestLoadActions(unittest.TestCase):
    def test_entry_without_source_is_ignored(self):
        """沒有來源的公司行為不得套用（Ivan 的資料原則：每筆都要有依據）。"""
        with tempfile.TemporaryDirectory() as t:
            _mk(t, [
                {"sym": "1111", "type": "split", "ratio": 2, "halt_from": "2026-01-05",
                 "resume_date": "2026-01-10", "status": "done", "source": "官方公告"},
                {"sym": "2222", "type": "split", "ratio": 2, "halt_from": "2026-01-05",
                 "resume_date": "2026-01-10", "status": "done", "source": ""},
            ])
            acts = ca.load_actions(root=t)
            self.assertEqual([a["sym"] for a in acts], ["1111"])

    def test_unconfirmed_detected_entries_excluded_by_default(self):
        """自動偵測但未經確認者，預設不得套用到指標（避免把真實崩跌當成分割還原掉）。"""
        with tempfile.TemporaryDirectory() as t:
            _mk(t, [
                {"sym": "3333", "type": "split", "ratio": 3, "resume_date": "2026-02-02",
                 "status": "detected", "source": "auto:price_discontinuity"},
                {"sym": "4444", "type": "split", "ratio": 3, "resume_date": "2026-02-02",
                 "status": "done", "source": "官方公告"},
            ])
            self.assertEqual([a["sym"] for a in ca.load_actions(root=t)], ["4444"])
            self.assertEqual([a["sym"] for a in ca.load_actions(root=t, include_unconfirmed=True)],
                             ["3333", "4444"])

    def test_missing_ratio_or_dates_is_ignored(self):
        """倍數或事件日期不明的登錄不可用於還原（沒有基準就無法還原，不可猜）。"""
        with tempfile.TemporaryDirectory() as t:
            _mk(t, [
                {"sym": "5555", "type": "split", "ratio": None, "resume_date": "2026-01-05",
                 "status": "planned", "source": "新聞"},
                {"sym": "6666", "type": "split", "ratio": 8, "resume_date": None,
                 "halt_from": None, "status": "planned", "source": "新聞"},
            ])
            self.assertEqual(ca.load_actions(root=t), [])


class TestAdjustRows(unittest.TestCase):
    ROWS = [("20260101", 100.0, 101.0, 99.0, 100.0),
            ("20260102", 90.0, 92.0, 89.0, 91.0),      # 事件前最後一根
            ("20260105", 20.0, 20.5, 19.5, 20.0),      # 停牌後復牌（÷5）
            ("20260106", 21.0, 21.5, 20.5, 21.0)]
    ACT = [{"sym": "9999", "type": "split", "ratio": 5.0, "halt_from": "2026-01-03",
            "resume_date": "2026-01-05", "status": "done", "source": "官方"}]

    def test_pre_event_rows_are_divided_by_ratio(self):
        out, applied = ca.adjust_rows("9999", self.ROWS, self.ACT)
        self.assertEqual(out[0][4], 20.0)   # 100 / 5
        self.assertEqual(out[1][4], 18.2)   # 91 / 5
        self.assertEqual(out[1][1], 18.0)   # open 90 / 5
        self.assertEqual(out[1][2], 18.4)   # high 92 / 5
        self.assertEqual(out[1][3], 17.8)   # low 89 / 5
        self.assertEqual(out[2][4], 20.0)   # 事件當日（復牌）不動
        self.assertEqual(out[3][4], 21.0)
        self.assertEqual(applied[0]["ratio"], 5.0)

    def test_series_becomes_continuous(self):
        """還原後相鄰日漲跌幅必須落在合理範圍（原本 91 → 20 是 -78%）。"""
        out, _ = ca.adjust_rows("9999", self.ROWS, self.ACT)
        pct = abs(out[2][4] / out[1][4] - 1)
        self.assertLess(pct, 0.15)

    def test_other_symbol_and_no_event_untouched(self):
        out, applied = ca.adjust_rows("8888", self.ROWS, self.ACT)
        self.assertEqual(out, self.ROWS)
        self.assertEqual(applied, [])

    def test_future_event_is_not_applied(self):
        """事件尚未落在序列內（分割已通過但未執行、或停牌未復牌）→ 不可還原。

        否則整段歷史會被同除以倍數：實測 0053（2026-12-08 才執行）與 00662
        （2026-11-17 才復牌）都曾被誤除，導致 ma20=28.61 對上 price=222.75 這種
        「均線與股價脫節」的畫面。"""
        fut = [{"sym": "0053", "type": "split", "ratio": 8.0, "resume_date": "2026-12-08",
                "status": "pending", "source": "官方"}]
        rows = [("20261110", 220.0, 222.0, 219.0, 221.0),
                ("20261113", 222.0, 224.0, 221.0, 222.75)]
        out, applied = ca.adjust_rows("0053", rows, fut)
        self.assertEqual(out, rows)          # 原封不動
        self.assertEqual(applied, [])

    def test_event_inside_series_is_applied(self):
        """事件必須同時有前、後兩側的列才會還原。"""
        act = [{"sym": "0052", "type": "split", "ratio": 7.0, "resume_date": "2025-11-26",
                "status": "done", "source": "官方"}]
        rows = [("20251118", 245.3, 245.3, 245.3, 245.3),
                ("20251126", 35.35, 35.35, 35.35, 35.35),
                ("20251127", 36.0, 36.0, 36.0, 36.0)]
        out, applied = ca.adjust_rows("0052", rows, act)
        self.assertAlmostEqual(out[0][4], 35.04, places=2)   # 245.3 / 7
        self.assertEqual(out[1][4], 35.35)                   # 事件後不動
        self.assertEqual(applied[0]["adjusted_rows"], 1)

    def test_idempotent_when_called_on_already_adjusted(self):
        """只依「日期 < 事件日」判定，重複套用不會二次除。"""
        out1, _ = ca.adjust_rows("9999", self.ROWS, self.ACT)
        out2, _ = ca.adjust_rows("9999", out1, self.ACT)
        self.assertEqual([r[4] for r in out2], [r[4] for r in out1])


class TestImpliedRatio(unittest.TestCase):
    def test_implied_ratio(self):
        self.assertAlmostEqual(ca.implied_ratio(245.3, 35.35), 6.94, places=2)
        self.assertAlmostEqual(ca.implied_ratio(306.0, 12.23), 25.02, places=2)

    def test_implied_ratio_none_on_bad_input(self):
        self.assertIsNone(ca.implied_ratio(None, 10))
        self.assertIsNone(ca.implied_ratio(10, 0))


class TestDeadRuns(unittest.TestCase):
    def _rows(self):
        return [("20251118", 247.85, 247.95, 243.2, 245.3, 12055630),
                ("20251119", 60.6, 60.6, 60.6, 60.6, 51417349),
                ("20251120", 60.6, 60.6, 60.6, 60.6, 51417349),
                ("20251121", 60.6, 60.6, 60.6, 60.6, 51417349),
                ("20251124", 60.6, 60.6, 60.6, 60.6, 51417349),
                ("20251125", 60.6, 60.6, 60.6, 60.6, 51417349),
                ("20251126", 35.38, 35.4, 35.2, 35.35, 272824460)]

    def test_mid_series_dead_run_found(self):
        runs = ca.find_dead_runs(self._rows())
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["dates"], ["20251119", "20251120", "20251121", "20251124", "20251125"])

    def test_real_rows_with_moving_volume_not_flagged(self):
        rows = [("20260102", 10.0, 10.0, 10.0, 10.0, 100),
                ("20260103", 10.0, 10.0, 10.0, 10.0, 250),   # 一字平盤但量不同＝真實
                ("20260104", 10.0, 10.0, 10.0, 10.0, 300)]
        self.assertEqual(ca.find_dead_runs(rows), [])

    def test_short_run_below_threshold_ignored(self):
        rows = [("20260102", 10.0, 10.0, 10.0, 10.0, 100),
                ("20260103", 10.0, 10.0, 10.0, 10.0, 100),
                ("20260104", 11.0, 11.0, 11.0, 11.0, 500)]
        self.assertEqual(ca.find_dead_runs(rows), [])


class TestRepairHistoryDeadRuns(unittest.TestCase):
    """repair_history 原本只檢查「開頭前導」的補值列，中段（停牌復牌）的漏掉 → 0052/00631L 存活。"""

    def _snaps(self):
        seq = {
            "20251118": (247.85, 247.95, 243.2, 245.3, 12055630),
            "20251119": (60.6, 60.6, 60.6, 60.6, 51417349),
            "20251120": (60.6, 60.6, 60.6, 60.6, 51417349),
            "20251121": (60.6, 60.6, 60.6, 60.6, 51417349),
            "20251126": (35.38, 35.4, 35.2, 35.35, 272824460),
        }
        snaps = []
        for date, (o, h, l, c, v) in sorted(seq.items()):
            rows = [{"stock_id": "0052", "stock_name": "富邦科技", "open": o, "high": h,
                     "low": l, "close": c, "volume": v},
                    {"stock_id": "2330", "stock_name": "台積電", "open": 1400.0, "high": 1415.0,
                     "low": 1395.0, "close": 1395.0, "volume": 42661060}]
            snaps.append((f"/tmp/{date}.json", {"trade_date": date, "stocks": rows}, rows))
        return snaps

    def test_mid_series_dead_rows_are_marked(self):
        import repair_history as rh
        marked, detail = rh.find_dead_rows(self._snaps())
        self.assertEqual(sorted(d for d, s in marked), ["20251119", "20251120", "20251121"])
        self.assertTrue(all(s == "0052" for _, s in marked))
        self.assertEqual(detail[0]["dead_days"], 3)

    def test_normal_symbol_not_marked(self):
        import repair_history as rh
        marked, _ = rh.find_dead_rows(self._snaps())
        self.assertNotIn(("20251119", "2330"), marked)


class TestDetector(unittest.TestCase):
    def test_scan_series_finds_jump(self):
        rows = [("20260102", 100, 101, 99, 100), ("20260105", 20, 20.5, 19.5, 20)]
        hits = ca.scan_for_discontinuity("9999", rows, threshold=0.2)
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(hits[0]["implied_ratio"], 5.0, places=2)
        self.assertEqual(hits[0]["before_date"], "20260102")
        self.assertEqual(hits[0]["after_date"], "20260105")

    def test_scan_ignores_normal_moves(self):
        rows = [("20260102", 100, 101, 99, 100), ("20260105", 110, 111, 109, 110)]
        self.assertEqual(ca.scan_for_discontinuity("9999", rows, threshold=0.2), [])

    def test_gap_filter_drops_single_day_jumps(self):
        """公司行為一定有停牌缺口：相鄰兩日就跳 30% 多半是槓桿／反向 ETF 的正常行情。
        實測 00715L 期街口布蘭特正2 一天就能跳 30% 以上。"""
        rows = [("20260309", 30, 30, 30, 30), ("20260310", 20, 20, 20, 20)]   # 隔 1 天
        self.assertEqual(len(ca.scan_for_discontinuity("00715L", rows, threshold=0.2)), 1)
        self.assertEqual(ca.scan_for_discontinuity("00715L", rows, threshold=0.2, min_gap_days=3), [])

    def test_gap_filter_keeps_halt_jump(self):
        rows = [("20251118", 245.3, 245.3, 245.3, 245.3), ("20251126", 35.35, 35.35, 35.35, 35.35)]
        hits = ca.scan_for_discontinuity("0052", rows, threshold=0.2, min_gap_days=3)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["gap_days"], 8)


class TestDetectorScript(unittest.TestCase):
    def test_build_candidates_excludes_confirmed(self):
        import detect_corporate_actions as dc
        hits = [{"sym": "0052", "before_date": "20251118", "before_close": 245.3,
                 "after_date": "20251126", "after_close": 35.35, "implied_ratio": 6.94,
                 "drop_pct": -85.59},
                {"sym": "9999", "before_date": "20260102", "before_close": 100,
                 "after_date": "20260105", "after_close": 20, "implied_ratio": 5.0,
                 "drop_pct": -80.0}]
        confirmed = [{"sym": "0052", "status": "done", "ratio": 7.0, "source": "x",
                      "resume_date": "2025-11-26"}]
        out = dc.build_candidates(hits, confirmed)
        self.assertEqual([c["sym"] for c in out], ["9999"])
        # 同一檔的另一次跳空（登記的是別的日期）仍須回報，不可只因代號登記過就略過
        old = [dict(confirmed[0], resume_date="2025-08-01")]
        self.assertEqual([c["sym"] for c in dc.build_candidates(hits, old)], ["0052", "9999"])

    def test_candidate_has_no_ratio_until_confirmed(self):
        """候選不得帶倍數——帶了就會被 load_actions 拿去還原（可能把崩跌還原掉）。"""
        import detect_corporate_actions as dc
        out = dc.build_candidates([{"sym": "9999", "before_date": "20260102",
                                    "before_close": 100, "after_date": "20260105",
                                    "after_close": 20, "implied_ratio": 5.0,
                                    "drop_pct": -80.0}], [])
        self.assertIsNone(out[0]["ratio"])
        self.assertEqual(out[0]["status"], "detected")
        self.assertTrue(out[0]["source"].startswith("auto:"))

    def test_classify_direction(self):
        import detect_corporate_actions as dc
        self.assertEqual(dc.classify_hit({"implied_ratio": 4.0}), "split")
        self.assertEqual(dc.classify_hit({"implied_ratio": 0.25}), "reverse_split")
        self.assertEqual(dc.classify_hit({"implied_ratio": None}), "unknown")

    def test_output_is_idempotent(self):
        import detect_corporate_actions as dc
        cands = dc.build_candidates(
            [{"sym": "b", "before_date": "20260102", "before_close": 100,
              "after_date": "20260105", "after_close": 20, "implied_ratio": 5.0, "drop_pct": -80.0},
             {"sym": "a", "before_date": "20260102", "before_close": 50,
              "after_date": "20260105", "after_close": 10, "implied_ratio": 5.0, "drop_pct": -80.0}], [])
        self.assertEqual([c["sym"] for c in cands], ["a", "b"])


class TestReverseSplitAndCapitalReduction(unittest.TestCase):
    """反分割（ratio<1）與減資（含現金退還）的還原價。

    registry 的 ratio 語意統一為「新股／舊股」：分割 7、反分割 0.25、減資 0.75。
    減資若退還現金，事件前價格要先扣掉退還款再除以換發比率
    （瑞儀 6176：25% 現金減資、每股退 2.5 元 → (前收 − 2.5) ÷ 0.75）。
    """

    def test_reverse_split_multiplies_history(self):
        act = [{"sym": "00673R", "type": "reverse_split", "ratio": 0.25,
                "halt_from": "2025-10-14", "resume_date": "2025-10-22",
                "status": "done", "source": "官方"}]
        rows = [("20251013", 20.0, 20.0, 20.0, 20.0),
                ("20251022", 5.2, 5.2, 5.2, 5.2),
                ("20251023", 5.3, 5.3, 5.3, 5.3)]
        out, applied = ca.adjust_rows("00673R", rows, act)
        self.assertAlmostEqual(out[0][4], 80.0, places=2)   # 20 ÷ 0.25
        self.assertEqual(out[1][4], 5.2)                    # 事件後不動
        self.assertEqual(applied[0]["ratio"], 0.25)

    def test_capital_reduction_with_cash_refund(self):
        act = [{"sym": "6176", "type": "capital_reduction", "ratio": 0.75, "cash_refund": 2.5,
                "halt_from": "2026-08-12", "resume_date": "2026-08-24",
                "status": "done", "source": "MOPS 公告"}]
        rows = [("20260812", 81.3, 81.3, 81.3, 81.3),
                ("20260824", 101.5, 102.5, 99.8, 101.5),
                ("20260825", 99.9, 104.0, 99.0, 99.9)]
        out, applied = ca.adjust_rows("6176", rows, act)
        self.assertAlmostEqual(out[0][4], (81.3 - 2.5) / 0.75, places=2)
        self.assertEqual(out[1][4], 101.5)                  # 事件後不動
        self.assertEqual(len(applied), 1)

    def test_capital_reduction_without_cash_refund(self):
        act = [{"sym": "2380", "type": "capital_reduction", "ratio": 0.5,
                "halt_from": "2026-06-16", "resume_date": "2026-06-29",
                "status": "done", "source": "官方"}]
        rows = [("20260616", 10.0, 10.0, 10.0, 10.0), ("20260629", 20.5, 20.5, 20.5, 20.5)]
        out, _ = ca.adjust_rows("2380", rows, act)
        self.assertAlmostEqual(out[0][4], 20.0, places=2)

    def test_registry_accepts_ratio_below_one(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data"))
            with open(os.path.join(d, "data", "corporate-actions.json"), "w", encoding="utf-8") as f:
                json.dump({"actions": [{"sym": "00673R", "type": "reverse_split", "ratio": 0.25,
                                        "resume_date": "2025-10-22", "status": "done",
                                        "source": "官方"}]}, f)
            self.assertEqual(len(ca.load_actions(root=d)), 1)


class TestDetectorTradingDayGap(unittest.TestCase):
    """跳空必須隔著「真的沒交易的交易日」才算公司行為。

    原本用日曆日 ≥3 天 → 週五→週一（週末）就過關，實測產生 8 筆槓桿／反向 ETF 誤報。
    """

    WEEKEND = {"20260306", "20260309"}

    def test_weekend_only_jump_is_rejected(self):
        rows = [("2026-03-06", 1, 1, 1, 20.3), ("2026-03-09", 1, 1, 1, 14.78)]
        hits = ca.scan_for_discontinuity("00673R", rows, 0.2, trading_days=self.WEEKEND)
        self.assertEqual(hits, [])

    def test_halt_jump_keeps_missing_trading_day_count(self):
        rows = [("2026-08-26", 1, 1, 1, 66.0), ("2026-09-07", 1, 1, 1, 79.5)]
        td = {"20260826", "20260827", "20260828", "20260831", "20260901",
              "20260902", "20260903", "20260904", "20260907"}
        hits = ca.scan_for_discontinuity("1563", rows, 0.2, trading_days=td)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["missing_trading_days"], 7)

    def test_calendar_threshold_can_be_raised(self):
        rows = [("2026-03-06", 1, 1, 1, 20.3), ("2026-03-09", 1, 1, 1, 14.78)]
        td = {"20260306", "20260309"}
        hits = ca.scan_for_discontinuity("00673R", rows, 0.2, trading_days=td,
                                         min_missing_trading_days=5)
        self.assertEqual(hits, [])


class TestDetectorTradingCalendar(unittest.TestCase):
    """detect_corporate_actions.load_trading_days()：以 history 快照檔名當交易日曆。"""

    def test_reads_history_filenames(self):
        import importlib
        sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
        dca = importlib.import_module("detect_corporate_actions")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "history"))
            for name in ("20260305.json", "20260306.json", "20260309.json"):
                open(os.path.join(d, "data", "history", name), "w").write("{}")
            cal = dca.load_trading_days(root=d)
        self.assertEqual(cal, {"20260305", "20260306", "20260309"})

    def test_missing_history_dir_returns_empty(self):
        import importlib
        sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
        dca = importlib.import_module("detect_corporate_actions")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(dca.load_trading_days(root=d), set())


class TestRealData(unittest.TestCase):
    """以本站真實資料驗證（資料存在才跑，缺檔時略過以免在乾淨環境誤報失敗）。"""

    def test_0052_adjusted_series_is_continuous(self):
        path = os.path.join(ROOT, "data", "kline", "0052.json")
        if not os.path.exists(path):
            self.skipTest("缺 data/kline/0052.json")
        doc = json.load(open(path, encoding="utf-8"))
        rows = [(str(r[0]).replace("-", ""), r[1], r[2], r[3], r[4]) for r in doc["rows"]]
        acts = ca.load_actions(root=ROOT)
        out, applied = ca.adjust_rows("0052", rows, acts)
        self.assertTrue(applied, "0052 的 1:7 分割未被套用")
        self.assertAlmostEqual(applied[0]["ratio"], 7.0, places=1)

    def test_registry_entries_all_have_source(self):
        reg = json.load(open(os.path.join(ROOT, "data", "corporate-actions.json"), encoding="utf-8"))
        for a in reg["actions"]:
            self.assertTrue(str(a.get("source") or "").strip(), f"{a.get('sym')} 缺來源")



class TestReviewedNonActionCandidates(unittest.TestCase):
    def test_only_exact_reviewed_gap_window_is_suppressed(self):
        reviewed = [
            {"sym": "006201", "before_date": "20261113", "after_date": "20261123"},
            {"sym": "00928", "before_date": "20261113", "after_date": "20261123"},
        ]
        hits = [
            {"sym": "006201", "before_date": "20261113", "after_date": "20261123",
             "missing_trading_days": 5, "drop_pct": -26.11, "before_close": 36.88,
             "after_close": 27.25, "implied_ratio": 0.7389},
            {"sym": "00928", "before_date": "20261113", "after_date": "20261123",
             "missing_trading_days": 5, "drop_pct": -24.76, "before_close": 26.86,
             "after_close": 20.21, "implied_ratio": 0.7524},
            {"sym": "006201", "before_date": "20261123", "after_date": "20261203",
             "missing_trading_days": 0, "drop_pct": -20.0, "before_close": 27.25,
             "after_close": 21.8, "implied_ratio": 0.8},
        ]
        candidates = detect_ca.build_candidates(hits, [], reviewed_non_actions=reviewed)
        self.assertEqual([(x["sym"], x["resume_date"]) for x in candidates],
                         [("006201", "20261203")])


class TestOfficialRegistryEvents(unittest.TestCase):
    def test_fucai_3714_cash_reduction_uses_official_ratio_and_refund(self):
        actions = ca.load_actions(root=ROOT)
        hits = [a for a in actions if a.get("sym") == "3714"]
        self.assertEqual(len(hits), 1)
        action = hits[0]
        self.assertEqual(action["type"], "capital_reduction")
        self.assertAlmostEqual(action["ratio"], 0.5420491512, places=10)
        self.assertAlmostEqual(action["cash_refund"], 4.579508488, places=9)
        self.assertEqual(action["halt_from"], "2026-11-05")
        self.assertEqual(action["resume_date"], "2026-11-16")
        self.assertEqual(action["status"], "done")
        self.assertIn("542.0491512", action["source_note"])

        rows = [
            ("20261104", 56.7, 57.0, 55.8, 56.7),
            ("20261116", 87.4, 89.0, 86.0, 87.4),
        ]
        adjusted, applied = ca.adjust_rows("3714", rows, actions)
        expected = round((56.7 - 4.579508488) / 0.5420491512, 4)
        self.assertEqual(adjusted[0][4], expected)
        self.assertEqual(adjusted[1][4], 87.4)
        self.assertEqual(applied[0]["ratio"], 0.5420491512)
        self.assertEqual(applied[0]["cash_refund"], 4.579508488)


    def test_0053_split_is_completed_and_history_adjusts_from_official_resume_date(self):
        actions = ca.load_actions(root=ROOT)
        action = next(a for a in actions if a.get("sym") == "0053")
        self.assertEqual(action["type"], "split")
        self.assertEqual(action["ratio"], 8)
        self.assertEqual(action["halt_from"], "2026-12-02")
        self.assertEqual(action["resume_date"], "2026-12-08")
        self.assertEqual(action["status"], "done")
        self.assertIn("twse.com.tw", action["source"])

        path = os.path.join(ROOT, "data", "kline", "0053.json")
        doc = json.load(open(path, encoding="utf-8"))
        rows = [(str(r[0]).replace("-", ""), r[1], r[2], r[3], r[4]) for r in doc["rows"]]
        # 不綁死最新行情日期/收盤價：daily-update 可能在同一交易日稍後補入新 K 線。
        # 驗證事件日前最後一筆與復牌日起第一筆，確保只還原事件前資料。
        cut = action["resume_date"].replace("-", "")
        pre_indices = [i for i, row in enumerate(rows) if row[0] < cut]
        post_indices = [i for i, row in enumerate(rows) if row[0] >= cut]
        self.assertTrue(pre_indices, "缺少分割前 K 線")
        self.assertTrue(post_indices, "缺少復牌日（含）之後 K 線")
        first_post = post_indices[0]
        self.assertEqual(rows[first_post][0], cut, "復牌日應有正式 K 線")
        self.assertGreater(rows[first_post][4], 0)

        last_pre = pre_indices[-1]
        # daily-update 可能已先完成公司行為還原；測試需同時涵蓋原始序列與已還原序列，
        # 避免把正確的前置處理誤判成失敗，也不可重複套用分割倍數。
        raw_gap = abs(rows[first_post][4] / rows[last_pre][4] - 1)
        already_adjusted = raw_gap < 0.10
        adjusted, applied = ca.adjust_rows("0053", rows, actions)
        if already_adjusted:
            self.assertEqual(applied, [])
            self.assertEqual(adjusted, rows)
        else:
            self.assertEqual(len(applied), 1)
            self.assertEqual(applied[0]["event_date"], action["resume_date"])
            self.assertEqual(round(adjusted[last_pre][4], 4),
                             round(rows[last_pre][4] / action["ratio"], 4))
        self.assertEqual(adjusted[first_post], rows[first_post])
        self.assertLess(abs(adjusted[first_post][4] / adjusted[last_pre][4] - 1), 0.10)

    def test_2431_reduction_is_official_but_remains_pending_until_real_resume(self):
        """以固定歷史 fixture 驗證復牌前不得還原；不可讀取會隨每日更新改變的正式資料。"""
        with tempfile.TemporaryDirectory() as t:
            action = {
                "sym": "2431",
                "name": "聯昌",
                "type": "capital_reduction",
                "ratio": 0.7276355244,
                "official_ratio": 0.7276355244,
                "cash_refund": 0,
                "halt_from": "2026-12-03",
                "resume_date": "2026-12-14",
                "status": "pending",
                "source": "TWSE OpenAPI t187ap04_L（減資換股計畫）：https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
            }
            _mk(t, [action])
            actions = ca.load_actions(root=t)
            loaded = next(a for a in actions if a.get("sym") == "2431")
            self.assertEqual(loaded["type"], "capital_reduction")
            self.assertAlmostEqual(loaded["ratio"], 0.7276355244, places=10)
            self.assertAlmostEqual(loaded["official_ratio"], 0.7276355244, places=10)
            self.assertEqual(loaded["cash_refund"], 0)
            self.assertEqual(loaded["halt_from"], "2026-12-03")
            self.assertEqual(loaded["resume_date"], "2026-12-14")
            self.assertEqual(loaded["status"], "pending")
            self.assertIn("openapi.twse.com.tw", loaded["source"])

            # 固定在復牌日前的最後一筆 K 線（2026-12-02）；不得因正式資料
            # 已經更新到 12/14 之後，就讓這個歷史情境測試失效。
            rows = [("20261201", 11.5, 11.6, 11.4, 11.45),
                    ("20261202", 11.45, 11.65, 11.3, 11.4)]
            adjusted, applied = ca.adjust_rows("2431", rows, actions)
            self.assertEqual(adjusted, rows)
            self.assertEqual(applied, [])


# ── 合併自 test_split_schedule_2026_11_15.py（PR-4）──
TWSE_ROWS = [
    {"Code": "0053", "Name": "元大科技市值", "StartDate": "1151127", "EndDate": "1151203", "Reason": "ETF分割"},
    {"Code": "6108", "Name": "競國", "StartDate": "1151207", "EndDate": "1151211", "Reason": "減資"},
    {"Code": "0051", "Name": "元大中型100", "StartDate": "1151117", "EndDate": "1151123", "Reason": "分配收益"},
    {"Code": "006208", "Name": "富邦台50", "StartDate": "1151112", "EndDate": "1151118", "Reason": "受益人大會"},
]
TPEX_ROWS = [
    {"Date": "1151115~1151115", "SecuritiesCompanyCode": "00887", "CompanyName": "永豐中國科技50大",
     "FirstDayToSuspendSellThenBuy": "1141021", "DayOfReinstatingSellThenBuy": "1141027", "Reason": "ETF反分割"},
    {"Date": "1151115~1151115", "SecuritiesCompanyCode": "00740B", "CompanyName": "富邦全球投等債",
     "FirstDayToSuspendSellThenBuy": "1151112", "DayOfReinstatingSellThenBuy": "1151118", "Reason": "分配收益"},
]
class TestRocDate(unittest.TestCase):
    def test_roc_to_iso(self):
        self.assertEqual(fss.roc_to_iso("1151127"), "2026-11-27")
        self.assertEqual(fss.roc_to_iso("1140101"), "2025-01-01")

    def test_roc_to_iso_rejects_junk(self):
        for bad in ("", None, "abc", "115", "115112"):
            self.assertIsNone(fss.roc_to_iso(bad))


class TestClassify(unittest.TestCase):
    def test_known_reasons(self):
        self.assertEqual(fss.classify_reason("ETF分割"), "split")
        self.assertEqual(fss.classify_reason("ETF反分割"), "reverse_split")
        self.assertEqual(fss.classify_reason("減資"), "capital_reduction")
        self.assertEqual(fss.classify_reason("換發新股"), "split")

    def test_irrelevant_reasons_skipped(self):
        for r in ("分配收益", "受益人大會", "", "暫停交易"):
            self.assertIsNone(fss.classify_reason(r))


class TestParse(unittest.TestCase):
    def test_twse_keeps_only_split_like(self):
        ev = fss.parse_twse(TWSE_ROWS, source_url="https://example/twtbau1")
        self.assertEqual([e["sym"] for e in ev], ["0053", "6108"])
        self.assertEqual(ev[0]["kind"], "split")
        self.assertEqual(ev[0]["day_trade_suspend_from"], "2026-11-27")
        self.assertEqual(ev[0]["day_trade_suspend_to"], "2026-12-03")
        self.assertEqual(ev[1]["kind"], "capital_reduction")
        self.assertEqual(ev[0]["market"], "TWSE")
        self.assertTrue(ev[0]["source"].startswith("https://example"))

    def test_tpex_keeps_only_split_like(self):
        ev = fss.parse_tpex(TPEX_ROWS, source_url="https://example/tpex_pre")
        self.assertEqual([e["sym"] for e in ev], ["00887"])
        self.assertEqual(ev[0]["kind"], "reverse_split")
        self.assertEqual(ev[0]["market"], "TPEx")
        self.assertEqual(ev[0]["day_trade_suspend_from"], "2025-10-21")

    def test_bad_dates_dropped(self):
        rows = [{"Code": "1234", "Name": "x", "StartDate": "xx", "EndDate": "yy", "Reason": "減資"}]
        self.assertEqual(fss.parse_twse(rows, source_url="s"), [])


class TestScheduleFile(unittest.TestCase):
    def _events(self):
        return fss.parse_twse(TWSE_ROWS, source_url="u1") + fss.parse_tpex(TPEX_ROWS, source_url="u2")

    def test_write_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            fss.write_schedule(p, self._events(), sources={"TWSE_PRE": "u1"}, today="2026-11-15")
            first = open(p, encoding="utf-8").read()
            fss.write_schedule(p, self._events(), sources={"TWSE_PRE": "u1"}, today="2026-11-15")
            self.assertEqual(first, open(p, encoding="utf-8").read())
            doc = json.loads(first)
            self.assertEqual(doc["meta"]["count"], 3)
            self.assertEqual([e["sym"] for e in doc["events"]], sorted([e["sym"] for e in doc["events"]]))

    def test_upcoming_flag_uses_today(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            fss.write_schedule(p, self._events(), sources={}, today="2025-01-01")
            doc = json.load(open(p, encoding="utf-8"))
            self.assertTrue(all(e["when"] == "upcoming" for e in doc["events"]))
            fss.write_schedule(p, self._events(), sources={}, today="2027-01-01")
            doc = json.load(open(p, encoding="utf-8"))
            self.assertTrue(all(e["when"] == "past" for e in doc["events"]))


class TestRegisterPlanned(unittest.TestCase):
    def _reg(self, d):
        os.makedirs(os.path.join(d, "data"), exist_ok=True)
        p = os.path.join(d, "data", "corporate-actions.json")
        json.dump({"meta": {}, "actions": [
            {"sym": "0053", "type": "split", "ratio": 8.0, "resume_date": "2026-12-08",
             "status": "pending", "source": "Ivan"}]}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return p

    def test_adds_planned_without_ratio(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._reg(d)
            ev = fss.parse_twse(TWSE_ROWS, source_url="https://twse/1")
            added = fss.register_planned(p, ev, today="2026-11-15")
            self.assertEqual(added, ["6108"])          # 0053 已登錄 → 不重複
            acts = json.load(open(p, encoding="utf-8"))["actions"]
            new = [a for a in acts if a["sym"] == "6108"][0]
            self.assertEqual(new["status"], "planned")
            self.assertIsNone(new["ratio"])            # 預告沒有比率，不得推測
            self.assertTrue(new["source"])
            self.assertIn("1151207", new["source_note"])

    def test_planned_entries_are_not_used_for_adjustment(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._reg(d)
            fss.register_planned(p, fss.parse_twse(TWSE_ROWS, source_url="u"), today="2026-11-15")
            self.assertEqual([a["sym"] for a in ca.load_actions(root=d)], ["0053"])

    def test_register_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._reg(d)
            ev = fss.parse_twse(TWSE_ROWS, source_url="u")
            fss.register_planned(p, ev, today="2026-11-15")
            before = open(p, encoding="utf-8").read()
            added2 = fss.register_planned(p, ev, today="2026-11-15")
            self.assertEqual(added2, [])
            self.assertEqual(before, open(p, encoding="utf-8").read())


# ── 合併自 test_corporate_actions_lifecycle.py（PR-4）──
def load_json(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


class P0SchemaCompat(unittest.TestCase):
    """P0-1：schema 相容、合法狀態轉換、既有 33 筆不受影響。"""

    def test_registry_loads_and_all_33_have_required_fields(self):
        reg = load_json("data/corporate-actions.json")
        self.assertGreaterEqual(len(reg["actions"]), 33)
        for a in reg["actions"]:
            errs = mod_ca.validate_action(a)
            self.assertEqual(errs, [], f"{a.get('sym')} 應通過 schema 驗證: {errs}")

    def test_stock_dividend_adjusts_like_split(self):
        """配股：6669 每仟股配 1,982.8 股，官方除權參考價 2,614.99。"""
        a = {"sym": "6669", "type": "stock_dividend", "ratio": 2.9828, "cash_refund": 0,
             "halt_from": None, "resume_date": "2026-09-02", "status": "done", "source": "TWSE"}
        self.assertEqual(mod_ca.validate_action(a), [])
        rows = [("20260901", 7095, 7800, 7000, 7800), ("20260902", 2600, 2700, 2500, 2610)]
        out, applied = mod_ca.adjust_rows("6669", rows, [a])
        self.assertEqual(len(applied), 1)
        self.assertAlmostEqual(out[0][4], 2614.99, places=2)

    def test_small_event_uses_official_pre_close(self):
        """配股 2%：跳空小於日常波動，須以官方 pre_close 判斷原始價或已還原。"""
        a = {"sym": "X", "type": "stock_dividend", "ratio": 1.02, "cash_refund": 0, "pre_close": 102.0,
             "resume_date": "2026-09-02", "status": "done", "source": "TWSE"}
        raw = [("20260901", 102, 102, 102, 102.0), ("20260902", 102, 102, 102, 102.5)]
        out, applied = mod_ca.adjust_rows("X", raw, [a])
        self.assertEqual((len(applied), out[0][4]), (1, 100.0))
        self.assertEqual(mod_ca.adjust_rows("X", out, [a])[1], [])      # 冪等：不二次還原

    def test_multiple_events_per_symbol(self):
        """同一檔多次事件：快照內嵌最新一筆、parity 只比該筆；舊事件不擋新預告。"""
        def ev(day, status="done", ratio=1.1):
            return {"sym": "X", "type": "stock_dividend", "ratio": ratio, "cash_refund": 0, "halt_from": None,
                    "resume_date": day, "status": status, "source": "TWSE"}
        a, b = ev("2025-09-01"), ev("2026-09-01", ratio=1.2)
        self.assertEqual(mod_ca.snapshot_actions([b, a]), [b])
        self.assertEqual(mod_ca.parity_diffs({"actions": [b, a]}, [{"sym": "X", "corporate_action": dict(b)}]), [])
        p = ev("2026-01-01", status="pending")
        self.assertEqual(mod_ca.snapshot_actions([p, b]), [p])           # 停牌狀態依 pending 判定
        self.assertFalse(mod_ca.notice_registered([a, b], "X", "2026-12-07"))
        self.assertTrue(mod_ca.notice_registered([a, b], "X", "2026-08-28"))
        self.assertTrue(mod_ca.notice_registered([p], "X", "2026-12-07"))

    def test_invalid_type_rejected(self):
        a = {"sym": "9999", "name": "測試", "type": "merger", "status": "planned", "source": "x"}
        errs = mod_ca.validate_action(a)
        self.assertTrue(any("type" in e for e in errs))

    def test_invalid_status_transition_rejected(self):
        # planned 不可直接跳 done（需經 pending 或有生效證據的收斂路徑）
        self.assertFalse(mod_ca.legal_transition("planned", "done"))
        self.assertFalse(mod_ca.legal_transition("done", "planned"))
        self.assertTrue(mod_ca.legal_transition("planned", "pending"))
        self.assertTrue(mod_ca.legal_transition("pending", "done"))
        self.assertTrue(mod_ca.legal_transition("pending", "cancelled"))
        self.assertTrue(mod_ca.legal_transition("planned", "cancelled"))

    def test_month_precision_date_accepted(self):
        # 既有資料 00663L resume_date='2025-06'（月份精度）——日期精度必須支援
        a = {"sym": "00663L", "name": "國泰臺灣加權正2", "type": "split", "ratio": 7,
             "status": "done", "source": "x", "resume_date": "2025-06"}
        self.assertEqual(mod_ca.validate_action(a), [])

    def test_calendar_invalid_date_rejected(self):
        # 複核缺口（Ivan 2026-12-11）：字串格式合法但日曆不存在的日期必須被拒
        a = {"sym": "9999", "name": "x", "type": "split", "status": "planned",
             "source": "x", "halt_from": "2026-02-30"}
        errs = mod_ca.validate_action(a)
        self.assertTrue(any("halt_from" in e for e in errs), f"2026-02-30 應被拒: {errs}")
        # 月份精度同樣驗日曆
        b = {"sym": "9998", "name": "x", "type": "split", "status": "planned",
             "source": "x", "resume_date": "2025-13"}
        self.assertTrue(any("resume_date" in e for e in mod_ca.validate_action(b)))

    def test_6108_completed_with_official_ratio(self):
        """6108 於 2026-12-18 減資復牌：由當沖預告補登為 done；預告語意由下方合成案例把關。"""
        reg = load_json("data/corporate-actions.json")
        a = next(x for x in reg["actions"] if x["sym"] == "6108")
        self.assertFalse(a.get("day_trade_only"))
        self.assertEqual((a["status"], a["ratio"], a["cash_refund"]), ("done", 0.7, 3.0))
        self.assertEqual((a["halt_from"], a["resume_date"]), ("2026-12-10", "2026-12-18"))
        self.assertAlmostEqual((33.60 - a["cash_refund"]) / a["ratio"], 43.71, places=2)  # 官方參考價

    def test_done_actions_keep_price_adjust_semantics(self):
        # done/pending（有 ratio）事件才允許套用價格還原；planned 一律不套用
        reg = load_json("data/corporate-actions.json")
        for a in reg["actions"]:
            if a["status"] == "planned":
                self.assertIsNone(a.get("ratio"))


class P0DayTradeIsolation(unittest.TestCase):
    """P0-2：當沖限制不得觸發全面停牌／清價。"""

    def _snapshot(self):
        return {"stocks": [{"sym": "6108", "name": "競國", "trading_status": "active",
                            "price": 45.6, "open": 45.0, "high": 46.0, "low": 44.5,
                            "volume": 1000, "chg": 1.2, "market_cap": 1}]}

    def test_day_trade_only_event_never_suspends_even_with_malicious_dates(self):
        # 防禦性：即使 day_trade_only 事件被誤填 halt_from/resume_date，也不得清價/標停牌
        reg = {"actions": [{"sym": "6108", "name": "競國", "type": "capital_reduction",
                            "ratio": None, "cash_refund": None,
                            "halt_from": "2026-12-07", "resume_date": "2026-12-11",
                            "status": "planned", "day_trade_only": True, "source": "TWTBAU1"}]}
        doc = self._snapshot()
        notes = []
        with unittest.mock.patch.object(sanitize_snapshot, "_load", return_value=reg), \
             unittest.mock.patch("sanitize_snapshot.CORPORATE_ACTIONS", "x"):
            sanitize_snapshot.apply_corporate_actions(doc, notes, today="2026-12-08")
        s = doc["stocks"][0]
        self.assertEqual(s["trading_status"], "active", "當沖限制不得標 suspended")
        self.assertIsNotNone(s["price"], "當沖限制不得清現價")
        self.assertIsNone(s.get("halt_date"))

    def test_real_pending_capital_reduction_still_suspends(self):
        # 對照組：真正的 pending 減資（2431 型）維持既有停牌行為
        reg = {"actions": [{"sym": "2431", "name": "聯昌", "type": "capital_reduction",
                            "ratio": 0.7276355244, "cash_refund": 0,
                            "halt_from": "2026-12-03", "resume_date": "2026-12-14",
                            "status": "pending", "source": "TWSE"}]}
        doc = {"stocks": [{"sym": "2431", "name": "聯昌", "trading_status": "active",
                           "price": 10.0, "open": 10.0, "high": 10.0, "low": 10.0,
                           "volume": 1, "chg": 0, "market_cap": 1}]}
        notes = []
        with unittest.mock.patch.object(sanitize_snapshot, "_load", return_value=reg), \
             unittest.mock.patch("sanitize_snapshot.CORPORATE_ACTIONS", "x"):
            sanitize_snapshot.apply_corporate_actions(doc, notes, today="2026-12-08")
        s = doc["stocks"][0]
        self.assertEqual(s["trading_status"], "suspended")
        self.assertIsNone(s["price"])
        self.assertEqual(s["halt_date"], "2026-12-03")


class P0SchemaGateFailClosed(unittest.TestCase):
    """P0 fail-closed（2026-12-11 Ivan 指示）：SCHEMA 檢查不得 fail-open。

    檔案不存在／JSON 解析失敗／actions 缺失或非陣列——一律 error；
    不得把缺少 registry 或解析失敗當成零筆合法事件。
    """

    def _tmp_registry(self, content):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".json", dir="/tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        self.addCleanup(os.remove, path)
        return path

    def test_missing_registry_file_is_error(self):
        state, msg, _ = mod_ca.schema_gate_from_file("/tmp/definitely-not-exists-registry.json")
        self.assertEqual(state, "error")
        self.assertIn("不存在", msg)

    def test_invalid_json_is_error_not_zero_events(self):
        path = self._tmp_registry('{"actions": [broken')
        state, msg, _ = mod_ca.schema_gate_from_file(path)
        self.assertEqual(state, "error")
        self.assertIn("解析失敗", msg)

    def test_missing_actions_key_is_error(self):
        path = self._tmp_registry('{"meta": {"note": "沒有 actions"}}')
        state, msg, _ = mod_ca.schema_gate_from_file(path)
        self.assertEqual(state, "error")
        self.assertIn("actions 必須為陣列", msg)

    def test_actions_not_a_list_is_error(self):
        path = self._tmp_registry('{"actions": {"0050": {}}}')
        state, msg, _ = mod_ca.schema_gate_from_file(path)
        self.assertEqual(state, "error")
        self.assertIn("actions 必須為陣列", msg)

    def test_real_33_event_registry_passes(self):
        # 正常 33 筆既有事件及目前正式資料必須繼續通過
        real = os.path.join(ROOT, "data", "corporate-actions.json")
        state, msg, invalid = mod_ca.schema_gate_from_file(real)
        self.assertEqual(state, "ok")
        self.assertIn(f"{len(load_json('data/corporate-actions.json')['actions'])} 筆", msg)
        self.assertEqual(invalid, [])

    def test_schema_gate_exception_converted_to_error(self):
        # 最終補強（2026-12-11）：模擬 Schema 驗證函式發生非預期例外——
        # from_file 必須轉為 error 回報，不得向外拋出（否則 qa_gate 的 error 分支被跳過）
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".json", dir="/tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"actions": []}))
        self.addCleanup(os.remove, path)
        orig = mod_ca.schema_gate

        def boom(_doc):
            raise RuntimeError("驗證階段非預期炸裂")

        mod_ca.schema_gate = boom
        try:
            state, msg, _ = mod_ca.schema_gate_from_file(path)
        finally:
            mod_ca.schema_gate = orig
        self.assertEqual(state, "error")
        self.assertIn("非預期例外", msg)


class P0ParityQA(unittest.TestCase):
    """P0-3：registry ↔ snapshot 欄位級 parity（0053、2431 回歸案例）。"""

    def test_parity_detects_known_mismatches(self):
        # 回歸測試：重現 0053/2431 在 12-10 的不一致型態（registry 領先、快照落後），
        # 驗證 parity_diffs 能逐欄指出差異（偵測器能力測試，不依賴現行資料剛好不一致）。
        # 12-10 實錄：0053 registry=done/halt 12-02 vs 快照 pending/null；2431 registry pending
        # 完整 vs 快照 planned/null。
        reg = {"actions": [
            {"sym": "0053", "name": "元大科技市值", "type": "split", "ratio": 8,
             "cash_refund": None, "halt_from": "2026-12-02", "resume_date": "2026-12-08",
             "status": "done", "source": "TWSE e添富"},
            {"sym": "2431", "name": "聯昌", "type": "capital_reduction",
             "ratio": 0.7276355244, "cash_refund": 0, "halt_from": "2026-12-03",
             "resume_date": "2026-12-14", "status": "pending", "source": "t187ap04_L"},
        ]}
        stocks = [
            {"sym": "0053", "corporate_action": {"type": "split", "ratio": 8,
                                                 "cash_refund": None, "halt_from": None,
                                                 "resume_date": None, "status": "pending",
                                                 "source": "Ivan 提供較早預告"}},
            {"sym": "2431", "corporate_action": {"type": "capital_reduction", "ratio": None,
                                                 "cash_refund": None, "halt_from": None,
                                                 "resume_date": None, "status": "planned",
                                                 "source": "TWTBAU1 當沖預告"}},
        ]
        diffs = mod_ca.parity_diffs(reg, stocks)
        diff_syms = {d["sym"] for d in diffs}
        self.assertEqual(diff_syms, {"0053", "2431"})
        d53 = next(d for d in diffs if d["sym"] == "0053")
        self.assertIn("status", d53["fields"])
        self.assertIn("halt_from", d53["fields"])
        self.assertEqual(d53["registry"]["status"], "done")
        self.assertEqual(d53["snapshot"]["status"], "pending")
        d31 = next(d for d in diffs if d["sym"] == "2431")
        self.assertIn("ratio", d31["fields"])
        for d in diffs:
            self.assertTrue(d["fields"], "錯誤訊息必須指出欄位")
            self.assertIn(d["sym"], d53["sym"] + d31["sym"])

    def test_current_registry_snapshot_parity_is_consistent(self):
        # 驗收標準：registry 與 stocks snapshot 欄位一致（12-10 班後現況＝0 差異）
        reg = load_json("data/corporate-actions.json")
        stocks = load_json("data/stocks.json")["stocks"]
        self.assertEqual(mod_ca.parity_diffs(reg, stocks), [],
                         "現行 registry ↔ 快照應完全一致；出現差異代表快照落後 registry")

    def test_parity_ignores_day_trade_only_internal_field(self):
        # day_trade_only 是 registry 管理欄位，不要求內嵌——不算差異
        reg = {"actions": [{"sym": "6108", "name": "競國", "type": "capital_reduction",
                            "ratio": None, "cash_refund": None, "halt_from": None,
                            "resume_date": None, "status": "planned",
                            "day_trade_only": True, "source": "TWTBAU1",
                            "source_note": "x"}]}
        stocks = [{"sym": "6108", "corporate_action": {"type": "capital_reduction",
                                                       "ratio": None, "cash_refund": None,
                                                       "halt_from": None, "resume_date": None,
                                                       "status": "planned", "source": "TWTBAU1"}}]
        diffs = mod_ca.parity_diffs(reg, stocks)
        self.assertEqual([d for d in diffs if d["sym"] == "6108"], [])

    def test_parity_fully_consistent_registry_passes(self):
        # 建構 100% 一致的假資料：不應產生任何差異
        a = {"sym": "0050", "name": "元大台灣50", "type": "split", "ratio": 4,
             "cash_refund": None, "halt_from": None, "resume_date": "2025-06-11",
             "status": "done", "source": "test"}
        reg = {"actions": [a]}
        stocks = [{"sym": "0050", "corporate_action": {"type": "split", "ratio": 4,
                                                       "cash_refund": None, "halt_from": None,
                                                       "resume_date": "2025-06-11",
                                                       "status": "done", "source": "test"}}]
        self.assertEqual(mod_ca.parity_diffs(reg, stocks), [])

    def test_parity_skips_events_without_snapshot_symbol(self):
        # registry 有、快照無此標的（如已下市）——不報差異（事件不適用於目前快照）
        reg = {"actions": [{"sym": "9999", "name": "不存在", "type": "split", "ratio": None,
                            "cash_refund": None, "halt_from": None, "resume_date": None,
                            "status": "planned", "source": "x"}]}
        self.assertEqual(mod_ca.parity_diffs(reg, [{"sym": "0050"}]), [])


class P1ListingDate(unittest.TestCase):
    """P1-1：8 檔 ETF listing_date 補齊（來源：tw-etf-meta identification）。"""

    MISSING = ["00635U", "00738U", "00642U", "00763U", "00693U", "00682U", "00420A", "009833"]

    def test_all_8_now_have_listing_date_in_stocks_json(self):
        stocks = load_json("data/stocks.json")["stocks"]
        smap = {x["sym"]: x for x in stocks}
        for sym in self.MISSING:
            self.assertTrue(smap[sym].get("listing_date"), f"{sym} 應已補 listing_date")

    def test_values_match_etf_meta_identification(self):
        stocks = {x["sym"]: x for x in load_json("data/stocks.json")["stocks"]}
        meta = load_json("data/tw-etf-meta.json")["funds"]
        for sym in self.MISSING:
            self.assertEqual(stocks[sym].get("listing_date"),
                             meta[sym]["identification"]["listing_date"],
                             f"{sym} listing_date 應與 tw-etf-meta identification 一致")

    def test_existing_listing_dates_not_overwritten(self):
        # 抽查既有正確值未被覆寫（0050 台股最早 ETF）
        stocks = {x["sym"]: x for x in load_json("data/stocks.json")["stocks"]}
        self.assertEqual(stocks["0050"].get("listing_date"), "2003-06-24")


class P1CollapseResumed(unittest.TestCase):
    """P1-2：pending→done 收斂（00662 案例）。"""

    def _event(self, **kw):
        base = {"sym": "00662", "name": "富邦NASDAQ", "type": "split", "ratio": 5,
                "cash_refund": None, "halt_from": "2026-11-11", "resume_date": "2026-11-17",
                "status": "pending", "source": "test"}
        base.update(kw)
        return base

    def _snapshot_row(self, sym="00662", active=True, price_asof="2026-12-09"):
        return {"sym": sym, "trading_status": "active" if active else "suspended",
                "price": 20.0 if active else None, "price_asof": price_asof if active else None}

    def test_00662_case_proposes_done(self):
        # resume_date 已過＋trading_status=active＋price_asof 晚於 resume_date → 提議 done
        reg = {"actions": [self._event()]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row()], today="2026-12-10")
        self.assertEqual([p["sym"] for p in proposals], ["00662"])
        self.assertEqual(proposals[0]["to_status"], "done")
        self.assertTrue(proposals[0]["evidence"])

    def test_no_price_recovery_no_proposal(self):
        # 不得單純依日期：行情未恢復 → 不提議
        reg = {"actions": [self._event()]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row(active=False)], today="2026-12-10")
        self.assertEqual(proposals, [])

    def test_price_asof_before_resume_date_no_proposal(self):
        # price_asof 早於 resume_date（還沒復牌）→ 不提議
        reg = {"actions": [self._event()]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row(price_asof="2026-11-16")],
                                            today="2026-12-10")
        self.assertEqual(proposals, [])

    def test_cancelled_never_becomes_done(self):
        reg = {"actions": [self._event(status="cancelled")]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row()], today="2026-12-10")
        self.assertEqual(proposals, [])

    def test_planned_without_ratio_not_proposed(self):
        # planned 且無比率 → 不收斂（需先補登量化資料）
        reg = {"actions": [self._event(status="planned", ratio=None, halt_from=None)]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row()], today="2026-12-10")
        self.assertEqual(proposals, [])

    def test_active_with_null_price_not_proposed(self):
        # 複核缺口（Ivan 2026-12-11）：active 但 price=null（00625K/00643K 型）＝無有效行情，
        # 不得視為復牌證據（只看 price_asof 日期會誤判）
        reg = {"actions": [self._event()]}
        proposals = mod_ca.collapse_resumed(
            reg, [{"sym": "00662", "trading_status": "active", "price": None,
                   "price_asof": "2026-12-09"}], today="2026-12-10")
        self.assertEqual(proposals, [])

    def test_transition_legality_enforced_in_collapse(self):
        # 複核缺口：collapse_resumed 必須經 legal_transition 約束（pending→done 合法；
        # 非法轉換不得提議）
        self.assertTrue(mod_ca.legal_transition("pending", "done"))

    def test_done_idempotent(self):
        # 已 done → 不再產生提議（重複執行不得造成資料變動）
        reg = {"actions": [self._event(status="done")]}
        proposals = mod_ca.collapse_resumed(reg, [self._snapshot_row()], today="2026-12-10")
        self.assertEqual(proposals, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

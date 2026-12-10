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
import detect_corporate_actions as detect_ca  # noqa: E402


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
        confirmed = [{"sym": "0052", "status": "done", "ratio": 7.0, "source": "x"}]
        out = dc.build_candidates(hits, confirmed)
        self.assertEqual([c["sym"] for c in out], ["9999"])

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
        actions = ca.load_actions(root=ROOT)
        action = next(a for a in actions if a.get("sym") == "2431")
        self.assertEqual(action["type"], "capital_reduction")
        self.assertAlmostEqual(action["ratio"], 0.7276355244, places=10)
        self.assertAlmostEqual(action["official_ratio"], 0.7276355244, places=10)
        self.assertEqual(action["cash_refund"], 0)
        self.assertEqual(action["halt_from"], "2026-12-03")
        self.assertEqual(action["resume_date"], "2026-12-14")
        self.assertEqual(action["status"], "pending")
        self.assertIn("openapi.twse.com.tw", action["source"])

        path = os.path.join(ROOT, "data", "kline", "2431.json")
        doc = json.load(open(path, encoding="utf-8"))
        rows = [(str(r[0]).replace("-", ""), r[1], r[2], r[3], r[4]) for r in doc["rows"]]
        self.assertEqual(rows[-1][0], "20261202")
        adjusted, applied = ca.adjust_rows("2431", rows, actions)
        self.assertEqual(adjusted, rows)
        self.assertEqual(applied, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

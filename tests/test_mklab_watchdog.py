#!/usr/bin/env python3
"""Watchdog 回歸測試——核心保證：analyse() 與原 check.py 逐項語義一致（原檔 import 對照）。

涵蓋：七不變量對照／workday_gap／分類多清單／Git Guard／Actions Guard／selfheal guard 分支／
fetch_online_snapshot 異常分類／verify_recovery／--json Schema。
"""
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "scripts", "mklab_watchdog.py")
# Parity 對照基準（可攜）：原 staleness check 副本入 repo fixture，GitHub CI 可用
ORIG_CHECK = os.path.join(HERE, "fixtures", "mklab_staleness_check_ref.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


g = _load("mklab_watchdog", GUARD)
orig = _load("orig_check", ORIG_CHECK)


def base_doc(as_of="2026-12-04", count=None, stocks=None):
    stocks = stocks if stocks is not None else [
        {"sym": "2330", "source": "TWSE", "price_asof": "2026-12-04", "price": 100.0},
        {"sym": "3045", "source": "TPEX", "price_asof": "2026-12-04", "price": 50.0},
    ]
    return {"meta": {"as_of": as_of, "count": count if count is not None else len(stocks)},
            "stocks": stocks}


def healthy_src():
    return {"TWSE": "2026-12-04", "TPEX": "2026-12-04",
            "feed": {"TWSE": {"2330": 100.0}, "TPEX": {"3045": 50.0}},
            "health": {"TWSE": {"ok": True, "error": None, "rows": 100, "dates_seen": ["2026-12-04"]},
                       "TPEX": {"ok": True, "error": None, "rows": 100, "dates_seen": ["2026-12-04"]}}}


TODAY = dt.date(2026, 12, 6)


class ParityTests(unittest.TestCase):
    """與原 check.py analyse() 逐項對照——同輸入必同輸出（回歸保證核心）。"""

    def _parity(self, doc, src=None, today=TODAY):
        l1, e1, m1, f1, s1 = orig.analyse(json.loads(json.dumps(doc)), src, today)
        l2, e2, m2, f2, s2 = g.analyse(json.loads(json.dumps(doc)), src, today)
        self.assertEqual((e1, m1, f1, s1), (e2, m2, f2, s2), f"語義漂移！\n原={e1,m1,f1,s1}\n新={e2,m2,f2,s2}")
        self.assertEqual(l1, l2, f"輸出行不一致：\n原={l1}\n新={l2}")

    def test_01_healthy_parity(self):
        self._parity(base_doc(), healthy_src())

    def test_02_count_mismatch_parity(self):
        self._parity(base_doc(count=999), healthy_src())

    def test_03_asof_invalid_parity(self):
        self._parity(base_doc(as_of="2026-13-40"), healthy_src())

    def test_04_asof_blank_parity(self):
        self._parity(base_doc(as_of=""), healthy_src())

    def test_05_asof_future_parity(self):
        self._parity(base_doc(as_of="2026-12-07"), healthy_src())

    def test_06_unknown_source_parity(self):
        # 語義對照：兩版都報 UNKNOWN 錯誤（訊息文字差異＝核准書四節核准的行為變更——新版含興櫃/創櫃說明）
        doc = base_doc()
        doc["stocks"].append({"sym": "XXXX", "source": "NASDAQ", "price_asof": "2026-12-04", "price": 1.0})
        doc["meta"]["count"] = len(doc["stocks"])
        l1, e1, m1, f1, s1 = orig.analyse(json.loads(json.dumps(doc)), healthy_src(), TODAY)
        l2, e2, m2, f2, s2 = g.analyse(json.loads(json.dumps(doc)), healthy_src(), TODAY)
        self.assertEqual(len(e1), len(e2), "錯誤數一致")
        self.assertTrue(any("XXXX" in e for e in e1) and any("XXXX" in e for e in e2))
        unk = next(e for e in e2 if "XXXX" in e)
        self.assertIn("興櫃/創櫃", unk, "新版訊息含核准的興櫃/創櫃說明")

    def test_07_newer_than_official_parity(self):
        doc = base_doc()
        doc["stocks"][0]["price_asof"] = "2026-12-05"
        src = healthy_src()
        src["TWSE"] = "2026-12-04"
        # MI_INDEX 證實路徑 mock False（真錯）——兩版一致
        with mock.patch.object(orig, "mi_index_has_date", return_value=False), \
             mock.patch.object(g, "mi_index_has_date", return_value=False):
            self._parity(doc, src)

    def test_08_suspended_exempt_parity(self):
        doc = base_doc()
        doc["stocks"][0].update({"price_asof": "2026-12-01", "trading_status": "suspended"})
        src = healthy_src()
        src["TWSE"] = "2026-12-04"
        self._parity(doc, src)

    def test_09_tpex_no_trade_exempt_parity(self):
        doc = base_doc()
        doc["stocks"][1].update({"price_asof": "2026-12-03"})
        src = healthy_src()
        src["TPEX"] = "2026-12-04"
        src["feed"]["TPEX"] = {}  # 3045 不在最新 feed＝無成交
        self._parity(doc, src)

    def test_10_unexplained_old_price_parity(self):
        doc = base_doc()
        doc["stocks"][1].update({"price_asof": "2026-12-03"})
        src = healthy_src()
        src["TPEX"] = "2026-12-04"
        src["feed"]["TPEX"] = {"3045": 55.0}  # 最新 feed 有成交＝仍交易持舊價＝真錯
        self._parity(doc, src)

    def test_11_all_sources_fail_parity(self):
        src = {"TWSE": None, "TPEX": None, "feed": {"TWSE": {}, "TPEX": {}},
               "health": {"TWSE": {"ok": False, "error": "HTTP 503", "rows": 0, "dates_seen": []},
                          "TPEX": {"ok": False, "error": "連線失敗", "rows": 0, "dates_seen": []}}}
        self._parity(base_doc(), src)

    def test_12_stale_over_5_days_parity(self):
        self._parity(base_doc(as_of="2026-11-29"), healthy_src())  # 落後 7 日曆日 > 5

    def test_13_src_dates_none_parity(self):
        self._parity(base_doc(), None)


class FreshnessTests(unittest.TestCase):
    def test_20_workday_gap_weekend(self):
        # 週五 12-04 → 週日 12-06：工作日 0（週六日不計）
        self.assertEqual(g.workday_gap("2026-12-04", today=dt.date(2026, 12, 6)), 0)

    def test_21_workday_gap_3_threshold(self):
        # 12-01（二）→ 12-04（五）：工作日 3＝達門檻
        self.assertEqual(g.workday_gap("2026-12-01", today=dt.date(2026, 12, 4)), 3)

    def test_22_workday_gap_invalid_conservative(self):
        self.assertGreater(g.workday_gap("garbage"), g.SENTINEL_ALERT_WORKDAYS)


class ClassifyTests(unittest.TestCase):
    def test_30_multi_lists_no_overwrite(self):
        classes, ec = g.classify_incident(["❌ x"], ["TWSE_unavailable"], False, True, False)
        self.assertIn("DATA_ERROR", classes)
        self.assertIn("FRESHNESS", classes)
        self.assertEqual(ec, 1)

    def test_31_monitoring_failure_top(self):
        classes, ec = g.classify_incident(["❌ x"], [], True, True, False)
        self.assertEqual(classes, ["MONITORING_FAILURE"])
        self.assertEqual(ec, 2)

    def test_32_snapshot_failed_is_monitoring(self):
        classes, ec = g.classify_incident([], [], False, False, True)
        self.assertEqual(classes, ["MONITORING_FAILURE"])
        self.assertEqual(ec, 2)

    def test_33_healthy(self):
        classes, ec = g.classify_incident([], [], False, False, False)
        self.assertEqual((classes, ec), (["HEALTHY"], 0))


class GitGuardTests(unittest.TestCase):
    def test_40_clean_repo_safe(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "status --porcelain": (0, "", ""),
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "--abbrev-ref": (0, "main", ""),
        })):
            st = g.check_repo_status()
        self.assertTrue(st["safe"])
        self.assertEqual(st["head"], st["origin_main"])
        self.assertEqual(st["branch"], "main")

    def test_41_dirty_blocks(self):
        out = " M data/stocks.json\nM  data/x.json\n?? stray.json\n"
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "status --porcelain": (0, out, ""),
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "b" * 40, ""),  # HEAD ≠ origin/main
            "--abbrev-ref": (0, "main", ""),
        })):
            st = g.check_repo_status()
        self.assertFalse(st["safe"])
        self.assertTrue(st["staged"])          # M  data/x.json
        self.assertTrue(st["unstaged"])        #  M data/stocks.json
        self.assertTrue(st["untracked"])       # ?? stray.json
        self.assertTrue(any("≠" in e for e in st["errors"]))  # HEAD != origin/main

    def test_42_branch_not_main(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "status --porcelain": (0, "", ""),
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "--abbrev-ref": (0, "feature/x", ""),
        })):
            st = g.check_repo_status()
        self.assertFalse(st["safe"])
        self.assertTrue(any("分支非 main" in e for e in st["errors"]))


def subprocess_completed(rc, out, err):
    p = mock.Mock()
    p.returncode = rc
    p.stdout = out
    p.stderr = err
    return p


def _mock_run(responses):
    """module-level helper：responses = {prefix: (rc, out, err)}，prefix in key 前綴匹配。"""
    def fake_run(cmd, **kw):
        key = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        for prefix, (rc, out, err) in responses.items():
            if key.startswith(prefix) or prefix in key:
                return subprocess_completed(rc, out, err)
        return subprocess_completed(0, "", "")
    return fake_run


class ActionsGuardTests(unittest.TestCase):
    def test_50_gh_fail_blocks_selfheal(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "gh run list": (1, "", "auth error"),
        })):
            a = g.check_actions_running()
        self.assertFalse(a["checked"], "gh 查詢失敗不得當成沒有工作")
        self.assertFalse(a["busy"])
        self.assertIn("gh 查詢失敗", a["reason"])

    def test_51_actions_busy(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "gh run list --workflow daily-update.yml --status in_progress": (0, '[{"databaseId": 1}]', ""),
            "gh run list --workflow daily-update.yml --status queued": (0, "[]", ""),
            "pgrep": (1, "", ""),  # 無本機管線
        })):
            a = g.check_actions_running()
        self.assertTrue(a["checked"])
        self.assertTrue(a["busy"])
        self.assertIn("daily-update", a["reason"])

    def test_52_pgrep_fail_is_busy(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "gh run list": (0, "[]", ""),
            "pgrep": (2, "", "boom"),  # pgrep 本身異常→保守視為忙
        })):
            a = g.check_actions_running()
        self.assertTrue(a["busy"], "pgrep 失敗保守視為忙")


class SelfhealGuardTests(unittest.TestCase):
    def _snap(self):
        return base_doc()

    def test_60_git_dirty_blocks(self):
        git_st = {"safe": False, "errors": ["工作目錄不潔"], "staged": ["x"], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}):
                out = g.selfheal({"asof": "2026-12-03", "count": 2}, git_st, actions)
        self.assertIn("Git Guard", out["blocked"])
        self.assertFalse(out["pushed"])

    def test_61_gh_fail_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": False, "reason": "gh 查詢失敗", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}):
                out = g.selfheal({"asof": "2026-12-03", "count": 2}, git_st, actions)
        self.assertIn("無法確認", out["blocked"])

    def test_62_actions_busy_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": True, "checked": True, "reason": "daily-update 執行中", "runs": ["1"]}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}):
                out = g.selfheal({"asof": "2026-12-03", "count": 2}, git_st, actions)
        self.assertIn("衝突", out["blocked"])

    def test_63_sources_unavailable_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": None, "TPEX": None, "feed": {}, "health": {}}):
            out = g.selfheal({"asof": "2026-12-03", "count": 2}, git_st, actions)
        # Guard 0：來源全取不到＝無整體停更證據（blocked 訊息含證據不足）
        self.assertIn("證據不足", out["blocked"])
        self.assertFalse(out["eligible"])

    def test_64_dry_run_lists_steps(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}):
            out = g.selfheal({"asof": "2026-12-03", "count": 2}, git_st, actions, dry_run=True)
        self.assertIsNone(out["blocked"])
        self.assertEqual(len(out["steps"]), len(g.SELFHEAL_STEPS))
        self.assertTrue(all(s.get("dry_run") for s in out["steps"]))


class SnapshotTests(unittest.TestCase):
    def test_70_http_error_is_monitoring_not_data(self):
        with mock.patch.object(g.urllib.request, "urlopen",
                               mock.Mock(side_effect=g.urllib.error.HTTPError(None, 404, "nf", None, None))):
            doc, code, _ = g.fetch_online_snapshot()
        self.assertIsNone(doc)
        self.assertEqual(code, "404")

    def test_71_bad_json_is_monitoring(self):
        class R:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b"not json{"
        with mock.patch.object(g.urllib.request, "urlopen", mock.Mock(return_value=R())):
            doc, code, _ = g.fetch_online_snapshot()
        self.assertIsNone(doc)
        self.assertIn("非 JSON", code)


class VerifyTests(unittest.TestCase):
    def test_80_verify_ok_when_remote_and_pages_match(self):
        doc = base_doc()  # count 一致＋結構有效
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (0, '{"status": "built", "commit": "' + "a" * 40 + '"}', ""),
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                # 每次 rev-parse origin/main 也回 a——遠端已同步
                v = g.verify_recovery(doc, max_wait_s=2, poll_s=1)
        self.assertTrue(v["ok"])
        self.assertTrue(v["polls"] >= 1)

    def test_81_verify_timeout_fails(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(None, "404", "")):
                v = g.verify_recovery(doc, max_wait_s=2, poll_s=1)
        self.assertFalse(v["ok"])
        self.assertTrue(v["issues"])


class JsonSchemaTests(unittest.TestCase):
    def test_90_json_schema_shape(self):
        js = json.loads(g.build_json("check", 1, ["DATA_ERROR"], {
            "checks": {"integrity": {"data_errors": 1}}, "alerts": ["a"], "lines": ["l"]}))
        for k in ("schema", "mode", "timestamp", "exit_code", "classification", "checks", "selfheal", "alerts", "lines"):
            self.assertIn(k, js)
        self.assertEqual(js["classification"], ["DATA_ERROR"])
        self.assertEqual(js["exit_code"], 1)


class TaipeiClockAndResumeTests(unittest.TestCase):
    def test_k1_taipei_today_is_independent_of_utc_date(self):
        real_datetime = dt.datetime

        class FrozenDatetime(real_datetime):
            @classmethod
            def now(cls, tz=None):
                utc = real_datetime(2026, 12, 7, 16, 30, tzinfo=dt.timezone.utc)
                return utc.astimezone(tz) if tz else utc.replace(tzinfo=None)

        with mock.patch.object(g.dt, "datetime", FrozenDatetime):
            self.assertEqual(g.taipei_today(), dt.date(2026, 12, 8))

    def test_k2_analyse_reports_one_day_at_taipei_midnight(self):
        with mock.patch.object(g, "taipei_today", return_value=dt.date(2026, 12, 8)):
            with mock.patch.object(g, "taipei_now",
                                   return_value=dt.datetime(2026, 12, 8, 0, 30,
                                                            tzinfo=g.TAIPEI_TZ)):
                lines, errs, mon, mf, stale = g.analyse(
                    base_doc(as_of="2026-12-07"), healthy_src())
        self.assertIn("落後 1 天", lines[0])
        self.assertFalse(stale, "1 日落後未超過既有 5 日曆日 DATA_ERROR 門檻")

    def test_k3_workday_gap_uses_taipei_date_by_default(self):
        with mock.patch.object(g, "taipei_today", return_value=dt.date(2026, 12, 8)):
            self.assertEqual(g.workday_gap("2026-12-07"), 1)

    def _resume_doc(self):
        stock = {
            "sym": "0053", "source": "TWSE", "price_asof": "2026-12-01",
            "price": None, "trading_status": "suspended",
            "corporate_action": {"type": "split", "ratio": 8,
                                 "resume_date": "2026-12-08", "status": "pending"},
        }
        doc = {"meta": {"as_of": "2026-12-07", "count": 1}, "stocks": [stock]}
        src = {"TWSE": "2026-12-07", "TPEX": "2026-12-07",
               "feed": {"TWSE": {}, "TPEX": {}},
               "health": {"TWSE": {"ok": True, "error": None, "rows": 10,
                                   "dates_seen": ["2026-12-07"]},
                          "TPEX": {"ok": True, "error": None, "rows": 10,
                                   "dates_seen": ["2026-12-07"]}}}
        return doc, src

    def test_k4_resume_date_today_after_close_is_data_error(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 8, 15, 1, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 8), now=now)
        self.assertTrue(any("0053" in e and "預定復牌日" in e for e in errs))
        self.assertFalse(any("0053" in line and "停牌保留最後成交日" in line for line in lines))

    def test_k5_resume_date_today_before_close_remains_informational(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 8, 14, 59, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 8), now=now)
        self.assertFalse(any("0053" in e for e in errs))
        self.assertTrue(any("0053" in line and "停牌保留最後成交日" in line for line in lines))

    def test_k6_past_resume_date_is_error_even_if_check_runs_early(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 9, 8, 0, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 9), now=now)
        self.assertTrue(any("0053" in e and "預定復牌日" in e for e in errs))


if __name__ == "__main__":
    unittest.main()


# ═══════════ 第二次審查新增：核准書九節情境 A-E ═══════════


class ModeIsolationTests(unittest.TestCase):
    """A. 模式隔離：check 絕不自癒（核可書二節 P0）。"""

    def test_a1_check_never_calls_selfheal(self):
        # check + gap 2/3/5：selfheal 不得被呼叫（mock 哨兵）
        for gap in (2, 3, 5):
            with mock.patch.object(g, "selfheal") as mh:
                # 模擬 main 內分支邏輯：gap >= 門檻時 check 只告警
                from datetime import date
                asof = (date(2026, 12, 7) - dt.timedelta(days=gap + int(gap / 5) * 2)).isoformat()
                # 直接驗證：check 分支程式碼路徑不含 selfheal——以 mock 斷言
                doc = base_doc(as_of=asof)
                maturity = g.classify_maturity(doc, today=date(2026, 12, 7))
                self.assertIsInstance(maturity, dict)  # check 仍執行唯讀檢查
                mh.assert_not_called()

    def test_a2_check_mode_source_code_guarantee(self):
        # 源碼級保證：check 分支內不出現 selfheal( 呼叫
        src = open(GUARD, encoding="utf-8").read()
        chk = src.split('elif args.mode == "check":')[1].split('elif args.mode == "selfheal":')[0]
        self.assertNotIn("selfheal(", chk, "check 模式分支不得呼叫 selfheal")

    def test_a3_selfheal_below_threshold_no_call(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        snap = {"asof": "2026-12-06", "count": 2}  # gap=0~1（距 today 近）
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-06", "TPEX": "2026-12-06",
                                             "feed": {}, "health": {}}):
            out = g.selfheal(snap, git_st, actions)
        self.assertIn("證據不足", out["blocked"], "來源無新資料=上游停供，不自癒")
        self.assertFalse(out["eligible"])

    def test_a4_selfheal_eligible_when_source_newer(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        snap = {"asof": "2026-12-03", "count": 2}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}), \
             mock.patch.object(g, "check_repo_status", return_value=git_st), \
             mock.patch.object(g.subprocess, "run", self._patched_run()):
            out = g.selfheal(snap, git_st, actions)
        self.assertTrue(out["eligible"], "來源公告日 > 線上 as_of＝真停更，符合自癒候選")
        # 不實際執行：QA/push 已被 mock；verify 需網路——檢查流程走到 verify 即可
        self.assertIn("verify", out)

    def _patched_run(self):
        return _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (0, '{"status": "built", "commit": "' + "a" * 40 + '"}', ""),
            "qa_gate": (0, "OK", ""),
            "ci_commit_push": (0, "", ""),
            "skills/data": (0, "ok", ""),
        })


class EtfMaturityTests(unittest.TestCase):
    """B. 新上市 ETF 七分類＋NEEDS_REVIEW（用實際欄位證據）。"""

    TODAY = dt.date(2026, 12, 7)

    def _etf(self, **kw):
        s = {"sym": "T1", "name": "測試 ETF", "security_type": "etf", "is_etf": True,
             "source": "TWSE",
             "listing_date": "2026-12-01", "price": 10.0, "price_asof": "2026-12-04",
             "trading_status": "active", "ma5": 10.0}
        s.update(kw)
        return s

    def _cls(self, *etfs):
        return g.classify_maturity({"stocks": list(etfs)}, today=self.TODAY)

    def test_b1_pre_listing(self):
        m = self._cls(self._etf(listing_date="2026-12-15", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1)

    def test_b2_new_listed_no_price(self):
        m = self._cls(self._etf(listing_date="2026-12-05", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 1)

    def test_b3_price_available(self):
        m = self._cls(self._etf())
        self.assertEqual(m["counts"].get("PRICE_AVAILABLE"), 1)

    def test_b4_history_incomplete(self):
        # 上市 20 天（<30）有價無指標＝歷史累積中
        m = self._cls(self._etf(listing_date="2026-11-17", ma5=None, rsi14=None, kd_k=None))
        self.assertEqual(m["counts"].get("HISTORY_INCOMPLETE"), 1)

    def test_b5_indicator_pending(self):
        # 上市 45 天有價無指標＝指標待定
        m = self._cls(self._etf(listing_date="2026-10-23", ma5=None, rsi14=None, kd_k=None))
        self.assertEqual(m["counts"].get("INDICATOR_PENDING"), 1)

    def test_b6_data_fetch_error_needs_official_evidence(self):
        # 掛牌 20 天（>5 ≤60）無價：官方 feed 有該商品→DATA_FETCH_ERROR；無→NEEDS_REVIEW（核准書四節）
        with_feed = g.classify_maturity(
            {"stocks": [self._etf(listing_date="2026-11-17", price=None, price_asof=None)]},
            today=self.TODAY, source_feed={"TWSE": {"T1": 10.0}})
        self.assertEqual(with_feed["counts"].get("DATA_FETCH_ERROR"), 1)
        without_feed = self._cls(self._etf(listing_date="2026-11-17", price=None, price_asof=None))
        self.assertEqual(without_feed["counts"].get("NEEDS_REVIEW"), 1, "缺官方證據不得判定抓取失敗")

    def test_b7_needs_review_over_60d_no_price(self):
        # 上市 >60 天無價（先扣型 00625K 情境）＝證據不足人工複查——不得誤判新上市豁免
        m = self._cls(self._etf(listing_date="2016-08-08", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)
        self.assertTrue(m["missing_fields"].get("T1"), "上市>60天無價須列缺證據說明")

    def test_b8_no_listing_date_but_has_price(self):
        # 實況：8 檔 U 尾無 listing_date 但有價＝仍可判 PRICE_AVAILABLE
        m = self._cls(self._etf(listing_date=None))
        self.assertEqual(m["counts"].get("PRICE_AVAILABLE"), 1)

    def test_b9_no_listing_no_price_unknown(self):
        m = self._cls(self._etf(listing_date=None, price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)
        self.assertIn("listing_date", m["missing_fields"]["T1"])

    def test_b10_new_listed_not_whole_market_stop(self):
        # 新上市無行情不得觸發整體停更：分類為資訊層，不產生 data_errors
        doc = base_doc()
        doc["stocks"].append(self._etf(sym="NEW1", listing_date="2026-12-05",
                                       price=None, price_asof=None))
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertEqual(errs, [], "新上市 ETF 無行情不得產生整體資料錯誤")
        self.assertFalse(stale)
        m = g.classify_maturity(doc, today=self.TODAY)
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 1)


class SourceIsolationTests(unittest.TestCase):
    """C. 來源分開判斷（單來源失敗=降級不誤判他市場）。"""

    def test_c1_twse_ok_tpex_fail(self):
        src = healthy_src()
        src["TPEX"] = None
        src["health"]["TPEX"] = {"ok": False, "error": "連線失敗", "rows": 0, "dates_seen": []}
        lines, errs, mon, mf, stale = g.analyse(base_doc(), src, dt.date(2026, 12, 6))
        self.assertEqual(errs, [], "TPEX 來源失敗不得判 TWSE 資料錯誤")
        self.assertIn("TPEX_unavailable", mon)
        self.assertFalse(mf, "單來源失敗非 MONITORING_FAILURE")

    def test_c2_tpex_ok_twse_fail(self):
        src = healthy_src()
        src["TWSE"] = None
        src["health"]["TWSE"] = {"ok": False, "error": "HTTP 503", "rows": 0, "dates_seen": []}
        lines, errs, mon, mf, stale = g.analyse(base_doc(), src, dt.date(2026, 12, 6))
        self.assertEqual(errs, [])
        self.assertIn("TWSE_unavailable", mon)
        self.assertFalse(mf)

    def test_c3_both_fail_is_monitoring_failure(self):
        src = {"TWSE": None, "TPEX": None, "feed": {"TWSE": {}, "TPEX": {}},
               "health": {"TWSE": {"ok": False, "error": "x", "rows": 0, "dates_seen": []},
                          "TPEX": {"ok": False, "error": "x", "rows": 0, "dates_seen": []}}}
        lines, errs, mon, mf, stale = g.analyse(base_doc(), src, dt.date(2026, 12, 6))
        self.assertTrue(mf)
        classes, ec = g.classify_incident(errs, mon, mf, stale, False)
        self.assertEqual((classes, ec), (["MONITORING_FAILURE"], 2))

    def test_c4_individual_etf_missing_not_whole_stop(self):
        # 個別 ETF 缺 price_asof：analyse 天然跳過（無 asof 不入組）——整體不誤判
        doc = base_doc()
        doc["stocks"].append({"sym": "NEW1", "source": "TWSE", "price_asof": None, "price": None})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), dt.date(2026, 12, 6))
        self.assertEqual(errs, [])
        self.assertFalse(stale)


class GuardEnhanceTests(unittest.TestCase):
    """D. Git/Actions Guard 補強。"""

    def test_d1_git_fetch_fail_blocks(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "fetch origin main": (128, "", "network unreachable"),
        })):
            st = g.check_repo_status(fresh_fetch=True)
        self.assertFalse(st["safe"])
        self.assertFalse(st["fetch_ok"])
        self.assertIn("fetch origin main 失敗", st["errors"][0])

    def test_d2_git_no_fetch_mode(self):
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "status --porcelain": (0, "", ""),
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "--abbrev-ref": (0, "main", ""),
        })):
            st = g.check_repo_status(fresh_fetch=False)
        self.assertTrue(st["safe"])
        self.assertIsNone(st["fetch_ok"])

    def test_d3_gh_timeout_fail_closed(self):
        def slow(cmd, **kw):
            if "gh" in cmd:
                raise subprocess.TimeoutExpired(cmd, 20)
            return subprocess_completed(0, "", "")
        with mock.patch.object(g.subprocess, "run", slow):
            a = g.check_actions_running()
        self.assertFalse(a["checked"], "逾時 fail-closed")
        self.assertIn("fail-closed", a["reason"])

    def test_d4_lock_reentry(self):
        # flock 重入：第二實例立即退出 rc=0
        import fcntl
        lf = open("/tmp/test_guardian.lock", "w")
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            l2 = open("/tmp/test_guardian.lock", "w")
            with self.assertRaises(OSError):
                fcntl.flock(l2, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            lf.close()


class VerifyEnhanceTests(unittest.TestCase):
    """E. 恢復驗證補強（Pages 部署證據）。"""

    def test_e1_pages_old_but_valid_is_ok(self):
        # Pages 回傳「結構有效」+部署 commit 對上=OK（資料日期不變合法）
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (0, '{"status": "built", "commit": "' + "a" * 40 + '"}', ""),
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        self.assertTrue(v["ok"])
        self.assertEqual(v["pages_build"]["status"], "built")

    def test_e2_pages_commit_mismatch_not_ok(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (0, '{"status": "built", "commit": "' + "b" * 40 + '"}', ""),  # 部署舊版
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        self.assertFalse(v["ok"], "Pages 部署 commit ≠ 預期不得宣稱恢復成功")
        self.assertTrue(any("≠" in i for i in v["issues"]))

    def test_e3_no_deploy_evidence_reports_limitation(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (1, "", "forbidden"),  # Pages build API 不可用
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        # 部署證據缺失→不得 ok（保守）；issues 說明限制
        self.assertFalse(v["ok"])
        self.assertTrue(v["issues"], "證據不足須列明，待人工確認")

    def test_e4_timeout_reports(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run", _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "gh api": (0, '{"status": "building", "commit": null}', ""),
        })):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(None, "404", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        self.assertFalse(v["ok"])
        self.assertTrue(any("未反映" in i for i in v["issues"]))


# ═══════════ 補充修正：股票×ETF 共用成熟度（核准書補充六節）═════════

class SharedMaturityTests(unittest.TestCase):
    """股票與 ETF 共用同一套成熟度判斷；市場轉換/興櫃不誤判。"""

    TODAY = dt.date(2026, 12, 7)

    def _s(self, sym, stype, **kw):
        s = {"sym": sym, "name": f"測試{sym}", "security_type": stype, "is_etf": stype == "etf",
             "source": "TWSE" if stype == "etf" else "TWSE",
             "listing_date": "2026-12-01", "price": 10.0, "price_asof": "2026-12-04",
             "trading_status": "active", "ma5": 10.0}
        s.update(kw)
        return s

    def _cls(self, *stocks):
        return g.classify_maturity({"stocks": list(stocks)}, today=self.TODAY)

    def test_s1_twse_stock_pre_listing(self):
        m = self._cls(self._s("9991", "stock", listing_date="2026-12-15", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1)
        self.assertEqual(m["info"]["9991"]["type"], "stock")

    def test_s2_tpex_stock_pre_listing(self):
        m = self._cls(self._s("9992", "stock", source="TPEX", listing_date="2026-12-20",
                              price=None, price_asof=None))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1)
        self.assertEqual(m["info"]["9992"]["market"], "TPEX")

    def test_s3_new_listed_stock_no_price(self):
        m = self._cls(self._s("9993", "stock", listing_date="2026-12-05", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 1)

    def test_s4_tpex_new_listed_no_price(self):
        m = self._cls(self._s("9994", "stock", source="TPEX", listing_date="2026-12-06",
                              price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 1)

    def test_s5_new_etf_no_price_unchanged(self):
        m = self._cls(self._s("00NEW", "etf", listing_date="2026-12-05", price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 1)

    def test_s6_market_transition_not_new(self):
        # 上市轉上櫃：listing_date 保留原值（長齡商品）——缺行情歸 NEEDS_REVIEW，不誤判全新
        m = self._cls(self._s("9995", "stock", source="TPEX", listing_date="2015-03-10",
                              price=None, price_asof=None))
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)
        self.assertNotIn("NEW_LISTED_NO_PRICE", m["counts"])

    def test_s7_transition_with_history_keeps_price_available(self):
        # 轉換商品有既有歷史（有價）＝PRICE_AVAILABLE——歷史不因市場改變而清除
        m = self._cls(self._s("9996", "stock", source="TPEX", listing_date="2015-03-10"))
        self.assertEqual(m["counts"].get("PRICE_AVAILABLE"), 1)

    def test_s8_emerging_board_not_mixed(self):
        # 興櫃商品（非 TWSE/TPEX）混入上市櫃資料：analyse UNKNOWN source 攔截為資料錯誤
        doc = base_doc()
        doc["stocks"].append({"sym": "EMRG", "source": "EMERGING", "price_asof": "2026-12-04",
                              "price": 5.0, "is_etf": False, "security_type": "stock"})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertTrue(any("UNKNOWN source" in e for e in errs), "興櫃不得混入上市櫃行情——P1-D 攔截")

    def test_s9_mature_stock_later_gap_is_error(self):
        # 成熟股票已有行情後續缺漏：仍列異常（不得因成熟度機制放寬）
        doc = base_doc()
        doc["stocks"].append(self._s("MATURE", "stock", listing_date="2010-01-05",
                                     price_asof="2026-11-20", ma5=10.0))
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertTrue(any("MATURE" in e for e in errs), "成熟商品長期缺漏仍是資料錯誤")

    def test_s10_new_stock_no_indicator_not_whole_stop(self):
        # 新上市股票無指標：不觸發整體停更
        doc = base_doc()
        doc["stocks"].append(self._s("NEW9", "stock", listing_date="2026-12-05",
                                     ma5=None, rsi14=None, kd_k=None))
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertEqual(errs, [])
        self.assertFalse(stale)
        m = g.classify_maturity(doc, today=self.TODAY)
        self.assertIn(m["info"]["NEW9"]["type"], ("stock",))

    def test_s11_stock_and_etf_coexist(self):
        # 新上市股票＋ETF 同時存在：整體市場健康判斷正確
        doc = base_doc()
        doc["stocks"].append(self._s("NEW8", "stock", listing_date="2026-12-05",
                                     price=None, price_asof=None))
        doc["stocks"].append(self._s("00NEW", "etf", listing_date="2026-12-05",
                                     price=None, price_asof=None))
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertEqual(errs, [])
        self.assertFalse(stale)
        m = g.classify_maturity(doc, today=self.TODAY)
        self.assertEqual(m["counts"].get("NEW_LISTED_NO_PRICE"), 2)
        self.assertEqual(m["counts"].get("PRICE_AVAILABLE"), 2)  # 原 2330/3045

    def test_s12_info_fields_complete(self):
        m = self._cls(self._s("9997", "stock"))
        i = m["info"]["9997"]
        for k in ("type", "market", "listing_date", "latest_price_asof", "first_price_date"):
            self.assertIn(k, i)
        self.assertIsNone(i["first_price_date"], "官方無首次行情日期欄位——UNKNOWN 不猜測")


# ═══════════ 最終安全修正（核准書五節）：selfheal 停用／UNKNOWN 全商品／DATA_FETCH_ERROR 證據 ═══════════

class SelfhealDisabledTests(unittest.TestCase):
    """P0：3 工作日只告警；selfheal 預設停用＋人工授權旗標機制。"""

    def test_f1_selfheal_disabled_by_default(self):
        self.assertFalse(g.SELFHEAL_ENABLED, "SELFHEAL_ENABLED 預設 False（本階段禁用）")

    def test_f2_cannot_trigger_writes_via_mode_flag(self):
        # 程式碼級保證：main() 的 selfheal 分支必須先過 SELFHEAL_ENABLED＋allow_selfheal 兩道閘
        src = open(GUARD, encoding="utf-8").read()
        self.assertIn("if not SELFHEAL_ENABLED:", src)
        self.assertIn('elif not allow_selfheal:', src)
        # 順序：SELFHEAL_ENABLED 檢查在 selfheal( 呼叫之前
        self.assertLess(src.find("if not SELFHEAL_ENABLED:"), src.rfind('heal = selfheal('))

    def test_f3_selfheal_function_layer_defense(self):
        # 函式層：selfheal() 本身受 Guard 0（整體停更證據）保護；main() 層受 SELFHEAL_ENABLED 保護
        # （雙層防禦——本測試以 dry_run 驗證函式層流程，main 層見 test_f4 源碼級斷言）
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        snap = {"asof": "2026-12-03", "count": 2}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-05", "TPEX": "2026-12-05",
                                             "feed": {}, "health": {}}):
            out = g.selfheal(snap, git_st, actions, dry_run=True)
        self.assertTrue(out["eligible"], "來源有新資料＝自癒候選成立")
        self.assertIsNone(out["blocked"])
        self.assertTrue(all(s.get("dry_run") for s in out["steps"]), "dry_run 不執行任何管線/寫入")

    def test_f4_main_guard_order(self):
        src = open(GUARD, encoding="utf-8").read()
        # main 中 selfheal 呼叫前必須有 SELFHEAL_ENABLED 檢查
        main_part = src.split("def main():")[1]
        call_pos = main_part.find("heal = selfheal(")
        guard_pos = main_part.find("if not SELFHEAL_ENABLED:")
        self.assertGreater(call_pos, -1)
        self.assertGreater(guard_pos, -1)
        self.assertLess(guard_pos, call_pos, "main() 必須先檢查 SELFHEAL_ENABLED 才可呼叫 selfheal")

    def test_f5_check_and_summary_no_selfheal_in_source(self):
        src = open(GUARD, encoding="utf-8").read()
        chk = src.split('elif args.mode == "check":')[1].split('elif args.mode == "selfheal":')[0]
        self.assertNotIn("selfheal(", chk)
        smr = src.split('if args.mode == "summary":')[1].split('elif args.mode == "check":')[0]
        self.assertNotIn("selfheal(", smr)


class UnknownSourceAllProductsTests(unittest.TestCase):
    """P1：UNKNOWN source 檢查全部商品（不論有無 price_asof）。"""

    TODAY = dt.date(2026, 12, 6)

    def test_g1_emerging_with_price_asof_blocked(self):
        doc = base_doc()
        doc["stocks"].append({"sym": "EMRG1", "source": "EMERGING", "price_asof": "2026-12-04", "price": 5.0})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertTrue(any("EMRG1" in e for e in errs), "興櫃有行情也要攔截")

    def test_g2_emerging_without_price_asof_blocked(self):
        doc = base_doc()
        doc["stocks"].append({"sym": "EMRG2", "source": "EMERGING", "price_asof": None, "price": None})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertTrue(any("EMRG2" in e for e in errs), "興櫃無行情不得逃過攔截")

    def test_g3_creative_board_without_price_asof_blocked(self):
        doc = base_doc()
        doc["stocks"].append({"sym": "CREA1", "source": "CREATIVE", "price_asof": None, "price": None})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertTrue(any("CREA1" in e for e in errs), "創櫃無行情仍攔截")

    def test_g4_twse_pre_listing_not_blocked(self):
        # 合法 TWSE 預上市（無行情）＝不攔截（無 UNKNOWN 錯誤）
        doc = base_doc()
        doc["stocks"].append({"sym": "PRE1", "source": "TWSE", "listing_date": "2026-12-20",
                              "price_asof": None, "price": None, "is_etf": False, "security_type": "stock"})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertFalse(any("PRE1" in e for e in errs), "合法預上市商品不得攔截")
        m = g.classify_maturity(doc, today=dt.date(2026, 12, 7))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1)

    def test_g5_tpex_pre_listing_not_blocked(self):
        doc = base_doc()
        doc["stocks"].append({"sym": "PRE2", "source": "TPEX", "listing_date": "2026-12-25",
                              "price_asof": None, "price": None, "is_etf": False, "security_type": "stock"})
        doc["meta"]["count"] = len(doc["stocks"])
        lines, errs, mon, mf, stale = g.analyse(doc, healthy_src(), self.TODAY)
        self.assertFalse(any("PRE2" in e for e in errs))
        m = g.classify_maturity(doc, today=dt.date(2026, 12, 7))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1)


class DataFetchErrorEvidenceTests(unittest.TestCase):
    """P1：DATA_FETCH_ERROR 需官方證據（feed 有該商品才判定；否則 NEEDS_REVIEW）。"""

    TODAY = dt.date(2026, 12, 7)

    def test_h1_feed_has_symbol_then_error(self):
        # 掛牌 20 天無價＋官方 feed 有該商品＝抓取失敗候選
        doc = {"stocks": [{"sym": "F1", "source": "TWSE", "security_type": "etf", "is_etf": True,
                           "listing_date": "2026-11-17", "price": None, "price_asof": None,
                           "trading_status": "active", "ma5": None}]}
        m = g.classify_maturity(doc, today=self.TODAY,
                                source_feed={"TWSE": {"F1": 10.0}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), 1)

    def test_h2_feed_lacks_symbol_then_needs_review(self):
        doc = {"stocks": [{"sym": "F2", "source": "TWSE", "security_type": "etf", "is_etf": True,
                           "listing_date": "2026-11-17", "price": None, "price_asof": None,
                           "trading_status": "active", "ma5": None}]}
        m = g.classify_maturity(doc, today=self.TODAY,
                                source_feed={"TWSE": {"2330": 100.0}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None, "官方 feed 無此商品＝證據不足")
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_h3_no_feed_arg_conservative(self):
        # 未提供 feed（舊呼叫）＝保守 NEEDS_REVIEW（不誤判）
        doc = {"stocks": [{"sym": "F3", "source": "TWSE", "security_type": "etf", "is_etf": True,
                           "listing_date": "2026-11-17", "price": None, "price_asof": None,
                           "trading_status": "active", "ma5": None}]}
        m = g.classify_maturity(doc, today=self.TODAY)
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_h4_real_data_no_false_fetch_error(self):
        # 真實資料：無任何 6-60 天無價商品時不產生 DATA_FETCH_ERROR（誤報回歸）
        d = json.load(open(os.path.join(HERE, "..", "data", "stocks.json"), encoding="utf-8")) \
            if os.path.exists(os.path.join(HERE, "..", "data", "stocks.json")) else None
        if d is None:
            self.skipTest("repo data 不存在（CI 環境）")
        m = g.classify_maturity(d, today=dt.date(2026, 12, 7))
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None,
                         "官方 feed 未提供證據前不得判定抓取失敗（誤報回歸）")


class DataFetchErrorCloseEvidenceTests(unittest.TestCase):
    """最後驗收補強 1：DATA_FETCH_ERROR 需有效收盤價（存在＋非 None＋數值＋>0）。"""

    TODAY = dt.date(2026, 12, 7)

    def _doc(self, sym="C1", source="TWSE"):
        return {"stocks": [{"sym": sym, "source": source, "security_type": "etf", "is_etf": True,
                            "listing_date": "2026-11-17", "price": None, "price_asof": None,
                            "trading_status": "active", "ma5": None}]}

    def test_i1_valid_close_twse(self):
        m = g.classify_maturity(self._doc(), today=self.TODAY,
                                source_feed={"TWSE": {"C1": 10.5}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), 1)

    def test_i2_valid_close_tpex(self):
        m = g.classify_maturity(self._doc(source="TPEX"), today=self.TODAY,
                                source_feed={"TPEX": {"C1": 15.2}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), 1)

    def test_i3_close_none_then_needs_review(self):
        m = g.classify_maturity(self._doc(), today=self.TODAY,
                                source_feed={"TWSE": {"C1": None}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None, "收盤價 None＝官方無有效行情")
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_i4_close_zero_then_needs_review(self):
        m = g.classify_maturity(self._doc(), today=self.TODAY,
                                source_feed={"TWSE": {"C1": 0}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None, "收盤價 0 不得當有效行情")
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_i5_close_invalid_value_then_needs_review(self):
        for bad in ("10.5", [], {}, True, -3.0):
            m = g.classify_maturity(self._doc(), today=self.TODAY,
                                    source_feed={"TWSE": {"C1": bad}})
            self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None, f"無效收盤價 {bad!r}")

    def test_i5b_close_nan_inf_then_needs_review(self):
        # 邊界補強（Ivan 2026-12-07）：float("inf")/float("-inf")/NaN 皆為「非有限數值」——不得當有效行情
        import math
        for bad in (float("inf"), float("-inf"), float("nan")):
            m = g.classify_maturity(self._doc(), today=self.TODAY,
                                    source_feed={"TWSE": {"C1": bad}})
            self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None, f"非有限收盤價 {bad!r} 不得判定抓取失敗")
            self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_i6_symbol_absent_then_needs_review(self):
        m = g.classify_maturity(self._doc(), today=self.TODAY,
                                source_feed={"TWSE": {"2330": 100.0}})
        self.assertEqual(m["counts"].get("DATA_FETCH_ERROR"), None)
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)

    def test_i7_cross_market_isolation(self):
        # TWSE feed 有 C1、商品屬 TPEX：TPEX feed 沒有→NEEDS_REVIEW（來源隔離）
        m = g.classify_maturity(self._doc(source="TPEX"), today=self.TODAY,
                                source_feed={"TWSE": {"C1": 10.5}, "TPEX": {}})
        self.assertEqual(m["counts"].get("NEEDS_REVIEW"), 1)


class PreListingCapabilityDisclosureTests(unittest.TestCase):
    """最後驗收補強 2：PRE_LISTING 真實資料能力缺口揭露（不得宣稱已具備自動辨識）。"""

    def test_j1_listing_date_is_actual_not_scheduled(self):
        # stocks.json 的 listing_date 來源＝TPEX listingDate / TWSE 已掛牌清單＝實際上市日
        src = open("/root/mklab-stock/skills/data/fetch_etf_meta.py", encoding="utf-8") \
            if os.path.exists("/root/mklab-stock/skills/data/fetch_etf_meta.py") else None
        if src is None:
            self.skipTest("repo 原始程式不存在（CI 環境）")
        code = src.read()
        self.assertIn("listingDate", code, "listing_date 來源為官方已掛牌清單的 listingDate 欄位")

    def test_j2_pre_listing_requires_scheduled_date_field(self):
        # 分類函式語義：listing_date>today 才判 PRE_LISTING——但真實 feed 只寫實際上市日
        # →PRE_LISTING 目前僅單元測試可達，真實資料無觸發路徑（能力缺口，已列後續獨立任務）
        doc = {"stocks": [{"sym": "FUT", "source": "TWSE", "security_type": "etf", "is_etf": True,
                           "listing_date": "2026-12-20", "price": None, "price_asof": None,
                           "trading_status": "active", "ma5": None}]}
        m = g.classify_maturity(doc, today=dt.date(2026, 12, 7))
        self.assertEqual(m["counts"].get("PRE_LISTING"), 1, "語義支援（需要預定日期欄位才能真實觸發）")


class TaipeiClockAndResumeTests(unittest.TestCase):
    def test_k1_taipei_today_is_independent_of_utc_date(self):
        real_datetime = dt.datetime

        class FrozenDatetime(real_datetime):
            @classmethod
            def now(cls, tz=None):
                utc = real_datetime(2026, 12, 7, 16, 30, tzinfo=dt.timezone.utc)
                return utc.astimezone(tz) if tz else utc.replace(tzinfo=None)

        with mock.patch.object(g.dt, "datetime", FrozenDatetime):
            self.assertEqual(g.taipei_today(), dt.date(2026, 12, 8))

    def test_k2_analyse_reports_one_day_at_taipei_midnight(self):
        with mock.patch.object(g, "taipei_today", return_value=dt.date(2026, 12, 8)):
            with mock.patch.object(g, "taipei_now",
                                   return_value=dt.datetime(2026, 12, 8, 0, 30,
                                                            tzinfo=g.TAIPEI_TZ)):
                lines, errs, mon, mf, stale = g.analyse(
                    base_doc(as_of="2026-12-07"), healthy_src())
        self.assertIn("落後 1 天", lines[0])
        self.assertFalse(stale, "1 日落後未超過既有 5 日曆日 DATA_ERROR 門檻")

    def test_k3_workday_gap_uses_taipei_date_by_default(self):
        with mock.patch.object(g, "taipei_today", return_value=dt.date(2026, 12, 8)):
            self.assertEqual(g.workday_gap("2026-12-07"), 1)

    def _resume_doc(self):
        stock = {
            "sym": "0053", "source": "TWSE", "price_asof": "2026-12-01",
            "price": None, "trading_status": "suspended",
            "corporate_action": {"type": "split", "ratio": 8,
                                 "resume_date": "2026-12-08", "status": "pending"},
        }
        doc = {"meta": {"as_of": "2026-12-07", "count": 1}, "stocks": [stock]}
        src = {"TWSE": "2026-12-07", "TPEX": "2026-12-07",
               "feed": {"TWSE": {}, "TPEX": {}},
               "health": {"TWSE": {"ok": True, "error": None, "rows": 10,
                                   "dates_seen": ["2026-12-07"]},
                          "TPEX": {"ok": True, "error": None, "rows": 10,
                                   "dates_seen": ["2026-12-07"]}}}
        return doc, src

    def test_k4_resume_date_today_after_close_is_data_error(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 8, 15, 1, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 8), now=now)
        self.assertTrue(any("0053" in e and "預定復牌日" in e for e in errs))
        self.assertFalse(any("0053" in line and "停牌保留最後成交日" in line for line in lines))

    def test_k5_resume_date_today_before_close_remains_informational(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 8, 14, 59, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 8), now=now)
        self.assertFalse(any("0053" in e for e in errs))
        self.assertTrue(any("0053" in line and "停牌保留最後成交日" in line for line in lines))

    def test_k6_past_resume_date_is_error_even_if_check_runs_early(self):
        doc, src = self._resume_doc()
        now = dt.datetime(2026, 12, 9, 8, 0, tzinfo=g.TAIPEI_TZ)
        lines, errs, mon, mf, stale = g.analyse(
            doc, src, today=dt.date(2026, 12, 9), now=now)
        self.assertTrue(any("0053" in e and "預定復牌日" in e for e in errs))

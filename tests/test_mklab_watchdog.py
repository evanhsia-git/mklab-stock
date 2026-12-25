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
import textwrap
import unittest
from unittest import mock
import re
import ast
import tempfile
from zoneinfo import ZoneInfo
from types import SimpleNamespace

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

# TWSE 官方 2026 休市日（holidaySchedule 端點實查 2026-12-13，含週末假日列；
# 交易日標記者如「國曆新年開始交易日」不列入）。測試固定此集合避免連網依賴。
OFFICIAL_2026_HOLIDAYS = {
    dt.date(2026, 1, 1), dt.date(2026, 2, 12), dt.date(2026, 2, 13),
    dt.date(2026, 2, 15), dt.date(2026, 2, 16), dt.date(2026, 2, 17),
    dt.date(2026, 2, 18), dt.date(2026, 2, 19), dt.date(2026, 2, 20),
    dt.date(2026, 2, 27), dt.date(2026, 2, 28), dt.date(2026, 4, 3),
    dt.date(2026, 4, 4), dt.date(2026, 4, 6), dt.date(2026, 5, 1),
    dt.date(2026, 6, 19), dt.date(2026, 9, 25), dt.date(2026, 9, 28),
    dt.date(2026, 10, 9), dt.date(2026, 10, 10), dt.date(2026, 10, 25),
    dt.date(2026, 10, 26), dt.date(2026, 12, 25),
}
FULL_2026 = (set(OFFICIAL_2026_HOLIDAYS), dt.date(2026, 1, 1), dt.date(2026, 12, 31))


class ParityTests(unittest.TestCase):
    """與原 check.py analyse() 逐項對照——同輸入必同輸出（回歸保證核心）。"""

    def setUp(self):
        # 固定 TWSE 官方 2026 休市集（離線確定性）：patch 取數函式並清快取，
        # 避免各測案例結果依賴當下連網/專案日曆檔狀態。
        g._HOLIDAY_CACHE.clear()
        p = mock.patch.object(g, "fetch_twse_holidays",
                              return_value=set(OFFICIAL_2026_HOLIDAYS))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(g._HOLIDAY_CACHE.clear)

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
        # 步驟三語意變更：stale 改為「扣除週末與休市後工作日 > 3」判定，不再與舊
        # 日曆日 parity 對照——改直接驗證新語意（as_of 11-29→12-06 工作日 5，stale）。
        lines, errs, mon, mf, stale = g.analyse(
            base_doc(as_of="2026-11-29"), healthy_src(), TODAY,
            holidays_by_year={2026: FULL_2026})
        self.assertTrue(stale)
        self.assertTrue(any("5 個工作日" in ln and "資料落後" in ln for ln in lines))

    def test_13_src_dates_none_parity(self):
        self._parity(base_doc(), None)


class FreshnessTests(unittest.TestCase):
    def test_20_workday_gap_weekend(self):
        # 週五 12-04 → 週日 12-06：工作日 0（週六日不計）
        self.assertEqual(g.workday_gap("2026-12-04", today=dt.date(2026, 12, 6),
                                       holidays_by_year={2026: FULL_2026}), 0)

    def test_21_workday_gap_3_threshold(self):
        # 12-01（二）→ 12-04（五）：工作日 3＝達門檻
        self.assertEqual(g.workday_gap("2026-12-01", today=dt.date(2026, 12, 4),
                                       holidays_by_year={2026: FULL_2026}), 3)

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


def _pages_deploy_fake(deployments, git_responses=None, list_rc=0):
    """deployments API 形狀的假 gh（供 verify_recovery 類測試共用）。

    deployments: [(id, state, sha), ...]，順序＝API 回傳順序（新→舊）。
    git_responses: {prefix: (rc,out,err)}，非 gh 指令走 _mock_run 語義。
    """
    def fake(cmd, **kw):
        key = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "gh api" in key:
            if "deployments?environment=github-pages" in key:
                if list_rc != 0:
                    return subprocess_completed(list_rc, "", "gh error")
                return subprocess_completed(0, json.dumps([d[0] for d in deployments]), "")
            if "/statuses" in key:
                dep_id = int(re.search(r"deployments/(\d+)/statuses", key).group(1))
                state = next(s for i, s, _ in deployments if i == dep_id)
                return subprocess_completed(0, state + "\n", "")
            m = re.search(r"deployments/(\d+)", key)
            if m:
                sha = next(h for i, _, h in deployments if i == int(m.group(1)))
                return subprocess_completed(0, sha + "\n", "")
            return subprocess_completed(0, "", "")
        if git_responses:
            for prefix, (rc, out, err) in git_responses.items():
                if prefix in key:
                    return subprocess_completed(rc, out, err)
        return subprocess_completed(0, "", "")
    return fake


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
            "gh run list -R evanhsia-git/mklab-stock --workflow daily-update.yml --status in_progress": (0, '[{"databaseId": 1}]', ""),
            "gh run list -R evanhsia-git/mklab-stock --workflow daily-update.yml --status queued": (0, "[]", ""),
        })):
            a = g.check_actions_running()
        self.assertTrue(a["checked"])
        self.assertTrue(a["busy"])
        self.assertIn("daily-update", a["reason"])

    def test_51b_actions_guard_commands_pin_repository(self):
        calls = []
        fake = _mock_run({"gh run list": (0, "[]", "")})
        def capturing(cmd, **kw):
            calls.append(cmd)
            return fake(cmd, **kw)
        with mock.patch.object(g.subprocess, "run", capturing):
            result = g.check_actions_running()
        self.assertTrue(result["checked"])
        self.assertEqual(len(calls), 2)
        for command in calls:
            self.assertIn("-R", command)
            self.assertEqual(command[command.index("-R") + 1], g.REPO_SLUG)

    def test_52_no_local_pgrep_dependency(self):
        # PR2：已移除本機 pgrep 管線檢查——只查 workflow runs，空清單＝不忙，
        # 且執行過程不得出現任何 pgrep 呼叫（Actions 環境無 VPS 本機管線）。
        calls = []
        base_fake = _mock_run({"gh run list": (0, "[]", "")})

        def capturing(cmd, **kw):
            calls.append(cmd)
            return base_fake(cmd, **kw)

        with mock.patch.object(g.subprocess, "run", capturing):
            a = g.check_actions_running()
        self.assertTrue(a["checked"])
        self.assertFalse(a["busy"], "無執行中 run 時不得因本機程序誤判忙碌")
        self.assertFalse(any(isinstance(c, list) and c and c[0] == "pgrep" for c in calls),
                         "不得再呼叫 pgrep")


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
        fake = _pages_deploy_fake([(1, "success", "a" * 40)], {
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })
        with mock.patch.object(g.subprocess, "run", fake):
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

    def test_k3_workday_gap_uses_completed_session_date_by_default(self):
        # 00:30 台北時間仍屬盤前；當日交易尚未完成，12/07 不應被算成落後 1 個工作日。
        with mock.patch.object(g, "taipei_now",
                               return_value=dt.datetime(2026, 12, 8, 0, 30,
                                                        tzinfo=g.TAIPEI_TZ)):
            self.assertEqual(g.workday_gap("2026-12-07",
                                           holidays_by_year={2026: FULL_2026}), 0)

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


# ── 併入 test_mi_index_freshness_guard.py（PR-10）──
_MI_HERE = os.path.dirname(os.path.abspath(__file__))
FETCH = os.path.join(_MI_HERE, "..", "skills", "data", "fetch_data.py")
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

    def test_flat_kept_as_zero(self):
        # 平盤（符號空白、價差 0.00）是 0，不是缺漏；X＝無比價才留空。
        cases = {"1303": ("<p> </p>", "0.00", 0.0), "8499": ("<p>X</p>", "0.00", None),
                 "2330": ("<p style= color:red>+</p>", "55.00", 55.0),
                 "2317": ("<p style= color:green>-</p>", "1.50", -1.5),
                 "9999": ("<p> </p>", "--", None)}
        pad = [[str(3000 + i), "測試", "1", "1", "1", "10", "10", "10", "10", "<p> </p>", "0.00"] for i in range(600)]
        rows = [[c, "測試", "1", "1", "1", "10", "10", "10", "10", s, d] for c, (s, d, _) in cases.items()] + pad
        with mock.patch.object(self.mod, "fetch_json",
                               return_value={"stat": "OK", "tables": [{"data": rows}]}):
            out = {r["Code"]: r["Change"] for r in self.mod._mi_index_rows("2026-12-24")}
        self.assertEqual({c: out[c] for c in cases}, {c: v[2] for c, v in cases.items()})

    def test_7_idempotent_existing_logic_untouched(self):
        # 情境 7：同日冪等與 stale gate 為 38c07c02 後既有邏輯——防護修改不得觸碰。
        src = open(FETCH, encoding="utf-8").read()
        self.assertIn("stale gate", src)
        self.assertIn("_latest_hist", src)
        self.assertIn("同日重複 run", src, "同日冪等（skip/補齊）邏輯原樣保留")

# ── 併入 test_mi_index_freshness_guard.py 後段 4 類（PR-10 補齊，HERE→_MI_HERE）──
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
            _MI_HERE, "..", ".github/workflows/daily-update.yml"))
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
        # 寫入層冪等由既有 _prev_asof 守衛負責（B1 不改變其語意）。
        # _record_outcome 會讀取執行當下的台灣交易日；測試必須固定目標日，
        # 避免 CI 跨日／收盤時間後將固定測試資料誤判為過期。
        stocks = self._complete_stocks()
        with mock.patch.object(
            self.mod, "_expected_trade_day_full",
            return_value=(self.T, "test-fixed"),
        ):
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
        us_path = os.path.join(_MI_HERE, "..", "scripts", "update_state.py")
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
            _MI_HERE, "..", ".github/workflows/daily-update.yml"))
        wf = open(wf_path, encoding="utf-8").read()
        ic = wf.index("清除 fetch-log 舊 outcome 證據")
        id_ = wf.index("每日行情與指標＋市場摘要")
        self.assertLess(ic, id_)
        self.assertIn('doc.pop(k, None)', wf[ic:id_])
        # 實際執行 workflow 內嵌清除腳本驗證保留行為
        marker = wf.index("清除 fetch-log 舊 outcome 證據")
        heredoc = "python3 - <<'PY'\n"
        start = wf.index(heredoc, marker) + len(heredoc)
        body = wf[start:].split("\n          PY", 1)[0]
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
            _MI_HERE, "..", ".github/workflows/daily-update.yml"))
        wf = open(wf_path, encoding="utf-8").read()
        marker = wf.index("清除 fetch-log 舊 outcome 證據")
        heredoc = "python3 - <<'PY'\n"
        start = wf.index(heredoc, marker) + len(heredoc)
        body = wf[start:].split("\n          PY", 1)[0]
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
            us_path = os.path.join(_MI_HERE, "..", "scripts", "update_state.py")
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
            us_path = os.path.join(_MI_HERE, "..", "scripts", "update_state.py")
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
        us_path = os.path.join(_MI_HERE, "..", "scripts", "update_state.py")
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
             mock.patch.object(g.subprocess, "run", self._patched_run()), \
             mock.patch.object(g, "verify_recovery",
                               return_value={"ok": False, "issues": ["stubbed: verify 不在此測試範圍"]}):
            out = g.selfheal(snap, git_st, actions)
        self.assertTrue(out["eligible"], "來源公告日 > 線上 as_of＝真停更，符合自癒候選")
        # 不實際執行：QA/push 已被 mock；verify 需網路——檢查流程走到 verify 即可
        self.assertIn("verify", out)

    def _patched_run(self):
        return _mock_run({
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
            "deployments?environment=github-pages": (0, "[1]", ""),
            "/statuses": (0, "success\n", ""),
            "deployments/1": (0, "a" * 40 + "\n", ""),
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

    def test_b7b_official_no_trade_is_not_needs_review(self):
        # 實例 2026-12-18：00625K 等 8 檔官方有列但無收盤價（當日無成交），不需人工複查
        rows = {"stocks": [self._etf(listing_date="2016-08-08", price=None, price_asof="2026-12-04")]}
        m = g.classify_maturity(rows, today=self.TODAY, no_close={"T1": {"2026-12-04"}})
        self.assertEqual(m["counts"], {"NO_TRADE": 1})
        m = g.classify_maturity(rows, today=self.TODAY, no_close={"T1": {"2026-12-03"}})
        self.assertEqual(m["counts"], {"NEEDS_REVIEW": 1}, "其他日期的核對結果不得沿用")

    def test_b7d_unregistered_no_trade_is_confirmed_with_official_table(self):
        # 只有官方表「有列且無收盤價」才算無成交；有收盤價、查無代號、抓取失敗都維持待複查
        def row(sym, src="TWSE", **kw):
            return dict({"sym": sym, "source": src, "price": None, "price_asof": "2026-12-04",
                         "listing_date": "2016-08-08"}, **kw)
        doc = {"stocks": [row("NOTRADE"), row("MISSED"), row("ABSENT"), row("TPEXFAIL", "TPEX"),
                          row("KNOWN"), row("PRICED", price=10.0), row("HALT", trading_status="suspended")]}
        calls = []

        def table(market, date, **_):
            calls.append((market, date))
            if market == "TPEX":
                raise RuntimeError("逾時")
            return {"NOTRADE": None, "MISSED": 12.5, "HALT": None}

        known = {"KNOWN": {"2026-12-04"}}
        with mock.patch.object(g, "fetch_table", side_effect=table):
            got = g.confirm_no_close(doc, known)
        self.assertEqual(got, {"KNOWN": {"2026-12-04"}, "NOTRADE": {"2026-12-04"}})
        self.assertEqual(known, {"KNOWN": {"2026-12-04"}}, "不得改動傳入的登錄")
        self.assertEqual(sorted(calls), [("TPEX", "2026-12-04"), ("TWSE", "2026-12-04")])
        m = g.classify_maturity(doc, today=self.TODAY, no_close=got)
        self.assertEqual(m["symbols"]["NEEDS_REVIEW"], ["MISSED", "ABSENT", "TPEXFAIL"])
        self.assertEqual(m["symbols"]["NO_TRADE"], ["NOTRADE", "KNOWN"])

    def test_b7e_registered_no_trade_needs_no_official_request(self):
        doc = {"stocks": [self._etf(source="TWSE", price=None, price_asof="2026-12-04")]}
        with mock.patch.object(g, "fetch_table") as fetch:
            g.confirm_no_close(doc, {"T1": {"2026-12-04"}})
        fetch.assert_not_called()

    def test_b7f_registry_prefers_online_over_stale_local_copy(self):
        # 實例 2026-12-25：VPS 本機登錄檔停在舊版，16 檔已核實無成交仍被列為需要人工確認
        def reg(day):
            return json.dumps({"symbols": {"T1": {"no_close": [day], "no_row": []}}})
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "reference"))
            with open(os.path.join(d, "data", "reference", "official-no-close-daily.json"), "w") as f:
                f.write(reg("2026-12-03"))
            with mock.patch.object(g, "REPO", d):
                resp = mock.MagicMock()
                resp.__enter__.return_value.read.return_value = reg("2026-12-04").encode()
                with mock.patch.object(g.urllib.request, "urlopen", return_value=resp):
                    self.assertEqual(g.load_no_close_registry(), {"T1": {"2026-12-04"}})
                with mock.patch.object(g.urllib.request, "urlopen", side_effect=OSError("離線")):
                    self.assertEqual(g.load_no_close_registry(), {"T1": {"2026-12-03"}})
            with mock.patch.object(g, "REPO", os.path.join(d, "none")), \
                 mock.patch.object(g.urllib.request, "urlopen", side_effect=OSError("離線")):
                self.assertEqual(g.load_no_close_registry(), {})

    def test_b7c_no_trade_is_not_called_suspended(self):
        # 實例：00986B 連日無成交被寫成停牌；6141 減資停止買賣才是停牌
        base = {"source": "TPEX", "price": None, "trading_status": "suspended", "listing_date": "2016-08-08"}
        doc = {"meta": {"as_of": "2026-12-18", "count": 2}, "stocks": [
            dict(base, sym="00986B", price_asof="2026-12-16"),
            dict(base, sym="6141", price_asof="2026-12-09", corporate_action={"halt_from": "2026-12-10"})]}
        src = {"TWSE": None, "TPEX": "2026-12-18", "feed": {}, "health": {}}
        known = {"00986B": {"2026-12-18"}, "6141": {"2026-12-18"}}
        lines = g.analyse(doc, src, today=dt.date(2026, 12, 18), holidays_by_year={2026: None}, no_close=known)[0]
        self.assertTrue(any("官方無成交" in x and "00986B" in x and "6141" not in x for x in lines), lines)
        self.assertTrue(any("停牌保留" in x and "6141" in x and "00986B" not in x for x in lines), lines)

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
        fake = _pages_deploy_fake([(1, "success", "a" * 40)], {
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })
        with mock.patch.object(g.subprocess, "run", fake):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        self.assertTrue(v["ok"])
        self.assertEqual(v["pages_build"]["status"], "success")

    def test_e2_pages_commit_mismatch_not_ok(self):
        doc = base_doc()
        fake = _pages_deploy_fake([(1, "success", "b" * 40)], {  # 部署舊版
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })
        with mock.patch.object(g.subprocess, "run", fake):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        self.assertFalse(v["ok"], "Pages 部署 commit ≠ 預期不得宣稱恢復成功")
        self.assertTrue(any("≠" in i for i in v["issues"]))

    def test_e3_no_deploy_evidence_reports_limitation(self):
        doc = base_doc()
        fake = _pages_deploy_fake([], {  # deployments API 無紀錄
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })
        with mock.patch.object(g.subprocess, "run", fake):
            with mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, "200", "")):
                v = g.verify_recovery(base_doc(), max_wait_s=2, poll_s=1)
        # 部署證據缺失→不得 ok（保守）；issues 說明限制
        self.assertFalse(v["ok"])
        self.assertTrue(v["issues"], "證據不足須列明，待人工確認")

    def test_e4_timeout_reports(self):
        doc = base_doc()
        fake = _pages_deploy_fake([], {
            "rev-parse HEAD": (0, "a" * 40, ""),
            "rev-parse origin/main": (0, "a" * 40, ""),
            "fetch": (0, "", ""),
        })
        with mock.patch.object(g.subprocess, "run", fake):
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
        _fem = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "skills", "data", "fetch_etf_meta.py")
        src = open(_fem, encoding="utf-8") if os.path.exists(_fem) else None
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


class PagesDeployTests(unittest.TestCase):
    """PR1：_latest_success_pages_sha 解析與 verify_recovery 部署證據比對（mock gh）。"""

    def _fake_gh(self, deployments, list_rc=0):
        def fake(cmd, **kw):
            key = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if "deployments?environment=github-pages" in key:
                if list_rc != 0:
                    return subprocess_completed(list_rc, "", "gh error")
                return subprocess_completed(0, json.dumps([d[0] for d in deployments]), "")
            if "/statuses" in key:
                dep_id = int(re.search(r"deployments/(\d+)/statuses", key).group(1))
                state = next(s for i, s, _ in deployments if i == dep_id)
                return subprocess_completed(0, state + "\n", "")
            m = re.search(r"deployments/(\d+)", key)
            if m:
                sha = next(h for i, _, h in deployments if i == int(m.group(1)))
                return subprocess_completed(0, sha + "\n", "")
            return subprocess_completed(0, "", "")
        return fake

    def test_k1_latest_success_skips_newer_pending(self):
        # 最新一筆（id=3）仍 pending → 取下一筆 success（id=2），不取舊的 id=1
        fake = self._fake_gh([(3, "pending", "c" * 40), (2, "success", "b" * 40),
                              (1, "success", "a" * 40)])
        with mock.patch.object(g.subprocess, "run", fake):
            self.assertEqual(g._latest_success_pages_sha(), "b" * 40)

    def test_k2_no_success_returns_none(self):
        fake = self._fake_gh([(2, "failure", "b" * 40), (1, "error", "a" * 40)])
        with mock.patch.object(g.subprocess, "run", fake):
            self.assertIsNone(g._latest_success_pages_sha())

    def test_k3_list_query_failure_returns_none(self):
        fake = self._fake_gh([(1, "success", "a" * 40)], list_rc=1)
        with mock.patch.object(g.subprocess, "run", fake):
            self.assertIsNone(g._latest_success_pages_sha())

    def _verify_fake(self, deployments):
        gh_fake = self._fake_gh(deployments)

        def fake(cmd, **kw):
            key = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            if key.startswith("git"):
                if "rev-parse" in key:
                    return subprocess_completed(0, "d" * 40 + "\n", "")
                return subprocess_completed(0, "", "")  # fetch
            return gh_fake(cmd, **kw)
        return fake

    def test_k4_verify_recovery_ok_with_matching_deploy(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run",
                               self._verify_fake([(1, "success", "d" * 40)])), \
             mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, 200, "")):
            out = g.verify_recovery(None, max_wait_s=5, poll_s=0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["pages_build"], {"status": "success", "commit": "d" * 12})

    def test_k5_verify_recovery_no_evidence_fails_closed(self):
        doc = base_doc()
        with mock.patch.object(g.subprocess, "run",
                               self._verify_fake([(1, "failure", "d" * 40)])), \
             mock.patch.object(g, "fetch_online_snapshot", return_value=(doc, 200, "")):
            out = g.verify_recovery(None, max_wait_s=1, poll_s=0)
        self.assertFalse(out["ok"], "無 success 部署證據不得宣稱成功")
        self.assertTrue(any("部署證據不足" in i for i in out["issues"]))


class RuntimePathsTests(unittest.TestCase):
    """PR2：resolve_runtime_paths 優先序＝旗標 > 環境變數 > 預設常數。"""

    def test_l1_defaults_when_no_flag_no_env(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            p = g.resolve_runtime_paths()
        self.assertEqual(p["repo"], g.REPO)
        self.assertEqual(p["venv_py"], g.VENV_PY)
        self.assertEqual(p["repo_slug"], g.REPO_SLUG)

    def test_l2_env_overrides_defaults(self):
        env = {"MKLAB_REPO": "/env/repo", "MKLAB_VENV_PY": "/env/py",
               "MKLAB_REPO_SLUG": "owner/envrepo"}
        with mock.patch.dict(os.environ, env):
            p = g.resolve_runtime_paths()
        self.assertEqual(p, {"repo": "/env/repo", "venv_py": "/env/py",
                             "repo_slug": "owner/envrepo"})

    def test_l3_flags_override_env(self):
        env = {"MKLAB_REPO": "/env/repo", "MKLAB_VENV_PY": "/env/py",
               "MKLAB_REPO_SLUG": "owner/envrepo"}
        with mock.patch.dict(os.environ, env):
            p = g.resolve_runtime_paths(cli_repo="/flag/repo", cli_slug="owner/flagrepo")
        self.assertEqual(p["repo"], "/flag/repo")
        self.assertEqual(p["venv_py"], "/env/py")  # 未給旗標者仍取環境變數
        self.assertEqual(p["repo_slug"], "owner/flagrepo")


class CatchUpDispatchTests(unittest.TestCase):
    """排程延遲時由 watchdog 啟動補跑：每班次最多一次、盤中不啟動、資料已更新不啟動。"""

    def decide(self, when, runs=(), due=("tw-stock-daily",)):
        now = dt.datetime.fromisoformat(when + "+08:00")
        return g.catch_up_decision(now, list(runs), lambda task: task in due)[0]

    @staticmethod
    def run_at(when, title="daily-update", status="completed"):
        utc = dt.datetime.fromisoformat(when + "+08:00").astimezone(dt.timezone.utc)
        return {"createdAt": utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "status": status, "displayTitle": title}

    def test_dispatches_when_evening_shift_is_overdue(self):
        # 實例：12/21（一）17:30 班延到隔日 03:16 才建立，watchdog 於 21:23 就已執行。
        self.assertTrue(self.decide("2026-12-21T21:23"))

    def test_skips_when_data_is_current_or_run_active(self):
        self.assertFalse(self.decide("2026-12-21T21:23", due=()))
        self.assertFalse(self.decide("2026-12-21T21:23", [self.run_at("2026-12-21T21:20", status="queued")]))

    def test_dispatches_once_per_shift(self):
        done = self.run_at("2026-12-21T18:05", g.CATCH_UP_TITLE)
        self.assertFalse(self.decide("2026-12-21T20:50", [done]))
        self.assertTrue(self.decide("2026-12-21T21:23", [done]))
        # 其他手動 Run 可能只更新單一市場，不算補跑過
        self.assertTrue(self.decide("2026-12-21T18:30", [self.run_at("2026-12-21T18:05")]))

    def test_never_dispatches_during_tw_session(self):
        for when in ("2026-12-21T09:00", "2026-12-22T14:59"):
            self.assertFalse(self.decide(when), when)
        self.assertTrue(self.decide("2026-12-20T10:00"))  # 週日非盤中

    def test_grace_and_weekend_shift(self):
        at = lambda s: g.latest_due_shift(dt.datetime.fromisoformat(s + "+08:00")).strftime("%m-%d %H:%M")
        self.assertEqual(at("2026-12-22T17:49"), "12-22 06:30")
        self.assertEqual(at("2026-12-22T17:50"), "12-22 17:30")
        self.assertEqual(at("2026-12-21T05:00"), "12-20 21:00")
        self.assertTrue(self.decide("2026-12-19T19:00", due=("tw-stock-roe",)))
        self.assertFalse(self.decide("2026-12-20T00:30", due=("tw-stock-roe",)))  # 跨日後不重跑

    def test_failed_query_does_not_dispatch(self):
        with mock.patch.object(g.subprocess, "run", return_value=mock.Mock(returncode=1, stderr="x")) as run, \
                mock.patch("builtins.print"):
            self.assertEqual(g.run_catch_up(), 2)
        self.assertEqual(run.call_count, 1)

    def test_workflow_contract(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        read = lambda n: open(os.path.join(root, ".github", "workflows", n), encoding="utf-8").read()
        self.assertIn(f"'{g.CATCH_UP_TITLE}'", read("daily-update.yml"))
        self.assertIn("options: [manual, watchdog]", read("daily-update.yml"))
        self.assertEqual(read("watchdog.yml").count("      actions: write"), 1)  # 只有 catch-up job


class WatchdogWorkflowTests(unittest.TestCase):
    """PR2：排程 workflow 契約（台北 18:30 工作日、check 唯讀、異常才通知）。"""

    def _workflow_text(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            ".github", "workflows", "watchdog.yml")
        if not os.path.exists(path):
            self.skipTest("watchdog.yml 不存在（本測試檔單獨搬移情境）")
        return open(path, encoding="utf-8").read()

    def test_m1_schedule_and_readonly_check(self):
        y = self._workflow_text()
        self.assertIn('cron: "30 10 * * 1-5"', y)  # UTC 10:30 = 台北 18:30 工作日
        self.assertIn("--mode check", y)
        self.assertIn("--json", y)
        run_lines = [ln for ln in y.splitlines() if "mklab_watchdog.py" in ln]
        self.assertTrue(run_lines, "workflow 應呼叫 watchdog 本體")
        self.assertFalse(any("--allow-selfheal" in ln for ln in run_lines),
                         "排程執行行不得帶 --allow-selfheal")
        self.assertIn('$RUNNER_TEMP/watchdog-output.txt', y)
        self.assertIn('$RUNNER_TEMP/watchdog-msg.txt', y)
        self.assertNotIn('> watchdog-output.txt', y)
        self.assertNotIn('> watchdog-msg.txt', y)

    def test_m2_alert_only_on_nonzero_with_existing_notifier(self):
        y = self._workflow_text()
        self.assertIn("steps.wd.outputs.exit_code != '0'", y)
        self.assertIn("scripts/telegram_notify.py --message-file", y)
        self.assertIn("TELEGRAM_BOT_TOKEN", y)
        self.assertIn("TELEGRAM_CHAT_ID", y)


class FreshnessTimeBoundaryTests(unittest.TestCase):
    """盤前排除當日、收盤後納入當日，避免 02:30 提早觸發工作日門檻。"""

    def setUp(self):
        self.holidays = {2026: FULL_2026}
        self.pre_market = dt.datetime(2026, 12, 11, 2, 30,
                                      tzinfo=dt.timezone(dt.timedelta(hours=8)))
        self.after_close = dt.datetime(2026, 12, 11, 18, 30,
                                       tzinfo=dt.timezone(dt.timedelta(hours=8)))

    def test_premarket_excludes_current_trading_day(self):
        self.assertEqual(g.freshness_reference_date(self.pre_market), dt.date(2026, 12, 10))
        self.assertEqual(g.workday_gap("2026-12-08", holidays_by_year=self.holidays,
                                       now=self.pre_market), 2)
        self.assertEqual(g.workday_gap("2026-12-07", holidays_by_year=self.holidays,
                                       now=self.pre_market), 3)

    def test_after_close_includes_current_trading_day(self):
        self.assertEqual(g.freshness_reference_date(self.after_close), dt.date(2026, 12, 11))
        self.assertEqual(g.workday_gap("2026-12-08", holidays_by_year=self.holidays,
                                       now=self.after_close), 3)
        self.assertEqual(g.workday_gap("2026-12-07", holidays_by_year=self.holidays,
                                       now=self.after_close), 4)

    def test_analyse_uses_completed_session_cutoff_by_default(self):
        src = healthy_src()
        # as_of 12/08：盤前只有 2 個已完成工作日，收盤後才到 check 的 3 日門檻。
        doc_three = base_doc(as_of="2026-12-08")
        _, _, _, _, stale_pre = g.analyse(doc_three, src, now=self.pre_market,
                                           holidays_by_year=self.holidays)
        _, _, _, _, stale_post = g.analyse(doc_three, src, now=self.after_close,
                                            holidays_by_year=self.holidays)
        self.assertFalse(stale_pre)
        self.assertFalse(stale_post)  # analyse 的既有語義為 >3；check 模式門檻另為 >=3

        # as_of 12/07：盤前 3 日不超過 analyse 的 >3 門檻，收盤後 4 日才 stale。
        doc_four = base_doc(as_of="2026-12-07")
        _, _, _, _, stale_pre_four = g.analyse(doc_four, src, now=self.pre_market,
                                                holidays_by_year=self.holidays)
        _, _, _, _, stale_post_four = g.analyse(doc_four, src, now=self.after_close,
                                                 holidays_by_year=self.holidays)
        self.assertFalse(stale_pre_four)
        self.assertTrue(stale_post_four)


class HolidayCalendarTests(unittest.TestCase):
    """步驟三：休市日-aware 停更判定三案例＋官方解析/備援（TWSE holidaySchedule 實查 2026-12-13）。"""

    CNY_HOLIDAYS = {dt.date(2026, 2, 12), dt.date(2026, 2, 13), dt.date(2026, 2, 15),
                    dt.date(2026, 2, 16), dt.date(2026, 2, 17), dt.date(2026, 2, 18),
                    dt.date(2026, 2, 19), dt.date(2026, 2, 20)}

    def _doc_src(self, asof):
        doc = {"meta": {"as_of": asof, "count": 2}, "stocks": [
            {"sym": "2330", "source": "TWSE", "price_asof": asof, "price": 100.0},
            {"sym": "3045", "source": "TPEX", "price_asof": asof, "price": 50.0}]}
        src = {"TWSE": asof, "TPEX": asof,
               "feed": {"TWSE": {"2330": 100.0}, "TPEX": {"3045": 50.0}},
               "health": {"TWSE": {"ok": True, "error": None, "rows": 100, "dates_seen": [asof]},
                          "TPEX": {"ok": True, "error": None, "rows": 100, "dates_seen": [asof]}}}
        return doc, src

    def test_h1_normal_workday_stop_alerts(self):
        # 一般工作日停更：週五 12-04 → 週四 12-10，扣除週末後 4 個工作日 > 3 → stale 告警
        doc, src = self._doc_src("2026-12-04")
        hol = {2026: FULL_2026}
        self.assertEqual(g.workday_gap("2026-12-04", today=dt.date(2026, 12, 10),
                                       holidays_by_year=hol), 4)
        lines, errs, mon, mf, stale = g.analyse(doc, src, dt.date(2026, 12, 10),
                                                holidays_by_year=hol)
        self.assertEqual(errs, [])
        self.assertTrue(stale)
        classes, ec = g.classify_incident(errs, mon, mf, stale, False)
        self.assertIn("FRESHNESS", classes)
        self.assertEqual(ec, 1)

    def test_h2_cny_span_no_alert(self):
        # 跨春節連續休市：最後交易日 02-11（週三）→ 開市日 02-23（週一），
        # 扣除 02-12/13 結算日與 02-16~20 春節後僅 1 個工作日，不告警
        hol = {2026: (set(self.CNY_HOLIDAYS), dt.date(2026, 1, 1), dt.date(2026, 12, 31))}
        self.assertEqual(g.workday_gap("2026-02-11", today=dt.date(2026, 2, 23),
                                       holidays_by_year=hol), 1)
        doc, src = self._doc_src("2026-02-11")
        lines, errs, mon, mf, stale = g.analyse(doc, src, dt.date(2026, 2, 23),
                                                holidays_by_year=hol)
        self.assertFalse(stale)
        self.assertFalse(any("trading_calendar_unavailable" in m for m in mon))

    def test_h3_calendar_missing_is_monitoring_not_data_error(self):
        # 休市日曆缺漏（年度知識 None）：本可達 stale 的落後一律降級 MONITORING
        doc, src = self._doc_src("2026-12-01")
        hol = {2026: None}
        self.assertIsNone(g.workday_gap("2026-12-01", today=dt.date(2026, 12, 9),
                                        holidays_by_year=hol))
        lines, errs, mon, mf, stale = g.analyse(doc, src, dt.date(2026, 12, 9),
                                                holidays_by_year=hol)
        self.assertFalse(stale)
        self.assertTrue(any("trading_calendar_unavailable" in m for m in mon))
        classes, ec = g.classify_incident(errs, mon, mf, stale, False)
        self.assertIn("MONITORING", classes)
        self.assertNotIn("DATA_ERROR", classes)
        self.assertNotIn("FRESHNESS", classes)

    def test_h4_twse_parser_markers(self):
        doc = {"stat": "ok", "data": [
            ["2026-01-01", "中華民國開國紀念日", "依規定放假1日。"],
            ["2026-01-02", "國曆新年開始交易日", "國曆新年開始交易。"],
            ["2026-02-11", "農曆春節前最後交易日", ""],
            ["2026-02-12", "市場無交易，僅辦理結算交割作業", ""],
            ["2026-02-16", "農曆除夕及春節", "放假"],
            ["2026-02-23", "農曆春節後開始交易日", ""],
        ]}
        hol = g._parse_twse_holidays(doc)
        self.assertEqual(hol, {dt.date(2026, 1, 1), dt.date(2026, 2, 12), dt.date(2026, 2, 16)})
        self.assertIsNone(g._parse_twse_holidays({"stat": "error", "data": []}))
        self.assertIsNone(g._parse_twse_holidays({"stat": "ok", "data": []}))

    def test_h5_project_calendar_fallback(self):
        # TWSE 端點失敗時備援專案交易日曆：已知區間止於日曆末日，區間外不宣稱已知
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with mock.patch.object(g, "fetch_twse_holidays", return_value=None), \
                mock.patch.object(g, "REPO", repo_root):
            g._HOLIDAY_CACHE.clear()
            know = g.holiday_knowledge(2026)
        self.assertIsNotNone(know, "專案交易日曆備援應可用")
        hol, lo, hi = know
        with open(os.path.join(repo_root, "data", "reference", "trade-calendar.json"), encoding="utf-8") as f:
            last = json.load(f)["tw"]["trading_days"][-1]  # 日曆每日自動延伸，不寫死末日
        self.assertEqual(hi, min(dt.date.fromisoformat(last), dt.date(2026, 12, 31)))
        self.assertIn(dt.date(2026, 2, 16), hol)       # 春節工作日休市有推導出
        self.assertFalse([d for d in hol if d > hi])   # 區間外不宣稱已知

    def test_h6_unknown_beyond_known_range(self):
        # 區間跨出已知範圍（12-15 起未知）→ 未知降級，不以未完整扣除假日的工作日判定
        hol = {2026: (set(), dt.date(2026, 1, 1), dt.date(2026, 12, 14))}
        self.assertIsNone(g.workday_gap("2026-12-04", today=dt.date(2026, 12, 15),
                                        holidays_by_year=hol))



class ScheduleAuditTests(unittest.TestCase):
    def test_us_early_schedule_guard_and_audit_window_match_delayed_delivery(self):
        # GitHub 將排程延遲最多 60 分鐘；更晚的事件由 Guard 攔截，資料仍須通過 due-gate。
        expected = ({2, 3, 4, 5, 6}, 6 * 60 + 30, 7 * 60 + 30)
        self.assertEqual(g.SCHEDULE_AUDIT_WINDOWS["30 22 * * 1-5"], expected)
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as f:
            workflow = f.read()
        self.assertIn('"30 22 * * 1-5": ({2, 3, 4, 5, 6}, 6 * 60 + 30, 7 * 60 + 30)', workflow)

    def test_parse_guard_schedule_and_result(self):
        log = "env:\n  SCHEDULE: 30 9 * * 1-5\n[schedule-guard] allowed=false reason=out of window"
        self.assertEqual(g.parse_schedule_from_run_log(log), "30 9 * * 1-5")
        self.assertIs(g.parse_schedule_guard_result(log), False)

    def test_parse_job_sched_fallback(self):
        self.assertEqual(g.parse_schedule_from_run_log('echo "sched=30 22 * * 1-5" >> "$GITHUB_OUTPUT"'),
                         "30 22 * * 1-5")

    def test_conflicting_schedule_is_not_guessed(self):
        log = "SCHEDULE: 30 9 * * 1-5\nSCHEDULE: 0 13 * * *"
        self.assertEqual(g.parse_schedule_from_run_log(log), "__CONFLICTING_SCHEDULES__")

    # 以下固定 Run ID 是 2026-12-15 schedule-audit 調查中確認的真實事件回歸樣本；
    # 測試使用 mock log，不依賴 GitHub 保留期限或即時 API。
    def test_49483039995_out_of_window_guarded(self):
        run = {"databaseId": 49483039995, "createdAt": "2026-12-15T06:53:05Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, "SCHEDULE: 30 9 * * 1-5\n[schedule-guard] allowed=false")
        self.assertEqual(item["classification"], "DELAYED_NOOP")
        self.assertFalse(item["in_allowed_window"])

    def test_48971320906_out_of_window_guard_unknown(self):
        run = {"databaseId": 48971320906, "createdAt": "2026-12-12T11:56:42Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, 'echo "sched=30 22 * * 1-5"')
        self.assertEqual(item["classification"], "OUT_OF_WINDOW_GUARD_UNKNOWN")

    def test_49520186258_out_of_window_guarded(self):
        run = {"databaseId": 49520186258, "createdAt": "2026-12-15T10:35:40Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, "SCHEDULE: 0 13 * * *\n[schedule-guard] allowed=false")
        self.assertEqual(item["classification"], "DELAYED_NOOP")

    def test_in_window_does_not_claim_data_complete(self):
        run = {"databaseId": 1, "createdAt": "2026-12-15T09:35:00Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, "SCHEDULE: 30 9 * * 1-5\n[schedule-guard] allowed=true")
        self.assertEqual(item["classification"], "IN_WINDOW")
        self.assertIn("不代表資料完整", item["note"])

    def test_in_window_missing_guard_is_monitoring_failure(self):
        run = {"databaseId": 4, "createdAt": "2026-12-15T09:35:00Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, "SCHEDULE: 30 9 * * 1-5")
        self.assertEqual(item["classification"], "MONITORING_FAILURE")

    def test_all_schedule_window_edges_are_start_inclusive_end_exclusive(self):
        cases = [
            ("30 22 * * 1-5", "2026-12-15T06:29:00+08:00", False),
            ("30 22 * * 1-5", "2026-12-15T06:30:00+08:00", True),
            ("30 22 * * 1-5", "2026-12-15T07:29:00+08:00", True),
            ("30 22 * * 1-5", "2026-12-15T07:30:00+08:00", False),
            ("30 9 * * 1-5", "2026-12-15T17:29:00+08:00", False),
            ("30 9 * * 1-5", "2026-12-15T17:30:00+08:00", True),
            ("30 9 * * 1-5", "2026-12-15T18:29:00+08:00", True),
            ("30 9 * * 1-5", "2026-12-15T18:30:00+08:00", False),
            ("30 10 * * 6,0", "2026-12-19T18:30:00+08:00", True),
            ("30 10 * * 6,0", "2026-12-19T19:29:00+08:00", True),
            ("30 10 * * 6,0", "2026-12-19T19:30:00+08:00", False),
            ("0 13 * * *", "2026-12-15T21:00:00+08:00", True),
            ("0 13 * * *", "2026-12-15T21:59:00+08:00", True),
            ("0 13 * * *", "2026-12-15T22:00:00+08:00", False),
            ("0 15 * * 1-5", "2026-12-15T23:00:00+08:00", True),
            ("0 15 * * 1-5", "2026-12-15T23:59:00+08:00", True),
            ("0 15 * * 1-5", "2026-12-16T00:00:00+08:00", False),
        ]
        for index, (schedule, created_at, expected) in enumerate(cases, 10):
            item = g.audit_schedule_run(
                {"databaseId": index, "createdAt": created_at, "status": "completed"},
                f"SCHEDULE: {schedule}\n[schedule-guard] allowed={'true' if expected else 'false'}")
            self.assertEqual(item["in_allowed_window"], expected, (schedule, created_at))

    def test_1915_schedule_miss_monitor_window_matches_workflow(self):
        expected = ({1, 2, 3, 4, 5}, 19 * 60 + 15, 20 * 60 + 15)
        self.assertEqual(g.SCHEDULE_AUDIT_WINDOWS["15 11 * * 1-5"], expected)
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as f:
            workflow = f.read()
        self.assertIn('cron: "15 11 * * 1-5"', workflow)
        audit_section = workflow.split("  schedule-miss-audit:", 1)[1].split(
            "\n  # P2 失敗班自動重試", 1)[0]
        self.assertIn('ZoneInfo("Asia/Taipei")', audit_section)
        self.assertIn("len(eligible) == 5", audit_section)
        self.assertIn("time(18, 30)", audit_section)
        self.assertIn("time(9, 20)", audit_section)
        self.assertIn("time(10, 29, 59)", audit_section)
        self.assertIn("start_utc:%Y-%m-%dT%H:%M:%SZ", audit_section)
        self.assertIn("end_utc:%Y-%m-%dT%H:%M:%SZ", audit_section)
        self.assertNotIn("needs: [schedule-guard]", audit_section)
        self.assertIn("台北 17:20–18:29", workflow)

    def test_audit_windows_match_workflow_guard_windows(self):
        workflow_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                     ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            workflow = source.read()
        match = re.search(r"windows\s*=\s*(\{.*?\n\s{14}\})", workflow, re.S)
        self.assertIsNotNone(match, "daily-update.yml 的 schedule-guard windows 字典必須可解析")
        # workflow 使用 6 * 60 等簡單整數運算；只允許常數、集合/元組、字典及 +/*，
        # 不使用 eval，避免執行 workflow 中任意程式碼。
        def safe_literal(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, str)):
                return node.value
            if isinstance(node, ast.Set):
                return {safe_literal(item) for item in node.elts}
            if isinstance(node, ast.Tuple):
                return tuple(safe_literal(item) for item in node.elts)
            if isinstance(node, ast.Dict):
                return {safe_literal(key): safe_literal(value)
                        for key, value in zip(node.keys, node.values)}
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
                left, right = safe_literal(node.left), safe_literal(node.right)
                return left + right if isinstance(node.op, ast.Add) else left * right
            raise ValueError(f"workflow windows 含不支援語法：{ast.dump(node)}")
        parsed = safe_literal(ast.parse(match.group(1), mode="eval").body)
        self.assertEqual(parsed, g.SCHEDULE_AUDIT_WINDOWS)

    def test_cron_weekdays_match_guard_taipei_weekdays(self):
        """cron 的星期以 UTC 計；換算台北後必須等於 guard 允許的星期（曾漏掉週五 23:00）。"""
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            crons = re.findall(r'^\s+- cron:\s*"([^"]+)"', source.read(), re.M)
        self.assertEqual(set(crons), set(g.SCHEDULE_AUDIT_WINDOWS))
        for cron in crons:
            minute, hour, _dom, _month, dow = cron.split()
            if dow == "*":
                utc_days = set(range(7))
            elif "-" in dow:
                first, last = map(int, dow.split("-"))
                utc_days = set(range(first, last + 1))
            else:
                utc_days = {int(x) for x in dow.split(",")}
            taipei_days = set()
            for day in utc_days:
                # 2026-12-13 是週日（cron 0）
                fired = dt.datetime(2026, 12, 13, int(hour), int(minute),
                                    tzinfo=dt.timezone.utc) + dt.timedelta(days=day)
                taipei_days.add(fired.astimezone(ZoneInfo("Asia/Taipei")).isoweekday())
            self.assertEqual(taipei_days, g.SCHEDULE_AUDIT_WINDOWS[cron][0], cron)

    def test_renamed_2300_cron_history_is_still_recognised(self):
        item = g.audit_schedule_run(
            {"databaseId": 1, "createdAt": "2026-12-15T15:05:00Z",
             "status": "completed", "conclusion": "success"},
            "SCHEDULE: 0 15 * * 0-4\n[schedule-guard] allowed=true")
        self.assertEqual(item["schedule"], "0 15 * * 1-5")
        self.assertEqual(item["classification"], "CATCHUP_EXECUTED")

    def test_append_prices_steps_propagate_python_exit_code(self):
        """以 Actions 預設的 bash -e 實際執行 step；| tee 不得吞掉 partial／failed。"""
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            workflow = source.read()
        for market in ("TW", "US"):
            step = workflow.split(f"- name: append_prices 正式寫入（{market}：", 1)[1]
            step = step.split("        run: |\n", 1)[1].split("\n      - name:", 1)[0]
            script = textwrap.dedent(step)
            for code in (0, 2, 3):
                with self.subTest(market=market, code=code), tempfile.TemporaryDirectory() as tmp:
                    fake = os.path.join(tmp, "python")
                    with open(fake, "w", encoding="utf-8") as f:
                        f.write(f"#!/bin/sh\nexit {code}\n")
                    os.chmod(fake, 0o755)
                    summary = os.path.join(tmp, "summary.md")
                    env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                               GITHUB_STEP_SUMMARY=summary)
                    done = subprocess.run(["bash", "-e", "-c", script], cwd=tmp, env=env,
                                          capture_output=True, text=True)
                    self.assertEqual(done.returncode, code, done.stderr)
                    with open(summary, encoding="utf-8") as f:
                        self.assertIn(f"{market} append_prices 正式寫入 exit={code}", f.read())

    def _run_guard(self, schedule, taipei):
        """執行 workflow 內的 guard 程式本體，以固定台北時間取代 now()。"""
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            body = source.read().split("python3 - <<'PY'\n", 1)[1].split("\n          PY\n", 1)[0]
        code = textwrap.dedent(body)
        self.assertIn("from datetime import datetime\n", code)
        code = code.replace("from datetime import datetime\n",
                            "import datetime as _d\n"
                            "class datetime(_d.datetime):\n"
                            "    @classmethod\n"
                            "    def now(cls, tz=None):\n"
                            f"        return cls.fromisoformat({taipei!r}).replace(tzinfo=tz)\n")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            env = dict(os.environ, EVENT_NAME="schedule", SCHEDULE=schedule,
                       GITHUB_OUTPUT=out, GITHUB_STEP_SUMMARY=os.path.join(tmp, "summary"))
            done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(out, encoding="utf-8") as f:
                values = dict(line.rstrip("\n").split("=", 1) for line in f)
        return values, done.stdout

    def test_late_primary_shifts_are_admitted_as_due_only(self):
        tw, us, weekend = "30 9 * * 1-5", "30 22 * * 1-5", "30 10 * * 6,0"
        cases = [  # (cron, 台北時間, allowed, late, tw_session)
            (tw, "2026-12-22T17:40:00", "true", "false", "false"),
            (tw, "2026-12-22T03:16:00", "true", "true", "false"),
            (tw, "2026-12-19T09:30:00", "true", "true", "false"),   # 週六非盤中
            (tw, "2026-12-22T10:00:00", "false", "false", "true"),
            (weekend, "2026-12-20T23:46:00", "true", "true", "false"),
            (weekend, "2026-12-21T09:30:00", "false", "false", "true"),
            (us, "2026-12-22T06:40:00", "true", "false", "false"),
            (us, "2026-12-22T11:27:00", "true", "true", "true"),
            (us, "2026-12-16T17:56:00", "true", "true", "false"),
            (us, "2026-12-22T21:00:00", "false", "false", "false"),  # 接近美股開盤
            (us, "2026-12-23T00:30:00", "false", "false", "false"),
            ("0 15 * * 1-5", "2026-12-22T06:27:00", "true", "false", "false"),
            ("0 15 * * 1-5", "2026-12-22T10:00:00", "false", "false", "true"),
        ]
        for cron, at, allowed, late, tw_session in cases:
            with self.subTest(cron=cron, at=at):
                values, _ = self._run_guard(cron, at)
                self.assertEqual((values["allowed"], values["late"], values["tw_session"]),
                                 (allowed, late, tw_session))

    def test_late_primary_shift_is_benign_in_watchdog(self):
        _, stdout = self._run_guard("30 9 * * 1-5", "2026-12-22T03:16:00")
        run = {"databaseId": 1, "createdAt": "2026-12-21T19:16:00Z",
               "status": "completed", "conclusion": "success"}
        item = g.audit_schedule_run(run, "SCHEDULE: 30 9 * * 1-5\n" + stdout)
        self.assertEqual(item["classification"], "CATCHUP_EXECUTED")
        unmarked = g.audit_schedule_run(
            run, "SCHEDULE: 30 9 * * 1-5\n[schedule-guard] allowed=true")
        self.assertEqual(unmarked["classification"], "OUT_OF_WINDOW_EXECUTED")

    def test_audit_push_race_regenerates_and_publishes(self):
        """稽核推送被插隊時要重新生成再推，不得把「沒有新變更」誤判成已發布。"""
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            step = source.read().split("- name: 每日統一稽核（資料合併後", 1)[1].split("\n      - name:", 1)[0]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        # 只替換稽核本身：每次產生不同內容；第一次產生後模擬別人先推了新 commit
        head, rest = script.split("audit() {", 1)
        rest = rest.split("\n}\n", 1)[1]
        stub = ('N=0\naudit() {\n  N=$((N+1))\n'
                '  for f in $FILES; do echo "$N" > "$f"; done\n}\n'
                'git() {\n  if [ "$1" = push ] && [ ! -e ../raced ]; then touch ../raced; '
                '(cd ../other && command git commit -q --allow-empty -m race && command git push -q origin HEAD:main); fi\n'
                '  command git "$@"\n}\n')
        files = ("data/coverage.json data/gaps.json data/reference/official-no-close-daily.json "
                 "data/reference/trade-calendar.json")
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, FILES=files, **{f"GIT_{who}_{key}": "t@example.com"
                       for who in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")})

            def sh(cmd, cwd=tmp):
                done = subprocess.run(["bash", "-e", "-c", cmd], cwd=cwd, env=env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                return done.stdout
            sh("git init -q --bare -b main remote.git; git clone -q remote.git work 2>/dev/null; cd work; "
               "git checkout -q -B main; mkdir -p data/reference; for f in $FILES; do echo 0 > $f; done; "
               "git add .; git commit -qm init; git push -q origin main; cd ..; git clone -q remote.git other")
            out = sh(stub.join([head, rest]), cwd=os.path.join(tmp, "work"))
            self.assertIn("第 1 次", out)
            log = sh("git log --format=%s main", cwd=os.path.join(tmp, "remote.git"))
            self.assertIn("race", log)
            self.assertIn("audit: 統一稽核", log)
            self.assertEqual(sh("git show main:data/gaps.json", cwd=os.path.join(tmp, "remote.git")).strip(), "2")

    def _run_due_gate(self, job, sched, late, tw_session="false", dow="2", not_due=()):
        workflow_path = os.path.join(HERE, "..", ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            section = source.read().split(f"\n  {job}:\n", 1)[1]
        step = section.split("- name: 到期判斷（due-gate）", 1)[1]
        script = textwrap.dedent(step.split("        run: |\n", 1)[1].split("\n      - ", 1)[0])
        values = {"steps.ctx.outputs.sched": sched, "steps.ctx.outputs.mode": "scheduled",
                  "steps.ctx.outputs.dow": dow, "needs.schedule-guard.outputs.late": late,
                  "needs.schedule-guard.outputs.tw_session": tw_session}
        script = re.sub(r"\$\{\{\s*(.*?)\s*\}\}", lambda m: values.get(m.group(1), ""), script)
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "python")
            with open(fake, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\ncase \" $NOT_DUE \" in *\" $3 \"*) exit 1;; esac\nexit 0\n")
            os.chmod(fake, 0o755)
            out = os.path.join(tmp, "env")
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       GITHUB_ENV=out, NOT_DUE=" ".join(not_due))
            done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(out, encoding="utf-8") as f:
                return f.read().strip().split("=", 1)[1].split()

    def test_late_shift_tasks_go_through_due_gate(self):
        tw, us, weekend = "30 9 * * 1-5", "30 22 * * 1-5", "30 10 * * 6,0"
        run = self._run_due_gate
        # 準時：維持原行為，直接執行
        self.assertEqual(run("tw-stock", tw, "false", not_due=["tw-stock-daily"]), ["tw-stock-daily"])
        # 晚到：到期才跑
        self.assertEqual(run("tw-stock", tw, "true"), ["tw-stock-daily"])
        self.assertEqual(run("tw-stock", tw, "true", not_due=["tw-stock-daily"]), [])
        self.assertEqual(run("us-stock", us, "true", not_due=["us-stock-daily"]), [])
        self.assertEqual(run("us-etf", us, "true", not_due=["us-etf-daily"]), ["us-etf-holdings"])
        self.assertEqual(run("global-market", tw, "true"), ["global-indices"])
        self.assertEqual(run("global-market", us, "true"), ["global-history", "global-indices"])
        for late in ("true", "false"):
            self.assertEqual(run("global-market", us, late, not_due=["global-indices"]), ["global-history"])
        # 週末班跨日後仍執行原班任務
        self.assertEqual(run("tw-stock", weekend, "true", dow="7"), ["tw-stock-roe"])
        self.assertEqual(run("tw-etf", weekend, "true", dow="1"), ["tw-etf-meta"])
        # 美股早班在台股盤中晚到：不碰台股 ETF
        self.assertEqual(run("tw-etf", us, "true", tw_session="true"), [])
        self.assertIn("tw-etf-nav", run("tw-etf", us, "true", tw_session="false"))

    def test_monthly_p3_audit_occurs_only_on_month_start_and_accepts_next_day_delay(self):
        tz = ZoneInfo("Asia/Taipei")
        delayed = g.audit_schedule_run(
            {"databaseId": "monthly-delay", "createdAt": "2026-12-02T09:05:00+08:00",
             "status": "completed", "conclusion": "success"},
            "SCHEDULE: 0 1 1 * *\n[schedule-guard] allowed=true")
        self.assertEqual(delayed["classification"], "IN_WINDOW")
        occurrences = g.evaluate_expected_schedules(
            now=dt.datetime(2026, 12, 4, 12, 0, tzinfo=tz),
            audited_runs=[delayed],
            incomplete_runs=[],
            lookback_days=4,
            audit_start_at=dt.datetime(2026, 1, 1, tzinfo=tz),
        )
        monthly = [item for item in occurrences if item.get("schedule") == "0 1 1 * *"]
        self.assertEqual(len(monthly), 1)
        self.assertEqual(monthly[0]["classification"], "DELAYED")

    def test_blocked_schedule_guard_fails_workflow_instead_of_green_skipped_run(self):
        workflow_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                     ".github", "workflows", "daily-update.yml")
        with open(workflow_path, encoding="utf-8") as source:
            workflow = source.read()
        guard = workflow.split("schedule-guard:", 1)[1].split("\n  # ═", 1)[0]
        self.assertIn('if not allowed:', guard)
        self.assertIn('raise SystemExit(1)', guard,
                      "BLOCKED schedule 必須讓 daily-update Run 失敗，交由 workflow_run 通知")
        self.assertIn('outputs:', guard,
                      "Guard 必須先輸出 allowed/reason，保留後續診斷證據")
        self.assertIn("needs.schedule-guard.outputs.allowed == 'true'", workflow,
                      "資料 Jobs 仍須受 Guard 保護，禁止錯時執行")
        retry_job = workflow.split("retry-or-report:", 1)[1]
        self.assertIn("if: always() && needs.schedule-guard.outputs.allowed == 'true' && github.event.schedule != '15 11 * * 1-5'", retry_job,
                      "Guard BLOCKED 不得進入自動重試，避免跨班次觸發資料更新")

    def test_late_incomplete_same_day_run_is_pending_not_missing(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 15, 8, 20, tzinfo=tz)
        incomplete = [{"databaseId": 99, "createdAt": "2026-12-15T00:15:00Z",
                       "status": "in_progress", "conclusion": None}]
        rows = g.evaluate_expected_schedules(now, [], incomplete, lookback_days=0)
        row = next(x for x in rows if x["schedule"] == "30 22 * * 1-5")
        self.assertEqual(row["classification"], "PENDING")
        self.assertEqual(row["run_id"], "99")
        self.assertIn("未完成", row["note"])

    def test_schedule_audit_skips_incomplete_and_scopes_repo_and_job_log(self):
        runs = [{"databaseId": 1, "createdAt": "2026-12-15T09:35:00Z",
                 "status": "in_progress", "conclusion": None},
                {"databaseId": 2, "createdAt": "2026-12-15T09:35:00Z",
                 "status": "completed", "conclusion": "success"}]
        listed = subprocess.CompletedProcess([], 0, json.dumps(runs), "")
        jobs = subprocess.CompletedProcess([], 0,
            json.dumps({"jobs": [{"name": "schedule-guard", "databaseId": 99, "status": "completed"}]}), "")
        log = subprocess.CompletedProcess([], 0,
            "SCHEDULE: 30 9 * * 1-5\n[schedule-guard] allowed=true", "")
        with mock.patch.object(g.subprocess, "run", side_effect=[listed, jobs, log]) as mocked:
            result, code = g.run_schedule_audit(
                total_timeout=180,
                now=dt.datetime(2026, 12, 15, 5, 0, tzinfo=dt.timezone(dt.timedelta(hours=8))),
                expected_lookback_days=0)
        self.assertEqual(code, 0, "partial 的 exit code 0 僅代表命令正常結束")
        self.assertEqual(result["exit_code"], 0)
        self.assertFalse(result["ok"], "未完成 Run 被略過時不得顯示完整成功")
        self.assertEqual(result["status"], "partial")
        self.assertIn("未完整覆蓋", result["summary"])
        self.assertIn("不得視為完整成功", result["summary"])
        self.assertEqual(result["runs_seen"], 2)
        self.assertEqual(result["runs_checked"], 1)
        self.assertEqual(result["runs_skipped_incomplete"], 1)
        self.assertFalse(result["coverage_complete"])
        self.assertEqual(result["runs"][0]["classification"], "IN_WINDOW")
        commands = [call.args[0] for call in mocked.call_args_list]
        self.assertTrue(all(cmd[cmd.index("-R") + 1] == g.REPO_SLUG for cmd in commands))
        self.assertIn("--job", commands[2])
        self.assertEqual(commands[2][commands[2].index("--job") + 1], "99")

    def test_schedule_audit_refetches_when_filtered_run_list_is_stale(self):
        """2026-12-24 00:13 實例：--event schedule 清單停在 12-20，誤報之後的班次都未啟動。"""
        old = {"databaseId": 1, "createdAt": "2026-12-20T15:46:29Z", "status": "in_progress"}
        new = {"databaseId": 2, "createdAt": "2026-12-23T02:49:02Z", "status": "in_progress", "event": "schedule"}
        manual = {**new, "databaseId": 3, "event": "workflow_dispatch"}
        lists = [subprocess.CompletedProcess([], 0, json.dumps(rows), "")
                 for rows in ([old], [manual, new, {**old, "event": "schedule"}])]
        now = dt.datetime(2026, 12, 24, 0, 13, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        with mock.patch.object(g.subprocess, "run", side_effect=lists) as mocked, \
                mock.patch.object(g, "fetch_dispatch_runs", return_value=[]):
            result, _ = g.run_schedule_audit(now=now, expected_lookback_days=0)
        self.assertEqual(result["skipped_incomplete_run_ids"], ["2", "1"])
        self.assertNotIn("--event", mocked.call_args_list[1].args[0])
        self.assertFalse(g.run_list_is_stale([new], now))
        self.assertFalse(g.run_list_is_stale([], now))

    def test_schedule_audit_skips_legacy_run_without_guard_only_when_sha_is_ancestor(self):
        runs = [{"databaseId": 10, "createdAt": "2026-12-14T04:08:59Z",
                 "status": "completed", "conclusion": "success",
                 "headSha": "52b58d9bfca98609dd973196c757a710177e9205"}]
        listed = subprocess.CompletedProcess([], 0, json.dumps(runs), "")
        jobs = subprocess.CompletedProcess([], 0, json.dumps({"jobs": [{"name": "tw-stock"}]}), "")
        ancestry = subprocess.CompletedProcess([], 0, "behind" + chr(10), "")
        with mock.patch.object(g.subprocess, "run", side_effect=[listed, jobs, ancestry]) as mocked:
            result, code = g.run_schedule_audit(
                total_timeout=180,
                now=dt.datetime(2026, 12, 15, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=8))),
                expected_lookback_days=0)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "complete")
        self.assertTrue(result["coverage_complete"])
        self.assertEqual(result["runs_skipped_legacy"], 1)
        self.assertEqual(result["skipped_legacy_run_ids"], ["10"])
        self.assertEqual(result["runs_checked"], 0)
        self.assertEqual(result["monitoring_failures"], [])
        compare_cmd = mocked.call_args_list[2].args[0]
        self.assertIn("compare/" + g.SCHEDULE_GUARD_INTRODUCED_SHA + "...52b58d9bfca98609dd973196c757a710177e9205",
                      compare_cmd[2])

    def test_schedule_audit_newer_run_missing_guard_remains_failure(self):
        runs = [{"databaseId": 11, "createdAt": "2026-12-16T07:20:21Z",
                 "status": "completed", "conclusion": "success",
                 "headSha": g.SCHEDULE_GUARD_INTRODUCED_SHA}]
        listed = subprocess.CompletedProcess([], 0, json.dumps(runs), "")
        jobs = subprocess.CompletedProcess([], 0, json.dumps({"jobs": [{"name": "tw-stock"}]}), "")
        ancestry = subprocess.CompletedProcess([], 0, "identical" + chr(10), "")
        with mock.patch.object(g.subprocess, "run", side_effect=[listed, jobs, ancestry]):
            result, code = g.run_schedule_audit(
                total_timeout=180,
                now=dt.datetime(2026, 12, 15, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=8))),
                expected_lookback_days=0)
        self.assertEqual(code, 2)
        self.assertEqual(result["runs_skipped_legacy"], 0)
        self.assertTrue(any("新版 Run 缺少 schedule-guard Job" in x
                            for x in result["monitoring_failures"]))

    def test_schedule_audit_fails_closed_when_legacy_ancestry_cannot_be_verified(self):
        runs = [{"databaseId": 12, "createdAt": "2026-12-14T04:08:59Z",
                 "status": "completed", "conclusion": "success",
                 "headSha": "52b58d9bfca98609dd973196c757a710177e9205"}]
        listed = subprocess.CompletedProcess([], 0, json.dumps(runs), "")
        jobs = subprocess.CompletedProcess([], 0, json.dumps({"jobs": []}), "")
        failed = subprocess.CompletedProcess([], 1, "", "API unavailable")
        with mock.patch.object(g.subprocess, "run", side_effect=[listed, jobs, failed]):
            result, code = g.run_schedule_audit(
                total_timeout=180,
                now=dt.datetime(2026, 12, 15, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=8))),
                expected_lookback_days=0)
        self.assertEqual(code, 2)
        self.assertEqual(result["runs_skipped_legacy"], 0)
        self.assertTrue(any("無法驗證 Guard 上線版本 ancestry" in x
                            for x in result["monitoring_failures"]))

    def test_schedule_audit_total_timeout_is_reported_once(self):
        with mock.patch.object(g.time, "monotonic", side_effect=[0, 2, 2]):
            result, code = g.run_schedule_audit(total_timeout=1)
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["monitoring_failures"]), 1)
        self.assertIn("整體時間預算 1 秒已耗盡", result["monitoring_failures"][0])
        self.assertFalse(result["coverage_complete"])

    def test_missing_schedule_is_monitoring_failure(self):
        run = {"databaseId": 2, "createdAt": "2026-12-15T09:35:00Z",
               "status": "completed", "conclusion": "success"}
        self.assertEqual(g.audit_schedule_run(run, "")["classification"], "MONITORING_FAILURE")

    def test_unknown_schedule_is_monitoring_failure(self):
        run = {"databaseId": 3, "createdAt": "2026-12-15T09:35:00Z",
               "status": "completed", "conclusion": "success"}
        self.assertEqual(g.audit_schedule_run(run, "SCHEDULE: 1 2 * * *")["classification"],
                         "MONITORING_FAILURE")

    def test_api_failure_is_not_missed_run(self):
        failed = subprocess.CompletedProcess([], 1, "", "authentication failed")
        with mock.patch.object(g.subprocess, "run", return_value=failed):
            result, code = g.run_schedule_audit()
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertIn("查詢失敗", result["monitoring_failures"][0])
        self.assertNotIn("missed", result["scope"])

    def test_guard_job_log_download_failure_is_monitoring_failure(self):
        listed = subprocess.CompletedProcess([], 0,
            '[{"databaseId":1,"createdAt":"2026-12-15T09:35:00Z","status":"completed"}]', "")
        jobs = subprocess.CompletedProcess([], 0,
            '{"jobs":[{"name":"schedule-guard","databaseId":99,"status":"completed"}]}', "")
        bad = subprocess.CompletedProcess([], 1, "", "log unavailable")
        with mock.patch.object(g.subprocess, "run", side_effect=[listed, jobs, bad]):
            result, code = g.run_schedule_audit(now=dt.datetime(2026, 12, 15, 12, tzinfo=dt.timezone.utc))
        self.assertEqual(code, 2)
        self.assertEqual(result["runs_checked"], 0)
        self.assertTrue(any("schedule-guard log 下載失敗" in x for x in result["monitoring_failures"]))


    def test_expected_schedule_audit_excludes_slots_before_guard_rollout(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 17, 23, 30, tzinfo=tz)
        rows = g.evaluate_expected_schedules(now, [], lookback_days=3,
                                            audit_start_at=g.SCHEDULE_AUDIT_START_AT)
        slots = {(x["schedule"], x["expected_at"][:10]) for x in rows}
        self.assertNotIn(("30 22 * * 1-5", "2026-12-16"), slots)
        self.assertNotIn(("30 9 * * 1-5", "2026-12-15"), slots)
        self.assertIn(("30 9 * * 1-5", "2026-12-16"), slots)
        first = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                     and x["expected_at"].startswith("2026-12-16"))
        self.assertEqual(first["classification"], "MISSING")

    def test_expected_schedule_missing_only_after_grace(self):
        """GitHub 延遲數小時屬常態：12 小時內為 PENDING，之後才是 MISSING。"""
        tz = dt.timezone(dt.timedelta(hours=8))
        for now, expected in ((dt.datetime(2026, 12, 15, 20, 0, tzinfo=tz), "PENDING"),
                              (dt.datetime(2026, 12, 16, 5, 29, tzinfo=tz), "PENDING"),
                              (dt.datetime(2026, 12, 16, 5, 30, tzinfo=tz), "MISSING")):
            rows = g.evaluate_expected_schedules(now, [])
            target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                          and x["expected_at"].startswith("2026-12-15"))
            self.assertEqual(target["classification"], expected, now)

    def test_failed_run_alerts_until_later_catchup_succeeds(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 23, 12, 0, tzinfo=tz)

        def run(schedule, created, conclusion, kind, allowed=True):
            return {"schedule": schedule, "created_at": created, "run_id": created,
                    "classification": kind, "guard_allowed": allowed, "run_conclusion": conclusion}

        def classify(runs):
            rows = g.evaluate_expected_schedules(now, runs, lookback_days=2)
            return {(x["schedule"], x["expected_at"][:10]): x["classification"] for x in rows}

        failed = [run("30 9 * * 1-5", "2026-12-22T17:40:00+08:00", "failure", "IN_WINDOW"),
                  run("0 13 * * *", "2026-12-23T02:00:00+08:00", "failure", "OUT_OF_WINDOW_EXECUTED")]
        got = classify(failed)
        self.assertEqual(got[("30 9 * * 1-5", "2026-12-22")], "RUN_FAILED", "準時啟動但失敗也必須告警")
        self.assertEqual(got[("0 13 * * *", "2026-12-22")], "RUN_FAILED")

        # 晚到主班成功不代表所有資料都已重新檢查
        got = classify(failed + [run("30 22 * * 1-5", "2026-12-23T09:00:00+08:00", "success", "CATCHUP_EXECUTED")])
        self.assertEqual(got[("0 13 * * *", "2026-12-22")], "RUN_FAILED")

        # 被 Guard 擋下的補跑沒有更新資料
        got = classify(failed + [run("0 15 * * 1-5", "2026-12-23T10:00:00+08:00", "success", "DELAYED_NOOP", False)])
        self.assertEqual(got[("0 13 * * *", "2026-12-22")], "RUN_FAILED")

        got = classify(failed + [run("0 15 * * 1-5", "2026-12-23T04:00:00+08:00", "success", "CATCHUP_EXECUTED")])
        self.assertEqual(got[("30 9 * * 1-5", "2026-12-22")], "RECOVERED")
        self.assertEqual(got[("0 13 * * *", "2026-12-22")], "RECOVERED")

    def _slot_and_run(self, failed_jobs, run_id="1", created="2026-12-22T19:48:00Z"):
        slot = {"schedule": "0 13 * * *", "expected_at": "2026-12-22T21:00:00+08:00",
                "run_id": run_id, "classification": "RUN_FAILED", "note": ""}
        jobs = [{"name": n, "conclusion": "failure", "failed_steps": ["推送"]} for n in failed_jobs]
        return slot, {"run_id": run_id, "created_at": created, "jobs": jobs}

    def test_failed_jobs_recovered_by_any_later_success(self):
        """實例 2026-12-22：21:00 班只有台股失敗，之後的補跑班或手動補跑成功即已補救。"""
        ok = lambda name, at: {"run_id": at, "created_at": at, "jobs": [{"name": name, "conclusion": "success"}]}

        def classify(failed, *later):
            slot, run = self._slot_and_run(failed)
            return g.apply_job_recovery([slot], [run, *later])[0]["classification"]

        self.assertEqual(classify(["tw-stock"]), "RUN_FAILED")
        self.assertEqual(classify(["tw-stock"], ok("tw-stock", "2026-12-23T00:20:00Z")), "RECOVERED")
        self.assertEqual(classify(["tw-stock"], ok("tw-stock", "2026-12-22T10:00:00Z")), "RUN_FAILED", "較早的成功不算補救")
        self.assertEqual(classify(["tw-stock"], ok("us-stock", "2026-12-23T00:20:00Z")), "RUN_FAILED", "其他資料成功不算補救")
        self.assertEqual(classify(["tw-stock", "us-etf"], ok("tw-stock", "2026-12-23T00:20:00Z")), "RUN_FAILED")
        self.assertEqual(classify(["tw-stock", "us-etf"], ok("tw-stock", "2026-12-23T00:20:00Z"),
                                  ok("us-etf", "2026-12-23T01:00:00Z")), "RECOVERED")
        self.assertEqual(classify(["p3-untreaded-audit"]), "AUX_JOB_FAILED")
        self.assertEqual(classify(["follow-up"]), "AUX_JOB_FAILED")
        self.assertEqual(classify(["schedule-guard"]), "RUN_FAILED", "Guard 失敗代表整班沒更新")
        self.assertEqual(classify([]), "RUN_FAILED", "沒有工作明細時維持告警")

    def test_dispatch_dry_run_is_not_recovery(self):
        def job(*steps):
            return {"name": "tw-stock", "conclusion": "success",
                    "steps": [{"name": n, "conclusion": c} for n, c in steps]}

        def fetch(j):
            def run_gh(cmd, timeout):
                body = ([{"databaseId": 5, "createdAt": "2026-12-23T00:20:00Z", "status": "completed"}]
                        if cmd[2] == "list" else {"jobs": [j]})
                return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
            return g.fetch_dispatch_runs(run_gh)[0]["jobs"]

        self.assertEqual(fetch(job(("QA 閘門（提交前）", "success"), ("推送", "skipped"))), [])
        self.assertEqual(len(fetch(job(("QA 閘門（提交前）", "success"), ("推送", "success")))), 1)
        self.assertEqual(len(fetch(job(("QA 閘門（提交前）", "skipped"), ("推送", "skipped")))), 1, "資料未到期＝已是最新")
        self.assertEqual(g.fetch_dispatch_runs(lambda c, t: subprocess.CompletedProcess(c, 1, "", "err")), [])

    def _due_with_us_meta(self, task, meta, now, state=None):
        path = os.path.join(HERE, "..", "scripts", "update_state.py")
        spec = importlib.util.spec_from_file_location("update_state_us_due_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "data", "us"))
            for name in ("us-stocks.json", "us-etfs.json"):
                with open(os.path.join(tmp, "data", "us", name), "w", encoding="utf-8") as f:
                    json.dump({"meta": meta}, f)
            with mock.patch.object(mod, "ROOT", tmp), mock.patch.object(mod, "_now", lambda: now):
                return mod.check_due(task, state or {})[0]

    def test_us_due_uses_session_date_not_fetch_date(self):
        """實例：12/18 台北早上抓到 12/17 收盤，12/20 補跑卻判定 12/18 已更新而略過。"""
        tz = dt.timezone(dt.timedelta(hours=8))
        sunday = dt.datetime(2026, 12, 20, 1, 27, tzinfo=tz)
        for task in ("us-stock-daily", "us-etf-daily"):
            with self.subTest(task=task):
                due = lambda meta, now=sunday: self._due_with_us_meta(task, meta, now)
                self.assertTrue(due({"as_of": "2026-12-18 01:44:53 UTC"}))
                self.assertFalse(due({"as_of": "2026-12-19 01:44:53 UTC"}))
                stamp = "2026-12-19 01:44:53 UTC"
                self.assertTrue(due({"as_of": stamp, "trade_date": "2026-12-17", "finalized": True}))
                self.assertFalse(due({"as_of": stamp, "trade_date": "2026-12-18", "finalized": True}))
                self.assertTrue(due({"as_of": stamp, "trade_date": "2026-12-18", "finalized": False}))
        state = {"global-history": {"last_success": "2026-12-18T09:42:35+08:00", "status": "succeeded"}}
        self.assertTrue(self._due_with_us_meta("global-history", {}, sunday, state))
        state["global-history"]["last_success"] = "2026-12-19T09:42:35+08:00"
        self.assertFalse(self._due_with_us_meta("global-history", {}, sunday, state))

    def test_expected_schedule_on_time(self):
        now = dt.datetime(2026, 12, 15, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        audited = [{"schedule": "30 9 * * 1-5", "created_at": "2026-12-15T17:35:00+08:00",
                    "run_id": "11", "classification": "IN_WINDOW"}]
        rows = g.evaluate_expected_schedules(now, audited)
        target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                      and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(target["classification"], "ON_TIME")

    def test_expected_schedule_delayed(self):
        now = dt.datetime(2026, 12, 15, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        audited = [{"schedule": "30 9 * * 1-5", "created_at": "2026-12-15T18:15:00+08:00",
                    "run_id": "12", "classification": "IN_WINDOW"}]
        rows = g.evaluate_expected_schedules(now, audited)
        target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                      and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(target["classification"], "DELAYED")

    def test_expected_schedule_out_of_window(self):
        now = dt.datetime(2026, 12, 15, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        audited = [{"schedule": "30 9 * * 1-5", "created_at": "2026-12-15T19:10:00+08:00",
                    "run_id": "13", "classification": "DELAYED_NOOP"}]
        rows = g.evaluate_expected_schedules(now, audited)
        target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                      and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(target["classification"], "DELAYED_NOOP")

    def test_delayed_2100_cron_successfully_recovers_us_early_schedule(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 16, 13, 0, tzinfo=tz)
        recovery = {
            "schedule": "0 13 * * *",
            "created_at": "2026-12-16T05:32:00+08:00",
            "run_id": "delayed-2100",
            "classification": "OUT_OF_WINDOW_EXECUTED",
            "guard_allowed": True,
            "run_conclusion": "success",
        }
        rows = g.evaluate_expected_schedules(now, [recovery], lookback_days=1)
        prior_2100 = next(x for x in rows if x["schedule"] == "0 13 * * *"
                          and x["expected_at"].startswith("2026-12-15"))
        us_0630 = next(x for x in rows if x["schedule"] == "30 22 * * 1-5"
                       and x["expected_at"].startswith("2026-12-16"))
        self.assertEqual(prior_2100["classification"], "RECOVERY_EXECUTED")
        self.assertEqual(us_0630["classification"], "RECOVERED_BY_2100_CRON")
        self.assertEqual(us_0630["run_id"], "delayed-2100")

    def test_delayed_2100_cron_blocked_does_not_recover_us_early_schedule(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 16, 19, 0, tzinfo=tz)
        blocked = {
            "schedule": "0 13 * * *",
            "created_at": "2026-12-16T05:32:00+08:00",
            "run_id": "blocked-2100",
            "classification": "DELAYED_NOOP",
            "guard_allowed": False,
            "run_conclusion": "success",
        }
        rows = g.evaluate_expected_schedules(now, [blocked], lookback_days=1)
        us_0630 = next(x for x in rows if x["schedule"] == "30 22 * * 1-5"
                       and x["expected_at"].startswith("2026-12-16"))
        self.assertEqual(us_0630["classification"], "MISSING")

    def test_delayed_2100_cron_failed_workflow_does_not_recover_us_early_schedule(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 16, 19, 0, tzinfo=tz)
        failed = {
            "schedule": "0 13 * * *",
            "created_at": "2026-12-16T05:32:00+08:00",
            "run_id": "failed-2100",
            "classification": "OUT_OF_WINDOW_EXECUTED",
            "guard_allowed": True,
            "run_conclusion": "failure",
        }
        rows = g.evaluate_expected_schedules(now, [failed], lookback_days=1)
        us_0630 = next(x for x in rows if x["schedule"] == "30 22 * * 1-5"
                       and x["expected_at"].startswith("2026-12-16"))
        self.assertEqual(us_0630["classification"], "MISSING")

    def test_expected_schedule_does_not_claim_next_day_run(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 17, 10, 0, tzinfo=tz)
        audited = [{
            "schedule": "30 9 * * 1-5",
            "created_at": "2026-12-15T19:53:05+08:00",
            "run_id": "late-next-day",
            "classification": "DELAYED_NOOP",
        }]
        rows = g.evaluate_expected_schedules(now, audited, lookback_days=3)
        dec14 = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                     and x["expected_at"].startswith("2026-12-14"))
        dec15 = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                     and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(dec14["classification"], "MISSING")
        self.assertEqual(dec15["classification"], "DELAYED_NOOP")
        self.assertEqual(dec15["run_id"], "late-next-day")

    def test_expected_schedule_does_not_claim_run_before_next_occurrence(self):
        tz = dt.timezone(dt.timedelta(hours=8))
        now = dt.datetime(2026, 12, 17, 10, 0, tzinfo=tz)
        audited = [{
            "schedule": "30 9 * * 1-5",
            "created_at": "2026-12-15T14:53:05+08:00",
            "run_id": "early",
            "classification": "DELAYED_NOOP",
        }]
        rows = g.evaluate_expected_schedules(now, audited, lookback_days=3)
        dec16 = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                     and x["expected_at"].startswith("2026-12-16"))
        self.assertEqual(dec16["classification"], "MISSING")

    def test_incomplete_run_is_pending_not_missing(self):
        now = dt.datetime(2026, 12, 15, 20, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        incomplete = [{"databaseId": 14, "createdAt": "2026-12-15T17:40:00+08:00",
                       "status": "in_progress"}]
        rows = g.evaluate_expected_schedules(now, [], incomplete)
        target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                      and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(target["classification"], "PENDING")

    def test_future_schedule_is_pending(self):
        now = dt.datetime(2026, 12, 15, 18, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        rows = g.evaluate_expected_schedules(now, [])
        target = next(x for x in rows if x["schedule"] == "30 9 * * 1-5"
                      and x["expected_at"].startswith("2026-12-15"))
        self.assertEqual(target["classification"], "PENDING")



    def test_guard_audit_uses_historical_run_window_not_current_policy(self):
        run = {"databaseId": 49961706368,
               "createdAt": "2026-12-17T02:43:48Z",
               "status": "completed", "conclusion": "success"}
        log = (
            'SCHEDULE: 30 22 * * 1-5\n'
            '[schedule-guard] allowed=false reason=now=2026-12-17 10:43:52 CST, '
            'dow=4, schedule=30 22 * * 1-5, window=0390-0480'
        )
        item = g.audit_schedule_run(run, log)
        self.assertEqual(item["classification"], "DELAYED_NOOP")
        self.assertFalse(item["in_allowed_window"])
        self.assertEqual(item["guard_window"], "0390-0480")
        self.assertEqual(item["guard_evaluated_at"], "2026-12-17T10:43:52+08:00")

    def test_guard_audit_accepts_run_under_expanded_historical_window(self):
        run = {"databaseId": 2, "createdAt": "2026-12-17T02:43:48Z",
               "status": "completed", "conclusion": "success"}
        log = (
            'SCHEDULE: 30 22 * * 1-5\n'
            '[schedule-guard] allowed=true reason=now=2026-12-17 10:43:52 CST, '
            'dow=4, schedule=30 22 * * 1-5, window=0390-0720'
        )
        item = g.audit_schedule_run(run, log)
        self.assertEqual(item["classification"], "IN_WINDOW")
        self.assertTrue(item["in_allowed_window"])


if __name__ == "__main__":
    unittest.main()

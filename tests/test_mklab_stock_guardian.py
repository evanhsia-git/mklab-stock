#!/usr/bin/env python3
"""Guardian 回歸測試——核心保證：analyse() 與原 check.py 逐項語義一致（原檔 import 對照）。

涵蓋：七不變量對照／workday_gap／分類多清單／Git Guard／Actions Guard／selfheal guard 分支／
fetch_online_snapshot 異常分類／verify_recovery／--json Schema。
"""
import datetime as dt
import importlib.util
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "scripts", "mklab_stock_guardian.py")
ORIG_CHECK = "/root/.hermes/scripts/mklab_staleness_check.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


g = _load("guardian", GUARD)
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
        doc = base_doc()
        doc["stocks"].append({"sym": "XXXX", "source": "NASDAQ", "price_asof": "2026-12-04", "price": 1.0})
        self._parity(doc, healthy_src())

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
        out = g.selfheal(self._snap(), git_st, actions)
        self.assertIn("Git Guard", out["blocked"])
        self.assertFalse(out["pushed"])

    def test_61_gh_fail_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": False, "reason": "gh 查詢失敗", "runs": []}
        out = g.selfheal(self._snap(), git_st, actions)
        self.assertIn("無法確認", out["blocked"])

    def test_62_actions_busy_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": True, "checked": True, "reason": "daily-update 執行中", "runs": ["1"]}
        out = g.selfheal(self._snap(), git_st, actions)
        self.assertIn("衝突", out["blocked"])

    def test_63_sources_unavailable_blocks(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": None, "TPEX": None, "feed": {}, "health": {}}):
            out = g.selfheal(self._snap(), git_st, actions)
        self.assertIn("來源預檢", out["blocked"])

    def test_64_dry_run_lists_steps(self):
        git_st = {"safe": True, "errors": [], "staged": [], "unstaged": [], "untracked": []}
        actions = {"busy": False, "checked": True, "reason": "", "runs": []}
        with mock.patch.object(g, "fetch_source_dates",
                               return_value={"TWSE": "2026-12-04", "TPEX": "2026-12-04",
                                             "feed": {}, "health": {}}):
            out = g.selfheal(self._snap(), git_st, actions, dry_run=True)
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


if __name__ == "__main__":
    unittest.main()

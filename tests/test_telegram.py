#!/usr/bin/env python3
"""telegram 通知測試（合併自 test_telegram_notify 與 test_telegram_report）。

- 通知模組（telegram_notify v1.0）：全部使用 mock，絕不呼叫真實 Telegram API。
- 報告分派（telegram_report v1.1）：分派規則契約與資料誠信，mock API。

執行：python3 -m unittest tests.test_telegram -v
"""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import telegram_notify as tn  # noqa: E402
from scripts import telegram_report as tr  # noqa: E402
from scripts import watchdog_telegram as wt  # noqa: E402


def make_response(status: int, body: bytes | dict):
    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")
    return status, body


def urlopen_mock_factory(responses, calls=None):
    """產生依序回傳 responses 的 urlopen 替身。calls 若給定則記錄每次呼叫。"""
    seq = list(responses)

    def _fake(token, chat_id, text, timeout):
        if calls is not None:
            calls.append({"text": text, "token": token, "chat_id": chat_id})
        if not seq:
            raise AssertionError("urlopen 被呼叫超過預期次數")
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body = item
        if status >= 400:
            # HTTPError 的 fp 必須是 file-like（真實 urllib 行為），bytes 無 close()
            raise urllib.error.HTTPError("https://api.telegram.org/bot***/sendMessage",
                                         status, "mock", {}, io.BytesIO(body))
        return status, body

    return _fake


def cfg(**kw):
    base = dict(token="1234567:TESTTOKEN", chat_id="8730017948", enabled=True, dry_run=False)
    base.update(kw)
    return tn.Config(**base)


OK_BODY = {"ok": True, "result": {"message_id": 42}}


class 配置與跳過(unittest.TestCase):
    def test_01_正常發送(self):
        calls = []
        r = tn.send("🧪 測試", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, OK_BODY)], calls))
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(r.message_id, 42)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["chat_id"], "8730017948")

    def test_02_缺BOT_TOKEN(self):
        r = tn.send("訊息", config=cfg(token=None))
        self.assertEqual(r.status, tn.SKIPPED)
        self.assertIn("TELEGRAM_BOT_TOKEN", r.detail)

    def test_03_缺CHAT_ID(self):
        r = tn.send("訊息", config=cfg(chat_id=None))
        self.assertEqual(r.status, tn.SKIPPED)
        self.assertIn("TELEGRAM_CHAT_ID", r.detail)

    def test_04_通知功能停用(self):
        r = tn.send("訊息", config=cfg(enabled=False),
                    urlopen_fn=urlopen_mock_factory([AssertionError("不應呼叫")]))
        self.assertEqual(r.status, tn.SKIPPED)

    def test_05_ENABLED以環境變數讀取(self):
        env = {"TELEGRAM_ENABLED": "false", "TELEGRAM_BOT_TOKEN": "1:t", "TELEGRAM_CHAT_ID": "2"}
        self.assertFalse(tn.load_config(env).enabled)
        env2 = {"TELEGRAM_ENABLED": "true", "TELEGRAM_BOT_TOKEN": "1:t", "TELEGRAM_CHAT_ID": "2"}
        self.assertTrue(tn.load_config(env2).enabled)
        env3 = {}  # 未設定＝啟用
        self.assertTrue(tn.load_config(env3).enabled)

    def test_06_空白訊息(self):
        r = tn.send("   \n  ", config=cfg())
        self.assertEqual(r.status, tn.SKIPPED)

    def test_07_Fork未設定Secrets全部安全跳過(self):
        r = tn.send("訊息", config=tn.Config(token=None, chat_id=None, enabled=True, dry_run=False))
        self.assertEqual(r.status, tn.SKIPPED)


class 永久性錯誤(unittest.TestCase):
    def test_08_HTTP400(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(400, {"ok": False, "description": "chat not found"})], calls))
        self.assertEqual(r.status, tn.FAILED)
        self.assertEqual(len(calls), 1, "400 不得重試")

    def test_09_HTTP401_token無效(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(401, {"ok": False, "description": "Unauthorized"})], calls))
        self.assertEqual(r.status, tn.FAILED)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("TESTTOKEN", r.detail, "detail 不得含 token")

    def test_10_HTTP403_被禁(self):
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(403, {"ok": False, "description": "bot was blocked"})]))
        self.assertEqual(r.status, tn.FAILED)


class 暫時性錯誤與重試(unittest.TestCase):
    def test_11_HTTP429_retry_after後成功(self):
        calls = []
        sleeps = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([
                        make_response(429, {"ok": False, "parameters": {"retry_after": 2}}),
                        make_response(200, OK_BODY)], calls),
                    sleep_fn=sleeps.append)
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [2], "429 應等待 retry_after")

    def test_12_HTTP429_持續限流至上限(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(429, {"ok": False})] * 5, calls),
                    sleep_fn=lambda s: None)
        self.assertEqual(r.status, tn.FAILED)
        self.assertEqual(len(calls), tn.MAX_ATTEMPTS, "重試不得超過上限")

    def test_13_HTTP500暫時錯誤後成功(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([
                        make_response(500, {"ok": False}),
                        make_response(200, OK_BODY)], calls),
                    sleep_fn=lambda s: None)
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(len(calls), 2)

    def test_14_HTTP502_503(self):
        for status in (502, 503):
            calls = []
            r = tn.send("訊息", config=cfg(),
                        urlopen_fn=urlopen_mock_factory([make_response(status, {"ok": False})] * 4, calls),
                        sleep_fn=lambda s: None)
            self.assertEqual(r.status, tn.FAILED, f"HTTP {status}")
            self.assertEqual(len(calls), tn.MAX_ATTEMPTS)

    def test_15_網路timeout重試(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([
                        urllib.error.URLError("timed out"),
                        make_response(200, OK_BODY)], calls),
                    sleep_fn=lambda s: None)
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(len(calls), 2)

    def test_16_DNS解析失敗(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([urllib.error.URLError("Name or service not known")] * 4, calls),
                    sleep_fn=lambda s: None)
        self.assertEqual(r.status, tn.FAILED)
        self.assertEqual(len(calls), tn.MAX_ATTEMPTS)

    def test_17_重試等待時間上限(self):
        # retry_after 陣狂值（如 3600）必須被 cap 到 30 秒內
        sleeps = []
        tn.send("訊息", config=cfg(),
                urlopen_fn=urlopen_mock_factory([make_response(429, {"ok": False, "parameters": {"retry_after": 3600}}),
                                                 make_response(200, OK_BODY)]),
                sleep_fn=sleeps.append)
        self.assertLessEqual(sleeps[0], 30)

    def test_18_重複通知限制_不得宣稱去重(self):
        # timeout 後重試可能造成 Telegram 端重複——規格明文不宣稱去重
        self.assertNotIn("去重", tn.send.__doc__ or "去重")
        doc = (tn.__doc__ or "") + (tn.send.__doc__ or "")
        self.assertIn("不做去重", doc)


class 回應驗證(unittest.TestCase):
    def test_19_JSON回應格式錯誤(self):
        calls = []
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, b"<html>not json</html>")], calls))
        self.assertEqual(r.status, tn.FAILED)
        self.assertEqual(len(calls), 1, "2xx 但回應異常：不得重試（避免重複發送）")

    def test_20_HTTP200但ok_false(self):
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, {"ok": False, "description": "X"})]))
        self.assertEqual(r.status, tn.FAILED)

    def test_21_回應缺message_id(self):
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, {"ok": True, "result": {}})]))
        self.assertEqual(r.status, tn.FAILED)


class 訊息內容(unittest.TestCase):
    def test_22_超長訊息分段(self):
        calls = []
        text = "台股快訊\n" + "x" * 100 + "\n" * 60  # 多行且 >4096
        text = "\n".join(f"第{i}行 資料數據內容測試用" for i in range(500))  # >4096 字元
        r = tn.send(text, config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, OK_BODY)] * 10, calls))
        self.assertEqual(r.status, tn.SENT)
        self.assertGreater(r.segments, 1, "超長訊息必須分段")
        for c in calls:
            self.assertLessEqual(len(c["text"]), tn.MAX_LEN)

    def test_23_單行超長硬切(self):
        segs = tn._split_message("A" * 10000)
        self.assertGreater(len(segs), 1)
        self.assertTrue(all(len(s) <= tn.MAX_LEN for s in segs))

    def test_24_中文與Emoji(self):
        calls = []
        r = tn.send("🧪 台股收盤 2330 收 2230.0 ▲＋1.2% ◕‿◕\n第二行：数据", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, OK_BODY)], calls))
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(calls[0]["text"], "🧪 台股收盤 2330 收 2230.0 ▲＋1.2% ◕‿◕\n第二行：数据")

    def test_25_特殊字元純文字不解析(self):
        calls = []
        text = "<b>粗體</b> & \"引號\" '單引號' _底線_ *星號* [連結](url)"
        r = tn.send(text, config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(200, OK_BODY)], calls))
        self.assertEqual(r.status, tn.SENT)
        self.assertEqual(calls[0]["text"], text, "純文字模式不得改寫特殊字元")


class DryRun與安全(unittest.TestCase):
    def test_26_DryRun不發送(self):
        calls = []
        r = tn.send("🧪 測試", config=cfg(dry_run=True),
                    urlopen_fn=urlopen_mock_factory([AssertionError("dry-run 不應呼叫")], calls))
        self.assertEqual(r.status, tn.SENT)
        self.assertIn("dry-run", r.detail)
        self.assertEqual(len(calls), 0)

    def test_27_敏感資訊遮蔽_token(self):
        masked = tn.mask_secret("呼叫 https://api.telegram.org/bot1234567890:ABCdefGHIjklMNOpqrsTUVwxyz/sendMessage 失敗")
        self.assertNotIn("ABCdefGHIjklMNOpqrsTUVwxyz", masked)
        self.assertIn("***", masked)

    def test_28_敏感資訊遮蔽_chat_id(self):
        masked = tn.mask_secret("chat_id=8730017948 無效")
        self.assertNotIn("8730017948", masked)

    def test_29_錯誤detail不含token(self):
        r = tn.send("訊息", config=cfg(),
                    urlopen_fn=urlopen_mock_factory([make_response(500, {"ok": False})] * 4),
                    sleep_fn=lambda s: None)
        self.assertNotIn("TESTTOKEN", r.detail)

    def test_30_失敗不影響主流程_CLI預設exit0(self):
        # CLI：FAILED 且未加 --strict → exit 0
        with mock.patch("sys.stdin") as fake_stdin, \
             mock.patch("scripts.telegram_notify.send",
                        return_value=tn.Result(tn.FAILED, "x")):
            fake_stdin.read.return_value = "訊息"
            self.assertEqual(tn.main([]), 0)


class 狀態區分(unittest.TestCase):
    def test_31_SENT_SKIPPED_FAILED三種結果(self):
        self.assertEqual({tn.SENT, tn.SKIPPED, tn.FAILED}, {"SENT", "SKIPPED", "FAILED"})
        ok = tn.send("訊息", config=cfg(),
                     urlopen_fn=urlopen_mock_factory([make_response(200, OK_BODY)]))
        self.assertEqual(ok.status, tn.SENT)
        skip = tn.send("訊息", config=cfg(token=None))
        self.assertEqual(skip.status, tn.SKIPPED)
        fail = tn.send("訊息", config=cfg(),
                       urlopen_fn=urlopen_mock_factory([make_response(400, {"ok": False})]))
        self.assertEqual(fail.status, tn.FAILED)

    def test_32_workflow_CANCELLED與SKIPPED不是PASS(self):
        # 規格：不得把 SKIPPED/CANCELLED/UNKNOWN 當 PASS——呼叫端必須檢查 status 字串
        for bad in (tn.SKIPPED, tn.FAILED):
            self.assertNotEqual(bad, tn.SENT)


RUN = {"id": 1, "name": "daily-update", "conclusion": "success", "head_sha": "a" * 8,
       "html_url": "u", "run_started_at": "2026-11-25T09:00:00Z",
       "updated_at": "2026-11-25T09:01:00Z"}


def jobs_payload(name="daily", conclusion="success"):
    return {"jobs": [{"name": name, "conclusion": conclusion}]}


class 分派規則(unittest.TestCase):
    def setUp(self):
        self.token = "github_pat_test"

    def test_01_daily_failure告警(self):
        with mock.patch.object(tr, "_get", return_value=jobs_payload("daily", "failure")), \
                mock.patch.object(tr.time, "sleep"):  # 不實際等待自動重試的寬限秒數
            notify, msg = tr.decide_and_build("daily-update", "failure", dict(RUN), self.token)
        self.assertTrue(notify)
        self.assertIn("每日更新失敗", msg)

    def test_02_daily_update成功改由夜間健康巡檢統一報告(self):
        with mock.patch.object(tr, "_get", side_effect=AssertionError("非 schedule success 不應查 jobs")):
            notify, msg = tr.decide_and_build("daily-update", "success", dict(RUN), self.token)
        self.assertFalse(notify)
        self.assertEqual(msg, "")

    def test_02a_schedule成功但資料群組全skipped必須告警(self):
        payload = {"jobs": [
            {"name": name, "conclusion": "skipped"}
            for name in ("tw-stock", "tw-etf", "us-stock", "us-etf", "global-market")
        ] + [{"name": "schedule-guard", "conclusion": "success"}]}
        with mock.patch.object(tr, "_get", return_value=payload):
            notify, msg = tr.decide_and_build("daily-update", "success",
                                               dict(RUN, event="schedule"), self.token)
        self.assertTrue(notify)
        self.assertIn("五類資料都沒有更新", msg)
        self.assertIn("班次時段檢查：成功", msg)
        self.assertIn("台股個股：未執行", msg)
        self.assertIn("不會觸發補抓", msg)

    def test_02c_schedule_jobs證據不完整應分類為未知(self):
        payload = {"jobs": [
            {"name": "tw-stock", "conclusion": "skipped"},
            {"name": "schedule-guard", "conclusion": "success"},
        ]}
        with mock.patch.object(tr, "_get", return_value=payload):
            notify, msg = tr.decide_and_build("daily-update", "success",
                                               dict(RUN, event="schedule"), self.token)
        self.assertTrue(notify)
        self.assertIn("無法確認資料是否更新", msg)
        self.assertIn("美股個股：查不到結果", msg)

    def test_02b_schedule有資料群組成功則維持靜默(self):
        payload = {"jobs": [
            {"name": "tw-stock", "conclusion": "success"},
            {"name": "tw-etf", "conclusion": "skipped"},
        ]}
        with mock.patch.object(tr, "_get", return_value=payload):
            notify, msg = tr.decide_and_build("daily-update", "success",
                                               dict(RUN, event="schedule"), self.token)
        self.assertFalse(notify)
        self.assertEqual(msg, "")

    def test_02b_獨立health_check發送每日報告(self):
        with mock.patch.object(tr, "build_daily_report", return_value="每日系統健康報告"):
            notify, msg = tr.decide_and_build("health-check", "success", dict(RUN), self.token)
        self.assertTrue(notify)
        self.assertIn("每日系統健康報告", msg)

    def test_03_其他班次run靜默(self):
        # 手動執行其他群組時，其餘資料群組可能全部 skipped；
        # retry-or-report 成功不代表有資料更新，不應發每日更新報告。
        payload = {"jobs": [
            {"name": name, "conclusion": "skipped"}
            for name in ("tw-stock", "tw-etf", "us-stock", "us-etf", "global-market")
        ] + [{"name": "retry-or-report", "conclusion": "success"}]}
        with mock.patch.object(tr, "_get", return_value=payload):
            notify, _ = tr.decide_and_build("daily-update", "success", dict(RUN), self.token)
        self.assertFalse(notify)

    def test_04_qa_gate_failure缺少artifact降級為P1執行故障(self):
        with mock.patch.object(tr, "_get", return_value={"artifacts": []}), \
             mock.patch.object(tr.time, "sleep"):
            notify, msg = tr.decide_and_build("qa-gate", "failure", dict(RUN), self.token)
        self.assertTrue(notify)
        self.assertIn("正式版本的檢查沒有跑完", msg)
        self.assertIn("找不到報告檔", msg)
        self.assertNotIn("沒有通過", msg)
        self.assertIn("網站停在上一個通過檢查的版本", msg)

    def test_04a_程式測試失敗寫出測試名稱與PR(self):
        log = "\n".join("2026-12-23T04:28:00.0000000Z " + line for line in (
            "PASS        1.0s  tests/test_a.py",
            "FAIL       12.7s  tests/test_js.js  — exit=1 FAIL loadKline：可重試 :: 220 應接近 10",
            "--- 子程序輸出尾段（最多 80 行）---",
            "FAIL loadKline：可重試 :: 220 應接近 10",
            "合計 11 項，PASS 10，FAIL 1",
            "FAIL        2.0s  tests/test_b.py  — exit=1 Traceback (most recent call last):",
            "ERROR: test_x (__main__.T.test_x)",
            "TIMEOUT   600.0s  tests/test_c.py  — 超過 600 秒",
            "PASS       44.7s  tests/test_d.py",
            "檔案層級合計 5 檔：檔案 PASS 2  FAIL 2  SKIP 0  TIMEOUT 1"))
        jobs = {"jobs": [{"id": 9, "steps": [
            {"name": "Quality Gate", "conclusion": "success"},
            {"name": "全部測試（tests/run_all.py）", "conclusion": "failure"}]}]}
        run = dict(RUN, event="pull_request", title="回測頁支援美股", pr_number="299")
        with mock.patch.object(tr, "_get", return_value=jobs), \
             mock.patch.object(tr, "_fetch_qa_report", return_value=({"checks": [], "allow_deploy": True}, "")), \
             mock.patch.object(tr, "_download", return_value=log.encode()):
            _, msg = tr.decide_and_build("qa-gate", "failure", run, self.token)
        self.assertIn("PR 的程式測試沒有通過\n修改中的 PR 299：回測頁支援美股\n", msg)
        self.assertIn("正式網站和資料不受影響", msg)
        self.assertIn("• test_js.js\n  - loadKline：可重試（220 應接近 10）\n"
                      "• test_b.py\n  - test_x\n• test_c.py\n  - 執行太久，沒有跑完\n", msg)
        self.assertNotIn("0 項錯誤", msg)

    def test_04b_正式版本資料檢查失敗列出項目(self):
        report = {"allow_deploy": False, "checks": [{"status": "ERROR", "name": "股票代號唯一", "detail": "2330 重複"}]}
        with mock.patch.object(tr, "_fetch_qa_report", return_value=(report, "")), \
             mock.patch.object(tr, "_failed_step", return_value=("判定結果", [])):
            _, msg = tr.decide_and_build("qa-gate", "failure", dict(RUN, event="push"), self.token)
        self.assertIn("正式版本的資料檢查沒有通過", msg)
        self.assertIn("• 股票代號唯一\n  2330 重複", msg)

    def test_06a_PR建置失敗不得說成網站部署失敗(self):
        _, msg = tr.decide_and_build("github-pages", "failure", dict(RUN, event="pull_request"), self.token)
        self.assertIn("網站建置測試沒有通過", msg)
        self.assertNotIn("舊版本", msg)

    def test_04c_正式版本檢查沒過與部署失敗分開通知(self):
        def notice(qa, deploy):
            jobs = {"jobs": [
                {"id": 1, "name": "verify / qa-gate", "conclusion": qa, "steps": [
                    {"name": "判定結果", "conclusion": qa}]},
                {"id": 2, "name": "deploy", "conclusion": deploy, "steps": []}]}
            report = {"allow_deploy": False, "checks": [{"status": "ERROR", "name": "股票代號唯一", "detail": "2330 重複"}]}
            with mock.patch.object(tr, "_get", return_value=jobs), \
                 mock.patch.object(tr, "_fetch_qa_report", return_value=(report, "")):
                return tr.decide_and_build("github-pages", "failure", dict(RUN, event="push"), self.token)
        notify, msg = notice("failure", "skipped")
        self.assertTrue(notify)
        self.assertIn("正式版本的資料檢查沒有通過", msg)
        self.assertIn("這個版本不會上線", msg)
        self.assertIn("• 股票代號唯一\n  2330 重複", msg)
        notify, msg = notice("success", "failure")
        self.assertTrue(notify)
        self.assertIn("網站部署失敗", msg)
        self.assertNotIn("檢查沒有通過", msg)

    def test_05_qa_gate_success靜默(self):
        notify, _ = tr.decide_and_build("qa-gate", "success", dict(RUN), self.token)
        self.assertFalse(notify)

    def test_06_pages_failure告警與success靜默(self):
        with mock.patch.object(tr, "_get", return_value={"jobs": []}):
            n1, m1 = tr.decide_and_build("pages build and deployment", "failure", dict(RUN), self.token)
        self.assertTrue(n1)
        self.assertIn("網站部署失敗", m1)
        n2, _ = tr.decide_and_build("pages build and deployment", "success", dict(RUN), self.token)
        self.assertFalse(n2)

    def test_07_未監聽workflow靜默(self):
        notify, _ = tr.decide_and_build("some-other", "failure", dict(RUN), self.token)
        self.assertFalse(notify)

    def test_08_daily_cancelled不是PASS且仍告警(self):
        # daily-update 的 cancelled 不當 PASS；保留既有重試感知及最終故障告警。
        with mock.patch.object(tr, "_has_pending_retry", return_value=False), \
             mock.patch.object(tr.time, "sleep"), \
             mock.patch.object(tr, "build_failure_summary", return_value="每日更新失敗"):
            notify, msg = tr.decide_and_build("daily-update", "cancelled", dict(RUN), self.token)
        self.assertTrue(notify)
        self.assertIn("每日更新失敗", msg)

    def test_09_qa_cancelled靜默且不讀artifact(self):
        with mock.patch.object(tr, "_get", side_effect=AssertionError("cancelled 不應查 artifact")):
            notify, msg = tr.decide_and_build("qa-gate", "cancelled", dict(RUN), self.token)
        self.assertFalse(notify)
        self.assertEqual(msg, "")

    def test_10_qa_skipped靜默(self):
        notify, msg = tr.decide_and_build("qa-gate", "skipped", dict(RUN), self.token)
        self.assertFalse(notify)
        self.assertEqual(msg, "")


class 資料誠信(unittest.TestCase):
    def test_11_線上資料取不到時明確標示未知與降級(self):
        with mock.patch.object(tr, "_fetch_json_or_none", return_value=None), \
             mock.patch.object(tr, "_get", return_value={"workflow_runs": []}), \
             mock.patch.object(tr, "_head_site", return_value=200), \
             mock.patch.object(tr.urllib.request, "urlopen", side_effect=OSError("offline")):
            msg = tr.build_daily_report(dict(RUN), None)
        self.assertIn("無法確認", msg)
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("未取得", msg)
        self.assertNotRegex(msg, r"UNKNOWN|N/A|STALE|LKG", "不得出現英文狀態碼")

    def test_12_錯誤訊息遮蔽token(self):
        masked = tr.mask_secret("artifact 下載失敗 Bearer github_pat_ABCDEF1234567890xyz")
        self.assertNotIn("github_pat_ABCDEF1234567890xyz", masked)


class 部署狀態檢查(unittest.TestCase):
    """v1.2 兩層檢查（fix/pages-report-404）：
    主判定＝公開網站 HEAD 可達性（零權限）；補充＝Pages builds API（無權限不反轉主判定）。
    根因回歸：GITHUB_TOKEN 無 pages:read 時 /pages/builds/latest 回 404，
    舊邏輯誤報「部署不正常（HTTP Error 404）」——2026-12-07 每日報告實例。"""

    def setUp(self):
        self.token = "github_pat_test"

    def _build(self, site, api):
        """site: int（HEAD 回傳值）或例外；api: Pages API 回傳值或例外。"""
        site_ctx = (mock.patch.object(tr, "_head_site", side_effect=site)
                    if isinstance(site, Exception)
                    else mock.patch.object(tr, "_head_site", return_value=site))
        api_ctx = (mock.patch.object(tr, "_get", side_effect=api)
                   if isinstance(api, Exception)
                   else mock.patch.object(tr, "_get", return_value=api))
        with site_ctx, api_ctx, \
             mock.patch.object(tr, "_fetch_json_or_none", return_value=None), \
             mock.patch.object(tr.urllib.request, "urlopen", side_effect=OSError("offline")):
            return tr.build_daily_report(dict(RUN), self.token)

    def test_D1_網站可達且API_built_顯示build元資料(self):
        msg = self._build(200, {"status": "built", "commit": "efce0fd8a94ac137d4c596705601080d5540b0f4"})
        self.assertIn("首頁：可以正常開啟", msg)
        self.assertIn("最近一次部署：成功（版本 efce0fd）", msg)

    def test_D2_核心回歸_網站可達但API_404_不得誤報不正常(self):
        # 無 pages 權限→API 404；主判定（網站 200）不得被反轉
        err = urllib.error.HTTPError("pages api", 404, "Not Found", {}, io.BytesIO(b"{}"))
        msg = self._build(200, err)
        self.assertIn("首頁：可以正常開啟", msg)
        self.assertNotIn("打不開", msg)
        self.assertIn("最近一次部署：查不到", msg, "API 查不到不得報成部署失敗")

    def test_D3_網站404_如實回報不正常(self):
        err = urllib.error.HTTPError("site", 404, "Not Found", {}, io.BytesIO(b""))
        msg = self._build(err, {"status": "built", "commit": "efce0fd8"})
        self.assertIn("首頁：打不開", msg)
        self.assertIn("網頁檔案：沒有檢查", msg)

    def test_D4_網路逾時_標UNKNOWN不謊稱正常(self):
        msg = self._build(urllib.error.URLError("timed out"), {"status": "built", "commit": "efce0fd8"})
        self.assertIn("首頁：無法確認能不能開啟", msg)
        self.assertNotIn("正常", msg)

    def test_D5_兩行語義分離_不再是同一變數複寫(self):
        msg = self._build(200, {"status": "built", "commit": "efce0fd8a94ac137d4c596705601080d5540b0f4"})
        gh_line = [l for l in msg.split("\n") if l.startswith("首頁：")][0]
        pub_line = [l for l in msg.split("\n") if l.startswith("最近一次部署：")][0]
        self.assertTrue(gh_line.startswith("首頁：可以正常開啟"))
        self.assertTrue(pub_line.startswith("最近一次部署：成功"))
        self.assertNotEqual(gh_line, pub_line, "兩行各自語義，不得複寫同一變數")

    def test_D6_無token情境_網站主判定仍有效(self):
        # token=None（本機無憑證）＋API 404：網站可達→正常，不得因憑證缺失誤報
        err = urllib.error.HTTPError("pages api", 404, "Not Found", {}, io.BytesIO(b"{}"))
        site_ctx = mock.patch.object(tr, "_head_site", return_value=200)
        api_ctx = mock.patch.object(tr, "_get", side_effect=err)
        with site_ctx, api_ctx, \
             mock.patch.object(tr, "_fetch_json_or_none", return_value=None), \
             mock.patch.object(tr.urllib.request, "urlopen", side_effect=OSError("offline")):
            msg = tr.build_daily_report(dict(RUN), None)
        self.assertIn("首頁：可以正常開啟", msg)
        self.assertNotIn("打不開", msg)

    def test_D7_網站5xx_視為不正常_真實部署問題(self):
        err = urllib.error.HTTPError("site", 503, "Service Unavailable", {}, io.BytesIO(b""))
        msg = self._build(err, {"status": "built", "commit": "efce0fd8"})
        self.assertIn("打不開", msg)



class 每日系統健康檢查(unittest.TestCase):
    """首頁、核心資源、核心 JSON、QA 與 Pages build 各自獨立判定。"""

    def _documents(self):
        return {
            "data/stocks.json": {"meta": {"as_of": "2026-12-04", "count": 2}, "stocks": [{"sym": "2330"}]},
            "data/us/us-stocks.json": {"meta": {"as_of": "2026-12-04", "trade_date": "2026-12-03", "finalized": True, "count": 2}, "stocks": [{"sym": "AAPL"}]},
            "data/etf-meta.json": {"meta": {"as_of": "2026-12-07", "count": 1}, "etfs": [{"sym": "0050", "market": "TWSE"}]},
            "data/us/us-etfs.json": {"meta": {"as_of": "2026-12-05", "trade_date": "2026-12-03", "finalized": True, "count": 1}, "etfs": [{"sym": "VTI"}]},
            "data/indices.json": {"meta": {"as_of": "2026-12-05"}, "indices": [{"yf": "^TWII"}]},
            "data/manifest.json": {"markets": {"prices": {
                "tw": {"2026.json": {"path": "data/prices/tw/2026.json", "records": 10, "symbols": 2, "date_from": "2026-01-01", "date_to": "2026-12-04"}},
                "us": {"2026.json": {"path": "data/prices/us/2026.json", "records": 20, "symbols": 3, "date_from": "2026-01-02", "date_to": "2026-12-03"}}
            }}},
            "data/fetch-log.json": {"details": {}, "written": 2, "error": None},
        }

    def _report(self, asset_probe=None, documents=None, qa="success", pages=None, now=None,
                calendar="known", us_sessions=None, unreachable=()):
        # 預設：美股資料已是最近一個交易日
        us_days = [tr.dt.date(2026, 12, 3)] if us_sessions is None else us_sessions
        docs = documents or self._documents()

        def fetch(path, token=None):
            return docs.get(path)

        def probe(url=None, timeout=15):
            return asset_probe(url) if asset_probe else 200

        def api(url, token=None, timeout=25):
            if "/github-pages.yml/" in url:
                # 略過的 run（失敗的 daily-update）與 PR 建置檢查都不是正式版本的檢查結果
                return {"workflow_runs": [{"id": 1, "conclusion": "skipped", "event": "workflow_run"},
                                          {"id": 2, "conclusion": "success", "event": "pull_request"},
                                          {"id": 3, "conclusion": qa, "event": "push"}]}
            if url.endswith("/actions/runs/3/jobs"):
                return {"jobs": [{"name": "verify / qa-gate", "conclusion": qa},
                                 {"name": "deploy", "conclusion": "success" if qa == "success" else "skipped"}]}
            if "/pages/builds/latest" in url:
                if isinstance(pages, Exception):
                    raise pages
                return pages if pages is not None else {"status": "built", "commit": "abcdef123456"}
            return {}

        def holidays(year):
            if calendar is None:
                return None
            closed = {tr.dt.date(2027, 1, 1)} | {tr.dt.date(2027, 2, d) for d in range(2, 11)}
            return ({d for d in closed if d.year == year},
                    tr.dt.date(year, 1, 1), tr.dt.date(year, 12, 31))

        def raw(path):
            if path in unreachable:
                raise urllib.error.HTTPError(path, 503, "Backend.max_conn reached", {}, io.BytesIO(b""))
            return docs.get(path)

        fetch_ctx = (mock.patch.object(tr, "_get_raw", side_effect=raw) if unreachable
                     else mock.patch.object(tr, "_fetch_json_or_none", side_effect=fetch))
        with fetch_ctx, \
             mock.patch.object(tr, "_tw_holiday_knowledge", side_effect=holidays), \
             mock.patch.object(tr, "_us_sessions", return_value=us_days), \
             mock.patch.object(tr, "_head_site", side_effect=probe), \
             mock.patch.object(tr, "_get", side_effect=api), \
             mock.patch.object(tr.urllib.request, "urlopen", side_effect=OSError("offline")):
            report_time = now or tr.dt.datetime(2026, 12, 4, 23, 30, tzinfo=tr.TAIPEI)
            return tr.build_daily_report(dict(RUN), "test-token", now=report_time)

    def test_H14_個股行情落後最近應有交易日不得標HEALTHY(self):
        now = tr.dt.datetime(2026, 12, 7, 23, 23, tzinfo=tr.TAIPEI)
        msg = self._report(now=now)
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("台股：落後", msg)
        self.assertIn("資料日 2026-12-04，應該要有 2026-12-07", msg)

    def test_H15_週末以最近工作日判斷不誤報(self):
        now = tr.dt.datetime(2026, 12, 5, 23, 23, tzinfo=tr.TAIPEI)
        msg = self._report(now=now)
        self.assertIn("台股：已是最新（資料日 2026-12-04", msg)
        self.assertIn("狀態：✅ 正常", msg)

    def _tw_as_of(self, as_of):
        docs = self._documents()
        docs["data/stocks.json"]["meta"]["as_of"] = as_of
        return docs

    def test_H16_元旦休市不誤報資料過期(self):
        for day in (1, 2, 3):
            now = tr.dt.datetime(2027, 1, day, 23, 30, tzinfo=tr.TAIPEI)
            msg = self._report(documents=self._tw_as_of("2026-12-31"), now=now)
            self.assertIn("台股：已是最新（資料日 2026-12-31", msg)
            self.assertIn("狀態：✅ 正常", msg)

    def test_H17_元旦連假後開盤日未更新仍須報STALE(self):
        now = tr.dt.datetime(2027, 1, 4, 23, 30, tzinfo=tr.TAIPEI)
        msg = self._report(documents=self._tw_as_of("2026-12-31"), now=now)
        self.assertIn("落後（資料日 2026-12-31，應該要有 2027-01-04", msg)
        self.assertIn("狀態：⚠️ 有問題", msg)

    def test_H18_農曆春節長假以封關日判斷(self):
        now = tr.dt.datetime(2027, 2, 10, 23, 30, tzinfo=tr.TAIPEI)
        self.assertIn("台股：已是最新", self._report(documents=self._tw_as_of("2027-02-01"), now=now))
        self.assertIn("台股：落後", self._report(documents=self._tw_as_of("2027-01-29"), now=now))

    def test_H19_休市日曆不可用時標UNKNOWN而非誤報過期(self):
        now = tr.dt.datetime(2027, 1, 1, 23, 30, tzinfo=tr.TAIPEI)
        msg = self._report(documents=self._tw_as_of("2026-12-31"), now=now, calendar=None)
        self.assertIn("台股：無法確認是否最新", msg)
        self.assertIn("狀態：❔ 無法確認", msg)

    def test_H20_日曆只涵蓋部分日期時已證實落後仍報STALE(self):
        now = tr.dt.datetime(2026, 12, 22, 23, 30, tzinfo=tr.TAIPEI)
        partial = (set(), tr.dt.date(2026, 1, 1), tr.dt.date(2026, 12, 18))
        with mock.patch.object(tr, "_tw_holiday_knowledge", return_value=partial):
            self.assertEqual(tr._expected_tw_trade_date(now), ("2026-12-22", "2026-12-18"))

    def _us_report(self, trade_date, now, sessions, finalized=True):
        docs = self._documents()
        for path in ("data/us/us-stocks.json", "data/us/us-etfs.json"):
            docs[path]["meta"].update(trade_date=trade_date, finalized=finalized)
        docs["data/stocks.json"]["meta"]["as_of"] = now.date().isoformat()
        return self._report(documents=docs, now=now, us_sessions=sessions)

    def test_H21_美股落後最近交易日為DEGRADED(self):
        now = tr.dt.datetime(2026, 12, 22, 23, 30, tzinfo=tr.TAIPEI)
        msg = self._us_report("2026-12-17", now, [tr.dt.date(2026, 12, d) for d in (17, 18, 21, 22)])
        self.assertIn("美股：落後", msg)
        self.assertIn("應該要有 2026-12-21", msg)  # 12-22 美股盤中，不算應有
        self.assertIn("狀態：⚠️ 有問題", msg)

    def test_H22_美股聖誕休市與報告延遲不誤報(self):
        sessions = [tr.dt.date(2026, 12, d) for d in (22, 23, 24, 28)]
        for when in ((2026, 12, 28, 23, 30), (2026, 12, 29, 7, 0)):  # 後者美股剛收盤 1 小時
            now = tr.dt.datetime(*when, tzinfo=tr.TAIPEI)
            self.assertIn("美股：已是最新", self._us_report("2026-12-24", now, sessions))
        late = tr.dt.datetime(2026, 12, 29, 23, 30, tzinfo=tr.TAIPEI)
        self.assertIn("美股：落後", self._us_report("2026-12-24", late, sessions))

    def test_H24_美股交易日由SPY日線解析且主機失敗時換備援(self):
        opened = int(tr.dt.datetime(2026, 12, 21, 9, 30, tzinfo=tr.US_EASTERN).timestamp())
        body = io.BytesIO(tr.json.dumps({"chart": {"result": [{"timestamp": [opened]}]}}).encode())
        with mock.patch.object(tr.urllib.request, "urlopen", side_effect=[OSError("429"), body]):
            self.assertEqual(tr._us_sessions(), [tr.dt.date(2026, 12, 21)])

    def test_H23_美股交易日或收盤狀態不明標UNKNOWN(self):
        now = tr.dt.datetime(2026, 12, 22, 23, 30, tzinfo=tr.TAIPEI)
        day = [tr.dt.date(2026, 12, 21)]
        for msg in (self._us_report("2026-12-21", now, []),
                    self._us_report("2026-12-21", now, day, finalized=False)):
            self.assertIn("美股：無法確認是否最新", msg)
            self.assertIn("狀態：❔ 無法確認", msg)

    def test_H25_剛收盤未定稿且比應有交易日新不算無法確認(self):
        now = tr.dt.datetime(2026, 12, 30, 5, 54, tzinfo=tr.TAIPEI)  # 美東 12-29 16:54
        sessions = [tr.dt.date(2026, 12, d) for d in (28, 29)]
        msg = self._us_report("2026-12-29", now, sessions, finalized=False)
        self.assertIn("美股：已是最新", msg)
        self.assertIn("2026-12-29 尚未定稿", msg)
        self.assertNotIn("無法確認", msg)

    def test_H1_完整健康資料與QA成功才是HEALTHY(self):
        msg = self._report()
        self.assertIn("狀態：✅ 正常", msg)
        self.assertIn("網頁檔案：正常", msg)
        self.assertIn("資料檔：6 類都完整", msg)

    def test_H2_首頁200但核心JS失敗為DEGRADED(self):
        def probe(url):
            if url and url.endswith("assets/js/mklab-core.js"):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
            return 200
        msg = self._report(asset_probe=probe)
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("assets/js/mklab-core.js", msg)

    def test_H3_核心JSON缺必要欄位為DEGRADED(self):
        docs = self._documents()
        docs["data/us/us-etfs.json"] = {"meta": {"as_of": "2026-12-05"}, "funds": []}
        msg = self._report(documents=docs)
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("us-etfs.json", msg)

    def test_H4_首頁明確不可達為DOWN(self):
        def probe(url):
            raise urllib.error.HTTPError(url or tr.SITE_URL, 503, "Unavailable", {}, io.BytesIO(b""))
        msg = self._report(asset_probe=probe)
        self.assertIn("狀態：🚨 網站打不開", msg)

    def test_H5_首頁逾時為UNKNOWN(self):
        def probe(url):
            raise urllib.error.URLError("timed out")
        msg = self._report(asset_probe=probe)
        self.assertIn("狀態：❔ 無法確認", msg)

    def test_H6_QA失敗不得標HEALTHY(self):
        msg = self._report(qa="failure")
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("品質檢查：沒有通過", msg)

    def test_H7_QA未執行不得標HEALTHY(self):
        msg = self._report(qa="skipped")
        self.assertIn("狀態：❔ 無法確認", msg)
        self.assertIn("還沒有跑完的檢查", msg)

    def test_H8_日期讀取正確且歷史來自Manifest(self):
        msg = self._report()
        self.assertIn("美股個股：2026-12-04 更新", msg)
        self.assertIn("美股 ETF：2026-12-05", msg)
        self.assertIn("台股 ETF：2026-12-07", msg)
        self.assertIn("台股 2026-01-01～2026-12-04", msg)
        self.assertIn("美股 2026-01-02～2026-12-03", msg)
        self.assertNotIn("歷史行情：未取得", msg)

    def test_H9_PagesErrored只影響發布結果不反轉網站健康(self):
        msg = self._report(pages={"status": "errored", "commit": "deadbeef"})
        self.assertIn("狀態：✅ 正常", msg)
        self.assertIn("首頁：可以正常開啟", msg)
        self.assertIn("最近一次部署：失敗", msg)

    def test_H10_PagesAPI403或404為N_A(self):
        err = urllib.error.HTTPError("pages", 403, "Forbidden", {}, io.BytesIO(b""))
        msg = self._report(pages=err)
        self.assertIn("狀態：✅ 正常", msg)
        self.assertIn("最近一次部署：查不到", msg)



    def test_H13_Manifest巢狀結構錯誤仍回報DEGRADED(self):
        docs = self._documents()
        docs["data/manifest.json"] = {"markets": {"prices": {"tw": [], "us": {}}}}
        msg = self._report(documents=docs)
        self.assertIn("狀態：⚠️ 有問題", msg)
        self.assertIn("台股歷史索引缺失", msg)

    def test_H12_PagesAPI逾時標UNKNOWN但不影響網站健康(self):
        msg = self._report(pages=urllib.error.URLError("timed out"))
        self.assertIn("狀態：✅ 正常", msg)
        self.assertIn("最近一次部署：無法確認", msg)

    def test_H11_Pages未知狀態為UNKNOWN但不改網站健康(self):
        msg = self._report(pages={"status": "queued"})
        self.assertIn("狀態：✅ 正常", msg)
        self.assertIn("最近一次部署：無法確認", msg)

    def test_H16_ETF持股半月狀態顯示但不影響每日健康判定(self):
        docs = self._documents()
        docs["data/fetch-log.json"]["update_state"] = {
            "tw-etf-holdings": {
                "period": "2026-12-H1",
                "status": "partial",
                "failed_sources": ["active"],
                "last_success": "2026-12-08T17:30:00+08:00",
                "data_as_of": "2026-12-07",
            }
        }
        msg = self._report(documents=docs)
        self.assertIn("台股 ETF 持股：12 月上半月只更新了一部分", msg)
        self.assertIn("失敗來源 active", msg)
        self.assertIn("狀態：✅ 正常", msg)


class 資料讀取暫時失敗(unittest.TestCase):
    """2026-12-27：raw.githubusercontent 回 503，報告誤寫成資料缺檔。"""

    def test_503_寫讀取失敗_不寫缺檔(self):
        helper = 每日系統健康檢查()
        msg = helper._report(unreachable=("data/stocks.json", "data/us/us-etfs.json"))
        self.assertIn("stocks.json：讀取失敗（伺服器暫時沒回應）", msg)
        self.assertNotIn("缺檔", msg)
        self.assertNotIn("資料檔不完整", msg)
        self.assertIn("無法確認", msg.split("【網站】")[0])

    def test_暫時錯誤會重試後成功(self):
        err = urllib.error.HTTPError("x", 503, "Backend.max_conn reached", {}, io.BytesIO(b""))
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"a": 1}'
        with mock.patch.object(tr.urllib.request, "urlopen", side_effect=[err, err, ok]), \
             mock.patch.object(tr.time, "sleep") as sleep:
            tr._UNREACHABLE.clear()
            self.assertEqual(tr._fetch_json_or_none("data/x.json"), {"a": 1})
        self.assertEqual(sleep.call_count, 2)
        self.assertFalse(tr._UNREACHABLE)

    def test_404_不重試(self):
        err = urllib.error.HTTPError("x", 404, "Not Found", {}, io.BytesIO(b""))
        with mock.patch.object(tr.urllib.request, "urlopen", side_effect=err) as opened:
            tr._UNREACHABLE.clear()
            self.assertIsNone(tr._fetch_json_or_none("data/x.json"))
        self.assertEqual(opened.call_count, 1)
        self.assertFalse(tr._UNREACHABLE)


class 自動啟動的執行(unittest.TestCase):
    """看門狗補跑與自動重試由 GITHUB_TOKEN 啟動，完成後不會有 workflow_run，部署與通知須自行啟動。"""

    ENV = {"WF_RUN_NAME": "github-pages", "WF_RUN_ID": "42", "WF_RUN_EVENT": "workflow_dispatch",
           "WF_RUN_CONCLUSION": "failure", "WF_RUN_STARTED_AT": "", "WF_RUN_UPDATED_AT": ""}

    def _run_main(self, **get):
        with mock.patch.dict(os.environ, self.ENV), mock.patch.object(tr, "_get", **get) as api, \
             mock.patch.object(tr, "decide_and_build", return_value=(False, "")) as decide:
            self.assertEqual(tr.main(), 0)
        self.assertTrue(api.call_args.args[0].endswith("/actions/runs/42"))
        return decide.call_args.args

    def test_向API補查執行時間(self):
        name, conclusion, run, _ = self._run_main(return_value={
            "run_started_at": "2026-12-24T07:51:49Z", "updated_at": "2026-12-24T08:14:17Z"})
        self.assertEqual((name, conclusion), ("github-pages", "failure"))
        self.assertEqual(run["run_started_at"], "2026-12-24T07:51:49Z")

    def test_查不到時間仍照常通知(self):
        run = self._run_main(side_effect=OSError("boom"))[2]
        self.assertEqual(run["run_started_at"], "")

    def test_補跑與重試後啟動部署與失敗通知(self):
        def read(name):
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", name), encoding="utf-8") as fh:
                return fh.read()

        job = read("daily-update.yml").split("\n  follow-up:\n", 1)[1].split("\n  p3-untreaded-audit:\n", 1)[0]
        needs = job.split("\n", 1)[0]
        for name in ("tw-stock", "tw-etf", "us-stock", "us-etf", "global-market", "retry-or-report"):
            self.assertIn(name, needs, "所有資料工作與稽核結束後才能部署")
        self.assertIn("github.actor == 'github-actions[bot]'", job, "排程與手動執行由 workflow_run 接手，不可重複部署")
        self.assertIn("inputs.mode != 'dry-run'", job)
        deploy, notify = job.split("- name: 失敗且不再重試時發送通知")
        self.assertIn("!contains(needs.*.result, 'failure') && !contains(needs.*.result, 'cancelled')", deploy)
        self.assertIn("gh workflow run github-pages.yml --ref main", deploy)
        self.assertIn("retried != 'true'", notify)
        self.assertIn("gh workflow run telegram-notify.yml", notify)
        pages = read("github-pages.yml").split("\n  notify-failure:\n", 1)[1].split("\n  deploy:\n", 1)[0]
        self.assertIn("needs: [verify, deploy]", pages)
        self.assertIn("gh workflow run telegram-notify.yml", pages)
        self.assertIn("workflow_dispatch:", read("telegram-notify.yml"))


class WatchdogAuditMessageTests(unittest.TestCase):
    OLD = {"schedule": "0 13 * * *", "expected_at": "2026-12-19T21:00:00+08:00", "classification": "RUN_FAILED"}
    NEW = {"schedule": "30 9 * * 1-5", "expected_at": "2026-12-21T17:30:00+08:00", "classification": "MISSING"}

    @staticmethod
    def _run(run_id, **jobs):
        return {"run_id": run_id, "jobs": [
            {"name": name.replace("_", "-"), "conclusion": "failure" if step else "success", "failed_steps": [step] if step else []}
            for name, step in jobs.items()]}

    def test_failures_grouped_by_data_with_recovery(self):
        inc = [dict(self.OLD, run_id="1", open_jobs=["tw-stock"]),
               dict(self.OLD, expected_at="2026-12-20T21:00:00+08:00", run_id="2", open_jobs=["tw-stock"])]
        runs = [self._run("2", tw_stock="QA 閘門（提交前）", us_etf="推送"),
                self._run("1", tw_stock="QA 閘門（提交前）", us_etf="推送", tw_etf=None)]
        text = wt.audit_summary({"schedule_incidents": inc, "runs": runs}, "u")
        self.assertIn("台股個股還沒更新成功", text.splitlines()[0])
        self.assertEqual(text.count("• 台股個股：資料檢查沒通過"), 1, "同一原因只列一次")
        self.assertIn("近 3 天失敗 2 次，最近一次是 12-20 21:00 到期補跑", text)
        self.assertIn("之後已恢復：美股 ETF", text)
        self.assertNotRegex(text, r"tw-stock|QA|RUN_FAILED")

    def test_helper_failure_not_reported_as_missing_data(self):
        text = wt.audit_summary({"schedule_incidents": [dict(self.OLD, run_id="1")], "runs": [
            self._run("1", p3_untreaded_audit="Commit 並推送 gaps.json")]}, "u")
        self.assertIn("行情資料目前正常", text)
        self.assertIn("輔助工作失敗（不影響行情）：\n• 資料缺口核實", text)

    def test_check_report_is_readable(self):
        text = wt.check_summary({"exit_code": 0, "classification": ["HEALTHY"], "checks": {
            "freshness": {"online_asof": "2026-12-18", "workday_gap": 2},
            "sources": {"TWSE": "2026-12-21", "TPEX": "2026-12-22"},
            "maturity": {"counts": {"PRICE_AVAILABLE": 1460, "NEEDS_REVIEW": 8}}}, "lines": [
            "mklab-stock 資料檢查｜線上 as_of=2026-12-18｜1468 檔｜落後 5 天",
            "price_asof 分布：2026-12-18×1466, 2026-12-16×1, 2026-12-09×1",
            "　 ℹ️ TWSE 停牌保留最後成交日：6141(2026-12-09)",
            "　 ℹ️ TWSE 同來源 2 個 price_asof 日期：2026-12-18×1348, 2026-12-09×1（<as_of 者…）",
            "來源公告日：TWSE 公告 2026-12-21／記錄 2026-12-18（健康：1405 列）",
            "　 ⚠️ NEEDS_REVIEW 8 檔（證據不足列人工複查，不豁免也不誤判）: ['00625K', '1538']"]}, "", "u")
        self.assertIn("網站上的台股資料：2026-12-18（落後 2 個交易日）", text)
        self.assertIn("官方最新公告日：上市 2026-12-21、上櫃 2026-12-22", text)
        self.assertIn("• 8 檔資料不足，需要人工確認：00625K、1538", text)
        self.assertIn("• 上市停牌保留最後成交日：6141(2026-12-09)", text)
        self.assertNotRegex(text, r"as_of|NEEDS_REVIEW|TWSE|TPEX|\[")

    def test_check_key_uses_classification(self):
        self.assertNotEqual(wt.check_key({"exit_code": 1, "classification": ["DATA_ERROR"]}, ""),
                            wt.check_key({"exit_code": 1, "classification": ["FRESHNESS"]}, ""))

    def test_message_uses_shift_names_newest_first(self):
        text = wt.audit_summary({"schedule_incidents": [self.OLD, self.NEW]}, "https://example.test/1")
        self.assertIn("• 12-21 17:30 台股行情主班：逾 12 小時未啟動\n• 12-19 21:00 到期補跑：已啟動但有工作失敗", text)
        self.assertNotIn("* *", text)

    def test_key_changes_only_for_new_incident(self):
        both = wt.audit_key({"schedule_incidents": [self.OLD, self.NEW]})
        self.assertEqual(both, wt.audit_key({"schedule_incidents": [self.NEW]}), "舊班次移出回看範圍不重新通知")
        self.assertNotEqual(both, wt.audit_key({"schedule_incidents": [self.OLD]}))
        self.assertNotEqual(both, wt.audit_key({"schedule_incidents": [self.NEW], "monitoring_failures": ["x"]}))


if __name__ == "__main__":
    unittest.main(verbosity=2)

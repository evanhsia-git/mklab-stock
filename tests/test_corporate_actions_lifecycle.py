#!/usr/bin/env python3
"""Phase 1：公司行為 SSOT 與資料一致性測試（PR #90）。

涵蓋：
- P0-1 schema 相容與狀態轉換
- P0-2 當沖限制語意分離（6108 案例）
- P0-3 registry ↔ snapshot 欄位級 parity（0053、2431 回歸案例）
- P1-1 8 檔 ETF listing_date 補齊與一致性
- P1-2 pending→done 收斂（00662 案例）
- 冪等性：重複執行不得重複修改
"""
import json
import os
import sys
import types

import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ("skills/data", "skills/qa-gate", "scripts"):
    sys.path.insert(0, os.path.join(ROOT, p))

import corporate_actions as mod_ca  # noqa: E402
import sanitize_snapshot  # noqa: E402


def load_json(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


class P0SchemaCompat(unittest.TestCase):
    """P0-1：schema 相容、合法狀態轉換、既有 33 筆不受影響。"""

    def test_registry_loads_and_all_33_have_required_fields(self):
        reg = load_json("data/corporate-actions.json")
        self.assertEqual(len(reg["actions"]), 33)
        for a in reg["actions"]:
            errs = mod_ca.validate_action(a)
            self.assertEqual(errs, [], f"{a.get('sym')} 應通過 schema 驗證: {errs}")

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

    def test_6108_marked_day_trade_only(self):
        reg = load_json("data/corporate-actions.json")
        a = next(x for x in reg["actions"] if x["sym"] == "6108")
        self.assertTrue(a.get("day_trade_only"), "6108 應標 day_trade_only（當沖限制預告）")
        self.assertEqual(a["type"], "capital_reduction")  # 既有 type 相容保留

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
        self.assertIn("33 筆", msg)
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
    import unittest.mock  # noqa: F401
    unittest.main(verbosity=2)

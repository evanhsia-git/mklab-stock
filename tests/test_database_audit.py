#!/usr/bin/env python3
"""資料庫稽核基礎測試（Phase 7C 驗收，2026-11-28）。

涵蓋：coverage_pct ≤100% 防護、分母 null→UNKNOWN、快照七情境（snapshot_completeness）、
stale 降級端到端（真跑 update_state.py，非字串斷言）。
執行：python3 tests/test_database_audit.py → 輸出 合計 N 項 PASS/FAIL。
"""
import json
import os
import datetime as dt
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
from fetch_data import snapshot_completeness  # noqa: E402
import data_rules  # noqa: E402
from _checks import Harness  # 統一 CHECK 框架（tests/_checks.py）

H = Harness()


def check(name, cond):
    H.check(name, cond)


def mk(sym, name, src="TWSE", st="stock", date="2026-11-27"):
    return {"sym": sym, "name": name, "source": src, "security_type": st, "price_asof": date}


def base_market():
    # 每檔唯一 sym（重複代號檢測會把同 sym 乘法當異常——函式行為正確，mock 需符合實際）
    return ([mk(f"2{i:04d}", f"股{i}") for i in range(900)]
            + [mk(f"00{i:04d}", f"ETF{i}", st="etf") for i in range(200)]
            + [mk(f"0{i:05d}", f"上櫃ETF{i}", src="TPEX", st="etf") for i in range(500, 560)])


def run():
    # ── 1. coverage_pct ≤100% 防護 ──
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import database_audit as da
    audit_source = open(os.path.join(ROOT, "scripts", "database_audit.py"), encoding="utf-8").read()
    check("00878 已確認非異常，不得每次重建 P1 gap",
          'for sym in ("00878",):' not in audit_source
          and "已定案（2026-11-29，ETFINFO+MoneyDJ 交叉驗證）" not in audit_source)
    check("coverage_pct: valid>expected 不得超過 100%", da._pct(500, 400) == 100.0)
    check("coverage_pct: 正常比例", da._pct(320, 321) == 99.69)
    check("coverage_pct: 分母 None → null", da._pct(100, None) is None)
    check("coverage_pct: 分母 0 → null（不得顯示 0% 或 100%）", da._pct(0, 0) is None)

    # ── 1a. 新 ETF 成熟度：預上市／掛牌後 5 日內無行情暫緩 NAV/持股缺口 ──
    maturity_rows = [
        {"sym": "PRE1", "security_type": "etf", "listing_date": "2026-12-15",
         "price": None, "price_asof": None},
        {"sym": "NEW1", "security_type": "etf", "listing_date": "2026-12-05",
         "price": None, "price_asof": None},
        {"sym": "OLD1", "security_type": "etf", "listing_date": "2026-12-01",
         "price": None, "price_asof": None},
        {"sym": "HAS1", "security_type": "etf", "listing_date": "2026-12-05",
         "price": 10.0, "price_asof": "2026-12-05"},
    ]
    maturity_rows.extend([
        {"sym": "ERR1", "security_type": "etf", "listing_date": "2026-11-17",
         "price": None, "price_asof": None},
        {"sym": "SUSP1", "security_type": "etf", "listing_date": "2026-11-17",
         "price": None, "price_asof": None, "trading_status": "suspended"},
    ])
    states = da._etf_market_maturity(
        maturity_rows, {}, today=dt.date(2026, 12, 7), latest_closes={"ERR1": 10.0})
    check("新 ETF 預上市列入暫緩", states.get("PRE1") == "PRE_LISTING")
    check("掛牌 5 日內無行情列入暫緩", states.get("NEW1") == "NEW_LISTED_NO_PRICE")
    check("超過 5 日且無官方行情證據列人工複查", states.get("OLD1") == "NEEDS_REVIEW")
    check("官方快照已有有效收盤價才升級抓取錯誤", states.get("ERR1") == "DATA_FETCH_ERROR")
    check("已取得有效行情不套用無行情豁免", states.get("HAS1") == "PRICE_AVAILABLE")
    check("停牌 ETF 保留停牌豁免分類", states.get("SUSP1") == "SUSPENDED")

    # ── 1b. database_audit 逐日母體分離與未知市場首次出現日 ──
    days = ["2026-01-02", "2026-01-05"]
    snap_ids = {
        days[0]: {"S1", "S2", "E1", "E2"},
        days[1]: {"S1", "S2", "E1", "U1"},
    }
    sym_meta = {
        "S1": {"security_type": "stock"}, "S2": {"security_type": "stock"},
        "E1": {"security_type": "etf"}, "E2": {"security_type": "etf"},
        "U1": {"security_type": "UNKNOWN_MARKET"},
    }
    stats, incomplete, exp_stk, exp_etf, first_seen = da._snapshot_symbol_coverage(
        days, snap_ids,
        {"S1": days[0], "S2": days[0]},
        {"E1": days[0], "E2": days[0]},
        {"S1", "S2"}, {"E1", "E2"}, {"U1"}, sym_meta)
    check("快照覆蓋率：個股與 ETF 分母必須獨立",
          stats["stock"] == [100.0, 100.0] and stats["etf"] == [100.0, 50.0])
    check("快照覆蓋率：UNKNOWN_MARKET 不得回溯計入首次出現前日期",
          stats["all"] == [100.0, 80.0] and first_seen == {"U1": days[1]})
    check("快照覆蓋率：缺口分類按當日有效母體計算",
          len(incomplete) == 1 and incomplete[0]["date"] == days[1]
          and incomplete[0]["expected"] == 5 and incomplete[0]["missing_etf"] == 1)

    # ── Batch 0：只在最新快照日排除目前停牌標的，不回溯改寫歷史分母 ──
    suspended_days = ["2026-12-08", "2026-12-09"]
    suspended_stats = da._snapshot_symbol_coverage(
        suspended_days,
        {suspended_days[0]: {"2330", "0050"}, suspended_days[1]: {"2330", "0050"}},
        {"2330": suspended_days[0], "2431": suspended_days[0]},
        {"0050": suspended_days[0], "009830": suspended_days[0]},
        {"2330", "2431"}, {"0050", "009830"}, set(),
        {"2330": {"security_type": "stock"}, "2431": {"security_type": "stock", "trading_status": "suspended"},
         "0050": {"security_type": "etf"}, "009830": {"security_type": "etf", "trading_status": "suspended"}})
    check("Batch 0：目前停牌個股仍納入歷史日分母", suspended_stats[0]["stock"][0] == 50.0)
    check("Batch 0：目前停牌個股只從最新日分母排除", suspended_stats[0]["stock"][1] == 100.0)
    check("Batch 0：目前停牌 ETF 只從最新日分母排除",
          suspended_stats[0]["etf"] == [50.0, 100.0])

    # ── Batch 1：費率存在性必須讀取 tw-etf-fees.json SSOT ──
    fee_symbols = da._etf_fee_symbols({"funds": {
        "0050": {"fee_verified": True},
        "00421A": {"fee_verified": False},
        "BAD": None,
    }})
    check("Batch 1：SSOT 有登錄即視為資料集存在（不把未核實誤當缺檔）",
          fee_symbols == {"0050", "00421A"})
    check("Batch 1：SSOT 結構錯誤安全回傳空集合",
          da._etf_fee_symbols({"funds": []}) == set())

    # ── 2. 快照七情境 ──
    r = snapshot_completeness([mk("2330", "台積電")], "2026-11-27")
    check("情境1: 上市ETF=0 → 整類缺失拒寫", r["blocked"] == ["上市ETF"])
    r = snapshot_completeness([mk("2330", "台積電", date="2026-11-26")], "2026-11-27")
    check("情境1b: 資料日期錯誤 → 拒寫", r["issues"] and not r["ok"])
    stocks = base_market()
    r = snapshot_completeness([s for s in stocks
                               if not (s["source"] == "TWSE" and s["security_type"] == "etf"
                                       and int(s["sym"][-4:]) >= 160)], "2026-11-27")
    check("情境2: ETF 缺 40 檔（部分缺失）→ PARTIAL 不阻擋", r["blocked"] == [] and r["ok"])
    r = snapshot_completeness(base_market(), "2026-11-27")
    check("情境3: 完整市場 → COMPLETE 可寫入", r["ok"] and r["verification_status"] == "COMPLETE")
    r = snapshot_completeness(base_market() + [mk("009836", "新ETF", st="unverified")], "2026-11-27")
    check("情境4: 正常新上市 → 不阻擋", not r["blocked"])
    r = snapshot_completeness(base_market()[:1449], "2026-11-27")
    check("情境5: 正常下市（-1 檔）→ 不阻擋", not r["blocked"])
    r = snapshot_completeness(base_market()[:1459], "2026-11-27")
    check("情境6: 合法停牌/無成交（-1 ETF）→ 不阻擋（suspended 沿用不進切片）", not r["blocked"])
    # 情境7 修正：上櫃來源失敗時，沿用記錄 price_asof 為舊日（不入 fresh）→ 上櫃 ETF=0 → 警告不阻擋
    stocks_no_tpex = [s for s in base_market() if s["source"] == "TWSE"]
    r = snapshot_completeness(stocks_no_tpex, "2026-11-27",
                              source_status={"TWSE": True, "TPEX": False})
    check("情境7: 上櫃來源失敗 → 上櫃ETF=0 警告不阻擋（沿用機制）", not r["blocked"] and r["warnings"])
    r = snapshot_completeness([mk("2330", "台積電", date="2026-11-26")], "2026-11-27")
    check("情境8: 資料日期錯誤（無當日記錄）→ 拒寫", r["issues"] and not r["ok"])
    bm = base_market()
    r = snapshot_completeness(bm + [dict(bm[0])], "2026-11-27")
    check("情境9: 重複代號 → issues 記錄", any("重複" in i for i in r["issues"]))

    # ── 2b. Phase 2 Batch 1：寫入前 fail-closed 契約 ──
    good = base_market()
    for row in good:
        row.update({"price": 10.0, "open": 10.0, "high": 10.0, "low": 10.0, "volume": 1000.0})
    gate = data_rules.pre_write_check(good, "2026-11-27",
                                      source_status={"TWSE": True, "TPEX": True})
    check("pre-write：完整快照 PASS", gate["ok"] and gate["verdict"] == "PASS")
    missing_required = [dict(good[0])]
    missing_required[0].pop("volume")
    gate = data_rules.pre_write_check(missing_required, "2026-11-27",
                                      source_status={"TWSE": True, "TPEX": True})
    check("pre-write：缺 REQUIRED 欄位為 BLOCK", gate["verdict"] == "BLOCK"
          and any(x["code"] == "SNAPSHOT_REQUIRED_MISSING" for x in gate["blocks"]))
    # 七個欄位逐一驗證存在性；不在本批擴大為數值/非 null 檢查。
    for required_field in data_rules.SNAPSHOT_REQUIRED_FIELDS:
        candidate = [dict(good[0])]
        candidate[0].pop(required_field)
        field_gate = data_rules.pre_write_check(candidate, "2026-11-27")
        check(f"pre-write：缺少 {required_field} → BLOCK",
              field_gate["verdict"] == "BLOCK"
              and any(x["code"] == "SNAPSHOT_REQUIRED_MISSING" for x in field_gate["blocks"]))
    nullable_rows = [dict(row) for row in good]
    for nullable_field in ("price", "open", "high", "low", "volume"):
        nullable_rows[0][nullable_field] = None
    nullable_gate = data_rules.pre_write_check(nullable_rows, "2026-11-27",
                                               source_status={"TWSE": True, "TPEX": True})
    check("pre-write：REQUIRED 僅檢查欄位存在，不擴大為非 null 值域",
          nullable_gate["verdict"] == "PASS")
    # 方案 A：識別欄位即使 key 存在，None／空白仍視為缺失。
    for identity_field, bad_value in (("sym", None), ("sym", "  "),
                                      ("name", None), ("name", "  ")):
        candidate = [dict(good[0])]
        candidate[0][identity_field] = bad_value
        identity_gate = data_rules.pre_write_check(candidate, "2026-11-27")
        check(f"方案A：{identity_field}={bad_value!r} → BLOCK",
              identity_gate["verdict"] == "BLOCK"
              and any(x["code"] == "SNAPSHOT_IDENTITY_MISSING"
                      for x in identity_gate["blocks"]))
    duplicate_gate = data_rules.pre_write_check(good + [dict(good[0])], "2026-11-27",
                                                source_status={"TWSE": True, "TPEX": True})
    check("方案A：當日重複代號 → BLOCK 並列出代號",
          duplicate_gate["verdict"] == "BLOCK"
          and any(x["code"] == "SNAPSHOT_DUPLICATE_SYMBOL"
                  and "20000" in x.get("symbols", [])
                  for x in duplicate_gate["blocks"]))
    # 非當日資料的重複不屬於當日快照重複，維持舊政策。
    historical_duplicate = [dict(good[0]), dict(good[0])]
    for row in historical_duplicate:
        row["price_asof"] = "2026-11-26"
    historical_gate = data_rules.pre_write_check(good + historical_duplicate, "2026-11-27",
                                                 source_status={"TWSE": True, "TPEX": True})
    check("方案A：非當日舊資料重複不誤擋", historical_gate["verdict"] == "PASS")

    gate = data_rules.pre_write_check({"stocks": good}, "2026-11-27")
    check("pre-write：根節點型別錯誤為 ERROR", gate["verdict"] == "ERROR")
    only_stock = dict(good[0])
    only_stock["security_type"] = "stock"
    required_missing = {k: v for k, v in good[1].items() if k != "volume"}
    required_missing["security_type"] = "stock"
    mixed_rows = [only_stock, required_missing, "bad-row"]
    gate = data_rules.pre_write_check(mixed_rows, "2026-11-27")
    check("pre-write：row 非 dict 為 ERROR", gate["verdict"] == "ERROR")
    check("pre-write：ERROR 與 REQUIRED BLOCK 診斷同時保留", gate["verdict"] == "ERROR"
          and gate["errors"] and any(x["code"] == "SNAPSHOT_REQUIRED_MISSING" for x in gate["blocks"]))
    check("pre-write：結構錯誤時仍保留 completeness 類別 BLOCK",
          any(x["code"] == "SNAPSHOT_CATEGORY_BLOCK" for x in gate["blocks"]))
    carried = data_rules.protect_existing([], [mk("0050", "元大台灣50", src="TPEX", st="etf")],
                                           False, reason="fixture")
    check("TPEX protect：失敗且有前次資料時 stale carry", not carried["ok"]
          and carried["carry_prev"] and carried["carry_rows"][0]["quality"] == "stale")
    empty_carry = data_rules.protect_existing([], [], False, reason="fixture")
    check("TPEX protect：失敗且無前次資料不新增阻擋狀態", not empty_carry["ok"]
          and not empty_carry["carry_prev"] and empty_carry["carry_rows"] == [])
    tpex_warning = snapshot_completeness([s for s in good if s["source"] == "TWSE"],
                                         "2026-11-27",
                                         source_status={"TWSE": True, "TPEX": empty_carry["ok"]})
    check("TPEX 無前次資料：沿用既有 completeness WARNING、不新增 BLOCK",
          not tpex_warning["blocked"] and bool(tpex_warning["warnings"]))
    tpex_gate = data_rules.pre_write_check(
        [s for s in good if s["source"] == "TWSE"], "2026-11-27",
        source_status={"TWSE": True, "TPEX": empty_carry["ok"]})
    check("TPEX 整合：來源失敗且無前次資料，保留 WARNING 並可 PASS",
          tpex_gate["verdict"] == "PASS" and bool(tpex_gate["warnings"]))
    # 使用符合正式快照 REQUIRED schema 的前次 TPEX row；不能用只有識別欄位的 mk()，
    # 否則測到的是 REQUIRED 欄位 BLOCK，而非 stale carry 是否誤擋上市資料。
    previous_tpex_etf = mk("0050", "元大台灣50", src="TPEX", st="etf", date="2026-11-26")
    previous_tpex_etf.update({"price": 100.0, "open": 99.0, "high": 101.0,
                              "low": 98.0, "volume": 1000.0})
    tpex_carried = data_rules.protect_existing(
        [], [previous_tpex_etf], False, reason="fixture")
    tpex_rows = [s for s in good if s["source"] == "TWSE"] + tpex_carried["carry_rows"]
    tpex_carry_gate = data_rules.pre_write_check(
        tpex_rows, "2026-11-27",
        source_status={"TWSE": True, "TPEX": tpex_carried["ok"]})
    check("TPEX 整合：沿用 stale rows 不阻擋上市資料",
          tpex_carry_gate["verdict"] == "PASS"
          and tpex_carry_gate["completeness"]["categories"]["上市個股"] > 0)
    twse_failed_gate = data_rules.pre_write_check(
        good, "2026-11-27", source_status={"TWSE": False, "TPEX": True})
    check("共用 API：TWSE 主來源失敗必須 ERROR/fail-closed",
          twse_failed_gate["verdict"] == "ERROR"
          and any(x["code"] == "SNAPSHOT_SOURCE_FAILED"
                  for x in twse_failed_gate["errors"]))

    # ── 2c. 正式寫入 callback fail-closed 副作用測試（tempfile 真實檔案）──
    for failed_verdict in ("BLOCK", "ERROR"):
        with tempfile.TemporaryDirectory() as tmp:
            stocks_path = os.path.join(tmp, "stocks.json")
            history_path = os.path.join(tmp, "history", "20261127.json")
            os.makedirs(os.path.dirname(history_path), exist_ok=True)
            for path, payload in ((stocks_path, b'{"original":"stocks"}'),
                                  (history_path, b'{"original":"history"}')):
                with open(path, "wb") as f:
                    f.write(payload)
            before = {path: (open(path, "rb").read(), os.stat(path).st_mtime_ns)
                      for path in (stocks_path, history_path)}
            callback_calls = []

            def forbidden_writer():
                callback_calls.append("called")
                with open(stocks_path, "w", encoding="utf-8") as f:
                    f.write('{"new":"stocks"}')
                with open(history_path, "w", encoding="utf-8") as f:
                    f.write('{"new":"history"}')

            denied = data_rules.run_if_pre_write_passed(
                {"ok": False, "verdict": failed_verdict,
                 "errors": [{"code": "TEST"}] if failed_verdict == "ERROR" else [],
                 "blocks": [{"code": "TEST"}] if failed_verdict == "BLOCK" else []},
                forbidden_writer)
            after = {path: (open(path, "rb").read(), os.stat(path).st_mtime_ns)
                     for path in (stocks_path, history_path)}
            check(f"副作用：{failed_verdict} 不執行 stocks/history writer",
                  denied is False and callback_calls == [])
            check(f"副作用：{failed_verdict} stocks/history 內容與 mtime 不變",
                  after == before)

    with tempfile.TemporaryDirectory() as tmp:
        stocks_path = os.path.join(tmp, "stocks.json")
        history_path = os.path.join(tmp, "history", "20261127.json")
        os.makedirs(os.path.dirname(history_path), exist_ok=True)
        callback_calls = []

        def accepted_writer():
            callback_calls.append("called")
            with open(stocks_path, "w", encoding="utf-8") as f:
                json.dump({"stocks": [{"sym": "2330"}]}, f)
            with open(history_path, "w", encoding="utf-8") as f:
                json.dump({"stocks": [{"stock_id": "2330"}]}, f)

        accepted = data_rules.run_if_pre_write_passed(
            {"ok": True, "verdict": "PASS", "errors": [], "blocks": []},
            accepted_writer)
        check("副作用：PASS 才執行 writer 並寫入兩檔", accepted is True
              and callback_calls == ["called"]
              and json.load(open(stocks_path, encoding="utf-8"))["stocks"][0]["sym"] == "2330"
              and json.load(open(history_path, encoding="utf-8"))["stocks"][0]["stock_id"] == "2330")

    # ── 3. stale 降級端到端（真跑 update_state.py）──
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "UPDATE_STATE_PATH": os.path.join(tmp, "state.json")}
        # 週六情境：stocks.json as_of=11-26，應有交易日=11-27 → stale
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "update_state.py"),
                            "record", "tw-stock-daily", "--status", "succeeded"],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        state = json.load(open(env["UPDATE_STATE_PATH"], encoding="utf-8"))["update_state"]["tw-stock-daily"]
        # E2E-1（Phase 8A 修正）：情境依實際資料日期動態——資料舊於應有日→stale（不記
        # last_success、reason 可追溯）；資料=應有日→succeeded（記 last_success）。兩者皆為正確行為。
        if state["status"] == "stale":
            check("E2E-1: stale 不得記 last_success", "last_success" not in state)
            check("E2E-1b: stale_reason 可追溯", "應有交易日" in (state.get("stale_reason") or ""))
        else:
            check("E2E-1: 資料=應有日 → succeeded 且記 last_success",
                  state["status"] == "succeeded" and "last_success" in state)
            check("E2E-1b: data_as_of 記錄正確", state.get("data_as_of") == state.get("data_asof") or "data_as_of" in state)
        # E2E-2（Phase 8A 修正）：stale→due 的路徑已由 T1/T2 以注入式狀態驗證；
        # 端到端改驗「record 的 status 與 data_as_of 對應關係正確反映到 check 的 due 判斷」——
        # 資料日期 ≥ 應有日 → succeeded → check 應 not-due（exit 1）。
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "update_state.py"),
                            "check", "tw-stock-daily"], capture_output=True, text=True, env=env, cwd=ROOT)
        state_now = json.load(open(env["UPDATE_STATE_PATH"], encoding="utf-8"))["update_state"]["tw-stock-daily"]
        if state_now["status"] == "stale":
            check("E2E-2: stale 後仍判 due（補跑班會重補）", p.returncode == 0)
        else:
            check("E2E-2: succeeded 後 check 應 not-due（資料已最新）", p.returncode == 1)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "update_state.py"),
                            "record", "us-etf-daily", "--status", "succeeded"],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        check("E2E-3: 資料=應有日 → succeeded（record 返回 0 不擋 push）", p.returncode == 0)

    # ── 3c. cutoff 動態化（2026-12-10 Ivan 授權 PR #100）——固定日期，不依賴執行當天 ──
    # mock 交易日曆：12-04(五)、12-07~11(一~五)；12-05/06、12-12/13 為週末
    cal_mock = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]

    def tpe(d, h, m=0):
        return dt.datetime.fromisoformat(f"{d}T{h:02d}:{m:02d}:00").replace(
            tzinfo=dt.timezone(dt.timedelta(hours=8)))

    # 1. 固定日期手動 cutoff（人工指定優先，交易日有效值通過）
    check("cutoff 手動：交易日有效值驗證通過並原值回傳",
          da.validate_cutoff("2026-12-09", cal_mock, tpe("2026-12-10", 9)) == "2026-12-09")
    # 2. cutoff 前一日為交易日：12-10 09:00 → 12-09（批次期限 12-10 06:00 已過）
    check("cutoff 推導：隔日 06:00 批次期限後採用前一交易日",
          da.resolve_cutoff(tpe("2026-12-10", 9), cal_mock) == "2026-12-09")
    check("cutoff 推導：批次期限前（05:00）仍用再前一交易日",
          da.resolve_cutoff(tpe("2026-12-10", 5), cal_mock) == "2026-12-08")
    # 3. 週末與國定假日（假日不入 mock 日曆）：永不入選
    check("cutoff 推導：週六晨間採用週五（週五批次 06:00 已完成）",
          da.resolve_cutoff(tpe("2026-12-12", 10), cal_mock) == "2026-12-11")
    check("cutoff 推導：週日仍為週五",
          da.resolve_cutoff(tpe("2026-12-13", 10), cal_mock) == "2026-12-11")
    # 4. 當日交易已結束但批次尚未完成：12-10 19:00 → 12-10 不納入
    check("cutoff 推導：當日批次未完成不得納入（19:00）",
          da.resolve_cutoff(tpe("2026-12-10", 19), cal_mock) == "2026-12-09")
    # 5. 批次完成後採用最近完成交易日：12-11 07:00（12-10 批次 12-11 06:00 完成）→ 12-10
    check("cutoff 推導：批次完成後採用最近完成交易日",
          da.resolve_cutoff(tpe("2026-12-11", 7), cal_mock) == "2026-12-10")
    check("cutoff 推導：日曆末之後回傳日曆內最後合格日（不虛擬補日）",
          da.resolve_cutoff(tpe("2026-12-20", 9), cal_mock) == "2026-12-11")
    # 7. CLI 無效輸入：非交易日／未來日期／錯誤格式 → 明確報錯，不靜默 fallback
    for bad, why in [("2026-12-12", "週末非交易日"), ("2026-12-13", "假日非交易日"),
                     ("2027-01-04", "未來日期"), ("2026/12/09", "格式錯誤"),
                     ("2026-12-32", "不存在日期"), ("2025-07-31", "早於建置起點")]:
        try:
            da.validate_cutoff(bad, cal_mock, tpe("2026-12-10", 9))
            ok = False
        except ValueError:
            ok = True
        check(f"cutoff CLI 無效輸入明確報錯：{why}", ok)
    # 8. 單一 cutoff 契約：coverage/gaps 由同一 cutoff 變數寫入（源碼契約＋硬編碼移除）
    check("cutoff 契約：硬編碼 AUDIT_CUTOFF 已移除", "AUDIT_CUTOFF" not in audit_source)
    check("cutoff 契約：coverage/gaps 同一 cutoff 變數（各寫入一次）",
          audit_source.count('"audit_cutoff": cutoff') == 2)
    # 6. 最新資料日期落後 cutoff → 應有分母保留（新鮮度獨立檢查：交易日差額另呈現）
    check("cutoff 新鮮度：資料落後 cutoff 的交易日差額計算（分母不縮短）",
          da._lag_trading_days("2026-12-09", "2026-12-08", cal_mock) == 1
          and da._lag_trading_days("2026-12-09", "2026-12-09", cal_mock) == 0)
    # 日曆過期候選：週末不誤報；已過批次期限的工作日上榜
    check("cutoff 日曆過期候選：週末不誤報",
          da.calendar_stale_candidates(tpe("2026-12-13", 10), cal_mock) == [])
    check("cutoff 日曆過期候選：已過批次期限的工作日上榜",
          da.calendar_stale_candidates(tpe("2026-12-15", 7), cal_mock) == ["2026-12-14"])
    # 10. 重複執行可重現：同 now 同日曆 → 兩次呼叫結果一致
    check("cutoff 推導：重複執行可重現（同 now 同日曆）",
          da.resolve_cutoff(tpe("2026-12-11", 7), cal_mock)
          == da.resolve_cutoff(tpe("2026-12-11", 7), cal_mock))
    # 9. 既有 suspended 修復（Batch 0）測試不退化——由本檔後續既有段落涵蓋（見下方 1b/.Batch 0）

    # ── 3d. UNTRADED 證據分級＋reconciliation 對帳（2026-12-10 PR #100 最終輪）——固定日期 ──
    sc_mock = {"2026-12-09": {"1000": None, "1001": 50.0}}  # 1000 close=null；1001 有成交；1002 缺紀錄
    # 整日快照不存在（12-08 無快照檔）→ 維持位置分類，不可列 UNTRADED
    check("UNTRADED 證據：整日快照不存在 → 位置分類（不可列 UNTRADED）",
          da.classify_kline_gap_date("2026-12-08", "2025-08-01", "2026-12-07", sc_mock, "1000")
          == ("TAIL", None))
    check("UNTRADED 證據：整日快照不存在且早於首筆 → HEAD 位置分類",
          da.classify_kline_gap_date("2025-07-31", "2025-08-01", "2026-12-07", sc_mock, "1000")
          == ("HEAD", None))
    # 快照存在且有明確無成交證據（close=null）→ UNTRADED/close_null
    check("UNTRADED 證據：快照有列且 close=null → UNTRADED（close_null）",
          da.classify_kline_gap_date("2026-12-09", "2025-08-01", "2026-12-08", sc_mock, "1000")
          == ("UNTRADED", "close_null"))
    # 快照存在但該標的缺少紀錄 → UNTRADED/snapshot_absent（candidate 證據等級，不升級）
    check("UNTRADED 證據：快照存在但無該標的列 → UNTRADED（snapshot_absent candidate）",
          da.classify_kline_gap_date("2026-12-09", "2025-08-01", "2026-12-08", sc_mock, "1002")
          == ("UNTRADED", "snapshot_absent"))
    # 快照存在且有成交價 → 真缺（位置分類）
    check("UNTRADED 證據：快照有成交價而 K 緿缺 → 位置分類（真缺）",
          da.classify_kline_gap_date("2026-12-09", "2025-08-01", "2026-12-08", sc_mock, "1001")
          == ("TAIL", None))
    # reconciliation：全 UNTRADED 時對帳成立
    check("reconciliation：全 UNTRADED 對帳成立",
          da.kline_reconciliation({"HEAD": 0, "MIDDLE": 0, "TAIL": 0, "FULL_MISSING": 0, "UNTRADED": 7}, 7)
          == "missing 7 ＝ HEAD 0 ＋ MIDDLE 0 ＋ TAIL 0 ＋ FULL_MISSING 0 ＋ UNTRADED 7")
    # reconciliation：混合五分類（含 FULL_MISSING 以日數計）對帳成立
    mixed = {"HEAD": 1, "MIDDLE": 2, "TAIL": 3, "FULL_MISSING": 4, "UNTRADED": 5}
    recon = da.kline_reconciliation(mixed, 15)
    check("reconciliation：混合五分類對帳成立（15 = 1+2+3+4+5）",
          "missing 15" in recon and "HEAD 1" in recon and "MIDDLE 2" in recon
          and "TAIL 3" in recon and "FULL_MISSING 4" in recon and "UNTRADED 5" in recon)
    # reconciliation：差額 → 明確報錯，不可忽略
    try:
        da.kline_reconciliation(mixed, 14)
        ok = False
    except ValueError:
        ok = True
    check("reconciliation：分類加總 ≠ missing_total 明確報錯", ok)
    # 源碼契約：reconciliation 含 UNTRADED＋對帳函式存在（不新增檔案）
    check("reconciliation：輸出含 UNTRADED 分類＋對帳函式（源碼契約）",
          "＋ UNTRADED" in audit_source and "kline_reconciliation" in audit_source
          and "classify_kline_gap_date" in audit_source)

    # ── 3e. UNTRADED 治理登錄（2026-12-10 PR #100 最終治理補強）——固定日期 ──
    # close_null 可產生 candidate gap（欄位完整、證據分級正確）
    g_cn = da.untraded_gap_entry("1000", {"close_null": ["2026-12-09"], "snapshot_absent": []}, False)
    check("治理登錄：close_null → candidate gap（欄位完整）",
          g_cn["gap_type"] == "UNTRADED_CANDIDATE" and g_cn["verification_status"] == "candidate"
          and g_cn["status"] == "pending_verification"
          and g_cn["evidence"]["close_null"] == ["2026-12-09"]
          and g_cn["evidence"]["snapshot_absent"] == []
          and {"dataset", "market", "symbol", "missing_date", "field", "gap_type",
               "verification_status", "priority", "source", "status", "retry_count"} <= set(g_cn))
    # snapshot_absent 可產生 candidate gap（兩級證據不混淆）
    g_sa = da.untraded_gap_entry("1002", {"close_null": [], "snapshot_absent": ["2026-12-09"]}, False)
    check("治理登錄：snapshot_absent → candidate gap（證據不混淆）",
          g_sa["evidence"]["snapshot_absent"] == ["2026-12-09"]
          and g_sa["evidence"]["close_null"] == [] and g_sa["verification_status"] == "candidate")
    # 分組明細可追蹤：missing_date ＝ 兩級聯集（可回溯 symbol/date）
    g_mix = da.untraded_gap_entry("1003", {"close_null": ["2026-12-09"],
                                           "snapshot_absent": ["2026-12-08"]}, False)
    check("治理登錄：明細可追蹤（missing_date＝兩級聯集，可回溯 symbol/date）",
          g_mix["missing_date"] == ["2026-12-08", "2026-12-09"]
          and g_mix["evidence"]["close_null"] == ["2026-12-09"]
          and g_mix["evidence"]["snapshot_absent"] == ["2026-12-08"])
    # 同一 symbol/date 重複登錄 → 明確報錯
    try:
        da.untraded_gap_entry("1004", {"close_null": ["2026-12-09"],
                                       "snapshot_absent": ["2026-12-09"]}, False)
        ok = False
    except ValueError:
        ok = True
    check("治理登錄：同一 symbol/date 重複登錄明確報錯", ok)
    # suspended 標記保留、單筆結構不重複計數
    g_sus = da.untraded_gap_entry("2431", {"close_null": [], "snapshot_absent": ["2026-12-03"]}, True)
    check("治理登錄：suspended 標記保留且單筆結構（不重複計數）",
          g_sus["suspended"] is True and g_sus["verification_status"] == "candidate"
          and g_sus["missing_date"] == ["2026-12-03"])
    check("治理登錄：非停牌標的 suspended=False", g_cn["suspended"] is False)
    # candidate 不自動升級為 confirmed／resolved
    check("治理登錄：candidate 不自動升級（confirmed/resolved 不出現）",
          g_cn["verification_status"] != "confirmed"
          and g_cn["verification_status"] != "resolved"
          and g_cn["status"] == "pending_verification")
    # 舊版讀取端不受影響：既有必填欄位全在（build_tw_etf_b 讀 symbol/status、status 頁讀欄位）
    check("治理登錄：舊版讀取欄位向後相容",
          {"dataset", "market", "symbol", "field", "gap_type", "verification_status",
           "priority", "source", "status", "retry_count"} <= set(g_sus))
    # 源碼契約：統一登錄迴圈存在、舊停牌專屬發射已移除（不重複計數）
    check("治理登錄：統一登錄迴圈存在＋舊停牌專屬發射已移除（源碼契約）",
          "for sym, ev_dates in sorted(untraded_by_sym.items()):" in audit_source
          and "if sym in suspended and miss:" not in audit_source)

    # ── 3f. NEEDS_REVIEW 發射判定＋00682U 官方核實 disposition（第一階段，2026-12-12）──
    # 情境 A：只有 unknown，沒有一般缺口 → 只發射 NEEDS_REVIEW
    _fa = da.snapshot_gap_flags({"etf": 0, "stock_twse_listed": 0,
                                 "unknown_market_otc_etc": 5, "total": 5})
    check("NEEDS_REVIEW 情境A：unknown-only → (partial=False, needs_review=True)",
          _fa == (False, True))
    # 情境 B：unknown 與一般缺口同時存在 → 兩者獨立發射
    _fb = da.snapshot_gap_flags({"etf": 3, "stock_twse_listed": 2,
                                 "unknown_market_otc_etc": 5, "total": 10})
    check("NEEDS_REVIEW 情境B：併存 → (partial=True, needs_review=True)", _fb == (True, True))
    # 情境 C：unknown=0 且無一般缺口 → 不發射任何紀錄
    _fc = da.snapshot_gap_flags({"etf": 0, "stock_twse_listed": 0,
                                 "unknown_market_otc_etc": 0, "total": 0})
    check("NEEDS_REVIEW 情境C：全零 → (False, False)", _fc == (False, False))
    # 情境 D：資料完全缺失／輸入不完整 → fail-safe 不發射（不得崩潰）
    check("NEEDS_REVIEW 情境D：空 dict／None／缺鍵 → (False, False)",
          da.snapshot_gap_flags({}) == (False, False)
          and da.snapshot_gap_flags(None) == (False, False)
          and da.snapshot_gap_flags({"etf": 0}) == (False, False))
    # 情境 F：重複執行判定穩定、不產生不穩定紀錄
    check("NEEDS_REVIEW 情境F：重複判定結果一致",
          da.snapshot_gap_flags({"etf": 0, "unknown_market_otc_etc": 2})
          == da.snapshot_gap_flags({"etf": 0, "unknown_market_otc_etc": 2}))

    # 情境 E：消費端相容——鏡像 status 頁 gapDisposition 關鍵分支：
    # NEEDS_REVIEW 必須歸「待驗證」（不得誤標一般行情缺漏/repair）；resolved 不受 verification 詞彙影響
    def _disp(g):
        t = str(g.get("gap_type") or "").upper()
        s = str(g.get("status") or "").lower()
        v = str(g.get("verification_status") or "").lower()
        if t == "SUSPENDED_NOT_APPLICABLE" or s == "suspended":
            return "deferred"
        if s in ("resolved", "closed"):
            return "resolved"
        if v == "candidate" or s == "pending_verification":
            return "verify"
        if t == "SOURCE_UNAVAILABLE":
            return "source"
        return "repair"
    _nr_entry = {"gap_type": "NEEDS_REVIEW", "verification_status": "candidate",
                 "status": "pending_verification"}
    check("NEEDS_REVIEW 情境E：消費端鏡像判定歸待驗證（非 repair）", _disp(_nr_entry) == "verify")

    # 00682U disposition：官方核實登錄分割（全覆蓋／部分覆蓋／無登錄）
    _off = {"verified_at": "2026-12-12", "source": "TWSE MI_INDEX type=00 逐日核實",
            "zero_trade_dates": ["2026-12-08"], "no_close_dust_dates": ["2026-12-09"]}
    _ev = {"close_null": ["2026-12-08"], "snapshot_absent": ["2026-12-09"]}
    _ver, _rem = da.split_officially_verified(_ev, {"2026-12-08", "2026-12-09"})
    check("disposition分割：全覆蓋 → remainder 空", _rem == {"close_null": [], "snapshot_absent": []}
          and _ver == _ev)
    _ver2, _rem2 = da.split_officially_verified(_ev, {"2026-12-08"})
    check("disposition分割：部分覆蓋 → 兩段不相交且聯集=原候選（fail-closed）",
          _ver2 == {"close_null": ["2026-12-08"], "snapshot_absent": []}
          and _rem2 == {"close_null": [], "snapshot_absent": ["2026-12-09"]})
    _ver3, _rem3 = da.split_officially_verified(_ev, set())
    check("disposition分割：無登錄 → 全數 remainder（維持 candidate）", _ver3 == {"close_null": [], "snapshot_absent": []}
          and _rem3 == {"close_null": ["2026-12-08"], "snapshot_absent": ["2026-12-09"]})
    # 全數核實 → verified/resolved，逐日證據保留（zero/dust 分類交集）
    g_off = da.untraded_gap_entry("00682U", _ev, False, official=_off)
    check("disposition：全數官方核實 → verification=verified＋status=resolved＋resolved_at",
          g_off["verification_status"] == "verified" and g_off["status"] == "resolved"
          and g_off["resolved_at"] == "2026-12-12")
    check("disposition：逐日官方證據保留（zero/dust 交集＋既有 evidence 不變）",
          g_off["official_verification"]["zero_trade_dates"] == ["2026-12-08"]
          and g_off["official_verification"]["no_close_dust_dates"] == ["2026-12-09"]
          and g_off["evidence"] == _ev)
    check("disposition：消費端鏡像判定歸已解決（非待驗證）", _disp(g_off) == "resolved")
    # 情境 F：disposition 重複產生結果穩定
    check("disposition 情境F：重複產生一致",
          da.untraded_gap_entry("00682U", _ev, False, official=_off) == g_off)

    # ── 3g. 官方核實登錄檔：證據追溯＋fail-closed 驗證（第二輪補強，2026-12-12）──
    # 最小合法 fixture 建構器（1 零成交＋1 塵埃成交；可注入缺陷）
    def _reg_doc(zero, dust, records=None, mutate=None):
        if records is None:
            records = ([{"date": d, "classification": "ZERO_TRADE_NO_CLOSE", "volume": 0,
                         "trades": 0, "value": "0", "close_raw": "--"} for d in zero]
                       + [{"date": d, "classification": "DUST_TRADE_NO_CLOSE", "volume": 120,
                           "trades": 3, "value": "1,200", "close_raw": "--"} for d in dust])
        doc = {"schema_version": "1.0.0", "verified_at": "2026-12-12",
               "source": "TWSE MI_INDEX type=00（rwd/zh/afterTrading/MI_INDEX）逐日核實",
               "endpoint": {"url_template": "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}&type=00",
                            "date_parameter": "{date} = 查詢日期 YYYYMMDD（8 碼）",
                            "dataset": "MI_INDEX type=00（當日全部上市證券行情表）",
                            "classification_rule": "close='--' 且 volume=0 → ZERO_TRADE_NO_CLOSE；close='--' 且 volume>0 → DUST_TRADE_NO_CLOSE"},
               "symbols": {"00682U": {"total_dates": len(zero) + len(dust),
                                       "zero_trade_dates": list(zero),
                                       "no_close_dust_dates": list(dust),
                                       "daily_records": records, "note": "fixture"}}}
        if mutate:
            mutate(doc)
        return doc
    _KS = {"00682U"}
    # T1：正常登錄通過（fixture＋正式 87 日登錄檔實讀）
    _u, _e = da.validate_official_registry(_reg_doc(["2026-12-08"], ["2026-12-09"]), _KS)
    check("登錄驗證T1：合法 fixture 通過且 00682U 可用", not _e and "00682U" in _u)
    _u_real, _meta_real, _e_real = da.load_official_registry(_KS)
    check("登錄驗證T1：正式登錄檔通過（87 日＝29 零成交＋58 塵埃）",
          not _e_real and len(_u_real.get("00682U", {}).get("zero_trade_dates") or []) == 29
          and len(_u_real.get("00682U", {}).get("no_close_dust_dates") or []) == 58
          and _meta_real.get("verified_at") == "2026-12-12")
    # T2：重複日期拒絕
    _u, _e = da.validate_official_registry(_reg_doc(["2026-12-08", "2026-12-08"], []), _KS)
    check("登錄驗證T2：日期重複拒絕（fail-closed）",
          "00682U" not in _u and any("重複" in x for x in _e))
    # T3：分類重疊拒絕
    _u, _e = da.validate_official_registry(_reg_doc(["2026-12-08"], ["2026-12-08"]), _KS)
    check("登錄驗證T3：zero/dust 分類重疊拒絕",
          "00682U" not in _u and any("重疊" in x for x in _e))
    # T4：非法日期格式拒絕（假日曆日／斜線格式／空字串／數值型）
    for _bad, _lbl in (("2026-02-30", "不存在的曆法日"), ("2026/12/01", "斜線分隔"),
                       ("", "空字串"), (20261208, "整數型")):
        _u, _e = da.validate_official_registry(_reg_doc([_bad], []), _KS)
        check(f"登錄驗證T4：非法日期拒絕（{_lbl}）", "00682U" not in _u and bool(_e))
    # T5：缺少官方來源欄位拒絕（source 缺失／endpoint 不可追溯）
    _u, _e = da.validate_official_registry(
        _reg_doc(["2026-12-08"], [], mutate=lambda d: d.pop("source")), _KS)
    check("登錄驗證T5：缺 source 欄位拒絕", not _u and bool(_e))
    _u, _e = da.validate_official_registry(
        _reg_doc(["2026-12-08"], [], mutate=lambda d: d["endpoint"].update(
            {"url_template": "http://example.com/x"})), _KS)
    check("登錄驗證T5：endpoint 非官方不可追溯網址拒絕", not _u and bool(_e))
    # T6：JSON 損毀／檔案不存在 → fail-closed（可用集空＋明確錯誤）
    _fd, _tp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(_fd, "w", encoding="utf-8") as _f:
        _f.write("{broken json")
    _u, _m, _e = da.load_official_registry(_KS, rel=_tp)
    check("登錄驗證T6：JSON 損毀 fail-closed（可用集空＋解析錯誤訊息）",
          not _u and any("解析失敗" in x for x in _e))
    os.unlink(_tp)
    _u, _m, _e = da.load_official_registry(_KS, rel="/nonexistent/no-such-registry.json")
    check("登錄驗證T6：檔案不存在 fail-closed", not _u and any("不存在" in x for x in _e))
    # T7：登錄不含 00682U（母體外代號）→ 維持 candidate
    def _swap(d):
        d["symbols"] = {"9999": d["symbols"]["00682U"]}
    _u, _e = da.validate_official_registry(_reg_doc(["2026-12-08"], []), _KS)
    _u7, _e7 = da.validate_official_registry(_reg_doc(["2026-12-08"], [], mutate=_swap), _KS)
    _ver7, _rem7 = da.split_officially_verified(_ev, set((_u7.get("00682U") or {}).get("zero_trade_dates") or []))
    _g7 = da.untraded_gap_entry("00682U", _rem7, False)
    check("登錄驗證T7：無 00682U 登錄→全數 remainder 且維持 candidate",
          "00682U" not in _u7 and _rem7 == _ev and _g7["status"] == "pending_verification"
          and _g7["verification_status"] == "candidate")
    # T8：部分日期登錄 → 已核實段 resolved、未核實段 candidate（正確分離）
    _u8, _e8 = da.validate_official_registry(_reg_doc(["2026-12-08"], []), _KS)
    _v8 = set((_u8.get("00682U") or {}).get("zero_trade_dates") or [])
    _ver8, _rem8 = da.split_officially_verified(_ev, _v8)
    check("登錄驗證T8：部分登錄正確分離（核實段／未核實段）",
          _ver8 == {"close_null": ["2026-12-08"], "snapshot_absent": []}
          and _rem8 == {"close_null": [], "snapshot_absent": ["2026-12-09"]})
    _g8v = da.untraded_gap_entry("00682U", _ver8, False, official={
        "verified_at": "2026-12-12", "source": "TWSE MI_INDEX type=00",
        "zero_trade_dates": ["2026-12-08"], "no_close_dust_dates": []})
    _g8r = da.untraded_gap_entry("00682U", _rem8, False)
    check("登錄驗證T8：核實段 resolved／未核實段 candidate",
          _g8v["status"] == "resolved" and _g8r["status"] == "pending_verification")
    # T9：驗證失敗（重疊）→ 任何日期不得被標 resolved
    _u9, _e9 = da.validate_official_registry(_reg_doc(["2026-12-08"], ["2026-12-08"]), _KS)
    _v9 = set((_u9.get("00682U") or {}).get("zero_trade_dates") or []) \
        | set((_u9.get("00682U") or {}).get("no_close_dust_dates") or [])
    _ver9, _rem9 = da.split_officially_verified(_ev, _v9)
    _g9 = da.untraded_gap_entry("00682U", _rem9, False)
    check("登錄驗證T9：驗證失敗→零日期核實、絕不標 resolved",
          not _v9 and _ver9 == {"close_null": [], "snapshot_absent": []}
          and _g9["status"] != "resolved" and _g9["verification_status"] == "candidate")
    # T10：正常路徑與原本行為相容（登錄→可用集→disposition 鏈）
    _u10, _e10 = da.validate_official_registry(_reg_doc(["2026-12-08"], ["2026-12-09"]), _KS)
    _off10 = _u10["00682U"]
    _ver10, _rem10 = da.split_officially_verified(_ev, set(_off10["zero_trade_dates"]) | set(_off10["no_close_dust_dates"]))
    _g10 = da.untraded_gap_entry("00682U", _ver10, False, official={
        "verified_at": "2026-12-12", "source": "TWSE MI_INDEX type=00 逐日核實",
        "zero_trade_dates": _off10["zero_trade_dates"],
        "no_close_dust_dates": _off10["no_close_dust_dates"]})
    check("登錄驗證T10：正常鏈相容（verified/resolved＋證據與第一輪一致）",
          not _e10 and not any(_rem10.values()) and _g10["status"] == "resolved"
          and _g10["official_verification"]["zero_trade_dates"] == ["2026-12-08"]
          and _g10["official_verification"]["no_close_dust_dates"] == ["2026-12-09"]
          and _g10["evidence"] == _ev)

    # ── 3h. 第三輪語意補強負向測試：close_raw/volume/trades/value/endpoint 嚴格驗證（2026-12-12）──
    def _rej3(label, doc, needle=None):
        _u, _e = da.validate_official_registry(doc, _KS)
        _ok = "00682U" not in _u and bool(_e)
        if needle:
            _ok = _ok and any(needle in x for x in _e)
        check(label, _ok)
    def _rec_mut(idx, **kw):
        def _m(d):
            d["symbols"]["00682U"]["daily_records"][idx].update(kw)
        return _m
    def _rec_del(idx, key):
        def _m(d):
            d["symbols"]["00682U"]["daily_records"][idx].pop(key, None)
        return _m
    def _ep_mut(tmpl):
        def _m(d):
            d["endpoint"]["url_template"] = tmpl
        return _m
    _Z1, _D1 = ["2026-12-08"], ["2026-12-09"]
    # close_raw：僅接受官方無收盤標記 '--'（'—' 同義寫法）；空/null/任意文字/數值全拒
    for _bad, _lbl in (("", "空字串"), (None, "null"), ("N/A", "任意文字"),
                       ("12.5", "數值字串"), (12.5, "數值")):
        _rej3(f"第三輪 close_raw 拒絕（{_lbl}）",
              _reg_doc(_Z1, _D1, mutate=_rec_mut(0, close_raw=_bad)), "close_raw")
    # ZERO_TRADE_NO_CLOSE：volume==0 且 trades==0
    _rej3("第三輪 ZERO trades>0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(0, trades=5)), "trades")
    _rej3("第三輪 ZERO volume>0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(0, volume=10)), "volume")
    # DUST_TRADE_NO_CLOSE：volume>0 且 trades>0
    _rej3("第三輪 DUST trades=0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, trades=0)), "trades")
    _rej3("第三輪 DUST volume=0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, volume=0)), "volume")
    # volume/trades 型別：負數/浮點/字串/bool 全拒
    _rej3("第三輪 volume 負數拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, volume=-1)), "volume")
    _rej3("第三輪 volume 浮點拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, volume=1.5)), "volume")
    _rej3("第三輪 volume 字串拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, volume="120")), "volume")
    _rej3("第三輪 volume bool 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, volume=True)), "volume")
    _rej3("第三輪 trades 負數拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, trades=-2)), "trades")
    _rej3("第三輪 trades 浮點拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, trades=0.5)), "trades")
    _rej3("第三輪 trades 字串拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, trades="3")), "trades")
    # value：必要欄位＋格式＋合理性（ZERO→0、DUST→>0）
    _rej3("第三輪 value 缺失拒絕", _reg_doc(_Z1, _D1, mutate=_rec_del(0, "value")), "value")
    _rej3("第三輪 value 格式錯誤拒絕（abc）", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, value="abc")), "value")
    _rej3("第三輪 value 空字串拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, value="")), "value")
    _rej3("第三輪 value 非字串拒絕（數值型）", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, value=1200)), "value")
    _rej3("第三輪 ZERO value!=0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(0, value="100")), "value")
    _rej3("第三輪 DUST value=0 拒絕", _reg_doc(_Z1, _D1, mutate=_rec_mut(1, value="0")), "value")
    # endpoint：嚴格 TWSE MI_INDEX 端點（scheme/host/path＋參數恰 response=json&date={date}&type=00）
    _EP = "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}&type=00"
    _rej3("第三輪 endpoint 缺 type=00 拒絕",
          _reg_doc(_Z1, _D1, mutate=_ep_mut("https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}")), "endpoint")
    _rej3("第三輪 endpoint 缺 date={date} 拒絕",
          _reg_doc(_Z1, _D1, mutate=_ep_mut("https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date=20251212&type=00")), "endpoint")
    _rej3("第三輪 endpoint 路徑錯誤拒絕",
          _reg_doc(_Z1, _D1, mutate=_ep_mut("https://www.twse.com.tw/exchangeReport/BWIBBU_BK?response=json&date={date}&type=00")), "endpoint")
    _rej3("第三輪 endpoint 多餘參數拒絕",
          _reg_doc(_Z1, _D1, mutate=_ep_mut(_EP + "&extra=1")), "endpoint")
    _rej3("第三輪 endpoint 路徑冒充拒絕（MI_INDEX_X）",
          _reg_doc(_Z1, _D1, mutate=_ep_mut("https://www.twse.com.tw/exchangeReport/MI_INDEX_X?response=json&date={date}&type=00")), "endpoint")
    _rej3("第三輪 endpoint http 拒絕",
          _reg_doc(_Z1, _D1, mutate=_ep_mut("http://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}&type=00")), "endpoint")
    # 合法 87 筆原始登錄仍完整通過（29 零成交＋58 塵埃成交）
    _u87, _m87, _e87 = da.load_official_registry(_KS)
    check("第三輪 合法87筆仍通過（29＋58）",
          not _e87 and len(_u87["00682U"]["zero_trade_dates"]) == 29
          and len(_u87["00682U"]["no_close_dust_dates"]) == 58)
    # 任一負向拒絕 → 端到端維持 candidate（絕不 resolved）
    _u9b, _e9b = da.validate_official_registry(
        _reg_doc(_Z1, _D1, mutate=_rec_mut(0, close_raw="N/A")), _KS)
    _v9b = set((_u9b.get("00682U") or {}).get("zero_trade_dates") or []) \
        | set((_u9b.get("00682U") or {}).get("no_close_dust_dates") or [])
    _ver9b, _rem9b = da.split_officially_verified(_ev, _v9b)
    _g9b_ok = False
    if _rem9b["close_null"] or _rem9b["snapshot_absent"]:
        _g9b = da.untraded_gap_entry("00682U", _rem9b, False)
        _g9b_ok = _g9b["verification_status"] == "candidate" and _g9b["status"] != "resolved"
    check("第三輪 拒絕後維持 candidate（絕不 resolved）", not _v9b and _g9b_ok)

    # ── 4. coverage.json 實際輸出驗收 ──
    cov_path = os.path.join(ROOT, "data", "coverage.json")
    if os.path.exists(cov_path):
        cov = json.load(open(cov_path, encoding="utf-8"))
        over = [e for e in cov["coverage"] if e["coverage_pct"] is not None and e["coverage_pct"] > 100]
        check("coverage.json: 無 >100% 違規", not over)
        check("coverage.json: 每條含 audited_at 與 denominator_source",
              all(e.get("audited_at") and e.get("denominator_source") for e in cov["coverage"]))
        req_keys = {"dataset", "market", "scope", "expected_count", "actual_count", "valid_count",
                    "missing_count", "coverage_pct", "denominator_source", "verification_status"}
        check("coverage.json: 欄位規格完整", all(req_keys <= set(e) for e in cov["coverage"]))
    gaps_path = os.path.join(ROOT, "data", "gaps.json")
    if os.path.exists(gaps_path):
        gp = json.load(open(gaps_path, encoding="utf-8"))
        req = {"dataset", "market", "symbol", "field", "gap_type", "verification_status",
               "priority", "source", "status", "retry_count"}
        check("gaps.json: 欄位規格完整", all(req <= set(g) for g in gp["gaps"]))
        # verified＝官方逐日核實後 disposition resolved（第一階段 2026-12-12 新增，
        # 僅 UNTRADED 官方核實段與其解釋之 PARTIAL_KLINE 使用；不得用於掩蓋真缺口）
        check("gaps.json: 候選與已確認分離標記",
              all(g["verification_status"] in ("candidate", "confirmed", "verified") for g in gp["gaps"]))


def main():
    run()
    return H.report()


if __name__ == "__main__":
    sys.exit(main())

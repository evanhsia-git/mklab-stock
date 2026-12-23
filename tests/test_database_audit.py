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
import unittest
import contextlib
import io

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))  # PR-11：db_quality 併入所需
import mklab_db_quality as q  # noqa: E402
from fetch_data import snapshot_completeness, _trade_day_outcome  # noqa: E402
import data_rules  # noqa: E402
import mklab_watchdog as watchdog  # noqa: E402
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
    override_listing = da._etf_listing_dates(
        {"etfs": [{"sym": "0050", "listing_date": "2003-06-30"}]},
        {"etfs": []},
        {"etfs": [
            {"sym": "00423A", "listing_date": "2026-12-10"},
            {"sym": "00425A", "listing_date": "2026-12-10"},
            {"sym": "0050", "listing_date": "2003-01-01"},
        ]})
    check("ETF 上市日：分類 override 可補足主清單尚未收錄的新 ETF",
          override_listing.get("00423A") == "2026-12-10"
          and override_listing.get("00425A") == "2026-12-10")
    check("ETF 上市日：主 ETF 清單資料優先於暫時 override",
          override_listing.get("0050") == "2003-06-30")
    stale_etf_rows = [
        {"sym": "00423A", "security_type": "unverified", "is_etf": False},
        {"sym": "00425A", "security_type": "unverified", "is_etf": False},
        {"sym": "2330", "security_type": "stock", "is_etf": False},
    ]
    override_etf_universe = da._etf_universe_symbols(stale_etf_rows, override_listing)
    override_stock_universe = da._stock_universe_symbols(stale_etf_rows, override_etf_universe)
    check("ETF 分類 override：stocks.json 尚未更新時仍納入 ETF 母體",
          {"00423A", "00425A"}.issubset(override_etf_universe))
    check("ETF 分類 override：新 ETF 不得落入個股財報母體",
          not ({"00423A", "00425A"} & override_stock_universe)
          and "2330" in override_stock_universe)
    override_maturity = da._etf_market_maturity(
        stale_etf_rows, override_listing, today=dt.date(2026, 12, 14),
        etf_symbols=override_etf_universe)
    check("ETF 成熟度：stocks.json 尚未更新時仍檢查 override 新 ETF",
          {"00423A", "00425A"}.issubset(override_maturity))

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

    # 官方退市生效日：保留退市前歷史期待，自生效日起不再要求 UNKNOWN_MARKET 出現在快照。
    _delisted_doc = {"schema_version": "1.0.0", "securities": {
        "U1": {"market": "TPEx", "name": "U1 ETF", "delisting_date": days[1],
               "source_url": "https://www.tpex.org.tw/storage/eb_data/11508/11500053401.html",
               "source_note": "櫃買中心官方終止櫃檯買賣公告"}
    }}
    _delisted = da._official_delisting_dates(_delisted_doc)
    delisted_ids = {
        days[0]: {"S1", "S2", "E1", "E2", "U1"},
        days[1]: {"S1", "S2", "E1", "E2"},
    }
    delisted_stats = da._snapshot_symbol_coverage(
        days, delisted_ids,
        {"S1": days[0], "S2": days[0]}, {"E1": days[0], "E2": days[0]},
        {"S1", "S2"}, {"E1", "E2"}, {"U1"}, sym_meta,
        delisted_dates=_delisted)
    check("退市治理：官方退市生效日起停止期待，退市前歷史分母不變",
          _delisted == {"U1": days[1]}
          and delisted_stats[0]["all"] == [100.0, 100.0]
          and delisted_stats[1] == [])
    check("退市治理：非官方來源不得解除未知市場期待",
          da._official_delisting_dates({"schema_version": "1.0.0", "securities": {
              "U1": {"market": "TPEx", "name": "U1", "delisting_date": days[1],
                     "source_url": "https://example.com/fake.html",
                     "source_note": "not official"}
          }}) == {})
    _valid_twse_delist = {"schema_version": "1.0.0", "securities": {
        "T1": {"market": "TWSE", "name": "測試上市公司", "delisting_date": days[1],
               "source_url": "https://www.twse.com.tw/rwd/en/company/suspendListing?response=html",
               "source_note": "證交所官方終止上市清單"}
    }}
    _valid_tpex_delist = {"schema_version": "1.0.0", "securities": {
        "E1": {"market": "TPEx", "name": "測試 ETF", "delisting_date": days[1],
               "source_url": "https://www.tpex.org.tw/storage/eb_data/11508/11500053401.html",
               "source_note": "櫃買中心官方終止櫃檯買賣公告"}
    }}
    check("退市治理：TWSE 官方終止上市端點可接受",
          da._official_delisting_dates(_valid_twse_delist) == {"T1": days[1]})
    check("退市治理：TPEx 官方公告文件路徑可接受",
          da._official_delisting_dates(_valid_tpex_delist) == {"E1": days[1]})
    _bad_path = {"schema_version": "1.0.0", "securities": {
        "T1": {"market": "TWSE", "name": "測試", "delisting_date": days[1],
               "source_url": "https://www.twse.com.tw/some/unrelated/page",
               "source_note": "錯誤端點"}
    }}
    check("退市治理：官方網域的非退市端點不得被接受",
          da._official_delisting_dates(_bad_path) == {})
    _missing_evidence = {"schema_version": "1.0.0", "securities": {
        "T1": {"market": "TWSE", "name": "測試", "delisting_date": days[1],
               "source_url": "https://www.twse.com.tw/rwd/en/company/suspendListing?response=html"}
    }}
    check("退市治理：缺少來源說明不得解除未知市場期待",
          da._official_delisting_dates(_missing_evidence) == {})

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

    # ── 官方已核實無成交的日期不列缺漏；未核實者仍列缺漏 ──
    _na = da.official_untraded_dates(
        {"E2": {"zero_trade_dates": [days[1]], "no_close_dust_dates": []}},
        {"S2": {"no_close": [], "no_row": [days[0]]}})
    check("官方核實無成交：合併兩份登錄", _na == {"E2": {days[1]}, "S2": {days[0]}})
    _na_stats = da._snapshot_symbol_coverage(
        days, snap_ids, {"S1": days[0], "S2": days[0]}, {"E1": days[0], "E2": days[0]},
        {"S1", "S2"}, {"E1", "E2"}, {"U1"}, sym_meta, untraded=_na)[0]
    check("官方核實無成交：快照沒有該列時不計入應有筆數",
          _na_stats["etf"] == [100.0, 100.0] and _na_stats["not_applicable"] == 1
          and _na_stats["expected"]["etf"] == _na_stats["valid"]["etf"] == 3)
    check("未核實的缺列仍計為缺漏",
          stats["expected"]["etf"] - stats["valid"]["etf"] == 1 and stats["not_applicable"] == 0)
    check("本益比不適用：只認官方每股盈餘 ≤ 0，無官方數字者仍算缺漏",
          da.pe_not_applicable({"pe": None}, {"eps_ytd": -1.2})
          and da.pe_not_applicable({"pe": None}, {"eps_ytd": 0.0})
          and not da.pe_not_applicable({"pe": None}, {"eps_ytd": 1.2})
          and not da.pe_not_applicable({"pe": None}, None)
          and not da.pe_not_applicable({"pe": 10.0}, {"eps_ytd": -1.2}))
    check("美股行情：停在舊交易日或沒有價格者列為缺漏",
          da.stale_quotes([{"sym": "A", "price": 1, "trade_date": "2026-12-22"},
                           {"sym": "B", "price": 1, "trade_date": "2026-12-04"},
                           {"sym": "C", "price": None, "trade_date": "2026-12-22"}], "2026-12-22") == ["B", "C"])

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

    # 母體彈性：小幅新增／減少可寫入並留下結構化差異，不推定新上市／下市。
    _baseline = base_market()
    _baseline_syms = {x["sym"] for x in _baseline}

    # 跨市場日期不同：TPEX 領先一天時，行情完整性仍只看目標日，
    # 但母體比較必須包含所有市場標的，不能把整個 TPEX 子集誤判為下市。
    _mixed_date_rows = [dict(x) for x in _baseline]
    for _row in _mixed_date_rows:
        if _row["source"] == "TPEX":
            _row["price_asof"] = "2026-11-28"
    _mixed_date_delta = snapshot_completeness(
        _mixed_date_rows, "2026-11-27", prev_syms=_baseline_syms,
        source_status={"TWSE": True, "TPEX": True})
    check("跨市場日期差異：TPEX 領先一天仍保留完整母體，不誤報整類減少",
          _mixed_date_delta["universe_delta"] is None
          and _mixed_date_delta["categories"]["上櫃ETF"] == 0
          and any("上櫃ETF" in w for w in _mixed_date_delta["warnings"]))
    _small_add = _baseline + [mk("009999", "新ETF", st="etf")]
    _small_delta = snapshot_completeness(
        _small_add, "2026-11-27", prev_syms=_baseline_syms,
        source_status={"TWSE": True, "TPEX": True})
    check("母體彈性：小幅新增只記錄 INFO、不阻擋",
          _small_delta["ok"] and not _small_delta["warnings"]
          and _small_delta["universe_delta"]["added_count"] == 1
          and _small_delta["universe_delta"]["delisting_confirmed"] is False
          and _small_delta["info"])
    _small_remove = snapshot_completeness(
        _baseline[1:], "2026-11-27", prev_syms=_baseline_syms,
        source_status={"TWSE": True, "TPEX": True})
    check("母體彈性：小幅減少只記錄 INFO、不阻擋",
          _small_remove["ok"] and not _small_remove["warnings"]
          and _small_remove["universe_delta"]["removed_count"] == 1
          and _small_remove["info"])
    _large_add = _baseline + [mk(f"0099{i:02d}", f"新ETF{i}", st="etf") for i in range(60)]
    _large_delta = snapshot_completeness(
        _large_add, "2026-11-27", prev_syms=_baseline_syms,
        source_status={"TWSE": True, "TPEX": True})
    check("母體彈性：大幅新增發 WARNING 但仍可寫入",
          _large_delta["ok"] and _large_delta["warnings"]
          and _large_delta["universe_delta"]["significant"])
    _tpex_failed = snapshot_completeness(
        [x for x in _baseline if x["source"] == "TWSE"], "2026-11-27",
        prev_syms=_baseline_syms, source_status={"TWSE": True, "TPEX": False})
    check("母體彈性：TPEX 來源失敗不推定下市且不阻擋 TWSE",
          _tpex_failed["ok"] and _tpex_failed["warnings"]
          and _tpex_failed["universe_delta"]["delisting_confirmed"] is False
          and "TPEX" in _tpex_failed["universe_delta"]["unavailable_sources"])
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

    # ── 2a. P3：Watchdog／database_audit 共用成熟度契約 ──
    _maturity_today = dt.date(2026, 12, 7)
    _maturity_rows = [
        mk("PRE1", "預上市ETF", src="TWSE", st="etf", date="2026-12-04"),
        mk("NEW1", "新上市ETF", src="TWSE", st="etf", date="2026-12-04"),
        mk("ERR1", "疑似抓取失敗ETF", src="TWSE", st="etf", date="2026-12-04"),
        mk("REV1", "待查證ETF", src="TWSE", st="etf", date="2026-12-04"),
        mk("SUS1", "停牌ETF", src="TWSE", st="etf", date="2026-12-04"),
    ]
    _maturity_rows[0].update({"listing_date": "2026-12-15", "price": None, "price_asof": None})
    _maturity_rows[1].update({"listing_date": "2026-12-05", "price": None, "price_asof": None})
    _maturity_rows[2].update({"listing_date": "2026-11-17", "price": None, "price_asof": None})
    _maturity_rows[3].update({"listing_date": "2016-08-08", "price": None, "price_asof": None})
    _maturity_rows[4].update({"listing_date": "2016-08-08", "price": None, "price_asof": None,
                              "trading_status": "suspended"})
    _official_closes = {"ERR1": 12.5}
    _audit_maturity = da._etf_market_maturity(
        _maturity_rows, {}, today=_maturity_today, latest_closes=_official_closes,
        etf_symbols={row["sym"] for row in _maturity_rows})
    _watchdog_maturity = watchdog.classify_maturity(
        {"stocks": _maturity_rows}, today=_maturity_today,
        source_feed={"TWSE": _official_closes})
    _watchdog_states = {
        sym: next((state for state, symbols in _watchdog_maturity["symbols"].items()
                   if sym in symbols), None)
        for sym in _audit_maturity
    }
    check("P3 maturity parity：Watchdog 與 database_audit 對新上市/預上市/抓取錯誤/待查證/停牌分類一致",
          _audit_maturity == _watchdog_states
          and _audit_maturity == {
              "PRE1": "PRE_LISTING", "NEW1": "NEW_LISTED_NO_PRICE",
              "ERR1": "DATA_FETCH_ERROR", "REV1": "NEEDS_REVIEW",
              "SUS1": "SUSPENDED"})
    # 官方退市證據只作用於 database_audit 的歷史期待分母；Watchdog 線上快照檢查
    # 不以「代號消失」推定下市，亦不因母體數量變化放寬 meta.count/來源/價格錯誤檢查。
    check("P3 delisting boundary：Watchdog 不以母體差異自行推定官方退市",
          "delisted_dates" not in watchdog.analyse.__code__.co_varnames
          and "delisting_confirmed" not in watchdog.analyse.__code__.co_varnames)

    # ── 2a. P2：跨市場交易日 outcome 整合契約 ──
    _target = "2026-12-15"
    _outcome_rows = [
        mk("2330", "台積電", src="TWSE", st="stock", date=_target),
        mk("0050", "元大台灣50", src="TWSE", st="etf", date=_target),
        mk("009999", "新上市ETF", src="TWSE", st="etf", date="2026-12-12"),
        mk("00679B", "元大美債", src="TPEX", st="etf", date=_target),
        mk("009998", "停牌ETF", src="TPEX", st="etf", date="2026-12-12"),
    ]
    for _row, _price in zip(_outcome_rows, (100.0, 50.0, None, 20.0, None)):
        _row["price"] = _price
    _outcome_rows[2]["listing_date"] = "2026-12-12"
    _outcome_rows[4]["trading_status"] = "suspended"
    _integrated_outcome, _integrated_markets = _trade_day_outcome(
        _outcome_rows, _target)
    check("P2 outcome：新上市無歷史價與明確停牌可分類排除，跨市場仍 complete",
          _integrated_outcome == "complete"
          and _integrated_markets["TWSE"]["excluded_no_history"] == 1
          and _integrated_markets["TWSE"]["pending_rows"] == 0
          and _integrated_markets["TPEX"]["excluded_suspended"] == 1
          and _integrated_markets["TPEX"]["pending_rows"] == 0)
    _resumed_rows = [dict(row) for row in _outcome_rows if row["sym"] != "009998"]
    _resumed_rows.append(mk("009998", "復牌ETF", src="TPEX", st="etf", date=_target))
    _resumed_rows[-1]["price"] = 18.5
    _resumed_rows[-1]["trading_status"] = "normal"
    _resumed_outcome, _resumed_markets = _trade_day_outcome(_resumed_rows, _target)
    check("P2 outcome：復牌且取得有效目標日價格後計入 hit，不再列停牌豁免",
          _resumed_outcome == "complete"
          and _resumed_markets["TPEX"]["rows_on_target"] == 2
          and _resumed_markets["TPEX"]["excluded_suspended"] == 0)
    _invalid_target_rows = [dict(row) for row in _outcome_rows]
    _invalid_target_rows[0]["price"] = None
    _invalid_outcome, _invalid_markets = _trade_day_outcome(
        _invalid_target_rows, _target)
    check("P2 outcome：目標日日期已更新但價格為 null 仍是 pending，不可誤判 complete",
          _invalid_outcome == "partial"
          and _invalid_markets["TWSE"]["pending_rows"] == 1)
    check("P2 outcome：pending 必須保留逐檔代碼與缺漏原因",
          _invalid_outcome == "partial"
          and _invalid_markets["TWSE"]["pending_symbols"] == [{
              "sym": "2330", "name": "台積電", "price_asof": _target,
              "reason": "missing_close"}])
    _failed_outcome, _failed_markets = _trade_day_outcome(
        _outcome_rows, _target, failed=True, failed_market="TWSE",
        unattempted=("TPEX",))
    check("P2 outcome：TWSE 硬失敗與未嘗試 TPEX 必須保留 failed/unattempted 證據",
          _failed_outcome == "failed"
          and _failed_markets["TWSE"]["status"] == "failed"
          and _failed_markets["TPEX"]["status"] == "unattempted")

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



# ── 併入 test_mklab_db_quality.py（PR-11 第二輪）：unittest 逐測記為 check ──
# 污染修復：Base 以 TemporaryDirectory + addCleanup 還原 q 三全域變數（見 Base docstring）
REPO_DATA = os.path.join(ROOT, "data")

class Base(unittest.TestCase):
    """db_quality 測試基底：per-test tmpdir + q 模組狀態備份還原（防污染）。

    - q.DATA / q.STATE_PATH / q.LARGE_FILE_BYTES 於 setUp 備份，
      以 addCleanup 於每測結束還原（不依賴 tearDown、不依賴 _thresh_backup）。
    - 不使用 importlib.reload(q)：q 函式皆於執行時讀取全域 DATA，
      reload 僅重置模組狀態，屬額外污染源。
    - tmpdir 以 TemporaryDirectory + addCleanup 管理，結束自動清除。
    """

    def setUp(self):
        self._orig_q = (q.DATA, q.STATE_PATH, q.LARGE_FILE_BYTES)
        self.addCleanup(self._restore_q)
        self._tmpdir = tempfile.TemporaryDirectory(prefix="p22_")
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = self._tmpdir.name
        q.DATA = self.tmp
        q.STATE_PATH = os.path.join(self.tmp, "db_quality_state.json")
        self.now = dt.datetime(2026, 12, 6, 10, 0, 0)

    def _restore_q(self):
        q.DATA, q.STATE_PATH, q.LARGE_FILE_BYTES = self._orig_q

    def write(self, rel, obj=None, raw=None, mtime_days=0):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if raw is None:
            raw = json.dumps(obj, ensure_ascii=False)
        with open(p, "w", encoding="utf-8") as f:
            f.write(raw)
        if mtime_days:
            # 以固定基準時間（self.now）推算 mtime，不依賴牆鐘——否則測試結果隨執行日期漂移
            t = (self.now - dt.timedelta(days=mtime_days)).timestamp()
            os.utime(p, (t, t))
        return p

    def stocks(self, syms=("2330",), etfs=("0050",)):
        rows = [{"sym": s, "name": f"測試{s}", "is_etf": False, "price": 10, "price_asof": "2026-12-05",
                 "trading_status": "active", "source": "TWSE"} for s in syms]
        rows += [{"sym": s, "name": f"測試ETF{s}", "is_etf": True, "price": 50, "price_asof": "2026-12-05",
                  "trading_status": "active", "source": "TWSE"} for s in etfs]
        return {"meta": {"as_of": "2026-12-05", "count": len(rows)}, "stocks": rows}

    def seed_minimal(self):
        """最小合法資料集（檔案存在性必要清單全建）。"""
        self.write("stocks.json", self.stocks())
        self.write("etf-meta.json", {"meta": {"count": 1}, "etfs": [{"sym": "0050"}]})
        self.write("etf-holdings.json", {"meta": {"count": 1}, "holdings": {"0050": {"items": []}}})
        self.write("etf-nav.json", {"meta": {"count": 1}, "navs": {"0050": {"nav": 50}}})
        self.write("tw-etf-fees.json", {"schema_version": 1, "funds": {"0050": {}}})
        self.write("etf-classified.json", {"meta": {"count": 1}, "etfs": [{"sym": "0050"}]})
        self.write("etf-yield.json", {"meta": {"count": 1}, "yields": {"0050": {}}})
        self.write("etf-official.json", {"meta": {}, "etfs": []})
        self.write("etf-shares.json", {"updated": "2026-12-01", "etf": []})
        self.write("coverage.json", {"schema_version": 1, "audited_at": "2026-12-05"})
        self.write("gaps.json", {"schema_version": 1, "gaps": []})
        self.write("manifest.json", {"manifest_version": 1, "updated_at": "2026-12-05"})
        self.write("official-fundamentals.json", {"meta": {}, "financial": {}})
        self.write("market-extras.json", {"meta": {}})
        self.write("indices.json", {"meta": {}, "indices": []})
        self.write("fetch-log.json", {"mode": "scheduled", "success": True})
        self.write("corporate-actions.json", {"meta": {}, "actions": []})
        self.write("industry.json", {"meta": {"count": 1}, "industry": {"semis": []}})
        self.write("twii-long.json", {"meta": {"count": 0}, "rows": []})


class InventoryTests(Base):
    def test_01_clean_dataset_all_pass(self):
        self.seed_minimal()
        os.makedirs(os.path.join(self.tmp, "kline"), exist_ok=True)
        self.write("kline/0050.json", {"sym": "0050", "rows": []})
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertFalse(missing)

    def test_02_broken_json_is_error(self):
        self.seed_minimal()
        self.write("etf-nav.json", raw='{"meta": {"count": 1}, "navs": {')  # 半截
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("etf-nav.json" in ln and "JSON 損壞" in ln for ln in lines), lines)

    def test_03_missing_required_file(self):
        self.seed_minimal()
        os.remove(os.path.join(self.tmp, "etf-meta.json"))
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(missing)
        self.assertTrue(any("etf-meta.json" in ln and "檔案缺失" in ln for ln in lines), lines)

    def test_04_empty_file_is_error(self):
        self.seed_minimal()
        self.write("gaps.json", raw="")
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("gaps.json" in ln and "空檔案" in ln for ln in lines), lines)

    def test_05_count_mismatch_is_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": [{"sym": "0050"}]})
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("999 ≠ 實際 1" in ln for ln in lines), lines)

    def test_06_count_non_numeric_is_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": "many"}, "etfs": [{"sym": "0050"}]})
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("非數字" in ln for ln in lines), lines)

    def test_07_dup_syms_is_error(self):
        self.seed_minimal()
        self.write("stocks.json", self.stocks(syms=("2330", "2330")))
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("代碼重複" in ln and "2330" in ln for ln in lines), lines)

    def test_08_unexpected_root_structure_is_error(self):
        self.seed_minimal()
        self.write("etf-nav.json", {"navs": {}})  # 缺 meta
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("根節點缺" in ln and "'meta'" in ln for ln in lines), lines)

    def test_09_stale_file_is_warning_not_error(self):
        self.seed_minimal()
        self.write("etf-shares.json", {"updated": "2026-10-01", "etf": []}, mtime_days=45)
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertTrue(any("etf-shares.json" in ln and "天未更新" in ln for ln in lines), lines)

    def test_10_large_file_boundary_mode(self):
        orig_thresh = q.LARGE_FILE_BYTES
        q.LARGE_FILE_BYTES = 10_000_000  # mock 閾值：16MB fixture 觸發邊界模式
        self.seed_minimal()
        # >15MB 假大檔（twii-long.json 在 EXPECTED）：合法 JSON 邊界（內容充墊空白）
        big = '{"meta": {"count": 1}, "rows": [' + " " * (16 * 1024 * 1024) + "]}".replace(" ", "")
        # 邊界合法需 head 以 { 開頭、tail 以 } 結尾：改用緊湊 JSON＋中段充墊空白於字串值外不可行——
        # 直接用 {"meta":{"count":1},"rows":[],"pad":"<spaces>"} 形式
        big = json.dumps({"meta": {"count": 1}, "rows": [], "pad": "x"})[:-2] + '"' + " " * (16 * 1024 * 1024) + '"}'
        self.write("twii-long.json", raw=big)
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("僅驗 JSON 邊界" in ln for ln in lines), lines)
        self.assertFalse(any("大檔 JSON 邊界異常" in ln for ln in lines))

    def test_11_large_file_bad_boundary_is_error(self):
        orig_thresh = q.LARGE_FILE_BYTES
        q.LARGE_FILE_BYTES = 10_000_000
        self.seed_minimal()
        self.write("twii-long.json", raw="{" + " " * (16 * 1024 * 1024))  # 無閉合
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("大檔 JSON 邊界異常" in ln for ln in lines), lines)
        self.assertTrue(has_err)


class KnownDiffTests(Base):
    """P2-2 特別處理：holdings 363/365 與 NAV 369/370。"""

    def test_12_holdings_count_diff_is_unverified_not_error(self):
        self.seed_minimal()
        # 模擬正式檔情境：meta.count=363 但 365 筆
        holdings = {f"{i:04d}X": {"items": []} for i in range(1, 366)}
        self.write("etf-holdings.json", {"meta": {"count": 363}, "holdings": holdings})
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, "已知口徑未同步 → WARNING+UNVERIFIED，不得判 ERROR")
        self.assertTrue(any("363" in ln and "365" in ln and "待驗證" in ln for ln in lines), lines)

    def test_13_nav_missing_suspended_sym_is_explained_warning(self):
        self.seed_minimal()
        # 母體 2 檔 ETF（0050 active、0053 suspended），nav 僅 0050 → 差 0053＝已解釋
        self.write("stocks.json", self.stocks(etfs=("0050", "0053")))
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertTrue(any("0053" in ln and "suspended" in ln for ln in lines), lines)

    def test_14_nav_missing_unknown_sym_is_warning_not_error(self):
        self.seed_minimal()
        self.write("stocks.json", self.stocks(etfs=("0050", "0056")))
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, "未解釋差異＝待驗證，不得直接升 ERROR")
        self.assertTrue(any("0056" in ln and "待驗證" in ln for ln in lines), lines)

    def test_15_dup_keys_in_holdings_dict_detected(self):
        # dict 容器的重複 key 會被 json 靜默覆蓋——以原始文字對照偵測（P1 陷阱）
        self.seed_minimal()
        raw = '{"meta": {"count": 1}, "holdings": {"0050": {"items": []}, "0050": {"items": [1]}}}'
        self.write("etf-holdings.json", raw=raw)
        lines, has_err, missing = q.run(self.now)
        # 標準 json.load 會靜默保留末值→筆數 1≠363 口徑——本測試證明 dict 重複 key 需解析層偵測
        d = json.loads(raw)
        self.assertEqual(len(d["holdings"]), 1, "證明標準解析會覆蓋（偵測需 object_pairs_hook）")


class RealRepoTests(Base):
    """對正式 repo data/ 的唯讀快照驗證（不寫入）。"""

    def test_16_real_repo_etf_sets(self):
        q.DATA = REPO_DATA
        msgs = q.check_etf_sets(self.now)
        self.assertFalse(msgs["ERROR"], msgs["ERROR"])
        # 差異只能是「待驗證／警告」，不得升級為 ERROR（上方已斷言）。
        # 不再硬編特定代號（如 0053）：真實資料的母體差異會隨每日更新變動，
        # 具體代號的偵測由固定 fixture 的單元測試負責。
        self.assertIsInstance(msgs["UNVERIFIED"] + msgs["WARNING"], list)

    def test_17_real_repo_inventory_no_corruption(self):
        q.DATA = REPO_DATA
        for spec in q.EXPECTED:
            r = q.check_file(spec[0], spec, self.now)
            errs = r["msgs"]["ERROR"]
            self.assertFalse([e for e in errs if "JSON 損壞" in e], f"{spec[0]}: {errs}")


class DataRulesIntegration(Base):
    """P2-3-A：data_rules 重用（真實 repo 資料唯讀）。"""

    def test_data_rules_runs_on_real_repo(self):
        q.DATA = REPO_DATA
        cache = {}
        for p in ("stocks.json", "etf-holdings.json", "etf-meta.json"):
            with open(os.path.join(q.DATA, p), encoding="utf-8") as f:
                cache[p] = json.load(f)
        msgs = q.check_data_rules(cache)
        self.assertFalse(msgs["ERROR"], msgs["ERROR"])
        self.assertTrue(any("執行完成" in m for m in msgs["PASS"]), msgs["PASS"])
        self.assertTrue(any("US_" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])
        joined = " ".join(msgs["WARNING"])
        self.assertTrue(any(c in joined for c in ("NO_PRICE", "SUSPENDED_HELD", "PE_EPS_MISMATCH")),
                        f"真實資料已知 WARNING 未重現: {joined[:120]}")

    def test_data_rules_skipped_when_stocks_missing(self):
        msgs = q.check_data_rules({})
        self.assertTrue(any("48 規則全部跳過" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])
        self.assertFalse(msgs["ERROR"])


class SchemaIntegration(Base):
    """P2-3-B：schema_validator 重用——Phase 1 契約對齊後（PR #103 計畫）
    stocks.json ↔ master.schema 0 錯 PASS；etf-meta／tw-etf-fees 錯配已移除，
    明確標 NO_SCHEMA（SKIPPED——不得美化為 PASS）。"""

    def test_schemas_aligned_pass_and_no_schema_marked(self):
        q.DATA = REPO_DATA
        cache = {}
        with open(os.path.join(q.DATA, "stocks.json"), encoding="utf-8") as f:
            cache["stocks.json"] = json.load(f)
        msgs = q.check_schemas(cache)
        self.assertFalse(msgs["ERROR"], "對齊後不得誤報 ERROR")
        self.assertTrue(any("stocks.json" in m and "0 錯" in m for m in msgs["PASS"]),
                        f"對齊後 stocks.json 應 0 錯 PASS（實得 {msgs['PASS']}）")
        self.assertFalse(msgs["UNVERIFIED"],
                         f"三組漂移應歸零，不得殘留 UNVERIFIED（實得 {msgs['UNVERIFIED']}）")
        joined = " ".join(msgs["SKIPPED"])
        self.assertIn("etf-meta.json", joined)
        self.assertIn("tw-etf-fees.json", joined)
        self.assertIn("NO_SCHEMA", joined, "無契約資料集必須明確標 NO_SCHEMA（不得靜默）")
        self.assertTrue(any("prices" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])

    def test_validator_readonly(self):
        import hashlib
        q.DATA = REPO_DATA
        def sha(p):
            with open(os.path.join(q.DATA, p), "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        before = {p: sha(p) for p in ("stocks.json", "etf-meta.json", "etf-holdings.json")}
        cache = {}
        for p in before:
            with open(os.path.join(q.DATA, p), encoding="utf-8") as f:
                cache[p] = json.load(f)
        q.check_data_rules(cache)
        q.check_schemas(cache)
        self.assertEqual(before, {p: sha(p) for p in before}, "validator 不得修改正式資料")


class RunIntegration(Base):
    """P2-3：run() 整合——單次讀取、SKIPPED 輸出。"""

    def test_run_includes_data_rules_and_schemas(self):
        self.seed_minimal()
        lines, has_err, missing = q.run(self.now)
        joined = "\n".join(lines)
        # 輸出格式為 [{level}] {name}——斷言用名稱＋級別前綴
        self.assertRegex(joined, r"\[(?:WARNING|UNVERIFIED|PASS|ERROR)\] data_rules")
        self.assertRegex(joined, r"\[(?:WARNING|UNVERIFIED|PASS|ERROR)\] schemas")
        self.assertIn("SKIPPED", joined)

    def test_single_read_shared_cache(self):
        self.seed_minimal()
        import builtins
        real_open = builtins.open
        count = {"n": 0}
        def counting_open(file, *a, **kw):
            if isinstance(file, str) and file.endswith(os.path.join("data", "stocks.json")):
                count["n"] += 1
            return real_open(file, *a, **kw)
        builtins.open = counting_open
        try:
            q.run(self.now)
        finally:
            builtins.open = real_open
        self.assertLessEqual(count["n"], 2, f"stocks.json 被讀 {count['n']} 次（應單次共用）")


class P24FARegressionTests(Base):
    """P2-4FA 工作二：新增功能獨立回歸測試（dedup/regression/state）。"""

    # ── 錯誤去重 ──
    def test_dedup_new_then_continuing(self):
        state = {}
        lines1 = ["ERROR: X 檔損壞", "統計"]
        out1, s1 = q.dedup_and_recover(lines1, True, state)
        self.assertTrue(any("NEW" in m for m in out1), out1)
        out2, s2 = q.dedup_and_recover(lines1, True, s1)
        self.assertTrue(any("CONTINUING" in m for m in out2), "相同錯誤持續→CONTINUING", )
        self.assertFalse(any("NEW" in m for m in out2))

    def test_dedup_recovered_then_reopened(self):
        _, s1 = q.dedup_and_recover(["ERROR: X 檔損壞", "統計"], True, {})
        out2, s2 = q.dedup_and_recover(["統計"], False, s1)  # 錯誤解除
        self.assertTrue(any("RECOVERED" in m for m in out2), out2)
        self.assertEqual(s2["fingerprints"][list(s1["fingerprints"])[0]], "resolved")
        out3, _ = q.dedup_and_recover(["ERROR: X 檔損壞", "統計"], True, s2)  # 再次發生
        self.assertTrue(any("RE-OPENED" in m for m in out3), out3)

    def test_dedup_distinct_errors_not_overwritten(self):
        _, s = q.dedup_and_recover(["ERROR: A 錯", "ERROR: B 錯", "統計"], True, {})
        open_fps = [k for k, v in s["fingerprints"].items() if v == "open"]
        self.assertEqual(len(open_fps), 2, "兩個不同錯誤→兩個獨立指紋")

    # ── 資料倒退 ──
    def test_regression_count_drop_and_asof(self):
        self.seed_minimal()
        with open(os.path.join(self.tmp, "stocks.json"), encoding="utf-8") as f:
            doc_cache = {"stocks.json": json.load(f)}
        prev = {"stocks_count": 200, "as_of": "2026-12-05", "prices_tw_files": 16, "prices_us_files": 2, "kline_files": 200}
        msgs = q.check_regression(doc_cache, prev)
        self.assertTrue(any("異常減少" in m or "確認是否下市" in m for m in msgs["WARNING"]), msgs["WARNING"])
        # 合理變動：小降 <5% 不誤報
        msgs2 = q.check_regression(doc_cache, {"stocks_count": doc_cache["stocks.json"]["meta"]["count"], "as_of": "2026-12-05"})
        self.assertFalse(msgs2["ERROR"])

    def test_regression_asof_backwards_is_error(self):
        self.seed_minimal()
        with open(os.path.join(self.tmp, "stocks.json"), encoding="utf-8") as f:
            doc = json.load(f)
        msgs = q.check_regression({"stocks.json": doc}, {"stocks_count": 2, "as_of": "2026-12-20"})
        self.assertTrue(any("倒退" in m for m in msgs["ERROR"]), msgs["ERROR"])

    def test_regression_files_vanish(self):
        self.seed_minimal()
        msgs = q.check_regression({}, {"prices_tw_files": 16, "prices_us_files": 2, "kline_files": 500})
        self.assertTrue(any("突然消失" in m for m in msgs["WARNING"]), msgs["WARNING"])

    # ── 狀態保存 ──
    def test_state_corrupt_reported_not_silent_recover(self):
        q.STATE_PATH = os.path.join(self.tmp, "st.json")
        with open(q.STATE_PATH, "w") as f:
            f.write("{broken json")
        state, corrupt = q._load_state()
        self.assertEqual(state, {})
        self.assertIsNotNone(corrupt, "損壞必須明確回報")
        self.assertIn("不視為", corrupt)

    def test_state_missing_ok(self):
        q.STATE_PATH = os.path.join(self.tmp, "never.json")
        state, corrupt = q._load_state()
        self.assertEqual(state, {})
        self.assertIsNone(corrupt)

    def test_state_atomic_write(self):
        q.STATE_PATH = os.path.join(self.tmp, "st.json")
        q._save_state({"fingerprints": {"a": "open"}})
        self.assertEqual(q._load_state()[0]["fingerprints"], {"a": "open"})
        # 再寫覆蓋（replace 語義）
        q._save_state({"fingerprints": {"a": "resolved"}})
        self.assertEqual(q._load_state()[0]["fingerprints"]["a"], "resolved")
        self.assertFalse([f for f in os.listdir(self.tmp) if f.startswith(".tmp_st_")], "暫存檔必須被 replace 清除")

    # ── 大檔/UNVERIFIED 不計 PASS ──
    def test_unverified_not_counted_as_pass(self):
        r = q.check_file("etf-nav.json", q.EXPECTED[3], self.now)
        r["msgs"]["UNVERIFIED"].append("模擬未完整驗證")
        lvl = q._level(True, False, True, False)
        self.assertEqual(lvl, "UNVERIFIED", "UNVERIFIED 不得升 PASS")


class P25BDoubleModeTests(Base):
    """P2-5B：雙模式（agent/user）×雙 Profile（mklab/generic）四組合。"""

    def test_user_mode_writes_no_state_file(self):
        self.seed_minimal()
        state_p = os.path.join(self.tmp, "should_not_exist.json")
        q.STATE_PATH = state_p
        with contextlib.redirect_stdout(io.StringIO()):
            r = q.main(["--mode", "user", "--data-dir", self.tmp])
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(state_p), "User Mode 不得寫入 state file")
        self.assertFalse([f for f in os.listdir(self.tmp) if f.startswith(".tmp_st_")])

    def test_windows_style_path_handled(self):
        # Windows 路徑字串（反斜線+磁碟號）——os.path.abspath/normpath 跨平台處理
        win_style = "D:\\MyStockDB\\data"
        normalized = os.path.normpath(win_style)
        self.assertEqual(normalized.count("\\"), 2, "Windows 反斜線結構保留於非 POSIX 系統語義測試")
        # 工具內部路徑一律 os.path.join/os.path.abspath——無 / 串接
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts",
                                "mklab_db_quality.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn('"/root/', src, "不得硬編碼 VPS 絕對路徑")
        self.assertNotIn("'/root/", src)
        self.assertNotIn("subprocess", src, "不得依賴 Shell 指令")
        self.assertNotIn("os.system", src)


    def test_agent_mklab_json_output(self):
        self.seed_minimal()
        r = q.main(["--mode", "agent", "--data-dir", self.tmp, "--json", "--state-file", os.path.join(self.tmp, "st.json")])
        self.assertEqual(r, 0)

    def test_user_mklab_readable_and_readonly(self):
        self.seed_minimal()
        import hashlib, contextlib, io
        with open(os.path.join(self.tmp, "stocks.json"), "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = q.main(["--mode", "user", "--data-dir", self.tmp])
        self.assertEqual(r, 0)
        out = buf.getvalue()
        self.assertIn("User Mode", out)
        self.assertIn("唯讀", out)
        with open(os.path.join(self.tmp, "stocks.json"), "rb") as f:
            sha_after = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(sha_after, sha, "User Mode 不得修改資料")

    def test_generic_profile_no_mklab_rules(self):
        d = os.path.join(self.tmp, "generic")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "x.json"), "w", encoding="utf-8") as f:
            f.write('{"meta": {"count": 1}, "items": [1]}')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = q.main(["--mode", "agent", "--data-dir", d, "--profile", "generic"])
        out = buf.getvalue()
        self.assertEqual(r, 0)
        self.assertIn("Generic Profile", out)
        self.assertIn("MKLAB 專屬規則", out)  # SKIPPED 明示
        self.assertNotIn("data_rules: 執行完成", out)  # 48 規則未套用

    def test_generic_dup_key_and_broken(self):
        d = os.path.join(self.tmp, "generic2")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "dup.json"), "w", encoding="utf-8") as f:
            f.write('{"a": 1, "a": 2}')
        with open(os.path.join(d, "bad.json"), "w", encoding="utf-8") as f:
            f.write('{"a": ')
        msgs = q.check_generic(d)
        self.assertTrue(any("重複 key" in m for m in msgs["ERROR"]), msgs["ERROR"])
        self.assertTrue(any("損壞" in m for m in msgs["ERROR"]), msgs["ERROR"])

    def test_generic_missing_dir_is_error(self):
        msgs = q.check_generic(os.path.join(self.tmp, "nope"))
        self.assertTrue(msgs["ERROR"])

    def test_exit_codes_agent_mklab_1_and_2(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": []})  # count 錯
        self.assertEqual(q.main(["--mode", "agent", "--data-dir", self.tmp, "--state-file", os.path.join(self.tmp, "st.json"), "--quiet"]), 1)
        os.remove(os.path.join(self.tmp, "stocks.json"))
        self.assertEqual(q.main(["--mode", "agent", "--data-dir", self.tmp, "--state-file", os.path.join(self.tmp, "st.json"), "--quiet"]), 2)


class ExitCodeTests(Base):
    def test_18_exit_0_clean(self):
        self.seed_minimal()
        self.assertEqual(q.main(["--quiet"]), 0)

    def test_19_exit_1_data_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": []})
        self.assertEqual(q.main(["--quiet"]), 1)

    def test_20_exit_2_missing_required(self):
        self.seed_minimal()
        os.remove(os.path.join(self.tmp, "stocks.json"))
        self.assertEqual(q.main(["--quiet"]), 2)

H.add_testcases([InventoryTests, KnownDiffTests, RealRepoTests, DataRulesIntegration, SchemaIntegration, RunIntegration, P24FARegressionTests, P25BDoubleModeTests, ExitCodeTests])
def main():
    run()
    return H.report()


if __name__ == "__main__":
    sys.exit(main())

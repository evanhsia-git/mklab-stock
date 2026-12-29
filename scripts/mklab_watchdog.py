#!/usr/bin/env python3
"""mklab-stock Watchdog — 品質哨兵×看門狗單檔整合主程式（2026-12-06 核准實作）。

整合來源（行為逐項保留，判斷不刪減不放寬）：
  - scripts/mklab_staleness_watch.sh（curl→HTTP 檢查→Exit 契約）→ fetch_online_snapshot()
  - scripts/mklab_staleness_check.py（v3 七大不變量）→ analyse() 原樣移植
  - scripts/quality_sentinel.py（P0 workday_gap／P1 selfheal／P2 health_summary）→ 原樣移植

新增保護（核准書 C 節）：
  - Git Guard：staged/unstaged/untracked=0、HEAD==origin/main、branch==main
  - Actions Guard：daily-update queued/in_progress 檢查＋本機管線 PID；查詢失敗＝停止自癒
  - flock 執行鎖：涵蓋整個生命週期（check/分類/自癒/verify）
  - verify_recovery()：遠端 commit＋Pages 版本＋重讀 stocks.json＋10 分上限
  - 三模式統一 JSON Schema（--mode check|selfheal|summary --json）
  - 直譯器固定：QA/管線一律用 venv python（修哨兵裸 python3 地雷）

新鮮度門檻（兩套並存，語義不同——scope_rules 登記表）：
  - MAX_LAG_DAYS=5：日曆日，線上快照 as_of 落後 → DATA_ERROR（看門狗語義）
  - SENTINEL_ALERT_WORKDAYS=3：工作日，停更自癒觸發門檻（哨兵語義）

Exit Code 契約（沿用看門狗 P1 修訂版）：
  0 = 檢查完成，無確定資料錯誤（ℹ️/⚠️ 資訊級不影響）
  1 = 發現確定資料完整性或品質錯誤（DATA_ERROR / FRESHNESS 資料級）
  2 = 必要監控程序無法完成（MONITORING FAILURE）
  schedule-audit 專用：status=partial 時 exit code=0 僅代表命令正常結束，ok=false；
  呼叫端必須檢查 JSON 的 status/ok，不能只依 exit code 判定覆蓋完整。

安全邊界（核准書六節）：自癒前 Git Guard＋Actions Guard＋來源預檢全過才執行；
資料語意問題（ROE/EPS/holdings）一律不自動修；QA 未過不推送。
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import http.client
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

# 成熟度觀察期由共用資料規則管理，避免 Watchdog／database_audit 門檻分岔。
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "skills", "data"))
from data_rules import (NEW_LISTED_GRACE_DAYS, NEW_LISTED_WINDOW_DAYS,
                          classify_new_listing_market_data)  # noqa: E402
from verify_no_close import NoTrading, fetch_table  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from watchdog_telegram import check_report  # noqa: E402

# ── 常數（兩套門檻並存＋環境）──
REPO = "/root/mklab-stock"
REPO_SLUG = "evanhsia-git/mklab-stock"  # GitHub owner/repo 預設值（gh api 用；旗標/環境變數可覆寫，見 resolve_runtime_paths）
# PR #165（35929bd）首次將 schedule-guard 納入 daily-update；用 Git ancestry 區分歷史 Run。
SCHEDULE_GUARD_INTRODUCED_SHA = "35929bd08e943013a4802045fdbac396859bded9"
ONLINE_URL = "https://evanhsia-git.github.io/mklab-stock/data/stocks.json"
REGISTRY_URL = "https://raw.githubusercontent.com/{slug}/main/data/reference/official-no-close-daily.json"
MAX_OFFICIAL_TABLES = 4                # 登錄檔未收錄時，單次最多直接查幾張官方日行情表
TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
MI_INDEX_URL = ("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                "?response=json&date={d}&type=ALLBUT0999")
TWSE_HOLIDAY_API = "https://www.twse.com.tw/holidaySchedule/holidaySchedule?date={year}"  # TWSE 官方市場開休市日期（查詢頁後端 JSON，stat=ok）
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
LOCK_PATH = "/tmp/mklab_watchdog.lock"
MAX_LAG_DAYS = 5                       # 舊日曆日門檻（保留供 JSON 欄位相容；停更判定已改工作日，見 trading_workday_gap）
SENTINEL_ALERT_WORKDAYS = 3            # 哨兵：工作日 → 停更告警門檻（⚠️ 非自癒授權，見下）
# ══ 自癒停用保護（核准書 P0：3 工作日只告警，不取得自動修復授權）══
# 自癒預設關閉：--mode selfheal 必須「同時」帶 --allow-selfheal（明確人工授權）才會執行；
# Cron/任何排程不得也不需帶此旗標——3 工作日門檻只觸發告警，不觸發寫入。
# 啟用流程：人工評估 → 明確核准 → 手動執行 --mode selfheal --allow-selfheal。
SELFHEAL_ENABLED = False               # 預設停用（本階段）；啟用需改此常數並經人工核准
CLI_ALLOW_SELFHEAL = "--allow-selfheal"  # 人工授權旗標（預設關閉，僅手動帶入）
VERIFY_WAIT_MAX_S = 600                # 修復驗證等待上限（10 分）
VERIFY_POLL_INTERVAL_S = 60
VENV_PY = "/root/venvs/quant/bin/python3"
PY = VENV_PY if os.path.exists(VENV_PY) else sys.executable  # 管線/QA 固定直譯器（修哨兵 #4 地雷）


def resolve_runtime_paths(cli_repo=None, cli_venv_py=None, cli_slug=None):
    """路徑參數化解析：命令列旗標 > 環境變數（MKLAB_REPO/MKLAB_VENV_PY/MKLAB_REPO_SLUG）> 預設常數。

    純函式（不改全域），供 main() 套用與單元測試；預設值維持本機 VPS 佈局，
    Actions/他機以旗標或環境變數覆寫，不需改碼（fork 友善）。
    """
    return {
        "repo": cli_repo or os.environ.get("MKLAB_REPO") or REPO,
        "venv_py": cli_venv_py or os.environ.get("MKLAB_VENV_PY") or VENV_PY,
        "repo_slug": cli_slug or os.environ.get("MKLAB_REPO_SLUG") or REPO_SLUG,
    }

VALID_SOURCES = ("TWSE", "TPEX")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLASS_DATA, CLASS_MON, CLASS_FRESH = "DATA_ERROR", "MONITORING", "FRESHNESS"

_mi_index_cache: "dict[str, bool | None]" = {}
TAIPEI_TZ = ZoneInfo("Asia/Taipei")


def taipei_now():
    """回傳帶 Asia/Taipei 時區的現在時間；不依賴 VPS 系統時區。"""
    return dt.datetime.now(TAIPEI_TZ)


def taipei_today():
    """所有市場日期判斷一律以台北日曆日為準。"""
    return taipei_now().date()


def freshness_reference_date(now=None):
    """盤前不把當日交易日計入已完成工作日；15:00 後才納入當日。"""
    now = now or taipei_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=TAIPEI_TZ)
    else:
        now = now.astimezone(TAIPEI_TZ)
    today = now.date()
    return today if now.time().replace(tzinfo=None) >= dt.time(15, 0) else today - dt.timedelta(days=1)


def resume_date_missed(corporate_action, today=None, now=None):
    """預定復牌日已過，或復牌日當天已過台股收盤時間仍未恢復行情。"""
    if not isinstance(corporate_action, dict):
        return False
    if corporate_action.get("status") not in ("pending", "planned"):
        return False
    raw = str(corporate_action.get("resume_date") or "").strip()
    if not ISO_RE.match(raw):
        return False
    try:
        resume_day = dt.date.fromisoformat(raw)
    except ValueError:
        return False
    today = today or taipei_today()
    if resume_day < today:
        return True
    if resume_day > today:
        return False
    now = now or taipei_now()
    if now.tzinfo is not None:
        now = now.astimezone(TAIPEI_TZ)
    return now.time().replace(tzinfo=None) >= dt.time(15, 0)


# ═══════════════ 線上快照（單一 HTTP 路徑）═══════════════

def fetch_online_snapshot(timeout=40):
    """原 watch.sh 邏輯：抓線上 stocks.json。回傳 (doc|None, http_code, raw_text)。

    HTTP 非 200 或空 → (None, code, "")：呼叫方歸 MONITORING，不得當資料錯誤（核准書風險 #9）。
    """
    try:
        req = urllib.request.Request(ONLINE_URL, headers={"Accept-Encoding": "identity", **UA})
        with urllib.request.urlopen(req, timeout=timeout) as f:
            raw = f.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return None, str(e.code), ""
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:60]}", ""
    if not raw.strip():
        return None, "200(空回應)", ""
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, "200(非 JSON)", f"{str(e)[:80]}"
    return doc, "200", raw


# ═══════════════ 來源公告日（check.py 原樣移植）═══════════════

def roc_to_iso(v):
    """民國日期（1151113）→ ISO（2026-11-13）。非 7 碼數字回 None。"""
    s = str(v or "").strip()
    if not s.isdigit() or len(s) != 7:
        return None
    try:
        return f"{int(s[:3]) + 1911:04d}-{int(s[3:5]):02d}-{int(s[5:7]):02d}"
    except ValueError:
        return None


def _num(v):
    if v in (None, "", "-", "--", "X"):
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def load_no_close_registry(timeout=30):
    """官方逐日核對結果 → {代號: 官方無收盤價或未列行情的日期集合}。

    先讀 GitHub main 的版本：行情取自線上，執行機器（如 VPS）的本機副本可能是舊的，
    只讀本機會把當天已核實的無成交誤報為待複查。讀不到才退回本機；兩者都讀不到回空字典。
    """
    def online():
        req = urllib.request.Request(REGISTRY_URL.format(slug=REPO_SLUG), headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return json.loads(f.read().decode("utf-8"))

    def local():
        with open(f"{REPO}/data/reference/official-no-close-daily.json", encoding="utf-8") as f:
            return json.load(f)

    for read in (online, local):
        try:
            return {sym: set(rec.get("no_close") or []) | set(rec.get("no_row") or [])
                    for sym, rec in read()["symbols"].items()}
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
            continue
    return {}


def confirm_no_close(doc, no_close):
    """登錄檔尚未收錄的無收盤價標的，直接查官方當日全市場表；回傳補上核實結果的新字典。

    只採用官方表「有該代號、但沒有收盤價」的結果。抓取失敗、表格不完整、查無該代號，
    或官方其實有收盤價（＝我方漏抓）都不補，維持待複查。
    """
    pending = {}
    for r in doc.get("stocks") or []:
        sym, src, day = r.get("sym"), r.get("source"), str(r.get("price_asof") or "")
        if (r.get("price") in (None, 0) and r.get("trading_status") != "suspended"
                and src in VALID_SOURCES and ISO_RE.match(day) and day not in no_close.get(sym, ())):
            pending.setdefault((src, day), []).append(sym)
    out = dict(no_close)
    # 新日期優先並限制張數，避免異常資料讓檢查跑太久
    for src, day in sorted(pending, key=lambda k: k[1], reverse=True)[:MAX_OFFICIAL_TABLES]:
        try:
            table = fetch_table(src, day, attempts=2)
        except (RuntimeError, NoTrading):
            continue
        for sym in pending[(src, day)]:
            if sym in table and table[sym] is None:
                out[sym] = set(out.get(sym, ())) | {day}
    return out


def fetch_source_dates(timeout=30):
    """取各來源公告的最新資料日與最新日逐檔成交快照；逐來源記錄健康狀態。

    回傳 {"TWSE": date|None, "TPEX": date|None,
          "feed": {src: {code: close}},
          "health": {src: {"ok": bool, "error": str|None, "rows": int, "dates_seen": [...]}}}
    任一來源失敗不影響另一來源；錯誤分類：HTTP/連線/逾時/空回應/非 JSON/無有效日期。
    """
    out = {"TWSE": None, "TPEX": None,
           "feed": {"TWSE": {}, "TPEX": {}}, "health": {}}
    for key, url in (("TWSE", TWSE_URL), ("TPEX", TPEX_URL)):
        h = {"ok": False, "error": None, "rows": 0, "dates_seen": []}
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as f:
                raw = f.read().decode("utf-8", "ignore")
            try:
                rows = json.loads(raw)
            except json.JSONDecodeError as e:
                h["error"] = f"回應非合法 JSON（{str(e)[:60]}；前 40 字元={raw[:40]!r}）"
                out["health"][key] = h
                continue
            if not isinstance(rows, list):
                h["error"] = f"回應非陣列（型別 {type(rows).__name__}）"
                out["health"][key] = h
                continue
            if not rows:
                h["error"] = "空回應（0 列）"
                out["health"][key] = h
                continue
            h["rows"] = len(rows)
            dates = [roc_to_iso(r.get("Date")) for r in rows]
            valid = [x for x in dates if x]
            if not valid:
                sample = [str((r or {}).get("Date"))[:24] for r in rows[:3]]
                h["error"] = f"全部 {len(rows)} 列無有效日期（樣本 Date={sample}）"
                out["health"][key] = h
                continue
            out[key] = max(valid)
            h["dates_seen"] = sorted(set(valid))[-3:]
            feed = {}
            for r in rows:
                code = str(r.get("Code") or r.get("SecuritiesCompanyCode") or "").strip()
                if code:
                    feed[code] = _num(r.get("ClosingPrice") or r.get("Close"))
            out["feed"][key] = feed
            h["ok"] = True
        except urllib.error.HTTPError as e:
            h["error"] = f"HTTP {e.code}"
        except urllib.error.URLError as e:
            h["error"] = f"連線失敗：{getattr(e, 'reason', e)}"
        except Exception as e:  # noqa: BLE001 逾時/其他
            h["error"] = f"{type(e).__name__}: {str(e)[:80]}"
        out["health"][key] = h
    return out


def mi_index_has_date(d_iso, timeout=30):
    """MI_INDEX 指定日是否有個股行情（>500 列）＝快照滯後備援的合法來源證據。"""
    d = d_iso.replace("-", "")
    if d in _mi_index_cache:
        return _mi_index_cache[d]
    ok = None
    try:
        req = urllib.request.Request(MI_INDEX_URL.format(d=d), headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as f:
            raw = json.loads(f.read().decode("utf-8", "ignore"))
        if isinstance(raw, dict) and raw.get("stat") == "OK":
            ok = any(len(t.get("data") or []) > 500 for t in (raw.get("tables") or []))
        else:
            ok = False
    except Exception:  # noqa: BLE001
        ok = None
    _mi_index_cache[d] = ok
    return ok


def source_of(rec):
    """P1-D：僅接受明確定義的來源；未知 → UNKNOWN（不預設歸 TPEX）。"""
    s = rec.get("source")
    return s if s in VALID_SOURCES else "UNKNOWN"


def _tpex_traded_on_latest(feed_tpex: dict, sym: str) -> bool | None:
    if not feed_tpex:
        return None
    if sym not in feed_tpex:
        return False
    c = feed_tpex.get(sym)
    return bool(c is not None and c > 0)


# ═══════════════ 七大不變量（analyse 原樣移植；判斷不刪減不放寬）═══════════════

def analyse(doc, src_dates=None, today=None, now=None, holidays_by_year=None, no_close=None):
    """回傳 (lines, data_errors, mon_warns, monitoring_failure, stale)。

    data_errors：確定資料錯誤；mon_warns：監控降級警告；
    monitoring_failure：關鍵來源全部不可判定；stale：扣除週末與休市日後工作日落後
    超過 SENTINEL_ALERT_WORKDAYS（3 個工作日）。休市日曆不可用/未覆蓋判定區間時
    降級為 mon_warns（MONITORING），stale=False——不以日曆日誤判假警報。
    holidays_by_year：測試注入 {year: (holiday_set, known_start, known_end)|None}；None＝自動查證。
    """
    m = doc.get("meta", {}) if isinstance(doc, dict) else {}
    stocks = doc.get("stocks", []) if isinstance(doc, dict) else []
    now = now or taipei_now()
    freshness_today = today if today is not None else freshness_reference_date(now)
    today = today or taipei_today()
    errs: list[str] = []
    mon_warns: list[str] = []

    # ── P1-C：meta.count 完整性 ──
    raw_cnt = m.get("count", None)
    actual = len(stocks)
    if "count" not in m or raw_cnt is None:
        errs.append(f"❌ meta.count 缺漏（實際 {actual} 筆）——無法核對宣告檔數")
    elif isinstance(raw_cnt, bool) or not isinstance(raw_cnt, (int, float)):
        errs.append(f"❌ meta.count 非數字（值={raw_cnt!r}，實際 {actual} 筆）")
    elif int(raw_cnt) != actual:
        errs.append(f"❌ meta.count {int(raw_cnt)} ≠ 實際 {actual} 筆")

    # ── P1-E：as_of 有效性 ──
    as_of = str(m.get("as_of") or "").strip()
    asof_d = None
    if not as_of:
        errs.append("❌ meta.as_of 空白或缺漏——舊價/落後/一致性檢查無法執行")
    elif not ISO_RE.match(as_of):
        errs.append(f"❌ meta.as_of 非有效 ISO 日期（值={as_of!r}）——舊價/落後檢查無法執行")
    else:
        try:
            asof_d = dt.date.fromisoformat(as_of)
        except ValueError:
            errs.append(f"❌ meta.as_of 非有效日期（值={as_of!r}，如 2026-13-40）")
    if asof_d is not None and asof_d > today:
        errs.append(f"❌ meta.as_of {as_of} 新於今日 {today.isoformat()}（不可能，必為真錯）")

    lag = (today - asof_d).days if asof_d is not None else None

    # ── 逐來源分組（含 UNKNOWN）──
    # P1 修正（核准書四節）：先對**全部商品**（不論有無 price_asof）檢查 source——
    # 興櫃/創櫃等非法市場來源不得因缺行情逃過攔截；合法預上市商品照常進成熟度分類。
    unknown_all = sorted(s["sym"] for s in stocks if source_of(s) == "UNKNOWN")
    if unknown_all:
        errs.append(f"❌ UNKNOWN source {len(unknown_all)} 檔（不預設歸 TPEX；興櫃/創櫃不得混入上市櫃資料）: "
                    f"{unknown_all[:5]}")
    groups: dict = {s: {} for s in VALID_SOURCES}
    groups["UNKNOWN"] = {}
    for s in stocks:
        d = s.get("price_asof")
        if not d:
            continue
        groups.setdefault(source_of(s), {}).setdefault(str(d), []).append(s)

    lines = [f"mklab-stock 資料檢查｜線上 as_of={as_of or '?'}｜{actual} 檔｜落後 {lag if lag is not None else '無法判定'} 天"]
    pa = m.get("price_asof_counts") or {}
    if pa:
        lines.append("price_asof 分布：" + ", ".join(
            f"{k}×{v}" for k, v in sorted(pa.items(), key=lambda x: str(x[0]), reverse=True)))

    # ── 來源比對 ──
    feed = (src_dates or {}).get("feed") or {}
    health = (src_dates or {}).get("health") or {}
    parts = []
    src_ok_n = 0
    if src_dates:
        for src in VALID_SOURCES:
            h = health.get(src) or {}
            sd = src_dates.get(src)
            if not sd:
                parts.append(f"{src}=取不到（{h.get('error', '未知原因')}）")
                mon_warns.append(f"{src}_unavailable")
                lines.append(f"　 ⚠️ MONITORING: {src} 來源取不到（{h.get('error', '未知原因')}）"
                             f"——內部檢查照跑，不判定為股票資料錯誤")
                continue
            src_ok_n += 1
            parts.append(f"{src} 公告 {sd}／記錄 {max(sorted(groups[src]), default='無')}"
                         f"（健康：{h.get('rows', 0)} 列，日期集合 {h.get('dates_seen', [])}）")
            if not groups[src]:
                continue
            mine = sorted(groups[src], reverse=True)
            if mine[0] > sd:
                bad = [r["sym"] for r in groups[src][mine[0]][:5]]
                if src == "TWSE" and mi_index_has_date(mine[0]) is True:
                    lines.append(f"　 ℹ️ {src} 記錄 {mine[0]} 新於 STOCK_DAY_ALL 公告 {sd}，"
                                 f"但 MI_INDEX {mine[0]} 已有個股行情（快照滯後備援，合法）：{bad}")
                else:
                    errs.append(f"❌ {src} 宣稱比公告日更新的日期 {mine[0]} > {sd}：{bad}")
            suspended, unexplained, no_trade, resume_due, not_quoted = [], [], [], [], []
            for d, recs in groups[src].items():
                if asof_d is None or d >= as_of:
                    continue
                for r in recs:
                    ca = r.get("corporate_action") or {}
                    if resume_date_missed(ca, today=today, now=now):
                        resume_due.append(f"{r.get('sym')}(預定復牌 {ca.get('resume_date')})")
                        continue
                    halted = ca.get("halt_from") or r.get("suspended_reason") == "halt"
                    if not halted and r.get("price") is None and as_of in (no_close or {}).get(r.get("sym"), ()):
                        not_quoted.append(f"{r.get('sym')}({d})")
                    elif r.get("trading_status") == "suspended" or r.get("price") is None:
                        suspended.append(f"{r.get('sym')}({d})")
                    elif (src == "TPEX"
                          and _tpex_traded_on_latest(feed.get("TPEX") or {}, r.get("sym")) is False):
                        no_trade.append(f"{r.get('sym')}({d})")
                    else:
                        unexplained.append(f"{r.get('sym')}({d})")
            if resume_due:
                errs.append(f"❌ {src} 已到預定復牌日但仍無新行情 {len(resume_due)} 檔：{', '.join(sorted(resume_due)[:5])}")
            if suspended:
                lines.append(f"　 ℹ️ {src} 停牌保留最後成交日：{', '.join(sorted(suspended)[:5])}"
                             + (f" 等 {len(suspended)} 檔" if len(suspended) > 5 else ""))
            if not_quoted:
                lines.append(f"　 ℹ️ {src} {as_of} 官方無成交，保留最後成交日 {len(not_quoted)} 檔："
                             f"{', '.join(sorted(not_quoted)[:5])}")
            if no_trade:
                lines.append(f"　 ℹ️ {src} 最新公告日無成交，保留最後成交日 {len(no_trade)} 檔："
                             f"{', '.join(sorted(no_trade)[:5])}")
            if unexplained:
                errs.append(f"❌ {src} 有 {len(unexplained)} 檔仍在交易卻持有較舊價格"
                            f"（{as_of} 之前）：{sorted(unexplained)[:5]}")
        # ── P1-B：同來源日期一致性 ──
        for src in VALID_SOURCES:
            ds = groups[src]
            if len(ds) > 1:
                detail = ", ".join(f"{d}×{len(recs)}" for d, recs in sorted(ds.items(), reverse=True))
                lines.append(f"　 ℹ️ {src} 同來源 {len(ds)} 個 price_asof 日期：{detail}"
                             f"（<as_of 者已逐檔分類：停牌/無成交=ℹ️，仍交易持舊價=❌）")
        if asof_d is None and stocks:
            lines.append("　 ⚠️ MONITORING: as_of 無效——舊價一致性檢查已跳過（資料錯誤已列）")
        lines.append("來源公告日：" + "、".join(parts))
    else:
        lines.append("（來源公告日取不到，跳過來源比對，只檢查內部一致性）")
        mon_warns.append("all_sources_unavailable")

    gap_wd, cal_unknown = (None, False)
    if asof_d is not None:
        gap_wd, cal_unknown = trading_workday_gap(asof_d, freshness_today, holidays_by_year)
    stale = bool(gap_wd is not None and gap_wd > SENTINEL_ALERT_WORKDAYS)
    if cal_unknown:
        mon_warns.append("trading_calendar_unavailable: 休市日曆（TWSE 官方端點與專案交易日曆）"
                         "無法覆蓋判定區間——停更判定降級 MONITORING，不得以日曆日誤判為資料錯誤")
        lines.append("　 ⚠️ MONITORING: 休市日曆不可用/未覆蓋判定區間，停更工作日判定跳過（不誤判資料錯誤）")
    lines.extend(errs)
    if stale:
        lines.append(f"❌ 資料落後 {lag} 天（扣除週末與休市後 {gap_wd} 個工作日，超過門檻 "
                     f"{SENTINEL_ALERT_WORKDAYS} 個工作日），請檢查 GitHub Actions daily-update 是否失敗")
    monitoring_failure = bool(src_dates is not None and src_ok_n == 0 and stocks)
    return lines, errs, mon_warns, monitoring_failure, stale


# ═══════════════ 新鮮度（哨兵 P0：工作日門檻——與 MAX_LAG_DAYS 語義不同並存）═══════════════

# ═══════════════ 休市日曆（TWSE 官方端點為主；查證 2026-12-13）═══════════════
# 來源階梯：(1) TWSE 官方「市場開休市日期」查詢後端 JSON（holidaySchedule，stat=ok）
# (2) 專案既有 data/reference/trade-calendar.json（官方 STOCK_DAY 月表交叉驗證
#     PROXY_CROSSCHECKED）備援；兩者皆不可用/未覆蓋區間 → 未知，判定降級 MONITORING，
#     絕不以日曆日誤判停更（fail-closed 的反向保護：讀不到日曆不誤發假警報）。

_HOLIDAY_CACHE = {}


def _parse_twse_holidays(doc):
    """解析 TWSE holidaySchedule 回應 → 休市日期集合（date）或 None（格式不符）。

    列含「開始交易日/最後交易日」標記者為交易日（不列入休市），其餘列（節慶名或
    「市場無交易，僅辦理結算交割作業」）皆為休市日，逐日列出（含週末與補假）。
    """
    if not isinstance(doc, dict) or doc.get("stat") != "ok" or not isinstance(doc.get("data"), list):
        return None
    out = set()
    for row in doc["data"]:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        name = str(row[1] or "")
        if "開始交易" in name or "最後交易" in name:
            continue
        try:
            out.add(dt.date.fromisoformat(str(row[0])[:10]))
        except ValueError:
            continue
    return out if len(doc["data"]) >= 5 else None


def fetch_twse_holidays(year, timeout=10):
    """TWSE 官方端點取該年休市日集合；任何失敗回 None（呼叫端備援/降級）。結果快取（含失敗）。"""
    if year in _HOLIDAY_CACHE:
        return _HOLIDAY_CACHE[year]
    result = None
    try:
        req = urllib.request.Request(TWSE_HOLIDAY_API.format(year=year), headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — 固定官方端點
            doc = json.loads(resp.read().decode("utf-8", "replace"))
        parsed = _parse_twse_holidays(doc)
        if parsed is not None:
            parsed = {d for d in parsed if d.year == year}
            result = parsed if parsed else None
    except Exception:  # noqa: BLE001 — 年度查詢失敗＝未知，交備援/降級處理
        result = None
    _HOLIDAY_CACHE[year] = result
    return result


def _project_calendar_holidays(year, repo=None):
    """備援：專案交易日曆推導該年休市日（工作日且非交易日），回 (set, known_start, known_end) 或 None。

    已知區間＝該年與日曆涵蓋（首末交易日）的交集；區間外日期不可宣稱已知（降級 MONITORING）。
    repo 供其他腳本指定 repo 根目錄；未指定沿用 REPO。
    """
    try:
        with open(os.path.join(repo or REPO, "data", "reference", "trade-calendar.json"),
                  encoding="utf-8") as f:
            doc = json.load(f)
        days = sorted(str(d)[:10] for d in ((doc.get("tw") or {}).get("trading_days") or []) if d)
        td = set(days)
        if not days:
            return None
        lo = max(dt.date(year, 1, 1), dt.date.fromisoformat(days[0]))
        hi = min(dt.date(year, 12, 31), dt.date.fromisoformat(days[-1]))
        if lo > hi:
            return None
        hol, cur = set(), lo
        while cur <= hi:
            if cur.weekday() < 5 and cur.isoformat() not in td:
                hol.add(cur)
            cur += dt.timedelta(days=1)
        return hol, lo, hi
    except Exception:  # noqa: BLE001 — 日曆檔缺漏/損壞＝未知
        return None


def holiday_knowledge(year, holidays_by_year=None, repo=None):
    """該年休市日知識：回 (holiday_set, known_start, known_end)；無法覆蓋回 None。

    holidays_by_year 為測試注入（{year: 上述 tuple 或 None}），直接取用不連網。
    repo 為備援日曆所在的 repo 根目錄，未指定沿用 REPO。
    """
    if holidays_by_year is not None:
        return holidays_by_year.get(year)
    twse = fetch_twse_holidays(year)
    if twse is not None:
        return twse, dt.date(year, 1, 1), dt.date(year, 12, 31)
    return _project_calendar_holidays(year, repo)


def trading_workday_gap(asof_d, today, holidays_by_year=None):
    """asof（不含）→ today（含）間扣除週末與休市日的工作日數。

    回 (gap, unknown)：任一工作日落在休市日曆未知區間 → (None, True)，
    呼叫端必須降級 MONITORING，不得以日曆日或未扣除假日的工作日替代判定。
    """
    n, cur, cache = 0, asof_d, {}
    while cur < today:
        cur += dt.timedelta(days=1)
        if cur.weekday() >= 5:
            continue
        if cur.year not in cache:
            cache[cur.year] = holiday_knowledge(cur.year, holidays_by_year)
        know = cache[cur.year]
        if know is None or not (know[1] <= cur <= know[2]):
            return None, True
        if cur not in know[0]:
            n += 1
    return n, False


def workday_gap(asof_str, today=None, holidays_by_year=None, now=None):
    """已完成交易工作日數；預設盤前排除當日，15:00 後納入當日。

    解析失敗回大值（保守告警，既有契約）；日曆未知回 None（呼叫端降級 MONITORING）。
    測試或明確呼叫傳入 today 時，沿用指定日期，不套用時段推算。
    """
    try:
        d = dt.date.fromisoformat(str(asof_str)[:10])
    except (ValueError, TypeError):
        return SENTINEL_ALERT_WORKDAYS + 1
    today = today if today is not None else freshness_reference_date(now)
    gap, unknown = trading_workday_gap(d, today, holidays_by_year)
    return None if unknown else gap


# ═══════════════ Git Guard（核准書二-1）═══════════════

def check_repo_status(fresh_fetch=True):
    """Git 狀態檢查（核准書六節）：先 git fetch 更新 origin/main 參照（失敗→safe=False）。

    回傳 dict：safe(bool)、staged/unstaged/untracked 明細、head、branch、同步。
    """
    out = {"safe": False, "staged": [], "unstaged": [], "untracked": [],
           "head": None, "origin_main": None, "branch": None, "errors": [], "fetch_ok": None}
    def _git(*a):
        return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, timeout=60)
    if fresh_fetch:
        fr = _git("fetch", "origin", "main")
        if fr.returncode != 0:
            out["errors"].append(f"git fetch origin main 失敗（origin/main 參照可能過期，停止自癒）: "
                                 f"{fr.stderr.strip()[:80]}")
            out["fetch_ok"] = False
            return out
        out["fetch_ok"] = True
    st = _git("status", "--porcelain")
    if st.returncode != 0:
        out["errors"].append(f"git status 失敗: {st.stderr.strip()[:80]}")
        return out
    for l in st.stdout.splitlines():
        if not l:
            continue
        x, y, path = l[0], l[1], l[3:]
        if l.startswith("??"):
            out["untracked"].append(path)
        else:
            if x not in (" ", ""):
                out["staged"].append(l)
            if y not in (" ", ""):
                out["unstaged"].append(l)
    head = _git("rev-parse", "HEAD")
    origin = _git("rev-parse", "origin/main")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    out["head"] = head.stdout.strip()[:12] if head.returncode == 0 else None
    out["origin_main"] = origin.stdout.strip()[:12] if origin.returncode == 0 else None
    out["branch"] = branch.stdout.strip() if branch.returncode == 0 else None
    if head.returncode != 0 or origin.returncode != 0:
        out["errors"].append("git rev-parse 失敗")
        return out
    if out["branch"] != "main":
        out["errors"].append(f"分支非 main（{out['branch']}）")
    if out["head"] != out["origin_main"]:
        out["errors"].append(f"HEAD {out['head']} ≠ origin/main {out['origin_main']}")
    if out["staged"] or out["unstaged"]:
        out["errors"].append(f"工作目錄不潔：staged {len(out['staged'])}／unstaged {len(out['unstaged'])}")
    if out["untracked"]:
        # Guardian 自身執行狀態（鎖檔在 /tmp 不在 repo）——repo 內 untracked 一律視為不明資料
        out["errors"].append(f"未追蹤檔案 {len(out['untracked'])} 個（不可自動覆蓋或提交）: {out['untracked'][:4]}")
    out["safe"] = not out["errors"]
    return out


# ═══════════════ Actions Guard（核准書二-3：查詢失敗＝停止，不可當沒工作）═══════════════

def check_actions_running():
    """檢查 daily-update queued/in_progress（僅 workflow runs 查詢，不再查本機管線）。

    回傳 dict：busy(bool)、reason、checked(bool)。gh 查詢失敗→checked=False（停止自癒，fail-closed）。
    本機 pgrep 管線檢查已移除：排程遷移至 GitHub Actions 後本機程序與資料管線無關，
    且 Actions 執行環境無 VPS 本機管線可查（保留查詢失敗 fail-closed 語義不變）。
    """
    out = {"busy": False, "checked": False, "reason": "", "runs": []}
    try:
        r = subprocess.run(["gh", "run", "list", "-R", REPO_SLUG,
                            "--workflow", "daily-update.yml", "--status", "in_progress",
                            "--json", "databaseId,createdAt", "--limit", "5"],
                           capture_output=True, text=True, timeout=20, cwd=REPO)
        r2 = subprocess.run(["gh", "run", "list", "-R", REPO_SLUG,
                             "--workflow", "daily-update.yml", "--status", "queued",
                             "--json", "databaseId,createdAt", "--limit", "5"],
                            capture_output=True, text=True, timeout=20, cwd=REPO)
    except subprocess.TimeoutExpired:
        out["reason"] = "gh 查詢逾時（20s）——fail-closed，查詢失敗不得當成沒有工作執行"
        return out
    if r.returncode != 0 or r2.returncode != 0:
        out["reason"] = (f"gh 查詢失敗（in_progress rc={r.returncode}, queued rc={r2.returncode}）"
                         f"{(r.stderr or r2.stderr).strip()[:80]}")
        return out  # checked=False → 停止自癒
    try:
        runs = json.loads(r.stdout or "[]") + json.loads(r2.stdout or "[]")
    except json.JSONDecodeError:
        out["reason"] = "gh 回應非 JSON"
        return out
    out["checked"] = True
    out["runs"] = [str(x.get("databaseId")) for x in runs]
    if runs:
        out["busy"] = True
        out["reason"] = f"daily-update 執行中/排隊中 {len(runs)} 筆（run {out['runs'][:3]}）"
    return out


# ═══════════════ 新上市（櫃）商品成熟度——股票與 ETF 共用（核准書補充；僅用現有欄位，不猜測不補值）═══════════════


# ═══════════════ GitHub Actions 排程派發稽核（唯讀；不推測漏跑）═══════════════
SCHEDULE_AUDIT_WINDOWS = {
    "30 22 * * 1-5": ({2, 3, 4, 5, 6}, 6 * 60 + 30, 7 * 60 + 30),
    "30 9 * * 1-5": ({1, 2, 3, 4, 5}, 17 * 60 + 30, 18 * 60 + 30),
    "30 10 * * 6,0": ({6, 7}, 18 * 60 + 30, 19 * 60 + 30),
    "0 13 * * *": ({1, 2, 3, 4, 5, 6, 7}, 21 * 60, 22 * 60),
    "0 15 * * 1-5": ({1, 2, 3, 4, 5}, 23 * 60, 24 * 60),
    "0 1 1 * *": ({1, 2, 3, 4, 5, 6, 7}, 0, 24 * 60),
}
# PR #165 merged at 2026-12-16 14:55:13 Asia/Taipei.
# Do not retrospectively audit expected slots from before Guard rollout.
SCHEDULE_AUDIT_START_AT = dt.datetime.fromisoformat("2026-12-16T14:55:13+08:00")
# 次要班次：17:30 主班之外的監控／補跑班。缺班時只警示，不列為異常（補跑班由 due-gate 負責；
# 資料是否新鮮由 check 模式的 freshness 檢查把關）。主班（30 9／30 22／30 10）缺班仍為 MISSING。
SECONDARY_SCHEDULES = {"0 13 * * *", "0 15 * * 1-5"}
# 補跑班（改由 due-gate 決定，任意時段可執行；台北平日 09–15 盤中除外）。
CATCHUP_SCHEDULES = {"0 13 * * *", "0 15 * * 1-5"}
# 主班晚到時 guard 以此標記放行，僅執行 due-gate 判定到期的子任務。
LATE_DUE_MARKER = "; late-due-only"
# 已改名的 cron：歷史 Run 的 log 仍記錄舊字串，稽核時對應到現行班次，避免誤報 MONITORING_FAILURE。
LEGACY_SCHEDULE_ALIASES = {"0 15 * * 0-4": "0 15 * * 1-5"}
# 一個預期班次的認領窗口：自 expected_at 起 24 小時內建立的 Run 都屬於該班次。
# 舊版以「同一曆日」比對，導致延遲至隔日凌晨建立的 Run 被誤判為 MISSING。
SLOT_CLAIM_WINDOW = dt.timedelta(hours=24)
# GitHub 延遲 3～11 小時屬常態（2026-12-16～22 實測最長 11.4 小時）；超過此時間仍無 Run 才算漏班。
MISSING_GRACE = dt.timedelta(hours=12)
# 每天都有 21:00 班次，加上 GitHub 延遲仍應在此時間內看到新 Run；更舊代表清單可能是過期快取。
RUN_LIST_STALE_AFTER = dt.timedelta(hours=36)
RUN_FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
AUX_JOBS = {"p3-untreaded-audit", "follow-up"}  # 不更新行情的工作；單獨失敗不代表資料沒更新


def parse_schedule_from_run_log(log_text):
    found = set()
    for pattern in (r"\bSCHEDULE:\s*([^\r\n]+)",
                    r"\bSCHED=([^\r\n]+)",
                    r"""echo\s+["']sched=([^"']+)["'](?:\s*>>.*)?"""):
        found.update(x.strip().strip("\"'") for x in re.findall(pattern, log_text or ""))
    found.discard("")
    if len(found) == 1:
        return next(iter(found))
    if not found:
        return None
    return "__CONFLICTING_SCHEDULES__"

def parse_schedule_guard_result(log_text):
    matches = re.findall(r"\[schedule-guard\]\s+allowed=(true|false)", log_text or "")
    if not matches:
        return None
    if len(set(matches)) != 1:
        return "conflict"
    return matches[-1] == "true"


def parse_schedule_guard_window(log_text):
    """Read the exact window evaluated by this Run's own schedule-guard version.

    The workflow policy can change between commits. Comparing a historical Run
    against today's SCHEDULE_AUDIT_WINDOWS creates false GUARD_RESULT_CONFLICTs.
    The guard log already records its Taipei timestamp, weekday and window.
    """
    pattern = (
        r"now=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*?"
        r"dow=(\d).*?window=(\d{4})-(\d{4})"
    )
    matches = re.findall(pattern, log_text or "")
    if not matches:
        return None
    if len(set(matches)) != 1:
        return "conflict"
    timestamp, weekday, start, end = matches[0]
    try:
        local = dt.datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=ZoneInfo("Asia/Taipei"))
        start_minute, end_minute = int(start), int(end)
        if not (0 <= start_minute <= 1439 and 1 <= end_minute <= 1440
                and start_minute < end_minute):
            return "conflict"
        if local.isoweekday() != int(weekday):
            return "conflict"
    except (TypeError, ValueError):
        return "conflict"
    return (local, int(weekday), start_minute, end_minute)


# 已停用的 cron：歷史 Run 仍會出現在查詢結果，不得當成未知排程告警。
RETIRED_SCHEDULES = {"15 11 * * 1-5"}


def audit_schedule_run(run, log_text):
    schedule = parse_schedule_from_run_log(log_text)
    schedule = LEGACY_SCHEDULE_ALIASES.get(schedule, schedule)
    result = {"run_id": str(run.get("databaseId", "")), "created_at": run.get("createdAt"),
              "schedule": schedule, "run_status": run.get("status"),
              "run_conclusion": run.get("conclusion"),
              "guard_allowed": parse_schedule_guard_result(log_text),
              "classification": "MONITORING_FAILURE", "note": ""}
    if not schedule or schedule == "__CONFLICTING_SCHEDULES__":
        result["note"] = "log 缺少唯一且可辨識的原始 schedule"
        return result
    if schedule in RETIRED_SCHEDULES:
        result["classification"] = "RETIRED"
        result["note"] = "已停用的班次（僅歷史紀錄）"
        return result
    spec = SCHEDULE_AUDIT_WINDOWS.get(schedule)
    if not spec:
        result["note"] = "schedule 不在已知 daily-update 排程白名單"
        return result
    if result["guard_allowed"] == "conflict":
        result["note"] = "log 中 Guard 結果互相矛盾"
        return result
    try:
        created = dt.datetime.fromisoformat(str(run["createdAt"]).replace("Z", "+00:00"))
        if created.tzinfo is None:
            raise ValueError("createdAt 缺少時區")
        local = created.astimezone(ZoneInfo("Asia/Taipei"))
    except (KeyError, TypeError, ValueError):
        result["note"] = "Run createdAt 缺失或格式無效"
        return result
    # Prefer the window and timestamp recorded by the exact workflow revision
    # that executed this Run. Current constants are only a fallback for older
    # logs that predate the structured guard reason.
    guard_window = parse_schedule_guard_window(log_text)
    if guard_window == "conflict":
        result["note"] = "schedule-guard log 的時間／窗口證據互相矛盾"
        return result
    if guard_window is not None:
        guard_time, guard_weekday, start_minute, end_minute = guard_window
        days = {guard_weekday}
        local = guard_time
    else:
        days, start_minute, end_minute = spec
    minute = local.hour * 60 + local.minute
    in_window = local.isoweekday() in days and start_minute <= minute < end_minute
    result["taipei_created_at"] = local.isoformat()
    result["in_allowed_window"] = in_window
    if guard_window is not None:
        result["guard_evaluated_at"] = local.isoformat()
        result["guard_window"] = f"{start_minute:04d}-{end_minute:04d}"
    # 補跑班：guard 放行即為 CATCHUP_EXECUTED（良性）；攔截且 workflow success 為 DELAYED_NOOP。
    if schedule in CATCHUP_SCHEDULES and result["run_conclusion"] == "success" and result["guard_allowed"] is not None:
        result["classification"] = "CATCHUP_EXECUTED" if result["guard_allowed"] else "DELAYED_NOOP"
        result["note"] = "補跑班依 due-gate 判定執行（任意時段，台股盤中除外）" if result["guard_allowed"] else "補跑班被 Guard 攔截並以成功 no-op 結束（非故障）"
        return result
    if (not in_window and result["guard_allowed"] is True
            and result["run_conclusion"] == "success" and LATE_DUE_MARKER in (log_text or "")):
        result["classification"] = "CATCHUP_EXECUTED"
        result["note"] = "主班晚到；Guard 放行並依 due-gate 判定執行（不代表資料完整）"
        return result
    if in_window:
        if result["guard_allowed"] is None:
            result["note"] = "Run 位於允許窗口內，但 log 缺少 Guard 結果；無法確認 Guard 是否執行"
        elif result["guard_allowed"] is False:
            result["classification"] = "GUARD_RESULT_CONFLICT"
            result["note"] = "Run 建立時間位於允許窗口，但 Guard 記錄 allowed=false"
        else:
            result["classification"] = "IN_WINDOW"
            result["note"] = "Run 建立時間位於既有允許窗口；不代表資料完整"
    elif result["guard_allowed"] is False and result["run_conclusion"] == "success":
        # 延遲的排程被 Guard 攔截，但 workflow 以成功 no-op 結束（daily-update 的設計）。
        # 這不是故障：不得列為異常，資料由同日補跑班次（21:00／23:00）與 due-gate 負責。
        result["classification"] = "DELAYED_NOOP"
        result["note"] = "Run 延遲至允許窗口外；Guard 攔截並以成功 no-op 結束（非故障）"
    elif result["guard_allowed"] is False:
        result["classification"] = "OUT_OF_WINDOW_BLOCKED"
        result["note"] = "Run 位於允許窗口外，Guard 已攔截；資料更新 Job 不應視為成功"
    elif result["guard_allowed"] is True:
        result["classification"] = "OUT_OF_WINDOW_EXECUTED"
        result["note"] = "Run 位於允許窗口外但 Guard 記錄允許；需人工調查"
    else:
        result["classification"] = "OUT_OF_WINDOW_GUARD_UNKNOWN"
        result["note"] = "Run 位於允許窗口外，且 log 沒有 Guard 結果；不能確認是否攔截"
    return result


def evaluate_expected_schedules(now, audited_runs, incomplete_runs=None, lookback_days=3, audit_start_at=None):
    """Compare expected Taipei schedule occurrences with observed GitHub Runs.

    Only occurrences whose existing schedule-guard window has elapsed can be
    classified MISSING. Incomplete Runs are held as PENDING, never called missing.
    This is metadata/log-only and does not trigger or repair data workflows.
    """
    tz = ZoneInfo("Asia/Taipei")
    if now.tzinfo is None:
        raise ValueError("now 必須包含時區")
    local_now = now.astimezone(tz)
    incomplete_runs = incomplete_runs or []
    occurrences = []
    for days_back in range(max(0, int(lookback_days)), -1, -1):
        day = local_now.date() - dt.timedelta(days=days_back)
        for schedule, (days, start_minute, end_minute) in SCHEDULE_AUDIT_WINDOWS.items():
            if day.isoweekday() not in days:
                continue
            if schedule == "0 1 1 * *" and day.day != 1:
                continue
            start_at = dt.datetime.combine(day, dt.time(), tzinfo=tz) + dt.timedelta(minutes=start_minute)
            end_at = dt.datetime.combine(day, dt.time(), tzinfo=tz) + dt.timedelta(minutes=end_minute)
            if schedule == "0 1 1 * *":
                # Monthly cron: GitHub may delay dispatch into the following Taipei day.
                end_at += dt.timedelta(days=1)
            # Pre-rollout Runs are intentionally classified as legacy; exclude
            # their expected slots rather than reporting false MISSING incidents.
            if audit_start_at is not None and start_at < audit_start_at:
                continue
            occurrences.append((start_at, end_at, schedule))
    occurrences.sort(key=lambda x: x[0])

    def local_created(run):
        try:
            value = dt.datetime.fromisoformat(str(run.get("createdAt") or "").replace("Z", "+00:00"))
            if value.tzinfo is None:
                return None
            return value.astimezone(tz)
        except (TypeError, ValueError):
            return None

    # 21:00／23:00 補跑班會對所有資料重做到期判斷；其後有任一補跑成功，先前班次的失敗即已補救。
    catchup_ok = [c for c in (local_created({"createdAt": x.get("created_at")}) for x in audited_runs
                              if x.get("schedule") in CATCHUP_SCHEDULES and x.get("guard_allowed") is True
                              and x.get("run_conclusion") == "success") if c]

    output = []
    claimed = set()  # 每筆 audited Run 只能認領給一個預期班次
    for start_at, end_at, schedule in occurrences:
        # 未完成的 Run 優先列出，無論目前是否已超過 Guard 截止時間；
        # 這樣 PENDING 一定保留 run_id，不會被前面的窗口判斷遮蔽。
        pending = []
        for run in incomplete_runs:
            created = local_created(run)
            claim_window = (dt.timedelta(hours=48) if schedule == "0 1 1 * *"
                            else SLOT_CLAIM_WINDOW)
            if created and start_at <= created < start_at + claim_window:
                pending.append(run)
        if pending:
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "run_id": str(pending[0].get("databaseId") or ""),
                           "classification": "PENDING",
                           "note": "觀察到未完成的 schedule Run；完成前不判定漏班"})
            continue
        if local_now < end_at:
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "classification": "PENDING", "note": "尚未超過 schedule-guard 允許窗口"})
            continue
        # PR #176: 21:00 cron 若延遲至隔日 05:30–08:00，Guard 會允許它
        # 作為美股早班 recovery 入口。只有 Guard 明確放行且 workflow 成功才承認。
        def is_accepted_us_early_recovery(item):
            if item.get("schedule") != "0 13 * * *":
                return False
            if item.get("guard_allowed") is not True or item.get("run_conclusion") != "success":
                return False
            created = local_created({"createdAt": item.get("created_at")})
            recovery_date = (start_at.date() + dt.timedelta(days=1)
                             if schedule == "0 13 * * *" else start_at.date())
            if (not created or created.date() != recovery_date
                    or created.isoweekday() not in {2, 3, 4, 5, 6}):
                return False
            minute = created.hour * 60 + created.minute
            return 5 * 60 + 30 <= minute < 8 * 60

        recovery = None
        if schedule in {"0 13 * * *", "30 22 * * 1-5"}:
            recovery = next((item for item in audited_runs
                             if is_accepted_us_early_recovery(item)), None)
        matches = []
        for item in audited_runs:
            if item.get("schedule") != schedule or id(item) in claimed:
                continue
            created = local_created({"createdAt": item.get("created_at")})
            claim_window = (dt.timedelta(hours=48) if schedule == "0 1 1 * *"
                            else SLOT_CLAIM_WINDOW)
            if created and start_at <= created < start_at + claim_window:
                matches.append((created, item))
        if matches:
            created, item = min(matches, key=lambda pair: pair[0])
            claimed.add(id(item))
            kind = item.get("classification")
            if (item.get("run_conclusion") in RUN_FAILED_CONCLUSIONS
                    and kind not in ("MONITORING_FAILURE", "GUARD_RESULT_CONFLICT")):
                if any(c > created for c in catchup_ok):
                    classification = "RECOVERED"
                    note = "Run 內有工作失敗，但其後的補跑班已成功完成"
                else:
                    classification = "RUN_FAILED"
                    note = "Run 已啟動但有工作失敗，且尚無成功的補跑；資料可能未更新"
            elif schedule == "0 13 * * *" and is_accepted_us_early_recovery(item):
                classification = "RECOVERY_EXECUTED"
                note = "21:00 cron 延遲至隔日美股早班窗口；Guard 放行且 workflow success"
            elif kind == "IN_WINDOW":
                delay = max(0, int((created - start_at).total_seconds() // 60))
                classification = "ON_TIME" if delay <= 10 else "DELAYED"
                note = f"Run 建立延遲 {delay} 分鐘；Guard 窗口內"
            elif kind == "CATCHUP_EXECUTED":
                classification = "CATCHUP_EXECUTED"
                note = item.get("note") or "補跑班已執行"
            elif kind == "DELAYED_NOOP":
                classification = "DELAYED_NOOP"
                note = item.get("note") or "Run 延遲並由 Guard 成功 no-op（非故障）"
            elif kind.startswith("OUT_OF_WINDOW"):
                classification = "OUT_OF_WINDOW"
                note = item.get("note") or "Run 位於允許窗口外"
            else:
                classification = "MONITORING_FAILURE"
                note = item.get("note") or "Run 的 schedule/Guard 證據不足"
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "run_id": item.get("run_id"), "created_at": item.get("created_at"),
                           "classification": classification, "note": note})
            continue

        if recovery and schedule == "0 13 * * *":
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "run_id": recovery.get("run_id"), "created_at": recovery.get("created_at"),
                           "classification": "RECOVERY_EXECUTED",
                           "note": "21:00 cron 延遲至隔日美股早班窗口；Guard 放行且 workflow success"})
            continue

        if recovery:
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "run_id": recovery.get("run_id"), "created_at": recovery.get("created_at"),
                           "classification": "RECOVERED_BY_2100_CRON",
                           "note": "隔日 05:30–08:00 的 21:00 cron 已由 Guard 放行並成功完成，覆蓋美股早班 recovery"})
            continue

        if local_now < start_at + MISSING_GRACE:
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "classification": "PENDING", "note": "GitHub 尚未啟動；延遲仍在常見範圍內"})
            continue
        if schedule in SECONDARY_SCHEDULES:
            output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                           "classification": "MISSING_SECONDARY",
                           "note": "次要班次超過允許窗口仍無 Run（僅警示；資料新鮮度由 check 模式把關）"})
            continue
        output.append({"schedule": schedule, "expected_at": start_at.isoformat(),
                       "classification": "MISSING", "note": "超過允許窗口仍無對應 schedule Run"})
    return output


def summarize_jobs(jobs):
    """各工作的結論與失敗步驟，供補救判斷與通知使用。"""
    return [{"name": j.get("name"), "conclusion": j.get("conclusion"),
             "failed_steps": [st.get("name") for st in j.get("steps") or []
                              if st.get("conclusion") in RUN_FAILED_CONCLUSIONS]}
            for j in jobs if isinstance(j, dict)]


def fetch_dispatch_runs(run_gh, limit=10):
    """近期由 workflow_dispatch 啟動且已完成的 daily-update。

    dry-run 會通過 QA 但不推送，資料沒有更新，這種工作不列入。
    """
    def published(job):
        ok = [st.get("name") or "" for st in job.get("steps") or [] if st.get("conclusion") == "success"]
        return any(n.startswith("推送") for n in ok) or not any(n.startswith("QA 閘門") for n in ok)

    found = []
    try:
        query = run_gh(["gh", "run", "list", "-R", REPO_SLUG, "--workflow", "daily-update.yml", "--branch", "main",
                        "--event", "workflow_dispatch", "--limit", str(limit),
                        "--json", "databaseId,createdAt,status"], 30)
        for run in json.loads(query.stdout or "[]"):
            if run.get("status") != "completed":
                continue
            view = run_gh(["gh", "run", "view", str(run["databaseId"]), "-R", REPO_SLUG, "--json", "jobs"], 30)
            jobs = [j for j in json.loads(view.stdout or "{}").get("jobs", []) if published(j)]
            found.append({"run_id": str(run["databaseId"]), "created_at": run["createdAt"],
                          "jobs": summarize_jobs(jobs)})
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        pass
    return found


def apply_job_recovery(expected, runs):
    """就地更新 RUN_FAILED 班次：以工作為單位判斷是否已補救。

    - 失敗的每個工作，在其後任一 daily-update（排程或手動／watchdog 補跑）都已成功 → RECOVERED。
    - 失敗的只有不更新行情的輔助工作 → AUX_JOB_FAILED（不算資料異常）。
    - 沒有工作明細時維持 RUN_FAILED。
    open_jobs 記錄該班次失敗後仍未成功的工作，供通知指出哪類資料還沒更新。
    """
    by_id = {str(x.get("run_id")): x for x in runs}

    def created(item):
        return dt.datetime.fromisoformat(str(item["created_at"]).replace("Z", "+00:00"))

    for slot in expected:
        run = by_id.get(str(slot.get("run_id")))
        if slot["classification"] != "RUN_FAILED" or not run:
            continue
        failed = {j["name"] for j in run.get("jobs") or [] if j["conclusion"] not in ("success", "skipped", "neutral")}
        if not failed:
            continue
        later_ok = {j["name"] for x in runs if created(x) > created(run)
                    for j in x.get("jobs") or [] if j["conclusion"] == "success"}
        slot["open_jobs"] = sorted(failed - later_ok)
        data_failed = failed - AUX_JOBS
        if not data_failed:
            slot["classification"] = "AUX_JOB_FAILED"
            slot["note"] = f"只有輔助工作失敗（{'、'.join(sorted(failed))}），不影響行情資料"
            continue
        if data_failed <= later_ok:
            slot["classification"] = "RECOVERED"
            slot["note"] = "Run 內有工作失敗，但相同工作其後已成功完成"
    return expected


def run_list_is_stale(runs, now):
    """清單中最新的 schedule Run 早於 RUN_LIST_STALE_AFTER 之前；空清單交由班次判斷處理。"""
    created = [str(run.get("createdAt") or "") for run in runs]
    if not any(created):
        return False
    newest = dt.datetime.fromisoformat(max(created).replace("Z", "+00:00"))
    return newest < now - RUN_LIST_STALE_AFTER


def run_schedule_audit(limit=30, total_timeout=180, now=None, expected_lookback_days=3):
    """唯讀稽核已建立的 schedule Runs。

    status/ok 是覆蓋完整性的權威欄位：
      complete：所有列出的 Run 均完成稽核，ok=true，exit code=0。
      partial：有未完成 Run 被略過或時間預算耗盡，ok=false，exit code=0；
               exit code 0 僅代表命令正常完成，呼叫端必須檢查 status/ok。
      failed：GitHub 查詢、Job/log 或 Guard 證據無法取得，ok=false，exit code=2。
    不推論預期班次漏跑，也不讀寫市場資料。
    """
    out = {"ok": False, "mode": "schedule-audit", "runs_seen": 0, "runs_checked": 0,
           "runs_skipped_incomplete": 0, "skipped_incomplete_run_ids": [],
           "runs_skipped_legacy": 0, "skipped_legacy_run_ids": [],
           "coverage_complete": True, "monitoring_failures": [], "runs": [],
           "expected_schedules": [],
           "status": "failed", "summary": "稽核尚未完成",
           "exit_code": 2,
           "scope": "唯讀稽核已建立的 schedule Runs，並檢查已超過 Guard 窗口的預期班次；不觸發資料更新"}
    timeout_seconds = max(1, int(total_timeout))
    deadline = time.monotonic() + timeout_seconds
    budget_failure_recorded = False

    def mark_budget_exhausted():
        nonlocal budget_failure_recorded
        out["coverage_complete"] = False
        if not budget_failure_recorded:
            out["monitoring_failures"].append(
                f"schedule-audit 整體時間預算 {timeout_seconds} 秒已耗盡；停止後續 Run，稽核覆蓋不完整")
            budget_failure_recorded = True

    def run_gh(cmd, per_command_timeout):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(cmd, per_command_timeout)
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=max(1, min(per_command_timeout, remaining)), cwd=REPO)

    cmd = ["gh", "run", "list", "-R", REPO_SLUG, "--workflow", "daily-update.yml",
           "--event", "schedule", "--limit", str(max(1, min(int(limit), 100))),
           "--json", "databaseId,createdAt,status,conclusion,headSha"]
    try:
        query = run_gh(cmd, 30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if time.monotonic() >= deadline:
            mark_budget_exhausted()
        else:
            out["monitoring_failures"].append(f"GitHub Run 清單查詢失敗：{exc}")
            out["coverage_complete"] = False
        out["status"] = "failed"
        out["summary"] = "稽核失敗：無法取得 GitHub Run 清單"
        return out, 2
    if query.returncode != 0:
        out["monitoring_failures"].append(
            f"GitHub Run 清單查詢失敗（rc={query.returncode}）：{(query.stderr or '').strip()[:240]}")
        out["coverage_complete"] = False
        out["status"] = "failed"
        out["summary"] = "稽核失敗：GitHub Run 清單查詢錯誤"
        return out, 2
    try:
        runs = json.loads(query.stdout or "[]")
        if not isinstance(runs, list):
            raise ValueError("Run 清單不是陣列")
    except (json.JSONDecodeError, ValueError) as exc:
        out["monitoring_failures"].append(f"GitHub Run 清單回應無效：{exc}")
        out["coverage_complete"] = False
        out["status"] = "failed"
        out["summary"] = "稽核失敗：GitHub Run 清單格式無效"
        return out, 2

    # GitHub 依事件篩選的清單曾少回傳三天的 Run（2026-12-24 00:13），造成「未啟動」誤報；改用未篩選清單補齊。
    if run_list_is_stale(runs, now or taipei_now()):
        try:
            full = run_gh([a for a in cmd[:-1] if a not in ("--event", "schedule")] + [cmd[-1] + ",event"], 30)
            known = {run.get("databaseId") for run in runs}
            runs += [run for run in json.loads(full.stdout or "[]")
                     if run.get("event") == "schedule" and run.get("databaseId") not in known]
            runs.sort(key=lambda run: str(run.get("createdAt")), reverse=True)
        except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError) as exc:
            out["monitoring_failures"].append(f"GitHub Run 清單疑似過期，補查失敗：{exc}")
            out["coverage_complete"] = False

    out["runs_seen"] = len(runs)
    incomplete_runs = [run for run in runs if run.get("status") != "completed"]
    for run in runs:
        if time.monotonic() >= deadline:
            mark_budget_exhausted()
            break
        run_id = run.get("databaseId")
        if not run_id:
            out["monitoring_failures"].append("Run 清單項目缺少 databaseId")
            out["coverage_complete"] = False
            continue
        if run.get("status") != "completed":
            out["runs_skipped_incomplete"] += 1
            out["skipped_incomplete_run_ids"].append(str(run_id))
            out["coverage_complete"] = False
            continue
        try:
            jobs_result = run_gh(["gh", "run", "view", str(run_id), "-R", REPO_SLUG,
                                  "--json", "jobs"], 30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if time.monotonic() >= deadline:
                mark_budget_exhausted()
                break
            out["monitoring_failures"].append(f"Run {run_id} Job 清單查詢失敗：{exc}")
            out["coverage_complete"] = False
            continue
        if jobs_result.returncode != 0:
            out["monitoring_failures"].append(
                f"Run {run_id} Job 清單查詢失敗（rc={jobs_result.returncode}）：{(jobs_result.stderr or '').strip()[:160]}")
            out["coverage_complete"] = False
            continue
        try:
            jobs_payload = json.loads(jobs_result.stdout or "{}")
            jobs = jobs_payload.get("jobs", []) if isinstance(jobs_payload, dict) else None
            if not isinstance(jobs, list):
                raise ValueError("jobs 欄位不是陣列")
            guard_jobs = [job for job in jobs if isinstance(job, dict)
                          and job.get("name") == "schedule-guard"]
            if len(guard_jobs) == 0:
                # 舊版 daily-update 在 PR #165 前沒有 schedule-guard。
                # 只在 GitHub 明確證明 Run SHA 是 rollout commit 的祖先時略過；
                # 新版缺 Job、SHA 缺失或 ancestry 查詢失敗一律 fail-closed。
                run_sha = str(run.get("headSha") or "").strip()
                if not re.fullmatch(r"[0-9a-fA-F]{40}", run_sha):
                    raise ValueError("缺少有效 headSha，無法判定是否為 Guard 上線前歷史 Run")
                compare = run_gh([
                    "gh", "api", f"repos/{REPO_SLUG}/compare/{SCHEDULE_GUARD_INTRODUCED_SHA}...{run_sha}",
                    "--jq", ".status"
                ], 30)
                if compare.returncode != 0:
                    raise ValueError(
                        f"無法驗證 Guard 上線版本 ancestry（rc={compare.returncode}）："
                        f"{(compare.stderr or '').strip()[:160]}")
                ancestry = (compare.stdout or "").strip().strip('"').lower()
                if ancestry == "behind":
                    out["runs_skipped_legacy"] += 1
                    out["skipped_legacy_run_ids"].append(str(run_id))
                    continue
                if ancestry not in ("ahead", "identical"):
                    raise ValueError(f"Run headSha 與 Guard 上線 commit ancestry 不明：{ancestry or 'empty'}")
                raise ValueError("新版 Run 缺少 schedule-guard Job")
            if len(guard_jobs) != 1:
                raise ValueError(f"schedule-guard Job 數量不是 1（{len(guard_jobs)}）")
            guard_job = guard_jobs[0]
            job_id = guard_job.get("databaseId") or guard_job.get("id")
            if not job_id or guard_job.get("status") != "completed":
                raise ValueError("schedule-guard Job 尚未完成或缺少 Job ID")
        except (json.JSONDecodeError, ValueError, AttributeError) as exc:
            out["monitoring_failures"].append(f"Run {run_id} Job 資訊無效：{exc}")
            out["coverage_complete"] = False
            continue
        try:
            log = run_gh(["gh", "run", "view", str(run_id), "-R", REPO_SLUG,
                          "--job", str(job_id), "--log"], 45)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if time.monotonic() >= deadline:
                mark_budget_exhausted()
                break
            out["monitoring_failures"].append(f"Run {run_id} schedule-guard log 下載失敗：{exc}")
            out["coverage_complete"] = False
            continue
        if log.returncode != 0 or not log.stdout:
            out["monitoring_failures"].append(
                f"Run {run_id} schedule-guard log 下載失敗（rc={log.returncode}）：{(log.stderr or '').strip()[:160]}")
            out["coverage_complete"] = False
            continue
        item = audit_schedule_run(run, log.stdout)
        item["jobs"] = summarize_jobs(jobs)
        out["runs"].append(item)
        out["runs_checked"] += 1
        if item["classification"] == "MONITORING_FAILURE":
            out["monitoring_failures"].append(f"Run {run_id}：{item['note']}")
            out["coverage_complete"] = False

    audit_now = now or dt.datetime.now(ZoneInfo("Asia/Taipei"))
    out["expected_schedules"] = evaluate_expected_schedules(
        audit_now, out["runs"], incomplete_runs, expected_lookback_days,
        audit_start_at=SCHEDULE_AUDIT_START_AT)
    apply_job_recovery(out["expected_schedules"], out["runs"])
    if any(x["classification"] == "RUN_FAILED" for x in out["expected_schedules"]):
        # 手動與 watchdog 補跑不是 schedule Run；有未補救的失敗時才查，查不到就維持告警。
        apply_job_recovery(out["expected_schedules"], out["runs"] + fetch_dispatch_runs(run_gh))
    incidents = [x for x in out["expected_schedules"]
                 if x["classification"] in ("MISSING", "RUN_FAILED", "OUT_OF_WINDOW", "MONITORING_FAILURE")]
    out["schedule_incidents"] = incidents
    warnings = [x for x in out["expected_schedules"] if x["classification"] == "MISSING_SECONDARY"]
    out["schedule_warnings"] = warnings

    if out["monitoring_failures"] or any(x["classification"] == "MONITORING_FAILURE" for x in incidents):
        out["status"] = "failed"
        out["summary"] = "稽核失敗：監控證據不足或 GitHub 查詢錯誤"
        out["exit_code"] = 2
    elif incidents:
        out["status"] = "alert"
        out["summary"] = "排程異常：" + "；".join(
            f"{x['classification']} {x['schedule']} @ {x['expected_at']}" for x in incidents[:8])
        out["exit_code"] = 1
    elif not out["coverage_complete"]:
        out["status"] = "partial"
        out["summary"] = (f"未完整覆蓋：已檢查 {out['runs_checked']}/{out['runs_seen']} 筆，"
                          f"略過未完成 Run {out['runs_skipped_incomplete']} 筆；不得視為完整成功")
        out["exit_code"] = 0
    else:
        out["status"] = "complete"
        out["summary"] = (
            f"完整稽核：已檢查 {out['runs_checked']} 筆新版 schedule Run；"
            f"略過 {out['runs_skipped_legacy']} 筆 Guard 上線前歷史 Run")
        out["ok"] = True
        out["exit_code"] = 0
        if warnings:
            out["summary"] += f"；次要班次未見 Run {len(warnings)} 筆（僅警示，不視為異常）"
    return out, out["exit_code"]

# ═══════════════ 逾時補跑：排程延遲時，由 watchdog 直接啟動 daily-update（due-only）═══════════════
# workflow_dispatch 不受 schedule 延遲影響。資料是否真的要抓，仍由 daily-update 的 due-gate 與 QA 決定。
CATCH_UP_TITLE = "daily-update（watchdog 補跑）"  # 與 daily-update.yml 的 run-name 一致
CATCH_UP_GRACE = dt.timedelta(minutes=20)         # 班次時間過後先等 GitHub 自己啟動
CATCH_UP_SHIFTS = ("30 22 * * 1-5", "30 9 * * 1-5", "30 10 * * 6,0", "0 13 * * *", "0 15 * * 1-5")
CATCH_UP_DAILY_TASKS = ("tw-stock-daily", "tw-etf-nav", "global-indices",
                        "us-stock-daily", "us-etf-daily", "global-history")
CATCH_UP_WEEKEND_TASKS = {6: "tw-stock-roe", 7: "tw-etf-meta"}


def latest_due_shift(now):
    """最近一個已過寬限時間的更新班次（台北時間）。"""
    local = now.astimezone(TAIPEI_TZ)
    starts = []
    for back in range(4):
        day = local.date() - dt.timedelta(days=back)
        for schedule in CATCH_UP_SHIFTS:
            days, start, _ = SCHEDULE_AUDIT_WINDOWS[schedule]
            at = dt.datetime.combine(day, dt.time(), tzinfo=TAIPEI_TZ) + dt.timedelta(minutes=start)
            if day.isoweekday() in days and at + CATCH_UP_GRACE <= local:
                starts.append(at)
    return max(starts)


def catch_up_decision(now, runs, is_due):
    """回傳 (是否啟動, 說明)。runs 為 daily-update 近期所有 Run；is_due(task) 查到期狀態。"""
    local = now.astimezone(TAIPEI_TZ)
    minute = local.hour * 60 + local.minute
    if local.isoweekday() <= 5 and 9 * 60 <= minute < 15 * 60:
        return False, "台股盤中，不啟動補跑"
    shift = latest_due_shift(now)
    if any(r.get("status") != "completed" for r in runs):
        return False, "daily-update 已在執行或排隊"
    for r in runs:
        created = dt.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))
        if r.get("displayTitle") == CATCH_UP_TITLE and created >= shift:
            return False, f"{shift:%m-%d %H:%M} 班次已補跑過一次"
    tasks = list(CATCH_UP_DAILY_TASKS)
    if local.date() == shift.date() and (shift.hour, shift.minute) >= (18, 30) and shift.isoweekday() in CATCH_UP_WEEKEND_TASKS:
        tasks.append(CATCH_UP_WEEKEND_TASKS[shift.isoweekday()])
    due = [t for t in tasks if is_due(t)]
    if not due:
        return False, f"{shift:%m-%d %H:%M} 班次的資料都已更新"
    return True, f"{shift:%m-%d %H:%M} 班次尚未更新：{'、'.join(due)}"


def shift_never_started(shift, runs):
    """班次時間之後是否完全沒有任何 daily-update Run（GitHub 沒啟動，而非資料未到）。"""
    return not any(dt.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")) >= shift
                   for r in runs)


def notify_late_start(shift, now):
    """補跑通知；送不出去只記錄，不影響補跑。"""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    from watchdog_telegram import catch_up_message
    try:
        subprocess.run([PY, os.path.join(here, "telegram_notify.py")],
                       input=catch_up_message(shift, now), text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"⚠️ 補跑通知未送出：{exc}")


def run_catch_up():
    """查詢 Run 與到期狀態，必要時啟動一次補跑。查詢失敗時不啟動，並以非 0 結束。"""
    query = subprocess.run(
        ["gh", "run", "list", "-R", REPO_SLUG, "--workflow", "daily-update.yml", "--limit", "50",
         "--json", "createdAt,status,displayTitle"], capture_output=True, text=True, timeout=30)
    if query.returncode != 0:
        print(f"❌ 無法查詢 daily-update 的 Run，不啟動補跑：{query.stderr.strip()[:200]}")
        return 2

    def is_due(task):
        # exit 1＝未到期；0＝到期；其他＝檢查器異常，與 due-gate 相同視為到期。
        return subprocess.run([PY, os.path.join(REPO, "scripts", "update_state.py"), "check", task],
                              stdout=subprocess.DEVNULL, timeout=60).returncode != 1

    now, runs = taipei_now(), json.loads(query.stdout or "[]")
    go, reason = catch_up_decision(now, runs, is_due)
    print(f"{'▶️ 啟動補跑' if go else 'ℹ️ 不需補跑'}：{reason}")
    if not go:
        return 0
    result = subprocess.run(
        ["gh", "workflow", "run", "daily-update.yml", "-R", REPO_SLUG, "--ref", "main",
         "-f", "group=all", "-f", "mode=due-only", "-f", "source=watchdog"],
        capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"❌ 啟動補跑失敗：{result.stderr.strip()[:200]}")
        return 2
    shift = latest_due_shift(now)
    if shift_never_started(shift, runs):
        notify_late_start(shift, now)
    return 0


INDICATOR_GRACE_DAYS = 30        # 掛牌後 N 日內歷史尚未累積完整（指標待定）


def classify_maturity(doc, today=None, source_feed=None, no_close=None):
    """上市櫃股票＋ETF **共用**成熟度分類（補充修正：擴大至所有提前取得代號的新上市櫃商品）。

    依 stocks.json 現有欄位（listing_date/price/price_asof/trading_status/指標/security_type/
    source）分類；七分類＋SUSPENDED＋NEEDS_REVIEW。證據不足→NEEDS_REVIEW（不猜測、不補值、null 不當 0）。
    DATA_FETCH_ERROR 需官方證據（核准書四節）：掛牌 6-60 天無行情**且**官方來源 feed 確實已提供
    該商品行情（source_feed 中有該代號）才判定；缺任何證據→NEEDS_REVIEW。
    - NO_TRADE：掛牌逾 60 天無收盤價，且官方逐日核對（no_close）證實該日無成交——不需人工複查。
    - 市場轉換（上市↔上櫃、興櫃轉上市）：stocks.json 無轉換欄位——listing_date 保留原值（歷史不重置），
      轉換商品為長齡商品，缺行情歸 NEEDS_REVIEW（不誤判全新）；
      興櫃/創櫃非本平台收錄範圍——混入時由 analyse() UNKNOWN source（P1-D）攔截為資料錯誤。
    - 資訊層：NEW_LISTED_NO_PRICE/PRE_LISTING 豁免整體停更誤判；NEEDS_REVIEW 列人工複查；
      不單獨觸發 DATA_ERROR。
    - 商品資訊（type/market/listing_date）隨分類輸出，供查證（官方來源：TWSE 上市公司/申請上市/
      公開申購、TPEX 上櫃公司公告——本函式不自動抓取，NEEDS_REVIEW 時提示人工查證）。
    """
    today = today or taipei_today()
    counts: dict = {}
    symbols: dict = {}
    info: dict = {}
    out = {"counts": counts, "symbols": symbols, "info": info,
           "missing_fields": {}, "basis": "stocks.json: listing_date/price/price_asof/trading_status/ma5*"}
    for s in (doc.get("stocks") or []):
        sym = s.get("sym")
        ld = s.get("listing_date")
        px, pasof = s.get("price"), s.get("price_asof")
        status = s.get("trading_status")
        has_ind = any(s.get(k) is not None for k in ("ma5", "rsi14", "kd_k"))
        c = None
        if not ld:
            # 現況：8 檔 U 尾/主動 ETF 無 listing_date（欄位缺）——但有價格者仍可判 PRICE_AVAILABLE
            if px not in (None, 0) and pasof:
                c = "PRICE_AVAILABLE"
            else:
                c = "NEEDS_REVIEW"
                out["missing_fields"].setdefault(sym, []).append("listing_date")
        else:
            try:
                ld_d = dt.date.fromisoformat(str(ld)[:10])
            except ValueError:
                c = "NEEDS_REVIEW"
                out["missing_fields"].setdefault(sym, []).append(f"listing_date 非法值 {ld!r}")
                ld_d = None
            if ld_d is not None:
                age = (today - ld_d).days
                if ld_d > today:
                    c = "PRE_LISTING"  # 提前取得代號：可列入待上市清單，不要求行情
                elif status == "suspended":
                    c = "SUSPENDED"  # 停牌——既有豁免路徑（analyse ℹ️），非新上市問題
                elif px in (None, 0) or not pasof:
                    feed = (source_feed or {}).get(s.get("source")) or {}
                    c = classify_new_listing_market_data(
                        ld_d, px, pasof, today, source_close=feed.get(sym), trading_status=status)
                    if (c == "NEEDS_REVIEW" and age > NEW_LISTED_WINDOW_DAYS
                            and pasof in (no_close or {}).get(sym, ())):
                        c = "NO_TRADE"
                    if c == "NEEDS_REVIEW" and age > NEW_LISTED_WINDOW_DAYS:
                        out["missing_fields"].setdefault(sym, []).append(
                            f"掛牌 {age} 天仍無 price（特殊商品／資料來源待查證）")
                elif age <= INDICATOR_GRACE_DAYS and not has_ind:
                    c = "HISTORY_INCOMPLETE"  # 有行情、歷史累積中
                elif not has_ind:
                    c = "INDICATOR_PENDING"  # 有行情但指標未計（歷史足夠與否待管線確認）
                else:
                    c = "PRICE_AVAILABLE"
        counts[c] = counts.get(c, 0) + 1
        symbols.setdefault(c, []).append(sym)
        # 商品資訊（可取得的既有欄位；「首次取得行情日期」stocks.json 無此欄——不推測，不輸出假值）
        info[sym] = {"type": s.get("security_type"), "market": s.get("source"),
                     "listing_date": ld, "latest_price_asof": pasof,
                     "first_price_date": None}  # 官方無此欄位——UNKNOWN，不猜測
    return out


def snapshot_ctx(doc, src_dates, asof):
    """自癒前的快照上下文（verify_recovery 對照基準）。"""
    return {"asof": asof, "count": len(doc.get("stocks") or []),
            "sources": {s: src_dates.get(s) for s in VALID_SOURCES} if src_dates else {}}


# ═══════════════ ETF 健康度（哨兵 P2 原樣）═══════════════

def check_etf_health():
    """fetch-log 錯誤＋etf-holdings stale 檔。回傳描述字串（空=健康）。"""
    parts = []
    try:
        log = json.load(open(f"{REPO}/data/fetch-log.json", encoding="utf-8"))
        if log.get("success") is False and log.get("error"):
            parts.append(f"fetch_data: {str(log['error'])[:80]}")
    except Exception:  # noqa: BLE001
        pass
    new_stale = []
    try:
        h = json.load(open(f"{REPO}/data/etf-holdings.json", encoding="utf-8"))
        for sym, v in (h.get("holdings") or {}).items():
            if not (isinstance(v, dict) and v.get("stale")):
                continue
            new_stale.append(sym)
    except Exception:  # noqa: BLE001
        pass
    if new_stale:
        parts.append(f"新 stale 檔 {len(new_stale)}: {new_stale[:6]}")
    return f"（{'; '.join(parts)}）" if parts else ""


# ═══════════════ 自癒（哨兵 P1＋核准書 Guard 全套）═══════════════

SELFHEAL_STEPS = [
    ["skills/data/fetch_data.py", "daily"],
    ["skills/data/sanitize_snapshot.py"],
    ["skills/data/repair_history.py"],
    ["skills/data/detect_corporate_actions.py"],
    ["skills/data/compute_indicators.py"],
    ["skills/data/integrate_official_company.py"],
    ["skills/data/build_kline.py"],
    ["skills/data/compute_industry.py"],
    ["skills/data/build_digest.py"],
]


def selfheal(snapshot, git_status, actions, maturity=None, dry_run=False):
    """自癒：Guard 全過＋整體停更證據成立→重現每日管線→完整 QA 閘門→白名單推送→verify_recovery。

    整體停更證據（核准書二-2「整體市場管線停更，非個別 ETF 未成熟」）：
      來源公告日（TWSE/TPEX 任一）> 線上 as_of → 官方已有新資料而管線未抓＝真停更，可自癒；
      來源公告日 ≤ 線上 as_of → 上游停供（抓了也沒新資料）＝不自癒，告警等官方。
    新上市 ETF（PRE_LISTING/NEW_LISTED_NO_PRICE）不構成停更證據，也不阻擋自癒（資訊層分離）。
    回傳 dict：{triggered, eligible, blocked(原因|None), steps:[{cmd,rc}], pushed, verify:{...}, alert}
    """
    out = {"triggered": True, "eligible": False, "blocked": None, "steps": [], "pushed": False,
           "verify": {}, "alert": None}
    # ── Guard 0：整體停更證據（3 工作日是「候選」門檻，非直接授權）──
    src_now = fetch_source_dates(timeout=30)
    newer = [s for s in VALID_SOURCES
             if src_now.get(s) and snapshot.get("asof") and str(src_now[s]) > str(snapshot["asof"])]
    if not newer:
        out["blocked"] = (
            "🛑 整體停更證據不足：TWSE/TPEX 官方公告日均未新於線上 as_of"
            f"（線上={snapshot.get('asof')}，TWSE={src_now.get('TWSE')}，TPEX={src_now.get('TPEX')}）"
            "——上游停供而非本管線異常，重跑管線無法取得新資料；列告警等官方（個別 ETF 未成熟不影響此判斷）")
        return out
    out["eligible"] = True
    # ── Guard 1：Git ──
    if not git_status["safe"]:
        out["blocked"] = ("🛑 Git Guard 未過，不自癒：\n    " + "\n    ".join(git_status["errors"])
                          + "\n    （未推送資料或人工修改存在——不得自動覆蓋或提交不明資料，需人工檢查）")
        return out
    # ── Guard 2：Actions／本機管線 ──
    if not actions["checked"]:
        out["blocked"] = (f"🛑 Actions Guard 無法確認（{actions['reason']}）——"
                          "查詢失敗不得當成沒有工作執行，停止自癒")
        return out
    if actions["busy"]:
        out["blocked"] = f"🛑 Actions Guard：{actions['reason']}——停止自癒避免衝突"
        return out
    # ── Guard 3：來源可用預檢（已於 Guard 0 實抓，直接用結果）──
    ok_n = sum(1 for s in VALID_SOURCES if src_now.get(s))
    if ok_n == 0:
        out["blocked"] = "🛑 來源預檢：TWSE/TPEX 全部不可判定——資料來源不可用，停止自癒（避免空跑覆寫）"
        return out
    if dry_run:
        out["blocked"] = None
        out["steps"] = [{"cmd": " ".join(c), "rc": 0, "dry_run": True} for c in SELFHEAL_STEPS]
        out["pushed"] = False
        out["verify"] = {"skipped": "dry_run"}
        return out
    # ── 管線（固定 venv python）──
    for cmd, *args in SELFHEAL_STEPS:
        r = subprocess.run([PY, cmd, *args], cwd=REPO, capture_output=True, text=True, timeout=600)
        out["steps"].append({"cmd": " ".join([cmd, *args]), "rc": r.returncode})
        if r.returncode != 0:
            out["alert"] = (f"🛑 自癒中止：{cmd} 失敗（exit {r.returncode}）——需人工檢查\n"
                            f"最後輸出：{(r.stdout or r.stderr).strip().splitlines()[-1][:160]}")
            return out
    # ── 完整 QA 閘門（固定 venv python——修哨兵裸 python3 地雷）──
    gate = subprocess.run([PY, "skills/qa-gate/qa_gate.py", "--gate"], cwd=REPO,
                          capture_output=True, text=True, timeout=900)
    out["steps"].append({"cmd": "qa_gate --gate", "rc": gate.returncode})
    if gate.returncode != 0:
        errs = [l for l in (gate.stdout or "").splitlines() if "ERROR" in l or "FAIL" in l][:6]
        out["alert"] = ("🔴 自癒被 QA 閘門擋下——資料語意問題不自動修，需授權：\n" + "\n".join(errs))
        return out
    # ── 白名單安全推送 ──
    push = subprocess.run(
        ["bash", "scripts/ci_commit_push.sh", f"data: 哨兵自癒 {taipei_today()}", "data/", "rss.xml"],
        cwd=REPO, capture_output=True, text=True, timeout=600)
    out["steps"].append({"cmd": "ci_commit_push.sh", "rc": push.returncode})
    if push.returncode != 0:
        out["alert"] = f"🛑 自癒推送失敗（QA 已過）: {(push.stderr or push.stdout).strip().splitlines()[-1][:200]}"
        return out
    out["pushed"] = True
    # ── 修復驗證（核准書二-4）──
    out["verify"] = verify_recovery(snapshot)
    if not out["verify"].get("ok"):
        out["alert"] = ("🟡 自癒已推送，但修復驗證未通過：\n    "
                        + "\n    ".join(out["verify"].get("issues", [])[:4])
                        + "\n    （Pages 部署可能延遲——下輪 22:00 班將再驗證）")
    return out


def _latest_success_pages_sha():
    """Pages 部署證據：以 deployments API 取「最新一筆狀態 success 的 github-pages deployment」sha。

    workflow 發布（github-pages.yml）不寫入 legacy pages/builds API，故不取
    pages/builds/latest（該 commit 停留在舊制最後一次建置）。作法：列出最新 10 筆
    deployment id（API 預設新→舊），逐筆查 statuses 的最新 state，第一個 success
    即「最新一筆 success」，回其 sha；全部非 success 或任一查詢失敗 → None
    （證據不足，fail-closed 由 verify_recovery 依 issues 回報，不宣稱部署成功）。
    """
    base = f"repos/{REPO_SLUG}"
    try:
        r = subprocess.run(["gh", "api", f"{base}/deployments?environment=github-pages&per_page=10",
                            "--jq", "[.[].id]"], capture_output=True, text=True, timeout=30, cwd=REPO)
        if r.returncode != 0:
            return None
        dep_ids = json.loads(r.stdout or "[]")
        for dep_id in dep_ids:
            st = subprocess.run(["gh", "api", f"{base}/deployments/{dep_id}/statuses",
                                 "--jq", ".[0].state"], capture_output=True, text=True,
                                timeout=30, cwd=REPO)
            if st.returncode != 0 or st.stdout.strip() != "success":
                continue
            dep = subprocess.run(["gh", "api", f"{base}/deployments/{dep_id}",
                                  "--jq", ".sha"], capture_output=True, text=True,
                                 timeout=30, cwd=REPO)
            if dep.returncode == 0 and dep.stdout.strip():
                return dep.stdout.strip()
            return None
    except Exception:  # noqa: BLE001 — 查詢異常＝無證據，不得當成功
        return None
    return None


def verify_recovery(snapshot, max_wait_s=VERIFY_WAIT_MAX_S, poll_s=VERIFY_POLL_INTERVAL_S):
    """修復驗證（核准書五節）：不能只比 as_of/count。

    驗證四層：①遠端 main == 本地 HEAD ②GitHub Pages **部署證據**（deployments API
    最新一筆 success 的 github-pages deployment sha）③Pages stocks.json 可重讀
    ④基本結構有效（meta.count==實際）。
    單純日期不變≠失敗（同日資料修正合法）；部署證據不足→ok=False＋驗證限制說明（待人工確認）。
    回傳 {ok, issues[], polls, remote_commit, pages_build}。
    """
    out = {"ok": False, "issues": [], "polls": 0, "remote_commit": None, "pages_build": None}
    deadline = dt.datetime.now() + dt.timedelta(seconds=max_wait_s)
    local_head = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
    while dt.datetime.now() < deadline:
        out["polls"] += 1
        subprocess.run(["git", "-C", REPO, "fetch", "origin", "main", "-q"], timeout=60)
        remote = subprocess.run(["git", "-C", REPO, "rev-parse", "origin/main"],
                                capture_output=True, text=True).stdout.strip()
        out["remote_commit"] = remote[:12]
        if remote != local_head:
            out["issues"].append(f"遠端 main {remote[:12]} != 本地 {local_head[:12]}（可能被其他 push 覆寫）")
        # Pages 部署證據（核准書五節）：deployments API 最新一筆 success 的 sha
        deploy_sha = _latest_success_pages_sha()
        pages_commit = (deploy_sha or "")[:12] or None
        pages_status = "success" if pages_commit else None
        out["pages_build"] = {"status": pages_status, "commit": pages_commit}
        doc, code, _ = fetch_online_snapshot(timeout=40)
        if doc is None:
            # Pages 未更新完（部署延遲）——單純日期不變/暫時 404 不得誤判，繼續輪詢
            pass
        else:
            m = doc.get("meta", {}) if isinstance(doc, dict) else {}
            stocks = doc.get("stocks", []) if isinstance(doc, dict) else []
            if isinstance(doc, dict) and stocks and m.get("count") == len(stocks):
                # 結構有效＋count 一致＋遠端同步＋部署證據（核准書五節：證據缺失不得宣稱成功）
                remote_ok = remote == local_head
                if pages_commit:
                    deploy_evidence = (pages_commit == local_head[:12])
                else:
                    deploy_evidence = None
                    if "Pages 部署證據不足（deployments API 無 success 紀錄）" not in out["issues"]:
                        out["issues"].append("Pages 部署證據不足（deployments API 無 success 紀錄）——驗證受限，待人工確認")
                if remote_ok and deploy_evidence:
                    out["ok"] = True
                    return out
                if not remote_ok:
                    pass  # issue 已記，續等到上限
                if deploy_evidence is False:
                    out["issues"].append(f"Pages 部署 commit {pages_commit} ≠ 預期 {local_head[:12]}")
        if dt.datetime.now() >= deadline:
            break
        import time
        time.sleep(poll_s)
    if not out["issues"]:
        out["issues"].append(f"{max_wait_s}s 內 Pages 未反映預期版本（remote={out['remote_commit']}）")
    out["ok"] = False
    return out


# ═══════════════ 分類（多清單並存，不互相覆蓋）═══════════════

def classify_incident(data_errors, mon_warns, monitoring_failure, stale, snapshot_failed):
    """三分類：DATA_ERROR／MONITORING／FRESHNESS。回傳 (classes, exit_code)。

    優先序：MONITORING_FAILURE(exit 2) > DATA_ERROR(exit 1) > FRESHNESS(exit 1) > MONITORING(exit 0 資訊)。
    多種異常並存時 classes 為多元素清單（不互相覆蓋）。
    """
    classes = []
    if monitoring_failure:
        classes.append("MONITORING_FAILURE")
        return classes, 2
    if snapshot_failed:
        classes.append("MONITORING_FAILURE")
        return classes, 2
    if data_errors:
        classes.append(CLASS_DATA)
    if stale:
        classes.append(CLASS_FRESH)
    if mon_warns and not (data_errors or stale):
        classes.append("MONITORING")
    if not classes:
        return ["HEALTHY"], 0
    return classes, 1


# ═══════════════ JSON 輸出（三模式統一 Schema）═══════════════

def build_json(mode, exit_code, classes, payload):
    return json.dumps({
        "schema": "mklab_watchdog/1",
        "mode": mode,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "exit_code": exit_code,
        "classification": classes,
        "checks": payload.get("checks", {}),
        "selfheal": payload.get("selfheal"),
        "alerts": payload.get("alerts", []),
        "lines": payload.get("lines", []),
    }, ensure_ascii=False, indent=2)


# ═══════════════ 主流程（flock 全生命週期）═══════════════

def main():
    ap = argparse.ArgumentParser(
        description="mklab-stock 看門狗（哨兵×看門狗單檔整合）\n"
                    "check/summary：永遠唯讀。selfheal：預設停用，需 --allow-selfheal 人工授權。")
    ap.add_argument("--mode", choices=["check", "selfheal", "summary", "schedule-audit", "catch-up"], default="check")
    ap.add_argument("--json", action="store_true", help="統一 JSON Schema 輸出（stdout 同時保留人讀摘要）")
    ap.add_argument("--schedule-audit-limit", type=int, default=30, help="schedule-audit 最多檢查最近 N 筆 Run（1-100）")
    ap.add_argument("--allow-selfheal", action="store_true",
                    help="明確人工授權自癒（預設關閉；Cron/排程不得使用）")
    ap.add_argument("--repo", help="repo 工作目錄（優先於 MKLAB_REPO 環境變數與預設 /root/mklab-stock）")
    ap.add_argument("--venv-py", help="管線/QA 直譯器路徑（優先於 MKLAB_VENV_PY 環境變數與預設值）")
    ap.add_argument("--repo-slug", help="GitHub owner/repo（優先於 MKLAB_REPO_SLUG 環境變數與預設值）")
    args = ap.parse_args()

    # 路徑參數化套用（旗標 > 環境變數 > 預設）：Actions/他機免改碼，本機預設行為不變。
    global REPO, VENV_PY, PY, REPO_SLUG
    _paths = resolve_runtime_paths(args.repo, args.venv_py, args.repo_slug)
    REPO, VENV_PY, REPO_SLUG = _paths["repo"], _paths["venv_py"], _paths["repo_slug"]
    PY = VENV_PY if os.path.exists(VENV_PY) else sys.executable

    if args.mode == "schedule-audit":
        audit, audit_code = run_schedule_audit(args.schedule_audit_limit)
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return audit_code

    if args.mode == "catch-up":
        return run_catch_up()

    allow_selfheal = args.allow_selfheal

    # ── flock 全生命週期（核准書二-5）──
    lock_f = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("🛑 Guardian 執行鎖被占用——已有實例執行中，本輪結束（防重入）")
        return 0

    payload = {"checks": {}, "selfheal": None, "alerts": [], "lines": []}
    exit_code = 0
    classes = ["HEALTHY"]

    # ── 1) 線上快照（單一 HTTP 路徑）──
    doc, code, raw_note = fetch_online_snapshot()
    snapshot_failed = doc is None
    if snapshot_failed:
        payload["lines"].append(f"❌ MONITORING FAILURE: 無法取得線上 data/stocks.json（HTTP={code}）")
        payload["lines"].append("   內部檢查無法執行——請確認 GitHub Pages 與網路狀態（不得當資料錯誤）")
        classes, exit_code = ["MONITORING_FAILURE"], 2
        payload["checks"]["snapshot"] = {"ok": False, "http": code}
        payload["alerts"].append(payload["lines"][0])
    else:
        # ── 2) 七大不變量（原樣）＋來源公告日 ──
        src_dates = fetch_source_dates(timeout=30)
        no_close = confirm_no_close(doc, load_no_close_registry())
        lines, errs, mon_warns, mon_fail, stale = analyse(doc, src_dates, no_close=no_close)
        payload["lines"].extend(lines)
        payload["checks"]["integrity"] = {"data_errors": len(errs), "monitoring_warnings": mon_warns}
        payload["checks"]["sources"] = {s: src_dates.get(s) for s in VALID_SOURCES}
        # ── 3) 新鮮度（哨兵 P0 工作日門檻）──
        asof = (doc.get("meta") or {}).get("as_of")
        gap = workday_gap(asof)
        payload["checks"]["freshness"] = {"online_asof": asof, "workday_gap": gap,
                                          "threshold_workdays": SENTINEL_ALERT_WORKDAYS,
                                          "calendar_unknown": gap is None,
                                          "lag_days_stale_threshold": MAX_LAG_DAYS}
        # ── 4) 分類（多清單並存）──
        classes, exit_code = classify_incident(errs, mon_warns, mon_fail, stale, False)
        # ── 5) 新上市（櫃）商品成熟度——股票＋ETF 共用（資訊層；缺行情者豁免整體停更誤判）──
        # DATA_FETCH_ERROR 判定需官方證據：帶入來源 feed（官方已提供行情的商品代號集合）
        maturity = classify_maturity(doc, source_feed=(src_dates or {}).get("feed"),
                                     no_close=no_close)
        payload["checks"]["maturity"] = maturity
        pending_n = maturity.get("counts", {}).get("NEW_LISTED_NO_PRICE", 0) + \
            maturity.get("counts", {}).get("PRE_LISTING", 0)
        if pending_n:
            payload["lines"].append(f"　 ℹ️ 新上市（櫃）/預上市商品 {pending_n} 檔尚無行情（成熟度豁免，"
                                    f"不計整體停更證據）：{maturity.get('symbols', {}).get('NEW_LISTED_NO_PRICE', [])[:4]}"
                                    f"{maturity.get('symbols', {}).get('PRE_LISTING', [])[:2]}")
        no_trade_syms = maturity.get("symbols", {}).get("NO_TRADE", [])
        if no_trade_syms:
            payload["lines"].append(f"　 ℹ️ 官方已核實當日無成交 {len(no_trade_syms)} 檔（無收盤價，不需處理）："
                                    f"{no_trade_syms[:10]}")
        if maturity.get("counts", {}).get("NEEDS_REVIEW"):
            payload["lines"].append(f"　 ⚠️ NEEDS_REVIEW {maturity['counts']['NEEDS_REVIEW']} 檔"
                                    f"（證據不足列人工複查，不豁免也不誤判）: "
                                    f"{maturity.get('symbols', {}).get('NEEDS_REVIEW', [])[:10]}")
        # ── 6) Repo/Actions/ETF 健康（三模式皆查——唯讀）──
        git_status = check_repo_status()
        actions = check_actions_running()
        payload["checks"]["repo"] = {k: git_status[k] for k in ("safe", "staged", "unstaged",
                                                                "untracked", "head", "origin_main", "branch",
                                                                "errors")}
        payload["checks"]["actions"] = {k: actions[k] for k in ("busy", "checked", "reason")}
        payload["checks"]["etf_health"] = check_etf_health()

        # ── 模式契約（核准書二節）：check=絕不自癒；selfheal=條件全過才自癒；summary=唯讀摘要 ──
        if args.mode == "summary":
            hs = check_etf_health()
            if hs:
                payload["lines"].append(f"ℹ️ 每週健康度快照: as_of={asof} {hs}")
            else:
                payload["lines"].append(f"ℹ️ 每週健康度快照: as_of={asof}（健康）")
        elif args.mode == "check":
            # check 模式：停更門檻只「告警」，絕不 selfheal（P0 修正——原實作 check+gap>=3 會自癒，已移除）
            if gap is None:
                # 休市日曆不可用/未覆蓋：無法判定停更——回報 MONITORING，不誤發停更告警（反向 fail-closed）
                payload["lines"].append(
                    "⚠️ MONITORING: 休市日曆（TWSE 官方端點與專案交易日曆）不可用/未覆蓋判定區間"
                    "——停更工作日數無法判定，未以日曆日替代（不當資料錯誤）")
                if "DATA_ERROR" not in classes and "FRESHNESS" not in classes and "MONITORING" not in classes \
                        and "MONITORING_FAILURE" not in classes:
                    classes = sorted(set(classes + ["MONITORING"]))
            elif gap >= SENTINEL_ALERT_WORKDAYS:
                payload["lines"].append(
                    f"🔴 停更告警（check 模式僅回報）：線上 as_of={asof}，已 {gap} 個工作日未推進"
                    f"——請以 --mode selfheal 經完整 Guard 評估（本模式不執行任何修復/推送）")
                exit_code = max(exit_code, 1)
                classes = sorted(set(classes + ["FRESHNESS"]))
        elif args.mode == "selfheal":
            # ── 自癒停用保護（核准書 P0）：預設停用；需 --allow-selfheal 明確人工授權 ──
            if not SELFHEAL_ENABLED:
                msg = ("ℹ️ 自動自癒目前停用（SELFHEAL_ENABLED=False）——3 工作日停更僅告警；"
                       "修復需人工評估後以 --mode selfheal --allow-selfheal 明確授權執行")
                payload["lines"].append(msg)
                payload["alerts"].append(msg)
            elif not allow_selfheal:
                msg = ("🛑 selfheal 模式需明確人工授權：請以 --mode selfheal --allow-selfheal 執行"
                       "（不得只靠模式旗標取得授權；Cron/排程不得繞過）")
                payload["lines"].append(msg)
                payload["alerts"].append(msg)
                exit_code = max(exit_code, 1)
            elif gap is None:
                payload["lines"].append(
                    "⚠️ MONITORING: 休市日曆不可用——無法判定工作日落後，不進入自癒評估（fail-closed）")
                if "DATA_ERROR" not in classes and "FRESHNESS" not in classes and "MONITORING" not in classes \
                        and "MONITORING_FAILURE" not in classes:
                    classes = sorted(set(classes + ["MONITORING"]))
            elif gap < SENTINEL_ALERT_WORKDAYS:
                payload["lines"].append(f"ℹ️ 未達告警門檻（gap={gap} < {SENTINEL_ALERT_WORKDAYS} 工作日）——僅檢查，不自癒")
            else:
                payload["lines"].append(
                    f"🔴 資料新鮮度告警：線上 as_of={asof}，已 {gap} 個工作日未推進（今日 {taipei_today()}）——"
                    f"人工授權已確認，進入自癒評估（需全部 Guard 通過）")
                heal = selfheal(snapshot_ctx(doc, src_dates, asof), git_status, actions,
                                maturity=maturity)
                payload["selfheal"] = heal
                if heal.get("blocked"):
                    payload["lines"].append(heal["blocked"])
                    payload["alerts"].append(heal["blocked"])
                    exit_code = max(exit_code, 1)
                    classes = sorted(set(classes + ["SELFHEAL_BLOCKED"]))
                elif heal.get("alert"):
                    payload["lines"].append(heal["alert"])
                    payload["alerts"].append(heal["alert"])
                    exit_code = max(exit_code, 1)
                else:
                    payload["lines"].append("✅ 自癒完成且已驗證（靜默語義：本輪無需人工）")
                    if exit_code == 0:
                        classes = ["SELFHEALED"]

    # ── 輸出 ──
    header = ("❌ " if exit_code == 1 else "🛑 " if exit_code == 2 else
              ("✅ " if classes[0] in ("HEALTHY", "SELFHEALED", "MONITORING") else "⚠️ "))
    if args.json:
        print(build_json(args.mode, exit_code, classes, payload))
    else:
        print("\n".join(check_report({**payload, "classification": classes})))
    # flock 由 lock_f 生命週期自動釋放
    return exit_code


if __name__ == "__main__":
    sys.exit(main())

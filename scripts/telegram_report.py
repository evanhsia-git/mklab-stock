#!/usr/bin/env python3
"""MKLAB-STOCK Telegram 通知整合（Phase 4-7，v1.3）——workflow_run 監聽報告。

架構：不修改任何既有 workflow。telegram-notify.yml 以 workflow_run 監聽
daily-update / qa-gate / pages-build-deployment 三個 workflow 的完成事件，
呼叫本腳本組訊息後交 telegram_notify.send() 發送。

防濫發設計：
- daily-update success：僅當「daily」job 為 success 時發每日報告（一則彙總）；
  其他班（weekly-roe/us-market/…）的 run 一律靜默
- daily-update failure/cancelled：一則 P0 彙整告警（列所有非成功 job）
- qa-gate failure：一則 P0 QA 異常告警（artifact 下載 qa-result.json，
  列 ERROR 檢查明細）；success 靜默（每日報告的 QA 欄已涵蓋）
- pages-build-deployment：success 靜默（常態）；failure 一則 P0
- 通知模組自身失敗不再觸發通知（本 workflow 不被自己監聽，無循環）

資料誠信：
- 所有數值來自線上真實檔案（raw.githubusercontent）與 GitHub API
- 取不到的欄位標 N/A / UNKNOWN / NOT_RUN，禁止猜測
- SKIPPED/CANCELLED/UNKNOWN 一律不當作 PASS
- 每日系統健康分層檢查（v1.3）：主判定＝公開網站 HEAD 可達性（零權限，
  驗證使用者實際能否開啟網站）；補充＝官方 Pages builds API（需 pages
  權限，查不到時僅標 N/A，不得反轉主判定——GITHUB_TOKEN 無 pages:read
  時該 API 回 404，不得誤報為「部署不正常」）

安全：
- GITHUB_TOKEN 僅用於查詢自家 repo 的 runs/jobs/artifacts（actions: read）
- 任何例外輸出經 telegram_notify.mask_secret 遮蔽
- 本腳本任何失敗都不影響資料更新／QA／部署（獨立 workflow，且 exit 永遠 0）
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from telegram_notify import send, mask_secret, load_config, Config  # noqa: E402
import update_state  # noqa: E402
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "data"))
import market_months  # noqa: E402

REPO = "evanhsia-git/mklab-stock"
RAW = f"https://raw.githubusercontent.com/{REPO}/main"
API = f"https://api.github.com/repos/{REPO}"
SITE_URL = f"https://evanhsia-git.github.io/mklab-stock/"  # 公開站點（部署主判定，零權限）

MONITORED = {
    "daily-update": "daily-update",
    "qa-gate": "qa-gate",
    "github-pages": "pages",
    "pages build and deployment": "pages",
    "health-check": "health-check",
}

TAIPEI = dt.timezone(dt.timedelta(hours=8))


# ===== Phase C-3：新月份檔優先讀取輔助 =====
def _current_month() -> str:
    """回傳 Asia/Taipei YYYY-MM，供月份檔名稱解析。"""
    local = dt.datetime.now(TAIPEI)
    return local.strftime("%Y-%m")


def _canonical_key(item: dict) -> str | None:
    """標的識別鍵：統一使用 code || yf，避免不同檔案採不同順序導致錯誤去重。"""
    if not isinstance(item, dict):
        return None
    return item.get("code") or item.get("yf")


def _validate_indices_structure(doc) -> bool:
    """驗證新月份檔結構：根節點為 dict，indices 為 list，且每個元素為 dict。"""
    if not isinstance(doc, dict):
        return False
    indices = doc.get("indices")
    if not isinstance(indices, list):
        return False
    for item in indices:
        if not isinstance(item, dict):
            return False
    return True


def _validate_etfs_structure(doc) -> bool:
    """驗證 ETF 月份檔結構：根節點為 dict，etfs 為 list，且每個元素為 dict。"""
    if not isinstance(doc, dict):
        return False
    etfs = doc.get("etfs")
    if not isinstance(etfs, list):
        return False
    for item in etfs:
        if not isinstance(item, dict):
            return False
    return True


def _validate_macro_structure(doc) -> bool:
    """驗證 Macro 月份檔結構：根節點為 dict，meta 為 dict，data_domain=data_category=正確，macro 為非空 dict。"""
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    if meta.get("data_domain") != "global-market":
        return False
    if meta.get("data_category") != "macro":
        return False
    macro = doc.get("macro")
    if not isinstance(macro, dict):
        return False
    if len(macro) < 1:
        return False
    return True


def _validate_etf_month_file(doc, expected_domain: str, expected_month: str) -> bool:
    """驗證 TW/US ETF 月份檔結構。

    檢查：root 為 object，meta 為 object，data_domain 符合預期，
    data_category 為 market，month 相符，market_data 為非空 list，
    record_count 存在且等於實際筆數，無重複識別碼，市場歸屬正確。
    """
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    if meta.get("data_domain") != expected_domain:
        return False
    if meta.get("data_category") != "market":
        return False
    if meta.get("month") != expected_month:
        return False
    market_data = doc.get("market_data")
    if not isinstance(market_data, list):
        return False
    if len(market_data) < 1:
        return False
    # record_count 嚴格驗證
    record_count = meta.get("record_count")
    if record_count is None:
        return False
    if isinstance(record_count, bool) or not isinstance(record_count, int):
        return False
    if record_count != len(market_data):
        return False
    # 無重複識別碼（US ETF 月檔按交易日累積，識別碼為代號＋日期）
    if expected_domain == "us-etf":
        codes = [(_canonical_key(e), e.get("date")) for e in market_data if _canonical_key(e)]
    else:
        codes = [_canonical_key(e) for e in market_data if _canonical_key(e)]
    if len(codes) != len(set(codes)):
        return False
    # 市場歸屬正確
    if expected_domain == "tw-etf":
        for e in market_data:
            yf = e.get("yf", "")
            if not (yf.endswith(".TW") or yf.endswith(".TWO")):
                return False
    elif expected_domain == "us-etf":
        # 月檔涵蓋全部美股 ETF，不限總覽的 7 檔；只排除帶交易所後綴的台灣／國際標的
        for e in market_data:
            yf = e.get("yf")
            if not isinstance(yf, str) or not yf or "." in yf:
                return False
    return True


_US_ETF_OVERVIEW = {"SPY", "IVV", "VOO", "QQQ", "TLT", "GLD", "EEM"}


def _us_etf_overview(doc) -> list:
    """US ETF 月檔中總覽用的 7 檔，各取最新交易日一列（與 data-client.js 一致）。"""
    latest = {}
    for e in _extract_etf_market_data(doc):
        key = _canonical_key(e)
        if key in _US_ETF_OVERVIEW and (key not in latest or (e.get("date") or "") > (latest[key].get("date") or "")):
            latest[key] = e
    return list(latest.values())


def _extract_etf_market_data(doc) -> list:
    """從驗證通過的 ETF 月份檔中提取 market_data。"""
    if not isinstance(doc, dict):
        return []
    return doc.get("market_data", []) or []


def _is_tw_etf_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於台灣 ETF（.TW 或 .TWO 結尾）。"""
    if not isinstance(yf, str) or not yf:
        return False
    return yf.endswith(".TW") or yf.endswith(".TWO")


def _load_data(rel: str):
    return _fetch_json_or_none(f"data/{rel}")


def _load_latest_macro() -> dict:
    """讀取 macro＋alternatives 月檔最新值，缺漏時由舊 indices.json.macro 補上。

    回傳：{"macro": {...}, "_source": "new-monthly" | "fallback" | "missing"}
    """
    return market_months.read_macro(_load_data, _current_month())


def _load_latest_indices() -> dict:
    """優先讀取新獨立月份檔（global-market / international-market），
    任一失敗則 fallback 到舊 data/indices.json。

    合併規則（與 data-client.js indices() 一致）：
    - International Market 指數/ETF 優先保留（含 CN/HK/JP/KR/EU 分類）
    - Global Market 僅補充不重疊的項目
    - macro 與未遷移類別（TW/US ETF）保留自舊 indices.json
    """
    month = _current_month()
    core = market_months.read_core(_load_data, month)

    # 三類新月份檔皆可用時，優先使用新資料
    if core is not None:
        old = _load_data("indices.json") or {}
        indices, intl_etfs = core["indices"], core["etfs"]

        # International Market ETF 優先；舊 etfs 僅補充不重疊項目（統一 code || yf）
        intl_etf_codes = {_canonical_key(e) for e in intl_etfs if _canonical_key(e)}
        other_etfs = [e for e in (old.get("etfs") or []) if _canonical_key(e) not in intl_etf_codes]

        # P4: TW ETF / US ETF 從新月份檔讀取（獨立驗證，互不影響）
        tw_etf_data = market_months.try_expand_rows(_fetch_json_or_none(f"data/tw-etf/tw-etf-market-{month}.json"))
        us_etf_data = market_months.try_expand_rows(_fetch_json_or_none(f"data/us-etf/us-etf-market-{month}.json"))

        tw_etfs = []
        us_etfs = []

        # TW ETF：新檔有效則使用，否則 fallback 到舊資料中的 TW ETF
        if tw_etf_data is not None and _validate_etf_month_file(tw_etf_data, "tw-etf", month):
            tw_etfs = _extract_etf_market_data(tw_etf_data)
        else:
            # Fallback：僅從舊 indices.json 中提取 TW ETF
            old_etfs = old.get("etfs", []) or []
            tw_etfs = [e for e in old_etfs if _is_tw_etf_yf(e.get("yf", ""))]

        # US ETF：新檔有效則使用，否則 fallback 到舊資料中的 US ETF
        if us_etf_data is not None and _validate_etf_month_file(us_etf_data, "us-etf", month):
            us_etfs = _us_etf_overview(us_etf_data)
        else:
            # Fallback：僅從舊 indices.json 中提取 US ETF
            old_etfs = old.get("etfs", []) or []
            us_etfs = [e for e in old_etfs if e.get("yf", "") in _US_ETF_OVERVIEW]

        tw_etf_codes = {_canonical_key(e) for e in tw_etfs if _canonical_key(e)}
        us_etf_codes = {_canonical_key(e) for e in us_etfs if _canonical_key(e)}

        # 從 other_etfs 中移除已在 TW/US ETF 新檔/fallback 中的項目
        other_etfs = [e for e in other_etfs if _canonical_key(e) not in tw_etf_codes and _canonical_key(e) not in us_etf_codes]

        etfs = intl_etfs + tw_etfs + us_etfs + other_etfs

        return {
            "meta": {
                **core["meta"],
                "source": "新月份檔優先（global-market / international-market / tw-etf / us-etf）+ indices.json fallback",
                "month": month,
                "index_count": sum(1 for i in indices if i.get("close") is not None),
                "etf_count": sum(1 for e in etfs if e.get("close") is not None),
                "macro_count": len(old.get("macro") or {}),
            },
            "indices": indices,
            "etfs": etfs,
            "macro": old.get("macro", {}),
            "unavailable_indices": core["unavailable_indices"],
        }

    # 任一新資料失敗 → 全部 fallback 到舊 indices.json
    return _fetch_json_or_none("data/indices.json") or {}


# ===== 現有函數 =====
RETRY_GRACE_SECONDS = 45
# QA artifact 上傳可能短暫延遲；只在 workflow 已 completed 且 conclusion=failure 時重試。
QA_ARTIFACT_ATTEMPTS = 3
QA_ARTIFACT_RETRY_SECONDS = 2


def _get(url: str, token: str | None = None, timeout: int = 25):
    req = urllib.request.Request(url, headers={
        "User-Agent": "mklab-notify/1.1",
        "Accept": "application/vnd.github+json",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_raw(path: str):
    with urllib.request.urlopen(f"{RAW}/{path}", timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _head_site(url: str = SITE_URL, timeout: int = 15) -> int:
    """公開站點 HEAD 檢查（部署主判定，零權限匿名可達）。
    回傳 HTTP status；例外向上拋出，由呼叫端分類（HTTPError=站點明確回錯、
    其他=網路層無法確認）。"""
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": "mklab-notify/1.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return int(resp.status)


def _fetch_json_or_none(path: str, token: str | None = None):
    try:
        return _get_raw(path) if token is None else _get(f"{API}/{path}", token)
    except Exception as exc:
        print(f"[warn] {mask_secret(str(exc))}", file=sys.stderr)
        return None


def _fmt_dt(iso: str | None) -> str:
    if not iso:
        return "UNKNOWN"
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TAIPEI)
        return t.strftime("%Y-%m-%d %H:%M:%S 台北")
    except (ValueError, TypeError):
        return "UNKNOWN"


def _duration(start: str | None, end: str | None) -> str:
    try:
        if not start or not end:
            return "N/A"
        s = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
        e = dt.datetime.fromisoformat(end.replace("Z", "+00:00"))
        secs = int((e - s).total_seconds())
        return f"{secs // 60}分{secs % 60:02d}秒" if secs >= 60 else f"{secs}秒"
    except (ValueError, TypeError, AttributeError):
        return "N/A"


# ------------------------------------------------------------ 每日報告 ----

def _manifest_history_summary(manifest: dict) -> str:
    """以 manifest 的年度檔案索引呈現歷史行情，不從 fetch-log 猜測。"""
    markets = manifest.get("markets")
    if not isinstance(markets, dict) or not isinstance(markets.get("prices"), dict):
        return "未取得（Manifest 結構錯誤）"
    markets = markets["prices"]
    parts = []
    for market, label in (("tw", "TW"), ("us", "US")):
        years = markets.get(market)
        if not isinstance(years, dict) or not years:
            parts.append(f"{label}：未取得")
            continue
        valid = [v for v in years.values() if isinstance(v, dict)
                 and v.get("date_from") and v.get("date_to")
                 and isinstance(v.get("records"), int)]
        if not valid:
            parts.append(f"{label}：未取得")
            continue
        start, end = min(v["date_from"] for v in valid), max(v["date_to"] for v in valid)
        records = sum(v["records"] for v in valid)
        latest = max(valid, key=lambda v: str(v.get("date_to", "")))
        parts.append(f"{label}：{start}～{end}／{len(valid)} 年檔／{records:,} 筆／最新年度 {latest.get('symbols', 'UNKNOWN')} 檔")
    return "；".join(parts)


def _core_json_problems(documents: dict) -> list[str]:
    """檢查每日網站核心資料 JSON 的解析結果及必要結構。"""
    specs = {
        "stocks.json": "stocks", "us-stocks.json": "stocks",
        "etf-meta.json": "etfs", "us-etfs.json": "etfs",
        "indices.json": "indices",
    }
    problems = []
    for name, key in specs.items():
        doc = documents.get(name)
        if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
            problems.append(f"{name}：缺檔／meta")
        elif not isinstance(doc.get(key), list) or not doc[key]:
            problems.append(f"{name}：{key} 缺失或空值")
    manifest = documents.get("manifest.json")
    markets = manifest.get("markets") if isinstance(manifest, dict) else None
    prices = markets.get("prices") if isinstance(markets, dict) else None
    if not isinstance(prices, dict):
        problems.append("manifest.json：markets.prices 結構錯誤")
        prices = {}
    for market in ("tw", "us"):
        years = prices.get(market)
        if not isinstance(years, dict) or not years:
            problems.append(f"manifest.json：{market.upper()} 歷史索引缺失")
            continue
        for year, item in years.items():
            valid = (
                isinstance(item, dict)
                and isinstance(item.get("path"), str)
                and isinstance(item.get("records"), int) and item["records"] >= 0
                and isinstance(item.get("symbols"), int) and item["symbols"] >= 0
                and isinstance(item.get("date_from"), str)
                and isinstance(item.get("date_to"), str)
            )
            if not valid:
                problems.append(f"manifest.json：{market}/{year} 欄位不完整")
                break
    return problems


def _tw_holiday_knowledge(year: int):
    """該年台股休市日：回 (休市日集合, 已知起日, 已知迄日)；無法取得回 None。

    重用 mklab_watchdog 的休市日曆（TWSE 官方端點，備援 data/reference/trade-calendar.json），
    不另建日曆。延遲載入：看門狗模組載入失敗時，報告仍須能發送。
    """
    try:
        import mklab_watchdog
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return mklab_watchdog.holiday_knowledge(year, repo=repo_root)
    except Exception as exc:  # noqa: BLE001 — 日曆不可用＝未知，由呼叫端標示 UNKNOWN
        print(f"[warn] tw holiday calendar: {mask_secret(str(exc))[:60]}", file=sys.stderr)
        return None


def _expected_tw_trade_date(now: dt.datetime) -> tuple[str, str | None]:
    """最近應有台股收盤日，扣除週末與國定休市日。

    回 (expected, confirmed)：expected 把日曆未涵蓋的工作日當成交易日；
    confirmed 是日曆能證實的最近交易日（15 天內找不到為 None）。兩者相同代表日曆已涵蓋。
    """
    local = now.astimezone(TAIPEI)
    day = local.date()
    if local.time() < dt.time(13, 30):
        day -= dt.timedelta(days=1)
    expected, knowledge = None, {}
    for _ in range(15):  # 長於農曆春節連假
        if day.weekday() < 5:
            if day.year not in knowledge:
                knowledge[day.year] = _tw_holiday_knowledge(day.year)
            known = knowledge[day.year]
            covered = known is not None and known[1] <= day <= known[2]
            if not (covered and day in known[0]):
                expected = expected or day.isoformat()
                if covered:
                    return expected, day.isoformat()
        day -= dt.timedelta(days=1)
    return expected, None


US_EASTERN = ZoneInfo("America/New_York")
US_UPDATE_GRACE = dt.timedelta(hours=12)  # 收盤後 12 小時仍未入庫才算落後（涵蓋早班與 GitHub 延遲）


def _us_sessions() -> list[dt.date]:
    """近一個月實際有交易的美東日期（SPY 日線，自然排除美股假日）；取不到回空清單。"""
    for host in ("query1", "query2"):
        url = f"https://{host}.finance.yahoo.com/v8/finance/chart/SPY?range=1mo&interval=1d"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                stamps = json.load(resp)["chart"]["result"][0]["timestamp"]
            return sorted({dt.datetime.fromtimestamp(t, US_EASTERN).date() for t in stamps})
        except Exception as exc:  # noqa: BLE001 — 取不到＝未知，由呼叫端標示 UNKNOWN
            print(f"[warn] us sessions {host}: {mask_secret(str(exc))[:60]}", file=sys.stderr)
    return []


def _us_freshness(now: dt.datetime, metas: dict) -> tuple[str, str]:
    """美股行情新鮮度：回 (FRESH／STALE／UNKNOWN, 顯示文字)。metas＝{名稱: meta}。"""
    dates = {name: update_state.us_trade_date_from_meta(meta) for name, meta in metas.items()}
    shown = "、".join(f"{name} {date or '無有效交易日'}" for name, date in dates.items())
    due = [day for day in _us_sessions()
           if dt.datetime.combine(day, dt.time(16), US_EASTERN) + US_UPDATE_GRACE <= now]
    if not due:
        return "UNKNOWN", f"UNKNOWN（{shown}；無法取得美股交易日）"
    expected = due[-1].isoformat()
    if any(date and date < expected for date in dates.values()):
        return "STALE", f"STALE（{shown}；應有收盤日 {expected}）"
    if not all(dates.values()):
        return "UNKNOWN", f"UNKNOWN（{shown}；應有收盤日 {expected}）"
    return "FRESH", f"FRESH（{shown}；應有收盤日 {expected}）"


def build_daily_report(run, token: str | None, now: dt.datetime | None = None) -> str:
    """每日系統健康報告：服務、資料、QA、部署維運分層；缺資料不猜測。"""
    now = now or dt.datetime.now(TAIPEI)
    stocks = _fetch_json_or_none("data/stocks.json") or {}
    us = _fetch_json_or_none("data/us/us-stocks.json") or {}
    flog = _fetch_json_or_none("data/fetch-log.json") or {}
    emeta_doc = _fetch_json_or_none("data/etf-meta.json") or {}
    usetf = _fetch_json_or_none("data/us/us-etfs.json") or {}
    idxdoc = _load_latest_indices() or {}
    manifest = _fetch_json_or_none("data/manifest.json") or {}

    def _meta(document):
        value = document.get("meta") if isinstance(document, dict) else None
        return value if isinstance(value, dict) else {}

    smeta, umeta = _meta(stocks), _meta(us)
    emeta, usetf_meta = _meta(emeta_doc), _meta(usetf)
    idx_meta = _meta(idxdoc)

    # 行情新鮮度獨立於 JSON 結構與 QA PASS；不得只因網站/QA 正常就回報 HEALTHY。
    tw_expected, tw_confirmed = _expected_tw_trade_date(now)
    tw_actual = smeta.get("as_of")
    tw_has_date = isinstance(tw_actual, str) and len(tw_actual) >= 10
    tw_stale = tw_has_date and tw_confirmed is not None and tw_actual[:10] < tw_confirmed
    tw_calendar_unknown = tw_has_date and not tw_stale and tw_actual[:10] < tw_expected
    tw_freshness_unknown = not tw_has_date or tw_calendar_unknown
    if tw_stale:
        tw_freshness_line = f"STALE（資料 {tw_actual[:10]} < 應有收盤日 {tw_confirmed}）"
    elif tw_calendar_unknown:
        tw_freshness_line = (f"UNKNOWN（資料 {tw_actual[:10]}；無法取得休市日曆，"
                             f"不能確認 {tw_expected} 是否為交易日）")
    elif tw_freshness_unknown:
        tw_freshness_line = f"UNKNOWN（無有效 as_of；預期至少 {tw_expected}）"
    else:
        tw_freshness_line = f"FRESH（{tw_actual[:10]}，應有收盤日 {tw_expected}）"
    us_freshness, us_freshness_line = _us_freshness(now, {"個股": umeta, "ETF": usetf_meta})
    det = flog.get("details") if isinstance(flog, dict) else {}
    det = det if isinstance(det, dict) else {}

    # ETF 持股採半月週期：只呈現持久化狀態，不納入每日行情 freshness／overall 健康判定。
    update_state = flog.get("update_state") if isinstance(flog, dict) else {}
    update_state = update_state if isinstance(update_state, dict) else {}
    holdings_state = update_state.get("tw-etf-holdings")
    if isinstance(holdings_state, dict):
        period = str(holdings_state.get("period") or "UNKNOWN")
        status = str(holdings_state.get("status") or "UNKNOWN")
        failed = holdings_state.get("failed_sources")
        failed = failed if isinstance(failed, list) else []
        data_as_of = str(holdings_state.get("data_as_of") or "未提供")
        old = (holdings_state.get("outdated_count") or 0) + (holdings_state.get("undated_count") or 0)
        if old:
            data_as_of += f"（最新一檔；另有 {old} 檔逾一個月或無日期）"
        last_success = str(holdings_state.get("last_success") or "無")
        holdings_line = (f"週期 {period}／{status}／資料日 {data_as_of}／"
                         f"失敗來源 {','.join(str(x) for x in failed) if failed else '無'}／"
                         f"最近成功 {last_success}")
    else:
        holdings_line = "未取得週期狀態（UNKNOWN）"

    emarkets = {}
    etf_rows = emeta_doc.get("etfs") if isinstance(emeta_doc, dict) else []
    for etf in etf_rows if isinstance(etf_rows, list) else []:
        market = etf.get("market") if isinstance(etf, dict) else None
        if market:
            emarkets[market] = emarkets.get(market, 0) + 1

    qa_line = "UNKNOWN（無法取得 QA 執行結果）"
    try:
        runs = _get(f"{API}/actions/workflows/qa-gate.yml/runs?per_page=5", token)
        for item in runs.get("workflow_runs", []):
            conclusion = item.get("conclusion")
            if conclusion in ("success", "failure", "cancelled"):
                qa_line = {"success": "PASS", "failure": "FAIL", "cancelled": "CANCELLED"}[conclusion]
                break
        else:
            qa_line = "NOT_RUN（尚無已完成的 QA 執行）"
    except Exception as exc:
        qa_line = f"UNKNOWN（{mask_secret(str(exc))[:60]}）"

    # 首頁與實際首頁載入的核心 CSS/JS 分開檢查。
    site_state = "UNKNOWN"
    try:
        site_state = "UP" if _head_site() == 200 else "DOWN"
    except urllib.error.HTTPError as exc:
        site_state = "DOWN"
        print(f"[warn] site HEAD: HTTP {exc.code}", file=sys.stderr)
    except Exception as exc:
        print(f"[warn] site HEAD: {mask_secret(str(exc))[:60]}", file=sys.stderr)

    core_assets = (
        "assets/css/mklab-theme.css", "assets/css/layout.css",
        "assets/css/component.css", "assets/css/mobile.css",
        "assets/js/data-client.js", "assets/js/mklab-core.js",
        "vendor/echarts.min.js", "assets/js/mklab-chart.js",
    )
    asset_failures, asset_unknown = [], []
    if site_state == "UP":
        for path in core_assets:
            try:
                if _head_site(SITE_URL + path) != 200:
                    asset_failures.append(path)
            except urllib.error.HTTPError:
                asset_failures.append(path)
            except Exception:
                asset_unknown.append(path)

    documents = {
        "stocks.json": stocks, "us-stocks.json": us,
        "etf-meta.json": emeta_doc, "us-etfs.json": usetf,
        "indices.json": idxdoc, "manifest.json": manifest,
    }
    json_problems = _core_json_problems(documents)
    history_line = _manifest_history_summary(manifest) if isinstance(manifest, dict) else "未取得"

    # Pages build 僅為維運資訊，不取代網站可達性判定。
    api_status, api_commit = None, None
    api_unavailable, api_unknown = False, False
    try:
        build = _get(f"{API}/pages/builds/latest", token)
        api_status = build.get("status") if isinstance(build, dict) else None
        api_commit = str(build.get("commit") or "")[:7] if isinstance(build, dict) else ""
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404):
            api_unavailable = True  # 權限不足或資源不可見：N/A
        else:
            api_unknown = True
        print(f"[warn] pages api: HTTP {exc.code}", file=sys.stderr)
    except Exception as exc:
        api_unknown = True  # timeout/DNS 等網路層錯誤：UNKNOWN
        print(f"[warn] pages api: {mask_secret(str(exc))[:60]}", file=sys.stderr)

    pages_line = {
        "UP": "正常（首頁可達）",
        "DOWN": "不正常（首頁不可達）",
        "UNKNOWN": "UNKNOWN（首頁可達性無法確認）",
    }[site_state]
    if api_unavailable:
        publish_line = "N/A（Pages API 403/404／權限不足）"
    elif api_unknown:
        publish_line = "UNKNOWN（Pages API 網路或服務狀態無法確認）"
    elif api_status == "built":
        publish_line = f"成功（build built@{api_commit or 'commit 未提供'}）"
    elif api_status == "errored":
        publish_line = f"失敗（最新 Pages build errored@{api_commit or 'commit 未提供'}）"
    else:
        publish_line = f"UNKNOWN（未識別的 build 狀態：{str(api_status)[:30] if api_status else 'status 缺失'}）"

    # 首頁不可達優先 DOWN；資源/資料或 QA 明確失敗為 DEGRADED；
    # 無法確認必要狀態則 UNKNOWN；只有全部必要層級 PASS 才 HEALTHY。
    if site_state == "DOWN":
        overall = "DOWN"
    elif site_state == "UNKNOWN":
        overall = "UNKNOWN"
    elif asset_failures or json_problems or tw_stale or us_freshness == "STALE" or qa_line in ("FAIL", "CANCELLED"):
        overall = "DEGRADED"
    elif asset_unknown or tw_freshness_unknown or us_freshness == "UNKNOWN" or qa_line != "PASS":
        overall = "UNKNOWN"
    else:
        overall = "HEALTHY"

    def _size(path):
        try:
            req = urllib.request.Request(f"{RAW}/{path}", method="HEAD",
                                         headers={"User-Agent": "mklab-notify/1.1"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return int(resp.headers.get("Content-Length") or 0)
        except Exception:
            return None

    def _kb(number):
        return f"{number:,} bytes（{number // 1024} KB）" if number else "未取得"

    sz_stocks, sz_us = _size("data/stocks.json"), _size("data/us/us-stocks.json")
    old_stocks = 1_331_022
    var = f"{sz_stocks - old_stocks:+,} bytes vs 11-25 基準" if sz_stocks else "未取得"

    written = flog.get("written") if isinstance(flog, dict) else None
    err = flog.get("error") if isinstance(flog, dict) else None
    fallback = ("已使用" if det.get("twse_stale_vs_tpex") else
                "未使用" if "twse_stale_vs_tpex" in det else "未記錄（fetch-log 無此欄位）")

    tw_daily_state = update_state.get("tw-stock-daily")
    tw_daily_state = tw_daily_state if isinstance(tw_daily_state, dict) else {}
    partial_lines = []
    if flog.get("outcome") == "partial":
        partial_lines.append(
            f"台股行情：PARTIAL／目標日 {flog.get('target_trade_date', 'UNKNOWN')}／"
            f"連續 {tw_daily_state.get('consecutive_partial', tw_daily_state.get('attempts', 1))} 輪")
        markets = flog.get("markets") if isinstance(flog.get("markets"), dict) else {}
        for market in ("TWSE", "TPEX"):
            detail = markets.get(market) if isinstance(markets.get(market), dict) else {}
            symbols = detail.get("pending_symbols")
            if isinstance(symbols, list) and symbols:
                codes = "、".join(str(x.get("sym") or "?") for x in symbols
                                  if isinstance(x, dict))
                partial_lines.append(
                    f"待補代碼 {market}（{len(symbols)}）：{codes or '明細未提供'}")
            elif detail.get("pending_rows"):
                partial_lines.append(
                    f"待補代碼 {market}：明細未提供（待補 {detail.get('pending_rows')} 檔）")
    elif flog.get("outcome") == "complete" and tw_daily_state.get("last_attempt_result") == "complete":
        partial_lines.append("台股行情：已恢復 complete（前次 partial 缺口已結束）")

    lines = [
        "【MKLAB-STOCK 每日系統健康報告】",
        "",
        f"日期：{now.strftime('%Y-%m-%d')}",
        f"執行時間：{_fmt_dt(run.get('run_started_at'))}",
        f"總耗時：{_duration(run.get('run_started_at'), run.get('updated_at'))}",
        "",
        "【整體健康】",
        f"狀態：{overall}",
        f"網站服務：{pages_line}",
        f"核心資源：{'SKIPPED（首頁不可達）' if site_state == 'DOWN' else 'UNKNOWN（首頁狀態未確認）' if site_state == 'UNKNOWN' else 'FAIL ' + ', '.join(asset_failures) if asset_failures else 'PASS' if not asset_unknown else 'UNKNOWN ' + ', '.join(asset_unknown)}",
        f"核心資料 JSON：{'FAIL ' + '；'.join(json_problems) if json_problems else 'PASS（6 類核心 JSON 結構完整）'}",
        "",
        "【資料更新】",
        f"台股：{smeta.get('as_of', '未取得')}（{smeta.get('count', '未取得')} 檔）",
        f"台股行情新鮮度：{tw_freshness_line}",
        f"美股：{umeta.get('as_of', '未取得')}（{umeta.get('count', '未取得')} 檔）",
        f"美股行情新鮮度：{us_freshness_line}",
        f"台股 ETF：{emeta.get('as_of', '未取得')}（上市 {emarkets.get('TWSE', 0)}／上櫃 {emarkets.get('TPEx', 0)} 檔）",
        f"台股 ETF 持股：{holdings_line}",
        f"美股 ETF：{usetf_meta.get('as_of', '未取得')}（{usetf_meta.get('count', '未取得')} 檔）",
        f"全球指數：{idx_meta.get('as_of', '未取得')}（指數 {idx_meta.get('index_count', '未取得')}／ETF {idx_meta.get('etf_count', '未取得')}／總經 {idx_meta.get('macro_count', '未取得')}）",
        f"歷史行情：{history_line}",
        "",
        "【資料品質】",
        *partial_lines,
        f"資料筆數：{smeta.get('count', '未取得')}",
        f"更新成功筆數：{written if written is not None else '未提供（fetch-log 無此欄位）'}",
        f"更新失敗：{str(err)[:80] if err else '無錯誤紀錄'}",
        "缺漏欄位：未提供（每日報告未下載 qa-result artifact）",
        f"備援來源：{fallback}",
        "",
        "【QA 品質閘門】",
        f"執行結果：{qa_line}",
        "檢查總數：未取得（每日報告未下載 qa-result artifact）",
        "",
        "【資料庫容量】",
        f"stocks.json：{_kb(sz_stocks)}（容量變化：{var}）",
        f"us-stocks.json：{_kb(sz_us)}",
        "容量門檻：未納入每日監控（以既有 qa-gate 規則為準）",
        "",
        "【部署維運（輔助）】",
        f"GitHub Pages：{pages_line}",
        f"最新發布：{publish_line}",
        "LKG 狀態：未啟用（依專案規劃，P3 保留介面）",
        "",
        "【相關連結】",
        f"GitHub Actions：{run.get('html_url', '未提供')}",
        f"MKLAB-STOCK 網站：{SITE_URL}",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------ QA 異常 ----

def build_qa_alert(run, token: str | None) -> str:
    """QA failure 分類：有明確 ERROR 才是 P0；報告缺失/無 ERROR 是執行故障 P1。"""
    run_id = run.get("id")
    report = None
    artifact_problem = "找不到 qa-report artifact"
    for attempt in range(1, QA_ARTIFACT_ATTEMPTS + 1):
        try:
            arts = _get(f"{API}/actions/runs/{run_id}/artifacts", token)
            qa_art = next((a for a in arts.get("artifacts", [])
                           if a.get("name") == "qa-report"), None)
            if not qa_art:
                artifact_problem = "找不到 qa-report artifact"
            else:
                # GitHub archive_download_url 先回 302；簽名 Blob URL 不帶 GitHub Authorization。
                class _NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, req, fp, code, msg, headers, newurl):
                        return None

                first = urllib.request.Request(qa_art["archive_download_url"], headers={
                    "User-Agent": "mklab-notify/1.1",
                    "Authorization": f"Bearer {token}",
                })
                opener = urllib.request.build_opener(_NoRedirect)
                try:
                    opener.open(first, timeout=40)
                    raise ValueError("預期 302 redirect，但直接拿到 200")
                except urllib.error.HTTPError as exc:
                    if exc.code not in (301, 302, 303, 307, 308):
                        raise
                    location = exc.headers.get("Location")
                if not location:
                    raise ValueError("302 回應缺少 Location")
                with urllib.request.urlopen(location, timeout=60) as response:
                    with zipfile.ZipFile(io.BytesIO(response.read())) as zf:
                        name = next((n for n in zf.namelist()
                                     if n.endswith("qa-result.json")), None)
                        if not name:
                            raise ValueError("qa-result.json 不在 qa-report artifact")
                        report = json.loads(zf.read(name).decode("utf-8"))
                break
        except Exception as exc:
            artifact_problem = mask_secret(str(exc))[:100]
        if attempt < QA_ARTIFACT_ATTEMPTS:
            time.sleep(QA_ARTIFACT_RETRY_SECONDS)

    errors = ([c for c in report.get("checks", []) if c.get("status") == "ERROR"]
              if isinstance(report, dict) else [])
    confirmed_quality_failure = bool(errors) and report.get("allow_deploy") is False
    if confirmed_quality_failure:
        severity = "P0 Critical"
        summary = (f"{len(errors)} 項 QA ERROR／"
                   f"{report.get('warnings', '?')} 項 WARNING／allow_deploy=False")
        block_reason = "是（已確認 QA ERROR，fail closed）"
    elif report is None:
        severity = "P1 QA 執行故障"
        summary = f"無法取得有效 QA 報告：{artifact_problem}"
        block_reason = "是（QA 結果未知，fail closed；不是已確認的品質錯誤）"
    else:
        severity = "P1 QA 執行故障"
        summary = (f"workflow failure，但報告未確認品質 ERROR；"
                   f"allow_deploy={report.get('allow_deploy')}／"
                   f"ERROR={len(errors)}")
        block_reason = "是（QA 未成功完成，fail closed；請檢查 Actions 日誌）"

    lines = [
        "🚨 MKLAB-STOCK QA 異常通知",
        "",
        f"嚴重程度：{severity}",
        f"發生時間：{_fmt_dt(run.get('run_started_at'))}",
        f"Workflow 名稱：{run.get('name')}",
        f"Git commit：{str(run.get('head_sha'))[:8]}",
        f"GitHub Actions Run URL：{run.get('html_url')}",
        "",
        f"總結：{summary}",
    ]
    for check in errors[:10]:
        lines.append("")
        lines.append(f"• 規則：[{check.get('cat', 'N/A')}] {check.get('name', 'N/A')}")
        detail = str(check.get("detail") or "")[:220]
        lines.append(f"  明細：{detail if detail else 'N/A'}")
    if len(errors) > 10:
        lines.append(f"  …另有 {len(errors) - 10} 項，見 artifact")
    lines.extend(["", f"是否阻擋發布：{block_reason}"])
    return "\n".join(lines)

# ------------------------------------------------------------ 失敗彙整 ----

def build_failure_summary(run, token: str | None) -> str:
    """Phase 7：daily-update 失敗的一則彙整（列所有非成功 job，不逐檔轟炸）。"""
    run_id = run.get("id")
    failed_jobs: list[str] = []
    try:
        jobs = _get(f"{API}/actions/runs/{run_id}/jobs", token)
        for j in jobs.get("jobs", []):
            if j.get("conclusion") not in ("success", "skipped"):
                failed_jobs.append(f"• {j.get('name')}（{j.get('conclusion')}）")
    except Exception as exc:
        failed_jobs.append(f"• （無法列舉 jobs：{mask_secret(str(exc))[:60]}）")
    return "\n".join([
        "🚨 MKLAB-STOCK 每日更新失敗",
        "",
        f"嚴重程度：P0 Critical",
        f"發生時間：{_fmt_dt(run.get('run_started_at'))}",
        f"Git commit：{str(run.get('head_sha'))[:8]}",
        f"Run URL：{run.get('html_url')}",
        "",
        "失敗／非正常結束的 job：",
        *(failed_jobs or ["• （清單取得失敗）"]),
    ])


def build_pages_alert(run, token: str | None) -> str:
    return "\n".join([
        "🚨 MKLAB-STOCK GitHub Pages 部署失敗",
        "",
        f"嚴重程度：P0 Critical",
        f"發生時間：{_fmt_dt(run.get('run_started_at'))}",
        f"Git commit：{str(run.get('head_sha'))[:8]}",
        f"Run URL：{run.get('html_url')}",
        "",
        "網站可能停留在舊版本。請檢查 Pages workflow 日誌。",
    ])


# -------------------------------------------------------------- 分派 ----

def build_no_data_execution_summary(run: dict, token: str | None) -> str:
    """排程 Run 整體 success 但五個資料群組全部未成功執行時，明確通知而非靜默。"""
    data_jobs = {"tw-stock", "tw-etf", "us-stock", "us-etf", "global-market"}
    try:
        payload = _get(f"{API}/actions/runs/{run.get('id')}/jobs?per_page=100", token)
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        selected = [j for j in jobs if j.get("name") in data_jobs]
        if any(j.get("conclusion") == "success" for j in selected):
            return ""
        by_name = {j.get("name"): j.get("conclusion") or "UNKNOWN" for j in selected}
        guard = next((j.get("conclusion") or "UNKNOWN" for j in jobs
                      if j.get("name") == "schedule-guard"), "UNKNOWN")
        details = [f"• {name}：{by_name.get(name, 'NOT_FOUND')}"
                   for name in sorted(data_jobs)]
        evidence_complete = (
            len(selected) == len(data_jobs)
            and set(by_name) == data_jobs
            and all(by_name[name] in {"skipped", "failure", "cancelled"} for name in data_jobs)
        )
        evidence = ("五個資料群組 Job 均已取得非成功結果"
                    if evidence_complete else "資料群組 Job 證據不完整，無法確認五組均未成功")
        classification = "NO_DATA_EXECUTED" if evidence_complete else "EXECUTION_STATUS_UNKNOWN"
    except Exception as exc:
        details = [f"• Jobs 查詢失敗：{mask_secret(str(exc))[:100]}"]
        guard = "UNKNOWN"
        evidence = "監控證據不足"
        classification = "EXECUTION_STATUS_UNKNOWN"
    return "\n".join([
        "⚠️ MKLAB-STOCK 排程執行狀態需確認",
        "",
        f"分類：{classification}",
        f"發生時間：{_fmt_dt(run.get('run_started_at'))}",
        f"Run URL：{run.get('html_url')}",
        f"schedule-guard Job：{guard}",
        f"證據：{evidence}",
        "",
        "資料群組 Job 結果：",
        *details,
        "",
        "請檢查 Guard 的台北時間／schedule／拒絕原因與各 Job 的 if 條件；本通知不會觸發補抓。",
    ])

def _has_successful_data_job(run: dict, token: str | None) -> bool:
    """成功的 daily-update 只有在至少一個資料群組 job 成功時才發每日報告。

    workflow_dispatch 的非執行群組可能全部 skipped，但 workflow 整體仍為 success；
    retry-or-report 成功也不代表有資料群組執行，因此不列入判斷。
    """
    data_jobs = {"tw-stock", "tw-etf", "us-stock", "us-etf", "global-market"}
    try:
        payload = _get(f"{API}/actions/runs/{run.get('id')}/jobs?per_page=100", token)
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        return any(j.get("name") in data_jobs and j.get("conclusion") == "success"
                   for j in jobs)
    except Exception as exc:
        # 無法確認是否有資料群組實際完成時，靜默而非發出可能誤導的每日更新報告。
        print(f"[skip] 無法確認 daily-update 資料群組 job 結果：{mask_secret(str(exc))[:80]}",
              file=sys.stderr)
        return False


def _has_pending_retry(run: dict, token: str | None) -> bool:
    """重試感知：retry-or-report 偵測到資料 job 失敗時會 dispatch 同 workflow 的新 run
    （gh workflow run daily-update.yml -f retry=1）。若已存在「啟動時間晚於本次 run 結束、
    仍在跑」的同 workflow run，本次失敗靜默——重試 run 結束時會再觸發 workflow_run 事件：
    成功發每日報告；最終失敗（retry=1 不再重試）時照常告警。

    不限 head_sha（dispatch 與查詢之間 main 可能被其他班推進）。
    查詢失敗回 False（保守：不吞警報，寧可誤報也不漏報）。"""
    try:
        runs = _get(f"{API}/actions/workflows/daily-update.yml/runs?per_page=15", token)
        this_end = run.get("updated_at") or ""
        for r in runs.get("workflow_runs", []):
            if r.get("id") == run.get("id"):
                continue
            started = r.get("run_started_at") or ""
            if (this_end and started > this_end
                    and r.get("status") in ("queued", "in_progress", "waiting")):
                return True
    except Exception as exc:
        print(f"[warn] pending-retry 查詢失敗（保守照常發）: {mask_secret(str(exc))[:60]}",
              file=sys.stderr)
    return False


def decide_and_build(name: str, conclusion: str, run: dict, token: str | None):
    """回傳 (要通知?, 訊息)。success 的 qa-gate/pages 靜默（防濫發）。"""
    key = MONITORED.get(name)
    if key == "health-check":
        return True, build_daily_report(run, token)
    if key == "daily-update":
        if conclusion in ("failure", "cancelled"):
            # 兩段式重試感知（2026-12-03，Ivan 反映「actions 還沒全跑完成就先收到失敗訊息」）：
            # retry-or-report 的 dispatch 與 run completed 之間有秒級 race——先查一次，
            # 無 pending 再等寬限後複查一次，仍無才發失敗告警。
            if _has_pending_retry(run, token):
                print("[skip] 偵測到重試 run 進行中——本次失敗靜默，等重試結果")
                return False, ""
            time.sleep(RETRY_GRACE_SECONDS)
            if _has_pending_retry(run, token):
                print("[skip] 寬限期內偵測到重試 run——本次失敗靜默，等重試結果")
                return False, ""
            return True, build_failure_summary(run, token)
        if conclusion == "success":
            # 排程事件若五個資料群組全部未成功，不能把 workflow success 當成資料更新成功。
            # workflow_dispatch 的刻意部分執行仍維持靜默。
            if run.get("event") == "schedule":
                message = build_no_data_execution_summary(run, token)
                if message:
                    return True, message
            print("[skip] daily-update success：資料群組有成功執行或非 schedule 事件")
            return False, ""
        return False, ""
    if key == "qa-gate":
        # cancelled 通常是同 PR 新 commit 觸發 cancel-in-progress=true 的正常淘汰，
        # 不代表 QA 測試失敗；不得發送 P0，也不得把它視為 PASS。
        if conclusion == "cancelled":
            print("[skip] qa-gate cancelled——舊執行被取代或人工取消，不發正式品質警報")
            return False, ""
        if conclusion in ("failure", "timed_out", "startup_failure", "action_required"):
            return True, build_qa_alert(run, token)
        # success / skipped / neutral 等狀態靜默；非 success 仍由 branch protection 擋住。
        return False, ""
    if key == "pages":
        if conclusion == "failure":
            return True, build_pages_alert(run, token)
        return False, ""
    return False, ""


def main() -> int:
    name = os.environ.get("WF_RUN_NAME", "")
    conclusion = os.environ.get("WF_RUN_CONCLUSION", "")
    run = {
        "id": int(os.environ.get("WF_RUN_ID") or 0),
        "event": os.environ.get("WF_RUN_EVENT", ""),
        "name": name,
        "conclusion": conclusion,
        "head_sha": os.environ.get("WF_RUN_HEAD_SHA", ""),
        "html_url": os.environ.get("WF_RUN_URL", ""),
        "run_started_at": os.environ.get("WF_RUN_STARTED_AT", ""),
        "updated_at": os.environ.get("WF_RUN_UPDATED_AT", ""),
    }
    token = os.environ.get("GITHUB_TOKEN") or None
    if name == "health-check":
        started = dt.datetime.now(TAIPEI).isoformat(timespec="seconds")
        run["run_started_at"] = started
        run["updated_at"] = started
    if name not in MONITORED:
        print(f"[skip] 未監聽的 workflow: {name}")
        return 0
    notify, message = decide_and_build(name, conclusion, run, token)
    if not notify or not message.strip():
        print(f"[skip] {name} {conclusion}——依防濫發規則靜默")
        return 0
    cfg: Config = load_config()
    result = send(message, config=cfg)
    print(f"TELEGRAM_RESULT={result.status}")
    print(f"TELEGRAM_DETAIL={result.detail}")
    return 0  # 通知失敗一律不影響任何主流程


if __name__ == "__main__":
    sys.exit(main())

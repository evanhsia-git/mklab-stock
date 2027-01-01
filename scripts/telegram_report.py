#!/usr/bin/env python3
"""MKLAB-STOCK Telegram 通知整合（Phase 4-7，v1.3）——workflow_run 監聽報告。

架構：不修改任何既有 workflow。telegram-notify.yml 以 workflow_run 監聽
daily-update / qa-gate / pages-build-deployment 三個 workflow 的完成事件，
呼叫本腳本組訊息後交 telegram_notify.send() 發送。

防濫發設計：
- daily-update success：僅當「daily」job 為 success 時發每日報告（一則彙總）；
  其他班（weekly-roe/us-market/…）的 run 一律靜默
- daily-update failure/cancelled：一則 P0 彙整告警（列所有非成功 job）
- qa-gate failure（PR 與正式版本）：一則告警，分清楚是修改中的 PR 或正式版本，並列出沒過的測試
  （job log）與資料檢查（artifact 的 qa-result.json）；success 靜默（每日報告的 QA 欄已涵蓋）
- github-pages（正式版本先檢查再部署）：success 靜默；檢查沒過發上述檢查告警，
  部署本身失敗發部署告警，兩者都是一則 P0
- 通知模組自身失敗不再觸發通知（本 workflow 不被自己監聽，無循環）

資料誠信：
- 所有數值來自線上真實檔案（raw.githubusercontent）與 GitHub API
- 取不到的欄位標「未取得」或「無法確認」，禁止猜測
- 每日報告給人看：不出現英文狀態碼；沒有資料可報的欄位不列出
- SKIPPED/CANCELLED/UNKNOWN 一律不當作 PASS
- 每日系統健康分層檢查（v1.3）：主判定＝公開網站 HEAD 可達性（零權限，
  驗證使用者實際能否開啟網站）；補充＝官方 Pages builds API（需 pages
  權限，查不到時僅標「查不到」，不得反轉主判定——GITHUB_TOKEN 無 pages:read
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
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from telegram_notify import send, mask_secret, load_config, Config  # noqa: E402
import update_state  # noqa: E402
from watchdog_telegram import CONCLUSION_NAMES, FAILED as FAILED_CONCLUSIONS, failure_reason, job_name  # noqa: E402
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
    "tdcc-weekly": "tdcc",
    "pages build and deployment": "pages",
    "health-check": "health-check",
}

TAIPEI = dt.timezone(dt.timedelta(hours=8))


# ===== 新月份檔優先讀取：規則全在 market_months（每日摘要、資料庫稽核、Telegram 共用同一份）=====
_current_month = market_months.current_month


def _load_data(rel: str):
    return _fetch_json_or_none(f"data/{rel}")


def _load_latest_macro() -> dict:
    return market_months.read_macro(_load_data, _current_month())


def _load_latest_indices() -> dict:
    return market_months.read_overview(_load_data, _current_month())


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


RAW_RETRY_DELAYS = (3, 10)  # 秒；raw.githubusercontent 偶發 503（Backend.max_conn reached）
# 重試後仍因伺服器／網路問題讀不到的路徑：報告寫「讀取失敗」，不得寫成缺檔。
_UNREACHABLE: set[str] = set()


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


def _get_raw(path: str):
    # 已有多個檔案重試仍失敗時不再重試，避免超過通知 job 的時間上限。
    delays = RAW_RETRY_DELAYS if len(_UNREACHABLE) < 3 else ()
    for delay in (*delays, None):
        try:
            with urllib.request.urlopen(f"{RAW}/{path}", timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            if delay is None or not _is_transient(exc):
                raise
            time.sleep(delay)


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
        if token is None and _is_transient(exc):
            _UNREACHABLE.add(path)
        print(f"[warn] {mask_secret(str(exc))}", file=sys.stderr)
        return None


def _fmt_dt(iso: str | None) -> str:
    if not iso:
        return "未取得"
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TAIPEI)
        return t.strftime("%Y-%m-%d %H:%M:%S 台北")
    except (ValueError, TypeError):
        return "未取得"


# ------------------------------------------------------------ 每日報告 ----

def _manifest_history_summary(manifest: dict) -> str:
    """以 manifest 的年度檔案索引呈現歷史行情，不從 fetch-log 猜測。"""
    markets = manifest.get("markets")
    if not isinstance(markets, dict) or not isinstance(markets.get("prices"), dict):
        return "未取得（歷史索引格式錯誤）"
    markets = markets["prices"]
    parts = []
    for market, label in (("tw", "台股"), ("us", "美股")):
        years = markets.get(market)
        if not isinstance(years, dict) or not years:
            parts.append(f"{label} 未取得")
            continue
        valid = [v for v in years.values() if isinstance(v, dict)
                 and v.get("date_from") and v.get("date_to")
                 and isinstance(v.get("records"), int)]
        if not valid:
            parts.append(f"{label} 未取得")
            continue
        start, end = min(v["date_from"] for v in valid), max(v["date_to"] for v in valid)
        records = sum(v["records"] for v in valid)
        latest = max(valid, key=lambda v: str(v.get("date_to", "")))
        parts.append(f"{label} {start}～{end}（{records:,} 筆，最新年度 {latest.get('symbols', '未取得')} 檔）")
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
            problems.append(f"manifest.json：{'台股' if market == 'tw' else '美股'}歷史索引缺失")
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
    due = [day for day in _us_sessions()
           if dt.datetime.combine(day, dt.time(16), US_EASTERN) + US_UPDATE_GRACE <= now]
    expected = due[-1].isoformat() if due else None
    labels = {name: date or "無有效交易日" for name, date in dates.items()}
    # 剛收盤就抓到的行情（finalized=false）若比應有交易日更新，不是落後也不是不明，只是尚未定稿
    for name, meta in metas.items():
        newer = str(meta.get("trade_date") or "")
        if expected and not dates[name] and newer > expected:
            dates[name], labels[name] = newer, f"{newer} 尚未定稿"
    shown = "、".join(f"{name} {label}" for name, label in labels.items())
    if not expected:
        return "UNKNOWN", f"無法確認是否最新（{shown}；查不到美股交易日）"
    if any(date and date < expected for date in dates.values()):
        return "STALE", f"落後（{shown}；應該要有 {expected}）"
    if not all(dates.values()):
        return "UNKNOWN", f"無法確認是否最新（{shown}；應該要有 {expected}）"
    return "FRESH", f"已是最新（{shown}）"


HOLDINGS_STATUS = {"succeeded": "已更新", "partial": "只更新了一部分", "failed": "更新失敗", "attempted": "更新中"}


def _updated(meta: dict) -> str:
    """meta.as_of → 台北時間「YYYY-MM-DD HH:MM 更新」；只有日期時原樣顯示。"""
    raw = str(meta.get("as_of") or "")
    if not raw:
        return "更新時間未取得"
    try:
        utc = dt.datetime.strptime(raw, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=dt.timezone.utc)
        raw = utc.astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        pass
    return f"{raw} 更新"


def _half_month(period) -> str:
    """「2026-12-H1」→「12 月上半月」；格式不符時原樣顯示。"""
    parts = str(period or "").split("-")
    if len(parts) == 3 and parts[1].isdigit() and parts[2] in ("H1", "H2"):
        return f"{int(parts[1])} 月{'上' if parts[2] == 'H1' else '下'}半月"
    return str(period or "本期")


def _unreadable(name: str) -> bool:
    """該核心資料是否因伺服器／網路問題沒讀到（不是檔案不存在）。"""
    prefixes = {"us-stocks.json": ("data/us-stock/", "data/us/us-stocks.json"),
                "us-etfs.json": ("data/us/us-etfs.json",)}.get(name, (f"data/{name}",))
    return any(path.startswith(prefixes) for path in _UNREACHABLE)


def build_daily_report(run, token: str | None, now: dt.datetime | None = None) -> str:
    """每日系統健康報告：服務、資料、QA、部署維運分層；缺資料不猜測。"""
    now = now or dt.datetime.now(TAIPEI)
    _UNREACHABLE.clear()
    stocks = _fetch_json_or_none("data/stocks.json") or {}
    us = market_months.read_us_stocks(_load_data, _current_month())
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

    # 行情新鮮度獨立於 JSON 結構與 QA PASS；不得只因網站/QA 正常就回報正常。
    tw_expected, tw_confirmed = _expected_tw_trade_date(now)
    tw_actual = smeta.get("as_of")
    tw_has_date = isinstance(tw_actual, str) and len(tw_actual) >= 10
    tw_stale = tw_has_date and tw_confirmed is not None and tw_actual[:10] < tw_confirmed
    tw_calendar_unknown = tw_has_date and not tw_stale and tw_actual[:10] < tw_expected
    tw_freshness_unknown = not tw_has_date or tw_calendar_unknown
    if tw_stale:
        tw_freshness_line = f"落後（資料日 {tw_actual[:10]}，應該要有 {tw_confirmed}）"
    elif tw_calendar_unknown:
        tw_freshness_line = (f"無法確認是否最新（資料日 {tw_actual[:10]}；查不到休市日曆，"
                             f"不能確認 {tw_expected} 是否為交易日）")
    elif tw_freshness_unknown:
        tw_freshness_line = f"無法確認是否最新（沒有資料日期，應該要有 {tw_expected}）"
    else:
        tw_freshness_line = f"已是最新（資料日 {tw_actual[:10]}）"
    us_freshness, us_freshness_line = _us_freshness(now, {"個股": umeta, "ETF": usetf_meta})
    det = flog.get("details") if isinstance(flog, dict) else {}
    det = det if isinstance(det, dict) else {}

    # ETF 持股採半月週期：只呈現持久化狀態，不納入每日行情 freshness／overall 健康判定。
    update_state = flog.get("update_state") if isinstance(flog, dict) else {}
    update_state = update_state if isinstance(update_state, dict) else {}
    holdings_state = update_state.get("tw-etf-holdings")
    if isinstance(holdings_state, dict):
        status = HOLDINGS_STATUS.get(holdings_state.get("status"), "狀態不明")
        failed = holdings_state.get("failed_sources")
        failed = failed if isinstance(failed, list) else []
        old = (holdings_state.get("outdated_count") or 0) + (holdings_state.get("undated_count") or 0)
        holdings_line = "，".join([
            f"{_half_month(holdings_state.get('period'))}{status}",
            *([f"失敗來源 {'、'.join(str(x) for x in failed)}"] if failed else []),
            f"最新一檔的資料日 {holdings_state.get('data_as_of') or '未取得'}",
            *([f"{old} 檔超過一個月沒更新或沒有日期"] if old else []),
            f"上次成功 {str(holdings_state.get('last_success') or '無')[:16].replace('T', ' ')}",
        ])
    else:
        holdings_line = "未取得更新狀態"

    emarkets = {}
    etf_rows = emeta_doc.get("etfs") if isinstance(emeta_doc, dict) else []
    for etf in etf_rows if isinstance(etf_rows, list) else []:
        market = etf.get("market") if isinstance(etf, dict) else None
        if market:
            emarkets[market] = emarkets.get(market, 0) + 1

    qa_state, qa_line = "UNKNOWN", "無法確認（查不到檢查結果）"
    try:
        runs = _get(f"{API}/actions/workflows/github-pages.yml/runs?branch=main&per_page=10", token)
        for item in runs.get("workflow_runs", []):
            if item.get("event") == "pull_request" or item.get("conclusion") in (None, "skipped"):
                continue
            conclusion = _qa_conclusion(item.get("id"), token)
            if conclusion in ("success", "failure", "cancelled"):
                qa_state = conclusion
                qa_line = {"success": "通過", "failure": "沒有通過", "cancelled": "已取消，沒有結果"}[conclusion]
                break
        else:
            qa_line = "無法確認（還沒有跑完的檢查）"
    except Exception as exc:
        qa_line = f"無法確認（{mask_secret(str(exc))[:60]}）"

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
        "assets/js/page-shell.js", "assets/js/data-client.js", "assets/js/mklab-core.js",
        "assets/js/table-views.js", "vendor/echarts.min.js", "assets/js/mklab-chart.js",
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
    unread = [name for name in (p.split("：")[0] for p in json_problems) if _unreadable(name)]
    json_problems = [p for p in json_problems if p.split("：")[0] not in unread]
    unread_lines = [f"{name}：讀取失敗（伺服器暫時沒回應）" for name in unread]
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
        "UP": "可以正常開啟",
        "DOWN": "打不開",
        "UNKNOWN": "無法確認能不能開啟",
    }[site_state]
    if api_unavailable:
        publish_line = "查不到（沒有讀取權限，不影響網站）"
    elif api_unknown:
        publish_line = "無法確認（查詢失敗）"
    elif api_status == "built":
        publish_line = f"成功（版本 {api_commit or '未提供'}）"
    elif api_status == "errored":
        publish_line = f"失敗（版本 {api_commit or '未提供'}），網站可能停在舊版"
    else:
        publish_line = f"無法確認（狀態：{str(api_status)[:30] if api_status else '未提供'}）"

    # 首頁不可達優先；資源/資料或 QA 明確失敗為有問題；
    # 無法確認必要狀態則標無法確認；只有全部必要層級通過才算正常。
    problems = [text for bad, text in (
        (asset_failures, "網頁檔案讀不到"),
        (json_problems, "資料檔不完整"),
        (tw_stale, "台股行情落後"),
        (us_freshness == "STALE", "美股行情落後"),
        (qa_state in ("failure", "cancelled"), "品質檢查沒有通過"),
    ) if bad]
    unsure = [text for bad, text in (
        (asset_unknown, "網頁檔案"),
        (unread, "資料檔讀取"),
        (tw_freshness_unknown, "台股行情日期"),
        (us_freshness == "UNKNOWN", "美股行情日期"),
        (qa_state == "UNKNOWN", "品質檢查"),
    ) if bad]
    if site_state == "DOWN":
        overall = "🚨 網站打不開"
    elif site_state == "UNKNOWN":
        overall = "❔ 無法確認網站能不能開啟"
    elif problems:
        overall = "⚠️ 有問題：" + "、".join(problems)
    elif unsure:
        overall = "❔ 無法確認：" + "、".join(unsure)
    else:
        overall = "✅ 正常"

    if site_state != "UP":
        assets_line = "沒有檢查（網站沒有回應）"
    elif asset_failures:
        assets_line = "讀不到 " + "、".join(asset_failures)
    elif asset_unknown:
        assets_line = "無法確認 " + "、".join(asset_unknown)
    else:
        assets_line = "正常"

    def _size(path):
        try:
            req = urllib.request.Request(f"{RAW}/{path}", method="HEAD",
                                         headers={"User-Agent": "mklab-notify/1.1"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return int(resp.headers.get("Content-Length") or 0)
        except Exception:
            return None

    def _kb(number):
        return f"{number / 1024:,.0f} KB" if number else "未取得"

    sz_stocks, sz_us = _size("data/stocks.json"), _size(f"data/us-stock/market/us-stock-market-{_current_month()}.json")
    err = flog.get("error") if isinstance(flog, dict) else None

    tw_daily_state = update_state.get("tw-stock-daily")
    tw_daily_state = tw_daily_state if isinstance(tw_daily_state, dict) else {}
    partial_lines = []
    if flog.get("outcome") == "partial":
        partial_lines.append(
            f"台股行情只更新了一部分：目標日 {flog.get('target_trade_date', '未取得')}，"
            f"連續 {tw_daily_state.get('consecutive_partial', tw_daily_state.get('attempts', 1))} 次")
        markets = flog.get("markets") if isinstance(flog.get("markets"), dict) else {}
        for market, label in (("TWSE", "上市"), ("TPEX", "上櫃")):
            detail = markets.get(market) if isinstance(markets.get(market), dict) else {}
            symbols = detail.get("pending_symbols")
            if isinstance(symbols, list) and symbols:
                codes = "、".join(str(x.get("sym") or "?") for x in symbols
                                  if isinstance(x, dict))
                partial_lines.append(
                    f"{label}待補 {len(symbols)} 檔：{codes or '沒有明細'}")
            elif detail.get("pending_rows"):
                partial_lines.append(
                    f"{label}待補 {detail.get('pending_rows')} 檔（沒有明細）")
    elif flog.get("outcome") == "complete" and tw_daily_state.get("last_attempt_result") == "complete":
        partial_lines.append("台股行情已全部更新，先前的缺漏已補齊")

    lines = [
        "【MKLAB-STOCK 每日系統健康報告】",
        f"{now.astimezone(TAIPEI).strftime('%Y-%m-%d %H:%M')}（台北）",
        "",
        f"狀態：{overall}",
        "",
        "【網站】",
        f"首頁：{pages_line}",
        f"網頁檔案：{assets_line}",
        f"資料檔：{'；'.join(json_problems + unread_lines) or '6 類都完整'}",
        f"最近一次部署：{publish_line}",
        "",
        "【行情是否最新】",
        f"台股：{tw_freshness_line}",
        f"美股：{us_freshness_line}",
        *partial_lines,
        *([f"最近一次更新的錯誤：{mask_secret(str(err))[:80]}"] if err else []),
        "",
        "【各類資料】",
        f"台股個股：{smeta.get('count', '未取得')} 檔",
        f"台股 ETF：{_updated(emeta)}（上市 {emarkets.get('TWSE', 0)} 檔、上櫃 {emarkets.get('TPEx', 0)} 檔）",
        f"台股 ETF 持股：{holdings_line}",
        f"美股個股：{_updated(umeta)}（{umeta.get('count', '未取得')} 檔）",
        f"美股 ETF：{_updated(usetf_meta)}（{usetf_meta.get('count', '未取得')} 檔）",
        f"全球市場：{_updated(idx_meta)}（指數 {idx_meta.get('index_count', '未取得')}、"
        f"ETF {idx_meta.get('etf_count', '未取得')}、總經 {idx_meta.get('macro_count', '未取得')}）",
        f"歷史行情：{history_line}",
        f"檔案大小：台股個股 {_kb(sz_stocks)}、美股個股 {_kb(sz_us)}",
        "",
        f"品質檢查：{qa_line}",
        "",
        f"執行紀錄：{run.get('html_url', '未提供')}",
        f"網站：{SITE_URL}",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------ QA 異常 ----

def _download(url: str, token: str | None) -> bytes:
    """下載 artifact／job log。GitHub 先回 302；簽名 Blob URL 不帶 GitHub Authorization。"""
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    first = urllib.request.Request(url, headers={
        "User-Agent": "mklab-notify/1.1",
        "Authorization": f"Bearer {token}",
    })
    try:
        urllib.request.build_opener(_NoRedirect).open(first, timeout=40)
        raise ValueError("預期 302 redirect，但直接拿到 200")
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        location = exc.headers.get("Location")
    if not location:
        raise ValueError("302 回應缺少 Location")
    with urllib.request.urlopen(location, timeout=60) as response:
        return response.read()


def _fetch_qa_report(run_id, token: str | None) -> tuple[dict | None, str]:
    """下載 qa-result.json；回 (報告, 取不到的原因)。"""
    problem = "找不到報告檔"
    for attempt in range(1, QA_ARTIFACT_ATTEMPTS + 1):
        try:
            arts = _get(f"{API}/actions/runs/{run_id}/artifacts", token)
            qa_art = next((a for a in arts.get("artifacts", [])
                           if a.get("name") == "qa-report"), None)
            if qa_art:
                with zipfile.ZipFile(io.BytesIO(_download(qa_art["archive_download_url"], token))) as zf:
                    name = next((n for n in zf.namelist() if n.endswith("qa-result.json")), None)
                    if not name:
                        raise ValueError("報告檔裡沒有檢查結果")
                    return json.loads(zf.read(name).decode("utf-8")), ""
            problem = "找不到報告檔"
        except Exception as exc:
            problem = mask_secret(str(exc))[:100]
        if attempt < QA_ARTIFACT_ATTEMPTS:
            time.sleep(QA_ARTIFACT_RETRY_SECONDS)
    return None, problem


TEST_STEP = "全部測試"  # qa-gate.yml 執行 tests/run_all.py 的步驟名稱開頭
_TEST_FILE_RE = re.compile(r"^(PASS|FAIL|SKIP|TIMEOUT)\s+[\d.]+s\s+tests/(\S+)")
_TEST_CASE_RE = re.compile(r"^\s*(?:FAIL\s+(.+)|(?:FAIL|ERROR): (\S+).*)$")


def _failed_tests(log: str) -> list[tuple[str, list[str]]]:
    """tests/run_all.py 的 job log → [(測試檔, [沒過的項目])]。"""
    found, cases = [], None
    for line in log.splitlines():
        line = re.sub(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line)
        header = _TEST_FILE_RE.match(line)
        if header:
            cases = None
            if header[1] in ("FAIL", "TIMEOUT"):
                cases = ["執行太久，沒有跑完"] if header[1] == "TIMEOUT" else []
                found.append((header[2], cases))
            continue
        if line.startswith("檔案層級合計"):
            break
        case = _TEST_CASE_RE.match(line) if cases is not None else None
        if case:
            text = (case[1] or case[2]).strip().replace(" :: ", "（", 1)
            text += "）" if case[1] and " :: " in case[1] else ""
            if text not in cases:
                cases.append(text)
    return found


def _qa_conclusion(run_id, token: str | None) -> str | None:
    """github-pages run 內檢查工作（verify，呼叫 qa-gate.yml）的結果；沒有這個工作時回 None。"""
    jobs = _get(f"{API}/actions/runs/{run_id}/jobs", token).get("jobs", [])
    conclusion = next((j.get("conclusion") for j in jobs
                       if str(j.get("name")).startswith("verify")), None)
    return "failure" if conclusion in FAILED_CONCLUSIONS else conclusion


def _failed_step(run_id, token: str | None) -> tuple[str, list[tuple[str, list[str]]]]:
    """失敗的步驟名稱；若是程式測試，另附沒過的測試。查不到時回空值。"""
    try:
        jobs = _get(f"{API}/actions/runs/{run_id}/jobs", token).get("jobs", [])
        job, step = next((j, x["name"]) for j in jobs for x in j.get("steps") or []
                         if x.get("conclusion") in FAILED_CONCLUSIONS)
    except Exception as exc:  # noqa: BLE001 — 查不到＝未知，訊息仍須能發送
        print(f"[warn] 失敗步驟查詢: {mask_secret(str(exc))[:80]}", file=sys.stderr)
        return "", []
    if not step.startswith(TEST_STEP):
        return step, []
    try:
        log = _download(f"{API}/actions/jobs/{job['id']}/logs", token).decode("utf-8", "replace")
        return step, _failed_tests(log)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 測試紀錄下載: {mask_secret(str(exc))[:80]}", file=sys.stderr)
        return step, []


def _scope_lines(run) -> list[str]:
    """失敗發生在修改中的 PR 時，說明是哪個 PR；正式版本回空清單。"""
    if run.get("event") != "pull_request":
        return []
    number = f" {run['pr_number']}" if run.get("pr_number") else ""
    title = run.get("title") or run.get("head_branch") or ""
    return [f"修改中的 PR{number}{'：' + title if title else ''}",
            "影響：只有這個 PR 還不能合併，正式網站和資料不受影響"]


def build_qa_alert(run, token: str | None) -> str:
    """QA failure：說明是修改中的 PR 還是正式版本，以及沒過的是程式測試或資料檢查。"""
    report, problem = _fetch_qa_report(run.get("id"), token)
    step, tests = _failed_step(run.get("id"), token)
    errors = ([c for c in report.get("checks", []) if c.get("status") == "ERROR"]
              if isinstance(report, dict) else [])
    if errors and report.get("allow_deploy") is False:
        what = "資料檢查沒有通過"
    elif step.startswith(TEST_STEP):
        what = "程式測試沒有通過"
    else:
        what = "檢查沒有跑完"

    scope = _scope_lines(run)
    lines = [f"🔧 MKLAB-STOCK PR 的{what}" if scope else f"🚨 MKLAB-STOCK 正式版本的{what}",
             *(scope or ["影響：這個版本不會上線，網站停在上一個通過檢查的版本"]),
             f"開始時間：{_fmt_dt(run.get('run_started_at'))}", ""]
    if tests:
        lines.append("沒通過的測試：")
        for name, cases in tests[:5]:
            lines.append(f"• {name}")
            lines += [f"  - {case[:200]}" for case in cases[:5]]
            if len(cases) > 5:
                lines.append(f"  …另有 {len(cases) - 5} 項")
        if len(tests) > 5:
            lines.append(f"…另有 {len(tests) - 5} 個測試檔")
    if errors:
        lines.append(f"沒通過的資料檢查（{len(errors)} 項）：")
        for check in errors[:10]:
            lines.append(f"• {check.get('name') or '未命名的檢查'}")
            detail = str(check.get("detail") or "")[:220]
            if detail:
                lines.append(f"  {detail}")
        if len(errors) > 10:
            lines.append(f"…另有 {len(errors) - 10} 項，請看執行紀錄")
    if not tests and not errors:
        reason = f"在「{step.split('（')[0]}」這一步失敗" if step else (
            f"無法取得檢查報告（{problem}）" if report is None else "原因請看執行紀錄")
        lines.append(f"原因：{reason}")
    lines += ["", f"詳情：{run.get('html_url')}"]
    return "\n".join(lines)


# ------------------------------------------------------------ 失敗彙整 ----

def build_failure_summary(run, token: str | None) -> str:
    """Phase 7：daily-update 失敗的一則彙整（列所有非成功 job，不逐檔轟炸）。"""
    run_id = run.get("id")
    failed_jobs: list[str] = []
    try:
        jobs = _get(f"{API}/actions/runs/{run_id}/jobs", token)
        for j in jobs.get("jobs", []):
            conclusion = j.get("conclusion")
            if conclusion in ("success", "skipped"):
                continue
            step = next((x.get("name") for x in j.get("steps") or []
                         if x.get("conclusion") in FAILED_CONCLUSIONS), None)
            reason = (failure_reason(step, conclusion) if conclusion in FAILED_CONCLUSIONS
                      else CONCLUSION_NAMES.get(conclusion, "沒有結果"))
            failed_jobs.append(f"• {job_name(j.get('name'))}：{reason}")
    except Exception as exc:
        failed_jobs.append(f"• 無法取得工作清單：{mask_secret(str(exc))[:60]}")
    return "\n".join([
        "🚨 MKLAB-STOCK 每日更新失敗",
        f"開始時間：{_fmt_dt(run.get('run_started_at'))}",
        "",
        "沒有完成的工作：",
        *(failed_jobs or ["• 無法取得工作清單"]),
        "",
        f"詳情：{run.get('html_url')}",
    ])


def build_pages_alert(run, token: str | None) -> str:
    scope = _scope_lines(run)
    if scope:
        return "\n".join(["🔧 MKLAB-STOCK PR 的網站建置測試沒有通過", *scope,
                          f"開始時間：{_fmt_dt(run.get('run_started_at'))}", "",
                          f"詳情：{run.get('html_url')}"])
    return "\n".join([
        "🚨 MKLAB-STOCK 網站部署失敗",
        f"開始時間：{_fmt_dt(run.get('run_started_at'))}",
        "",
        "網站可能停留在舊版本。",
        f"詳情：{run.get('html_url')}",
    ])


# -------------------------------------------------------------- 分派 ----

def _result_name(conclusion: str) -> str:
    return CONCLUSION_NAMES.get(conclusion, "結果不明")


def build_no_data_execution_summary(run: dict, token: str | None) -> str:
    """排程 Run 整體 success 但五個資料群組全部未成功執行時，明確通知而非靜默。"""
    data_jobs = {"tw-stock", "tw-etf", "us-stock", "us-etf", "global-market"}
    try:
        payload = _get(f"{API}/actions/runs/{run.get('id')}/jobs?per_page=100", token)
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        selected = [j for j in jobs if j.get("name") in data_jobs]
        # 每月缺口核實班次本來就不更新五類資料，跑成功不算異常
        if any(j.get("conclusion") == "success" for j in selected
               + [j for j in jobs if j.get("name") == "p3-untreaded-audit"]):
            return ""
        by_name = {j.get("name"): j.get("conclusion") or "UNKNOWN" for j in selected}
        guard = next((j.get("conclusion") or "UNKNOWN" for j in jobs
                      if j.get("name") == "schedule-guard"), "UNKNOWN")
        details = [f"• {job_name(name)}：{_result_name(by_name.get(name, 'NOT_FOUND'))}"
                   for name in sorted(data_jobs)]
        evidence_complete = (
            len(selected) == len(data_jobs)
            and set(by_name) == data_jobs
            and all(by_name[name] in {"skipped", "failure", "cancelled"} for name in data_jobs)
        )
        headline = ("排程有啟動，但五類資料都沒有更新" if evidence_complete
                    else "排程有啟動，但無法確認資料是否更新")
    except Exception as exc:
        details = [f"• 無法取得工作結果：{mask_secret(str(exc))[:100]}"]
        guard = "UNKNOWN"
        headline = "排程有啟動，但無法確認資料是否更新"
    return "\n".join([
        f"⚠️ MKLAB-STOCK {headline}",
        f"開始時間：{_fmt_dt(run.get('run_started_at'))}",
        "",
        *details,
        f"• {job_name('schedule-guard')}：{_result_name(guard)}",
        "",
        "這則通知不會觸發補抓。",
        f"詳情：{run.get('html_url')}",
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
    if key == "tdcc":
        if conclusion in ("failure", "cancelled"):
            return True, "\n".join([
                "🚨 MKLAB-STOCK 集保每週存檔失敗",
                "開放資料只給最新一週，下週更新前沒存到就補不回來。",
                f"詳情：{run.get('html_url')}",
            ])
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
        if conclusion in FAILED_CONCLUSIONS:
            if run.get("event") != "pull_request":
                try:
                    if _qa_conclusion(run.get("id"), token) == "failure":
                        return True, build_qa_alert(run, token)
                except Exception as exc:  # noqa: BLE001 — 分不出原因時仍要告警
                    print(f"[warn] 檢查工作查詢: {mask_secret(str(exc))[:80]}", file=sys.stderr)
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
        "head_branch": os.environ.get("WF_RUN_HEAD_BRANCH", ""),
        "title": os.environ.get("WF_RUN_TITLE", ""),
        "pr_number": os.environ.get("WF_RUN_PR", ""),
        "run_started_at": os.environ.get("WF_RUN_STARTED_AT", ""),
        "updated_at": os.environ.get("WF_RUN_UPDATED_AT", ""),
    }
    token = os.environ.get("GITHUB_TOKEN") or None
    if name == "health-check":
        started = dt.datetime.now(TAIPEI).isoformat(timespec="seconds")
        run["run_started_at"] = started
        run["updated_at"] = started
    elif run["event"] == "workflow_dispatch" and not run["run_started_at"]:
        # 由失敗的執行自行啟動（沒有 workflow_run 事件內容），時間向 API 補查；查不到仍照常通知。
        try:
            found = _get(f"{API}/actions/runs/{run['id']}", token)
            run["run_started_at"] = found.get("run_started_at") or ""
            run["updated_at"] = found.get("updated_at") or ""
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] 執行時間查詢: {mask_secret(str(exc))[:80]}", file=sys.stderr)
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

#!/usr/bin/env python3
"""資料更新狀態紀錄與到期判斷（2026-11-26 五組整合——多 job 共用）。

狀態存放：data/fetch-log.json 頂層新增 "update_state" 鍵（向下相容——
daily 班 fetch_data.py 既有欄位一律不動；本模組讀寫時保留全部既有鍵）。

子命令:
  check <task>                 exit 0 = 到期(due)、exit 1 = 未到期(not-due)、exit 2 = 用法錯誤
  record <task> --status attempted|succeeded|failed [--failed-sources a,b]
                               succeeded/failed 時 last_* 取當下；succeeded 時自動讀對應
                               資料檔日期寫入 data_as_of（不信任呼叫者自報）。
  holdings-run [--dry-run]     投信持股半月制（上半月 1-15 日 / 下半月 16-月底）：
                               每來源獨立狀態，本期已成功的不重抓，只補失敗與未跑來源。

日期一律以 Asia/Taipei 為準（資料檔日期皆為台股/美股對應的台北更新日）。
到期判斷原則（Ivan 2026-11-26 審核規範第四節）：
  - due = 「今天(台北)還沒有成功的紀錄」且「資料日期落後」——不假設資料日期等於成功日期，
    record succeeded 時的 data_as_of 由本模組直接讀資料檔。
  - last_attempt 已在今天但未成功 → 仍視為 due（嘗試失敗需要重試）。
  - Phase B1：tw-stock-daily 另以綁定目標日 (outcome_target_date) 的 outcome
    參與到期判斷（complete→not-due、deferred/partial/failed→due），見 check_due。
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# P1：MKLAB 子程序 Python 解析（GitHub-first，不硬編碼 VPS 路徑）
# 優先順序：
#   1. MKLAB_PYTHON 環境變數（VPS 可設為 /root/venvs/quant/bin/python3）
#   2. sys.executable（目前執行環境的 Python，GitHub Actions Runner 適用）
# 不將 VPS 絕對路徑寫為所有環境共用的唯一執行路徑。
MKLAB_PY = os.environ.get("MKLAB_PYTHON") or sys.executable


def _resolve_mklab_python() -> str:
    """回傳 MKLAB 子程序應使用的 Python 可執行檔路徑。

    優先使用 MKLAB_PYTHON 環境變數，否則回退到目前執行環境的
    sys.executable。不檢查、不依賴 VPS 特定路徑。
    """
    return MKLAB_PY


def _ensure_mklab_python() -> None:
    """環境健康檢查：確認目前選定的 MKLAB Python 可執行並載入必要套件。

    僅在 MKLAB_PYTHON 環境變數被明確設定時才進行套件檢查；
    否則回退到 sys.executable，依賴執行環境（CI Runner）已預先安裝依賴。
    缺少套件時明確報錯，不得自動 pip install。
    """
    py = _resolve_mklab_python()
    # 只有當使用者透過 MKLAB_PYTHON 明確指定 Python 時，才進行套件健康檢查。
    # 未設定環境變數時，使用 sys.executable，信任執行環境已妥善準備。
    if "MKLAB_PYTHON" not in os.environ:
        return
    probe = subprocess.run(
        [py, "-c", "import pandas, requests, yfinance; print('mklab python OK')"],
        capture_output=True, text=True, timeout=15,
    )
    if probe.returncode != 0:
        raise RuntimeError(
            f"MKLAB Python 缺少必要套件：{py}\n"
            f"stderr: {probe.stderr.strip()}\n"
            f"請手動安裝依賴，不得自動 pip install。"
        )
# 測試可透過 UPDATE_STATE_PATH 指向暫存檔，避免動到正式 fetch-log.json
STATE_PATH = os.environ.get("UPDATE_STATE_PATH") or os.path.join(ROOT, "data", "fetch-log.json")
TRADE_CALENDAR_PATH = os.path.join(ROOT, "data", "reference", "trade-calendar.json")
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import market_holidays  # noqa: E402
_TPEI = timezone(timedelta(hours=8))


def _now():
    return datetime.now(_TPEI)


def _today():
    return _now().strftime("%Y-%m-%d")


class StateFileError(RuntimeError):
    """既有狀態檔不可安全讀取；呼叫端不得以空狀態覆寫原檔。"""


def _load_state():
    # 只有「檔案不存在」代表首次執行，可安全從空狀態開始。
    # JSON 損壞、最外層非 object、update_state 型別錯誤或其他 I/O 錯誤，
    # 一律拒絕載入，避免後續 record/holdings-run 將整份既有狀態覆寫成空物件。
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        doc = {}
    except (OSError, ValueError) as e:
        raise StateFileError(f"狀態檔無法安全讀取，保留原檔且拒絕覆寫：{e}") from e
    if not isinstance(doc, dict):
        raise StateFileError("狀態檔最外層不是 JSON object，保留原檔且拒絕覆寫")
    if "update_state" in doc and not isinstance(doc["update_state"], dict):
        raise StateFileError("狀態檔 update_state 不是 JSON object，保留原檔且拒絕覆寫")
    state = doc.setdefault("update_state", {})
    return doc, state


def _save_state(doc):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, STATE_PATH)


def _read_meta_date(rel, keys=("as_of", "date", "last_updated")):
    """讀資料檔的 meta 日期（回傳 YYYY-MM-DD 或 None）。us/*.json 的 'YYYY-MM-DD HH:MM:SS UTC' 取前 10 碼。"""
    p = os.path.join(ROOT, rel)
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    meta = doc.get("meta") or {}
    for k in keys:
        v = meta.get(k)
        if isinstance(v, str) and len(v) >= 10:
            return v[:10]
    # index-holdings：holdings_asof 在頂層（逐檔），取全部檔案最新
    return None


def _us_trade_date(rel):
    """美股行情檔（us-stocks.json／us-etfs.json）已收盤行情的美東交易日。

    meta.as_of 是抓取時間：台北 21:00 補跑時美股尚未開盤，as_of 已是當天、行情卻是前一交易日，
    用它判斷會誤判為「已更新」。盤中抓取（finalized=false）也不算完成。
    舊格式沒有 trade_date 時，以抓取當下最近一個已收盤的美東工作日推定。無法判斷時回 None。"""
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            meta = json.load(f).get("meta") or {}
    except (OSError, ValueError):
        return None
    return us_trade_date_from_meta(meta)


def us_trade_date_from_meta(meta):
    """同 _us_trade_date，直接吃已載入的 meta（telegram_report 讀線上檔案時共用）。"""
    if "trade_date" in meta:
        return _valid_iso_date(meta["trade_date"]) if meta.get("finalized") else None
    try:
        fetched = datetime.strptime(str(meta.get("as_of") or ""), "%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return None
    return _last_workday("us", fetched.replace(tzinfo=timezone.utc))


def _fetched_us_session(last_success):
    """由抓取成功的時間推定當時最近一個已收盤的美東交易日。"""
    try:
        at = datetime.fromisoformat(str(last_success))
    except ValueError:
        return None
    return _last_workday("us", at) if at.tzinfo else None


def _taiex_date():
    """indices.json 中加權指數的交易日。meta.as_of 是執行日，清晨更新過就會讓當天傍晚的台股指數被略過。"""
    try:
        with open(os.path.join(ROOT, "data", "indices.json"), encoding="utf-8") as f:
            rows = json.load(f)["indices"]
        return next((_valid_iso_date(r.get("as_of")) for r in rows if r.get("yf") == "^TWII"), None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


# 只看最近幾天：來源若一直沒有補上某一天，不會因此無限期重跑
UNSETTLED_LOOKBACK_DAYS = 5


def _unsettled_index_rows(now):
    """國際指數與 ETF 月檔中，最新一筆在盤中抓取、現在已經收盤的標的（應重抓收盤價）。"""
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "data")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import market_months as mm
    since = (now - timedelta(days=UNSETTLED_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    month = now.strftime("%Y-%m")
    codes = set()
    for domain, category in mm.CORE_FILES:
        rows = []
        for m in (month, mm.previous_month(month)):
            try:
                with open(os.path.join(ROOT, "data", mm.month_path(domain, category, m)), encoding="utf-8") as f:
                    doc = mm.expand_month(json.load(f))
            except (OSError, ValueError):
                continue
            if mm.valid_rows_doc(doc, category):
                rows += doc[category]
        codes |= {r["yf"] for r in mm.latest_rows(rows)
                  if r.get("finalized") is False and _valid_iso_date(r.get("as_of"))
                  and r["as_of"] >= since and mm.session_final(r.get("market"), r["as_of"], now)}
    return sorted(codes)


def _index_holdings_pending(month):
    """本月（台北）尚未成功抓取的指數替代 ETF。以 fetched_at 判斷：發行人公布的持股基準日
    必然落在上個月或更早，用基準日判斷會每天都到期。"""
    try:
        with open(os.path.join(ROOT, "data", "index-proxy.json"), encoding="utf-8") as f:
            funds = [x["key"] for x in json.load(f)["funds"]]
    except (OSError, ValueError, KeyError, TypeError):
        return ["index-proxy.json 無法讀取"]
    pending = []
    for key in funds:
        try:
            with open(os.path.join(ROOT, "data", "index-holdings", f"{key}.json"), encoding="utf-8") as f:
                fetched = str(json.load(f).get("fetched_at") or "")
        except (OSError, ValueError):
            fetched = ""
        if fetched[:7] != month:
            pending.append(key)
    return pending


def _latest_index_holdings_month():
    """data/index-holdings/*.json 的最大 holdings_asof 月份。"""
    import glob as _glob
    latest = None
    for p in _glob.glob(os.path.join(ROOT, "data", "index-holdings", "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        v = doc.get("holdings_asof")
        if isinstance(v, str) and (latest is None or v > latest):
            latest = v
    return latest[:7] if latest else None


# task → (說明, 到期判斷需要的資料檔)
TASKS = {
    "tw-stock-daily": {"file": "data/stocks.json"},
    "tw-stock-roe": {"file": None},               # 週六備援班：今天(台北週六)沒成功即到期
    "tw-stock-fundamentals": {"file": "data/raw/official/ 財報月檔"},
    "tw-etf-nav": {"file": "data/etf-nav.json"},
    "tw-etf-holdings": {"file": "data/etf-holdings.json"},
    "tw-etf-meta": {"file": "data/etf-meta.json"},
    "tw-etf-qa": {"file": None},                  # 每週一稽核：今天沒成功即到期
    "us-stock-daily": {"file": "data/us/us-stocks.json"},
    "us-etf-daily": {"file": "data/us/us-etfs.json"},
    "us-etf-holdings": {"file": "data/index-holdings/"},
    "global-indices": {"file": "data/indices.json"},
    "global-history": {"file": None},             # 月檔累積：今天沒成功即到期
}


# 每日行情類 → 對應市場（到期判斷以「最近有效交易日」為準，Phase 5 P0-4——
# 不再用星期幾擋：台北週六日 21:00 補跑班仍可補「美股週五／台股週五」未取得的資料。
# 交易日曆：tw 以官方代理日曆（reference/trade-calendar.json）解析國定假日，
# 涵蓋範圍外退「週一~五為工作日」推導；假日誤判到期時跑步後資料日期不變 →
# record succeeded（當日）→ 次日再到期 → 交易日恢復後自然取得。
# record succeeded（當日）→ 次日再到期 → 交易日恢復後自然取得。
# 白跑成本可接受（冪等抓取），不得因週末放棄尚未取得的交易日資料（Ivan 審核規範四）。
DAILY_TASK_MARKET = {
    "tw-stock-daily": "tw",
    "us-stock-daily": "us",
    "us-etf-daily": "us",
    "global-indices": "tw",      # 以加權指數交易日判斷；歐美盤中價另由 _unsettled_index_rows 觸發重抓
    "global-history": "us",      # 美股週期月檔（無單一日期欄位，以 last_success 代替）
}


def _load_tw_cal_days():
    """讀既有官方代理交易日曆（data/reference/trade-calendar.json，與
    database_audit.py、fetch_data._expected_trade_day 同一資料來源）。
    讀取/解析失敗回 []，呼叫端退回工作日推導（既有行為），不假裝已知。"""
    try:
        with open(TRADE_CALENDAR_PATH, encoding="utf-8") as f:
            doc = json.load(f)
        days = (doc.get("tw") or {}).get("trading_days") or []
        return sorted(str(d)[:10] for d in days if d)
    except Exception:
        return []


def _resolve_tw_day(candidate, cal_days):
    """候選日（已剔週末/收盤調整）對交易日曆解析，與 fetch_data._resolve_trade_day
    同規則：涵蓋範圍內取 ≤ 候選日的最近交易日（跳過國定假日）；
    日曆未涵蓋（候選日 > 末日，尚待延伸無法證明是否假日）退工作日推導。"""
    if cal_days and cal_days[0] <= candidate <= cal_days[-1]:
        earlier = [d for d in cal_days if d <= candidate]
        if earlier:
            return earlier[-1]
    return candidate


def _last_workday(market, now=None):
    """最近一個「已完成交易」的工作日（Phase 5 補充 P0-3：含收盤時間判斷）。

    tw=台北曆（13:30 收盤）；us=美東曆（16:00 收盤，zoneinfo 自動夏令/冬令）。
    收盤前的當日**不算**已完成交易日（未完成的盤中資料不得視為收盤資料）；
    美東夏令/冬令由 zoneinfo 自動換算（台北 06:30 = 美東 17:30/18:30，皆已過 16:00）。
    tw 另以官方代理交易日曆解析國定假日（涵蓋範圍內；範圍外退工作日推導——
    已知限制：日曆延伸前的新假日可能誤判到期→冪等白跑，不覆蓋有效資料）。
    與 fetch_data._expected_trade_day 共用同一日曆檔，確保兩邊應有交易日一致。"""
    try:
        from zoneinfo import ZoneInfo
        tz = _TPEI if market == "tw" else ZoneInfo("America/New_York")
    except ImportError:
        tz = _TPEI
    local = (now.astimezone(tz) if now else datetime.now(tz))
    d = local.date()
    hourf = local.hour + local.minute / 60
    if market == "tw" and hourf < 13.5:       # 台股 13:30 收盤
        d -= timedelta(days=1)
    elif market == "us" and hourf < 16:       # 美股 16:00 美東收盤
        d -= timedelta(days=1)
    holidays = market_holidays.load(market)   # 交易所公告休市日
    while d.weekday() >= 5 or d.isoformat() in holidays:
        d -= timedelta(days=1)
    if market == "tw":
        return _resolve_tw_day(d.isoformat(), _load_tw_cal_days())
    return d.isoformat()


def _valid_iso_date(v):
    """嚴格驗證完整 YYYY-MM-DD 日期字串；有效回正規化字串，否則 None。

    Phase B1 綁定使用：outcome_target_date 缺漏／格式錯誤不得誤判 complete，
    一律視為無有效綁定退回既有日期規則。

    驗收修正（2026-12-12）：原實作以 v[:10] 截斷，會把
    "2026-12-12-invalid"／"2026-12-12T00:00:00"／"2026-12-12 "（尾端空白）
    一律當成 "2026-12-12" 接受 → 附加文字的舊綁定可能冒充新交易日證據。
    現改為「完整字串必須恰好等於該日期的 ISO 形式」：
    - 不截斷（前綴空白／尾端空白／附加文字一律拒絕）
    - 不接受非法日曆日（2026-02-30、2026-13-01 由 datetime 解析拒絕）
    - 不接受非字串（None／數字／bytes／容器）
    fetch_data._expected_trade_day_full 回傳的是 date.isoformat()（恆為
    10 字元 YYYY-MM-DD），故正常流程的 target_trade_date 不受影響。"""
    if not isinstance(v, str):
        return None
    try:
        d = datetime.strptime(v, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
    # 完整比對：解析結果必須與原字串逐字相同（拒絕空白、附加文字、非零填充）
    return v if d.isoformat() == v else None


def _only_verified_no_close(rec, day, registry_path=None):
    """partial 的待補列是否全是官方已核實「當日有列、無收盤價」的無成交標的。

    這些列永遠不會有收盤價，重跑只是白花約 10 分鐘（2026-12-29 實例：20 檔）。
    任一市場沒有目標日資料、任一列未核實、或讀不到登錄檔，都回 False（照舊重跑）。
    """
    path = registry_path or os.path.join(ROOT, "data", "reference", "official-no-close-daily.json")
    try:
        with open(path, encoding="utf-8") as f:
            symbols = json.load(f)["symbols"]
        for market in (rec["markets"][m] for m in ("TWSE", "TPEX")):
            pending = market["pending_symbols"]
            if (market["status"] not in ("complete", "partial") or not market["rows_on_target"]
                    or len(pending) != market["pending_rows"]):
                return False
            if any(p["reason"] != "missing_close" or p["price_asof"] != day
                   or day not in symbols.get(p["sym"], {}).get("no_close", []) for p in pending):
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def check_due(task, state):
    """回傳 (due: bool, 說明)。到期＝資料/成功日期落後最近有效交易日，或週期任務本期未完成。"""
    info = TASKS.get(task)
    if info is None:
        raise SystemExit(f"unknown task: {task}")
    today = _today()
    rec = state.get(task) or {}
    last_success = rec.get("last_success")
    # last_success 存完整 ISO datetime（record 寫入時帶時分秒）——比較一律取日期部分 [:10]
    # 每日行情任務必須以資料檔實際日期判斷；不能因當天曾寫入 succeeded
    # 就略過 stale 檢查（例如來源回傳舊交易日、或狀態紀錄早於資料發布）。
    # 非行情週期任務仍可用當日成功紀錄去重。
    if task not in DAILY_TASK_MARKET:
        if last_success and last_success[:10] == today and rec.get("status") == "succeeded":
            return False, f"今天已 succeeded（{last_success}）"
        if last_success and last_success[:10] > today:
            return False, f"last_success {last_success} 在未來（時鐘異常防護）"

    # ── 每日行情類：資料日期（或 last_success）至少要達到「最近有效交易日」──
    if task in DAILY_TASK_MARKET:
        lw = _last_workday(DAILY_TASK_MARKET[task], _now())
        # Phase B1：tw-stock-daily 以「綁定目標日」的 outcome 參與到期判斷——
        # outcome_target_date == 最近應有交易日 (lw) 才有效：
        #   complete → not-due；deferred / partial / failed → due（到期重跑）。
        # 舊日期 complete（綁定日 < lw）落既有日期規則，不阻止新交易日執行；
        # 缺欄位／格式錯誤同樣退回日期規則，不得由 outcome 推定 complete。
        # 其他每日行情任務語意不變；週末／假日仍由 _last_workday 回退至
        # 最近有效交易日（lw），上開綁定規則於週末班同樣適用。
        if task == "tw-stock-daily":
            _ot = _valid_iso_date(rec.get("outcome_target_date"))
            _oc = rec.get("outcome")
            if _ot and _ot == lw and _oc in ("complete", "deferred", "partial", "failed"):
                if _oc == "complete":
                    return False, f"交易日完整性 outcome=complete 已綁定目標日 {lw}，不重跑"
                if _oc == "partial" and _only_verified_no_close(rec, lw):
                    return False, f"目標日 {lw} 只剩官方核實無成交的標的，不重跑"
                return True, f"交易日完整性 outcome={_oc} 已綁定目標日 {lw}，未完整到期重跑"
        data_date = None
        if info.get("file") and info["file"].startswith("data/") and not info["file"].endswith("/"):
            data_date = _read_meta_date(info["file"])
        if task in ("us-stock-daily", "us-etf-daily"):
            data_date = _us_trade_date(info["file"])
            if not data_date:
                return True, "美股行情缺少交易日或仍是盤中價"
        elif task == "global-indices":
            data_date = _taiex_date() or data_date
            unsettled = _unsettled_index_rows(_now())
            if unsettled:
                return True, f"{len(unsettled)} 檔仍是盤中價，已收盤待更正：{'、'.join(unsettled[:5])}"
        elif task == "global-history":
            # 台北早上抓到的是前一個美東交易日；直接用抓取日期會讓下一個交易日被略過。
            data_date = _fetched_us_session(last_success)
        if not data_date:
            data_date = (last_success or "")[:10] or None
        if not data_date or data_date < lw:
            return True, f"資料日期 {data_date or '無'} < 最近交易日 {lw}（{DAILY_TASK_MARKET[task].upper()} 曆）"
        return False, f"資料已達最近交易日（{data_date} = {lw}）"

    # 其餘任務（每日行情類已在上面全部回傳）
    if task == "tw-stock-fundamentals":
        # 每月 20 日起：本月尚無 succeeded 紀錄 → due
        if int(today[8:10]) < 20:
            return False, f"本月 {today[5:7]} 月尚未到 20 日"
        return True, f"{today[5:7]} 月財報未更新"
    if task == "us-etf-holdings":
        # 每月 2 日起（台北）：任一基金本月尚未成功抓取 → due；全部完成後本月不再執行
        if int(today[8:10]) < 2:
            return False, "本月尚未到 2 日"
        pending = _index_holdings_pending(today[:7])
        if pending:
            return True, f"本月尚未抓取：{'、'.join(pending)}"
        return False, "本月持股已全部抓取"
    if task in ("tw-etf-nav", "tw-etf-meta"):
        # 每日班：資料日期落後今天 → due（不假設成功日期＝資料日期）
        data_date = _read_meta_date(info["file"])
        if data_date is None:
            return True, f"{info['file']} 無法讀取（視為到期）"
        if data_date < today:
            return True, f"資料日期 {data_date} < 今天 {today}"
        return False, f"資料已是最新（{data_date}）"
    if task == "tw-etf-holdings":
        # 半月制：本期（H1/H2）全數成功且無 failed_sources → not-due；
        # 部分失敗（succeeded 但 failed_sources 非空）→ due（21:00 補跑班補失敗來源）
        period = _holdings_period(today)
        hrec_ok = (rec.get("period") == period and rec.get("status") == "succeeded"
                   and not rec.get("failed_sources"))
        return (not hrec_ok), f"本期 {period} " + ("已完成" if hrec_ok else "未完成或有失敗來源")
    # 無資料檔的週期任務（roe/qa/history）：今天沒成功即到期
    return True, f"今天尚未執行（last_success={last_success or '無'}）"


def _holdings_period(today):
    return f"{today[:7]}-H1" if 1 <= int(today[8:10]) <= 15 else f"{today[:7]}-H2"


# 投信持股來源：(名稱, 腳本與參數)；順序＝執行順序
HOLDINGS_SOURCES = [
    ("cathay", "skills/data/fetch_etf_holdings_official.py cathay"),
    ("usitc", "skills/data/fetch_etf_holdings_official.py usitc"),
    ("uobam", "skills/data/fetch_etf_holdings_official.py uobam"),
    ("ftft", "skills/data/fetch_etf_holdings_official.py ftft"),
    ("active", "skills/data/fetch_etf_holdings_active.py"),
]


def cmd_record(args):
    doc, state = _load_state()
    rec = state.setdefault(args.task, {})
    now = _now().isoformat(timespec="seconds")
    rec["last_attempt"] = now
    rec["status"] = args.status
    if args.failed_sources:
        rec["failed_sources"] = [s for s in args.failed_sources.split(",") if s]
    else:
        rec.pop("failed_sources", None)
    if args.status == "succeeded":
        data_as_of = _auto_data_as_of(args.task)
        market = DAILY_TASK_MARKET.get(args.task)
        # P0（2026-11-28 稽核）：行情類任務必須驗證 requested_date == actual_data_date。
        # 資料日期早於應有交易日（例：週六凌晨跑，來源回前一交易日）→ 不得記 SUCCESS，
        # 降級為 stale：check_due 視為未成功（次日/補跑班自動重試），且不擋本次 push
        # （歷史缺口不得無條件阻止最新有效資料發布——Ivan 審核規範七）。
        expected = _last_workday(market, _now()) if market else None
        if expected and data_as_of and str(data_as_of)[:10] < expected:
            rec["status"] = "stale"
            rec["stale_reason"] = (
                f"資料日期 {data_as_of} < 應有交易日 {expected}（行情來源未提供該日資料；"
                "舊資料不得冒充新資料）"
            )
            rec["data_as_of"] = data_as_of
        else:
            rec["status"] = "succeeded"
            rec["last_success"] = now
            rec["period"] = _current_period(args.task)
            if data_as_of:
                rec["data_as_of"] = data_as_of
            rec.pop("stale_reason", None)
    # Phase A/B1（交易日完整性＋到期綁定）：tw-stock-daily 彙總 fetch-log 頂層
    # outcome/target_trade_date/markets（fetch_data run_daily 寫入）至任務條目。
    # B1 起 check_due 讀 outcome_target_date 綁定參與到期判斷，並維護最小重試
    # 軌跡：attempts（綁定目標日內累計、跨目標日重置）、last_attempt_at（與
    # last_attempt 取自同一個 now，單一寫入者不會分歧）、last_attempt_result。
    # 無有效綁定（舊 fetch-log／日期格式錯誤）→ 清除整組欄位，不殘留過期值。
    if args.task == "tw-stock-daily":
        _outcome = doc.get("outcome")
        _target = _valid_iso_date(doc.get("target_trade_date"))
        _markets = doc.get("markets")
        if isinstance(_outcome, str) and _outcome and _target:
            _prev_target = rec.get("outcome_target_date")
            try:
                _prev_attempts = int(rec.get("attempts") or 0)
            except (TypeError, ValueError):
                _prev_attempts = 0
            rec["outcome"] = _outcome
            rec["outcome_target_date"] = _target
            rec["attempts"] = (_prev_attempts + 1 if _prev_target == _target else 1)
            _prev_partial = (rec.get("last_attempt_result") == "partial"
                             and _prev_target == _target)
            _prev_consecutive = int(rec.get("consecutive_partial") or 0) if _prev_partial else 0
            rec["consecutive_partial"] = (_prev_consecutive + 1 if _outcome == "partial" else 0)
            rec["last_attempt_at"] = now
            rec["last_attempt_result"] = _outcome
        else:
            for _k in ("outcome", "outcome_target_date", "attempts",
                       "consecutive_partial", "last_attempt_at", "last_attempt_result"):
                rec.pop(_k, None)
        if isinstance(_markets, dict) and _markets:
            rec["markets"] = _markets
        else:
            rec.pop("markets", None)
    _save_state(doc)
    print(f"[update-state] {args.task}: status={rec.get('status')} recorded"
          + (f"（{rec['stale_reason']}）" if rec.get("stale_reason") else ""))
    return 0


def outcome_summary_lines(doc):
    """由 fetch-log doc 頂層本次 outcome 證據產生 Job Summary markdown 行。

    只用頂層 outcome（fetch_data 本次執行寫入）；update_state.tw-stock-daily
    的歷史 outcome 不得退回冒充本次結果。純函式：頂層缺 outcome 時回報
    「未記錄」，不例外。workflow 在行情步驟前會清除舊頂層 outcome，
    故 fetch_data 未啟動／未覆寫時也不會誤讀舊頂層結果。"""
    if not isinstance(doc, dict):
        doc = {}
    outcome = doc.get("outcome")
    markets = doc.get("markets")
    target = doc.get("target_trade_date") or "?"
    if not (isinstance(outcome, str) and outcome):
        return ["### 交易日完整性（tw-stock-daily）",
                "",
                "- outcome：**未記錄**（本次 fetch-log 無頂層 outcome；"
                "update_state 歷史結果不冒充本次執行）"]
    labels = {"complete": "✅ complete（全市場完成）", "partial": "⚠️ partial（部分市場待補）",
              "deferred": "⏳ deferred（官方未定稿/未發布，待隔日班次補抓）",
              "failed": "❌ failed（來源或驗證失敗）"}
    lines = ["### 交易日完整性（tw-stock-daily）", "",
             f"- outcome：**{outcome}** — {labels.get(outcome, '')}",
             f"- 目標交易日：{target}"]
    if doc.get("outcome_reason"):
        lines.append(f"- 分級原因：{doc['outcome_reason']}")
    if doc.get("target_source"):
        lines.append(f"- 目標日來源：{doc['target_source']}"
                     "（weekday-fallback＝日曆未涵蓋、僅工作日推導）")
    if isinstance(markets, dict):
        for src in ("TWSE", "TPEX"):
            m = markets.get(src)
            if isinstance(m, dict):
                extra = ""
                if "pending_rows" in m:
                    extra = (f"、待補={m.get('pending_rows')}"
                             f"、停牌排除={m.get('excluded_suspended')}"
                             f"、無歷史排除={m.get('excluded_no_history')}")
                lines.append(
                    f"- {src}：status={m.get('status')}、data_as_of={m.get('data_as_of')}、"
                    f"目標日筆數={m.get('rows_on_target')}、總筆數={m.get('rows_total')}{extra}")
                pending_symbols = m.get("pending_symbols")
                if isinstance(pending_symbols, list) and pending_symbols:
                    codes = "、".join(str(x.get("sym") or "?") for x in pending_symbols
                                      if isinstance(x, dict))
                    lines.append(f"- 待補代碼（{src}）：{codes or '明細未提供'}")
    rec = (doc.get("update_state") or {}).get("tw-stock-daily") or {}
    if rec.get("last_attempt_result") == "partial":
        lines.append(f"- 連續 partial：{rec.get('consecutive_partial', rec.get('attempts', 1))} 輪")
    if rec.get("status") == "stale" and rec.get("stale_reason"):
        lines.append(f"- 待補原因：{rec['stale_reason']}")
    return lines


def cmd_outcome_summary(args):
    doc, _state = _load_state()
    for line in outcome_summary_lines(doc):
        print(line)
    return 0


def _current_period(task):
    today = _today()
    if task in ("tw-stock-roe", "tw-etf-meta", "tw-etf-qa"):
        return f"{today[:7]}-W{(_now().isocalendar()[1]):02d}"
    if task == "tw-stock-fundamentals":
        return f"{today[:7]}-monthly"
    if task == "us-etf-holdings":
        return f"{today[:7]}-monthly"
    if task == "tw-etf-holdings":
        return _holdings_period(today)
    return f"{today[:7]}-daily"


def _auto_data_as_of(task):
    info = TASKS.get(task) or {}
    f = info.get("file")
    if task in ("us-stock-daily", "us-etf-daily"):
        return _us_trade_date(f)
    if task == "global-indices":
        return _taiex_date() or _read_meta_date(f)
    if f and f.startswith("data/") and not f.endswith("/"):
        return _read_meta_date(f)
    if task == "us-etf-holdings":
        latest = _latest_index_holdings_month()
        return latest if latest else None
    return None  # roe/qa/history 無單一資料日期


HOLDINGS_PATH = os.path.join(ROOT, "data", "etf-holdings.json")
HOLDINGS_OUTDATED_DAYS = 31


def _mtime_ns(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _stale_holdings_symbols(issuer_prefix):
    """持股檔中本輪抓取失敗（stale）的代碼；讀不到時回空清單，由下游視為整個來源失敗。"""
    try:
        with open(HOLDINGS_PATH, encoding="utf-8") as f:
            holdings = json.load(f).get("holdings") or {}
    except (OSError, ValueError, AttributeError):
        return []
    return sorted(sym for sym, v in holdings.items()
                  if isinstance(v, dict) and v.get("stale") is True
                  and str(v.get("issuer") or "").startswith(issuer_prefix))


def cmd_holdings_refresh_meta(args):
    """由各檔 asof 重算 etf-holdings.json 的 meta.as_of（最新一檔）與過舊檔數。

    來源腳本只更新各檔 asof；沒有這一步，整份日期會永遠停在建檔時的值。
    as_of 只代表最新一檔，因此一併記錄逾期與無日期檔數，避免誤認整份都已更新。"""
    with open(HOLDINGS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    today = _today()
    sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
    from data_rules import atomic_write_json, delisted_symbols
    delisted = delisted_symbols(today)  # 已下市的舊持股保留，但不會再更新，不計入日期摘要
    dates = [_valid_iso_date(str(v.get("asof") or "").replace("/", "-"))
             for sym, v in doc["holdings"].items() if isinstance(v, dict) and sym not in delisted]
    known = [d for d in dates if d and d <= today]
    if not known:
        raise StateFileError("ETF 持股沒有任何有效日期，保留原 meta")
    cutoff = (_now().date() - timedelta(days=HOLDINGS_OUTDATED_DAYS)).isoformat()
    summary = {"as_of": max(known), "as_of_oldest": min(known),
               "outdated_count": sum(d < cutoff for d in known),
               "undated_count": len(dates) - len(known)}
    if any(doc["meta"].get(k) != v for k, v in summary.items()):
        doc["meta"].update(summary)
        atomic_write_json(HOLDINGS_PATH, doc)
    state_doc, state = _load_state()
    rec = state.setdefault("tw-etf-holdings", {})
    rec["data_as_of"] = summary["as_of"]
    rec["outdated_count"] = summary["outdated_count"]
    rec["undated_count"] = summary["undated_count"]
    _save_state(state_doc)
    print(f"[holdings] 日期摘要：{summary}")
    return 0


def cmd_holdings_run(args):
    """投信持股半月制：本期已成功來源不重抓；只跑失敗與未跑來源。部分失敗不擋 job（狀態記錄供補跑）。"""
    doc, state = _load_state()
    today = _today()
    period = _holdings_period(today)
    rec = state.get("tw-etf-holdings")
    if not isinstance(rec, dict) or rec.get("period") != period:
        last = rec.get("last_success") if isinstance(rec, dict) else None
        rec = state["tw-etf-holdings"] = {"period": period, **({"last_success": last} if last else {})}
    sources = rec.setdefault("sources", {})
    dry = args.dry_run
    failures = []
    ran = []
    # Active ETF adapter can return non-zero when only some symbols fail.
    # Preserve the failed-symbol retry state, but do not fail the whole job
    # when this run also produced valid holdings.
    partial_success = False
    for name, script in HOLDINGS_SOURCES:
        prev = sources.get(name) or {}
        verified_active_success = (name != "active" or
                                   (prev.get("result_schema_version") == 1 and not prev.get("failed_symbols")))
        if (prev.get("period") == period and prev.get("status") == "succeeded"
                and verified_active_success and not args.force):
            print(f"[holdings] {name}: 本期已成功，跳過")
            continue
        if dry:
            print(f"[holdings] {name}: dry-run 待執行（{script}）")
            ran.append(name)
            continue
        script_path, *script_args = script.split()
        command = [MKLAB_PY, os.path.join(ROOT, script_path), *script_args]
        failed_symbols = None
        result_schema_version = None
        if name == "active":
            retry_symbols = prev.get("failed_symbols") or []
            if prev.get("result_schema_version") == 1 and retry_symbols:
                command.extend(["--only", ",".join(retry_symbols)])
            print(f"[holdings] {name}: 執行 {script}" +
                  (f"（僅重試 {retry_symbols}）" if retry_symbols else ""))
            p = subprocess.run(command, capture_output=True, text=True)
            if p.stdout:
                print(p.stdout, end="" if p.stdout.endswith("\n") else "\n")
            if p.stderr:
                print(p.stderr, file=sys.stderr, end="" if p.stderr.endswith("\n") else "\n")
            result_line = next((line[len("RESULT_JSON="):] for line in reversed((p.stdout or "").splitlines())
                                if line.startswith("RESULT_JSON=")), None)
            result = None
            if result_line:
                try:
                    result = json.loads(result_line)
                except ValueError:
                    result = None
            if isinstance(result, dict) and result.get("schema_version") == 1:
                result_schema_version = 1
                failed_symbols = sorted(set(result.get("failed_symbols") or []))
                partial_success = partial_success or bool(result.get("succeeded_symbols"))
            ok = p.returncode == 0 and result_schema_version == 1 and not failed_symbols
        else:
            print(f"[holdings] {name}: 執行 {script}")
            before = _mtime_ns(HOLDINGS_PATH)
            p = subprocess.run(command)
            ok = p.returncode == 0
            holdings_written = _mtime_ns(HOLDINGS_PATH) != before
        source_record = {"period": period, "status": "succeeded" if ok else "failed",
                         "last_attempt": _now().isoformat(timespec="seconds")}
        if name == "active":
            if result_schema_version is not None:
                source_record["result_schema_version"] = result_schema_version
            if failed_symbols is not None:
                source_record["failed_symbols"] = failed_symbols
            elif not ok:
                source_record["failed_symbols"] = []
        # 本輪有寫檔（部分成功）時，stale 標記才是本輪結果；整批失敗則維持整個來源失敗。
        if name == "cathay" and not ok and holdings_written:
            source_record["failed_symbols"] = _stale_holdings_symbols("國泰")
        sources[name] = source_record
        ran.append(name)
        if not ok:
            failures.append(name)
    # Final status must include sources that were already successful this period,
    # not only sources executed in this invocation. Otherwise a single failed retry
    # (e.g. Cathay HTTP 403) is misclassified as "all failed" when the other sources
    # were correctly skipped, causing the whole workflow to stop before QA/push.
    successful_sources = [
        name for name, _script in HOLDINGS_SOURCES
        if isinstance(sources.get(name), dict)
        and sources[name].get("period") == period
        and sources[name].get("status") == "succeeded"
    ]
    failed_sources = [
        name for name, _script in HOLDINGS_SOURCES
        if name not in successful_sources
    ]
    all_ok = not failed_sources
    if getattr(args, "defer_final_status", False):
        # Per-source evidence is saved now, but task-level success is deferred
        # until the enclosing job has passed QA Gate.
        rec["status"] = "pending_qa"
    else:
        rec["status"] = "succeeded" if all_ok else (
            "partial" if successful_sources or partial_success else "failed"
        )
        if all_ok:
            rec["last_success"] = _now().isoformat(timespec="seconds")
    rec["failed_sources"] = failed_sources
    rec["last_attempt"] = _now().isoformat(timespec="seconds")
    if not dry:
        _save_state(doc)  # dry-run 不得產生任何持久副作用（連 runner 本地狀態都不留）
    print(f"[holdings] 週期 {period}: 執行 {len(ran)} 來源，失敗 {failures or '無'} → status={rec['status']}")
    if dry:
        return 0
    # Only fail the job when no source has a verified success for this period.
    # Previously successful sources are included even though they were skipped
    # in this run; a failed retry of the sole pending source must remain partial.
    return 1 if (ran and not successful_sources and not partial_success
                  and len(failures) == len(ran)) else 0



def cmd_holdings_finalize(args):
    """在整組 QA 通過後，依本期來源級證據提交 ETF holdings 任務狀態。"""
    doc, state = _load_state()
    period = _holdings_period(_today())
    rec = state.get("tw-etf-holdings")
    if not isinstance(rec, dict) or rec.get("period") != period:
        raise StateFileError(f"ETF holdings 缺少本期來源紀錄（{period}），拒絕標記成功")
    sources = rec.get("sources") or {}
    failed = [
        name for name, _script in HOLDINGS_SOURCES
        if not isinstance(sources.get(name), dict)
        or sources[name].get("period") != period
        or sources[name].get("status") != "succeeded"
    ]
    rec["failed_sources"] = failed
    rec["last_attempt"] = _now().isoformat(timespec="seconds")
    if failed:
        successful = [
            name for name, _script in HOLDINGS_SOURCES
            if isinstance(sources.get(name), dict)
            and sources[name].get("period") == period
            and sources[name].get("status") == "succeeded"
        ]
        rec["status"] = "partial" if successful else "failed"  # last_success 保留上次全部成功的時間
    else:
        rec["status"] = "succeeded"
        rec["last_success"] = rec["last_attempt"]
    _save_state(doc)
    print(f"[update-state] tw-etf-holdings: status={rec['status']} period={period} failed_sources={failed}")
    return 0


def cmd_check(args):
    try:
        doc, state = _load_state()
    except StateFileError as e:
        # 狀態損壞時不能推定完成；保守放行補抓，但絕不寫回或修復原檔。
        print(f"[update-state] {args.task}: DUE（狀態檔損壞，保守執行；{e}）", file=sys.stderr)
        return 0
    due, why = check_due(args.task, state)
    print(f"[update-state] {args.task}: {'DUE' if due else 'NOT-DUE'}（{why}）")
    return 0 if due else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "update_state").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("task", choices=sorted(TASKS))
    r = sub.add_parser("record")
    r.add_argument("task", choices=sorted(TASKS))
    r.add_argument("--status", required=True, choices=["attempted", "succeeded", "failed"])
    r.add_argument("--failed-sources", default="")
    h = sub.add_parser("holdings-run")
    h.add_argument("--force", action="store_true", help="忽略 per-source 本期已成功，全部重抓")
    h.add_argument("--dry-run", action="store_true")
    h.add_argument("--defer-final-status", action="store_true",
                   help="只保存來源級結果；整組 QA 通過後再執行 holdings-finalize")
    sub.add_parser("holdings-finalize", help="QA 通過後提交 ETF holdings 本期最終狀態")
    sub.add_parser("holdings-refresh-meta", help="由各檔 asof 重算 etf-holdings.json 的整份日期摘要")
    sub.add_parser("outcome-summary", help="輸出交易日完整性 Job Summary（markdown）")
    args = ap.parse_args(argv)
    # P1：執行前先確認 MKLAB Python 環境健康，缺少套件時明確報錯，不自動 pip install
    _ensure_mklab_python()
    try:
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "record":
            return cmd_record(args)
        if args.cmd == "outcome-summary":
            return cmd_outcome_summary(args)
        if args.cmd == "holdings-refresh-meta":
            return cmd_holdings_refresh_meta(args)
        if args.cmd == "holdings-finalize":
            return cmd_holdings_finalize(args)
        return cmd_holdings_run(args)
    except StateFileError as e:
        print(f"[update-state] ERROR：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

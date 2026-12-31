#!/usr/bin/env python3
"""
美股、全球指數與市場情緒的每日收盤資料庫（月檔）。
儲存結構維持既有讀取路徑：
  data/us-history-2026/us-history-2026-12.json
  data/global-history-2026/global-history-2026-12.json
資料日期以美東最近有效交易日為準，避免台北日期跨日造成美股日期錯位。
月份檔由 v2.2 Shared Writer 的原子寫入介面保存；保留既有 JSON 格式。
來源：yfinance（非官方備援）。缺值保留 missing，不填假值；全數失敗不覆蓋舊資料。
用法：
  python3 skills/data/fetch_global_history.py [YYYY-MM-DD]（省略則自動判斷美東最近有效交易日）
  python3 skills/data/fetch_global_history.py --backfill START END（回補區間：只填缺值，不覆蓋既有有效值）
"""
import datetime as dt
import glob
import json
import math
import os
import sys
from zoneinfo import ZoneInfo

from v2_2_shared_writer import atomic_write_json

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NY_TZ = ZoneInfo("America/New_York")
TZ = ZoneInfo("Asia/Taipei")
US = {"^DJI": "道瓊工業", "^GSPC": "S&P 500", "^IXIC": "那斯達克綜合", "^NDX": "那斯達克100", "^SOX": "費城半導體"}
GLOBAL = {"^TWII": "台股加權", "^HSI": "恆生", "^N225": "日經225", "^KS11": "韓國KOSPI", "^VIX": "VIX恐慌指數",
          "TWD=X": "美元兌台幣", "GC=F": "黃金", "CL=F": "WTI原油", "BTC-USD": "比特幣"}


def latest_valid_trading_date(now=None, ticker_factory=None):
    """依美東時區解析基準指數最近有效交易日，涵蓋週末及美股休市日。"""
    now = now or dt.datetime.now(NY_TZ)
    if now.tzinfo is None:
        raise ValueError("now 必須包含時區資訊")
    market_now = now.astimezone(NY_TZ)
    cutoff = market_now.date()
    # 手動或補跑若在美東收盤前執行，不得把當日尚未定稿的盤中 K 線當成收盤。
    if market_now.time().replace(tzinfo=None) < dt.time(16, 15):
        cutoff -= dt.timedelta(days=1)
    if ticker_factory is None:
        import yfinance as yf
        ticker_factory = yf.Ticker
    try:
        history = ticker_factory("^GSPC").history(period="14d")
    except Exception as exc:
        raise RuntimeError(f"無法取得 ^GSPC 交易日資料，拒絕猜測日期：{exc}") from exc
    if history is None or getattr(history, "empty", False):
        raise RuntimeError("^GSPC 最近 14 日沒有有效行情，拒絕猜測交易日")
    valid_dates = []
    for index_value in history.index:
        try:
            session_date = index_value.date()
        except (AttributeError, TypeError, ValueError):
            continue
        if session_date <= cutoff:
            valid_dates.append(session_date)
    if not valid_dates:
        raise RuntimeError(f"找不到不晚於美東日期 {cutoff.isoformat()} 的有效交易日")
    return max(valid_dates)


def month_path(base, prefix, date):
    folder = os.path.join(ROOT, "data", f"{prefix}-history-{date.year}")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{prefix}-history-{date.year}-{date.month:02d}.json")


def _normalize_non_finite(row):
    """舊版曾把 NaN 寫進月檔；NaN 不是合法 JSON，原子寫入器會拒絕整份檔案。
    視為缺值：close 改 null 並列入 missing，其餘內容不變。"""
    for symbol, item in (row.get("close") or {}).items():
        value = item.get("close") if isinstance(item, dict) else None
        if isinstance(value, float) and not math.isfinite(value):
            item["close"] = None
            missing = row.setdefault("missing", [])
            if symbol not in missing:
                missing.append(symbol)
    return row


def upsert(path, date_str, tickers, missing, source):
    """保留既有月份其他日期；驗證舊檔後以 Shared Writer 原子替換。"""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            existing = json.load(handle)
        if not isinstance(existing, dict) or not isinstance(existing.get("rows"), list):
            raise ValueError(f"既有月份檔格式錯誤，拒絕覆蓋：{path}")
        if existing.get("month") not in (None, date_str[:7]):
            raise ValueError(f"既有月份檔 month 不一致，拒絕覆蓋：{path}")
        seen_dates = set()
        for row in existing["rows"]:
            if not isinstance(row, dict) or not isinstance(row.get("date"), str):
                raise ValueError(f"既有月份檔 rows 含無效記錄，拒絕覆蓋：{path}")
            try:
                parsed = dt.date.fromisoformat(row["date"])
            except ValueError as exc:
                raise ValueError(f"既有月份檔含無效日期，拒絕覆蓋：{row.get('date')}") from exc
            if parsed.isoformat() != row["date"] or row["date"][:7] != date_str[:7]:
                raise ValueError(f"既有月份檔含跨月或非標準日期，拒絕覆蓋：{row['date']}")
            if row["date"] in seen_dates:
                raise ValueError(f"既有月份檔含重複日期，拒絕覆蓋：{row['date']}")
            seen_dates.add(row["date"])
        rows = [_normalize_non_finite(row) for row in existing["rows"] if row["date"] != date_str]
    else:
        rows = []
    rows.append({"date": date_str, "close": tickers, "missing": missing})
    rows.sort(key=lambda row: row["date"])
    doc = {
        "month": date_str[:7],
        "source": source,
        "updated_at": dt.datetime.now(TZ).isoformat(),
        "rows": rows,
    }
    atomic_write_json(path, doc, indent=2)


def fetch_closes(symbols, date):
    """以 yfinance 取得指定交易日收盤；缺值、NaN、Infinity 均視為 missing。"""
    import yfinance as yf
    out = {}
    start = date - dt.timedelta(days=14)
    for sym in symbols:
        try:
            history = yf.Ticker(sym).history(start=start.isoformat(), end=(date + dt.timedelta(days=1)).isoformat())
            row = history[history.index.date == date]
            value = float(row["Close"].iloc[-1]) if len(row) else None
            out[sym] = value if value is not None and math.isfinite(value) else None
        except Exception:
            out[sym] = None
    return out


def run(date=None, fetch=fetch_closes, session_resolver=latest_valid_trading_date):
    """兩組資料均至少取得一筆有效收盤才寫入；完全失敗時不覆蓋任何月份檔。"""
    if date is None:
        date = session_resolver()
    if not isinstance(date, dt.date) or isinstance(date, dt.datetime):
        raise TypeError("date 必須是 datetime.date")
    date_str = date.isoformat()
    staged = []
    for prefix, table in [("us", US), ("global", GLOBAL)]:
        closes = fetch(list(table.keys()), date)
        if not isinstance(closes, dict):
            raise RuntimeError(f"{prefix}: fetch 未回傳 dict，拒絕寫入")
        normalized = {}
        for symbol in table:
            value = closes.get(symbol)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                normalized[symbol] = None
            else:
                normalized[symbol] = float(value)
        valid_count = sum(value is not None for value in normalized.values())
        if valid_count == 0:
            raise RuntimeError(f"{prefix}: {date_str} 沒有任何有效收盤價，拒絕覆蓋既有月份檔")
        tickers = {
            symbol: {"name": table[symbol], "close": normalized[symbol]}
            for symbol in table
        }
        missing = [symbol for symbol, value in normalized.items() if value is None]
        staged.append((prefix, tickers, missing))
    for prefix, tickers, missing in staged:
        upsert(
            month_path(None, prefix, date),
            date_str,
            tickers,
            missing,
            "yfinance（非官方備援）",
        )
    return date_str


def fetch_range(symbols, start, end):
    """一次取得區間日線：{代號: {date: 收盤}}；下載失敗的代號直接中止，不得當成缺值。"""
    import yfinance as yf
    out = {}
    for sym in symbols:
        history = yf.Ticker(sym).history(start=start.isoformat(), end=(end + dt.timedelta(days=1)).isoformat())
        if history is None or history.empty:
            raise RuntimeError(f"{sym}: {start}～{end} 查無任何行情，中止回補")
        out[sym] = {
            stamp.date(): float(value)
            for stamp, value in history["Close"].items()
            if value is not None and math.isfinite(float(value))
        }
    return out


def _is_valid(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def backfill(start, end, fetch=fetch_range, last_session=None):
    """回補 [start, end] 月檔：只填缺值，既有有效值一律保留。

    交易日以 ^GSPC 實際有行情的日期為準；填補後仍整列無值的列（舊邏輯以台北日期寫入的
    週末／美股休市日）移除。回傳 {prefix: {"filled": [...], "removed": [...], "missing": {...}}}。
    """
    end = min(end, last_session or latest_valid_trading_date())
    if start > end:
        raise ValueError(f"回補區間無效：{start}～{end}")
    prices = {prefix: fetch(list(table), start, end) for prefix, table in (("us", US), ("global", GLOBAL))}
    sessions = {day for day in prices["us"]["^GSPC"] if start <= day <= end}
    if not sessions:
        raise RuntimeError(f"^GSPC 於 {start}～{end} 沒有交易日，拒絕回補")
    source = "yfinance（非官方備援）"
    docs, report = [], {}
    for prefix, table in (("us", US), ("global", GLOBAL)):
        result = report[prefix] = {"filled": [], "removed": [], "missing": {}}
        for year, month in sorted({(day.year, day.month) for day in sessions}):
            path = month_path(None, prefix, dt.date(year, month, 1))
            rows = {}
            if os.path.exists(path):
                with open(path, encoding="utf-8") as handle:
                    rows = {row["date"]: row for row in json.load(handle)["rows"]}
            targets = {day.isoformat() for day in sessions if (day.year, day.month) == (year, month)}
            targets |= {day for day in rows if start.isoformat() <= day <= end.isoformat()}
            for day in sorted(targets):
                old = (rows.get(day) or {}).get("close") or {}
                close, filled = {}, False
                for sym, name in table.items():
                    value = (old.get(sym) or {}).get("close")
                    if not _is_valid(value):
                        value = prices[prefix][sym].get(dt.date.fromisoformat(day))
                        filled = filled or value is not None
                    close[sym] = {"name": name, "close": value}
                missing = [sym for sym in table if close[sym]["close"] is None]
                if len(missing) == len(table):
                    if rows.pop(day, None) is not None:
                        result["removed"].append(day)
                    continue
                rows[day] = {"date": day, "close": close, "missing": missing}
                if filled:
                    result["filled"].append(day)
                if missing:
                    result["missing"][day] = missing
            docs.append((path, {
                "month": f"{year}-{month:02d}",
                "source": source,
                "updated_at": dt.datetime.now(TZ).isoformat(),
                "rows": [rows[day] for day in sorted(rows)],
            }))
    for path, doc in docs:
        atomic_write_json(path, doc, indent=2)
    return report


# 回測以大盤為基準：美股股價自 2025-11-28 起，指數收盤要涵蓋到那之前
BENCHMARK_START = dt.date(2025, 11, 24)


def ensure_history(start=BENCHMARK_START, fill=backfill):
    """美股收盤月檔的起點晚於 start 時，補抓前面缺的區間；已經夠早就什麼都不做。"""
    paths = sorted(glob.glob(os.path.join(ROOT, "data", "us-history-*", "us-history-*.json")))
    if not paths:
        return None
    with open(paths[0], encoding="utf-8") as handle:
        first = dt.date.fromisoformat(json.load(handle)["rows"][0]["date"])
    if first <= start + dt.timedelta(days=7):
        return None
    return fill(start, first - dt.timedelta(days=1))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--backfill"]:
        print(json.dumps(backfill(*map(dt.date.fromisoformat, sys.argv[2:4])), ensure_ascii=False, indent=1))
    else:
        requested = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None
        print("寫入", run(requested))
        try:
            filled = ensure_history()
            if filled:
                print("補齊大盤指數歷史", json.dumps(filled["us"]["filled"][:1] + filled["us"]["filled"][-1:]))
        except Exception as exc:  # 補歷史失敗不影響當日寫入，下次再試
            print(f"::warning::大盤指數歷史未補齊：{exc}")

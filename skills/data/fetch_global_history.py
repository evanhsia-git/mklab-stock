#!/usr/bin/env python3
"""
美股、全球指數與市場情緒的每日收盤資料庫（月檔）。
儲存結構維持既有讀取路徑：
  data/us-history-2026/us-history-2026-12.json
  data/global-history-2026/global-history-2026-12.json
資料日期以美東最近有效交易日為準，避免台北日期跨日造成美股日期錯位。
月份檔由 v2.2 Shared Writer 的原子寫入介面保存；保留既有 JSON 格式。
來源：yfinance（非官方備援）。缺值保留 missing，不填假值；全數失敗不覆蓋舊資料。
用法：python3 skills/data/fetch_global_history.py [YYYY-MM-DD]（省略則自動判斷美東最近有效交易日）
"""
import datetime as dt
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


if __name__ == "__main__":
    requested = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None
    print("寫入", run(requested))

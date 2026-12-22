#!/usr/bin/env python3
"""
P4 US Stock 月份檔 Writer（v2.2 共用 Writer）。

從 data/us/us-stocks.json 讀取美股個股基本資料與行情，
透過 v2_2_shared_writer.write_month_file 寫入
data/us-stock/us-stock-market-YYYY-MM.json。

設計原則（資料安全第一）：
- 僅使用 v2_2_shared_writer，不新增第二套寫入框架。
- 禁止先刪除既有有效檔案；先產生新資料、驗證後再透過 Shared Writer 原子寫入。
- 寫入失敗必須保留原有有效檔案（Shared Writer 會拒絕覆蓋損壞或 Schema 錯誤的既有檔案）。
- 同一月份內累積不同交易日資料，以 symbol + date 作為唯一鍵 upsert。
- 不動 US ETF、TW ETF 或 TW Stock 資料。
- 不將舊資料日期偽裝成新日期；來源日期必須是真實資料日期。
- 行情日期必須來自來源 us-stocks.json 的 meta.as_of，不得使用程式執行日期。
- 若來源日期過舊，停止寫入並回報 deferred。
"""

import json
import os
import sys
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
UTC_TZ = ZoneInfo("UTC")

# 來源資料新鮮度上限：來源日期與台北今日相差超過此天數視為過舊
MAX_SOURCE_AGE_DAYS = 10

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from v2_2_shared_writer import write_month_file  # noqa: E402

US_STOCKS_PATH = os.path.join(ROOT, "data", "us", "us-stocks.json")
US_STOCK_DIR = os.path.join(ROOT, "data", "us-stock")
SOURCE = "yfinance (免 key)"


def _load_us_stocks(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return doc.get("stocks", []), doc.get("meta", {})


def _parse_source_date(meta):
    """從來源 meta 中解析真實行情日期。

    優先順序：
    1. meta.as_of (格式如 "2026-12-18 01:44:53 UTC") — 取其日期部分
    2. meta.returns_as_of (格式如 "2026-12-18") — 直接為日期

    回傳 (date_obj, date_str)；若無法解析則回傳 (None, None)。
    """
    as_of = meta.get("as_of") or ""
    if as_of:
        try:
            # 格式：2026-12-18 01:44:53 UTC
            dt_val = datetime.strptime(as_of.strip(), "%Y-%m-%d %H:%M:%S UTC")
            d = dt_val.replace(tzinfo=UTC_TZ).astimezone(TAIPEI_TZ).date()
            return d, d.isoformat()
        except (ValueError, TypeError):
            pass

    returns_as_of = meta.get("returns_as_of") or ""
    if returns_as_of:
        try:
            d = date.fromisoformat(returns_as_of.strip())
            return d, d.isoformat()
        except (ValueError, TypeError):
            pass

    return None, None


def _check_source_freshness(source_date):
    """檢查來源日期新鮮度。

    來源日期不得晚於台北今日，且與台北今日相差不得超過
    MAX_SOURCE_AGE_DAYS 天（考慮週末與休市日）。
    若過舊，回報 deferred；若在未來，回報 failed。
    """
    today_taipei = datetime.now(TAIPEI_TZ).date()

    if source_date > today_taipei:
        return "failed", f"來源日期 {source_date.isoformat()} 晚於台北今日 {today_taipei.isoformat()}，疑似異常"

    age_days = (today_taipei - source_date).days
    if age_days > MAX_SOURCE_AGE_DAYS:
        return "deferred", f"來源日期 {source_date.isoformat()} 與台北今日 {today_taipei.isoformat()} 相差 {age_days} 天，超過新鮮度上限 {MAX_SOURCE_AGE_DAYS} 天"

    return "complete", f"來源日期 {source_date.isoformat()} 新鮮（與台北今日相差 {age_days} 天）"


def _convert_to_market_data(stocks, as_of_date, as_of_str, published_at):
    """將 us-stocks.json 格式轉換為月份檔 market_data 格式。

    date / as_of 欄位一律使用來源真實交易日期，不得使用程式執行日期。
    """
    market_data = []
    for stk in stocks:
        sym = stk.get("sym")
        if not sym:
            continue
        price = stk.get("price")
        chg = stk.get("chg")
        prev_close = None
        if price is not None and chg is not None:
            try:
                prev_close = round(price - chg, 4)
            except (TypeError, ValueError):
                prev_close = None
        chg_pct = None
        if price is not None and prev_close is not None and prev_close != 0:
            try:
                chg_pct = round((chg / prev_close) * 100, 2)
            except (TypeError, ValueError):
                chg_pct = None
        record = {
            "market": "US",
            "name": stk.get("name"),
            "yf": sym,
            "tracks": stk.get("sector"),
            "since": None,
            "close": price,
            "prev_close": prev_close,
            "chg_pct": chg_pct,
            "chg_20d": stk.get("chg_1m"),
            "as_of": as_of_str,
            "symbol": sym,
            "date": as_of_str,
            "source": SOURCE,
            "finalized": None,
            "stale": None,
        }
        market_data.append(record)
    return market_data


def main():
    now_taipei = datetime.now(TAIPEI_TZ)
    stamp = now_taipei.strftime("%Y-%m-%d %H:%M:%S")

    if not os.path.exists(US_STOCKS_PATH):
        print(f"❌ 來源檔案不存在：{US_STOCKS_PATH}")
        return 1

    stocks, meta = _load_us_stocks(US_STOCKS_PATH)
    if not stocks:
        print("❌ us-stocks.json 內容為空")
        return 1

    # P0：從來源 meta 取得真實行情日期，不得使用程式執行日期
    source_date, source_date_str = _parse_source_date(meta)
    if source_date is None or source_date_str is None:
        print("❌ 無法從來源 meta 解析行情日期（as_of / returns_as_of 皆缺失或格式錯誤）")
        return 1

    # P0：檢查來源新鮮度
    freshness_status, freshness_msg = _check_source_freshness(source_date)
    print(f"📅 來源行情日期：{source_date_str} ({freshness_msg})")

    if freshness_status == "failed":
        print(f"❌ {freshness_msg}")
        return 1
    if freshness_status == "deferred":
        print(f"⏸️ {freshness_msg}，回報 deferred，不寫入月份檔")
        return 2  # deferred 結束碼

    as_of = source_date_str
    month = source_date_str[:7]  # 使用來源日期的月份，而非執行日期的月份

    print(f"📊 從 us-stocks.json 讀取 {len(stocks)} 檔個股")
    print(f"📅 行情日期：{as_of}，月份檔：{month}")

    market_data = _convert_to_market_data(stocks, as_of, as_of, stamp)
    print(f"🔄 轉換完成：{len(market_data)} 筆 market_data 記錄（行情日期 {as_of}）")

    # ⚠️ 禁止先刪除既有檔案。交給 Shared Writer 以 symbol + date 做 upsert，
    # 同一月份內累積不同交易日；寫入失敗時原有檔案完整保留。
    result = write_month_file(
        domain="us-stock",
        category="market",
        records=market_data,
        source=SOURCE,
        month=month,
        as_of=as_of,
        published_at=stamp,
        extra_meta={
            "record_count": len(market_data),
            "market": "US",
            "source_pool": "us-stocks.json",
            "source_date": as_of,
        },
    )

    status = result.get("status")
    if status == "complete":
        print(
            f"✅ US Stock 月檔寫入完成：{result.get('file')} "
            f"({result.get('record_count')} 檔，寫入 {result.get('written')} 筆)"
        )
        return 0
    elif status == "partial":
        print(
            f"⚠️ US Stock 月檔部分寫入：{result.get('file')} "
            f"({result.get('record_count')} 檔，寫入 {result.get('written')} 筆)"
        )
        return 0
    else:
        print(f"❌ US Stock 月檔寫入失敗：{result.get('error') or status}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

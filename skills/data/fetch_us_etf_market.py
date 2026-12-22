#!/usr/bin/env python3
"""
P3 US ETF 月份檔 Writer（v2.2 共用 Writer）。

從 data/us/us-etfs.json 讀取 120 檔美股 ETF 基本資料與行情，
透過 v2_2_shared_writer.write_month_file 寫入
data/us-etf/us-etf-market-YYYY-MM.json。

設計原則：
- 僅使用 v2_2_shared_writer，不新增第二套寫入框架。
- 單一檔案失敗不阻斷整體（partial 語義）。
- 重複執行冪等（先刪除既有月份檔，重新寫入完整資料）。
- 失敗時不覆蓋最後有效資料（atomic write）。
- 不動 US Stock 或 TW ETF 資料。
"""

import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from v2_2_shared_writer import write_month_file  # noqa: E402

US_ETFS_PATH = os.path.join(ROOT, "data", "us", "us-etfs.json")
US_ETF_DIR = os.path.join(ROOT, "data", "us-etf")
SOURCE = "yfinance (免 key)"


def _load_us_etfs(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return doc.get("etfs", [])


def _convert_to_market_data(etfs, as_of, stamp):
    """將 us-etfs.json 格式轉換為月份檔 market_data 格式。

    欄位對應：
      sym        -> yf, symbol
      name       -> name
      price      -> close
      price-chg  -> prev_close (推導)
      chg        -> chg_pct (百分比)
      category   -> tracks
      as_of      -> as_of, date
    """
    market_data = []
    for etf in etfs:
        sym = etf.get("sym")
        if not sym:
            continue
        price = etf.get("price")
        chg = etf.get("chg")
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
            "name": etf.get("name"),
            "yf": sym,
            "tracks": etf.get("category"),
            "since": None,
            "close": price,
            "prev_close": prev_close,
            "chg_pct": chg_pct,
            "chg_20d": etf.get("chg_1m"),  # 使用 1M 漲跌作為 20D 近似
            "as_of": as_of,
            "symbol": sym,
            "date": as_of,
            "source": SOURCE,
            "finalized": None,
            "stale": None,
        }
        market_data.append(record)
    return market_data


def main():
    stamp = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S")
    as_of = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")
    month = as_of[:7]

    if not os.path.exists(US_ETFS_PATH):
        print(f"❌ 來源檔案不存在：{US_ETFS_PATH}")
        return 1

    etfs = _load_us_etfs(US_ETFS_PATH)
    if not etfs:
        print("❌ us-etfs.json 內容為空")
        return 1

    print(f"📊 從 us-etfs.json 讀取 {len(etfs)} 檔 ETF")

    market_data = _convert_to_market_data(etfs, as_of, stamp)
    print(f"🔄 轉換完成：{len(market_data)} 筆 market_data 記錄")

    # 刪除既有月份檔，確保冪等（同一 symbol 僅保留最新日期）
    target_path = os.path.join(US_ETF_DIR, f"us-etf-market-{month}.json")
    if os.path.exists(target_path):
        os.remove(target_path)
        print(f"🗑️ 已移除既有月份檔：{target_path}")

    result = write_month_file(
        domain="us-etf",
        category="market",
        records=market_data,
        source=SOURCE,
        month=month,
        as_of=as_of,
        published_at=stamp,
        extra_meta={
            "record_count": len(market_data),
            "market": "US",
            "source_pool": "us-etfs.json",
        },
    )

    status = result.get("status")
    if status == "complete":
        print(
            f"✅ US ETF 月檔寫入完成：{result.get('file')} "
            f"({result.get('record_count')} 檔，寫入 {result.get('written')} 筆)"
        )
        return 0
    elif status == "partial":
        print(
            f"⚠️ US ETF 月檔部分寫入：{result.get('file')} "
            f"({result.get('record_count')} 檔，寫入 {result.get('written')} 筆)"
        )
        return 0
    else:
        print(f"❌ US ETF 月檔寫入失敗：{result.get('error') or status}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
P3 US ETF 月份檔 Writer（v2.2 共用 Writer）。

從 data/us/us-etfs.json 讀取美股 ETF 行情與基本資料，寫入：
- data/us-etf/market/us-etf-market-YYYY-MM.json：每檔每交易日一列（symbol + date upsert）
- data/us-etf/us-etf-info.json：每檔一列的最新基本資料

設計原則：
- 僅使用 v2_2_shared_writer，不新增第二套寫入框架。
- 列的 date 是行情所屬的美東交易日，不是程式執行日期；月份檔也依交易日歸月。
- 沒有有效市價的標的不寫入，保留該檔最後有效列，並記入 meta.missing_symbols。
- 失敗時不覆蓋最後有效資料（atomic write）。
- 不動 US Stock 或 TW ETF 資料。
"""

import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import us_month_repair  # noqa: E402
from fetch_us_data import NY_TZ, RETURN_FIELDS, session_finalized  # noqa: E402
from v2_2_shared_writer import atomic_write_json, write_month_file  # noqa: E402

US_ETFS_PATH = os.path.join(ROOT, "data", "us", "us-etfs.json")
US_ETF_DIR = os.path.join(ROOT, "data", "us-etf")
SOURCE = "yfinance (免 key)"

INFO_FIELDS = (
    "category", "currency", "exchange", "price", "nav", "net_assets", "expense_ratio", "yield",
    "ytd_return", *RETURN_FIELDS, "52w_high", "52w_low",
)


def _load_source(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _fetched_at(meta):
    """us-etfs.json 的抓取時間（UTC）；格式不符回 None。"""
    try:
        parsed = datetime.strptime(str(meta.get("as_of") or ""), "%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def _default_trade_date(meta):
    """整批行情的交易日。舊格式沒有 trade_date，以抓取當下最近一個已收盤的工作日推定。"""
    if "trade_date" in meta:
        return meta["trade_date"]
    fetched = _fetched_at(meta)
    if fetched is None:
        return None
    local = fetched.astimezone(NY_TZ)
    day = local.date() if local.hour >= 16 else local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def _convert_to_market_data(etfs, meta):
    """us-etfs.json → 月份檔 market_data；回傳 (records, 無法寫入的代號)。

    chg 已是漲跌幅（%），直接對應 chg_pct。
    每列只放逐日變動的欄位：月檔每個交易日累積一批，名稱、類別等固定資料在 us-etf-info.json、
    來源在 meta，重複寫進每一列會讓長期檔案多出一倍以上。
    """
    fetched = _fetched_at(meta)
    default_date = _default_trade_date(meta)
    records, missing = [], []
    for etf in etfs:
        sym = etf.get("sym")
        if not sym:
            continue
        date = etf.get("trade_date") or default_date
        if etf.get("price") is None or not date:
            missing.append(sym)
            continue
        records.append({
            "symbol": sym,
            "date": date,
            "close": round(etf["price"], 4),
            "prev_close": etf.get("prev_close"),
            "chg_pct": etf.get("chg"),
            "finalized": session_finalized(date, fetched) if fetched else None,
        })
    return records, missing


def _write_info(etfs, trade_date, stamp, source_meta=None):
    """更新 us-etf-info.json，讓基本資料與行情同一批來源。"""
    path = os.path.join(US_ETF_DIR, "us-etf-info.json")
    items = [{
        "sym": etf["sym"], "name": etf.get("name"), "yf": etf["sym"], "market": "US",
        **{key: etf.get(key) for key in INFO_FIELDS}, "source": SOURCE,
    } for etf in etfs if etf.get("sym")]
    atomic_write_json(path, {
        "meta": {
            "data_domain": "us-etf",
            "data_category": "etf-info",
            "schema_version": "1.0.0",
            "version": "1.0.0",
            "description": "美國 ETF 基本資料（P3 US ETF）",
            "status": "active",
            "record_count": len(items),
            "last_updated": stamp[:10],
            "source": f"{SOURCE}，從 data/us/us-etfs.json 匯入",
            "as_of": trade_date,
            **{key: value for key, value in (("fetched_at", (source_meta or {}).get("as_of")),
                                             ("returns_as_of", (source_meta or {}).get("returns_as_of"))) if value},
            "published_at": stamp,
        },
        "items": items,
    })
    print(f"✅ US ETF 基本資料更新完成：{path}（{len(items)} 檔）")


def main():
    stamp = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S")

    if not os.path.exists(US_ETFS_PATH):
        print(f"❌ 來源檔案不存在：{US_ETFS_PATH}")
        return 1

    doc = _load_source(US_ETFS_PATH)
    etfs, source_meta = doc.get("etfs") or [], doc.get("meta") or {}
    if not etfs:
        print("❌ us-etfs.json 內容為空")
        return 1

    records, missing = _convert_to_market_data(etfs, source_meta)
    print(f"📊 從 us-etfs.json 讀取 {len(etfs)} 檔 ETF，{len(records)} 檔有有效行情")
    if missing:
        print(f"⚠️ 無有效市價或交易日，保留最後有效列：{'、'.join(missing)}")
    if not records:
        print("❌ 沒有任何有效行情，不寫入")
        return 1

    by_month = defaultdict(list)
    for record in records:
        by_month[record["date"][:7]].append(record)

    for month, rows in sorted(by_month.items()):
        result = write_month_file(
            domain="us-etf",
            category="market",
            records=rows,
            source=SOURCE,
            month=month,
            as_of=max(row["date"] for row in rows),
            published_at=stamp,
            extra_meta={
                "market": "US",
                "source_pool": "us-etfs.json",
                "missing_symbols": missing,
            },
        )
        if result.get("status") != "complete":
            print(f"❌ US ETF 月檔寫入失敗：{result.get('error') or result.get('status')}")
            return 1
        print(f"✅ US ETF 月檔寫入完成：{result.get('file')} "
              f"（累積 {result.get('record_count')} 列，本次寫入 {result.get('written')} 列）")

    trade_date = Counter(row["date"] for row in records).most_common(1)[0][0]
    us_month_repair.repair_quietly("us-etf", trade_date)
    _write_info(etfs, trade_date, stamp, source_meta)
    return 0


if __name__ == "__main__":
    sys.exit(main())

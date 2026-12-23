#!/usr/bin/env python3
"""
P4 US Stock 月份檔 Writer（v2.2 共用 Writer）。

從 data/us/us-stocks.json 讀取美股個股基本資料與行情，
透過 v2_2_shared_writer.write_month_file 寫入
data/us-stock/market/us-stock-market-YYYY-MM.json。

設計原則（資料安全第一）：
- 僅使用 v2_2_shared_writer，不新增第二套寫入框架。
- 禁止先刪除既有有效檔案；先產生新資料、驗證後再透過 Shared Writer 原子寫入。
- 寫入失敗必須保留原有有效檔案（Shared Writer 會拒絕覆蓋損壞或 Schema 錯誤的既有檔案）。
- 同一月份內累積不同交易日資料，以 symbol + date 作為唯一鍵 upsert。
- 不動 US ETF、TW ETF 或 TW Stock 資料。
- 不將舊資料日期偽裝成新日期；來源日期必須是真實資料日期。
- 行情日期必須是美東交易日（us-stocks.json 每檔的 trade_date），不得使用抓取時間或程式執行日期。
- 若來源日期過舊，停止寫入並回報 deferred。
"""

import json
import os
import sys
from collections import Counter
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
UTC_TZ = ZoneInfo("UTC")
NY_TZ = ZoneInfo("America/New_York")

# 來源資料新鮮度上限：來源日期與台北今日相差超過此天數視為過舊
MAX_SOURCE_AGE_DAYS = 10

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import data_rules  # noqa: E402
import us_month_repair  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402
from fetch_us_data import session_finalized  # noqa: E402
from v2_2_shared_writer import write_month_file  # noqa: E402

US_STOCKS_PATH = os.path.join(ROOT, "data", "us", "us-stocks.json")
SOURCE = "yfinance (免 key)"


def _load_us_stocks(path):
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return doc.get("stocks", []), doc.get("meta", {})


def _fetched_at(meta):
    """us-stocks.json 的抓取時間（UTC）；格式不符回 None。"""
    try:
        fetched = datetime.strptime(str(meta.get("as_of") or "").strip(), "%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return None
    return fetched.replace(tzinfo=UTC_TZ)


def _legacy_trade_date(meta):
    """舊格式的 us-stocks.json 沒有逐檔 trade_date，以抓取當下最近一個已收盤的美東工作日推定。

    meta.as_of 是抓取時間（UTC），不是行情日期：台北早上抓到的是前一個美東交易日的收盤。
    """
    fetched = _fetched_at(meta)
    if fetched is None:
        return None
    local = fetched.astimezone(NY_TZ)
    day = local.date() if local.hour >= 16 else local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def _resolve_trade_dates(stocks, meta):
    """回傳 ({sym: 美東交易日或 None}, 整批交易日或 None)；整批交易日取最多檔的日期。"""
    if any("trade_date" in stk for stk in stocks):
        dates = {stk["sym"]: stk.get("trade_date") for stk in stocks if stk.get("sym")}
    else:
        legacy = _legacy_trade_date(meta)
        dates = {stk["sym"]: legacy for stk in stocks if stk.get("sym")}
    counts = Counter(d for d in dates.values() if d)
    return dates, (counts.most_common(1)[0][0] if counts else None)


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


def _valuation(stk):
    """當天的本益比、股價淨值比與市值（百萬美元）；過去的數值無法回頭抓，因此逐日保存。"""
    pe, pb, cap = (data_rules._num_or_none(stk.get(k)) for k in ("pe", "pb", "market_cap"))
    return {"pe": None if pe is None else round(pe, 2), "pb": None if pb is None else round(pb, 3),
            "market_cap_musd": None if cap is None else round(cap / 1e6)}


def _convert_to_market_data(stocks, trade_dates, month, fetched=None):
    """將 us-stocks.json 轉換為月份檔 market_data；回傳 (records, 未寫入的代號)。

    chg 已是漲跌幅（%），直接對應 chg_pct；昨收取來源的 prev_close，不由漲跌幅反推。
    每列只放逐日變動的欄位；名稱、產業在 us-stock-info.json，來源與市場在 meta。
    沒有有效價格、沒有交易日，或交易日不在本月份檔的個股不寫入，保留既有列。
    """
    market_data, skipped = [], []
    for stk in stocks:
        sym = stk.get("sym")
        if not sym:
            continue
        trade_date = trade_dates.get(sym)
        if stk.get("price") is None or not trade_date or trade_date[:7] != month:
            skipped.append(sym)
            continue
        market_data.append({
            "symbol": sym,
            "date": trade_date,
            "close": stk["price"],
            "prev_close": stk.get("prev_close"),
            "chg_pct": stk.get("chg"),
            "finalized": session_finalized(trade_date, fetched) if fetched else None,
            "chg_20d": stk.get("chg_20d"),
            **_valuation(stk),
        })
    return market_data, skipped


# 逐日行情在月份檔，不重複放進基本資料
MARKET_FIELDS = ("price", "chg", "prev_close", "trade_date", "chg_20d")


def write_info(stocks, meta, trade_date, stamp):
    """更新 us-stock-info.json：名稱、產業與估值、期間報酬等每檔一列的最新值，與行情同一批來源。"""
    items = [{k: v for k, v in s.items() if k not in MARKET_FIELDS} for s in stocks if s.get("sym")]
    writer.atomic_write_json(os.path.join(writer.OUT, "us-stock", "us-stock-info.json"), {
        "meta": {
            "data_domain": "us-stock",
            "data_category": "stock-info",
            "schema_version": "1.1.0",
            "description": "美國股票基本資料（P4 US Stock）",
            "status": "active",
            "record_count": len(items),
            "source": f"{SOURCE}，從 data/us/us-stocks.json 匯入",
            "as_of": trade_date,
            "fetched_at": meta.get("as_of"),
            "returns_as_of": meta.get("returns_as_of"),
            "published_at": stamp,
        },
        "items": items,
    }, indent=1)
    print(f"✅ US Stock 基本資料更新完成（{len(items)} 檔）")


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

    # P0：取得行情所屬的美東交易日，不得使用抓取時間或程式執行日期
    trade_dates, source_date_str = _resolve_trade_dates(stocks, meta)
    try:
        source_date = date.fromisoformat(source_date_str or "")
    except ValueError:
        print("❌ 來源沒有可用的行情交易日（trade_date 與 meta.as_of 皆缺失或格式錯誤）")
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

    market_data, skipped = _convert_to_market_data(stocks, trade_dates, month, _fetched_at(meta))
    print(f"🔄 轉換完成：{len(market_data)} 筆 market_data 記錄（行情日期 {as_of}）")
    if skipped:
        print(f"⚠️ 無有效價格或本月交易日，未寫入：{'、'.join(skipped)}")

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
        write_info(stocks, meta, as_of, stamp)
        us_month_repair.repair_quietly("us-stock", as_of)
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

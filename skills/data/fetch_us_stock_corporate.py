#!/usr/bin/env python3
"""美股公司事件：現金股利與股票分割 → data/{us-stock,us-etf}/corporate/ 月份檔。

    python3 skills/data/fetch_us_stock_corporate.py            # P4 美股個股
    python3 skills/data/fetch_us_stock_corporate.py us-etf     # P3 美股 ETF

來源為 Yahoo 日線附帶的股利與分割紀錄，一次批次下載全部標的。
每天檢查上個月 1 日至今；月份檔中還沒有股利的月份（首次執行或曾經失敗）會自動往前補，
最早到 us_stock_filings.START。欄位定義見 v2.2-domain-separation.schema.json。
"""
import datetime as dt
import glob
import json
import os
import sys
from fractions import Fraction

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import market_months  # noqa: E402
import us_month_repair  # noqa: E402
import us_stock_filings  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

US_DIR = os.path.join(ROOT, "data", "us")
POOLS = {"us-stock": ("us-stocks.json", "stocks", us_stock_filings.EVENT_SOURCE),
         "us-etf": ("us-etfs.json", "etfs", "Yahoo Finance（配息、分割）")}
REF = "yahoo"


def split_type(ratio):
    """Yahoo 把分拆子公司造成的價格調整也列為分割（例如 1.061）；只有 2、1.5、1/3 這類整齊比例才是股票分割。"""
    larger = max(ratio, 1 / ratio)
    neat = Fraction(larger).limit_denominator(4)
    return "split" if abs(larger - neat) < 0.001 else "adjustment"


def events_from_bars(symbol, bars, start):
    """日線（us_month_repair.fetch_bars 的格式）→ 事件。

    Yahoo 的歷史股利會隨之後的分割調整，這裡還原成除息當時的每股金額。
    """
    events, factor = [], 1.0
    for day, _, _, dividend, split, *_ in reversed(bars):
        if day < start:
            break
        base = {"symbol": symbol, "event_date": day, "ref": REF, "detail": None}
        if dividend:
            events.append({**base, "event_type": "dividend", "value": round(dividend * factor, 4)})
        if split:
            events.append({**base, "event_type": split_type(split), "value": round(split, 6)})
            factor *= split
    return events[::-1]


def start_date(today, domain="us-stock"):
    """要檢查的起始日：上個月 1 日，或最早一個還沒有股利紀錄的月份。"""
    done = set()
    for path in glob.glob(os.path.join(writer.OUT, writer.month_path(domain, "corporate", "????-??"))):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            kind = doc["columns"].index("event_type")
            if any(row[kind] == "dividend" for row in doc["events"]):
                done.add(os.path.basename(path)[-12:-5])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
    previous = market_months.previous_month(today[:7])
    month = previous
    while month > us_stock_filings.START[:7]:
        month = market_months.previous_month(month)
        if month not in done:
            previous = month
    return max(f"{previous}-01", us_stock_filings.START)


def main(fetch=us_month_repair.fetch_bars, now=None, domain="us-stock"):
    filename, key, source = POOLS[domain]
    try:
        with open(os.path.join(US_DIR, filename), encoding="utf-8") as f:
            symbols = [s["sym"] for s in json.load(f)[key] if s.get("sym")]
    except (OSError, ValueError, KeyError) as e:
        print(f"❌ 無法讀取 {filename} 的代號清單：{e}")
        return 1
    now = now or dt.datetime.now(market_months.TAIPEI)
    today = now.date().isoformat()
    start = start_date(today, domain)
    bars = fetch(symbols, start, (now.date() + dt.timedelta(days=1)).isoformat())
    if len(bars) * 2 < len(symbols):
        print(f"❌ 只取得 {len(bars)}/{len(symbols)} 檔日線，視為來源失敗，不寫入")
        return 1
    events = [e for s in symbols for e in events_from_bars(s, bars.get(s, []), start)]
    written, errors = us_stock_filings.write_months("corporate", events, source, domain)
    print(f"[{domain}-corporate] {start} 起 {len(bars)}/{len(symbols)} 檔，"
          f"{len(events)} 筆股利與分割，新增或更新 {written} 筆")
    for error in errors:
        print(f"❌ 公司事件月份檔寫入失敗：{error}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(domain=(sys.argv[1:] or ["us-stock"])[0]))

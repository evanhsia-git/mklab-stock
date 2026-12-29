#!/usr/bin/env python3
"""上市融資融券市場合計（證交所「信用交易統計」）→ data/global-market/margin/global-market-margin-YYYY-MM.json

金額單位仟元，張數為交易單位。只有上市，不含上櫃。
證交所說明「今日餘額」僅供參考，下一個交易日的「前日餘額」才是正確值，因此每次重抓最近幾天，
並用後一天的前日餘額更正前一天。取不到就不寫，不估算。

用法：
  python skills/data/fetch_tw_margin.py                     每日更新
  python skills/data/fetch_tw_margin.py --since 2026-09-30  回補
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_months  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

DOMAIN, CATEGORY = "global-market", "margin"
SYMBOL = "tw_margin_twse"
URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={}&selectType=MS&response=json"
FIELDS = {"融資金額": "margin_amount", "融資(交易單位)": "margin_lots", "融券(交易單位)": "short_lots"}
RECENT_DAYS = 7  # 每次重抓最近 7 個日曆日（休市日沒有資料，自然略過）
PAUSE = 6  # 查詢太密集時證交所回 307
SOURCE = "臺灣證券交易所 信用交易統計（上市）"
NOTE = "margin_amount 單位仟元，margin_lots、short_lots 單位為張（交易單位）；*_prev 為同一份報表的前日餘額。"


def parse(payload, day):
    """一天的回應 → 資料列；休市或尚未公布時回傳 None；格式不符時拋 ValueError。"""
    tables = payload.get("tables") or [{}]
    data = tables[0].get("data")
    if payload.get("stat") != "OK" or not data:
        return None
    at = {name: i for i, name in enumerate(tables[0]["fields"])}
    row = {"symbol": SYMBOL, "date": day.isoformat()}
    for line in data:
        for label, key in FIELDS.items():
            if line[0].startswith(label):
                row[key] = int(line[at["今日餘額"]].replace(",", ""))
                row[key + "_prev"] = int(line[at["前日餘額"]].replace(",", ""))
    if len(row) != 2 + 2 * len(FIELDS):
        raise ValueError(f"{day} 的信用交易統計欄位不完整")
    return row


def revise(rows):
    """rows 為連續抓到的交易日（舊的在前）：用後一天的前日餘額更正前一天。"""
    for previous, row in zip(rows, rows[1:]):
        for key in FIELDS.values():
            previous[key] = row[key + "_prev"]
    return rows


def _get(day):
    request = urllib.request.Request(URL.format(day.strftime("%Y%m%d")), headers={"User-Agent": "mklab-stock"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8-sig"))
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(PAUSE * 2)


def fetch(start, end):
    """回傳 (資料列, 是否全部成功)。中途失敗就停下，已抓到的連續資料仍可寫入。"""
    rows, day = [], start
    while day <= end:
        if day.weekday() < 5:
            try:
                row = parse(_get(day), day)
            except (OSError, ValueError, KeyError) as e:
                print(f"[tw-margin] {day} 抓取失敗：{e}", file=sys.stderr)
                return revise(rows), False
            if row:
                rows.append(row)
            time.sleep(PAUSE)
        day += dt.timedelta(days=1)
    return revise(rows), True


def load_month(month):
    """某月份檔的資料列；沒有檔案時回傳 []。"""
    path = os.path.join(writer.OUT, market_months.month_path(DOMAIN, CATEGORY, month))
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = market_months.expand_rows(json.load(f), CATEGORY)[CATEGORY]
    fields = writer.SCHEMA_REGISTRY[(DOMAIN, CATEGORY)]["columns"]
    return [{k: r[k] for k in fields} for r in rows]


def save(rows, now=None):
    """依交易日分月寫入；內容沒變的月份不改檔。回傳寫入失敗的月份。"""
    now = now or dt.datetime.now(market_months.TAIPEI)
    failed = []
    for month in sorted({r["date"][:7] for r in rows}):
        new = [r for r in rows if r["date"].startswith(month)]
        current = {r["date"]: r for r in load_month(month)}
        if all(current.get(r["date"]) == r for r in new):
            continue
        result = writer.write_month_file(
            DOMAIN, CATEGORY, new, source=SOURCE, month=month, as_of=max([*current, *(r["date"] for r in new)]),
            published_at=now.isoformat(timespec="seconds"), extra_meta={"status": "complete", "note": NOTE})
        if result["status"] != "complete":
            print(f"[tw-margin] {month} 寫入失敗：{result['error']}", file=sys.stderr)
            failed.append(month)
    return failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since")
    args = parser.parse_args(argv)
    today = dt.datetime.now(market_months.TAIPEI).date()
    start = dt.date.fromisoformat(args.since) if args.since else today - dt.timedelta(days=RECENT_DAYS - 1)
    rows, ok = fetch(start, today)
    if not rows:
        print("[tw-margin] 沒有取得資料，保留既有資料", file=sys.stderr)
        return 1
    failed = save(rows)
    print(f"[tw-margin] {len(rows)} 天，最新 {rows[-1]['date']}")
    return 0 if ok and not failed else 1


if __name__ == "__main__":
    sys.exit(main())

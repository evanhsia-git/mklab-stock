#!/usr/bin/env python3
"""台指期（TX）與富台指（TWN）近月每日收盤 → data/global-market/futures/global-market-futures-YYYY-MM.json

台指期：期交所 OpenAPI（政府資料開放授權），只提供最新一個交易日，取一般交易時段。
富台指：新加坡交易所（SGX）網站的各月合約歷史，每次重取近 1 個月，漏跑的日子會自動補上；close 為每日結算價。
近月：當天有成交的合約中到期月份最早者。到期後改用下一個月份，價格不做換月調整。
兩個來源各自獨立，一個失敗不影響另一個；取不到就不寫，不估算。

用法：
  python skills/data/fetch_tw_futures.py                         每日更新
  python skills/data/fetch_tw_futures.py --taifex-csv 檔案...     匯入期交所下載的行情檔（csv 或 zip）
  python skills/data/fetch_tw_futures.py --sgx-days 2y --since 2025-07-14   回補富台指
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import sys
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_months  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

DOMAIN, CATEGORY = "global-market", "futures"
TAIFEX_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"
SGX_URL = "https://api.sgx.com/derivatives/v1.0/history/symbol/TWN{code}{year:02d}?days={days}&category=futures"
MONTH_CODES = "FGHJKMNQUVXZ"
SINCE = "2025-07-14"  # 本站行情保存的起點
SOURCE = "台指期：臺灣期貨交易所；富台指：新加坡交易所（SGX）"
NOTE = "近月合約的每日收盤，不做換月調整。TX 的 close 為一般交易時段收盤價，TWN 的 close 為每日結算價。"


def _number(value):
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def _front(candidates):
    """[(交易日, 到期月份, 成交量, 資料列)] → 每個交易日取有成交的最早月份，舊的在前。"""
    best = {}
    for day, month, volume, row in candidates:
        if volume and volume > 0 and row["close"] and (day not in best or month < best[day][0]):
            best[day] = (month, row)
    return [best[d][1] for d in sorted(best)]


def _tx_candidate(day, month, volume, close, change, settlement):
    day, month = day.replace("/", "-"), month.strip()
    if "-" not in day:
        day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    row = {"symbol": "TX", "date": day, "contract": month, "close": _number(close),
           "change": _number(change), "settlement": _number(settlement)}
    return day, month, _number(volume), row


def tx_from_openapi(records):
    return _front(
        _tx_candidate(r["Date"], r["ContractMonth(Week)"], r["Volume"], r["Last"], r["Change"], r["SettlementPrice"])
        for r in records
        if r["Contract"] == "TX" and r["TradingSession"] == "一般" and len(r["ContractMonth(Week)"].strip()) == 6)


def tx_from_csv(text):
    """期交所「期貨每日交易行情下載」的 CSV。"""
    rows = list(csv.reader(io.StringIO(text)))
    at = {name: i for i, name in enumerate(rows[0])}
    fields = ("交易日期", "到期月份(週別)", "成交量", "收盤價", "漲跌價", "結算價")
    return _front(
        _tx_candidate(*(r[at[f]] for f in fields)) for r in rows[1:]
        if len(r) > at["交易時段"] and r[at["契約"]].strip() == "TX" and r[at["交易時段"]] == "一般"
        and len(r[at["到期月份(週別)"]].strip()) == 6)


def twn_from_histories(histories):
    """{到期月份 'YYYYMM': SGX 歷史資料列} → 近月每日結算價；change 為同一合約與前一日的結算價差。"""
    candidates = []
    for month, records in histories.items():
        previous = None
        for r in sorted(records, key=lambda r: r["base-date"]):
            price = r["daily-settlement-price-abs"]
            if not price:
                continue
            # 交易日是 base-date；record-date 是前一個日曆日（以此對照台指期漲跌幅確認過）
            day = dt.datetime.strptime(r["base-date"], "%Y%m%d").date().isoformat()
            if dt.date.fromisoformat(day).weekday() < 5:
                row = {"symbol": "TWN", "date": day, "contract": month, "close": price,
                       "change": None if previous is None else round(price - previous, 2), "settlement": price}
                candidates.append((day, month, r["total-volume"], row))
                previous = price
    return _front(candidates)


def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "mklab-stock"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8-sig"))


def fetch_tx():
    return tx_from_openapi(_get(TAIFEX_URL))


def fetch_twn(today, days="1m", since=None):
    """抓涵蓋 since（預設上個月）到下下個月的各月合約。"""
    start = dt.date.fromisoformat(since) if since else today.replace(day=1) - dt.timedelta(days=1)
    year, month = start.year, start.month
    end = (today.year * 12 + today.month - 1) + 2
    histories = {}
    while year * 12 + month - 1 <= end:
        url = SGX_URL.format(code=MONTH_CODES[month - 1], year=year % 100, days=days)
        histories[f"{year}{month:02d}"] = _get(url)["data"] or []
        year, month = year + month // 12, month % 12 + 1
    rows = twn_from_histories(histories)
    # 較早的合約沒抓到時，最前面幾天的「最早月份」不是真正的近月，只保留抓取範圍內的月份
    return [r for r in rows if r["date"] >= (since or start.replace(day=1).isoformat())]


def load_month(month):
    """某月份檔的資料列；沒有檔案時回傳 []。"""
    path = os.path.join(writer.OUT, market_months.month_path(DOMAIN, CATEGORY, month))
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = market_months.expand_rows(json.load(f), CATEGORY)[CATEGORY]
    return [{k: v for k, v in r.items() if k != "yf"} for r in rows]  # yf 是展開時補的，不是欄位


def save(rows, now=None):
    """依交易日分月寫入；內容沒變的月份不改檔。回傳寫入失敗的月份。"""
    now = now or dt.datetime.now(market_months.TAIPEI)
    failed = []
    for month in sorted({r["date"][:7] for r in rows}):
        new = [r for r in rows if r["date"].startswith(month)]
        current = {(r["symbol"], r["date"]): r for r in load_month(month)}
        if all(current.get((r["symbol"], r["date"])) == r for r in new):
            continue
        days = [r["date"] for r in new] + [day for _, day in current]
        result = writer.write_month_file(
            DOMAIN, CATEGORY, new, source=SOURCE, month=month, as_of=max(days),
            published_at=now.isoformat(timespec="seconds"), extra_meta={"status": "complete", "note": NOTE})
        if result["status"] != "complete":
            print(f"[tw-futures] {month} 寫入失敗：{result['error']}", file=sys.stderr)
            failed.append(month)
    return failed


def _csv_texts(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return [z.read(n).decode("cp950") for n in z.namelist() if n.lower().endswith(".csv")]
    with open(path, "rb") as f:
        return [f.read().decode("cp950")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--taifex-csv", nargs="+")
    parser.add_argument("--sgx-days")
    parser.add_argument("--since", default=None)
    args = parser.parse_args(argv)
    today = dt.datetime.now(market_months.TAIPEI).date()
    if args.taifex_csv:
        jobs = [("台指期", lambda: [r for p in args.taifex_csv for text in _csv_texts(p) for r in tx_from_csv(text)
                                  if r["date"] >= (args.since or SINCE)])]
    elif args.sgx_days:
        jobs = [("富台指", lambda: fetch_twn(today, args.sgx_days, args.since or SINCE))]
    else:
        jobs = [("台指期", fetch_tx), ("富台指", lambda: fetch_twn(today))]
    status = 0
    for name, job in jobs:
        try:
            rows = job()
            if not rows:
                raise ValueError("沒有資料")
            status |= bool(save(rows))
            print(f"[tw-futures] {name} {len(rows)} 天，最新 {max(r['date'] for r in rows)}")
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"[tw-futures] {name}更新失敗，保留既有資料：{e}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""集保股權分散表每週存檔（TDCC OpenAPI 1-5）。

開放資料只提供最新一週，漏存就補不回來。同一週重複執行不會重寫。
  - data/raw/tdcc/YYYY/tdcc-YYYYMMDD.csv.gz：上市個股與 ETF 的各級人數、股數（不上網站）
  - data/tw-stock-twse/shareholders/：上市個股每週摘要（v2.2 月份檔）

持股分級（股）：1＝1–999、2＝1,000–5,000、3＝5,001–10,000、4～11 依序至 400,000、
12＝400,001–600,000、13＝600,001–800,000、14＝800,001–1,000,000、15＝1,000,001 以上、
16＝差異數調整、17＝合計。

用法：python3 skills/data/fetch_tdcc_shareholders.py
"""
import csv
import gzip
import io
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import market_months  # noqa: E402
import scope_rules  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

URL = "https://openapi.tdcc.com.tw/v1/opendata/1-5"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      "Accept": "application/json"}
DOMAIN = "tw-stock-twse"
SOURCE = "集保結算所 集保戶股權分散表（TDCC OpenAPI 1-5）"
MIN_COVERAGE = 0.9  # 上市個股至少要涵蓋九成，否則視為回應不完整
PEOPLE_LEVELS = [*range(1, 16), 17]
SHARE_LEVELS = list(range(1, 18))
RAW_HEADER = (["symbol"] + [f"people_{n}" for n in range(1, 16)] + ["people_total"]
              + [f"shares_{n}" for n in range(1, 16)] + ["shares_adj", "shares_total"])


def fetch(retries=3):
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, headers=UA), timeout=180) as r:
                return json.loads(r.read().decode("utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt + 1 < retries:
                time.sleep(20)
    raise SystemExit(f"集保開放資料讀取失敗：{last}")


def parse(rows):
    """回傳 (資料日期 YYYY-MM-DD, {代號: {分級: (人數, 股數)}})。"""
    if not isinstance(rows, list) or not rows:
        raise SystemExit("集保回應不是資料列")
    dates, data = set(), {}
    for raw in rows:
        row = {str(k).lstrip("\ufeff").strip(): str(v).strip() for k, v in raw.items()}
        try:
            dates.add(row["資料日期"])
            data.setdefault(row["證券代號"], {})[int(row["持股分級"])] = (
                int(row["人數"].replace(",", "") or 0), int(row["股數"].replace(",", "") or 0))
        except (KeyError, ValueError) as e:
            raise SystemExit(f"集保欄位與預期不同：{e}；欄位 {sorted(row)}")
    if len(dates) != 1:
        raise SystemExit(f"集保回應含多個資料日期：{sorted(dates)[:5]}")
    day = dates.pop()
    if len(day) != 8 or not day.isdigit():
        raise SystemExit(f"資料日期格式不符：{day}")
    return f"{day[:4]}-{day[4:6]}-{day[6:]}", data


def complete(levels):
    return all(n in levels for n in PEOPLE_LEVELS)


def universe(root=ROOT):
    """(上市個股, 上市櫃 ETF)；以 data/stocks.json 與站台範圍規則為準。"""
    with open(os.path.join(root, "data", "stocks.json"), encoding="utf-8") as f:
        rows = json.load(f)["stocks"]
    stocks = {r["sym"] for r in rows if r.get("source") == "TWSE" and r.get("security_type") == "stock"
              and market_months.is_tw_stock(r["sym"]) and scope_rules.in_scope(r["sym"])}
    etfs = {r["sym"] for r in rows if r.get("security_type") == "etf" and scope_rules.in_scope(r["sym"])}
    return stocks, etfs


def check(data, stocks):
    """回傳可用的上市個股代號；涵蓋不足或分級加總不符時中止。"""
    found = sorted(s for s in stocks if s in data and complete(data[s]))
    if not stocks or len(found) < len(stocks) * MIN_COVERAGE:
        raise SystemExit(f"只涵蓋 {len(found)}/{len(stocks)} 檔上市個股，不寫入")
    # 1～15 級加總應貼近合計（差額是第 16 級調整數）；分級定義改了這裡會擋下
    off = [s for s in found if data[s][17][1]
           and abs(sum(data[s][n][1] for n in range(1, 16)) - data[s][17][1]) > data[s][17][1] * 0.01]
    if len(off) > len(found) * 0.02:
        raise SystemExit(f"分級加總與合計不符 {len(off)} 檔，例 {off[:5]}，不寫入")
    return found


def summary_rows(data, symbols, day):
    rows = []
    for symbol in symbols:
        levels = data[symbol]
        total = levels[17][1]

        def pct(numbers):
            return round(sum(levels[n][1] for n in numbers) / total * 100, 2) if total > 0 else None

        rows.append({"symbol": symbol, "date": day, "holders": levels[17][0], "shares": total,
                     "pct_1000up": pct([15]), "pct_400up": pct(range(12, 16)), "pct_10down": pct(range(1, 4)),
                     "holders_1000up": levels[15][0]})
    return rows


def raw_path(day, root=ROOT):
    return os.path.join(root, "data", "raw", "tdcc", day[:4], f"tdcc-{day.replace('-', '')}.csv.gz")


def raw_bytes(data, symbols):
    text = io.StringIO()
    out = csv.writer(text, lineterminator="\n")
    out.writerow(RAW_HEADER)
    for symbol in symbols:
        levels = data[symbol]
        out.writerow([symbol] + [levels.get(n, ("", ""))[0] for n in PEOPLE_LEVELS]
                     + [levels.get(n, ("", ""))[1] for n in SHARE_LEVELS])
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0) as z:
        z.write(text.getvalue().encode("utf-8"))
    return buffer.getvalue()


def main():
    day, data = parse(fetch())
    path = raw_path(day)
    if os.path.exists(path):
        print(f"{day} 這一週已存過")
        return
    stocks, etfs = universe()
    found = check(data, stocks)
    saved = found + sorted(s for s in etfs if s in data and complete(data[s]))

    result = writer.write_month_file(DOMAIN, "shareholders", summary_rows(data, found, day),
                                     source=SOURCE, month=day[:7], as_of=day)
    if result["status"] != "complete":
        raise SystemExit(f"月份檔寫入失敗：{result['error']}")
    # 原始檔最後寫：它存在就代表這一週已完整存好
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(raw_bytes(data, saved))
    os.replace(path + ".tmp", path)
    print(f"{day}：上市個股 {len(found)} 檔、ETF {len(saved) - len(found)} 檔已存檔")


if __name__ == "__main__":
    main()

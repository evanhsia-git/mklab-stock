#!/usr/bin/env python3
"""國發會景氣對策信號 → data/global-market/economics/global-market-economics-YYYY-MM.json

來源：政府資料開放平臺「景氣指標及燈號」（https://data.gov.tw/dataset/6099），國發會每月下旬發布上個月的分數。
發布時會回溯修正前幾個月，因此每次都以官方最新檔的最近 13 個月整批更新；內容沒有變動時不改寫檔案。
官方燈號與分數區間對不上、月份不連續或格式改變時一律中止，保留既有檔案。

用法：python skills/data/fetch_business_signal.py
"""
import csv
import datetime as dt
import io
import json
import os
import sys
import zipfile
from urllib.parse import urlparse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_months  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

SYMBOL = "tw_business_signal"
KEEP_MONTHS = 13
SOURCE = "國家發展委員會「景氣指標及燈號」（政府資料開放平臺 dataset/6099）"
DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/6099"
FILE_HOST = "ws.ndc.gov.tw"
# 平臺查不到下載網址時使用；2026-12-24 確認有效
FALLBACK_URL = ("https://ws.ndc.gov.tw/Download.ashx?u=LzAwMS9hZG1pbmlzdHJhdG9yLzEwL3JlbGZpbGUvNTc4MS82MzkyL2VhMjM1YmQ5"
                "LWQwNTItNGE2OS1hYmZjLWQ1Yzc4NWQzZDBlMi56aXA%3d&n=5pmv5rCj5oyH5qiZ5Y%2bK54eI6JmfLnppcA%3d%3d&icon=.zip")
CSV_NAME = "景氣指標與燈號.csv"
SCORE_COLUMN, SIGNAL_COLUMN = "景氣對策信號綜合分數", "景氣對策信號"
# 官方燈號與分數區間；前端 assets/js/business-signal.js 使用同一組，由 tests/test_business_signal.py 比對
BANDS = (("藍", 9, 16), ("黃藍", 17, 22), ("綠", 23, 31), ("黃紅", 32, 37), ("紅", 38, 45))
HEADERS = {"User-Agent": "mklab-stock-updater/1.0"}


def signal_of(score):
    """分數 → 燈號；超出 9～45 時回傳 None。"""
    return next((name for name, low, high in BANDS if low <= score <= high), None)


def download_urls():
    """平臺登記的下載網址（只接受國發會主機），最後加上備用網址。"""
    urls = []
    try:
        reply = requests.get(DATASET_API, headers=HEADERS, timeout=40)
        reply.raise_for_status()
        for item in reply.json()["result"]["distribution"]:
            url = str(item.get("resourceDownloadUrl") or "")
            if urlparse(url).scheme == "https" and urlparse(url).hostname == FILE_HOST:
                urls.append(url)
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"[business-signal] 平臺查詢失敗，改用備用網址：{e}", file=sys.stderr)
    return list(dict.fromkeys([*urls, FALLBACK_URL]))


def parse_zip(content):
    """官方 ZIP → 最近 13 個月的 [{symbol, date, score, signal}]，舊的在前；有任何疑慮就拋出 ValueError。"""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            text = z.read(CSV_NAME).decode("utf-8-sig")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as e:
        raise ValueError(f"下載內容不是預期的 ZIP：{e}") from e
    rows = []
    for raw in list(csv.DictReader(io.StringIO(text)))[-KEEP_MONTHS:]:
        try:
            day = dt.datetime.strptime(raw["Date"], "%Y%m").date()
            score, signal = int(raw[SCORE_COLUMN]), raw[SIGNAL_COLUMN].strip()
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise ValueError(f"欄位或數值不符：{raw}") from e
        if signal_of(score) != signal:
            raise ValueError(f"{day:%Y-%m} 的分數 {score} 與燈號「{signal}」不符")
        rows.append({"symbol": SYMBOL, "date": day.isoformat(), "score": score, "signal": signal})
    if len(rows) != KEEP_MONTHS:
        raise ValueError(f"只有 {len(rows)} 個月")
    for older, newer in zip(rows, rows[1:]):
        if market_months.previous_month(newer["date"][:7]) != older["date"][:7]:
            raise ValueError(f"月份不連續：{older['date']} → {newer['date']}")
    return rows


def fetch():
    errors = []
    for url in download_urls():
        try:
            reply = requests.get(url, headers=HEADERS, timeout=60)
            reply.raise_for_status()
            return parse_zip(reply.content)
        except (requests.RequestException, ValueError) as e:
            errors.append(str(e))
    raise ValueError("；".join(errors))


def load_rows(month):
    """某個月份檔的資料列；檔案不存在或無法讀取時回傳 []。"""
    path = os.path.join(writer.OUT, market_months.month_path("global-market", "economics", month))
    try:
        with open(path, encoding="utf-8") as f:
            doc = market_months.expand_rows(json.load(f), "economics")
        return [{k: r[k] for k in ("symbol", "date", "score", "signal")} for r in doc["economics"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save(rows, now=None):
    """寫入本月檔。回傳 "unchanged"、"complete" 或 "failed"。"""
    now = now or dt.datetime.now(market_months.TAIPEI)
    month = now.strftime("%Y-%m")
    current = load_rows(month)
    known = current or load_rows(market_months.previous_month(month))
    if known and rows[-1]["date"] < known[-1]["date"]:
        print(f"[business-signal] 來源最新為 {rows[-1]['date']}，早於既有的 {known[-1]['date']}，不覆寫", file=sys.stderr)
        return "failed"
    if [r for r in current if r["date"] >= rows[0]["date"]] == rows:
        return "unchanged"
    result = writer.write_month_file(
        "global-market", "economics", rows, source=SOURCE, month=month, as_of=rows[-1]["date"],
        published_at=now.isoformat(timespec="seconds"),
        extra_meta={"status": "complete", "note": "date 為資料所屬月份的第一天；發布時會回溯修正前幾個月。"})
    if result["status"] != "complete":
        print(f"[business-signal] 寫入失敗：{result['error']}", file=sys.stderr)
    return result["status"]


def main():
    try:
        rows = fetch()
    except ValueError as e:
        print(f"[business-signal] 抓取失敗，保留既有資料：{e}", file=sys.stderr)
        return 1
    status = save(rows)
    last = rows[-1]
    print(f"[business-signal] {status}：最新 {last['date'][:7]} {last['score']} 分 {last['signal']}燈")
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())

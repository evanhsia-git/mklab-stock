#!/usr/bin/env python3
"""含息大盤指數 → data/benchmark-tr.json，回測勾選「含現金股利」時的比較基準。

    python3 skills/data/fetch_total_return.py

- 台股：證交所「發行量加權股價報酬指數」（MFI94U），一次查一個月；只查還沒有的月份與本月、上月。
- 美股：S&P 500 總報酬指數（yfinance ^SP500TR），只收已收盤的交易日。
- 只新增與更正，查不到的保留原值；某一市場失敗不影響另一個。內容沒變就不改檔。
"""
import datetime as dt
import json
import math
import os
import sys
import time
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from v2_2_shared_writer import atomic_write_json  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "data", "benchmark-tr.json")
# 早於各市場股價起點，第一天才找得到「前一日收盤」
START = {"tw": dt.date(2025, 7, 1), "us": dt.date(2025, 11, 24)}
TWSE_URL = "https://www.twse.com.tw/indicesReport/MFI94U?response=json&date={d}"
PAUSE = 3  # 證交所連續查詢間隔（秒）


def parse_twse(doc):
    """MFI94U 回應 → {ISO 日期: 收盤}。日期是民國年（115/12/01），數值含千分位。"""
    out = {}
    if not isinstance(doc, dict) or doc.get("stat") != "OK":
        return out
    for row in doc.get("data") or []:
        try:
            year, month, day = (int(x) for x in str(row[0]).strip().split("/"))
            value = float(str(row[1]).replace(",", ""))
        except (ValueError, IndexError):
            continue
        if math.isfinite(value) and value > 0:
            out[dt.date(year + 1911, month, day).isoformat()] = round(value, 2)
    return out


def months(start, end):
    month = start.replace(day=1)
    while month <= end:
        yield month
        month = (month + dt.timedelta(days=32)).replace(day=1)


def fetch_tw(have, today, fetch=None, pause=PAUSE):
    """have = 已有的 {日期: 收盤}。回傳合併後的結果；單一月份失敗就跳過，下次再補。"""
    if fetch is None:
        import fetch_data
        fetch = lambda url: fetch_data.fetch_json(url, timeout=30, attempts=2)  # noqa: E731
    recent = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    done = {day[:7] for day in have}
    todo = [m for m in months(START["tw"], today) if m.strftime("%Y-%m") not in done or m.strftime("%Y-%m") >= recent]
    out = dict(have)
    for n, month in enumerate(todo):
        if n:
            time.sleep(pause)
        try:
            out.update(parse_twse(fetch(TWSE_URL.format(d=month.strftime("%Y%m01")))))
        except Exception as exc:  # noqa: BLE001
            print(f"::warning::報酬指數 {month:%Y-%m} 查詢失敗：{exc}")
    return out


def fetch_us(have, fetch=None, last_session=None):
    """整段重抓（一次請求），只收已收盤的交易日。"""
    if fetch is None or last_session is None:
        import fetch_global_history as history
        fetch = fetch or history.fetch_range
        last_session = last_session or history.latest_valid_trading_date()
    series = fetch(["^SP500TR"], START["us"], last_session)["^SP500TR"]
    out = dict(have)
    out.update({day.isoformat(): round(value, 2) for day, value in series.items() if day <= last_session and value > 0})
    return out


def run(path=OUT, today=None, tw=fetch_tw, us=fetch_us):
    """回傳 {市場: 筆數}；有變動才寫檔。"""
    today = today or dt.datetime.now(ZoneInfo("Asia/Taipei")).date()
    old = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = json.load(handle)
    new = {market: dict(old.get(market) or []) for market in START}
    for market, job in (("tw", lambda have: tw(have, today)), ("us", us)):
        try:
            new[market] = job(new[market])
        except Exception as exc:  # noqa: BLE001
            print(f"::warning::{market} 報酬指數未更新：{exc}")
    doc = {market: [[day, new[market][day]] for day in sorted(new[market])] for market in START}
    if doc != old and any(doc.values()):
        atomic_write_json(path, doc, indent=None)
    return {market: len(rows) for market, rows in doc.items()}


if __name__ == "__main__":
    print(f"[fetch_total_return] {run()}")

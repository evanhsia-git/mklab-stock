#!/usr/bin/env python3
"""由交易所官方公告自動補上休市日（data/reference/market-holidays.json）。

台股：證交所「市場開休市日期」；美股：NYSE「Holidays and Trading Hours」。
只新增、不刪除，颱風等人工補登的日期會保留。抓不到或格式不符就保留原檔。
每 7 天查一次；--force 立即查。一律 exit 0，問題以 ::warning 顯示。
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_holidays  # noqa: E402

TWSE_URL = "https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?response=json&date={year}0101"
NYSE_URL = "https://www.nyse.com/trade/hours-calendars"
UA = {"User-Agent": "Mozilla/5.0 (mklab-stock holiday calendar)"}
INTERVAL_DAYS = 7
# 一年的平日休市天數合理範圍，超出代表解析錯誤
LIMITS = {"tw": (8, 30), "us": (8, 13)}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 — 固定官方端點
        return resp.read().decode("utf-8", "replace")


def _weekdays(days, year):
    return {d.isoformat() for d in days if d.year == year and d.weekday() < 5}


def parse_twse(doc, year):
    """回傳該年平日休市日；尚未公告回空集合，格式不符丟 ValueError。"""
    if doc.get("stat") != "ok" or not isinstance(doc.get("data"), list):
        raise ValueError("TWSE 回應格式不符")
    days = set()
    for row in doc["data"]:
        name = str(row[1])
        if "開始交易" in name or "最後交易" in name:  # 這兩種列是交易日
            continue
        days.add(dt.date.fromisoformat(str(row[0])[:10]))
    return _weekdays(days, year)


def parse_nyse(page):
    """回傳 {年: 平日休市日}，取自頁面第一個表頭含年份的表格。"""
    for table in re.findall(r"<table.*?</table>", page, re.S):
        rows = []
        for tr in re.findall(r"<tr.*?</tr>", table, re.S):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
            cells = [re.sub(r"<sup.*?</sup>", "", c, flags=re.S) for c in cells]
            rows.append([html.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in cells])
        if not rows or not all(re.fullmatch(r"20\d\d", c) for c in rows[0][1:]) or len(rows[0]) < 2:
            continue
        years = [int(c) for c in rows[0][1:]]
        out = {y: set() for y in years}
        for row in rows[1:]:
            for year, cell in zip(years, row[1:]):
                m = re.search(r"([A-Z][a-z]+day), ([A-Z][a-z]+) (\d{1,2})", cell)
                if not m:
                    continue
                day = dt.datetime.strptime(f"{m[2]} {m[3]} {year}", "%B %d %Y").date()
                if day.strftime("%A") != m[1]:  # 官方頁面曾把日期寫錯；星期對不上就不採用
                    print(f"::warning::NYSE {day} 星期不符（頁面寫 {m[1]}），略過，請人工確認")
                    continue
                out[year] |= _weekdays([day], year)
        return out
    raise ValueError("NYSE 頁面找不到休市日表")


def official(market, today, get=fetch):
    """回傳 {年: 休市日}，只含通過合理性檢查的年度。"""
    if market == "tw":
        found = {y: parse_twse(json.loads(get(TWSE_URL.format(year=y))), y)
                 for y in (today.year, today.year + 1)}
    else:
        found = parse_nyse(get(NYSE_URL))
    lo, hi = LIMITS[market]
    good = {}
    for year, days in found.items():
        if lo <= len(days) <= hi:
            good[year] = days
        elif days:
            print(f"::warning::{market} {year} 年休市日 {len(days)} 天，超出合理範圍，不採用")
    return good


def update(doc, today, get=fetch):
    """把官方公告併入 doc；回傳新增的 {市場: [日期]}。"""
    added = {}
    for market in ("tw", "us"):
        have = set(doc[market]["holidays"])
        start = min(have, default=today.isoformat())  # 不回頭改動本表起始日之前
        try:
            new = {d for days in official(market, today, get).values() for d in days
                   if d >= start} - have
        except Exception as exc:  # noqa: BLE001 — 任何失敗都保留原資料
            print(f"::warning::{market} 休市日查詢失敗，保留原資料：{exc}")
            continue
        if new:
            doc[market]["holidays"] = sorted(have | new)
            added[market] = sorted(new)
    return added


def missing_next_year(doc, today):
    """12 月起，下一年度還沒有休市日的市場。"""
    if today.month < 12:
        return []
    return [m for m in ("tw", "us")
            if not any(d.startswith(str(today.year + 1)) for d in doc[m]["holidays"])]


def dumps(doc):
    """休市日一行放多個日期，維持人工好讀好改。"""
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    def pack(m):
        days = re.findall(r'"[^"]+"', m[1])
        lines = [", ".join(days[i:i + 6]) for i in range(0, len(days), 6)]
        return '"holidays": [\n      ' + ",\n      ".join(lines) + "\n    ]"
    return re.sub(r'"holidays": \[\s*(.*?)\s*\]', pack, text, flags=re.S) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    with open(market_holidays.PATH, encoding="utf-8") as f:
        doc = json.load(f)
    checked = str(doc.get("checked_at") or "")
    if not args.force and checked and (today - dt.date.fromisoformat(checked)).days < INTERVAL_DAYS:
        print(f"休市日表 {checked} 已查過，略過")
        return
    added = update(doc, today)
    for market in missing_next_year(doc, today):
        print(f"::warning::{market} 還沒有 {today.year + 1} 年休市日")
    print(f"休市日表新增：{added or '無'}")
    if args.dry_run:
        return
    doc["checked_at"] = today.isoformat()
    if added:
        doc["updated_at"] = today.isoformat()
    with open(market_holidays.PATH, "w", encoding="utf-8") as f:
        f.write(dumps(doc))


if __name__ == "__main__":
    main()

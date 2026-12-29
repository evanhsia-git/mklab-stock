#!/usr/bin/env python3
"""PCF 內嵌官方淨值 vs TWSE MIS 獨立淨值交叉核對（資料誠信紅線第 4 點的自動化）。

來源 PCF 檔（src=USITC/UOBAM）內嵌官方每單位淨值；TWSE MIS all_etf（fetch_etf_nav 管線）
提供獨立第二源。兩者差異 >1% 時列警示（可能解析錯誤或來源異常）。

- PCF 日期 D 的檔案，內嵌的是「先前營業日」的淨值：國內型為 D-1，海外型可能為 D-2
  （2026-12-24 八檔實測，與 MIS 前日淨值一致）。拿 D 日當天淨值比，差的是當天漲跌，不是錯誤。
- 因此取 D-1、D-2 兩個公告淨值中較接近者比對
- MIS 無 D 日紀錄時 SKIP（每日班 17:00 後才有當日快照）
- 退出碼：永遠 0（警示不擋 job——這是核對報告，不是閘門）
"""
import csv
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAV_PATH = ROOT / "data" / "etf-nav.json"
HOLDINGS_PATH = ROOT / "data" / "etf-holdings.json"
HISTORY_DIR = ROOT / "data" / "etf-nav-history"
TOL = 0.01  # 1%

sys.path.insert(0, str(ROOT / "skills" / "data"))
import market_holidays  # noqa: E402


def prev_trading_day(day, holidays):
    d = dt.date.fromisoformat(day) - dt.timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in holidays:
        d -= dt.timedelta(days=1)
    return d.isoformat()


def history_records(dates):
    """{(代號, 日期): 月檔紀錄}，只讀需要的月份。"""
    out = {}
    for month in {d[:7] for d in dates}:
        path = HISTORY_DIR / f"{month}.csv"
        if path.is_file():
            with open(path, encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    out[(row["etf_code"], row["record_date"])] = row
    return out


def published_navs(sym, asof, latest_row, history, holidays):
    """回傳 [(標籤, 淨值)]：asof 前一、前二營業日的公告淨值；取不到的略過。"""
    before = prev_trading_day(asof, holidays)
    today = history.get((sym, asof))
    if not today and latest_row and latest_row.get("record_date") == asof:
        today = latest_row
    out = []
    for label, row in (("D-1", today), ("D-2", history.get((sym, before)))):
        try:
            value = float((row or {}).get("prev_nav"))
        except (TypeError, ValueError):
            continue
        if value > 0:
            out.append((label, value))
    return out


def main():
    nav_doc = json.load(open(NAV_PATH, encoding="utf-8"))
    hold = json.load(open(HOLDINGS_PATH, encoding="utf-8"))["holdings"]
    # etf-nav.json 的格式：{"meta": {"as_of"}, "navs": {代號: {"nav", "record_date", ...}}}
    nav_map = nav_doc.get("navs") or {}
    if not nav_map:
        print("[verify-pcf-nav] SKIP：MIS 淨值快照無資料（等 daily 班寫入）")
        return 0
    latest = (nav_doc.get("meta") or {}).get("as_of")

    holidays = market_holidays.load("tw")
    entries = [(sym, e) for sym, e in sorted(hold.items())
               if isinstance(e, dict) and e.get("src") in ("USITC", "UOBAM") and e.get("asof")]
    days = [e["asof"] for _, e in entries]
    history = history_records(days + [prev_trading_day(d, holidays) for d in days])

    checked = warned = skipped = 0
    for sym, e in entries:
        pcf_nav = e.get("nav") or (e.get("extra") or {}).get("nav")
        if not pcf_nav:
            skipped += 1
            continue
        candidates = published_navs(sym, e["asof"], nav_map.get(sym), history, holidays)
        if not candidates:
            skipped += 1
            print(f"[verify-pcf-nav] {sym}: SKIP（MIS 無 {e['asof']} 的前日淨值）")
            continue
        checked += 1
        label, mis_nav = min(candidates, key=lambda c: abs(c[1] - float(pcf_nav)))
        diff = abs(mis_nav - float(pcf_nav)) / float(pcf_nav)
        flag = "⚠️" if diff > TOL else "✓"
        if diff > TOL:
            warned += 1
        print(f"[verify-pcf-nav] {sym}: PCF={pcf_nav} MIS {label}={mis_nav} 差 {diff*100:.2f}% {flag}")

    print(f"[verify-pcf-nav] 核對 {checked}／警示 {warned}／SKIP {skipped}（基準日 {latest}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

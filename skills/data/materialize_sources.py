#!/usr/bin/env python3
"""舊總表不再提交後，排程開始時由六大領域新檔產生工作用的舊總表；已存在的檔案不覆蓋。

    python3 skills/data/materialize_sources.py
"""
import datetime as dt
import json
import os

import market_months
import stock_list

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def materialize(root=ROOT):
    """回傳這次產生的檔案（相對 data/ 的路徑）。新檔讀不到的略過。"""
    data = os.path.join(root, "data")

    def load(rel):
        with open(os.path.join(data, rel), encoding="utf-8") as f:
            return json.load(f)

    month = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).strftime("%Y-%m")
    sources = (("stocks.json", lambda: stock_list.load(root)),
               ("us/us-stocks.json", lambda: market_months.read_us_stocks(load, month)),
               ("us/us-etfs.json", lambda: market_months.read_us_etfs(load, month)))
    written = []
    for rel, build in sources:
        path = os.path.join(data, rel)
        if os.path.exists(path):
            continue
        doc = build()
        if not doc:
            print(f"::warning::{rel} 無法由新檔產生")
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        written.append(rel)
    return written


if __name__ == "__main__":
    print(f"[materialize] 產生 {materialize() or '無（工作檔都在）'}")

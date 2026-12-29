"""「每個月份檔都帶最近一段期間」的 global-market 資料（景氣信號、美股情緒）共用的讀寫。

來源會回溯修正，或數值要用整段歷史重算，因此每次以最近一段期間整批更新；讀取端只要讀最新一個月份檔。
"""
import datetime as dt
import json
import os
import sys

import market_months
import v2_2_shared_writer as writer

DOMAIN = "global-market"


def load_rows(category, month):
    """某個月份檔的資料列；檔案不存在、無法讀取或仍是預留檔時回傳 []。"""
    path = os.path.join(writer.OUT, market_months.month_path(DOMAIN, category, month))
    fields = list(writer.SCHEMA_REGISTRY[(DOMAIN, category)]["columns"])
    try:
        with open(path, encoding="utf-8") as f:
            doc = market_months.expand_rows(json.load(f), category)
        return [{k: r[k] for k in fields} for r in doc[category]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save(category, rows, *, source, note, now=None):
    """寫入本月檔；rows 舊的在前。來源比既有資料舊時不覆寫。回傳 "unchanged"、"complete" 或 "failed"。"""
    now = now or dt.datetime.now(market_months.TAIPEI)
    month = now.strftime("%Y-%m")
    current = load_rows(category, month)
    known = current or load_rows(category, market_months.previous_month(month))
    if known and rows[-1]["date"] < known[-1]["date"]:
        print(f"[{category}] 來源最新為 {rows[-1]['date']}，早於既有的 {known[-1]['date']}，不覆寫", file=sys.stderr)
        return "failed"
    if [r for r in current if r["date"] >= rows[0]["date"]] == rows:
        return "unchanged"
    result = writer.write_month_file(
        DOMAIN, category, rows, source=source, month=month, as_of=rows[-1]["date"],
        published_at=now.isoformat(timespec="seconds"), extra_meta={"status": "complete", "note": note})
    if result["status"] != "complete":
        print(f"[{category}] 寫入失敗：{result['error']}", file=sys.stderr)
    return result["status"]

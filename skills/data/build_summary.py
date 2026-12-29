#!/usr/bin/env python3
"""由新架構的月份檔產生各類別總表（目前只有 P5 台股 ETF），並與舊總表 stocks.json 逐欄比對。

    python3 skills/data/build_summary.py            # 比對，只印結果
    python3 skills/data/build_summary.py 輸出目錄    # 另寫出 data/tw-etf/summary/tw-etf-summary.json

總表不存進儲存庫；網頁改讀它之前，先用比對結果找出新檔還缺的資料。
"""
import glob
import json
import os
import re
import sys
from collections import Counter

import compute_indicators as ci
import corporate_actions as ca
import fetch_data
import market_months
import price_history

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read(*parts):
    with open(os.path.join(ROOT, "data", *parts), encoding="utf-8") as f:
        return json.load(f)


def tw_etf_rows(root=ROOT):
    """每檔 ETF 一列，欄名沿用舊總表；只用 info、行情月份檔與公司行為登記表。"""
    series = price_history.load_rows("tw-etf", root)
    actions = ca.load_actions(root=root)
    latest = max(r[-1][0] for r in series.values())
    changes = {(r["symbol"], r["date"]): r["chg_pct"] for r in _market_rows(root)}
    notes = {str(a["sym"]): {k: a[k] for k in ("type", "ratio", "cash_refund", "halt_from", "resume_date", "status", "source")
                             if a.get(k) is not None} for a in ca.snapshot_actions(_read("corporate-actions.json")["actions"])}
    out = []
    for item in _read("tw-etf", "tw-etf-info.json")["items"]:
        history = series.get(item["sym"], [])
        last = history[-1] if history and history[-1][0] == latest else None
        row = {"sym": item["sym"], "name": item.get("short_name") or re.sub(r"\(原簡稱.*?\)", "", item.get("name") or ""), "listing_date": item.get("listing_date"),
               "price": last and last[4], "open": last and last[1], "high": last and last[2],
               "low": last and last[3], "volume": last and last[5], "price_asof": latest,
               "chg": changes.get((item["sym"], latest)), "source": str(item.get("market") or "").upper() or None, "quality": "official",
               "trading_status": "active", "security_type": "etf"}
        if item["sym"] in notes:
            row["corporate_action"] = notes[item["sym"]]
        bars = [(d.replace("-", ""), o if o is not None else c, h if h is not None else c,
                 low if low is not None else c, c) for d, o, h, low, c, _ in history if c is not None]
        confirmed = {d for d, s in ca.load_confirmed_trades(root) if s == item["sym"]}
        volumes = {r[0].replace("-", ""): r[5] for r in history if r[5] is not None}
        cap = fetch_data.etf_market_cap(item["sym"], row["price"], item.get("units"), item.get("net_assets_100m"))
        row["market_cap"] = cap
        ci.add_indicators(row, ci.clean_spikes(bars, confirmed) if bars else bars, volumes, actions)
        out.append(row)
    return latest, out


def _market_rows(root):
    """台股 ETF 全部行情月份檔的逐列內容。"""
    pattern = os.path.join(root, "data", market_months.month_path("tw-etf", "market", "????-??"))
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            yield from market_months.expand_rows(json.load(f))["market_data"]


def compare(rows):
    """與舊總表比對：回傳 (比對檔數, 只在舊檔的代號, {欄位: 不同的代號}, 新表沒有的欄位)。"""
    old = {r["sym"]: r for r in _read("stocks.json")["stocks"] if r.get("security_type") == "etf"}
    new = {r["sym"]: r for r in rows}
    fields = {k for r in rows for k in r}
    differ, absent = {}, Counter()
    for sym, before in old.items():
        after = new.get(sym)
        if after is None:
            continue
        absent.update(k for k in before if k not in fields)
        for key in fields:
            a, b = before.get(key), after.get(key)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                same = abs(a - b) <= 0.011
            else:
                same = a == b
            if not same:
                differ.setdefault(key, []).append(sym)
    return len(set(old) & set(new)), sorted(set(old) - set(new)), differ, absent


def main():
    latest, rows = tw_etf_rows()
    count, missing, differ, absent = compare(rows)
    print(f"P5 台股 ETF：新表 {len(rows)} 檔，最新交易日 {latest}；與舊表比對 {count} 檔，只在舊表 {missing}")
    for key, syms in sorted(differ.items(), key=lambda kv: -len(kv[1])):
        print(f"  不同 {key}: {len(syms)} 檔，例 {syms[:4]}")
    print("  新表沒有的欄位（檔數）:", dict(absent.most_common()))
    if len(sys.argv) > 1:
        target = os.path.join(sys.argv[1], "data", "tw-etf", "summary")
        os.makedirs(target, exist_ok=True)
        with open(os.path.join(target, "tw-etf-summary.json"), "w", encoding="utf-8") as f:
            json.dump({"meta": {"as_of": latest, "count": len(rows)}, "items": rows}, f, ensure_ascii=False,
                      separators=(",", ":"))


if __name__ == "__main__":
    main()

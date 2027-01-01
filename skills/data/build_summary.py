#!/usr/bin/env python3
"""由新架構的月份檔產生各類別總表（P5 台股 ETF、P6 台股上市個股），並與舊總表 stocks.json 逐欄比對。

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
import data_rules
import fetch_data
import market_months
import price_history

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read(*parts, root=ROOT):
    with open(os.path.join(root, "data", *parts), encoding="utf-8") as f:
        return json.load(f)


def _notes(root=ROOT):
    """{代號: 公司行為摘要}，內容同舊總表的 corporate_action。"""
    return {str(a["sym"]): {k: a[k] for k in ("type", "ratio", "cash_refund", "halt_from", "resume_date", "status", "source")
                            if a.get(k) is not None} for a in ca.snapshot_actions(_read("corporate-actions.json", root=root)["actions"])}


def tw_etf_rows(root=ROOT):
    """每檔 ETF 一列，欄名沿用舊總表；只用 info、行情月份檔與公司行為登記表。"""
    series = price_history.load_rows("tw-etf", root)
    actions = ca.load_actions(root=root)
    latest = max(r[-1][0] for r in series.values())
    changes = {(r["symbol"], r["date"]): r["chg_pct"] for r in _market_rows(root)}
    notes = _notes(root)
    out = []
    for item in _read("tw-etf", "tw-etf-info.json", root=root)["items"]:
        history = series.get(item["sym"], [])
        last = history[-1] if history and history[-1][0] == latest else None
        row = {"sym": item["sym"], "name": item.get("short_name") or re.sub(r"\(原簡稱.*?\)", "", item.get("name") or ""), "listing_date": item.get("listing_date"),
               "price": last and last[4], "open": last and last[1], "high": last and last[2],
               "low": last and last[3], "volume": last and last[5], "price_asof": latest,
               "chg": changes.get((item["sym"], latest)), "source": str(item.get("market") or "").upper() or None, "quality": "official",
               "trading_status": "active", "security_type": "etf", "ind": item.get("ind"), "rank": item.get("rank")}
        market_months.apply_state(row, item.get("state"), last is not None)
        if item["sym"] in notes:
            row["corporate_action"] = notes[item["sym"]]
        cap = fetch_data.etf_market_cap(item["sym"], row["price"], item.get("units"), item.get("net_assets_100m"))
        row["market_cap"] = cap
        _indicators(row, item["sym"], history, actions, root)
        out.append(row)
    return latest, out


def tw_stock_rows(root=ROOT):
    """每檔上市個股一列：info（名稱、股本、財務比率）、行情月份檔（價量、官方估值）與公司行為登記表。"""
    series = price_history.load_rows("tw-stock-twse", root)
    actions = ca.load_actions(root=root)
    latest = max(r[-1][0] for r in series.values())
    quotes = {(r["symbol"], r["date"]): r for r in _market_rows(root, "tw-stock-twse")}
    copied = ("listing_date", "capital_stock", "shares", "roe", "roa", "eps", "eps_src", "roe_off", "roa_off",
              "eps_off", "fund_src", "gross_margin", "net_margin", "debt_ratio", "div_cash_latest",
              "div_streak_years", "div_years_available", "rank", "trading_status")
    notes, out = _notes(root), []
    for item in _read("tw-stock-twse", "tw-stock-twse-info.json", root=root)["items"]:
        sym = item["sym"]
        history = series.get(sym, [])
        last = history[-1] if history and history[-1][0] == latest else None
        quote = quotes.get((sym, latest)) or {}
        close, eps = last and last[4], item.get("eps")
        official = data_rules.sanitize_pe(quote.get("pe"), None)
        pe = data_rules.price_eps_consistent_pe(close, eps)
        row = {"sym": sym, "name": item.get("name"), "ind": item.get("industry"),
               **{k: item.get(k) for k in copied},
               "price": close, "open": last and last[1], "high": last and last[2], "low": last and last[3],
               "volume": last and last[5], "price_asof": latest, "chg": quote.get("chg_pct"),
               "pe": pe if pe is not None else data_rules.sanitize_pe(quote.get("pe"), eps),
               "pe_official": official, "pb": quote.get("pb"), "div": quote.get("yield_pct"),
               "source": "TWSE", "quality": "official", "security_type": "stock"}
        row["pe_src"] = "computed" if pe is not None else ("official" if row["pe"] is not None else None)
        row["market_cap"] = (close and item.get("shares") and data_rules.market_cap_from_shares(close, item["shares"])) or (
            close and data_rules.market_cap_from_capital(close, item.get("capital_stock"))) or None
        market_months.apply_state(row, item.get("state"), last is not None)
        if sym in notes:
            row["corporate_action"] = notes[sym]
        _indicators(row, sym, history, actions, root)
        out.append(row)
    return latest, out


def _indicators(row, sym, history, actions, root):
    bars = [(d.replace("-", ""), o if o is not None else c, h if h is not None else c,
             low if low is not None else c, c) for d, o, h, low, c, _ in history if c is not None]
    confirmed = {d for d, s in ca.load_confirmed_trades(root) if s == sym}
    volumes = {r[0].replace("-", ""): r[5] for r in history if r[5] is not None}
    ci.add_indicators(row, ci.clean_spikes(bars, confirmed) if bars else bars, volumes, actions)


def _market_rows(root, domain="tw-etf"):
    """某領域全部行情月份檔的逐列內容。"""
    pattern = os.path.join(root, "data", market_months.month_path(domain, "market", "????-??"))
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            yield from market_months.expand_rows(json.load(f))["market_data"]


def compare(rows, kind="etf"):
    """與舊總表比對：回傳 (比對檔數, 只在舊檔的代號, {欄位: 不同的代號}, 新表沒有的欄位)。"""
    old = {r["sym"]: r for r in _read("stocks.json")["stocks"] if r.get("security_type") == kind}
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


SUMMARIES = (("tw-etf", tw_etf_rows), ("tw-stock-twse", tw_stock_rows))


def write_site(output, root=ROOT):
    """建置網站時寫出兩份總表；任一份的交易日與 stocks.json 不同就都不寫（網頁沿用舊總表）。回傳寫出的檔數。"""
    meta = _read("stocks.json")["meta"]
    built = [(domain, *build(root)) for domain, build in SUMMARIES]
    if any(latest != meta["as_of"] for _, latest, _ in built):
        return 0
    for domain, latest, rows in built:
        _write(output, domain, {**meta, "as_of": latest, "count": len(rows)}, rows)
    return len(built)


def _write(output, domain, meta, rows):
    target = os.path.join(output, "data", domain, "summary")
    os.makedirs(target, exist_ok=True)
    with open(os.path.join(target, f"{domain}-summary.json"), "w", encoding="utf-8") as f:
        items = [{k: v for k, v in r.items() if v is not None} for r in rows]
        json.dump({"meta": meta, "items": items}, f, ensure_ascii=False, separators=(",", ":"))


def main():
    for (domain, build), label, kind in zip(SUMMARIES, ("P5 台股 ETF", "P6 台股上市個股"), ("etf", "stock")):
        latest, rows = build()
        count, missing, differ, absent = compare(rows, kind)
        print(f"{label}：新表 {len(rows)} 檔，最新交易日 {latest}；與舊表比對 {count} 檔，只在舊表 {missing[:10]}")
        for key, syms in sorted(differ.items(), key=lambda kv: -len(kv[1])):
            print(f"  不同 {key}: {len(syms)} 檔，例 {syms[:4]}")
        print("  新表沒有的欄位（檔數）:", dict(absent.most_common()))
        if len(sys.argv) > 1:
            _write(sys.argv[1], domain, {"as_of": latest, "count": len(rows)}, rows)


if __name__ == "__main__":
    main()

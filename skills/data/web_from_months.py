"""建置網站時由六大領域月份檔產生網頁仍在讀取的兩個舊路徑檔案，網頁本身不必改。

- data/twii_kdata.js：加權指數最近 360 個交易日 OHLC（global-market 指數月份檔）。
- data/market-extras.json 的 revenue、margin：篩選頁的月營收年增與融資融券餘額
  （tw-stock-twse 財務月份檔；tw-stock-twse、tw-etf 行情月份檔）。其餘區段與月份檔沒有的代號沿用儲存庫原檔。
"""
import glob
import json
import os

import market_months

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TWII_DAYS = 360


def _rows(root, domain, category, key):
    for path in sorted(glob.glob(os.path.join(root, "data", market_months.month_path(domain, category, "????-??")))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        for row in doc[key]:
            yield dict(zip(doc["columns"], row)) if isinstance(row, list) else row


def twii_bars(root=ROOT):
    bars = {}
    for r in _rows(root, "global-market", "indices", "indices"):
        if r["symbol"] == "^TWII" and all(r.get(k) is not None for k in ("open", "high", "low", "close")):
            bars[r["date"]] = {"time": r["date"], **{k: r[k] for k in ("open", "high", "low", "close")}}
    return [bars[d] for d in sorted(bars)][-TWII_DAYS:]


def revenue(root=ROOT):
    """{代號: 最新一期月營收}，單位千元。"""
    out = {}
    for r in _rows(root, "tw-stock-twse", "financial", "financials"):
        if r.get("revenue_month") is None:
            continue
        ym = r["report_date"][:7]
        if ym >= out.get(r["symbol"], {}).get("ym", ""):
            out[r["symbol"]] = {"ym": ym, "month": r["revenue_month"], "yoy": r.get("revenue_month_yoy_pct"),
                                "ytd_yoy": r.get("revenue_cum_yoy_pct")}
    return out


def margin(root=ROOT):
    """{代號: 最新交易日的融資、融券餘額（張）}。"""
    out = {}
    for domain in ("tw-stock-twse", "tw-etf"):
        rows = [r for r in _rows(root, domain, "market", "market_data")
                if r.get("margin_bal") is not None or r.get("short_bal") is not None]
        latest = max((r["date"] for r in rows), default=None)
        out.update({r["symbol"]: {"fin_bal": r.get("margin_bal"), "sec_bal": r.get("short_bal")}
                    for r in rows if r["date"] == latest})
    return out


def write_site(output_dir, root=ROOT):
    """覆寫網站輸出的兩個檔；月份檔沒有資料的部分維持原檔內容。回傳各部分筆數。"""
    data = os.path.join(str(output_dir), "data")
    bars = twii_bars(root)
    path = os.path.join(data, "twii_kdata.js")
    if bars:
        with open(path, "w", encoding="utf-8") as f:
            f.write("const TWII_KDATA=" + json.dumps(bars, separators=(",", ":")) + ";\n")
            f.write("if(typeof window!=='undefined')window.TWII_KDATA=TWII_KDATA;\n")
    path = os.path.join(data, "market-extras.json")
    doc = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    new = {"revenue": revenue(root), "margin": margin(root)}
    # 當日無成交的標的在月份檔沒有列，沿用原檔的值
    doc.update({k: {**doc.get(k, {}), **v} for k, v in new.items() if v})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    return {"twii": len(bars), **{k: len(v) for k, v in new.items()}}

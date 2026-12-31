#!/usr/bin/env python3
"""台股清單與最新行情的唯一讀取入口，取代各程式直接開 data/stocks.json。

預設仍讀 data/stocks.json。設環境變數 MKLAB_STOCKS_SOURCE=new 時改由六大領域新檔
（build_summary：基本資料、行情月份檔、公司行為）產生同樣格式的內容；網頁切換比對通過後再把預設改成 new。
只供「讀取」用：要寫回 stocks.json 的程式不可經由這裡。
"""
import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENV = "MKLAB_STOCKS_SOURCE"


def load(root=ROOT):
    """回傳 {"meta": {...}, "stocks": [...]}。檔案缺損時丟出 OSError／ValueError，與直接讀檔相同。"""
    root = str(root)
    if os.environ.get(ENV) != "new":
        with open(os.path.join(root, "data", "stocks.json"), encoding="utf-8") as f:
            return json.load(f)
    import build_summary

    etf_day, etfs = build_summary.tw_etf_rows(root)
    stock_day, stocks = build_summary.tw_stock_rows(root)
    rows = [{k: v for k, v in r.items() if v is not None} for r in stocks + etfs]
    rows.sort(key=lambda r: (-(r.get("market_cap") or 0), r["sym"]))
    return {"meta": {"as_of": min(etf_day, stock_day), "count": len(rows), "source": "六大領域月份檔"},
            "stocks": rows}


def snapshots(start, root=ROOT):
    """{日期: {代號: 列}}，由行情月份檔組成，取代舊 data/history 每日快照。當日無成交的標的沒有列。"""
    import price_history
    days = {}
    for domain in ("tw-stock-twse", "tw-etf"):
        for sym, rows in price_history.load_rows(domain, str(root)).items():
            for day, o, h, low, c, v in rows:
                if day >= start:
                    days.setdefault(day, {})[sym] = {"stock_id": sym, "open": o, "high": h, "low": low, "close": c, "volume": v}
    return dict(sorted(days.items()))

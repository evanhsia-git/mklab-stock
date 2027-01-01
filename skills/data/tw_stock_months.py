#!/usr/bin/env python3
"""P6 台灣上市個股月份檔：基本資料、每日行情、財務與公司事件 → data/tw-stock-twse/。

    python3 skills/data/tw_stock_months.py info market financial corporate filing
    python3 skills/data/tw_stock_months.py quarter    # 重新下載最近一季財報

- market：價量直接向證交所查詢，算法與台股 ETF 相同（tw_etf_months.market_rows），含融資融券餘額。每次重算當月
  （1～10 日含上月），漏跑會自動補上。本益比、股價淨值比、殖利率直接向證交所逐日查詢，每天只查一次；
  不經 data/history
- info：data/stocks.json 的名稱、產業、上市日、股本、股數
- financial、quarter、corporate、filing：月營收與季財報、公司事件、重大訊息，見 tw_stock_filings.py

上櫃個股目前不收錄，日後放 tw-stock-tpex。欄位定義見 v2.2-domain-separation.schema.json。
"""
import datetime as dt
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import market_months  # noqa: E402
import tw_etf_months  # noqa: E402
import tw_stock_filings  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402
from fetch_split_schedule import fetch_json  # noqa: E402

DOMAIN = "tw-stock-twse"
PRICE_SOURCE = "TWSE 每日收盤行情；本益比、股價淨值比、殖利率為 TWSE 個股日本益比、殖利率及股價淨值比"
VALUATION_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={}&selectType=ALL&response=json"
VALUATION_FIELDS = {"pe": "本益比", "pb": "股價淨值比", "yield_pct": "殖利率(%)"}
INFO_FIELDS = {"name": "name", "industry": "ind", "listing_date": "listing_date", "capital_stock": "capital_stock",
               "shares": "shares", "trading_status": "trading_status", "roe": "roe", "roa": "roa", "roe_src": "roe_src",
               **{k: k for k in ("eps", "eps_src", "roe_off", "roa_off", "eps_off", "fund_src", "gross_margin",
                                 "net_margin", "debt_ratio", "div_cash_latest", "div_streak_years",
                                 "div_years_available", "rank")}}


def _number(text):
    """官方表格的數字；「-」（例如虧損公司沒有本益比）為 None。"""
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return None


def fetch_valuations(day):
    """證交所某一天的 {代號: {close, pe, pb, yield_pct}}；尚未公布、休市或回傳其他日期時為空。"""
    compact = day.replace("-", "")
    doc = fetch_json(VALUATION_URL.format(compact))
    if not isinstance(doc, dict) or doc.get("stat") != "OK" or str(doc.get("date")) != compact:
        return {}
    at = {name: i for i, name in enumerate(doc["fields"])}
    return {r[at["證券代號"]]: {"close": _number(r[at["收盤價"]]),
                            **{k: _number(r[at[name]]) for k, name in VALUATION_FIELDS.items()}} for r in doc["data"]}


def valuation_extra(month, existing):
    """個股專屬欄位。已保存過估值的日期不再查詢；官方收盤價與快照不同時不採用。"""
    days = {}
    for (symbol, day), row in existing.items():
        if any(row.get(k) is not None for k in VALUATION_FIELDS):
            days.setdefault(day, {})[symbol] = row

    def extra(symbol, day, close):
        if day not in days:
            if days:
                time.sleep(1)  # 證交所連續查詢過快會拒絕
            days[day] = fetch_valuations(day)
        found = days[day].get(symbol) or {}
        return {k: found.get(k) if found.get("close") == close else None for k in VALUATION_FIELDS}
    return extra


def write_market(now):
    return tw_etf_months.write_market(now, DOMAIN, PRICE_SOURCE, belongs=market_months.is_tw_stock,
                                      extra_columns=tw_etf_months.with_margin(valuation_extra), markets=("TWSE",))


def info_items(stocks):
    return [{"sym": s["sym"], "yf": f"{s['sym']}.TW", "market": "TWSE", "currency": "TWD",
             **{k: s.get(field) for k, field in INFO_FIELDS.items()},
             **({"state": state} if (state := market_months.quote_state(s)) else {})}
            for s in stocks if market_months.is_tw_stock(s.get("sym"))]


def write_info(now):
    source = tw_etf_months._load("stocks.json")
    return tw_etf_months.save_info(now, DOMAIN, info_items(source["stocks"]), {
        "data_category": "stock-info", "description": "台灣上市股票基本資料（P6 TW Stock）",
        "as_of": now.date().isoformat(), "source": "TWSE、公開資訊觀測站，從 data/stocks.json 整理"})


def write_quarter(now):
    return tw_stock_filings.write_financial(now, refresh=True)


STEPS = {"info": write_info, "market": write_market, "financial": tw_stock_filings.write_financial,
         "quarter": write_quarter, "corporate": tw_stock_filings.write_corporate, "filing": tw_stock_filings.write_filings}


if __name__ == "__main__":
    sys.exit(tw_etf_months.main(steps=STEPS, label="台灣上市個股"))

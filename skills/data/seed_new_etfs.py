#!/usr/bin/env python3
"""新上市台股 ETF 自動建檔。

交易所 ETF 篩選器收錄新上市 ETF 常晚好幾天，期間沒有基本資料、費率與持股。
條件：證交所基金清單（t187ap47_L）有、行情主檔 stocks.json 有、etf-meta.json 沒有。
只填官方已公布的欄位；規模、受益人數等不填。篩選器收錄後，fetch_etf_meta.py 自動改用其資料。
任一必要步驟失敗即還原所有檔案，不留下半套資料。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, "data")
sys.path.insert(0, HERE)

import fetch_etf_contract_fees as fees  # noqa: E402
import fetch_etf_meta as meta_mod  # noqa: E402
import scope_rules  # noqa: E402

FUND_LIST_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap47_L"
SEED_MARK = "t187ap47_L"
TOUCHED = ("etf-meta.json", "stocks.json", "etf-classified.json", "etf-holdings.json",
           "tw-etf-fees.json", "tw-etf-meta.json", "tw-etf-data-status.json")


def roc_date(value):
    """民國日期 1151223 → 2026-12-23；格式不符回 None。"""
    s = str(value or "").strip()
    if len(s) != 7 or not s.isdigit():
        return None
    return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:]}"


def new_entries(funds, stocks, metas, delisted):
    """回傳應建檔的 etf-meta 項目（純函式）。"""
    traded = {r.get("sym") for r in stocks}
    known = {e.get("sym") for e in metas}
    out = []
    for row in funds:
        sym = str(row.get("基金代號") or "").strip().upper()
        name = str(row.get("基金簡稱") or "").strip()
        listed = roc_date(row.get("上市日期"))
        if (sym not in traded or sym in known or sym in delisted or scope_rules.is_excluded_u(sym)
                or not name or not listed):
            continue
        entry = {"sym": sym, "name": name, "market": "TWSE", "listing_date": listed,
                 "net_assets_100m": None, "holdings_status": "pending_disclosure", "holdings_asof": None,
                 "official_url": fees.page_url(sym, "TWSE"), "official_url_type": "exchange_product",
                 "seeded_from": SEED_MARK}
        for key, field in (("tracking_index", "標的指數/追蹤指數名稱"), ("custodian_bank", "保管機構")):
            if str(row.get(field) or "").strip():
                entry[key] = row[field].strip()
        out.append(entry)
    return out


def _read(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return f.read()


def _run(*args):
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def _mark_stocks_etf(syms):
    """只改分類欄位，與下次行情更新的結果相同；其餘內容逐字保留。"""
    text = _read("stocks.json")
    for sym in syms:
        start = text.index(f'"{sym}"')
        end = text.index("}", start)
        head, record, tail = text[:start], text[start:end], text[end:]
        text = head + record.replace('"unverified"', '"etf"', 1) + tail
    with open(os.path.join(DATA, "stocks.json"), "w", encoding="utf-8") as f:
        f.write(text)


def main():
    req = urllib.request.Request(FUND_LIST_URL, headers=fees.UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        funds = json.loads(r.read().decode("utf-8"))
    doc = json.loads(_read("etf-meta.json"))
    delisted = set(json.loads(_read("reference/delisted-securities.json")).get("securities") or {})
    added = new_entries(funds, json.loads(_read("stocks.json"))["stocks"], doc["etfs"], delisted)
    if not added:
        print("[seed-etf] 沒有需要建檔的新上市 ETF")
        return 0
    syms = [e["sym"] for e in added]
    backup = {n: _read(n) for n in TOUCHED}
    try:
        for entry in added:
            try:  # 基金公司名稱只有商品頁有；讀不到就留給下次費率更新與篩選器
                issuer = fees.fetch_product(entry["sym"], "TWSE", timeout=30).get("基金經理公司", "").strip()
                if issuer:
                    entry["issuer"] = issuer
            except Exception as e:  # noqa: BLE001
                print(f"::warning::[seed-etf] {entry['sym']} 商品頁讀取失敗：{e}")
        doc["etfs"].extend(added)
        doc["meta"]["count"] = len(doc["etfs"])
        meta_mod.write_json_atomic(doc)
        _mark_stocks_etf(syms)
        _run("skills/data/classify_etf.py")
        _run("skills/data/fetch_etf_contract_fees.py")
        try:  # 持股來源尚未提供時，留待半月持股更新
            _run("skills/data/fetch_etf_holdings_active.py", "--only", ",".join(syms))
        except subprocess.CalledProcessError as e:
            print(f"::warning::[seed-etf] 持股尚未取得：{e}")
        _run("skills/data/fetch_etf_meta.py", "--status-only")
        _run("scripts/build_tw_etf_b.py", "--safe-write")
    except BaseException:
        for name, text in backup.items():
            with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
                f.write(text)
        raise
    print(f"[seed-etf] 新建檔 {len(syms)} 檔：{'、'.join(syms)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

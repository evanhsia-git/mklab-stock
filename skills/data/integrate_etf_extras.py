#!/usr/bin/env python3
"""把 ETF 週邊資料整合進 stocks.json（冪等，可每日重跑）。

補齊欄位（缺值不補 0、不造假——來源沒有就留 null）：
  1. custody_fee          保管費% ← data/etf-fees.csv 的 current_cust（MoneyDJ 實抓）

來源優先序與「寧缺勿假」原則見 skill taiwan-etf-holdings/references/issuer-sources.md。
執行：/root/venvs/quant/bin/python3 skills/data/integrate_etf_extras.py
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STOCKS = os.path.join(ROOT, "data", "stocks.json")
FEES = os.path.join(ROOT, "data", "etf-fees.csv")


def load_fees():
    if not os.path.exists(FEES):
        return {}
    with open(FEES, encoding="utf-8-sig") as f:
        return {r["sym"]: r for r in csv.DictReader(f) if r.get("sym")}


def main():
    stocks_bytes_before = os.path.getsize(STOCKS)
    print(f"[integrate_etf_extras] stocks.json before={stocks_bytes_before} bytes")
    with open(STOCKS, encoding="utf-8") as f:
        doc = json.load(f)
    stocks = doc["stocks"]
    fees = load_fees()

    n_custody = n_mgmt = n_total = 0
    for r in stocks:
        if r.get("security_type") != "etf":
            continue
        sym = r["sym"]
        # 1) 保管費（MoneyDJ 實抓；已有值不覆蓋——手動核實優先）
        fr = fees.get(sym)
        if fr and r.get("custody_fee") is None:
            try:
                cust = float(fr.get("current_cust") or "") if fr.get("current_cust") not in ("", None) else None
            except ValueError:
                cust = None
            if cust is not None:
                r["custody_fee"] = cust
                r["custody_fee_src"] = fr.get("note", "moneydj") or "moneydj"
                n_custody += 1
        # 1b) 經理費（MoneyDJ 實抓 moneydj_mgmt；2026-12-02 Ivan 確認採用）——
        # 11-24 瘦身斷鏈後管線缺補回邏輯，screener 退回 AUM 階梯推算值（舊模型）。已有值不覆蓋。
        if fr and r.get("management_fee") is None:
            try:
                mgmt = float(fr.get("moneydj_mgmt") or "") if fr.get("moneydj_mgmt") not in ("", None) else None
            except ValueError:
                mgmt = None
            if mgmt is not None:
                r["management_fee"] = mgmt
                r["management_fee_src"] = "moneydj"
                n_mgmt += 1
        # 1c) 合計費率＝經理費＋保管費（兩者皆有值且 total 缺值時重算；定義明確、不沿用含「其他費用」的 moneydj_total）
        if r.get("total_fee") is None and r.get("management_fee") is not None and r.get("custody_fee") is not None:
            r["total_fee"] = round(r["management_fee"] + r["custody_fee"], 4)
            n_total += 1
        # 持股基準日與可證實總數唯一保存在 data/etf-holdings.json，不重複投影至 stocks.json。

    tmp = STOCKS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, STOCKS)
    stocks_bytes_after = os.path.getsize(STOCKS)
    print(
        f"[integrate_etf_extras] stocks.json after={stocks_bytes_after} bytes "
        f"delta={stocks_bytes_after - stocks_bytes_before:+d} bytes"
    )
    print(f"[integrate_etf_extras] 經理費 +{n_mgmt}、保管費 +{n_custody}、合計費率 +{n_total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

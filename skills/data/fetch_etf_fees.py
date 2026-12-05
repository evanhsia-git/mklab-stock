#!/usr/bin/env python3
"""
ETF 經理費 / 總管理費用全量抓取腳本。
來源：MoneyDJ ETF 基本資料頁 Basic0004（結構化表格，可解析）。

使用方法：
    python3 skills/data/fetch_etf_fees.py [--data data/stocks.json] [--out data/etf-fees.csv] [--limit N]

輸出欄位：
    sym, name, issuer, aum_100m, current_mgmt, current_cust, current_total,
    moneydj_mgmt, moneydj_total, moneydj_other_incl_custody,
    mgmt_raw, total_raw（頁面原始格文字，供稽核）,
    status(match / conflict / pending / error), note

口徑原則（v2，2026-11-22）：
- 列錨定解析：<th>經理費(%)</th> 後「同一列」緊跟的 <td>，禁止跨列跳抓
  （v1 用 DOTALL 寬鬆匹配，當格值為空時會誤抓下一列的殖利率/報酬率）。
- 格值為空字串或「—」→ None（MoneyDJ 該欄無資料），不得推補。
- total < mgmt 視為 MoneyDJ 內部矛盾 → status=error，進人工複核，不得寫入。
- MoneyDJ 僅提供「經理費」與「總管理費用」；保管費為推算值（總-經理，含手續費/稅/其他），
  屬混合口徑，不得當作官方保管費寫入 custody_fee。
- 不覆寫 stocks.json。只輸出對照 CSV 供人工複核。
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STOCKS_JSON = os.path.join(ROOT, "data", "stocks.json")
OUT_CSV = os.path.join(ROOT, "data", "etf-fees.csv")

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
BASE_URL = "https://www.moneydj.com/ETF/X/Basic/Basic0004.xdjhtm?etfid={sym}.TW"
INTERVAL = 0.35  # 禮貌間隔（秒）

# 列錨定：th 後同一列緊跟 td，擷取 td 內完整原文
RE_MGMT = re.compile(r"<th[^>]*>\s*經理費\(%\)\s*</th>\s*<td[^>]*>(.*?)</td>", re.DOTALL)
RE_TOTAL = re.compile(r"<th[^>]*>\s*總管理費用\(%\)\s*</th>\s*<td[^>]*>(.*?)</td>", re.DOTALL)
RE_NUM = re.compile(r"^([\d.]+)")
RE_OTHER = re.compile(r"含\s*([\d.]+)\s*非管理費用")


def parse_cell(raw_html):
    """td 原文 → (值, 非管理費用, 清洗後文字)。空格/無數字 → (None, None, 文字)。"""
    text = re.sub(r"<[^>]+>", "", raw_html or "").strip()
    if text in ("", "—", "－", "-"):
        return None, None, text
    m = RE_NUM.match(text)
    val = float(m.group(1)) if m else None
    m2 = RE_OTHER.search(text)
    other = float(m2.group(1)) if m2 else None
    return val, other, text


def fetch_moneydj(sym):
    """抓取 MoneyDJ Basic0004。
    回傳 (mgmt, total, other, err, mgmt_raw, total_raw)。"""
    url = BASE_URL.format(sym=sym)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as f:
            html = f.read().decode("utf-8", "ignore")
    except Exception as e:
        return None, None, None, f"ERROR:{type(e).__name__}:{e}", "", ""

    m1 = RE_MGMT.search(html)
    mgmt, _, mgmt_raw = parse_cell(m1.group(1)) if m1 else (None, None, "TH_NOT_FOUND")
    m2 = RE_TOTAL.search(html)
    total, other, total_raw = parse_cell(m2.group(1)) if m2 else (None, None, "TH_NOT_FOUND")

    # 若格內未標非管理費用且兩值俱在，以 total-mgmt 推算（僅供參考，非官方保管費）
    if other is None and total is not None and mgmt is not None:
        other = round(total - mgmt, 6)

    return mgmt, total, other, None, mgmt_raw, total_raw


def main():
    """2026-12-05 費率集中管理工程改版：本腳本改為「稽核報表產生器」。

    - current_* 欄一律來自唯一權威 data/tw-etf-fees.json（契約/當期有效費率）
    - MoneyDJ 抓取（fetch_moneydj）降為 --with-moneydj 選用的調查線索，
      只寫 moneydj_* 欄與 note，永不覆寫 current_*（不得以第三方覆蓋官方費率）
    """
    parser = argparse.ArgumentParser(description="ETF 費率稽核報表（權威來源：data/tw-etf-fees.json）")
    parser.add_argument("--out", default=OUT_CSV, help="output CSV 路徑")
    parser.add_argument("--fees-json", default=None, help="tw-etf-fees.json 路徑（預設 data/tw-etf-fees.json）")
    parser.add_argument("--with-moneydj", action="store_true",
                        help="額外抓 MoneyDJ 作調查線索（僅寫 moneydj_* 欄，不影響 current_*）")
    parser.add_argument("--limit", type=int, default=0, help="限制筆數（0=全部，測試用）")
    args = parser.parse_args()

    fees_path = args.fees_json or os.path.join(ROOT, "data", "tw-etf-fees.json")
    if not os.path.exists(fees_path):
        raise SystemExit(f"[fetch_etf_fees] 找不到權威費率檔：{fees_path}")
    with open(fees_path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    funds = doc.get("funds") or {}

    stocks = {}
    try:
        with open(STOCKS_JSON, "r", encoding="utf-8") as f:
            stocks = {r["sym"]: r for r in json.load(f).get("stocks", [])}
    except (OSError, ValueError):
        pass

    syms = sorted(funds)
    if args.limit > 0:
        syms = syms[:args.limit]
    print(f"[fetch_etf_fees] 權威費率檔 {fees_path}｜待產生報表: {len(syms)} 筆")

    rows = []
    stats = {"official_verified": 0, "official_partial": 0, "unverified": 0, "unknown": 0}
    for i, sym in enumerate(syms, 1):
        fund = funds[sym] or {}
        s = stocks.get(sym, {})
        mg, cu, eff = fund.get("management_fee") or {}, fund.get("custody_fee") or {}, fund.get("effective_fee") or {}
        cur_mgmt = eff.get("management_fee_pct")
        if cur_mgmt is None:
            cur_mgmt = mg.get("rate_pct")
        cur_cust = eff.get("custody_fee_pct")
        if cur_cust is None:
            cur_cust = cu.get("rate_pct")
        cur_total = eff.get("total_fee_pct")

        mg_stat, cu_stat = mg.get("verification_status"), cu.get("verification_status")
        if mg_stat == "verified" and cu_stat == "verified":
            status = "official_verified"
        elif mg_stat == "verified" or cu_stat == "verified":
            status = "official_partial"
        elif mg_stat == "unverified" or cu_stat == "unverified":
            status = "unverified"
        else:
            status = "unknown"
        stats[status] = stats.get(status, 0) + 1

        moneydj_mgmt = moneydj_total = other = mgmt_raw = total_raw = None
        note_parts = []
        if mg.get("notes"):
            note_parts.append(str(mg["notes"])[:160])
        if cu.get("notes") and cu.get("notes") != mg.get("notes"):
            note_parts.append("保管費：" + str(cu["notes"])[:160])
        if args.with_moneydj:
            try:
                mgmt, total, other, err, mgmt_raw, total_raw = fetch_moneydj(sym)
                moneydj_mgmt, moneydj_total = mgmt, total
                note_parts.append(f"MoneyDJ線索：mgmt={mgmt} total={total}" + (f"（{err}）" if err else ""))
            except Exception as ex:  # noqa: BLE001
                note_parts.append(f"MoneyDJ線索抓取失敗：{ex}")
            time.sleep(INTERVAL)

        rows.append({
            "sym": sym,
            "name": fund.get("name") or s.get("name"),
            "issuer": fund.get("issuer") or s.get("issuer"),
            "aum_100m": (fund.get("aum") or {}).get("net_assets_100m"),
            "current_mgmt": cur_mgmt,
            "current_cust": cur_cust,
            "current_total": cur_total,
            "moneydj_mgmt": moneydj_mgmt,
            "moneydj_total": moneydj_total,
            "moneydj_other_incl_custody": other,
            "mgmt_raw": mgmt_raw,
            "total_raw": total_raw,
            "status": status,
            "note": "；".join(note_parts),
        })
        if i % 50 == 0 or i == len(syms):
            print(f"  [{i}/{len(syms)}] ...done, stats={stats}")

    fieldnames = ["sym", "name", "issuer", "aum_100m", "current_mgmt", "current_cust",
                  "current_total", "moneydj_mgmt", "moneydj_total",
                  "moneydj_other_incl_custody", "mgmt_raw", "total_raw", "status", "note"]
    with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n[fetch_etf_fees] ✅ 輸出稽核報表 CSV: {args.out}（{len(rows)} 筆；權威來源 tw-etf-fees.json）")
    print(f"  驗證狀態統計: {stats}")


if __name__ == "__main__":
    main()

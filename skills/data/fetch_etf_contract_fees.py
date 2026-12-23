#!/usr/bin/env python3
"""更新 data/tw-etf-fees.json：台股 ETF 經理費、保管費的官方契約費率與當期有效費率。

來源（發行投信提供、交易所公布的商品規格）：
- 上市：證交所「ETF 商品資訊」 rwd/zh/ETF/productContent
- 上櫃：櫃買中心「ETF 商品資訊」 www/zh-tw/ETF/detail

規則：
- 級距文字由 etf_fee_parser 解析；解析不了、代號不符就不寫入，不猜測。
- 投信文件核實的規則（etf_fee_rules.FEE_RULES）優先於交易所頁面；兩者不同時列出警告供人工核對。
- 交易所頁面沒寫級距算法時，採 reference/etf-fee-tier-basis.json 依公開說明書登錄的算法；
  級距和登錄時不同就不採用。
- 每輪都依 etf-meta.json 的最新規模重算有效費率，並補上新上市的 ETF。
- 官方頁只查未核實，或核實超過 --max-age 天的項目；達到 --max-seconds 就停，下次接續。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data_rules import atomic_write_json  # noqa: E402
from etf_fee_parser import normalize, parse_fee  # noqa: E402
from etf_fee_rules import FEE_RULES, _calculate_rule_fee, fee_range  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data")
UA = {"User-Agent": "Mozilla/5.0 (mklab-stock fee check)"}
TWSE_API = "https://www.twse.com.tw/rwd/zh/ETF/productContent?id={sym}&response=json"
TWSE_PAGE = "https://www.twse.com.tw/zh/products/securities/etf/products/content.html?{sym}"
TPEX_API = "https://www.tpex.org.tw/www/zh-tw/ETF/detail"
TPEX_PAGE = "https://www.tpex.org.tw/zh-tw/product/etf/product/detail.html?type={type}&code={sym}"
EXCHANGE_PAGES = (TWSE_PAGE.split("{")[0], TPEX_PAGE.split("{")[0])
PARTS = (("management_fee", "管理費"), ("custody_fee", "保管費"))


def tpex_type(sym):
    return {"B": "bond", "C": "bond", "D": "active"}.get(sym[-1], "domestic")


def page_url(sym, market):
    return TPEX_PAGE.format(type=tpex_type(sym), sym=sym) if market == "TPEx" else TWSE_PAGE.format(sym=sym)


def fetch_product(sym, market, timeout=10):
    """抓一檔商品規格 → {欄位: 文字}；代號不符視為失敗。"""
    if market == "TPEx":
        body = urllib.parse.urlencode({"type": tpex_type(sym), "code": sym, "response": "json"}).encode()
        req = urllib.request.Request(TPEX_API, data=body, headers=UA)
    else:
        req = urllib.request.Request(TWSE_API.format(sym=sym), headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        table = json.loads(r.read().decode("utf-8"))["tables"][0]
    row = dict(zip(table["fields"], table["data"][0]))
    # 同一基金的兩種幣別共用一頁，代號欄會同時列出兩個代號
    if sym not in re.findall(r"\d{4,6}[A-Z]?", row.get("證券代號", "")):
        raise ValueError(f"官方頁代號不符：{row.get('證券代號')}")
    return row


def from_issuer(comp):
    """已用投信文件（非交易所商品頁）核實的項目。"""
    return comp.get("verification_status") == "verified" and not str(comp.get("source_url")).startswith(EXCHANGE_PAGES)


def sync_rules(fund, sym, today):
    """把 FEE_RULES 已核實的規則寫入 fund。"""
    rule = FEE_RULES.get(sym) or {}
    if not rule.get("fee_verified"):
        return
    for key, _ in PARTS:
        method, tiers = rule[f"{key}_method"], rule[f"{key}_tiers"]
        old = fund[key]
        if (old["method"], old["tiers"], old["source_url"]) != (method, tiers, rule["fee_source_url"]):
            fund[key] = {"method": method, "rate_pct": tiers[0]["rate_pct"] if method == "fixed" else None,
                         "tiers": tiers, "verification_status": "verified", "source_url": rule["fee_source_url"],
                         "source_date": None, "verified_at": today, "notes": rule["fee_source"]}


def apply_tier_basis(comp, basis):
    """公開說明書已確認級距算法、且級距與登錄時相同 → 補上算法。"""
    if (comp["method"] == "tier_basis_unstated" and basis
            and basis["tiers"] == [[t["max_aum_100m"], t["rate_pct"]] for t in comp["tiers"]]):
        comp["method"] = basis["method"]
        comp["notes"] += f"；級距算法依公開說明書：{basis['source_url']}"


def component(raw, sym, market, today):
    method, tiers = parse_fee(raw)
    source = "櫃買中心" if market == "TPEx" else "證交所"
    return {"method": method, "rate_pct": tiers[0]["rate_pct"] if method == "fixed" else None, "tiers": tiers,
            "verification_status": "verified", "source_url": page_url(sym, market), "source_date": None,
            "verified_at": today, "notes": f"{source} ETF 商品資訊（發行投信提供）；官方原文：{normalize(raw)}"}


def apply_product(fund, row, sym, market, today):
    """把官方費率寫入 fund；回傳需要人工核對的訊息。"""
    warnings = []
    for key, field in PARTS:
        try:
            new = component(row.get(field), sym, market, today)
        except ValueError as e:
            warnings.append(f"{sym} {field}：{e}")
            continue
        old = fund[key]
        if from_issuer(old):
            if old["tiers"] != new["tiers"]:
                warnings.append(f"{sym} {field}：投信文件 {old['tiers']} 與交易所 {new['tiers']} 不同，保留投信文件")
            else:
                old["verified_at"] = today
            continue
        fund[key] = new
    return warnings


def refresh_effective(fund, meta, today):
    """依最新規模重算有效費率；算法未寫明且規模超過第一級時只給範圍。"""
    aum = meta.get("net_assets_100m")
    fund["aum"] = {"net_assets_100m": aum, "as_of": today, "source": "etf-meta.json（交易所 ETF 篩選器）"}
    fund["fee_verified"] = all(fund[k]["verification_status"] == "verified" for k, _ in PARTS)
    if not fund["fee_verified"]:
        return
    pct, extra = {}, {}
    for key, _ in PARTS:
        comp = fund[key]
        pct[key] = _calculate_rule_fee(aum, comp["tiers"], comp["method"])
        if pct[key] is None and comp["method"] == "tier_basis_unstated" and fee_range(aum, comp["tiers"]):
            extra[f"{key}_range_pct"] = fee_range(aum, comp["tiers"])
    total = None if None in pct.values() else round(sum(pct.values()), 6)
    fund["effective_fee"] = {
        "as_of": today, "aum_100m": aum, "management_fee_pct": pct["management_fee"],
        "custody_fee_pct": pct["custody_fee"], "total_fee_pct": total,
        "computed_by": "fetch_etf_contract_fees.refresh_effective",
        "notes": ("官方未寫明級距是分段累進或整體適用，*_range_pct 為兩種算法的結果" if extra
                  else "依官方契約費率與最新規模計算"), **extra}


def new_fund(meta, today):
    blank = {"method": "unknown", "rate_pct": None, "tiers": [], "verification_status": "unknown",
             "source_url": None, "source_date": None, "verified_at": None, "notes": "尚未取得官方費率"}
    return {"name": meta["name"], "issuer": meta.get("issuer") or "待確認", "management_fee": dict(blank),
            "custody_fee": dict(blank), "aum": {}, "fee_verified": False,
            "effective_fee": {"as_of": today, "aum_100m": None, "management_fee_pct": None, "custody_fee_pct": None,
                              "total_fee_pct": None, "computed_by": None, "notes": "尚未取得官方費率"},
            "legacy": {"stocks_fee": {}}}


def is_due(fund, today, max_age):
    limit = (dt.date.fromisoformat(today) - dt.timedelta(days=max_age)).isoformat()
    return any(fund[k]["verification_status"] != "verified" or (fund[k]["verified_at"] or "") < limit
               for k, _ in PARTS)


def update(doc, metas, today, fetch=fetch_product, basis=None, max_age=30, max_seconds=240, pause=1.2):
    funds, warnings, checked = doc["funds"], [], 0
    metas = {m["sym"]: m for m in metas if m.get("sym")}
    for sym, meta in metas.items():
        sync_rules(funds.setdefault(sym, new_fund(meta, today)), sym, today)
    started = time.monotonic()
    # 還沒核實的先查，再查最久沒核對的
    due = sorted((s for s in metas if is_due(funds[s], today, max_age)),
                 key=lambda s: (funds[s]["fee_verified"], funds[s]["management_fee"]["verified_at"] or ""))
    for sym in due:
        if time.monotonic() - started > max_seconds:
            warnings.append(f"達到時間上限，尚有 {len(due) - checked} 檔留待下次")
            break
        checked += 1
        try:
            row = fetch(sym, metas[sym].get("market"))
        except Exception as e:  # noqa: BLE001 單檔失敗不影響其他檔，保留既有值
            warnings.append(f"{sym} 官方頁讀取失敗：{type(e).__name__} {e}")
        else:
            warnings += apply_product(funds[sym], row, sym, metas[sym].get("market"), today)
        time.sleep(pause)
    for sym, meta in metas.items():
        for key, _ in PARTS:
            apply_tier_basis(funds[sym][key], ((basis or {}).get(sym) or {}).get(key))
        refresh_effective(funds[sym], meta, today)
    doc["funds"] = dict(sorted(funds.items()))
    doc["updated_at"] = today
    return checked, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-age", type=int, default=30, help="核實超過幾天就重新核對")
    ap.add_argument("--max-seconds", type=int, default=240)
    args = ap.parse_args()
    path = os.path.join(DATA, "tw-etf-fees.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    with open(os.path.join(DATA, "etf-meta.json"), encoding="utf-8") as f:
        metas = json.load(f)["etfs"]
    with open(os.path.join(DATA, "reference", "etf-fee-tier-basis.json"), encoding="utf-8") as f:
        basis = json.load(f)["funds"]
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).date().isoformat()
    checked, warnings = update(doc, metas, today, basis=basis, max_age=args.max_age, max_seconds=args.max_seconds)
    atomic_write_json(path, doc)
    for w in warnings:
        print(f"::warning::[etf-fees] {w}")
    current = [doc["funds"][m["sym"]] for m in metas]
    print(f"[etf-fees] 本輪核對 {checked} 檔；兩項費率均已核實 {sum(f['fee_verified'] for f in current)}/{len(current)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

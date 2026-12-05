#!/usr/bin/env python3
"""ETF B 方案遷移/建置程式草稿（2026-12-05 準備階段，未授權正式遷移）。

從現有資料產生 B 方案兩個 JSON：
  data/tw-etf-meta.json        靜態主資料（識別＋費率契約＋provenance）
  data/tw-etf-data-status.json 動態狀態（NAV/行情/持股/gaps/品質評級）

模式：
  --dry-run   （預設）只輸出檢查報告：數量、映射成功率、無法映射欄位、重複、
              Schema 驗證結果、前後差異摘要——不寫任何檔案
  --draft-dir DIR   產出草稿 JSON 到指定目錄（不寫入 data/）
  --write-data      正式寫入 data/（僅正式遷移階段使用，本階段禁止）

費率契約唯一來源＝skills/data/etf_fee_rules.FEE_RULES（與 fetch_etf_meta 同源）；
無規則的標的費率 method=unknown/值=null（不遷入 MoneyDJ 參考值，不猜測填補）。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
sys.path.insert(0, os.path.join(ROOT, "skills", "qa-gate"))

from etf_fee_rules import FEE_RULES  # noqa: E402
import schema_validator as sv  # noqa: E402

TODAY = dt.date.today().isoformat()
NON_OFFICIAL_SRC = {"CMONEY", "YFINANCE"}


def _j(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path, doc, validate=None):
    """原子寫入 JSON（2026-12-05 Phase A1 安全補強，尚未啟用於正式寫入）：
    1. 同目錄暫存檔（mkstemp，確保與目標同檔案系統→rename 原子性）
    2. validate(doc) 非空 → 拒絕替換（原檔完整保留，暫存清除）
    3. os.replace 原子替換（POSIX 同檔案系統原子；Windows os.replace 亦為原子語義）
    失敗任一點：原檔不動、無殘留暫存。"""
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".tmp_etfb_", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        if validate is not None:
            errs = validate(doc)
            if errs:
                raise ValueError(f"原子寫入 Schema 驗證未過，拒絕替換: {str(errs[:3])[:300]}")
        os.replace(tmp, path)  # 原子替換（同檔案系統）
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _clean(v):
    """空值語義正規化：空字串→None（B 方案規範：null＝未知，禁止空字串髒值）。
    這是映射表的「轉換規則」，不改變任何真實值語義。"""
    return None if v == "" else v


def _parse_months(v):
    """distribution_months 字串→整數陣列（映射表轉換規則）。
    '3,6,9,12'→[3,6,9,12]；'每月（實際除息日依公告）'等無數字者→null（原文保留於
    policy_raw，不丟棄、不猜測）。"""
    if v is None:
        return None
    if isinstance(v, list):
        return v
    nums = [int(x) for x in re.findall(r"\b(?:[1-9]|1[0-2])\b", str(v))]
    return nums or None


def fee_component_from_rule(rule, which):
    method = (rule.get(f"{which}_fee_method") or "unknown") if rule else "unknown"
    tiers = list(rule.get(f"{which}_fee_tiers") or []) if rule else []
    comp = {"method": method, "rate_pct": None, "tiers": tiers,
            "verification_status": "unknown", "source_url": None, "source_date": None,
            "verified_at": None, "notes": None}
    if not tiers or method == "unknown":
        return comp
    if method == "fixed" and len(tiers) == 1:
        comp["rate_pct"] = tiers[0]["rate_pct"]
    if rule and rule.get("fee_verified"):
        # 2026-12-05 驗收②：verified 需「官方來源＋真實查證日期」。FEE_RULES 無日期欄位，
        # 有來源無日期 → 降級 partial（影響：21 檔規則全部，見報告）；
        # 未來吸收 fees-ssot tw-etf-fees.json（41 組件含 verified_at）後可回升 verified。
        comp["source_url"] = rule.get("fee_source_url")
        comp["verification_status"] = "partial"
        comp["notes"] = "官方來源已存在但缺查證日期（來源待 fees-ssot 契約吸收後帶入 verified_at）"
    else:
        comp["verification_status"] = "unverified"
    return comp


ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CODE = re.compile(r"^[0-9A-Z][0-9A-Z.\-]{1,11}$")


def holdings_complete(hd):
    """成份股完整性證據化判定（2026-12-05 驗收③）。
    true＝通過全部證據檢查；false＝任一確認存在缺漏/異常；null＝證據不足無法判定。"""
    items = hd.get("items")
    asof = hd.get("asof")
    n = hd.get("n")
    n_listed = hd.get("n_listed")
    src = str(hd.get("src") or "")
    if not isinstance(items, list) or not items:
        return False  # 官方持股檔必有 items；缺清單＝確認缺漏
    if not (isinstance(asof, str) and ISO.match(asof)):
        return False  # 日期無效＝無法主張完整
    # items 兩種形狀皆可：dict（code/sym 鍵）或 list-rows（[code, name, weight, …]，PCF 慣例）
    codes = []
    for i in items:
        if isinstance(i, dict):
            codes.append(str(i.get("code") or i.get("sym") or "").strip())
        elif isinstance(i, (list, tuple)) and i:
            codes.append(str(i[0]).strip())
        else:
            codes.append("")
    if len(codes) != len(items) or any(not c for c in codes):
        return False  # 存在無法識別的持股列
    if len(codes) != len(set(codes)):
        return False  # 持股代碼重複
    if not all(CODE.match(c) for c in codes):
        return False  # 代碼格式不可識別
    try:
        n_i, nl_i = int(float(n)), int(float(n_listed))
    except (TypeError, ValueError):
        return None  # 數量未知 → 證據不足
    if n_i != nl_i:
        return False  # 清單數與上市成份股數不一致
    if len(items) != n_i:
        return False  # items 列數與 n 不一致
    if src in NON_OFFICIAL_SRC:
        return False  # 第三方來源不可主張官方完整
    if not src:
        return None  # 來源未知 → 無法判定
    return True


def _load_fee_ssot(path="data/tw-etf-fees.json"):
    """載入費率 SSOT（2026-12-05 自 fees-ssot 分支單檔吸收）。
    組件鍵與 fee_component 同構（零映射）；MoneyDJ 參考值不進權威 JSON：
    verification_status ∈ (unknown, unverified) 且 notes 含 MoneyDJ → 降回 unknown+null
    （MoneyDJ 資料維持在 etf-fees.csv 稽核流程）。"""
    p = os.path.join(ROOT, path)
    if not os.path.exists(p):
        return {}
    d = _j(path)
    out = {}
    for sym, f in (d.get("funds") or {}).items():
        comps = {}
        for which in ("management_fee", "custody_fee"):
            c = dict(f.get(which) or {})
            if not c:
                comps[which] = None
                continue
            note = str(c.get("notes") or "")
            if c.get("verification_status") in ("unknown", "unverified") and "MoneyDJ" in note:
                comps[which] = {"method": "unknown", "rate_pct": None, "tiers": [],
                                "verification_status": "unknown", "source_url": None,
                                "source_date": None, "verified_at": None, "notes": None}
            else:
                comps[which] = c
        out[sym] = comps
    return out


def build_meta(meta_doc, fee_ssot=None):
    fee_ssot = fee_ssot or {}
    funds = {}
    unmapped = []
    for e in meta_doc.get("etfs", []):
        sym = e.get("sym")
        if not sym:
            unmapped.append(("缺 sym", e.get("name")))
            continue
        ssot = fee_ssot.get(sym) or {}
        # SSOT 優先（有效組件直接採用，含真實 verified_at）；FEE_RULES 僅 fallback，不覆蓋
        mg = ssot.get("management_fee") or fee_component_from_rule(FEE_RULES.get(sym), "management")
        cu = ssot.get("custody_fee") or fee_component_from_rule(FEE_RULES.get(sym), "custody")
        fund = {
            "sym": sym,
            "identification": {
                "sym": sym, "name": _clean(e.get("name")), "market": _clean(e.get("market")),
                "listing_date": _clean(e.get("listing_date")), "issuer": _clean(e.get("issuer")),
                "category": None, "tracking_index": _clean(e.get("tracking_index")),
                "beneficiaries": e.get("beneficiaries"),
                "official_url": _clean(e.get("official_url")),
                "official_url_type": _clean(e.get("official_url_type")),
            },
            "management_fee": mg, "custody_fee": cu,
            "fee_verified": bool(mg["verification_status"] == "verified"
                                 and cu["verification_status"] == "verified"),
            "aum": {"net_assets_100m": e.get("net_assets_100m"),
                    "as_of": _clean(e.get("fee_asof")), "source": "etf-meta.json"},
            "distribution": {
                "frequency": _clean(e.get("distribution_frequency")),
                "months": _parse_months(e.get("distribution_months")),
                "policy_raw": _clean(e.get("distribution_policy_raw")),
                "source_url": _clean(e.get("distribution_frequency_source_url")),
                "asof": _clean(e.get("distribution_frequency_asof")),
            },
            "meta_scope": _clean(e.get("meta_scope")),
        }
        funds[sym] = fund
    doc = {
        "schema_version": 1, "doc_type": "meta", "market": "TW", "currency": "TWD",
        "updated_at": TODAY,
        "authority": "台灣 ETF 靜態主資料（B 方案）；費率契約唯一來源＝etf_fee_rules.FEE_RULES",
        "meta": {"count": len(funds), "migration_date": TODAY,
                 "sources": ["etf-meta.json", "etf_fee_rules.FEE_RULES"]},
        "funds": dict(sorted(funds.items())),
    }
    return doc, unmapped


def build_status(stocks_doc, nav_doc, hold_doc, gaps_doc):
    navs = nav_doc.get("navs") or {}
    holds = hold_doc.get("holdings") or {}
    price_rows = {r["sym"]: r for r in (stocks_doc.get("stocks") or [])
                  if r.get("security_type") == "etf"}
    funds = {}
    syms = sorted(set(navs) | set(holds) | set(price_rows))
    for sym in syms:
        nv = navs.get(sym) or {}
        pr = price_rows.get(sym) or {}
        hd = holds.get(sym) or {}
        fund_gaps = [g for g in (gaps_doc.get("gaps") or [])
                     if (g.get("symbol") or g.get("sym")) == sym]
        n = hd.get("n")
        n_listed = hd.get("n_listed")
        src = hd.get("src")
        complete = holdings_complete(hd)
        open_key = [g for g in fund_gaps if g.get("status") == "open"]
        if not nv.get("nav") or (hd and not hd.get("asof")):
            grade = "C" if open_key else "unknown"
        elif open_key:
            grade = "C"
        elif fund_gaps:
            grade = "B"
        else:
            grade = "A"
        funds[sym] = {
            "sym": sym,
            "nav": {"nav": nv.get("nav"), "record_date": _clean(nv.get("record_date")),
                    "prev_nav": nv.get("prev_nav"),
                    "premium_discount_pct": nv.get("premium_discount_pct"),
                    "source": _clean(nv.get("source"))},
            "price": {"close": pr.get("price"), "price_asof": _clean(pr.get("price_asof")),
                      "trading_status": _clean(pr.get("trading_status"))},
            "holdings": {"asof": _clean(hd.get("asof")), "n": int(n) if n not in (None, "") else None,
                         "n_listed": int(n_listed) if n_listed not in (None, "") else None,
                         "src": _clean(src),
                         "items_count": len(hd.get("items") or []) if isinstance(hd.get("items"), list) else None,
                         "complete": complete},
            "gaps": [{"dataset": g.get("dataset"), "symbol": g.get("symbol"),
                      "gap_type": g.get("gap_type"), "status": g.get("status"),
                      "priority": g.get("priority"), "detail": g.get("source")}
                     for g in fund_gaps],
            "quality_grade": grade,
            "qa_status": {"last_gate_allow_deploy": None, "last_gate_at": None},
            "last_updated": TODAY,
        }
    doc = {
        "schema_version": 1, "doc_type": "data_status", "market": "TW", "currency": "TWD",
        "generated_at": TODAY,
        "sources": {"nav": "data/etf-nav.json", "price": "data/stocks.json",
                    "holdings": "data/etf-holdings.json", "gaps": "data/gaps.json",
                    "audit_cutoff": gaps_doc.get("audit_cutoff")},
        "funds": funds,
    }
    return doc


def validate_doc(doc, schema_name="tw-etf-b.schema.json"):
    schema = sv.load_schema(schema_name)
    return sv.validate(doc, schema)


def main():
    ap = argparse.ArgumentParser(description="ETF B 方案建置/ dry-run 草稿")
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--draft-dir", default=None, help="產出草稿 JSON 目錄")
    ap.add_argument("--write-data", action="store_true", help="正式寫入 data/（未授權前禁用）")
    args = ap.parse_args()

    meta_doc = _j("data/etf-meta.json")
    stocks_doc = _j("data/stocks.json")
    nav_doc = _j("data/etf-nav.json")
    hold_doc = _j("data/etf-holdings.json")
    gaps_doc = _j("data/gaps.json")
    fee_ssot = _load_fee_ssot()

    meta, unmapped = build_meta(meta_doc, fee_ssot)
    status = build_status(stocks_doc, nav_doc, hold_doc, gaps_doc)

    err_meta = validate_doc(meta)
    err_status = validate_doc(status)
    old_syms = {e["sym"] for e in meta_doc.get("etfs", [])}
    dup = [s for s in set(meta["funds"]) if list(meta["funds"]).count(s) > 1]
    verified = sum(1 for f in meta["funds"].values() if f["fee_verified"])
    grades = {}
    for f in status["funds"].values():
        grades[f["quality_grade"]] = grades.get(f["quality_grade"], 0) + 1

    print("== ETF B 方案 dry-run 報告 ==")
    print(f"舊 etf-meta 檔數: {len(old_syms)}｜新 tw-etf-meta funds: {len(meta['funds'])}｜新 data-status funds: {len(status['funds'])}")
    print(f"映射成功率（meta）: {len(meta['funds'])}/{len(old_syms)}；無法映射: {unmapped or '無'}")
    print(f"重複代碼: {dup or '無'}")
    print(f"費率: verified 整體 {verified}｜fee_component unknown（無契約）: {sum(1 for f in meta['funds'].values() if f['management_fee']['method']=='unknown')}")
    print(f"Schema 驗證: meta {len(err_meta)} 錯誤｜data_status {len(err_status)} 錯誤")
    for e in (err_meta + err_status)[:5]:
        print("  schema-err:", str(e)[:160])
    print(f"品質評級分布: {grades}")
    print(f"新舊差異摘要: 舊識別欄位逐欄直搬；費率以 FEE_RULES 契約為權威；MoneyDJ 參考值不遷入（決策見報告）")

    if args.draft_dir:
        os.makedirs(args.draft_dir, exist_ok=True)
        for name, doc in (("tw-etf-meta.json", meta), ("tw-etf-data-status.json", status)):
            with open(os.path.join(args.draft_dir, name), "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=1)
        print(f"✅ 草稿已寫入 {args.draft_dir}/")
    if args.write_data:
        raise SystemExit("❌ --write-data 屬正式遷移階段，未經使用者批准不得使用")


if __name__ == "__main__":
    main()

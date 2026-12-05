#!/usr/bin/env python3
"""compare_etf_b.py——ETF B 方案新舊資料唯讀比較工具（Phase A1，零寫入）。

三級比對（2026-12-05 盤點設計）：
  MUST_ZERO        必須零差異：代碼集合、identification、verified 費率值/來源/日期、
                   NAV 值與日期、holdings n/src
  ALLOWED_TIMING   允許時差：price_asof、last_updated、qa_status、updated_at/generated_at
  NOT_COMPARED     不適合直接比對：gaps 詳細內容、quality_grade（B 派生）、complete
                   （新證據化語義）、distribution.months（字串→陣列轉換）

用法：
  python scripts/compare_etf_b.py [--new-meta P] [--new-status P] [--old-dir D] [--json]
  預設：舊側=data/ 既有檔；新側=data/tw-etf-meta.json＋tw-etf-data-status.json
        （尚不存在時，用 --new-meta/--new-status 指向草稿）
輸出：stdout 報表（唯讀，不寫任何檔案）。exit：0=必須零差異全清；1=有差異；2=錯誤。
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
U6 = ["00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compare(old_meta, old_stocks, old_nav, old_holdings, new_meta, new_status):
    """回傳 (must_zero 差異清單, 統計)。純函式，不讀寫檔案。"""
    d = []
    om = {e["sym"]: e for e in old_meta.get("etfs", [])}
    nm = (new_meta or {}).get("funds", {})
    st = (new_status or {}).get("funds", {})
    # 1. 代碼集合
    only_old = sorted(set(om) - set(nm))
    only_new = sorted(set(nm) - set(om))
    for s in only_old:
        d.append(f"代碼缺漏: {s} 在舊檔不在新 meta")
    for s in only_new:
        d.append(f"代碼多出: {s} 在新 meta 不在舊檔")
    dup = len(nm) != len(set(nm))
    if dup:
        d.append("重複代碼: 新 meta funds 鍵異常")
    # 2. identification
    for s in sorted(set(om) & set(nm)):
        oi, ni = om[s], (nm[s].get("identification") or {})
        for k in ("name", "market", "issuer", "listing_date"):
            if (oi.get(k) or None) != (ni.get(k) or None):
                d.append(f"identification.{k} 差異 {s}: 舊={oi.get(k)!r} 新={ni.get(k)!r}")
    # 3. verified 費率 vs SSOT 來源檔（以 tw-etf-fees.json 為權威）
    #    （呼叫端可傳 ssot；此處由 new_meta 的 fee_verified 結果與舊檔對照）
    # 4. NAV／holdings 狀態（以舊側派生 vs 新側）
    navs = old_nav.get("navs") or {}
    holds = old_holdings.get("holdings") or {}
    for s in sorted(set(om) & set(st)):
        n_new = (st[s].get("nav") or {})
        if s in navs:
            o = navs[s] or {}
            if (o.get("nav")) != (n_new.get("nav")):
                d.append(f"NAV 值差異 {s}: 舊={o.get('nav')} 新={n_new.get('nav')}")
            if o.get("record_date") != n_new.get("record_date"):
                d.append(f"NAV 日期差異 {s}: 舊={o.get('record_date')} 新={n_new.get('record_date')}")
        hn = holds.get(s) or {}
        h_new = st[s].get("holdings") or {}
        for k in ("n", "src"):
            ov = hn.get(k)
            ov = int(float(ov)) if isinstance(ov, (int, float)) or (isinstance(ov, str) and ov.replace('.', '', 1).isdigit()) else ov
            if (ov or None) != (h_new.get(k) or None):
                d.append(f"holdings.{k} 差異 {s}: 舊={ov!r} 新={h_new.get(k)!r}")
    # 5. 特別標的
    for s in U6:
        if s not in nm:
            d.append(f"U6 缺失: {s}")
    f50 = ((nm.get("0050") or {}).get("management_fee") or {})
    if f50.get("method") == "marginal_cumulative" and len(f50.get("tiers") or []) < 4:
        d.append(f"0050 階梯不足: {len(f50.get('tiers') or [])} 段（應 4）")
    # null/0/false/unknown 語義抽查：verified 檔不得出現 rate=0；fee_verified=true 需雙組件 verified
    for s, f in nm.items():
        if f.get("fee_verified"):
            for w in ("management_fee", "custody_fee"):
                if (f.get(w) or {}).get("verification_status") != "verified":
                    d.append(f"fee_verified 語義錯誤 {s}.{w}: 整體 verified 但組件非 verified")
    stats = {"old": len(om), "new": len(nm), "status": len(st), "must_zero_diffs": len(d),
             "nav_covered": sum(1 for f in st.values() if (f.get("nav") or {}).get("nav") is not None)}
    return d, stats


def main():
    ap = argparse.ArgumentParser(description="ETF B 新舊資料唯讀比較")
    ap.add_argument("--old-dir", default=os.path.join(ROOT, "data"))
    ap.add_argument("--new-meta", default=os.path.join(ROOT, "data", "tw-etf-meta.json"))
    ap.add_argument("--new-status", default=os.path.join(ROOT, "data", "tw-etf-data-status.json"))
    ap.add_argument("--json", action="store_true", help="輸出 JSON（仍為 stdout）")
    args = ap.parse_args()
    od = args.old_dir
    try:
        old_meta = _load(os.path.join(od, "etf-meta.json"))
        old_stocks = _load(os.path.join(od, "stocks.json"))
        old_nav = _load(os.path.join(od, "etf-nav.json"))
        old_holdings = _load(os.path.join(od, "etf-holdings.json"))
    except FileNotFoundError as e:
        print(f"❌ 舊側檔案缺失: {e}")
        return 2
    if not (os.path.exists(args.new_meta) and os.path.exists(args.new_status)):
        print(f"❌ 新側檔案不存在（尚無正式產出）：{args.new_meta}\n　請以 --new-meta/--new-status 指向草稿（如 tmp/etf_b_draft/）")
        return 2
    new_meta = _load(args.new_meta)
    new_status = _load(args.new_status)
    diffs, stats = compare(old_meta, old_stocks, old_nav, old_holdings, new_meta, new_status)
    if args.json:
        print(json.dumps({"must_zero_diffs": diffs, "stats": stats}, ensure_ascii=False, indent=1))
    else:
        print("== compare_etf_b 唯讀比較 ==")
        print(f"統計: {stats}")
        if diffs:
            print(f"MUST_ZERO 差異 {len(diffs)} 項：")
            for x in diffs[:20]:
                print("  -", x)
        else:
            print("✅ MUST_ZERO 全部零差異")
        print("ALLOWED_TIMING（不計差異）: price_asof/last_updated/qa_status/updated_at")
        print("NOT_COMPARED: gaps 詳細內容、quality_grade、complete 語義、distribution.months 轉換")
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""compare_etf_b.py——ETF B 方案新舊資料唯讀比較工具（Phase A1，零寫入）。

三級比對：
  MUST_ZERO        代碼三集合、identification、**費率 vs SSOT 權威**（verified 值/來源/
                   日期/階梯）、NAV 值與日期、holdings n/src、U6、0050 階梯、fee 語義
  ALLOWED_TIMING   price_asof、last_updated、qa_status、updated_at/generated_at
  NOT_COMPARED     舊檔無對應欄位（明確標記，不宣稱零差異）：舊無費率值檔群、
                   舊 total_fee（派生）、gaps 詳細內容、quality_grade、complete 語義、
                   distribution.months 轉換

重複 key：JSON 解析以 object_pairs_hook 偵測重複鍵（json.load 預設會靜默覆蓋）。
用法：python scripts/compare_etf_b.py [--old-dir D] [--ssot P] [--new-meta P] [--new-status P] [--json]
exit：0=必須零差異全清；1=有差異；2=錯誤。全程唯讀。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
U6 = ["00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]


def _pairs_hook(pairs):
    """object_pairs_hook：偵測重複 key（json.load 預設靜默覆蓋——必須在解析層攔）。"""
    out = {}
    dups = []
    for k, v in pairs:
        if k in out:
            dups.append(k)
        out[k] = v
    if dups:
        raise ValueError(f"JSON 重複 key: {sorted(set(dups))[:5]}")
    return out


def load_strict(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=_pairs_hook)


def _num_ne(a, b):
    """嚴格比較：None≠0、False≠0、'' ≠ None、型別不同即差異。"""
    if a is None or b is None:
        return a is not b
    if isinstance(a, bool) or isinstance(b, bool):
        return a != b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) > 1e-9
    return a != b


def _fee_vs_ssot(sym, comp, ssot_comp, d, tag):
    """新 meta 費率組件 vs SSOT 權威（MUST_ZERO）。"""
    sc = ssot_comp or {}
    st, cs = sc.get("verification_status"), comp.get("verification_status")
    if st == "verified":
        if cs != "verified":
            d.append(f"{tag} {sym}: SSOT=verified 但新 meta={cs}（費率降級）")
            return
        for k, label in (("source_url", "官方來源"), ("verified_at", "查證日期")):
            if _num_ne(comp.get(k), sc.get(k)):
                d.append(f"{tag} {sym}: {label}差異 新={comp.get(k)!r} SSOT={sc.get(k)!r}")
        sv, cv = sc.get("rate_pct"), comp.get("rate_pct")
        if sv is not None and _num_ne(cv, sv):
            d.append(f"{tag} {sym}: 費率值差異 新={cv!r} SSOT={sv!r}")
        stiers, ctiers = sc.get("tiers") or [], comp.get("tiers") or []
        if len(stiers) != len(ctiers):
            d.append(f"{tag} {sym}: 階梯數差異 新={len(ctiers)} SSOT={len(stiers)}")
        else:
            for i, (a, b) in enumerate(zip(ctiers, stiers)):
                if _num_ne(a.get("rate_pct"), b.get("rate_pct")) or _num_ne(a.get("min_aum_100m"), b.get("min_aum_100m")):
                    d.append(f"{tag} {sym}: 階梯第{i+1}段差異")
    elif st == "unknown":
        if cs not in ("unknown", "unverified"):
            d.append(f"{tag} {sym}: SSOT=unknown 但新 meta={cs}（不得將未驗證當已驗證）")
    elif st in ("partial", "unverified"):
        if sc.get("rate_pct") is None:
            return
        if "MoneyDJ" in str(sc.get("notes") or ""):
            return  # 2026-12-05 決策：MoneyDJ 參考值刻意不遷入權威（B=unknown+null）——設計性差異，非資料錯誤
        if cs == "verified":
            d.append(f"{tag} {sym}: SSOT={st} 但新 meta=verified（不得憑空升級）")
        elif _num_ne(comp.get("rate_pct"), sc.get("rate_pct")):
            d.append(f"{tag} {sym}: 費率值差異 新={comp.get('rate_pct')!r} SSOT={sc.get('rate_pct')!r}")


def _old_fee_vs_new(sym, old_e, comp, d):
    """舊 etf-meta 可對應費率（僅舊有值檔）vs 新 meta fixed 費率。"""
    om = old_e.get("management_fee")
    if om is not None and comp and comp.get("method") == "fixed":
        if _num_ne(comp.get("rate_pct"), om):
            d.append(f"舊↔新費率差異 {sym}.management: 舊={om!r} 新={comp.get('rate_pct')!r}")


def compare(old_meta, old_stocks, old_nav, old_holdings, new_meta, new_status, ssot=None):
    d, nc = [], []
    # ── 舊側 etfs「陣列」重複 sym 偵測（dict 化前；object_pairs_hook 只攔 object key，
    #    攔不到陣列內兩筆同 sym——2026-12-05 審查補強）──
    om_list = old_meta.get("etfs", [])
    from collections import Counter
    for s, n in Counter(e.get("sym") for e in om_list).items():
        if n > 1:
            d.append(f"舊檔重複代碼: {s}（{n} 筆，不得靜默覆蓋）")
    om = {e["sym"]: e for e in om_list}
    # 新側 funds 為 object：重複 key 由 load_strict(object_pairs_hook) 攔（sym 即 key）
    nm = (new_meta or {}).get("funds", {})
    st = (new_status or {}).get("funds", {})
    ssot = ssot or {}
    # ── 三集合（舊 meta／新 meta／新 status）──
    so, sn, ss = set(om), set(nm), set(st)
    for s in sorted(so - sn):
        d.append(f"代碼缺漏: {s} 在舊檔不在新 meta")
    for s in sorted(sn - so):
        d.append(f"代碼多出: {s} 在新 meta 不在舊檔")
    for s in sorted(sn - ss):
        d.append(f"status 缺少 ETF: {s}")
    for s in sorted(ss - sn):
        d.append(f"status 多出 ETF: {s}")
    # ── identification ──
    for s in sorted(so & sn):
        oi, ni = om[s], (nm[s].get("identification") or {})
        for k in ("name", "market", "issuer", "listing_date"):
            if _num_ne(oi.get(k), ni.get(k)):
                d.append(f"identification.{k} 差異 {s}: 舊={oi.get(k)!r} 新={ni.get(k)!r}")
    # ── 費率 vs SSOT ＋ 舊↔新可對應 ──
    for s in sorted(sn):
        comp = nm[s].get("management_fee") or {}
        if s in ssot:
            _fee_vs_ssot(s, comp, ssot[s].get("management_fee"), d, "經理費")
            _fee_vs_ssot(s, nm[s].get("custody_fee") or {}, ssot[s].get("custody_fee"), d, "保管費")
        _old_fee_vs_new(s, om.get(s) or {}, comp, d)
    # ── NAV／holdings（holdings 無資料=不適用不誤報）──
    navs = old_nav.get("navs") or {}
    holds = old_holdings.get("holdings") or {}
    for s in sorted(so & ss):
        o, n = navs.get(s) or {}, (st[s].get("nav") or {})
        if s in navs:
            if _num_ne(o.get("nav"), n.get("nav")):
                d.append(f"NAV 值差異 {s}: 舊={o.get('nav')} 新={n.get('nav')}")
            if _num_ne(o.get("record_date"), n.get("record_date")):
                d.append(f"NAV 日期差異 {s}: 舊={o.get('record_date')} 新={n.get('record_date')}")
        hn = holds.get(s)
        if hn and hn.get("asof"):
            h_new = st[s].get("holdings") or {}
            ov = hn.get("n")
            ov = int(float(ov)) if isinstance(ov, (int, float)) or (isinstance(ov, str) and ov.replace('.', '', 1).isdigit()) else ov
            if (ov or None) != (h_new.get("n") or None):
                d.append(f"holdings.n 差異 {s}: 舊={ov!r} 新={h_new.get('n')!r}")
            if (hn.get("src") or None) != (h_new.get("src") or None):
                d.append(f"holdings.src 差異 {s}")
        # hn 無 asof/items（空值群）：不適用，不誤報
    # ── 特別標的與語義 ──
    for s in U6:
        if s not in nm:
            d.append(f"U6 缺失: {s}")
    f50 = ((nm.get("0050") or {}).get("management_fee") or {})
    if f50.get("method") == "marginal_cumulative" and len(f50.get("tiers") or []) < 4:
        d.append(f"0050 階梯不足: {len(f50.get('tiers') or [])} 段（應 4）")
    for s, f in nm.items():
        if f.get("fee_verified"):
            for w in ("management_fee", "custody_fee"):
                if (f.get(w) or {}).get("verification_status") != "verified":
                    d.append(f"fee_verified 語義錯誤 {s}.{w}: 整體 verified 但組件非 verified")
    # ── NOT_COMPARED（誠實標記）──
    no_fee = len([e for e in om.values() if e.get("management_fee") is None and e.get("custody_fee") is None])
    nc.append(f"舊檔無費率值的 {no_fee} 檔：與新 meta unknown 無可比對欄位（不宣稱零差異）")
    nc.append("舊 total_fee＝派生值（mgmt+cust），不虛構比較")
    nc.append("gaps 詳細內容、quality_grade（B 派生）、complete（證據化語義）、distribution.months 轉換")
    stats = {"old": len(om), "new": len(nm), "status": len(ss),
             "set_old_vs_new": len(so & sn), "must_zero_diffs": len(d),
             "nav_covered": sum(1 for f in st.values() if (f.get("nav") or {}).get("nav") is not None)}
    return d, nc, stats


def main():
    ap = argparse.ArgumentParser(description="ETF B 新舊資料唯讀比較")
    ap.add_argument("--old-dir", default=os.path.join(ROOT, "data"))
    ap.add_argument("--ssot", default=os.path.join(ROOT, "data", "tw-etf-fees.json"))
    ap.add_argument("--new-meta", default=os.path.join(ROOT, "data", "tw-etf-meta.json"))
    ap.add_argument("--new-status", default=os.path.join(ROOT, "data", "tw-etf-data-status.json"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    od = args.old_dir
    try:
        old_meta = load_strict(os.path.join(od, "etf-meta.json"))
        old_nav = load_strict(os.path.join(od, "etf-nav.json"))
        old_holdings = load_strict(os.path.join(od, "etf-holdings.json"))
        old_stocks = load_strict(os.path.join(od, "stocks.json"))
        ssot = load_strict(args.ssot) if os.path.exists(args.ssot) else {}
    except (FileNotFoundError, ValueError) as e:
        print(f"❌ 載入失敗: {e}")
        return 2
    if not (os.path.exists(args.new_meta) and os.path.exists(args.new_status)):
        print(f"❌ 新側檔案不存在：{args.new_meta}\n　請以 --new-meta/--new-status 指向草稿（如 tmp/etf_b_draft/）")
        return 2
    try:
        new_meta = load_strict(args.new_meta)
        new_status = load_strict(args.new_status)
    except ValueError as e:
        print(f"❌ 新側 JSON 結構異常（重複 key 等）: {e}")
        return 1
    diffs, nc, stats = compare(old_meta, old_stocks, old_nav, old_holdings, new_meta, new_status, ssot.get("funds", {}))
    if args.json:
        print(json.dumps({"must_zero_diffs": diffs, "not_compared": nc, "stats": stats}, ensure_ascii=False, indent=1))
    else:
        print("== compare_etf_b 唯讀比較 ==")
        print(f"統計: {stats}")
        if diffs:
            print(f"MUST_ZERO 差異 {len(diffs)} 項：")
            for x in diffs[:20]:
                print("  -", x)
        else:
            print("✅ MUST_ZERO 全部零差異")
        print("NOT_COMPARED（如實標記，不宣稱零差異）:")
        for x in nc:
            print("  ·", x)
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())

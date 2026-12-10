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

費率權威來源＝data/tw-etf-fees.json（SSOT）；etf_fee_rules.FEE_RULES 僅作 fallback；
分類/官方/補充欄位依 sym 合併至 TW 靜態 metadata；無來源的欄位保留 null，
不將 MoneyDJ 參考值升格為權威、不猜測填補。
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


def _pairs_hook(pairs):
    """object_pairs_hook：每一層 JSON object 逐 key 檢查重複（Python json.load 預設
    靜默保留最後一個值——必須在解析層攔截）。發現重複立即拒絕。"""
    out = {}
    dups = []
    for k, v in pairs:
        if k in out:
            dups.append(k)
        out[k] = v
    if dups:
        raise ValueError(f"JSON 重複 key: {sorted(set(dups))[:5]}")
    return out


def _j(path):
    """嚴格 JSON 載入（Phase A2 DUP_KEY）：safe_publish 所有來源（etf-meta/stocks/
    etf-nav/etf-holdings/gaps/tw-etf-fees）皆經此路徑；錯誤訊息含檔案路徑。"""
    p = path if os.path.isabs(path) else os.path.join(ROOT, path)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=_pairs_hook)
    except ValueError as e:
        raise ValueError(f"{p}: {e}") from e


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=_pairs_hook)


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


def apply_verified_fallback(mg, cu, e):
    """Phase B：P0-4 人工驗證欄位 fallback（正式共用函式；測試直接呼叫本函式）。

    僅在組件現有 source_url 無有效值（None/非 https）時，從舊檔同代碼
    fee_verified_url 補（僅接受非空且 https://）；fee_verified_at 忠實映射（ISO 驗證）。
    不得覆蓋有效的規則來源（SSOT/FEE_RULES 優先序不變）；fee_source_url（規則來源）
    與 fee_verified_url（人工驗證）語義分離；verification_status 不因補值升級——
    升級條件待 fees-ssot 吸收（見 fee_component_from_rule 註解）。僅取本 sym 的 e，跨代碼不污染。
    """
    for comp in (mg, cu):
        if not (isinstance(comp.get("source_url"), str) and comp["source_url"].startswith("https://")):
            vurl = e.get("fee_verified_url")
            if isinstance(vurl, str) and vurl.startswith("https://"):
                comp["source_url"] = vurl
        if comp.get("verified_at") is None:
            vat = e.get("fee_verified_at")
            if isinstance(vat, str) and ISO.match(vat):
                comp["verified_at"] = vat
    return mg, cu


def build_meta(meta_doc, fee_ssot=None, classified_doc=None, official_doc=None, supplement_doc=None):
    """Build TW static metadata, enriching the canonical meta with classification,
    official reference fields and supplement provenance. Source files remain untouched
    during the compatibility period; their records are merged by symbol, never appended
    as a second ETF universe.
    """
    fee_ssot = fee_ssot or {}
    classified = {
        row.get("sym"): row for row in (classified_doc or {}).get("etfs", [])
        if row.get("sym")
    }
    official = (official_doc or {}).get("etfs") or {}
    supplement = {
        row.get("sym"): row for row in (supplement_doc or {}).get("etfs", [])
        if row.get("sym")
    }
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
        apply_verified_fallback(mg, cu, e)
        class_row = classified.get(sym)
        official_row = official.get(sym)
        supplement_row = supplement.get(sym)
        classification = None
        if class_row:
            classification = {
                "categories": list(class_row.get("categories") or []),
                "category_reasons": dict(class_row.get("category_reasons") or {}),
                "pay_frequency": _clean(class_row.get("pay_frequency")),
            }
        official_fields = (
            "fund_type", "full_name", "tracking_index", "listing_date",
            "establish_date", "manager", "custodian", "units_issued",
        )
        official_data = ({k: _clean(official_row.get(k)) for k in official_fields}
                         if official_row else None)
        supplement_fields = ("listing_date", "source", "product_type", "asset_class", "source_url")
        supplement_data = ({k: _clean(supplement_row.get(k)) for k in supplement_fields}
                           if supplement_row else None)
        fund = {
            "sym": sym,
            "classification": classification,
            "official": official_data,
            "supplement": supplement_data,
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
        # 遷移留痕（legacy）：P0-4 人工驗證欄位原值存查（fee_verified_source 無 fee_component 對應欄位；
        # legacy 定義=「舊欄位原值，僅稽核用，不得作為權威」——語義相符，零 Schema 修改）
        legacy_trace = {k: e[k] for k in ("fee_verified_url", "fee_verified_at", "fee_verified_source")
                        if e.get(k)}
        if legacy_trace:
            fund["legacy"] = legacy_trace
        funds[sym] = fund
    doc = {
        "schema_version": 1, "doc_type": "meta", "market": "TW", "currency": "TWD",
        "updated_at": TODAY,
        "authority": "台灣 ETF 靜態主資料（B 方案）；費率權威來源＝tw-etf-fees.json，FEE_RULES 僅 fallback",
        "meta": {"count": len(funds), "migration_date": TODAY,
                 "sources": ["etf-meta.json", "tw-etf-fees.json", "etf_fee_rules.FEE_RULES",
                            "etf-classified.json", "etf-official.json", "etf-supplement.json"]},
        "funds": dict(sorted(funds.items())),
    }
    return doc, unmapped


def build_status(stocks_doc, nav_doc, hold_doc, gaps_doc, meta_doc=None):
    navs = nav_doc.get("navs") or {}
    holds = hold_doc.get("holdings") or {}
    price_rows = {r["sym"]: r for r in (stocks_doc.get("stocks") or [])
                  if r.get("security_type") == "etf"}
    # ETF metadata 是靜態母體 SSOT；新代號可能早於首筆 NAV／持股／行情出現。
    # 仍為每檔建立 null 狀態列，避免 status 集合少於 meta 而阻擋整批 safe_publish。
    # meta.funds 是 status.funds 唯一母體；母體外來源只保留診斷，不得污染正式集合。
    meta_syms = {e.get("sym") for e in (meta_doc or {}).get("etfs", []) if e.get("sym")}
    orphan_nav_syms = sorted((set(navs) | set(holds) | set(price_rows)) - meta_syms)
    funds = {}
    syms = sorted(meta_syms)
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
        "orphan_sources": {"description": "母體外（meta 無）但 NAV/持股/行情已存在的代號——"
                           "可追蹤診斷：新 ETF 須先經官方確認進 meta.funds 才進正式 status",
                           "syms": orphan_nav_syms},
        "funds": funds,
    }
    return doc


def validate_doc(doc, schema_name="tw-etf-b.schema.json"):
    schema = sv.load_schema(schema_name)
    errs = sv.validate(doc, schema)
    # oneOf 失敗時補列各分支內部錯誤；不放寬 Schema、不改變驗證結果。
    # 讓 Actions 能指出實際不符合的欄位，而不是只回報「命中 0 個分支」。
    if errs and any("oneOf" in str(e) for e in errs):
        details = []
        for i, branch in enumerate(schema.get("oneOf", []), start=1):
            branch_errs = sv.validate(doc, branch, root=schema)
            if branch_errs:
                details.append(
                    f"oneOf branch {i}: " +
                    "; ".join(str(e) for e in branch_errs[:8])
                )
        if details:
            errs = list(errs) + details
    return errs


U6 = ["00635U", "00642U", "00682U", "00693U", "00738U", "00763U"]


def qa_contract_failures(meta, status, old_meta, old_nav, old_h, ssot_funds):
    """12 項 QA Contracts（Phase A2，條件式登記期：寫入閘門內運行）。"""
    f = []
    funds = meta.get("funds") or {}
    sf = status.get("funds") or {}
    # TW_B_SET_CONSISTENCY：meta/status 與本輪官方 ETF 母體集合一致（動態）
    om_syms = {e.get("sym") for e in old_meta.get("etfs", [])}
    if set(funds) != om_syms:
        f.append(f"TW_B_SET_CONSISTENCY: meta 集合 {len(funds)}≠舊 {len(om_syms)}")
    if set(sf) != set(funds):
        f.append("TW_B_SET_CONSISTENCY: status 集合與 meta 不一致")
    # TW_B_U6_PRESENT
    miss = [s for s in U6 if s not in funds]
    if miss:
        f.append(f"TW_B_U6_PRESENT: 缺 {miss}")
    # TW_B_0050_TIERS
    t = ((funds.get("0050") or {}).get("management_fee") or {}).get("tiers") or []
    if funds.get("0050") and len(t) < 4:
        f.append(f"TW_B_0050_TIERS: 0050 階梯僅 {len(t)} 段")
    # TW_B_FEE_EVIDENCE（schema if/then 等價）：verified⟹https 來源+非 null 日期+tiers
    for s, fd in funds.items():
        for w in ("management_fee", "custody_fee"):
            c = fd.get(w) or {}
            if c.get("verification_status") == "verified":
                if not (str(c.get("source_url") or "").startswith("https://")
                        and c.get("verified_at") and c.get("tiers")):
                    f.append(f"TW_B_FEE_EVIDENCE: {s}.{w} verified 證據不全")
    # TW_B_FEE_SEMANTICS：fee_verified⟺雙組件 verified
    for s, fd in funds.items():
        both = all((fd.get(w) or {}).get("verification_status") == "verified"
                   for w in ("management_fee", "custody_fee"))
        if bool(fd.get("fee_verified")) != both:
            f.append(f"TW_B_FEE_SEMANTICS: {s} fee_verified 與組件狀態不一致")
    # TW_B_NO_ZERO_FILL：NAV/費率 0 不得出現（缺值=null）
    for s, fd in sf.items():
        nv = (fd.get("nav") or {}).get("nav")
        if nv == 0:
            f.append(f"TW_B_NO_ZERO_FILL: {s} NAV=0")
    for s, fd in funds.items():
        for w in ("management_fee", "custody_fee"):
            if (fd.get(w) or {}).get("rate_pct") == 0:
                f.append(f"TW_B_NO_ZERO_FILL: {s}.{w} rate_pct=0")
    # TW_B_HOLDINGS_NA：172 檔空值群不得被虛構成有資料/誤判 complete=true
    holds = old_h.get("holdings") or {}
    for s, fd in sf.items():
        oh = holds.get(s) or {}
        if not oh.get("asof"):
            h = fd.get("holdings") or {}
            if h.get("complete") is True or h.get("asof") is not None:
                f.append(f"TW_B_HOLDINGS_NA: {s} 舊 holdings 無日期卻被標記有資料")
    # TW_B_JSON_PARSE／TW_B_META_EXISTS／TW_B_STATUS_EXISTS／TW_B_DUP_KEY／TW_B_SCHEMA：
    #   由 safe_publish 流程（load_strict 解析層＋validate_doc＋原子寫後重讀）承擔
    return f


def _atomic_bytes(path, data):
    """原子還原 bytes（暫存檔+fsync+os.replace；不用普通 open('wb') 覆蓋正式檔）。"""
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".tmp_etfb_r_", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _restore_targets(snap):
    """還原兩份正式檔至發布前狀態（存在→原始 bytes+SHA+Schema 驗證；不存在→移除）。
    回復失敗→SystemExit 明確報錯（呼叫端 job 失敗→禁止後續 QA/Push）。"""
    import hashlib
    errs = []
    for p, old in snap.items():
        try:
            if old["exists"]:
                _atomic_bytes(p, old["bytes"])
                got = hashlib.sha256(open(p, "rb").read()).hexdigest()
                if got != old["sha"]:
                    errs.append(f"{os.path.basename(p)} SHA 還原不符")
                doc = json.load(open(p, encoding="utf-8"))
                se = validate_doc(doc)
                if se:
                    errs.append(f"{os.path.basename(p)} Schema 驗證失敗: {str(se[:1])[:120]}")
            else:
                if os.path.exists(p):
                    os.remove(p)
                if os.path.exists(p):
                    errs.append(f"{os.path.basename(p)} 移除失敗")
        except BaseException as e:  # noqa: BLE001
            errs.append(f"{os.path.basename(p)}: {type(e).__name__}: {e}")
    if errs:
        raise SystemExit(f"❌❌ safe_publish 回復程序失敗——禁止後續 QA/Push，請人工處理: {errs}")


def safe_publish(old_dir=None, ssot_path=None, out_dir=None):
    """八步安全發布（Phase A2）：草稿→Schema→契約→compare→MUST_ZERO=0→原子寫→
    寫後重驗。雙檔一致性：發布前快照（bytes+SHA+exists）；⑥發布失敗或⑦寫後重驗失敗
    →還原兩檔至原始狀態（含「原本不存在→不存在」）→還原後重驗 SHA/存在/Schema；
    還原失敗→明確報錯禁止 QA/Push。程序被強制終止時：Actions fail-closed（step 失敗
    →job 終止→push step 不執行；runner 工作目錄為一次性，本地半套不持久）——見報告。"""
    od = old_dir or os.path.join(ROOT, "data")
    out = out_dir or os.path.join(ROOT, "data")
    report = {"steps": [], "ok": False}
    # ①草稿（隔離）
    meta_doc = _j(os.path.join(od, "etf-meta.json"))
    stocks_doc = _j(os.path.join(od, "stocks.json"))
    nav_doc = _j(os.path.join(od, "etf-nav.json"))
    hold_doc = _j(os.path.join(od, "etf-holdings.json"))
    gaps_doc = _j(os.path.join(od, "gaps.json"))
    fee_ssot = _load_fee_ssot(ssot_path or "data/tw-etf-fees.json")
    classified_doc = _j(os.path.join(od, "etf-classified.json")) if os.path.exists(os.path.join(od, "etf-classified.json")) else {}
    official_doc = _j(os.path.join(od, "etf-official.json")) if os.path.exists(os.path.join(od, "etf-official.json")) else {}
    supplement_doc = _j(os.path.join(od, "etf-supplement.json")) if os.path.exists(os.path.join(od, "etf-supplement.json")) else {}
    meta, unmapped = build_meta(meta_doc, fee_ssot, classified_doc, official_doc, supplement_doc)
    status = build_status(stocks_doc, nav_doc, hold_doc, gaps_doc, meta_doc=meta_doc)
    report["steps"].append("①草稿完成")
    # ②Schema
    for n, doc in (("meta", meta), ("status", status)):
        errs = validate_doc(doc)
        if errs:
            raise SystemExit(f"❌ safe_publish ②Schema 驗證失敗（{n}）: {str(errs[:3])[:300]}")
    report["steps"].append("②Schema 0 錯")
    # ③QA Contracts
    qa = qa_contract_failures(meta, status, meta_doc, nav_doc, hold_doc, fee_ssot)
    if qa:
        raise SystemExit(f"❌ safe_publish ③QA Contracts 失敗: {qa}")
    report["steps"].append("③QA Contracts 12 項通過")
    # ④⑤compare MUST_ZERO
    import compare_etf_b as cb
    diffs, nc, stats = cb.compare(meta_doc, stocks_doc, nav_doc, hold_doc, meta, status,
                                  ssot=fee_ssot)
    if diffs:
        raise SystemExit(f"❌ safe_publish ⑤compare MUST_ZERO≠0（{len(diffs)} 項）: {diffs[:3]}")
    report["steps"].append(f"④⑤compare MUST_ZERO=0（stats={stats}）")
    # ⑥原子寫（快照→第一檔→第二檔；任何失敗→還原兩檔至原始狀態）
    mp, sp = os.path.join(out, "tw-etf-meta.json"), os.path.join(out, "tw-etf-data-status.json")
    import hashlib
    snap = {}
    for p in (mp, sp):
        ex = os.path.exists(p)
        b = open(p, "rb").read() if ex else None
        snap[p] = {"exists": ex, "bytes": b,
                   "sha": hashlib.sha256(b).hexdigest() if ex else None}
    try:
        atomic_write_json(mp, meta, validate=validate_doc)
        atomic_write_json(sp, status, validate=validate_doc)
        report["steps"].append("⑥雙檔原子發布完成")
        # ⑦寫後重讀重驗（從磁碟；任何失敗→還原）
        m2 = _load(os.path.relpath(mp, ROOT))
        s2 = _load(os.path.relpath(sp, ROOT))
        for n, doc in (("meta", m2), ("status", s2)):
            errs = validate_doc(doc)
            if errs:
                raise ValueError(f"⑦寫後 Schema 驗證失敗（{n}）: {str(errs[:2])[:200]}")
        expected_syms = set(meta["funds"])
        if len(m2["funds"]) != len(expected_syms) or set(m2["funds"]) != expected_syms:
            raise ValueError(f"⑦寫後集合≠本輪官方母體（{len(m2['funds'])}/{len(expected_syms)}）")
        miss = [s for s in U6 if s not in m2["funds"]]
        if miss:
            raise ValueError(f"⑦寫後 U6 缺失: {miss}")
        if len(((m2["funds"]["0050"]).get("management_fee") or {}).get("tiers") or []) < 4:
            raise ValueError("⑦寫後 0050 階梯不足")
        vcount = sum(1 for f in m2["funds"].values() for w in ("management_fee", "custody_fee")
                     if f[w]["verification_status"] == "verified")
        expected_vcount = sum(1 for f in meta["funds"].values() for w in ("management_fee", "custody_fee")
                              if f[w]["verification_status"] == "verified")
        if vcount != expected_vcount:
            raise ValueError(f"⑦寫後 verified 組件 {vcount}≠草稿 {expected_vcount}")
        if m2 != meta or s2 != status:
            raise ValueError("⑦寫後內容與草稿不一致")
    except SystemExit:
        raise  # 回復程序失敗已在 _restore_targets 內報錯——最終狀態即失敗
    except BaseException as e:  # noqa: BLE001  # 發布失敗／寫後重驗失敗／程序例外→完整還原
        _restore_targets(snap)
        raise SystemExit(f"❌ safe_publish 失敗，兩檔已還原至發布前狀態（SHA/Schema 已驗）: {e}")
    report["steps"].append(f"⑦寫後重驗通過（Schema/{len(expected_syms)} 檔/U6/0050/verified={expected_vcount}/內容==草稿）")
    report["ok"] = True
    return report


def main():
    ap = argparse.ArgumentParser(description="ETF B 方案建置/ dry-run 草稿")
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--draft-dir", default=None, help="產出草稿 JSON 目錄")
    ap.add_argument("--write-data", action="store_true", help="正式寫入 data/（未授權前禁用）")
    ap.add_argument("--safe-write", action="store_true",
                    help="八步安全發布：草稿→Schema→契約→compare MUST_ZERO=0→原子寫→寫後重驗（Phase A2）")
    args = ap.parse_args()
    if args.safe_write:
        rep = safe_publish()
        print("== safe_publish 報告 ==")
        for s in rep["steps"]:
            print("  ✓", s)
        print("✅ 八步全部通過，正式兩檔已發布")
        return


    meta_doc = _j("data/etf-meta.json")
    stocks_doc = _j("data/stocks.json")
    nav_doc = _j("data/etf-nav.json")
    hold_doc = _j("data/etf-holdings.json")
    gaps_doc = _j("data/gaps.json")
    fee_ssot = _load_fee_ssot()
    classified_doc = _j("data/etf-classified.json")
    official_doc = _j("data/etf-official.json")
    supplement_doc = _j("data/etf-supplement.json")

    meta, unmapped = build_meta(meta_doc, fee_ssot, classified_doc, official_doc, supplement_doc)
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
    print(f"新舊差異摘要: 舊識別欄位逐欄直搬；費率以 tw-etf-fees.json SSOT 為權威、FEE_RULES fallback；分類/官方/補充資料按 sym 合併；MoneyDJ 不升格為權威")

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

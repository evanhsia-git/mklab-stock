#!/usr/bin/env python3
"""append_prices.py - Phase 3B-2A：data/prices（A 方案年度 JSON）每日行情增量更新。

定位：掛在既有 kline 產生器之後（build_kline.py / fetch_us_kline.py 更新 kline 檔），
把 kline 來源增量合併進 data/prices/{tw,us}/YYYY.json。只做本地檔案合併，不抓 API。

規則（Phase 3B-2A 任務書第三節 ＋ 最終複核 D1～D6 修復）：
1. 只重寫受影響的年度檔（.tmp → Schema 驗證 → os.replace，未受影響年度零觸碰）。
2. 新交易日只新增缺少的行情；相同 symbol/date 重複執行冪等（無變更不寫檔，SHA 不變）。
3. 歷史行情修正：kline 為準更新對應資料列，並寫入持久化 JSONL 稽核（D3，append-only：
   market/sym/date/欄位/新舊值/時間戳/來源檔；沿用 date_utils.ProvenanceLog，中斷後仍可追溯）。
4. 跨年度：新年度檔建立時一次掃全部來源 sym 的該年 rows；Manifest 同步新增 entry（D6，
   不產生 Unregistered、不重複建立、不刪除既有 entry）。
5. null 不補 0；不自行補造缺失行情；adj_close 等原有欄位保留（按來源欄數映射）。
6. 日期統一 YYYY-MM-DD（normalize_date fail-loud）。
7. 更新後重算受影響 entry 的 records/symbols/date_from/date_to/SHA/size，Manifest 整份原子寫入。
8. status 永遠維持 provisional（不得晉升 valid；QA 核准是未來的獨立流程）。
9. 來源失敗（檔缺失/壞 JSON/非法日期）→ 跳過該 sym 並記錄，絕不用空資料覆蓋既有年度檔。
10. Schema/驗證失敗 → 該年度檔不寫入（保留原檔），Manifest 不更新。
11. （D5）結果分級：complete（完整成功，exit 0）／partial（部分成功，exit 2）／
    failed（完全失敗，exit 3）——skipped>0、覆蓋率不足、Schema 失敗一律不得回報 complete；
    空來源／全部來源失敗 → failed（fail-closed）。
12. （D1）每次執行先對目標市場既有 Manifest entry 做磁碟一致性比對（records/symbols/
    dates/SHA/size），不一致時即使無新增也自動重算修復；entry 指向不存在的檔案 → 保留
    check_errors fail-closed，不刪除 entry。
13. （D4）來源數量健全性：以 stocks.json（TW）／us-stocks+us-etfs（US）為預期標的池，
    覆蓋率低於 COVERAGE_MIN → 部分失敗、低於 COVERAGE_CRITICAL → 完全失敗（不更新）；
    門檻集中定義於模組常數；缺失標的只降級，絕不當正常刪除。

用法：
  python3 skills/data/append_prices.py --market tw [--date YYYY-MM-DD] [--dry-run]
退出碼：0=完整成功（含無變更）；2=部分成功（有 skipped/覆蓋率不足）；3=完全失敗
"""
import argparse
import bisect
import glob
import json
import os
import sys
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(BASE, "skills", "data"))
from schema_validator import validate, load_schema, sha256_file, check_manifest  # noqa: E402
from date_utils import normalize_date, ProvenanceLog  # noqa: E402
import scope_rules  # noqa: E402

TW_COLS = ["date", "open", "high", "low", "close", "volume"]
US_COLS = ["date", "open", "high", "low", "close", "volume", "adj_close"]
PRICES = os.path.join(BASE, "data", "prices")
MANIFEST = os.path.join(BASE, "data", "manifest.json")
MANIFEST_ROOT = "data"  # check-manifest 的 root 語意（正式=data；測試 fixture 可改）

# ── D4：來源覆蓋率門檻（集中定義；覆蓋率 = 成功載入來源的 sym 數 / 預期標的池 sym 數）──
COVERAGE_MIN = 0.95       # 低於此 → partial（部分失敗，exit 2）
COVERAGE_CRITICAL = 0.50  # 低於此 → failed（完全失敗，exit 3；不得以殘缺來源更新）

# ── 稽核檔成長控制 ──
AUDIT_FILE_MAX_BYTES = 20 * 1024 * 1024  # US 月份檔達此大小即換下一檔（GitHub 單檔上限 100 MB）
ADJ_NOISE_REL = 1e-6   # adj_close 相對差低於此＝float32 捨入雜訊，不記錄
ADJ_RATIO_TOL = 1e-5   # 調整比例差在此以內視為同一次調整


def atomic_write(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def kline_to_row(cols, r):
    """kline rows → prices row（按來源欄數映射；5 欄列 volume=None；不足欄位補 None 不補 0）。"""
    row = [None] * len(cols)
    row[0] = normalize_date(r[0])  # 非法日期 fail-loud
    for i in range(1, len(cols)):
        if i < len(r):
            row[i] = r[i]
    return row


def source_dir(market):
    return os.path.join(BASE, "data", "kline") if market == "tw" else os.path.join(BASE, "data", "us", "kline")


def allowed_source_symbol(market, sym):
    """TW 僅接受站內範圍代碼；US 代碼沿用原本獨立母體。"""
    return market != "tw" or scope_rules.in_scope(sym)


def expected_syms(market):
    """D4：預期標的池（與覆蓋率稽核同一來源）。TW=stocks.json 全部 sym；
    US=us-stocks.json ∪ us-etfs.json（股票池與 ETF 清單聯集，分類不重複計數）。
    P1 修正：US 任一清單檔缺失、JSON 損壞、欄位不存在或清單為空 → 回 None
    （unavailable，使結果降級為部分失敗）——不得把不完整標的池當成 100% coverage，
    也不得把缺少清單解釋成標的已退市或刪除。"""
    try:
        if market == "tw":
            d = json.load(open(os.path.join(BASE, "data", "stocks.json"), encoding="utf-8"))
            items = d.get("stocks")
            if not items:
                return None
            return {str(s["sym"]) for s in items
                    if allowed_source_symbol("tw", str(s.get("sym") or ""))}
        pool = set()
        for fn, key in (("us-stocks.json", "stocks"), ("us-etfs.json", "etfs")):
            p = os.path.join(BASE, "data", "us", fn)
            if not os.path.exists(p):
                return None  # 清單檔缺失 → unavailable（不視為退市）
            d = json.load(open(p, encoding="utf-8"))  # 損壞 → exception → unavailable
            items = d.get(key)
            if items is None or not items:
                return None  # 欄位不存在或清單為空 → unavailable
            pool |= {str(s["sym"]) for s in items}
        return pool or None
    except Exception:
        return None


def corr_log_path(market):
    """輪替前的單一稽核檔（TW 仍寫入此檔；US 僅供讀取，新紀錄改寫入月份檔）。"""
    return os.path.join(BASE, "data", "tmp", "prices_audit", f"corrections_{market}.jsonl")


def corr_log_files(market):
    """該市場全部稽核檔（輪替前的單一檔，可能已壓成 .gz；加上月份檔）。"""
    stem = corr_log_path(market)[:-len(".jsonl")]
    return sorted(glob.glob(stem + ".jsonl") + glob.glob(stem + ".jsonl.gz") + glob.glob(stem + "-*.jsonl"))


def corr_write_path(market, now):
    """D3：本次稽核紀錄的寫入檔（append-only）。
    US 依月份輪替為 corrections_us-YYYY-MM.jsonl；達 AUDIT_FILE_MAX_BYTES 後續寫 -2、-3…，
    單檔不會逼近 GitHub 100 MB 上限。TW 量小，沿用單一檔。"""
    if market != "us":
        return corr_log_path(market)
    stem = corr_log_path(market)[:-len(".jsonl")] + f"-{now[:7]}"
    path, part = stem + ".jsonl", 1
    while os.path.exists(path) and os.path.getsize(path) >= AUDIT_FILE_MAX_BYTES:
        part += 1
        path = f"{stem}-{part}.jsonl"
    return path


def summarize_adj_drift(diffs):
    """逐列 adj_close 差異 → 區段摘要，回傳 (segments, 雜訊列數)。

    除息後 yfinance 會以同一比例重算該標的除息日前的整段歷史，逐列記錄等於把同一件事
    寫數百次。這裡把同一標的依日期排序後比例相同的連續差異併為一段；逐列的既有值仍在
    prices 年度檔，來源值＝既有值×ratio，可還原。相對差低於 ADJ_NOISE_REL 者為 float32
    捨入雜訊，不記錄。任一方為 null 或既有值為 0 時 ratio=None，自成一段。"""
    by_sym, noise = {}, 0
    for d in diffs:
        old, new = d["existing_value"], d["source_value"]
        ratio = new / old if old and new is not None else None
        if ratio is not None and abs(ratio - 1) < ADJ_NOISE_REL:
            noise += 1
            continue
        by_sym.setdefault(d["sym"], []).append((d["date"], ratio, d))
    segments = []
    for sym in sorted(by_sym):
        cur = None
        for date, ratio, d in sorted(by_sym[sym], key=lambda x: x[0]):
            if cur is None or not same_ratio(cur["ratio"], ratio):
                cur = {"sym": sym, "date": date, "date_to": date, "rows": 0, "ratio": ratio,
                       "existing_value": d["existing_value"], "source_value": d["source_value"],
                       "source_file": d["source_file"]}
                segments.append(cur)
            cur["date_to"] = date
            cur["rows"] += 1
    return segments, noise


def rescale_adj(adj, old_close, new_close):
    """收盤價更正時，adj_close 依相同比例更正，維持該列既有的調整比例（adj/close）。
    adj 等於舊收盤價（尚無除息調整）→ 等於新收盤價；任一值缺漏或舊收盤價為 0 → 不變。"""
    if adj is None or not old_close or new_close is None:
        return adj
    return new_close if adj == old_close else adj * new_close / old_close


def same_ratio(a, b):
    if a is None or b is None:
        return a is b
    return abs(a - b) <= ADJ_RATIO_TOL


def run(market, only_date=None, dry_run=False):
    cols = TW_COLS if market == "tw" else US_COLS
    schema = load_schema("price.schema.json")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    R = {"market": market, "date_filter": only_date, "dry_run": dry_run,
         "added": 0, "updated": 0, "same": 0, "skipped_syms": [], "corrections": [],
         "corrections_logged": 0, "touched_years": set(), "new_year_files": [],
         "schema_failures": [], "manifest_updated": False, "manifest_selfheal": [],
         "new_manifest_entries": [], "check_errors": [], "integrity": {},
         "adj_close_diffs": [], "adj_close_diffs_logged": 0, "adj_close_diffs_skipped": 0,
         "adj_close_diffs_noise": 0}

    # ── 0) D4：來源數量健全性（預期池 vs 實際來源檔）──
    exp = expected_syms(market)
    src_files = sorted(fp for fp in glob.glob(os.path.join(source_dir(market), "*.json"))
                       if allowed_source_symbol(market, os.path.basename(fp)[:-5]))
    found_syms = {os.path.basename(f)[:-5] for f in src_files}
    coverage = None
    if exp is None:
        R["integrity"] = {"expected": None, "found": len(found_syms), "coverage": None,
                          "verdict": "partial",
                          "note": "D4：預期標的清單檔缺失（stocks.json/us 池），無法驗證來源完整性——降級為部分失敗"}
        R["skipped_syms"].append({"sym": "(integrity)", "reason": "D4：預期標的清單檔缺失，無法驗證來源完整性"})
    else:
        coverage = (len(found_syms & exp) / len(exp)) if exp else 0.0
        R["integrity"] = {"expected": len(exp), "found": len(found_syms),
                          "missing_expected": sorted(exp - found_syms)[:5],
                          "found_not_expected": sorted(found_syms - exp)[:5],
                          "coverage": round(coverage, 4)}
        if coverage < COVERAGE_CRITICAL:
            R["integrity"]["verdict"] = "failed"
            R["integrity"]["note"] = (f"來源覆蓋率 {coverage:.2%} < COVERAGE_CRITICAL={COVERAGE_CRITICAL}："
                                      "大面積來源缺失，不得以殘缺來源更新（fail-closed，不寫入）")
        elif coverage < COVERAGE_MIN:
            R["integrity"]["verdict"] = "partial"
            R["integrity"]["note"] = (f"來源覆蓋率 {coverage:.2%} < COVERAGE_MIN={COVERAGE_MIN}："
                                      "部分來源缺失，降級為部分失敗")
        else:
            R["integrity"]["verdict"] = "ok"
    if R["integrity"].get("verdict") == "failed":
        R["outcome"] = "failed"
        R["ok"] = False
        R["touched_years"] = []
        return R  # fail-closed：不讀不寫任何年度檔（殘缺來源不得更新）

    # ── 1) 讀現有年度檔（只讀；寫入在驗證後）──
    prices = {}   # year -> doc
    for fp in sorted(glob.glob(os.path.join(PRICES, market, "*.json"))):
        doc = json.load(open(fp, encoding="utf-8"))
        prices[doc["year"]] = doc

    # ── 2) D1：Manifest 自癒掃描（既有 entry 與磁碟比對；磁碟有檔無 entry → D6 插入）──
    selfheal = {}        # rel -> info
    selfheal_insert = set()
    if os.path.exists(MANIFEST):
        man = json.load(open(MANIFEST, encoding="utf-8"))
        seen_paths = {}
        for ds in man.get("markets", {}).values():
            for mkts in ds.values():
                for _fn, e in mkts.items():
                    seen_paths[e["path"]] = e
        for year, doc in sorted(prices.items()):
            rel = f"data/prices/{market}/{year}.json"
            full = os.path.join(BASE, rel)
            info = {"path": rel, "records": sum(len(v) for v in doc["stocks"].values()),
                    "symbols": len(doc["stocks"]),
                    "date_from": min((v[0][0] for v in doc["stocks"].values() if v), default=None),
                    "date_to": max((v[-1][0] for v in doc["stocks"].values() if v), default=None),
                    "size_bytes": os.path.getsize(full), "sha256": sha256_file(full),
                    "year": year}
            if rel not in seen_paths:
                selfheal[rel] = info          # D6：磁碟有檔、manifest 無 entry → 插入
                selfheal_insert.add(rel)
            elif (seen_paths[rel].get("sha256") != info["sha256"]
                    or seen_paths[rel].get("records") != info["records"]
                    or seen_paths[rel].get("symbols") != info["symbols"]
                    or seen_paths[rel].get("date_from") != info["date_from"]
                    or seen_paths[rel].get("date_to") != info["date_to"]
                    or seen_paths[rel].get("size_bytes") != info["size_bytes"]):
                selfheal[rel] = info          # D1：不一致 → 自動重算修復

    # ── 2b) US 稽核檔載入（fail-closed，2026-12-04 Ivan P0-2）：任一稽核檔（含輪替前單一檔與
    # 月份檔）損壞時，在任何年度檔/manifest 寫入之前中止整個 run——不得視為空紀錄。──
    adj_seen = {}   # (sym, 區段結束日) -> 已記錄的 ratio 清單（去重用）
    adj_stale = {}  # (sym, date) -> 過去只更正 close、漏改 adj_close 的紀錄（待補正）
    if market == "us":
        for corr_path in corr_log_files(market):
            try:
                for rec in ProvenanceLog(corr_path).load():
                    if rec.get("mode") == "adj_close_drift_segment":
                        adj_seen.setdefault((rec["sym"], rec["date_to"]), []).append(rec["ratio"])
                    elif rec.get("mode") == "history_correction" and "close" in rec["cols"]:
                        if rec["old"][6] == rec["new"][6]:
                            adj_stale[(rec["sym"], rec["date"])] = (rec["old"], rec["new"])
            except Exception as ex:
                R["outcome"] = "failed"
                R["ok"] = False
                R["touched_years"] = []
                R["check_errors"].append(
                    f"{os.path.basename(corr_path)} 稽核檔無法解析（fail-closed，不得視為空紀錄）: {ex}")
                return R

    # ── 3) 掃來源 kline，分類 ADD/UPDATE/SAME ──
    pending = {}  # year -> {sym: {date: row}}（受影響變更）
    for fp in src_files:
        sym = os.path.basename(fp)[:-5]
        try:
            rows = json.load(open(fp, encoding="utf-8")).get("rows", [])
        except json.JSONDecodeError as ex:
            R["skipped_syms"].append({"sym": sym, "reason": f"來源 JSON 損壞: {ex}"})
            continue
        if not rows:
            continue
        for r in rows:
            try:
                date = normalize_date(r[0])
            except Exception as ex:
                R["skipped_syms"].append({"sym": sym, "reason": f"非法日期 {r[0]!r}: {ex}"})
                continue
            year = int(date[:4])
            if only_date and date != only_date:
                continue
            doc = prices.get(year)
            new_row = kline_to_row(cols, r)
            if doc is None:
                pending.setdefault(year, {}).setdefault(sym, {})[date] = new_row  # 新年度檔
            elif sym not in doc["stocks"]:
                pending.setdefault(year, {}).setdefault(sym, {})[date] = new_row
            else:
                got_map = {g[0]: g for g in doc["stocks"][sym]}
                g = got_map.get(date)
                if g is None:
                    pending.setdefault(year, {}).setdefault(sym, {})[date] = new_row
                elif g != new_row:
                    # 空值保護（2026-12-04 教訓）：kline 欄位缺漏（如 5 欄 kline 無 volume）產生的
                    # None 不得清空既有年度檔的非空值（實際發生：2656 筆 volume 有值被清成 null、
                    # 006201/009828 的定稿修正被回滾）——None 遇既有非空值一律保留既有值。
                    merged = list(new_row)
                    for i in range(len(cols)):
                        if merged[i] is None and g[i] is not None:
                            merged[i] = g[i]
                    # US adj_close 保護（2026-12-04 P0，Ivan 授權）：yfinance 每次 fetch 會歷史回溯
                    # 重算 adj_close，屬正常調整漂移，非行情修正。US 路徑不採用來源的 adj_close，
                    # 差異以區段摘要記入 ProvenanceLog 供未來 adj_close 策略另案處理。
                    # 例外（2026-12-22）：close 被更正時，adj_close 依相同比例更正，否則會停在
                    # 盤中暫存價（實例：2026-12-16 共 640 檔）；過去漏改者依稽核紀錄補正。
                    if market == "us":
                        keep = rescale_adj(g[6], g[4], merged[4])
                        stale = adj_stale.get((sym, date))
                        if stale and g[4] == stale[1][4] and g[6] == stale[1][6]:
                            keep = rescale_adj(g[6], stale[0][4], merged[4])
                        if merged[6] != keep:
                            R["adj_close_diffs"].append({
                                "sym": sym, "date": date, "field": "adj_close",
                                "existing_value": keep, "source_value": new_row[6],
                                "source_file": "data/us/kline/%s.json" % sym})
                            merged[6] = keep
                    diff_cols = [cols[i] for i in range(len(cols)) if g[i] != merged[i]]
                    if not diff_cols:
                        R["same"] += 1
                        continue
                    R["corrections"].append({"sym": sym, "date": date, "cols": diff_cols,
                                             "old": g, "new": merged})
                    pending.setdefault(year, {}).setdefault(sym, {})[date] = merged
                else:
                    R["same"] += 1

    # ── 3b) 台股：官方尚未核對而移出快照的列，年度檔也不得保留（證實後由 K 線重新加入）──
    if market == "tw":
        import corporate_actions
        held = {}
        for d, sym in corporate_actions.load_quarantined(os.path.join(BASE, "data", "history-repair-log.json")):
            held.setdefault((int(d[:4]), sym), set()).add(f"{d[:4]}-{d[4:6]}-{d[6:8]}")
        for (year, sym), dates in sorted(held.items()):
            rows = (prices.get(year) or {}).get("stocks", {}).get(sym) or []
            keep = [r for r in rows if r[0] not in dates]
            if len(keep) == len(rows):
                continue
            R["quarantined"] = R.get("quarantined", 0) + len(rows) - len(keep)
            if keep:
                prices[year]["stocks"][sym] = keep
            else:
                del prices[year]["stocks"][sym]
            prices[year]["updated_at"] = now
            R["touched_years"].add(year)

    # ── 4) 套用變更（記憶體中）並計數 ──
    for year, syms in sorted(pending.items()):
        doc = prices.get(year)
        if doc is None:
            # 跨年度：新年度檔建立時掃全部來源 sym 的該年 rows（一次到位）
            stocks = {}
            for fp in sorted(glob.glob(os.path.join(source_dir(market), "*.json"))):
                sym = os.path.basename(fp)[:-5]
                if not allowed_source_symbol(market, sym):
                    continue
                try:
                    rows = json.load(open(fp, encoding="utf-8")).get("rows", [])
                except json.JSONDecodeError:
                    continue
                yr_rows = sorted((kline_to_row(cols, r) for r in rows
                                  if r[0] and normalize_date(r[0]).startswith(str(year))),
                                 key=lambda x: x[0])
                if yr_rows:
                    stocks[sym] = yr_rows
            doc = {"schema_version": "1.0.0", "market": market.upper(), "year": year,
                   "updated_at": now, "currency": "TWD" if market == "tw" else "USD",
                   "price_basis": "raw", "columns": cols, "stocks": stocks}
            prices[year] = doc
            R["new_year_files"].append(year)
            R["touched_years"].add(year)
            R["added"] += sum(len(v) for v in stocks.values())
            for s, v in syms.items():
                R["added"] -= len(v)  # 新年度檔的 pending 已含在 stocks，避免重複計數
        else:
            doc["updated_at"] = now
            for sym, dates in syms.items():
                got = doc["stocks"].setdefault(sym, [])
                got_map = {g[0]: i for i, g in enumerate(got)}
                for date, new_row in dates.items():
                    if date in got_map:
                        got[got_map[date]] = new_row
                        R["updated"] += 1
                    else:
                        idx = bisect.bisect_left([g[0] for g in got], date)
                        got.insert(idx, new_row)
                        R["added"] += 1
            R["touched_years"].add(year)

    # ── 5) 寫入（dry-run 跳過）：Schema 驗證 → .tmp → replace ──
    touched_files = {}
    for year in sorted(R["touched_years"]):
        doc = prices[year]
        errs = validate(doc, schema)
        if errs:
            R["schema_failures"].append({"year": year, "errors": errs[:3]})
            continue  # 該年度檔不寫入（保留原檔）
        if dry_run:
            continue
        p = os.path.join(PRICES, market, f"{year}.json")
        atomic_write(p, doc)
        rel = os.path.relpath(p, BASE).replace(os.sep, "/")
        touched_files[rel] = {"path": rel, "records": sum(len(v) for v in doc["stocks"].values()),
                              "symbols": len(doc["stocks"]),
                              "date_from": min((v[0][0] for v in doc["stocks"].values() if v), default=None),
                              "date_to": max((v[-1][0] for v in doc["stocks"].values() if v), default=None),
                              "size_bytes": os.path.getsize(p), "sha256": sha256_file(p),
                              "year": year}

    # ── 6) D3：corrections 持久化稽核（JSONL append-only；沿用 ProvenanceLog）──
    if R["corrections"] and not dry_run:
        for c in R["corrections"]:
            pl = ProvenanceLog(corr_write_path(market, now))
            pl.append_record({"recorded_at": now, "market": market, "sym": c["sym"],
                              "date": c["date"], "cols": c["cols"],
                              "old": c["old"], "new": c["new"],
                              "source_file": f"data/{'kline' if market == 'tw' else 'us/kline'}/{c['sym']}.json",
                              "mode": "history_correction"},
                             required=("recorded_at", "market", "sym", "date", "cols",
                                       "old", "new", "source_file"))
        R["corrections_logged"] = len(R["corrections"])

    # ── 6b) US adj_close 漂移稽核（Ivan 授權 2026-12-04）：adj_close 差異只記錄不覆寫 ──
    # 每個「標的＋連續日期＋相同調整比例」一筆（mode=adj_close_drift_segment）；date/existing_value/
    # source_value 為區段首列，供 adj_close 策略另案比對。
    # 去重鍵用 (sym, date_to, ratio)，不含起始日：kline 為滾動一年窗，起始日每天前移，
    # 納入會使同一狀態逐班重複寫入。輪替前的逐列紀錄（mode=adj_close_drift）保留不動。
    # 稽核檔損壞已於 2b 段 fail-closed 中止（不會走到這裡）。
    if R["adj_close_diffs"] and market == "us" and not dry_run:
        segments, R["adj_close_diffs_noise"] = summarize_adj_drift(R["adj_close_diffs"])
        for d in segments:
            seen = adj_seen.setdefault((d["sym"], d["date_to"]), [])
            if any(same_ratio(x, d["ratio"]) for x in seen):
                R["adj_close_diffs_skipped"] += 1
                continue
            seen.append(d["ratio"])
            pl = ProvenanceLog(corr_write_path(market, now))
            pl.append_record({"recorded_at": now, "market": market, **d,
                              "mode": "adj_close_drift_segment"},
                             required=("recorded_at", "market", "sym", "date", "date_to",
                                       "rows", "source_file", "mode"))
            R["adj_close_diffs_logged"] += 1

    # ── 7) Manifest 更新（D6 新 entry 插入 ＋ D1 自癒 ＋ touched 更新；整份原子寫入）──
    final_info = dict(selfheal)   # D1 自癒 + D6 插入
    for rel, info in touched_files.items():  # 本次實際寫入的檔（覆蓋 self-heal 舊算值）
        final_info[rel] = info
    if final_info and not dry_run and os.path.exists(MANIFEST):
        man = json.load(open(MANIFEST, encoding="utf-8"))
        for rel, info in final_info.items():
            target = None
            for ds in man.get("markets", {}).values():
                for mkts in ds.values():
                    for _fn, e in mkts.items():
                        if e["path"] == rel:
                            target = e
            if target is not None:  # 既有 entry → 更新（不重複建立）
                target.update({"records": info["records"], "symbols": info["symbols"],
                               "date_from": info["date_from"], "date_to": info["date_to"],
                               "size_bytes": info["size_bytes"], "sha256": info["sha256"],
                               "last_updated": now[:10]})
                # status 維持 provisional（不得晉升 valid）
            else:  # D6：新 entry 插入（provisional；同名保護防重複）
                mk = man.setdefault("markets", {}).setdefault("prices", {}).setdefault(market, {})
                fn = os.path.basename(rel)
                if fn in mk:
                    mk[fn].update({"path": rel, "records": info["records"], "symbols": info["symbols"],
                                   "date_from": info["date_from"], "date_to": info["date_to"],
                                   "size_bytes": info["size_bytes"], "sha256": info["sha256"],
                                   "last_updated": now[:10]})
                else:
                    mk[fn] = {"path": rel, "size_bytes": info["size_bytes"],
                              "sha256": info["sha256"], "records": info["records"],
                              "symbols": info["symbols"], "date_from": info["date_from"],
                              "date_to": info["date_to"], "status": "provisional",
                              "last_updated": now[:10], "year": info.get("year")}
                    R["new_manifest_entries"].append(rel)
        tmp = MANIFEST + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False, indent=1)
        os.replace(tmp, MANIFEST)
        R["manifest_updated"] = True
        R["manifest_selfheal"] = sorted(selfheal.keys())
        R["check_errors"] = check_manifest(manifest_path=MANIFEST, root=MANIFEST_ROOT, base=BASE)[:5]

    # ── 8) D5：結果分級（complete / partial / failed）──
    # all_failed＝「有來源檔但沒有任何一個來源 sym 成功載入」（排除 (integrity) 佔位條目）；
    # 不得用 added+updated 判斷——全部是新年度檔時 added 會被扣除歸零而誤判（P1 期間發現）
    bad_syms = {s["sym"] for s in R["skipped_syms"] if not str(s["sym"]).startswith("(")}
    loaded_ok = len(found_syms - bad_syms)
    all_failed = bool(src_files) and loaded_ok == 0
    if (R["schema_failures"] or R["check_errors"] or not src_files or all_failed
            or (coverage is not None and coverage < COVERAGE_CRITICAL)):
        R["outcome"] = "failed"
    elif R["skipped_syms"] or (coverage is not None and coverage < COVERAGE_MIN):
        R["outcome"] = "partial"
    else:
        R["outcome"] = "complete"  # 無 skipped、覆蓋率達標（含無變更／僅 manifest 自癒）
    R["ok"] = R["outcome"] == "complete"
    R["touched_years"] = sorted(R["touched_years"])
    return R


def main():
    ap = argparse.ArgumentParser(description="data/prices 每日行情增量更新（kline → 年度 JSON）")
    ap.add_argument("--market", required=True, choices=["tw", "us"])
    ap.add_argument("--date", default=None, help="只處理指定交易日（YYYY-MM-DD）；預設全部缺漏與修正")
    ap.add_argument("--dry-run", action="store_true", help="只報告不寫入")
    a = ap.parse_args()
    R = run(a.market, only_date=a.date, dry_run=a.dry_run)
    out = os.path.join(BASE, "tmp", f"append_prices_{a.market}_result.json")
    # Phase 3B-2B-1 修正 B：runner checkout 無 tmp/ 目錄（git 不追蹤空目錄）——寫入前自動建立（TW/US 皆涵蓋）
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(R, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: v for k, v in R.items() if k not in ("corrections",)},
                     ensure_ascii=False, default=str)[:1600])
    if R["corrections"]:
        print("corrections 樣本:", json.dumps(R["corrections"][:3], ensure_ascii=False))
    tag = {"complete": "APPEND_COMPLETE_OK", "partial": "APPEND_PARTIAL_SUCCESS",
           "failed": "APPEND_FAILED"}[R["outcome"]]
    print(f"{tag}（exit={'0' if R['outcome'] == 'complete' else '2' if R['outcome'] == 'partial' else '3'}）")
    sys.exit({"complete": 0, "partial": 2, "failed": 3}[R["outcome"]])


if __name__ == "__main__":
    main()

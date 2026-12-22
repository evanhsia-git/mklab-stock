#!/usr/bin/env python3
"""mklab-stock 本機資料庫品質巡檢（P2-2 統一入口，唯讀，no_agent）。

原則：stdlib only｜不連網｜不寫正式資料｜重用 repo 既有 Schema/規則定義（唯讀）｜
結果四級：PASS / WARNING / UNVERIFIED / ERROR。
Exit Code：0=無確定錯誤（PASS/WARNING/UNVERIFIED）；1=確認存在資料完整性或結構錯誤；
2=必要檢查無法完成（巡檢本身失敗/必要檔案不可讀）。

檢查項（P2-1 盤點 36 項為基礎）：
  1. 必要 JSON 存在性（新 ETF 兩 JSON 未產出，不在必要清單）
  2. 大小/mtime（超齡門檻 → WARNING）
  3. JSON 可解析（損壞 → ERROR）
  4. 根節點結構符合預期
  5. meta.count 核對（缺漏/非數字/不一致 → ERROR；已知口徑未同步 → WARNING+UNVERIFIED）
  6. 代碼重複（stocks.json/etf-meta 陣列）
  7. 大檔（>64,000,000 bytes）低記憶體模式：僅對 EXPECTED 清單中的單檔驗 JSON 邊界（head/tail），全量解析標 UNVERIFIED；不遞迴涵蓋 prices/kline 子目錄

已知差異（P2-2 調查，不改資料）：
  - etf-holdings.json meta.count=363 vs 實際 365：HEAD~3 即如此（歷史一致），有 items 檔數=365
    → meta 口徑未同步，定義待驗證 → WARNING+UNVERIFIED，不判 ERROR
  - etf-nav.json 369 vs 母體 370：差 0053（trading_status=suspended 停牌，無 NAV 合理）
    → 已解釋 → WARNING（持續觀察）
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # P2-5B：repo 根＝scripts/ 上一層（可攜，無硬編碼）
DATA = os.path.join(REPO, "data")
LARGE_FILE_BYTES = 64_000_000  # P2-4/P1-2：64MB 內全量解析（us 16.9MB 實測 0.52s/93MB RSS）；超過才邊界+UNVERIFIED
STATE_PATH = os.environ.get("DB_QUALITY_STATE") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "db_quality_state.json")
STALE_DAYS = {"daily": 3, "etf": 8, "monthly": 40, "static": 400}  # 超齡門檻（天）

# (相對路徑, freshness class, 根節點期望 keys(首層須含), count 鍵, 資料容器鍵)
EXPECTED = [
    ("stocks.json",                 "daily",   {"meta", "stocks"},                    "meta.count",     "stocks"),
    ("etf-meta.json",               "etf",     {"meta", "etfs"},                      "meta.count",     "etfs"),
    ("etf-holdings.json",           "etf",     {"meta", "holdings"},                  "meta.count",     "holdings"),
    ("etf-nav.json",                "etf",     {"meta", "navs"},                      "meta.count",     "navs"),
    ("tw-etf-fees.json",            "etf",     {"schema_version", "funds"},           None,             "funds"),
    ("etf-classified.json",         "etf",     {"meta", "etfs"},                      "meta.count",     "etfs"),
    ("etf-yield.json",              "etf",     {"meta", "yields"},                    "meta.count",     "yields"),
    ("etf-official.json",           "etf",     {"meta", "etfs"},                      None,             None),
    ("etf-shares.json",             "monthly", {"updated", "etf"},                    None,             None),
    ("coverage.json",               "daily",   {"schema_version", "audited_at"},      None,             None),
    ("gaps.json",                   "daily",   {"schema_version", "gaps"},            None,             "gaps"),
    ("manifest.json",               "daily",   {"manifest_version", "updated_at"},    None,             None),
    ("official-fundamentals.json",  "daily",   {"meta", "financial"},                 None,             None),
    ("market-extras.json",          "daily",   {"meta"},                              None,             None),
    ("indices.json",                "daily",   {"meta", "indices"},                   None,             None),
    ("fetch-log.json",              "daily",   {"mode", "success"},                   None,             None),
    ("corporate-actions.json",      "monthly", {"meta", "actions"},                   None,             None),
    ("industry.json",               "monthly", {"meta", "industry"},                  "meta.count",     "industry"),
    ("twii-long.json",              "monthly", {"meta", "rows"},                      "meta.count",     "rows"),
]

# P2-2 調查：meta.count 口徑未同步 → 待驗證，不判 ERROR（定義確認後移出並轉正式規則）
KNOWN_COUNT_NOTES = {
    "etf-holdings.json": ("363", "meta.count 歷史口徑未同步（HEAD~3 起 363 vs 實際 365；有 items 檔數=365）——定義待驗證"),
    "etf-yield.json": ("370", "yields 僅涵蓋部分 ETF（2026-12-06 實測 307/370；口徑待驗證——可能僅含配息型）"),
}
# 已解釋的母體差異：etf-nav 少 0053（停牌，無 NAV 合理）
KNOWN_SET_DIFF = {
    "etf-nav.json": ("0053", "trading_status=suspended 停牌（無 NAV 合理，P1 實證）"),
}


def _level(pass_ok, warn, unverified, err):
    if err: return "ERROR"
    if unverified: return "UNVERIFIED"
    if warn: return "WARNING"
    return "PASS"


def check_file(path, spec, now=None):
    """檢查單一檔案 → dict(path, level, messages, parsed)。"""
    rel, cls, root_expect, count_path, container = spec
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": []}
    now = now or dt.datetime.now()
    full = os.path.join(DATA, path)
    parsed = None
    if not os.path.exists(full):
        msgs["ERROR"].append(f"{path}: 檔案缺失（必要清單項）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": None}
    sz = os.path.getsize(full)
    mt = dt.datetime.fromtimestamp(os.path.getmtime(full))
    age = (now - mt).days
    if sz == 0:
        msgs["ERROR"].append(f"{path}: 空檔案（0 bytes）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": None}
    if age > STALE_DAYS.get(cls, 8):
        msgs["WARNING"].append(f"{path}: {age} 天未更新（門檻 {STALE_DAYS.get(cls, 8)}，class={cls}）")
    # P2-4/P1-2：64MB 內全量解析（stdlib json 完整驗證；us 16.9MB 實測 0.52s/93MB RSS 峰值）
    if sz > LARGE_FILE_BYTES:
        try:
            with open(full, "rb") as f:
                head = f.read(65536)
            with open(full, "rb") as f:
                f.seek(max(0, sz - 65536))
                tail = f.read()
            if not head.lstrip()[:1] == b"{" or not tail.rstrip()[-1:] == b"}":
                msgs["ERROR"].append(f"{path}: 大檔 JSON 邊界異常（head/tail 非物件）")
            else:
                msgs["UNVERIFIED"].append(f"{path}: {sz/1048576:.0f}MB 超過全量解析上限 {LARGE_FILE_BYTES//1048576}MB，僅驗 JSON 邊界（未完整驗證，非 PASS）")
        except OSError as e:
            msgs["ERROR"].append(f"{path}: 讀取失敗（{e}）")
        lvl = _level(True, bool(msgs["WARNING"]), bool(msgs["UNVERIFIED"]), bool(msgs["ERROR"]))
        return {"path": path, "level": lvl, "msgs": msgs, "parsed": None}
    # 一般檔：全量解析
    try:
        with open(full, encoding="utf-8") as f:
            parsed = json.load(f)
    except json.JSONDecodeError as e:
        msgs["ERROR"].append(f"{path}: JSON 損壞（line {e.lineno} col {e.colno}: {str(e)[:80]}）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": None}
    except OSError as e:
        msgs["ERROR"].append(f"{path}: 讀取失敗（{e}）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": None}
    if not isinstance(parsed, dict):
        msgs["ERROR"].append(f"{path}: 根節點非物件（{type(parsed).__name__}）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": parsed}
    missing_keys = root_expect - set(parsed.keys())
    if missing_keys:
        msgs["ERROR"].append(f"{path}: 根節點缺 {sorted(missing_keys)}（期望含 {sorted(root_expect)}）")
        return {"path": path, "level": "ERROR", "msgs": msgs, "parsed": parsed}
    # meta.count 核對
    if count_path == "meta.count":
        raw = (parsed.get("meta") or {}).get("count")
        container_val = parsed.get(container) if container else None
        actual = len(container_val) if isinstance(container_val, (list, dict)) else None
        if actual is None:
            msgs["WARNING"].append(f"{path}: 容器 {container} 非集合，無法核對 count")
        elif raw is None:
            msgs["ERROR"].append(f"{path}: meta.count 缺漏（實際 {actual}）")
        elif isinstance(raw, bool) or not isinstance(raw, (int, float)):
            msgs["ERROR"].append(f"{path}: meta.count 非數字（值={raw!r}，實際 {actual}）")
        elif int(raw) != actual:
            note = KNOWN_COUNT_NOTES.get(path)
            if note:
                msgs["WARNING"].append(f"{path}: meta.count {int(raw)} ≠ 實際 {actual}（{note[1]}）→ UNVERIFIED")
                msgs["UNVERIFIED"].append(f"{path}: count 差異 {int(raw)} vs {actual} 待驗證")
            else:
                msgs["ERROR"].append(f"{path}: meta.count {int(raw)} ≠ 實際 {actual}")
        else:
            msgs["PASS"].append(f"{path}: count={actual} 一致")
    # 代碼重複（陣列容器才可能重複；dict key 由解析層天然唯一——重複 key 會靜默覆蓋，另以 raw 對照）
    if container and isinstance(parsed.get(container), list) and container == "stocks":
        syms = [r.get("sym") for r in parsed[container] if isinstance(r, dict)]
        dups = sorted({s for s in syms if syms.count(s) > 1})
        if dups:
            msgs["ERROR"].append(f"{path}: 代碼重複 {dups[:5]}（{len(dups)} 檔）")
        else:
            msgs["PASS"].append(f"{path}: 代碼唯一（{len(syms)} 檔）")
    lvl = _level(True, bool(msgs["WARNING"]), bool(msgs["UNVERIFIED"]), bool(msgs["ERROR"]))
    return {"path": path, "level": lvl, "msgs": msgs, "parsed": parsed}


def check_prices_kline(now=None):
    """prices 年檔 + kline per-sym 檔數對稱性（低記憶體：只列目錄，不解析大檔）。"""
    now = now or dt.datetime.now()
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": []}
    tw_years = sorted(glob_year("prices/tw"))
    us_years = sorted(glob_year("prices/us"))
    if tw_years:
        year_files_continuity(tw_years, "prices/tw", msgs)
    if us_years:
        year_files_continuity(us_years, "prices/us", msgs)
    kdir = os.path.join(DATA, "kline")
    kfiles = [f for f in os.listdir(kdir) if f.endswith(".json")] if os.path.isdir(kdir) else []
    stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8")).get("stocks", [])
    syms = {r.get("sym") for r in stocks if isinstance(r, dict)}
    ksyms = {f[:-5] for f in kfiles}
    miss = sorted(syms - ksyms)
    extra = sorted(ksyms - syms)
    if miss:
        msgs["WARNING"].append(f"kline 缺 {len(miss)} 檔: {miss[:5]}")
    if extra:
        msgs["WARNING"].append(f"kline 多 {len(extra)} 檔（母體外）: {extra[:5]}")
    if not miss and not extra:
        msgs["PASS"].append(f"kline 檔數與母體對稱（{len(ksyms)}）")
    return msgs


def glob_year(sub):
    d = os.path.join(DATA, sub)
    if not os.path.isdir(d):
        return []
    return sorted(os.listdir(d))


def year_files_continuity(files, sub, msgs):
    years = sorted(int(f.split(".")[0].split("_")[-1]) for f in files if f.endswith(".json"))
    if years and years[-1] - years[0] + 1 != len(years):
        missing = sorted(set(range(years[0], years[-1] + 1)) - set(years))
        msgs["WARNING"].append(f"{sub}: 年檔缺 {missing}")
    else:
        msgs["PASS"].append(f"{sub}: 年檔連續 {years[0]}-{years[-1]}（{len(years)} 檔）")


def _load_state():
    """P2-4FA：回 (state, corrupted_msg)——損壞明確回報（不靜默視為恢復）。"""
    if not os.path.exists(STATE_PATH):
        return {}, None
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f), None
    except (json.JSONDecodeError, OSError) as e:
        return {}, f"狀態檔損壞（{type(e).__name__}）——以空狀態恢復執行；先前去重狀態與倒退基準將重建（不視為「錯誤已恢復」）"


def _save_state(state):
    """原子寫狀態檔（暫存+fsync+replace；中斷不損壞）。"""
    d = os.path.dirname(STATE_PATH)
    os.makedirs(d, exist_ok=True)
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=".tmp_st_", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, STATE_PATH)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def check_regression(doc_cache, prev):
    """P0-2 資料倒退偵測：與前次有效狀態 diff。合理變動（下市/停牌）不判錯——輸出 WARNING 供人確認。"""
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [], "SKIPPED": []}
    if not prev:
        msgs["SKIPPED"].append("倒退偵測：無前次狀態（首次執行）")
        return msgs
    st = doc_cache.get("stocks.json")
    if isinstance(st, dict):
        n = len(st.get("stocks") or [])
        pn = prev.get("stocks_count")
        if isinstance(pn, int) and n < pn * 0.95:
            msgs["WARNING"].append(f"stocks.json 檔數 {n} < 前次 {pn}（降 {pn-n}，>5%）——請確認是否下市/合理變動")
        else:
            msgs["PASS"].append(f"stocks.json 檔數 {n}（前次 {pn}）無異常減少")
        asof = str((st.get("meta") or {}).get("as_of") or "")
        pasof = prev.get("as_of")
        if pasof and asof < pasof:
            msgs["ERROR"].append(f"最新交易日倒退：as_of {asof} < 前次 {pasof}")
    for sub, key in (("prices/tw", "prices_tw_files"), ("prices/us", "prices_us_files"), ("kline", "kline_files")):
        d = os.path.join(DATA, sub)
        n = len([f for f in os.listdir(d) if f.endswith(".json")]) if os.path.isdir(d) else 0
        pn = prev.get(key)
        if isinstance(pn, int) and n < pn - 2:
            msgs["WARNING"].append(f"{sub} 檔數 {n} < 前次 {pn}（年檔/K線突然消失）")
        else:
            msgs["PASS"].append(f"{sub} 檔數 {n}（前次 {pn}）")
    return msgs


def _is_etf(row):
    """stocks.json 為省容量可能不帶 is_etf，以 security_type 為準。"""
    return row.get("security_type") == "etf" or bool(row.get("is_etf"))


def check_kline_prices_sample(sample_n=50, ohlc_tol=0.01):
    """P2-4FA：K-line↔prices 交叉抽樣（唯讀；尾筆日期＋OHLCV 數值；浮點容差 0.01）。

    TW／US 分開統計：kline 母體僅 TW（US 無 per-sym K線）→ US 明確 SKIPPED。
    股票/ETF 涵蓋：抽樣含 is_etf 標記統計；抽樣步距固定（可重現）。
    欄位對應：kline rows=[date,open,high,low,close]（5 欄無 volume）；prices=[date,o,h,l,c,volume]。
    """
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [], "SKIPPED": []}
    try:
        stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8")).get("stocks", [])
        tw_syms = sorted(r["sym"] for r in stocks if isinstance(r, dict) and r.get("sym") and not _is_etf(r))
        etf_syms = sorted(r["sym"] for r in stocks if isinstance(r, dict) and r.get("sym") and _is_etf(r))
    except Exception as e:  # noqa: BLE001
        msgs["ERROR"].append(f"stocks.json 讀取失敗（{e}）")
        return msgs
    year_files = sorted(glob_year("prices/tw"))
    if not year_files:
        msgs["SKIPPED"].append("prices/tw 無年檔——抽樣跳過")
        return msgs
    # 多年份涵蓋：最新年檔＋最舊年檔（不同年份量級）
    year_picks = {year_files[-1]}
    if len(year_files) > 1:
        year_picks.add(year_files[0])
    n_stock = max(1, int(sample_n * 0.7))
    n_etf = max(1, sample_n - n_stock)
    sample = [(s, True) for s in etf_syms[:: max(1, len(etf_syms) // n_etf)][:n_etf]]
    sample += [(s, False) for s in tw_syms[:: max(1, len(tw_syms) // n_stock)][:n_stock]]
    st = {"checked": 0, "etf_checked": 0, "date_diff": 0, "ohlcv_diff": 0, "missing_kline": 0, "empty_rows": 0}
    ohlc_cases = []
    latest_cache = {}
    for sym, is_etf in sample:
        kp = os.path.join(DATA, "kline", f"{sym}.json")
        if not os.path.exists(kp):
            st["missing_kline"] += 1
            continue
        try:
            krows = (json.load(open(kp, encoding="utf-8")).get("rows")) or []
        except Exception as e:  # noqa: BLE001
            msgs["UNVERIFIED"].append(f"{sym}: kline 讀取失敗（{str(e)[:50]}）")
            continue
        for yf in sorted(year_picks):
            if yf not in latest_cache:
                try:
                    latest_cache[yf] = json.load(open(os.path.join(DATA, "prices/tw", yf), encoding="utf-8")).get("stocks", {})
                except Exception as e:  # noqa: BLE001
                    msgs["UNVERIFIED"].append(f"{yf}: prices 讀取失敗（{str(e)[:50]}）")
                    latest_cache[yf] = {}
            prows = latest_cache[yf].get(sym) or []
            if not krows or not prows:
                st["empty_rows"] += 1
                continue
            st["checked"] += 1
            if is_etf:
                st["etf_checked"] += 1
            klast, plast = krows[-1], prows[-1]
            kd = str(klast[0]) if isinstance(klast, (list, tuple)) else str(klast.get("date"))
            pd = str(plast[0]) if isinstance(plast, (list, tuple)) else str(plast.get("date"))
            try:
                if kd != pd and abs((dt.date.fromisoformat(kd) - dt.date.fromisoformat(pd)).days) > 7:
                    st["date_diff"] += 1
                    if st["date_diff"] <= 3:
                        msgs["WARNING"].append(f"{sym}: kline 尾日 {kd} 與 prices 尾日 {pd} 差 >7 天（可能新上市/停牌——待驗證）")
            except ValueError:
                msgs["UNVERIFIED"].append(f"{sym}: 日期解析失敗（kd={kd!r} pd={pd!r}）——未比對")
                continue
            # OHLCV 比對（O/H/L/C，浮點容差 ohlc_tol；volume：kline 5 欄結構不含——明示）
            if isinstance(klast, (list, tuple)) and isinstance(plast, (list, tuple)):
                for i, field in ((1, "O"), (2, "H"), (3, "L"), (4, "C")):
                    try:
                        kv, pv = float(klast[i]), float(plast[i])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if abs(kv - pv) > ohlc_tol:
                        st["ohlcv_diff"] += 1
                        if len(ohlc_cases) < 3:
                            ohlc_cases.append(f"{sym} {field}: kline {kv} vs prices {pv}（差 {abs(kv - pv):.4f}）")
    if st["missing_kline"]:
        msgs["WARNING"].append(f"抽樣中 {st['missing_kline']} 檔缺 kline")
    if st["empty_rows"]:
        msgs["WARNING"].append(f"抽樣中 {st['empty_rows']} 筆（sym×年檔）無對應列——可能該年未上市或年檔未含（未補值，僅記錄）")
    for c in ohlc_cases:
        msgs["WARNING"].append(f"OHLCV 不一致: {c}")
    msgs["SKIPPED"].append(
        f"TW 抽樣 {len(sample)} 檔（股票 {n_stock}＋ETF 上限 {n_etf}，年檔 {sorted(year_picks)}）——"
        f"未檢查 {len(tw_syms) + len(etf_syms) - len(sample)} 檔非抽樣項；volume 欄 kline 結構不含（明示）")
    msgs["SKIPPED"].append("US：kline 母體僅 TW（US 無 per-sym K線檔）——US 交叉驗證由 CI 端 data_rules 涵蓋")
    if st["date_diff"] == 0 and st["ohlcv_diff"] == 0:
        msgs["PASS"].append(f"kline↔prices 交叉抽樣: 檢查 {st['checked']} 筆（ETF {st['etf_checked']}）日期/OHLC 一致（容差 {ohlc_tol}）")
    return msgs


def dedup_and_recover(lines, has_error, state):
    """P0-1 錯誤狀態去重：指紋=sha(level+訊息前60)；NEW 通知/CONTINUING 抑制/RECOVERED 通知。"""
    import hashlib
    seen = state.get("fingerprints") or {}
    cur = set()
    out = []
    for ln in lines:
        out.append(ln)
    marks = []
    body = [ln for ln in lines if ln.startswith(("ERROR", "WARNING", "UNVERIFIED"))]
    for ln in body:
        fp = hashlib.sha256(ln[:60].encode()).hexdigest()[:12]
        cur.add(fp)
        if seen.get(fp) == "open":
            marks.append(f"CONTINUING {fp}: {ln[:50]}")
        elif fp in seen:  # 之前 resolved 又發生 → 重新通知
            marks.append(f"RE-OPENED {fp}: {ln[:50]}")
        else:
            marks.append(f"NEW {fp}: {ln[:50]}")
    recovered = [fp for fp, st in seen.items() if st == "open" and fp not in cur]
    if recovered:
        marks.append(f"RECOVERED {len(recovered)} 項（錯誤已解除）")
    new_state = dict(state)
    new_state["fingerprints"] = {**{k: v for k, v in seen.items() if k in cur or v != "open"},
                                 **{fp: "open" for fp in cur}}
    for fp in recovered:
        new_state["fingerprints"][fp] = "resolved"
    if marks:
        out.append("去重狀態: " + "；".join(m[:60] for m in marks[:6]) + (f" 等 {len(marks)} 項" if len(marks) > 6 else ""))
    return out, new_state


def check_etf_sets(now=None):
    """ETF 母體 vs nav/holdings/fees 集合差異（已知差異標 UNVERIFIED/已解釋）。"""
    now = now or dt.datetime.now()
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": []}
    try:
        stocks = json.load(open(os.path.join(DATA, "stocks.json"), encoding="utf-8")).get("stocks", [])
        etfs = {r["sym"] for r in stocks if isinstance(r, dict) and _is_etf(r)}
    except Exception as e:
        msgs["ERROR"].append(f"stocks.json 讀取失敗（{e}）——母體無法建立")
        return msgs
    for path, container in (("etf-meta.json", "etfs"), ("tw-etf-fees.json", "funds")):
        try:
            d = json.load(open(os.path.join(DATA, path), encoding="utf-8"))
            keys = set(d.get(container) or {}) if isinstance(d.get(container), dict) else \
                {r.get("sym") for r in (d.get(container) or []) if isinstance(r, dict)}
            diff = etfs - keys
            extra = keys - etfs
            if diff:
                msgs["WARNING"].append(f"{path}: 母體有而檔內無 {len(diff)} 檔: {sorted(diff)[:5]}")
            if extra:
                msgs["WARNING"].append(f"{path}: 檔內有母體外 {len(extra)} 檔: {sorted(extra)[:5]}")
            if not diff and not extra:
                msgs["PASS"].append(f"{path}: 與母體集合一致（{len(keys)}）")
        except Exception as e:
            msgs["ERROR"].append(f"{path}: 讀取失敗（{e}）")
    for path, container in (("etf-nav.json", "navs"), ("etf-holdings.json", "holdings")):
        try:
            d = json.load(open(os.path.join(DATA, path), encoding="utf-8"))
            keys = set((d.get(container) or {}).keys())
            diff = etfs - keys
            if diff:
                note = KNOWN_SET_DIFF.get(path)
                if note and diff == {note[0]}:
                    msgs["UNVERIFIED" if path == "etf-holdings.json" else "WARNING"].append(
                        f"{path}: 母體多 {sorted(diff)}（{note[1]}）→ 已解釋，持續觀察")
                else:
                    msgs["WARNING"].append(f"{path}: 母體有而檔內無 {len(diff)} 檔: {sorted(diff)[:5]}（待驗證）")
            else:
                msgs["PASS"].append(f"{path}: 與母體集合一致（{len(keys)}）")
        except Exception as e:
            msgs["ERROR"].append(f"{path}: 讀取失敗（{e}）")
    return msgs


def run(now=None, user_mode=False):
    """主巡檢 → (report_lines, has_error, has_unverified, monitor_failure)。

    P2-5B 正式版：user_mode=True 時完全跳過狀態檔讀寫與去重（零寫入，唯讀保證）。
    """
    now = now or dt.datetime.now()
    results = []
    missing_required = False
    for spec in EXPECTED:
        r = check_file(spec[0], spec, now)
        if r["level"] == "ERROR" and "檔案缺失" in " ".join(r["msgs"]["ERROR"]):
            missing_required = True
        results.append(r)
    results.append(("prices/kline", check_prices_kline(now)))
    results.append(("etf_sets", check_etf_sets(now)))
    # ── P2-3：單次讀取快取 → 重用 data_rules + schema_validator（同一份解析結果共用）──
    doc_cache = {r["path"]: r["parsed"] for r in results
                 if isinstance(r, dict) and r.get("parsed") is not None}
    results.append(("data_rules", check_data_rules(doc_cache)))
    results.append(("schemas", check_schemas(doc_cache)))
    # ── P2-4：倒退偵測（與前次狀態）＋kline↔prices 抽樣（user_mode 跳過狀態依賴項）──
    state, state_corrupt = {}, None
    if not user_mode:
        state, state_corrupt = _load_state()
    else:
        results.append(("regression", {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [],
                                       "SKIPPED": ["倒退偵測依賴 Agent 歷史狀態——User Mode 跳過"]}))
    results.append(("kline_sample", check_kline_prices_sample()))
    lines = [f"mklab-stock 本機資料庫品質巡檢｜{len(results)} 項｜{now.isoformat(timespec='seconds')}"]
    if state_corrupt:
        results.append(("state_integrity", {"ERROR": [], "WARNING": [state_corrupt],
                                            "UNVERIFIED": [], "PASS": [], "SKIPPED": []}))
    n_err = n_warn = n_unv = 0
    for r in results:
        if isinstance(r, tuple):
            name, msgs = r
            has_e, has_w, has_u = bool(msgs["ERROR"]), bool(msgs["WARNING"]), bool(msgs["UNVERIFIED"])
            n_err += len(msgs["ERROR"]); n_warn += len(msgs["WARNING"]); n_unv += len(msgs["UNVERIFIED"])
            skipped_n = len(msgs.get("SKIPPED", []))
            lvl = _level(True, has_w, has_u, has_e)
            lines.append(f"[{lvl}] {name}" + (f"（SKIPPED {skipped_n}）" if skipped_n else ""))
            for k in ("ERROR", "WARNING", "UNVERIFIED", "SKIPPED"):
                for m in msgs.get(k, []):
                    lines.append(f"   {k}: {m}")
            for m in msgs.get("PASS", [])[:2]:
                lines.append(f"   ✓ {m}")
        else:
            n_err += len(r["msgs"]["ERROR"]); n_warn += len(r["msgs"]["WARNING"]); n_unv += len(r["msgs"]["UNVERIFIED"])
            lines.append(f"[{r['level']}] {r['path']}")
            for k in ("ERROR", "WARNING", "UNVERIFIED"):
                for m in r["msgs"][k]:
                    lines.append(f"   {k}: {m}")
    summary = f"統計: ERROR {n_err}｜WARNING {n_warn}｜UNVERIFIED {n_unv}"
    lines.append(summary)
    has_error = n_err > 0 or missing_required
    if user_mode:
        # ── P2-5B 正式版：User Mode 完全不觸碰狀態檔（零寫入）──
        return lines, has_error, missing_required
    # ── Agent Mode：狀態檔更新（去重指紋＋本班快照供次班倒退比對）──
    out2, new_state = dedup_and_recover(lines, has_error, state)
    new_state["last_run"] = {
        "at": now.isoformat(timespec="seconds"),
        "stocks_count": len((doc_cache.get("stocks.json") or {}).get("stocks") or []),
        "as_of": str((doc_cache.get("stocks.json") or {}).get("meta", {}).get("as_of") or ""),
        "prices_tw_files": len(glob_year("prices/tw")),
        "prices_us_files": len(glob_year("prices/us")),
        "kline_files": len([f for f in os.listdir(os.path.join(DATA, "kline"))
                            if f.endswith(".json")] if os.path.isdir(os.path.join(DATA, "kline")) else []),
    }
    try:
        _save_state(new_state)
        out2.append(f"狀態檔已更新: {STATE_PATH}")
    except OSError as e:
        out2.append(f"⚠️ MONITORING: 狀態檔寫入失敗（{e}）——下次倒退比對將跳過")
    return out2, has_error, missing_required


def run_user(lines, has_error, missing_required):
    """P2-5B User Mode：人類可讀輸出＋檢查範圍/限制說明（唯讀、無狀態檔）。"""
    import textwrap
    print("=" * 60)
    print("MKLAB 股市資料庫品質檢查（User Mode｜完全唯讀）")
    print("=" * 60)
    n_err = sum(1 for ln in lines if "ERROR" in ln[:20])
    for ln in lines[1:]:
        if ln.startswith("   ✓"):
            print("  ✅" + ln.strip("   ✓").strip())
        elif "ERROR:" in ln:
            print("  ❌ " + ln.split("ERROR:", 1)[1].strip())
        elif "WARNING:" in ln:
            print("  ⚠️ " + ln.split("WARNING:", 1)[1].strip())
        elif "UNVERIFIED:" in ln:
            print("  ❓ " + ln.split("UNVERIFIED:", 1)[1].strip() + "（未驗證——非通過）")
        elif "SKIPPED:" in ln:
            print("  ⏭️ " + ln.split("SKIPPED:", 1)[1].strip() + "（跳過——非通過）")
        elif ln.startswith(("[PASS]", "[WARNING]", "[UNVERIFIED]", "[ERROR]")) or "統計" in ln or "去重" in ln or "狀態檔" in ln:
            print("  " + ln)
    print("-" * 60)
    print("檢查範圍與限制：")
    print("  • 本工具完全唯讀，不會修改你的資料檔。")
    print("  • UNVERIFIED＝無法完整驗證（非通過）；SKIPPED＝不適用或未檢查（非通過）。")
    print("  • 大型檔案（>64MB）僅驗 JSON 邊界（未完整驗證）。")
    print("  • 交叉抽樣為樣本檢查，非全量比對。")
    if missing_required:
        print("❌ 必要檔案缺失——檢查無法完整執行")
        return 2
    if has_error:
        print("❌ 發現確定資料錯誤（見 ❌ 項）")
        return 1
    print("✅ 檢查完成：沒有確定資料錯誤（⚠️/❓/⏭️ 項請自行判讀）")
    return 0


def main(argv=None):
    global DATA, STATE_PATH
    import argparse
    ap = argparse.ArgumentParser(description="mklab 股市資料庫品質檢查（雙模式：agent/user；Profile：mklab/generic）")
    ap.add_argument("--mode", choices=["agent", "user"], default="agent",
                    help="agent=自動化排程（JSON/狀態去重）；user=一般使用者（人類可讀，無狀態檔）")
    ap.add_argument("--data-dir", default=None, help="資料庫目錄（預設 repo data/；User Mode 指定自己的目錄）")
    ap.add_argument("--profile", choices=["mklab", "generic", "auto"], default="mklab",
                    help="mklab=完整規則（預設，本 repo 自家檢查）；generic=通用 JSON 檢查（不套用 MKLAB 規則）；auto=偵測 stocks.json")
    ap.add_argument("--json", action="store_true", help="Agent Mode：輸出機器可讀 JSON")
    ap.add_argument("--state-file", default=None, help="去重狀態檔路徑（Agent Mode 預設 scripts 同層）")
    ap.add_argument("--quiet", action="store_true")
    argv = argv if argv is not None else sys.argv[1:]
    args = ap.parse_args(argv)
    # P2-5B：路徑參數化（無 VPS 硬編碼；default None→綁定呼叫當下的模組 DATA，測試可覆寫）
    DATA = os.path.abspath(args.data_dir) if args.data_dir else DATA
    if args.mode == "agent" and args.state_file:
        STATE_PATH = args.state_file
    elif args.mode == "user":
        STATE_PATH = os.devnull  # User Mode 不寫狀態（唯讀）
    profile = args.profile
    if profile == "auto":
        profile = "mklab" if os.path.exists(os.path.join(DATA, "stocks.json")) else "generic"
    if profile == "generic":
        msgs = check_generic(DATA)
        lines = [f"Generic Profile 品質檢查｜{DATA}"]
        lines += [f"[{_level(True, bool(msgs['WARNING']), bool(msgs['UNVERIFIED']), bool(msgs['ERROR']))}] generic"]
        for k in ("ERROR", "WARNING", "UNVERIFIED", "SKIPPED", "PASS"):
            for m in msgs[k][:6]:
                lines.append(f"   {k}: {m}")
        has_error, missing = bool(msgs["ERROR"]), False
        if args.json:
            print(json.dumps({"profile": "generic", "level": _level(True, bool(msgs['WARNING']), bool(msgs['UNVERIFIED']), bool(msgs['ERROR'])),
                              "errors": msgs["ERROR"], "warnings": msgs["WARNING"],
                              "unverified": msgs["UNVERIFIED"], "skipped": msgs["SKIPPED"]}, ensure_ascii=False, indent=1))
            return 1 if has_error else 0
        if args.mode == "user":
            return run_user(lines, has_error, missing)
        print("\n".join(lines))
        return 1 if has_error else 0
    # MKLAB Profile（agent/user 共用核心）
    if profile == "mklab" and not os.path.exists(os.path.join(DATA, "stocks.json")):
        has_other_json = os.path.isdir(DATA) and any(f.endswith(".json") for f in os.listdir(DATA))
        if has_other_json:
            print(f"❌ MONITORING FAILURE: --profile mklab 需要 data/stocks.json（{DATA} 無此檔）。\n"
                  f"   此目錄非 MKLAB 格式——請改用：--profile generic --data-dir {DATA}")
            return 2
    quiet = args.quiet or (args.mode == "user")
    try:
        lines, has_error, missing_required = run(user_mode=(args.mode == "user"))
    except Exception as e:  # noqa: BLE001
        print(f"❌ MONITORING FAILURE: 巡檢本身失敗（{type(e).__name__}: {str(e)[:120]}）")
        return 2
    if args.json:
        result = {"profile": "mklab", "mode": args.mode, "exit_hint": "ok" if not has_error else "data_error",
                  "lines": lines}
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 2 if missing_required else (1 if has_error else 0)
    if args.mode == "user":
        return run_user(lines, has_error, missing_required)
    if not quiet:
        print(lines[0])
        for ln in lines[1:]:
            print("  " + ln)
    if missing_required:
        print("❌ MONITORING FAILURE: 必要檔案缺失——巡檢無法完整執行")
        return 2
    if has_error:
        print("❌ DATA ERROR：存在確定資料完整性/結構錯誤（見 ERROR 行）")
        return 1
    print("✅ 本機資料庫品質巡檢完成（無確定錯誤；WARNING/UNVERIFIED 見上）")
    return 0


import glob  # noqa: E402

# ── P2-3：重用 repo 既有 QA 模組（唯讀 import，零副作用已驗證）──
REPO_SKILLS = os.path.join(REPO, "skills", "data")
if REPO_SKILLS not in sys.path:
    sys.path.insert(0, REPO_SKILLS)


def check_data_rules(doc_cache):
    """P2-3-A：重用 data_rules.validate_snapshot（48 規則聚合；零副作用實證）。

    doc_cache 為單次讀取的共用快取。us_* 文件結構非本機巡檢格式 → 傳 None，
    函式內部自動跳過 US 系列規則 → 輸出 SKIPPED 明細（保留 Rule ID 命名空間）。
    """
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [], "SKIPPED": []}
    stocks_doc = doc_cache.get("stocks.json")
    if not isinstance(stocks_doc, dict):
        msgs["SKIPPED"].append("data_rules: stocks.json 未解析（前序檢查失敗）——48 規則全部跳過")
        return msgs
    try:
        import data_rules
        issues = data_rules.validate_snapshot(
            stocks_doc,
            doc_cache.get("us_stocks"), doc_cache.get("us_etfs"),
            doc_cache.get("etf-holdings.json"), doc_cache.get("etf-meta.json"))
    except Exception as e:  # noqa: BLE001
        msgs["ERROR"].append(f"data_rules: 執行失敗（{type(e).__name__}: {str(e)[:100]}）——規則未跑完")
        return msgs
    for it in issues:
        lvl = "ERROR" if it.get("level") == "ERROR" else "WARNING"
        msgs[lvl].append(f"[{it.get('code')}] {str(it.get('msg'))[:160]}")
    n = len(issues)
    msgs["PASS"].append(f"data_rules: 執行完成，{n} 項發現（ERROR {sum(1 for i in issues if i['level']=='ERROR')}／WARNING {sum(1 for i in issues if i['level']=='WARNING')}）")
    skipped = ("US_* 系列（us_stocks/us_etfs 未納入本機巡檢——us 年檔結構非 validate_snapshot 輸入格式；"
               "US 品質由 CI 班 data_rules 全量涵蓋）")
    msgs["SKIPPED"].append(f"data_rules: {skipped}")
    return msgs


def check_generic(data_dir, sample_n=50):
    """P2-5B Generic Profile：不依賴 MKLAB 專屬規則——自動發現 *.json 通用檢查。

    檢查：JSON 可解析（含重複 key 偵測）、根節點型別、count 類欄位核對、
    ISO 日期 sanity、數值 NaN/Inf。MKLAB 專屬規則全部 SKIPPED 明示（不套用、不計 PASS）。
    """
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [], "SKIPPED": []}
    if not os.path.isdir(data_dir):
        msgs["ERROR"].append(f"--data-dir 不存在或不可讀: {data_dir}")
        return msgs
    try:
        files = sorted(f for f in os.listdir(data_dir) if f.endswith(".json"))
    except OSError as e:
        msgs["ERROR"].append(f"目錄讀取失敗（{e}）")
        return msgs
    if not files:
        msgs["WARNING"].append(f"{data_dir}: 無 *.json 檔——請確認資料目錄")
    def _pairs_hook(pairs):
        seen = set()
        for k, _ in pairs:
            if k in seen:
                raise ValueError(f"重複 key: {k}")
            seen.add(k)
        return dict(pairs)
    for fn in files:
        p = os.path.join(data_dir, fn)
        try:
            with open(p, encoding="utf-8") as f:
                doc = json.load(f, object_pairs_hook=_pairs_hook)
        except json.JSONDecodeError as e:
            msgs["ERROR"].append(f"{fn}: JSON 損壞（line {e.lineno}: {str(e)[:60]}）")
            continue
        except ValueError as e:
            msgs["ERROR"].append(f"{fn}: {str(e)[:80]}")
            continue
        if not isinstance(doc, (dict, list)):
            msgs["WARNING"].append(f"{fn}: 根節點為 {type(doc).__name__}（非 dict/list）")
        count_key = None
        if isinstance(doc, dict):
            count_key = doc.get("meta", {}).get("count") if isinstance(doc.get("meta"), dict) else doc.get("count")
        if count_key is not None:
            n = len(doc) if isinstance(doc, list) else None
            if n is None and isinstance(doc, dict):
                for k, v in doc.items():
                    if isinstance(v, (list, dict)) and k != "meta":
                        n = len(v)
                        break
            if isinstance(n, int) and isinstance(count_key, (int, float)) and int(count_key) != n:
                msgs["WARNING"].append(f"{fn}: count {int(count_key)} ≠ 實際 {n}")
            else:
                msgs["PASS"].append(f"{fn}: count 核對一致" if n is not None else f"{fn}: 無可比對容器")
        # 日期/數值 sanity（淺層抽樣前 50 個字串）
        try:
            flat = json.dumps(doc, ensure_ascii=False)[:100000]
            import re as _re
            bad_dates = [d for d in _re.findall(r"\d{4}-\d{2}-\d{2}", flat)[:50]
                         if not _match_iso(d)]
            if bad_dates:
                msgs["WARNING"].append(f"{fn}: 疑似無效日期 {bad_dates[:3]}")
        except Exception:  # noqa: BLE001
            msgs["UNVERIFIED"].append(f"{fn}: sanity 掃描跳過")
    msgs["SKIPPED"].append("MKLAB 專屬規則（EXPECTED 清單/data_rules 48 規則/K線抽樣/已知口徑註記）——Generic Profile 不套用")
    msgs["SKIPPED"].append("prices/kline 等子目錄未掃描（Generic 檢查限 --data-dir 頂層 *.json）")
    return msgs


def _match_iso(s):
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def check_schemas(doc_cache):
    """P2-3-B：重用 schema_validator（不建第二套 Validator）。

    Phase 1 契約對齊後（2026-12-10，PR #103 計畫）：stocks.json ↔ master.schema.json
    已對齊實際格式（1,463 項漂移歸零），驗證結果轉為可信 PASS／UNVERIFIED。

    原三組「既有漂移」的處置：
    ① stocks.json ↔ master.schema.json：Schema 已對齊實際格式（移除從未存在且
       無讀取端的 market/schema_version/updated_at required；item required=[sym,name]；
       price 等 5 欄 type=[number,null] 型別把關）——正常資料 PASS。
    ② etf-meta.json ↔ etf-meta.schema.json：專屬契約已存在；本次將 holdings_status
       與 nullable holdings_asof 納入 required，並接入同一 schema_validator 驗證。
    ③ tw-etf-fees.json ↔ tw-etf-b.schema.json：**錯配移除**（B 尾契約套 fees 檔，
       oneOf 恆 0 命中）→ 保留 NO_SCHEMA。
    """
    msgs = {"PASS": [], "WARNING": [], "UNVERIFIED": [], "ERROR": [], "SKIPPED": []}
    try:
        import schema_validator as sv
    except Exception as e:  # noqa: BLE001
        msgs["ERROR"].append(f"schema_validator import 失敗（{e}）")
        return msgs
    for path, schema_name in (("stocks.json", "master.schema.json"),
                              ("etf-meta.json", "etf-meta.schema.json"),
                              ("etf-holdings.json", "etf-holdings.schema.json")):
        doc = doc_cache.get(path)
        if not isinstance(doc, dict):
            msgs["SKIPPED"].append(f"{path}: 未解析（{schema_name} 跳過）")
            continue
        try:
            schema = sv.load_schema(schema_name)
            errs = sv.validate(doc, schema)
        except Exception as e:  # noqa: BLE001
            msgs["UNVERIFIED"].append(f"{path}: {schema_name} 驗證執行失敗（{str(e)[:80]}）")
            continue
        if errs:
            msgs["UNVERIFIED"].append(
                f"{path}: {schema_name} {len(errs)} 項不符（只記錄不擴大）——前 2: {str(errs[:2])[:160]}")
        else:
            msgs["PASS"].append(f"{path}: {schema_name} 0 錯")
    # tw-etf-fees.json 仍無專屬 Schema；不得將 B 尾 Schema 錯配成 PASS。
    msgs["SKIPPED"].append(
        "tw-etf-fees.json: NO_SCHEMA——尚無專屬契約（原誤配 tw-etf-b.schema.json 已移除，"
        "另案評估建立 fees schema；費率把關現由 test_etf_meta_2026_11_15.py（PR-4 併入） 承擔）")
    msgs["SKIPPED"].append(
        "prices/kline 子目錄：本巡檢 check_schemas 不遞迴讀取；年度 prices 由 QA Gate _sec_prices_quality 全量讀取並套用 price.schema + OHLC 檢查；"
        "個股 kline 未由 price.schema 全量驗證。64,000,000-byte 邊界模式僅適用 EXPECTED 清單中的 check_file 單檔，非 prices/kline 驗證結果。"
    )
    return msgs


if __name__ == "__main__":
    sys.exit(main())

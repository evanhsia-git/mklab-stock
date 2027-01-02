#!/usr/bin/env python3
"""
mklab-stock GitHub Actions 每日資料抓取腳本（Build-Time, 雲端免 key）。

設計原則（用戶最高原則：GitHub-Native / Fork First / 零外部依賴 / 零 secret）：
  - 主源 TWSE OpenAPI（官方、免 key、雲端可達）抓收盤+PE/PB/殖利率+漲跌
  - 次源 TPEX OpenAPI（官方、免 key）抓上櫃/興櫃
  - ROE/ROA/EPS 由 import_official_fundamentals.py 以官方財報（MOPS，累計年化）寫入；股本取自資產負債表
  - 產業分類用 data/industry-codes.json（33 類官方對照）
  - 產出 schema 與 skills/data/skill.md「結構定義」 定義一致，確保歷史銜接
  - Graceful Degradation：單檔失敗不中斷，欄位給 null
  - 休市判斷：TWSE 回傳空/非最新交易日 → 標註跳過

四種模式：
  python skills/data/fetch_data.py daily      # 每日：TWSE+TPEX 收盤+PE/PB/殖利率（快，~2min；財報欄位由 import_official_fundamentals.py 另行更新）
  python skills/data/fetch_data.py weekly     # 每週六：yfinance 補 ROE/ROA（備用、sleep 3s 防 ban，~70min）
  python skills/data/fetch_data.py indices    # 每工作日：yfinance 抓全球指數+代表性 ETF 收盤/漲跌
  python skills/data/fetch_data.py twii       # 每工作日：yfinance 抓 ^TWII K 線 (360 日窗口)

資料來源優先順序：TWSE → TPEX → Yahoo Finance (yfinance) → FinMind（Optional，不再依賴）
"""

import json
import os
import sys
import re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data_rules  # 2026-11-13 共用資料品質規則
import math
import time
import datetime as dt
import urllib.request
import urllib.error
# 站內資料範圍的唯一來源（同目錄）。自帶 os/sys 並動態加路徑，這樣不論是
# `python3 skills/data/xxx.py` 直跑、由其他程式 import、或從別的 cwd 執行，都找得到。
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import scope_rules  # noqa: E402
import market_holidays  # noqa: E402
import compute_periods as _cp  # noqa: E402  # Phase 2：漲跌幅期間單一來源（indices chg_20d 語意）
import session_prices as _sp  # noqa: E402  # 補齊來源缺少的收盤價與昨收
import market_months as _mm  # noqa: E402  # P1／P2 月檔逐日累積的列格式與合併規則
from v2_2_shared_writer import _atomic_write_json as _shared_atomic_write_json, write_month_file  # noqa: E402

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
os.makedirs(OUT, exist_ok=True)
os.makedirs(os.path.join(OUT, "history"), exist_ok=True)


def _atomic_write_json(path, payload, *, indent=None, separators=None):
    """清理 NaN/Infinity 後，交由共用 Shared Writer 以暫存檔原子替換。"""
    sanitizer = globals().get("_sanitize_nan")
    safe_payload = sanitizer(payload) if callable(sanitizer) else payload
    encoded = json.dumps(safe_payload, ensure_ascii=False, allow_nan=False,
                         indent=indent, separators=separators)
    _shared_atomic_write_json(path, None, encoded=encoded)

# ===== 結構化 Log 系統（供 GitHub Actions 留存 + 使用者確認抓取成功）=====
class RunLogger:
    """收集本輪抓取的結構化記錄，最後輸出總結並寫入 data/fetch-log.json。"""
    def __init__(self, mode):
        self.mode = mode
        self.start = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
        self.entries = []  # (level, msg)
        self.stats = {"mode": mode, "success": False, "error": None,
                      "fetched": 0, "written": 0, "skipped": False,
                      "details": {}}

    def log(self, level, msg):
        ts = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%H:%M:%S")
        line = f"[{ts}] {level} {msg}"
        self.entries.append((level, msg))
        print(line, flush=True)

    def info(self, msg):  self.log("INFO", msg)
    def warn(self, msg):  self.log("WARN", msg)
    def error(self, msg): self.log("ERROR", msg)

    def finish(self, success, outcome=None, error=None):
        self.stats["success"] = success
        # 只有明確傳入 outcome 時才更新；None 時保留原有 outcome（不覆蓋既有 daily/其他模式設定）
        if outcome is not None:
            self.stats["outcome"] = outcome  # "success" | "partial" | "failed" | "skipped"
        self.stats["error"] = error
        self.stats["end"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        self.stats["duration_sec"] = round((dt.datetime.now(dt.timezone(dt.timedelta(hours=8))) - self.start).total_seconds(), 1)
        self.stats["start"] = self.start.strftime("%Y-%m-%d %H:%M:%S")
        # 總結報告
        print("", flush=True)
        print("=" * 56, flush=True)
        # 顯示用 outcome：明確傳入者優先，否則沿用 stats 原有值（不破壞既有模式）
        _display_outcome = outcome if outcome is not None else self.stats.get("outcome")
        if _display_outcome == "partial":
            print(f"  ⚠️ 部分完成 | 模式={self.mode}", flush=True)
        elif _display_outcome == "skipped":
            print(f"  ⏭️ 全部跳過 | 模式={self.mode}", flush=True)
        elif success:
            print(f"  ✅ 抓取成功 | 模式={self.mode}", flush=True)
        else:
            print(f"  ❌ 抓取失敗 | 模式={self.mode}", flush=True)
        print(f"  開始: {self.stats['start']}", flush=True)
        print(f"  結束: {self.stats['end']} (耗時 {self.stats['duration_sec']}s)", flush=True)
        print(f"  抓取筆數: {self.stats['fetched']}", flush=True)
        print(f"  寫入筆數: {self.stats['written']}", flush=True)
        if self.stats.get("skipped"):
            print(f"  狀態: 跳過（休市/無資料）", flush=True)
        if error:
            print(f"  錯誤: {error}", flush=True)
        for k, v in self.stats.get("details", {}).items():
            print(f"  - {k}: {v}", flush=True)
        print("=" * 56, flush=True)
        self._write_files()

    def _write_files(self):
        # 單一機器可讀檔案：摘要統計 + 完整過程 log 合併成一份，不再拆成 json/txt 兩份重複內容
        self.stats["log_lines"] = [f"[{l}] {m}" for l, m in self.entries]
        out_path = os.path.join(OUT, "fetch-log.json")
        # 2026-11-26 五組整合：保留其他 job 寫入的 update_state 區塊（Phase 5 P0-1——
        # 本檔原為整份覆寫，會抹掉 update_state.py 記錄的跨 job 狀態）。
        try:
            with open(out_path, encoding="utf-8") as _f:
                _prev = json.load(_f)
        except FileNotFoundError:
            _prev = {}
        except (OSError, ValueError) as e:
            # 舊 fetch-log 無法解析時不得以本次摘要覆寫，否則可能抹掉 update_state。
            LOG.warn(f"fetch-log.json 無法安全讀取，保留原檔、不覆寫本次摘要：{e}")
            return False
        if not isinstance(_prev, dict):
            LOG.warn("fetch-log.json 最外層不是 JSON object，保留原檔、不覆寫本次摘要")
            return False
        if "update_state" in _prev:
            if not isinstance(_prev["update_state"], dict):
                LOG.warn("fetch-log.json 的 update_state 不是 JSON object，保留原檔、不覆寫本次摘要")
                return False
            self.stats["update_state"] = _prev["update_state"]

        # 唯一暫存檔＋fsync＋replace；序列化/寫入失敗時原檔保持不變。
        try:
            _atomic_write_json(out_path, self.stats, indent=2)
        except (OSError, TypeError, ValueError) as e:
            LOG.warn(f"fetch-log.json 原子寫入失敗，原檔保留：{e}")
            return False
        return True


# ===== API 端點 =====
TWSE_DAILY       = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TWSE_BWIBBU      = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_BWIBBU_REPORT = "https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={date}&selectType=ALL&response=json"
TWSE_BALANCE     = data_rules.TWSE_BALANCE_ENDPOINTS  # 2026-11-13：舊值 t187ap05_L 是「月營收」非資產負債表，股本永遠為 0

# TPEX：只保留上櫃 ETF（上櫃一般股票不納入，為本站原始設計；其餘上櫃證券如權證亦不收）
TPEX_DAILY       = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes?l=zh-tw"
TPEX_BWIBBU      = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"  # TPEx 官方個股本益比/殖利率/股價淨值比

# ===== 配置參數 =====
SAFE_MAX = 3000  # 安全上限：上市（一般股票+ETF+其他）+ 上櫃 ETF 合計，實際約 1,500 筆
# 上櫃只保留這些分類：官方 ETF 清單內的 ETF；00 開頭但清單尚未收錄者（新掛牌 ETF，標記 unverified 供人工確認）
TPEX_KEEP_TYPES = ("etf", "unverified")
TPEX_MIN_RAW = 300  # 上櫃原始筆數低於此值視為來源異常（TPEx 主板約千檔）
SCHEMA_VERSION = "1.0.0"
MODE = sys.argv[1] if len(sys.argv) > 1 else "daily"
LOG = RunLogger(MODE)

# ===== 選股原則 =====
# 1. TWSE 上市股票 + ETF（排除期貨/指數/非數字開頭代碼）
# 2. TPEX 只收上櫃 ETF（依官方 ETF 清單判定；上櫃一般股票、權證等一律不收）
# 3. 合併後依市值由大到小排序，取前 SAFE_MAX 筆（上限 SAFE_MAX=3000 筆）
# 4. ETF 以名稱關鍵字識別（ETF|基金|指數|正[0-9]|反[0-9]|槓桿|反向|期貨|配息|高息|優息|收益）
# 5. 停牌/無成交資料保留代碼但 OHLC 設為 null


# ===== 工具函式 =====
# 官方財報／股利欄位（由 import_official_fundamentals.py 寫入），每日重建時必須保留
# 2026-11-10 瘦身：拿掉 9 個「前端與測試都沒讀」的欄位（stocks.json 原始大小約 -20%）。
# 本批移除：company_short、ind_src、fund_period、fund_asof、div_latest_year、
#           last_updated（與 price_asof 完全重複）、high52w、low52w、operating_margin。
# 出處資訊沒有消失：official-fundamentals.json 的 meta 仍有 files／financial_period／
# financial_asof_roc_date／method，產業來源在 data/raw/official/ 的原始檔與 industry-codes.json。
# operating_margin 仍完整保留在 official-fundamentals.json（只是不再複製進 stocks.json）。
OFFICIAL_KEYS = ["listing_date", "roe_off", "roa_off", "eps_off", "fund_src",
                 "gross_margin", "net_margin", "debt_ratio",
                 "div_cash_latest", "div_streak_years", "div_years_available"]

def keep_record(code):
    """過濾機制：只留數字開頭、長度<=6 的上市/上櫃/ETF 代號。
    排除：期貨(TXF)/指數(TWII)等非數字開頭、異常長度。
    允許 ETF 代號（數字開頭，可能含字母尾碼，如 00679B）。"""
    if not code:
        return False
    if not re.match(r'^\d', code):
        return False
    # 移除字母尾碼後檢查長度
    numeric_part = re.match(r'^(\d+)', code)
    if numeric_part and len(numeric_part.group(1)) > 6:
        return False
    return True


def load_etf_reference():
    """官方 ETF 清單（etf-meta.json + etf-supplement.json）：ETF 判定的唯一依據，不用名稱關鍵字。"""
    ref = set()
    for fn in ("etf-meta.json", "etf-supplement.json", "reference/etf-classification-overrides.json"):
        fp = os.path.join(OUT, fn)
        if os.path.exists(fp):
            try:
                ref |= {e["sym"] for e in json.load(open(fp, encoding="utf-8")).get("etfs", [])}
            except (OSError, json.JSONDecodeError, KeyError):
                LOG.warn(f"{fn} 讀取失敗，ETF 清單可能不完整")
    return ref


def classify_security(sid, etf_ref):
    """使用 scope_rules 單一分類規則；非 allowlist U 尾在任何 ETF 形狀判斷前排除。"""
    return scope_rules.classify_security(sid, etf_ref)


# Phase 10.2：recompute_meta 統一遷入 data_rules（純函式，含 None→'null' 鍵正規化 #313）
recompute_meta = data_rules.recompute_meta


def load_codes():
    path = os.path.join(OUT, "industry-codes.json")
    if not os.path.exists(path):
        return {}, "其他等"
    d = json.load(open(path, encoding="utf-8"))
    return d.get("codes", {}), d.get("fallback", "其他等")


def fetch_json(url, timeout=60, attempts=5):
    """抓 JSON，附重試與完整性檢查。

    注意：上櫃全量收盤檔約 5MB，經常在傳輸中被截斷（IncompleteRead）。
    - 不採用截斷後的 partial bytes（即使剛好是合法 JSON 也可能少了後半資料）。
    - Content-Length 僅作為警告參考（TWSE/TPEX 伺服器標頭可能不精確），不以此拒絕回應。
    - 真正的完整性保護靠 json.loads：截斷後的 bytes 無法解析為完整 JSON。
    - 要求 identity 編碼，避免伺服器回傳壓縮內容時長度比對失真。
    - 全部重試失敗才拋出例外，由呼叫端決定是否沿用前次有效資料。
    """
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "mklab-stock/1.0",
                                                       "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                expected = r.headers.get("Content-Length")
            if expected is not None and int(expected) != len(raw):
                LOG.warn(f"Content-Length 不符（標頭={expected}, 實際={len(raw)}），嘗試解析 JSON 驗證完整性")
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:          # JSON 截斷或損壞
            last = e
            LOG.warn(f"JSON 解析失敗（第 {i+1}/{attempts} 次）{url}: {e}")
            if i + 1 < attempts:
                time.sleep(min(30, 5 * (i + 1)))  # 退避：5s、10s、15s、20s
        except Exception as e:          # IncompleteRead / URLError / timeout
            last = e
            LOG.warn(f"下載失敗（第 {i+1}/{attempts} 次）{url}: {e}")
            if i + 1 < attempts:
                time.sleep(min(30, 5 * (i + 1)))  # 退避：5s、10s、15s、20s
    raise last


TWSE_ETF_BASIC = "https://openapi.twse.com.tw/v1/opendata/t187ap47_L"


def refresh_etf_shares(path, fetch=None):
    """以證交所基金基本資料更新 etf-shares.json 的上市 ETF 發行單位數，回傳更新檔數。

    單位數隨申購贖回每日變動，沿用舊值會讓 ETF 市值失準。來源失敗或筆數異常時保留既有檔案；
    單位數空白或為 0 的個別 ETF 保留舊值。上櫃 ETF 不在此來源內，原樣保留。"""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        rows = (fetch or fetch_json)(TWSE_ETF_BASIC, attempts=2)
        etf = doc["etf"]
        units = {}
        for r in rows:
            sym = str(r.get("基金代號") or "").strip()
            raw = str(r.get("發行單位數/轉換數") or "").replace(",", "").strip()
            if scope_rules.in_scope(sym) and raw.isdigit() and int(raw) > 0:
                units[sym] = (int(raw), r)
        known = sum(1 for v in etf.values() if v.get("market") == "TWSE" and v.get("shares_stock"))
        if len(units) < known * 0.8:
            raise ValueError(f"僅 {len(units)} 檔有單位數，少於既有 {known} 檔的八成")
    except Exception as e:  # noqa: BLE001 — 補充資料失敗不阻擋行情更新
        LOG.warn(f"ETF 發行單位數更新失敗，沿用既有資料：{e}")
        return 0
    for sym, (n, r) in units.items():
        etf.setdefault(sym, {}).update({
            "name": r.get("基金簡稱") or "", "full_name": r.get("基金中文名稱") or "", "market": "TWSE",
            "shares": n // 1000, "unit": "張", "shares_stock": n, "source_url": TWSE_ETF_BASIC})
    doc["etf"] = dict(sorted(etf.items()))
    doc["updated"] = _taipei_today().isoformat()
    _atomic_write_json(path, doc, indent=2)
    LOG.info(f"ETF 發行單位數已更新 {len(units)} 檔")
    return len(units)


def _fetch_mis_etf():
    """證交所基本市況報導 all_etf.txt 原始列（上市與上櫃 ETF 同一份），與淨值更新同一來源。"""
    import fetch_etf_nav
    req = urllib.request.Request(fetch_etf_nav.URL, headers=fetch_etf_nav.HEADERS)
    with urllib.request.urlopen(req, timeout=40) as r:
        doc = json.loads(r.read().decode("utf-8"))
    return [row for group in doc.get("a1", []) for row in group.get("msgArray", [])]


def refresh_tpex_etf_shares(path, syms, fetch=None):
    """以證交所基本市況報導的「已發行受益權單位數」更新上櫃 ETF，回傳更新檔數。

    證交所基金基本資料（refresh_etf_shares）只有上市 ETF；本來源補上櫃部分。
    來源失敗或有值檔數不到八成時保留既有檔案，不寫入部分結果。"""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        etf, units = doc["etf"], {}
        for r in (fetch or _fetch_mis_etf)():
            sym = str(r.get("a") or "").strip().upper()
            n = _mi_num(r.get("c"))
            if sym in syms and n and n > 0:
                units[sym] = (round(n), str(r.get("b") or "").strip())
        if len(units) < len(syms) * 0.8:
            raise ValueError(f"僅 {len(units)}/{len(syms)} 檔有單位數")
    except Exception as e:  # noqa: BLE001 — 補充資料失敗不阻擋行情更新
        LOG.warn(f"上櫃 ETF 發行單位數更新失敗，沿用既有資料：{e}")
        return 0
    for sym, (n, name) in units.items():
        rec = etf.setdefault(sym, {"name": name, "full_name": ""})
        rec.update({"market": "TPEx", "shares": n // 1000, "unit": "張", "shares_stock": n,
                    "source_url": "https://mis.twse.com.tw/stock/data/all_etf.txt"})
    doc["etf"] = dict(sorted(etf.items()))
    doc["updated"] = _taipei_today().isoformat()
    doc["source"] = ("上市：TWSE openapi t187ap47_L 發行單位數；上櫃：TWSE 基本市況報導 all_etf.txt "
                     "已發行受益權單位數（皆為官方資料）")
    doc["note"] = "ETF 市值（元）= 收盤價 × shares_stock，由 fetch_data.py 計算；外幣計價級別不計台幣市值。"
    _atomic_write_json(path, doc, indent=2)
    LOG.info(f"上櫃 ETF 發行單位數已更新 {len(units)} 檔")
    return len(units)


def etf_market_cap(sid, close, shares, net_assets_100m=None):
    """ETF 市值（新台幣）＝收盤 × 發行單位數。無法計算、外幣計價，或與官方淨資產偏離超過 3 倍 → None。"""
    if not close or not shares or data_rules.is_foreign_currency_etf(sid):
        return None
    mc = round(close * shares)
    if net_assets_100m and net_assets_100m > 0 and abs(mc / 1e8 - net_assets_100m) / net_assets_100m > 3.0:
        LOG.info(f"ETF {sid} 市值 {mc / 1e8:.1f} 億與淨資產 {net_assets_100m:.1f} 億偏離超過 3 倍，標記為缺失")
        return None
    return mc


def parse_date(roc_str):
    roc = int(roc_str[:3])
    y = roc + 1911
    md = roc_str[3:]
    return f"{y}-{md[:2]}-{md[2:]}"


# ===== 快照滯後備援（2026-12-04，Ivan 反映 12-03 資料落後一整天）=====
# 根因：STOCK_DAY_ALL 是「最新交易日」快照，但 TWSE OpenAPI 的快照重灌可能滯後
# （實測 12-03 收盤後 12+ 小時仍回 12-02；同一時間 MI_INDEX 指定日期查詢卻已有
#   12-03 完整行情——1395 筆個股 OHLC＋停牌記錄）。12-03 的 4 個班全部只抓到 12-02。
MI_INDEX_URL = "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={d}&type=ALLBUT0999"
_SIGN_RE = re.compile(r">(X|\+|-)<")


def _mi_num(v):
    if v in (None, "", "-", "--"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except (ValueError, TypeError):
        return None


def _mi_index_rows(d_iso):
    """抓 TWSE MI_INDEX 指定日行情（type=ALLBUT0999 的個股表，千筆級），
    轉成 STOCK_DAY_ALL 同構 dict 供主流程沿用；無資料（休市/尚未公告）回 None。"""
    raw = fetch_json(MI_INDEX_URL.format(d=d_iso.replace("-", "")), timeout=90, attempts=2)
    if not isinstance(raw, dict) or raw.get("stat") != "OK":
        return None
    rows = None
    for t in (raw.get("tables") or []):
        data = t.get("data") or []
        if len(data) > 500:  # 個股表（約 1,400 筆）；指數/統計表皆 < 200 筆
            rows = data
    if not rows:
        return None
    out = []
    for r in rows:
        code = str(r[0]).strip()
        if not keep_record(code):
            continue
        m = _SIGN_RE.search(str(r[9])) if len(r) > 9 else None
        sign = m.group(1) if m else ""
        diff = _mi_num(r[10]) if len(r) > 10 else None
        if sign == "-":
            diff = -diff if diff is not None else None
        elif sign != "+" and diff != 0 or sign == "X":
            diff = None  # X=無比價（除權息、恢復交易等）；符號空白且價差 0.00 是平盤，保留 0
        out.append({
            "Code": code, "Name": str(r[1]).strip(),
            "TradeVolume": _mi_num(r[2]), "TradeValue": _mi_num(r[4]),
            "OpeningPrice": _mi_num(r[5]), "HighestPrice": _mi_num(r[6]),
            "LowestPrice": _mi_num(r[7]), "ClosingPrice": _mi_num(r[8]),
            "Change": diff,
            "Date": d_iso.replace("-", ""),
        })
    return out or None


def load_existing_stocks():
    """前次值（ROE/ROA/EPS/market_cap 等不直接抓的欄位）。

    取自六大領域新檔；舊總表 stocks.json 較新、新檔讀不到或 MKLAB_STOCKS_SOURCE=old 時沿用舊總表。"""
    import stock_list  # 延後匯入：stock_list → build_summary → 本模組
    try:
        return {s["sym"]: s for s in stock_list.load(os.path.dirname(OUT)).get("stocks", [])}
    except Exception as e:  # noqa: BLE001 — 讀不到前次值只影響沿用欄位
        LOG.warn(f"前次值讀取失敗：{e}")
        return {}


# ===== TWSE BWIBBU (PE/PB/殖利率) =====
def fill_zero_yield(out, date="", fetch=None):
    """殖利率空白者以證交所「個股日殖利率」報表核對；官方明載 0.00（近一年未配息）才填 0.0，回傳填入檔數。

    OpenAPI 對未配息的公司給空白，與「沒有資料」無法區分；報表明確列出 0.00。
    date＝YYYYMMDD，與 OpenAPI 同一天；報表抓取失敗則維持空白。"""
    blank = [sid for sid, v in out.items() if v.get("div") is None]
    if not blank:
        return 0
    try:
        doc = (fetch or fetch_json)(TWSE_BWIBBU_REPORT.format(date=date), timeout=60, attempts=2)
        fields = doc["fields"]
        code, dy = fields.index("證券代號"), fields.index("殖利率(%)")
        zero = {str(r[code]).strip() for r in doc["data"] if str(r[dy]).strip() == "0.00"}
    except Exception as e:  # noqa: BLE001 — 補充資料失敗不阻擋行情更新
        LOG.warn(f"殖利率報表核對失敗，未配息者維持空白：{e}")
        return 0
    filled = [sid for sid in blank if sid in zero]
    for sid in filled:
        out[sid]["div"] = 0.0
    return len(filled)


def fetch_bwibbu():
    """抓 TWSE 本益比/淨值比/殖利率，回傳 {sid: {pe, pb, div}}。失敗回傳 None（graceful）。"""
    try:
        raw = fetch_json(TWSE_BWIBBU, timeout=60)
        if not isinstance(raw, list):
            return None
        out = {}
        for r in raw:
            sid = str(r.get("Code", "")).strip()
            if not sid:
                continue
            def _f(k):
                v = r.get(k)
                if v in (None, "", "-"):
                    return None
                try:
                    return float(v)
                except (ValueError, TypeError):
                    return None
            out[sid] = {"pe": _f("PEratio"), "pb": _f("PBratio"),
                        "div": _f("DividendYield")}
        day = parse_date(str(raw[0]["Date"])).replace("-", "") if raw and raw[0].get("Date") else ""
        LOG.info(f"殖利率：官方明載未配息 {fill_zero_yield(out, day)} 檔，填 0")
        return out
    except Exception as e:
        LOG.warn(f"BWIBBU 抓取失敗（沿用前次 PE/PB/殖利率，不中斷）：{e}")
        return None


# ===== TWSE 資產負債表 (股本) =====
def fetch_balance_sheet():
    """抓 TWSE 資產負債表（t187ap07_L_* 各業別），回傳 {sid: {capital_stock(元)}}。
    2026-11-13 修正：舊端點 t187ap05_L 為月營收表，沒有股本欄位，導致股本/市值全部為 0。
    股本欄位單位為仟元，統一換算為新台幣元（data_rules.balance_capital_to_twd）。
    任一端點失敗只略過該端點；全部失敗回傳空 dict（不中斷，但 qa_gate 會以 CAPITAL_ZERO 阻擋發布）。"""
    out = {}
    fails = 0
    for url in TWSE_BALANCE:
        try:
            raw = fetch_json(url, timeout=60)
            if not isinstance(raw, list):
                fails += 1
                continue
            for r in raw:
                sid = str(r.get("公司代號", "")).strip()
                if not sid or not keep_record(sid):
                    continue
                cap = data_rules.balance_capital_to_twd(_to_num(r.get(data_rules.BALANCE_CAPITAL_KEY)))
                if cap:
                    out[sid] = {"capital_stock": cap}
        except Exception as e:
            fails += 1
            LOG.warn(f"資產負債表端點失敗（略過）：{url.rsplit('/', 1)[-1]} {e}")
    LOG.info(f"資產負債表取得 {len(out)} 檔股本（失敗端點 {fails}/{len(TWSE_BALANCE)}）")
    # 單位保險絲：換算後股數不合理 → 整批丟棄（寧缺勿錯），qa_gate 會以 CAPITAL_ZERO 擋下
    if out and not data_rules.capital_unit_plausible([v["capital_stock"] for v in out.values()]):
        LOG.error("資產負債表股本換算後股數不合理（單位疑似錯誤），整批不採用")
        return {}
    return out


# ===== TWSE 上市公司基本資料 (股本，主要來源) =====
def fetch_company_capital():
    """抓上市公司基本資料 t187ap03_L 的「實收資本額」→ {sid: {capital_stock(元)}}。

    2026-11-13 修正：股本的主要來源。t187ap07_L_* 資產負債表只收「該期別已申報」者
    （實測 752/1,099；台積電 2330、富邦金 2881 等都不在內），覆蓋率不足；本端點涵蓋
    全部上市公司，且「實收資本額」單位已是新台幣元，沒有仟元換算的單位風險。
    實測 2330 = 259,323,700,670 元（2,593 億元）。

    同一份資料另有「已發行普通股數」，是市值的正確輸入（見 data_rules.market_cap_from_shares）：
    台股面額有 0.5／1／2.5／5 元與無面額，用 股本÷10 推股數會算錯 32 檔（最大差 20 倍）。"""
    out = {}
    try:
        raw = fetch_json(data_rules.TWSE_COMPANY_INFO_ENDPOINT, timeout=60)
        if isinstance(raw, list):
            for r in raw:
                sid = str(r.get("公司代號", "")).strip()
                if not sid or not keep_record(sid):
                    continue
                cap = data_rules.company_capital_to_twd(_to_num(r.get(data_rules.COMPANY_CAPITAL_KEY)))
                shares = _to_num(r.get(data_rules.COMPANY_SHARES_KEY))
                if shares is not None and shares <= 0:
                    shares = None
                if cap or shares:
                    out[sid] = {"capital_stock": cap, "shares": shares,
                                "ind_code": str(r.get("產業別") or "").strip(),
                                "listed": str(r.get("上市日期") or "").strip()}
        LOG.info(f"公司基本資料取得 {len(out)} 檔（股本＋已發行股數，單位：元／股）")
    except Exception as e:
        LOG.warn(f"公司基本資料端點失敗（略過）：{e}")
    if out and not data_rules.capital_unit_plausible([v["capital_stock"] for v in out.values()]):
        LOG.error("公司基本資料股本換算後股數不合理（單位疑似錯誤），整批不採用")
        return {}
    return out


_to_num = _mi_num


def fill_company_basics(row, info, codes, fallback):
    """前次快照缺產業別時，用公司基本資料補上產業別與上市日期；回傳新的 dict，不改原物件。

    新掛牌個股首日常不在基本資料內，而財報 CSV 一個月才抓一次，不補會在寬限期滿後擋下整班更新。"""
    code, listed = (info or {}).get("ind_code"), (info or {}).get("listed", "")
    if not row or row.get("ind") or not code:
        return row
    row = {**row, "ind": codes.get(code.zfill(2), fallback)}
    if not row.get("listing_date") and len(listed) == 8 and listed.isdigit():
        row["listing_date"] = f"{listed[:4]}-{listed[4:6]}-{listed[6:]}"
    return row


# ===== TPEX BWIBBU (上櫃 PE/PB/殖利率) =====
def fetch_tpex_bwibbu():
    """抓 TPEX 本益比/淨值比/殖利率，回傳 {sid: {pe, pb, div}}。失敗回傳 None（與「來源正常但該股無資料」區分）。
    注意：TPEX 新 API 可能只有 PE ratio，PB/Div 可能需另一端點。"""
    try:
        raw = fetch_json(TPEX_BWIBBU, timeout=60)
        if not isinstance(raw, list) or not raw:
            raise ValueError("TPEx PERatio API 回傳非陣列或空陣列")
        out = {}
        for r in raw:
            if not isinstance(r, dict):
                continue
            sid = str(r.get("SecuritiesCompanyCode", "")).strip()
            if not sid:
                continue
            def _f(k):
                v = r.get(k)
                if v in (None, "", "-", "--"):
                    return None
                try:
                    return float(str(v).replace(",", ""))
                except (ValueError, TypeError):
                    return None
            out[sid] = {"pe": _f("PriceEarningRatio"),
                        "pb": _f("PriceBookRatio"),
                        "div": _f("YieldRatio")}
        if not out:
            raise ValueError("TPEx PERatio API 有回應但找不到 SecuritiesCompanyCode")
        LOG.info(f"TPEX PERatio API schema=valid、取得 {len(out)} 檔 PE/PB/殖利率")
        return out
    except Exception as e:
        LOG.warn(f"TPEX BWIBBU 抓取失敗（沿用前次 PE/PB/殖利率，不中斷）：{e}")
        return None


# ===== TPEX 每日收盤 =====
def fetch_tpex_daily():
    """抓 TPEX 每日收盤，回傳 list of dict（同 TWSE 格式）。失敗回傳空 list。"""
    try:
        raw = fetch_json(TPEX_DAILY, timeout=120, attempts=5)   # 全量約 5MB，傳輸中常被截斷，多給幾次重試
        if not isinstance(raw, list):
            return []
        LOG.info(f"TPEX 每日收盤取得 {len(raw)} 筆原始資料")
        return raw
    except Exception as e:
        LOG.warn(f"TPEX 每日收盤抓取失敗：{e}")
        return []


# ===== yfinance ROE/ROA（備用、每週跑）=====
def _sanitize_nan(obj):
    """遞迴把 NaN/Infinity 換成 None，避免 json.dump 寫出不合法的 JSON token（如 NaN、Infinity）。
    Python 的 json 模組預設會把 float('nan') 原樣寫成沒加引號的 NaN，是合法的 Python 但不是合法的 JSON，
    瀏覽器端 JSON.parse() 會直接整份失敗。這是最後一道防線：不管前面哪個計算式漏接了 NaN，
    寫檔前都會在這裡被攔下來，避免單一壞值拖垮整份資料檔。"""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _sanitize_nan(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_nan(v) for v in obj]
    return obj


def _strip_nulls(obj):
    """遞迴移除 dict 中值為 None 的欄位（Option A 瘦身：省略 null 欄位）。
    只移除 dict 的 None 值鍵；list 內的 None 元素保留（避免誤刪資料）。
    注意：只應作用於 stocks.json 的 stocks 陣列（每筆獨立 dict），
    不應作用於 meta（其 None 值是語意的一部分，如 price_asof_counts 的計數）。"""
    if isinstance(obj, dict):
        return {k: _strip_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_strip_nulls(v) for v in obj]
    return obj


def snapshot_completeness(stocks, trade_date, prev_syms=None, source_status=None):
    """相容匯出：實際規則集中於 data_rules.snapshot_completeness。"""
    return data_rules.snapshot_completeness(
        stocks, trade_date, prev_syms=prev_syms, source_status=source_status)


def _strip_row_nulls(rows):
    """對 stocks 陣列逐筆套用省略 null，但保留 QA gate 要求的必備欄位。
    QA gate（skills/qa-gate/qa_gate.py）對每筆 row 強制要求
    {sym, name, price, open, high, low, volume} 必須存在，缺任一即 BLOCK DEPLOY。
    停牌股 price／open／high／low／volume 為 null 時仍必須保留欄位本身。
    只有 row 這一層套用白名單；巢狀結構（如 adj）仍照常省略 null。"""
    REQUIRED = ("sym", "name", "price", "open", "high", "low", "volume")
    out = []
    for r in rows:
        out.append({k: (_strip_nulls(v) if isinstance(v, (dict, list)) else v)
                    for k, v in r.items() if v is not None or k in REQUIRED})
    return out


def fetch_yfinance_roe(sym_list):
    """yfinance 抓 ROE/ROA（免 key）。每檔 sleep 3s 防 ban。回傳 {sym: {roe, roa}}"""
    try:
        import yfinance as yf
    except ImportError:
        print("[weekly] yfinance 未安裝，跳過 ROE/ROA")
        return {}
    out = {}
    for i, sym in enumerate(sym_list):
        try:
            t = yf.Ticker(f"{sym}.TW")
            bs = t.balance_sheet
            is_ = t.income_stmt
            if bs is None or bs.empty or is_ is None or is_.empty:
                continue
            col = bs.columns[0]
            equity = bs.loc["Stockholders Equity", col] if "Stockholders Equity" in bs.index else None
            ni = is_.loc["Net Income", col] if "Net Income" in is_.index else None
            ta = bs.loc["Total Assets", col] if "Total Assets" in bs.index else None
            rec = {}
            if equity and ni and equity != 0 and not (math.isnan(equity) or math.isnan(ni)):
                v = round(ni / equity * 100, 2)
                if not math.isnan(v) and not math.isinf(v):
                    rec["roe"] = v
            if ta and ni and ta != 0 and not (math.isnan(ta) or math.isnan(ni)):
                v = round(ni / ta * 100, 2)
                if not math.isnan(v) and not math.isinf(v):
                    rec["roa"] = v
            if rec:
                out[sym] = rec
        except Exception as e:
            print(f"  [weekly] {sym} 失敗: {e}")
        if (i + 1) % 50 == 0:
            print(f"  [weekly] 進度 {i+1}/{len(sym_list)}")
        time.sleep(3)  # 防 ban：每檔間隔 3 秒
    return out


# ===== 主流程：每日抓取 =====
def _taipei_today():
    """Return the current calendar date in the project's Asia/Taipei market timezone."""
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()


def _load_trade_calendar_days():
    """讀既有官方代理交易日曆 data/reference/trade-calendar.json 的 tw.trading_days。

    與 scripts/database_audit.py 同一資料來源（單一來源）；讀取失敗回 []，
    呼叫端退回工作日推導並在證據標明 fallback，不得假裝日曆已知。"""
    try:
        with open(os.path.join(OUT, "reference", "trade-calendar.json"), encoding="utf-8") as f:
            doc = json.load(f)
        days = (doc.get("tw") or {}).get("trading_days") or []
        return sorted(str(d)[:10] for d in days if d)
    except Exception:
        return []


def _resolve_trade_day(candidate, cal_days):
    """候選日（已剔週末/收盤調整）對交易日曆解析：

    - 日曆涵蓋範圍內：取 ≤ 候選日的最近交易日（國定假日被跳過）→ "trade-calendar"
    - 日曆未涵蓋（候選日 > 日曆末日，曆下次延伸前無法證明是否假日）：
      沿用工作日推導並標 "weekday-fallback"（證據可見，不宣稱已知交易日）。
    與 update_state._last_workday('tw') 共用同一份日曆檔、同一解析規則。"""
    if cal_days and cal_days[0] <= candidate <= cal_days[-1]:
        earlier = [d for d in cal_days if d <= candidate]
        if earlier:
            return earlier[-1], "trade-calendar"
    return candidate, "weekday-fallback"


def _expected_trade_day_full(now=None):
    """最近已完成交易日（台股）：13:30 收盤前不算今日，週末往前找工作日，
    再以官方代理交易日曆解析國定假日（見 _resolve_trade_day）。
    回傳 (date_iso, source)。與 update_state._last_workday('tw') 同語意
    （兩處獨立實作共用同一日曆資料檔，任一處變更須同步另一處）。"""
    tz = dt.timezone(dt.timedelta(hours=8))
    now = (now.astimezone(tz) if now else dt.datetime.now(tz))
    d = now.date()
    if (now.hour + now.minute / 60) < 13.5:
        d -= dt.timedelta(days=1)
    holidays = market_holidays.load("tw")   # 與 update_state 同一份休市表
    while d.weekday() >= 5 or d.isoformat() in holidays:
        d -= dt.timedelta(days=1)
    return _resolve_trade_day(d.isoformat(), _load_trade_calendar_days())


def _expected_trade_day(now=None):
    return _expected_trade_day_full(now)[0]


def _classify_outcome(markets, *, failed=False, blocked=False, official_pending=False):
    """依逐市場證據分級 outcome 並回傳 (outcome, reason)。

    - failed：來源硬失敗或品質驗證阻擋
    - complete：兩市場皆通過完整性判定
    - partial：僅一市場 complete；或任一市場已有部分目標日資料（hit>0）
      或存在已確認待補缺口但未達 complete
    - deferred：兩市場皆無目標日資料，且有明確官方未發布證據
      （official_pending：來源成功回應但官方最新日期 < 目標交易日）
    - 無官方未定稿證據時不得虛構 deferred：保守列 partial 並保留原因。
    """
    n_complete = sum(1 for m in markets.values() if m["status"] == "complete")
    any_hit = any(m["rows_on_target"] > 0 for m in markets.values())
    if failed or blocked:
        return "failed", "來源硬失敗或品質驗證阻擋"
    if n_complete == 2:
        return "complete", "兩市場完整性判定通過"
    if n_complete == 1:
        return "partial", "僅一市場完整，另一市場待補"
    if any_hit:
        return "partial", "已有部分目標日資料但未達完整（各市場 pending）"
    if official_pending:
        return "deferred", "官方資料尚未發布（來源最新日期早於目標交易日）"
    return "partial", "無官方未定稿證據，保守列 partial（待確認缺口）"


def _trade_day_outcome(stocks, target_date, *, failed=False, blocked=False,
                       official_pending=False, failed_market=None, unattempted=()):
    """依「資料最終狀態」判定交易日完整性 outcome（Phase A，與本次 written 筆數無關）。

    逐市場完整判定（分類達標沿用 data_rules.snapshot_completeness 的 blocked 政策：
    僅「上市個股」「上市ETF」為 0 才阻擋；上櫃兩類（含本母體全為 ETF 的 TPEX）
    為 0 僅警告不阻擋，故 TPEX 以 pending_rows==0 為主要門檻）。
    逐標的分類（每筆必入一類，不默認排除）：
    - hit（rows_on_target）：price_asof == target_date 且價格有效
      （沿用 data_rules 既有有效價格規則：數值、非 bool、finite、>0；
      日期已更新但價格缺值不得計入達標）
    - excluded_suspended：trading_status == "suspended"（明確停牌證據，
      停牌沿用行保留 last_close/自身 price_asof 的既有邏輯不變；
      price 缺值本身不構成停牌證據）
    - excluded_no_history：經 data_rules.classify_new_listing_market_data
      證明為新上市尚無歷史價格（NEW_LISTED_NO_PRICE / PRE_LISTING，
      依據 listing_date 與目標日的成熟度契約）；無 listing_date 等證據不足者不得排除
    - pending_rows：其餘一切未達標（舊價未更新、目標日價格缺值、無證據排除者）；
      少量新資料不得構成 complete，必須 pending_rows == 0。
    - complete：hit>0、最新日期==target、pending_rows==0 且分類政策達標
    - 分級細則見 _classify_outcome：deferred 僅於 official_pending 證據成立時
      （來源成功回應但官方最新日期 < 目標日）；兩市場皆有部分目標日資料
      但各有 pending 屬 partial；無證據時保守 partial，不虛構 deferred。
    - failed：來源硬失敗或 snapshot_completeness 阻擋（blocked）
    - 市場 status 詞彙（B1）：complete / partial / deferred / failed / unattempted
      （failed_market／unattempted 由呼叫端在 TWSE 早期出口標記；其餘依證據計算）
    已完成資料重跑（written=0）只要 stocks 狀態完整仍判 complete。
    回傳 (outcome, markets 證據 dict)。"""
    def _valid_price(v):
        # 沿用 data_rules 既有有效收盤價規則（classify_new_listing_market_data 的
        # valid_close 同式）：數值、非 bool、finite、>0。不另行放寬。
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v) and v > 0)

    try:
        _target_d = dt.date.fromisoformat(str(target_date)[:10]) if target_date else None
    except ValueError:
        _target_d = None

    def _ev(src):
        rows = [s for s in stocks if s.get("source") == src]
        dates = [str(s.get("price_asof") or "")[:10] for s in rows if s.get("price_asof")]
        latest = max(dates) if dates else None
        hit_rows = []
        pending_symbols = []
        excluded_suspended = excluded_no_history = pending = 0
        for s in rows:
            if s.get("trading_status") == "suspended":
                excluded_suspended += 1       # 明確停牌證據（last_close 保留邏輯不變）
                continue
            d = str(s.get("price_asof") or "")[:10]
            if target_date and d == target_date and _valid_price(s.get("price")):
                hit_rows.append(s)
                continue
            # 未達標：只有具備新上市證據者可排除，其餘（含目標日價格缺值）一律待補
            cls = None
            if _target_d is not None:
                cls = data_rules.classify_new_listing_market_data(
                    s.get("listing_date"), s.get("price"), s.get("price_asof"),
                    _target_d, trading_status=s.get("trading_status"))
            if cls in ("NEW_LISTED_NO_PRICE", "PRE_LISTING"):
                excluded_no_history += 1
            else:
                pending += 1
                pending_symbols.append({
                    "sym": str(s.get("sym") or ""),
                    "name": str(s.get("name") or ""),
                    "price_asof": d or None,
                    "reason": ("missing_close" if d == target_date
                               else "stale_or_missing_date"),
                })
        cats = {"上市個股": 0, "上市ETF": 0, "上櫃個股": 0, "上櫃ETF": 0}
        for s in hit_rows:
            key = ("上市" if s.get("source") == "TWSE" else "上櫃") + (
                "ETF" if s.get("security_type") in ("etf", "unverified") else "個股")
            if key in cats:
                cats[key] += 1
        if src == "TWSE":
            cats_ok = cats["上市個股"] > 0 and cats["上市ETF"] > 0
        else:
            # 上櫃分類依 snapshot_completeness 既有政策僅警告不阻擋
            # （本母體 TPEX 全為上櫃ETF）；完整性由 pending_rows==0 把關。
            cats_ok = True
        complete = (bool(target_date) and len(hit_rows) > 0 and latest == target_date
                    and pending == 0 and cats_ok)
        # B1 市場狀態詞彙：complete / partial / deferred / failed / unattempted
        # （unattempted=本次執行根本未嘗試該市場，如 TWSE 硬失敗出口的 TPEX；
        #   failed=已嘗試但硬失敗/零證據；deferred=已嘗試且來源最新日期落後目標日；
        #   partial=已嘗試且有部分證據但未完整。整體 outcome 仍由 _classify_outcome
        #   依 failed/blocked/official_pending 分級——市場標籤僅為證據呈現，
        #   且 complete 門檻不變：unattempted 永不計入 complete。）
        if src in unattempted:
            mstatus = "unattempted"
        elif src == failed_market:
            mstatus = "failed"
        elif complete:
            mstatus = "complete"
        elif hit_rows:
            mstatus = "partial"
        elif latest is None:
            mstatus = "failed"
        elif target_date and latest < target_date:
            mstatus = "deferred"
        else:
            mstatus = "partial"
        pending_symbols.sort(key=lambda item: item["sym"])
        return {"data_as_of": latest, "rows_on_target": len(hit_rows),
                "rows_total": len(rows), "pending_rows": pending,
                "pending_symbols": pending_symbols,
                "excluded_suspended": excluded_suspended,
                "excluded_no_history": excluded_no_history,
                "status": mstatus}
    markets = {"TWSE": _ev("TWSE"), "TPEX": _ev("TPEX")}
    outcome, _reason = _classify_outcome(
        markets, failed=failed, blocked=blocked, official_pending=official_pending)
    return outcome, markets


def _record_outcome(stocks, *, failed=False, blocked=False, official_snapshot_date=None,
                    reason=None, failed_market=None, unattempted=()):
    """將 outcome/markets/target_trade_date 寫入本輪 LOG.stats（供 fetch-log 與
    update_state record 彙總、daily-update Job Summary 顯示）。

    official_snapshot_date：本輪主源實際回傳的官方快照日期（trade_date）。
    來源成功走到正常流程且該日期早於目標交易日 = 官方目標日資料未發布的
    明確證據（official_pending）；未傳入（如硬失敗出口）不產生 deferred 證據。
    failed_market/unattempted（B1）：TWSE 早期硬失敗出口標記——TWSE=failed、
    本次未嘗試的 TPEX=unattempted（執行隔離證據，不得冒充已嘗試）。"""
    target, target_source = _expected_trade_day_full()
    official_pending = bool(official_snapshot_date
                            and str(official_snapshot_date)[:10] < target)
    outcome, markets = _trade_day_outcome(
        stocks or [], target, failed=failed, blocked=blocked,
        official_pending=official_pending, failed_market=failed_market,
        unattempted=unattempted)
    _outcome, _cls_reason = _classify_outcome(
        markets, failed=failed, blocked=blocked, official_pending=official_pending)
    LOG.stats["outcome"] = outcome
    LOG.stats["outcome_reason"] = reason or _cls_reason
    LOG.stats["target_trade_date"] = target
    LOG.stats["target_source"] = target_source
    LOG.stats["markets"] = markets
    LOG.info(f"交易日完整性 outcome={outcome}（目標交易日 {target}，來源 {target_source}；"
             f"TWSE 達標 {markets['TWSE']['rows_on_target']}、待補 {markets['TWSE']['pending_rows']}；"
             f"TPEX 達標 {markets['TPEX']['rows_on_target']}、待補 {markets['TPEX']['pending_rows']}）")
    return outcome


def run_daily():
    codes, fallback = load_codes()
    stamp = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    LOG.info(f"Actions 基準日 {stamp}")

    # 1) TWSE 每日收盤（主源）
    try:
        twse_raw = fetch_json(TWSE_DAILY)
    except Exception as e:
        LOG.error(f"TWSE 抓取失敗：{e}（可能休市/網路異常，不寫入）")
        _record_outcome([], failed=True, failed_market="TWSE", unattempted=("TPEX",))
        LOG.finish(False, error=f"TWSE 抓取失敗：{e}")
        return

    if not twse_raw:
        LOG.warn("TWSE 回傳空，可能休市，跳過")
        LOG.stats["skipped"] = True
        _record_outcome([], failed=True, failed_market="TWSE", unattempted=("TPEX",))
        LOG.finish(False, error="TWSE 回傳空（休市）")
        return

    # 過濾機制：只留上市/ETF（排除期貨/指數等非數字開頭、異常長度）
    twse_filtered = [r for r in twse_raw if keep_record(r.get("Code", ""))]
    LOG.stats["fetched"] = len(twse_filtered)
    if len(twse_filtered) > SAFE_MAX:
        LOG.error(f"筆數 {len(twse_filtered)} 超過安全閥 {SAFE_MAX}，疑似來源異常，中止寫入")
        _record_outcome([], failed=True, failed_market="TWSE", unattempted=("TPEX",),
                        reason=f"TWSE 筆數超過安全閥 {SAFE_MAX}，疑似來源異常")
        LOG.finish(False, error=f"筆數超過安全閥 {SAFE_MAX}")
        return
    if len(twse_filtered) < 500:
        LOG.warn(f"筆數 {len(twse_filtered)} 異常偏低（可能休市/部分資料），仍寫入但標註")
    twse_raw = twse_filtered

    # 3) PE/PB/殖利率：TWSE
    bwibbu_twse = fetch_bwibbu()


    # 5) 股本：TWSE 官方免 key（公司基本資料 t187ap03_L 為主、資產負債表 t187ap07_L_* 為備援）
    company_capital = fetch_company_capital()
    balance_sheet = fetch_balance_sheet()
    capital_stock_map = dict(balance_sheet)
    capital_stock_map.update(company_capital)  # 公司基本資料優先（涵蓋全部上市、單位為元）
    LOG.info(f"股本合併：公司基本資料 {len(company_capital)} ＋ 資產負債表 {len(balance_sheet)} → {len(capital_stock_map)} 檔")

    # 6) 處理 TWSE 資料
    trade_date = parse_date(twse_raw[0]["Date"])
    LOG.info(f"trade_date={trade_date}, TWSE={len(twse_raw)}")
    # ── stale gate（2026-11-30 教訓）：跨午夜/來源輪換時 OpenAPI 可能回舊交易日殘缺快照
    #    （凌晨 00:40 STOCK_DAY_ALL 回 11-27），不得讓下游重建（digest/RSS/指標）被污染──
    _hist_dir = os.path.join(OUT, "history")
    _hist_dates = sorted((f[:-5] for f in os.listdir(_hist_dir) if f.endswith(".json"))) if os.path.isdir(_hist_dir) else []
    _latest_hist = _hist_dates[-1] if _hist_dates else None
    # 格式統一：trade_date 為 ISO（2026-11-30）、history 檔名為緊湊（20261127）——比對前一律去 '-'
    # （2026-12-01 教訓：字串直接比較會因 '-'<'1' 誤判 11-30 <= 11-27，把正常資料擋掉）
    # ── 快照滯後備援：STOCK_DAY_ALL 停在舊交易日時，改抓 MI_INDEX 指定日行情 ──
    # （實測 12-04 02:30 快照仍回 12-02，MI_INDEX date=20261203 卻已有完整行情；
    #   不補上會讓 12-03 全天缺資料。從快照日往後最多找 14 個歷日（春節等長假），休市日 MI_INDEX 自然無資料 → None。
    #   2026-12-28 實例：快照停在 12-24，下一個交易日隔 4 天，原上限 3 天而抓不到。）
    # ── 定稿防護（2026-12-07，3B-2B-5 前置②；12-04 事件：MI_INDEX 備援把「今日」盤中
    #   未定稿成交量寫入（2454 差 10.4%，OHLC 正確僅量未定稿），後續以 STOCK_DAY_ALL
    #   定稿回寫 1,306 檔才修正）。官方（data.gov.tw dataset 11549）僅承諾「每 1 日」
    #   更新，未公布定稿時刻——不得以任何自訂時刻當定稿標準，故「今日」一律不經備援
    #   採信：今日行情等隔日班次的正常快照或隔日備援（屆時已是昨日＝定稿）取得。
    _snap_d = dt.date.fromisoformat(trade_date)
    _today_d = _taipei_today()
    if (_today_d - _snap_d).days >= 1:
        for _off in range(1, min((_today_d - _snap_d).days, 14) + 1):
            _d = _snap_d + dt.timedelta(days=_off)
            if _d >= _today_d:  # 定稿防護：>=（非 >）——今日未定稿一律跳過，不中止其他日期備援
                LOG.warn(f"定稿防護：跳過今日 {_d.isoformat()}（官方未公布定稿時刻，"
                         f"今日行情等隔日班次以快照或隔日備援取得，避免盤中未定稿成交量入庫）")
                break
            try:
                _mi = _mi_index_rows(_d.isoformat())
            except Exception as e:
                LOG.warn(f"MI_INDEX {_d.isoformat()} 備援查詢失敗：{e}")
                continue
            if _mi:
                LOG.warn(f"快照滯後備援：STOCK_DAY_ALL 停在 {trade_date}，改用 MI_INDEX {_d.isoformat()}（{len(_mi)} 筆）")
                LOG.stats["details"]["snapshot_fallback"] = {"from": trade_date, "to": _d.isoformat(), "rows": len(_mi)}
                trade_date = _d.isoformat()
                twse_raw = _mi
                break
    _td_compact = str(trade_date).replace("-", "")
    if _latest_hist and _td_compact < _latest_hist:
        LOG.warn(f"stale gate：快照 {trade_date} 舊於既有最新 history {_latest_hist}（來源輪換/殘缺快照），中止 downstream 重建")
        LOG.stats["skipped"] = True
        try:
            with open(os.path.join(OUT, "stocks.json"), encoding="utf-8") as _f:
                _disk_stocks = json.load(_f).get("stocks", [])
        except Exception:
            _disk_stocks = []
        # TWSE 已嘗試後遭 stale gate 拒絕：TWSE=failed、本次未嘗試 TPEX=unattempted
        _record_outcome(_disk_stocks, failed=True, failed_market="TWSE",
                        unattempted=("TPEX",))
        LOG.finish(False, error=f"stale gate：快照 {trade_date} 舊於 {_latest_hist}，待來源更新後重跑")
        sys.exit(2)  # 明確可見：真舊快照擋下不得靜默 success
    if _latest_hist and _td_compact == _latest_hist:
        # 同日重複 run 原則上跳過；但 PR #29 合併前可能已有同日快照，
        # 其中沒有六檔期貨 ETF。若 stocks/history 任一端缺少 allowlist，
        # 必須允許一次補齊，否則「同日已抓取」會永久阻斷新納入標的。
        _stock_doc = {}
        _history_doc = {}
        try:
            with open(os.path.join(OUT, "stocks.json"), encoding="utf-8") as _f:
                _stock_doc = json.load(_f)
        except (OSError, json.JSONDecodeError):
            pass
        try:
            with open(os.path.join(_hist_dir, f"{_latest_hist}.json"), encoding="utf-8") as _f:
                _history_doc = json.load(_f)
        except (OSError, json.JSONDecodeError):
            pass
        _stock_syms = {str(x.get("sym") or "").strip().upper()
                       for x in _stock_doc.get("stocks", [])}
        _history_syms = {str(x.get("stock_id") or "").strip().upper()
                         for x in _history_doc.get("stocks", [])}
        _missing_futures = ((scope_rules.FUTURES_ETF_SYMBOLS - _stock_syms)
                            | (scope_rules.FUTURES_ETF_SYMBOLS - _history_syms))
        # 2026-12-05：同日跳過的一般化防護——某來源群組 price_asof 落後 trade_date 時不得跳過。
        #   實例（12-04）：早班 14:01 搶跑時 TPEx 尚未發布當日行情 → 118 檔上櫃 ETF 卡 T-1，
        #   之後所有同日 run 都被 skip 擋住，永遠無法補抓（12-04 缺日，需人手回補收場）。
        #   成本：來源已定稿時重建結果冪等；來源持續掛掉時每日多一次完整重建（可接受，log 可見）。
        _tpex_stale = [x.get("sym") for x in _stock_doc.get("stocks", [])
                       if x.get("source") == "TPEX" and x.get("price_asof")
                       and str(x.get("price_asof"))[:10] < str(trade_date)[:10]]
        if not _missing_futures and not _tpex_stale:
            LOG.info(f"快照 {trade_date} 與既有最新 history {_latest_hist} 相同（同日已完整），跳過 downstream 重建")
            LOG.stats["skipped"] = True
            _record_outcome(_stock_doc.get("stocks", []),
                            official_snapshot_date=trade_date)
            LOG.finish(True)
            return
        _reasons = []
        if _missing_futures:
            _reasons.append(f"六檔期貨 ETF 尚未完整納入（缺少 {sorted(_missing_futures)}）")
        if _tpex_stale:
            _reasons.append(f"TPEX 群組 {len(_tpex_stale)} 檔 price_asof 落後 {trade_date}"
                            f"（例 {sorted(_tpex_stale)[:5]}；早班搶跑/來源滯後）")
        LOG.warn("同日快照已存在，但 " + "；".join(_reasons) + " → 繼續補齊流程")

    # 載入 ETF 發行張數，用於補算 ETF market_cap
    etf_shares_path = os.path.join(OUT, "etf-shares.json")
    existing = load_existing_stocks()
    refresh_etf_shares(etf_shares_path)
    refresh_tpex_etf_shares(etf_shares_path, {
        sid for sid, v in existing.items() if v.get("source") == "TPEX" and v.get("security_type") == "etf"})
    etf_shares = {}
    if os.path.exists(etf_shares_path):
        try:
            etf_shares = json.load(open(etf_shares_path, encoding="utf-8")).get("etf", {})
            LOG.info(f"ETF 發行張數載入 {len(etf_shares)} 檔")
        except Exception as e:
            LOG.warn(f"etf-shares.json 載入失敗：{e}")
    else:
        LOG.warn("etf-shares.json 不存在，ETF market_cap 將留空")

    # 載入官方 ETF 淨資產（etf-meta.json），用於 market_cap 合理性護欄
    etf_nav = {}
    etf_meta_path = os.path.join(OUT, "etf-meta.json")
    if os.path.exists(etf_meta_path):
        try:
            for e in json.load(open(etf_meta_path, encoding="utf-8")).get("etfs", []):
                if e.get("sym") and e.get("net_assets_100m") is not None:
                    etf_nav[e["sym"]] = e["net_assets_100m"]
            LOG.info(f"ETF 官方淨資產載入 {len(etf_nav)} 檔")
        except Exception as e:
            LOG.warn(f"etf-meta.json 載入失敗：{e}")

    # 保留既有 ROE/ROA/EPS/market_cap/ind（這些由 weekly/官方 API 更新，daily 不覆寫）
    etf_ref = load_etf_reference()

    stocks = []
    sources = {"TWSE": 0}

    # --- 處理 TWSE ---
    for r in twse_raw:
        sid = r.get("Code", "").strip()
        name = r.get("Name", "").strip()
        try:
            close = float(r.get("ClosingPrice")) if r.get("ClosingPrice") not in (None, "") else None
        except ValueError:
            close = None
        try:
            open_p = float(r.get("OpeningPrice")) if r.get("OpeningPrice") not in (None, "") else None
        except ValueError:
            open_p = None
        try:
            high = float(r.get("HighestPrice")) if r.get("HighestPrice") not in (None, "") else None
        except ValueError:
            high = None
        try:
            low = float(r.get("LowestPrice")) if r.get("LowestPrice") not in (None, "") else None
        except ValueError:
            low = None
        try:
            volume = float(r.get("TradeVolume")) if r.get("TradeVolume") not in (None, "") else None
        except ValueError:
            volume = None
        try:
            chg = float(r.get("Change")) if r.get("Change") not in (None, "") else None
        except ValueError:
            chg = None

        # 漲跌%：TWSE Change 是漲跌「元」，需由 收盤-Change 推算昨收，再算漲跌%
        chg_pct = None
        if chg is not None and close is not None and close > 0:
            prev_close = close - chg
            if prev_close and prev_close > 0:
                chg_pct = round(chg / prev_close * 100, 2)
        chg = chg_pct  # 向後相容：保留 chg 欄位存漲跌%（統一為 %），避免前端逐頁改欄位名

        # 繼承既有 ROE/ROA/EPS/market_cap/ind
        ex = fill_company_basics(existing.get(sid, {}), company_capital.get(sid), *load_codes())
        bb_twse = bwibbu_twse.get(sid, {}) if bwibbu_twse is not None else {"pe": ex.get("pe"), "pb": ex.get("pb"), "div": ex.get("div")}
        bal = capital_stock_map.get(sid, {})

        # 當日無成交/停牌：TWSE 回傳 ClosingPrice=0 或空 → OHLC 全設 None
        no_trade = (close is None or close <= 0)
        if no_trade:
            open_p = high = low = close = None

        # ETF 特殊處理：TWSE API 對 ETF（代號含字母尾碼）只給 ClosingPrice、不給 Open/High/Low
        elif open_p is None or high is None or low is None:
            if close is not None:
                if open_p is None: open_p = close
                if high is None: high = close
                if low is None: low = close

        # ETF market_cap：有收盤價且有官方發行單位數時，直接用 price * shares_stock 重新計算
        # （不沿用既有值，避免 1 億元等預設值長期殘留）
        mc = (etf_market_cap(sid, close, etf_shares[sid].get("shares_stock"), etf_nav.get(sid))
              if sid in etf_shares else None)

        # ROE/ROA/EPS 不在每日行情抓取：沿用既有值（由 import_official_fundamentals.py 以官方年化值同步）
        roe, roa, eps = ex.get("roe"), ex.get("roa"), ex.get("eps")
        capital_stock = bal.get("capital_stock") if bal.get("capital_stock") is not None else ex.get("capital_stock")
        shares = bal.get("shares") if bal.get("shares") is not None else ex.get("shares")

        # 一般股票市值 = 收盤 × 已發行普通股數（2026-11-13 修正：不再用 股本÷10 推股數，
        # 因為台股面額有 0.5／1／2.5／5 元與無面額，會把 32 檔算錯、最嚴重差 20 倍）。
        # 拿不到已發行股數時才退回 股本÷10；兩者都沒有則保留既有值（不補 0）。
        if close is not None and close > 0 and sid not in etf_shares:
            if shares:
                mc = data_rules.market_cap_from_shares(close, shares) or mc
            elif capital_stock:
                mc = data_rules.market_cap_from_capital(close, capital_stock) or mc

        # EPS 來源標記（沿用既有；每月官方匯入會寫 TWSE_OFFICIAL）
        eps_src = ex.get("eps_src")
        # 沒有 EPS 時，用官方 PE 反推 TTM EPS（TWSE 的 PE 定義＝收盤 ÷ 最近四季 EPS，反推即還原）。
        # 專門處理「免費官方管道拿不到損益表」的金融保險類；已有官方 EPS 者完全不受影響。
        if eps is None and close:
            _off_raw = data_rules.sanitize_pe(bb_twse.get("pe"), None)
            _implied = data_rules.eps_from_official_pe(close, _off_raw)
            if _implied is not None:
                eps, eps_src = _implied, data_rules.EPS_SRC_PE_IMPLIED

        # 本益比統一口徑（2026-11-13）：pe = 收盤 ÷ EPS，與本站顯示的 EPS 同期間基準，
        # 同一列的 pe 與 eps 必然互相吻合（舊版 pe 取自 TWSE、eps 取自 MOPS 累計年化，
        # 251 檔兩者差 >25%，同一列自我矛盾）。
        # 沒有 EPS（例如尚無官方財報的金融保險類）時才退回 TWSE 公告值，並以 pe_src 標示來源，
        # 不讓兩種基準混在同一個欄位裡說不清。
        pe_calc = data_rules.price_eps_consistent_pe(close, eps)
        pe_twse = data_rules.sanitize_pe(bb_twse.get("pe"), eps)
        pe_val = pe_calc if pe_calc is not None else pe_twse
        pe_src = "computed" if pe_calc is not None else ("official" if pe_twse is not None else None)

        # 資料來源標記
        source = "TWSE"
        quality = "official"
        # 治本：每筆記錄自己的價格日期。TWSE 記錄一律等於 trade_date。
        price_asof = trade_date

        stocks.append({
            "sym": sid,
            "name": name,
            "price": close,
            "open": open_p, "high": high, "low": low, "volume": volume,
            "pe": pe_val, "pe_official": data_rules.sanitize_pe(bb_twse.get("pe"), None), "pe_src": pe_src,
            "pb": bb_twse.get("pb"), "div": bb_twse.get("div"),
            "roe": roe, "roa": roa, "eps": eps, "eps_src": eps_src, "capital_stock": capital_stock,
            "shares": shares,
            "market_cap": mc, "ind": ex.get("ind"),
            "chg": chg,
            "rank": ex.get("rank"), **{k: ex.get(k) for k in OFFICIAL_KEYS},
            "source": source,
            "quality": quality,
            "price_asof": price_asof,
            "trading_status": "active",
        })
        if classify_security(sid, etf_ref) == "stock":
            # 股本可能先由資產負債表取得；產業別與上市日期仍要等公司基本資料收錄。
            pending_since = data_rules.capital_pending_since(
                capital_stock and ex.get("ind"), ex, bool(existing), trade_date)
            if pending_since:
                stocks[-1]["capital_pending_since"] = pending_since
        sources["TWSE"] += 1

    # --- 處理 TPEX（只收上櫃 ETF）---
    # 本站設計：上市一般股票 + 上市 ETF + 上櫃 ETF。上櫃一般股票、權證等不收。
    # 類型一律由 classify_security() 依官方 ETF 清單判定（不以名稱判斷）。
    tpex_raw = fetch_tpex_daily()
    tpex_candidates = [r for r in tpex_raw
                       if keep_record(str(r.get("SecuritiesCompanyCode", "") or "").strip())
                       and classify_security(str(r.get("SecuritiesCompanyCode", "") or "").strip(), etf_ref) in TPEX_KEEP_TYPES]
    LOG.info(f"TPEX 候選筆數（僅 ETF，原始 {len(tpex_raw)} 筆）: {len(tpex_candidates)}")

    # TPEX BWIBBU（PE/PB/殖利率）
    bwibbu_tpex = fetch_tpex_bwibbu()

    # 合併 TWSE + TPEX ETF，依市值排序取前 SAFE_MAX
    # 先用既有 market_cap 或估算（close * volume/1000）排序
    def est_mc(s):
        mc = s.get("market_cap")
        if mc and mc > 0:
            return mc
        # 估算：close * volume/1000（粗略）
        if s.get("price") and s.get("volume"):
            return s["price"] * s["volume"] / 1000
        return 0

    # 為 TWSE 股票補上估算市值
    for s in stocks:
        s["_est_mc"] = est_mc(s)

    # 處理 TPEX ETF，建立相同結構
    tpex_stocks = []
    for r in tpex_candidates:
        sid = r.get("SecuritiesCompanyCode", "").strip()
        name = r.get("CompanyName", "").strip()
        try:
            close = float(r.get("Close")) if r.get("Close") not in (None, "") else None
        except ValueError:
            close = None
        try:
            open_p = float(r.get("Open")) if r.get("Open") not in (None, "") else None
        except ValueError:
            open_p = None
        try:
            high = float(r.get("High")) if r.get("High") not in (None, "") else None
        except ValueError:
            high = None
        try:
            low = float(r.get("Low")) if r.get("Low") not in (None, "") else None
        except ValueError:
            low = None
        try:
            volume = float(r.get("TradingShares")) if r.get("TradingShares") not in (None, "") else None
        except ValueError:
            volume = None
        try:
            chg = float(r.get("Change")) if r.get("Change") not in (None, "") else None
        except ValueError:
            chg = None

        chg_pct = None
        if chg is not None and close is not None and close > 0:
            prev_close = close - chg
            if prev_close and prev_close > 0:
                chg_pct = round(chg / prev_close * 100, 2)
        chg = chg_pct

        no_trade = (close is None or close <= 0)
        if no_trade:
            open_p = high = low = close = None
        elif open_p is None or high is None or low is None:
            if close is not None:
                if open_p is None: open_p = close
                if high is None: high = close
                if low is None: low = close

        # 治本：TPEX 常發布 T-0（當天），TWSE 只有 T-1/T-2，兩者本質上不同日。
        # 以該筆自己的 Date 當 price_asof，絕不覆寫成 trade_date ——
        # 否則週一的上櫃價會被標成上週五（曾造成 118 筆錯標 3 天）。
        _tpex_date = str(r.get("Date") or "").strip()
        try:
            price_asof = parse_date(_tpex_date) if _tpex_date else trade_date
        except Exception:
            price_asof = trade_date

        ex = existing.get(sid, {})
        bb_tpex = bwibbu_tpex.get(sid, {}) if bwibbu_tpex is not None else {"pe": ex.get("pe"), "pb": ex.get("pb"), "div": ex.get("div")}
        # TPEX 沒有營益分析/資產負債表 API，沿用既有資料
        roe = ex.get("roe")
        roa = ex.get("roa")
        eps = ex.get("eps")
        capital_stock = ex.get("capital_stock")
        # 市值每天依當日收盤重算；不沿用舊值，否則會停在第一次算出的數字
        mc = etf_market_cap(sid, close, (etf_shares.get(sid) or {}).get("shares_stock"), etf_nav.get(sid))

        # 本益比統一口徑（同 TWSE）：pe = 收盤 ÷ EPS；無 EPS 才退回交易所公告值並以 pe_src 標示
        pe_calc = data_rules.price_eps_consistent_pe(close, eps)
        pe_off = data_rules.sanitize_pe(bb_tpex.get("pe"), eps)
        pe_val = pe_calc if pe_calc is not None else pe_off
        pe_src = "computed" if pe_calc is not None else ("official" if pe_off is not None else None)

        source = "TPEX"
        quality = "official"

        tpex_stocks.append({
            "sym": sid,
            "name": name,
            "price": close,
            "open": open_p, "high": high, "low": low, "volume": volume,
            "pe": pe_val, "pe_official": data_rules.sanitize_pe(bb_tpex.get("pe"), None), "pe_src": pe_src,
            "pb": bb_tpex.get("pb"), "div": bb_tpex.get("div"),
            "roe": roe, "roa": roa, "eps": eps, "capital_stock": capital_stock,
            "market_cap": mc, "ind": ex.get("ind"),
            "chg": chg,
            "rank": ex.get("rank"), **{k: ex.get(k) for k in OFFICIAL_KEYS},
            "source": source,
            "quality": quality,
            "price_asof": price_asof,
            "trading_status": "active",
            "_est_mc": est_mc({"price": close, "volume": volume, "market_cap": mc}),
        })
        sources["TPEX"] = sources.get("TPEX", 0) + 1

    # P0-2：上櫃來源失敗或筆數異常時，不以空/殘缺資料覆蓋既有上櫃資料；沿用前次有效紀錄並標記 stale
    # （price_asof 保留舊日期，因此不會混入今日 history 切片，也不會冒充最新行情）
    # 沿用資料也只能是上櫃 ETF（舊檔若殘留上櫃一般股票，不可因 stale 沿用而復活）
    prev_tpex = [v for v in existing.values() if v.get("source") == "TPEX"
                 and classify_security(v.get("sym", ""), etf_ref) in TPEX_KEEP_TYPES]
    tpex_ok = (len(tpex_raw) >= TPEX_MIN_RAW and len(tpex_stocks) > 0
               and (not prev_tpex or len(tpex_stocks) >= 0.8 * len(prev_tpex)))
    _tpex_reason = (f"原始 {len(tpex_raw)} 筆，本次 {len(tpex_stocks)} 筆，前次 {len(prev_tpex)} 筆")
    protect_result = data_rules.protect_existing(
        tpex_stocks, prev_tpex, tpex_ok, reason=_tpex_reason)
    if not protect_result["ok"]:
        LOG.warn(f"TPEX 資料不完整（{_tpex_reason}），沿用前次上櫃資料並標記 stale")
        tpex_stocks = protect_result["carry_rows"]
        for _row in tpex_stocks:
            _row["_est_mc"] = est_mc({"price": _row.get("price"), "volume": _row.get("volume"),
                                      "market_cap": _row.get("market_cap")})
        LOG.stats["details"]["tpex_stale_carry"] = len(tpex_stocks)

    # 合併：每筆類型依官方 ETF 清單統一判定（security_type 為唯一來源）
    all_stocks = stocks + tpex_stocks
    for s in all_stocks:
        sec = classify_security(s.get("sym", ""), etf_ref)
        s["security_type"] = sec
        s.pop("is_etf", None)  # 與 security_type 重複，不寫入

    # 規矩：本站只收 上市一般股票 / 上市 ETF / 上櫃 ETF。
    # 特別股（2881A）、DR（91xxxx）、受益證券（01xxxT）、ETN（02xxxx）、權證等 other 類一律不收。
    _n_other = sum(1 for s in all_stocks if s["security_type"] == "other")
    if _n_other:
        LOG.info(f"排除其他證券（特別股／DR／受益證券／ETN／權證等）: {_n_other} 筆")
        LOG.stats["details"]["excluded_other"] = _n_other
        all_stocks = [s for s in all_stocks if s["security_type"] != "other"]

    # 停牌／無成交標的保留（2026-11-13）：TWSE 每日 feed 不含當日無成交的標的，
    # 舊版直接依 feed 重建 → 1808 潤隆 這類標的會無聲從資料庫消失（1445 → 1444），
    # 使用者的自選股與研究清單會突然少一檔。
    # 這裡把「前次快照有、本次 feed 沒有、但仍在上市公司清單（t187ap03_L）」的標的沿用回來：
    #   - 標記 trading_status='suspended'，保留最後一次成交價與它自己的 price_asof（不冒充最新價）
    #   - 已不在上市公司清單者＝下市 → 不復活（避免墓碑資料永久留存）
    #   - 範圍外證券（特別股／DR／ETN…）不因沿用而復活
    _fresh = {s.get("sym") for s in all_stocks}
    # 2026-11-15 修正：原版只用「資產負債表」當前次仍上市與否的依據，但那是**公司**的財報，
    # **ETF 沒有資產負債表**（實測：t187ap03_L 與 t187ap07_L 都不含 0050／00662）。
    # 後果：ETF 一停牌就被判「不在上市清單」→ 不沿用 → 整檔從資料庫消失
    # （實測 00662 富邦NASDAQ 辦 5 拆 1、停止交易日 2026-11-11 起即消失）。
    # 因此把「官方基金清單（etf_ref，來自 t187ap47_L／ETF 篩選器）」一起納入，
    # ETF 在下市前都會留在清單裡，於是能被正常沿用。
    _listed = set(capital_stock_map.keys()) | set(etf_ref or ())
    try:
        with open(os.path.join(OUT, "reference", "delisted-securities.json"), encoding="utf-8") as _f:
            _delisted = set(json.load(_f).get("securities") or {})
    except (OSError, ValueError):
        _delisted = set()
    _susp = []
    for _sym, _prev in existing.items():
        if _sym in _fresh or (_sym not in _listed
                              and not data_rules.keep_unverified_etf(_prev, trade_date, _delisted)):
            continue
        if classify_security(_sym, etf_ref) == "other":
            continue
        c = dict(_prev)
        # 不冒充現價：suspended 沒有「當日收盤」，把現價欄位留空（缺值就讓它缺），
        # 最後一次成交價另存 last_close／last_close_date，前端顯示「—」而不是把舊價當今日價。
        # 注意：必須從「上一次的 last_close」接手，因為第二次起 _prev 的 price 已經是 None
        # （沿用記錄本身沒有 price），若只看 _prev["price"] 會把最後成交價洗掉。
        c["last_close"] = _prev.get("price") if _prev.get("price") is not None else _prev.get("last_close")
        _last_date = (_prev.get("price_asof") if _prev.get("price_asof") is not None
                      else _prev.get("last_close_date"))
        for _k in ("price", "open", "high", "low", "volume", "chg", "market_cap"):
            c[_k] = None
        # price_asof 保留「最後有價資料的日期」而不用 None：
        #   - meta 的 price_asof_counts 與 qa_gate 的日期規則就不必處理 None 鍵（JSON 會變 "null" 字串）
        #   - 「這個價是哪一天的」仍可追溯（price 為 null，不會被誤讀成當日價）
        #   - price_asof != trade_date，因此不會混進當日的 history 切片
        c["price_asof"] = _last_date
        c.pop("last_close_date", None)
        # 股本／已發行股數與行情無關，且仍在上市公司清單內 → 用官方值補齊（不猜）
        _ci = capital_stock_map.get(_sym) or {}
        if _ci.get("capital_stock"):
            c["capital_stock"] = _ci["capital_stock"]
            if c.get("ind"):
                c.pop("capital_pending_since", None)
        if _ci.get("shares"):
            c["shares"] = _ci["shares"]
        c["trading_status"] = "suspended"
        c["_est_mc"] = 0
        _susp.append(c)
    if _susp:
        LOG.warn(f"停牌／當日無成交，沿用前次紀錄 {len(_susp)} 檔並標記 suspended（保留最後成交日，不改價）："
                 f"{[s['sym'] for s in _susp][:10]}")
        LOG.stats["details"]["suspended_carry"] = len(_susp)
        all_stocks.extend(_susp)

    # 依市值排序取前 SAFE_MAX；超過時明確記錄被截除的筆數，不默默丟資料
    all_stocks.sort(key=lambda x: x.get("_est_mc", 0), reverse=True)
    if len(all_stocks) > SAFE_MAX:
        cut = len(all_stocks) - SAFE_MAX
        LOG.warn(f"合併後 {len(all_stocks)} 筆超過上限 {SAFE_MAX}，截除市值最小的 {cut} 筆")
        LOG.stats["details"]["truncated"] = cut
    all_stocks = all_stocks[:SAFE_MAX]
    sources = {"TWSE": 0, "TPEX": 0}
    for s in all_stocks:
        sources[s.get("source")] = sources.get(s.get("source"), 0) + 1

    # 清理暫存欄位
    for s in all_stocks:
        s.pop("_est_mc", None)

    stocks = all_stocks

    # ===== 方案二：yfinance 補齊 capital_stock / eps 缺漏 =====
    meta = {
        "as_of": trade_date,
        "source": f"TWSE OpenAPI STOCK_DAY_ALL (免 key, 雲端)",
        "schema_version": SCHEMA_VERSION,
        "count": len(stocks),
        "sources": sources,
        "note": "收盤/漲跌每日更新；ROE/ROA/EPS 由官方財報累計年化同步（import_official_fundamentals.py），股本取自資產負債表；範圍：上市一般股票 + 上市/上櫃 ETF（上櫃一般股票、特別股、DR、受益證券、ETN、權證皆不收）；ETF 依官方清單判定；上限 3000 檔",
    }

    # U 尾證券採明確 allowlist：恢復六檔上市期貨 ETF；其他 U 尾代號（如 7xxxxU 權證）仍排除。
    stocks = [s for s in stocks if not scope_rules.is_excluded_u(s.get("sym"))]
    meta["count"] = len(stocks)
    # U 尾排除後重算 sources（2026-12-01 教訓：sources 統計自排除前的 all_stocks，
    # 排除 6 檔 U 尾後 meta.sources 與實際陣列不一致 → QA「meta 統計與實際一致」ERROR）
    sources = {"TWSE": 0, "TPEX": 0}
    for s in stocks:
        sources[s.get("source")] = sources.get(s.get("source"), 0) + 1
    meta["sources"] = sources
    meta["note"] = meta["note"] + "；U 尾證券採 allowlist：收錄六檔已核實期貨 ETF，其餘 U 尾代號排除"

    # 揭露各 price_asof 的筆數：一眼看出有沒有把別天的價格混進這個快照
    _pa = {}
    for _s in stocks:
        _k = _s.get("price_asof")
        _pa[_k] = _pa.get(_k, 0) + 1
    meta["price_asof_counts"] = _pa

    # 當日 history 切片（收盤價 + PE/PB/殖利率）
    # 只納入價格日期等於快照日期的記錄：一份 dated snapshot 不可以混進別天的價格。
    # TPEX 常領先 TWSE 一天以上，混入會讓回測/指標/前端讀到錯日期的收盤。
    hist = [{
        "stock_id": s["sym"], "stock_name": s["name"], "close": s["price"],
        "open": s["open"], "high": s["high"], "low": s["low"], "volume": s["volume"],
        "pe_ratio": s["pe"], "pb_ratio": s["pb"], "dividend_yield": s["div"],
        "industry": s["ind"],
    } for s in stocks if s.get("price_asof") == trade_date]
    # 防護：休市日或來源資料不完整時，TWSE 會回傳舊資料且缺少高低價；這種日子不是交易日，
    # 不可寫入 history（否則回測與指標會讀到錯誤收盤值）。
    miss_hl = sum(1 for s in stocks if s.get("high") is None)
    hpath = None  # 休市/來源不完整時不會寫入 history，下方記錄需容忍 None
    # P0（2026-11-28 稽核）：快照寫入前多層完整性驗證（snapshot_completeness）——
    # 類別完整/資料日期/重複無效/來源狀態/代號集合差異，整類缺失不得標記完整。
    # 母體差異以更新前 stocks.json 的完整標的集合為基準，不使用前次 history 切片。
    # history 只收目標日價格；跨市場行情日期不同時，前次切片可能缺少領先市場，
    # 與本輪完整 stocks 母體比較會產生假性新增／減少。
    _prev_syms = set(existing) or None
    _source_status = {"TWSE": True, "TPEX": protect_result["ok"]}
    _precheck = data_rules.pre_write_check(
        stocks, trade_date, prev_syms=_prev_syms, source_status=_source_status)
    _comp = _precheck["completeness"] or {
        "categories": {}, "verification_status": _precheck["verdict"],
        "blocked": [item["message"] for item in _precheck["blocks"]],
        "warnings": _precheck["warnings"], "issues": []}
    LOG.stats["details"]["snapshot_categories"] = _comp["categories"]
    LOG.stats["details"]["snapshot_verification"] = _precheck["verdict"]
    LOG.stats["details"]["pre_write_verdict"] = _precheck["verdict"]
    LOG.stats["details"]["snapshot_universe_delta"] = _comp.get("universe_delta")
    for _i in _precheck.get("info", []):
        LOG.info(f"{trade_date} 快照母體異動：{_i}")
    for _w in _precheck["warnings"]:
        LOG.warn(f"{trade_date} 快照警告：{_w}")
    for _block in _precheck["blocks"]:
        LOG.error(f"{trade_date} 寫入前 BLOCK：{_block['code']} {_block['message']}")
    for _error in _precheck["errors"]:
        LOG.error(f"{trade_date} 寫入前 ERROR：{_error['code']} {_error.get('type', '')} {_error['message']}")
    # 正式寫入與測試共用同一個 fail-closed callback 閘門。
    def _write_stocks_snapshot():
        # 若既有資料日期較新則保留，不以舊資料覆蓋。
        _prev_asof = None
        try:
            with open(os.path.join(OUT, "stocks.json"), encoding="utf-8") as _f:
                _prev_asof = str((json.load(_f).get("meta") or {}).get("as_of") or "")[:10]
        except (OSError, ValueError, AttributeError):
            pass
        if _prev_asof and _prev_asof > str(trade_date)[:10]:
            LOG.warn(f"既有 stocks.json 日期 {_prev_asof} 比本次資料 {trade_date} 新，不以舊資料覆蓋")
        else:
            _atomic_write_json(os.path.join(OUT, "stocks.json"),
                               {"meta": meta, "stocks": _strip_row_nulls(stocks)},
                               separators=(",", ":"))

    if not data_rules.run_if_pre_write_passed(_precheck, _write_stocks_snapshot):
        LOG.stats["details"]["snapshot_blocked_categories"] = _comp.get("blocked", [])
        _record_outcome(stocks, blocked=True,
                        reason=f"寫入前品質檢查 {_precheck['verdict']} 阻擋寫入")
        LOG.finish(False, error=f"寫入前品質檢查 {_precheck['verdict']}；stocks.json/history 均未更新")
        return
    if stocks and miss_hl / len(stocks) > 0.5:
        LOG.warn(f"{trade_date} 高低價缺失 {miss_hl}/{len(stocks)}，疑似休市或來源不完整，不寫入 history 切片")
    elif _comp["blocked"]:
        LOG.error(f"{trade_date} 快照整類缺失（{'、'.join(_comp['blocked'])} 為 0），整個資料來源或類別缺失不得標記完整，不寫入 history 切片；缺口留待指定日期回補")
        LOG.stats["details"]["snapshot_blocked_categories"] = _comp["blocked"]
    else:
        hpath = os.path.join(OUT, "history", f"{trade_date.replace('-', '')}.json")

        def _write_history_snapshot():
            if os.path.exists(hpath):
                # 不覆蓋既有歷史列；只把本次官方來源取得、且屬於 allowlist 的缺列補入。
                _old_hist = {}
                try:
                    with open(hpath, encoding="utf-8") as _f:
                        _old_hist = json.load(_f)
                except (OSError, json.JSONDecodeError):
                    _old_hist = {}
                _old_rows = _old_hist.get("stocks", []) if isinstance(_old_hist, dict) else []
                _old_ids = {str(x.get("stock_id") or "").strip().upper() for x in _old_rows}
                _add_rows = [x for x in hist
                             if str(x.get("stock_id") or "").strip().upper() in scope_rules.FUTURES_ETF_SYMBOLS
                             and str(x.get("stock_id") or "").strip().upper() not in _old_ids]
                if _add_rows:
                    _old_rows.extend(_add_rows)
                    _old_rows.sort(key=lambda x: str(x.get("stock_id") or ""))
                    _old_hist["stocks"] = _old_rows
                    _old_hist["count"] = len(_old_rows)
                    _atomic_write_json(hpath, _old_hist, separators=(",", ":"))
                    LOG.info(f"{trade_date} 歷史快照僅補入六檔 allowlist 缺列 {len(_add_rows)} 筆；既有列未覆蓋")
                else:
                    LOG.warn(f"{trade_date} 歷史快照已存在，沒有可新增的 allowlist 官方行情列")
            else:
                _atomic_write_json(hpath,
                                   {"trade_date": trade_date, "schema_version": SCHEMA_VERSION,
                                    "count": len(hist), "stocks": hist},
                                   separators=(",", ":"))

        if not data_rules.run_if_pre_write_passed(_precheck, _write_history_snapshot):
            _record_outcome(stocks, blocked=True)
            LOG.finish(False, error=f"寫入前品質檢查 {_precheck['verdict']}；history 未更新")
            return

    # industry.json：若已有則保留（不覆寫，避免每天清空）
    ind_path = os.path.join(OUT, "industry.json")
    if not os.path.exists(ind_path):
        ind_out = [{"nm": nm, "chg": 0.0, "cnt": 0, "top": 0.0} for nm in codes.values()]
        _atomic_write_json(ind_path, {"meta": {**meta, "count": len(ind_out)},
                                      "industry": ind_out}, separators=(",", ":"))

    LOG.stats["details"]["schema_version"] = SCHEMA_VERSION

    LOG.stats["written"] = len(stocks)
    LOG.stats["details"]["trade_date"] = trade_date
    # 2026-11-13：TWSE 日期落後 TPEX 一個交易日 → 上市股價未更新，明確告警（qa_gate 會以 TWSE_STALE 阻擋）
    _tpex_dates = [x.get("price_asof") for x in stocks if x.get("source") == "TPEX" and x.get("price_asof")]
    if _tpex_dates and max(_tpex_dates) > str(trade_date)[:10]:
        LOG.warn(f"TWSE 日期 {trade_date} 落後 TPEX {max(_tpex_dates)}：上市股價疑似未更新，請檢查 TWSE OpenAPI")
        LOG.stats["details"]["twse_stale_vs_tpex"] = max(_tpex_dates)
    LOG.stats["details"]["history_file"] = os.path.basename(hpath) if hpath else None
    LOG.stats["details"]["sources"] = sources
    LOG.info(f"完成 → data/ (stocks={len(stocks)}, history={trade_date}, TWSE={sources['TWSE']})")
    _record_outcome(stocks, blocked=bool(_precheck["blocks"]),
                    official_snapshot_date=trade_date)
    LOG.finish(True)


# ===== 週報模式：yfinance 補 ROE/ROA（備用）=====
def run_weekly():
    """每週六：yfinance 補 ROE/ROA，合併進 stocks.json（不動收盤價）"""
    LOG.info("開始補 ROE/ROA（yfinance 免 key，sleep 3s 防 ban）")
    p = os.path.join(OUT, "stocks.json")
    if not os.path.exists(p):
        LOG.warn("stocks.json 不存在，先跑 daily 再補")
        run_daily()
    data = json.load(open(p, encoding="utf-8"))
    stocks = data.get("stocks", [])
    # 只補「沒有 TWSE 官方財報」的一般股票；官方 ROE/ROA/EPS 已有者與 ETF 不需要 yfinance（大幅縮短執行時間）
    syms = [s["sym"] for s in stocks
            if s.get("fund_src") != "TWSE_OFFICIAL" and s.get("security_type", "stock") == "stock"]
    LOG.stats["fetched"] = len(syms)
    LOG.info(f"待補 {len(syms)} 檔")
    roe_map = fetch_yfinance_roe(syms)
    for s in stocks:
        if s["sym"] in roe_map:
            s["roe"] = roe_map[s["sym"]].get("roe")
            s["roa"] = roe_map[s["sym"]].get("roa")
            # 只標註 ROE/ROA 的補充來源；不得覆寫 source（source 表示行情來源，meta.sources 依此統計）
            s["roe_src"] = "yfinance"
            s["quality"] = "yfinance_fallback"
    # ====== 新增：週更新產業別 ======
    industry_map = fetch_industry_map()
    if industry_map:
        codes, fallback = load_codes()
        apply_industry_to_stocks(stocks, industry_map, codes, fallback)
    else:
        LOG.warn("Industry map empty; skipping industry classification update")
    data["meta"]["roe_source"] = "yfinance (免 key, 每週六更新, 備用)"
    recompute_meta(data)  # 寫入前重算 meta，避免 sources / count 與陣列不一致
    _atomic_write_json(p, {"meta": data.get("meta") or {},
                           "stocks": _strip_row_nulls(data.get("stocks") or [])},
                       separators=(",", ":"))
    LOG.stats["written"] = len(roe_map)
    LOG.stats["details"]["roe_updated"] = len(roe_map)
    LOG.info(f"ROE/ROA 補齊 {len(roe_map)} 檔（備用來源）")
    LOG.finish(True)


# ===== 指數模式 =====
def calc_chg_20d(closes):
    """20 個交易日漲跌幅（%）：以含最新在內的第 20 筆有效收盤為基準。

    Phase 2（2026-12-09 Ivan 定案）：委派 compute_periods.calc_chg_td_closes——
    全站單一語意（chg_N% = 最新有效收盤 ÷ 含最新在內的第 N 筆有效收盤 − 1；
    PR #67 的「第 21 筆基準」語意自此退役，與個股/產業 chg_20d 完全一致）。
    - closes：任意序列，最新在最後；允許含 None/NaN/Infinity（共用模組自行排除，不做插補、不補 0）
    - 有效筆數 < 20 → None（窗口不足，非錯誤——與「來源失敗」回 None 同形，由呼叫端區分）
    - 基準（第 20 筆有效收盤）為 0 → 不可能（有效性規則排除 <=0）；<=0 值不佔筆數
    """
    if closes is None:
        return None
    return _cp.calc_chg_td_closes(closes, 20)



# ===== TWSE 類股價格指數（官方 MI_INDEX type=IND；免 key）=====
TWSE_MI_INDEX_IND_URL = (
    "https://www.twse.com.tw/exchangeReport/MI_INDEX"
    "?response=json&date={d}&type=IND"
)
TWSE_MI_INDEX_IND_BACKUP_URL = (
    "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
    "?date={d}&type=IND&response=json"
)
TWSE_SECTOR_LOOKBACK_DAYS = 60
TWSE_SECTOR_INDEX_NAMES = {
    "電子工業類指數": "電子工業類指數",
    "金融保險類指數": "金融保險類指數",
}
TWSE_MI_INDEX_IND_TITLE = "價格指數(臺灣證券交易所)"


def _valid_sector_close(value):
    """類股價格指數合理範圍；拒絕歷史曾出現的 1,685,421 類欄位錯置值。"""
    try:
        v = float(value)
        return math.isfinite(v) and 100.0 <= v <= 10000.0
    except (TypeError, ValueError):
        return False


def _parse_twse_mi_index_ind(raw, as_of):
    """只解析 tables 中精確標題的價格指數表及精確官方名稱；不碰報酬指數表。

    真實 API 的 title 帶民國日期前綴（如「115年12月11日 價格指數(臺灣證券交易所)」），
    故用 endswith 辨識；報酬指數表以「報酬指數(...)」結尾，不會被誤認。
    異常時留 LOG.warn 可識別原因，不得靜默回傳空結果。
    """
    if not isinstance(raw, dict) or raw.get("stat") != "OK":
        LOG.warn(f"TWSE MI_INDEX type=IND {as_of} stat 異常：{raw.get('stat') if isinstance(raw, dict) else type(raw).__name__}")
        return {}
    tables = raw.get("tables") or []
    table = next(
        (t for t in tables
         if isinstance(t, dict) and str(t.get("title") or "").endswith(TWSE_MI_INDEX_IND_TITLE)),
        None,
    )
    if not table:
        titles = [str(t.get("title")) for t in tables if isinstance(t, dict)]
        LOG.warn(f"TWSE MI_INDEX type=IND {as_of} 找不到價格指數表（預期以「{TWSE_MI_INDEX_IND_TITLE}」結尾），實際 titles={titles}")
        return {}
    fields = table.get("fields") or []
    required = ("指數", "收盤指數", "漲跌(+/-)", "漲跌點數")
    if not all(k in fields for k in required):
        LOG.warn(f"TWSE MI_INDEX type=IND {as_of} 價格指數表缺少必要欄位，fields={fields}，需 {list(required)}")
        return {}
    ix = {k: fields.index(k) for k in required}
    out = {}
    for row in table.get("data") or []:
        if not isinstance(row, (list, tuple)) or len(row) <= max(ix.values()):
            continue
        name = str(row[ix["指數"]]).strip()
        if name not in TWSE_SECTOR_INDEX_NAMES:
            continue
        close = _mi_num(row[ix["收盤指數"]])
        points = _mi_num(row[ix["漲跌點數"]])
        sign_html = str(row[ix["漲跌(+/-)"]])
        sign = re.sub(r"<[^>]*>", "", sign_html).strip()
        if sign not in ("+", "-") or close is None or points is None:
            LOG.warn(f"TWSE MI_INDEX type=IND {as_of} {name} 收盤/漲跌解析失敗：close={row[ix['收盤指數']]!r} sign={sign!r} points={row[ix['漲跌點數']]!r}")
            continue
        signed_points = points if sign == "+" else -points
        prev_close = close - signed_points
        if (not _valid_sector_close(close) or not _valid_sector_close(prev_close)
                or abs(signed_points / prev_close * 100) > 25):
            LOG.warn(f"TWSE MI_INDEX type=IND {as_of} {name} 異常值：close={close} prev_close={prev_close}")
            continue
        out[name] = {
            "close": round(close, 2),
            "prev_close": round(prev_close, 2),
            "chg_pct": round(signed_points / prev_close * 100, 2),
            "as_of": as_of,
        }
    return out



def _parse_twse_taiex_close(raw, as_of):
    """只接受 TWSE 指定交易日 MI_INDEX 的正式價格指數表；不以 yfinance 日期推定定稿。"""
    if not isinstance(raw, dict) or raw.get("stat") != "OK":
        return None

    def _api_date(value):
        digits = re.sub(r"\D", "", str(value or ""))
        if len(digits) == 8:
            year, month, day = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
        elif len(digits) == 7:
            year, month, day = int(digits[:3]) + 1911, int(digits[3:5]), int(digits[5:7])
        else:
            return None
        try:
            return dt.date(year, month, day).isoformat()
        except ValueError:
            return None

    response_date = _api_date(raw.get("date"))
    if response_date != as_of:
        LOG.warn(f"TWSE TAIEX 官方日期不符：預期 {as_of}，回傳 {raw.get('date')!r}")
        return None

    table = next((t for t in raw.get("tables", [])
                  if isinstance(t, dict)
                  and "價格指數" in str(t.get("title") or "")
                  and "報酬指數" not in str(t.get("title") or "")), None)
    if not table:
        LOG.warn(f"TWSE MI_INDEX {as_of} 找不到官方價格指數表")
        return None

    fields = table.get("fields") or []
    required = ("指數", "收盤指數", "漲跌(+/-)", "漲跌點數")
    if not all(k in fields for k in required):
        LOG.warn(f"TWSE MI_INDEX {as_of} TAIEX 表缺欄位：{fields}")
        return None
    ix = {k: fields.index(k) for k in required}
    row = next((r for r in table.get("data") or []
                if isinstance(r, (list, tuple))
                and len(r) > max(ix.values())
                and str(r[ix["指數"]]).strip() == "發行量加權股價指數"), None)
    if row is None:
        LOG.warn(f"TWSE MI_INDEX {as_of} 找不到發行量加權股價指數")
        return None

    close = _mi_num(row[ix["收盤指數"]])
    points = _mi_num(row[ix["漲跌點數"]])
    sign = re.sub(r"<[^>]*>", "", str(row[ix["漲跌(+/-)"]])).strip()
    if (close is None or points is None or sign not in ("+", "-", "X")
            or not math.isfinite(close) or not math.isfinite(points)):
        LOG.warn(f"TWSE MI_INDEX {as_of} TAIEX 數值解析失敗")
        return None
    signed_points = 0.0 if sign == "X" else (points if sign == "+" else -points)
    prev_close = close - signed_points
    if (not math.isfinite(close) or not math.isfinite(prev_close)
            or close <= 0 or prev_close <= 0 or close < 1000 or close > 100000):
        LOG.warn(f"TWSE MI_INDEX {as_of} TAIEX 數值不合理：close={close} prev={prev_close}")
        return None
    return {
        "close": round(close, 2),
        "prev_close": round(prev_close, 2),
        "chg_pct": round(signed_points / prev_close * 100, 2),
        "as_of": as_of,
        "source": "TWSE MI_INDEX",
        "finalized": True,
    }


def _fetch_twse_taiex_close(as_of):
    """取得指定日期 TWSE 官方 TAIEX 收盤；無法精確核驗時回傳 None。"""
    # type=IND 的官方價格指數表包含發行量加權股價指數（TAIEX）及類股指數；
    # ALLBUT0999 不是本功能需要切換的修正方向。
    raw = fetch_json(TWSE_MI_INDEX_IND_URL.format(d=str(as_of).replace("-", "")),
                     timeout=30, attempts=2)
    return _parse_twse_taiex_close(raw, str(as_of))


def _fetch_twse_sector_history(today=None):
    """每日無狀態回抓最多 21 個有效交易日；每個日期回應同時含兩個類股指數。

    - 回溯窗口 60 日曆日（TWSE_SECTOR_LOOKBACK_DAYS），跨春節連假仍有餘裕。
    - 重用既有交易日曆（_load_trade_calendar_days）跳過國定假日，避免白打 API；
      日曆未涵蓋時退回工作日推導（週末跳過）。
    - 每日先打主端點（attempts=2 有限重試）並解析；解析缺漏任一指數
      （含例外／stat 異常／缺價格表）才打備援端點補缺漏，且不覆蓋主端點已成功者，
      避免正常路徑重複請求；兩端點均無有效資料才略過該日並留 warn。
    - 歷史不足時最新 close 仍更新（P3-2 決策），chg_20d 交由 calc_chg_20d 回 None（不推算、不填補）。
    """
    if today is None:
        today = _taipei_today()
    cal_list = _load_trade_calendar_days()
    cal_days = set(cal_list)
    cal_min = cal_list[0] if cal_list else None
    cal_max = cal_list[-1] if cal_list else None
    found = {name: [] for name in TWSE_SECTOR_INDEX_NAMES}
    for offset in range(TWSE_SECTOR_LOOKBACK_DAYS):
        day = today - dt.timedelta(days=offset)
        day_iso = day.isoformat()
        # 交易日判定：日曆涵蓋範圍內只取交易日；範圍外退回跳週末
        if cal_min is not None and cal_max is not None and cal_min <= day_iso <= cal_max:
            if day_iso not in cal_days:
                continue
        elif day.weekday() >= 5:
            continue
        # 第三輪補強：備援端點依「解析結果」啟動，不只看 Exception。
        # 主端點 HTTP 200 但 stat 異常／缺價格表／兩指數均無效 → 解析為空 → 試備援採其結果；
        # 主端點只缺單一指數 → 保留已成功者，僅以備援補缺漏，不得覆蓋已成功者。
        parsed = {}
        primary_err = None
        try:
            raw = fetch_json(
                TWSE_MI_INDEX_IND_URL.format(d=day.strftime("%Y%m%d")),
                timeout=30, attempts=2,
            )
            parsed = _parse_twse_mi_index_ind(raw, day_iso)
        except Exception as e:
            primary_err = e
        primary_reason = (f"主端點例外：{primary_err}" if primary_err is not None
                          else "主端點解析無有效類股資料")
        missing = [n for n in TWSE_SECTOR_INDEX_NAMES if n not in parsed]
        if missing:
            try:
                raw_b = fetch_json(
                    TWSE_MI_INDEX_IND_BACKUP_URL.format(d=day.strftime("%Y%m%d")),
                    timeout=30, attempts=2,
                )
                parsed_b = _parse_twse_mi_index_ind(raw_b, day_iso)
            except Exception as e:
                parsed_b = {}
                LOG.warn(f"TWSE 類股指數 {day_iso} 備援端點取得失敗（{primary_reason}；備援錯誤：{e}）")
            filled = [n for n in missing if n in parsed_b]
            for n in filled:
                parsed[n] = parsed_b[n]
            if filled:
                LOG.warn(f"TWSE 類股指數 {day_iso} {primary_reason}，備援端點補齊 {filled}（缺漏 {missing}）")
            elif not parsed:
                LOG.warn(f"TWSE 類股指數 {day_iso} 主備援端點均無有效資料，略過該日（{primary_reason}）")
        if not parsed:
            time.sleep(0.25)
            continue
        for name in found:
            if name in parsed and len(found[name]) < 21:
                found[name].append(parsed[name])
        if all(len(rows) >= 21 for rows in found.values()):
            break
        time.sleep(0.25)

    result = {}
    for name, newest_first in found.items():
        if not newest_first:
            LOG.warn(f"TWSE 類股指數 {name} 無有效收盤資料")
            continue
        rows = list(reversed(newest_first))
        closes = [r["close"] for r in rows]
        latest = newest_first[0]
        result[name] = {
            **latest,
            "source": "TWSE MI_INDEX type=IND",
            "chg_20d": calc_chg_20d(closes),
        }
        result[name]["daily"] = [
            {**r, "source": "TWSE MI_INDEX type=IND", "chg_20d": calc_chg_20d(closes[:i + 1])}
            for i, r in enumerate(rows)][-ACCUMULATE_SESSIONS:]
        if result[name]["chg_20d"] is None:
            LOG.warn(f"TWSE 類股指數 {name} 有效收盤僅 {len(closes)} 筆，chg_20d 留 null")
    return result



def classify_etf_market(yf: str, market: str | None = None) -> str:
    """正式 ETF 市場分類函式，供 Writer 與測試呼叫。

    分類規則（與 fetch_data.py P4 Writer 一致）：
      1. 若資料中有明確 market 欄位，優先採用（TW/TW-ETF → TW，US/US-ETF → US，其他 → International）
      2. TW: yf 以 .TW 或 .TWO 結尾 → TW
      3. US: 僅限經確認的美股 ETF allowlist → US
      4. International: 其他交易所後綴（.SS/.SZ/.HK/.T/.DE/.L/.PA 等） → International
      5. 無法判定的代碼 → unclassified

    回傳值：'TW' | 'US' | 'International' | 'unclassified'
    """
    _US_ETF_ALLOWLIST = {"SPY", "IVV", "VOO", "QQQ", "TLT", "GLD", "EEM"}
    _INTL_ETF_SUFFIXES = (".SS", ".SZ", ".HK", ".T", ".DE", ".L", ".PA")

    # 1. 優先使用明確市場資訊
    if market == "TW" or market == "TW-ETF":
        return "TW"
    if market == "US" or market == "US-ETF":
        return "US"
    if market and market not in ("TW", "US", "TW-ETF", "US-ETF", None):
        # 已知非 TW/US 市場，歸為 International
        return "International"

    # 2. TW: .TW 或 .TWO 結尾
    if yf and (yf.endswith(".TW") or yf.endswith(".TWO")):
        return "TW"

    # 3. US: 僅限經確認的美股 ETF allowlist
    if yf and yf in _US_ETF_ALLOWLIST:
        return "US"

    # 4. International: 其他交易所後綴
    if yf and any(yf.endswith(s) for s in _INTL_ETF_SUFFIXES):
        return "International"

    # 5. 無法判定的代碼
    return "unclassified"


# 每次更新都重送最近幾個交易日：盤中抓到的值會在下一班被正式收盤價更正，漏跑的日子也會自動補上。
ACCUMULATE_SESSIONS = 10


def _blank_dates(h, dates):
    """清空已知錯誤的日線（佔位值、indices-config.json 的 excluded_dates）。

    保留該列代表當天有開市，隔天才不會誤用更早的收盤價當昨收。"""
    bad = set(dates)
    if not bad:
        return h
    h = h.astype(float)
    h.loc[[d.date().isoformat() in bad for d in h.index]] = math.nan
    return h


def _placeholder_days(h):
    """無成交且開高低收全同的日線：來源的佔位值，不是成交價（實例：2026-12-18 港、中 ETF）。"""
    if not {"Open", "High", "Low", "Close", "Volume"} <= set(h.columns):
        return []
    flat = (h["Volume"] == 0) & (h["Open"] == h["Close"]) & (h["High"] == h["Close"]) & (h["Low"] == h["Close"])
    return sorted({i.date().isoformat() for i in h.index[flat]})


def _previous_close(closes, i, day, quote):
    """前一交易日的收盤價；當天缺值時，只有最新交易日可改用報價公布的昨收，否則回 None。"""
    prev = closes[i - 1] if i else None
    if prev is None and quote and quote[0] == day:
        prev = quote[2]
    return prev


def _daily_rows(h, market, ohlcv=False, quote=None, filled=None):
    """把日線轉成最近 ACCUMULATE_SESSIONS 個交易日的逐日列（未四捨五入的收盤價計算漲跌幅）。

    h 保留沒有收盤價的交易日；前一交易日缺值時昨收與漲跌幅留空，不以更早的收盤價代替。
    """
    closes = [float(v) if _cp.is_valid_price(v) else None for v in h["Close"].tolist()]
    days = [d.date().isoformat() for d in h.index]

    def price(v):
        # 低價標的（匯率、銅、歐元計價 ETF）保留 4 位小數，避免累積的歷史失真
        return round(v, 2 if abs(v) >= 100 else 4) if _cp.is_finite_number(v) else None

    rows = []
    for i in range(max(0, len(closes) - ACCUMULATE_SESSIONS), len(closes)):
        close, day = closes[i], days[i]
        if close is None:
            continue
        prev = _previous_close(closes, i, day, quote)
        row = {
            "close": price(close),
            "prev_close": price(prev),
            "chg_pct": round((close - prev) / prev * 100, 2) if prev else None,
            "chg_20d": calc_chg_20d(closes[:i + 1]),
            "as_of": day,
            "finalized": _mm.session_final(market, day),
            # 昨收取自哪一天；同交易所其他標的證實中間還有交易日時，據此清除（不寫入檔案）
            "prev_day": days[i - 1] if i and closes[i - 1] is not None else None,
        }
        if day in (filled or {}):
            row["source"] = filled[day]
        if ohlcv:
            bar = h.iloc[i]
            row.update({k.lower(): price(float(bar[k])) for k in ("Open", "High", "Low") if k in h})
            if "Volume" in h and _cp.is_finite_number(float(bar["Volume"])):
                row["volume"] = int(bar["Volume"])
        rows.append(row)
    return rows


def _accumulate_month_files(domain, category, records, expected, stamp, note, siblings=None, drop=(), sessions=None):
    """把本輪逐日資料依日期寫入各自月份的檔案（一個月一檔）。

    records：list 型為逐日列；object 型（macro、alternatives）為 {id: {..., "history": [...]}}。
    expected：本類別應有的代號，用來計算缺漏。
    drop：從既有月檔移除的項目，list 型為 (代號, 日期)，object 型為指標代號。
    sessions：{交易所: 開市日集合}，用來核對昨收是否為前一交易日。回傳 {"name", "ok", "status", "skipped"}。
    """
    name = f"{domain}/{category}"
    is_object = isinstance(records, dict)
    id_field = "yf" if domain == "global-market" else "code"
    got = set(records) if is_object else {r[id_field] for r in records}
    failed = [c for c in expected if c not in got]
    status = "failed" if not got else "partial" if failed else "complete"
    if not expected:
        LOG.info(f"{name} 無設定標的，跳過月檔寫入")
        return {"name": name, "ok": True, "status": status, "skipped": True}
    if not got:
        LOG.warn(f"{name} 本輪 0 筆有效行情，保留既有月檔")
        return {"name": name, "ok": False, "status": status, "skipped": False}

    by_month = {}
    if is_object:
        for key, entry in records.items():
            for point in entry["history"]:
                month_entry = by_month.setdefault(point["as_of"][:7], {}).setdefault(key, {**entry, "history": []})
                month_entry["history"].append(point)

        def merge(old, new):
            return _mm.merge_entries(old, new, drop)
    else:
        for row in records:
            by_month.setdefault(row["as_of"][:7], []).append(row)

        def merge(old, new):
            kept = [r for r in old or [] if (r.get(id_field) or r.get("yf"), r.get("as_of")) not in drop]
            return _mm.merge_rows(kept, new, id_field, sessions)

    ok = True
    for month, chunk in sorted(by_month.items()):
        days = [p["as_of"] for e in chunk.values() for p in e["history"]] if is_object else [r["as_of"] for r in chunk]
        try:
            result = write_month_file(
                domain=domain, category=category, records=chunk, source="yfinance (免 key)",
                month=month, as_of=max(days), published_at=stamp, merge=merge, siblings=siblings,
                extra_meta={
                    "status": status, "success_count": len(expected) - len(failed),
                    "expected_count": len(expected), "failed_indicators": failed, "note": note,
                },
            )
        except Exception as e:
            result = {"status": "failed", "error": str(e)}
        if result["status"] == "complete":
            LOG.info(f"{name} {month} 月檔寫入完成：本輪 {len(got)}/{len(expected)} 檔，月檔累積 {result['record_count']} 筆")
        else:
            ok = False
            LOG.warn(f"{name} {month} 月檔寫入失敗（舊 indices.json 不受影響）：{result.get('error')}")
    return {"name": name, "ok": ok, "status": status, "skipped": False}


def run_indices():
    """每日：yfinance 抓全球主要指數 + 各國代表 ETF + 巨集經濟指標，寫入 data/indices.json。"""
    try:
        import yfinance as yf
    except ImportError:
        LOG.error("yfinance 未安裝，無法抓指數/ETF/巨集指標（indices 模式跳過）")
        LOG.finish(False, error="yfinance 未安裝")
        return

    cfg_path = os.path.join(OUT, "indices-config.json")
    if not os.path.exists(cfg_path):
        LOG.error(f"缺少 {cfg_path}，無法執行 indices 模式")
        LOG.finish(False, error="缺少 indices-config.json")
        return

    cfg = json.load(open(cfg_path, encoding="utf-8"))
    stamp = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    
    # 支援新結構 (markets) 與舊結構 (indices/etfs/macro 根層級)
    if "markets" in cfg:
        LOG.info(f"indices 模式基準日 {stamp}，市場數={len(cfg['markets'])} (新結構 markets)")
        # 扁平化所有市場的 indices/etfs
        indices_cfg = []
        etfs_cfg = []
        stocks_cfg = []
        for m in cfg["markets"]:
            # 新結構的市場別記在 markets[].market，標的本身沒有 market 欄位；必須帶入每筆標的，
            # 否則下游依 market 篩選的 International Market 月檔會永遠判為「無資料」而跳過寫入。
            for key, bucket in (("indices", indices_cfg), ("etfs", etfs_cfg), ("stocks", stocks_cfg)):
                bucket.extend({**item, "market": item.get("market") or m.get("market")}
                              for item in m.get(key, []))
        macro_cfg = cfg.get("macro", [])
    else:
        LOG.info(f"indices 模式基準日 {stamp}，指數數={len(cfg.get('indices', []))}，ETF數={len(cfg.get('etfs', []))} (舊結構)")
        indices_cfg = cfg.get("indices", [])
        etfs_cfg = cfg.get("etfs", [])
        stocks_cfg = []
        macro_cfg = cfg.get("macro", [])

    sector_cache = {}
    sector_cache_loaded = False
    sector_official_ok = False
    fallback_used = {}  # 主代號 → 實際取得行情的備援代號（供月檔標示來源）
    daily = {}  # 代號 → 最近數個交易日的逐日列（供月檔累積）
    sessions = {}  # 交易所 → 本輪資料中的開市日
    placeholders = set()  # (代號, 日期)：來源的無成交佔位值，不寫入，並從既有月檔移除

    # 國際 ETF 與個股累積未還原收盤價。還原價會隨日後配息回頭改變，先存與後存的日子會對不起來。
    unadjusted = {i.get("yf") for i in stocks_cfg}
    unadjusted |= {i.get("yf") for i in etfs_cfg if classify_etf_market(i.get("yf", ""), i.get("market")) == "International"}
    stock_symbols = {i.get("yf") for i in stocks_cfg}

    def fetch_one(item):
        nonlocal sector_cache_loaded, sector_official_ok
        if item.get("source") == "twse_mi_index_ind":
            if not sector_cache_loaded:
                try:
                    sector_cache.update(_fetch_twse_sector_history())
                    sector_official_ok = bool(sector_cache)
                except Exception as e:
                    LOG.warn(f"TWSE 類股指數整批取得失敗：{e}（將沿用舊資料）")
                    sector_cache.clear()
                    sector_official_ok = False
                sector_cache_loaded = True
            try:
                rec = sector_cache.get(item.get("official_name"))
                if not rec:
                    return None
                rec = dict(rec)
                rows = rec.pop("daily", None) or [rec]
                daily[item.get("yf")] = [{**r, "finalized": True} for r in rows if r.get("as_of")]
                return rec
            except Exception as e:
                LOG.warn(f"TWSE 類股指數 {item.get('official_name')} 解析異常：{e}")
                return None

        syms_to_try = [item.get("yf")]
        if item.get("fallback_yf"):
            syms_to_try.append(item["fallback_yf"])
        last_err = None
        for sym in syms_to_try:
            if not sym:
                continue
            try:
                t = yf.Ticker(sym)
                # 2026-12-09（Ivan 授權 PR）：period 1mo→3mo——1mo 窗口在月初/含假日市場（日經等）
                # 常不足 21 個交易日，導致 chg_20d 幾乎全數為 None（實查 2026-12-08：21 檔僅 FTSE 達標）。
                # 3mo 提供足夠窗深；chg_pct 仍取最後兩筆，不受窗深影響。
                raw = item.get("yf") in unadjusted
                # keepna：保留沒有收盤價的交易日，昨收才不會誤取更早的一天
                h = (t.history(period="3mo", interval="1d", auto_adjust=False, keepna=True) if raw
                     else t.history(period="3mo", interval="1d", keepna=True))
                if h is None or h.empty:
                    last_err = f"{sym} empty"
                    continue
                if raw:
                    fake = _placeholder_days(h)
                    placeholders.update((item.get("yf"), day) for day in fake)
                    h = _blank_dates(h, fake)
                h = _sp.sessions_only(_blank_dates(h, item.get("excluded_dates") or ()))
                valid = h.dropna(subset=["Close"])
                if valid.empty:
                    last_err = f"{sym} all NaN"
                    continue
                filled = {}
                quote = _sp.quote_previous(h, getattr(t, "history_metadata", None))
                h = _sp.fill_from_quote(h, quote, filled)
                if raw and sym not in stock_symbols and h["Close"].tail(ACCUMULATE_SESSIONS).isna().any():
                    try:
                        h = _sp.fill_from_moneydj(h, _sp.fetch_moneydj(sym), ACCUMULATE_SESSIONS, filled)
                    except Exception as e:
                        LOG.warn(f"{sym} MoneyDJ 備援取得失敗，缺少的日期留空：{e}")
                if filled:
                    LOG.info(f"{sym} 日線缺收盤價，已補：" + "、".join(f"{d}（{s}）" for d, s in sorted(filled.items())))
                still_missing = [str(d.date()) for d, c in h["Close"].tail(ACCUMULATE_SESSIONS).items() if c != c]
                if still_missing:
                    LOG.info(f"{sym} 來源沒有收盤價，留空：{'、'.join(still_missing)}")
                sessions.setdefault(_mm.exchange_of(sym), set()).update(str(d.date()) for d in h.index)
                daily[item.get("yf")] = _daily_rows(h, item.get("market"), ohlcv=item.get("yf") in stock_symbols,
                                                    quote=quote, filled=filled)
                if raw and "Adj Close" in h:
                    # indices.json 的漲跌幅維持原本的還原價口徑
                    h = h.assign(Close=h["Adj Close"])
                    valid = h.dropna(subset=["Close"])
                valid = h.dropna(subset=["Close"])  # 含剛補上的交易日
                last = valid.iloc[-1]
                close = float(last["Close"])
                # 只有一筆有效收盤時沒有前一日可比：留 null，不可拿自己當前收而算出假的 0%
                # 前一交易日缺收盤價時同樣留空，不以更早的收盤價代替
                closes = [float(c) if _cp.is_valid_price(c) else None for c in h["Close"].tolist()]
                last_i = max(i for i, c in enumerate(closes) if c is not None)
                prev_close = _previous_close(closes, last_i, str(last.name.date()), quote)
                chg_pct = round((close - prev_close) / prev_close * 100, 2) if prev_close else None
                # 20D（月漲跌）：正式計算函式 calc_chg_20d（本檔模組層）——測試直接驗證該函式，
                # 此處只負責餵入原始 Close 序列（NaN 由函式自行排除）
                chg_20d = calc_chg_20d(h["Close"].tolist())
                # Phase 3 洞偵測（2026-12-09；同日補強 I，Ivan）：三條件同時成立才警告——
                # close 有效（cp.is_valid_price：有限>0）＋chg_pct 有效（cp.is_finite_number：
                # 有限、可為負）＋chg_20d is None＝序列中段存在大量無效收盤（資料洞）——
                # transient 問題（日經 12-09 實例：班次當下有效 <20、重抓 60 筆全有效）。
                # 記 warning 使其可見（明班自癒可對照），不重抓、不補 0、不推估——維持 null
                # 即資料誠信。有效收盤筆數與報酬計算同源（cp._valid_closes_only——Infinity
                # /NaN/<=0/非數值一律排除，不另建第二套口徑）。
                if chg_20d is None and _cp.is_valid_price(close) and _cp.is_finite_number(chg_pct):
                    n_valid = len(_cp._valid_closes_only(h["Close"].tolist()))
                    LOG.warn(f"{item.get('yf')} ({item.get('name')}) chg_20d=None 但 close={round(close, 2)}："
                             f"3mo 窗口有效收盤僅 {n_valid} 筆（<20），疑似來源資料洞——明班重抓可對照")
                rec = {
                    "close": round(close, 2),
                    "prev_close": round(prev_close, 2) if prev_close is not None else None,
                    "chg_pct": chg_pct,
                    "chg_20d": chg_20d,
                    "as_of": str(last.name.date()),
                }
                if sym != item.get("yf"):
                    fallback_used[item.get("yf")] = sym
                if sym == "^TWII":
                    # 使用台股「最近已完成交易日」而非 yfinance 最新日線日期。
                    # 盤中 yfinance 可能已產生當日 bar，但 TWSE 尚未公布定稿收盤；
                    # 13:30 前 _expected_trade_day() 會回到前一有效交易日，避免把盤中日當收盤日。
                    target_as_of = _expected_trade_day()
                    try:
                        official = _fetch_twse_taiex_close(target_as_of)
                    except Exception as e:
                        official = None
                        LOG.warn(f"TWSE TAIEX 官方收盤核驗失敗（目標日 {target_as_of}）：{e}")
                    if official:
                        if rec["as_of"] == target_as_of:
                            if abs(official["close"] - rec["close"]) > max(1.0, rec["close"] * 0.001):
                                LOG.warn(f"TAIEX yfinance 與 TWSE 官方同日收盤不同："
                                         f"yfinance={rec['close']} official={official['close']}；採官方值")
                        else:
                            LOG.info(f"TAIEX yfinance 最新日期 {rec['as_of']} 與官方目標日 {target_as_of} 不同；"
                                     "略過跨日期價格比較")
                        # 20D 報酬也必須截止到同一個官方交易日，不能混用盤中最新 bar。
                        _target_date = dt.date.fromisoformat(target_as_of)
                        _target_history = h.loc[h.index.date <= _target_date]
                        official["chg_20d"] = calc_chg_20d(_target_history["Close"].tolist())
                        LOG.info(f"TAIEX 官方收盤已對齊最近完成交易日：{target_as_of}")
                        daily[sym] = [r for r in daily[sym] if r["as_of"] < target_as_of] + [dict(official)]
                        return official
                    rec["source"] = "yfinance"
                    rec["finalized"] = False
                    # 月檔不收未完成交易日；目標日沒有官方證據時標為未定稿，下一班取得官方值後更正
                    daily[sym] = [{**r, "finalized": False} if r["as_of"] == target_as_of else r
                                  for r in daily[sym] if r["as_of"] <= target_as_of]
                    LOG.warn(f"^TWII 最近已完成交易日 {target_as_of} 未取得 TWSE 官方收盤證據；"
                             f"yfinance 參考日期={rec['as_of']}，不得進入正式 Digest")
                return rec
            except Exception as e:
                last_err = f"{sym}: {e}"
                continue
        if last_err:
            LOG.warn(f"{item.get('yf')} ({item.get('name')}) 未取得：{last_err}")
        return None

    # 類股官方來源失敗時沿用前次合理有效值；異常量級（如 1,685,421）不保留。
    previous_indices = {}
    try:
        with open(os.path.join(OUT, "indices.json"), encoding="utf-8") as _fh:
            _old = json.load(_fh)
        previous_indices = {
            r.get("yf"): r for r in (_old.get("indices") or [])
            if isinstance(r, dict) and r.get("yf")
        }
    except (OSError, ValueError, TypeError):
        pass

    def build(items):
        out = []
        for item in items:
            sym = item.get("yf")
            if not sym:
                continue
            rec = fetch_one(item)
            row = {
                "market": item.get("market"),
                "name": item.get("name"),
                "yf": sym,
            }
            if "desc" in item:
                row["desc"] = item["desc"]
            if "tracks" in item:
                row["tracks"] = item["tracks"]
            if "since" in item:
                row["since"] = item["since"]
            if "rep" in item:
                row["rep"] = item["rep"]
            if rec:
                row.update(rec)
                # P1-1：官方成功路徑清除 stale 標示（僅 TWSE 類股來源需要明確狀態）
                if item.get("source") == "twse_mi_index_ind":
                    row["stale"] = False
                LOG.info(f"  {sym} {item.get('name')}: {rec['close']} ({rec['chg_pct']}%, as_of={rec['as_of']})")
            else:
                # 官方類股來源短暫失敗時，保留前次合理資料，不讓 null 覆寫有效 close。
                old = previous_indices.get(sym) if item.get("source") == "twse_mi_index_ind" else None
                if old and _valid_sector_close(old.get("close")):
                    for key in ("close", "prev_close", "chg_pct", "chg_20d", "as_of", "source"):
                        row[key] = old.get(key)
                    # P1-1：沿用舊資料必須標示 stale，保留原始 as_of 與原始 source，不得改標官方
                    row["stale"] = True
                    LOG.warn(f"  {sym} {item.get('name')}: 官方來源暫不可用，沿用前次有效值 as_of={old.get('as_of')} source={old.get('source')} (stale)")
                    out.append(row)
                    continue
                # 2026-12-09 PR #67 第二輪：失敗分支補 chg_20d: None——macro/indices 每筆結構一致
                row["close"] = None
                row["prev_close"] = None
                row["chg_pct"] = None
                row["chg_20d"] = None
                row["as_of"] = None
                LOG.warn(f"  {sym} {item.get('name')}: 未取得（留 null）")
            out.append(row)
        return out

    indices = build(indices_cfg)
    if daily.get("^TWII"):
        daily["^TWII"] = _apply_taiex_bars(daily["^TWII"], _official_taiex_bars(_expected_trade_day()))
    # MONTH_ONLY 的指數只累積在月檔，不進 indices.json（首頁不顯示）
    public_indices = [r for r in indices if r.get("yf") not in _mm.MONTH_ONLY]
    etfs = build(etfs_cfg)
    
    # 抓取巨集經濟指標
    macro_items = macro_cfg
    macro = {}
    for item in macro_items:
        item_id = item.get("id")
        if not item_id:
            continue
        rec = fetch_one(item)
        if rec:
            macro[item_id] = {
                "label": item.get("label"),
                "unit": item.get("unit"),
                "value": rec.get("close"),
                "prev_value": rec.get("prev_close"),
                "chg_pct": rec.get("chg_pct"),
                # 2026-12-02（Ivan 指示）：帶入 20D 月漲跌（fetch_one 從 3mo history 計算，
                # macro 構建時漏帶 → 前端 20D 永遠 '-'）
                "chg_20d": rec.get("chg_20d"),
                "as_of": rec.get("as_of"),
                "yf": item.get("yf"),
                "desc": item.get("desc") or item.get("label") or item_id
            }
            LOG.info(f"  {item_id} ({item.get('label')}): {rec['close']} ({rec['chg_pct']}%, as_of={rec['as_of']})")
        else:
            # 2026-12-09 PR #67 第二輪：失敗分支補 chg_20d: None——成功/失敗分支結構一致
            macro[item_id] = {
                "label": item.get("label"),
                "unit": item.get("unit"),
                "value": None,
                "prev_value": None,
                "chg_pct": None,
                "chg_20d": None,
                "as_of": None,
                "yf": item.get("yf"),
                "desc": item.get("desc") or item.get("label") or item_id
            }
            LOG.warn(f"  {item_id} ({item.get('label')}): 未取得（留 null）")
    LOG.stats["fetched"] = len(indices) + len(etfs) + len(macro)
    LOG.stats["written"] = sum(1 for r in indices + etfs if r.get("close") is not None) + sum(1 for v in macro.values() if v.get("value") is not None)

    # P1-1＋第三輪補強：meta.source 逐檔（^TWIIE／^TWIIF）判定 fresh／stale／無資料；
    # 不得只看 sector_official_ok 或任一檔成功就宣稱兩檔皆已更新。
    _twse_status = {}
    for _sym in ("^TWIIE", "^TWIIF"):
        _row = next((r for r in indices if r.get("yf") == _sym), None)
        if _row is None or _row.get("close") is None:
            _twse_status[_sym] = "missing"
        elif _row.get("stale") is False:
            _twse_status[_sym] = "fresh"
        else:
            _twse_status[_sym] = "stale"
    _twse_states = set(_twse_status.values())
    if _twse_states == {"fresh"}:
        _twse_source_note = " + TWSE MI_INDEX type=IND（電子／金融類股指數，已更新）"
    elif "fresh" in _twse_states and "stale" in _twse_states:
        _twse_source_note = " + TWSE MI_INDEX type=IND（部分指數沿用舊值，見各列 stale 標示）"
    elif "fresh" in _twse_states:  # fresh + missing（僅兩檔，不可能同時含 stale）
        _twse_source_note = " + TWSE MI_INDEX type=IND（部分指數已更新，另一指數本次無資料）"
    elif "stale" in _twse_states and "missing" in _twse_states:
        _twse_source_note = "（TWSE 類股指數本次未更新：一檔沿用舊值，另一檔本次無資料）"
    elif "stale" in _twse_states:  # 兩檔皆 stale
        _twse_source_note = "（TWSE 類股指數本次未更新，沿用舊值）"
    else:
        _twse_source_note = "（TWSE 類股指數本次無資料）"
    meta = {
        "as_of": stamp,
        "source": f"yfinance (免 key, 雲端 pip install){_twse_source_note}",
        "schema_version": SCHEMA_VERSION,
        "index_count": len(public_indices),
        "etf_count": len(etfs),
        "macro_count": len(macro),
        "note": "收盤/漲跌% 每日更新；as_of 為該標的最後交易日（跨時區可能非同日）。巨集指標含 VIX、匯率、大宗商品、加密貨幣。TWSE 類股指數 stale=True 表示沿用舊值未更新。",
    }
    _atomic_write_json(os.path.join(OUT, "indices.json"),
                       {"meta": meta, "indices": public_indices, "etfs": etfs, "macro": macro},
                       indent=2)

    # ===== P1／P2 月檔：一個月一檔，逐日累積 =====
    def _month_rows(cfg_items, id_field):
        rows = []
        for item in cfg_items:
            sym = item.get("yf")
            extra = {"source_symbol": fallback_used[sym]} if sym in fallback_used else {}
            rows.extend({id_field: sym, "market": item.get("market"), "name": item.get("name"), **extra, **r}
                        for r in daily.get(sym, []))
        return rows

    def _symbols(cfg_items):
        return [i["yf"] for i in cfg_items if i.get("yf")]

    # 國際個股只寫入 P2 月檔預存，不進 indices.json，網站目前也不顯示。
    for item in stocks_cfg:
        fetch_one(item)

    _intl_indices_cfg = [i for i in indices_cfg if i.get("market") in ("CN", "HK", "JP", "KR", "EU")]
    _intl_etfs_cfg = [i for i in etfs_cfg if i.get("market") in ("CN", "HK", "JP", "EU")]
    _gm_unavailable = [{
        "yf": r.get("yf"), "name": r.get("name"), "market": r.get("market"), "desc": r.get("desc", ""),
        "status": "unavailable", "reason": "close_null", "note": "無有效行情資料，保留代碼及追蹤需求",
    } for r in indices if r.get("close") is None]
    _new_writers = [
        _accumulate_month_files(
            "global-market", "indices", _month_rows(indices_cfg, "yf"), _symbols(indices_cfg), stamp,
            "全球股價指數，每檔每個交易日一列。台股指數採 TWSE 官方收盤（標示於 source 欄）；"
            "finalized=false 為盤中或未核驗，下次更新時更正。無行情者列於 unavailable_indices。",
            siblings={"unavailable_indices": _gm_unavailable}, sessions=sessions),
        _accumulate_month_files(
            "international-market", "indices", _month_rows(_intl_indices_cfg, "code"), _symbols(_intl_indices_cfg), stamp,
            "國際指數（CN／HK／JP／KR／EU），每檔每個交易日一列。固定資料見 international-indices-info.json。",
            sessions=sessions),
        _accumulate_month_files(
            "international-market", "etfs", _month_rows(_intl_etfs_cfg, "code"), _symbols(_intl_etfs_cfg), stamp,
            "國際 ETF（CN／HK／JP／EU），每檔每個交易日一列，收盤價未還原配息。固定資料見 international-etfs-info.json。",
            drop=placeholders, sessions=sessions),
    ]
    if stocks_cfg:
        _new_writers.append(_accumulate_month_files(
            "international-market", "stocks",
            [{k: v for k, v in r.items() if k != "name"} for r in _month_rows(stocks_cfg, "code")], _symbols(stocks_cfg), stamp,
            "國際個股，每檔每個交易日一列，價格未還原配息，以當地交易幣別計價（AZN.L 為便士）。"
            "名稱等固定資料見 international-stocks-info.json。", drop=placeholders, sessions=sessions))

    # Workflow 成功語意：新 Writer 失敗不影響舊 indices.json，但須明確回報
    _new_writers_failed = [w for w in _new_writers if not w["ok"] and not w["skipped"]]
    _new_writers_partial = [w for w in _new_writers if w["ok"] and not w["skipped"] and w["status"] == "partial"]
    _new_writers_skipped = [w for w in _new_writers if w["skipped"]]
    _new_writers_written = [w for w in _new_writers if w["ok"] and not w["skipped"] and w["status"] == "complete"]

    # 決定 indices 工作最終狀態（新 Writer 失敗不影響舊 indices.json 寫入，但須反映在 summary）
    _all_skipped = len(_new_writers_skipped) == len(_new_writers) and len(_new_writers) > 0
    if _all_skipped:
        _indices_final_status = "skipped"
        _final_error = None
    elif _new_writers_failed and not _new_writers_written and not _new_writers_partial:
        _indices_final_status = "failed"
        _final_error = f"新 Writer 全部失敗：{', '.join(w['name'] for w in _new_writers_failed)}"
    elif _new_writers_failed or _new_writers_partial:
        _indices_final_status = "partial"
        _failed_names = [w['name'] for w in _new_writers_failed]
        _partial_names = [w['name'] for w in _new_writers_partial]
        _final_error = None
        if _failed_names:
            _final_error = f"部分新 Writer 失敗：{', '.join(_failed_names)}"
        elif _partial_names:
            _final_error = f"部分新 Writer 寫入 partial：{', '.join(_partial_names)}"
    else:
        # 全部成功
        _indices_final_status = "success"
        _final_error = None

    # 輸出摘要（不得出現「所有 Writer 寫入成功」卻同時有 failed 狀態）
    if _new_writers_failed:
        LOG.warn(f"新 Writer 寫入失敗（舊 indices.json 不受影響）：{', '.join(w['name'] for w in _new_writers_failed)}")
    if _new_writers_partial:
        LOG.info(f"新 Writer 部分成功（partial）：{', '.join(w['name'] for w in _new_writers_partial)}")
    if _new_writers_skipped:
        LOG.info(f"新 Writer 空資料跳過（skipped）：{', '.join(w['name'] for w in _new_writers_skipped)}")
    if _new_writers_written:
        LOG.info(f"新 Writer 寫入完成（written）：{', '.join(w['name'] for w in _new_writers_written)}")
    if not _new_writers_failed and not _new_writers_partial and not _new_writers_written and not _new_writers_skipped:
        LOG.info("所有新 Writer 已處理（無活動項目）")

    # 總經（匯率、利率）與 alternatives（黃金、原油、銅、VIX、比特幣）月檔；分類依 indices-config.json 的 group。
    # 失敗只記警告，不影響已寫入的 indices.json。alternatives 寫入成功後，才從 macro 月檔移除已搬走的指標。
    _group_ids = {"macro": [], "alternatives": []}
    for item in macro_cfg:
        if item.get("id"):
            _group_ids["alternatives" if item.get("group") == "alternatives" else "macro"].append(item["id"])
    _macro_entries = {}
    for item in macro_cfg:
        if item.get("id") and daily.get(item.get("yf")):
            _macro_entries[item["id"]] = {
                "label": item.get("label"), "unit": item.get("unit"), "yf": item.get("yf"),
                "desc": item.get("desc") or item.get("label") or item["id"],
                "history": [{"as_of": r["as_of"], "value": r["close"], "prev_value": r["prev_close"],
                             "chg_pct": r["chg_pct"], "chg_20d": r["chg_20d"], "finalized": r["finalized"]}
                            for r in daily[item["yf"]]],
            }
    _moved = ()
    for _category, _note in (
            ("alternatives", "黃金、原油、銅、VIX、比特幣。每個指標每日一列，close 為指標數值。"),
            ("macro", "匯率與利率。us10y 為美國 10 年期公債殖利率，屬利率，不是匯率。每個指標每日一列，close 為指標數值。")):
        _ids = _group_ids[_category]
        _result = _accumulate_month_files(
            "global-market", _category, {k: v for k, v in _macro_entries.items() if k in _ids},
            _ids, stamp, _note, drop=_moved)
        if _category == "alternatives" and _result["ok"]:
            _moved = tuple(k for k in _ids if k in _macro_entries)

    # 台股、美股 ETF 月檔各由 tw_etf_months.py、fetch_us_etf_market.py 單一寫入，這裡不可再寫：
    # 欄位格式與日期來源不同，會讓同一檔出現重複或互相覆蓋的列。

    # 歷史快照（2026-12-02 Ivan 指示：要有記錄數據的功能，可比對歷史）——
    # 每日一份 data/indices-history/<date>.json（indices+etfs+macro 全量），
    # 供前端/分析比對過去任一天的全球股市、情緒與原物料數值。
    _ih_dir = os.path.join(OUT, "indices-history")
    try:
        os.makedirs(_ih_dir, exist_ok=True)
        _ih_path = os.path.join(_ih_dir, f"{stamp.replace('-', '')}.json")
        if os.path.exists(_ih_path):
            LOG.info(f"indices 歷史快照 {_ih_path} 已存在，不覆蓋")
        else:
            _atomic_write_json(_ih_path,
                               {"meta": meta, "indices": public_indices, "etfs": etfs, "macro": macro},
                               indent=2)
            LOG.info(f"indices 歷史快照寫入 {_ih_path}")
    except OSError as e:
        LOG.warn(f"indices 歷史快照寫入失敗（不影響主檔）：{e}")

    LOG.stats["details"]["index_count"] = len(public_indices)
    LOG.stats["details"]["etf_count"] = len(etfs)
    LOG.info(f"完成 → data/indices.json (indices={len(public_indices)}, etfs={len(etfs)})")
    # 新 Writer 全部失敗時，indices 工作不得標記為成功
    _finish_success = _indices_final_status not in ("failed", "partial")
    _finish_outcome = _indices_final_status
    LOG.finish(_finish_success, outcome=_finish_outcome, error=_final_error)


# ===== TWII K 線 =====
TWSE_TAIEX_OHLC_URL = "https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={d}&response=json"


def _official_taiex_bars(last_day, fetch=None):
    """證交所加權指數每日開高低收（本月與上月）→ {ISO 日期: K 棒}，只收 last_day（含）以前。

    查詢失敗的月份略過，沿用 yfinance 的資料。"""
    end = dt.date.fromisoformat(last_day)
    out = {}
    for month in (end.replace(day=1) - dt.timedelta(days=1), end):
        try:
            raw = (fetch or fetch_json)(TWSE_TAIEX_OHLC_URL.format(d=month.strftime("%Y%m01")),
                                        timeout=30, attempts=2)
            for r in raw["data"]:
                y, m, d = str(r[0]).split("/")
                day = dt.date(int(y) + 1911, int(m), int(d)).isoformat()
                o, h, l, c = (_mi_num(v) for v in r[1:5])
                if day <= last_day and all(v and v > 0 for v in (o, h, l, c)):
                    out[day] = {"time": day, "open": o, "high": h, "low": l, "close": c}
        except Exception as e:  # noqa: BLE001 — 官方查不到時仍可用 yfinance
            LOG.warn(f"TWSE TAIEX 每日開高低收（{month:%Y-%m}）查詢失敗：{e}")
    return out


def _apply_taiex_bars(rows, official):
    """月檔的加權指數列改用證交所開高低收；昨收取自同樣有官方值的前一列。"""
    out, prev = [], None
    for row in sorted(rows, key=lambda r: r["as_of"]):
        bar = official.get(row["as_of"])
        if bar and str(row.get("source") or "").startswith("TWSE"):
            # 已是官方收盤：收盤一致才補開高低，不改既有數值
            if abs(bar["close"] - row["close"]) < 0.01:
                row = {**row, **{k: bar[k] for k in ("open", "high", "low")}}
        elif bar:
            row = {**row, **{k: bar[k] for k in ("open", "high", "low", "close")},
                   "source": "TWSE MI_5MINS_HIST", "finalized": True}
            if prev:
                row.update(prev_close=prev["close"], chg_pct=round((bar["close"] / prev["close"] - 1) * 100, 2))
        out.append(row)
        prev = bar
    return out


def _merge_bars(rows, official):
    """官方 K 棒覆蓋同日資料並補上缺日，依日期排序。"""
    merged = {r["time"]: r for r in rows}
    merged.update(official)
    return [merged[day] for day in sorted(merged)]


def fetch_twii_kline(days=360, out_path=None):
    """抓取台灣加權股價指數 (^TWII, yfinance 免 key) 最近 days 個交易日的 OHLC，
    寫入 data/twii_kdata.js (const TWII_KDATA=[...]，前端 index.html 直接吃，零改動)。"""
    try:
        import yfinance as yf
    except ImportError:
        LOG.warn("yfinance 未安裝，跳過 TWII K 線（twii 模式需先 pip install yfinance）")
        return False
    try:
        t = yf.Ticker("^TWII")
        h = t.history(period=f"{days + 20}d", interval="1d")
        if h is None or h.empty:
            LOG.warn("^TWII 回傳空，跳過 TWII K 線")
            return False
        valid = h.dropna(subset=["Open", "High", "Low", "Close"])
        if valid.empty:
            LOG.warn("^TWII 全為 NaN，跳過 TWII K 線")
            return False
        rows = []
        for ts, r in valid.iterrows():
            rows.append({
                "time": ts.date().isoformat(),
                "open": round(float(r["Open"]), 2),
                "high": round(float(r["High"]), 2),
                "low": round(float(r["Low"]), 2),
                "close": round(float(r["Close"]), 2),
            })
        # yfinance 常缺最近一日收盤（2026-12-28 整列被丟掉），以證交所定稿值覆蓋並補齊
        rows = _merge_bars(rows, _official_taiex_bars(_expected_trade_day()))[-days:]
        if out_path is None:
            out_path = os.path.join(OUT, "twii_kdata.js")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("const TWII_KDATA=" + json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + ";\n")
            f.write("if(typeof window!=='undefined')window.TWII_KDATA=TWII_KDATA;\n")
        LOG.stats["written"] = len(rows)
        LOG.stats["details"]["twii_days"] = len(rows)
        LOG.stats["details"]["twii_range"] = f"{rows[0]['time']}~{rows[-1]['time']}"
        LOG.info(f"TWII K 線寫入 {len(rows)} 天 → {os.path.basename(out_path)} ({rows[0]['time']}~{rows[-1]['time']})")
        return True
    except Exception as e:
        LOG.warn(f"TWII K 線抓取失敗：{e}")
        return False


def run_twii():
    """每日：yfinance 抓台灣加權指數 K 線 (360 交易日窗口：首頁看 180 日時，180 日均線要多 179 天才能畫滿) → data/twii_kdata.js"""
    LOG.info("開始抓取 TWII 加權指數 K 線 (yfinance ^TWII, 360 日窗口)")
    ok = fetch_twii_kline(days=360)
    if ok:
        LOG.finish(True)
    else:
        LOG.finish(False, error="TWII K 線未取得")


def fetch_industry_map():
    """
    Retrieve industry code mapping from TWSE t187ap03_L.
    Returns a dict {stock_symbol: industry_code}.
    On failure, returns empty dict.
    """
    url = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
    try:
        raw = fetch_json(url, timeout=30)
        if not isinstance(raw, list):
            LOG.warn("t187ap03_L response is not a list")
            return {}
        industry_map = {}
        for r in raw:
            sym = str(r.get("公司代號", "")).strip()
            ind_code = str(r.get("產業別", "")).strip()
            if sym and ind_code:
                industry_map[sym] = ind_code
        LOG.info(f"Fetched industry map for {len(industry_map)} stocks")
        return industry_map
    except Exception as e:
        LOG.warn(f"Failed to fetch industry map: {e}")
        return {}


def apply_industry_to_stocks(stocks, industry_map, codes, fallback):
    """
    Update the 'ind' field of each stock in stocks based on industry_map.
    industry_map: dict {symbol: industry_code}
    codes: dict {industry_code: industry_name}
    fallback: default industry name if code not found
    Modifies stocks list in place.
    """
    updated = 0
    for s in stocks:
        sym = s.get("sym")
        if not sym:
            continue
        ind_code = industry_map.get(sym)
        if ind_code is None:
            # keep existing ind if no data
            continue
        ind_name = codes.get(ind_code, fallback)
        if s.get("ind") != ind_name:
            s["ind"] = ind_name
            updated += 1
    LOG.info(f"Applied industry classification to {updated} stocks")
def _record_unexpected_daily_failure(error):
    """daily 主流程未預期例外時補上 failed outcome；不覆蓋已形成的明確結果。"""
    if MODE != "daily" or LOG.stats.get("outcome"):
        return
    try:
        _record_outcome([], failed=True, reason=f"未預期例外：{error}")
    except Exception as record_error:
        LOG.warn(f"未預期例外的 failed outcome 無法記錄：{record_error}")


if __name__ == "__main__":
    try:
        if MODE == "weekly":
            run_weekly()
        elif MODE == "indices":
            run_indices()
        elif MODE == "twii":
            run_twii()
        else:
            run_daily()
    except Exception as e:
        # 任何未被個別函式攔截的非預期例外，先補足 daily 的 failed outcome，
        # 再寫入結構化 log 並往外拋；不覆蓋已形成的明確 outcome。
        LOG.error(f"未預期例外，執行中止：{e}")
        _record_unexpected_daily_failure(e)
        LOG.finish(False, error=f"未預期例外：{e}")
        raise

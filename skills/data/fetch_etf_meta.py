#!/usr/bin/env python3
"""ETF 規模／受益人數等補充資料：**官方自動化抓取**（2026-11-15 導入）。

背景：`parse_etf_meta.py`（半自動）檔頭原本記載「兩站表格是 JS 動態載入、找不到穩定 API」，
因此長期靠人工下載 CSV，`data/etf-meta.json` 停在 2026-11-02。
2026-11-15 實測找到兩個可直接程式化取得的官方端點（使用者 Ivan 提供並決定自動化）：

| 市場 | 端點 | 實測 |
|---|---|---|
| TWSE | `https://wwwc.twse.com.tw/zh/ETFortune/etfExcel?...` | HTTP 200、`text/csv;charset=ms950`、約 248 列 |
| TPEx | `https://info.tpex.org.tw/api/etfFilter`（篩選頁背後的資料 API） | HTTP 200、`application/json`、約 118 檔 |

策略（Ivan 2026-11-15 決策）：**官方自動化優先，失敗才由人工 CSV 備援**。

- TWSE 成功 → 覆寫 `data/raw/twse_etf.csv`（同時更新人工備援檔）→ 用 `parse_etf_meta.parse_twse()` 解析
- TWSE 失敗 → 沿用既有的 `data/raw/twse_etf.csv`（人工匯出），並在 meta 標記 `manual`
- TPEx 成功 → 解析 JSON
- TPEx 失敗 → 依序退回 (1) 人工 `data/raw/tpex_etf.csv` (2) 上次 `etf-meta.json` 的 TPEx 資料
- 兩邊都失敗且無備援 → **不覆寫**既有檔

安全護欄：新結果檔數若比上次少 20% 以上，視為來源異常，中止不覆寫。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse_etf_meta as pem  # noqa: E402  重用既有 CSV 解析器（單一解析來源）
from data_rules import is_holding_outdated  # noqa: E402
import scope_rules  # noqa: E402  六檔期貨 ETF allowlist——與 fetch_data.py 同源，單一清單
from etf_fee_rules import compute_fee_fields  # noqa: E402  個別 ETF 規則；禁止套用通用級距


def build_etfs(twse, tpex, prev_etfs, notes=None, pending_syms=()):
    """合併端點資料與上次結果，套用 U 尾 allowlist 保留機制（純函式，便於回歸測試）。

    2026-12-05 修復（取代 2026-12-02 的「U 尾排除」——該指示已由 2026-12-04 PR #32
    逆轉：六檔上市期貨 ETF 正式收錄；fetch_data.py 以 scope_rules.FUTURES_ETF_SYMBOLS
    同源 allowlist 收錄行情/K 線/prices，本檔口徑必須一致）：
      A. 官方端點有回傳的標的依正常流程更新——官方新資料為準，不以舊資料無條件覆蓋。
      B. 官方投資篩選器端點結構性不含 U 尾期貨 ETF——上次 etf-meta.json 已存在的六檔，
         必須「完整原紀錄」保留（費率、來源 URL、驗證狀態等全部既有欄位，不得只重建
         代碼與名稱），加 meta_scope="previous_preserved" 標記，防止每日重建洗掉已驗證資料。
      D. 官方已公告上市、但篩選器尚未收錄的新 ETF（pending_syms＝etf-classification-overrides.json）
         比照 B 保留上次紀錄；篩選器收錄後自動改用官方資料。實例：2026-12-23 週更洗掉 00423A、00425A。
      C. 一般 U 尾代號（7xxxxU 權證等）仍排除，與 fetch_data.py 口徑一致。
    """
    notes = notes if notes is not None else []
    endpoint_rows = list(twse) + list(tpex)
    endpoint_syms = {str(r.get("sym", "")) for r in endpoint_rows}
    etfs = [r for r in endpoint_rows
            if not scope_rules.is_excluded_u(str(r.get("sym", "")))]
    # 保留上次人工核實的配息、保管銀行與投信個別商品頁；TPEx 優先採用官方 API 最新 issuerLink。
    prev_by_sym = {x.get("sym"): x for x in prev_etfs if x.get("sym")}
    for r in etfs:
        pem.merge_existing_metadata(r, prev_by_sym.get(r.get("sym")))
    # B) U 尾六檔保留：端點未回傳、但上次結果已存在 → 完整原紀錄保留（含費率與 provenance）
    present = {str(r.get("sym", "")) for r in etfs}
    preserved_syms = []
    for sym in sorted(set(scope_rules.FUTURES_ETF_SYMBOLS) | set(pending_syms)):
        if sym in present or sym not in prev_by_sym:
            continue
        preserved = dict(prev_by_sym[sym])
        preserved["meta_scope"] = "previous_preserved"
        etfs.append(preserved)
        preserved_syms.append(sym)
    # E) 由官方基金清單自動建檔（seed_new_etfs.py）、篩選器尚未收錄者同樣保留
    present |= set(preserved_syms)
    for sym, prev in sorted(prev_by_sym.items()):
        if prev.get("seeded_from") and sym not in present:
            etfs.append(dict(prev))
            preserved_syms.append(sym)
    if preserved_syms:
        notes.append("端點未含 U 尾期貨 ETF 或新上市 ETF，從上次結果完整保留 "
                     f"{len(preserved_syms)} 檔：{'/'.join(preserved_syms)}")
    return etfs, preserved_syms

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "data")
RAW = os.path.join(DATA, "raw")
OUT_PATH = os.path.join(DATA, "etf-meta.json")
TZ = dt.timezone(dt.timedelta(hours=8))

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

# 2026-11-23：改用無參數全量版。原 11-15 的 range 篩選參數版實測會漏 0050（248 vs 250 檔，
# TWSE 端點行為變化；0050 缺失連鎖：分類檔掉 0050 → stocks.json 降級 unverified，見當日 commit）。
TWSE_CSV_URL = "https://wwwc.twse.com.tw/zh/ETFortune/etfExcel"
TPEX_API_URL = "https://info.tpex.org.tw/api/etfFilter"
TPEX_API_REFERER = "https://info.tpex.org.tw/ETF/zh/filter.html"
# SITCA 官方 ETF 月資料，包含「不分配／月配／季配／半年配／年配」政策欄位。
SITCA_ETF_STATEMENT_URL = "https://www.sitca.org.tw/ROC/SITCA_ETF/etf_statement2.aspx?txtR1=0&txtYM=202605"
SITCA_ETF_STATEMENT_ASOF = "2026-05"

MIN_KEEP_RATIO = 0.8  # 新結果 < 上次 80% → 視為異常


def http_get(url, referer=None, timeout=60):
    """回傳 bytes；失敗丟例外（呼叫端決定備援）。"""
    headers = dict(UA)
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as f:
        return f.read()


class _SITCATableParser(HTMLParser):
    """抽取 SITCA ETF statement HTML table 的 td/th 文字。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None
            self._cell = None


def _normalize_sitca_distribution(policy):
    raw = " ".join(str(policy or "").split())
    if "不分配" in raw:
        return "不配息"
    if "半年配" in raw or "一年兩次配息" in raw:
        return "半年配息"
    if "月配" in raw:
        return "月配息"
    if "季配" in raw:
        return "季配息"
    if "年配" in raw:
        return "年配息"
    if "其他" in raw:
        return "其他（官方未分類）"
    return None


def parse_sitca_distribution_html(html_text):
    """SITCA 官方月資料 HTML → {ETF代號: 配息政策 metadata}。"""
    parser = _SITCATableParser()
    parser.feed(str(html_text or ""))
    out = {}
    for row in parser.rows:
        if len(row) < 7 or not row[0].isdigit():
            continue
        sym = str(row[2] or "").strip().upper()
        if not pem._is_code(sym):
            continue
        policy = row[6]
        frequency = _normalize_sitca_distribution(policy)
        if frequency is None:
            continue
        out[sym] = {
            "distribution_frequency": frequency,
            "distribution_policy_raw": policy,
            "distribution_frequency_source_url": SITCA_ETF_STATEMENT_URL,
            "distribution_frequency_asof": SITCA_ETF_STATEMENT_ASOF,
        }
    return out


def fetch_sitca_distribution():
    """抓取 SITCA 官方 ETF 配息政策；資料量異常時 fail-open 由呼叫端保留舊資料。"""
    body = http_get(
        SITCA_ETF_STATEMENT_URL,
        referer="https://www.sitca.org.tw/ROC/SITCA_ETF/etf_statement.aspx",
        timeout=60,
    )
    try:
        html_text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        html_text = body.decode("cp950", "replace")
    result = parse_sitca_distribution_html(html_text)
    if len(result) < 250:
        raise ValueError(f"SITCA ETF 配息政策筆數異常：{len(result)}")
    return result


def _n(v):
    """數值安全轉換。實測 TPEx 的 `rorYTD` 是**數字**而非字串（0／171.2），
    直接丟給 pem._num 會爆 `'int' object has no attribute 'strip'`；其餘欄位都是字串。"""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if v != v else v  # NaN → None
    return pem._num(v)


def _s(v):
    """字串安全轉換（來源可能回數字／None）。"""
    if v is None or isinstance(v, bool):
        return None
    return str(v).strip() or None


def parse_tpex_json(payload):
    """TPEx `api/etfFilter` JSON → 與 parse_etf_meta 相同的記錄格式。"""
    out = []
    for r in (payload or {}).get("data", []) or []:
        sym = str(r.get("stockNo") or "").strip()
        if not pem._is_code(sym):
            continue
        raw_date = str(r.get("listingDate") or "").strip()
        listing = (f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
                   if len(raw_date) == 8 and raw_date.isdigit() else None)
        out.append({
            "sym": sym,
            "name": _s(r.get("stockName")),
            "market": "TPEx",
            "listing_date": listing,
            "tracking_index": _s(r.get("indexName")),
            "net_assets_100m": _n(r.get("totalAv")),
            "close": None,  # 此 API 不提供收盤價（本站另有每日價量，不重複存）
            "avg_value_1m": _n(r.get("valueYTD")),
            "avg_volume": _n(r.get("volumeYTD")),
            "beneficiaries": _n(r.get("holders")),
            "issuer": pem.resolve_issuer(sym, r.get("issuer")),
            "ytd_return_pct": _n(r.get("rorYTD")),
            "source_url": _s(r.get("issuerLink")),
        })
    return out


def fetch_twse():
    """官方 CSV → 寫入 data/raw/twse_etf.csv（同時更新人工備援檔）→ 解析。"""
    body = http_get(TWSE_CSV_URL)
    text = body.decode("cp950", "ignore")
    # 防呆：必須含表頭關鍵字，否則視為失敗（避免把錯誤頁存成 CSV）
    if "ETF" not in text or "受益人數" not in text:
        raise ValueError("TWSE CSV 內容不含預期表頭（可能被擋或改版）")
    os.makedirs(RAW, exist_ok=True)
    with open(pem.TWSE_CSV, "w", encoding="cp950", errors="replace") as f:
        f.write(text)
    rows = pem.parse_twse()
    if not rows:
        raise ValueError("TWSE CSV 解析後 0 檔")
    return rows, "auto"


def load_pending_syms():
    """官方已公告上市、篩選器尚未收錄的 ETF 代號；登錄檔缺失或格式錯誤時回空集合並警告。"""
    try:
        with open(os.path.join(DATA, "reference", "etf-classification-overrides.json"), encoding="utf-8") as f:
            return {e["sym"] for e in json.load(f)["etfs"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"[warn] 新上市 ETF 登錄讀取失敗（{e}），本輪不保留", file=sys.stderr)
        return set()


def load_prev():
    if not os.path.exists(OUT_PATH):
        return {}
    try:
        return json.load(open(OUT_PATH, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


compute_etf_fees = pem.compute_etf_fees  # 相容舊呼叫介面，實作只在 parse_etf_meta


# P0-4 人工驗證欄位（2026-12-05 補入 data/etf-meta.json；不在 CSV 來源、不在 etf_fee_rules 規則內）。
# CSV 重建路徑產生全新 dict，這些欄位天然丟失——寫入前自上次檔案逐代碼保留（fee_verified_url 僅接受 https:// 非空值）。
# 注意：fee_source_url（規則來源，etf_fee_rules 登錄）與 fee_verified_url（人工驗證 URL）語義不同，不可互換。
# distribution_* 四欄本階段不處理（多為 null，後續待決策）。
PRESERVE_FIELDS = ("fee_verified_url", "fee_verified_at", "fee_verified_source")


def preserve_verified_fields(etfs, prev_etfs):
    """寫入前保留人工驗證欄位：新值優先；舊值僅在同代碼、新值缺、且通過有效性檢查時補入。"""
    prev_by_sym = {x.get("sym"): x for x in (prev_etfs or []) if x.get("sym")}
    preserved = 0
    for r in etfs:
        p = prev_by_sym.get(r.get("sym"))
        if not p:
            continue
        for k in PRESERVE_FIELDS:
            if r.get(k):
                continue  # 新產生的有效非空值優先，舊值不得覆蓋
            old = p.get(k)
            if k == "fee_verified_url":
                if not (isinstance(old, str) and old.startswith("https://")):
                    continue  # 空值/None/非 HTTPS 一律不保留（不憑空補造）
            elif old in (None, ""):
                continue
            r[k] = old
            preserved += 1
    if preserved:
        print(f"[preserve] 自上次檔案保留人工驗證欄位 {preserved} 處（{', '.join(PRESERVE_FIELDS)}）")
    return etfs


# Holdings 狀態：以來源證據與最新 holdings 快照推導；不將未知資料假標完整。
PARTIAL_HOLDINGS_SOURCES = frozenset({
    "CMONEY", "YFINANCE", "MONEYDJ_TOP10", "FUBON+CMONEY",
    "FTFT_MONTHLY", "UOBAM", "USITC", "HUA NAN", "YUANTA_PCF", "MONEYDJ_ALL",
})
HOLDINGS_SOURCE_ISSUER_HINTS = {
    "cathay": ("國泰",),
    "usitc": ("聯邦",),
    "uobam": ("大華銀",),
    "ftft": ("富蘭克林華美",),
}
ACTIVE_HOLDINGS_CODE_RE = re.compile(r"^00\d{3}A$")


def _normalize_holdings_asof(value):
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().replace("/", "-")
    try:
        dt.date.fromisoformat(normalized)
    except ValueError:
        return None
    return normalized


def apply_holdings_status(etfs, holdings_doc, fetch_log_doc, today=None, previous_etfs=None):
    """將 ETF 持股現況寫入 etf-meta；失敗只影響對應來源，不污染其他 ETF。

    狀態優先序：
      suspended_not_applicable（需保留人工 HTTPS 證據）>
      source_failed（本期來源失敗或 holdings.stale）>
      stale（asof 超過 90 日）>
      pending_disclosure（尚無 holdings 且沒有來源失敗）>
      available_partial（前十大/PCF/第三方或完整性證據不足）>
      available（有日期、筆數一致且非部分來源）。
    """
    if today is None:
        today = dt.datetime.now(TZ).date()
    elif isinstance(today, str):
        today = dt.date.fromisoformat(today)
    elif isinstance(today, dt.datetime):
        today = today.date()
    if not isinstance(holdings_doc, dict) or not isinstance(holdings_doc.get("holdings"), dict):
        raise ValueError("etf-holdings.json 缺少 holdings object，拒絕推導 ETF 狀態")
    if not isinstance(fetch_log_doc, dict):
        raise ValueError("fetch-log.json 結構無效，拒絕推導 ETF 狀態")

    period = f"{today:%Y-%m}-H1" if today.day <= 15 else f"{today:%Y-%m}-H2"
    state = fetch_log_doc.get("update_state") or {}
    task = state.get("tw-etf-holdings") or {}
    source_states = task.get("sources") or {}
    failed_sources = set()
    if task.get("period") == period:
        failed_sources.update(task.get("failed_sources") or [])
        for name, record in source_states.items():
            if isinstance(record, dict) and record.get("period") == period and record.get("status") == "failed":
                failed_sources.add(name)
    # 已列出失敗代碼的來源，只有那些代碼（entry.stale）算失敗，不牽連同一投信的其他 ETF。
    failed_sources -= {name for name, record in source_states.items()
                       if name != "active" and isinstance(record, dict)
                       and record.get("period") == period and record.get("failed_symbols")}

    active_record = source_states.get("active") or {}
    active_failed_symbols = set()
    active_failed_all = False
    if (isinstance(active_record, dict) and active_record.get("period") == period
            and active_record.get("status") == "failed"):
        active_failed_symbols = {
            str(sym).strip().upper() for sym in (active_record.get("failed_symbols") or [])
            if str(sym).strip()
        }
        active_failed_all = not active_failed_symbols

    holdings = holdings_doc["holdings"]
    previous_by_sym = {
        row.get("sym"): row for row in (previous_etfs or [])
        if isinstance(row, dict) and row.get("sym")
    }
    counts = {}
    for row in etfs:
        sym = str(row.get("sym") or "").strip().upper()
        issuer = str(row.get("issuer") or "")
        entry = holdings.get(sym)
        if not isinstance(entry, dict):
            entry = None
        asof = _normalize_holdings_asof(entry.get("asof")) if entry else None
        row["holdings_asof"] = asof

        previous = previous_by_sym.get(sym) or {}
        evidence_url = previous.get("holdings_status_evidence_url")
        evidence_note = previous.get("holdings_status_note")
        suspended_override = (
            previous.get("holdings_status") == "suspended_not_applicable"
            and isinstance(evidence_url, str) and evidence_url.startswith("https://")
            and isinstance(evidence_note, str) and bool(evidence_note.strip())
        )
        if suspended_override:
            status = "suspended_not_applicable"
            row["holdings_status_evidence_url"] = evidence_url
            row["holdings_status_note"] = evidence_note
        else:
            row.pop("holdings_status_evidence_url", None)
            row.pop("holdings_status_note", None)
            # 來源失敗但資料仍在期限內（已由其他來源更新）時，不算失敗
            failed_by_issuer = is_holding_outdated(entry, today.isoformat()) and any(
                source in failed_sources and any(token in issuer for token in tokens)
                for source, tokens in HOLDINGS_SOURCE_ISSUER_HINTS.items()
            )
            failed_by_active = (
                sym in active_failed_symbols
                or (active_failed_all and bool(ACTIVE_HOLDINGS_CODE_RE.fullmatch(sym)))
            )
            if (entry and entry.get("stale") is True) or failed_by_issuer or failed_by_active:
                status = "source_failed"
            elif not entry:
                status = "pending_disclosure"
            elif asof and (today - dt.date.fromisoformat(asof)).days > 90:
                status = "stale"
            else:
                items = entry.get("items")
                src = str(entry.get("src") or "").upper()
                try:
                    n = int(float(entry.get("n")))
                    n_listed = int(float(entry.get("n_listed")))
                except (TypeError, ValueError):
                    n = n_listed = None
                complete_evidence = (
                    isinstance(items, list) and bool(items) and asof is not None
                    and n is not None and n > 0 and n_listed == n and len(items) == n
                    and src not in PARTIAL_HOLDINGS_SOURCES
                )
                status = "available" if complete_evidence else "available_partial"

        row["holdings_status"] = status
        counts[status] = counts.get(status, 0) + 1
    return counts

def write_json_atomic(doc):
    """以同目錄暫存檔原子替換 etf-meta，避免中斷留下半份 JSON。"""
    tmp_path = OUT_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, OUT_PATH)


def update_holdings_status_only(today=None):
    """只刷新動態 Holdings 狀態；不呼叫 TWSE/TPEx，不改靜態 ETF metadata。"""
    try:
        with open(OUT_PATH, encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or not isinstance(doc.get("etfs"), list) or not doc["etfs"]:
            raise ValueError("etf-meta.json 缺少非空 etfs list")
        expected_count = (doc.get("meta") or {}).get("count")
        if expected_count is not None and expected_count != len(doc["etfs"]):
            raise ValueError(f"etf-meta meta.count={expected_count}，實際 etfs={len(doc['etfs'])}")
        with open(os.path.join(DATA, "etf-holdings.json"), encoding="utf-8") as f:
            holdings_doc = json.load(f)
        with open(os.path.join(DATA, "fetch-log.json"), encoding="utf-8") as f:
            fetch_log_doc = json.load(f)
        counts = apply_holdings_status(
            doc["etfs"], holdings_doc, fetch_log_doc, today=today, previous_etfs=doc["etfs"]
        )
        write_json_atomic(doc)
    except Exception as e:  # noqa: BLE001
        print(f"[error] Holdings status-only 更新失敗，不覆寫 etf-meta.json（{e}）", file=sys.stderr)
        return 2
    print("✅ 已更新 etf-meta Holdings 狀態（status-only；未抓取外部 metadata）")
    for key, value in sorted(counts.items()):
        print(f"   {key}={value}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="ETF metadata 更新")
    parser.add_argument("--status-only", action="store_true",
                        help="只依 etf-holdings.json/fetch-log.json 更新 holdings_status/asof，不抓外部 metadata")
    args, _unknown_args = parser.parse_known_args(argv)
    if args.status_only:
        return update_holdings_status_only()

    prev = load_prev()
    prev_etfs = prev.get("etfs") or []
    prev_twse = [e for e in prev_etfs if e.get("market") == "TWSE"]
    prev_tpex = [e for e in prev_etfs if e.get("market") == "TPEx"]

    notes, provenance = [], {}

    # 2026-11-23：核心 ETF 存在性／檔數驟降防護（學自 active-etf 的 count-drop guard）。
    # HTTP 200 不代表內容完整：當日來源短暫異常可能缺 0050 等大戶（2026-11-23 凌晨實例：
    # 官方 CSV 缺 0050 被當成功寫入 → 分類檔連鎖掉 0050 → stocks.json 0050 降級 unverified）。
    # 缺核心 ETF 或檔數驟降 >10% 一律視同抓取失敗，走人工 CSV → 再不行沿用上次結果。
    prev_syms = {e.get("sym") for e in prev_twse}

    def _twse_ok(rows):
        syms = {e.get("sym") for e in rows}
        missing = [s for s in ("0050", "006208", "009816") if s in prev_syms and s not in syms]
        if missing:
            return False, f"缺核心 ETF {missing}"
        if prev_twse and len(rows) < len(prev_twse) * 0.9:
            return False, f"檔數驟降 {len(prev_twse)}→{len(rows)}"
        return True, ""

    # --- TWSE：官方自動 → 人工 CSV 備援 → 上次結果 ---
    try:
        twse, provenance["TWSE"] = fetch_twse()
        ok, why = _twse_ok(twse)
        if not ok:
            raise ValueError(f"官方 CSV 內容異常（{why}）")
        notes.append(f"TWSE 官方 CSV 自動抓取 {len(twse)} 檔")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] TWSE 自動抓取失敗（{e}），改用人工 CSV 備援", file=sys.stderr)
        twse, provenance["TWSE"] = pem.parse_twse(), "manual"
        ok, why = _twse_ok(twse)
        if not ok:
            # 人工備援檔可能已被壞資料覆寫（fetch_twse 會同步更新 raw CSV）→ 沿用上次結果
            twse, provenance["TWSE"] = prev_twse, "previous"
            notes.append(f"TWSE 自動與人工 CSV 皆異常（{why}）→ 沿用上次結果 {len(twse)} 檔")
        else:
            notes.append(f"TWSE 自動抓取失敗（{e}）→ 人工 CSV 備援 {len(twse)} 檔")

    # --- TPEx：官方 API → 人工 CSV → 上次結果 ---
    try:
        tpex = parse_tpex_json(json.loads(http_get(TPEX_API_URL, TPEX_API_REFERER).decode("utf-8")))
        if not tpex:
            raise ValueError("TPEx API 回傳 0 檔")
        provenance["TPEx"] = "auto"
        notes.append(f"TPEx 官方 API 自動抓取 {len(tpex)} 檔")
    except Exception as e:  # noqa: BLE001
        print(f"[warn] TPEx 自動抓取失敗（{e}），改用備援", file=sys.stderr)
        tpex, provenance["TPEx"] = pem.parse_tpex(), "manual"
        if not tpex:
            tpex, provenance["TPEx"] = prev_tpex, "previous"
            notes.append(f"TPEx 自動失敗（{e}）→ 沿用上次結果 {len(tpex)} 檔")
        else:
            notes.append(f"TPEx 自動失敗（{e}）→ 人工 CSV 備援 {len(tpex)} 檔")

    if not twse and not tpex:
        print("兩邊都沒有資料，中止不覆寫", file=sys.stderr)
        return 2

    # U 尾處理改由 build_etfs()（2026-12-05）：移除 2026-12-02 舊排除、改 allowlist 保留機制
    etfs, preserved_syms = build_etfs(twse, tpex, prev_etfs, notes, load_pending_syms())
    # ETF Holdings 狀態必須以同一輪的 holdings 與來源狀態推導；讀取失敗即停止，不得發布假狀態。
    try:
        with open(os.path.join(DATA, "etf-holdings.json"), encoding="utf-8") as f:
            holdings_doc = json.load(f)
        with open(os.path.join(DATA, "fetch-log.json"), encoding="utf-8") as f:
            fetch_log_doc = json.load(f)
        holdings_status_counts = apply_holdings_status(
            etfs, holdings_doc, fetch_log_doc, previous_etfs=prev_etfs
        )
    except Exception as e:  # noqa: BLE001
        print(f"[error] ETF Holdings 狀態推導失敗，中止不覆寫 etf-meta.json（{e}）", file=sys.stderr)
        return 2
    notes.append("Holdings 狀態：" + ", ".join(
        f"{key}={value}" for key, value in sorted(holdings_status_counts.items())
    ))
    if preserved_syms:
        print(f"[fetch_etf_meta] U 尾期貨與新上市 ETF 保留 {len(preserved_syms)} 檔（meta_scope=previous_preserved）")
    try:
        sitca_distribution = fetch_sitca_distribution()
        sitca_matched = 0
        for r in etfs:
            official_policy = sitca_distribution.get(r.get("sym"))
            if official_policy and not r.get("distribution_frequency"):
                r.update(official_policy)
                sitca_matched += 1
        notes.append(f"SITCA 官方配息政策 {len(sitca_distribution)} 檔，與本站 ETF 清單匹配並補入 {sitca_matched} 檔（資料基準 {SITCA_ETF_STATEMENT_ASOF}）")
    except Exception as e:  # noqa: BLE001
        notes.append(f"SITCA 配息政策來源暫不可用，沿用既有 metadata（{e}）")
    fetched_fee_date = dt.datetime.now(TZ).strftime("%Y-%m-%d")
    for r in etfs:
        official_url = pem.official_product_url(r)
        if official_url and not r.get("official_url"):
            r["official_url"] = official_url
        if r.get("official_url") and not r.get("official_url_type"):
            if r.get("market") == "TPEx":
                r["official_url_type"] = "issuer_site"
            else:
                host = r["official_url"].lower().split("://", 1)[-1].split("/", 1)[0]
                r["official_url_type"] = "exchange_product" if host.endswith("twse.com.tw") else "issuer_product"
        # 沿用上次資料時，不能把舊 AUM 假標成今天；保留原基準日，沒有舊日期就留 null。
        market_source = provenance.get(r.get("market"))
        fee_asof = fetched_fee_date if market_source in ("auto", "manual") else r.get("fee_asof")
        # 清除可能殘留的舊規則 metadata，再套用目前已登錄的個別規則。
        for key in ("fee_type", "management_fee_method", "custody_fee_method", "fee_tiers",
                    "fee_calculation_basis_aum_100m", "fee_asof", "fee_source",
                    "fee_source_url", "fee_verified"):
            r.pop(key, None)
        r.update(compute_fee_fields(r.get("sym"), r.get("net_assets_100m"), fee_asof))
    # 2026-11-22：一律不寫 close（TPEx 早已如此；見 parse_tpex_json 的設計註解
    # 「本站另有每日價量，不重複存」）。TWSE CSV 雖帶收盤欄，但週更會讓它過期
    # （實例：0050 停在分割前 180.0）。全站無任何頁面顯示 etf-meta 的 close，
    # 價格一律以 stocks.json 的 price 為準。
    for r in etfs:
        r.pop("close", None)
    # 護欄：來源異常導致檔數大減時不覆寫。
    # **逐市場**比對，不能只看總數——否則「TWSE 全掛、TPEx 正常」會通過護欄，
    # 寫出一份 TWSE 空掉的檔（前端會少掉一整個市場的 ETF）。
    for market, new_rows, prev_rows in (("TWSE", twse, prev_twse), ("TPEx", tpex, prev_tpex)):
        if prev_rows and len(new_rows) < len(prev_rows) * MIN_KEEP_RATIO:
            print(f"{market} 檔數 {len(new_rows)} 少於上次 {len(prev_rows)} 的 "
                  f"{MIN_KEEP_RATIO:.0%}（總計 {len(etfs)}），視為來源異常，中止不覆寫",
                  file=sys.stderr)
            return 2

    doc = {
        "meta": {
            "as_of": dt.datetime.now(TZ).strftime("%Y-%m-%d"),
            "fetched_at": dt.datetime.now(TZ).isoformat(timespec="seconds"),
            "source": "TWSE ETF投資篩選器（官方 CSV）＋ TPEx ETF投資篩選器（官方 api/etfFilter）"
                      "；自動化優先、失敗由人工 CSV 備援",
            "provenance": provenance,  # auto / manual / previous
            "count": len(etfs),
            "counts": {"TWSE": len(twse), "TPEx": len(tpex)},
            "endpoints": {"TWSE": TWSE_CSV_URL, "TPEx": TPEX_API_URL},
            "manual_source_urls": {"TWSE": pem.TWSE_SOURCE_URL, "TPEx": pem.TPEX_SOURCE_URL},
            "note": "資產規模、受益人數為抓取當下的快照值（非即時）。"
                    "上市/上櫃日期、發行人為低頻變動欄位。人工備援方式見 parse_etf_meta.py 檔頭。"
                    "費率僅依 data/etf_fee_rules.py 已登錄的個別 ETF 規則計算；級距依官方契約採邊際累進或總規模門檻率，"
                    "未登錄個別規則者費率欄位為 null，不得套用其他 ETF 的費率。"
                    "目前已登錄的個別費率規則均有官方來源；未知 ETF 費率欄位保留 null。Holdings 狀態由持股快照與本期來源狀態推導；超過 90 日標 stale，缺少基準日不推定新鮮。",
            "log": notes,
        },
        "etfs": preserve_verified_fields(etfs, prev_etfs),
    }
    write_json_atomic(doc)
    print(f"✅ 已寫入 {OUT_PATH}（共 {len(etfs)} 檔，TWSE {len(twse)}({provenance['TWSE']}) "
          f"+ TPEx {len(tpex)}({provenance['TPEx']})）")
    for n in notes:
        print("   " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""P1／P2 月份檔（一個月一檔、逐日累積）的共用邏輯：列格式、合併規則、讀取最新值。

寫入由 fetch_data.run_indices() 透過 v2_2_shared_writer.write_month_file() 執行；
讀取端（build_digest、database_audit、telegram_report、qa_gate）都用這裡的函式取得「每檔最新一列」。
前端對應實作在 assets/js/data-client.js。
"""
import datetime as dt
from zoneinfo import ZoneInfo

TAIPEI = dt.timezone(dt.timedelta(hours=8))
DEFAULT_SOURCE = "yfinance"  # 檔案層級 meta.source 已載明，列內只在來源不同時才寫 source

# 月初各市場陸續開市前，本月檔還沒有某些標的，讀取端在這幾天內一併參考上個月的檔案。
ROLLOVER_DAYS = 10

# 收盤時間（當地）。資料來源約延遲 15～20 分鐘，另有收盤競價，因此再加 60 分鐘才視為定稿。
_SESSION_CLOSE = {
    "TW": ("Asia/Taipei", 13, 30), "CN": ("Asia/Shanghai", 15, 0), "HK": ("Asia/Hong_Kong", 16, 0),
    "JP": ("Asia/Tokyo", 15, 30), "KR": ("Asia/Seoul", 15, 30), "EU": ("Europe/Berlin", 17, 30),
    "US": ("America/New_York", 16, 0),
}
_CLOSE_BUFFER = dt.timedelta(minutes=60)

_ROW_FIELDS = ("market", "name", "open", "high", "low", "close", "prev_close", "chg_pct", "chg_20d",
               "volume", "as_of", "finalized", "source", "source_symbol")
_POINT_FIELDS = ("as_of", "value", "prev_value", "chg_pct", "chg_20d", "finalized")


def session_final(market, bar_date, now=None):
    """這根日線是否已收盤。market 為 None（匯率、期貨、加密貨幣）時，紐約日期跨日後才算定稿。"""
    now = now or dt.datetime.now(dt.timezone.utc)
    tz, hour, minute = _SESSION_CLOSE.get(market, ("America/New_York", None, None))
    local = now.astimezone(ZoneInfo(tz))
    day = dt.date.fromisoformat(bar_date)
    if hour is None or day != local.date():
        return day < local.date()
    return local >= local.replace(hour=hour, minute=minute, second=0, microsecond=0) + _CLOSE_BUFFER


# ===== 精簡格式：欄名只在 columns 寫一次，每列只放數值 =====
def expand_rows(doc, key="market_data"):
    """精簡格式 → 逐列物件；舊格式（列已是物件）與非月檔內容原樣回傳。

    symbol 補回 yf、meta.market 補回 market，讓讀取端不必分辨新舊格式。
    columns 或列寬不符時拋出 ValueError，不猜測欄位位置。
    """
    if not isinstance(doc, dict) or "columns" not in doc:
        return doc
    columns, rows = doc["columns"], doc.get(key)
    if (not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
            or not columns or len(set(columns)) != len(columns)):
        raise ValueError("columns 必須是不重複的欄名陣列")
    if not isinstance(rows, list):
        raise ValueError(f"{key} 必須是陣列")
    meta = doc.get("meta")
    market = meta.get("market") if isinstance(meta, dict) else None
    out = []
    for i, values in enumerate(rows):
        if not isinstance(values, list) or len(values) != len(columns):
            raise ValueError(f"{key}[{i}] 欄位數與 columns 不符")
        row = dict(zip(columns, values))
        if "symbol" in row:
            row = {"yf": row["symbol"], **({"market": market} if market else {}), **row}
        out.append(row)
    return {**{k: v for k, v in doc.items() if k != "columns"}, key: out}


def try_expand_rows(doc, key="market_data"):
    """讀取端用：格式損壞時回傳 None，視同檔案無效而走既有 fallback。"""
    try:
        return expand_rows(doc, key)
    except ValueError:
        return None


# ===== 寫入：合併規則 =====
def slim_row(row, id_field):
    """月檔的列只留每日會變的欄位；desc、tracks、since 等固定資料在 *-info.json。"""
    out = {id_field: row.get(id_field) or row.get("yf")}
    out.update((k, row[k]) for k in _ROW_FIELDS if k in row)
    if out.get("market") is None:
        out.pop("market", None)
    if out.get("source") in (None, DEFAULT_SOURCE):
        out.pop("source", None)
    if out.get("chg_20d") is None and out.get("prev_close") == out.get("close"):
        # 舊程式在來源只回一筆收盤時，把當日收盤當成前收而寫出 0%；沒有前收就留 null
        out["prev_close"] = out["chg_pct"] = None
    return out


def _is_official(row):
    return str(row.get("source") or "").startswith("TWSE")


def _prefer(old, new, value_field):
    """同一標的、同一天已有資料時的取捨。預設採新值，讓盤中值在收盤後被更正。"""
    if old.get("finalized") is True and new.get("finalized") is False:
        return old
    if _is_official(old) and not _is_official(new):
        return old
    if new.get("chg_20d") is None and old.get("chg_20d") is not None and old.get(value_field) == new.get(value_field):
        return {**new, "chg_20d": old["chg_20d"]}
    return new


def merge_rows(existing, new, id_field):
    """list 型月檔（指數、ETF、個股）：以代號＋日期合併，並把舊格式的列轉成精簡格式。"""
    merged = {}
    for row in (slim_row(r, id_field) for r in existing or [] if r.get("close") is not None):
        merged[(row[id_field], row["as_of"])] = row
    for row in (slim_row(r, id_field) for r in new):
        key = (row[id_field], row["as_of"])
        merged[key] = _prefer(merged[key], row, "close") if key in merged else row
    return sorted(merged.values(), key=lambda r: r["as_of"])


def merge_entries(existing, new, drop=()):
    """object 型月檔（macro、alternatives）：每個指標保留 history 逐日陣列，頂層欄位等於最新一天。

    頂層欄位沿用原格式，舊的讀取方式不受影響。沒有 history 的舊檔，先把頂層那一天轉成第一筆。
    drop：已搬到其他月檔的指標代號。
    """
    out = {}
    for key in dict.fromkeys([*(existing or {}), *new]):
        if key in drop:
            continue
        old, cur = (existing or {}).get(key) or {}, new.get(key) or {}
        points = {p["as_of"]: p for p in old.get("history") or
                  ([{k: old[k] for k in _POINT_FIELDS if k in old}] if old.get("as_of") else [])}
        for p in cur.get("history") or []:
            points[p["as_of"]] = _prefer(points[p["as_of"]], p, "value") if p["as_of"] in points else p
        if not points:
            continue
        history = [points[d] for d in sorted(points)]
        last = history[-1]
        out[key] = {
            **{k: (cur or old).get(k) for k in ("label", "unit", "yf", "desc")},
            "value": round(last["value"], 2),
            "prev_value": None if last.get("prev_value") is None else round(last["prev_value"], 2),
            "chg_pct": last.get("chg_pct"), "chg_20d": last.get("chg_20d"), "as_of": last["as_of"],
            "history": history,
        }
    return out


# ===== 讀取：每檔最新一列 =====
def previous_month(month):
    return (dt.date.fromisoformat(month + "-01") - dt.timedelta(days=1)).strftime("%Y-%m")


def months_to_read(month, now=None):
    now = now or dt.datetime.now(TAIPEI)
    in_rollover = now.strftime("%Y-%m") == month and now.day <= ROLLOVER_DAYS
    return [month, previous_month(month)] if in_rollover else [month]


def latest_rows(rows):
    """每個代號取最新一天；同一天時有收盤價的優先。補上 yf，讓只認 yf 的程式也能比對。"""
    latest = {}
    for row in rows:
        key = row.get("code") or row.get("yf")
        rank = (str(row.get("as_of") or ""), row.get("close") is not None)
        if key and (key not in latest or rank > latest[key][0]):
            latest[key] = (rank, row)
    return [{**row, "yf": row.get("yf") or key} for key, (_, row) in latest.items()]


def _month_docs(load, stem, category, data_key, month, now):
    docs = []
    for m in months_to_read(month, now):
        try:
            doc = load(f"{stem}-{m}.json")
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict):
            continue
        data, meta = doc.get(data_key), doc.get("meta")
        if category is not None:
            if (isinstance(data, dict) and data and isinstance(meta, dict) and meta.get("data_domain") == "global-market"
                    and meta.get("data_category") == category and meta.get("month") == m):
                docs.append(doc)
        elif isinstance(data, list) and all(isinstance(r, dict) for r in data):
            docs.append(doc)
    return docs


def read_core(load, month, now=None):
    """讀取 P1 指數、P2 指數與 ETF 月檔，各標的取最新一列；任一類別沒有可用檔案時回 None。

    load(rel_path) 回傳 data/ 底下的 JSON，讀不到時回 None 或拋出 OSError／ValueError。
    """
    sets = [_month_docs(load, stem, None, key, month, now) for stem, key in (
        ("global-market/global-market-indices", "indices"),
        ("international-market/international-indices", "indices"),
        ("international-market/international-etfs", "etfs"))]
    if not all(sets):
        return None
    gm, intl, etf = (latest_rows([r for d in docs for r in d[key]])
                     for docs, key in zip(sets, ("indices", "indices", "etfs")))
    unavailable = sets[0][0].get("unavailable_indices") or []
    # International 優先保留 market 分類；Global Market 僅補充不重疊的項目。
    codes = {r.get("code") or r["yf"] for r in intl}
    indices = intl + [r for r in gm if (r.get("code") or r["yf"]) not in codes]
    have = {r.get("code") or r["yf"] for r in indices}
    # 沒有來源的指數仍列出（收盤價為 null），缺漏才看得到。
    indices += [{"market": u.get("market"), "name": u.get("name"), "yf": u["yf"], "close": None,
                 "chg_pct": None, "chg_20d": None, "as_of": None}
                for u in unavailable if u.get("yf") and u["yf"] not in have]
    return {"meta": sets[0][0].get("meta") or {}, "indices": indices, "etfs": etf, "unavailable_indices": unavailable}


def read_macro(load, month, now=None):
    """合併 macro（匯率、利率）與 alternatives（黃金、原油、銅、VIX、比特幣）最新值。

    回傳 {"macro": {...}, "_source": "new-monthly" | "fallback" | "missing"}。
    alternatives 讀不到時，缺少的指標由 macro 舊格式或 indices.json 補上。
    """
    def merged(category):
        docs = _month_docs(load, f"global-market/global-market-{category}", category, category, month, now)
        return {k: v for d in reversed(docs) for k, v in d[category].items()}

    macro, alternatives = merged("macro"), merged("alternatives")
    old = {}
    if not macro or not alternatives:
        try:
            old = (load("indices.json") or {}).get("macro") or {}
        except (OSError, ValueError, AttributeError):
            old = {}
    values = {**old, **macro, **alternatives}
    source = "new-monthly" if macro else "fallback" if values else "missing"
    return {"macro": values, "_source": source}

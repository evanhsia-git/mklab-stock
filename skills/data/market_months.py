#!/usr/bin/env python3
"""P1／P2 月份檔（一個月一檔、逐日累積）的共用邏輯：列格式、合併規則、讀取最新值。

寫入由 fetch_data.run_indices() 透過 v2_2_shared_writer.write_month_file() 執行；
讀取端（build_digest、database_audit、telegram_report、qa_gate）都用這裡的函式取得「每檔最新一列」。
前端對應實作在 assets/js/data-client.js。
"""
import datetime as dt
import math
import re
from zoneinfo import ZoneInfo

TAIPEI = dt.timezone(dt.timedelta(hours=8))
DEFAULT_SOURCE = "yfinance"  # 檔案層級 meta.source 已載明，列內只在來源不同時才寫 source

# 檔名開頭與領域名稱不同者（international-market 的檔名是 international-stocks-YYYY-MM.json）
FILE_PREFIX = {"international-market": "international"}

# 市場總覽必備的三個月份檔
# 只累積在月檔的指數：不進 indices.json，首頁與每日報告不顯示（data-client.js 同步）
MONTH_ONLY = ("^NDX", "^SOX")
CORE_FILES = (("global-market", "indices"), ("international-market", "indices"), ("international-market", "etfs"))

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


def month_path(domain, category, month):
    """月份檔在 data/ 底下的位置：各類別各一個子資料夾；month 可用 "????-??" 搭配 glob。"""
    return f"{domain}/{category}/{FILE_PREFIX.get(domain, domain)}-{category}-{month}.json"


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
def _named_rows(doc, key):
    """精簡格式的每一列配上欄名；columns 或列寬不符時拋出 ValueError。"""
    columns, rows = doc["columns"], doc.get(key)
    if (not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
            or not columns or len(set(columns)) != len(columns)):
        raise ValueError("columns 必須是不重複的欄名陣列")
    if not isinstance(rows, list):
        raise ValueError(f"{key} 必須是陣列")
    for i, values in enumerate(rows):
        if not isinstance(values, list) or len(values) != len(columns):
            raise ValueError(f"{key}[{i}] 欄位數與 columns 不符")
    return [dict(zip(columns, values)) for values in rows]


def expand_rows(doc, key="market_data"):
    """精簡格式 → 逐列物件；舊格式（列已是物件）與非月檔內容原樣回傳。

    symbol 補回 yf、meta.market 補回 market，讓讀取端不必分辨新舊格式。
    columns 或列寬不符時拋出 ValueError，不猜測欄位位置。
    """
    if not isinstance(doc, dict) or "columns" not in doc:
        return doc
    meta = doc.get("meta")
    market = meta.get("market") if isinstance(meta, dict) else None
    out = []
    for row in _named_rows(doc, key):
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


# ===== P1／P2 月檔：檔案內是精簡格式，程式內沿用逐列物件與指標物件 =====
# 檔案內欄名各領域一致（symbol、date、close）；程式內 P1 用 yf、P2 用 code，指標（macro、alternatives）用 value。
_KEEP_NULL = ("prev_close", "chg_pct", "chg_20d")  # 沒有值時仍保留 null 的欄位，其餘 null 視為沒有這個欄位
_POINT_COLUMNS = {"as_of": "date", "value": "close", "prev_value": "prev_close"}


def is_entries(category):
    """這個類別在程式內是否為 {指標代號: {..., history}}。"""
    return category in ("macro", "alternatives")


def id_name(domain):
    """程式內逐列物件的代號欄名。"""
    return "yf" if domain == "global-market" else "code"


def _points(entry):
    """指標的逐日數值；沒有 history 的舊格式，把頂層那一天當成一筆。"""
    if entry.get("history"):
        return entry["history"]
    return [{k: entry[k] for k in _POINT_FIELDS if k in entry}] if entry.get("as_of") else []


def _entry(static, history):
    """指標物件：頂層數值等於 history 最新一天，四捨五入到小數 2 位。"""
    last = history[-1]
    return {
        **static,
        "value": round(last["value"], 2),
        "prev_value": None if last.get("prev_value") is None else round(last["prev_value"], 2),
        "chg_pct": last.get("chg_pct"), "chg_20d": last.get("chg_20d"), "as_of": last["as_of"],
        "history": history,
    }


def pack_month(doc, columns, symbol_fields):
    """P1／P2 月檔 → 精簡格式：固定資料移到 symbols（每個代號一次），每列只放 columns 的數值。

    出現規格以外的欄位時拋出 ValueError，不默默丟棄資料。
    """
    category = doc["meta"]["data_category"]
    data, items = doc[category], []
    if is_entries(category):
        for key, entry in data.items():
            if not isinstance(entry, dict):
                raise ValueError(f"{key} 應為物件，實際為 {type(entry).__name__}")
            static = {k: v for k, v in entry.items() if k not in _POINT_FIELDS and k != "history"}
            points = _points(entry)
            if not points:
                raise ValueError(f"{key} 缺少必要欄位：as_of")
            for p in points:
                if p.get("value") is None:
                    raise ValueError(f"{key} 缺少必要欄位：value")
                items.append((key, static, {_POINT_COLUMNS.get(k, k): v for k, v in p.items()}))
        items.sort(key=lambda item: str(item[2].get("date")))
    else:
        for row in data:
            static = {k: row[k] for k in symbol_fields if k in row}
            values = {"date" if k == "as_of" else k: v for k, v in row.items()
                      if k not in symbol_fields and k not in ("code", "yf")}
            items.append((row.get("code") or row.get("yf"), static, values))
    symbols = {key: {} for key in data} if is_entries(category) else {}
    rows = []
    for symbol, static, values in items:
        unknown = (set(static) - set(symbol_fields)) | (set(values) - set(columns))
        if unknown:
            raise ValueError(f"{symbol} 包含未定義欄位：{sorted(unknown)}")
        symbols.setdefault(symbol, {}).update((k, v) for k, v in static.items() if v is not None)
        rows.append([symbol if c == "symbol" else values.get(c) for c in columns])
    rest = {k: v for k, v in doc.items() if k not in ("meta", category)}
    return {"meta": {**doc["meta"], "record_count": len(rows)}, **rest,
            "symbols": symbols, "columns": list(columns), category: rows}


def expand_month(doc):
    """pack_month 的反向：精簡格式 → 程式內的逐列物件或指標物件；舊格式原樣回傳。"""
    if not isinstance(doc, dict) or "columns" not in doc:
        return doc
    meta, symbols = doc.get("meta"), doc.get("symbols")
    if not isinstance(meta, dict) or not isinstance(symbols, dict) or not all(isinstance(v, dict) for v in symbols.values()):
        raise ValueError("meta 或 symbols 不是物件")
    category = meta.get("data_category")
    rows = _named_rows(doc, category)
    if not {"symbol", "date", "close"} <= set(doc["columns"]) or not all(r["symbol"] in symbols for r in rows):
        raise ValueError("缺少必要欄位，或有代號不在 symbols")
    if is_entries(category):
        history = {}
        for row in rows:
            point = {k: row.get(_POINT_COLUMNS.get(k, k)) for k in _POINT_FIELDS}
            history.setdefault(row["symbol"], []).append(point)
        data = {k: _entry(static, sorted(history[k], key=lambda p: p["as_of"]))
                for k, static in symbols.items() if k in history}
    else:
        name = id_name(meta.get("data_domain"))
        data = [{name: row["symbol"], **symbols[row["symbol"]], "as_of": row["date"],
                 **{k: v for k, v in row.items()
                    if k not in ("symbol", "date") and (v is not None or k in _KEEP_NULL)}} for row in rows]
    return {**{k: v for k, v in doc.items() if k not in ("columns", "symbols")}, category: data}


def try_expand_month(doc):
    """讀取端用：格式損壞時回傳 None，視同檔案無效而走既有 fallback。"""
    try:
        return expand_month(doc)
    except (ValueError, TypeError):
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


_INDEX_EXCHANGE = {"^HSI": "HK", "^HSTECH": "HK", "^HSCEI": "HK", "^HSCE": "HK", "^N225": "T", "^KS11": "KS",
                   "^GDAXI": "DE", "^FCHI": "PA", "^FTSE": "L", "^GSPC": "US", "^IXIC": "US", "^DJI": "US", "^RUT": "US", "^NDX": "US", "^SOX": "US"}


def exchange_of(symbol):
    """開市日相同的標的歸為同一交易所；無法歸類者（匯率、期貨、跨國指數）自成一類。"""
    if symbol in _INDEX_EXCHANGE:
        return _INDEX_EXCHANGE[symbol]
    suffix = symbol.rpartition(".")[2] if "." in symbol else ""
    return {"SS": "CN", "SZ": "CN", "HK": "HK", "T": "T", "KS": "KS", "DE": "DE", "PA": "PA", "L": "L"}.get(suffix, symbol)


def _same_price(a, b):
    return a is not None and b is not None and math.isclose(a, b, rel_tol=5e-5)


def link_previous(merged, fresh, sessions):
    """核對昨收是否為前一交易日的收盤價，不是就更正；前一交易日沒有收盤價時留空，不推估。

    merged：{(代號, 日期): 列}；fresh：本輪抓到的列（prev_day 為昨收所屬日期）；sessions：{交易所: 開市日}。
    TWSE 官方列附有官方昨收，不處理。本檔最早的一列沒有更早的資料可核對，維持原值。
    """
    for (code, day), row in merged.items():
        if _is_official(row):
            continue
        before = [d for d in sessions.get(exchange_of(code), ()) if d < day]
        if not before:
            continue
        previous = max(before)
        new = fresh.get((code, day))
        used = new.get("prev_day") if new and new.get("close") == row.get("close") else None
        # 昨收由報價公布（有昨收但沒有所屬日期）或確實取自前一交易日者，可直接採用
        if new and new.get("close") == row.get("close") and row.get("prev_close") is not None and used in (None, previous):
            continue
        stored = merged.get((code, previous))
        if stored and stored.get("finalized") is not False:
            if not _same_price(row.get("prev_close"), stored["close"]):
                row["prev_close"] = stored["close"]
                row["chg_pct"] = round((row["close"] / stored["close"] - 1) * 100, 2)
        elif used or any(c == code and d < day for c, d in merged):
            row["prev_close"] = row["chg_pct"] = None


def skipped_previous(rows):
    """昨收等於更早一天的收盤價、而同交易所在中間還有開市日的列（多日漲跌被當成單日），供 QA 使用。"""
    sessions, closes = {}, {}
    for r in rows:
        code = canonical_key(r)
        sessions.setdefault(exchange_of(code), set()).add(r["as_of"])
        closes.setdefault(code, {})[r["as_of"]] = r["close"]
    found = []
    for r in rows:
        code, day = canonical_key(r), r["as_of"]
        earlier = [d for d in closes[code] if d < day]
        if not earlier or r.get("prev_close") is None:
            continue
        previous = max(d for d in sessions[exchange_of(code)] if d < day)
        if max(earlier) < previous and _same_price(r["prev_close"], closes[code][max(earlier)]):
            found.append(f"{code} {day}")
    return found


def merge_rows(existing, new, id_field, sessions=None):
    """list 型月檔（指數、ETF、個股）：以代號＋日期合併，並把舊格式的列轉成精簡格式。

    sessions：{交易所: 開市日}，有提供時核對每一列的昨收。
    """
    merged = {}
    fresh = {(r.get(id_field) or r.get("yf"), r["as_of"]): r for r in new}
    for row in (slim_row(r, id_field) for r in existing or [] if r.get("close") is not None):
        merged[(row[id_field], row["as_of"])] = row
    for row in (slim_row(r, id_field) for r in new):
        key = (row[id_field], row["as_of"])
        merged[key] = _prefer(merged[key], row, "close") if key in merged else row
    if sessions:
        # 盤中價在下一個交易日之後仍無法更正（來源不再提供該日）就移除，不留未證實的數字
        latest = {}
        for code, day in fresh:
            latest[code] = max(day, latest.get(code, ""))
        merged = {(code, day): r for (code, day), r in merged.items()
                  if r.get("finalized") is True or (code, day) in fresh or day >= latest.get(code, "")}
        link_previous(merged, fresh, sessions)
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
        points = {p["as_of"]: p for p in _points(old)}
        for p in _points(cur):
            points[p["as_of"]] = _prefer(points[p["as_of"]], p, "value") if p["as_of"] in points else p
        if not points:
            continue
        out[key] = _entry({k: (cur or old).get(k) for k in ("label", "unit", "yf", "desc")},
                          [points[d] for d in sorted(points)])
    return out


# ===== 讀取：結構驗證 =====
def valid_rows_doc(doc, key):
    """list 型月檔：根節點為物件，doc[key] 為陣列且每列都是物件（空陣列合法）。"""
    rows = doc.get(key) if isinstance(doc, dict) else None
    return isinstance(rows, list) and all(isinstance(r, dict) for r in rows)


def valid_entries_doc(doc, category, month):
    """object 型月檔（macro、alternatives）：領域、類別、月份相符，且內容為非空物件。"""
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
        return False
    data, meta = doc.get(category), doc["meta"]
    return (isinstance(data, dict) and bool(data) and meta.get("data_domain") == "global-market"
            and meta.get("data_category") == category and meta.get("month") == month)


def canonical_key(item):
    """標的識別鍵：統一使用 code || yf，避免不同檔案採不同順序導致錯誤去重。"""
    return (item.get("code") or item.get("yf")) if isinstance(item, dict) else None


def valid_etf_month(doc, domain, month):
    """TW／US ETF 月檔：領域、類別、月份與筆數相符，識別碼不重複，市場歸屬正確。"""
    if not valid_rows_doc(doc, "market_data") or not isinstance(doc.get("meta"), dict):
        return False
    meta, rows = doc["meta"], doc["market_data"]
    if (meta.get("data_domain"), meta.get("data_category"), meta.get("month")) != (domain, "market", month):
        return False
    count = meta.get("record_count")
    if not rows or isinstance(count, bool) or not isinstance(count, int) or count != len(rows):
        return False
    # 月檔按交易日累積，識別碼為代號＋日期
    keys = [(canonical_key(r), r.get("date")) for r in rows if canonical_key(r)]
    if len(keys) != len(set(keys)):
        return False
    if domain == "tw-etf":
        return all(is_tw_etf(r.get("symbol")) for r in rows)
    # 月檔涵蓋全部美股 ETF，不限總覽的 7 檔；只排除帶交易所後綴的台灣／國際標的
    return all(isinstance(r.get("yf"), str) and r["yf"] and "." not in r["yf"] for r in rows)


def is_tw_yf(yf):
    return isinstance(yf, str) and yf.endswith((".TW", ".TWO"))


def is_tw_etf(symbol):
    """台灣交易所的 ETF 代號：00 開頭，例如 0050、006208、00679B。個股不使用 00 開頭。"""
    return isinstance(symbol, str) and re.fullmatch(r"00\d{2,4}[A-Z]?", symbol) is not None


# ===== 讀取：每檔最新一列 =====
def current_month():
    """Asia/Taipei 的 YYYY-MM，供月份檔名稱解析。"""
    return dt.datetime.now(TAIPEI).strftime("%Y-%m")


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


def _month_docs(load, domain, category, month, now):
    docs = []
    for m in months_to_read(month, now):
        try:
            doc = try_expand_month(load(month_path(domain, category, m)))
        except (OSError, ValueError):
            doc = None
        if valid_rows_doc(doc, category) if not is_entries(category) else valid_entries_doc(doc, category, m):
            docs.append(doc)
    return docs


def read_core(load, month, now=None):
    """讀取 P1 指數、P2 指數與 ETF 月檔，各標的取最新一列；任一類別沒有可用檔案時回 None。

    load(rel_path) 回傳 data/ 底下的 JSON，讀不到時回 None 或拋出 OSError／ValueError。
    """
    sets = [_month_docs(load, domain, category, month, now) for domain, category in CORE_FILES]
    if not all(sets):
        return None
    gm, intl, etf = (latest_rows([r for d in docs for r in d[key]])
                     for docs, key in zip(sets, ("indices", "indices", "etfs")))
    unavailable = sets[0][0].get("unavailable_indices") or []
    # International 優先保留 market 分類；Global Market 僅補充不重疊的項目。
    codes = {r.get("code") or r["yf"] for r in intl}
    indices = intl + [r for r in gm if (r.get("code") or r["yf"]) not in codes and r["yf"] not in MONTH_ONLY]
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
        docs = _month_docs(load, "global-market", category, month, now)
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


def read_us_stocks(load, month, now=None):
    """美股個股清單：基本資料（us-stock-info）＋各檔最新行情（us-stock-market 月檔）。

    回傳與舊 us/us-stocks.json 相同的 {meta, stocks}；新檔缺少或無效時才讀舊檔。
    前端對應實作為 data-client.js 的 usStocks()。
    """
    def quiet(rel):
        try:
            return load(rel)
        except (OSError, ValueError):
            return None

    info = quiet("us-stock/us-stock-info.json")
    docs = []
    for m in months_to_read(month, now):
        doc = try_expand_rows(quiet(month_path("us-stock", "market", m)))
        meta = doc.get("meta") if isinstance(doc, dict) else None
        if (valid_rows_doc(doc, "market_data") and doc["market_data"] and isinstance(meta, dict)
                and (meta.get("data_domain"), meta.get("month")) == ("us-stock", m)
                and meta.get("record_count") == len(doc["market_data"])):
            docs.append(doc)
    if (not docs or not valid_rows_doc(info, "items") or not info["items"]
            or not (info.get("meta") or {}).get("fetched_at")):
        return quiet("us/us-stocks.json") or {}
    latest = {}
    for row in (r for d in docs for r in d["market_data"]):
        if row["symbol"] not in latest or row["date"] > latest[row["symbol"]]["date"]:
            latest[row["symbol"]] = row
    day = max(r["date"] for r in latest.values())
    return {
        "meta": {"as_of": info["meta"]["fetched_at"], "trade_date": day, "count": len(info["items"]),
                 "finalized": all(r.get("finalized") is not False for r in latest.values() if r["date"] == day),
                 "returns_as_of": info["meta"].get("returns_as_of"), "source": info["meta"].get("source")},
        "stocks": [{**item, "price": q.get("close"), "chg": q.get("chg_pct"), "prev_close": q.get("prev_close"),
                    "trade_date": q.get("date"), "chg_20d": q.get("chg_20d")}
                   for item in info["items"] for q in [latest.get(item.get("sym")) or {}]],
    }


def read_us_etfs(load, month, now=None):
    """美股 ETF 清單：基本資料（us-etf-info）＋各檔最新行情（us-etf-market 月檔）；新檔缺少時回空字典。

    回傳與舊 us/us-etfs.json 相同的 {meta, etfs}。
    """
    def quiet(rel):
        try:
            return load(rel)
        except (OSError, ValueError):
            return None

    info = quiet("us-etf/us-etf-info.json")
    docs = [try_expand_rows(quiet(month_path("us-etf", "market", m))) for m in months_to_read(month, now)]
    latest = {}
    for row in (r for d in docs if valid_rows_doc(d, "market_data") for r in d["market_data"]):
        if row["symbol"] not in latest or row["date"] > latest[row["symbol"]]["date"]:
            latest[row["symbol"]] = row
    if not latest or not valid_rows_doc(info, "items") or not info["items"]:
        return {}
    day = max(r["date"] for r in latest.values())
    meta = info.get("meta") or {}
    return {
        "meta": {"as_of": meta.get("fetched_at") or meta.get("published_at"), "trade_date": day, "count": len(info["items"]),
                 "finalized": all(r.get("finalized") is not False for r in latest.values() if r["date"] == day),
                 "returns_as_of": meta.get("returns_as_of"), "source": meta.get("source")},
        "etfs": [{**item, "price": q.get("close"), "chg": q.get("chg_pct"), "prev_close": q.get("prev_close"),
                  "trade_date": q.get("date")}
                 for item in info["items"] for q in [latest.get(item.get("sym")) or {}]],
    }


# 總覽只列這 7 檔美股 ETF（與 data-client.js 一致）
US_ETF_OVERVIEW = {"SPY", "IVV", "VOO", "QQQ", "TLT", "GLD", "EEM"}


# 總覽只列這 3 檔台股 ETF（都在證交所上市，與 data-client.js 一致）
TW_ETF_OVERVIEW = {"0050": "元大台灣50", "006208": "富邦台50", "0056": "元大高股息"}


def is_tw_stock(symbol):
    """台灣交易所的普通股代號：四碼、開頭不是 0，例如 2330。"""
    return isinstance(symbol, str) and re.fullmatch(r"[1-9]\d{3}", symbol) is not None


def tw_etf_overview(rows):
    """TW ETF 月檔中總覽用的 3 檔；總覽以 Yahoo 代號對應，因此補上 .TW。"""
    return [{**r, "yf": f"{r['symbol']}.TW", "name": TW_ETF_OVERVIEW[r["symbol"]], "as_of": r["date"]}
            for r in _latest_of(rows, TW_ETF_OVERVIEW)]


def us_etf_overview(rows):
    """US ETF 月檔中總覽用的 7 檔，各取最新交易日一列。"""
    return _latest_of(rows, US_ETF_OVERVIEW)


def _latest_of(rows, wanted):
    latest = {}
    for row in rows:
        key = canonical_key(row)
        if key in wanted and (key not in latest or (row.get("date") or "") > (latest[key].get("date") or "")):
            latest[key] = row
    return list(latest.values())


def read_overview(load, month, now=None):
    """市場總覽（指數、ETF、總經）：新月份檔優先，P1／P2 任一類別不可用時整份退回 indices.json。

    - International Market 的指數與 ETF 優先；Global Market 只補不重疊的項目
    - TW／US ETF 各自驗證月檔，無效者只有該市場退回 indices.json，互不影響
    - macro 取自 indices.json
    """
    core = read_core(load, month, now)
    old = load("indices.json") or {}
    if core is None:
        return old
    old_etfs = old.get("etfs") or []

    def market_etfs(domain, pick, is_member):
        doc = try_expand_rows(load(month_path(domain, "market", month)))
        if valid_etf_month(doc, domain, month):
            return pick(doc["market_data"])
        return [e for e in old_etfs if is_member(e.get("yf"))]

    etfs = (core["etfs"] + market_etfs("tw-etf", tw_etf_overview, is_tw_yf)
            + market_etfs("us-etf", us_etf_overview, US_ETF_OVERVIEW.__contains__))
    known = {canonical_key(e) for e in etfs} - {None}
    etfs += [e for e in old_etfs if canonical_key(e) not in known]
    return {
        "meta": {
            **core["meta"],
            "source": "新月份檔優先（global-market / international-market / tw-etf / us-etf）+ indices.json fallback",
            "month": month,
            "index_count": sum(1 for i in core["indices"] if i.get("close") is not None),
            "etf_count": sum(1 for e in etfs if e.get("close") is not None),
            "macro_count": len(old.get("macro") or {}),
        },
        "indices": core["indices"],
        "etfs": etfs,
        "macro": old.get("macro", {}),
        "unavailable_indices": core["unavailable_indices"],
    }


# 舊總表裡無法由行情月份檔算出的欄位（停牌與當日無成交），存在基本資料的 state。
STATE_KEYS = ("halt_date", "halt_resume", "suspended_reason", "last_close", "last_close_date")
NO_TRADE_KEYS = ("price_asof", "volume", "pe", "pe_official", "pe_src", "pb", "div")


def quote_state(row):
    """舊總表一列 → 要存進基本資料的 state；沒有可存的回 None。"""
    keys = STATE_KEYS + (NO_TRADE_KEYS if row.get("price") is None else ())
    return {k: row[k] for k in keys if row.get(k) is not None} or None


def apply_state(row, state, traded):
    """把 state 套回總表列；當天有成交時，行情欄位一律以月份檔為準。"""
    if not state:
        return
    if not traded:
        row.update({k: None for k in NO_TRADE_KEYS if k != "price_asof"})
    row.update({k: v for k, v in state.items() if k in STATE_KEYS or not traded})

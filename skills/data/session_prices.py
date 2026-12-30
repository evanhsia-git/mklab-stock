#!/usr/bin/env python3
"""補齊 yfinance 日線中缺少收盤價的交易日，並取得正確的昨收。

Yahoo 的日線有時整天沒有收盤價（實例：2026-12-22 的恆生、日經），過幾天才補上。
若把空值刪掉再取前一筆，會把多日漲跌當成單日漲跌。這裡只採用來源明確公布的數字，沒有就留空，不推估：
  1. Yahoo 報價資訊的現價與「漲跌」：兩者相減就是交易所公布的昨收。
  2. MoneyDJ 的近 30 日市價（只用於港、中、日掛牌的 ETF），須先與其他日期的 Yahoo 收盤價完全一致才採用。
"""
import datetime as dt
import html
import math
import re


QUOTE_SOURCE = "Yahoo quote"
MONEYDJ_SOURCE = "MoneyDJ"
_MONEYDJ_URL = "https://www.moneydj.com/ETF/X/Basic/Basic0003.xdjhtm?etfid={}"
_MONEYDJ_SUFFIX = {"HK": "HK", "SS": "SH", "SZ": "SZ", "T": "JP"}
_MIN_SHARED_DAYS = 5


def _close(v):
    """有效收盤價回傳 float，其餘（空值、非數值、<=0）回傳 None。"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def same(a, b):
    """兩個價格是否相同（容許來源的小數位數不同）。"""
    return math.isclose(a, b, rel_tol=5e-5)


def sessions_only(h):
    """去除重複日期與週末的空白列（期貨類商品在週日會有空白列，不是交易日）。"""
    h = h[~h.index.duplicated(keep="last")]
    return h[[_close(c) is not None or d.weekday() < 5 for d, c in zip(h.index, h["Close"])]]


def _has_action_since(h, i):
    """第 i 列起（含）是否有配息或分割；有的話，昨收與還原價的口徑會不同。"""
    return any(col in h and bool((h[col].iloc[i:].fillna(0) != 0).any()) for col in ("Dividends", "Stock Splits"))


def quote_previous(h, meta):
    """由報價資訊取得最新交易日的 (日期, 現價, 昨收)；資訊不全、不是最新一日或當天除權息時回 None。"""
    price, change, at = (meta or {}).get("regularMarketPrice"), (meta or {}).get("fulldayChange"), (meta or {}).get("regularMarketTime")
    if _close(price) is None or not isinstance(change, (int, float)) or not math.isfinite(change) or not hasattr(at, "date"):
        return None
    previous = _close(price - change)
    if h.empty or previous is None or at.date() != h.index[-1].date() or _has_action_since(h, len(h) - 1):
        return None
    return at.date().isoformat(), float(price), round(previous, 4)


def _set_close(h, i, value, source, filled):
    h.iloc[i, h.columns.get_loc("Close")] = value
    if "Adj Close" in h:
        h.iloc[i, h.columns.get_loc("Adj Close")] = value
    filled[h.index[i].date().isoformat()] = source


def fill_from_quote(h, quote, filled):
    """以報價補上最新交易日與前一交易日缺少的收盤價。補上的日期與來源記入 filled。"""
    if quote is None:
        return h
    h = h.copy()
    _, price, previous = quote
    closes = [_close(c) for c in h["Close"]]
    if closes[-1] is None:
        _set_close(h, -1, price, QUOTE_SOURCE, filled)
    # 再前一日也缺、或昨收等於再前一日的收盤時，無法確定昨收屬於哪一天，不補
    if len(closes) > 2 and closes[-2] is None and closes[-3] is not None and not same(closes[-3], previous):
        _set_close(h, len(h) - 2, previous, QUOTE_SOURCE, filled)
    return h


def parse_moneydj(page):
    """MoneyDJ ETF 淨值頁 → {日期: 市價}。"""
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    rows = re.findall(r"(\d{4})/(\d{2})/(\d{2})\s+(?:[\d,.]+|N/A)\s+([\d,]+\.\d+)\s+(?:-?[\d,.]+|N/A)", text)
    return {f"{y}-{m}-{d}": float(p.replace(",", "")) for y, m, d, p in rows}


def fetch_moneydj(symbol):
    """港、中、日 ETF 的近 30 日市價；其他市場沒有資料，回傳空字典。"""
    code, _, suffix = symbol.partition(".")
    if suffix not in _MONEYDJ_SUFFIX:
        return {}
    import requests  # 只有 MoneyDJ 備援用到；建置網站的環境沒有裝第三方套件

    r = requests.get(_MONEYDJ_URL.format(f"{code}.{_MONEYDJ_SUFFIX[suffix]}"), timeout=20,
                     headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = "utf-8"
    return parse_moneydj(r.text)


def fill_from_moneydj(h, prices, days, filled):
    """以 MoneyDJ 市價補上最近 days 個交易日中缺少的收盤價；與 Yahoo 有任何一天不一致就全部不採用。"""
    known = {d.date().isoformat(): _close(c) for d, c in zip(h.index, h["Close"])}
    shared = [d for d in prices if known.get(d) is not None and d not in filled]
    if len(shared) < _MIN_SHARED_DAYS or not all(same(prices[d], known[d]) for d in shared):
        return h
    h = h.copy()
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    for i in range(max(0, len(h) - days), len(h)):
        day = h.index[i].date().isoformat()
        if known[day] is None and day in prices and day < today and not _has_action_since(h, i):
            _set_close(h, i, prices[day], MONEYDJ_SOURCE, filled)
    return h

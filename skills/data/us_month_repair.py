#!/usr/bin/env python3
"""補齊美股行情月份檔：漏抓的交易日、仍是盤中價的列，以及開高低價與成交量。

us-stocks.json／us-etfs.json 只有最新一天，排程漏跑一次，月份檔就會永久少一天。
每次寫入月份檔後，以 data/prices/us 的交易日對照月份檔，缺少或未定稿的列改用 Yahoo 日線補上。
us-stocks.json／us-etfs.json 也沒有開高低量，寫入收盤價後由 fill_ohlcv() 從同一份日線補上。
由 fetch_us_stock_market.py、fetch_us_etf_market.py 呼叫；手動補到指定日（含當日）：
    python3 skills/data/us_month_repair.py us-stock 2026-12-22
"""
import datetime as dt
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import compute_periods  # noqa: E402
import market_months  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

PRICES_DIR = os.path.join(ROOT, "data", "prices", "us")
START = "2026-12-17"  # 每日補缺的起點；更早的歷史已由舊檔轉入並核對（OLD_DATA_CONVERSION_CHECKLIST.md）
HISTORY_DAYS = 45     # 足以涵蓋 20 個交易日，用來計算 chg_20d
OHLCV = ("open", "high", "low", "volume")
RECENT_DAYS = 2       # 收盤當晚的成交量還不是最終值，最近兩個交易日每次重抓


def _month_path(domain, month):
    return os.path.join(writer.OUT, writer.month_path(domain, "market", month))


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def find_gaps(rows, sessions, month, through):
    """回傳需要補的 {(代號, 日期)}。sessions：{代號: 有日線的日期}；through 為最後要檢查的日期。"""
    final = {(r["symbol"], r["date"]) for r in rows if r.get("finalized") is True}
    return {(s, d) for s in {r["symbol"] for r in rows} for d in sessions.get(s, ())
            if d[:7] == month and START <= d <= through and (s, d) not in final
            and market_months.session_final("US", d)}


def fetch_bars(symbols, start, end):
    """Yahoo 日線：{代號: [(日期, 收盤, 還原收盤, 股利, 分割比例, 開, 高, 低, 成交量)]}，日期遞增。"""
    import yfinance as yf
    frame = yf.download(sorted(symbols), start=start, end=end, auto_adjust=False, actions=True,
                        group_by="ticker", threads=4, progress=False)
    out = {}
    for sym in symbols:
        if sym not in frame.columns.get_level_values(0):
            continue
        part = frame[sym].dropna(subset=["Close"])
        zeros = [0.0] * len(part)
        columns = [part[c].fillna(0).tolist() if c in part else zeros for c in ("Dividends", "Stock Splits")]
        out[sym] = list(zip([i.strftime("%Y-%m-%d") for i in part.index], part["Close"].tolist(),
                            part["Adj Close"].tolist(), *columns,
                            *(part[c].tolist() for c in ("Open", "High", "Low", "Volume"))))
    return out


def _split_factor(bars, i):
    """日線價格會依之後的分割調整；乘上這個比例還原成第 i 天的實際價格。"""
    return math.prod(bar[4] or 1.0 for bar in bars[i + 1:])


def ohlcv(bars, i, close):
    """第 i 天的開高低價與成交量（股），還原成當天的實際數值。

    日線收盤價與已保存的收盤價不同，或數值不合理時全部為 null，不保存不同口徑的價格。
    """
    empty, factor = dict.fromkeys(OHLCV), _split_factor(bars, i)
    values = bars[i][5:9]
    if len(values) < 4 or not all(math.isfinite(v) and v >= 0 for v in values):
        return empty
    opened, high, low = (round(v * factor, 4) for v in values[:3])
    if abs(bars[i][1] * factor - close) > 0.01 or not 0 < low <= min(opened, close) <= max(opened, close) <= high:
        return empty
    return {"open": opened, "high": high, "low": low, "volume": round(values[3] / factor)}


def build_row(sym, day, bars, quoted_prev=None):
    """由日線組出一列。

    昨收沿用每日來源（Yahoo previousClose）的口徑，除息日先扣除股利。日線的股利紀錄較晚更新，
    因此當天已抓到的昨收（quoted_prev）優先。
    """
    i = next((n for n, b in enumerate(bars) if b[0] == day), None)
    if not i:  # 沒有當天或前一天的日線
        return None
    factor = _split_factor(bars, i)
    close = bars[i][1] * factor
    prev = quoted_prev or (bars[i - 1][1] - bars[i][3]) * factor
    return {"symbol": sym, "date": day, "close": round(close, 4), "prev_close": round(prev, 4),
            "chg_pct": round((close - prev) / prev * 100, 2), "finalized": True,
            "chg_20d": compute_periods.calc_chg_td_closes([b[2] for b in bars[:i + 1]], 20),
            **ohlcv(bars, i, round(close, 4))}


def keep_valuation(row, old, columns):
    """補列時保留當天已抓到的估值。三者都與股價成正比，收盤價更正時同比例調整；沒有抓過就是 null。"""
    ratio = row["close"] / old["close"] if old and old["close"] else None
    for field, digits in (("pe", 2), ("pb", 3), ("market_cap_musd", 0)):
        if field in columns:
            value = old.get(field) if ratio else None
            row[field] = None if value is None else round(value * ratio, digits or None)
    return row


def repair(domain, through, fetch=fetch_bars):
    """補齊 through（含）以前的本月與上月月份檔；回傳補上的列數。"""
    columns = writer.SCHEMA_REGISTRY[(domain, "market")]["columns"]
    filled = 0
    for month in (market_months.previous_month(through[:7]), through[:7]):
        raw = _load(_month_path(domain, month))
        prices = raw and _load(os.path.join(PRICES_DIR, f"{month[:4]}.json"))
        if not prices:
            continue
        rows = market_months.expand_rows(raw)["market_data"]
        sessions = {s: [b[0] for b in bars if b[0][:7] == month] for s, bars in prices["stocks"].items()}
        gaps = find_gaps(rows, sessions, month, through)
        if not gaps:
            continue
        days = sorted(d for _, d in gaps)
        start = dt.date.fromisoformat(days[0]) - dt.timedelta(days=HISTORY_DAYS)
        end = dt.datetime.now(market_months.TAIPEI).date() + dt.timedelta(days=1)
        bars = fetch({s for s, _ in gaps}, start.isoformat(), end.isoformat())
        saved = {(r["symbol"], r["date"]): r for r in rows}
        new = [keep_valuation(r, saved.get((r["symbol"], r["date"])), columns)
               for r in (build_row(s, d, bars.get(s, []), saved.get((s, d), {}).get("prev_close"))
                           for s, d in sorted(gaps, key=lambda g: g[::-1])) if r]
        if not new:
            print(f"⚠️ {domain} {month} 有 {len(gaps)} 列待補，但來源沒有資料")
            continue
        meta = raw["meta"]
        result = writer.write_month_file(
            domain, "market", [{c: r[c] for c in columns} for r in new], source=meta["source"], month=month,
            as_of=max(meta["as_of"], days[-1]), published_at=meta["published_at"],
            extra_meta={"market": meta["market"]})
        if result["status"] != "complete":
            raise RuntimeError(result["error"])
        filled += len(new)
        print(f"✅ {domain} {month} 補上 {len(new)}／{len(gaps)} 列：{'、'.join(sorted({r['date'] for r in new}))}")
    return filled


def fill_ohlcv(domain, through, fetch=fetch_bars):
    """替本月與上月的定稿列補上開高低價與成交量；最近兩個交易日重抓更正。收盤價不變動。回傳更新的列數。"""
    docs = {m: raw for m in (market_months.previous_month(through[:7]), through[:7])
            if (raw := _load(_month_path(domain, m)))}
    rows = [(m, r) for m, raw in docs.items() for r in market_months.expand_rows(raw)["market_data"]
            if r.get("finalized") is True and r["date"] <= through]
    recent = sorted({r["date"] for _, r in rows})[-RECENT_DAYS:]
    wanted = [(m, r) for m, r in rows if r.get("volume") is None or r["date"] in recent]
    if not wanted:
        return 0
    end = dt.datetime.now(market_months.TAIPEI).date() + dt.timedelta(days=1)
    bars = fetch({r["symbol"] for _, r in wanted}, min(r["date"] for _, r in wanted), end.isoformat())
    changed, missing = {}, set()
    for month, row in wanted:
        series = bars.get(row["symbol"], [])
        i = next((n for n, b in enumerate(series) if b[0] == row["date"]), None)
        values = ohlcv(series, i, row["close"]) if i is not None else {}
        if values.get("volume") is None:  # 這次沒有可用的日線：保留已存的數值
            if row.get("volume") is None:
                missing.add(f"{row['symbol']} {row['date']}")
        elif any(row.get(k) != v for k, v in values.items()):
            changed.setdefault(month, []).append({**row, **values})
    columns = writer.SCHEMA_REGISTRY[(domain, "market")]["columns"]
    for month, new in changed.items():
        meta = docs[month]["meta"]
        result = writer.write_month_file(
            domain, "market", [{c: r.get(c) for c in columns} for r in new], source=meta["source"], month=month,
            as_of=meta["as_of"], published_at=meta["published_at"], extra_meta={"market": meta["market"]})
        if result["status"] != "complete":
            raise RuntimeError(result["error"])
    filled = sum(map(len, changed.values()))
    print(f"✅ {domain} 開高低量更新 {filled} 列")
    if missing:
        print(f"⚠️ {domain} 有 {len(missing)} 列沒有可用的開高低量：{'、'.join(sorted(missing)[:10])}")
    return filled


def repair_quietly(domain, trade_date):
    """每日流程用：補 trade_date 之前缺少的日期，再補開高低量；失敗只警告，下次執行會再補。"""
    before = (dt.date.fromisoformat(trade_date) - dt.timedelta(days=1)).isoformat()
    filled = 0
    for step, through in ((repair, before), (fill_ohlcv, trade_date)):
        try:
            filled += step(domain, through)
        except Exception as e:  # noqa: BLE001  補缺失敗不可影響當日已寫入的行情
            print(f"::warning::{domain} 月份檔補缺失敗，下次執行再補：{type(e).__name__}: {e}")
    return filled


if __name__ == "__main__":
    repair(sys.argv[1], sys.argv[2])
    fill_ohlcv(sys.argv[1], sys.argv[2])

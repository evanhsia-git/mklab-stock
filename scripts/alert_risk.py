#!/usr/bin/env python3
"""示警第三類：每日清單摘要、異常風險、持股風險、ETF 成分股變動、產業與大盤環境（由 alerts.py 呼叫）。

全部用儲存庫內的收盤資料計算。紀錄的鍵一律雜湊，不含代號、價格或成本。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "skills" / "data"))
import build_pages  # noqa: E402
import stock_list  # noqa: E402
from alerts import (STALE_DAYS, action_dates, fmt, label, load_bars, load_names,  # noqa: E402
                    secret_key)
from compute_indicators import calc_rsi  # noqa: E402

BIG_MOVE_PCT = 7          # 單日漲跌幅
RSI_HIGH, RSI_LOW = 80, 20
LOW_DAYS = 20             # 跌破前幾個交易日的最低收盤
VOLUME_TIMES = 3          # 成交量為前 20 日平均的幾倍
DEFAULT_LOSS_PCT = 10     # 持股虧損門檻
DRAWDOWN_PCT, DRAWDOWN_DAYS = 15, 60
WEIGHT_CHANGE = 1.0       # ETF 持股權重變動（百分點）
INDUSTRY_PCT = 3
INDEX_PCT = 2
VIX_HIGH = 30


def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _fresh(date, today):
    return (today - dt.date.fromisoformat(date)).days <= STALE_DAYS


def _volumes(syms, root):
    """{代號: {日期: 成交量}}"""
    out = {}
    tw = [s for s in syms if not s[:1].isalpha()]
    if tw:
        every = build_pages.tw_volume(root)
        out.update({s: every.get(s, {}) for s in tw})
    for s in syms:
        if s[:1].isalpha():
            doc = _json(root / "data" / "us" / "kline" / f"{s}.json") or {}
            out[s] = {r[0]: r[5] for r in doc.get("rows", []) if len(r) > 5}
    return out


def _pct(now, before):
    return (now / before - 1) * 100


class Tracker:
    """每個條件記一筆 {date, on}。level＝由未達到變成達到時通知；daily＝每個有新資料的交易日都通知。"""

    def __init__(self, salt, state):
        self.salt, self.state, self.new = salt, state, {}

    def hit(self, parts, date, on, daily=False):
        key = secret_key(self.salt, *parts)
        prev = self.state.get(key)
        if prev and date <= prev["date"]:
            self.new[key] = prev
            return False
        self.new[key] = {"date": date, "on": bool(on)}
        return bool(on) and (daily or not (prev and prev["on"]))


def risk_lines(syms, tracker, names, root, today):
    lines, volumes, actions = [], _volumes(syms, root), action_dates(root)
    for sym in syms:
        bars = load_bars(sym, root)
        if len(bars) < 2 or not _fresh(bars[-1][0], today):
            continue
        date, close = bars[-1][0], bars[-1][3]
        closes = [b[3] for b in bars]
        # 分割、減資前後的價格不能直接比；事件還在比較期間內就不判斷價格類條件
        since = bars[-min(len(bars), LOW_DAYS + 1)][0]
        clean = not any(d >= since for d in actions.get(sym, ()))
        found = []
        if clean:
            chg = _pct(close, closes[-2])
            if tracker.hit(("risk", sym, "move"), date, abs(chg) >= BIG_MOVE_PCT, daily=True):
                found.append(f"單日{'大漲' if chg > 0 else '大跌'} {chg:+.1f}%")
            rsi = calc_rsi(closes, 14)
            if rsi is not None:
                if tracker.hit(("risk", sym, "rsi-high"), date, rsi >= RSI_HIGH):
                    found.append(f"RSI {rsi}，超買")
                if tracker.hit(("risk", sym, "rsi-low"), date, rsi <= RSI_LOW):
                    found.append(f"RSI {rsi}，超賣")
            if len(closes) > LOW_DAYS and tracker.hit(("risk", sym, "low"), date, close < min(closes[-LOW_DAYS - 1:-1])):
                found.append(f"收盤跌破前 {LOW_DAYS} 日低點")
        vol = volumes.get(sym, {})
        today_vol = vol.get(date)
        past = [vol.get(b[0]) for b in bars[-21:-1]]
        if today_vol and len(past) == 20 and all(v is not None for v in past) and sum(past):
            times = today_vol / (sum(past) / 20)
            if tracker.hit(("risk", sym, "volume"), date, times >= VOLUME_TIMES, daily=True):
                found.append(f"爆量（20 日均量的 {times:.1f} 倍）")
        if found:
            lines.append(f"{label(sym, names)}\n⚠️ {'；'.join(found)}（收盤 {fmt(close)}，{date}）")
    return lines


def holding_lines(holdings, loss_pct, tracker, names, root, today):
    lines, actions = [], action_dates(root)
    for h in holdings:
        sym, cost = h["sym"], h["cost"]
        bars = load_bars(sym, root)
        if not bars or not _fresh(bars[-1][0], today):
            continue
        date, close = bars[-1][0], bars[-1][3]
        window = bars[-DRAWDOWN_DAYS:]
        if any(d >= window[0][0] for d in actions.get(sym, ())):
            window = [b for b in window if b[0] >= max(actions[sym])]
        found = []
        pnl = _pct(close, cost)
        if tracker.hit(("loss", sym, cost, loss_pct), date, pnl <= -loss_pct):
            found.append(f"相對成本 {fmt(cost)} 虧損 {-pnl:.1f}%")
        drop = _pct(close, max(b[3] for b in window)) if window else 0
        if tracker.hit(("drawdown", sym), date, drop <= -DRAWDOWN_PCT):
            found.append(f"自 {DRAWDOWN_DAYS} 日高點回落 {-drop:.1f}%")
        if found:
            lines.append(f"{label(sym, names)}\n💼 持股風險：{'；'.join(found)}（收盤 {fmt(close)}，{date}）")
    return lines


def _etf_snapshots(sym, root):
    """某檔 ETF 最近兩次持股揭露：[(日期, 來源, {成分股代號: (名稱, 權重)})]，舊到新。"""
    folder = "us-etf" if sym[:1].isalpha() else "tw-etf"
    by_date, sources = {}, {}
    for path in sorted((root / "data" / folder / "holdings").glob("*.json"))[-2:]:
        doc = _json(path) or {}
        sources.update((doc.get("meta", {}).get("sources") or {}).get(sym, {}))
        cols = doc.get("columns")
        for row in doc.get("holdings", []):
            r = dict(zip(cols, row)) if cols else row
            if r.get("etf_symbol") == sym:
                by_date.setdefault(r["report_date"], {})[r["holding_symbol"]] = (
                    r.get("holding_name") or r["holding_symbol"], r.get("weight_pct"))
    return [(d, sources.get(d), by_date[d]) for d in sorted(by_date)[-2:]]


def etf_lines(syms, tracker, names, root, today):
    lines = []
    for sym in syms:
        snaps = _etf_snapshots(sym, root)
        if len(snaps) < 2:
            continue
        (old_date, old_src, old), (date, src, new) = snaps
        # 來源不同或筆數差很多時，差異多半是揭露範圍不同，不是換股
        if old_src != src or min(len(old), len(new)) < 0.7 * max(len(old), len(new)):
            continue
        added = [new[s][0] for s in new if s not in old]
        removed = [old[s][0] for s in old if s not in new]
        moved = [f"{new[s][0]} {old[s][1]}%→{new[s][1]}%" for s in new
                 if s in old and new[s][1] is not None and old[s][1] is not None
                 and abs(new[s][1] - old[s][1]) >= WEIGHT_CHANGE]
        parts = [f"{title}：{'、'.join(items[:8])}{'…' if len(items) > 8 else ''}"
                 for title, items in (("新增", added), ("剔除", removed), ("權重變動", moved)) if items]
        if tracker.hit(("etf", sym), date, bool(parts), daily=True):
            lines.append("\n".join([f"🧩 {label(sym, names)} 成分股變動（{old_date} → {date}）", *parts]))
    return lines


def environment_lines(syms, tracker, root, today):
    lines = []
    ind = _json(root / "data" / "industry.json") or {}
    date = str(ind.get("meta", {}).get("as_of", ""))[:10]
    try:
        stocks = stock_list.load(root).get("stocks", [])
    except (OSError, ValueError):
        stocks = []
    mine = {s.get("ind") for s in stocks if s.get("sym") in set(syms)} - {None, ""}
    if date and _fresh(date, today):
        for row in ind.get("industry", []):
            chg = row.get("chg")
            if row.get("nm") in mine and chg is not None and \
                    tracker.hit(("industry", row["nm"]), date, abs(chg) >= INDUSTRY_PCT, daily=True):
                lines.append(f"🏭 {row['nm']} 單日 {chg:+.1f}%（{date}，你的清單中有這個產業）")
    doc = _json(root / "data" / "indices.json") or {}
    for row in doc.get("indices", []):
        if row.get("yf") not in ("^TWII", "^GSPC") or row.get("chg_pct") is None or not _fresh(row["as_of"], today):
            continue
        if tracker.hit(("index", row["yf"]), row["as_of"], abs(row["chg_pct"]) >= INDEX_PCT, daily=True):
            lines.append(f"🌐 {row['name']} 單日 {row['chg_pct']:+.2f}%，收 {fmt(row['close'])}（{row['as_of']}）")
    vix = (doc.get("macro") or {}).get("vix") or {}
    if vix.get("value") is not None and _fresh(vix["as_of"], today) and \
            tracker.hit(("vix",), vix["as_of"], vix["value"] >= VIX_HIGH):
        lines.append(f"🌐 VIX 恐慌指數升到 {vix['value']}（{vix['as_of']}）")
    return lines


def digest_lines(watch, tracker, names, root, today):
    lines = []
    for is_us, title in ((False, "台股"), (True, "美股")):
        rows, dates = [], []
        for sym in watch:
            bars = load_bars(sym, root)
            if sym[:1].isalpha() != is_us or len(bars) < 2 or not _fresh(bars[-1][0], today):
                continue
            dates.append(bars[-1][0])
            rows.append(f"{label(sym, names)}　{fmt(bars[-1][3])}（{_pct(bars[-1][3], bars[-2][3]):+.2f}%）")
        if dates and tracker.hit(("digest", title), max(dates), True, daily=True):
            lines.append("\n".join([f"📋 關注清單摘要・{title}（{max(dates)}）", *rows]))
    return lines


def evaluate(rules, state, *, root=ROOT, today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    opts, watch, holdings = rules["daily"], rules["watch"], rules["holdings"]
    names, tracker = load_names(root), Tracker(rules["salt"], state)
    held = [h["sym"] for h in holdings]
    both = list(dict.fromkeys(watch + held))
    lines = []
    if opts.get("risk"):
        lines += risk_lines(both, tracker, names, root, today)
    if holdings:
        lines += holding_lines(holdings, rules["loss"], tracker, names, root, today)
    if opts.get("etf"):
        lines += etf_lines(both, tracker, names, root, today)
    if opts.get("env"):
        lines += environment_lines(both, tracker, root, today)
    if opts.get("watch"):
        lines += digest_lines(watch, tracker, names, root, today)
    return lines, tracker.new

#!/usr/bin/env python3
"""相對強度評分、趨勢模板、進出榜、訊號成績單與市場寬度歷史 → data/tw-stock-twse/summary/tw-stock-twse-signals.json。

    python3 skills/data/compute_signals.py

只讀台灣上市個股月份檔（data/tw-stock-twse/market、corporate），不連網。讀檔集中在
load_market()／load_events()，資料架構若有調整只需改這兩個函式。

算法參考 xang1234/stock-screener（Apache-2.0）的公開設計，程式依本站資料格式重新撰寫。

- 只看股價：每次都從月份檔重算，不另存帳本。同一批資料算出前後兩天的名單，
  所以資料補正不會造成假的進榜／出榜。規則有改時更新 RULE_VERSION。
- 還原價：月份檔是原始價。除息、除權、現金增資、減資、分割依官方公司事件向前還原。
- 只讀最近 WINDOW_MONTHS 個月，資料累積再多，計算量與輸出大小都固定。
"""
import bisect
import glob
import json
import math
import os
import statistics
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import price_history  # noqa: E402  # 大盤指數日線
import stock_list  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DOMAIN_DIR = os.path.join(ROOT, "data", "tw-stock-twse")
OUT = os.path.join(ROOT, "data", "tw-stock-twse", "summary", "tw-stock-twse-signals.json")

RULE_VERSION = "trend-1"
WINDOW_MONTHS = 24
# 回看交易日數 → 權重（1、3、6、9、12 個月）
RS_HORIZONS = {21: 0.20, 63: 0.30, 126: 0.20, 189: 0.15, 252: 0.15}
YEAR = 252
MIN_BARS = YEAR + 1
RS_MIN = 70
CONDITIONS = ("px_ma50", "ma50_ma150", "ma150_ma200", "ma200_up", "off_low", "near_high", "rs")
HOLD_SESSIONS = (5, 20, 60)
CHANGE_DAYS = 20
BREADTH_DAYS = 250
MOVE = 0.04
LIMIT = 0.105  # 台股單日漲跌幅限制 10%，加上進位誤差


def _month_docs(category):
    pattern = os.path.join(DOMAIN_DIR, category, f"tw-stock-twse-{category}-????-??.json")
    for path in sorted(glob.glob(pattern))[-WINDOW_MONTHS:]:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        yield doc["columns"], doc


def load_market():
    """{代號: [(日期, 開盤, 收盤), ...]}，原始價，由舊到新。沒有收盤價的列不收。"""
    series = {}
    for columns, doc in _month_docs("market"):
        at = {name: i for i, name in enumerate(columns)}
        for r in doc["market_data"]:
            close = r[at["close"]]
            if close:
                series.setdefault(r[at["symbol"]], {})[r[at["date"]]] = (r[at["open"]] or close, close)
    return {s: [(d, *v) for d, v in sorted(days.items())] for s, days in series.items()}


def load_events():
    """{代號: {事件日: [(類型, 數值, 說明), ...]}}，只收會影響參考價的事件。"""
    wanted = {"dividend", "stock_dividend", "rights", "capital_reduction", "split"}
    events = {}
    for columns, doc in _month_docs("corporate"):
        at = {name: i for i, name in enumerate(columns)}
        for r in doc["events"]:
            if r[at["event_type"]] in wanted:
                events.setdefault(r[at["symbol"]], {}).setdefault(r[at["event_date"]], set()).add(
                    (r[at["event_type"]], r[at["value"]], r[at["detail"]]))
    return events


def _detail(detail, key):
    for part in str(detail or "").split(";"):
        name, _, value = part.partition("=")
        if name == key:
            try:
                return float(value)
            except ValueError:
                return 0.0
    return 0.0


def reference_factor(prev_close, events):
    """事件造成的參考價 ÷ 事件前收盤。算不出合理值時回傳 1（不還原）。

    參考價＝（前收 − 現金股利 − 減資退款 ＋ 認購價×認購率）÷（股數倍率 ＋ 認購率）。
    """
    cash, ratio, paid, rights = 0.0, 1.0, 0.0, 0.0
    for kind, value, detail in events:
        if not value or value <= 0:
            continue
        if kind == "dividend":
            cash += value
        elif kind == "rights":
            n = _detail(detail, "per_1000") / 1000
            paid, rights = paid + value * n, rights + n
        else:  # stock_dividend、capital_reduction、split 的數值都是股數倍率
            ratio *= value
            cash += _detail(detail, "cash_refund")
    factor = (prev_close - cash + paid) / ((ratio + rights) * prev_close)
    # 認購價高於市價時交易所不往上調整參考價
    if rights and ratio == 1.0 and factor > 1:
        return 1.0
    return factor if factor > 0 else 1.0


def event_factor(prev_close, next_close, events):
    """reference_factor，加上現金增資的防呆。

    公司事件表的現增日期偶爾不是除權日。套用後漲跌超過台股 10% 限制、不套用反而合理時，略過現增。
    """
    factor = reference_factor(prev_close, events)
    others = [e for e in events if e[0] != "rights"]
    if len(others) < len(events) and abs(next_close / (prev_close * factor) - 1) > LIMIT:
        plain = reference_factor(prev_close, others)
        if abs(next_close / (prev_close * plain) - 1) <= LIMIT:
            return plain
    return factor


def adjust(bars, events):
    """回傳還原後的 (日期list, 開盤list, 收盤list)。最新價格維持原值。"""
    dates = [b[0] for b in bars]
    opens, closes = [b[1] for b in bars], [b[2] for b in bars]
    if events:
        days = sorted(events)
        factor = 1.0
        for i in range(len(bars) - 1, 0, -1):
            opens[i] *= factor
            closes[i] *= factor
            lo, hi = bisect.bisect_right(days, dates[i - 1]), bisect.bisect_right(days, dates[i])
            if hi > lo:  # 事件日落在這兩根 K 線之間（含停牌期間）
                found = [e for d in days[lo:hi] for e in events[d]]
                factor *= event_factor(bars[i - 1][2], bars[i][2], found)
        opens[0] *= factor
        closes[0] *= factor
    return dates, opens, closes


def percentile(values):
    """{代號: 值} → {代號: 1～99}，同值取平均名次。"""
    ordered = sorted((v, s) for s, v in values.items())
    n = len(ordered)
    if n < 2:
        return {s: 99 for s in values}
    out, i = {}, 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][0] == ordered[i][0]:
            j += 1
        rating = int(1 + math.floor(98.0 * ((i + j) / 2) / (n - 1) + 0.5))
        for k in range(i, j + 1):
            out[ordered[k][1]] = rating
        i = j + 1
    return out


class Stock:
    def __init__(self, bars, events):
        self.dates, self.opens, self.closes = adjust(bars, events)
        self.index = {d: i for i, d in enumerate(self.dates)}
        total = [0.0]
        for c in self.closes:
            total.append(total[-1] + c)
        self.total = total

    def ma(self, i, n):
        return (self.total[i + 1] - self.total[i + 1 - n]) / n if i + 1 >= n else None


def rs_on(stocks, day):
    """當天有成交且歷史滿一年的股票：{代號: 總分}、{期間: {代號: 分數}}。"""
    eligible = {s: (x, x.index[day]) for s, x in stocks.items() if x.index.get(day, -1) + 1 >= MIN_BARS}
    parts = {h: percentile({s: x.closes[i] / x.closes[i - h] - 1 for s, (x, i) in eligible.items()})
             for h in RS_HORIZONS}
    total = percentile({s: sum(w * parts[h][s] for h, w in RS_HORIZONS.items()) for s in eligible})
    return total, parts


def template(x, i, rs):
    """回傳 (未通過條件 list, 指標 dict)。需要至少 MIN_BARS 根。"""
    close = x.closes[i]
    ma50, ma150, ma200 = x.ma(i, 50), x.ma(i, 150), x.ma(i, 200)
    window = x.closes[i + 1 - YEAR:i + 1]
    low, high = min(window), max(window)
    passed = {
        "px_ma50": close > ma50,
        "ma50_ma150": ma50 > ma150,
        "ma150_ma200": ma150 > ma200,
        "ma200_up": ma200 >= x.ma(i - 20, 200) * 1.01,
        "off_low": close >= low * 1.3,
        "near_high": close >= high * 0.75,
        "rs": rs >= RS_MIN,
    }
    # 「差多少」：股價或均線還要變動幾 % 才過關（相對強度為分數差）
    gap = {
        "px_ma50": (ma50 / close - 1) * 100,
        "ma50_ma150": (ma150 / ma50 - 1) * 100,
        "ma150_ma200": (ma200 / ma150 - 1) * 100,
        "ma200_up": (x.ma(i - 20, 200) * 1.01 / ma200 - 1) * 100,
        "off_low": (low * 1.3 / close - 1) * 100,
        "near_high": (high * 0.75 / close - 1) * 100,
        "rs": RS_MIN - rs,
    }
    info = {"from_high": (close / high - 1) * 100, "above_low": (close / low - 1) * 100, "gap": gap}
    return [c for c in CONDITIONS if not passed[c]], info


def index_return(index, entry, exit_):
    """大盤指數從 entry 日開盤到 exit_ 日收盤的漲跌（%）；任一天沒有指數資料時回傳 None。index = {日期: (開盤, 收盤)}。"""
    start, end = index.get(entry), index.get(exit_)
    return (end[1] / start[0] - 1) * 100 if start and end and start[0] else None


def scoreboard(stocks, days, lists, index=None):
    """新進榜股票在公布後下一個交易日開盤買進、持有 N 個交易日收盤的表現；以大盤指數同期漲跌為基準。"""
    out = {}
    for hold in HOLD_SESSIONS:
        returns, excess, per_day, pending, busy, bench = [], [], {}, 0, {}, {}
        versus = []  # 相對大盤
        for n in range(1, len(days)):
            day = days[n]
            for sym in sorted(set(lists[day]) - set(lists[days[n - 1]])):
                x = stocks[sym]
                i = x.index[day]
                if i <= busy.get(sym, -1):
                    continue  # 同一檔的前一筆還在持有期間
                busy[sym] = i + hold
                if i + hold >= len(x.closes):
                    pending += 1
                    continue
                r = (x.closes[i + hold] / x.opens[i + 1] - 1) * 100
                if day not in bench:  # 同期所有上市個股的中位數
                    others = []
                    for y in stocks.values():
                        j = y.index.get(day)
                        if j is not None and j + hold < len(y.closes):
                            others.append((y.closes[j + hold] / y.opens[j + 1] - 1) * 100)
                    bench[day] = statistics.median(others)
                returns.append(r)
                excess.append(r - bench[day])
                market = index_return(index or {}, x.dates[i + 1], x.dates[i + hold])
                if market is not None:
                    versus.append(r - market)
                per_day[day] = per_day.get(day, 0) + 1
        closed = len(returns)
        effective = sum(per_day.values()) ** 2 / sum(v * v for v in per_day.values()) if per_day else 0
        out[str(hold)] = {
            "closed": closed,
            "pending": pending,
            "win_rate": round(sum(r > 0 for r in returns) / closed * 100, 1) if closed else None,
            "beat_rate": round(sum(e > 0 for e in excess) / closed * 100, 1) if closed else None,
            "median": round(statistics.median(returns), 2) if closed else None,
            "median_excess": round(statistics.median(excess), 2) if closed else None,
            # 只要有一筆缺指數資料就不給，避免兩個基準的樣本不同
            "beat_index_rate": round(sum(e > 0 for e in versus) / closed * 100, 1) if closed and len(versus) == closed else None,
            "median_index_excess": round(statistics.median(versus), 2) if closed and len(versus) == closed else None,
            "effective_days": round(effective, 1),
            "thin": closed < 20 or effective < 5,
        }
    return out


BREADTH_COLUMNS = ("date", "stocks", "up4", "down4", "ratio5", "ratio10", "above40", "above50", "above200",
                   "new_high", "new_low")


def breadth(stocks, sessions):
    """每個交易日的市場寬度。歷史不足的指標為 None。"""
    rows = {d: {"n": 0, "up": 0, "down": 0, 40: [0, 0], 50: [0, 0], 200: [0, 0], "hl": [0, 0, 0]}
            for d in sessions}
    for x in stocks.values():
        for i in range(1, len(x.dates)):
            row = rows.get(x.dates[i])
            if row is None:
                continue
            close, move = x.closes[i], x.closes[i] / x.closes[i - 1] - 1
            row["n"] += 1
            row["up"] += move >= MOVE
            row["down"] += move <= -MOVE
            for n in (40, 50, 200):
                if i + 1 >= n:
                    row[n][0] += close > x.ma(i, n)
                    row[n][1] += 1
            if i + 1 >= YEAR:
                window = x.closes[i + 1 - YEAR:i + 1]
                row["hl"][0] += close >= max(window)
                row["hl"][1] += close <= min(window)
                row["hl"][2] += 1
    out, ups, downs = [], [], []
    for d in sessions:
        r = rows[d]
        if not r["n"]:
            continue
        ups.append(r["up"])
        downs.append(r["down"])
        ratio = [round(sum(ups[-n:]) / sum(downs[-n:]), 2) if len(ups) >= n and sum(downs[-n:]) else None
                 for n in (5, 10)]
        # 只有少數股票有足夠歷史時（資料起點附近），比例沒有代表性，不顯示
        above = [round(r[n][0] / r[n][1] * 100, 1) if r[n][1] * 2 >= r["n"] else None for n in (40, 50, 200)]
        high_low = r["hl"][:2] if r["hl"][2] * 2 >= r["n"] else [None, None]
        out.append([d, r["n"], r["up"], r["down"], *ratio, *above, *high_low])
    return out


def load_index():
    """加權指數 {日期: (開盤, 收盤)}。"""
    return {d: (o, c) for d, o, c in price_history.load_benchmarks(ROOT)["tw"]["rows"]}


def build(series, events, names, index=None):
    stocks = {s: Stock(bars, events.get(s)) for s, bars in series.items()}
    sessions = sorted({d for x in stocks.values() for d in x.dates})
    if not sessions:
        raise ValueError("月份檔沒有行情")
    days = sessions[MIN_BARS - 1:]
    if not days:
        raise ValueError(f"交易日不足 {MIN_BARS} 天，無法計算")

    lists, latest = {}, {}
    for day in days:
        rs, parts = rs_on(stocks, day)
        passed = []
        for sym, rating in rs.items():
            x = stocks[sym]
            failed, info = template(x, x.index[day], rating)
            if not failed:
                passed.append(sym)
            if day == days[-1]:
                latest[sym] = (rating, parts, failed, info)
        lists[day] = sorted(passed)

    today = days[-1]
    since = {}
    for sym in lists[today]:
        for day in reversed(days):
            if sym not in lists[day]:
                break
            since[sym] = day

    columns = ["sym", "name", "ind", "close", "chg", "rs", "rs_1m", "rs_3m", "rs_12m",
               "from_high", "above_low", "failed", "gap", "since"]
    rows = []
    for sym in sorted(latest):
        rating, parts, failed, info = latest[sym]
        x = stocks[sym]
        i = x.index[today]
        meta = names.get(sym, {})
        rows.append([
            sym, meta.get("name") or sym, meta.get("ind"),
            round(series[sym][-1][2], 2), round((x.closes[i] / x.closes[i - 1] - 1) * 100, 2),
            rating, parts[21][sym], parts[63][sym], parts[252][sym],
            round(info["from_high"], 1), round(info["above_low"], 1),
            failed, round(info["gap"][failed[0]], 1) if len(failed) == 1 else None, since.get(sym),
        ])

    changes = []
    for n in range(max(1, len(days) - CHANGE_DAYS), len(days)):
        before, now = set(lists[days[n - 1]]), set(lists[days[n]])
        changes.append([days[n], sorted(now - before), sorted(before - now), len(now)])

    return {
        "meta": {
            "schema_version": "1.0.0",
            "rule_version": RULE_VERSION,
            "as_of": today,
            "first_signal_date": days[0],
            "history_from": sessions[0],
            "universe": len(rows),
            "passed": len(lists[today]),
            "source": "台灣上市個股月份檔（TWSE 每日收盤行情與公司事件），本站計算",
        },
        "stocks": {"columns": columns, "rows": rows},
        "changes": {"columns": ["date", "entered", "exited", "count"], "rows": changes[::-1]},
        "scoreboard": scoreboard(stocks, days, lists, index),
        "breadth": {"columns": list(BREADTH_COLUMNS), "rows": breadth(stocks, sessions)[-BREADTH_DAYS:]},
    }


def main():
    names = {s["sym"]: s for s in stock_list.load(ROOT)["stocks"]}
    doc = build(load_market(), load_events(), names, load_index())
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(OUT), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, OUT)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    m = doc["meta"]
    print(f"[compute_signals] as_of={m['as_of']} 評分 {m['universe']} 檔、趨勢模板通過 {m['passed']} 檔、"
          f"{os.path.getsize(OUT) // 1024} KB")


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""研究頁三價位（便宜／合理／昂貴）的上市個股十年估值資料。

    python3 skills/data/valuation_history.py build   # 抓缺少的月份與年度事件，重算 data/valuation-bands.json

- data/valuation-history/YYYY.json：每月第一個交易日的官方收盤價、本益比、股價淨值比、殖利率（BWIBBU_d）。
- data/valuation-history/events-YYYY.json：除權息現金股利、配股／減資／面額變更的還原係數。
- data/valuation-bands.json：每檔每年的最低／平均／最高（股價已依配股、減資、面額變更還原）。
同時配股又配息的事件，現金股利以事件後第一個月樣本的「殖利率×收盤價」估算（不逐筆查明細，避免大量查詢）。
過去年度抓過就不再查；當年度事件每次重抓。公式在 assets/js/valuation.js。
"""
import datetime as dt
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from fetch_split_schedule import fetch_json  # noqa: E402

YEARS = 10
PAUSE = 20  # 證交所連續查詢過快會拒絕（秒）
RWD = "https://www.twse.com.tw/rwd/zh/"
VALUATION = RWD + "afterTrading/BWIBBU_d?date={}&selectType=ALL&response=json"
QUOTES = RWD + "afterTrading/MI_INDEX?date={}&type=ALLBUT0999&response=json"
RIGHTS = RWD + "exRight/TWT49U?startDate={0}0101&endDate={0}1231&response=json"
REDUCTION = RWD + "reducation/TWTAUU?startDate={0}0101&endDate={0}1231&response=json"
PAR = RWD + "change/TWTB8U?startDate={0}0101&endDate={0}1231&response=json"
HISTORY = os.path.join(ROOT, "data", "valuation-history")
BANDS = os.path.join(ROOT, "data", "valuation-bands.json")
PE_RANGE, PB_RANGE = (5, 60), (0.3, 10)  # 與 valuation.js BOUNDS 相同


def number(text):
    try:
        return float(str(text).replace(",", "").split()[0])
    except (ValueError, IndexError):
        return None


def roc_date(text):
    """「113年01月04日」或「109/08/17」→ ISO 日期。"""
    y, m, d = text.replace("年", "/").replace("月", "/").replace("日", "").split("/")
    return f"{int(y) + 1911}-{int(m):02d}-{int(d):02d}"


def get(url, tries=4):
    """回傳官方 JSON；被擋或連線失敗時拉長間隔再試，仍失敗就丟例外（不寫入半套資料）。"""
    for attempt in range(tries):
        time.sleep(PAUSE if attempt == 0 else 180 * attempt)  # 被拒絕時長時間停下，不連續重試
        doc = fetch_json(url, timeout=60)
        if isinstance(doc, dict) and doc:
            return doc
    raise RuntimeError(f"證交所沒有回應：{url}")


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def closes_of(day):
    for table in get(QUOTES.format(day)).get("tables", []):
        fields = table.get("fields") or []
        if "收盤價" in fields and "證券代號" in fields:
            s, c = fields.index("證券代號"), fields.index("收盤價")
            return {r[s]: number(r[c]) for r in table["data"]}
    return {}


def month_sample(year, month, wanted, today):
    """該月第一個交易日的 {代號: [收盤, PE, PB, 殖利率%]}；回傳 (日期, rows)，整月沒有資料回傳 None。"""
    for d in range(1, 16):
        date = dt.date(year, month, d)
        if date > today or date.weekday() > 4:
            continue
        day = date.strftime("%Y%m%d")
        doc = get(VALUATION.format(day))
        if doc.get("stat") != "OK" or str(doc.get("date")) != day or not doc.get("data"):
            continue
        at = {name: i for i, name in enumerate(doc["fields"])}
        closes = None if "收盤價" in at else closes_of(day)
        rows = {}
        for r in doc["data"]:
            sym = r[at["證券代號"]]
            if sym not in wanted:
                continue
            close = number(r[at["收盤價"]]) if closes is None else closes.get(sym)
            rows[sym] = [close, number(r[at["本益比"]]), number(r[at["股價淨值比"]]),
                         number(r[at["殖利率(%)"]])]
        if not rows:
            raise RuntimeError(f"{day} 沒有任何上市個股")
        return date.isoformat(), rows
    return None


def year_events(year, wanted):
    """{"cash": [[代號, 日期, 元]], "factor": [[代號, 日期, 係數]], "mixed": [[代號, 日期, 前收, 參考價]]}。
    係數＝事件後股價÷事件前股價（不含現金股利）；mixed 是同時除權又除息，係數在 bands() 估算。"""
    cash, factor, mixed = [], [], []
    for r in get(RIGHTS.format(year)).get("data", []):
        sym, day, kind = r[1].strip(), roc_date(r[0]), r[6]
        if sym not in wanted:
            continue
        before, ref, value = number(r[3]), number(r[4]), number(r[5])
        if kind == "息":
            cash.append([sym, day, value])
        elif kind == "權":
            factor.append([sym, day, round(ref / before, 6)])
        else:
            mixed.append([sym, day, before, ref])
    for url in (REDUCTION, PAR):
        for r in get(url.format(year)).get("data", []):
            sym = r[1].strip()
            before, ref = number(r[3]), number(r[4])
            if sym in wanted and before and ref:
                factor.append([sym, roc_date(r[0]), round(ref / before, 6)])
    return {"cash": cash, "factor": factor, "mixed": mixed}


def split_mixed(samples, events):
    """把「權息」拆成現金股利與還原係數：現金取事件後第一個月樣本的殖利率×收盤價，且不超過總減除值。"""
    days = sorted(samples)
    cash, factor = [], []
    for ev in events.values():
        cash += ev["cash"]
        factor += ev["factor"]
        for sym, day, before, ref in ev.get("mixed", []):
            paid = 0.0
            for d in days:
                row = samples[d].get(sym)
                if d > day and row and row[0] and row[3] is not None:
                    paid = min(max(row[0] * row[3] / 100, 0.0), max(before - ref, 0.0))
                    break
            cash.append([sym, day, round(paid, 4)])
            factor.append([sym, day, round(ref / (before - paid), 6)])
    return cash, factor


def spread(values):
    return [round(min(values), 2), round(sum(values) / len(values), 2), round(max(values), 2)] if values else None


def bands(samples, events, years):
    """samples: {日期: {代號: [收盤, PE, PB]}}；events: {年: year_events()}。股價、股利、EPS 都換算成現在的股數口徑。"""
    cash, factor = split_mixed(samples, events)
    factors = {}
    for sym, day, f in factor:
        factors.setdefault(sym, []).append((day, f))

    def adjust(sym, day):
        out = 1.0
        for when, f in factors.get(sym, ()):
            if when > day:
                out *= f
        return out

    cells = {}
    for day, rows in samples.items():
        year = int(day[:4])
        if year not in years:
            continue
        for sym, (close, pe, pb, _) in rows.items():
            c = cells.setdefault(sym, {}).setdefault(year, {"p": [], "pe": [], "pb": [], "eps": [], "div": 0.0})
            f = adjust(sym, day)
            if close:
                c["p"].append(close * f)
            if close and pe:
                c["eps"].append(close * f / pe)
            if pe and PE_RANGE[0] <= pe <= PE_RANGE[1]:
                c["pe"].append(pe)
            if pb and PB_RANGE[0] <= pb <= PB_RANGE[1]:
                c["pb"].append(pb)
    for sym, day, paid in cash:
        c = cells.get(sym, {}).get(int(day[:4]))
        if c is not None:
            c["div"] += paid * adjust(sym, day)
    out = {}
    for sym, per_year in cells.items():
        out[sym] = [[y, spread(c["p"]), spread(c["pe"]), spread(c["pb"]),
                     round(sum(c["eps"]) / len(c["eps"]), 2) if c["eps"] else None, round(c["div"], 4)]
                    for y, c in sorted(per_year.items())]
    return out


def build(today=None):
    today = today or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    wanted = {s["sym"] for s in load(os.path.join(ROOT, "data", "stocks.json"), {})["stocks"]
              if s.get("security_type") != "etf"}
    years = range(today.year - YEARS + 1, today.year + 1)
    samples, events = {}, {}
    for year in years:
        path = os.path.join(HISTORY, f"{year}.json")
        doc = load(path, {})
        have = {d[5:7] for d in doc}
        for month in range(1, 13 if year < today.year else today.month + 1):
            if f"{month:02d}" in have:
                continue
            got = month_sample(year, month, wanted, today)
            if got:
                doc[got[0]] = got[1]
                save(path, doc)
                print(f"月樣本 {got[0]}：{len(got[1])} 檔", flush=True)
        samples.update(doc)
        path = os.path.join(HISTORY, f"events-{year}.json")
        found = load(path, None)
        if found is None or year == today.year and found.get("asof") != today.isoformat():
            found = year_events(year, wanted)
            found["asof"] = today.isoformat()
            save(path, found)
            print(f"事件 {year}：股利 {len(found['cash'])}、還原 {len(found['factor'])}", flush=True)
        events[year] = found
    save(BANDS, {"asof": today.isoformat(), "years": [years[0], years[-1]],
                 "columns": ["year", "price", "pe", "pb", "eps", "cash_dividend"],
                 "stocks": bands(samples, events, set(years))})


if __name__ == "__main__":
    if sys.argv[1:] != ["build"]:
        sys.exit(__doc__)
    build()

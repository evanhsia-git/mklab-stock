#!/usr/bin/env python3
"""研究頁三價位（便宜／合理／昂貴）用的上市個股歷史股價與本益比區間，最多 5 年。

    python3 skills/data/valuation_history.py backfill   # 分批向證交所補舊月份（每日排程執行）

- 建置網站時 scripts/build_pages.py 呼叫 write_site()，輸出 data/valuation-bands.json（不存進儲存庫）。
  資料為 data/tw-stock-twse/market 月份檔（官方本益比），加上 backfill 補回的舊月份。
- backfill 寫 data/valuation-history/YYYY.json（每月第一個交易日）與 events-YYYY.json（還原股價用的事件）。
  每次最多查詢 MAX_REQUESTS 次、由新到舊；證交所拒絕就停止，下次再接著補。
公式在 assets/js/fair-price.js。
"""
import datetime as dt
import glob
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import market_months  # noqa: E402
import price_history  # noqa: E402
from fetch_split_schedule import fetch_json  # noqa: E402

YEARS = 5
PAUSE = 20  # 證交所連續查詢過快會拒絕（秒）
MAX_REQUESTS = 30
RWD = "https://www.twse.com.tw/rwd/zh/"
VALUATION = RWD + "afterTrading/BWIBBU_d?date={}&selectType=ALL&response=json"
RIGHTS = RWD + "exRight/TWT49U?startDate={0}0101&endDate={0}1231&response=json"
REDUCTION = RWD + "reducation/TWTAUU?startDate={0}0101&endDate={0}1231&response=json"
PAR = RWD + "change/TWTB8U?startDate={0}0101&endDate={0}1231&response=json"
DOMAIN = "tw-stock-twse"
PE_RANGE = (5, 60)  # 與 valuation.js BOUNDS 相同


class Stop(Exception):
    """查詢額度用完或被拒絕；已存的資料保留，下次接著補。"""


def number(text):
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return None


def roc_date(text):
    """「113年01月04日」或「109/08/17」→ ISO 日期。"""
    y, m, d = text.replace("年", "/").replace("月", "/").replace("日", "").split("/")
    return f"{int(y) + 1911}-{int(m):02d}-{int(d):02d}"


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


def history_dir(root):
    return os.path.join(root, "data", "valuation-history")


def market_samples(root=ROOT):
    """market 月份檔的 {日期: {代號: [收盤, PE, PB, 殖利率]}}。"""
    out = {}
    for path in sorted(glob.glob(os.path.join(root, "data", market_months.month_path(DOMAIN, "market", "????-??")))):
        for row in market_months.expand_rows(load(path, {}), "market_data")["market_data"]:
            out.setdefault(row["date"], {})[row["symbol"]] = [
                row.get("close"), row.get("pe"), row.get("pb"), row.get("yield_pct")]
    return out


def event_factors(samples, root=ROOT):
    """{代號: [(生效日, 係數)]}；事件前股價 × 係數＝現在的股數口徑。
    本站公司行為登記表之外，補回年度的事件取 events-YYYY.json（只用登記表沒有的年份）。"""
    factors, seen = {}, set()
    for sym, actions in price_history.load_actions(DOMAIN, {}, root).items():
        for a in actions:
            if a.get("ratio") and a.get("resume_date") and a.get("status", "done") == "done":
                factors.setdefault(sym, []).append((a["resume_date"], 1 / a["ratio"]))
                seen.add((sym, a["resume_date"]))
    days = sorted(samples)
    for path in sorted(glob.glob(os.path.join(history_dir(root), "events-*.json"))):
        doc = load(path, {})
        found = [(sym, day, f) for sym, day, f in doc.get("factor", [])]
        for sym, day, before, ref in doc.get("mixed", []):  # 權息：扣掉現金股利後才是配股的影響
            paid = 0.0
            for d in days:
                row = samples[d].get(sym)
                if d > day and row and row[0] and row[3] is not None:
                    paid = min(max(row[0] * row[3] / 100, 0.0), max(before - ref, 0.0))
                    break
            found.append((sym, day, ref / (before - paid)))
        factors_add = [(s, d, f) for s, d, f in found if (s, d) not in seen]
        for sym, day, f in factors_add:
            factors.setdefault(sym, []).append((day, f))
            seen.add((sym, day))
    return factors


def bands(samples, factors, since):
    """{代號: {months, price:[低,均,高], pe:[低,均,高]}}：各年最低／平均／最高的平均。"""
    cells = {}
    for day, rows in samples.items():
        if day < since:
            continue
        for sym, row in rows.items():
            close, pe = row[0], row[1]
            c = cells.setdefault(sym, {"months": set(), "price": {}, "pe": {}})
            c["months"].add(day[:7])
            if close:
                f = 1.0
                for when, x in factors.get(sym, ()):
                    if when > day:
                        f *= x
                c["price"].setdefault(day[:4], []).append(close * f)
            if pe and PE_RANGE[0] <= pe <= PE_RANGE[1]:
                c["pe"].setdefault(day[:4], []).append(pe)

    def spread(per_year):
        if not per_year:
            return None
        rows = [(min(v), sum(v) / len(v), max(v)) for v in per_year.values()]
        return [round(sum(r[i] for r in rows) / len(rows), 2) for i in range(3)]

    return {sym: {"months": len(c["months"]), "price": spread(c["price"]), "pe": spread(c["pe"])}
            for sym, c in sorted(cells.items())}


def write_site(output_dir, root=ROOT):
    """寫出 data/valuation-bands.json，回傳檔數。"""
    samples = {}
    for path in sorted(glob.glob(os.path.join(history_dir(root), "[0-9]*.json"))):
        samples.update(load(path, {}))
    samples.update(market_samples(root))  # 同一天以月份檔為準
    if not samples:
        return 0
    last = max(samples)
    since = f"{int(last[:4]) - YEARS}{last[4:]}"
    stocks = bands(samples, event_factors(samples, root), since)
    save(os.path.join(str(output_dir), "data", "valuation-bands.json"),
         {"asof": last, "since": max(since, min(samples)), "stocks": stocks})
    return len(stocks)


def backfill(root=ROOT, today=None, fetch=fetch_json, pause=PAUSE, budget=MAX_REQUESTS):
    """由新到舊補 market 月份檔之前的月份與事件。回傳新增的檔案段落數。"""
    today = today or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    wanted = {s["sym"] for s in load(os.path.join(root, "data", "stocks.json"), {})["stocks"]
              if s.get("security_type") != "etf"}
    used, added = 0, 0

    def get(url):
        nonlocal used
        if used >= budget:
            raise Stop("本次查詢額度用完")
        if used:
            time.sleep(pause)
        used += 1
        doc = fetch(url, timeout=60)
        if not isinstance(doc, dict) or not doc:
            raise Stop("證交所沒有回應或拒絕查詢")
        return doc

    market = market_samples(root)
    full = [d for d in market if len(market[d]) > 500]  # 月份檔開頭只有少數幾檔的日子不算
    first = min(full)[:7] if full else f"{today:%Y-%m}"
    months = [f"{y}-{m:02d}" for y in range(today.year - YEARS, today.year + 1) for m in range(1, 13)]
    months = [m for m in months if f"{today.year - YEARS}-{today:%m}" <= m < first]
    try:
        for year in sorted({m[:4] for m in months} | {first[:4]}, reverse=True):
            path = os.path.join(history_dir(root), f"events-{year}.json")
            if load(path, None) is None:
                save(path, year_events(int(year), wanted, get))
                added += 1
            file = os.path.join(history_dir(root), f"{year}.json")
            doc = load(file, {})
            have = {d[:7] for d in doc}
            for month in sorted((m for m in months if m[:4] == year and m not in have), reverse=True):
                got = month_sample(month, wanted, get)
                if got:
                    doc[got[0]] = got[1]
                    save(file, dict(sorted(doc.items())))
                    added += 1
    except Stop as e:
        print(f"十年估值補檔暫停：{e}（已查 {used} 次、新增 {added} 段）")
    else:
        print(f"五年估值資料已補齊（本次查 {used} 次、新增 {added} 段）")
    return added


def month_sample(month, wanted, get):
    """該月第一個交易日的 (日期, {代號: [收盤, PE, PB, 殖利率%]})。"""
    for d in range(1, 16):
        date = dt.date.fromisoformat(f"{month}-{d:02d}")
        if date.weekday() > 4:
            continue
        day = date.strftime("%Y%m%d")
        doc = get(VALUATION.format(day))
        if doc.get("stat") != "OK" or str(doc.get("date")) != day or not doc.get("data"):
            continue
        at = {name: i for i, name in enumerate(doc["fields"])}
        rows = {r[at["證券代號"]]: [number(r[at[k]]) for k in ("收盤價", "本益比", "股價淨值比", "殖利率(%)")]
                for r in doc["data"] if r[at["證券代號"]] in wanted}
        return (date.isoformat(), rows) if rows else None
    return None


def year_events(year, wanted, get):
    """{"factor": [[代號, 日期, 係數]], "mixed": [[代號, 日期, 前收, 參考價]]}：配股、增資、減資、面額變更。"""
    factor, mixed = [], []
    for r in get(RIGHTS.format(year)).get("data", []):
        sym, kind = r[1].strip(), r[6]
        if sym not in wanted or kind == "息":
            continue
        before, ref = number(r[3]), number(r[4])
        if kind == "權":
            factor.append([sym, roc_date(r[0]), round(ref / before, 6)])
        else:
            mixed.append([sym, roc_date(r[0]), before, ref])
    for url in (REDUCTION, PAR):
        for r in get(url.format(year)).get("data", []):
            sym, before, ref = r[1].strip(), number(r[3]), number(r[4])
            if sym in wanted and before and ref:
                factor.append([sym, roc_date(r[0]), round(ref / before, 6)])
    return {"factor": factor, "mixed": mixed}


if __name__ == "__main__":
    if sys.argv[1:] != ["backfill"]:
        sys.exit(__doc__)
    backfill()

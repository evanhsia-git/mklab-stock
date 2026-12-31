"""由四類行情月份檔產生「一檔標的一個檔」的日線，供網頁讀取；另提供與舊日線檔的逐筆比對。

正本是 data/{領域}/market/ 的月份檔。scripts/build_pages.py 建置網站時呼叫 write_site()，輸出
data/{領域}/history/{代號}.json，不存進儲存庫。四類的格式相同：

    {"sym", "asof", "currency", "fields": [date, open, high, low, close, volume], "rows": [...], "actions": [...],
     "dividends": [[除息日, 現金], ...]}

rows 是當天實際成交的價格與股數；actions 是分割、減資、配股等還原所需的事件，由網頁計算還原價。
"""
import glob
import json
import os
from collections import defaultdict

import corporate_actions
import market_months

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FIELDS = ("date", "open", "high", "low", "close", "volume")
CURRENCY = {"tw-stock-twse": "TWD", "tw-etf": "TWD", "us-stock": "USD", "us-etf": "USD"}
ACTION_FIELDS = ("type", "ratio", "cash_refund", "pre_close", "halt_from", "resume_date", "status", "source")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _months(domain, category, root):
    return sorted(glob.glob(os.path.join(root, "data", market_months.month_path(domain, category, "????-??"))))


def load_rows(domain, root=ROOT):
    """{代號: [[日期, 開, 高, 低, 收, 成交量], ...]}，日期由舊到新。"""
    series = defaultdict(list)
    for path in _months(domain, "market", root):
        doc = _read(path)
        symbol, *at = (doc["columns"].index(c) for c in ("symbol", *FIELDS))
        for row in doc["market_data"]:
            series[row[symbol]].append([row[i] for i in at])
    for rows in series.values():
        rows.sort(key=lambda r: r[0])
    return dict(series)


def load_actions(domain, series, root=ROOT):
    """{代號: 還原事件}。台股取公司行為登記表，美股取 corporate 月份檔的分割與價格調整。"""
    found = defaultdict(list)
    if CURRENCY[domain] == "TWD":
        for a in corporate_actions.load_actions(root):
            found[str(a["sym"])].append({k: a[k] for k in ACTION_FIELDS if a.get(k) is not None})
        return dict(found)
    for path in _months(domain, "corporate", root):
        for row in market_months.expand_rows(_read(path), "events")["events"]:
            before = [r for r in series.get(row["symbol"], ()) if r[0] < row["event_date"]]
            if row["event_type"] in ("split", "adjustment") and before:
                # 小幅調整無法從跳空判斷是否已還原，附上事件前的實際收盤價供網頁比對
                found[row["symbol"]].append({
                    "type": row["event_type"], "ratio": row["value"], "pre_close": before[-1][4],
                    "resume_date": row["event_date"], "status": "done", "source": row["ref"]})
    return dict(found)


def load_dividends(domain, root=ROOT):
    """{代號: [[除息日, 每股（單位）現金], ...]}，取自 corporate 月份檔。回測「含息」用。"""
    found = defaultdict(dict)
    for path in _months(domain, "corporate", root):
        for row in market_months.expand_rows(_read(path), "events")["events"]:
            if row["event_type"] == "dividend":
                found[row["symbol"]][row["event_date"]] = row["value"]
    return {symbol: sorted(map(list, days.items())) for symbol, days in found.items()}


BENCHMARKS = {"tw": ("^TWII", "加權指數"), "us": ("^GSPC", "S&P 500")}
TOTAL_RETURN_NAMES = {"tw": "加權報酬指數", "us": "S&P 500 總報酬指數"}  # 含股息，回測「含息」時用


def load_benchmarks(root=ROOT):
    """大盤指數日線，回測與比較頁的基準：{市場: {sym, name, rows: [[日期, 開盤或 null, 收盤], ...]}}。

    台股取全球指數月份檔（含開盤）；美股取美股收盤月檔，有全球指數月份檔時以後者為準。盤中未定稿的列不收。
    """
    days = {market: {} for market in BENCHMARKS}
    for path in sorted(glob.glob(os.path.join(root, "data", "us-history-*", "us-history-*.json"))):
        for row in _read(path)["rows"]:
            close = (row["close"].get(BENCHMARKS["us"][0]) or {}).get("close")
            if close:
                days["us"][row["date"]] = [None, close]
    for path in _months("global-market", "indices", root):
        doc = _read(path)
        for values in doc["indices"]:
            row = dict(zip(doc["columns"], values))
            for market, (symbol, _) in BENCHMARKS.items():
                if row["symbol"] == symbol and row.get("close") and row.get("finalized") is not False:
                    days[market][row["date"]] = [row.get("open"), row["close"]]
    path = os.path.join(root, "data", "benchmark-tr.json")
    total = _read(path) if os.path.exists(path) else {}
    return {market: {"sym": symbol, "name": name, "rows": [[d, *days[market][d]] for d in sorted(days[market])],
                     "tr": {"name": TOTAL_RETURN_NAMES[market], "rows": [[d, None, c] for d, c in total.get(market) or []]}}
            for market, (symbol, name) in BENCHMARKS.items()}


def write_site(output_dir, root=ROOT):
    """寫出四類的個股檔，回傳 {領域: 檔數}。"""
    counts = {}
    for domain, currency in CURRENCY.items():
        series = load_rows(domain, root)
        actions = load_actions(domain, series, root)
        dividends = load_dividends(domain, root)
        target = os.path.join(str(output_dir), "data", domain, "history")
        os.makedirs(target, exist_ok=True)
        for symbol, rows in series.items():
            with open(os.path.join(target, f"{symbol}.json"), "w", encoding="utf-8") as f:
                json.dump({"sym": symbol, "asof": rows[-1][0], "currency": currency, "fields": FIELDS, "rows": rows,
                           "actions": actions.get(symbol, []), "dividends": dividends.get(symbol, [])}, f, ensure_ascii=False, separators=(",", ":"))
        counts[domain] = len(series)
    with open(os.path.join(str(output_dir), "data", "benchmark.json"), "w", encoding="utf-8") as f:
        json.dump(load_benchmarks(root), f, ensure_ascii=False, separators=(",", ":"))
    return counts


# ===== 並行期間的比對：舊檔退役後移除 =====
def _old_rows(domain, root):
    """舊日線 {(代號, 日期): [開, 高, 低, 收]}：台股為 data/kline，美股為 data/prices/us（已依之後的分割還原）。"""
    out = {}
    if CURRENCY[domain] == "TWD":
        belongs = market_months.is_tw_etf if domain == "tw-etf" else market_months.is_tw_stock
        for path in glob.glob(os.path.join(root, "data", "kline", "*.json")):
            symbol = os.path.basename(path)[:-5]
            if belongs(symbol):
                out.update(((symbol, r[0]), r[1:5]) for r in _read(path).get("rows") or [])
        return out
    known = {i["sym"] for i in _read(os.path.join(root, "data", "us-etf", "us-etf-info.json"))["items"]} | {"OIH"}
    for path in glob.glob(os.path.join(root, "data", "prices", "us", "*.json")):
        for symbol, rows in _read(path)["stocks"].items():
            if (symbol in known) == (domain == "us-etf"):
                out.update(((symbol, r[0]), r[1:5]) for r in rows)
    return out


def compare(domain, root=ROOT):
    """月份檔與舊日線逐筆比對，回傳 (相同筆數, 只在舊檔, 收盤不同, 開高低不同)，後三項為「代號 日期」清單。"""
    series = load_rows(domain, root)
    actions = load_actions(domain, series, root) if CURRENCY[domain] == "USD" else {}
    new = {}
    for symbol, rows in series.items():
        cuts = [(a["resume_date"], a["ratio"]) for a in actions.get(symbol, ())]
        for day, *prices, _ in rows:
            factor = 1.0
            for cut, ratio in cuts:
                factor *= ratio if day < cut else 1.0
            new[(symbol, day)] = [p and p / factor for p in prices]
    same, missing, wrong_close, wrong_range = 0, [], [], []
    for key, old in _old_rows(domain, root).items():
        if old[3] is None:
            continue
        if key not in new:
            missing.append(" ".join(key))
            continue
        # 美股來源的浮點尾數與還原比例會造成極小差異
        differ = [a is None or b is None or abs(a - b) > max(0.011, 2e-5 * b) for a, b in zip(new[key], old)]
        if differ[3]:
            wrong_close.append(" ".join(key))
        elif any(differ) and new[key][0] is not None:
            wrong_range.append(" ".join(key))
        else:
            same += 1
    return same, sorted(missing), sorted(wrong_close), sorted(wrong_range)

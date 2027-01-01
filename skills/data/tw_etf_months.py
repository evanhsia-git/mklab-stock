#!/usr/bin/env python3
"""P5 台灣 ETF 月份檔：基本資料、行情、持股、配息與分割 → data/tw-etf/。

    python3 skills/data/tw_etf_months.py market              # 台股行情更新後
    python3 skills/data/tw_etf_months.py info market holdings corporate

- market：證交所與櫃買中心的官方每日行情＋etf-nav-history 的預估淨值。每次重算當月（1～10 日含上月），漏跑會自動補上
- holdings：data/etf-holdings.json，依各檔持股基準日歸月
- corporate：證交所與櫃買中心的除權息計算結果、證交所 ETF 分割，直接向官方查詢
- info：data/etf-meta.json 等基本資料；簡稱與發行單位數直接查官方來源，查不到沿用既有值

各類別互不影響；內容沒有變動的檔案不重寫。欄位定義見 v2.2-domain-separation.schema.json。
"""
import csv
import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import corporate_actions  # noqa: E402
import data_rules  # noqa: E402
import market_months  # noqa: E402
import us_stock_filings  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402
from fetch_split_schedule import fetch_json  # noqa: E402
from fetch_us_stock_corporate import start_date  # noqa: E402

DOMAIN = "tw-etf"
START_MONTH = "2026-12"   # 每日重算的起點；更早的月份已由舊檔轉入並與官方核對，不重算
PRICE_SOURCE = "TWSE／TPEx 每日收盤行情；預估淨值為 TWSE 基本市況報導"
EVENT_SOURCE = "TWSE／TPEx 除權除息計算結果、TWSE ETF 分割(反分割)恢復買賣參考價格"
EVENT_URLS = {
    "TWSE": "https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&response=json",
    "TPEX": "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate={0:%Y/%m/%d}&endDate={1:%Y/%m/%d}&response=json",
    "SPLIT": "https://www.twse.com.tw/rwd/zh/split/TWTCAU?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&response=json",
}


def _load(rel):
    with open(os.path.join(writer.OUT, *rel.split("/")), encoding="utf-8") as f:
        return json.load(f)


def _fees():
    """費率檔缺少時 info 的費率留空，不擋基本資料寫入。"""
    try:
        return _load("tw-etf-fees.json")
    except FileNotFoundError:
        return None


def _month_rows(category, month, domain=DOMAIN):
    """既有月份檔的逐列物件；沒有檔案時為空。損壞的檔案由 Shared Writer 拒絕覆蓋。"""
    keys = writer.SCHEMA_REGISTRY[(domain, category)]["key_fields"]
    return us_stock_filings._existing(category, month, keys, domain)


# ===== 行情（上市個股的 tw_stock_months.py 也使用） =====
def official_quotes(day, markets=("TWSE", "TPEX")):
    """指定日交易所官方行情 {代號: 開高低收量}。休市或尚未公布時為空；只公布一邊時報錯，不寫半套。"""
    import backfill_history
    import fetch_data
    twse = {r["Code"]: {"open": r["OpeningPrice"], "high": r["HighestPrice"], "low": r["LowestPrice"],
                        "close": r["ClosingPrice"], "volume": r["TradeVolume"]}
            for r in fetch_data._mi_index_rows(day) or []}
    if "TPEX" not in markets:
        return twse
    raw = fetch_data.fetch_json(backfill_history.TPEX_QUOTES_URL.format(d=day.replace("-", "/")), timeout=90)
    tpex = backfill_history.parse_tpex_quotes(raw, day)
    if bool(twse) != bool(tpex):
        raise RuntimeError(f"{day} 證交所與櫃買中心只有一邊公布行情")
    return {**tpex, **twse}


def _universe(domain, belongs):
    """只收基本資料檔列出的標的（排除存託憑證等）；還沒有基本資料檔時依代號規則。"""
    try:
        listed = {r["sym"] for r in _load(f"{domain}/{domain}-info.json")["items"]}
    except (OSError, ValueError, KeyError):
        listed = set()
    return lambda symbol: belongs(symbol) and (not listed or symbol in listed)


def _snapshots(month, last_day, domain, belongs, markets, failures):
    """[(日期, {代號: 列}, 是否取自月檔)]：上月月檔、本月月檔既有日期，加上月檔還沒有而向官方查詢的日期。

    某一天查詢失敗就停在那天（之後的昨收會算錯），下次執行再補。
    """
    saved = defaultdict(dict)
    for when in (market_months.previous_month(month), month):
        for (symbol, day), row in _month_rows("market", when, domain).items():
            saved[day][symbol] = row
    keep, out, asked = _universe(domain, belongs), [], 0
    day = dt.date.fromisoformat(f"{month}-01")
    wanted = {d for d in saved if d[:7] != month}
    while day.isoformat() <= min(last_day, f"{month}-31") and day.month == int(month[5:]):
        if day.weekday() < 5 or day.isoformat() in saved:
            wanted.add(day.isoformat())
        day += dt.timedelta(days=1)
    for when in sorted(wanted):
        if when in saved:
            out.append((when, saved[when], True))
            continue
        if asked:
            time.sleep(3)  # 證交所連續查詢過快會拒絕
        asked += 1
        try:
            quotes = official_quotes(when, markets)
        except Exception as e:  # noqa: BLE001
            failures.append(f"{when} 官方行情查詢失敗：{e}")
            break
        if quotes:
            out.append((when, {s: q for s, q in quotes.items() if keep(s)}, False))
    return out


def _estimated_navs(month):
    """{(日期, 代號): (預估淨值, 折溢價, 當時市價)}；只採用證交所基本市況報導，第三方來源是結算淨值，口徑不同。"""
    try:
        with open(os.path.join(writer.OUT, "etf-nav-history", f"{month}.csv"), encoding="utf-8-sig", newline="") as f:
            return {(r["record_date"], r["etf_code"]): tuple(float(r[k]) for k in ("nav", "premium_discount_pct", "close"))
                    for r in csv.DictReader(f)
                    if r["source"] == "TWSE_MIS" and r["nav"] and r["premium_discount_pct"] and r["close"]}
    except OSError:
        return {}


def _removed_cells():
    """官方證實無成交而刪除，或尚未核對而先移出快照的 (日期, 代號)；月份檔也不可保留。"""
    try:
        cells = {(d, s) for d, s in _load("history-repair-log.json").get("removed_cells") or []}
    except (OSError, ValueError):
        cells = set()
    cells |= set(corporate_actions.load_quarantined(os.path.join(writer.OUT, "history-repair-log.json")))
    return {(f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d, s) for d, s in cells}


def etf_extra(month, existing):
    """ETF 專屬欄位：預估淨值與折溢價。盤中擷取的淨值與收盤價不是同一時點，不採用。"""
    navs = _estimated_navs(month)

    def extra(symbol, day, close):
        nav, premium, price = navs.get((day, symbol), (None, None, None))
        ok = price == close and nav
        return {"nav_est": nav if ok else None, "premium_pct": premium if ok else None}
    return extra


MARGIN_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={}&selectType=ALL&response=json"
TPEX_MARGIN_URL = "https://www.tpex.org.tw/www/zh-tw/margin/balance?date={}&response=json"
TPEX_MARGIN_FIELDS = ("資餘額", "券餘額")
MARGIN_COLUMNS = ("margin_bal", "short_bal")
MARGIN_AT = (6, 12)  # 個股表的融資、融券「今日餘額」欄（兩組欄名相同，只能依位置）


def fetch_margins(day):
    """證交所某一天的 {代號: (融資餘額, 融券餘額)}（張）；尚未公布、休市、欄位改版或回傳其他日期時為空。"""
    compact = day.replace("-", "")
    doc = fetch_json(MARGIN_URL.format(compact))
    if not isinstance(doc, dict) or doc.get("stat") != "OK" or str(doc.get("date")) != compact:
        return {}
    for table in doc.get("tables") or []:
        fields = table.get("fields") or []
        if fields[:1] == ["代號"] and len(fields) > MARGIN_AT[1] and all(fields[i] == "今日餘額" for i in MARGIN_AT):
            return {str(r[0]).strip(): tuple(int(str(r[i]).replace(",", "")) for i in MARGIN_AT)
                    for r in table.get("data") or []}
    return {}


def fetch_tpex_margins(day):
    """櫃買中心某一天的 {代號: (融資餘額, 融券餘額)}（張）；尚未公布、休市、欄位改版或回傳其他日期時為空。"""
    doc = fetch_json(TPEX_MARGIN_URL.format(day.replace("-", "%2F")))
    if not isinstance(doc, dict) or str(doc.get("date")) != day.replace("-", ""):
        return {}
    for table in doc.get("tables") or []:
        fields = table.get("fields") or []
        if fields[:1] == ["代號"] and all(name in fields for name in TPEX_MARGIN_FIELDS):
            at = [fields.index(name) for name in TPEX_MARGIN_FIELDS]
            return {str(r[0]).strip(): tuple(int(str(r[i]).replace(",", "")) for i in at)
                    for r in table.get("data") or []}
    return {}


def fetch_etf_margins(day):
    """台股 ETF 上市與上櫃合併。任一邊沒有資料就整天留待下次，避免只存一半後不再查詢。"""
    listed = fetch_margins(day)
    otc = fetch_tpex_margins(day) if listed else {}
    return {**listed, **otc} if otc else {}


def with_margin(base, fetch=None):
    """在領域專屬欄位後加上融資融券餘額。已存過的日期不再查詢；沒有信用交易的標的留空。"""
    def factory(month, existing):
        own, days, queried = base(month, existing), {}, []
        for (symbol, day), row in existing.items():
            if any(row.get(k) is not None for k in MARGIN_COLUMNS):
                days.setdefault(day, {})[symbol] = tuple(row.get(k) for k in MARGIN_COLUMNS)

        def extra(symbol, day, close):
            if day not in days:
                if queried:
                    time.sleep(3)  # 證交所連續查詢過快會拒絕
                queried.append(day)
                days[day] = (fetch or fetch_margins)(day)
            values = days[day].get(symbol) or (None, None)
            return {**own(symbol, day, close), **dict(zip(MARGIN_COLUMNS, values))}
        return extra
    return factory


def market_rows(month, last_day, domain=DOMAIN, belongs=market_months.is_tw_etf, extra_columns=with_margin(etf_extra, fetch_etf_margins),
                markets=("TWSE", "TPEX"), failures=None):
    """重算一個月的行情。回傳 {(代號, 日期): 列}。

    已存的日期沿用月份檔的價量（昨收、漲跌幅與領域欄位重算），其餘日期取交易所官方行情；沒有收盤價或已移出的列不保留。
    extra_columns(month, 既有列) 回傳產生領域專屬欄位的函式 (代號, 日期, 收盤價) → dict。
    """
    existing, removed = _month_rows("market", month, domain), _removed_cells()
    extra = extra_columns(month, existing)
    splits, halts = defaultdict(list), defaultdict(list)
    for a in corporate_actions.load_actions(statuses=("done",)):
        splits[str(a["sym"])].append((corporate_actions.event_date(a), a["ratio"]))
        halts[str(a["sym"])].append((a.get("halt_from") or "", a.get("resume_date") or ""))
    last, rows = {}, {}
    for day, quotes, saved in _snapshots(month, last_day, domain, belongs, markets, failures if failures is not None else []):
        in_month = day[:7] == month
        for symbol in set() if saved else set(last) - set(quotes):  # 月檔沒有的列就是無成交，不影響昨收
            # 整列缺漏時不知道當天有沒有成交，之後不可拿更早的價格當昨收；停牌與官方證實無成交除外
            if (day, symbol) not in removed and not any(a <= day < b for a, b in halts[symbol]):
                del last[symbol]
        for symbol, quote in quotes.items():
            close = quote.get("close")
            if not close or (day, symbol) in removed:
                continue
            prev_day, prev = last.get(symbol, (None, None))
            last[symbol] = (day, close)
            if not in_month:
                continue
            for cut, ratio in splits[symbol]:
                if prev and prev_day < cut <= day:
                    prev /= ratio
            if saved and (prev is None or quote.get("prev_close") is None):
                prev = quote.get("prev_close")  # 已存過的列：原本未知的昨收不補猜，查不到前價時保留原值
            volume = quote.get("volume")
            rows[(symbol, day)] = {
                "symbol": symbol, "date": day, "close": close,
                "prev_close": round(prev, 4) if prev else None,
                "chg_pct": round((close / prev - 1) * 100, 2) if prev else None,
                "finalized": True, **{k: quote.get(k) for k in ("open", "high", "low")},
                "volume": int(volume) if volume is not None else None,
                **extra(symbol, day, close),
            }
    return rows


def write_market(now, domain=DOMAIN, source=PRICE_SOURCE, **options):
    """重算並寫入本月（月初含上月）行情；options 轉交 market_rows()。"""
    today, errors = now.date().isoformat(), []
    # 當天 15:00 前的成交資料尚未定稿，不查
    last_day = today if now.hour >= 15 else (now.date() - dt.timedelta(days=1)).isoformat()
    for month in market_months.months_to_read(today[:7], now):
        if month < START_MONTH:
            continue
        rows = market_rows(month, last_day, domain, failures=errors, **options)
        if not rows:
            print(f"[{domain}-market] {month} 還沒有交易日資料")
            continue
        ordered = sorted(rows.values(), key=lambda r: (r["date"], r["symbol"]))
        if rows == _month_rows("market", month, domain):
            print(f"[{domain}-market] {month} 沒有變動")
            continue
        result = writer.write_month_file(
            domain, "market", ordered, source=source, month=month, as_of=ordered[-1]["date"],
            extra_meta={"market": "TW"}, merge=lambda _old, new: new)
        if result["status"] != "complete":
            errors.append(f"{month} 行情：{result['error']}")
            continue
        latest = [r for r in ordered if r["date"] == ordered[-1]["date"]]
        own = "nav_est" if domain == DOMAIN else "pb"
        print(f"✅ {domain}-market-{month}：{len(rows)} 列，{latest[0]['date']} 有 {len(latest)} 檔、"
              f"{own} 有值 {sum(r[own] is not None for r in latest)} 檔")
    return errors


# ===== 持股 =====
def holding_items(entry):
    """[(代號, 名稱, 權重, 股數)]，已排除已知錯誤的權重。"""
    return [(str(code), str(name or code), weight, rest[0] if rest else None)
            for code, name, weight, *rest in data_rules.clean_holding_items(entry.get("items"), entry.get("src"))]


def holdings_problem(symbol, entry, today):
    """這份持股不可寫入的原因；可以寫入時為 None。"""
    day, items = entry.get("asof"), holding_items(entry)
    try:
        valid_day = bool(day) and dt.date.fromisoformat(day).isoformat() == day and day <= today
    except ValueError:
        valid_day = False
    if not valid_day:
        return "沒有有效的持股基準日"
    keys = [i[:2] for i in items]
    weights = [i[2] for i in items if i[2] is not None]
    if not items or not any(weights):
        return "沒有持股權重"
    if len(set(keys)) != len(keys):
        return "同一持股重複列出"
    total, limit = sum(weights), data_rules.etf_weight_limit(symbol)
    if symbol.endswith("R"):
        total = abs(total)  # 反向 ETF 的空方部位，有的投信以負權重列示（00651R）
    if not 0 < total <= limit:
        return f"權重合計 {total:.1f}% 不合理"
    return None


def holdings_groups(doc, today):
    """etf-holdings.json → ({月份: {(代號, 基準日): (列, 來源, 是否完整)}}, {代號: 不採用的原因})。"""
    months, rejected = defaultdict(dict), {}
    for symbol, entry in sorted((doc.get("holdings") or {}).items()):
        problem = holdings_problem(symbol, entry, today)
        if problem:
            rejected[symbol] = problem
            continue
        day, items = entry["asof"], holding_items(entry)
        if day < us_stock_filings.START:
            rejected[symbol] = f"基準日 {day} 早於保存起始日"
            continue
        rows = [{"etf_symbol": symbol, "report_date": day, "holding_symbol": code, "holding_name": name,
                 "weight_pct": weight, "shares": shares} for code, name, weight, shares in items]
        months[day[:7]][(symbol, day)] = (rows, entry.get("src") or "未註明", entry.get("n") == len(entry["items"]))
    return months, rejected


def write_holdings(now):
    months, rejected = holdings_groups(_load("etf-holdings.json"), now.date().isoformat())
    errors = []
    for month, groups in sorted(months.items()):
        old = defaultdict(list)
        for row in _month_rows("holdings", month).values():
            old[(row["etf_symbol"], row["report_date"])].append(row)
        meta = {}
        if old:
            meta = _load(writer.month_path(DOMAIN, "holdings", month))["meta"]
        sources = {s: dict(days) for s, days in (meta.get("sources") or {}).items()}
        partial = {s: set(days) for s, days in (meta.get("partial") or {}).items()}
        merged, changed = dict(old), False
        for (symbol, day), (rows, source, complete) in groups.items():
            before = old.get((symbol, day))
            if before and not complete and day not in partial.get(symbol, ()):
                continue  # 部分持股不可覆蓋完整持股
            if before == rows and sources.get(symbol, {}).get(day) == source:
                continue
            merged[(symbol, day)], changed = rows, True
            sources.setdefault(symbol, {})[day] = source
            partial.setdefault(symbol, set())
            (partial[symbol].discard if complete else partial[symbol].add)(day)
        if not changed:
            continue
        flat = [r for key in sorted(merged, key=lambda k: (k[1], k[0])) for r in merged[key]]
        result = writer.write_month_file(
            DOMAIN, "holdings", flat, source="投信官方持股與備援來源（逐檔見 meta.sources）", month=month,
            as_of=flat[-1]["report_date"], merge=lambda _old, new: new,
            extra_meta={"market": "TW", "sources": {s: dict(sorted(d.items())) for s, d in sorted(sources.items())},
                        "partial": {s: sorted(d) for s, d in sorted(partial.items()) if d}})
        if result["status"] == "complete":
            print(f"✅ tw-etf-holdings-{month}：{len({k[0] for k in merged})} 檔、{len(flat)} 列")
        else:
            errors.append(f"{month} 持股：{result['error']}")
    undated = sum("基準日" in why and "早於" not in why for why in rejected.values())
    wrong = {s: why for s, why in rejected.items() if "基準日" not in why}
    print(f"[tw-etf-holdings] 不寫入：{undated} 檔沒有基準日；資料不合理 {wrong or '無'}")
    return errors


# ===== 配息與分割 =====
def _roc_date(text):
    parts = re.findall(r"\d+", str(text))
    return dt.date(int(parts[0]) + 1911, int(parts[1]), int(parts[2])).isoformat() if len(parts) == 3 else None


def _number(text):
    return float(str(text).replace(",", ""))


def _table(doc, source):
    """官方回應 → 逐列物件。查無資料時為空陣列；格式不符拋出 ValueError。"""
    if source == "TPEX":
        doc = (doc.get("tables") or [None])[0] if isinstance(doc, dict) else None
        if not isinstance(doc, dict) or "fields" not in doc:
            raise ValueError("櫃買中心回應沒有表格")
    elif not isinstance(doc, dict) or "stat" not in doc:
        raise ValueError("證交所回應格式不符")
    elif "fields" not in doc:
        if "沒有符合" in doc["stat"]:
            return []
        raise ValueError(f"證交所回應：{doc['stat']}")
    return [dict(zip(doc["fields"], (str(v).strip() for v in row))) for row in doc.get("data") or []]


def dividend_events(rows, source):
    """除權息計算結果 → 收益分配。ETF 只會除息；出現除權時停止，不猜測金額。"""
    code, day, kinds = ("股票代號", "資料日期", "息") if source == "TWSE" else ("代號", "除權息日期", "除息")
    events = []
    for r in rows:
        if not market_months.is_tw_etf(r[code]):
            continue
        if r["權/息"] != kinds:
            raise ValueError(f"{r[code]} {r[day]} 的權/息為「{r['權/息']}」，不是單純除息")
        events.append({"symbol": r[code], "event_date": _roc_date(r[day]), "event_type": "dividend", "ref": source,
                       "value": _number(r["權值+息值"]), "detail": None})
    return events


def split_events(rows, code="ETF代號"):
    """證交所分割（個股為變更面額）恢復買賣參考價 → 每 1 單位換成的單位數。參考價有四捨五入，比例取最接近的整數或整數分之一。"""
    events = []
    for r in rows:
        ratio = _number(r["停止買賣前收盤價格"]) / _number(r["恢復買賣參考價"])
        neat = round(ratio) if ratio >= 1 else 1 / round(1 / ratio)
        if abs(ratio / neat - 1) > 0.01:
            raise ValueError(f"{r[code]} 分割比例 {ratio:.4f} 不是整數倍")
        events.append({"symbol": r[code], "event_date": _roc_date(r["恢復買賣日期"]), "event_type": "split",
                       "ref": "TWSE", "value": round(neat, 6), "detail": None})
    return events


def _retry(fetch, url, attempts=3):
    """櫃買中心常逾時；fetch 失敗時回傳空值，稍候再試。"""
    for left in range(attempts - 1, -1, -1):
        doc = fetch(url)
        if doc or not left:
            return doc
        time.sleep(3)


def _months(start, end):
    """把日期區間切成逐月的 (起日, 迄日)。"""
    while start <= end:
        last = min(end, (start.replace(day=1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1))
        yield start, last
        start = last + dt.timedelta(days=1)


def write_corporate(now, fetch=fetch_json):
    """任一官方來源失敗就整批不寫：缺少一個市場的月份會被當成已完成，之後不再補。"""
    today = now.date()
    start = dt.date.fromisoformat(start_date(today.isoformat(), DOMAIN))
    events = []
    try:
        for name, url in EVENT_URLS.items():
            # 櫃買中心查詢區間太長會逾時，逐月查詢；證交所連續查詢會被擋，一次查完
            for first, last in _months(start, today) if name == "TPEX" else [(start, today)]:
                rows = _table(_retry(fetch, url.format(first, last)), name)
                events += split_events(rows) if name == "SPLIT" else dividend_events(rows, name)
    except (ValueError, KeyError, ZeroDivisionError) as e:
        return [f"配息與分割：{e}，本次不寫入"]
    events.sort(key=lambda e: (e["event_date"], e["symbol"]))
    written, errors = us_stock_filings.write_months("corporate", events, EVENT_SOURCE, DOMAIN, "TW")
    print(f"[tw-etf-corporate] 查得 {len(events)} 筆配息與分割，新增或更新 {written} 筆")
    return errors


# ===== 基本資料 =====
_VOLATILE = ("holdings_asof", "holdings_status")  # 持股狀態在持股月份檔


def _fee(fund):
    """費率明細（經理費、保管費級距與有效費率），欄位同 tw-etf-fees.json；規模與核對時間不重複存。"""
    if not fund:
        return None
    return {k: fund.get(k) for k in ("fee_verified", "management_fee", "custody_fee", "effective_fee")}


def info_items(meta_doc, official_doc, classified_doc, shares_doc=None, short_names=None, yields=None, ranks=None, fees_doc=None):
    official = {s: f.get("official") or {} for s, f in (official_doc.get("funds") or {}).items()}
    categories = {c["sym"]: c.get("categories") or [] for c in classified_doc.get("etfs") or []}
    items = []
    for etf in meta_doc["etfs"]:
        sym, extra = etf["sym"], official.get(etf["sym"], {})
        items.append({
            "sym": sym, "yf": f"{sym}.TW" if etf["market"] == "TWSE" else f"{sym}.TWO", "currency": "TWD",
            **{k: v for k, v in etf.items() if k != "sym" and k not in _VOLATILE},
            "categories": categories.get(sym, []),
            "fee": _fee((fees_doc or {}).get("funds", {}).get(sym)),
            "short_name": (short_names or {}).get(sym),
            "units": ((shares_doc or {}).get("etf", {}).get(sym) or {}).get("shares_stock"),
            "dividend_yield_pct": ((yields or {}).get(sym) or {}).get("dividend_yield_pct"),
            "yield_as_of": ((yields or {}).get(sym) or {}).get("as_of"),
            **{k: ((ranks or {}).get(sym) or {}).get(k) for k in ("ind", "rank")},
            **({"state": state} if (state := ((ranks or {}).get(sym) or {}).get("state")) else {}),
            **{k: extra.get(k) for k in ("fund_type", "full_name", "establish_date", "manager", "custodian")},
        })
    return items


def official_short_names(day):
    """{代號: 交易所簡稱}，取自某一天的證交所 MI_INDEX 與櫃買每日行情；查不到的來源略過。"""
    import backfill_history
    import fetch_data
    names = {}
    for source in (lambda: _tpex_names(fetch_json(backfill_history.TPEX_QUOTES_URL.format(d=day.replace("-", "/"))), day),
                   lambda: {r["Code"]: r["Name"] for r in fetch_data._mi_index_rows(day) or []}):
        try:
            names.update(source())
        except Exception as e:  # noqa: BLE001 — 查不到就沿用既有簡稱
            print(f"::warning::ETF 簡稱查詢失敗，沿用既有資料：{e}")
    return names


def _tpex_names(doc, day):
    if not isinstance(doc, dict) or str(doc.get("date")) != day.replace("-", ""):
        raise ValueError("櫃買每日行情沒有資料")
    return {str(r[0]).strip(): str(r[1]).strip() for r in doc["tables"][0]["data"]}


def official_units(etfs, old):
    """{代號: 發行單位數}。以既有基本資料為底，再用官方來源更新（與 etf-shares.json 同一套抓取與防呆）。"""
    import fetch_data
    seed = {e["sym"]: {"market": e["market"], "shares_stock": old.get(e["sym"], {}).get("units")} for e in etfs}
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "units.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"etf": seed}, f)
        fetch_data.refresh_etf_shares(path)
        fetch_data.refresh_tpex_etf_shares(path, {e["sym"] for e in etfs if e["market"] == "TPEx"})
        with open(path, encoding="utf-8") as f:
            return {sym: v.get("shares_stock") for sym, v in json.load(f)["etf"].items()}


def _yields(old):
    """{代號: 近 12 個月配息率}：etf-yield.json 有值用新值，沒有就沿用基本資料已存的值。"""
    saved = {s: {"dividend_yield_pct": i["dividend_yield_pct"], "as_of": i.get("yield_as_of")}
             for s, i in old.items() if i.get("dividend_yield_pct") is not None}
    try:
        return {**saved, **(_load("etf-yield.json").get("yields") or {})}
    except (OSError, ValueError):
        return saved


def _ranks(old):
    """{代號: 產業、排名}：舊總表有就用，沒有就沿用基本資料已存的值。"""
    saved = {s: {k: i.get(k) for k in ("ind", "rank", "state")} for s, i in old.items()}
    try:
        return {**saved, **{r["sym"]: {"ind": r.get("ind"), "rank": r.get("rank"), "state": market_months.quote_state(r)}
                            for r in _load("stocks.json").get("stocks", []) if r.get("security_type") == "etf"}}
    except (OSError, ValueError):
        return saved


def write_info(now):
    meta_doc = _load("etf-meta.json")
    try:
        old = {i["sym"]: i for i in _load(f"{DOMAIN}/{DOMAIN}-info.json").get("items") or []}
    except (OSError, ValueError):
        old = {}
    today = now.date().isoformat()
    days = [d for m in market_months.months_to_read(today[:7], now) for _, d in _month_rows("market", m)]
    names = official_short_names(max(days)) if days else {}
    short_names = {e["sym"]: names.get(e["sym"]) or old.get(e["sym"], {}).get("short_name") for e in meta_doc["etfs"]}
    units = {sym: {"shares_stock": n} for sym, n in official_units(meta_doc["etfs"], old).items()}
    items = info_items(meta_doc, _load("tw-etf-meta.json"), _load("etf-classified.json"),
                       {"etf": units}, short_names, _yields(old), _ranks(old),
                       _fees())
    return save_info(now, DOMAIN, items, {
        "data_category": "etf-info", "description": "台灣 ETF 基本資料（P5 TW ETF）",
        "as_of": meta_doc["meta"]["as_of"], "source": meta_doc["meta"]["source"]})


def save_info(now, domain, items, meta):
    """寫入基本資料；代號重複或數量異常減少時不覆蓋既有檔案，內容沒有變動時不重寫。"""
    rel = f"{domain}/{domain}-info.json"
    try:
        old = _load(rel).get("items") or []
    except (OSError, ValueError):
        old = []
    if not items or len(items) < len(old) * 0.95 or len({i["sym"] for i in items}) != len(items):
        return [f"基本資料：{len(items)} 檔（原有 {len(old)} 檔），數量異常減少或代號重複，不寫入"]
    if items == old:
        print(f"[{domain}-info] 沒有變動")
        return []
    writer.atomic_write_json(os.path.join(writer.OUT, *rel.split("/")), {
        "meta": {
            "data_domain": domain, "data_category": meta["data_category"], "schema_version": "1.0.0", "version": "1.0.0",
            "description": meta["description"], "status": "active", "record_count": len(items),
            "last_updated": now.date().isoformat(), "as_of": meta["as_of"],
            "published_at": now.isoformat(timespec="seconds"), "source": meta["source"],
        },
        "items": items,
    })
    print(f"✅ {domain}-info：{len(items)} 檔")
    return []


STEPS = {"info": write_info, "market": write_market, "holdings": write_holdings, "corporate": write_corporate}


def main(argv=None, steps=STEPS, label="台股 ETF"):
    names = sys.argv[1:] if argv is None else argv
    if not names or set(names) - set(steps):
        print(f"用法：{os.path.basename(sys.argv[0])} {{{'|'.join(steps)}}} ...")
        return 2
    now, errors = dt.datetime.now(market_months.TAIPEI), []
    for name in names:
        try:
            errors += steps[name](now)
        except Exception as e:  # noqa: BLE001 — 單一類別失敗不可影響其他類別
            errors.append(f"{name}：{type(e).__name__}: {e}")
    for error in errors:
        print(f"::warning::{label}月份檔寫入失敗，下次執行再補：{error}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

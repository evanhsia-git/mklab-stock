#!/usr/bin/env python3
"""P6 台灣上市個股的財務月份檔（月營收、季財報）與公司事件月份檔。

由 tw_stock_months.py 的 financial、quarter、corporate、filing 呼叫。全部取自官方：
- 月營收、季財報：公開資訊觀測站的上市公司彙總表。TWSE OpenAPI 的金控、產險損益表欄名與數值錯位
  （例如華南金的淨收益放在「利息以外淨收益」），不可採用
- 公司事件：證交所除權除息、減資、變更面額與暫停交易查詢
- 重大訊息：公開資訊觀測站，逐日查詢；較早的日期每次補幾天，直到保存起始日

已保存的月份、季別與除權明細不再查詢。欄位定義見 v2.2-domain-separation.schema.json。
"""
import calendar
import csv
import datetime as dt
import html
import io
import re
import time

import fetch_official_fundamentals as official
import import_official_fundamentals as amounts
import market_months
import tw_etf_months as months
import us_stock_filings
import v2_2_shared_writer as writer
from fetch_split_schedule import fetch_json

DOMAIN = "tw-stock-twse"
START = us_stock_filings.START
FIRST_QUARTER = "2025-06"  # 保存起始日之後公布的第一份財報：2025 年第 2 季
ENOUGH = official.MOPS_FLOOR  # 一個月份或季別有這麼多家公司才算已保存
FILING_DAYS_PER_RUN = 20  # 重大訊息每次最多查詢幾天
PAUSE = 3  # 證交所與公開資訊觀測站連續查詢過快會拒絕（秒）

FINANCIAL_SOURCE = "公開資訊觀測站月營收、綜合損益表、資產負債表、現金流量表彙總"
EVENT_SOURCE = "TWSE 除權除息、減資、變更股票面額、暫停交易；公開資訊觀測站重大訊息"
EXCHANGE = "https://www.twse.com.tw/rwd/zh/"
EVENT_URLS = {
    "除權除息": EXCHANGE + "exRight/TWT49U?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&response=json",
    "減資": EXCHANGE + "reducation/TWTAUU?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&response=json",
    "變更面額": EXCHANGE + "change/TWTB8U?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&response=json",
    "暫停交易": EXCHANGE + "afterTrading/TWTAWU?startDate={0:%Y%m%d}&endDate={1:%Y%m%d}&querytype=3&response=json",
}
RIGHTS_DETAIL = EXCHANGE + "exRight/TWT49UDetail?STK_NO={}&T1={}&response=json"
REDUCTION_DETAIL = EXCHANGE + "reducation/TWTAVUDetail?STK_NO={}&FILE_DATE={}&response=json"

# 欄位 → 官方欄名。各產業的報表不同，依序取第一個有值的
INCOME = {
    "revenue_ytd": ("營業收入", "淨收益", "收益", "收入"),
    "gross_profit_ytd": ("營業毛利（毛損）淨額", "營業毛利（毛損）"),
    "operating_income_ytd": ("營業利益（損失）", "營業利益"),
    "pretax_income_ytd": ("稅前淨利（淨損）", "繼續營業單位稅前淨利（淨損）", "繼續營業單位稅前損益",
                          "繼續營業單位稅前純益（純損）"),
    "tax_ytd": ("所得稅費用（利益）",),  # 金控的欄名不同，見 income_values
    "net_income_ytd": amounts.NI_TOTAL_COLS,
    "eps_ytd": ("基本每股盈餘（元）", "基本每股盈餘"),
}
BALANCE = {
    "total_assets": ("資產總計", "資產總額"),
    "current_assets": ("流動資產",),
    "total_liabilities": ("負債總計", "負債總額"),
    "current_liabilities": ("流動負債",),
    "equity": amounts.EQ_TOTAL_COLS,
    "capital_stock": ("股本",),
    "retained_earnings": ("保留盈餘", "保留盈餘（或累積虧損）"),
}
CASH_FLOW = {
    "operating_cash_flow_ytd": ("營業活動之淨現金流入（流出）",),
    "investing_cash_flow_ytd": ("投資活動之淨現金流入（流出）",),
    "financing_cash_flow_ytd": ("籌資活動之淨現金流入（流出）",),
    "cash": ("期末現金及約當現金餘額",),
}


def is_listed_stock(symbol):
    """本站收錄的上市普通股；91 開頭是台灣存託憑證，不收錄。"""
    return market_months.is_tw_stock(symbol) and not symbol.startswith("91")


def month_end(month):
    year, number = map(int, month.split("-"))
    return f"{month}-{calendar.monthrange(year, number)[1]:02d}"


def _first(row, names):
    return next((v for v in (amounts.num(row.get(n) or "") for n in names) if v is not None), None)


# ===== 季財報 =====
def income_values(row):
    out = {field: _first(row, names) for field, names in INCOME.items()}
    interest, other = amounts.num(row.get("利息淨收益") or ""), amounts.num(row.get("利息以外淨損益") or "")
    if out["revenue_ytd"] is None and interest is not None and other is not None:
        out["revenue_ytd"] = interest + other  # 銀行的報表沒有列出兩者的合計（淨收益）
    tax, pretax, net = amounts.num(row.get("所得稅（費用）利益") or ""), out["pretax_income_ytd"], out["net_income_ytd"]
    if None not in (tax, pretax, net):  # 金控：欄名看不出正負，以稅前減稅後判斷；都不符時留空
        out["tax_ytd"] = next((v for v in (tax, -tax) if abs(pretax - v - net) <= 2), None)
    out["net_income_parent_ytd"] = amounts.parent_amount(
        row, amounts.NI_PARENT_COLS, amounts.NI_MINORITY_COLS, amounts.NI_TOTAL_COLS)
    return out


def balance_values(row):
    out = {field: _first(row, names) for field, names in BALANCE.items()}
    out["equity_parent"] = amounts.parent_amount(
        row, amounts.EQ_PARENT_COLS, amounts.EQ_MINORITY_COLS, amounts.EQ_TOTAL_COLS)
    return out


def cash_flow_values(row):
    return {field: _first(row, names) for field, names in CASH_FLOW.items()}


STATEMENTS = {  # 公開資訊觀測站彙總表 → (整理函式, 用來判斷是否已保存的欄位)
    "t163sb04": (income_values, "net_income_ytd"),
    "t163sb05": (balance_values, "total_assets"),
    "t163sb20": (cash_flow_values, "operating_cash_flow_ytd"),
}


def statement_rows(statement, month, page):
    """彙總表 HTML → 逐列資料；month 為該季最後一個月。"""
    parse = STATEMENTS[statement][0]
    return [{"symbol": r["公司代號"], "report_date": month_end(month), **parse(r)}
            for _, rows in official.parse_mops_tables(page) for r in rows if is_listed_stock(r["公司代號"])]


def fetch_statement(statement, month):
    """下載並整理一份彙總表；家數不足時由呼叫端判斷。"""
    year, number = map(int, month.split("-"))
    return statement_rows(statement, month, official.download_mops_summary(statement, year - 1911, number // 3))


def with_roe(rows):
    """第四季（全年）的股東權益報酬率；權益不是正數時沒有意義，留空。"""
    for r in rows:
        income, equity = r.get("net_income_parent_ytd"), r.get("equity_parent")
        annual = r["report_date"][5:7] == "12" and income is not None and (equity or 0) > 0
        r["roe"] = round(income / equity * 100, 2) if annual else None
    return rows


def merge_rows(rows):
    """同一公司同一月份的月營收與各報表合成一列；後面的有值欄位優先。整數不留小數點，縮小檔案。"""
    merged = {}
    for r in rows:
        target = merged.setdefault((r["symbol"], r["report_date"]), {})
        target.update({k: int(v) if isinstance(v, float) and v.is_integer() else v
                       for k, v in r.items() if v is not None})
    return [merged[k] for k in sorted(merged, key=lambda k: (k[1], k[0]))]


# ===== 月營收 =====
def _percent(value):
    return round(value, 2) if value is not None else None


def revenue_rows(text, month):
    """公開資訊觀測站月營收 CSV → 逐列資料；內容不是指定月份時拋出 ValueError。"""
    period, out = f"{int(month[:4]) - 1911}/{int(month[5:])}", []
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("資料年月") != period:
            raise ValueError(f"月營收的資料年月是 {r.get('資料年月')}，不是 {period}")
        symbol = r["公司代號"].strip()
        if is_listed_stock(symbol):
            out.append({
                "symbol": symbol, "report_date": month_end(month),
                "revenue_month": amounts.num(r["營業收入-當月營收"]),
                "revenue_month_yoy_pct": _percent(amounts.num(r["營業收入-去年同月增減(%)"])),
                "revenue_cum": amounts.num(r["累計營業收入-當月累計營收"]),
                "revenue_cum_yoy_pct": _percent(amounts.num(r["累計營業收入-前期比較增減(%)"]))})
    return out


def fetch_revenue(month):
    name = f"t21sc03_{int(month[:4]) - 1911}_{int(month[5:])}.csv"
    form = {"step": "9", "functionName": "show_file2", "filePath": "/t21/sii/", "fileName": name}
    return revenue_rows(official.post_mops("server-java/FileDownLoad", form).decode("utf-8-sig", "replace"), month)


# ===== 財務月份檔 =====
def _saved_count(month, field):
    return sum(r.get(field) is not None for r in months._month_rows("financial", month, DOMAIN).values())


def due_quarters(today):
    """[(季末月份, 是否已過申報期限)]：從 FIRST_QUARTER 到申報期限前一週已到的最近一季。"""
    out, year = [], int(FIRST_QUARTER[:4])
    while year <= today.year:
        for month, deadline in ((f"{year}-03", dt.date(year, 5, 15)), (f"{year}-06", dt.date(year, 8, 14)),
                                (f"{year}-09", dt.date(year, 11, 14)), (f"{year}-12", dt.date(year + 1, 3, 31))):
            if month >= FIRST_QUARTER and today >= deadline - dt.timedelta(days=7):
                out.append((month, today > deadline))
        year += 1
    # 12 月的期限在隔年，去年第四季由上面的年份迴圈涵蓋
    return out


def financial_jobs(today, refresh=False):
    """[(名稱, 下載函式, 是否已過期限)]。

    上個月的營收每次更新，因為申報與更正會陸續進來；其他月份與季別只在還沒保存足夠家數時下載。
    refresh 為真時，最近一季也重新下載，補上較晚申報或更正的公司。
    """
    jobs, last = [], market_months.previous_month(f"{today:%Y-%m}")
    month = last
    while month >= START[:7]:
        if month == last or _saved_count(month, "revenue_month") < ENOUGH:
            jobs.append((f"{month} 月營收", lambda m=month: fetch_revenue(m), month != last or today.day > 10))
        month = market_months.previous_month(month)
    quarters = due_quarters(today)
    for month, closed in quarters:
        for statement, (_, field) in STATEMENTS.items():
            if _saved_count(month, field) < ENOUGH or (refresh and month == quarters[-1][0]):
                jobs.append((f"{month} 財報 {statement}", lambda s=statement, m=month: fetch_statement(s, m), closed))
    return jobs


def write_financial(now, refresh=False):
    rows, errors = [], []
    for name, download, closed in financial_jobs(now.date(), refresh):
        try:
            found = download()
            if closed and len(found) < ENOUGH:
                raise ValueError(f"只有 {len(found)} 家")
            rows += found
        except (OSError, ValueError, KeyError) as e:
            if closed:  # 申報期間內還沒有資料是正常情況
                errors.append(f"{name}：{type(e).__name__}: {e}")
        time.sleep(PAUSE)
    # 併入已保存的列再算 ROE：損益表與資產負債表可能分兩次才抓齊
    saved = [r for month in sorted({r["report_date"][:7] for r in rows})
             for r in months._month_rows("financial", month, DOMAIN).values()]
    written, failed = us_stock_filings.write_months(
        "financial", with_roe(merge_rows(saved + rows)), FINANCIAL_SOURCE, DOMAIN, "TW")
    print(f"[{DOMAIN}-financial] {len(rows)} 筆申報，新增或更新 {written} 列")
    return errors + failed


# ===== 公司事件 =====
def _detail(**items):
    return ";".join(f"{k}={v}" for k, v in items.items() if v) or None


def _amount(text):
    """「880.08656400 股」「1.199134 元/股」「1,250 股」→ 數字。"""
    found = re.match(r"\s*(-?[\d,]*\.?\d+)", str(text))
    if not found:
        raise ValueError(f"無法辨識的數值「{text}」")
    return float(found.group(1).replace(",", ""))


def _detail_row(doc):
    if not isinstance(doc, dict) or str(doc.get("stat")).upper() != "OK" or not doc.get("data"):
        raise ValueError("證交所沒有回傳明細")
    return {str(k).strip("： "): v for k, v in zip(doc["fields"], doc["data"][0])}


def _event(symbol, day, kind, value, detail=None, ref="TWSE"):
    return {"symbol": symbol, "event_date": day, "event_type": kind, "ref": ref, "value": value, "detail": detail}


def rights_events(row, doc):
    """除權（含同日除息）的一列與其明細 → 現金股利、無償配股、現金增資。配股與參考價不符時不採用。"""
    symbol, day, d = row["股票代號"], months._roc_date(row["資料日期"]), _detail_row(doc)
    cash = _amount(d["(每股配發現金股利)除息"])
    stock = _amount(d["A. 按普通股股東持股比例每千股無償配股"]) / 1000
    employee, issue = _amount(d["B. 員工紅利轉增資"]), _amount(d["C. (有償) 現金增資"])
    events = []
    if cash:
        events.append(_event(symbol, day, "dividend", cash))
    if stock:
        events.append(_event(symbol, day, "stock_dividend", round(1 + stock, 8)))
    if issue:
        events.append(_event(symbol, day, "rights", _amount(d["每股認購金額"]),
                             _detail(per_1000=_amount(d["按股東持股比例每千股認購"]))))
    if not events:
        raise ValueError("明細沒有股利、配股或增資")
    # 明細的配股率只有幾位小數，高價股的參考價會差幾分
    expected, reference = (_amount(row["除權息前收盤價"]) - cash) / (1 + stock), _amount(row["除權息參考價"])
    if not employee and not issue and abs(expected - reference) > max(0.011, reference * 0.0003):
        raise ValueError(f"依明細計算的參考價 {expected:.2f} 與官方 {row['除權息參考價']} 不符")
    return events


def reduction_event(row, doc):
    """減資恢復買賣的一列與其明細；換股比例與參考價不符時不採用。"""
    d = _detail_row(doc)
    ratio, refund = _amount(d["每壹仟股換發新股票"]) / 1000, _amount(d["每股退還股款"])
    cash, issue = _amount(d["原股每股配發現金股利"]), _amount(d["減資並(有償)現金增資"])
    expected = (_amount(row["停止買賣前收盤價格"]) - refund - cash) / ratio
    if not issue and abs(expected / _amount(row["恢復買賣參考價"]) - 1) > 0.005:
        raise ValueError(f"依明細計算的參考價 {expected:.2f} 與官方 {row['恢復買賣參考價']} 不符")
    return _event(row["股票代號"], months._roc_date(row["恢復買賣日期"]), "capital_reduction", round(ratio, 10),
                  _detail(halt_from=months._roc_date(d["停止買賣日期"]), cash_refund=refund, reason=row["減資原因"]))


def halt_events(rows):
    return [_event(r["證券代號"], months._roc_date(r["暫停交易日期"]), "halt", None,
                   _detail(resume=months._roc_date(r["恢復交易日期"]))) for r in rows if is_listed_stock(r["證券代號"])]


def _saved_events(start, end):
    """{(代號, 日期, 類別)}：月份檔中已有的事件。"""
    found = set()
    for first, _ in months._months(dt.date.fromisoformat(start), dt.date.fromisoformat(end)):
        found |= {k[:3] for k in months._month_rows("corporate", f"{first:%Y-%m}", DOMAIN)}
    return found


def collect_events(first, last, fetch=fetch_json, saved=frozenset()):
    """(事件, 錯誤)。清單查詢失敗時該類別整批不採用；單筆明細失敗只略過該筆，下次執行再補。"""
    events, errors, tables = [], [], {}
    for name, url in EVENT_URLS.items():
        try:
            tables[name] = months._table(months._retry(fetch, url.format(first, last)), "TWSE")
        except ValueError as e:
            errors.append(f"{name}：{e}")
        time.sleep(PAUSE)

    def with_detail(row, day, kinds, url, build):
        symbol, file_day = (part.strip() for part in row["詳細資料"].split(",")[:2])
        if any((symbol, day, kind) in saved for kind in kinds):
            return
        try:
            built = build(row, months._retry(fetch, url.format(symbol, file_day)))
            events.extend(built if isinstance(built, list) else [built])
        except (ValueError, KeyError, ZeroDivisionError) as e:
            errors.append(f"{symbol} {day}：{e}")
        time.sleep(PAUSE)

    for row in tables.get("除權除息", ()):
        if not is_listed_stock(row["股票代號"]):
            continue
        day = months._roc_date(row["資料日期"])
        if row["權/息"] == "息":
            events.append(_event(row["股票代號"], day, "dividend", _amount(row["權值+息值"])))
        else:
            with_detail(row, day, ("stock_dividend", "rights"), RIGHTS_DETAIL, rights_events)
    for row in tables.get("減資", ()):
        if is_listed_stock(row["股票代號"]):
            with_detail(row, months._roc_date(row["恢復買賣日期"]), ("capital_reduction",), REDUCTION_DETAIL, reduction_event)
    try:
        events += months.split_events([r for r in tables.get("變更面額", ()) if is_listed_stock(r["股票代號"])], "股票代號")
    except (ValueError, KeyError, ZeroDivisionError) as e:
        errors.append(f"變更面額：{e}")
    events += halt_events(tables.get("暫停交易", ()))
    return events, errors


def start_date(today):
    """要檢查的起始日：上個月 1 日，或最早一個還沒有證交所事件的月份。"""
    start = month = market_months.previous_month(f"{today:%Y-%m}")
    while month >= START[:7]:
        if not any(r["ref"] == "TWSE" for r in months._month_rows("corporate", month, DOMAIN).values()):
            start = month
        month = market_months.previous_month(month)
    return max(f"{start}-01", START)


def write_corporate(now, fetch=fetch_json):
    today = now.date()
    start = start_date(today)
    events, errors = collect_events(dt.date.fromisoformat(start), today, fetch, _saved_events(start, today.isoformat()))
    events.sort(key=lambda e: (e["event_date"], e["symbol"], e["event_type"]))
    written, failed = us_stock_filings.write_months("corporate", events, EVENT_SOURCE, DOMAIN, "TW")
    print(f"[{DOMAIN}-corporate] {start} 起 {len(events)} 筆事件，新增或更新 {written} 筆")
    return errors + failed


# ===== 重大訊息 =====
def filing_events(page, day):
    """公開資訊觀測站某一天的重大訊息 → 事件。查無資料時為空；不是查詢結果的頁面拋出 ValueError。

    頁面也會列出前一天傍晚之後的訊息，那些屬於前一天，不採用。
    """
    events, listed = {}, False
    for form in page.split("<form ")[1:]:
        # 每則訊息一個表單，欄位名稱是 h＋序號＋一位數：1 代號、2 發言日期、3 發言時間、6 符合條款
        found = {name[-1]: html.unescape(v) for name, v in re.findall(r"name='h(\d+)' value='([^']*)'", form)}
        if not {"1", "2", "3", "6"} <= set(found):
            continue
        listed = True
        if found["2"] == day.replace("-", "") and is_listed_stock(found["1"]):
            clock = found["3"].zfill(6)
            events[(found["1"], clock)] = _event(found["1"], day, "filing", None, f"第{found['6']}款", clock)
    if not listed and "查無" not in page:
        raise ValueError("公開資訊觀測站沒有回傳重大訊息清單")
    return [events[k] for k in sorted(events, key=lambda k: (k[1], k[0]))]


def fetch_filings(day):
    year, month, date = day.split("-")
    form = {"encodeURIComponent": "1", "step": "1", "step00": "0", "firstin": "ture", "off": "1", "TYPEK": "all",
            "year": str(int(year) - 1911), "month": month, "day": date}
    return filing_events(official.post_mops("mops/web/ajax_t05st02", form).decode("utf-8", "replace"), day)


def listed_symbols():
    """重大訊息的查詢結果含上櫃與興櫃公司，只保留本站收錄過的上市個股。"""
    items = months._load(f"{DOMAIN}/{DOMAIN}-info.json")["items"]
    return {i["sym"] for i in items}


def _filing_days(month):
    """meta.filing_days：該月已完整查詢過重大訊息的日期。"""
    try:
        return set(months._load(writer.month_path(DOMAIN, "corporate", month))["meta"].get("filing_days") or [])
    except (OSError, ValueError, KeyError):
        return set()


def write_filings(now, fetch=fetch_filings):
    """補上昨天以前尚未查詢的日期，新的優先；當天的訊息還沒發布完，隔天再查。"""
    listed, day, pending = listed_symbols(), now.date() - dt.timedelta(days=1), []
    saved = {}
    while day.isoformat() >= START and len(pending) < FILING_DAYS_PER_RUN:
        text = day.isoformat()
        if text not in saved.setdefault(text[:7], _filing_days(text[:7])):
            pending.append(text)
        day -= dt.timedelta(days=1)
    by_month, errors = {}, []
    for text in pending:
        try:
            by_month.setdefault(text[:7], {})[text] = [e for e in fetch(text) if e["symbol"] in listed]
        except (OSError, ValueError) as e:
            errors.append(f"{text} 重大訊息：{type(e).__name__}: {e}")
            break  # 多半是查詢過於頻繁而被拒絕，下次再補
        time.sleep(PAUSE)
    for month, days in sorted(by_month.items()):
        old = list(months._month_rows("corporate", month, DOMAIN).values())
        rows = [e for events in days.values() for e in events]
        merged = {(e["event_date"], e["symbol"], e["event_type"], e["ref"]): e for e in old + rows}
        if not merged:
            continue
        result = writer.write_month_file(
            DOMAIN, "corporate", [merged[k] for k in sorted(merged)], source=EVENT_SOURCE, month=month,
            as_of=max(k[0] for k in merged), merge=lambda _old, new: new,
            extra_meta={"market": "TW", "filing_days": sorted(saved[month] | set(days))})
        if result["status"] == "complete":
            print(f"✅ {DOMAIN}-corporate-{month}：{len(days)} 天、{len(rows)} 則重大訊息")
        else:
            errors.append(f"{month} 重大訊息：{result['error']}")
    return errors

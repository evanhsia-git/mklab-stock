#!/usr/bin/env python3
"""P4 美股個股的 SEC 資料：財務月份檔（季報、年報）與公司事件月份檔中的 8-K 公告。

每份季報、年報一列，依申報日歸月：新申報只會寫進當月檔，舊月份不再變動。
8-K 公告依申報日歸月。連線由每日的 SEC 抓取流程負責，這裡只整理與寫入。
欄位定義見 data/schema/v2.2-domain-separation.schema.json。
"""
import datetime as dt
import glob
import json
import os
from collections import defaultdict

import market_months
import v2_2_shared_writer as writer

START = "2025-07-14"  # 使用者決定的保存起始日，更早的申報不回補
SOURCE = "SEC EDGAR companyfacts"
EVENT_SOURCE = "Yahoo Finance（股利、分割）、SEC EDGAR（8-K 公告）"
ANNUAL_FORMS = ("10-K", "20-F", "40-F")
QUARTER_DAYS = (75, 120)  # 12～16 週的財季
ANNUAL_DAYS = (300, 400)  # 52／53 週的財年
MIN_PLAUSIBLE_SHARES = 10_000  # 低於此數是申報單位錯誤

# 欄位 → us-gaap 概念，依優先順序取第一個有值的
INCOME = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                # 含稅營收（零售、運輸）、扣除利息支出後的淨收益（銀行）、公用事業營收
                "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
                "RegulatedAndUnregulatedOperatingRevenue"),
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "pretax_income": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
    "tax": ("IncomeTaxExpenseBenefit",),
    "interest_expense": ("InterestExpense",),
    "net_income": ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"),
    "eps_basic": ("EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"),
    "eps_diluted": ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"),
    "shares_basic": ("WeightedAverageNumberOfSharesOutstandingBasic",),
}
BALANCE = {
    "total_assets": ("Assets",),
    "current_assets": ("AssetsCurrent",),
    "total_liabilities": ("Liabilities",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "equity": ("StockholdersEquity",),
    "shares_outstanding": ("CommonStockSharesOutstanding",),
    "retained_earnings": ("RetainedEarningsAccumulatedDeficit",),
    "inventory": ("InventoryNet",),
    "receivables": ("AccountsReceivableNetCurrent",),
    "payables": ("AccountsPayableCurrent",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
    "net_ppe": ("PropertyPlantAndEquipmentNet",),
    "long_term_debt": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"),
    "current_debt": ("DebtCurrent",),
    "goodwill": ("Goodwill",),
}
CASH_FLOW = {
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "depreciation": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization"),
    "dividends_paid": ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends"),
    "stock_issued": ("ProceedsFromIssuanceOfCommonStock",),
}
SHARE_FIELDS = ("shares_basic", "shares_outstanding")
# 只申報「含非控制權益」總額的公司（例如 V、PG、UNH），扣除非控制權益後才是股東權益
TOTAL_EQUITY = ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",)
MINORITY = ("MinorityInterest",)
CONCEPTS = tuple(dict.fromkeys(c for names in (*INCOME.values(), *BALANCE.values(), *CASH_FLOW.values(),
                                               TOTAL_EQUITY, MINORITY) for c in names))


def _days(fact):
    return (dt.date.fromisoformat(fact["end"]) - dt.date.fromisoformat(fact["start"])).days


def _by_filing(companyfacts, start, today):
    """{申報編號: {概念: [(單位, 事實)]}}，只留 start 之後申報的季報與年報。"""
    filings = defaultdict(lambda: defaultdict(list))
    for concept, node in ((companyfacts.get("facts") or {}).get("us-gaap") or {}).items():
        for unit, facts in (node.get("units") or {}).items():
            for f in facts:
                form = str(f.get("form") or "").removesuffix("/A")
                if (form == "10-Q" or form in ANNUAL_FORMS) and start <= str(f.get("filed") or "") <= today \
                        and f.get("accn") and f.get("end") and f.get("val") is not None:
                    filings[f["accn"]][concept].append((unit, f))
    return filings


def _period_end(concepts, days):
    """財報期末日：以淨利的期間為準；資產負債表另有會計準則採用日等較晚的日期，不可直接取最大值。"""
    for concept in INCOME["net_income"]:
        ends = [f["end"] for _, f in concepts.get(concept, ()) if f.get("start") and days[0] <= _days(f) <= days[1]]
        if ends:
            return max(ends)
    return None


def _currency(concepts, end):
    """申報幣別。同時附美元換算的外國公司，以總資產中出現次數最多的單位為準。"""
    units = [u for u, _ in concepts.get("Assets", ())] or [
        u for c in INCOME["net_income"] for u, _ in concepts.get(c, ())]
    return max(sorted(set(units)), key=units.count) if units else None


def _pick(concepts, names, unit, end, choose):
    """依優先順序取第一個在期末日 end 有值的概念。"""
    for name in names:
        found = [f for u, f in concepts.get(name, ()) if u == unit and f["end"] == end]
        fact = choose(found) if found else None
        if fact:
            return fact["val"]
    return None


def filing_rows(symbol, companyfacts, start=START, today=None):
    """一家公司 start 之後申報的季報與年報，每份一列；沒有淨利的申報（例如只補附件的更正）略過。"""
    today = today or dt.datetime.now(market_months.TAIPEI).date().isoformat()
    rows = {}
    for concepts in _by_filing(companyfacts, start, today).values():
        first = next(iter(concepts.values()))[0][1]
        form, filed = first["form"], first["filed"]
        annual = form.removesuffix("/A") in ANNUAL_FORMS
        days = ANNUAL_DAYS if annual else QUARTER_DAYS
        end = _period_end(concepts, days)
        if end is None:
            continue
        currency = _currency(concepts, end)

        def in_period(facts):
            fits = [f for f in facts if f.get("start") and days[0] <= _days(f) <= days[1]]
            return fits[-1] if fits else None

        def year_to_date(facts):
            fits = [f for f in facts if f.get("start") and _days(f) <= ANNUAL_DAYS[1]]
            return max(fits, key=_days) if fits else None

        def instant(facts):
            return facts[-1]

        row = {"symbol": symbol, "report_date": end, "form": form, "filed": filed,
               "fiscal_year": first.get("fy"), "fiscal_period": first.get("fp"), "currency": currency}
        for group, choose in ((INCOME, in_period), (BALANCE, instant),
                              (CASH_FLOW, in_period if annual else year_to_date)):
            for field, names in group.items():
                unit = ("shares" if field in SHARE_FIELDS else
                        f"{currency}/shares" if field.startswith("eps_") else currency)
                row[field] = _pick(concepts, names, unit, end, choose)
        if row["equity"] is None:
            total = _pick(concepts, TOTAL_EQUITY, currency, end, instant)
            if total is not None:
                row["equity"] = total - (_pick(concepts, MINORITY, currency, end, instant) or 0)
        for field in SHARE_FIELDS:
            if row[field] is not None and abs(row[field]) < MIN_PLAUSIBLE_SHARES:
                row[field] = None
        income, equity = row["net_income"], row["equity"]
        row["roe"] = round(income / equity * 100, 2) if annual and income is not None and (equity or 0) > 0 else None
        key = (end, form)
        if key not in rows or filed >= rows[key]["filed"]:
            rows[key] = row
    return sorted(rows.values(), key=lambda r: r["filed"])


def collect(rows, symbol, companyfacts):
    """每日流程用：把一家公司的申報加入 rows；解析失敗只警告，不影響該公司的其他資料。"""
    try:
        rows += filing_rows(symbol, companyfacts)
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        print(f"::warning::{symbol} 財務申報解析失敗：{type(e).__name__}: {e}")


def announcement_rows(symbol, columns, start):
    """SEC submissions 的一頁申報清單（各欄為等長陣列）→ start 之後的 8-K 公告。"""
    return [{"symbol": symbol, "event_date": filed, "event_type": "filing", "ref": accn, "value": None,
             "detail": items or None}
            for form, filed, accn, items in zip(columns["form"], columns["filingDate"],
                                                columns["accessionNumber"], columns["items"], strict=True)
            if form in ("8-K", "8-K/A") and filed >= start]


def announcement_starts(today=None):
    """回傳 起始日(代號)：已有較早公告的個股只檢查上個月以後；其餘（首次執行、新加入）從 START 起。"""
    today = today or dt.datetime.now(market_months.TAIPEI).date().isoformat()
    recent = f"{market_months.previous_month(today[:7])}-01"
    known = set()
    for path in glob.glob(os.path.join(writer.OUT, writer.month_path("us-stock", "corporate", "????-??"))):
        if os.path.basename(path)[-12:-5] < recent[:7]:
            rows = _existing("corporate", os.path.basename(path)[-12:-5], ("symbol", "event_type", "ref")).values()
            known |= {r["symbol"] for r in rows if r["event_type"] == "filing"}
    return lambda symbol: recent if symbol in known else START


def collect_announcements(rows, symbol, cik, fetch, start):
    """每日流程用：把一家公司的 8-K 公告加入 rows；失敗只警告，下次執行會再抓。

    fetch(檔名) 回傳 SEC submissions 的 JSON。申報量大的公司，較早的清單分在其他頁。
    """
    try:
        filings = fetch(f"CIK{cik:010d}.json")["filings"]
        found = announcement_rows(symbol, filings["recent"], start)
        for page in filings.get("files") or []:
            if page["filingTo"] >= start:
                found += announcement_rows(symbol, fetch(page["name"]), start)
        rows += found
    except Exception as e:  # noqa: BLE001  單一公司失敗不可中斷整批
        print(f"::warning::{symbol} 8-K 公告抓取失敗：{type(e).__name__}: {str(e)[:60]}")


def write_announcements(rows):
    """每日流程用：寫入失敗只警告。"""
    try:
        written, errors = write_months("corporate", rows, EVENT_SOURCE)
    except Exception as e:  # noqa: BLE001
        written, errors = 0, [f"{type(e).__name__}: {e}"]
    for error in errors:
        print(f"::warning::美股 8-K 公告寫入失敗，下次執行再補：{error}")
    print(f"[us-stock-corporate] {len(rows)} 筆 8-K 公告，新增或更新 {written} 筆")
    return written


def _existing(category, month, key_fields, domain="us-stock"):
    path = os.path.join(writer.OUT, writer.month_path(domain, category, month))
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        rule = writer.SCHEMA_REGISTRY[(domain, category)]
        rows = [dict(zip(doc["columns"], values)) for values in doc[rule["data_key"]]]
        return {tuple(r[k] for k in key_fields): r for r in rows}
    except (OSError, ValueError, KeyError, TypeError):
        return {}  # 沒有檔案，或內容損壞；損壞的檔案由 Shared Writer 拒絕覆蓋


def write_months(category, rows, source, domain="us-stock", market="US"):
    """依 date_field 分月寫入；內容沒有變動的月份不重寫。回傳 (寫入列數, 錯誤清單)。

    來源偶爾只回傳部分內容，因此新值為 null 時保留檔案裡的既有值。
    """
    rule = writer.SCHEMA_REGISTRY[(domain, category)]
    by_month = defaultdict(list)
    for row in rows:
        by_month[row[rule["date_field"]][:7]].append(row)
    written, errors = 0, []
    for month, items in sorted(by_month.items()):
        old = _existing(category, month, rule["key_fields"], domain)
        changed = []
        for row in items:
            before = old.get(tuple(row[k] for k in rule["key_fields"])) or {}
            row = {k: before.get(k) if row.get(k) is None else row[k] for k in rule["columns"]}
            if row != {k: before.get(k) for k in rule["columns"]}:
                changed.append(row)
        if not changed:
            continue
        latest = max(r[rule["date_field"]] for r in [*items, *old.values()])
        result = writer.write_month_file(domain, category, changed, source=source, month=month,
                                         as_of=latest, extra_meta={"market": market})
        if result["status"] == "complete":
            written += len(changed)
            print(f"✅ {domain}-{category}-{month}：新增或更新 {len(changed)} 列，共 {result['record_count']} 列")
        else:
            errors.append(f"{month}：{result['error']}")
    return written, errors


def write_financials(rows):
    """每日流程用：寫入失敗只警告，不可影響同一批的其他美股資料。

    回傳新增或更新的列數；有月份寫入失敗則回傳 None。
    """
    try:
        written, errors = write_months("financial", rows, SOURCE)
    except Exception as e:  # noqa: BLE001
        written, errors = 0, [f"{type(e).__name__}: {e}"]
    for error in errors:
        print(f"::warning::美股財務月份檔寫入失敗，下次執行再補：{error}")
    print(f"[us-stock-financial] {len(rows)} 份申報，新增或更新 {written} 列")
    return None if errors else written

#!/usr/bin/env python3
"""
data_rules.py — 資料品質共用規則（2026-11-13 修正計畫）

目的：把「單位換算」「欄位合理性」「跨欄位一致性」集中在一處，
fetch_data.py / fetch_us_data.py / sanitize_snapshot.py / qa_gate.py 共用，
避免各自寫一份而分岔（本專案已多次因此出事故）。

零依賴、純 Python，可直接 import，也可被 tests/ 直接測。

對應事故：
  1. 股本永遠為 0：TWSE_BALANCE 指向的 t187ap05_L 其實是「月營收」，
     沒有「普通股股本」欄位 → 改用 t187ap07_L_* 資產負債表；股本單位為「仟元」。
  2. 美股 ytd_return 放大 100 倍：yfinance 的 ytdReturn 已是百分比，又乘 100。
  3. 美股 div（殖利率）放大：yfinance dividendYield 已是百分比，又乘 100。
  4. 美股 PB 異常（BRK-B 0.0011、ABBV -113）：priceToBook 來源不可靠。
  5. EPS 為負卻仍有 PE（例：1225 福懋油 EPS -1.3、PE 120）。
  6. TWSE 日期落後 TPEX 一個交易日仍被當成正常。
"""
import datetime as dt
import json
import math
import os
import re
from urllib.parse import urlparse
from collections import Counter
from typing import Any, Dict, List, Optional

# data/stocks.json 的單檔上限（KB）。稽核與測試共用；管理中心網頁的數字由測試核對一致。
# 2026-12-24 使用者同意由 1,330 KB 暫時調高到 1,450 KB，到新架構取代 stocks.json 為止。
STOCKS_JSON_LIMIT_KB = 1450


def verified_delisted_symbols(registry_doc, market):
    """只接受具 SEC 官方文件、有效日期與 CIK 的退市登錄；無效登錄 fail-closed。"""
    if not isinstance(registry_doc, dict) or registry_doc.get("schema_version") != "1.0.0":
        return set()
    securities = registry_doc.get("securities")
    if not isinstance(securities, dict):
        return set()
    out = set()
    for sym, row in securities.items():
        if not isinstance(sym, str) or not sym.strip() or not isinstance(row, dict):
            continue
        if (row.get("market") or registry_doc.get("market")) != market:
            continue
        if row.get("status") != "delisted":
            continue
        cik = str(row.get("cik") or "")
        if len(cik) != 10 or not cik.isdigit():
            continue
        try:
            dt.date.fromisoformat(str(row.get("delisting_date") or ""))
            source = urlparse(str(row.get("source_url") or ""))
        except (TypeError, ValueError):
            continue
        if (source.scheme != "https" or source.hostname != "www.sec.gov"
                or not source.path.startswith("/Archives/edgar/data/")
                or not row.get("filing_form") or not row.get("source_note")):
            continue
        out.add(sym.strip().upper())
    return out


def filter_delisted_symbols(symbols, registry_doc, market):
    """從目前候選代號中排除已由官方登錄核實退市者；保留輸入順序。"""
    excluded = verified_delisted_symbols(registry_doc, market)
    return [str(sym).strip().upper() for sym in symbols
            if str(sym).strip().upper() not in excluded]


UNVERIFIED_CARRY_DAYS = 30


def keep_unverified_etf(prev_row, trade_date, delisted):
    """官方 ETF 清單尚未收錄（unverified）的 ETF，當日無成交時是否沿用前次紀錄。

    實例：00986B 連兩日無成交，因不在清單而整檔從快照消失。
    已登錄下市，或超過 UNVERIFIED_CARRY_DAYS 天沒有行情者不沿用。"""
    if prev_row.get("security_type") != "unverified" or prev_row.get("sym") in delisted:
        return False
    try:
        age = dt.date.fromisoformat(str(trade_date)[:10]) - dt.date.fromisoformat(str(prev_row.get("price_asof"))[:10])
    except ValueError:
        return False
    return age.days <= UNVERIFIED_CARRY_DAYS


# ---------- 新上市商品成熟度共用契約 ----------
NEW_LISTED_GRACE_DAYS = 5
NEW_LISTED_WINDOW_DAYS = 60


def classify_new_listing_market_data(listing_date, price, price_asof, today,
                                     source_close=None, trading_status=None):
    """共用新上市商品行情成熟度；回傳 PRE_LISTING/NEW_LISTED_NO_PRICE/
    DATA_FETCH_ERROR/NEEDS_REVIEW/PRICE_AVAILABLE/SUSPENDED。

    DATA_FETCH_ERROR 必須同時具備掛牌 6-60 日、平台無有效行情、官方快照有有限正數收盤價。
    證據不足一律 NEEDS_REVIEW；純函式，不讀檔、不寫檔、不補造資料。
    """
    if not listing_date:
        return ("PRICE_AVAILABLE" if price not in (None, 0) and price_asof
                else "NEEDS_REVIEW")
    try:
        listed = (listing_date if isinstance(listing_date, dt.date)
                  else dt.date.fromisoformat(str(listing_date)[:10]))
    except (TypeError, ValueError):
        return "NEEDS_REVIEW"
    if listed > today:
        return "PRE_LISTING"
    if trading_status == "suspended":
        return "SUSPENDED"
    if price in (None, 0) or not price_asof:
        age = (today - listed).days
        if age <= NEW_LISTED_GRACE_DAYS:
            return "NEW_LISTED_NO_PRICE"
        if age <= NEW_LISTED_WINDOW_DAYS:
            valid_close = (isinstance(source_close, (int, float))
                           and not isinstance(source_close, bool)
                           and math.isfinite(source_close) and source_close > 0)
            return "DATA_FETCH_ERROR" if valid_close else "NEEDS_REVIEW"
        return "NEEDS_REVIEW"
    return "PRICE_AVAILABLE"


# ---------- 單位 ----------
# 資產負債表「股本」單位為新台幣「仟元」（台積電 259,303,804 仟元 = 2,593 億元）
BALANCE_CAPITAL_UNIT_TWD = 1000


def recompute_meta(doc):
    """meta.count / meta.sources / meta.price_asof_counts 一律由實際陣列重算（不沿用舊值）。

    Phase 10.2：由 fetch_data.py:195 與 sanitize_snapshot.py:154 的兩份重複實作統一而來。
    鍵正規化：None → 'null'（與 JSON 序列化語意一致；qa_gate 驗證端同規則，2026-11-24 #313）。
    純函式：不讀檔、不寫檔；回傳 doc 本身。
    """
    stocks = doc.get("stocks", []) or []
    meta = doc.setdefault("meta", {})
    src, pa = {}, {}
    for s in stocks:
        k_src = "null" if s.get("source") is None else s.get("source")
        k_pa = "null" if s.get("price_asof") is None else s.get("price_asof")
        src[k_src] = src.get(k_src, 0) + 1
        pa[k_pa] = pa.get(k_pa, 0) + 1
    meta["count"] = len(stocks)
    meta["sources"] = src
    meta["price_asof_counts"] = pa
    return doc
# 台股面值 10 元
PAR_VALUE_TWD = 10

# 資產負債表端點（上市）。依 data/raw/twse-openapi-full.md 的欄位說明，
# 「股本」欄位存在於以下各業別。金融業（basi/fh/ins/mim）與一般業/證券業皆需涵蓋。
TWSE_BALANCE_ENDPOINTS = [
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci",
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_basi",
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_bd",
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_fh",
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ins",
    "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_mim",
]
BALANCE_CAPITAL_KEY = "股本"

# 上市公司基本資料（t187ap03_L）：涵蓋全部上市約 1,099 家，「實收資本額」單位為新台幣元。
# 這是股本最完整的來源；t187ap07_L_* 資產負債表只含「該期別已申報」者（2026-11-13 實測
# 752/1,099，台積電 2330、富邦金 2881 都不在內）→ 以本端點為主、資產負債表為備援。
# 實測值：2330 = 259,323,700,670 元（2,593 億元）。
TWSE_COMPANY_INFO_ENDPOINT = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
COMPANY_CAPITAL_KEY = "實收資本額"
# 已發行普通股數（股）：市值的正確輸入。同一份 t187ap03_L 就有，不必由股本推。
COMPANY_SHARES_KEY = "已發行普通股數或TDR原股發行股數"
COMPANY_CAPITAL_UNIT_TWD = 1  # 已是新台幣元，不做仟元換算

# ---------- 合理範圍 ----------
PE_MAX = 1000.0          # 超過視為異常（與前端「-」顯示一致）
PB_RANGE = (0.05, 200.0)  # 淨值比合理區間
US_DIV_MAX_PCT = 30.0     # 美股殖利率超過 30% 幾乎只可能是資料錯誤
US_YTD_RANGE_PCT = (-100.0, 500.0)
PE_EPS_TOLERANCE = 0.25   # PE 與 價/EPS 相差超過 25% 視為不一致（PE 與 EPS 期間基準可能不同）
# 2026-12-05 門檻常數化（A＋ 定點小修）：TWSE 較 TPEX 落後 <=1 個交易日屬預期
# （STOCK_DAY_ALL 只發 T-1 → WARNING TWSE_T_MINUS_1）；>1 → ERROR TWSE_STALE。
# 語義登記見 skills/data/scope_rules.py「新鮮度門檻登記表」。
TWSE_T_MINUS_1_GAP_DAYS = 1


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not (isinstance(v, float) and math.isnan(v)) and not math.isinf(v)


def _num_or_none(v: Any) -> Optional[float]:
    return float(v) if _is_num(v) else None


# ---------- 台股 ----------
def balance_capital_to_twd(raw: Any) -> Optional[float]:
    """資產負債表「股本」(仟元) → 新台幣元。無效值回傳 None。"""
    v = _num_or_none(raw)
    if v is None or v <= 0:
        return None
    return v * BALANCE_CAPITAL_UNIT_TWD


def company_capital_to_twd(raw: Any) -> Optional[float]:
    """上市公司基本資料「實收資本額」→ 新台幣元。單位已是元，不做換算；無效值回傳 None。"""
    v = _num_or_none(raw)
    if v is None or v <= 0:
        return None
    return v * COMPANY_CAPITAL_UNIT_TWD


def capital_unit_plausible(capitals_twd: List[float]) -> bool:
    """單位保險絲：換算後的股數中位數必須落在台股合理範圍（1 千萬～500 億股）。
    若 TWSE 實際單位不是仟元，換算後數值會落在範圍外，寧可整批不寫入也不要寫錯市值。"""
    shares = sorted(c / PAR_VALUE_TWD for c in capitals_twd if _is_num(c) and c > 0)
    if len(shares) < 50:
        return False
    med = shares[len(shares) // 2]
    return 1e7 <= med <= 5e10


def is_foreign_currency_etf(sym: Any) -> bool:
    """外幣計價的 ETF 級別（代號第 6 碼為 K、M、S、C）：價格是美元或人民幣，不可直接當成台幣市值。"""
    text = str(sym or "")
    return len(text) == 6 and text.startswith("00") and text[-1] in "KMSC"


def market_cap_from_shares(price: Any, shares: Any) -> Optional[float]:
    """市值 = 收盤 × 已發行普通股數。任一無效回傳 None（不補 0）。

    2026-11-13：改以此為主要算法。舊的 market_cap_from_capital 假設面額固定 10 元，
    但台股面額有 0.5／1／2.5／5 元，甚至有「無面額」公司（實測 32 檔不符、13 檔誤差 >20%，
    最嚴重 6919 康霈* 差 20 倍）→ 直接用官方「已發行普通股數」，不對面額做任何假設。
    """
    p, s = _num_or_none(price), _num_or_none(shares)
    if p is None or s is None or p <= 0 or s <= 0:
        return None
    return round(p * s)


def market_cap_from_capital(price: Any, capital_twd: Any) -> Optional[float]:
    """（備援）市值 = 收盤 × 股數；股數 = 股本(元) ÷ 面值 10。任一無效回傳 None（不補 0）。

    只在拿不到「已發行普通股數」時使用。面額非 10 元或無面額的公司會算錯，
    優先使用 market_cap_from_shares。"""
    p, c = _num_or_none(price), _num_or_none(capital_twd)
    if p is None or c is None or p <= 0 or c <= 0:
        return None
    return round(p * (c / PAR_VALUE_TWD))


def sanitize_pe(pe: Any, eps: Any) -> Optional[float]:
    """EPS ≤ 0 時本益比無意義 → None；PE 超出範圍 → None。"""
    p = _num_or_none(pe)
    e = _num_or_none(eps)
    if p is None:
        return None
    if e is not None and e <= 0:
        return None
    if p <= 0 or p > PE_MAX:
        return None
    return p


def pe_eps_mismatch(pe: Any, price: Any, eps: Any, tol: float = PE_EPS_TOLERANCE) -> bool:
    """PE 與 價/EPS 是否明顯不一致（只在兩邊都有效時判斷）。"""
    p, pr, e = _num_or_none(pe), _num_or_none(price), _num_or_none(eps)
    if p is None or pr is None or e is None or e <= 0 or p <= 0:
        return False
    implied = pr / e
    return abs(implied - p) / p > tol


# ---------- 美股 ----------
def us_dividend_yield_pct(info: Dict[str, Any]) -> Optional[float]:
    """殖利率（百分比）。優先 dividendRate ÷ 價格（單位明確）；
    退回 dividendYield（yfinance 新版為百分比值，不再乘 100）。超範圍 → None。"""
    price = _num_or_none(info.get("currentPrice") or info.get("regularMarketPrice"))
    rate = _num_or_none(info.get("dividendRate"))
    if rate is not None and price and price > 0:
        y = rate / price * 100
    else:
        y = _num_or_none(info.get("dividendYield"))
    if y is None or y < 0 or y > US_DIV_MAX_PCT:
        return None
    return round(y, 2)


def us_ytd_pct(raw: Any) -> Optional[float]:
    """yfinance ytdReturn 已是百分比（11.7 = 11.7%），不再乘 100。"""
    v = _num_or_none(raw)
    if v is None or not (US_YTD_RANGE_PCT[0] <= v <= US_YTD_RANGE_PCT[1]):
        return None
    return round(v, 2)


def us_expense_ratio_pct(info: Dict[str, Any]) -> Optional[float]:
    """ETF 費用率（百分比）。

    2026-11-13：舊版只讀 `annualReportExpenseRatio`，實測 30/30 檔都回 None → 全部顯示空。
    改用 `netExpenseRatio`（實測 VOO 0.03、SPY 0.0945、QQQ 0.18，**單位已是百分比**）。
    退回 `annualReportExpenseRatio` 時，該欄位歷史上為小數（0.0003）→ 明顯小於 0.01 才 ×100。
    超過 5% 幾乎必為單位錯誤 → None（不猜）。
    """
    v = _num_or_none(info.get("netExpenseRatio"))
    if v is not None and 0 < v <= 5:
        return round(v, 3)
    v2 = _num_or_none(info.get("annualReportExpenseRatio"))
    if v2 is not None and v2 > 0:
        pct = v2 * 100 if v2 < 0.01 else v2
        if 0 < pct <= 5:
            return round(pct, 3)
    return None


def price_eps_consistent_pe(price: Any, eps: Any) -> Optional[float]:
    """本益比＝收盤 ÷ EPS（與本站顯示的 EPS 同一口徑，可自我驗證）。

    2026-11-13：舊版 `pe` 來自 TWSE BWIBBU，`eps` 來自 MOPS 累計年化，兩者期間基準不同
    → 251 檔「價/EPS 與 pe 差 >25%」，同一列兩個數字互相矛盾。
    改為統一口徑：`pe = 收盤 ÷ EPS`（EPS ≤ 0 或任一無效 → None，不補值）。
    """
    p, e = _num_or_none(price), _num_or_none(eps)
    if p is None or e is None or p <= 0 or e <= 0:
        return None
    pe = p / e
    # 與 sanitize_pe 同一條上限規則：極端 PE（>1000，通常來自極小 EPS）視為無意義 → None，
    # 在寫入時就判定，不要等到 sanitize 事後補刀（否則沒跑 sanitize 就會留下極端值）。
    if pe > PE_MAX:
        return None
    return round(pe, 2)


# TWSE 的 PEratio 定義為「收盤價 ÷ 最近四季每股盈餘（TTM）」，因此可由兩者精確還原官方用過的 EPS。
EPS_SRC_OFFICIAL = "TWSE_OFFICIAL"
EPS_SRC_YFINANCE = "yfinance"
EPS_SRC_PE_IMPLIED = "TWSE_PE_IMPLIED"  # 由官方 PE 反推（金融保險類無官方損益表時的來源）


def eps_from_official_pe(price: Any, pe_official: Any) -> Optional[float]:
    """由交易所公告 PE 反推 TTM EPS＝收盤 ÷ 官方PE。

    只用於「免費官方管道拿不到損益表」的金融保險類（金控／銀行／保險）。
    這不是估算：TWSE 的 PE 定義就是「收盤 ÷ 最近四季 EPS」，反推即還原該官方數字。
    還原後 `pe = 收盤 ÷ eps` 會回到官方 PE，同一列的兩個數字不再互相矛盾。
    """
    p, pe = _num_or_none(price), _num_or_none(pe_official)
    if p is None or pe is None or p <= 0 or pe <= 0:
        return None
    return round(p / pe, 2)


def apply_pe_from_eps(rec: Dict[str, Any]) -> None:
    """就地依 pe = 收盤 ÷ EPS 重算 pe / pe_src；沒有 EPS 才退回交易所公告值。冪等。"""
    pe_calc = price_eps_consistent_pe(rec.get("price"), rec.get("eps"))
    if pe_calc is not None:
        rec["pe"], rec["pe_src"] = pe_calc, "computed"
        return
    # 2026-11-23：EPS≤0（虧損／無 EPS）時官方公告 PE 無意義——11-20 official-fundamentals 班
    # 實測 26 檔「EPS≤0 卻有 PE」NEG_EPS_PE BLOCK，源頭正是此退回分支。虧損一律 pe=None。
    _e = _num_or_none(rec.get("eps"))
    if _e is not None and _e <= 0:
        rec["pe"], rec["pe_src"] = None, None
        return
    off = rec.get("pe_official")
    if _is_num(off):
        rec["pe"], rec["pe_src"] = off, "official"
    else:
        rec["pe"], rec["pe_src"] = None, None


def us_price_to_book(info: Dict[str, Any]) -> Optional[float]:
    """優先 price / bookValue（每股淨值，單位明確）；退回 priceToBook；超範圍 → None。

    以外幣編製財報的公司（例如台積電 ADR）每股淨值是外幣，不能和美元股價相除 → None。
    """
    reported, quoted = info.get("financialCurrency"), info.get("currency")
    if reported and quoted and reported != quoted:
        return None
    price = _num_or_none(info.get("currentPrice") or info.get("regularMarketPrice"))
    bv = _num_or_none(info.get("bookValue"))
    if price and bv and bv > 0:
        pb = price / bv
    else:
        pb = _num_or_none(info.get("priceToBook"))
    if pb is None or not (PB_RANGE[0] <= pb <= PB_RANGE[1]):
        return None
    return round(pb, 4)


# ---------- 估值輸入（DCF 用，2026-11-17） ----------
def _musd(v):
    x = _num_or_none(v)
    return round(x / 1e6, 2) if x is not None else None


def us_valuation_inputs(info: Dict[str, Any], df_cashflow=None, df_balance_sheet=None,
                        df_quarterly_cashflow=None, df_quarterly_balance_sheet=None) -> Dict[str, Optional[float]]:
    """DCF 所需的美股欄位，單位為「百萬」（USD 百萬、百萬股）。缺值一律 null，不補 0。

    資料來源優先序：
    1. Ticker.info：freeCashflow, totalCash, totalDebt, sharesOutstanding
    2. yfinance cashflow DataFrame：Free Cash Flow，或 OCF - CapEx 代理值
    3. yfinance balance_sheet DataFrame：Cash And Cash Equivalents，Total Debt
       （絕不使用 Total Liabilities 作為有息負債）
    4. 若仍無法取得，一律保留 null，不補 0、不估算（不可自行從其他來源推測）

    fcf_musd：自由現金流（yfinance freeCashflow / OCF - CapEx 代理值，TTM）
    cash_musd / debt_musd：現金與約當現金、總負債（含租賃，yfinance totalDebt）
    shares_mln：已發行股數（sharesOutstanding）

    重要：yfinance 的 info dict 鍵名可能因版本而變化，此處嘗試常見別名。
    如果提供 df_cashflow/balance_sheet，會嘗試從 DataFrame 讀取相應列。

    回傳額外欄位（會合併寫入 data/us/us-stocks.json）：
    - fcf_source: FCF 資料來源標記
    - cash_source: 現金資料來源標記
    - debt_source: 有息負債資料來源標記
    - shares_source: 股數資料來源標記
    - shares_is_estimated: 股數是否為估算值（目前預設為 False）
    """
    # FCF：優先 info['freeCashflow'] / 'freeCashFlow']
    fcf = None
    fcf_source = None
    if info.get("freeCashflow") is not None:
        fcf = float(info["freeCashflow"])
        fcf_source = "yfinance_info_freeCashflow"
    elif info.get("freeCashFlow") is not None:
        fcf = float(info["freeCashFlow"])
        fcf_source = "yfinance_info_freeCashFlow"

    # 備援：從 cashflow DataFrame 讀取 Free Cash Flow 或 OCF - CapEx
    if df_cashflow is not None and fcf is None:
        try:
            if len(df_cashflow.columns) > 0:
                latest_col = df_cashflow.columns[0]
                row_data = df_cashflow[latest_col]
                if "Free Cash Flow" in row_data.index:
                    fcf = float(row_data["Free Cash Flow"])
                    fcf_source = "yfinance_cashflow_FCF"
                elif "Operating Cash Flow" in row_data.index and "Capital Expenditure" in row_data.index:
                    ocf = float(row_data["Operating Cash Flow"])
                    capex = row_data["Capital Expenditure"]
                    capex_val = abs(capex) if capex < 0 else capex
                    fcf = round(ocf + capex_val, 2)
                    fcf_source = "yfinance_cashflow_OCF_Minus_CapEx"
        except Exception:
            pass

    # Cash：totalCash 或 cashAndCashEquivalents (info) -> balance_sheet DataFrame 回退
    cash = None
    cash_source = None
    if info.get("totalCash") is not None:
        cash = float(info["totalCash"])
        cash_source = "yfinance_info_totalCash"
    elif info.get("cashAndCashEquivalents") is not None:
        cash = float(info["cashAndCashEquivalents"])
        cash_source = "yfinance_info_cashAndCashEquivalents"
    elif df_balance_sheet is not None:
        try:
            latest_col = df_balance_sheet.columns[0]
            row_data = df_balance_sheet[latest_col]
            for key in ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]:
                if key in row_data.index:
                    cash = float(row_data[key])
                    cash_source = f"yfinance_balance_sheet_{key}"
                    break
        except Exception:
            pass

    # Debt：totalDebt (info) -> balance_sheet DataFrame 回退；絕不使用 totalLiab 作為有息負債
    debt = None
    debt_source = None
    if info.get("totalDebt") is not None:
        debt = float(info["totalDebt"])
        debt_source = "yfinance_info_totalDebt"
    elif df_balance_sheet is not None:
        try:
            latest_col = df_balance_sheet.columns[0]
            row_data = df_balance_sheet[latest_col]
            if "Total Debt" in row_data.index:
                debt = float(row_data["Total Debt"])
                debt_source = "yfinance_balance_sheet_Total Debt"
        except Exception:
            pass

    # Shares：sharesOutstanding
    shares = _num_or_none(info.get("sharesOutstanding"))
    shares_mln = round(shares / 1e6, 4) if shares is not None and shares > 0 else None
    shares_source = "yfinance_info_sharesOutstanding"
    shares_is_estimated = False  # Yahoo Finance sharesOutstanding（非公式估算）；官方財報未驗證

    return {
        "fcf_musd": _musd(fcf),
        "cash_musd": _musd(cash),
        "debt_musd": _musd(debt),
        "shares_mln": shares_mln,
        "fcf_source": fcf_source,
        "cash_source": cash_source,
        "debt_source": debt_source,
        "shares_source": shares_source,
        "shares_is_estimated": shares_is_estimated,
    }


# ---------- 快照修復（用於既有 JSON） ----------
# 美股快照的單位修復是「整批」層級：舊版程式把 yfinance 已是百分比的 dividendYield / ytdReturn
# 又乘了 100，所以「每一筆」都放大 100 倍（不是只有離譜的幾筆）。因此以檔案 meta 的
# units 標記做冪等修復：標記為 "pct" 的檔案不會被重複除以 100。
UNIT_MARK_KEY = "units"


def _units_fixed(doc: Dict[str, Any], field: str) -> bool:
    return (doc.get("meta") or {}).get(UNIT_MARK_KEY, {}).get(field) == "pct"


def _mark_units(doc: Dict[str, Any], field: str) -> None:
    doc.setdefault("meta", {}).setdefault(UNIT_MARK_KEY, {})[field] = "pct"


def sanitize_stock_record(s: Dict[str, Any]) -> List[str]:
    """就地修正一筆台股紀錄（確定性規則，不猜值）。"""
    notes = []
    new_pe = sanitize_pe(s.get("pe"), s.get("eps"))
    if s.get("pe") is not None and new_pe is None:
        notes.append(f"pe {s.get('pe')} → null（EPS={s.get('eps')}）")
        s["pe"] = None

    # 2026-11-15：沒有有效股價時，不得留著**舊的**市值冒充「當日市值」。
    # fetch_data 只有在取得有效收盤價時才重算市值，停牌／無成交的標的因此會帶著很久以前的
    # 市值繼續流通（實測 4 筆：00625K／00643K／00707R／1538）。市值＝股價 × 股數，
    # 沒有當日股價就不該有「當日市值」；缺值就讓它缺（前端顯示「—」）。
    if s.get("price") is None and s.get("market_cap") is not None:
        notes.append(f"market_cap {s.get('market_cap')} → null（price 為 null，舊值不可當最新市值）")
        s["market_cap"] = None

    # 2026-11-15：ETF 不適用「實收資本額」（那是公司法對股份有限公司的科目）。
    # 官方基金資料沒有這欄，舊版留下 0，前端會顯示成「真實的零元」→ 一律改 null。
    if s.get("security_type") == "etf" and s.get("capital_stock") == 0:
        notes.append("capital_stock 0 → null（ETF 無實收資本額）")
        s["capital_stock"] = None
    return notes


def sanitize_us_stocks_doc(doc: Dict[str, Any]) -> List[str]:
    """美股個股：殖利率整批 ÷100（**依數值判斷**），再逐筆檢查範圍。

    2026-11-13：不再只用 meta 標記判斷。標記存在 meta，而 `fetch_us_data.py` 每次都重寫
    整個檔案（標記消失），於是下一次 sanitize 會再除一次 100（AAPL 0.3 → 0.003）。
    改成看「整批中位數」：正常美股殖利率中位數約 0.5~3%，中位數 >10% 才是 ×100 事故。
    換算後中位數自動落回正常範圍 → 天然冪等。
    """
    notes: List[str] = []
    rows = doc.get("stocks", [])
    divs = [r["div"] for r in rows if _is_num(r.get("div")) and r["div"] > 0]
    med = sorted(divs)[len(divs) // 2] if divs else None
    if med is not None and med > 10:
        for r in rows:
            if _is_num(r.get("div")):
                r["div"] = round(r["div"] / 100, 2)
        _mark_units(doc, "div")
        notes.append(f"div 整批 ÷100（{len(rows)} 筆，中位數 {med}% 明顯是 ×100）")
    for r in rows:
        d = r.get("div")
        if _is_num(d) and not (0 <= d <= US_DIV_MAX_PCT):
            notes.append(f"{r.get('sym')} div {d} → null（超過 {US_DIV_MAX_PCT}%）")
            r["div"] = None
        pb = r.get("pb")
        if _is_num(pb) and not (PB_RANGE[0] <= pb <= PB_RANGE[1]):
            notes.append(f"{r.get('sym')} pb {pb} → null（超出 {PB_RANGE}）")
            r["pb"] = None
    return notes


def sanitize_us_etfs_doc(doc: Dict[str, Any]) -> List[str]:
    """美股 ETF：年初至今報酬整批 ÷100（若尚未標記）。"""
    notes: List[str] = []
    rows = doc.get("etfs", [])
    yts = [abs(r["ytd_return"]) for r in rows if _is_num(r.get("ytd_return"))]
    ymed = sorted(yts)[len(yts) // 2] if yts else None
    # 同 div：依數值判斷（正常年初至今報酬中位數絕對值遠小於 30%），換算後天然冪等
    if ymed is not None and ymed > 30:
        for r in rows:
            if _is_num(r.get("ytd_return")):
                r["ytd_return"] = round(r["ytd_return"] / 100, 2)
        _mark_units(doc, "ytd")
        notes.append(f"ytd_return 整批 ÷100（{len(rows)} 筆，中位數絕對值 {ymed}% 明顯是 ×100）")
    return notes


# ---------- ETF 持股快照（n 的語意） ----------
# etf-holdings.json 的 n 原本被當成「成份股總數」顯示，但 299/363 檔其實只存了
# 權重前 10 大，n 就等於陣列長度（0050 顯示 10 檔、實際 50 檔；00850 顯示 10、實際約 100）。
# 這裡不改資料來源，只把語意修正為可證實的值：
#   n_listed = 實際列出的檔數（永遠可證實）
#   n        = 可證實的「成份股總數」；無法證實時為 None（前端顯示「—」，不顯示錯的 10）
# 判定：截斷只發生在「權重前 10 大」這個切點，因此
#   - 官方直出完整清單（src 開頭為 FULL_LIST_SRCS）→ n = len(items)
#   - len(items) != 10 → 不可能是被前 10 大截斷的結果 → n = len(items)
#   - len(items) == 10 且非官方完整清單 → 無法證實 → n = None
FULL_LIST_SRCS = ("FUBON",)


def etf_holdings_n(items_len: int, src: Any) -> Optional[int]:
    """回傳可證實的成份股總數；無法證實回傳 None。"""
    if items_len is None or items_len < 0:
        return None
    # 必須「完全等於」官方完整清單來源；`FUBON+CMONEY` 是「富邦頁面取不到、退回 CMoney 前 10 大」，
    # 仍是被截斷的（用 split("+")[0] 判斷會把它誤認為完整清單）。
    head = str(src or "").strip().upper()
    if head in FULL_LIST_SRCS or items_len != 10:
        return items_len
    return None


# 持股權重合計上限（%）。超過代表來源重複列出或單位錯誤；槓桿、反向、主動式債券 ETF 含期貨曝險，可超過 100
ETF_WEIGHT_LIMITS = {"L": 220, "R": 120, "D": 130}


def etf_weight_limit(symbol: str) -> int:
    return ETF_WEIGHT_LIMITS.get(symbol[-1:], 105)


def delisted_symbols(today: str) -> set:
    """官方登錄中已於 today（含）前終止上市／上櫃的代號；讀不到登錄檔時回空集合。"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                        "data", "reference", "delisted-securities.json")
    try:
        with open(path, encoding="utf-8") as f:
            securities = json.load(f).get("securities") or {}
    except (OSError, ValueError):
        return set()
    return {sym for sym, v in securities.items()
            if isinstance(v, dict) and "" < str(v.get("delisting_date") or "") <= today}


def is_holding_outdated(entry: Any, today: str, max_days: int = 10) -> bool:
    """持股沒有基準日、沒有任何權重，或基準日距今超過 max_days 天。"""
    import datetime as _dt
    entry = entry or {}
    asof = str(entry.get("asof") or "").replace("/", "-")
    if not any(len(i) > 2 and i[2] is not None for i in entry.get("items") or []):
        return True
    try:
        return (_dt.date.fromisoformat(today) - _dt.date.fromisoformat(asof)).days > max_days
    except ValueError:
        return True


def clean_holding_items(items: Any, src: Any) -> List[List[Any]]:
    """排除已知錯誤的持股權重，其餘列原樣保留。冪等。

    - CATHAY（國泰舊官方檔）：期貨列沒有股數，權重欄放的是口數（例如 3471），不是百分比 → 權重留空並移到最後
    - FUBON+CMONEY：同一期貨以 SFCX6F 與 202611SFCX6F 重複列出 → 只留前者
    """
    rows = [list(i) for i in items or []]
    if src == "CATHAY":
        contracts = [r for r in rows if len(r) < 4 or r[3] is None]
        rows = [r for r in rows if not (len(r) < 4 or r[3] is None)]
        rows += [r[:2] + [None] + r[3:] for r in contracts]
    elif src == "FUBON+CMONEY":
        listed = {(str(r[0]), r[2]) for r in rows}
        rows = [r for r in rows if r[2] is None or not re.match(r"20\d{4}\D", str(r[0]))
                or (str(r[0])[6:], r[2]) not in listed]
    return rows


def sanitize_etf_holdings_doc(doc: Dict[str, Any]) -> List[str]:
    """排除已知錯誤的權重（見 clean_holding_items），並修正 n 語意（見 etf_holdings_n）。冪等。"""
    notes: List[str] = []
    hold = doc.get("holdings") or {}
    unknown = complete = changed = 0
    cleaned = []
    for sym, h in hold.items():
        items = clean_holding_items(h.get("items"), h.get("src"))
        if items != (h.get("items") or []):
            h["items"] = items
            cleaned.append(sym)
        # MoneyDJ 為第三方頁面，總數是否可證實由抓取程式依頁面聲明決定，這裡不得自行補成筆數。
        # 前 10 大去除重複期貨後剩 9 檔，仍不是總數：FUBON+CMONEY 的 n 已是 None 者維持 None。
        n_new = (h.get("n") if str(h.get("src") or "").upper().startswith("MONEYDJ")
                 else None if h.get("src") == "FUBON+CMONEY" and h.get("n") is None
                 else etf_holdings_n(len(items), h.get("src")))
        if h.get("n_listed") != len(items):
            h["n_listed"] = len(items)
            changed += 1
        if h.get("n") != n_new:
            h["n"] = n_new
            changed += 1
        if n_new is None:
            unknown += 1
        else:
            complete += 1
    note = ("n = 可證實的成份股總數（官方直出完整清單者）；只取得權重前 10 大、無法證實總數時為 null，"
            "前端顯示「—」而非錯誤的 10。n_listed = 本檔實際列出的成份股檔數。")
    meta = doc.setdefault("meta", {})
    if meta.get("note") != note:
        meta["note"] = note
        changed += 1
    if cleaned:
        notes.append(f"排除錯誤的持股權重（期貨口數、重複期貨）{len(cleaned)} 檔：{'、'.join(cleaned)}")
    if changed:
        notes.append(f"n 語意修正：可證實 {complete} 檔、無法證實改 null {unknown} 檔（{changed} 處變更）")
    return notes



# ---------- 每日快照寫入前品質閘門（Phase 2 Batch 1） ----------
SNAPSHOT_REQUIRED_FIELDS = ("sym", "name", "price", "open", "high", "low", "volume")


def snapshot_completeness(stocks, trade_date, prev_syms=None, source_status=None):
    """每日行情快照完整性檢查；母體異動只告警/留痕，不因合法新增或下市阻擋擷取。"""
    cats = {"上市個股": 0, "上市ETF": 0, "上櫃ETF": 0, "上櫃個股": 0}
    issues, blocked, warnings, info = [], [], [], []
    source_status = source_status or {}
    fresh = [s for s in stocks if s.get("price_asof") == trade_date]
    for s in fresh:
        key = ("上市" if s.get("source") == "TWSE" else "上櫃") + (
            "ETF" if s.get("security_type") in ("etf", "unverified") else "個股")
        if key in cats:
            cats[key] += 1
    if not fresh:
        issues.append(f"無任何 price_asof={trade_date} 的記錄（資料日期錯誤或全部沿用舊資料）")
    syms = [s.get("sym") for s in fresh]
    dups = len(syms) - len(set(syms))
    if dups:
        issues.append(f"重複代號 {dups} 筆")
    invalid = sum(1 for s in fresh if s.get("sym") is None or s.get("name") is None)
    if invalid:
        issues.append(f"無效紀錄（缺 sym/name）{invalid} 筆")
    if source_status.get("TWSE") is False:
        issues.append("TWSE 來源失敗（主源）")
    if cats["上市個股"] == 0:
        blocked.append("上市個股")
    if cats["上市ETF"] == 0:
        blocked.append("上市ETF")
    if cats["上櫃ETF"] == 0:
        warnings.append("上櫃ETF 為 0（沿用機制或來源特性，標記 PARTIAL 不阻擋）")

    # 母體差異只作為觀察證據；不推論下市/新上市，也不覆寫官方主檔。
    # 小幅異動寫入 info，大幅異動維持既有 WARNING 門檻；兩者都不直接 BLOCK。
    universe_delta = None
    if prev_syms is not None:
        previous = {str(x).strip().upper() for x in prev_syms if x is not None and str(x).strip()}
        # 母體比較必須使用完整標的集合，不可使用 fresh（fresh 僅供目標日行情完整性）。
        # TWSE/TPEX 官方資料發布日可能不同；若 TPEX 領先一天，fresh 會排除整個 TPEX，
        # 但這不代表那些 ETF 從市場母體消失。
        current = {
            str(row.get("sym")).strip().upper()
            for row in stocks
            if isinstance(row, dict) and row.get("sym") is not None
            and str(row.get("sym")).strip()
        }
        gone, added = previous - current, current - previous
        threshold = max(20, len(previous) * 0.05)
        unavailable_sources = sorted(k for k, ok_source in source_status.items() if ok_source is False)
        if gone or added:
            significant = len(gone) > threshold or len(added) > threshold
            universe_delta = {
                "previous_count": len(previous), "current_count": len(current),
                "added_count": len(added), "removed_count": len(gone),
                "added_symbols": sorted(added)[:20], "removed_symbols": sorted(gone)[:20],
                "warning_threshold": threshold, "significant": significant,
                "unavailable_sources": unavailable_sources,
                "delisting_confirmed": False,
                "note": ("來源失敗時差異不得解讀為下市；所有差異均須以官方生命週期證據核實"
                         if unavailable_sources else "代碼差異不是新上市/下市的官方證據")
            }
            summary = (f"母體異動：新增 {len(added)} 檔、減少 {len(gone)} 檔；"
                       f"新增例 {sorted(added)[:5]}、減少例 {sorted(gone)[:5]}")
            if unavailable_sources:
                summary += f"；來源失敗 {unavailable_sources}，不得判定為下市"
            if significant:
                warnings.append(summary + "（超過既有 20 檔／5% 門檻，需核對官方名單；不阻擋其他資料擷取）")
            else:
                info.append(summary + "（小幅異動，記錄供追蹤；不阻擋資料擷取）")
    ok = not blocked and not issues
    return {"ok": ok, "blocked": blocked, "warnings": warnings, "info": info,
            "universe_delta": universe_delta, "categories": cats, "issues": issues,
            "verification_status": "COMPLETE" if ok and not warnings else ("PARTIAL" if ok else "INCOMPLETE")}


def protect_existing(current_rows, previous_rows, source_ok, reason="來源資料不完整"):
    """TPEX 子集保護：來源失敗時只沿用既有同分類紀錄，並標記 stale。"""
    if source_ok:
        return {"ok": True, "carry_prev": False, "carry_rows": [], "reason": ""}
    carried = []
    for row in previous_rows or []:
        item = dict(row)
        item["quality"] = "stale"
        carried.append(item)
    return {"ok": False, "carry_prev": bool(carried), "carry_rows": carried, "reason": reason}


def pre_write_check(stocks, trade_date, prev_syms=None, source_status=None):
    """stocks.json/history 寫入前的 fail-closed 檢查；保留所有 BLOCK 與 ERROR 診斷。"""
    import traceback as _traceback
    errors, blocks, warnings, info = [], [], [], []
    completeness = None
    try:
        if not isinstance(stocks, list):
            errors.append({"code": "SNAPSHOT_CONTAINER_TYPE", "message": "stocks 必須是 list"})
        else:
            valid_rows = []
            for index, row in enumerate(stocks):
                if not isinstance(row, dict):
                    errors.append({"code": "SNAPSHOT_ROW_TYPE",
                                   "message": f"stocks[{index}] 必須是 dict"})
                    continue
                valid_rows.append(row)
                missing = [key for key in SNAPSHOT_REQUIRED_FIELDS if key not in row]
                if missing:
                    blocks.append({"code": "SNAPSHOT_REQUIRED_MISSING",
                                   "message": f"stocks[{index}] {row.get('sym', '<unknown>')} 缺少欄位：{', '.join(missing)}"})
            # 即使有非 dict row，也對其餘有效 rows 執行完整性檢查，避免遺失其他 BLOCK 診斷。
            try:
                completeness = snapshot_completeness(
                    valid_rows, trade_date, prev_syms=prev_syms, source_status=source_status)
                # 共用 API 的主來源失敗必須 fail-closed；不能只依賴 fetch_data.py 的早退。
                if (source_status or {}).get("TWSE") is False:
                    errors.append({"code": "SNAPSHOT_SOURCE_FAILED",
                                   "source": "TWSE",
                                   "message": "TWSE 主來源失敗，不允許寫入每日快照"})
                # 方案 A：只將重複代號與缺少標的識別欄位升級為 BLOCK。
                # 其他 completeness issues 維持原有診斷，不一律升級，避免改變既有政策。
                fresh_rows = [row for row in valid_rows if row.get("price_asof") == trade_date]
                identity_bad = []
                for index, row in enumerate(valid_rows):
                    for field in ("sym", "name"):
                        value = row.get(field)
                        if value is None or not str(value).strip():
                            identity_bad.append({"index": index, "field": field,
                                                 "sym": row.get("sym")})
                if identity_bad:
                    blocks.append({"code": "SNAPSHOT_IDENTITY_MISSING",
                                   "message": f"缺少或空白 sym/name：{len(identity_bad)} 處",
                                   "items": identity_bad[:20]})
                seen_symbols = set()
                duplicate_symbols = set()
                for row in fresh_rows:
                    symbol = row.get("sym")
                    if symbol is None or not str(symbol).strip():
                        continue
                    symbol = str(symbol).strip()
                    if symbol in seen_symbols:
                        duplicate_symbols.add(symbol)
                    seen_symbols.add(symbol)
                if duplicate_symbols:
                    symbols = sorted(duplicate_symbols)
                    blocks.append({"code": "SNAPSHOT_DUPLICATE_SYMBOL",
                                   "message": f"當日快照重複代號 {len(symbols)} 檔",
                                   "count": len(symbols), "symbols": symbols[:20]})
                blocks.extend({"code": "SNAPSHOT_CATEGORY_BLOCK", "message": item}
                              for item in completeness["blocked"])
                warnings.extend(completeness["warnings"])
                info.extend(completeness.get("info", []))
            except Exception as exc:
                errors.append({"code": "SNAPSHOT_COMPLETENESS_EXCEPTION",
                               "type": type(exc).__name__, "message": str(exc),
                               "traceback": _traceback.format_exc()})
    except Exception as exc:
        errors.append({"code": "PRE_WRITE_CHECK_EXCEPTION",
                       "type": type(exc).__name__, "message": str(exc),
                       "traceback": _traceback.format_exc()})
    verdict = "ERROR" if errors else ("BLOCK" if blocks else "PASS")
    return {"ok": verdict == "PASS", "verdict": verdict, "errors": errors,
            "blocks": blocks, "warnings": warnings, "info": info, "completeness": completeness}


def run_if_pre_write_passed(precheck, writer):
    """僅在明確 PASS 且無任何 BLOCK/ERROR 診斷時執行寫入 callback。

    run_daily 的正式 stocks/history 寫入與副作用測試共用此閘門。
    callback 例外照常向上拋出，避免把寫入失敗偽裝成成功。
    """
    if not isinstance(precheck, dict):
        return False
    if (precheck.get("ok") is not True or precheck.get("verdict") != "PASS"
            or precheck.get("errors") or precheck.get("blocks")
            or not callable(writer)):
        return False
    writer()
    return True


# ---------- 快照驗證（供 qa_gate 與測試共用） ----------
def is_etf_row(row):
    """stocks.json 為省容量可能不帶 is_etf，以 security_type 為準、is_etf 為舊格式備援。"""
    return row.get("security_type") == "etf" or bool(row.get("is_etf"))


def select_etf_holding_targets(stocks_doc, holdings_doc, etf_meta_doc,
                                active_code_re, issuer_to_src, supported_sources, only=None):
    """選出主動式 ETF 與缺少持股資料、且有已支援發行商 adapter 的 ETF。

    issuer 以 etf-meta.json 為權威來源；stocks.json 是行情快照，不要求重複儲存 issuer。
    非 A 尾 ETF 僅在 holdings entry 缺失時納入，避免每天重抓所有被動 ETF。
    """
    holdings = (holdings_doc or {}).get("holdings") or {}
    meta_rows = (etf_meta_doc or {}).get("etfs") or []
    meta_by_sym = {e.get("sym"): e for e in meta_rows if isinstance(e, dict) and e.get("sym")}
    targets, unsupported = [], []
    for row in (stocks_doc or {}).get("stocks") or []:
        sym = row.get("sym") or ""
        if not is_etf_row(row):
            continue
        missing_entry = sym not in holdings
        if not (active_code_re.match(sym) or missing_entry):
            continue
        if only and sym not in only:
            continue
        meta = meta_by_sym.get(sym) or {}
        existing = holdings.get(sym) or {}
        issuer = (meta.get("issuer") or row.get("issuer") or existing.get("issuer") or "").strip()
        source = next((src for keyword, src in issuer_to_src if keyword in issuer), None)
        if source and source in supported_sources:
            name = row.get("name") or meta.get("name") or sym
            targets.append((sym, source, name, issuer))
        elif missing_entry:
            unsupported.append(sym)
    targets.sort()
    return targets, sorted(unsupported)


CAPITAL_PENDING_MAX = 10    # 同時待補超過此檔數，視為來源異常而非新上市


def capital_pending_since(official_ready, prev_row, has_previous, trade_date):
    """新上市個股的官方股本或產業別未齊（official_ready 為空值）時，回傳首次缺漏的交易日；其餘回 None。

    掛牌首日官方「公司基本資料」可能尚未收錄（實例：7874 禾碩康-KY 於 2026-12-22 掛牌）。
    只有前次快照沒有的代號才算新上市；既有個股遺失股本不得以此放行。"""
    if official_ready:
        return None
    if prev_row:
        return prev_row.get("capital_pending_since")
    return trade_date if has_previous else None


def is_capital_pending(row, as_of):
    """新上市且仍在 LISTING_GRACE_DAYS 寬限期內：官方股本、產業別、上市日期可暫缺。"""
    since = row.get("capital_pending_since")
    return bool(since and as_of) and not listing_date_eligible(since, as_of)


def validate_snapshot(stocks_doc: Dict[str, Any], us_stocks_doc: Optional[Dict[str, Any]] = None,
                      us_etfs_doc: Optional[Dict[str, Any]] = None,
                      etf_holdings_doc: Optional[Dict[str, Any]] = None,
                      etf_meta_doc: Optional[Dict[str, Any]] = None) -> List[Dict[str, str]]:
    """回傳 issues：[{level: ERROR|WARNING, code, msg}]。
    ERROR 會阻擋發布（qa_gate），WARNING 只提醒。"""
    issues: List[Dict[str, str]] = []

    def add(level, code, msg):
        issues.append({"level": level, "code": code, "msg": msg})

    stocks = stocks_doc.get("stocks", []) if isinstance(stocks_doc, dict) else []
    meta = stocks_doc.get("meta", {}) if isinstance(stocks_doc, dict) else {}

    # 1. 股本
    n_stock = [s for s in stocks if s.get("security_type") == "stock"]
    no_cap = [s for s in n_stock if not s.get("capital_stock")]
    pending = [s["sym"] for s in no_cap if is_capital_pending(s, meta.get("as_of"))]
    if len(pending) > CAPITAL_PENDING_MAX:
        pending = []
    zero_cap = [s["sym"] for s in no_cap if s["sym"] not in pending]
    if zero_cap:
        add("ERROR", "CAPITAL_ZERO",
            f"一般股票股本為空/0：{len(zero_cap)}/{len(n_stock)} 檔（市值無法計算），例 {zero_cap[:5]}")
    if pending:
        add("WARNING", "CAPITAL_PENDING",
            f"新上市股票尚無官方股本：{pending}（市值顯示 —；滿 {LISTING_GRACE_DAYS} 天仍缺即擋下）")

    # 2. 負 EPS 仍有 PE
    neg_pe = [s["sym"] for s in stocks if _is_num(s.get("eps")) and s["eps"] <= 0 and _is_num(s.get("pe"))]
    if neg_pe:
        add("ERROR", "NEG_EPS_PE", f"EPS≤0 卻有 PE：{len(neg_pe)} 檔，例 {neg_pe[:5]}")

    # 3. PE 與 價/EPS 不一致（僅提醒，因 PE 與 EPS 期間基準可能不同）
    mism = [s["sym"] for s in stocks if pe_eps_mismatch(s.get("pe"), s.get("price"), s.get("eps"))]
    if mism:
        add("WARNING", "PE_EPS_MISMATCH",
            f"PE 與 價/EPS 偏差超過 {int(PE_EPS_TOLERANCE*100)}%：{len(mism)} 檔，需確認期間基準")

    # 3b. 本益比退回交易所公告值：金融保險類（金控／銀行／保險）在免費官方管道拿不到 EPS，
    #     所以 pe 只能用交易所公告的 PE（pe_src='official'），與本站 EPS 不同基準。
    #     這不是錯誤，但必須「可見且不會悄悄變多」——所以列成 WARNING 並附原因。
    #     實測（2026-11-14）：TWSE t187ap06_L_fh 只回 1 筆全空資料、mopsfin t187ap06_L_fh.csv
    #     只有表頭、MOPS 舊 API 被 WAF 擋；yfinance 的台股金融 EPS 為 FY2025 過期值（不可用）。
    fallback = [s["sym"] for s in stocks if s.get("pe_src") == "official"]
    if fallback:
        add("WARNING", "PE_OFFICIAL_FALLBACK",
            f"{len(fallback)} 檔無可用本站 EPS（含極端值），本益比沿用交易所公告值：{fallback[:5]}…")
    #     金融保險類（金控／銀行／保險）沒有官方損益表 → EPS 由官方 PE 反推
    #     （TWSE 的 PE 定義＝收盤 ÷ 最近四季 EPS，反推屬精確還原，不是估算），
    #     仍列 WARNING 讓來源可見、數量異常增加時能立刻發現。
    implied = [s["sym"] for s in stocks if s.get("eps_src") == EPS_SRC_PE_IMPLIED]
    if implied:
        add("WARNING", "PE_EPS_IMPLIED",
            f"{len(implied)} 檔無官方損益表，EPS 由官方 PE 反推（TWSE_PE_IMPLIED；pe 與官方值一致）："
            f"{implied[:5]}…")

    # 3c. 官方加值資料（market-extras，2026-11-14 導入）：月營收／融資融券／官方營益分析。
    #     依架構決策，這些**不放在 stocks.json**（會讓單檔從 1,213 KB 爆到 1,751 KB，違反體積預算），
    #     而是放在 data/market-extras.json 由前端按需載入；主檔只在 meta.market_extras 記來源與筆數。
    #     因此這裡檢查 meta 記錄與資料檔本體，而不是逐列欄位。
    me = (stocks_doc.get("meta") or {}).get("market_extras") or {}
    if not me:
        add("WARNING", "MARKET_EXTRAS_MISSING",
            "stocks.json 的 meta.market_extras 不存在：官方加值資料未整合；"
            "請確認 fetch_market_extras.py（抓取與 integrate 兩步） 有在鏈上執行")
    else:
        _counts = me.get("counts") or {}
        for _n, _k, _floor in (("月營收", "revenue", 900), ("融資融券", "margin", 900),
                               ("官方營益分析", "profitability", 800)):
            _c = _counts.get(_k, 0)
            if _c < _floor:
                add("WARNING", "MARKET_EXTRAS_LOW_COVERAGE",
                    f"{_n}僅 {_c} 筆（預期 ≥ {_floor}），請確認官方端點是否縮水")
        # 資料檔本體必須存在且有內容（meta 有記錄但檔案被刪是最容易漏掉的情況）
        _fp = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), "data", "market-extras.json")
        if not os.path.exists(_fp) or os.path.getsize(_fp) < 10240:
            add("ERROR", "MARKET_EXTRAS_FILE_MISSING",
                f"meta 有記錄但 {os.path.relpath(_fp)} 不存在或過小")

    # 3d-1. 沒有當日股價就不該有當日市值（舊市值不可冒充最新市值；實測曾 4 筆）
    _mc_bad = [s["sym"] for s in stocks
               if not _is_num(s.get("price")) and _is_num(s.get("market_cap"))]
    if _mc_bad:
        add("ERROR", "MARKET_CAP_WITHOUT_PRICE",
            f"{len(_mc_bad)} 檔沒有股價卻有市值（舊值冒充最新）：{_mc_bad[:5]}")

    # 3d-2. ETF 不適用實收資本額 → 應為 null 而非 0（0 會被前端顯示成「真實的零元」）
    _cs_bad = [s["sym"] for s in stocks
               if s.get("security_type") == "etf" and s.get("capital_stock") == 0]
    if _cs_bad:
        add("ERROR", "ETF_CAPITAL_STOCK_ZERO",
            f"{len(_cs_bad)} 檔 ETF 的 capital_stock 為 0（應為 null）：{_cs_bad[:5]}")

    # 3d. 停牌標記一致性：由官方暫停交易清單標記者必須有停止日（否則無法稽核）
    _halt_bad = [s["sym"] for s in stocks
                 if s.get("suspended_reason") == "halt" and not s.get("halt_date")]
    if _halt_bad:
        add("ERROR", "HALT_WITHOUT_DATE",
            f"{len(_halt_bad)} 檔標為官方暫停交易卻無停止日：{_halt_bad[:5]}")

    # 4. 日期：TWSE 端點（STOCK_DAY_ALL）結構上只發 T-1，TPEX 發 T-0，
    #    因此「TWSE 較 TPEX 落後 1 個交易日」是來源的既定行為，不是資料沒更新
    #    （實測：2026-11-13 盤後 TWSE 回 11-12、TPEX 回 11-13）。
    #    → 落後 1 個交易日 = WARNING；落後 ≥2 個交易日才是真的沒更新 = ERROR。
    #    不這樣分，這條規則會在每個交易日盤後都誤判為 ERROR，讓閘門永遠 BLOCK。
    dates = {}
    for s in stocks:
        k = (s.get("source"), s.get("price_asof"))
        dates[k] = dates.get(k, 0) + 1
    # 過濾掉 None（停牌沿用記錄可能沒有 price_asof），否則 max() 會拿 str 與 None 相比而爆掉
    twse_d = {d for (src, d) in dates if src == "TWSE" and d}
    tpex_d = {d for (src, d) in dates if src == "TPEX" and d}
    if twse_d and tpex_d and max(tpex_d) > max(twse_d):
        tw, tp = max(twse_d), max(tpex_d)
        # 以快照中出現過的 price_asof 當交易日曆，算 TWSE 實際落後幾個交易日
        cal = sorted({s.get("price_asof") for s in stocks if s.get("price_asof")})
        gap = (cal.index(tp) - cal.index(tw)) if (tw in cal and tp in cal) else 99
        # 2026-12-05 門檻常數化（A＋ 定點小修）：<=TWSE_T_MINUS_1_GAP_DAYS 屬
        # STOCK_DAY_ALL 只發 T-1 的預期行為（WARNING）；超過 → ERROR TWSE_STALE。
        # 語義登記見 scope_rules.py「新鮮度門檻登記表」。
        if gap <= TWSE_T_MINUS_1_GAP_DAYS:
            add("WARNING", "TWSE_T_MINUS_1",
                f"TWSE 最新日期 {tw} 較 TPEX {tp} 落後 1 個交易日（STOCK_DAY_ALL 只發 T-1，屬預期行為）")
        else:
            add("ERROR", "TWSE_STALE",
                f"TWSE 最新日期 {tw} 落後 TPEX {tp} 達 {gap} 個交易日，上市股價資料未更新")

    # 5. 缺價/OHLC（停牌合法，但需數量可見）
    nop = [s["sym"] for s in stocks if s.get("price") is None]
    if nop:
        add("WARNING", "NO_PRICE", f"無收盤價（停牌/無成交）：{len(nop)} 檔，例 {nop[:5]}")

    # 6. 市值為負或 0
    bad_mc = [s["sym"] for s in stocks if _is_num(s.get("market_cap")) and s["market_cap"] <= 0]
    if bad_mc:
        add("ERROR", "MARKET_CAP_NONPOS", f"市值 ≤ 0：{len(bad_mc)} 檔")

    # 7. 美股（單位檢查採「整批中位數」：真實殖利率中位數約 1%、YTD 中位數約 ±10%）
    if us_stocks_doc:
        ust = us_stocks_doc.get("stocks", [])
        if not _units_fixed(us_stocks_doc, "div"):
            divs = [s["div"] for s in ust if _is_num(s.get("div")) and s["div"] > 0]
            if divs and sorted(divs)[len(divs) // 2] > 10:
                add("ERROR", "US_DIV_UNIT",
                    f"美股殖利率中位數 {sorted(divs)[len(divs)//2]}% 異常偏高（疑似單位放大 100 倍）")
        bad_div = [s["sym"] for s in ust if _is_num(s.get("div")) and not (0 <= s["div"] <= US_DIV_MAX_PCT)]
        if bad_div:
            add("ERROR", "US_DIV_RANGE", f"美股殖利率超過 {US_DIV_MAX_PCT}%：{len(bad_div)} 檔")
        bad_pb = [s["sym"] for s in ust if _is_num(s.get("pb")) and not (PB_RANGE[0] <= s["pb"] <= PB_RANGE[1])]
        if bad_pb:
            add("WARNING", "US_PB_RANGE", f"美股淨值比超出 {PB_RANGE}：{bad_pb}")
    if us_etfs_doc:
        ue = us_etfs_doc.get("etfs", [])
        vals = [abs(e["ytd_return"]) for e in ue if _is_num(e.get("ytd_return"))]
        if not _units_fixed(us_etfs_doc, "ytd") and vals and sorted(vals)[len(vals) // 2] > 30:
            add("ERROR", "US_YTD_UNIT",
                f"美股 ETF 年初至今報酬中位數絕對值 {sorted(vals)[len(vals)//2]}% 異常（疑似單位放大 100 倍）")
        no_er = [e["sym"] for e in ue if e.get("expense_ratio") is None]
        if no_er:
            add("WARNING", "US_ETF_NO_EXPENSE", f"美股 ETF 費用率為空：{len(no_er)}/{len(ue)} 檔")
        # 2026-11-13：price 必須是市價。舊版取 navPrice（淨值），導致 16/30 檔與市場收盤
        # 差 >0.5%（最大 3.64%），而 chg 卻用市價算 → 口徑不一致。
        # `nav` 欄位存在時，price 與 nav 完全相同（位元級相等）就是取錯欄位的鐵證。
        nav_eq = [e["sym"] for e in ue
                  if _is_num(e.get("price")) and _is_num(e.get("nav")) and abs(e["price"] - e["nav"]) < 1e-9]
        if nav_eq:
            add("ERROR", "US_ETF_PRICE_IS_NAV",
                f"美股 ETF 的 price 等於淨值（取到 navPrice 而非市價）：{len(nav_eq)} 檔，例 {nav_eq[:5]}")
        # 2026-12-03（run 46934548123 P0）：fetch 端第三層防護會把「所有價格欄位皆為 NAV」
        # 的標的 price 設為 None（資料誠信：不得用淨值冒充市價）→ 必須可見，否則標的無聲消失。
        nav_only = [e["sym"] for e in ue
                    if not _is_num(e.get("price")) and _is_num(e.get("nav"))]
        if nav_only:
            add("WARNING", "US_ETF_NO_PRICE",
                f"美股 ETF 無有效市價（來源僅 NAV，price=null 保留 nav 供參考）：{len(nav_only)} 檔，例 {nav_only[:5]}")

    # 8. 市值與「收盤 × 已發行股數」不一致（2026-11-13 事故：用 股本÷10 推股數，
    #    對面額非 10 元／無面額的 32 檔算錯，最嚴重差 20 倍）。只在兩邊都有值時判斷。
    mc_bad = []
    for s in stocks:
        if s.get("security_type") != "stock":
            continue
        p, sh, mc = _num_or_none(s.get("price")), _num_or_none(s.get("shares")), _num_or_none(s.get("market_cap"))
        if p and sh and mc:
            exp = p * sh
            if exp > 0 and abs(mc - exp) / exp > 0.01:
                mc_bad.append(s["sym"])
    if mc_bad:
        add("ERROR", "MARKET_CAP_MISMATCH",
            f"市值與 收盤×已發行股數 不符（>1%）：{len(mc_bad)} 檔，例 {mc_bad[:5]}")

    # 9b. 停牌／當日無成交：保留是為了不讓標的無聲消失，但必須可見且不得冒充最新價
    susp = [s["sym"] for s in stocks if s.get("trading_status") == "suspended"]
    if susp:
        add("WARNING", "SUSPENDED_HELD",
            f"停牌／當日無成交，沿用前次紀錄：{len(susp)} 檔，例 {susp[:5]}（保留最後成交日，非最新價）")

    # 9. ETF 成份股總數仍是「只列出前 10 大」（n == 10 且 items 長度 == 10）
    if etf_holdings_doc:
        hold = etf_holdings_doc.get("holdings") or {}
        trunc = [k for k, v in hold.items()
                 if v.get("n") is not None and v.get("n") == 10 and len(v.get("items") or []) == 10]
        if trunc:
            add("WARNING", "ETF_HOLDINGS_TRUNCATED",
                f"ETF 成份股總數仍標成 10（可能被截斷為前 10 大）：{len(trunc)} 檔，例 {trunc[:5]}")
    # 8. 月漲跌覆蓋率（fetch_us_data.py returns 產生；缺漏超過 30% 提醒）
    for _name, _doc, _key in (("美股個股", us_stocks_doc, "stocks"), ("美股 ETF", us_etfs_doc, "etfs")):
        if not _doc:
            continue
        _rows = _doc.get(_key, [])
        _miss = sum(1 for r in _rows if r.get("chg_1m") is None)
        if _rows and _miss / len(_rows) > 0.3:
            add("WARNING", "US_RETURNS_MISSING", f"{_name}月漲跌缺漏 {_miss}/{len(_rows)} 檔（yfinance 歷史價未取得）")

    # ── 9. ETF 品質規則（Phase 9 Commit A：qa_phase4.py 的 10 項檢查全數遷移，2026-11-29）──
    # 適用範圍＝security_type=etf 子集（與原 qa_phase4 的 is_etf 池一致）。
    # 分級：ERROR＝資料造假/邏輯錯誤（阻擋發布）；WARNING＝來源不明/提醒。
    etfs = [s for s in stocks if s.get("security_type") == "etf" or s.get("is_etf")]
    if etfs:
        # 9-1 空值填 0（close/price/high/low/open/listing_date == 0）
        z0 = [(s["sym"], f) for s in etfs for f in ("close", "price", "high", "low", "open", "listing_date")
              if s.get(f) == 0]
        if z0:
            add("ERROR", "ETF_NULL_ZERO",
                f"空值被填為 0：{len(z0)} 處，例 {z0[:5]}")
        # 9-2 費率標 official 但來源非 official
        bad_off = [s["sym"] for s in etfs
                   if s.get("fee_verified") == "official" and s.get("fee_source") != "official"]
        if bad_off:
            add("ERROR", "ETF_FEE_OFFICIAL_MISMATCH",
                f"fee_verified=official 但 fee_source 非 official：{len(bad_off)} 檔，例 {bad_off[:5]}")
        # 9-3 未知 fee_source（允許：aum_tier/official/manual/moneydj/moneydj_aum_tier/MONEYDJ）
        unknown_src = [s["sym"] for s in etfs
                       if (s.get("fee_source") or s.get("fee_src")) and
                       str(s.get("fee_source") or s.get("fee_src")).upper() not in
                       ("AUM_TIER", "OFFICIAL", "MANUAL", "MONEYDJ", "MONEYDJ_AUM_TIER")]
        if unknown_src:
            add("WARNING", "ETF_FEE_SOURCE_UNKNOWN",
                f"未知 fee_source：{len(unknown_src)} 檔，例 {unknown_src[:5]}")
        # 9-4 費用內部一致性（mgmt+cust=total，容差 0.001）
        fee_bad = [s["sym"] for s in etfs
                   if all(_is_num(s.get(k)) for k in ("management_fee", "custody_fee", "total_fee"))
                   and abs(s["management_fee"] + s["custody_fee"] - s["total_fee"]) > 0.001]
        if fee_bad:
            add("ERROR", "ETF_FEE_SUM_MISMATCH",
                f"管理費＋保管費 ≠ 總費率：{len(fee_bad)} 檔，例 {fee_bad[:5]}")
        # 9-5 OHLC 一致性（high≥max(o,c)、low≤min(o,c)）
        ohlc_bad = [s["sym"] for s in etfs
                    if all(_is_num(s.get(k)) for k in ("open", "high", "low", "close"))
                    and (s["high"] < max(s["open"], s["close"]) or s["low"] > min(s["open"], s["close"]))]
        if ohlc_bad:
            add("ERROR", "ETF_OHLC_INCONSISTENT", f"OHLC 邏輯錯誤：{len(ohlc_bad)} 檔，例 {ohlc_bad[:5]}")
        # 9-6 價格區間合理性（0.01~100000）
        pr_bad = [s["sym"] for s in etfs
                  if _is_num(s.get("price")) and (s["price"] > 100000 or s["price"] < 0.01)]
        if pr_bad:
            add("ERROR", "ETF_PRICE_RANGE", f"價格異常：{len(pr_bad)} 檔，例 {[(s, [x for x in etfs if x['sym']==s][0]['price']) for s in pr_bad[:3]]}")
        # 9-7 listing_date 格式（YYYY-MM-DD 三段）
        ld_bad = [s["sym"] for s in etfs
                  if s.get("listing_date") and len(str(s["listing_date"]).split("-")) != 3]
        if ld_bad:
            add("ERROR", "ETF_LISTING_DATE_FORMAT", f"listing_date 格式錯誤：{len(ld_bad)} 檔，例 {ld_bad[:5]}")
        # 9-8 缺發行商名稱：issuer 的權威欄位位於 etf-meta.json，
        # stocks.json 是行情快照正規化資料，不要求重複儲存 issuer。
        if not isinstance(etf_meta_doc, dict) or not isinstance(etf_meta_doc.get("etfs"), list):
            add("WARNING", "ETF_META_UNAVAILABLE", "無法讀取 etf-meta.json，略過 ETF 發行商完整性檢查")
        else:
            etf_symbols = {s.get("sym") for s in etfs}
            etf_meta_rows = [e for e in etf_meta_doc["etfs"]
                             if isinstance(e, dict) and e.get("sym") in etf_symbols]
            miss_iss = [e.get("sym") for e in etf_meta_rows if not str(e.get("issuer") or "").strip()]
            if miss_iss:
                add("WARNING", "ETF_ISSUER_MISSING",
                    f"{len(miss_iss)} 筆 ETF 缺少發行商名稱，例 {miss_iss[:5]}")
        # 9-10 數值欄位型別合規
        type_bad = []
        for s in etfs:
            for f in ("close", "price", "management_fee", "custody_fee", "total_fee",
                      "return_5y", "dividend_yield_ttm", "last_distribution_amount"):
                v = s.get(f)
                if v is not None and not isinstance(v, (int, float)):
                    type_bad.append(f"{s['sym']}.{f}")
        if type_bad:
            add("ERROR", "ETF_FIELD_TYPE", f"數值欄位型別錯誤：{len(type_bad)} 處，例 {type_bad[:5]}")

    # 9-9 成份股代碼重複（資料源=etf-holdings.json）——獨立於 stocks 的 ETF 清單（持股檔有資料即檢查）。
    # 語意精修（Phase 9）：債券型 ETF 同發行人多券種（PERP）會自然重複 ticker——
    # 「重複且名稱相同」＝真重複（ERROR，一般股票 ETF 與債券 ETF 一體適用）；
    # 「重複但名稱不同」＝不同券種/不同市場（WARNING，可見不掩蓋——ISIN 未提供前以券種名為唯一識別）。
    if etf_holdings_doc:
        dup_same, dup_diff = [], []
        for sym, info in (etf_holdings_doc.get("holdings") or {}).items():
            its = (info or {}).get("items") or []
            seen = {}
            for h in its:
                c = h[0] if isinstance(h, list) else h.get("code")
                nm = (h[1] if isinstance(h, list) else h.get("name")) or ""
                if not c:
                    continue
                if c in seen and seen[c][0] != nm:
                    dup_diff.append(f"{sym}:{c}")
                elif c in seen:
                    dup_same.append(f"{sym}:{c}")
                seen[c] = (nm, h)
        if dup_same:
            add("ERROR", "ETF_HOLDING_DUP", f"成份股代碼＋名稱完全重複：{len(dup_same)} 處，例 {dup_same[:5]}")
        if dup_diff:
            add("WARNING", "ETF_HOLDING_DUP_MULTI",
                f"代碼重複但名稱不同（債券多券種/多市場）：{len(dup_diff)} 處，例 {dup_diff[:5]}")
    return issues

# 2026-12-02（Ivan 指示）：新掛牌標的的資料寬限期。
# 掛牌日起 3 天內，快照/kline/報酬等來源尚未涵蓋屬正常（分類建檔/首根K棒/官方收錄都有延遲），
# 覆蓋率類檢查應豁免；滿 3 天仍缺才視為異常報錯，避免新掛牌當日讓 Actions 紅燈。
LISTING_GRACE_DAYS = 3


def listing_date_eligible(listing_date, today=None, grace_days=LISTING_GRACE_DAYS):
    """回傳 True=該標的已過寬限期，資料檢查應要求其資料存在。
    listing_date 為 None/未知 → 視為已過寬限（要求資料，保守）。
    today 可傳 date 或 ISO 字串（呼叫端如 tests 傳 date.today().isoformat()）。"""
    import datetime as _dt
    try:
        ld = _dt.date.fromisoformat(str(listing_date)[:10])
    except (TypeError, ValueError):
        return True
    if today is None:
        today = _dt.date.today()
    elif isinstance(today, str):
        try:
            today = _dt.date.fromisoformat(today[:10])
        except (TypeError, ValueError):
            today = _dt.date.today()
    return (today - ld).days >= grace_days

def atomic_write_json(path, document, *, compact=True):
    """以同目錄暫存檔原子寫入 JSON；避免中斷留下截斷的正式資料。"""
    import json
    import tempfile
    target = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(target))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_json_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            if compact:
                json.dump(document, stream, ensure_ascii=False, separators=(",", ":"))
            else:
                json.dump(document, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, target)
        return os.path.getsize(target)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        raise


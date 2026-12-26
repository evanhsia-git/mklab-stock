#!/usr/bin/env python3
"""全站漲跌幅期間定義與計算——單一來源（Single Source of Truth）。

Phase 1（2026-12-09 Ivan 正式決策）：
  - 半年標準 = 120D（取代原定 126D）；180D 保留（180 筆有效交易資料≈九個月）。
  - 新增長期績效：1Y=250 / 3Y=750 / 5Y=1250 / 10Y=2500 筆有效交易資料。
  - 所有交易日週期採「有效收盤筆數」計算，**不採日曆天**——跨市場連續假期、
    停牌、資料缺漏時自動向歷史回溯，不因日曆窗口內筆數不足而失真。
  - 特殊期間：1D（當日 vs 前一筆有效收盤）、YTD（前一年度最後一筆有效收盤至最新）；
    YTD 自 2026-12-23 起台股、美股、產業共用 calc_ytd 同一算式。

計算語意（Phase 1 正式定案，2026-12-09）：
  - N 筆交易資料**包含最新交易日**：chg_N% = (closes[-1] / closes[-N] - 1) * 100
    （20D 使用最新一筆與往前第 20 筆比較，不是第 21 筆——與 PR #67 的 calc_chg_20d
    「第 21 筆基準」語意不同；Phase 2 整合時各計算模組統一切換至本模組）。
  - 有效收盤：非 None/NaN、> 0、日期格式有效且無重複。
  - 有效筆數 < N → None（資料不足，非錯誤——新上市/新收錄標的屬正常 null）。
  - 不插補、不補 0、不用其他標的資料湊數。

Phase 1 範圍：只建立共用架構與測試。stocks.json / industry.json / indices.json
的正式輸出**不變**（Phase 2 起各計算模組接入本模組，Phase 5 重算）。

用法（rows 為 (date, open, high, low, close) 序列，與 load_series 相容；
本模組對輸入做防禦性處理：自動依日期由舊到新排序、去重）：

    from compute_periods import calculate_period_return, TRADING_DAY_PERIODS
    calculate_period_return(rows, "20D")   # → float 或 None
"""
import datetime as dt
from functools import lru_cache

# 交易日週期：標籤 → 有效收盤筆數（含最新一筆在內的 N 筆，基準=第 N 筆）
TRADING_DAY_PERIODS = {
    "5D": 5,
    "20D": 20,
    "60D": 60,
    "120D": 120,
    "180D": 180,
    "1Y": 250,
    "3Y": 750,
    "5Y": 1250,
    "10Y": 2500,
}

# 特殊期間（不屬於交易日筆數制）：沿用既有語意
SPECIAL_PERIODS = ("1D", "YTD")

# 全站支援的期間標籤（排序即建議顯示順序）
ALL_PERIOD_LABELS = ["1D"] + list(TRADING_DAY_PERIODS.keys())[:1] + \
    ["20D", "60D", "120D", "180D", "YTD", "1Y", "3Y", "5Y", "10Y"]
# 註：5D 在 TRADING_DAY_PERIODS 第一個，上方 ALL_PERIOD_LABELS 以人工順序列出


def _parse_date(s):
    """日期欄位 → date（無效回 None，不拋錯）。

    Phase 2：支援 YYYYMMDD（history/ 快照）與 YYYY-MM-DD（data/kline/ 檔）兩種
    實際存在的格式——load_kline_rows 與 load_series 合併後兩種都會出現。"""
    return _parse_compact(str(s).replace("-", "").replace("/", ""))


@lru_cache(maxsize=None)
def _parse_compact(t):
    try:
        if len(t) == 8 and t.isascii() and t.isdigit():
            return dt.date(int(t[:4]), int(t[4:6]), int(t[6:]))
        return dt.datetime.strptime(t, "%Y%m%d").date()
    except (ValueError, TypeError):
        return None


def _valid_closes(rows):
    """輸入 rows → 依日期由舊到新排序、同日去重後的 [(date, close)] 有效序列。

    有效性規則（Phase 1 正式定義）：
      - 日期格式有效（YYYYMMDD 或 YYYY-MM-DD 可解析；無效日期筆無法歸屬日期，跳過）
      - 收盤價非 None / NaN、為有限數值且 > 0
    同日重複規則（Phase 2 補強，2026-12-09 Ivan 定案）：
      - 同一日期以**輸入序列中最後出現的紀錄**為準
      - 最後出現的紀錄收盤無效（0/None/NaN/Infinity）→ 該日期**整個排除**，
        不得回退使用前一筆有效收盤（避免無效當日資料讓舊收盤冒充當日）
      - 最後出現的紀錄有效 → 使用該筆
    不使用假資料、不插補、不補 0。
    """
    seen = {}
    for r in rows:
        try:
            d_raw, close = r[0], r[4]
        except (IndexError, TypeError):
            continue
        d = _parse_date(d_raw)
        if d is None:
            continue
        try:
            c = float(close)
        except (TypeError, ValueError):
            c = None
        if c is None or c != c or c in (float("inf"), float("-inf")) or c <= 0:
            seen[d] = None  # 無效紀錄也佔位——同日最後出現無效＝該日排除（不回退）
        else:
            seen[d] = c  # 同日取最後出現的有效紀錄
    return sorted((d, c) for d, c in seen.items() if c is not None)


def _valid_closes_only(closes):
    """純收盤序列（無日期）的有效化：過濾 None/NaN/Infinity/<=0，保序。

    供 fetch_data/indices 等只有收盤序列的呼叫端共用同一套有效性規則
    （compute_indicators 的舊介面只給收盤、無日期——去重/排序在該層由
    load_series 保證，這裡只做數值有效性）。
    """
    out = []
    for c in closes:
        try:
            v = float(c)
        except (TypeError, ValueError):
            continue
        if v == v and v not in (float("inf"), float("-inf")) and v > 0:
            out.append(v)
    return out


def latest_valid_close(rows):
    """最新一筆有效收盤（共用有效性規則的公開介面）：回傳 (date, close) 或 (None, None)。

    Phase 2 邊界修正（2026-12-09 Ivan）：industry_eligible_members 等呼叫端必須以
    「最新有效收盤日期」對齊全站 as_of——不能只看 rows[-1][0]（最後一筆收盤可能
    為 0/None/NaN/Infinity，被本模組排除後實際計算用的是更早的有效收盤，過期行情
    會冒充當日）。有效性規則與 calc_chg_td 完全同源（_valid_closes）：
    日期可解析（YYYYMMDD/YYYY-MM-DD）、收盤為有限數值且 >0、重複日期取後者。
    """
    closes = _valid_closes(rows)
    if not closes:
        return (None, None)
    d, c = closes[-1]
    return (d, c)


def is_finite_number(v):
    """有限數值判定（共用規則的公開介面，Phase 3 洞偵測補強）。

    有效＝數值（明確排除 bool——bool 是 int 子類，True 會被誤當 1）、有限數值。
    None / NaN / ±Infinity / bool / 非數值型別 → False。
    與 is_valid_price 的差異：不要求 >0（供漲跌幅等可為負的數值欄位使用）。
    """
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return f == f and f not in (float("inf"), float("-inf"))


def is_valid_price(v):
    """stocks.json 價格欄有效性（共用規則的公開介面）。

    有效＝數值（明確排除 bool——bool 是 int 子類，True 會被誤當 1）、有限數值、>0。
    None / NaN / ±Infinity / bool / 非數值型別 → False。
    """
    return is_finite_number(v) and float(v) > 0


def calc_chg_td_closes(closes, n):
    """交易日口徑漲跌幅（%）：純收盤序列版——最新有效收盤 vs 含最新在內的第 N 筆有效收盤。

    語意與 calc_chg_td 完全一致（Phase 1 定案：N 筆包含最新交易日，基準=第 N 筆）；
    有效筆數 < N 或基準 <= 0 → None。fetch_data.calc_chg_20d / indices 用。
    """
    valid = _valid_closes_only(closes)
    if len(valid) < n:
        return None
    base = valid[-n]
    if not base:
        return None
    return round((valid[-1] / base - 1) * 100, 2)


def calc_chg_td(rows, n):
    """交易日口徑漲跌幅（%）：最新有效收盤 vs **含最新在內的第 N 筆**有效收盤。

    語意（Phase 1 正式定案）：chg_N% = (closes[-1] / closes[-N] - 1) * 100
    （N 筆包含最新交易日；不是第 N+1 筆——Phase 2 起全站統一至此語意）。
    有效筆數 < N 或基準 <= 0 → None。
    """
    closes = _valid_closes(rows)
    if len(closes) < n:
        return None
    base = closes[-n][1]
    if not base:
        return None
    return round((closes[-1][1] / base - 1) * 100, 2)


def calc_daily(rows):
    """1D：最新有效收盤 vs 前一筆有效收盤（沿用既有 chg 語意）。

    有效筆數 < 2 或基準 <= 0 → None。
    """
    closes = _valid_closes(rows)
    if len(closes) < 2:
        return None
    prev = closes[-2][1]
    if not prev:
        return None
    return round((closes[-1][1] / prev - 1) * 100, 2)


def _ytd_base(closes):
    """YTD 基準：前一年度最後一筆 (date, close)；closes 為 _valid_closes 的結果，無則 None。"""
    if not closes:
        return None
    year = closes[-1][0].year
    return next(((d, c) for d, c in reversed(closes) if d.year < year), None)


def calc_ytd(rows):
    """YTD：最新有效收盤 vs 前一年度最後一筆有效收盤（台股、美股、產業共用）。

    包含當年第一個交易日的漲跌。前一年度無有效收盤（當年才掛牌）→ None，
    不以當年首日代替。
    """
    closes = _valid_closes(rows)
    base = _ytd_base(closes)
    if base is None:
        return None
    return round((closes[-1][1] / base[1] - 1) * 100, 2)


def get_period_baseline(rows, label):
    """期間基準價格與基準日期（供追蹤/除錯）：回傳 (baseline_close, baseline_date)。

    1D/YTD/交易日週期各自語意；資料不足 → (None, None)。
    """
    closes = _valid_closes(rows)
    if label == "1D":
        return (closes[-2][1], closes[-2][0]) if len(closes) >= 2 else (None, None)
    if label == "YTD":
        base = _ytd_base(closes)
        return (base[1], base[0]) if base else (None, None)
    n = TRADING_DAY_PERIODS.get(label)
    if n is None or len(closes) < n:
        return (None, None)
    d, c = closes[-n]
    return (c, d)


def calculate_period_return(rows, label):
    """統一入口：給期間標籤回傳漲跌幅（%）或 None。

    支援：1D、YTD、及 TRADING_DAY_PERIODS 全部標籤（5D/20D/60D/120D/180D/1Y/3Y/5Y/10Y）。
    未知標籤 → ValueError（呼叫端應在開發期就抓到拼錯，不靜默）。
    """
    if label == "1D":
        return calc_daily(rows)
    if label == "YTD":
        return calc_ytd(rows)
    n = TRADING_DAY_PERIODS.get(label)
    if n is None:
        raise ValueError(f"未知期間標籤：{label!r}（支援：1D/YTD/{'/'.join(TRADING_DAY_PERIODS)}）")
    return calc_chg_td(rows, n)


def validate_period_data(rows, label):
    """資料有效性檢查（供 QA/追蹤）：回傳 dict，不拋錯。

    {label, valid_count, required, sufficient, baseline_close, baseline_date, status}
    status: ok（足額且可算）| insufficient（筆數不足）| not_applicable（無資料）
    """
    closes = _valid_closes(rows)
    if label == "1D":
        required = 2
    elif label == "YTD":
        required = 2
    else:
        required = TRADING_DAY_PERIODS.get(label, 0)
    base_c, base_d = get_period_baseline(rows, label)
    sufficient = len(closes) >= required and len(closes) > 0
    status = "not_applicable" if not closes else ("ok" if sufficient and base_c else "insufficient")
    return {
        "label": label,
        "valid_count": len(closes),
        "required": required,
        "sufficient": sufficient,
        "baseline_close": base_c,
        "baseline_date": base_d.isoformat() if base_d else None,
        "status": status,
    }

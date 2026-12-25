#!/usr/bin/env python3
"""
產業聚合重算（每次行情更新後執行）。來源：data/stocks.json（最新行情）與 data/history/（歷史收盤）。
不使用舊的 industry.json 當輸入；沒有有效最新資料時不寫入，避免舊統計冒充最新。
各區間報酬 = 該產業內有資料的一般股票（不含 ETF、unverified）等權平均。
"""
import datetime as dt
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compute_periods as cp  # Phase 2：漲跌幅期間單一來源（交易日口徑產業欄）
from compute_indicators import load_series  # 已套用離群值過濾

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STOCKS = os.path.join(ROOT, "data", "stocks.json")
OUT = os.path.join(ROOT, "data", "industry.json")


def ret_since(rows, days):
    """rows 依日期排序 (date, o, h, l, close)。回傳最新收盤相對於基準日收盤的報酬(%)。"""
    if not rows:
        return None
    latest_d = dt.datetime.strptime(rows[-1][0], "%Y%m%d").date()
    target = latest_d - dt.timedelta(days=days)
    base = None
    for r in rows:
        if dt.datetime.strptime(r[0], "%Y%m%d").date() <= target:
            base = r[4]
    if base in (None, 0):
        return None
    return (rows[-1][4] - base) / base * 100


# Phase 2 修正（2026-12-09 Ivan）：產業報酬樣本必須與全站資料日（meta.as_of）對齊——
# 過期行情（price_asof 落後）、無有效價格（price=None）、K 線最新日不等到 as_of 的
# 個股不得參與當日產業平均（不得用舊收盤冒充當日、不得補 0/推估）。
# 交易日報酬欄（chg_5d~chg_1y）一律以此函式篩選樣本；n_* 反映真正納入平均的檔數。
def industry_eligible_members(members, series, as_of):
    """篩選可參與當日產業交易日報酬平均的成分股（正式邏輯，測試直接呼叫本函式）。

    納入條件（全部滿足）：
      1. stocks.json 個股 price 通過共用有效性規則（cp.is_valid_price：數值
         非 bool、有限、>0——排除 None/NaN/±Infinity）。
      2. price_asof 與全站 as_of 一致（同為 YYYY-MM-DD 字串直接比對）。
      3. 個股 K 線/快照序列的「最新有效收盤日期」== as_of（cp.latest_valid_close：
         依 compute_periods 有效性規則找出最後一筆有效收盤——不是 rows[-1][0]）。
    任一不符 → 排除（該股不進入任何期間樣本，不得以舊日收盤冒充當日）。

    Phase 2 邊界修正（2026-12-09 Ivan）：最後一筆日期是 as_of 但收盤無效
    （0/None/NaN/Infinity）時，cp 會排除該筆、實際報酬用更早的有效收盤——
    若只檢查 rows[-1][0] 就會讓過期行情冒充當日。改用 latest_valid_close
    對「實際計算使用的最新有效收盤」驗日期。
    回傳 [sym, ...]（保 members 原順序）。
    """
    as_of_date = cp._parse_date(as_of)
    if as_of_date is None:
        return []
    out = []
    for m in members:
        if not cp.is_valid_price(m.get("price")):
            continue  # price=None / NaN / ±Infinity / bool / <=0
        if m.get("price_asof") != as_of:
            continue  # 行情日落後（或 None）
        rows = series.get(m.get("sym")) or []
        if not rows:
            continue
        last_d, _lc = cp.latest_valid_close(rows)
        if last_d is None or last_d != as_of_date:
            continue  # 最新「有效」收盤日不等於全站資料日
        out.append(m["sym"])
    return out


TREND_DAYS = 60


def industry_trend(syms, series, n=TREND_DAYS):
    """產業近 n 個交易日的累計漲跌幅（%），由舊到新，供產業卡片畫走勢線。

    每檔以自己含最新在內的第 n 筆有效收盤為基準（同 cp.calc_chg_td），再對成分股等權平均，
    所以最後一點就是同期間的報酬率（n=60 時等於 chg_60d）。有效收盤不足 n 筆的個股不納入；
    當日沒有收盤的個股沿用前一筆。沒有可用成分股時回 []。
    """
    members = [c[-n:] for c in (cp._valid_closes(series.get(sym) or []) for sym in syms) if len(c) >= n]
    axis = sorted({d for closes in members for d, _ in closes})[-n:]
    totals = [0.0] * len(axis)
    for closes in members:
        base, i = closes[0][1], 0
        for k, day in enumerate(axis):
            while i + 1 < len(closes) and closes[i + 1][0] <= day:
                i += 1
            totals[k] += (closes[i][1] / base - 1) * 100
    return [round(t / len(members), 2) for t in totals]


def main():
    doc = json.load(open(STOCKS, encoding="utf-8"))
    as_of = doc.get("meta", {}).get("as_of")
    stocks = [s for s in doc["stocks"] if s.get("security_type", "stock") == "stock" and s.get("ind")]
    if not as_of or not stocks:
        print("[compute_industry] 無有效最新資料，不寫入 industry.json"); return
    series = load_series()
    by = {}
    for s in stocks:
        by.setdefault(s["ind"], []).append(s)

    rows = []
    for nm, members in sorted(by.items()):
        chgs = [m["chg"] for m in members if m.get("chg") is not None]
        if not chgs:
            continue
        def avg_of(fn):
            vals = [v for v in (fn(m["sym"]) for m in members) if v is not None]
            return round(statistics.mean(vals), 2) if vals else None
        # ── Phase 2（2026-12-09 Ivan 定案）：交易日口徑產業欄（單一來源語意）──
        # 先計算各成分股自身期間漲跌幅（compute_periods.calculate_period_return：
        # 有效收盤筆數制、連假/停牌 None 不佔筆數），再對有效成分股等權平均——
        # 與個股同語意，跨市場比較無障礙。n_<label> 記錄各期間有效樣本數。
        # Phase 2 修正（Ivan）：樣本先經 industry_eligible_members 日期一致性篩選
        # （price>0＋price_asof=as_of＋K 線最新日=as_of）——過期行情不冒充當日。
        # 舊日曆天欄（w1/m1/m3/m6/y1/y5）保留至前端遷移完成（Phase 4），不刪除。
        elig_syms = industry_eligible_members(members, series, as_of)
        td_row = {}
        for _fld, _label in (("chg_5d", "5D"), ("chg_20d", "20D"), ("chg_60d", "60D"),
                             ("chg_120d", "120D"), ("chg_180d", "180D"), ("chg_1y", "1Y")):
            vals = [v for v in (cp.calculate_period_return(series.get(sym) or [], _label)
                                for sym in elig_syms) if v is not None]
            td_row[_fld] = round(statistics.mean(vals), 2) if vals else None
            td_row[f"n_{_fld[4:]}"] = len(vals)  # 有效樣本數（n_5d/n_20d/…）＝真正參與平均的檔數
        rows.append({
            "nm": nm,
            "trend_60d": industry_trend(elig_syms, series),
            "chg": round(statistics.mean(chgs), 2),
            "cnt": len(members),          # 成分股總數（一般股票）
            "valid": len(chgs),           # 有有效行情的檔數（漲跌幅統計的分母）
            "missing": len(members) - len(chgs),  # 缺失行情檔數（不計入統計，不補 0）
            "top": round(max(chgs), 2),
            **td_row,
            "w1": avg_of(lambda sym: ret_since(series.get(sym), days=7)),
            "m1": avg_of(lambda sym: ret_since(series.get(sym), days=30)),
            "m3": avg_of(lambda sym: ret_since(series.get(sym), days=91)),
            "m6": avg_of(lambda sym: ret_since(series.get(sym), days=182)),
            "ytd": avg_of(lambda sym: cp.calc_ytd(series.get(sym) or [])),
            "y1": avg_of(lambda sym: ret_since(series.get(sym), days=365)),
            "y5": None,
        })
    out = {
        "meta": {
            "as_of": as_of,
            "source": "calculated-from-stocks-and-history（每日行情更新後重算）",
            "schema_version": "1.0.0",
            "count": len(rows),
            "generated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
        },
        "industry": rows,
    }
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"[compute_industry] ✅ {len(rows)} 個產業，資料日 {as_of}")


if __name__ == "__main__":
    main()

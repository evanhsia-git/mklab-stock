#!/usr/bin/env python3
"""
mklab-stock 技術指標計算（Build-Time，完全基於 data/history/ 既有的每日快照）。

設計原則：
  - 不對外發送任何 API 請求，純粹讀取本地已抓好的 data/history/*.json 逐日快照做數學計算。
  - 計算結果只是每檔股票幾個額外的數字欄位（ma5/ma10/ma20/ma30/rsi14/macd_dif/macd_dea/
    macd_hist/kd_k/kd_d，以及 vol_ratio/bb_pctb/macd_cross/kd_cross），直接寫回 data/stocks.json 既有紀錄裡，不新增任何前端要下載的
    檔案，不會對網站的檔案大小或載入效能造成負擔。
  - 歷史天數不足以算出某項指標時（例如新上市股票），該欄位一律輸出 null，絕不用其他數值
    冒充或推測（比照全站「資料不足即為 null，不自行推測」的原則）。

用法：
  python3 skills/data/compute_indicators.py
"""
import datetime as dt
import glob
import json
import os
# 站內資料範圍的唯一來源（同目錄）。自帶 os/sys 並動態加路徑，這樣不論是
# `python3 skills/data/xxx.py` 直跑、由其他程式 import、或從別的 cwd 執行，都找得到。
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import scope_rules  # noqa: E402
import corporate_actions as ca  # noqa: E402
import price_history  # noqa: E402  # 行情月份檔讀取
import stock_list  # noqa: E402
import compute_periods as cp  # noqa: E402  # Phase 2：漲跌幅期間單一來源（語意/有效性規則）

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HISTORY_DIR = os.path.join(ROOT, "data", "history")
STOCKS_PATH = os.path.join(ROOT, "data", "stocks.json")

# 280 個交易日：足以算出 MA30 / RSI14 / MACD(12,26,9) / KD(9)，並留一些讓 EMA 收斂的緩衝
LOOKBACK_DAYS = 280  # 52 週位階需要約 1 年的交易日（原 90 日，改為 280 以覆蓋 52 週）
MIN_FOR_MACD = 35  # 26 日 EMA + 9 日訊號線緩衝
MIN_FOR_RSI = 15   # 14 期漲跌幅 + 1
MIN_FOR_KD = 9


def _daily_rows(limit):
    """[(YYYYMMDD, [列, ...]), ...]，由舊到新。

    取自行情月份檔；月份檔還沒有最新交易日（data/history 較新）或 MKLAB_STOCKS_SOURCE=old 時沿用舊快照。"""
    files = sorted(glob.glob(os.path.join(HISTORY_DIR, "*.json")))
    if os.environ.get(stock_list.ENV) != "old":
        days = stock_list.snapshots("2025-08-01", os.path.dirname(os.path.dirname(HISTORY_DIR)))
        latest = max(days, default="").replace("-", "")
        if latest and (not files or latest >= os.path.basename(files[-1])[:8]):
            return [(d.replace("-", ""), list(rows.values())) for d, rows in list(days.items())[-(limit or 0):]]
    out = []
    for fp in files[-(limit or 0):]:
        try:
            with open(fp, encoding="utf-8") as f:
                out.append((os.path.basename(fp)[:-5], json.load(f).get("stocks", [])))
        except (OSError, json.JSONDecodeError):
            continue
    return out


def load_series(limit: "int | None" = LOOKBACK_DAYS, volumes: "dict | None" = None):
    """回傳 {股票代號: [(date, open, high, low, close), ...]}，依日期由舊到新排序。

    volumes 傳入 dict 時順便填成 {代號: {日期: 成交股數}}（同一次讀檔）。

    limit=None 代表不截斷（讀 history/ 全部），給 build_kline.py 用——K 線是使用者的
    歷史資料，不該被「算指標剛好夠用」的天數限制住。算指標的呼叫端維持預設
    LOOKBACK_DAYS（MA30/RSI14/MACD/KD 只需要約 280 日，讀更多只是變慢）。
    """
    days = _daily_rows(limit)
    series = {}
    for date, rows in days:
        for row in rows:
            sym = row.get("stock_id")
            if sym is None or scope_rules.is_excluded_u(sym):  # 僅排除未列入 allowlist 的 U 尾證券
                continue
            close = row.get("close")
            if close is None:
                continue
            o = row.get("open")
            h = row.get("high")
            l = row.get("low")
            o = o if o is not None else close
            h = h if h is not None else close
            l = l if l is not None else close
            series.setdefault(sym, []).append((date, o, h, l, close))
            if volumes is not None and row.get("volume") is not None:
                volumes.setdefault(sym, {})[date] = row["volume"]
    confirmed = ca.load_confirmed_trades(ROOT)
    out = {}
    for sym, rows in series.items():
        out[sym] = clean_spikes(rows, {d for d, s in confirmed if s == sym})
        for old, new in zip(rows, out[sym]):
            if old != new:
                print(f"[load_series] ⚠️ {sym} {old[0]} 收盤 {old[4]} 視為離群值、改用 {new[4]}；"
                      "若官方證實為真，請登錄 official-no-close-daily.json 的 traded")
    return out


def load_kline_rows(sym):
    """讀 data/kline/{代號}.json → [(YYYYMMDD, open, high, low, close), ...]。

    為什麼指標要參考 K 線檔：history/ 只有近約一年的快照，但 K 線檔可能含有更長的歷史
    （回補腳本回補的「上市以來」日線只存在 K 線檔，history/
    裡該代號可能只有 1~2 天）。指標一律用兩者中較長的那一份，才是資訊最完整的算法。
    """
    path = os.path.join(ROOT, "data", "kline", f"{sym}.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f).get("rows", [])
    except (OSError, json.JSONDecodeError):
        return []
    return [(str(r[0]).replace("-", ""), r[1], r[2], r[3], r[4]) for r in rows]


def clean_spikes(rows, confirmed=frozenset()):
    """過濾歷史收盤的單點離群值（典型錯誤資料：某日與前後兩日都差超過 25%，且前後兩日彼此接近）。
    以前後兩日的平均取代該點。只用於指標計算，不改寫 data/history/ 原始快照。
    confirmed：官方證實為真的日期（YYYYMMDD），不得改寫。
    rows 為 (date, open, high, low, close) 清單，回傳新的清單。"""
    out = list(rows)
    for i in range(1, len(out) - 1):
        if out[i][0] in confirmed:
            continue
        p, x, q = out[i-1][4], out[i][4], out[i+1][4]
        if p and x and q and abs(x/p-1) > 0.25 and abs(x/q-1) > 0.25 and abs(p/q-1) < 0.1:
            d, o, h, l, _ = out[i]
            out[i] = (d, o, h, l, round((p + q) / 2, 2))
    return out


def sma(closes, n):
    if len(closes) < n:
        return None
    return round(sum(closes[-n:]) / n, 2)


def ema_series(values, n):
    if not values:
        return []
    k = 2.0 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def calc_rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-n:]) / n
    avg_loss = sum(losses[-n:]) / n
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def macd_series(closes):
    """(DIF 序列, DEA 序列)；資料不足回傳 ([], [])。"""
    if len(closes) < MIN_FOR_MACD:
        return [], []
    dif = [a - b for a, b in zip(ema_series(closes, 12), ema_series(closes, 26))]
    return dif, ema_series(dif, 9)


def calc_macd(closes, series=None):
    dif_series, dea_series = series or macd_series(closes)
    if not dif_series:
        return None, None, None
    dif = dif_series[-1]
    dea = dea_series[-1]
    return round(dif, 2), round(dea, 2), round(dif - dea, 2)


def cross(fast, slow):
    """最後一日 fast 是否剛穿越 slow：向上 1、向下 -1、沒有穿越或資料不足為 None（不寫入檔案）。"""
    if len(fast) < 2 or len(slow) < 2:
        return None
    before, now = fast[-2] - slow[-2], fast[-1] - slow[-1]
    if now > 1e-9 and before <= 1e-9:
        return 1
    if now < -1e-9 and before >= -1e-9:
        return -1
    return None


def kd_series(highs, lows, closes, n=9):
    """(K 序列, D 序列)，由第 n 根起算；資料不足回傳 ([], [])。"""
    k, d = 50.0, 50.0
    ks, ds = [], []
    for i in range(n - 1, len(closes)):
        hh = max(highs[i - n + 1:i + 1])
        ll = min(lows[i - n + 1:i + 1])
        rsv = 50.0 if hh == ll else (closes[i] - ll) / (hh - ll) * 100
        k = k * 2 / 3 + rsv * 1 / 3
        d = d * 2 / 3 + k * 1 / 3
        ks.append(k)
        ds.append(d)
    return ks, ds


def calc_kd(highs, lows, closes, n=9, series=None):
    ks, ds = series or kd_series(highs, lows, closes, n)
    if not ks:
        return None, None
    return round(ks[-1], 1), round(ds[-1], 1)


def calc_bb_pctb(closes, n=20, width=2):
    """布林 %B =（收盤 − 下軌）÷（上軌 − 下軌），軌道為 n 日均線 ± width 個母體標準差。"""
    if len(closes) < n:
        return None
    win = closes[-n:]
    mean = sum(win) / n
    sd = (sum((c - mean) ** 2 for c in win) / n) ** 0.5
    if sd <= 1e-9:
        return None
    return round((closes[-1] - (mean - width * sd)) / (2 * width * sd), 2)


def load_volumes(root=ROOT):
    """{代號: {YYYYMMDD: 成交股數}}，取自上市個股與台股 ETF 的行情月份檔。"""
    return {sym: {r[0].replace("-", ""): r[5] for r in rows if r[5] is not None}
            for domain in ("tw-stock-twse", "tw-etf")
            for sym, rows in price_history.load_rows(domain, root).items()}


def merge_volumes(snapshot, monthly):
    """以月份檔為準；月份檔還沒有的日期用當日快照補。

    每日排程先算指標、後寫月份檔，只讀月份檔會讓最新一天永遠缺量（量比全空）。
    """
    return {sym: {**snapshot.get(sym, {}), **monthly.get(sym, {})} for sym in {*snapshot, *monthly}}


def calc_vol_ratio(rows, vols, n=20):
    """量比 = 最新一日成交股數 ÷ 前 n 個交易日平均。任一天缺量即為 None，不估算。"""
    if len(rows) < n + 1:
        return None
    values = [vols.get(str(r[0]).replace("-", "")) for r in rows[-(n + 1):]]
    if any(v is None for v in values):
        return None
    avg = sum(values[:-1]) / n
    return round(values[-1] / avg, 2) if avg > 0 else None


def calc_chg(rows, days):
    """區間漲跌幅（%）：最新收盤 vs 不晚於「最新日 - days 個日曆天」的最近一個交易日收盤。
    rows 為 (date, open, high, low, close)，已依日期由舊到新排序。
    找不到基準日（歷史不足）回傳 None，不推測、不補 0。"""
    if len(rows) < 2:
        return None
    latest = cp._parse_date(rows[-1][0])
    target = latest - dt.timedelta(days=days)
    base = None
    for r in rows:
        if cp._parse_date(r[0]) <= target:
            base = r[4]
    if base is None or base == 0:
        return None
    return round((rows[-1][4] - base) / base * 100, 2)


# 報酬期間（日曆天）：1 月 30、3 月 91、6 月 182、1 年 365、2 年 730、3 年 1095
def calc_chg_1m(rows):
    return calc_chg(rows, 30)


def calc_chg_1y(rows):
    return calc_chg(rows, 365)


# chg_2y/chg_3y：2026-12-09（Ivan 需求「計算到 3 年」）——B 尾債券 ETF 經 yfinance 歷史
# 回補併入 data/kline/ 後已有 3 年序列（回補原檔已退役）；
# 一般標的 history（2025-08 起）滿 2/3 年後自然有值。
# Phase 2（2026-12-09 Ivan 定案）：chg_1y/chg_3y 自日曆天（365/1095）移至交易日口徑
# （250/750 筆有效收盤）——CHG_PERIODS 僅剩既有日曆天欄位（chg_1m/3m/6m/2y，美股等依賴方未遷移）。
CHG_PERIODS = {"chg_1m": 30, "chg_3m": 91, "chg_6m": 182, "chg_2y": 730}

# 交易日口徑（Phase 2 單一來源＝compute_periods.TRADING_DAY_PERIODS，全站統一）——
# 以有效收盤筆數計，跨市場連續假期／停牌自動回溯（None 不佔筆數）。
# 語意（Phase 1 定案）：chg_N% = (最新有效收盤 ÷ 含最新在內的第 N 筆有效收盤 − 1)×100
# ——基準=第 N 筆，不是第 N+1 筆（PR #67 的 -(N+1) 語意自此退役，全站重算）。
# 5D 一週、20D 一月、60D 三月、120D 半年、180D 九個月、5Y/10Y 定義見共用模組（資料累積後自動有值）。
# Phase 2 修正（Ivan）：筆數不再手動複製——由共用模組 TRADING_DAY_PERIODS 產生映射；
# _CHG_TD_LABELS 明確圈定本階段正式寫入 stocks.json 的期間範圍（5Y/10Y 僅在共用模組
# 定義、待資料累積，不得提前寫入正式 JSON）。
_CHG_TD_LABELS = ("5D", "20D", "60D", "120D", "180D", "1Y", "3Y")
_CHG_TD_FIELD = {"5D": "chg_5d", "20D": "chg_20d", "60D": "chg_60d", "120D": "chg_120d",
                 "180D": "chg_180d", "1Y": "chg_1y", "3Y": "chg_3y"}
CHG_TD_PERIODS = {_CHG_TD_FIELD[_l]: cp.TRADING_DAY_PERIODS[_l] for _l in _CHG_TD_LABELS}


def calc_chg_td(rows, n):
    """交易日口徑區間漲跌幅（%）：最新有效收盤 vs 含最新在內的第 n 筆有效收盤。

    Phase 2（2026-12-09 Ivan 定案）：本函式為 compute_periods.calc_chg_td 的轉接——
    單一來源語意（基準=第 n 筆含最新，非第 n+1 筆；跨市場連假/停牌 None 不佔筆數；
    排除 NaN/Infinity/<=0、重複日期去重、防禦性排序）。
    有效筆數不足 n 筆 → None（不推測、不補 0、不用日曆日湊數）。"""
    return cp.calc_chg_td(rows, n)


def calc_ytd(rows):
    """年初至今漲跌幅（%）：最新收盤 vs 前一年度最後一筆有效收盤。

    委派 compute_periods.calc_ytd（單一來源，與美股相同）；當年才掛牌 → None。"""
    return cp.calc_ytd(rows)


def calc_pos52(rows):
    """52 週位階：以最近約一年的收盤價算最高/最低，將目前收盤落在 5 個等寬區間之一（1~5）。
    歷史覆蓋不足 300 天（例如新上市）回傳 None，不推測。"""
    empty = {"pos52w_level": None}
    if len(rows) < 2:
        return empty
    last = cp._parse_date(rows[-1][0])
    cutoff = last - dt.timedelta(days=365)
    win = [r for r in rows if cp._parse_date(r[0]) > cutoff]
    if not win:
        return empty
    first = cp._parse_date(win[0][0])
    if (last - first).days < 300:
        return empty
    closes = [r[4] for r in win]
    hi, lo, cur = max(closes), min(closes), closes[-1]
    if hi == lo:
        level = 3
    else:
        pos = (cur - lo) / (hi - lo)
        level = min(int(pos * 5), 4) + 1  # 0-20%→1, 20-40%→2, 40-60%→3, 60-80%→4, 80-100%→5
    return {"pos52w_level": level}


def add_indicators(row, rows, vols, actions):
    """把一檔標的的期間漲跌幅與技術指標寫進 row；rows 為 (date, open, high, low, close)。

    回傳套用到序列上的公司行為（沒有則為 None）。stocks.json 與新架構的總表共用這一份算法。
    """
    sym = row.get("sym")
    a0 = None
    # 公司行為還原：事件日（含）之後為新價，之前的 K 線 ÷ 倍數，讓指標連續。
    # 只在記憶體內還原，不改寫 data/kline/（前端仍顯示原始價＋已分割標註）。
    if rows:
        rows, applied = ca.adjust_rows(sym, rows, actions)
        # 只有真的除到列（事件落在序列內）才標記，否則不宣稱「已還原」
        a0 = next((a for a in applied if a.get("adjusted_rows")), None)
        if a0:
            row["adj"] = {"r": a0["ratio"], "d": a0["event_date"]}
        else:
            row.pop("adj", None)
    if not rows:
        row["ma5"] = row["ma10"] = row["ma20"] = row["ma30"] = None
        row["rsi14"] = None
        row["macd_dif"] = row["macd_dea"] = row["macd_hist"] = None
        row["kd_k"] = row["kd_d"] = None
        row["vol_ratio"] = row["bb_pctb"] = row["macd_cross"] = row["kd_cross"] = None
        for _k in CHG_PERIODS:
            row[_k] = None
        for _k in CHG_TD_PERIODS:
            row[_k] = None
        row["ytd"] = None
        row.update({"pos52w_level": None})
        return None

    closes = [r[4] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]

    for _k, _d in CHG_PERIODS.items():
        row[_k] = calc_chg(rows, _d)
    for _k, _n in CHG_TD_PERIODS.items():
        row[_k] = calc_chg_td(rows, _n)
    row["ytd"] = calc_ytd(rows)
    row.update(calc_pos52(rows))
    row["ma5"] = sma(closes, 5)
    row["ma10"] = sma(closes, 10)
    row["ma20"] = sma(closes, 20)
    row["ma30"] = sma(closes, 30)
    row["rsi14"] = calc_rsi(closes, 14) if len(closes) >= MIN_FOR_RSI else None
    macd = macd_series(closes)
    row["macd_dif"], row["macd_dea"], row["macd_hist"] = calc_macd(closes, macd)
    row["macd_cross"] = cross(*macd)
    kd = kd_series(highs, lows, closes, 9)
    row["kd_k"], row["kd_d"] = calc_kd(highs, lows, closes, 9, kd)
    row["kd_cross"] = cross(*kd)
    row["bb_pctb"] = calc_bb_pctb(closes)
    # 量比的視窗若跨過分割／減資等事件，前後股數單位不同 → 不計算
    event = str(row["adj"]["d"]).replace("-", "") if row.get("adj") else ""
    crosses_event = len(rows) > 20 and str(rows[-21][0]).replace("-", "") < event <= str(rows[-1][0]).replace("-", "")
    row["vol_ratio"] = None if crosses_event else calc_vol_ratio(rows, vols)
    if row.get("price") is None:  # 當日沒有成交價：選股條件不可沿用舊序列的訊號
        row["vol_ratio"] = row["bb_pctb"] = row["macd_cross"] = row["kd_cross"] = None
    return a0


def main():
    _stocks_bytes_before = os.path.getsize(STOCKS_PATH)
    print(f"[compute_indicators] stocks.json before={_stocks_bytes_before} bytes")
    print("[compute_indicators] 讀取每日行情（月份檔）...")
    snapshot_volumes = {}
    series = load_series(volumes=snapshot_volumes)
    volumes = merge_volumes(snapshot_volumes, load_volumes())
    print(f"[compute_indicators] 取得 {len(series)} 檔股票的歷史序列（最多回溯 {LOOKBACK_DAYS} 個交易日）")

    # 公司行為（分割／反分割）：指標一律用**還原價**（事件日前的 K 線 ÷ 倍數），
    # 否則 00662 5 拆 1 會被 RSI／MA 當成「崩跌 80%」（2026-11-15 Ivan 指示）。
    # 未經確認的自動偵測（status=detected）不套用——避免把真實崩跌當分割還原掉。
    actions = ca.load_actions(root=ROOT)
    print(f"[compute_indicators] 已載入公司行為 {len(actions)} 筆（未確認的自動偵測不套用）")

    with open(STOCKS_PATH, encoding="utf-8") as f:
        stocks_doc = json.load(f)

    updated = 0
    adjusted_note = []
    for row in stocks_doc.get("stocks", []):
        sym = row.get("sym")
        rows = series.get(sym)
        # K 線檔可能比 history/（僅近一年）更長（回補的上市以來資料），取較長的一份算指標。
        # 不這樣做的話，history/ 只有 1~2 天的代號會被算成全部 null，把回補的指標蓋掉。
        krows = load_kline_rows(sym)
        if len(krows) > len(rows or []):
            rows = krows
        applied = add_indicators(row, rows, volumes.get(sym, {}), actions)
        if applied:
            adjusted_note.append(f"{sym} ÷{applied['ratio']:g}（{applied['event_date']}）")
        if rows:
            updated += 1

    # P0-1：ETF / 一般股票分類以官方 ETF 清單為唯一依據（data/etf-meta.json）。
    # 清單內 → etf；代號像 ETF（00 開頭）但不在清單 → unverified（待確認，不計入 ETF 也不計入一般股）；其餘 → stock
    etf_official = set()
    try:
        etf_official = {e["sym"] for e in json.load(open(os.path.join(ROOT, "data", "etf-meta.json"), encoding="utf-8")).get("etfs", [])}
        _sp = os.path.join(ROOT, "data", "etf-supplement.json")
        if os.path.exists(_sp):
            etf_official |= {e["sym"] for e in json.load(open(_sp, encoding="utf-8")).get("etfs", [])}
    except (OSError, json.JSONDecodeError):
        pass
    for row in stocks_doc.get("stocks", []):
        sym = str(row.get("sym", "")).strip().upper()
        sec = scope_rules.classify_security(sym, etf_official)
        row["security_type"] = sec
        row.pop("is_etf", None)  # 與 security_type 重複，不寫入 stocks.json（單檔大小預算）

    # 規矩：只留 上市一般股票 / 上市 ETF / 上櫃 ETF；特別股、DR、受益證券、ETN、權證等（other）一律不收
    _before = len(stocks_doc.get("stocks", []))
    stocks_doc["stocks"] = [r for r in stocks_doc.get("stocks", []) if r.get("security_type") != "other"]
    if len(stocks_doc["stocks"]) != _before:
        print(f"[compute_indicators] 移除其他證券 {_before - len(stocks_doc['stocks'])} 筆（本站不收特別股等）")

    # 上面會改變檔數（移除 other 類），所以 meta 必須一起重算——否則 meta.count／sources／
    # price_asof_counts 會與實際陣列脫節（2026-11-10 實測：清掉 4 檔 DR 後 meta.count 仍停在 1448）。
    # 邏輯與 fetch_data.recompute_meta() 相同（tests 有 count／sources 一致性檢查）。
    _s = stocks_doc.get("stocks", [])
    _meta = stocks_doc.setdefault("meta", {})
    _src, _pa = {}, {}
    for _r in _s:
        _src[_r.get("source")] = _src.get(_r.get("source"), 0) + 1
        _pa[_r.get("price_asof")] = _pa.get(_r.get("price_asof"), 0) + 1
    _meta["count"], _meta["sources"], _meta["price_asof_counts"] = len(_s), _src, _pa

    # Option A 瘦身：省略 null 欄位（每筆 row 移除 None 值），但保留 QA gate
    # 強制要求的必備欄位 {sym, name, price, open, high, low, volume}，避免
    # 停牌股因 price 為 null 而導致缺漏欄位 BLOCK DEPLOY。
    REQUIRED = ("sym", "name", "price", "open", "high", "low", "volume")
    stocks_doc["stocks"] = [{k: v for k, v in r.items() if v is not None or k in REQUIRED}
                            for r in stocks_doc.get("stocks", [])]

    with open(STOCKS_PATH, "w", encoding="utf-8") as f:
        json.dump(stocks_doc, f, ensure_ascii=False, indent=None, separators=(",", ":"))

    _stocks_bytes_after = os.path.getsize(STOCKS_PATH)
    print(
        f"[compute_indicators] stocks.json after={_stocks_bytes_after} bytes "
        f"delta={_stocks_bytes_after - _stocks_bytes_before:+d} bytes"
    )
    print(f"[compute_indicators] 已為 {updated} 檔股票寫入 MA/RSI/MACD/KD 欄位（資料不足者為 null）")
    if adjusted_note:
        print(f"[compute_indicators] 使用還原價（公司行為）{len(adjusted_note)} 檔：{'、'.join(adjusted_note)}")


if __name__ == "__main__":
    main()

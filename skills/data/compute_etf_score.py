#!/usr/bin/env python3
"""ETF 指標與 ETF Score v1.0（Build-Time，只讀 data/ 既有檔案，不連網）。

輸出 data/tw-etf/summary/tw-etf-score.json 與 data/us-etf/summary/us-etf-score.json：
只存最新一份（整檔覆寫、一檔一行），台股與美股分開排名、分開存。

指標（一律用含息還原價）：
  ret_20d/60d/120d/250d  站內同口徑：含最新一筆在內的第 N 筆為基準（compute_periods）
  ma20/ma50/ma200、rsi14、macd_dif/dea/hist
  avg_amount_20d         20 日平均成交金額＝原始收盤 × 成交量（估算；台股 TWD、美股 USD）
  vol_20d                20 日日報酬標準差年化（%）
  mdd_1y                 近 250 筆最大回撤（%，≤0）

含息還原：
  行情  data/{tw-etf,us-etf}/market/ 月份檔（當天實際價格與成交量）。
  分割  台股用 data/corporate-actions.json（corporate_actions.adjust_rows）；美股用 corporate 月份檔。
  配息  corporate 月份檔的除息事件，除息日前價格 × (1 − 配息/前一日原始收盤)。

資料不足一律 null 並列在 missing，不補值；任一計分所需指標缺漏即不給總分。

用法：python3 skills/data/compute_etf_score.py [--root DIR]
"""
import argparse
import datetime as dt
import glob
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compute_indicators as ci  # noqa: E402  # sma／RSI／EMA 與站內同算式
import compute_periods as cp  # noqa: E402  # 期間報酬單一來源
import corporate_actions as ca  # noqa: E402
import price_history  # noqa: E402  # 月份檔讀取
import stock_list  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_RELS = {m: os.path.join("data", d, "summary", f"{d}-score.json") for m, d in (("TW", "tw-etf"), ("US", "us-etf"))}

YEAR_ROWS = 250          # 站內「1 年」＝250 筆有效收盤
STALE_DAYS = 7           # 最後一筆落後同市場最新日期超過此天數 → 不評分
TW_GAP_LIMIT = 0.11      # 國內成分 ETF 有 10% 漲跌幅限制；超過代表還原資料有缺
TW_DOMESTIC_SHARE = 0.7  # 持股權重中台股個股達此比例才視為國內成分
BIG_JUMP = 0.15          # 其他 ETF 單日超過此幅度只加註，仍評分
MIN_GROUP = 5            # 同類可評分檔數少於此值不排名
RETURNS = (("ret_20d", 20), ("ret_60d", 60), ("ret_120d", 120), ("ret_250d", YEAR_ROWS))
MOMENTUM = {"ret_20d": 5, "ret_60d": 8, "ret_120d": 9, "ret_250d": 8}
TREND = (("收盤>MA20", 5), ("收盤>MA50", 5), ("收盤>MA200", 10), ("MA50>MA200", 5), ("MACD柱>0", 5))
LIQUIDITY = 15
VOL_POINTS, MDD_POINTS = 10, 15
METRICS = tuple(k for k, _ in RETURNS) + (
    "ma20", "ma50", "ma200", "rsi14", "macd_dif", "macd_dea", "macd_hist",
    "avg_amount_20d", "vol_20d", "mdd_1y")
SCORE_INPUTS = tuple(k for k, _ in RETURNS) + (
    "ma20", "ma50", "ma200", "macd_hist", "avg_amount_20d", "vol_20d", "mdd_1y")
GROUP_LABELS = {"equity": "股票型", "bond": "債券型"}  # 只有這兩類評分


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def tw_asset_class(sym, categories):
    cats = set(categories)
    if cats & {"leveraged", "inverse"}:
        return "leveraged"
    if sym.endswith("U"):
        return "futures"
    if "fx" in cats:          # 外幣交易單位：價格與成交金額幣別不同，不可與新台幣混排
        return "fx"
    if "balanced" in cats:
        return "balanced"
    if cats & {"bond", "active_bond"}:
        return "bond"
    return "equity" if cats else "unknown"


def us_asset_class(category):
    c = category or ""
    if not c:
        return "unknown"
    if c.startswith("Trading"):
        return "leveraged"
    if any(k in c for k in ("Bond", "Government", "Muni", "Inflation")):
        return "bond"
    if "Commodit" in c or "Digital Asset" in c:
        return "commodity"
    if "Allocation" in c:
        return "balanced"
    return "equity"


def domestic_symbols(root):
    """持股權重七成以上是台股個股的 ETF。海外成分沒有漲跌幅限制，不可用同一條規則。"""
    stocks = {s["sym"] for s in stock_list.load(root)["stocks"]
              if s.get("security_type") == "stock"}
    path = os.path.join(root, "data", "etf-holdings.json")
    holdings = _load(path).get("holdings", {}) if os.path.exists(path) else {}
    out = set()
    for sym, entry in holdings.items():
        weights = [(i[0], i[2]) for i in entry.get("items") or [] if _num(i[2])]
        total = sum(w for _, w in weights)
        if total > 0 and sum(w for c, w in weights if c in stocks) / total >= TW_DOMESTIC_SHARE:
            out.add(sym)
    return out


def jumps(dates, closes, limit):
    """近一年還原後單日漲跌超過 limit 的日期。"""
    tail = list(zip(dates, closes))[-YEAR_ROWS:]
    return [f"{d[:4]}-{d[4:6]}-{d[6:]}" for (_, a), (d, b) in zip(tail, tail[1:]) if abs(b / a - 1) > limit]


def dividend_adjust(adjusted, raw, dividends):
    """除息日前的價格 × (1 − 配息/除息前一日原始收盤)。

    adjusted／raw 為同日期序列：[(YYYYMMDD, close)]；dividends 為 [(YYYYMMDD, 現金)]。
    比例用原始價計算（無單位），因此與分割還原的先後順序無關。
    序列裡沒有除息日當天或之後的列（尚未除息）時不套用。"""
    out = [c for _, c in adjusted]
    dates = [d for d, _ in raw]
    for ex_date, cash in sorted(dividends):
        before = sum(1 for d in dates if d < ex_date)
        if before == 0 or before == len(dates) or not _num(cash):
            continue
        prev = raw[before - 1][1]
        if not 0 < cash < prev:
            continue
        factor = 1 - cash / prev
        for i in range(before):
            out[i] *= factor
    return out


def indicators(closes, raw_closes, volumes):
    """closes＝含息還原收盤（舊→新）；raw_closes／volumes 同長度，算成交金額用。"""
    m = dict.fromkeys(METRICS)
    for key, n in RETURNS:
        m[key] = cp.calc_chg_td_closes(closes, n)
    for n in (20, 50, 200):
        m[f"ma{n}"] = ci.sma(closes, n)
    if len(closes) >= ci.MIN_FOR_RSI:
        m["rsi14"] = ci.calc_rsi(closes, 14)
    if len(closes) >= ci.MIN_FOR_MACD:
        dif_series = [a - b for a, b in zip(ci.ema_series(closes, 12), ci.ema_series(closes, 26))]
        dea = ci.ema_series(dif_series, 9)[-1]
        m["macd_dif"] = round(dif_series[-1], 4)
        m["macd_dea"] = round(dea, 4)
        m["macd_hist"] = round(dif_series[-1] - dea, 4)
    if len(closes) >= 20 and all(_num(v) and v >= 0 for v in volumes[-20:]):
        m["avg_amount_20d"] = round(sum(c * v for c, v in zip(raw_closes[-20:], volumes[-20:])) / 20)
    if len(closes) >= 21:
        daily = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
        m["vol_20d"] = round(statistics.stdev(daily) * math.sqrt(252) * 100, 2)
    if len(closes) >= YEAR_ROWS:
        peak, worst = closes[-YEAR_ROWS], 0.0
        for c in closes[-YEAR_ROWS:]:
            peak = max(peak, c)
            worst = min(worst, c / peak - 1)
        m["mdd_1y"] = round(worst * 100, 2)
    return m


def _record(sym, market, name, asset_class, dates, closes, raw_closes, volumes):
    rec = {"sym": sym, "market": market, "name": name, "asset_class": asset_class,
           "as_of": f"{dates[-1][:4]}-{dates[-1][4:6]}-{dates[-1][6:]}" if dates else None,
           "rows": len(closes)}
    rec.update(indicators(closes, raw_closes, volumes) if closes else dict.fromkeys(METRICS))
    rec["missing"] = [k for k in METRICS if rec[k] is None]
    rec["_last_close"] = closes[-1] if closes else None
    return rec


def etf_events(domain, root):
    """corporate 月份檔 → ({代號: [(除息日, 每單位現金)]}, {代號: [(分割日, 股數倍率)]})。"""
    dividends, splits = {}, {}
    for fp in sorted(glob.glob(os.path.join(root, "data", domain, "corporate", "*.json"))):
        doc = _load(fp)
        col = {c: i for i, c in enumerate(doc["columns"])}
        for e in doc["events"]:
            kind = e[col["event_type"]]
            target = dividends if kind == "dividend" else splits if kind in ("split", "adjustment") else None
            if target is not None:
                target.setdefault(e[col["symbol"]], {})[e[col["event_date"]].replace("-", "")] = e[col["value"]]
    return ({s: list(d.items()) for s, d in dividends.items()},
            {s: list(d.items()) for s, d in splits.items()})


def etf_rows(domain, root):
    """行情月份檔 → {代號: [(YYYYMMDD, 開, 高, 低, 收, 成交量)]}，實際成交價，只收有收盤價的列。"""
    return {sym: [(r[0].replace("-", ""), *r[1:]) for r in rows if _num(r[4]) and r[4] > 0]
            for sym, rows in price_history.load_rows(domain, root).items()}


def split_adjust(raw, splits):
    """分割日前的價格 ÷ 股數倍率（美股；台股走公司行為登記表）。"""
    out = []
    for date, close in raw:
        for day, ratio in splits:
            if date < day and _num(ratio) and ratio > 0:
                close /= ratio
        out.append((date, close))
    return out


def tw_records(root):
    meta = _load(os.path.join(root, "data", "etf-meta.json"))["etfs"]
    cats = {e["sym"]: e.get("categories") or []
            for e in _load(os.path.join(root, "data", "etf-classified.json"))["etfs"]}
    actions = ca.load_actions(root=root)
    series, (dividends, _) = etf_rows("tw-etf", root), etf_events("tw-etf", root)
    domestic = domestic_symbols(root)
    records = []
    for e in meta:
        sym = e["sym"]
        rows = series.get(sym, [])
        dates = [r[0] for r in rows]
        raw = [(r[0], r[4]) for r in rows]
        split_rows = ca.adjust_rows(sym, [r[:5] for r in rows], actions)[0] if rows else []
        closes = dividend_adjust([(r[0], r[4]) for r in split_rows], raw, dividends.get(sym, []))
        asset = tw_asset_class(sym, cats.get(sym, []))
        rec = _record(sym, "TW", e.get("name"), asset, dates, closes,
                      [c for _, c in raw], [r[5] for r in rows])
        if asset == "equity":
            if sym in domestic:
                rec["price_gaps"] = jumps(dates, closes, TW_GAP_LIMIT) or None
            else:
                rec["price_jumps"] = jumps(dates, closes, BIG_JUMP) or None
        records.append(rec)
    return records


def us_records(root):
    series, (dividends, splits) = etf_rows("us-etf", root), etf_events("us-etf", root)
    records = []
    for e in _load(os.path.join(root, "data", "us", "us-etfs.json"))["etfs"]:
        sym = e["sym"]
        rows = series.get(sym, [])
        dates = [r[0] for r in rows]
        raw = [(r[0], r[4]) for r in rows]
        closes = dividend_adjust(split_adjust(raw, splits.get(sym, [])), raw, dividends.get(sym, []))
        raw_closes, volumes = [c for _, c in raw], [r[5] for r in rows]
        rec = _record(sym, "US", e.get("name"), us_asset_class(e.get("category")), dates, closes,
                      raw_closes, volumes)
        # 收盤後第一輪抓取時，來源常還沒有當天成交量：成交金額改用前 20 個完整交易日
        if volumes and volumes[-1] is None:
            rec["avg_amount_20d"] = indicators(closes[:-1], raw_closes[:-1], volumes[:-1])["avg_amount_20d"]
            rec["missing"] = [k for k in METRICS if rec[k] is None]
        records.append(rec)
    return records


def percentile(value, values):
    """value 在 values（含自己）中的百分位 0~1；同值給相同分數。"""
    below = sum(v < value for v in values)
    ties = sum(v == value for v in values) - 1
    return (below + ties / 2) / (len(values) - 1)


def score(records):
    """就地寫入 status、四項分數、總分、同類名次與五級（A~E）。"""
    latest = {}
    for r in records:
        if r["as_of"]:
            latest[r["market"]] = max(latest.get(r["market"], ""), r["as_of"])
    groups = {}
    for r in records:
        for k in ("score_trend", "score_momentum", "score_liquidity", "score_stability",
                  "score", "rank", "grade", "group_size"):
            r[k] = None
        stale = (r["as_of"] is None
                 or (dt.date.fromisoformat(latest[r["market"]])
                     - dt.date.fromisoformat(r["as_of"])).days > STALE_DAYS)
        if r["asset_class"] not in GROUP_LABELS:
            r["status"] = "not_scored"
        elif stale:
            r["status"] = "stale"
        elif r.get("price_gaps"):
            r["status"] = "price_gap"
        elif any(r[k] is None for k in SCORE_INPUTS):
            r["status"] = "insufficient"
        else:
            r["status"] = "ok"
            groups.setdefault((r["market"], r["asset_class"]), []).append(r)

    for members in groups.values():
        if len(members) < MIN_GROUP:
            for r in members:
                r["status"] = "not_scored"
            continue
        column = {k: [r[k] for r in members] for k in (*MOMENTUM, "avg_amount_20d", "vol_20d", "mdd_1y")}
        low_vol = [-v for v in column["vol_20d"]]
        for r in members:
            last = r["_last_close"]
            passed = (last > r["ma20"], last > r["ma50"], last > r["ma200"],
                      r["ma50"] > r["ma200"], r["macd_hist"] > 0)
            trend = sum(points for (_, points), ok in zip(TREND, passed) if ok)
            momentum = sum(p * percentile(r[k], column[k]) for k, p in MOMENTUM.items())
            liquidity = LIQUIDITY * percentile(r["avg_amount_20d"], column["avg_amount_20d"])
            stability = (VOL_POINTS * percentile(-r["vol_20d"], low_vol)
                         + MDD_POINTS * percentile(r["mdd_1y"], column["mdd_1y"]))
            r["score_trend"] = trend
            r["score_momentum"] = round(momentum, 1)
            r["score_liquidity"] = round(liquidity, 1)
            r["score_stability"] = round(stability, 1)
            r["score"] = round(trend + momentum + liquidity + stability, 1)
        totals = [r["score"] for r in members]
        for r in members:
            r["rank"] = 1 + sum(t > r["score"] for t in totals)
            r["group_size"] = len(members)
            r["grade"] = "ABCDE"[(r["rank"] - 1) * 5 // len(members)]
    for r in records:
        r.pop("_last_close", None)
    return records


def build(root=ROOT):
    records = score(tw_records(root) + us_records(root))
    as_of, counts = {}, {}
    for r in records:
        m = r["market"]
        if r["as_of"]:
            as_of[m] = max(as_of.get(m, ""), r["as_of"])
        c = counts.setdefault(m, {})
        c[r["status"]] = c.get(r["status"], 0) + 1
    meta = {
        "schema_version": "1.0.0",
        "score_version": "ETF Score v1.0",
        "as_of": as_of,
        "counts": counts,
        "year_rows": YEAR_ROWS,
        "price_basis": "含息還原",
        "groups": GROUP_LABELS,
        "weights": {
            "trend": dict(TREND),
            "momentum_percentile": MOMENTUM,
            "liquidity_percentile": LIQUIDITY,
            "stability_percentile": {"vol_20d_low": VOL_POINTS, "mdd_1y_small": MDD_POINTS},
        },
        "grade": "同市場同類依名次每 20% 一級（A~E）",
        "note": "avg_amount_20d 為原始收盤×成交量估算；資料不足不給總分；RSI14 只供顯示與篩選。",
    }
    return {"meta": meta, "etfs": records}


def dump(doc):
    """一檔一行，讓版本庫只記錄有變動的列。"""
    compact = {"ensure_ascii": False, "separators": (",", ":"), "allow_nan": False}
    lines = ",\n".join(json.dumps(r, **compact) for r in doc["etfs"])
    return '{"meta":%s,\n"etfs":[\n%s\n]}\n' % (json.dumps(doc["meta"], **compact), lines)


def split(doc, market):
    """單一市場的那一份；meta 的 as_of、counts 只留該市場。"""
    meta = {**doc["meta"], **{k: {market: v} for k in ("as_of", "counts") if (v := doc["meta"][k].get(market)) is not None}}
    return {"meta": meta, "etfs": [r for r in doc["etfs"] if r["market"] == market]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="ETF 指標與評分")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)
    doc = build(args.root)
    for market, rel in OUT_RELS.items():
        path = os.path.join(args.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(dump(split(doc, market)))
        os.replace(path + ".tmp", path)
    print(f"[etf-score] {len(doc['etfs'])} 檔；{doc['meta']['counts']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

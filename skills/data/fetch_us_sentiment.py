#!/usr/bin/env python3
"""美股恐懼與貪婪（本站自算）→ data/global-market/sentiment/global-market-sentiment-YYYY-MM.json

不是 CNN 的指數：CNN 不提供程式讀取，因此用免費行情自行計算，網頁上必須標明「本站自算」。
每天 5 項指標，各取「在最近 250 個交易日中的百分位」（0～100，越高越貪婪），平均後就是當天分數：
  momentum    標普 500 相對 125 日均線
  volatility  VIX 相對 50 日均線（反向：VIX 越低分數越高）
  safe_haven  股票（SPY）減長天期公債（TLT）的 20 日報酬
  junk_bond   高收益債（HYG）減投資等級債（LQD）的 20 日報酬
  breadth     標普 500 等權重（RSP）減市值加權（SPY）的 20 日報酬
任何一項行情缺漏就中止並保留既有檔案，不以較少的指標計分。

用法：python skills/data/fetch_us_sentiment.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rolling_month  # noqa: E402
from fetch_global_history import fetch_range, latest_valid_trading_date  # noqa: E402

SYMBOL = "us_fear_greed"
TICKERS = ("^GSPC", "^VIX", "SPY", "TLT", "HYG", "LQD", "RSP")
COMPONENTS = ("momentum", "volatility", "safe_haven", "junk_bond", "breadth")
KEEP_DAYS, RANK_DAYS, TREND_DAYS, VIX_DAYS, RETURN_DAYS = 30, 250, 125, 50, 20
NEED_DAYS = KEEP_DAYS + RANK_DAYS + TREND_DAYS
MAX_DROPPED = 3  # 個別標的偶爾少一天行情時，可以略過的天數
SOURCE = "本站以 yfinance 行情自算（不是 CNN 的指數）"
NOTE = "score 為 5 項指標百分位（0～100）的平均，vix 為當天收盤。每個月份檔都含最近 30 個交易日；算法見 fetch_us_sentiment.py。"


def percentile(values, i):
    """第 i 天的值在最近 250 個交易日（含當天）的百分位。"""
    window = values[i - RANK_DAYS + 1:i + 1]
    return 100 * sum(v <= values[i] for v in window) / RANK_DAYS


def aligned_closes(closes, last):
    """{代號: {date: 收盤}} → (日期, {代號: [收盤]})，以標普 500 的交易日為準。"""
    sessions = sorted(d for d in closes["^GSPC"] if d <= last)
    days = [d for d in sessions if all(closes[t].get(d, 0) > 0 for t in TICKERS)]
    if not days or days[-1] != last:
        raise ValueError(f"{last} 的行情不完整")
    dropped = [d for d in sessions[-NEED_DAYS:] if d not in set(days)]
    if len(dropped) > MAX_DROPPED:
        raise ValueError(f"缺少行情的交易日過多：{[d.isoformat() for d in dropped[:5]]}")
    if len(days) < NEED_DAYS:
        raise ValueError(f"只有 {len(days)} 個交易日，需要 {NEED_DAYS} 個")
    return days, {t: [closes[t][d] for d in days] for t in TICKERS}


def score_rows(closes, last):
    """最近 30 個交易日的分數，舊的在前。"""
    days, p = aligned_closes(closes, last)
    first = TREND_DAYS - 1

    def versus_average(values, i, n):
        return values[i] / (sum(values[i - n + 1:i + 1]) / n) - 1

    def excess(a, b, i):
        return p[a][i] / p[a][i - RETURN_DAYS] - p[b][i] / p[b][i - RETURN_DAYS]

    formulas = {
        "momentum": lambda i: versus_average(p["^GSPC"], i, TREND_DAYS),
        "volatility": lambda i: -versus_average(p["^VIX"], i, VIX_DAYS),
        "safe_haven": lambda i: excess("SPY", "TLT", i),
        "junk_bond": lambda i: excess("HYG", "LQD", i),
        "breadth": lambda i: excess("RSP", "SPY", i),
    }
    raw = {name: [formulas[name](i) for i in range(first, len(days))] for name in COMPONENTS}
    rows = []
    for i in range(len(days) - KEEP_DAYS, len(days)):
        parts = {name: round(percentile(raw[name], i - first), 1) for name in COMPONENTS}
        rows.append({"symbol": SYMBOL, "date": days[i].isoformat(), "score": round(sum(parts.values()) / len(parts), 1),
                     **parts, "vix": round(p["^VIX"][i], 2)})
    return rows


def main():
    try:
        last = latest_valid_trading_date()
        rows = score_rows(fetch_range(TICKERS, last - dt.timedelta(days=NEED_DAYS * 8 // 5), last), last)
    except (RuntimeError, ValueError, KeyError, OSError) as e:
        print(f"[us-sentiment] 計算失敗，保留既有資料：{e}", file=sys.stderr)
        return 1
    status = rolling_month.save("sentiment", rows, source=SOURCE, note=NOTE)
    print(f"[us-sentiment] {status}：{rows[-1]['date']} {rows[-1]['score']} 分")
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())

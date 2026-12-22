#!/usr/bin/env python3
"""美股一年 K 緿下載（Phase 8B P2，2026-11-29）——531 個股＋120 ETF。

口徑（Phase 8B 小批量驗收）：
- yfinance auto_adjust=False：Adj Close 與 Close 分離，第 7 欄 adj_close；
- 美股交易日（美東），新上市標的自上市日起（period=1y）；
- 增量更新：檔案 as_of 已達最新美東交易日 → 跳過（可中斷續跑）；
- 官方來源缺失保留（空 df 記 evidence，不填假資料）。

用法：python3 skills/data/fetch_us_kline.py [--limit N] [--sleep 0.3]
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(ROOT, "data", "us")
PROG = os.path.join(ROOT, "data", "digest", "us-kline-progress.json")


def _last_us_trading_day():
    """最近已完成美股交易日（美東 16:00 收盤，未收盤不算完成）。"""
    try:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo("America/New_York"))
    except ImportError:
        now = dt.datetime.utcnow()
    d = now.date()
    if now.hour < 16:  # 收盤前：不要求當日
        d = d - dt.timedelta(days=1)
    while d.weekday() >= 5:  # 週末回推（美國假日白跑一次冪等，與台股策略一致）
        d = d - dt.timedelta(days=1)
    return d.isoformat()


def _load_json(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return default



def _finite_float(value):
    """轉為有限數；NaN/±inf/不可轉換值一律視為缺值，不得寫進 JSON。"""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _build_rows(df, existing_rows=None, last_day=None):
    """整理 yfinance K 線；不完整 OHLC 不新增，且保留同日既有有效列。
    晚於 last_day（最近已完成交易日）的列是盤中暫存價，一律不收。"""
    old_by_date = {
        str(row[0]): list(row)
        for row in (existing_rows or [])
        if isinstance(row, list) and len(row) >= 5 and row[0]
    }
    rows = []
    rejected_ohlc = 0
    for idx, record in df.iterrows():
        day = str(idx)[:10]
        if last_day and day > last_day:
            continue
        ohlc = [_finite_float(record[key]) for key in ("Open", "High", "Low", "Close")]
        old = old_by_date.get(day)
        if any(value is None for value in ohlc):
            rejected_ohlc += 1
            # 來源本輪缺 OHLC 時，只能沿用同日既有且有效的 OHLC；不得補 0 或猜值。
            if old and all(_finite_float(value) is not None for value in old[1:5]):
                safe_old = list(old)
                for pos in (5, 6):
                    if pos < len(safe_old) and _finite_float(safe_old[pos]) is None:
                        safe_old[pos] = None
                rows.append(safe_old)
            continue

        volume = _finite_float(record["Volume"])
        adj_close = _finite_float(record["Adj Close"])
        # 非 OHLC 欄位缺值時，保留同日既有有效值；沒有舊值則明確存 null。
        if volume is None and old and len(old) > 5 and _finite_float(old[5]) is not None:
            volume = old[5]
        if adj_close is None and old and len(old) > 6 and _finite_float(old[6]) is not None:
            adj_close = old[6]
        rows.append([day, *ohlc, volume, adj_close])
    return rows, rejected_ohlc


def main(argv=None):
    ap = argparse.ArgumentParser(description="美股一年 K 緿下載（增量）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.3, help="單檔間隔秒（yfinance 無嚴格限流）")
    a = ap.parse_args(argv)
    try:
        import yfinance as yf
    except ImportError:
        print("[us-kline] yfinance 未安裝，跳過（CI 環境需 requirements 含 yfinance）")
        return 0
    import warnings
    warnings.filterwarnings("ignore")

    us = _load_json(os.path.join(DATA, "us-stocks.json"), {})
    ue = _load_json(os.path.join(DATA, "us-etfs.json"), {})

    def pool(doc):
        items = doc.get("stocks") or doc.get("etfs") or doc.get("data") or []
        return [(x.get("sym") or x.get("symbol"), x.get("name", ""))
                for x in items if isinstance(x, dict) and (x.get("sym") or x.get("symbol"))]

    universe = pool(us) + pool(ue)
    if a.limit:
        universe = universe[:a.limit]
    target_day = _last_us_trading_day()
    os.makedirs(os.path.join(DATA, "kline"), exist_ok=True)
    done = set((_load_json(PROG, {}) or {}).get("done", []))

    added = skipped = empty = 0
    t0 = time.time()
    for i, (sym, name) in enumerate(universe):
        p = os.path.join(DATA, "kline", f"{sym}.json")
        doc = _load_json(p, None)
        # 增量：已達最近完成交易日 → 跳過
        if doc and doc.get("as_of", "") >= target_day:
            skipped += 1
            done.add(sym)
            continue
        try:
            df = yf.download(sym, period="1y", auto_adjust=False, progress=False, threads=False)
            if df is None or df.empty:
                empty += 1
                done.add(sym)
                continue
            if isinstance(df.columns, __import__("pandas").MultiIndex):
                df.columns = [c[0] for c in df.columns]
            rows, rejected_ohlc = _build_rows(df, (doc or {}).get("rows", []), target_day)
            if rejected_ohlc:
                print(f"[us-kline] {sym}: 排除 {rejected_ohlc} 筆非有限／缺漏 OHLC；"
                      "同日有舊有效列則保留，無舊值不新增")
            if not rows:
                empty += 1
                done.add(sym)
                print(f"[us-kline] {sym}: 無可用 OHLC 列，保留既有檔案")
                continue
            out = {"sym": sym, "name": name, "schema_version": "1.0.0",
                   "as_of": rows[-1][0], "rows_count": len(rows), "rows": rows,
                   "source": "yfinance(auto_adjust=False)——AdjClose 第7欄分離，未調整口徑",
                   "note": "美股交易日（美東），新上市標的自上市日起"}
            tmp = p + ".tmp"
            json.dump(out, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, p)
            added += 1
            done.add(sym)
        except Exception as e:  # noqa: BLE001
            empty += 1
        time.sleep(a.sleep)
        if (i + 1) % 150 == 0:
            print(f"  進度 {i+1}/{len(universe)}｜新增 {added}｜跳過 {skipped}｜{time.time()-t0:.0f}s")
    prog_dir = os.path.dirname(PROG)
    if prog_dir:
        os.makedirs(prog_dir, exist_ok=True)
    json.dump({"done": sorted(done), "target_day": target_day,
               "performed_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")},
              open(PROG, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"[us-kline] 新增/更新 {added}｜已最新跳過 {skipped}｜空/錯 {empty}｜目標交易日 {target_day}｜{time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

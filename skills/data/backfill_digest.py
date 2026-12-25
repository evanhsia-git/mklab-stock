#!/usr/bin/env python3
"""補上缺少的每日摘要：build_digest.py 只產生最新一天，更新沒跑成的交易日由這裡回補。

- 缺整天摘要：以證交所 MI_INDEX 指定日行情重算大盤、漲跌幅前 5 名與產業平均，標記 backfilled。
- 已有摘要、只缺大盤：只補大盤，其他欄位不動，標記 market_backfilled。
- 綜合評分需要當日財報欄位，沒有留存，一律留空，不以現在的數字代替。
- 漲跌一律用官方漲跌價差；除權息、減資等「無比價」個股沒有官方漲跌，不列入。
- 產業分類與個股名稱取自目前的 stocks.json。
- 查不到或解析不了就跳過，下次執行再試；不影響當日更新。

用法：python skills/data/backfill_digest.py [--limit N]   （預設每次最多補 3 天）
"""
import argparse
import os
import statistics
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_digest as bd  # noqa: E402
import fetch_data as fd  # noqa: E402

LOOKBACK = 45      # 只檢查最近 45 個交易日
PAUSE = 3          # 證交所連續查詢間隔（秒）
SOURCE = "TWSE MI_INDEX"


def pending_days(as_of, calendar):
    """回傳 as_of 之前、最近 LOOKBACK 個交易日中，缺摘要或缺大盤的 [(日期, 既有摘要或 None)]，新到舊。"""
    out = []
    for day in sorted((d for d in calendar if d < as_of), reverse=True)[:LOOKBACK]:
        old = bd.load_month(bd.month_path(day))["digests"].get(day.replace("-", ""))
        if old is None or not old.get("market"):
            out.append((day, old))
    return out


def official_changes(rows):
    """官方漲跌價差 → {代號: 漲跌%}，算法與 fetch_data 的每日更新相同。"""
    out = {}
    for r in rows:
        close, diff = r.get("ClosingPrice"), r.get("Change")
        if close and close > 0 and diff is not None and close - diff > 0:
            out[r["Code"]] = round(diff / (close - diff) * 100, 2)
    return out


def rebuild(day, market, rows, stocks):
    chg = official_changes(rows)
    members = [{"sym": s["sym"], "name": s.get("name"), "chg": chg[s["sym"]], "ind": s.get("ind")}
               for s in stocks if s.get("security_type") == "stock" and s["sym"] in chg]
    if not members:
        return None
    by_industry = {}
    for m in members:
        if m["ind"]:
            by_industry.setdefault(m["ind"], []).append(m["chg"])
    industries = sorted(({"nm": nm, "chg": round(statistics.mean(v), 2)} for nm, v in sorted(by_industry.items())),
                        key=lambda i: i["chg"], reverse=True)
    pick = [{k: m[k] for k in ("sym", "name", "chg")} for m in members]
    return {
        "date": day,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "backfilled": True,
        "backfill_source": SOURCE,
        "market": market,
        "top_gainers": sorted(pick, key=lambda s: s["chg"], reverse=True)[:5],
        "top_losers": sorted(pick, key=lambda s: s["chg"])[:5],
        "top_score": [],
        "industry_top": industries[:3],
        "industry_bottom": industries[-3:][::-1],
    }


def fetch_market(day):
    taiex = fd._fetch_twse_taiex_close(day)
    return bd._market_summary_from_twii(taiex, day) if taiex else None


def backfill(day, old, stocks):
    """補一天；沒有取得官方資料時回傳 False，不寫入任何內容。"""
    market = fetch_market(day)
    if market is None:
        return False
    if old is not None:
        digest = {**old, "market": market, "market_backfilled": True}
    else:
        time.sleep(PAUSE)
        rows = fd._mi_index_rows(day)
        digest = rebuild(day, market, rows, stocks) if rows else None
        if digest is None:
            return False
    bd.save_digest(digest)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=3)
    limit = ap.parse_args().limit
    doc = bd.load_json("stocks.json") or {}
    as_of = (doc.get("meta") or {}).get("as_of")
    if not as_of:
        print("[backfill_digest] stocks.json 沒有日期，略過")
        return
    pending = pending_days(as_of, fd._load_trade_calendar_days())
    done = 0
    for day, old in pending[:limit]:
        try:
            ok = backfill(day, old, doc.get("stocks") or [])
        except Exception as e:  # 單日失敗不影響其他日期，下次再試
            print(f"::warning::[backfill_digest] {day} 補摘要失敗：{e}")
            ok = False
        done += ok
        print(f"[backfill_digest] {day} {'已補' if ok else '未補，下次再試'}")
        time.sleep(PAUSE)
    if done:
        bd.build_index()
        bd.build_rss()
    print(f"[backfill_digest] 待補 {len(pending)} 天，本次補 {done} 天")


if __name__ == "__main__":
    main()

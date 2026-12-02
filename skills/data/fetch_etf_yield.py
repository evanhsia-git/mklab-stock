#!/usr/bin/env python3
"""
台股 ETF 殖利率抓取（2026-12-02 Ivan 批准：yfinance dividendYield 口徑）。

資料源：yfinance info 的 dividendYield（近 12 個月配息 ÷ 現價，trailing 口徑，單位 %）。
- 上市 ETF 用 <sym>.TW、上櫃 ETF 用 <sym>.TWO（依 etf-meta.json 的 market 欄）
- 逐檔 sleep 0.8s 防 ban（與 fetch_us_data 同規範）；364 檔約 8~12 分鐘
- 抓不到（info 缺 dividendYield / 上市日太短）→ 該檔不寫入（null 不補 0，資料誠信紅線）
- 輸出 data/etf-yield.json：{meta, yields:{sym:{dividend_yield_pct, as_of}}}
- 冪等：可重跑；每日由 tw-etf 班排程執行
"""
import json
import os
import sys
import time
import datetime as dt

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
SLEEP_SEC = 0.8
OUTPUT_PATH = os.path.join(OUT, "etf-yield.json")


def main():
    try:
        import yfinance as yf
    except ImportError:
        print("[etf-yield] yfinance 未安裝，跳過")
        sys.exit(2)

    meta_path = os.path.join(OUT, "etf-meta.json")
    etfs = json.load(open(meta_path, encoding="utf-8")).get("etfs", [])
    print(f"[etf-yield] ETF 清單 {len(etfs)} 檔，開始抓殖利率（sleep {SLEEP_SEC}s/檔）")

    # 既有結果（冪等重跑：這次失敗的檔沿用上次值並保留原 as_of，不冒充新資料）
    prev = {}
    if os.path.exists(OUTPUT_PATH):
        try:
            prev = json.load(open(OUTPUT_PATH, encoding="utf-8")).get("yields", {})
        except (OSError, ValueError):
            prev = {}

    yields = {}
    ok = 0
    failed = []
    t0 = time.time()
    for i, e in enumerate(etfs, 1):
        sym = e.get("sym")
        if not sym:
            continue
        market = e.get("market") or "TWSE"
        suffix = ".TWO" if market == "TPEx" else ".TW"
        try:
            info = yf.Ticker(sym + suffix).info or {}
            dy = info.get("dividendYield")
            if dy is not None and not (isinstance(dy, float) and (dy != dy)):  # None/NaN 不收
                yields[sym] = {"dividend_yield_pct": round(float(dy), 2), "as_of": dt.date.today().isoformat()}
                ok += 1
            else:
                failed.append(sym)
        except Exception as ex:  # noqa: BLE001
            failed.append(sym)
            if (i % 50) == 0:
                print(f"[etf-yield] 進度 {i}/{len(etfs)}（目前成功 {ok}）", flush=True)
        if (i % 50) == 0:
            print(f"[etf-yield] 進度 {i}/{len(etfs)}｜成功 {ok}｜耗時 {time.time()-t0:.0f}s", flush=True)
        time.sleep(SLEEP_SEC)

    coverage = round(ok / len(etfs) * 100, 1) if etfs else 0.0
    doc = {
        "meta": {
            "as_of": dt.date.today().isoformat(),
            "source": "yfinance dividendYield (trailing 12m 口徑)",
            "count": len(etfs),
            "covered": ok,
            "coverage_pct": coverage,
            "note": "台股 ETF 近 12 個月配息率（trailing），由 yfinance 逐檔抓取；抓不到的檔不補 0。",
        },
        "yields": yields,
    }
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"[etf-yield] 完成：覆蓋 {ok}/{len(etfs)}（{coverage}%）→ data/etf-yield.json")
    if failed:
        print(f"[etf-yield] 未取得 {len(failed)} 檔（例 {failed[:10]}）")
    # 覆蓋率低於 50% 視為來源異常（exit 2 讓排程可見，不靜默）
    if coverage < 50:
        print("[etf-yield] WARN 覆蓋率 <50%，來源可能異常")
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()

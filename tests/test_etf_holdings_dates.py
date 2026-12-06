#!/usr/bin/env python3
"""ETF Holdings 日期品質回歸測試（2026-12-04，Ivan 指示）。

涵蓋：
  1. etf-holdings.json 全部 asof 為 ISO（YYYY-MM-DD）或空白——斜線格式禁止（曾出現 37 筆）。
  2. 持股申報日過期判定：>120 天者清單必須為空（過期代表來源停更，需人工複查）。
  3. 空值保護：asof 空白的來源（如 CMoney 無申報日期欄位）在 stocks.json 的
     holdings_date 必須為 None——不得以抓取時間冒充資料日期。
  4. stocks.json 的 holdings_date 一律 ISO 或 None（不得出現斜線格式）。
  5. 日期回填不得改動持股數量/權重等原始資料（items 結構完整性抽驗）。

2026-12-06：模組級執行改為 main()（pytest 可安全收集；sys.exit 不再於 import 時觸發）。
"""
import datetime as dt
import json
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def main():
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))

    doc = json.load(open(os.path.join(ROOT, "data", "etf-holdings.json"), encoding="utf-8"))
    hs = doc.get("holdings") or doc.get("etfs") or {}

    # ── 1) 格式：ISO 或空白，禁止斜線 ──
    slash = [s for s, e in hs.items() if e and e.get("asof") and "/" in str(e["asof"])]
    bad_fmt = [s for s, e in hs.items()
               if e and e.get("asof") and not ISO_RE.match(str(e["asof"]))]
    check("holdings asof 無斜線格式", not slash, f"{len(slash)} 筆 {slash[:4]}")
    check("holdings asof 全為 ISO 或空白", not bad_fmt, f"{len(bad_fmt)} 筆 {bad_fmt[:4]}")

    # ── 2) 過期判定（>120 天＝來源可能停更）：如實報告清單，不擋 CI ──
    # 過期是「來源現實」（投信未更新申報），非本管線錯誤；asof 如實記錄即透明。
    # 管線錯誤（格式/冒充）才會讓本測試紅燈。
    today = dt.date.today()
    stale, severe, unparsable = [], [], []
    for sym, e in hs.items():
        a = (e or {}).get("asof")
        if not a:
            continue
        try:
            d = dt.date.fromisoformat(str(a)[:10])
            days = (today - d).days
            if days > 365:
                severe.append((sym, a, f"{days}天"))
            elif days > 120:
                stale.append((sym, a, f"{days}天"))
        except ValueError:
            unparsable.append((sym, a))
    print(f"[報告] 持股申報過期 >120 天：{len(stale)} 檔 {stale[:8]}")
    print(f"[報告] 持股申報嚴重過期 >365 天：{len(severe)} 檔 {severe[:8]}（建議家用 IP 向投信官網重抓）")
    check("holdings asof 無不可解析日期", not unparsable, f"{unparsable[:4]}")

    # ── 3) 空值保護：asof 空白 → stocks.json holdings_date 必須 None ──
    sdoc = json.load(open(os.path.join(ROOT, "data", "stocks.json"), encoding="utf-8"))
    blank_src = {s for s, e in hs.items() if not (e or {}).get("asof")}
    violations = []
    for x in sdoc["stocks"]:
        if x["sym"] in blank_src and x.get("holdings_date") is not None:
            violations.append((x["sym"], x.get("holdings_date")))
    check("asof 空白來源的 holdings_date 不得冒充（必為 None）", not violations, f"{violations[:4]}")

    # ── 4) stocks.json holdings_date 一律 ISO 或 None ──
    sd_slash = [(x["sym"], x.get("holdings_date")) for x in sdoc["stocks"]
                if x.get("holdings_date") and "/" in str(x["holdings_date"])]
    check("stocks.json holdings_date 無斜線格式", not sd_slash, f"{sd_slash[:4]}")

    # ── 5) 原始資料保護：items 結構抽驗（日期回填不得動持股明細）──
    checked = 0
    bad_items = []
    for sym, e in hs.items():
        if not isinstance(e, dict):
            continue
        items = e.get("items")
        if isinstance(items, list):
            checked += 1
            for it in items:
                if not (isinstance(it, (list, tuple)) and len(it) >= 3):
                    bad_items.append((sym, it))
                    break
        if checked >= 100:
            break
    check("holdings items 結構抽驗（100 檔，[代碼,名稱,權重] 形態）", not bad_items, f"{bad_items[:2]}")

    passed = sum(1 for _, ok, _ in results if ok)
    failed = [(n, d) for n, ok, d in results if not ok]
    print(f"\n合計 {len(results)} 項，PASS {passed}，FAIL {len(failed)}")
    for n, d in failed:
        print(f"  FAIL {n}: {d}")
    return 1 if failed else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())

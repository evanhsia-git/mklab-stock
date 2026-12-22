#!/usr/bin/env python3
"""歷史快照修復：刪除無效快照檔，並清掉「上市前／來源缺漏時的補值列」。

兩類問題（皆為實測發現）：

A. 「高低價整日缺失」的快照檔（檔案層規則，既有）
   休市日或來源不完整時寫入（TWSE 回傳舊資料、缺 high/low）→ 不是真實交易日，
   會造成回測與指標的單點離群值。判定：high 缺失超過 50% → 整檔刪除。

B. 「前導補值列」（2026-11-12 新增，列層規則）
   實測：14 份快照（2025-07-14 ~ 2025-07-31）有 1309/1311 列是 `o=h=l=c`，
   且**成交量與該代號首列一字不差** → 是偽造補值，不是真實平盤
   （真實一字漲跌停的量仍會變動）。另有 73 檔 ETF／個股在「上市前」被補了
   最多 226 天的同價同量列（例：009816 凱基台灣TOP50 於 2026-02-03 才掛牌，
   卻有 142 天 close=15.0 且量固定 367,256,179 的假資料，導致 research 頁
   YTD 基準價算成 15 元）。
   判定：某代號「開頭連續 ≥3 天」同時滿足 ①o=h=l=c ②volume 與該代號首列相同
        → 視為補值，**逐列**刪除。
   ⚠️ 不可整檔刪除：實測同一份假快照裡仍有 2 檔（2380、6806 森崴能源）是真實資料。
   ⚠️ 必須同時看「量」：2026-07-13 整檔 o=h=l=c 但量各不相同（1307 種不同值），
      那是「OHLC 用 close 回填」的既有設計、**收盤價是真的** → 不可刪。

修完請重跑 build_kline.py 與 compute_indicators.py（kline 與 MA/RSI/MACD/KD 都由此衍生）。
紀錄寫入 data/history-repair-log.json。
"""
import datetime as dt
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corporate_actions as ca  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HIST = os.path.join(ROOT, "data", "history")
LOG = os.path.join(ROOT, "data", "history-repair-log.json")
PAD_MIN_RUN = 3          # 連續幾天同價同量才視為補值


def load_all():
    snaps = []
    for fp in sorted(glob.glob(os.path.join(HIST, "*.json"))):
        d = json.load(open(fp, encoding="utf-8"))
        snaps.append((fp, d, d.get("stocks", [])))
    return snaps


def find_padded_rows(snaps):
    """回傳 {(日期, 代號)} = 屬於「前導補值」的列。"""
    by_sym = {}
    for fp, d, rows in snaps:
        date = os.path.basename(fp)[:-5]
        for r in rows:
            by_sym.setdefault(str(r.get("stock_id")), []).append((date, r))
    marked, detail = set(), []
    for sym, items in by_sym.items():
        items.sort(key=lambda x: x[0])
        if len(items) < PAD_MIN_RUN:
            continue
        c0, v0 = items[0][1].get("close"), items[0][1].get("volume")
        run = 0
        for date, r in items:
            flat = r.get("open") == r.get("high") == r.get("low") == r.get("close")
            same = r.get("close") == c0 and r.get("volume") == v0
            if flat and same:
                run += 1
            else:
                break
        if run >= PAD_MIN_RUN:
            for date, r in items[:run]:
                marked.add((date, sym))
            detail.append({
                "sym": sym,
                "name": items[0][1].get("stock_name"),
                "padded_days": run,
                "first_padded": items[0][0],
                "last_padded": items[run - 1][0] if run <= len(items) else None,
                "first_real": items[run][0] if run < len(items) else None,
                "first_real_close": items[run][1].get("close") if run < len(items) else None,
                "padded_close": c0, "padded_volume": v0,
            })
    return marked, sorted(detail, key=lambda x: -x["padded_days"])


def find_dead_rows(snaps):
    """回傳 ({(日期, 代號)}, detail) = 「中段死值列」。

    B 類規則只看「開頭連續」，但 2026-11-15 實測停牌期間的死值列出現在序列中段：
      0052  2025-11-19~11-25 五列 o=h=l=c=60.6、volume 完全相同
      00631L 2026-03-25~03-30 四列 35.26、volume 完全相同
    它們不是真實成交（真實平盤的量不會連續多日一字不差），卻會讓 K 線／指標把
    分割算成崩跌。判定交由 corporate_actions.find_dead_runs（同一套標準）。
    """
    by_sym = {}
    for fp, d, rows in snaps:
        date = os.path.basename(fp)[:-5]
        for r in rows:
            v = r.get("volume")
            by_sym.setdefault(str(r.get("stock_id")), []).append(
                (date, r.get("open"), r.get("high"), r.get("low"), r.get("close"), v))
    marked, detail = set(), []
    for sym, items in by_sym.items():
        items.sort(key=lambda x: x[0])
        for run in ca.find_dead_runs(items):
            for date in run["dates"]:
                marked.add((date, sym))
            idx = [i for i, x in enumerate(items) if x[0] in run["dates"]]
            after = items[idx[-1] + 1] if idx and idx[-1] + 1 < len(items) else None
            detail.append({
                "sym": sym,
                "name": next((r.get("stock_name") for _, _, rows in snaps
                              for r in rows if str(r.get("stock_id")) == sym), None),
                "kind": "dead_run_mid_series",
                "dead_days": run["length"],
                "first_dead": run["dates"][0],
                "last_dead": run["dates"][-1],
                "dead_close": run["close"],
                "dead_volume": run["volume"],
                "next_real_date": after[0] if after else None,
                "next_real_close": after[4] if after else None,
            })
    return marked, sorted(detail, key=lambda x: -x["dead_days"])


def main():
    dry = "--dry-run" in sys.argv
    snaps = load_all()
    print(f"[repair] 載入 {len(snaps)} 份快照")

    # ---- A. 整檔無效（high 缺失 > 50%）----
    dead = []
    for fp, d, rows in snaps:
        if rows and sum(1 for r in rows if r.get("high") is None) / len(rows) > 0.5:
            dead.append({"file": os.path.basename(fp), "rows": len(rows)})

    # ---- B. 前導補值列 ----
    marked, detail = find_padded_rows(snaps)
    print(f"[repair] A 類（整檔無效）：{len(dead)} 檔")
    print(f"[repair] B 類（前導補值）：{len(marked)} 列，涉及 {len(detail)} 檔標的")
    for x in detail[:8]:
        print(f"   {x['sym']:<8} 補值 {x['padded_days']:>3} 天 "
              f"({x['first_padded']}~{x['last_padded']}) close={x['padded_close']} "
              f"→ 真實首日 {x['first_real']} close={x['first_real_close']}")
    if len(detail) > 8:
        print(f"   …另有 {len(detail) - 8} 檔")

    # ---- E. 中段死值列（2026-11-15 新增；停牌期間的同價同量列，B 類只查開頭故漏掉）----
    dead_rows, dead_detail = find_dead_rows(snaps)
    marked |= dead_rows
    confirmed = ca.load_confirmed_trades(ROOT)  # 官方證實有成交者不得當死值刪除
    marked -= confirmed
    print(f"[repair] E 類（中段死值）：{len(dead_rows)} 列，涉及 {len(dead_detail)} 檔標的")
    for x in dead_detail[:8]:
        print(f"   {x['sym']:<8} {x['dead_days']:>3} 天 "
              f"({x['first_dead']}~{x['last_dead']}) close={x['dead_close']} "
              f"vol={x['dead_volume']} → 次一真實日 {x['next_real_date']} close={x['next_real_close']}")
    if len(dead_detail) > 8:
        print(f"   …另有 {len(dead_detail) - 8} 檔")

    # ---- C. 刪除 2025-07-14 ~ 2025-07-31 的假快照檔 ----
    fake_dates = [os.path.basename(f) for f in sorted(glob.glob(os.path.join(HIST, "202507*.json")))
                  if "20250714" <= os.path.basename(f)[:8] <= "20250731"]

    if dry:
        print(f"[repair] C 類（假快照）：{len(fake_dates)} 檔 (2025-07-14~07-31)")
        for fname in fake_dates:
            print(f"   刪除: {fname}")
        print(f"[repair] --dry-run：不修改任何檔案")
        return

    for fname in fake_dates:
        fp = os.path.join(HIST, fname)
        if os.path.exists(fp):
            os.remove(fp)
            print(f"[repair] 已刪除: {fname}")

    print(f"[repair] C 類（假快照）：已刪除 {len(fake_dates)} 檔")

    # ---- D. 009816 特例：移除 close=15.0, vol=367256179 的偽行 ----
    nine_816_fake = []
    for fp, d, rows in snaps:
        for r in rows:
            if str(r.get("stock_id")) == "009816" and r.get("close") == 15.0 and r.get("volume") == 367256179:
                nine_816_fake.append((os.path.basename(fp), r))
                break
    if nine_816_fake:
        print(f"[repair] D 類（009816 偽行）：{len(nine_816_fake)} 列，涉及 {nine_816_fake}")
        for fname, r in nine_816_fake:
            fp = os.path.join(HIST, fname)
            d = json.load(open(fp, encoding="utf-8"))
            keep = [x for x in d["stocks"] if not (str(x.get("stock_id")) == "009816" and x.get("close") == 15.0 and x.get("volume") == 367256179)]
            if len(keep) != len(d["stocks"]):
                d["stocks"] = keep
                if "count" in d:
                    d["count"] = len(keep)
                with open(fp, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
                print(f"   已移除: {fname} 中 009816 的 close=15.0/vol=367256179 行")

    for fp, d, rows in snaps:
        if os.path.basename(fp) in {x["file"] for x in dead}:
            os.remove(fp)
            continue
        date = os.path.basename(fp)[:-5]
        keep = [r for r in rows if (date, str(r.get("stock_id"))) not in marked]
        if len(keep) != len(rows):
            d["stocks"] = keep
            if "count" in d:
                d["count"] = len(keep)
            raw = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
            with open(fp, "w", encoding="utf-8") as f:
                f.write(raw)

    # removed_cells 必須**累積**：本程式冪等，第二次執行時已無列可刪（marked 為空），
    # 若直接覆寫，之前刪過哪些格子的紀錄就消失，build_kline 便無從把 K 線檔裡
    # 同一批死值列剔除（2026-11-15 實測：重跑一次後 kline 的 0052 五天 60.6 又活著）。
    try:
        prev_cells = json.load(open(LOG, encoding="utf-8")).get("removed_cells") or []
    except (OSError, json.JSONDecodeError):
        prev_cells = []
    all_cells = {tuple(c) for c in prev_cells if isinstance(c, (list, tuple)) and len(c) == 2}
    all_cells |= {(d, s) for d, s in marked}
    all_cells = {(d, s) for d, s in all_cells if (d.replace("-", ""), s) not in confirmed}

    log = {
        "repaired_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(),
        "rules": {
            "A": "high 缺失超過 50% 的快照視為非交易日或來源不完整，整檔刪除",
            "B": "代號開頭連續 >=3 天 o=h=l=c 且 volume 與首列相同 → 視為上市前／來源缺漏的補值，逐列刪除",
            "E": "序列任一位置連續 >=3 天 o=h=l=c 且 volume 與該段首列相同 → 視為停牌期間的死值列，逐列刪除（2026-11-15 新增）",
        },
        "removed_files": len(dead) + len(fake_dates),
        "files": dead + fake_dates,
        "removed_padded_rows": len(marked),
        "padded_symbols": len(detail),
        "padded_detail": detail,
        "removed_dead_rows": len(dead_rows),
        "dead_symbols": len(dead_detail),
        "dead_detail": dead_detail,
        # 逐格清單（[日期, 代號]）：build_kline.py 用它把**已被刪除的列從 K 線檔一併剔除**。
        # 沒有這個，K 線檔會因為「以日期為鍵合併、保住既有列」而讓死值列存活下來
        # （2026-11-15 實測：history 刪掉 0052 的 5 天死值後，kline 仍留著）。
        "removed_cells": sorted([d, s] for d, s in all_cells),
    }
    json.dump(log, open(LOG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[repair] 完成：刪除 {len(dead)} 檔、{len(fake_dates)} 假快照、{len(marked)} 列補值；紀錄於 {LOG}")
    print("[repair] 請接著重跑 build_kline.py 與 compute_indicators.py")


if __name__ == "__main__":
    main()

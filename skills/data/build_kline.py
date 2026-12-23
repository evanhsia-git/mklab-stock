#!/usr/bin/env python3
"""
個股 K 線小檔產生（Build-Time）：為 data/stocks.json 內每檔股票輸出 data/kline/{代號}.json。
來源：data/history/ 近約一年的日快照（已套用離群值過濾）。格式：{"sym","asof","fields","rows":[[日期,開,高,低,收],...]}
缺高低價或開盤價的日子，以收盤價補值（不推測其他數字）。
"""
import datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corporate_actions as ca
from compute_indicators import load_series


def merge_kline_rows(path, new_rows):
    """與既有 K 線檔合併（以日期為鍵，新資料優先）。

    為什麼需要：本檔只從 data/history/（約 366 天）重建 K 線，若某代號的既有檔案含有
    更長的歷史（例如 ETF「上市以來」日線，見 git 歷史中的 backfill_etf_history.py），
    直接覆寫會把長歷史截短成一年。合併可確保既有較早的資料不會被每日重建吃掉。
    """
    if not os.path.exists(path):
        return new_rows
    try:
        old = json.load(open(path, encoding="utf-8")).get("rows", [])
    except (OSError, json.JSONDecodeError):
        return new_rows
    if not old:
        return new_rows
    by_date = {r[0]: r for r in old}
    for r in new_rows:
        by_date[r[0]] = r  # 重建結果來自官方歷史快照，優先於既有值
    return [by_date[d] for d in sorted(by_date)]
def load_purged_cells(root):
    """讀 data/history-repair-log.json 的 removed_cells 與 quarantined_rows → {(YYYY-MM-DD, 代號)}。

    為什麼需要：merge_kline_rows() 為了保住「回補的長歷史」會保留既有 K 線列，
    但那樣也讓**已被 repair_history 判定為死值／補值而刪掉的列在 K 線檔裡存活**
    （2026-11-15 實測：history 已刪 0052 的 5 天同價同量列，kline 仍留著 60.6）。
    死值列會讓 K 線與指標把分割算成崩跌，必須一併剔除。
    """
    path = os.path.join(root, "data", "history-repair-log.json")
    try:
        with open(path, encoding="utf-8") as f:
            cells = json.load(f).get("removed_cells") or []
    except (OSError, json.JSONDecodeError):
        return set()
    # 尚未核對而暫時移出的列也要剔除；官方證實後會回到 history/，自然重新納入
    out = {(f"{d[:4]}-{d[4:6]}-{d[6:8]}", s) for d, s in ca.load_quarantined(path)}
    for c in cells:
        if isinstance(c, (list, tuple)) and len(c) == 2:
            d = str(c[0])
            out.add((f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and "-" not in d else d, str(c[1])))
    confirmed = {(f"{d[:4]}-{d[4:6]}-{d[6:8]}", s) for d, s in ca.load_confirmed_trades(root)}
    return out - confirmed


def strip_padded_prefix(rows, min_run=3, keep=frozenset()):
    """移除開頭「連續同價且完全平盤」的補值列（2026-11-12 新增）。

    為什麼需要：merge_kline_rows() 會保留既有 K 線檔內、history/ 已經沒有的更早資料
    （原本是為了保護回補腳本補的「上市以來」長歷史），但這也讓
    **已被清除的偽造補值列在 K 線檔裡存活下來**。實測：009816 凱基台灣TOP50 的
    history 已正確從 2026-02-03（close 10.27）起，kline 卻仍留著 142 天
    close=15.0 的假列 → research 頁 YTD 基準價算成 15 元。

    判定：開頭連續 >= min_run 天都 o=h=l=c 且 close 與首列完全相同 → 視為補值。
    keep：history/ 現有的日期。那些列的去留由 repair_history 依官方核對決定，這裡不得
      只憑價格形狀刪除（低成交量標的可以連續多日同價）。
    全部為 null 的空佔位列也適用（None == None）。
    """
    if len(rows) < min_run:
        return rows
    c0 = rows[0][4]
    n = 0
    for r in rows:
        if r[0] not in keep and r[1] == r[2] == r[3] == r[4] == c0:
            n += 1
        else:
            break
    return rows[n:] if n >= min_run else rows


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "data", "kline")
os.makedirs(OUT, exist_ok=True)
doc = json.load(open(os.path.join(ROOT, "data", "stocks.json"), encoding="utf-8"))
asof = doc["meta"]["as_of"]
series = load_series(limit=None)  # K 線吃 history/ 全部，不受指標用的 280 日回看限制
n = 0; total = 0; dropped = 0
purged = load_purged_cells(ROOT)   # history 已判定為死值／補值而刪掉的 (日期, 代號)
for s in doc["stocks"]:
    rows = series.get(s["sym"])
    if not rows:
        continue
    # 2026-11-09：不再用「最後一天 −366 日曆天」截斷。
    # 舊版會把 history/ 已經有的資料整段丟掉（實測 2330 少了 71 個交易日：
    # history/ 有 316 天、kline/ 只剩 245 天），因為 366 日曆天 ≈ 只有 245 個交易日。
    # data/history/ 本身就是本站的行情真相來源，這裡全數採用；長度由 history/ 決定。
    out = []
    for d, o, h, l, c in rows:
        out.append([f"{d[:4]}-{d[4:6]}-{d[6:8]}", o if o is not None else c, h if h is not None else c, l if l is not None else c, c])
    if not out:
        continue
    path = os.path.join(OUT, f"{s['sym']}.json")
    in_history = {r[0] for r in out}
    out = merge_kline_rows(path, out)  # 不讓只有近一年的重建結果截短既有長歷史
    out = strip_padded_prefix(out, keep=in_history)  # 但 merge 保留的舊資料也要剔除「前導補值列」
    before = len(out)
    out = [r for r in out if (r[0], s["sym"]) not in purged]   # 死值列／補值列一併剔除
    dropped += before - len(out)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"sym": s["sym"], "asof": asof, "fields": ["date", "open", "high", "low", "close"], "rows": out}, f, ensure_ascii=False, separators=(",", ":"))
    n += 1; total += len(out)
print(f"個股 K 線檔 {n} 檔，共 {total} 筆（資料日 {asof}）")
if dropped:
    print(f"剔除死值／補值列 {dropped} 筆（清單：data/history-repair-log.json 的 removed_cells）")

#!/usr/bin/env python3
"""公司行為自動偵測（每日 Build-Time 執行）。

做什麼：掃 data/kline/*.json，找出單日跳空 > 20% 的標的，寫成候選清單
`data/corporate-actions-candidates.json`（status=detected），並在輸出印出報告。

為什麼：Ivan 2026-11-15 指示「要能完整應對未來其他 ETF 產生股票拆分，可以立即回應」。
只靠人工登記 corporate-actions.json，下一檔（0053、00757、006208…）就會被漏掉。

⚠️ 安全設計（不可以拿掉）：
  - 候選只是「疑似」，一律不套用到指標、不寫入 stocks.json（真實崩跌也會造成跳空）。
  - 已登記（status=done/pending）的事件不重複列入候選。
  - 輸出冪等：候選檔每次整份重寫且排序固定，重跑不會累積重複筆數。

用法：
  python3 skills/data/detect_corporate_actions.py
  python3 skills/data/detect_corporate_actions.py --json     # 只輸出 JSON（給排程摘要用）
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corporate_actions as ca  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KLINE = os.path.join(ROOT, "data", "kline")
OUT = os.path.join(ROOT, "data", "corporate-actions-candidates.json")
THRESHOLD = 0.2
# 公司行為一定伴隨停止交易（換發期間無行情）→ 要求跳空的兩列之間「該標的真的沒交易的
# 交易日」達標。**不可改回只看日曆日**：週五→週一剛好 3 個日曆天，槓桿／反向型 ETF
# （期元大／期街口系列）單日 ±20~30% 的**正常行情**會被誤報成公司行為
# （2026-11-15 實測：用日曆日門檻 29 檔候選裡有 8 筆是純週末跳空、缺 0 個交易日）。
MIN_GAP_DAYS = 3               # 只在沒有交易日曆時才用的後備門檻
MIN_MISSING_TRADING_DAYS = 2   # 至少要缺 2 個交易日才算停牌（排除週末與單一國定假日）


def load_trading_days(root=None):
    """交易日曆＝data/history/*.json 的檔名（本站每日快照，只有真的有開市才有檔）。

    沒有這份日曆時（乾淨環境），呼叫端會退回日曆日門檻。
    """
    hist = os.path.join(root or ROOT, "data", "history")
    try:
        return {os.path.basename(p)[:-5] for p in glob.glob(os.path.join(hist, "*.json"))}
    except OSError:
        return set()


def scan_kline_dir(kline_dir=None, threshold=THRESHOLD, trading_days=None, root=None):
    """掃全部 K 線檔 → 跳空清單（有停牌缺口者）。

    trading_days 未提供時自動讀 data/history 檔名當交易日曆。
    """
    kline_dir = kline_dir or KLINE
    if trading_days is None:
        trading_days = load_trading_days(root=root) or None
    hits = []
    for fp in sorted(glob.glob(os.path.join(kline_dir, "*.json"))):
        sym = os.path.basename(fp)[:-5]
        if sym.endswith("U"):        # 期貨型 ETF / 認購權證：價格型態特殊，不納入
            continue
        try:
            with open(fp, encoding="utf-8") as f:
                rows = json.load(f).get("rows", [])
        except (OSError, json.JSONDecodeError):
            continue
        clean = [(str(r[0]).replace("-", ""), r[1], r[2], r[3], r[4]) for r in rows]
        for h in ca.scan_for_discontinuity(
                sym, clean, threshold, min_gap_days=MIN_GAP_DAYS,
                trading_days=trading_days, min_missing_trading_days=MIN_MISSING_TRADING_DAYS):
            hits.append(h)
    return hits


def classify_hit(hit):
    """由跳空方向推測類型：價格變低＝分割（或減資）；變高＝反分割（或合併）。
    僅為提示，需人工確認。"""
    r = hit.get("implied_ratio")
    if r is None:
        return "unknown"
    return "split" if r > 1 else "reverse_split"


def load_reviewed_non_actions(root=ROOT):
    """讀取已核對為非公司行為的精確日期區間；不屏蔽該標的其他日期的未來事件。"""
    path = os.path.join(root, "data", "corporate-actions.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc.get("reviewed_non_actions") or []
    except (OSError, json.JSONDecodeError):
        return []


def build_candidates(hits, confirmed, names=None, reviewed_non_actions=None):
    """把跳空清單轉成候選，排除已登記事件及精確日期區間已確認無公司行為者。"""
    # 以「事件日落在跳空區間內」比對，不可只看代號：同一檔可有多次事件
    def registered(h):
        lo, hi = str(h.get("before_date")), str(h.get("after_date"))
        return any(lo < str(ca.event_date(a) or "").replace("-", "") <= hi
                   for a in ca.actions_for(h["sym"], confirmed))

    reviewed = {
        (str(x.get("sym")), str(x.get("before_date")), str(x.get("after_date")))
        for x in (reviewed_non_actions or [])
    }
    out = []
    for h in hits:
        if registered(h):
            continue
        key = (str(h["sym"]), str(h.get("before_date")), str(h.get("after_date")))
        if key in reviewed:
            continue
        gap_txt = (f"，期間缺 {h['missing_trading_days']} 個交易日（停牌跡象）"
                   if h.get("missing_trading_days") else "")
        out.append({
            "sym": h["sym"],
            "name": (names or {}).get(h["sym"]),
            "type": classify_hit(h),
            "ratio": None,                     # 未經確認不填倍數（填了就會被拿去還原）
            "implied_ratio": h["implied_ratio"],
            "halt_from": h.get("halt_from"),
            "resume_date": h["after_date"],
            "missing_trading_days": h.get("missing_trading_days"),
            "status": "detected",
            "source": "auto:price_discontinuity",
            "source_note": ("本站 K 線相鄰日跳空 "
                            f"{h['drop_pct']}%（{h['before_date']} 收 {h['before_close']} → "
                            f"{h['after_date']} 收 {h['after_close']}）{gap_txt}，隱含倍數 "
                            f"{h['implied_ratio']}（＝新股/舊股，含停牌期間市場漲跌故為近似）。"
                            "可能是分割／反分割／減資，也可能是真實崩跌，"
                            "須人工確認後才可寫入倍數並套用還原價。"),
        })
    out.sort(key=lambda x: str(x["sym"]))
    return out


def main(as_json=False):
    confirmed = ca.load_actions(root=ROOT, statuses=("done", "pending"))
    names = {}
    try:
        with open(os.path.join(ROOT, "data", "stocks.json"), encoding="utf-8") as f:
            names = {s["sym"]: s.get("name") for s in json.load(f).get("stocks", [])}
    except (OSError, json.JSONDecodeError, KeyError):
        pass
    hits = scan_kline_dir()
    reviewed = load_reviewed_non_actions(ROOT)
    cands = build_candidates(hits, confirmed, names, reviewed_non_actions=reviewed)
    doc = {
        "meta": {
            "note": ("自動偵測的公司行為候選（未確認）。**不套用**到指標或快照；"
                     "確認後把該筆 status 改 pending/done 並補上 ratio 與來源即可。"),
            "threshold": THRESHOLD,
            "generated_from": "data/kline/*.json",
            "reviewed_non_action_count": len(reviewed),
        },
        "candidates": cands,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if as_json:
        print(json.dumps({"candidates": len(cands)}, ensure_ascii=False))
        return 0
    print(f"[detect_corporate_actions] 掃到跳空 {len(hits)} 筆、已知事件 "
          f"{len({h['sym'] for h in hits} & {str(a.get('sym')) for a in confirmed})} 檔已登記")
    print(f"[detect_corporate_actions] 已排除精確區間人工確認無公司行為 {len(reviewed)} 筆")
    print(f"[detect_corporate_actions] 待確認候選 {len(cands)} 檔 → {os.path.relpath(OUT, ROOT)}")
    for c in cands[:15]:
        print(f"   {c['sym']:<8}{(c['name'] or '')[:10]:<12}{c['type']:<14}"
              f"隱含倍數 {c['implied_ratio']}  跳空 {c['resume_date']}")
    if len(cands) > 15:
        print(f"   …另有 {len(cands) - 15} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main(as_json="--json" in sys.argv))

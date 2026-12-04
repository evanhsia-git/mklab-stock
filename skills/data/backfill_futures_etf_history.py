#!/usr/bin/env python3
"""六檔 U 尾期貨 ETF 官方歷史行情回補專用工具（TWSE STOCK_DAY 月表）。

背景：fetch_data.py 依使用者先前要求排除 U 尾代號（期貨型 ETF 與認購權證 7xxxxU），
資料庫（stocks.json/kline/prices）從未收錄這 6 檔。2026-12-04 使用者改為需要這些資料，
故建立本專用回補工具——**不改動 fetch_data 的 master 排除規則**，僅回補：
  data/kline/{sym}.json 與 data/prices/tw/{year}.json（經 append_prices 更新 manifest）。

硬約束：
  - 白名單硬編碼六檔，不可擴充（--symbols 不存在；改白名單只能改本檔原始碼）。
  - 起始日期預設 2025-08-01（與 2025-08 大回補一致），--start 只能延後不能提早。
  - 資料來源僅 TWSE 官方 STOCK_DAY 月表（rwd/zh/afterTrading），不用任何備援/推估。
  - 預設 dry-run：完全唯讀，結果只輸出 stdout（不寫 JSON/CSV/報告檔、不碰 manifest）。
  - 正式寫入需 --write 明確授權；任一檔任何月份 API 失敗/格式異常 → fail-closed 全案中止。
  - 不刪除、不覆蓋既有有效資料；同日衝突須人工確認，write 模式一律保留既有值。

用法：
  python skills/data/backfill_futures_etf_history.py                     # 真實官方 dry-run
  python skills/data/backfill_futures_etf_history.py --start 2025-09-01  # 縮小範圍
  python skills/data/backfill_futures_etf_history.py --write             # 正式寫入（需人工授權）
"""

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from date_utils import normalize_date  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
DATA = os.path.join(ROOT, "data")

# ── 硬白名單：六檔 U 尾期貨 ETF（2026-12-04 任務書），不可擴充 ──
WHITELIST = frozenset({"00635U", "00642U", "00682U", "00693U", "00738U", "00763U"})
DEFAULT_START = "2025-08-01"
STOCK_DAY_URL = ("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
                 "?date={ym8}&stockNo={sym}&response=json")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

# 月表回應狀態分類（不得把不同性質混成同一種「缺漏」）
ST_OK = "ok"                       # stat=OK 且有資料列
ST_NO_TRADING = "no_trading"       # stat=OK 但無資料列（該月無任何交易日記錄）
ST_NO_DATA = "no_data"             # stat=很抱歉（該代碼該月查無資料：尚未上市或休市月）
ST_CURRENT_PARTIAL = "partial"     # 查詢當月（月表逐日累計、尚未定稿）且已有部分列
ST_API_ERROR = "api_error"         # HTTP/網路失敗（含限流 403/429）
ST_BAD_FORMAT = "bad_format"       # 非 JSON 或結構異常


def _get(url, timeout=30, attempts=3):
    """GET → dict；HTTP/網路錯誤指數退避重試，全部失敗 raise。"""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 429):  # 限流：加長退避
                time.sleep(5 * (i + 1))
            else:
                time.sleep(2 * (i + 1))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise last if last is not None else RuntimeError(f"fetch failed: {url}")


def _num(v):
    if v in (None, "", "-", "--", "X"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except (ValueError, TypeError):
        return None


def _roc_to_iso(s):
    """官方民國日期 '115/08/01' → '2026-08-01'（經 date_utils 真實日曆驗證）。"""
    digits = str(s).replace("/", "")
    iso = f"{int(digits[:3]) + 1911}-{digits[3:5]}-{digits[5:7]}"
    return normalize_date(iso)  # 非法日期 raise InvalidDateError（fail-loud，不靜默跳過）


def fetch_month(sym, year, month, today):
    """抓單檔單月官方月表 → {status, rows, error}。date 參數必須 8 碼 YYYYMM01
    （6 碼 TWSE 會回「最近月」而非指定月——Phase 8B 教訓）。

    回應分類四態：ok / no_trading / no_data / partial（當月未定稿）/ api_error / bad_format。
    """
    ym8 = f"{year:04d}{month:02d}01"
    url = STOCK_DAY_URL.format(ym8=ym8, sym=sym)
    try:
        raw = _get(url)
    except urllib.error.HTTPError as e:
        return {"status": ST_API_ERROR, "rows": [], "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"status": ST_API_ERROR, "rows": [], "error": str(e)[:90]}
    if not isinstance(raw, dict) or not isinstance(raw.get("stat"), str):
        return {"status": ST_BAD_FORMAT, "rows": [], "error": "response is not the expected JSON shape"}
    stat = raw["stat"]
    data = raw.get("data")
    if stat != "OK":
        if "很抱歉" in stat or "沒有符合" in stat:
            status = ST_NO_DATA
            if (year, month) == (today.year, today.month):
                status = ST_NO_DATA  # 當月查無＝該日尚未有收盤記錄，同樣不可當 ok
            return {"status": status, "rows": [], "error": f"stat={stat[:60]}"}
        return {"status": ST_API_ERROR, "rows": [], "error": f"stat={stat[:60]}"}
    if not isinstance(data, list):
        return {"status": ST_BAD_FORMAT, "rows": [], "error": "stat=OK but data is not a list"}
    if not data:
        return {"status": ST_NO_TRADING, "rows": [], "error": None}
    rows = []
    for row in data:
        try:
            # 欄序：0 日期 / 1 成交股數 / 2 成交金額 / 3 開 / 4 高 / 5 低 / 6 收 / 7 漲跌價差 / 8 成交筆數
            iso = _roc_to_iso(row[0])
            o, h, low, c = _num(row[3]), _num(row[4]), _num(row[5]), _num(row[6])
            vol = _num(row[1]) or 0.0
            untraded = o is None or c is None  # 官方 '--'＝當日未成交（OHLC null，不造假）
            rows.append({
                "date": iso, "open": o, "high": h, "low": low, "close": c,
                "volume": 0.0 if untraded else vol,
                "trading_status": "untraded" if untraded else "active",
                "source": "TWSE_STOCK_DAY",
            })
        except Exception as e:  # noqa: BLE001（InvalidDateError/IndexError 等一律計入格式異常）
            return {"status": ST_BAD_FORMAT, "rows": rows, "error": f"row parse: {e}"}
    if (year, month) == (today.year, today.month):
        return {"status": ST_CURRENT_PARTIAL, "rows": rows, "error": "當月月表逐日累計、尚未定稿"}
    return {"status": ST_OK, "rows": rows, "error": None}


def validate_ohlc(rows):
    """OHLC/成交量合理性檢查 → anomalies 清單。null（未成交）不是異常，另行統計。"""
    anoms = []
    for r in rows:
        o, h, low, c = r["open"], r["high"], r["low"], r["close"]
        if r["trading_status"] == "untraded":
            continue
        checks = {
            "open<=0": o is not None and o <= 0,
            "close<=0": c is not None and c <= 0,
            "h>=o": o is not None and h is not None and h < o,
            "h>=c": c is not None and h is not None and h < c,
            "l<=o": o is not None and low is not None and low > o,
            "l<=c": c is not None and low is not None and low > c,
            "h>=l": h is not None and low is not None and h < low,
            "vol<0": r["volume"] < 0,
        }
        bad = [k for k, v in checks.items() if v]
        if bad:
            anoms.append({"date": r["date"], "violations": bad, "row": r})
    return anoms


def load_kline(sym):
    """既有 kline → {date: row}；檔案不存在回 None（全新增）。"""
    path = os.path.join(DATA, "kline", f"{sym}.json")
    if not os.path.exists(path):
        return None
    doc = json.load(open(path, encoding="utf-8"))
    return {r[0]: r for r in doc.get("rows", [])}


def load_prices_rows(sym):
    """既有年度行情（prices/tw/*.json 中該 sym 的列）→ {date: row}。"""
    out = {}
    pdir = os.path.join(DATA, "prices", "tw")
    if not os.path.isdir(pdir):
        return out
    for fn in sorted(os.listdir(pdir)):
        if not (fn.startswith(("20", "19")) and fn.endswith(".json")):
            continue
        doc = json.load(open(os.path.join(pdir, fn), encoding="utf-8"))
        for r in (doc.get("stocks") or {}).get(sym, []):
            out[r[0]] = r
    return out


def check_dates(rows):
    """日期連續性輔助：重複日期、未排序；回（duplicates, unsorted_count）。
    注意：缺漏「交易日」判定需交易日曆，此處只列官方連續工作日間隙 > 10 天者供人工複核。"""
    dates = [r["date"] for r in rows]
    dups = sorted({d for d in dates if dates.count(d) > 1})
    unsorted = sum(1 for a, b in zip(dates, dates[1:]) if a >= b)
    gaps = []
    for a, b in zip(dates, dates[1:]):
        delta = (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
        if delta > 10:  # 超過兩週無資料，標記供人工複核（可能長假/休市/未上市）
            gaps.append({"from": a, "to": b, "days": delta})
    return dups, unsorted, gaps


def build_official(sym, start, end, today):
    """逐月抓取 [start, end] 的官方月表 → (all_rows, month_logs, ok)。
    任一月 api_error/bad_format → ok=False（fail-closed 證據）。"""
    all_rows, logs = [], []
    ok = True
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        res = fetch_month(sym, y, m, today)
        logs.append({"sym": sym, "month": f"{y:04d}-{m:02d}", "status": res["status"],
                     "rows": len(res["rows"]), "error": res["error"]})
        if res["status"] in (ST_API_ERROR, ST_BAD_FORMAT):
            ok = False
        if res["status"] in (ST_OK, ST_CURRENT_PARTIAL):
            all_rows.extend(res["rows"])
        m += 1
        if m > 12:
            y, m = y + 1, 1
        time.sleep(1.2)  # 限流餘裕
    all_rows.sort(key=lambda r: r["date"])
    return all_rows, logs, ok


def merge_plan(sym, official, kline, prices):
    """官方 vs 既有 → (new_candidates, conflicts, missing_in_kline, dup_official)。"""
    new_c, conflicts = [], []
    for r in official:
        if r["trading_status"] == "untraded":
            continue  # 未成交日（OHLC null）不寫入 kline/prices（格式需實數，null 進 kline 會破 schema）
        k = kline.get(r["date"]) if kline else None
        p = prices.get(r["date"])
        if k is None and p is None:
            new_c.append(r)
        else:
            ref = k if k is not None else p
            same = (abs(ref[1] - r["open"]) < 1e-9 and abs(ref[2] - r["high"]) < 1e-9
                    and abs(ref[3] - r["low"]) < 1e-9 and abs(ref[4] - r["close"]) < 1e-9)
            if not same:
                conflicts.append({"date": r["date"], "official": [r["open"], r["high"], r["low"], r["close"]],
                                  "existing": ref[:5]})
    dups, unsorted, gaps = check_dates(official)
    return new_c, conflicts, dups, gaps


def print_report(per_sym):
    print("=" * 72)
    print("六檔 U 尾期貨 ETF 官方歷史行情回補——Dry-run 報告（唯讀，未寫入任何檔案）")
    print("=" * 72)
    total = {"official_rows": 0, "new_candidates": 0, "conflicts": 0, "anomalies": 0,
             "vol_anoms": 0, "months_ok": 0, "months_fail": 0}
    eligible = True
    for sym, rep in per_sym.items():
        print(f"\n── {sym} ──")
        print(f"  官方成功月數: {rep['months_ok']}｜失敗月數: {rep['months_fail']}"
              f"（{rep['fail_detail'] or '無'}）")
        print(f"  官方行情筆數: {rep['official_rows']}（含未成交 {rep['untraded']}）")
        print(f"  最早官方交易日: {rep['date_from'] or '—'}｜最晚: {rep['date_to'] or '—'}")
        print(f"  既有 K 線筆數: {rep['kline_rows']}｜既有年度行情筆數: {rep['prices_rows']}")
        print(f"  新增候選筆數: {rep['new_candidates']}")
        print(f"  同日不同值衝突: {rep['conflicts']}")
        for c in rep["conflict_list"][:5]:
            print(f"    ✗ {c['date']} official={c['official']} existing={c['existing']}")
        print(f"  官方重複日期: {rep['dups']}｜日期間隙>10天: {rep['gaps']}")
        print(f"  OHLC 異常筆數: {rep['ohlc_anomalies']}"
              f"｜成交量異常筆數: {rep['vol_anomalies']}")
        for a in rep["anomaly_list"][:5]:
            print(f"    ✗ {a['date']} {a['violations']} row={a['row']}")
        print(f"  正式寫入資格: {'✓ 具備' if rep['eligible'] else '✗ 不具備'}")
        for k in ("official_rows", "new_candidates", "conflicts", "anomalies"):
            total[k] += rep[k if k != "anomalies" else "ohlc_anomalies"]
        total["vol_anoms"] += rep["vol_anomalies"]
        total["months_ok"] += rep["months_ok"]
        total["months_fail"] += rep["months_fail"]
        eligible = eligible and rep["eligible"]
    print("\n" + "=" * 72)
    print(f"六檔整體：官方 {total['official_rows']} 筆｜新增候選 {total['new_candidates']}"
          f"｜衝突 {total['conflicts']}｜OHLC 異常 {total['anomalies']}"
          f"｜成交量異常 {total['vol_anoms']}")
    print(f"月份統計：成功 {total['months_ok']}／失敗 {total['months_fail']}")
    print(f"整體正式寫入資格：{'✓ 全部具備' if eligible else '✗ 有檔不具備——write 模式將 fail-closed'}")
    print("=" * 72)


def main(argv=None):
    ap = argparse.ArgumentParser(description="六檔 U 尾期貨 ETF 官方歷史行情回補（TWSE STOCK_DAY 月表）")
    ap.add_argument("--start", default=DEFAULT_START, help=f"起始日（預設 {DEFAULT_START}，不得提早）")
    ap.add_argument("--end", default=None, help="結束日（預設今天）")
    ap.add_argument("--write", action="store_true",
                    help="正式寫入（需人工授權；預設 dry-run 完全唯讀）")
    args = ap.parse_args(argv)

    start = normalize_date(args.start)
    if start < DEFAULT_START:
        print(f"✗ --start {start} 早於核准起點 {DEFAULT_START}，拒絕執行", file=sys.stderr)
        return 2
    end = normalize_date(args.end) if args.end else dt.date.today().isoformat()
    start_d, end_d = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    today = dt.date.today()

    mode = "WRITE" if args.write else "DRY-RUN"
    print(f"[mode] {mode}｜範圍 {start} ~ {end}｜白名單 {sorted(WHITELIST)}")

    per_sym, month_logs_all = {}, []
    for sym in sorted(WHITELIST):
        official, logs, fetch_ok = build_official(sym, start_d, end_d, today)
        month_logs_all.extend(logs)
        anoms = validate_ohlc(official)
        vol_anoms = [a for a in anoms if "vol<0" in a["violations"]]
        kline = load_kline(sym)
        prices = load_prices_rows(sym)
        new_c, conflicts, dups, gaps = merge_plan(sym, official, kline, prices)
        months_ok = sum(1 for L in logs if L["status"] in (ST_OK, ST_CURRENT_PARTIAL, ST_NO_TRADING, ST_NO_DATA))
        months_fail = sum(1 for L in logs if L["status"] in (ST_API_ERROR, ST_BAD_FORMAT))
        fail_detail = "; ".join(f"{L['month']}:{L['error']}" for L in logs
                                if L["status"] in (ST_API_ERROR, ST_BAD_FORMAT))
        # 寫入資格：無 API 失敗、無格式異常、無重複日期、OHLC 無異常、衝突需為 0（保留既有、不覆蓋）
        eligible = (fetch_ok and not dups and not anoms and not conflicts
                    and (len(official) > 0 or months_ok == len(logs)))
        per_sym[sym] = {
            "months_ok": months_ok, "months_fail": months_fail, "fail_detail": fail_detail,
            "official_rows": len(official),
            "untraded": sum(1 for r in official if r["trading_status"] == "untraded"),
            "date_from": official[0]["date"] if official else None,
            "date_to": official[-1]["date"] if official else None,
            "kline_rows": len(kline) if kline else 0, "prices_rows": len(prices),
            "new_candidates": len(new_c), "conflicts": len(conflicts), "conflict_list": conflicts,
            "dups": dups, "gaps": gaps[:5],
            "ohlc_anomalies": len(anoms) - len(vol_anoms), "vol_anomalies": len(vol_anoms),
            "anomaly_list": anoms, "eligible": eligible,
            "official": official, "new_rows": new_c,
        }
    print_report(per_sym)

    if not args.write:
        # dry-run：絕不寫任何檔案（無 JSON/CSV/報告檔/manifest/git 副作用）
        print("\n[dry-run] 完全唯讀，未寫入任何檔案 ✓（正式寫入：--write，需人工授權）")
        return 0 if all(r["eligible"] for r in per_sym.values()) else 3

    # ── 正式寫入（fail-closed）：任何一檔不具備資格即全案中止 ──
    if not all(r["eligible"] for r in per_sym.values()):
        print("\n✗ fail-closed：有檔不具備寫入資格（API 失敗/格式異常/衝突/重複/OHLC 異常），中止寫入", file=sys.stderr)
        return 4
    from backfill_futures_etf_write import write_all  # 寫入邏輯獨立模組（見本目錄）
    return write_all(per_sym)


if __name__ == "__main__":
    sys.exit(main())

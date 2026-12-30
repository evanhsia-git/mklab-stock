#!/usr/bin/env python3
"""向官方全市場日行情逐日核對「K 線缺日是否真的沒有收盤價」。

讀 data/gaps.json 的 UNTRADED_CANDIDATE（待驗證）→ 每個日期各抓一次官方日行情表 →
分三類：
- 官方表有列、收盤價為無成交標記 → no_close（登錄）
- 官方表當日完整、但沒有該代號   → no_row（登錄；停牌或當日無任何成交）
- 官方表有收盤價                 → traded（登錄；清理規則不得刪改該格），並列出日期供
  backfill_history.py --bulk 回補

結果寫入 data/reference/official-no-close-daily.json；database_audit.py 讀取後把已核實日期標為
resolved。gaps.json 每輪重產，不得手改。抓取失敗的日期不登錄，維持待驗證，下次再試。

repair_history.py 標出的可疑列（連續多日同價同量）也一併核對：官方證實無收盤價者才會被刪除；
官方有收盤價者登錄為 traded 永久保留，站內值不符時先改為官方值。未核對到的先移出，證實後補回。--suspects 只核對這些列，供每日更新在清理前執行。

另外以同一張證交所表延伸 data/reference/trade-calendar.json 的台股交易日。

用法：
  python skills/data/verify_no_close.py [--max-days 40] [--dry-run] [--cache DIR] [--suspects]
"""
import argparse
import datetime as dt
import glob
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stock_list  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "..", "data"))
REGISTRY = os.path.join(DATA, "reference", "official-no-close-daily.json")
SCHEMA_VERSION = "1.0.0"
SOURCES = {
    "TWSE": "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}&type=ALLBUT0999",
    "TPEX": "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={date}&type=EW&response=json",
}
MIN_ROWS = {"TWSE": 1000, "TPEX": 600}  # 低於此視為表格不完整，不得據以判定「無此代號」
NO_CLOSE = {"--", "---", "----", "—", ""}


def _num(value):
    text = str(value if value is not None else "").replace(",", "").strip()
    if text in NO_CLOSE:
        return None
    return float(text)  # 其他非數字內容直接報錯，不猜測


def parse_table(market, raw, date):
    """官方日行情 → {代號: 收盤價或 None}；日期不符、缺欄位或筆數不足一律報錯。"""
    compact = date.replace("-", "")
    if market == "TWSE" and "沒有符合條件的資料" in str(raw.get("stat") or ""):
        raise NoTrading(date)
    if str(raw.get("date") or "") != compact:
        raise ValueError(f"{market} 回傳日期 {raw.get('date')!r} 與 {date} 不符")
    code_name, close_name = ("證券代號", "收盤價") if market == "TWSE" else ("代號", "收盤")
    out = {}
    for table in raw.get("tables") or []:
        fields = [str(f).strip() for f in table.get("fields") or []]
        if code_name in fields and close_name in fields:
            ci, pi = fields.index(code_name), fields.index(close_name)
            for row in table.get("data") or []:
                out[str(row[ci]).strip()] = _num(row[pi])
    if len(out) < MIN_ROWS[market]:
        raise ValueError(f"{market} {date} 僅 {len(out)} 筆，表格不完整")
    return out


def fetch_table(market, date, cache=None, attempts=4, timeout=25):
    path = os.path.join(cache, f"{market}-{date}.json") if cache else None
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    url = SOURCES[market].format(date=date.replace("-", "" if market == "TWSE" else "/"))
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "mklab-stock/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = parse_table(market, json.loads(r.read().decode("utf-8")), date)
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(out, f)
            return out
        except NoTrading:
            raise
        except Exception as e:  # noqa: BLE001 — 單日失敗只代表該日維持待驗證
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{market} {date} 抓取失敗：{last}")


class NoTrading(Exception):
    """證交所明確回覆該日沒有行情（休市）。"""


def is_trading_day(date, attempts=4, timeout=25):
    """證交所當日全市場表：完整→True；明確查無資料→False；其他狀況報錯，不猜測。"""
    try:
        fetch_table("TWSE", date, attempts=attempts, timeout=timeout)
        return True
    except NoTrading:
        return False


def extend_calendar(doc, now, probe=is_trading_day):
    """把日曆末日之後、已過隔日 06:00 定稿期限的工作日逐日向證交所確認後補進台股日曆。

    遇到無法確認的日期即停止：日曆不可跳過未確認日，否則漏收的交易日會被當成休市。
    回傳新增的交易日。"""
    tw = doc["tw"]
    days = tw["trading_days"]
    day, added = dt.date.fromisoformat(days[-1]) + dt.timedelta(days=1), []
    last_final = (now - dt.timedelta(hours=30)).date()  # D 日於 D+1 06:00 定稿
    while day <= last_final:
        if day.weekday() < 5:
            try:
                trading = probe(day.isoformat())
            except RuntimeError as e:
                print(f"[calendar] ⚠️ {day} 無法確認，停止延伸：{e}")
                break
            if trading:
                added.append(day.isoformat())
            else:
                print(f"[calendar] {day} 證交所無行情，視為休市")
        day += dt.timedelta(days=1)
    days.extend(added)
    return added


def pending_dates(gaps_doc):
    """{代號: {日期}}：尚未核實的未成交候選。"""
    out = defaultdict(set)
    for g in gaps_doc.get("gaps") or []:
        if g.get("gap_type") == "UNTRADED_CANDIDATE" and g.get("status") == "pending_verification":
            out[g["symbol"]].update(g.get("missing_date") or [])
    return out


def snapshot_candidates(snapshots, registry, delisted):
    """{代號: {日期}}：快照裡尚待官方核對的無價日期。

    snapshots＝[(YYYY-MM-DD, {代號: 收盤價或 None})]，由舊到新。收兩類：
    - 最新快照中沒有收盤價的列：K 線稽核隔日才涵蓋，先核對可避免當晚誤列為缺漏
    - 已下市代號在下市日之前沒有出現的日期（K 線已不維護，稽核不會提出候選）"""
    out = defaultdict(set)
    if snapshots:
        day, rows = snapshots[-1]
        for sym, close in rows.items():
            if close is None:
                out[sym].add(day)
    for sym, rec in delisted.items():
        listed = [(d, rows) for d, rows in snapshots if d < str(rec.get("delisting_date") or "")]
        first = next((i for i, (_, rows) in enumerate(listed) if sym in rows), len(listed))
        out[sym].update(d for d, rows in listed[first:] if sym not in rows)
    done = {s: {d for k in ("no_close", "no_row", "traded") for d in r.get(k) or []}
            for s, r in (registry.get("symbols") or {}).items()}
    return {s: left for s, ds in out.items() if (left := ds - done.get(s, set()))}


def load_snapshots():
    if os.environ.get(stock_list.ENV) == "new":
        root = os.path.dirname(DATA)
        out = [(day, {sym: r["close"] for sym, r in rows.items()})
               for day, rows in stock_list.snapshots("2025-08-01", root).items()]
        if out:  # 月份檔沒有無成交的列：最新交易日缺席的現行標的列為待核對
            for row in stock_list.load(root)["stocks"]:
                out[-1][1].setdefault(row["sym"], None)
        return out
    out = []
    for path in sorted(glob.glob(os.path.join(DATA, "history", "*.json"))):
        d = os.path.basename(path)[:8]
        with open(path, encoding="utf-8") as f:
            out.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", {r["stock_id"]: r.get("close") for r in json.load(f)["stocks"]}))
    return out


def suspect_closes():
    """repair_history 標出、官方尚未核對的列 → {(代號, YYYY-MM-DD): 站內收盤價}。"""
    import corporate_actions as ca
    import repair_history as rh
    snaps = rh.load_all()
    cells = rh.find_suspects(snaps) - ca.load_official_no_trades() - ca.load_confirmed_trades()
    return {(str(r.get("stock_id")), f"{d[:4]}-{d[4:6]}-{d[6:8]}"): r.get("close")
            for fp, _, rows in snaps for d in [os.path.basename(fp)[:8]]
            for r in rows if (d, str(r.get("stock_id"))) in cells}


def official_bars(date, syms):
    """指定日官方開高低收量 {代號: record}；抓取失敗回空字典（呼叫端只採用已核對的收盤價）。"""
    import backfill_history as bh
    meta = bh.build_symbol_universe(_load("stocks.json"))
    try:
        return {s: rec for s, rec in bh.fetch_bulk(date, meta).items() if s in syms}
    except Exception as e:  # noqa: BLE001 — 失敗時不沿用站內的錯誤開高低量
        print(f"::warning::{date} 官方開高低量抓取失敗：{e}")
        return {}


def correct_rows(wrong, bars=official_bars):
    """把官方證實錯誤的快照列改成官方值：wrong＝{(代號, YYYY-MM-DD): 官方收盤價}。

    錯誤數據不得留在資料庫：官方開高低量取不到，或與已核對的收盤價不一致時設為空值，不沿用站內舊值。
    """
    by_date = defaultdict(dict)
    for (sym, d), close in wrong.items():
        by_date[d][sym] = close
    log_path = os.path.join(DATA, "history-repair-log.json")
    log = _load("history-repair-log.json")
    held, held_changed = log.get("quarantined_rows") or {}, False
    for d, closes in sorted(by_date.items()):
        path = os.path.join(DATA, "history", d.replace("-", "") + ".json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        found = bars(d, set(closes))
        parked = held.get(d.replace("-", "")) or []
        held_changed |= any(str(r.get("stock_id")) in closes for r in parked)
        for row in (doc.get("stocks") or []) + parked:
            sym = str(row.get("stock_id"))
            if sym not in closes:
                continue
            rec = found.get(sym) or {}
            rec = rec if rec.get("close") == closes[sym] else {}
            print(f"::warning::{sym} {d} 站內收盤 {row.get('close')} 與官方 {closes[sym]} 不符，已改為官方值")
            row.update({k: rec.get(k) for k in ("open", "high", "low", "volume")}, close=closes[sym])
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(path + ".tmp", path)
    if held_changed:  # 暫時移出的列補回前同樣要先更正
        with open(log_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(log, f, ensure_ascii=False, indent=2)
        os.replace(log_path + ".tmp", log_path)


def classify(pending, market_of, tables):
    """→ (registry_updates, traded)；沒有官方表的日期不出現在任何一邊。"""
    updates, traded = {}, defaultdict(list)
    for sym, dates in sorted(pending.items()):
        market = market_of.get(sym)
        for d in sorted(dates):
            table = tables.get((market, d))
            if table is None:
                continue
            if table.get(sym) is not None:
                traded[d].append(sym)
            rec = updates.setdefault(sym, {"market": market, "no_close": [], "no_row": [], "traded": []})
            if table.get(sym) is not None:
                rec["traded"].append(d)
                continue
            rec["no_close" if sym in table else "no_row"].append(d)
    return updates, dict(sorted(traded.items()))


def merge_registry(doc, updates, today):
    symbols = dict((doc or {}).get("symbols") or {})
    for sym, rec in updates.items():
        old = symbols.get(sym) or {"market": rec["market"], "no_close": [], "no_row": []}
        traded = set(old.get("traded") or []) | set(rec.get("traded") or [])
        no_close = (set(old["no_close"]) | set(rec["no_close"])) - traded
        symbols[sym] = {"market": rec["market"], "no_close": sorted(no_close),
                        "no_row": sorted((set(old["no_row"]) | set(rec["no_row"])) - no_close - traded)}
        if traded:
            symbols[sym]["traded"] = sorted(traded)
    return {"schema_version": SCHEMA_VERSION, "verified_at": today, "sources": SOURCES,
            "note": "官方日行情逐日核對：no_close＝有列但無收盤價；no_row＝當日全市場表沒有該代號；"
                    "traded＝官方有收盤價，清理規則不得刪改。"
                    "由 skills/data/verify_no_close.py 維護，勿手改。",
            "symbols": dict(sorted(symbols.items()))}


def dump_registry(doc, path=REGISTRY):
    """一個代號一行：每日新增日期時 diff 只動到該行。"""
    head = {k: v for k, v in doc.items() if k != "symbols"}
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "symbols": {\n'
    text += ",\n".join(f"  {json.dumps(s)}: {json.dumps(r, separators=(',', ':'))}"
                       for s, r in doc["symbols"].items()) + "\n }\n}\n"
    json.loads(text)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def _load(rel):
    try:
        with open(os.path.join(DATA, rel), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description="官方逐日核對未成交候選")
    ap.add_argument("--max-days", type=int, default=0, help="最多抓幾張日行情表（新日期優先；0＝不限）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cache", help="已抓表格的暫存目錄，可中斷續跑")
    ap.add_argument("--suspects", action="store_true", help="只核對歷史快照中同價同量的可疑列")
    args = ap.parse_args(argv)
    if args.cache:
        os.makedirs(args.cache, exist_ok=True)

    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    today = now.date().isoformat()
    cal_path = os.path.join(DATA, "reference", "trade-calendar.json")
    calendar = _load("reference/trade-calendar.json")
    added = extend_calendar(calendar, now) if calendar.get("tw") and not args.suspects else []
    if added:
        print(f"[calendar] 台股交易日曆新增 {added}")
        if not args.dry_run:
            calendar["generated_at"] = today
            with open(cal_path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(calendar, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(cal_path + ".tmp", cal_path)

    pending = defaultdict(set) if args.suspects else pending_dates(_load("gaps.json"))
    delisted = _load("reference/delisted-securities.json").get("securities") or {}
    if not args.suspects:
        for sym, dates in snapshot_candidates(
                load_snapshots(), _load("reference/official-no-close-daily.json"), delisted).items():
            pending[sym] |= dates
    ours = suspect_closes()
    for sym, d in ours:
        pending[sym].add(d)
    market_of = {s: ("TPEX" if str(r.get("market")).upper() == "TPEX" else "TWSE")
                 for s, r in delisted.items()}
    # 當日無列的代號（停牌等）會暫離 stocks.json；市場別沿用先前核實的登錄
    market_of.update({s: r["market"] for s, r in (_load("reference/official-no-close-daily.json").get("symbols") or {}).items()
                      if r.get("market") in SOURCES})
    market_of.update({r["sym"]: r.get("source") for r in stock_list.load(os.path.dirname(DATA)).get("stocks", [])
                      if r.get("source") in SOURCES})
    keys = sorted({(market_of[s], d) for s, ds in pending.items() if s in market_of for d in ds},
                  key=lambda k: k[1], reverse=True)
    if args.max_days:
        keys = keys[:args.max_days]

    tables, failed = {}, []

    def job(key):
        try:
            tables[key] = fetch_table(*key, cache=args.cache)
        except (RuntimeError, NoTrading) as e:
            failed.append(key)
            print(f"[verify] ⚠️ {e}（維持待驗證）", flush=True)
        if not args.cache:
            time.sleep(0.5)

    with ThreadPoolExecutor(2) as twse, ThreadPoolExecutor(2) as tpex:
        for key in keys:
            (twse if key[0] == "TWSE" else tpex).submit(job, key)

    updates, traded = classify(pending, market_of, tables)
    n = sum(len(r["no_close"]) + len(r["no_row"]) for r in updates.values())
    print(f"[verify] 核對 {len(tables)}/{len(keys)} 張官方表：{len(updates)} 檔、{n} 筆確認無收盤價；"
          f"{sum(map(len, traded.values()))} 筆官方有收盤價；{len(failed)} 張抓取失敗")
    official = {(s, d): tables[(market_of[s], d)][s] for d, syms in traded.items() for s in syms}
    wrong = {k: close for k, close in official.items() if k in ours and close != ours[k]}
    if wrong and args.dry_run:
        print(f"[verify] 站內收盤與官方不符：{sorted(wrong)}")
    elif wrong:
        correct_rows(wrong)  # 先更正快照再登錄 traded：登錄後的格子受保護，不可帶著錯誤值
    for d, syms in traded.items():
        syms = [s for s in syms if (s, d) not in ours]
        if not syms:
            continue
        print(f"[verify] 需回補 {d}：{len(syms)} 檔 {syms[:6]}{'…' if len(syms) > 6 else ''}")
    if updates and not args.dry_run:
        dump_registry(merge_registry(_load("reference/official-no-close-daily.json"), updates, today))
    return 0


if __name__ == "__main__":
    sys.exit(main())

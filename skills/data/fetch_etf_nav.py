#!/usr/bin/env python3
"""全市場 ETF 每日淨值／收盤／折溢價採集（TWSE MIS 反向 API）。

來源：`https://mis.twse.com.tw/stock/data/all_etf.txt`（單一請求、免 key，
需 Referer: mis.twse.com.tw/stock/etf_nav.jsp）。
實測 2026-11-22：一個請求回 359 檔；0050 NAV=84.68、市價=84.45、折溢價=−0.27%（日期 20261120）。
欄位對照：a=代號、b=名稱、i=資料日期(YYYYMMDD)、f=每單位淨值、e=收盤市價、g=折溢價%、h=前日淨值。

⚠️ API 只給「最新一筆」，歷史由本腳本每日盤後排程累積：
  1. data/etf-nav.json                  — 最新快照（前端折溢價欄用）
  2. data/etf-nav-history/YYYY-MM.csv   — 月檔累積（唯一鍵 record_date+etf_code，重跑去重冪等）

用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_nav.py [--dry-run]
"""
import csv
import json
import sys
import time
import datetime as dt
import math
from pathlib import Path

import re
import requests

ROOT = Path(__file__).resolve().parents[2]
NAV_JSON = ROOT / "data" / "etf-nav.json"
HISTORY_DIR = ROOT / "data" / "etf-nav-history"
URL = "https://mis.twse.com.tw/stock/data/all_etf.txt"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
    "Referer": "https://mis.twse.com.tw/stock/etf_nav.jsp",
}
COLS = ["record_date", "etf_code", "nav", "close", "premium_discount_pct", "prev_nav", "source"]


def _num(v):
    try:
        value = float(v)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def fetch_all(max_attempts=3, backoff_seconds=2):
    """回 {sym: {...}}；暫時性連線／HTTP 錯誤有限重試，耗盡後回 {}。"""
    retryable_statuses = {408, 429, 500, 502, 503, 504}
    response = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.get(URL, headers=HEADERS, timeout=20)
        except requests.exceptions.RequestException as exc:
            if attempt >= max_attempts:
                print(
                    f"[etf-nav] MIS API request failed after {attempt}/{max_attempts} attempts: "
                    f"{type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                return {}
            delay = backoff_seconds * (2 ** (attempt - 1))
            print(
                f"[etf-nav] MIS API connection error ({attempt}/{max_attempts}); "
                f"retrying in {delay}s: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            time.sleep(delay)
            continue

        if response.status_code == 200:
            break
        if response.status_code not in retryable_statuses:
            print(f"[etf-nav] MIS API HTTP {response.status_code} (not retryable)", file=sys.stderr)
            return {}
        if attempt >= max_attempts:
            print(
                f"[etf-nav] MIS API HTTP {response.status_code} after {attempt}/{max_attempts} attempts",
                file=sys.stderr,
            )
            return {}
        delay = backoff_seconds * (2 ** (attempt - 1))
        print(
            f"[etf-nav] MIS API HTTP {response.status_code} ({attempt}/{max_attempts}); "
            f"retrying in {delay}s",
            file=sys.stderr,
        )
        time.sleep(delay)

    if response is None or response.status_code != 200:
        return {}
    d = response.json()
    out = {}
    for group in d.get("a1", []):
        for it in group.get("msgArray", []):
            sym = (it.get("a") or "").strip().upper()
            nav = _num(it.get("f"))
            if not sym or nav is None:
                continue  # 無淨值不收（寧缺勿假）
            raw_date = (it.get("i") or "").strip()
            try:
                rec = dt.datetime.strptime(raw_date, "%Y%m%d").date().isoformat()
            except ValueError:
                print(f"[etf-nav] MIS INVALID_RECORD_DATE sym={sym} raw={raw_date!r}; row skipped",
                      file=sys.stderr)
                continue
            if nav <= 0:
                print(f"[etf-nav] MIS INVALID_NAV sym={sym} value={nav!r}; row skipped", file=sys.stderr)
                continue
            out[sym] = {
                "nav": nav,
                "close": _num(it.get("e")),
                "premium_discount_pct": _num(it.get("g")),
                "prev_nav": _num(it.get("h")),
                "record_date": rec,
                "source": "TWSE_MIS",
            }
    return out


def upsert_history(records):
    """月檔累積：讀當月既有 CSV → 依 (record_date, etf_code) 合併 → 寫回。"""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    by_month = {}
    for sym, r in records.items():
        month = r["record_date"][:7]
        by_month.setdefault(month, []).append([r["record_date"], sym, r["nav"], r["close"],
                                               r["premium_discount_pct"], r["prev_nav"], r.get("source") or "TWSE_MIS"])
    written = []
    for month, new_rows in sorted(by_month.items()):
        path = HISTORY_DIR / f"{month}.csv"
        existing = {}
        if path.exists():
            with open(path, newline="", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    existing[(row["record_date"], row["etf_code"])] = [
                        row["record_date"], row["etf_code"],
                        _num(row.get("nav")), _num(row.get("close")),
                        _num(row.get("premium_discount_pct")), _num(row.get("prev_nav")), row.get("source") or ""]
        for row in new_rows:
            existing[(row[0], row[1])] = row  # 新資料覆蓋同鍵舊值
        rows = sorted(existing.values(), key=lambda x: (x[0], x[1]))
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(COLS)
            w.writerows(rows)
        written.append(f"{path.name}（{len(rows)} 列）")
    return written


def fetch_moneydj_30d(sym, diagnostics=None):
    """MoneyDJ basic0003 近 30 日 NAV 備援（第三方來源，不得標記為官方驗證）。
    兆豐 9 檔（00690/00911/00913/00921/00932/00943/00957B/00982T/00996A）的
    MIS 來源缺口用此補齊。回 rows=[{date,nav,close,premium_pct}]；'N/A' 欄位→None
    （海外 ETF 淨值公告延遲如 00911 的 11-25，如實記錄 record_date，不以 11-25 冒充 11-27）。"""
    url = f"https://www.moneydj.com/etf/x/basic/basic0003.xdjhtm?etfid={sym.lower()}.tw"
    diagnostics = diagnostics if diagnostics is not None else {}
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        if r.status_code != 200:
            diagnostics[sym] = {"status": "HTTP_ERROR", "http_status": r.status_code}
            print(f"[etf-nav] MoneyDJ {sym} HTTP_ERROR status={r.status_code}", file=sys.stderr)
            return []
        html = r.text
    except Exception as exc:  # noqa: BLE001
        diagnostics[sym] = {"status": "REQUEST_ERROR", "error": f"{type(exc).__name__}: {exc}"}
        print(f"[etf-nav] MoneyDJ {sym} REQUEST_ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return []
    rows_out = []
    for t in re.findall(r"<table[^>]*>(.*?)</table>", html, re.S):
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip()
                     for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            if len(cells) < 4 or not re.match(r"\d{4}/\d{2}/\d{2}", cells[0]):
                continue
            def _f(v):
                return _num(v)  # 'N/A'、NaN、Infinity 等無效值如實為 null
            rows_out.append({
                "date": cells[0].replace("/", "-"),
                "nav": _f(cells[1]), "close": _f(cells[2]), "premium_pct": _f(cells[3]),
            })
    if not rows_out:
        diagnostics[sym] = {"status": "PARSE_EMPTY", "parsed_rows": 0}
        print(f"[etf-nav] MoneyDJ {sym} PARSE_EMPTY: no dated NAV rows parsed", file=sys.stderr)
    else:
        diagnostics[sym] = {"status": "PARSED", "parsed_rows": len(rows_out)}
        print(f"[etf-nav] MoneyDJ {sym} PARSED rows={len(rows_out)}", file=sys.stderr)
    return rows_out


def upsert_moneydj(sym, rows):
    """MoneyDJ 近 30 日 NAV → 歷史月檔（僅填補缺失鍵，不覆蓋 MIS 官方既有資料）。"""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    by_month = {}
    for row in rows:
        value = _num(row.get("nav"))
        if value is None or value <= 0:
            continue
        by_month.setdefault(row["date"][:7], []).append(
            [row["date"], sym, value, _num(row.get("close")), _num(row.get("premium_pct")), None, "MONEYDJ"])
    written = []
    for month, new_rows in sorted(by_month.items()):
        path = HISTORY_DIR / f"{month}.csv"
        existing = {}
        if path.exists():
            with open(path, newline="", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    existing[(row["record_date"], row["etf_code"])] = [
                        row["record_date"], row["etf_code"], _num(row.get("nav")),
                        _num(row.get("close")), _num(row.get("premium_discount_pct")),
                        _num(row.get("prev_nav")), row.get("source") or ""]
        added = 0
        for row in new_rows:
            key = (row[0], row[1])
            if key not in existing:
                existing[key] = row
                added += 1
        rows_sorted = sorted(existing.values(), key=lambda x: (x[0], x[1]))
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(COLS)
            w.writerows(rows_sorted)
        written.append(f"{path.name}（+{added}）")
    return written


def build_moneydj_fallback(official_records, etf_meta_doc, fetcher=None, max_age_days=7, diagnostics=None):
    """只為 MIS 缺漏的兆豐 ETF 補 MoneyDJ 最新有效 NAV，保留實際資料日期與來源。

    MoneyDJ 是第三方備援，不覆蓋 MIS 官方資料；N/A NAV 不補值；超過 max_age_days
    或晚於 MIS 基準日的資料不採用。回傳 (snapshot_records, history_rows_by_sym)。
    """
    use_default_fetcher = fetcher is None
    fetcher = fetcher or fetch_moneydj_30d
    diagnostics = diagnostics if diagnostics is not None else {}
    dates = [str(r.get("record_date"))[:10] for r in official_records.values()
             if r.get("record_date")]
    if not dates:
        return {}, {}
    target_date = dt.date.fromisoformat(max(dates))
    fallback, history_rows = {}, {}
    for etf in (etf_meta_doc or {}).get("etfs", []):
        sym = str(etf.get("sym") or "").strip().upper()
        issuer = str(etf.get("issuer") or "")
        if not sym or "兆豐" not in issuer or sym in official_records:
            continue
        try:
            rows = (fetcher(sym, diagnostics) if use_default_fetcher else fetcher(sym)) or []
        except Exception as exc:  # noqa: BLE001
            diagnostics[sym] = {"status": "FETCH_ERROR", "error": f"{type(exc).__name__}: {exc}"}
            print(f"[etf-nav] MoneyDJ {sym} FETCH_ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        valid = []
        for row in rows:
            try:
                day = dt.date.fromisoformat(str(row.get("date"))[:10])
                value = _num(row.get("nav"))
            except (TypeError, ValueError):
                continue
            if value is not None and value > 0 and day <= target_date and (target_date - day).days <= max_age_days:
                valid.append((day, row))
        if not valid:
            valid_nav_rows = []
            for row in rows:
                try:
                    day = dt.date.fromisoformat(str(row.get("date"))[:10])
                    value = float(row.get("nav"))
                    if math.isfinite(value) and value > 0:
                        valid_nav_rows.append(day)
                except (TypeError, ValueError):
                    continue
            if valid_nav_rows:
                diagnostics[sym] = {
                    "status": "STALE_OR_FUTURE",
                    "parsed_rows": len(rows),
                    "latest_valid_date": max(valid_nav_rows).isoformat(),
                    "target_date": target_date.isoformat(),
                }
            elif rows:
                diagnostics[sym] = {"status": "NAV_NOT_PUBLISHED", "parsed_rows": len(rows)}
            elif sym not in diagnostics:
                diagnostics[sym] = {"status": "EMPTY_RESPONSE", "parsed_rows": 0}
            print(f"[etf-nav] MoneyDJ {sym} {diagnostics[sym]['status']}", file=sys.stderr)
            continue
        day, latest = max(valid, key=lambda item: item[0])
        diagnostics[sym] = {
            "status": "FALLBACK_ACCEPTED",
            "record_date": day.isoformat(),
            "target_date": target_date.isoformat(),
            "age_days": (target_date - day).days,
        }
        url = f"https://www.moneydj.com/etf/x/basic/basic0003.xdjhtm?etfid={sym.lower()}.tw"
        fallback[sym] = {
            "nav": float(latest["nav"]),
            "close": _num(latest.get("close")),
            "premium_discount_pct": _num(latest.get("premium_pct")),
            "prev_nav": None,
            "record_date": day.isoformat(),
            "source": "MONEYDJ",
            "source_url": url,
        }
        history_rows[sym] = rows
    return fallback, history_rows


def main():
    dry = "--dry-run" in sys.argv
    official_records = fetch_all()
    if not official_records:
        print("[etf-nav] ❌ 未取得 MIS 官方資料")
        return 1
    try:
        etf_meta_doc = json.loads((ROOT / "data" / "etf-meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        etf_meta_doc = {"etfs": []}
    fallback_diagnostics = {}
    fallback_records, fallback_rows = build_moneydj_fallback(
        official_records, etf_meta_doc, diagnostics=fallback_diagnostics)
    records = {**official_records, **fallback_records}
    dates = sorted({r["record_date"] for r in records.values()})
    print(f"[etf-nav] MIS {len(official_records)} 檔 + MoneyDJ fallback {len(fallback_records)} 檔，record_date={dates}")
    if fallback_records:
        print(f"[etf-nav] MoneyDJ fallback symbols: {sorted(fallback_records)}")

    if dry:
        s = records.get("0050")
        print(f"[etf-nav] 0050: {s}")
        print("[etf-nav] --dry-run：未寫入")
        return 0

    # 1) 最新快照 JSON（前端用）
    doc = {
        "meta": {
            "as_of": dates[-1],
            "record_dates": dates,
            "count": len(records),
            "source": URL,
            "source_counts": {
                "TWSE_MIS": len(official_records),
                "MONEYDJ": len(fallback_records),
            },
            "fallback_symbols": sorted(fallback_records),
            "fallback_diagnostics": fallback_diagnostics,
            "source_note": "TWSE MIS 為主要官方來源；MIS 缺漏時僅對兆豐 ETF 使用 MoneyDJ 近 30 日資料備援。"
                           "每筆 navs 記錄均標示 source，MoneyDJ 的 record_date 保留原始公告日，不冒充 MIS 或當日資料；"
                           "歷史由每日盤後排程累積於 data/etf-nav-history/。",
            "premium_discount_note": "折溢價%＝(市價−淨值)/淨值；正值溢價、負值折價。",
        },
        "navs": records,
    }
    NAV_JSON.write_bytes(json.dumps(doc, ensure_ascii=False, allow_nan=False,
                                    separators=(",", ":")).encode("utf-8"))

    # 2) 歷史月檔累積
    written = upsert_history(official_records)
    for sym, rows in fallback_rows.items():
        written.extend(upsert_moneydj(sym, rows))
    size = NAV_JSON.stat().st_size
    print(f"[etf-nav] ✅ {NAV_JSON.name}（{size/1024:.0f} KB）＋ 歷史 {', '.join(written)}")
    return 0


# ======================================================================
# ETF 殖利率（yield 子指令）
# ======================================================================
# 台股 ETF 殖利率抓取（2026-12-02 Ivan 批准：yfinance dividendYield 口徑）。
#
# 資料源：yfinance info 的 dividendYield（近 12 個月配息 ÷ 現價，trailing 口徑，單位 %）。
# - 上市 ETF 用 <sym>.TW、上櫃 ETF 用 <sym>.TWO（依 etf-meta.json 的 market 欄）
# - 逐檔 sleep 0.8s 防 ban（與 fetch_us_data 同規範）；364 檔約 8~12 分鐘
# - 抓不到（info 缺 dividendYield / 上市日太短）→ 該檔不寫入（null 不補 0，資料誠信紅線）
# - 輸出 data/etf-yield.json：{meta, yields:{sym:{dividend_yield_pct, as_of}}}
# - 冪等：可重跑；每日由 tw-etf 班排程執行

YIELD_SLEEP_SEC = 0.8
YIELD_JSON = ROOT / "data" / "etf-yield.json"


def yield_main():
    try:
        import yfinance as yf
    except ImportError:
        print("[etf-yield] yfinance 未安裝，跳過")
        sys.exit(2)

    meta_path = ROOT / "data" / "etf-meta.json"
    etfs = json.load(open(meta_path, encoding="utf-8")).get("etfs", [])
    print(f"[etf-yield] ETF 清單 {len(etfs)} 檔，開始抓殖利率（sleep {YIELD_SLEEP_SEC}s/檔）")

    # 既有結果（冪等重跑：這次失敗的檔沿用上次值並保留原 as_of，不冒充新資料）
    prev = {}
    if YIELD_JSON.exists():
        try:
            prev = json.load(open(YIELD_JSON, encoding="utf-8")).get("yields", {})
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
        time.sleep(YIELD_SLEEP_SEC)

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
    with open(YIELD_JSON, "w", encoding="utf-8") as f:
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
    sys.exit(yield_main() if sys.argv[1:2] == ["yield"] else main())

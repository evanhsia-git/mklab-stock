#!/usr/bin/env python3
"""國泰 ETF 持股 → MoneyDJ「全部持股」頁備援來源。

國泰官方 API 已確認持續 HTTP 403，停止呼叫官方 API。
改讀 MoneyDJ Basic0007B 全部持股頁；此為第三方資料，不標記為國泰官方來源。
僅在頁面明確標示 ETF 代碼、全部持股、資料日期，且完整表格通過基本完整性檢查時更新。
不使用前十大頁、PCF 申購買回清單或系統日期代替持股資料。

用法：
  python skills/data/fetch_etf_holdings_cathay.py [--dry-run] [--probe] [--only 00878,00881]
"""
import html
import json
import re
import sys
import time
import datetime as dt
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "data"))
from data_rules import atomic_write_json

HOLDINGS_PATH = ROOT / "data" / "etf-holdings.json"
UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.moneydj.com/",
}
BASE = "https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm"
DELAY = 0.35
MIN_WEIGHT_TOTAL = 90.0
MAX_WEIGHT_TOTAL = 105.0

# MoneyDJ 2026-12-20 probe failed these symbols. Stop future automated attempts;
# preserve existing holdings and wait for user-supplied constituent lists.
MANUAL_HOLDINGS_REQUIRED = {
    "00657": "MoneyDJ 出現 0 權重持股（ticker=7211.JP）",
    "00736": "MoneyDJ 出現 0 權重持股（ticker=2834）",
    "00737": "MoneyDJ 持股權重合計僅 81.32%",
    "00770": "MoneyDJ 出現 0 權重持股（ticker=PLTK.US）",
    "00875": "MoneyDJ 持股權重合計僅 88.39%",
    "00893": "MoneyDJ 持股權重合計僅 88.04%",
}


class MoneyDJError(RuntimeError):
    """MoneyDJ 全部持股頁不可用或資料不完整。"""


def _plain(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def _date_from_page(page):
    plain = _plain(page)
    match = re.search(r"資料日期\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", plain)
    if not match:
        raise MoneyDJError("找不到頁面明確標示的持股資料日期")
    try:
        return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
    except ValueError as exc:
        raise MoneyDJError(f"持股資料日期無效：{match.group(0)}") from exc


def parse_moneydj_all(page, symbol):
    """解析 Basic0007B 全部持股頁，回傳 (asof, items, meta)；任何不完整訊號均 fail-closed。"""
    plain = _plain(page)
    normalized_symbol = symbol.upper()
    if "全部持股" not in plain:
        raise MoneyDJError("頁面不是「全部持股」頁，拒絕使用前十大或其他摘要頁")
    if not re.search(
        rf"\({re.escape(normalized_symbol)}\.TW\)\s*[-－—]\s*全部持股",
        plain,
        flags=re.I,
    ):
        raise MoneyDJError(f"頁面標題未能確認 ETF={normalized_symbol}，拒絕串檔")
    if any(token in plain.lower() for token in ("captcha", "access denied", "人機驗證", "請先登入")):
        raise MoneyDJError("MoneyDJ 回傳驗證／拒絕頁")

    data_date = _date_from_page(page)
    items = []
    seen = set()
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, flags=re.I | re.S):
        cells = [
            _plain(cell)
            for cell in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, flags=re.I | re.S)
        ]
        if len(cells) < 3:
            continue
        code_match = re.search(r"\(([0-9A-Z.]+)\)", cells[0], flags=re.I)
        if not code_match:
            continue
        raw_code = code_match.group(1).upper()
        # MoneyDJ 以 FITXNxx.TF 表示臺股期貨；既有 holdings schema 使用 TX 代碼。
        ticker = "TX" if raw_code.endswith(".TF") else raw_code.removesuffix(".TW")
        try:
            weight = float(cells[1].replace("%", "").replace(",", "").strip())
        except (ValueError, TypeError):
            raise MoneyDJError(f"持股 {ticker} 權重無法解析：{cells[1]!r}")
        try:
            shares_value = float(cells[2].replace(",", "").strip())
            shares = int(shares_value)
        except (ValueError, TypeError):
            shares = None
        # 權重四捨五入到小數兩位，極小部位會顯示 0.00；有股數即為真實持股，不因此捨棄整檔 ETF。
        if not ticker or not (0 <= weight <= 100) or (weight == 0 and not (shares and shares > 0)):
            raise MoneyDJError(f"持股資料值異常：ticker={ticker!r}, weight={weight!r}")
        if ticker in seen:
            raise MoneyDJError(f"持股代碼重複：{ticker}（拒絕覆蓋或合併）")
        seen.add(ticker)
        name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", cells[0])).strip()
        items.append([ticker, name or ticker, weight, shares])

    if not items:
        raise MoneyDJError("全部持股表解析為空")
    total = sum(item[2] for item in items)
    if not (MIN_WEIGHT_TOTAL <= total <= MAX_WEIGHT_TOTAL):
        raise MoneyDJError(
            f"持股權重合計 {total:.2f}% 超出合理範圍 "
            f"{MIN_WEIGHT_TOTAL:.0f}–{MAX_WEIGHT_TOTAL:.0f}%"
        )
    return data_date, items, {
        "n": len(items),
        "source_note": (
            "MoneyDJ 第三方「全部持股」頁（Basic0007B）；非國泰官方直出。"
            "n 為本次完整頁面解析列數；頁面日期為持股資料日期。"
        ),
    }


def fetch_moneydj_all(symbol):
    url = BASE
    response = requests.get(
        url,
        params={"etfid": f"{symbol.lower()}.tw"},
        headers=UA,
        timeout=25,
    )
    if response.status_code != 200:
        raise MoneyDJError(f"HTTP {response.status_code}")
    response.encoding = "utf-8"
    return parse_moneydj_all(response.text, symbol)


def valid_asof(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def unsupported_reason(symbol, entry):
    """只探測一般股票型 ETF；特殊型保留既有來源與資料，不進入 MoneyDJ 通用解析。"""
    code = str(symbol).upper()
    name = str(entry.get("name") or "")
    if code in MANUAL_HOLDINGS_REQUIRED:
        return f"人工提供成分股；停止自動探測（{MANUAL_HOLDINGS_REQUIRED[code]}）"
    if code.endswith("B"):
        return "債券 ETF（代碼尾碼 B）"
    if code.endswith("K"):
        return "特殊幣別／級別 ETF（代碼尾碼 K）"
    if code.endswith(("L", "R")):
        return "槓桿／反向 ETF（代碼尾碼 L/R）"
    if any(token in name for token in ("債", "期貨", "槓桿", "反向", "正2", "正二", "正一", "反1", "反一", "2倍", "反向")):
        return "債券／期貨／槓桿／反向特殊型 ETF"
    return None


def main():
    dry = "--dry-run" in sys.argv
    probe = "--probe" in sys.argv
    if probe and not dry:
        print("[cathay-moneydj] --probe 必須搭配 --dry-run", file=sys.stderr)
        return 2
    only = None
    if "--only" in sys.argv:
        try:
            only = {x.strip() for x in sys.argv[sys.argv.index("--only") + 1].split(",") if x.strip()}
        except IndexError:
            print("[cathay] --only 缺少代碼", file=sys.stderr)
            return 2

    with open(HOLDINGS_PATH, encoding="utf-8") as handle:
        doc = json.load(handle)
    holdings = doc.get("holdings") or {}
    cathay_entries = {
        sym: entry for sym, entry in holdings.items()
        if isinstance(entry, dict) and str(entry.get("issuer", "")).startswith("國泰")
        and (only is None or sym in only)
    }
    excluded = {
        sym: unsupported_reason(sym, entry)
        for sym, entry in cathay_entries.items()
        if unsupported_reason(sym, entry)
    }
    targets = sorted(set(cathay_entries) - set(excluded))
    print(f"[cathay-moneydj] 國泰一般股票型 ETF 目標 {len(targets)} 檔：{targets}")
    print(f"[cathay-moneydj] 排除特殊型 {len(excluded)} 檔（保留既有資料）：{excluded}")
    if not targets:
        print("[cathay-moneydj] 找不到符合條件的國泰 ETF，拒絕回報成功", file=sys.stderr)
        return 1

    ok, failed = [], []
    total_rows = 0
    for index, symbol in enumerate(targets, 1):
        current = holdings[symbol]
        try:
            asof, items, meta = fetch_moneydj_all(symbol)
            old_asof = str(current.get("asof") or "").replace("/", "-")
            if not valid_asof(asof):
                raise MoneyDJError(f"來源日期無效：{asof!r}")
            if old_asof and asof < old_asof:
                raise MoneyDJError(f"來源日期 {asof} 早於既有日期 {old_asof}，保留舊資料")
            if not dry:
                updated = dict(current)
                updated.update({
                    "n": meta["n"],
                    "src": "MONEYDJ_ALL",
                    "asof": asof,
                    "items": items,
                    "n_listed": len(items),
                    "source_note": meta["source_note"],
                })
                updated.pop("stale", None)
                holdings[symbol] = updated
            ok.append(symbol)
            total_rows += len(items)
            print(f"  [{index}/{len(targets)}] {symbol} OK rows={len(items)} asof={asof}")
        except Exception as exc:
            failed.append(symbol)
            if symbol in holdings:
                holdings[symbol]["stale"] = True
            print(f"  [{index}/{len(targets)}] {symbol} FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        if index < len(targets):
            time.sleep(DELAY)

    print(
        f"\n[cathay-moneydj] 成功 {len(ok)}/{len(targets)}；"
        f"失敗 {len(failed)}；解析持股列 {total_rows}"
    )
    if failed:
        print(f"[cathay-moneydj] 失敗清單：{failed}", file=sys.stderr)
    if dry:
        print("[cathay-moneydj] --dry-run：未寫入")
        if probe:
            print("[cathay-moneydj] --probe：診斷模式；逐檔失敗已列出，不阻擋其他唯讀檢查")
            return 0
        return 0 if not failed else 1
    if ok:
        doc["holdings"] = holdings
        from collections import Counter
        counts = Counter((entry or {}).get("src") for entry in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(counts)
        doc.setdefault("meta", {})["note"] = (
            "n = 可證實的成份股總數；前十大或無法證實完整性的來源 n 保留 null。"
            "src：FUBON/YUANTA＝投信官方直出；CATHAY＝歷史國泰官方來源（僅舊資料殘留）；"
            "MONEYDJ_ALL＝MoneyDJ 第三方全部持股頁，非投信官方直出；"
            "CMoney/YFINANCE＝第三方備援，依各 entry 的 source_note 判斷揭露範圍。"
        )
        out_size = atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[cathay-moneydj] 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB）")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

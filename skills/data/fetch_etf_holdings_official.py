#!/usr/bin/env python3
"""投信 ETF 持股抓取：國泰、聯邦、大華銀、富蘭克林華美 → data/etf-holdings.json。

四個來源各自獨立執行、各自回報成敗，由 scripts/update_state.py 的 HOLDINGS_SOURCES 逐一呼叫。
其他投信見 fetch_etf_holdings_active.py。

用法：
  python3 skills/data/fetch_etf_holdings_official.py cathay [--dry-run] [--probe] [--only 00878,00881]
  python3 skills/data/fetch_etf_holdings_official.py usitc  [--dry-run]
  python3 skills/data/fetch_etf_holdings_official.py uobam  [--dry-run]
  python3 skills/data/fetch_etf_holdings_official.py ftft   [--dry-run]
"""
import datetime as dt
import html
import io
import json
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "data"))
from data_rules import atomic_write_json, delisted_symbols, is_holding_outdated  # noqa: E402
import stock_list  # noqa: E402

HOLDINGS_PATH = ROOT / "data" / "etf-holdings.json"
BACK_DAYS = 4


# ======================================================================
# 國泰（MoneyDJ 全部持股頁）
# ======================================================================
# 國泰 ETF 持股 → MoneyDJ「全部持股」頁備援來源。
#
# 國泰官方 API 已確認持續 HTTP 403，停止呼叫官方 API。
# 改讀 MoneyDJ Basic0007B 全部持股頁；此為第三方資料，不標記為國泰官方來源。
# 僅在頁面明確標示 ETF 代碼、全部持股、資料日期，且完整表格通過基本完整性檢查時更新。
# 不使用前十大頁、PCF 申購買回清單或系統日期代替持股資料。
#
# 用法：
#   python skills/data/fetch_etf_holdings_official.py cathay [--dry-run] [--probe] [--only 00878,00881]

CATHAY_UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.moneydj.com/",
}
CATHAY_BASE = "https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm"
CATHAY_DELAY = 0.35
MIN_WEIGHT_TOTAL = 90.0
MAX_WEIGHT_TOTAL = 105.0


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
    # 只讀全部持股表：頁面側欄另有熱門 ETF 等表格，同樣是「名稱、數字」的列
    table = re.search(r'<table[^>]*id="[^"]*_stable3"[^>]*>(.*?)</table>', page, flags=re.I | re.S)
    if not table:
        raise MoneyDJError("找不到全部持股表")
    rows = {}
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table.group(1), flags=re.I | re.S):
        cells = [
            _plain(cell)
            for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, flags=re.I | re.S)
        ]
        if len(cells) < 3:
            continue  # 表頭
        # 部分海外股票與海外期貨沒有代號，以名稱識別；略過會讓權重合計不足而整檔失敗
        code_match = re.search(r"\(([0-9A-Z./-]+\.[A-Z]+)\)$", cells[0], flags=re.I)
        name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)$", "", cells[0]) if code_match else cells[0]).strip()
        raw_code = (code_match.group(1) if code_match else name).upper()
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
        # 同代號同名稱分列（例如 00770 的 BELFB.US）是同一證券的不同部位，合併權重與股數；
        # 整張表重複時權重合計會超出上限，仍會被擋下
        old = rows.setdefault((ticker, name or ticker), [0.0, None])
        old[0] = round(old[0] + weight, 4)
        old[1] = shares if old[1] is None else old[1] + (shares or 0)

    codes = [code for code, _ in rows]
    if len(codes) != len(set(codes)):
        dup = sorted({code for code in codes if codes.count(code) > 1})
        raise MoneyDJError(f"持股代碼重複但名稱不同：{dup}（拒絕覆蓋或合併）")
    items = [[code, name, weight, shares] for (code, name), (weight, shares) in rows.items()]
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
    url = CATHAY_BASE
    response = requests.get(
        url,
        params={"etfid": f"{symbol.lower()}.tw"},
        headers=CATHAY_UA,
        timeout=25,
    )
    if response.status_code != 200:
        raise MoneyDJError(f"HTTP {response.status_code}")
    response.encoding = "utf-8"
    return parse_moneydj_all(response.text, symbol)


def _taipei_today():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).date().isoformat()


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
    if code.endswith("B"):
        return "債券 ETF（代碼尾碼 B）"
    if code.endswith("K"):
        return "特殊幣別／級別 ETF（代碼尾碼 K）"
    if code.endswith(("L", "R")):
        return "槓桿／反向 ETF（代碼尾碼 L/R）"
    if any(token in name for token in ("債", "期貨", "槓桿", "反向", "正2", "正二", "正一", "反1", "反一", "2倍", "反向")):
        return "債券／期貨／槓桿／反向特殊型 ETF"
    return None


def cathay_main():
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
    today = _taipei_today()
    delisted = delisted_symbols(today)
    cathay_entries = {
        sym: entry for sym, entry in holdings.items()
        if isinstance(entry, dict) and str(entry.get("issuer", "")).startswith("國泰")
        and (only is None or sym in only) and sym not in delisted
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
            # 資料仍在期限內（例如已由其他來源更新）時不標失敗，避免把新資料顯示成來源失敗
            if symbol in holdings and is_holding_outdated(holdings[symbol], today):
                holdings[symbol]["stale"] = True
            print(f"  [{index}/{len(targets)}] {symbol} FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        if index < len(targets):
            time.sleep(CATHAY_DELAY)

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


# ======================================================================
# 聯邦（官方 PCF）
# ======================================================================
# 聯邦投信官方 PCF 申贖組合 → data/etf-holdings.json（官方來源升級）。
#
# 來源鏈位置：富邦／元大／國泰官方 → **聯邦官方（本腳本，2026-11-23 新增）** → CMoney → yfinance。
# 此前聯邦 2 檔（009804、009825）全靠 CMoney（前 10 大）；本腳本改用聯邦官方 PCF 申贖組合。
#
# ⚠️ 資料語意（資料誠信紅線）：PCF＝申贖組合，不等於全部持股。
# 本腳本輸出以 coverage_pct（權重合計）如實標示涵蓋率；實測 009804=99.43%、009825=99.44%。
#
# 流程：
#   1. POST /CustCenter/BuyBackList  form {FundNo=<ETF代號>, sDate=YYYYMMDD}
#      （sDate 由今天往回試最多 4 天；無需登入/Cookie）
#   2. 解析 4 張表：申贖公告（淨值/受益單位）→ 期貨表（TX 等口數/權重）→ 成分股表（代號/名稱/股數/權重）
#   3. 海外型代號「CHYM US」剝國別後綴（同台新規則）；期貨不混入持股 items（語意不同），
#      以 extra['futures'] 保留並計入涵蓋率驗證
#   4. 更新 data/etf-holdings.json 對應檔（entry 結構不變；src='USITC'）
#
# 用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_holdings_official.py usitc [--dry-run]

USITC_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
URL = "https://www.usitc.com.tw/CustCenter/BuyBackList"
USITC_DELAY = 0.5  # 禮貌間隔
USITC_ISSUER = "聯邦投信"


def fetch_pcf(fund_no):
    """由今天往回試 sDate；回 (html, day) 或 (None, None)。"""
    today = dt.date.today()
    for back in range(BACK_DAYS):
        day = today - dt.timedelta(days=back)
        r = requests.post(URL, data={"FundNo": fund_no, "sDate": day.strftime("%Y%m%d")},
                          headers=USITC_UA, timeout=20)
        if r.status_code != 200 or len(r.content) < 2000:
            continue
        t = r.text
        if "查無任何資料" in t and "無任何資料" in t and "股票代號" not in t:
            continue
        if "股票代號" not in t:
            continue
        return t, day
    return None, None


def strip_country(code):
    """「CHYM US」→「CHYM」（剝國別後綴，僅處理 大寫字母+空格+2 大寫）。"""
    m = re.match(r"^([A-Z0-9.]+)\s+([A-Z]{2})$", code.strip())
    return m.group(1) if m else code.strip()


def _cells(row_html):
    return [re.sub(r"<[^>]+>", "", c).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, re.S)]


def _f(s):
    try:
        return float(str(s).replace("%", "").replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def parse(html):
    """解析 4 張表 → (items, asof, extra)。items=[[代號,名稱,權重,股數],…]（PCF 完整清單）。"""
    tbls = re.findall(r"<table.*?</table>", html, re.S)
    items, futures = [], []
    extra = {"nav": None, "units": None, "aum": None}  # type: dict

    for tb in tbls:
        rows = [r for r in ( _cells(x) for x in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)) if r]
        if not rows:
            continue
        head = " ".join(rows[0])

        if "股票代號" in head and "權重" in head:  # 成分股表
            for row in rows[1:]:
                if len(row) < 4:
                    continue
                code, name = strip_country(row[0]), row[1]
                if not code or code in ("股票代號",):
                    continue
                weight, shares = _f(row[3]), _f(row[2])
                if weight is None or not (0 < weight < 100):
                    continue  # 無權重的列不收（寧缺勿假）
                items.append([code, name, weight, int(shares) if shares is not None else None])

        elif "期貨代碼" in head or "期貨名稱" in head:  # 期貨表（不混入持股）
            for row in rows[1:]:
                if len(row) >= 4 and row[0] and row[0] != "期貨代碼":
                    w = _f(row[3])
                    if w is not None and 0 <= w < 100:
                        futures.append([row[0], row[1], w, row[4] if len(row) > 4 else None])

        elif "基金淨資產價值" in head and "淨值" in head and len(rows) > 1:  # 淨值表
            vals = rows[1]
            if len(vals) >= 3:
                for v, k in zip(vals, ("aum", "units", "nav")):
                    m = re.search(r"([\d,]+(?:\.\d+)?)", str(v))
                    if m:
                        extra[k] = float(m.group(1).replace(",", ""))

    # 頁首另有「適用交易日」（下一個交易日），持股基準日以「資料日期」為準
    asof_m = re.search(r"資料日期：\s*(\d{4}-\d{2}-\d{2})", html)
    asof = asof_m.group(1) if asof_m else None
    return items, asof, ({"futures": futures, **extra} if (futures or extra.get("nav")) else None)


def usitc_validate(sym, items, futures):
    """資料誠信驗證：權重合計 50~105%、重複代號、負值。回 (ok, 訊息)。"""
    codes = [it[0] for it in items]
    if len(codes) != len(set(codes)):
        return False, f"{sym}: 重複代號"
    if any(it[3] is not None and it[3] < 0 for it in items):
        return False, f"{sym}: 負股數"
    total = sum(it[2] for it in items) + sum(f[2] for f in futures)
    if not (50 <= total <= 105):
        return False, f"{sym}: 權重合計 {total:.2f}% 超界"
    return True, f"股票 {len(items)} 筆＋期貨 {len(futures)} 筆，合計權重 {total:.2f}%"


def usitc_main():
    dry = "--dry-run" in sys.argv
    with open(HOLDINGS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    holdings = doc.get("holdings") or {}
    # 官方商品頁下拉即此 2 檔（2026-11-23 實測）；以 issuer 欄為準動態取得
    targets = sorted(s for s, v in holdings.items()
                     if "聯邦" in ((v or {}).get("issuer") or ""))
    print(f"[usitc] etf-holdings.json 現有 {len(holdings)} 檔；聯邦標的：{targets}")
    if not targets:
        print("[usitc] 無標的，結束")
        return 0

    ok, fail = [], []
    for i, sym in enumerate(targets, 1):
        html, day = fetch_pcf(sym)
        items, asof, extra = parse(html) if html else (None, None, None)
        if not items:
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym} ❌ 無 PCF 資料（往回試 {BACK_DAYS} 日皆空）")
            continue
        futures = (extra or {}).get("futures", [])
        vok, vmsg = usitc_validate(sym, items, futures)
        if not vok:
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym} ❌ 驗證失敗：{vmsg}")
            continue
        current = holdings.get(sym) or {}
        incoming_asof = str(asof or (day.isoformat() if day else "")).replace("/", "-")
        current_asof = str(current.get("asof") or "").replace("/", "-")
        if current_asof > dt.date.today().isoformat():  # 舊版誤存的未來日期，不能擋住正確資料
            current_asof = ""
        if current_asof and (not incoming_asof or incoming_asof < current_asof):
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym} ⏭ PCF 日期 {incoming_asof} 舊於現有 {current_asof}，保留舊值")
            continue
        ok.append(sym)
        if not dry:
            e = holdings.get(sym) or {}
            holdings[sym] = {
                "name": e.get("name") or "",
                "market": e.get("market") or "TWSE",
                "issuer": USITC_ISSUER,
                "n": len(items),
                "src": "USITC",
                "asof": asof or (day.isoformat() if day else None),
                "items": items,
                "n_listed": len(items),
                # PCF 同頁官方基本面（供 verify_pcf_nav 交叉核對 TWSE MIS 淨值）
                "nav": (extra or {}).get("nav"),
                "units": (extra or {}).get("units"),
                "futures": (extra or {}).get("futures") or [],
            }
        print(f"  [{i}/{len(targets)}] {sym} ✅ {vmsg}，asof={asof}，"
              f"官方淨值={((extra or {}).get('nav'))}，官方單位數={((extra or {}).get('units'))}")
        time.sleep(USITC_DELAY)

    print(f"\n[usitc] 成功 {len(ok)}／失敗 {len(fail)}")
    if fail:
        print(f"[usitc] 失敗清單: {fail}")
    if dry:
        print("[usitc] --dry-run：未寫入")
        return 0
    if ok:
        doc["holdings"] = holdings
        from collections import Counter
        src_count = Counter((v or {}).get("src") for v in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(src_count)
        doc["meta"]["note"] = ("n = 可證實的成份股總數（官方直出完整清單者）；只取得權重前 10 大、"
                               "無法證實總數時為 null。src：CATHAY/FUBON/YUANTA/USITC/UOBAM＝投信官方直出，"
                               "CMoney＝第三方備援（前 10 大），YFINANCE＝yfinance 備援。"
                               "USITC/UOBAM 為 PCF 申贖組合（涵蓋率>98%，非全部持股）。")
        out_size = atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[usitc] ✅ 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB），src_counts={dict(src_count)}")
    return 1 if fail else 0


# ======================================================================
# 大華銀（官方 PCF）
# ======================================================================
# 大華銀投信官方 PCF 申贖組合 → data/etf-holdings.json（官方來源升級）。
#
# 來源鏈位置：富邦／元大／國泰／聯邦官方 → **大華銀官方（本腳本）** → CMoney → yfinance。
# 6 檔標的：00918、009815、009829、00959B、00983B、00984B。
#
# ⚠️ TLS 前置條件（2026-11-23）：
#   www.uobam.com.tw 的 server 不送中繼憑證（只送 leaf，verify error num=20/21），
#   issuer＝Chunghwa Telecom GCC R46 OV TLS CA 2025（GlobalSign 代管）。
#   **必須**先取得該中繼憑證並組 CA bundle，本腳本才能跑（禁止 verify=False 進入正式流程）：
#     1. 取得中繼憑證 DER/PEM（來源任一）：
#        - crt.sh 搜「Chunghwa Telecom GCC R46 OV TLS CA 2025」下載任一未過期者
#        - Chrome 開 https://www.uobam.com.tw（Chrome 會 AIA fetching）→ 憑證檢視器匯出中繼
#     2. 組 bundle： cat $(python3 -c 'import certifi;print(certifi.where())') 中繼.pem > skills/data/certs/uobam-bundle.pem
#     3. bundle 存在才會執行；否則明確退出（不猜測、不關閉驗證）。
#
# 資料語意（資料誠信紅線）：PCF＝申贖組合，不等於全部持股；輸出以 items 權重合計（涵蓋率）如實標示。
# 實測涵蓋率（2026-11-21 基準）：00918 99.76%、009815 98.19%、009829 98.83%、
# 00959B 98.38%（債券型 73 筆）、00983B 98.80%（40 筆，債）、00984B 98.00%（66 筆，債）。
#
# 流程：
#   1. 基金 ID 對照（2026-11-23 瀏覽器實測取得，React 下拉 native setter 觸發）：
#      00918=88329556、009815=00648622、009829=00719554、00959B=00515073、
#      00983B=00580860、00984B=00580854（若失效可從 PCF 頁重新觸發取得）
#   2. GET /api/WebSite/pcfexcel/{基金ID}/{YYYYMMDD}（由今天往回試最多 4 天）→ XLSX
#   3. 解析持股表（股票：股票代號/名稱/權重/股數；債券：債券代號/名稱/權重/面額）
#      + 表頭區官方基本面（淨資產/受益單位/每單位淨值）
#   4. 更新 data/etf-holdings.json（src='UOBAM'）
#
# 用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_holdings_official.py uobam [--dry-run]

CERT_DIR = ROOT / "skills" / "data" / "certs"
BUNDLE = CERT_DIR / "uobam-bundle.pem"
UOBAM_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
UOBAM_BASE = "https://www.uobam.com.tw/api/WebSite"
UOBAM_DELAY = 0.4
UOBAM_ISSUER = "大華銀投信"
FUND_IDS = {
    "00918": "88329556",
    "009815": "00648622",
    "009829": "00719554",
    "00959B": "00515073",
    "00983B": "00580860",
    "00984B": "00580854",
}
CODE_PAT_STOCK = re.compile(r"^[A-Z0-9]{1,6}\s?[A-Z]{2}$|^\d{4}[A-Z]?$|^\d{6}\.?\d*$")
CODE_PAT_BOND = re.compile(r"^US[A-Z0-9]{6,12}$|^[A-Z0-9]{2,5}\s\d")


def load_verify():
    """載入自訂 CA bundle（必須存在——不關閉憑證驗證）。"""
    if not BUNDLE.exists():
        sys.exit(f"[uobam] ❌ 缺中繼憑證 bundle：{BUNDLE}\n"
                 f"  取得方式見本檔 docstring（TLS 前置條件）；取得後組好 bundle 再執行。")
    import certifi
    # bundle 應為 certifi + 中繼；直接回傳路徑
    return str(BUNDLE)


def fetch_excel(fid, verify):
    """由今天往回試日期；回 (bytes, day) 或 (None, None)。"""
    today = dt.date.today()
    for back in range(BACK_DAYS):
        day = today - dt.timedelta(days=back)
        try:
            r = requests.get(f"{UOBAM_BASE}/pcfexcel/{fid}/{day.strftime('%Y%m%d')}",
                             headers=UOBAM_UA, timeout=20, verify=verify)
        except requests.exceptions.SSLError as ex:
            print(f"  [warn] SSL：{str(ex)[:60]}——bundle 是否含 R46 中繼？")
            return None, None
        if r.status_code == 200 and len(r.content) > 1500 and r.content[:2] == b"PK":
            return r.content, day
    return None, None


def parse_xlsx(content):
    """解析 PCF Excel → (items, asof, extra, kind)。items=[[代號,名稱,權重,股數/面額],…]"""
    import warnings
    warnings.filterwarnings("ignore")
    import pandas as pd
    df = pd.read_excel(io.BytesIO(content), header=None)
    flat = [[("" if pd.isna(c) else str(c)) for c in row] for row in df.values.tolist()]

    # 表頭列（含「權重」）→ 判斷股票/債券型
    hi, kind = None, None
    for i, row in enumerate(flat):
        joined = " ".join(row)
        if "權重" in joined:
            if "股票代號" in joined:
                kind = "stock"
            elif "債券代號" in joined:
                kind = "bond"
            hi = i
            break
    if hi is None:
        return None, None, None, None

    pat = CODE_PAT_STOCK if kind == "stock" else CODE_PAT_BOND
    items = []
    for row in flat[hi + 1:]:
        code = row[0].strip()
        if not code or not pat.match(code):
            continue
        weight = None
        for cell in row[1:]:
            try:
                v = float(cell.replace("%", "").replace(",", ""))
            except (ValueError, TypeError):
                continue
            if 0 < v < 100:
                weight = v
                break
        if weight is None:
            continue
        qty = None
        for cell in reversed(row[1:]):
            try:
                v = float(cell.replace(",", ""))
            except (ValueError, TypeError):
                continue
            if v > 100:  # 股數/面額量級
                qty = v
                break
        items.append([code, row[1].strip(), weight, int(qty) if qty is not None else None])

    # 官方基本面（表頭區）
    extra = {}
    for row in flat[:12]:
        joined = " ".join(row)
        for key, kw in (("aum", "基金凈資產"), ("units", "已發行受益"), ("nav", "每受益權單")):
            if kw in joined and key not in extra:
                nums = re.findall(r"([\d,]+(?:\.\d+)?)", " ".join(row[1:]))
                if nums:
                    extra[key] = float(nums[-1].replace(",", ""))

    asof = None
    for row in flat[:12]:
        m = re.search(r"(\d{4}/\d{1,2}/\d{1,2})", " ".join(row))
        if m:
            asof = dt.datetime.strptime(m.group(1), "%Y/%m/%d").date().isoformat()
            break
    return items, asof, (extra or None), kind


def uobam_validate(sym, items):
    """資料誠信驗證：權重合計 50~105%、重複代號、負值。"""
    codes = [it[0] for it in items]
    if len(codes) != len(set(codes)):
        return False, "重複代號"
    if any(it[3] is not None and it[3] < 0 for it in items):
        return False, "負股數"
    total = sum(it[2] for it in items)
    if not (50 <= total <= 105):
        return False, f"權重合計 {total:.2f}% 超界"
    return True, f"{len(items)} 筆（PCF 申贖組合），權重合計 {total:.2f}%"


def uobam_main():
    dry = "--dry-run" in sys.argv
    verify = load_verify()

    with open(HOLDINGS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    holdings = doc.get("holdings") or {}
    targets = sorted(s for s in FUND_IDS if s in holdings)
    print(f"[uobam] bundle={BUNDLE.exists()}；標的 {len(targets)}/{len(FUND_IDS)}：{targets}")

    ok, fail = [], []
    for i, sym in enumerate(targets, 1):
        content, day = fetch_excel(FUND_IDS[sym], verify)
        items, asof, extra, kind = parse_xlsx(content) if content else (None, None, None, None)
        if not items:
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym}（{FUND_IDS[sym]}）❌ 無 PCF 資料")
            continue
        vok, vmsg = uobam_validate(sym, items)
        if not vok:
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym} ❌ 驗證失敗：{vmsg}")
            continue
        current = holdings.get(sym) or {}
        incoming_asof = str(asof or (day.isoformat() if day else "")).replace("/", "-")
        current_asof = str(current.get("asof") or "").replace("/", "-")
        if current_asof and (not incoming_asof or incoming_asof < current_asof):
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym} ⏭ PCF 日期 {incoming_asof} 舊於現有 {current_asof}，保留舊值")
            continue
        ok.append(sym)
        if not dry:
            e = holdings.get(sym) or {}
            holdings[sym] = {
                "name": e.get("name") or "",
                "market": e.get("market") or "TWSE",
                "issuer": UOBAM_ISSUER,
                "n": len(items),
                "src": "UOBAM",
                "asof": asof or (day.isoformat() if day else None),
                "items": items,
                "n_listed": len(items),
                # PCF 同檔官方基本面（供 verify_pcf_nav 交叉核對 TWSE MIS 淨值）
                "aum": (extra or {}).get("aum"),
                "units": (extra or {}).get("units"),
                "nav": (extra or {}).get("nav"),
            }
        print(f"  [{i}/{len(targets)}] {sym} ✅ {vmsg}（{kind}型），asof={asof}，"
              f"官方淨資產={(extra or {}).get('aum')}")
        time.sleep(UOBAM_DELAY)

    print(f"\n[uobam] 成功 {len(ok)}／失敗 {len(fail)}")
    if fail:
        print(f"[uobam] 失敗清單: {fail}")
    if dry:
        print("[uobam] --dry-run：未寫入")
        return 0
    if ok:
        doc["holdings"] = holdings
        from collections import Counter
        src_count = Counter((v or {}).get("src") for v in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(src_count)
        out_size = atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[uobam] ✅ 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB），src_counts={dict(src_count)}")
    return 1 if fail else 0


# ======================================================================
# 富蘭克林華美（基金月報前十大）
# ======================================================================
# 富蘭克林華美投信「基金月報」官方前十大 → data/etf-holdings.json（來源升級）。
#
# 來源鏈位置：富邦／元大／國泰／聯邦／大華銀官方 PCF → **FTFT 月報官方 top10（本腳本）** → CMoney top10 → yfinance。
# 僅對「月報前十大名稱可可靠匹配台股代號」的基金生效（海外型/債券型名稱無可靠市場代號，
# 匹配率過低時整檔跳過、保留 CMoney——寧缺勿假）。
#
# 資料語意（資料誠信紅線）：月報前十大＝官方來源、月底基準（asof＝月報「資料日期」）；
# 筆數上限 10（非完整持股），涵蓋率無法自月報得知（前十大僅部分覆蓋）——如實以 n≤10 標示。
#
# 流程：
#   1. GET /official/api/newetf/Fund6/Detail/{1..30} → fileTitle 含「月報」的記錄（fundId → fileUrl）
#      （fundId 對照：GET Fund/GetFundId?FtftId={商品頁id}，或本腳本內快照對照）
#   2. 下載 PDF → pypdf 抽文字 → 解析「前十大投資標的」表（僅收「… 權重 產業 臺灣」列＝台股型）
#   3. 名稱→代號：stocks.json 精確匹配 → 唯一字首匹配（鈊象→鈊象電子）
#   4. src='FTFT_MONTHLY'
#
# 用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_holdings_official.py ftft [--dry-run]
# 注意：需要 requests＋pypdf（quant venv）；pypdf 缺時 sys.exit。

FTFT_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
FTFT_BASE = "https://www.ftft.com.tw"
API = FTFT_BASE + "/official/api/newetf"
FTFT_DELAY = 0.5
MIN_MATCH = 5  # 匹配數 <5 → 整檔跳過（保留 CMoney）


def try_import_pypdf():
    try:
        from pypdf import PdfReader
        return PdfReader
    except ImportError:
        sys.exit("需要 pypdf（請用 /root/venvs/quant/bin/python3 執行，或 pip install pypdf）")


def get_monthly_urls():
    """掃檔案記錄 id 1..30 → {fundId: 月報url}。"""
    out = {}
    for i in range(1, 31):
        try:
            r = requests.get(f"{API}/Fund6/Detail/{i}", headers=FTFT_UA, timeout=15)
            if r.status_code != 200 or r.content[:1] != b"{":
                continue
            j = r.json()
            fid, title, url = j.get("fundId"), (j.get("fileTitle") or ""), (j.get("fileUrl") or "")
            if fid and "月報" in title and url:
                out.setdefault(fid, url)
        except Exception:
            pass
        time.sleep(0.15)
    return out


def get_fundid_map():
    """FtftId（商品頁 id）→ fundId → ETF 代號（014 對照由 GetFundId 取得）。"""
    # 商品頁 id ↔ 代號（2026-11-23 實測；官網改版時以 etf/product 頁重新對照）
    ftft_ids = {"00899": 130, "00905": 131, "00961": 162, "00982B": 173, "00986B": 176, "009831": 191}
    out = {}
    for sym, ftid in ftft_ids.items():
        try:
            r = requests.get(f"{API}/Fund/GetFundId", params={"FtftId": ftid}, headers=FTFT_UA, timeout=15)
            j = r.json()
            if j.get("fundId"):
                out[sym] = j["fundId"]
        except Exception:
            pass
        time.sleep(0.15)
    return out


def parse_top10_text(full, name_map):
    """解析月報文字 → (items, asof, stats)。items=[[代號,名稱,權重],…]（僅臺灣列）。"""
    i = full.find("前十大")
    if i < 0:
        return None, None, {"reason": "月報無前十大表"}
    seg = full[i:i + 800]
    dm = re.search(r"資料日期[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", full)
    asof = None
    if dm:
        asof = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"

    # 列模式：名稱 權重 產業 臺灣（海外/債券列國家非臺灣，自動排除）
    rows = re.findall(r"([^\s0-9][^\s]{1,14})\s+([\d.]{1,6})\s+[^\s]{2,12}\s+臺灣", seg)
    items, unmatched = [], []
    for name, w in rows:
        try:
            weight = float(w)
        except ValueError:
            continue
        if not (0 < weight < 100) or len(items) >= 10:
            continue
        code = name_map.get(name)
        if code is None:
            # 唯一字首匹配（月報簡稱 vs 證券全名：鈊象→鈊象電子）
            cands = [s for n, s in name_map.items() if n.startswith(name)]
            code = cands[0] if len(cands) == 1 else None
        if code is None:
            unmatched.append(name)
            continue
        items.append([code, name, weight])
    return items, asof, {"unmatched": unmatched, "total_rows": len(rows)}


def parse_top10(pdf_bytes, name_map):
    """PDF → 文字 → parse_top10_text。"""
    PdfReader = try_import_pypdf()
    rd = PdfReader(io.BytesIO(pdf_bytes))
    full = "\n".join((p.extract_text() or "") for p in rd.pages)
    return parse_top10_text(full, name_map)


def ftft_main():
    dry = "--dry-run" in sys.argv
    with open(HOLDINGS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    holdings = doc.get("holdings") or {}
    stocks = stock_list.load(ROOT)["stocks"]

    # 名稱→代號 map（全證券；同名取先者，台股為主）
    name_map = {}
    for r in stocks:
        nm = (r.get("name") or "").strip()
        if nm:
            name_map.setdefault(nm, r["sym"])

    # 已下市的 ETF（例如 00986B）不會再有月報，續抓只會讓整個來源一直失敗；既有持股保留
    delisted = delisted_symbols(_taipei_today())
    fids = {sym: fid for sym, fid in get_fundid_map().items() if sym not in delisted}
    urls = get_monthly_urls()
    print(f"[ftft-monthly] fundId 對照 {len(fids)} 檔；月報 {len(urls)} 份")

    ok, fail = [], []
    for sym, fid in sorted(fids.items()):
        url = urls.get(fid)
        cur = (holdings.get(sym) or {})
        if cur.get("src") not in ("CMONEY", "YFINANCE", "", None):
            print(f"  {sym}: 既有 src={cur.get('src')}（非備援），不覆蓋")
            continue
        if not url:
            fail.append(sym)
            print(f"  {sym}（fundId={fid}）❌ 無月報記錄")
            continue
        r = requests.get(url, headers=FTFT_UA, timeout=30)
        if r.status_code != 200 or r.content[:4] != b"%PDF":
            fail.append(sym)
            print(f"  {sym} ❌ 月報下載失敗 HTTP {r.status_code}")
            continue
        items, asof, stats = parse_top10(r.content, name_map)
        if not items or len(items) < MIN_MATCH:
            fail.append(sym)
            print(f"  {sym} ⏭ 匹配不足（{len(items or [])} 筆<{MIN_MATCH}，unmatched={stats.get('unmatched')}）→ 保留 {cur.get('src')}")
            continue
        current_asof = str(cur.get("asof") or "").replace("/", "-")
        incoming_asof = str(asof or "").replace("/", "-")
        if current_asof and (not incoming_asof or incoming_asof < current_asof):
            fail.append(sym)
            print(f"  {sym} ⏭ 月報日期 {incoming_asof} 舊於現有 {current_asof}，保留舊值")
            continue
        ok.append(sym)
        if not dry:
            holdings[sym] = {
                "name": cur.get("name") or "",
                "market": cur.get("market") or "TWSE",
                "issuer": cur.get("issuer") or "富蘭克林華美投信",
                "n": len(items),
                "src": "FTFT_MONTHLY",
                "asof": asof,
                "items": items,
                "n_listed": len(items),
            }
        print(f"  {sym} ✅ 官方前十大 {len(items)} 筆（匹配自月報），asof={asof}，"
              f"unmatched={stats.get('unmatched') or '無'}")
        time.sleep(FTFT_DELAY)

    print(f"\n[ftft-monthly] 升級 {len(ok)}／跳過 {len(fail)}")
    if dry:
        print("[ftft-monthly] --dry-run：未寫入")
        return 0
    if ok:
        doc["holdings"] = holdings
        from collections import Counter
        src_count = Counter((v or {}).get("src") for v in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(src_count)
        doc["meta"]["note"] = doc["meta"].get("note", "") + " FTFT_MONTHLY＝富蘭克林華美基金月報官方前十大（月底基準，台股名稱匹配代號，海外/債券型月報名稱無可靠代號故保留 CMoney）。"
        out_size = atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[ftft-monthly] ✅ 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB），src_counts={dict(src_count)}")
    return 1 if fail else 0


SOURCES = {"cathay": cathay_main, "usitc": usitc_main, "uobam": uobam_main, "ftft": ftft_main}


def main():
    source = sys.argv[1] if len(sys.argv) > 1 else ""
    if source not in SOURCES:
        print(f"用法：fetch_etf_holdings_official.py {{{'|'.join(SOURCES)}}} [--dry-run]", file=sys.stderr)
        return 2
    return SOURCES[source]()


if __name__ == "__main__":
    sys.exit(main())

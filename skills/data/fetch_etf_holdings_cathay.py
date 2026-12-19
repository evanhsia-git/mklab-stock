#!/usr/bin/env python3
"""國泰投信官方持股 → data/etf-holdings.json（官方來源升級）。

來源鏈位置：富邦／元大官方 → **國泰官方（本腳本，2026-11-22 新增）** → CMoney → yfinance。
此前國泰系 ~44 檔全靠 CMoney（只有前 10 大）；本腳本改用國泰官方 API 取完整持股。

流程：
  1. GET api/ETF/GetRealTimeEstimateNavList → stockCode→fundCode 對照（44/44，含加掛股共用碼）
  2. GET api/ETF/DownloadETFWeightExcel?FundCode={內部碼}&SearchDate={YYYY/MM/DD} → 官方 Excel
     （ SearchDate 由今天往回試最多 4 天；以 Excel 內「YYYY/MM/DD基金持股權重」日期為 asof ）
  3. 解析完整持股（代號/名稱/股數/權重），更新 data/etf-holdings.json 對應檔
     （entry 結構不變：name/market/issuer/n/src/asof/items/n_listed；src='CATHAY'）

用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_holdings_cathay.py [--dry-run]
注意：需要 pandas/openpyxl（quant venv）。無效 FundCode 的特徵是 HTTP 200 + 0 bytes。403/429/5xx 不得當成無資料；國泰 PCF 公開頁雖可查申購買回資訊，但尚未驗證「基金持股」連結是否提供與本資料集同口徑的完整持股，因此不得直接把申購籃子當成基金實際持股備援。
"""
import io
import hashlib
import json
import re
import sys
import time
import datetime as dt
from urllib.parse import urljoin
from pathlib import Path

import requests

try:
    import pandas as pd
except ImportError:
    sys.exit("需要 pandas＋openpyxl（請用 /root/venvs/quant/bin/python3 執行）")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "data"))
from data_rules import atomic_write_json
HOLDINGS_PATH = ROOT / "data" / "etf-holdings.json"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
BASE = "https://cwapi.cathaysite.com.tw/api/ETF"
DELAY = 0.35  # 禮貌間隔
BREAK_WORDS = {"項目", "債券", "基金代號", "現金", "合計", "小計"}
BACK_DAYS = 4


class CathayHTTPError(RuntimeError):
    """國泰官方端點拒絕/無法服務；保留端點與 HTTP 狀態供 Actions 診斷。"""

    def __init__(self, endpoint, status_code, fund_code=None, symbol=None, search_date=None):
        self.endpoint = endpoint
        self.status_code = status_code
        self.fund_code = fund_code
        self.symbol = symbol
        self.search_date = search_date
        details = [f"HTTP {status_code}", f"endpoint={endpoint}"]
        if symbol:
            details.append(f"ETF={symbol}")
        if fund_code:
            details.append(f"FundCode={fund_code}")
        if search_date:
            details.append(f"SearchDate={search_date}")
        super().__init__(" ".join(details))


def get_fundcode_map():
    """GetRealTimeEstimateNavList → {stockCode: fundCode}（全部國泰 ETF）。"""
    endpoint = "GetRealTimeEstimateNavList"
    r = requests.get(f"{BASE}/{endpoint}", headers=UA, timeout=20)
    if r.status_code != 200:
        raise CathayHTTPError(endpoint, r.status_code)
    d = r.json()
    if d.get("returnCode") != "2000":
        raise RuntimeError(f"GetRealTimeEstimateNavList returnCode={d.get('returnCode')}")
    return {x.get("stockCode"): x.get("fundCode")
            for x in (d.get("result") or [])
            if x.get("stockCode") and x.get("fundCode")}


def fetch_excel(fund_code, symbol=None):
    """由今天往回試 SearchDate；403/429/5xx 立即中止，避免同一封鎖端點被反覆請求。"""
    endpoint = "DownloadETFWeightExcel"
    today = dt.date.today()
    for back in range(BACK_DAYS):
        day = today - dt.timedelta(days=back)
        search_date = day.strftime("%Y/%m/%d")
        r = requests.get(f"{BASE}/{endpoint}",
                         params={"FundCode": fund_code, "SearchDate": search_date},
                         headers=UA, timeout=20)
        # 403 是拒絕存取，不是「當日無資料」；429/5xx 也不應逐日或逐檔放大請求。
        if r.status_code in (403, 429) or r.status_code >= 500:
            raise CathayHTTPError(endpoint, r.status_code, fund_code, symbol, search_date)
        if r.status_code != 200 or len(r.content) < 1000:
            continue
        try:
            df = pd.read_excel(io.BytesIO(r.content), header=None)
        except Exception:
            continue
        if df.empty:
            continue
        return df, day
    return None, None


def parse_excel(df):
    """解析官方 Excel → (items, asof, extra)。items=[[代碼,名稱,權重],…]（完整清單，不截斷）。"""
    if df is None or df.empty:
        return None, None, None
    # ⚠️ pandas 3.0 的 astype(str) 會保留 NaN 為 float（str dtype 語義）——必須逐格轉換
    flat = [[("" if pd.isna(c) else str(c)) for c in row] for row in df.values.tolist()]

    # 1) 持股基準日：找「YYYY/M/D 基金持股權重」
    asof = None
    for row in flat[:12]:
        for cell in row:
            m = re.search(r"(\d{4}/\d{1,2}/\d{1,2})\s*基金持股權重", str(cell))
            if m:
                asof = dt.datetime.strptime(m.group(1), "%Y/%m/%d").date().isoformat()
                break
        if asof:
            break

    # 2) 表頭列：同時含「股票代號」「股票名稱」
    start = None
    for i, row in enumerate(flat):
        vals = [c.strip() for c in row if c and c.strip() not in ("nan", "None")]
        if any("股票代號" in v for v in vals) and any("股票名稱" in v for v in vals):
            start = i + 1
            break
    if start is None:
        return None, asof, None

    # 3) 資料列（讀到斷行詞或空列）
    items = []
    for row in flat[start:]:
        code = str(row[0]).strip() if len(row) > 0 else ""
        name = str(row[1]).strip() if len(row) > 1 else ""
        if code in ("", "nan", "None"):
            continue
        if code in BREAK_WORDS or any(w in name for w in ("合計", "小計")):
            break
        try:
            weight = float(str(row[3]).replace("%", "").replace(",", "").strip())
        except (ValueError, IndexError, TypeError):
            continue  # 無權重的列不收（寧缺勿假）
        try:
            shares = float(str(row[2]).replace(",", "").strip())
        except (ValueError, TypeError):
            shares = None
        items.append([code, name, weight, int(shares) if shares is not None else None])

    # 4) 附加資訊：每單位淨值（官方值，供對照）
    nav = None
    for row in flat:
        for j, cell in enumerate(row):
            if "基金每單位淨值" in str(cell):
                tail = [str(c) for c in row[j:] if c and str(c) != "nan"]
                m = re.search(r"NT\$?\s*([\d.]+)", " ".join(tail))
                if m:
                    nav = float(m.group(1))
                break
        if nav is not None:
            break

    if not items:
        return None, asof, None
    return items, asof, {"nav": nav}


def probe_detail_api():
    """唯讀探測國泰產品頁使用的明細 API；只輸出結構摘要，不寫入任何資料檔。"""
    endpoint = "GetETFDetailStockList"
    fund_code = "CR"  # 國泰 00881；目前只作為端點可達性／回應結構探針
    today = dt.date.today()
    for back in range(8):
        search_date = (today - dt.timedelta(days=back)).isoformat()
        try:
            response = requests.get(
                f"{BASE}/{endpoint}",
                params={"FundCode": fund_code, "SearchDate": search_date},
                headers={
                    **UA,
                    "Accept": "application/json, text/plain, */*",
                    "Origin": "https://www.cathaysite.com.tw",
                    "Referer": "https://www.cathaysite.com.tw/fund-details/ECR?tab=portfolio",
                    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            print(f"::warning::[cathay-probe] request failed SearchDate={search_date}: {exc}", file=sys.stderr)
            print("[cathay-probe] 診斷未完成；不影響 ETF 工作流程，也不代表來源成功")
            return 0
        print(f"[cathay-probe] HTTP {response.status_code} SearchDate={search_date}")
        if response.status_code != 200:
            if response.status_code in (403, 429) or response.status_code >= 500:
                print(
                    f"::warning::[cathay-probe] 官方明細 API 回傳 HTTP {response.status_code}；"
                    "改測官方 ETF 商品頁，不觸發來源重試或資料更新",
                    file=sys.stderr,
                )
                break
            continue
        try:
            payload = response.json()
        except ValueError:
            print("[cathay-probe] HTTP 200 but response is not JSON", file=sys.stderr)
            continue

        print(f"[cathay-probe] top-level type={type(payload).__name__}")
        if isinstance(payload, dict):
            print(f"[cathay-probe] top-level keys={sorted(map(str, payload.keys()))}")

        arrays = []
        def walk(value, path="$"):
            if isinstance(value, dict):
                for key, child in value.items():
                    walk(child, f"{path}.{key}")
            elif isinstance(value, list):
                if value and all(isinstance(item, dict) for item in value):
                    arrays.append((path, value))
                for index, child in enumerate(value[:3]):
                    if isinstance(child, (dict, list)):
                        walk(child, f"{path}[{index}]")

        walk(payload)
        for path, rows in arrays[:10]:
            print(f"[cathay-probe] candidate_rows path={path} count={len(rows)}")
            print(f"[cathay-probe] row_keys={sorted(map(str, rows[0].keys()))}")
            date_fields = {}
            for key, value in rows[0].items():
                if any(token in str(key).lower() for token in ("date", "asof", "trade")):
                    date_fields[str(key)] = str(value)[:80]
            if date_fields:
                print(f"[cathay-probe] sample_date_fields={date_fields}")
        if arrays:
            print("[cathay-probe] JSON payload with non-empty object array received; no files modified")
            return 0
        print("[cathay-probe] JSON received but no non-empty object array found; try earlier SearchDate")
        time.sleep(DELAY)
    print(
        "::warning::[cathay-probe] API 未取得可用明細；開始唯讀測試國泰官方 ETF 商品頁",
        file=sys.stderr,
    )

    # 官方商品頁的投資組合分頁：只檢查 Runner 可讀性與 HTML 是否含持股區塊，
    # 不解析、不寫入 holdings；頁面 slug 必須先由官方頁面確認。
    page_targets = {
        "00881": "ECR",
        "00878": "ECN",
    }
    for symbol, slug in page_targets.items():
        page_url = f"https://www.cathaysite.com.tw/fund-details/{slug}?tab=portfolio"
        try:
            page = requests.get(page_url, headers={
                **UA,
                "Referer": "https://www.cathaysite.com.tw/ETF/",
            }, timeout=25)
        except requests.RequestException as exc:
            print(f"::warning::[cathay-probe] official page request failed ETF={symbol}: {exc}", file=sys.stderr)
            continue

        html = page.text or ""
        digest = hashlib.sha256(page.content).hexdigest()[:16]
        content_type = page.headers.get("Content-Type", "")
        script_srcs = re.findall(r"<script[^>]+src=[\"']([^\"']+)", html, re.I)
        inline_script_count = len(re.findall(r"<script(?![^>]+src=)[^>]*>", html, re.I))
        marker_counts = {
            token: html.lower().count(token.lower())
            for token in ("投資標的", "投資組合", "資料日期", "GetETFDetailStockList", "GetRealTimeEstimateNavList")
        }
        visible = re.sub(r"<[^>]+>", " ", html)
        visible = re.sub(r"\s+", " ", visible)
        import html as html_lib
        visible = html_lib.unescape(visible)
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        title = re.sub(r"\s+", " ", html_lib.unescape(title_match.group(1))).strip()[:160] if title_match else ""
        dates = sorted(set(re.findall(r"20\d{2}[/-]\d{1,2}[/-]\d{1,2}", visible)))
        has_portfolio = any(token in visible for token in ("投資標的", "投資組合", "資料日期"))
        # 僅計數可能的台股代碼，不輸出整份 HTML 或持股資料。
        stock_codes = set(re.findall(r"(?<!\d)(?:00\d{3}|[1-9]\d{3})(?!\d)", visible))
        print(
            f"[cathay-probe] official-page ETF={symbol} HTTP={page.status_code} "
            f"bytes={len(page.content)} sha256={digest} content_type={content_type!r} final_url={page.url}"
        )
        print(
            f"[cathay-probe] official-page ETF={symbol} title={title!r} "
            f"portfolio_keywords={has_portfolio} date_samples={dates[:8]} "
            f"stock_code_candidates={len(stock_codes)}"
        )
        print(
            f"[cathay-probe] official-page ETF={symbol} marker_counts={marker_counts} "
            f"script_srcs={script_srcs[:12]} inline_scripts={inline_script_count}"
        )

        # 追查前端實際載入的 JS；先尊重 HTML <base href>，避免相對路徑錯誤落在 /fund-details/。
        base_match = re.search(r"""<base\b[^>]*\bhref\s*=\s*(['"])(.*?)\1""", html, re.I | re.S)
        document_base = urljoin(page.url, base_match.group(2).strip()) if base_match else page.url
        if base_match:
            print(f"[cathay-probe] official-page base_href={base_match.group(2).strip()!r} document_base={document_base}")
        else:
            print(f"[cathay-probe] official-page base_href=<absent>; document_base={document_base}")
        js_targets = [
            src for src in script_srcs
            if re.search(r"(?:main|scripts|runtime|vendor)\.[^/]+\.js(?:[?#].*)?$", src, re.I)
        ][:6]
        for src in js_targets:
            js_url = urljoin(document_base, src)
            try:
                js_response = requests.get(
                    js_url,
                    headers={**UA, "Referer": page.url, "Accept": "application/javascript, text/javascript, */*;q=0.8"},
                    timeout=25,
                )
            except requests.RequestException as exc:
                print(f"[cathay-probe] js-fetch failed file={src.rsplit('/', 1)[-1]} error={type(exc).__name__}")
                continue
            js_bytes = js_response.content
            js_text = js_response.text or ""
            js_digest = hashlib.sha256(js_bytes).hexdigest()[:16]
            content_type_js = js_response.headers.get("Content-Type", "")
            is_html = "text/html" in content_type_js.lower() or bool(
                re.match(r"\s*(?:<!doctype\s+html|<html\b)", js_text, re.I)
            )
            print(
                f"[cathay-probe] js-bundle file={src.rsplit('/', 1)[-1]} "
                f"requested_url={js_url} final_url={js_response.url} "
                f"HTTP={js_response.status_code} bytes={len(js_bytes)} "
                f"sha256={js_digest} content_type={content_type_js!r} is_html={is_html}"
            )
            if js_response.status_code != 200 or is_html:
                print(f"[cathay-probe] js-bundle-rejected file={src.rsplit('/', 1)[-1]} reason=not_javascript")
                continue
            endpoint_patterns = (
                r"""(?i)(?:https?:)?[/\\]{1,2}api[/\\][A-Za-z0-9_./?=&{}%-]{1,180}""",
                r"""(?i)cwapi\.[a-z0-9.-]+[^"'\s<>]{0,160}""",
                r"""(?i)Get[A-Za-z0-9]*(?:Stock|ETF|Fund|Holding)[A-Za-z0-9]*""",
            )
            candidates = set()
            for pattern in endpoint_patterns:
                candidates.update(re.findall(pattern, js_text))
            safe_candidates = sorted(x[:180] for x in candidates)[:30]
            print(f"[cathay-probe] js-endpoint-candidates file={src.rsplit('/', 1)[-1]} values={safe_candidates}")

            # 列出持股 API 名稱附近的公開前端程式碼，追出實際 URL、HTTP method、
            # request body/query 與共用 API base；不執行 JS，也不輸出回應資料。
            if "GetETFDetailStockList" in js_text:
                needle = "GetETFDetailStockList"
                positions = [m.start() for m in re.finditer(re.escape(needle), js_text)]
                print(f"[cathay-probe] detail-api-occurrences file={src.rsplit('/', 1)[-1]} count={len(positions)}")
                for index, pos in enumerate(positions[:8], 1):
                    start_pos = max(0, pos - 900)
                    end_pos = min(len(js_text), pos + 1500)
                    snippet = js_text[start_pos:end_pos].replace("\\n", " ")
                    print(f"[cathay-probe] detail-api-context[{index}]={snippet[:2400]}")
            # API host/base 常以字串常數或環境設定集中出現；逐一輸出命中附近片段。
            for token in ("cwapi.cathaysite.com.tw", "apiBaseUrl", "baseURL", "apiUrl"):
                positions = [m.start() for m in re.finditer(re.escape(token), js_text, re.I)]
                for index, pos in enumerate(positions[:5], 1):
                    start_pos = max(0, pos - 180)
                    end_pos = min(len(js_text), pos + 260)
                    snippet = js_text[start_pos:end_pos].replace("\\n", " ")
                    print(f"[cathay-probe] api-base-context token={token} occurrence={index} value={snippet[:440]}")
        if page.status_code == 200 and has_portfolio and stock_codes:
            print(f"[cathay-probe] official-page ETF={symbol} HTML appears to contain portfolio data")
        else:
            print(f"::warning::[cathay-probe] official-page ETF={symbol} response does not prove server-readable holdings", file=sys.stderr)

    print("[cathay-probe] 唯讀診斷完成；不論 API／頁面結果，均未寫入或更新任何資料")
    return 0


def main():
    if "--probe-detail-api" in sys.argv:
        return probe_detail_api()
    dry = "--dry-run" in sys.argv
    with open(HOLDINGS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    holdings = doc.get("holdings") or {}
    syms = sorted(holdings.keys())
    print(f"[cathay] etf-holdings.json 現有 {len(syms)} 檔")

    try:
        fc_map = get_fundcode_map()
    except (CathayHTTPError, requests.RequestException) as exc:
        print(f"[cathay] 官方基金代碼 API 失敗：{exc}", file=sys.stderr)
        return 1
    print(f"[cathay] 官方對照表：{len(fc_map)} 檔（GetRealTimeEstimateNavList）")
    targets = [s for s in syms if s in fc_map]
    print(f"[cathay] 可升級為官方來源：{len(targets)} 檔")
    if not targets:
        print("[cathay] ❌ 現有 ETF 清單與官方 FundCode 對照表沒有交集，拒絕回報成功", file=sys.stderr)
        return 1

    ok, fail = [], []
    stats = {"rows": 0, "navs": 0}
    blocked = False
    not_attempted = []
    for i, sym in enumerate(targets, 1):
        fc = fc_map[sym]
        try:
            df, tried_day = fetch_excel(fc, symbol=sym)
        except (CathayHTTPError, requests.RequestException) as exc:
            fail.append(sym)
            blocked = isinstance(exc, requests.RequestException) or (
                isinstance(exc, CathayHTTPError)
                and (exc.status_code in (403, 429) or exc.status_code >= 500)
            )
            print(f"  [{i}/{len(targets)}] {sym}（{fc}）❌ 官方端點請求失敗：{exc}", file=sys.stderr)
            if blocked:
                not_attempted = targets[i:]
                print("[cathay] 停止本輪後續請求，避免對拒絕/故障端點持續重試", file=sys.stderr)
                break
            continue
        items, asof, extra = parse_excel(df)
        if not items:
            fail.append(sym)
            print(f"  [{i}/{len(targets)}] {sym}（{fc}）❌ 無持股資料")
        else:
            current = holdings.get(sym) or {}
            incoming_asof = asof or (tried_day.isoformat() if tried_day else None)
            current_asof = str(current.get("asof") or "").replace("/", "-")
            if current_asof and (not incoming_asof or incoming_asof < current_asof):
                fail.append(sym)
                print(f"  [{i}/{len(targets)}] {sym}（{fc}）⏭ 官方回傳日期 {incoming_asof} 舊於現有 {current_asof}，保留舊值")
                continue
            ok.append(sym)
            stats["rows"] += len(items)
            if extra and extra.get("nav"):
                stats["navs"] += 1
            if not dry:
                e = holdings.get(sym) or {}
                holdings[sym] = {
                    "name": e.get("name") or "",
                    "market": e.get("market") or "TWSE",
                    "issuer": "國泰投信",
                    "n": len(items),
                    "src": "CATHAY",
                    "asof": asof or (tried_day.isoformat() if tried_day else None),
                    "items": items,
                    "n_listed": len(items),
                }
            print(f"  [{i}/{len(targets)}] {sym}（{fc}）✅ {len(items)} 檔持股, asof={asof}, 官方淨值={extra.get('nav') if extra else None}")
        time.sleep(DELAY)

    print(f"\n[cathay] 成功 {len(ok)}／失敗 {len(fail)}；總持股列數 {stats['rows']}；含官方淨值 {stats['navs']} 檔")
    if fail:
        print(f"[cathay] 失敗清單: {fail}")
    if not_attempted:
        print(f"[cathay] 因端點拒絕/故障而未嘗試（{len(not_attempted)} 檔）: {not_attempted}")
    if dry:
        print("[cathay] --dry-run：未寫入")
        return 0
    if ok:
        doc["holdings"] = holdings
        # 來源分布
        from collections import Counter
        src_count = Counter((v or {}).get("src") for v in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(src_count)
        doc["meta"]["note"] = ("n = 可證實的成份股總數（官方直出完整清單者）；只取得權重前 10 大、"
                               "無法證實總數時為 null。src：CATHAY/FUBON/YUANTA＝投信官方直出，"
                               "CMoney＝第三方備援（前 10 大），YFINANCE＝yfinance 備援。")
        out_size = atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[cathay] ✅ 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB），src_counts={dict(src_count)}")
    # 任一 ETF 失敗或因端點阻擋而未嘗試，都必須回傳非零；
    # update_state 才不會把「資料未完整」誤記為來源 succeeded。
    return 1 if fail or not_attempted else 0


if __name__ == "__main__":
    sys.exit(main())

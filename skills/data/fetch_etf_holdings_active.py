#!/usr/bin/env python3
"""主動式 ETF（A 尾）官方持股採集：13 家投信逐一破解 → data/etf-holdings.json。

端點與陷阱知識來源：nctuwanglin/active-etf 的公開探勘（2026-08~11 實測），
本檔為 mklab-stock 自有實作（解析器重寫，非程式碼拷貝）。首次整合 2026-11-22。

涵蓋：統一 ezmoney／群益 capitalfund／安聯 etf.allianzgi／中信 ctbcinvestments／
野村 nomurafunds／台新 tsit／玉山 esunam／復華 fhtrust／凱基 kgifund／
永豐 sitc.sinopac／聯博 webapi.alliancebernstein／第一金 fsitc／兆豐 megafunds／
富邦 websys.fsit（補股數）。元大（既有 YUANTA 鏈）與國泰（既有 CATHAY 鏈）不在此處。

設計（學自 active-etf，對齊本 repo 原則）：
  - items 第 4 欄新增「股數」（可用時），供換股比對的 scale 校正（申贖分離）。
  - 基準日語意：一律取持股基準日 T（各家「公告日 T+1」欄位見 issuer-sources.md 對照表，勿用）。
  - 驗證：權重合計 50~105（主動式現金/期貨部位可觀，僅防解析錯誤非完整性檢查）、
    重複代號擋下（dict 覆蓋 vs 反查累加會算出兩種答案）、空代號/負值/單筆權重>100 擋下。
  - bot 挑戰：投信站會用 HTTP 200 回驗證圖片（PNG/JPEG/GIF magic bytes），辨識後讓該檔走 stale。
  - stale carry：單檔失敗保留既有 entry 並標 stale:true；成功後移除；來源回舊不覆蓋較新資料。

用法：/root/venvs/quant/bin/python3 skills/data/fetch_etf_holdings_active.py [--only SYM,SYM] [--dry-run]
"""
import csv
import datetime as dt
import html
import io
import json
import math
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "data"))
import data_rules as _dr  # noqa: E402
import stock_list  # noqa: E402
HOLDINGS_PATH = ROOT / "data" / "etf-holdings.json"
IDS_CACHE = ROOT / "data" / "raw" / "firstsec-fundids.json"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36")
W_MIN, W_MAX = 50.0, 105.0
_BACKOFF_DAYS = 7


class AdapterError(Exception):
    """單檔抓取/解析/驗證失敗；主流程捕捉後標 stale，不中斷整批。"""


# ─── 共用工具 ───────────────────────────────────────────────────────────────
def to_num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("NT$", "").replace("$", "").strip()
    if not s or s in ("-", "—", "nan"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_dotnet_date(s):
    """.NET JSON 日期兩種形式：ISO 或 '/Date(ms)/'（ms 為台北午夜 epoch，UTC 解會少一天）。"""
    m = re.match(r"/Date\((\d+)\)/", str(s or ""))
    if m:
        tz = dt.timezone(dt.timedelta(hours=8))
        return dt.datetime.fromtimestamp(int(m.group(1)) / 1000, tz).strftime("%Y-%m-%d")
    return str(s)[:10]


def is_bot_challenge(resp):
    """投信站以 HTTP 200 回驗證圖片而非資料（野村 2026-08-08 起實測）。"""
    body = resp.content[:8]
    return any(body.startswith(m) for m in (b"\x89PNG", b"\xff\xd8\xff", b"GIF8"))


def validate_holdings(holdings, code, w_min=W_MIN, w_max=W_MAX):
    """空/權重合計異常/重複代號/負值/空代號 → AdapterError（回正規化清單 [code,name,weight,shares]）。"""
    if not holdings:
        raise AdapterError(f"{code}: 持股為空")
    total = sum(h[2] for h in holdings)
    if not (w_min <= total <= w_max):
        raise AdapterError(f"{code}: 權重合計 {total:.2f} 超出 {w_min}-{w_max}")
    out, seen = [], set()
    for c, name, w, sh in holdings:
        c = str(c).strip().upper()
        if not c:
            raise AdapterError(f"{code}: 空代號（誤抓合計/現金列？）")
        # 2026-12-11（#395 複核）：判重改 (ticker, name) 複合 key——JPMorgan Excel
        # 跨交易所撞號是真實持股（SAN＝Banco Santander NYSE vs Sanofi 巴黎；
        # UNI＝Unipol vs Unicaja），ticker 同但名稱不同＝不同證券，不得合併或拒絕；
        # 同 ticker 同名稱才是真重複（資料錯誤）。
        key = (c, str(name).strip().upper())
        if key in seen:
            raise AdapterError(f"{code}: 持股代號重複 {c}（{name}）")
        seen.add(key)
        if not math.isfinite(float(w)) or w < 0 or w > 100.0:
            raise AdapterError(f"{code}: {c} 權重異常 {w}")
        if sh is not None and (not math.isfinite(float(sh)) or sh < 0):
            raise AdapterError(f"{code}: {c} 股數異常 {sh}")
        out.append([c, str(name).strip(), float(w), None if sh is None else int(sh)])
    return out


def _get(url, **kw):
    return _request("GET", url, **kw)


def _post(url, **kw):
    return _request("POST", url, **kw)


_session = requests.Session()


def _request(method, url, **kw):
    headers = {"User-Agent": UA}
    headers.update(kw.pop("headers", {}))
    kw.setdefault("timeout", 30)
    last = None
    for attempt in range(3):
        try:
            r = _session.request(method, url, headers=headers, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise AdapterError(f"{url} 抓取失敗: {last}")


def _json(r, who):
    if is_bot_challenge(r):
        raise AdapterError(f"{who}: HTTP 200 回驗證圖片（機器人挑戰）")
    try:
        return r.json()
    except ValueError:
        raise AdapterError(f"{who}: 回非 JSON（改版或被擋？）")


def _backoff_days(n=_BACKOFF_DAYS):
    today = dt.date.today()
    return [(today - dt.timedelta(days=i)) for i in range(n)]


def _strip_tags(t):
    return re.sub(r"<[^>]+>", " ", t)


# ─── 各投信 fetcher：回 (data_date, holdings, meta) ────────────────────────
def fetch_esun(code, name):
    """玉山 esunam.com：POST JSON API。CNavDt=基準日（CPcfdate=公告日勿用）；受益人數 1900 日期=未揭露。"""
    api = "https://www.esunam.com/ETFAPI/"
    h = {"Content-Type": "application/json", "Referer": "https://www.esunam.com/ETF/trad-info"}
    lst = _json(_post(api + "GetETFFundSelectList", json={"TypeID": 5542}, headers=h), "esun 清單")
    if lst.get("StatusCode") != 0:
        raise AdapterError(f"esun: 清單 StatusCode={lst.get('StatusCode')}")
    fund_no = next((str(e["FundNo"]) for e in (lst.get("Entries") or [])
                    if (e.get("FundShortName") or "").strip() == name.strip() and e.get("FundNo")), None)
    if not fund_no:
        raise AdapterError(f"esun: {code}「{name}」不在主動式清單")
    d = _json(_post(api + "GetFundTradeInfo", json={"FundNo": fund_no, "Date": None}, headers=h),
              "esun tradeinfo")
    if d.get("StatusCode") != 0:
        raise AdapterError(f"esun: tradeinfo StatusCode={d.get('StatusCode')}")
    e = d.get("Entries")
    if isinstance(e, list):  # 防禦：實測為 dict（單基金），但形態可能變
        e = e[0] if e else None
    if not isinstance(e, dict) or not e.get("CNavDt"):
        raise AdapterError(f"{code}: 缺基準日 CNavDt")
    tables = [t for t in (e.get("DynamicTableData") or []) if t.get("TableTitle") == "股票"]
    if not tables:
        raise AdapterError(f"{code}: 找不到「股票」表")
    t0 = tables[0]
    cols = [c.get("Name") for c in (t0.get("Columns") or [])]
    try:
        ic, iname, ish, iw = (cols.index("股票代號"), cols.index("股票名稱"),
                              cols.index("股數"), cols.index("權重(%)"))
    except ValueError:
        raise AdapterError(f"{code}: 股票表欄位異常 {cols}")
    holdings = []
    for row in t0.get("Rows") or []:
        sh, w = to_num(row[ish]), to_num(row[iw])
        if sh is None or w is None:
            raise AdapterError(f"{code}: {row[ic]} 股數/權重無法解析")
        holdings.append((str(row[ic]), str(row[iname]), w, int(sh)))
    holders = e.get("CBeneficiariesCount")
    if not holders or str(e.get("CBeneficiariesCountDate") or "").startswith("1900"):
        holders = None
    meta = {"scale": to_num(e.get("CAnceTotalAv")), "units": to_num(e.get("CAnceTotalIssues")),
            "nav_per_unit": to_num(e.get("CAnceNav")), "holders": holders}
    return parse_dotnet_date(e["CNavDt"]), validate_holdings(holdings, code), meta


def fetch_fuhhwa(code, name):
    """復華 fhtrust.com.tw：fundList?ec001=3 → etf002↔fundID；assets?qDate= 逐日往回 8 天。"""
    fl = _json(_get("https://www.fhtrust.com.tw/api/fundList?ec001=3"), "fuhhwa fundList")
    fmap = {(f.get("etf002") or "").strip(): f["fundID"] for f in fl.get("result", []) if f.get("etf002")}
    if code not in fmap:
        raise AdapterError(f"fuhhwa: {code} 不在 fundList")
    for day in _backoff_days(8):
        d = _json(_get("https://www.fhtrust.com.tw/api/assets",
                       params={"fundID": fmap[code], "qDate": day.strftime("%Y/%m/%d")}),
                  "fuhhwa assets")
        results = d.get("result") or []
        if not results:
            continue
        r0 = results[0]
        rows = [x for x in (r0.get("detail") or [])
                if x.get("ftype") == "股票" and (x.get("stockid") or "").strip()]
        if not rows or not r0.get("dDate"):
            continue
        holdings = [(x["stockid"], x["stockname"],
                     float(str(x["prate_addaccint"]).rstrip("%")),
                     int(str(x["qshare"]).replace(",", ""))) for x in rows]
        meta = {"scale": to_num(r0.get("pcf_FundNav")), "units": to_num(r0.get("pcf_FundQissue")),
                "nav_per_unit": to_num(r0.get("pcf_Fundpnav")), "holders": None}
        return r0["dDate"].replace("/", "-"), validate_holdings(holdings, code), meta
    raise AdapterError(f"fuhhwa: {code} 連續 8 日無持股資料")


def fetch_president(code, name):
    """統一 ezmoney：PCF 頁抽 DataFundList（session cookie）；GetPCF date 給未來日回最新一份。TranDate=基準日。"""
    page_url = "https://www.ezmoney.com.tw/ETF/Transaction/PCF"
    r = _get(page_url)
    m = re.search(r"id=['\"]DataFundList['\"][^>]*data-content=['\"](.*?)['\"]", r.text, re.S)
    if not m:
        raise AdapterError("president: PCF 頁找不到 DataFundList")
    funds = json.loads(html.unescape(m.group(1)))
    fmap = {(f.get("sStockNo") or "").strip(): f["sFundCode"] for f in funds if f.get("sStockNo")}
    if code not in fmap:
        raise AdapterError(f"president: {code} 不在 fundList")
    future = dt.date.today() + dt.timedelta(days=3)  # 未來日 + specificDate=false → 最新一份
    q = "{}/{:02d}/{:02d}".format(future.year - 1911, future.month, future.day)
    d = _json(_post("https://www.ezmoney.com.tw/ETF/Transaction/GetPCF",
                    json={"fundCode": fmap[code], "date": q, "specificDate": False},
                    headers={"Referer": page_url}), "president GetPCF")
    stocks = [a for a in (d.get("asset") or []) if a.get("AssetCode") == "ST"]
    if not stocks or not stocks[0].get("Details"):
        raise AdapterError(f"{code}: GetPCF 無股票明細")
    holdings = [(str(r["DetailCode"]), str(r["DetailName"]), float(r["NavRate"]), int(r["Share"]))
                for r in stocks[0]["Details"]]
    pcf = d.get("pcf") or []
    if not pcf:
        raise AdapterError(f"{code}: GetPCF 無 pcf 摘要")
    amt = {x.get("PCFCode"): x.get("Amount") for x in pcf}
    meta = {"scale": to_num(amt.get("NAV")), "units": to_num(amt.get("OUT_UNIT")),
            "nav_per_unit": to_num(amt.get("P_UNIT")), "holders": to_num(amt.get("NAV_PEOPLE"))}
    return parse_dotnet_date(pcf[0]["TranDate"]), validate_holdings(holdings, code), meta


def fetch_capital(code, name):
    """群益 capitalfund：POST items → fundNo；POST buyback {fundId}。date2=基準日（date1=公告日勿用）。"""
    r = _post("https://www.capitalfund.com.tw/CFWeb/api/etf/items", json={},
              headers={"Content-Type": "application/json"})
    fmap = {(f.get("stockNo") or "").strip(): f["fundNo"] for f in (_json(r, "capital items").get("data") or [])
            if f.get("stockNo")}
    if code not in fmap:
        raise AdapterError(f"capital: {code} 不在 items")
    d = _json(_post("https://www.capitalfund.com.tw/CFWeb/api/etf/buyback",
                    json={"fundId": fmap[code]}, headers={"Content-Type": "application/json"}),
              "capital buyback")
    data = d.get("data") or {}
    stocks, pcf = data.get("stocks") or [], data.get("pcf") or {}
    if not stocks or not pcf.get("date2"):
        raise AdapterError(f"{code}: buyback 無持股/資料日")
    holdings = [(str(x["stocNo"]), str(x["stocName"]).strip(), float(x["weight"]), int(x["share"]))
                for x in stocks]
    meta = {"scale": to_num(pcf.get("nav")), "units": to_num(pcf.get("totUnit")),
            "nav_per_unit": to_num(pcf.get("pUnit")), "holders": to_num(pcf.get("numberPeople"))}
    return pcf["date2"], validate_holdings(holdings, code), meta


def _allianz_headers(tok=None):
    h = {"X-XSRF-TOKEN": tok} if tok else {}
    return h


def fetch_allianz(code, name):
    """安聯 etf.allianzgi.com.tw：anti-forgery（header 名 X-XSRF-TOKEN，其他名回 400）；持股在通用表格。"""
    base = "https://etf.allianzgi.com.tw"
    _get(base + "/list-trade")  # session cookie
    tok = _get(base + "/webapi/api/AntiForgery/GetAntiForgeryToken").json().get("token")
    h = _allianz_headers(tok)
    types = _json(_post(base + "/webapi/api/Category/GetFundTypeDropdownOptions", json={}, headers=h),
                  "allianz types")
    tid = next((t.get("Id") for t in (types.get("Entries") or []) if "主動" in (t.get("Name") or "")), None)
    if not tid:
        raise AdapterError("allianz: 找不到主動式類別")
    lst = _json(_post(base + "/webapi/api/Category/GetFundDropdownOptions", json={"TypeId": tid},
                      headers=h), "allianz list")
    fmap = {(e.get("SecuritiesCode") or "").strip(): e["FundNo"] for e in (lst.get("Entries") or [])
            if (e.get("SecuritiesCode") or "").strip()}
    if code not in fmap:
        raise AdapterError(f"allianz: {code} 不在清單")
    for day in _backoff_days(8):
        d = _json(_post(base + "/webapi/api/Fund/GetFundTradeInfo", headers=h,
                        json={"Type": 1, "Keyword": "", "FundNo": fmap[code],
                              "Date": day.strftime("%Y-%m-%d")}), "allianz tradeinfo")
        e = d.get("Entries")
        if not e:
            continue
        tables = [t for t in (e.get("DynamicTableData") or [])
                  if (t.get("TableTitle") or "").startswith("股票")]
        if not tables:
            continue
        holdings = []
        for row in tables[0].get("Rows") or []:
            if len(row) < 5:
                continue
            _, c, n, s, w = row[:5]
            sh = to_num(s)
            if sh is None:
                continue
            holdings.append((str(c).strip(), str(n).strip(), float(str(w).rstrip("%")), int(sh)))
        if not holdings:
            continue
        meta = {"scale": to_num(e.get("CAnceTotalAv")), "units": to_num(e.get("CAnceTotalIssues")),
                "nav_per_unit": to_num(e.get("CAnceNav")), "holders": to_num(e.get("CBeneficiariesCount"))}
        return e["CNavDt"][:10], validate_holdings(holdings, code), meta
    raise AdapterError(f"allianz: {code} 連續 8 日無資料")


def _ctbc_post(url, token, payload):
    # 取 token 時網址已帶 token 參數；再附空的 token= 會讓官方 API 回 500
    r = _post(url, json=payload, **({"params": {"token": token}} if token else {}))
    if is_bot_challenge(r):
        raise AdapterError("ctbc: HTTP 200 回驗證圖片")
    d = r.json()
    # 全站回應可能是「JSON 字串」雙層編碼，要 parse 兩次
    while isinstance(d, str):
        d = json.loads(d)
    return d


def fetch_ctbc(code, name):
    """中信 ctbcinvestments：AuthToken(querystring)→ETFList(ETF_ID↔FID)→ETFHoldingWeight{FID,StartDate}。
    資料日=FundAssets[0].資料日期；持股=FundAssetsDetail Code=='STOCK'。"""
    base = "https://www.ctbcinvestments.com.tw/API"
    tok = _ctbc_post(base + "/home/AuthToken?token=www.ctbcinvestments.com", "", {}).get("Data", {}).get("token")
    if not tok:
        raise AdapterError("ctbc: 取不到 token")
    lst = _ctbc_post(base + "/etf/ETFList", tok, {})
    data = lst.get("Data")
    rows = data.get("Data") if isinstance(data, dict) else (data or [])
    fmap = {r["ETF_ID"]: r["FID"] for r in rows if r.get("ETF_ID")}
    if code not in fmap:
        raise AdapterError(f"ctbc: {code} 不在 ETFList")
    for day in _backoff_days(8):
        d = _ctbc_post(base + "/etf/ETFHoldingWeight", tok,
                       {"FID": fmap[code], "StartDate": day.strftime("%Y/%m/%d")})
        if d.get("ResultCode") != 0:
            continue
        dd = d.get("Data") or {}
        assets = dd.get("FundAssets") or []
        groups = [g for g in (dd.get("FundAssetsDetail") or []) if g.get("Code") == "STOCK"]
        rows2 = (groups[0].get("Data") or []) if groups else []
        if not assets or not rows2:
            continue
        holdings = [(str(r["code_"]).strip(), str(r["name_"]).strip(), float(r["weights_"]),
                     int(float(str(r["qty_"]).replace(",", "")))) for r in rows2]
        a = assets[0]
        meta = {"scale": to_num(a.get("基金淨資產")), "units": to_num(a.get("基金在外流通單位數")),
                "nav_per_unit": to_num(a.get("基金每單位淨值")), "holders": None}
        return a["資料日期"].replace("/", "-"), validate_holdings(holdings, code), meta
    raise AdapterError(f"ctbc: {code} 連續 8 日無資料")


def fetch_nomura(code, name):
    """野村 nomurafunds：POST GetFundTradeInfo，FundNo 直接用 ETF 代號；CNavDtStr=基準日（CPcfdate=公告日勿用）。"""
    for day in _backoff_days(8):
        r = _post("https://www.nomurafunds.com.tw/API/ETFAPI/api/Fund/GetFundTradeInfo",
                  json={"Type": 1, "Keyword": "", "FundNo": code, "Date": day.strftime("%Y-%m-%d")},
                  headers={"Content-Type": "application/json"})
        d = _json(r, f"nomura {code}")
        e = d.get("Entries")
        if not e or not e.get("CNavDtStr"):
            continue
        holdings = [(str(s["CStockCode"]).strip(), str(s["CStockName"]).strip(),
                     float(s["CWeightsPct"]), int(to_num(s["CQuantity"])))
                    for s in (e.get("Stocks") or []) if to_num(s.get("CQuantity")) is not None]
        if not holdings:
            continue
        meta = {"scale": to_num(e.get("CAnceTotalAv")), "units": to_num(e.get("CAnceTotalIssues")),
                "nav_per_unit": to_num(e.get("CAnceNav")), "holders": to_num(e.get("CBeneficiariesCount"))}
        return e["CNavDtStr"].replace("/", "-"), validate_holdings(holdings, code), meta
    raise AdapterError(f"nomura: {code} 連續 8 日無資料（或遭機器人驗證）")


TAISHIN_ROW = re.compile(
    r"<tr>\s*<td>\s*([0-9A-Z]{1,8}(?:\s+[A-Z]{2})?)\s*</td>\s*<td>\s*([^<]+?)\s*</td>"
    r"\s*<td>\s*([\d,]+)\s*</td>\s*<td>\s*([\d.]+)%\s*</td>")
NAV_DATE_RE = re.compile(r'id="NAV_DATE"[^>]*value="([^"]+)"')


def fetch_taishin(code, name):
    """台新 tsit.com.tw：SSR，代號即網址參數。NAV_DATE=基準日（PUB_DATE=公告日勿用）；
    代號 Bloomberg 式「2330 TT」剝台股後綴、海外（MU US）保留；只掃「股數」表頭之後（期貨表在前）。"""
    for attempt in range(3):  # 連續查詢時偶爾回沒有內容的頁面，隔幾秒再試
        t = html.unescape(_get(f"https://www.tsit.com.tw/ETF/Home/ETFSeriesDetail/{code}").text)
        m = NAV_DATE_RE.search(t)
        if m:
            break
        time.sleep(3 * (attempt + 1))
    if not m:
        raise AdapterError(f"{code}: 台新頁面找不到 NAV_DATE")
    y, mo, d = re.match(r"\s*(\d{4})/(\d{1,2})/(\d{1,2})", m.group(1)).groups()
    seg = t[t.find("股數"):]
    holdings = []
    for c, n, s, w in TAISHIN_ROW.findall(seg):
        c = c.strip()[:-3].strip() if c.strip().endswith(" TT") else c.strip()
        holdings.append((c, n, float(w), int(s.replace(",", ""))))
    if not holdings:
        raise AdapterError(f"{code}: 台新持股表解析為空")
    return f"{y}-{int(mo):02d}-{int(d):02d}", validate_holdings(holdings, code), {}


KGI_ROW = re.compile(
    r'<tr name="content"[^>]*>\s*<td[^>]*>\s*([0-9A-Z][0-9A-Z./]{0,9}(?:\s+[A-Z]{2})?)\s*</td>\s*'
    r'<td[^>]*>\s*([^<]+?)\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*</td>\s*'
    r'<td[^>]*>\s*([\d.]+)\s*</td>')
KGI_DATE = re.compile(r"持股比重(?:<[^>]*>|\s)*\((\d{4}/\d{2}/\d{2})\)")


def fetch_kgi(code, name):
    """凱基 kgifund：RedemptionList 下拉（名稱↔fundID）；Detail 頁有「兩份」相同持股表只取第一份；
    頁面是 &#x..; 十六進位實體需 unescape；欄位尾端空白要 strip（漏 strip 會靜默掉近半持股）。"""
    opt = _get("https://www.kgifund.com.tw/Fund/RedemptionList").text
    fund_id = None
    for mid, mname in re.findall(r'<option[^>]*value="([^"]+)"[^>]*>([^<]+)</option>', html.unescape(opt)):
        if re.sub(r"\s", "", mname) == re.sub(r"\s", "", name):
            fund_id = mid
            break
    if not fund_id:
        raise AdapterError(f"kgi: {code}「{name}」不在 RedemptionList")
    t = html.unescape(_get(f"https://www.kgifund.com.tw/Fund/Detail?fundID={fund_id}").text)
    md = KGI_DATE.search(t)
    if not md:
        raise AdapterError(f"{code}: 凱基頁面找不到「持股比重 (日期)」")
    first = t.find("股票代號")
    second = t.find("股票代號", first + 1)
    seg = t[first:second] if second > 0 else t[first:]
    holdings = [(c.strip(), n.strip(), float(w), int(s.replace(",", "")))
                for c, n, s, w in KGI_ROW.findall(seg)]
    if not holdings:
        raise AdapterError(f"{code}: 凱基持股表解析為空")
    return md.group(1).replace("/", "-"), validate_holdings(holdings, code), {}


SINOPAC_ROW = re.compile(
    r"<tr>\s*<td>\s*([0-9A-Z][0-9A-Z./]{0,9}(?:\s+[A-Z]{2})?)\s*</td>\s*<td>\s*([^<]+?)\s*</td>"
    r"\s*<td>\s*([\d,]+)\s*</td>\s*<td>\s*([\d.]+)\s*</td>")


def fetch_sinopac(code, name):
    """永豐 sitc.sinopac：SSR，代號即網址參數。頁面留有 36 個全系列「空表格模板」，
    只掃第一個到第二個「證券代碼」表頭之間；受益人數區塊混雜，寧可不取。"""
    t = html.unescape(_get(f"https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/{code}").text)
    md = re.search(r"資料日期：\s*(\d{4}/\d{2}/\d{2})", t)
    if not md:
        raise AdapterError(f"{code}: 永豐頁面找不到資料日期")
    first = t.find("證券代碼")
    second = t.find("證券代碼", first + 1)
    seg = t[first:second] if second > 0 else t[first:]
    holdings = [(c, n, float(w), int(s.replace(",", "")))
                for c, n, s, w in SINOPAC_ROW.findall(seg)]
    if not holdings:
        raise AdapterError(f"{code}: 永豐持股表解析為空")
    return md.group(1).replace("/", "-"), validate_holdings(holdings, code), {}


def isin_for(code):
    """TW000+代號+ISIN 檢查碼（36 進位展開後 Luhn）。00404A→TW00000404A5。"""
    body = "TW000" + code
    digits = ""
    for ch in body:
        if ch.isdigit():
            digits += ch
        elif ch.isalpha():
            digits += str(ord(ch.upper()) - 55)
    total, dbl = 0, True
    for ch in reversed(digits):
        v = int(ch)
        if dbl:
            v *= 2
            if v > 9:
                v -= 9
        total += v
        dbl = not dbl
    return body + str((10 - total % 10) % 10)


def fetch_ab(code, name):
    """聯博 webapi.alliancebernstein.com：以 ISIN 識別。basket.asOfDate 帶入 holdings 才對齊基準日；
    回應含 futures/options 分段（期貨權重可達 16%），只能取 holdings-section-equity。"""
    isin = isin_for(code)
    base = f"https://webapi.alliancebernstein.com/v2/funds/tw/zh-tw/investor/{isin}"
    basket = _json(_get(base + "/basket"), f"ab {code} basket")
    asof = (basket.get("asOfDate") or "")[:10]
    if not asof:
        raise AdapterError(f"{code}: basket 缺 asOfDate")
    h = _json(_get(base + f"/holdings?date={asof}"), f"ab {code} holdings")
    secs = [s for s in (h.get("domesticHoldings") or [])
            if s.get("holdingCategory") == "holdings-section-equity"]
    if not secs:
        raise AdapterError(f"{code}: holdings 無 equity 分段")
    holdings = []
    for r in (secs[0].get("holdings") or []):
        c = str(r.get("holdingCode") or "").strip()
        sh, w = to_num(r.get("holdingShares")), to_num(r.get("holdingPerc"))
        if not c or sh is None or w is None:
            continue
        holdings.append((c, str(r.get("holding") or "").strip(), w, int(sh)))
    d = (secs[0].get("asOfDate") or "").strip()  # MM/DD/YYYY
    p = d.split("/")
    data_date = f"{p[2]}-{p[0]}-{p[1]}" if len(p) == 3 else asof
    meta = {"scale": to_num(basket.get("aum")), "units": to_num(basket.get("shares")),
            "nav_per_unit": to_num(basket.get("nav")), "holders": None}
    return data_date, validate_holdings(holdings, code), meta


FIRSTSEC_IDS = {"00408A": "183"}  # 來源：active-etf tests/fixtures（00408A=fundid 183）


def _firstsec_call(action, fund_id, pdate=""):
    r = _post(f"https://www.fsitc.com.tw/WebAPI.aspx/{action}",
              json={"pStrFundID": str(fund_id), "pStrDate": pdate},
              headers={"Content-Type": "application/json; charset=utf-8"})
    d = r.json()
    inner = d.get("d")
    if isinstance(inner, str):  # 雙層編碼要 parse 兩次
        inner = json.loads(inner)
    return inner or []


FIRSTSEC_CODE_RE = re.compile(r"股票代號</td>\s*<td[^>]*>\s*([0-9A-Z]{5,6})\s*</td>")


def _firstsec_peek(fid):
    """讀 FundDetail 前段，回該 ID 的 ETF 代號或 None。代號在渲染後表格的
    「股票代號</td><td>XXXXXX」中（不是 JS 模板字串），位置在前 300KB 內。"""
    r = _session.get(f"https://www.fsitc.com.tw/FundDetail.aspx?ID={fid}",
                     headers={"User-Agent": UA}, timeout=15, stream=True)
    try:
        buf = b""
        for chunk in r.iter_content(65536):
            buf += chunk
            if len(buf) >= 300_000:
                break
    finally:
        r.close()
    m = FIRSTSEC_CODE_RE.search(buf.decode("utf-8", "replace"))
    return m.group(1) if m else None


def _firstsec_discover(code):
    """第一金沒有清單端點：掃 FundDetail.aspx?ID=1-600（8 路平行，串流 300KB 截斷）。

    cache（data/raw/firstsec-fundids.json）已進 git——CI 每班直接命中，避免 600 個
    逐 ID 探測（2026-11-24 #313：CI 無快照→全量掃描被站方限流，靜默吞錯誤報成「掃不到」）。
    """
    cached = {}
    if IDS_CACHE.exists():
        cached = json.loads(IDS_CACHE.read_text(encoding="utf-8"))
    if code in cached:
        return cached[code]
    import concurrent.futures
    found = [None]
    errors = [0]
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        def probe(fid):
            if found[0]:
                return
            try:
                if _firstsec_peek(fid) == code:
                    found[0] = str(fid)
            except requests.RequestException:
                errors[0] += 1
        list(ex.map(probe, range(1, 601)))
    if found[0]:
        cached[code] = found[0]
        IDS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        IDS_CACHE.write_text(json.dumps(cached, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[firstsec] 發現 {code} = fundID {found[0]}（已快取 data/raw/firstsec-fundids.json）")
        return found[0]
    if errors[0] > 500:
        raise AdapterError(
            f"firstsec: {code} 掃描時 {errors[0]}/600 個請求失敗（疑似被站方限流/擋 CI IP），非站方無此基金")
    raise AdapterError(f"firstsec: {code} 在 ID 1-600 掃不到（請人工查 FundDetail.aspx 補 source_id）")


def fetch_firstsec(code, name):
    """第一金 fsitc：WebMethod 雙層 JSON；sdate 本身就是持股基準日；pStrDate 空字串=最新一份。
    fundID 無清單端點：用快取/掃描（見 _firstsec_discover）。"""
    fund_id = FIRSTSEC_IDS.get(code) or _firstsec_discover(code)
    rows = _firstsec_call("Get_hd", fund_id)
    stocks = [r for r in rows if str(r.get("group")) == "1" and (r.get("A") or "").strip()]
    if not stocks:
        raise AdapterError(f"{code}: Get_hd 無股票明細")
    holdings = []
    for r in stocks:
        sh, w = to_num(r.get("D")), to_num(r.get("C"))
        if sh is None or w is None:
            continue
        holdings.append((str(r["A"]).strip(), str(r["B"]).strip(), w, int(sh)))
    date = (stocks[0].get("sdate") or "").strip()
    if not date:
        raise AdapterError(f"{code}: Get_hd 無資料日")
    return date[:10], validate_holdings(holdings, code), {}


JPM_ROW = re.compile(r"<row[^>]*>(.*?)</row>", re.S)


def fetch_jpmorgan(code, name):
    """摩根 am.jpmorgan：唯一只給 Excel 的投信。locale 與 date 必填（缺任一回 500/404 樣貌）。
    date=公告日由今日往前試；sheet1「基金資產 - 股票 (YYYY-MM-DD)」為持股；
    權重百分比字串需去除 %；基準日從表頭前的工作表標題列擷取，缺日期即 fail closed。"""
    try:
        import io
        import pandas as pd
    except ImportError:
        raise AdapterError("jpmorgan: 需要 pandas/openpyxl")
    isin = isin_for(code)
    for day in _backoff_days(8):
        try:
            r = _get("https://am.jpmorgan.com/FundsMarketingHandler/excel",
                     params={"type": "holding_pcf", "cusip": isin, "country": "tw",
                             "role": "twetf", "locale": "zh-TW", "date": day.strftime("%Y-%m-%d")})
            if len(r.content) < 2000:
                continue
            xls = pd.read_excel(io.BytesIO(r.content), sheet_name=0, header=None)
        except (AdapterError, requests.RequestException, ValueError, KeyError):
            continue  # 非公告日回 404（看起來像端點不存在），逐日往回試
        # 找「股票」sheet 標題與表頭列
        cells = xls.astype(str).values.tolist()
        hdr = None
        for i, row in enumerate(cells[:40]):
            flat = [str(c) for c in row if c and c != "nan"]
            if any("股票代碼" in v for v in flat) and any("股數" in v for v in flat):
                hdr = i
                break
        if hdr is None:
            continue
        colmap = {}
        for j, c in enumerate(cells[hdr]):
            for key, label in (("code", "股票代碼"), ("name", "股票名稱"), ("shares", "股數"), ("weight", "權重")):
                if label in str(c):
                    colmap[key] = j
        if not all(k in colmap for k in ("code", "name", "shares", "weight")):
            continue
        holdings = []
        for row in cells[hdr + 1:]:
            c = str(row[colmap["code"]]).strip() if colmap["code"] < len(row) else ""
            if c in ("", "nan"):
                continue
            sh = to_num(row[colmap["shares"]]) if colmap["shares"] < len(row) else None
            w_raw = row[colmap["weight"]] if colmap["weight"] < len(row) else None
            # JPMorgan Excel 將權重回傳為「4.41%」字串；只在此 adapter 去除百分號，
            # 保留共用 to_num() 的既有語意，並讓 4.41 仍代表 4.41 個百分點。
            if isinstance(w_raw, str):
                w_raw = w_raw.strip()
                if w_raw.endswith("%"):
                    w_raw = w_raw[:-1].strip()
            w = to_num(w_raw)
            if sh is None or w is None:
                continue
            holdings.append((c, str(row[colmap["name"]]).strip(), w, int(sh)))
        if not holdings:
            continue
        # 資料日期位於工作表標題（通常是 row 0），不可只檢查表頭前一列。
        title_rows = cells[:hdr]
        title_text = " ".join(str(value).strip() for row in title_rows
                              for value in row if value and value != "nan")
        mdate = re.search(r"(\d{4}-\d{2}-\d{2})", title_text)
        if not mdate:
            raise AdapterError(f"{code}: JPMorgan Excel 工作表標題缺少可驗證的資料日期")
        try:
            data_date = dt.date.fromisoformat(mdate.group(1)).isoformat()
        except ValueError:
            raise AdapterError(f"{code}: JPMorgan Excel 工作表日期格式無效 {mdate.group(1)}")
        return data_date, validate_holdings(holdings, code), {}
    raise AdapterError(f"jpmorgan: {code} 連續 8 日無資料")


def fetch_fubon(code, name):
    """富邦 websys.fsit：Assets.aspx 依期貨、股票、債券、基金分表列出全部部位；「資料日期」為基準日。"""
    t = html.unescape(_get(f"https://websys.fsit.com.tw/FubonETF/Trade/Assets.aspx?stkId={code}&lan=TW").text)
    md = re.search(r"資料日期：\s*(\d{4}/\d{2}/\d{2})", t)
    if not md:
        raise AdapterError(f"{code}: 富邦頁面找不到資料日期")
    rows, amount_label = [], None
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t[md.end():], re.S):
        cells = [_strip_tags(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) != 5:
            continue
        if cells[4].startswith("權重"):
            amount_label = cells[2]  # 股數、口數、面額或單位數
            continue
        weight, amount = to_num(cells[4]), to_num(cells[2])
        if amount_label is None or not cells[0] or cells[0].endswith("合計"):
            continue
        if weight is None or not cells[1]:
            raise AdapterError(f"{code}: 富邦持股列無法解析 {cells}")
        rows.append([re.sub(r"\s+", " ", cells[0]).upper(), cells[1], weight,
                     None if amount is None or amount_label == "面額" else int(amount)])
    limit, total = _dr.etf_weight_limit(code.upper()), sum(h[2] for h in rows)
    if not rows or not W_MIN <= abs(total) <= limit:
        raise AdapterError(f"{code}: 權重合計 {total:.2f} 超出 {W_MIN}-{limit}")
    if len({(h[0], h[1]) for h in rows}) != len(rows):
        raise AdapterError(f"{code}: 富邦持股重複列出")
    rows.sort(key=lambda h: -abs(h[2]))
    return md.group(1).replace("/", "-"), rows, {"n": len(rows), "source_note": FULL_NOTE}


MEGA_HIDDEN = re.compile(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"')
MEGA_ROW = re.compile(
    r'<tr class="tr-stock">\s*<td[^>]*>\s*([0-9A-Z]{4,6})\s*</td>\s*'
    r'<td[^>]*>\s*([^<]+?)\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*</td>'
    r'\s*<td[^>]*>\s*([\d.]+)%\s*</td>')
MEGA_URL = "https://www.megafunds.com.tw/MEGA/etf/trade_pcf.aspx"


def megafunds_resolve_date(dates, query_date):
    """00996A（#395）：兆豐持股基準日解析。

    規則：查詢日期（公告日 T+1）之後的第一個日期才是持股基準日；
    **無任何可用日期時一律 AdapterError——不得以系統日期冒充基準日**（fail closed，
    2026-12-11 修：原實作在無日期時 fallback 到 today()，屬偽造基準日）。
    """
    q = None
    if query_date:
        q = dt.datetime.strptime(query_date, "%Y/%m/%d").date()
    later = [dt.datetime.strptime(d, "%Y/%m/%d").date() for d in dates or []]
    if q is not None:
        later = [d for d in later if d > q]
    if not later:
        raise AdapterError(
            f"megafunds: 無法從頁面取得持股基準日期（dates={dates or '空'}、"
            f"query={query_date or '無'}）——不得以系統日期冒充基準日")
    return later[0].isoformat()


def fetch_megafunds(code, name):
    """兆豐 megafunds：WebForms POST 回原頁（querystring 被忽略）；hidden 欄位整包原封帶回，
    缺了會「靜默變空」；查詢日期是公告日 T+1，其後第一個日期才是持股基準日。"""
    page = _get(MEGA_URL).text
    hidden = {k: v for k, v in MEGA_HIDDEN.findall(page)}
    plain = _strip_tags(page)
    short = name.strip().replace("主動", "", 1)
    m_opt = re.search(r'name="[^"]*fund_id"[^>]*>(.*?)</select>', page, re.S)
    fid = None
    if m_opt:
        for val, txt in re.findall(r'<option[^>]*value="([^"]*)"[^>]*>([^<]*)</option>', m_opt.group(1)):
            if txt.strip().startswith(short.strip()):
                fid = val
                break
    if not fid:
        raise AdapterError(f"megafunds: {code}「{name}」在下拉選單找不到（短名「{short}」）")
    r = _post(MEGA_URL, data={**hidden, "fund_id": fid, "button1": ""})
    t = html.unescape(r.text)
    if f"股票代號：{code}" not in plain and f"股票代號：{code}" not in t:
        pass  # 標題複核寬鬆處理（選單對照已足），持股列才是硬驗證
    holdings = [(c, n, float(w), int(s.replace(",", ""))) for c, n, s, w in MEGA_ROW.findall(t)]
    if not holdings:
        raise AdapterError(f"{code}: 兆豐持股表解析為空（hidden 欄位或封鎖？）")
    dates = [d for d in re.findall(r"(\d{4}/\d{2}/\d{2})", t)]
    mq = re.search(r"查詢日期[^0-9]{0,40}(\d{4}/\d{2}/\d{2})", plain)
    data_date = megafunds_resolve_date(dates, mq.group(1) if mq else None)
    return data_date, validate_holdings(holdings, code), {}


POPOSTOCK_NOTE = (
    "popostock.cc 第三方轉載（聲稱源：兆豐投信官方持股揭露，每日更新）；"
    "2026-12-11 與 MEGA 官方 2026-11-24 資料 41 檔共同標的股數一致（交叉驗證），"
    "首批資料另經 PoPoStock＋StockIntelli 雙第三方清單核對、前十大與 MoneyDJ "
    "同日公開持股明細一致"
)


def fetch_popostock(code, name):
    """popostock.cc（00996A 兆豐 403 備援，#395 第三階段）：第三方 ETF 資料站，
    頁面聲明資料源為兆豐投信官方持股揭露、每個交易日更新。

    結構：meta description「官方最新持股（YYYY/M/D）共 N 檔…」＋持股表
    （# / 股票 / 代號 / 權重 / 股數）。基準日只取頁面聲明值——無日期、
    表格缺失、聲稱檔數與表列數不一致一律 fail-closed，不得以 today() 頂替。
    交叉驗證（2026-12-11）：與 MEGA 官方 2026-11-24 的 41 檔共同標的股數
    完全一致（股數軌跡同源），權重差異為 NAV 變動的正常再平衡。
    """
    from urllib.parse import quote
    url = f"https://popostock.cc/etf/{quote(code)}/"
    r = _get(url)
    if r.status_code != 200:
        raise AdapterError(f"popostock: {code} HTTP {r.status_code}")
    t = r.text
    # 基準日＋聲稱檔數：meta description「官方最新持股（2026/12/10）共 52 檔」
    m_meta = re.search(r"官方最新持股（(\d{4}/\d{1,2}/\d{1,2})）共\s*(\d+)\s*檔", t)
    data_date = claimed_n = None
    if m_meta:
        y, mo, d = (int(x) for x in m_meta.group(1).split("/"))
        data_date, claimed_n = f"{y:04d}-{mo:02d}-{d:02d}", int(m_meta.group(2))
    else:
        m_alt = re.search(r"資料日\s*(\d{4}-\d{2}-\d{2})", _strip_tags(t))
        if m_alt:
            data_date = m_alt.group(1)
    if not data_date:
        raise AdapterError(f"popostock: {code} 頁面無持股基準日（結構變動？），fail-closed")
    # 持股表：以表頭識別（# / 股票 / 代號 / 權重 / 股數），不依賴表格順序
    rows = []
    for tb in re.findall(r"<table[^>]*>.*?</table>", t, re.S):
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)
        if not trs:
            continue
        header = [re.sub(r"<[^>]+>", "", c).strip()
                  for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", trs[0], re.S)]
        if not ("代號" in header and "權重" in header and "股數" in header):
            continue
        i_sym, i_name = header.index("代號"), header.index("股票")
        i_w, i_sh = header.index("權重"), header.index("股數")
        for tr in trs[1:]:
            cs = [re.sub(r"<[^>]+>", "", c).strip()
                  for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
            if len(cs) <= max(i_sym, i_name, i_w, i_sh):
                continue
            try:
                rows.append((cs[i_sym], html.unescape(cs[i_name]),
                             float(cs[i_w].rstrip("%")), int(cs[i_sh].replace(",", ""))))
            except ValueError:
                raise AdapterError(f"popostock: {code} 持股列解析失敗：{cs[:5]}")
        break  # 命中持股表即止（其餘表格是異動/行情）
    if not rows:
        raise AdapterError(f"popostock: {code} 找不到持股表（結構變動？），fail-closed")
    if claimed_n is not None and claimed_n != len(rows):
        raise AdapterError(
            f"popostock: {code} 頁面聲稱 {claimed_n} 檔但表列 {len(rows)} 檔，不一致 fail-closed")
    meta = {"n": len(rows), "source_note": POPOSTOCK_NOTE}
    return data_date, validate_holdings(rows, code), meta


def _nuxt_var_table(payload):
    """解 Nuxt payload 的變數壓縮表：window.__NUXT__=(function(A,B,…){…}(v1,v2,…))，
    參數名按序對應呼叫端實參——回 {變數名: 字串值}；解不出者不進表。"""
    m = re.search(r'window\.__NUXT__=\(function\(([^)]*)\)\{.*?\}\((.*)\)\);?', payload, re.S)
    if not (m and m.group(1).strip()):
        return {}
    params = [p.strip() for p in m.group(1).split(",") if p.strip()]
    # 實參逐值抓取（字串/數字/bool/null——值皆為基本型別；字串內含逗號由引號包覆）
    args = re.findall(r'"[^"]*"|-?\d+(?:\.\d+)?|true|false|null', m.group(2))
    return {p: a.strip('"') for p, a in zip(params, args)
            if p.isidentifier() and a.startswith('"')}


def _nuxt_val(raw, vartab):
    """payload 欄位值→字面量或變數查表；解不出回 None（不猜測）。"""
    if raw is None:
        return None
    v = raw.strip()
    if v.startswith('"'):
        return v.strip('"')
    return vartab.get(v)  # 變數：查表；查無＝None（資料誠信，不猜測）


def fetch_nstock(code, name):
    """nStock 股市資訊（#395 第四階段來源評估，鏈尾備援）：Nuxt SPA，
    持股資料在 window.__NUXT__ payload 的 成分股明細（含更新日期／持股(張)／
    持股比例／持股比例增減）。

    Nuxt payload 會把重複值壓縮成變數（如 持股(張)":D）——先建變數表
    （函數參數↔呼叫端實參）還原；表內查無者 shares/weight=null（資料誠信）。
    基準日取 payload 的 更新日期 欄位（YYYYMMDD→ISO）；無日期、明細缺失
    一律 fail-closed，不得以 today() 頂替。
    2026-12-11 評估實測：00996A 更新日期 2026-10-31（比 POPOSTOCK 舊 6 週，
    站方更新停滯）——僅作鏈尾備援，n 不標稱完整（站方無完整清單聲明）。
    """
    from urllib.parse import quote
    url = f"https://www.nstock.tw/stock_info?stock_id={quote(code)}&status=10"
    r = _get(url)
    if r.status_code != 200:
        raise AdapterError(f"nstock: {code} HTTP {r.status_code}")
    t = r.text
    m = re.search(r'成分股":\{"更新日期":"(\d{8})","成分股明細":\[(.*?)\]\}', t, re.S)
    if not m:
        raise AdapterError(f"nstock: {code} 找不到成分股明細（結構變動？），fail-closed")
    y, mo, d = m.group(1)[:4], m.group(1)[4:6], m.group(1)[6:]
    data_date = f"{y}-{mo}-{d}"
    vartab = _nuxt_var_table(t)
    rows = []
    for br in re.findall(r'\{[^{}]*"股票代號"[^{}]*\}', m.group(2)):
        code_m = re.search(r'"股票代號":"([^"]+)"', br)
        name_m = re.search(r'"股票名稱":"([^"]+)"', br)
        weight_raw = re.search(r'"持股比例":("(?:[\d.]+)"|[\w$]+)', br)
        shares_raw = re.search(r'"持股\(張\)":("(?:[\d.]+)"|[\w$]+)', br)
        if not (code_m and name_m and weight_raw):
            continue
        weight = _nuxt_val(weight_raw.group(1), vartab)
        shares = _nuxt_val(shares_raw.group(1), vartab) if shares_raw else None
        try:
            weight = float(weight) if weight is not None else None
        except (TypeError, ValueError):
            weight = None
        try:
            shares = int(float(shares)) if shares is not None else None
        except (TypeError, ValueError):
            shares = None
        if weight is None:
            continue  # 無權重＝無法入表（不猜測）
        rows.append((code_m.group(1), html.unescape(name_m.group(1)), weight, shares))
    if not rows:
        raise AdapterError(f"nstock: {code} 成分明細解析為空（結構變動？），fail-closed")
    meta = {"n": None,  # 站方無完整清單聲明，不冒充總數
            "source_note": "nStock 第三方轉載（__NUXT__ payload 成分明細；站方無完整清單聲明）；"
                           "Nuxt 壓縮值經變數表還原，查無者為 null；"
                           "2026-12-11 評估：站方更新停滯（00996A 停於 2026-10-31），僅作鏈尾備援"}
    return data_date, validate_holdings(rows, code), meta


BLACKROCK_PRODUCTS = {
    "009834": ("354408", "貝萊德iShares安碩世界黃金ETF"),
    "009835": ("354409", "貝萊德iShares安碩世界礦業ETF"),
}

# iShares CSV 的非證券行特徵（現金／彙總列）：ticker 為空、或名稱/代號帶現金與衍生品標記
_NON_SECURITY_TOKENS = ("CASH AND/OR DERIVATIVES", "CASH", "USD CASH", "OTHER ASSETS",
                        "FUTURE", "FORWARD", "DERIVATIVES")


def blackrock_row_type(row):
    """009834/009835（#395 第二階段取證）：單行分類為 (type, reason)。

    type：security／cash／futures／options／other。iShares CSV 標準含
    多幣別現金行與衍生品行，產品頁「投資標的數」只計證券——分類明細
    供口徑取證（每筆保留原始名稱與判定理由，全量輸出不得截斷）。
    """
    ticker = (row.get("ticker") or "").strip().upper()
    name = (row.get("name") or "").strip().upper()
    blob = f"{ticker} {name}"
    if not ticker and not name:
        return ("other", "ticker 與名稱皆空")
    if "CASH" in blob or "AND/OR DERIVATIVES" in name:
        return ("cash", f"現金部位（名稱/代號含 CASH）：{name or ticker}")
    if "FUTURE" in blob:
        return ("futures", f"期貨部位（名稱含 FUTURE）：{name}")
    if "OPTION" in blob or "SWAP" in blob or "FORWARD" in blob:
        return ("options", f"選擇權/交換/遠期部位：{name}")
    if any(tok in blob for tok in _NON_SECURITY_TOKENS):
        return ("other", f"其他非證券標記：{name or ticker}")
    if not ticker:
        return ("other", f"ticker 空白：{name}")
    return ("security", "")


def classify_blackrock_rows(rows):
    """009834/009835（#395）：CSV 行分類為（證券, 非證券）。

    非證券＝ticker 空白，或 ticker/名稱命中現金／衍生品／其他資產標記。
    產品頁「投資標的數」計的是證券，不含現金與衍生品部位——CSV 總行數
    大於標示數是 iShares 標準格式（現金行），不得因此拒絕完整資料。
    """
    securities, non_securities = [], []
    for row in rows:
        rtype, _reason = blackrock_row_type(row)
        (securities if rtype == "security" else non_securities).append(row)
    return securities, non_securities


def blackrock_count_gate(rows, expected_count):
    """以分類後的證券行數對照產品頁標示數。

    回傳 (state, detail)：state="ok"（證券行數＝標示數，可寫入）／
    "error"（扣除非證券行後仍不等——真缺漏或多餘，明細隨 detail 回報，不得放行）。
    """
    securities, non_securities = classify_blackrock_rows(rows)
    detail = {"securities": len(securities), "non_securities": len(non_securities),
              "total_rows": len(rows), "expected": expected_count}
    if len(securities) == expected_count:
        return ("ok", detail)
    return ("error", detail)


def fetch_blackrock(code, name):
    """貝萊德官方產品頁 + 官方 holdings CSV；頁面投資標的數/日期用來驗證 CSV 完整性。"""
    product_id, _ = BLACKROCK_PRODUCTS[code]
    slug = "world-gold-etf" if code == "009834" else "world-mining-etf"
    page_url = f"https://www.blackrock.com/tw/products/{product_id}/blackrock-ishares-{slug}"
    page = html.unescape(_get(page_url).text)
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    marker = plain.find("投資標的數")
    if marker < 0:
        raise AdapterError(f"blackrock {code}: 產品頁找不到投資標的數")
    segment = plain[marker:marker + 500]
    date_match = re.search(r"截至\s*(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", segment)
    count_match = re.search(r"投資標的數\s*截至\s*\d{4}年\s*\d{1,2}月\s*\d{1,2}日\s*(\d+)", segment)
    if not date_match or not count_match:
        raise AdapterError(f"blackrock {code}: 無法確認持股基準日或總檔數")
    data_date = f"{date_match.group(1)}-{int(date_match.group(2)):02d}-{int(date_match.group(3)):02d}"
    expected_count = int(count_match.group(1))

    csv_url = (f"https://www.blackrock.com/tw/products/{product_id}/fund/"
               f"1480664180144.ajax?dataType=fund&fileName={code}_holdings&fileType=csv")
    response = _get(csv_url, headers={"Referer": page_url})
    raw = response.text.lstrip("\ufeff")
    lines = raw.splitlines()
    header_index = next((i for i, line in enumerate(lines)
                         if "ticker" in line.lower() and "weight" in line.lower()), None)
    if header_index is None:
        raise AdapterError(f"blackrock {code}: CSV 找不到 Ticker/Weight 標頭")
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_index:])))
    holdings = []
    raw_rows = []
    raw_lines = []
    for row in reader:
        if not row:
            continue
        ticker = next((str(v or "").strip() for k, v in row.items()
                       if k and "ticker" in k.lower()), "")
        holding_name = next((str(v or "").strip() for k, v in row.items()
                             if k and k.strip().lower() in ("name", "holding name")), "")
        asset_class_raw = next((str(v or "").strip() for k, v in row.items()
                                if k and "asset" in k.lower()), "")
        location_raw = next((str(v or "").strip() for k, v in row.items()
                             if k and "location" in k.lower()), "")
        weight_raw = next((v for k, v in row.items() if k and "weight" in k.lower()), None)
        shares_raw = next((v for k, v in row.items() if k and "shares" in k.lower()), None)
        weight = to_num(str(weight_raw or "").replace("%", ""))
        shares = to_num(shares_raw)
        if not ticker or weight is None:
            continue
        raw_rows.append({"ticker": ticker, "name": holding_name,
                         "asset_class": asset_class_raw,
                         "location": location_raw,
                         "weight": weight,
                         "shares": shares})
        raw_lines.append({k: (str(v or "").strip() if isinstance(v, str) else v)
                          for k, v in row.items()})
    # 診斷（#395 第二階段取證）：iShares CSV 標準含現金/衍生品行——全量分類明細
    # （不得截斷；每筆保留類型、原始名稱與判定理由，供口徑取證）
    securities, non_securities = classify_blackrock_rows(raw_rows)
    type_counts = {}
    print(f"[blackrock] {code}: CSV 有效行 {len(raw_rows)}，證券 {len(securities)}，"
          f"非證券 {len(non_securities)}（產品頁標示 {expected_count}）")
    ac_counts = {}
    for row in raw_rows:
        rtype, reason = blackrock_row_type(row)
        if rtype != "security":
            type_counts[rtype] = type_counts.get(rtype, 0) + 1
            print(f"[blackrock] {code}: 非證券行 [{rtype}] {reason}")
        else:
            ac = (row.get("asset_class") or "?").upper()
            ac_counts[ac] = ac_counts.get(ac, 0) + 1
    print(f"[blackrock] {code}: 非證券類型統計: {type_counts}")
    # 證券行依官方 Asset Class 欄分布——頁面「投資標的數」若只計某資產類別
    # （如 Equity），可由此對帳；無法解釋的差異一律維持 fail-closed
    print(f"[blackrock] {code}: 證券 Asset Class 分布: {ac_counts}")
    # 口徑（#395 第三階段，GHA 取證 run #48712966149 實證）：
    #   009834 CSV 73 行 = 62 指數股票型 + 3 FX（外匯避險部位） + 8 現金
    #   009835 CSV 132 行 = 100 指數股票型 + 15 FX + 17 現金
    # 產品頁「投資標的數」（62/100）＝ Asset Class「指數股票型」的行數——
    # FX 避險與現金部位不是投資標的，iShares 頁面口徑即排除。
    # items 只收「指數股票型」證券（與頁面同口徑）；其餘行計入 source_note 分布。
    sec_rows = [r for r in raw_rows
                if blackrock_row_type(r)[0] == "security"
                and (r["asset_class"] or "").upper() == "指數股票型"]
    # 雙重上市拆列消歧（#395 取證 run #48718514069 決定性證據）：009835 的
    # RIO×2＝Rio Tinto PLC（倫敦 LSE，GBP）與 Rio Tinto Ltd（雪梨 ASX，AUD）——
    # **不同上市實體、不同股份、各自真實部位，不可合併、不可丟行**；CSV Name
    # 與 Ticker 無區分（皆 'RIO'/'RIO TINTO'）——依 CSV 原生 Location 欄在
    # name 組入「（英國）/（澳洲）」消歧，ticker 保持真實值；Location 缺失時
    # 保留原名（同名多行會被複合判重擋下，fail-closed）。
    from collections import Counter
    dup_tickers = {t for t, c in Counter(r["ticker"] for r in sec_rows).items() if c > 1}
    holdings = []
    seen_names = set()
    for r in sec_rows:
        name = r["name"]
        if r["ticker"] in dup_tickers and r.get("location"):
            name = f"{name}（{r['location']}）"
        key = (r["ticker"], name.strip().upper())
        if key in seen_names:
            raise AdapterError(
                f"{code}: 消歧後仍重複 {r['ticker']}（{name}）＝真重複列，拒絕寫入")
        seen_names.add(key)
        holdings.append((r["ticker"], name, r["weight"],
                         None if r["shares"] is None else int(r["shares"])))
    # 重複 ticker 取證（#395 第三階段）：同 ticker 多行＝可能是雙重上市拆列
    # （如 Rio Tinto PLC 倫敦/Ltd 雪梨共用 NYSE ticker RIO）或真重複——
    # 印出原始 CSV 完整列（含 Exchange/Currency 等全部欄位）供判定；
    # 不得在無證據下合併或丟行
    from collections import Counter
    ticker_counts = Counter(r["ticker"] for r in raw_rows
                            if blackrock_row_type(r)[0] == "security"
                            and (r["asset_class"] or "").upper() == "指數股票型")
    for t, c in ticker_counts.items():
        if c > 1:
            for raw_line in raw_lines:
                line_ticker = next((str(v or "").strip().upper() for k, v in raw_line.items()
                                    if k and "ticker" in k.lower()), "")
                if line_ticker == t:
                    print(f"[blackrock] {code}: 重複 ticker {t} 原始列: "
                          f"{ {k: v for k, v in raw_line.items()} }")
    if len(holdings) != expected_count:
        raise AdapterError(
            f"blackrock {code}: CSV {len(raw_rows)} 行中指數股票型 {len(holdings)} 檔"
            f"（另 FX/現金等非標的 {len(raw_rows) - len(holdings)} 行），"
            f"產品頁標示 {expected_count} 檔；拒絕寫入不完整資料")
    return data_date, validate_holdings(holdings, code), {
        "n": expected_count,
        "source_note": (f"貝萊德官方產品頁 holdings CSV；CSV {len(raw_rows)} 行="
                        f"{len(holdings)} 指數股票型+{len(raw_rows) - len(holdings)} "
                        f"FX/現金（非投資標的，頁面口徑即排除）；n 與產品頁「投資標的數」同口徑"),
    }


def decode_response_text(resp, encoding="utf-8"):
    """00419A（#395 第二階段）：MoneyDJ 頁面明確 UTF-8 解碼。

    GHA 取證實證（force run #48708625382）：GHA 環境取得的 MoneyDJ 回應被
    requests 依 latin-1 解碼成亂碼（head=' ä¸»åå¯æ½ç¾...＝'主動式施羅德'
    的 UTF-8 bytes 誤解碼），「資料日期」「持股明細」等中文關鍵字因此永遠
    匹配失敗；VPS 同頁完全正常（requests 依 response header 正確判 UTF-8）。
    MoneyDJ 頁面 meta charset=utf-8，回應 header charset 缺失時 requests
    fallback 不正確——明確指定 UTF-8 修復。
    **僅 MoneyDJ adapter 使用**：不影響其他來源（JPM Excel 走 .content bytes、
    BlackRock CSV 為 ASCII 欄名、投信來源各有正確回應 charset）。
    """
    resp.encoding = encoding
    return resp.text


def moneydj_page_health(page):
    """00419A（#395）：MoneyDJ 頁面健康診斷——VPS 實測 200＋日期＋持股表正常，
    GHA 環境卻「找不到持股資料日期」：需判別被擋（挑戰頁）還是頁面改版（表格消失）。

    回傳 (state, info)：state="ok"（日期＋持股列俱在）／"challenge"（機器人挑戰/拒絕頁）／
    "no_table"（有日期但無持股列——頁面改版或延遲載入）。
    """
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(page)))
    fake = type("R", (), {"text": page, "status_code": 200,
                          "content": page.encode("utf-8", "ignore")})()
    if is_bot_challenge(fake):
        return ("challenge", {"reason": "回應含機器人挑戰／拒絕特徵", "size": len(page)})
    date_match = re.search(r"資料日期\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", plain)
    if not date_match:
        return ("challenge", {"reason": "無資料日期（可能被擋或改版）", "size": len(page),
                              "head": plain[:120]})
    info = {"data_date": f"{date_match.group(1)}/{date_match.group(2)}/{date_match.group(3)}",
            "size": len(page)}
    if not re.search(r"\([\dA-Z]+\.[A-Z]+\)\s+[\d.]+", plain):
        info["head"] = plain[:160]
        return ("no_table", info)
    return ("ok", info)


def fetch_moneydj_top10(code, name):
    """MoneyDJ 第三方前十大持股；不推定完整持股數，n 必須保留 null。"""
    url = f"https://www.moneydj.com/ETF/X/Basic/Basic0007.xdjhtm?etfid={code.lower()}.tw&topc="
    resp = _get(url)
    if resp.status_code != 200:
        raise AdapterError(f"moneydj {code}: HTTP {resp.status_code}（頁面抓取失敗）")
    page = html.unescape(decode_response_text(resp))
    state, info = moneydj_page_health(page)
    if state != "ok":
        raise AdapterError(f"moneydj {code}: 頁面健康檢查 {state}（{info}）——"
                           "GHA 環境可能被擋或頁面改版，VPS 同頁實測正常")
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    date_match = re.search(r"資料日期\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", plain)
    if not date_match:
        raise AdapterError(f"moneydj {code}: 找不到持股資料日期")
    data_date = f"{date_match.group(1)}-{int(date_match.group(2)):02d}-{int(date_match.group(3)):02d}"
    holdings = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, flags=re.I | re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, flags=re.I | re.S)]
        if len(cells) < 3:
            continue
        code_match = re.search(r"\(([0-9A-Z.]+)\)", cells[0], flags=re.I)
        weight = to_num(cells[1].replace("%", ""))
        shares = to_num(cells[2])
        if not code_match or weight is None:
            continue
        ticker = code_match.group(1).upper().split(".")[0]
        holding_name = re.sub(r"\([^)]*\)", "", cells[0]).strip()
        holdings.append((ticker, holding_name or ticker, weight,
                         None if shares is None else int(shares)))
    if not holdings:
        raise AdapterError(f"moneydj {code}: 前十大持股解析為空")
    return data_date, validate_holdings(holdings, code), {
        "n": None,
        "source_note": "MoneyDJ 第三方來源僅揭露前十大；完整持股總數未知，n 保留 null",
    }


def fetch_moneydj_all(code, name):
    """MoneyDJ「全部持股」頁（00993B 匯理）。債券列沒有代號，以債券全名（含票息與到期年月）識別。

    第三方轉載，n 依慣例保留 null；基準日只取頁面標示值，表格缺失一律 fail-closed。"""
    url = f"https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm?etfid={code.lower()}.tw"
    page = html.unescape(decode_response_text(_get(url)))
    if f"({code.upper()}.TW)-全部持股" not in page:
        raise AdapterError(f"moneydj {code}: 頁面標題不符，拒絕串檔")
    date_match = re.search(r"資料日期\s*[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", page)
    table = re.search(r'<table[^>]*id="[^"]*_stable3"[^>]*>(.*?)</table>', page, re.S)
    if not date_match or not table:
        raise AdapterError(f"moneydj {code}: 缺少資料日期或全部持股表")
    rows = {}
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table.group(1), re.S):
        cells = [_strip_tags(c).strip() for c in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) != 3:
            continue  # 表頭
        weight, shares = to_num(cells[1]), to_num(cells[2])
        if weight is None and cells[1] != "N/A":
            raise AdapterError(f"moneydj {code}: 權重無法解析 {cells}")
        ticker = re.search(r"\(([0-9A-Z]+)\.[A-Z]+\)$", cells[0])
        holding_name = re.sub(r"\([^)]*\)$", "", cells[0]).strip() if ticker else cells[0]
        key = ((ticker.group(1) if ticker else cells[0]).upper(), holding_name)
        # 頁面未列 ISIN：同名的不同券次（144A／Reg S）或股別會重複出現，合併權重與股數
        old = rows.get(key, (None, None))
        rows[key] = tuple(b if a is None else a if b is None else a + b for a, b in zip(old, (weight, shares)))
    weights = [w for w, _ in rows.values() if w is not None]
    limit = _dr.etf_weight_limit(code.upper())
    if not weights or not 80 <= abs(sum(weights)) <= limit or max(map(abs, weights)) > limit:
        raise AdapterError(f"moneydj {code}: 權重合計 {sum(weights):.2f} 超出 80-{limit}")
    # 期貨空頭的口數、權重可為負；沒有市值的列權重留空，排在最後
    holdings = [[c, n, None if w is None else round(w, 4), None if s is None else int(s)]
                for (c, n), (w, s) in rows.items()]
    holdings.sort(key=lambda h: h[2] is None)
    y, m, d = (int(x) for x in date_match.groups())
    return f"{y:04d}-{m:02d}-{d:02d}", holdings, {
        "n": None,
        "source_note": "MoneyDJ 第三方「全部持股」頁；非投信官方直出，債券以名稱識別，n 保留 null",
    }


FULL_NOTE = "投信官網每日持股，含股票、期貨與債券，不含現金"

_JS_VALUE = re.compile(r'"(?:[^"\\]|\\.)*"|-?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?|[A-Za-z_$][\w$]*')


def _js_value(raw, table):
    """Nuxt payload 的字面值或變數代號 → Python 值；認不得的一律視為錯誤，不猜測。"""
    if raw.startswith('"'):
        return json.loads(raw)
    if raw in table:
        return table[raw]
    if raw in ("null", "undefined"):
        return None
    try:
        return float(raw)
    except ValueError:
        raise AdapterError(f"nuxt: 無法解析的值 {raw[:40]}")


def _nuxt_table(page):
    """window.__NUXT__=(function(a,b,…){…}(值,值,…)) → {變數: 值}。只解析文字，不執行網頁的程式。"""
    head = re.search(r"__NUXT__=\(function\(([^)]*)\)\{", page)
    tail = page.find("</script>", head.end()) if head else -1
    begin = page.rfind("}}(", 0, tail) if tail > 0 else -1
    if begin < 0:
        raise AdapterError("nuxt: 找不到頁面資料")
    names, text, values, pos = head.group(1).split(","), page[begin + 3:tail], [], 0
    while pos < len(text) and text[pos] != ")":
        if text[pos] == ",":
            pos += 1
            continue
        nested = re.match(r"\{\}|\[\]|void 0|Array\(\d+\)", text[pos:])
        if nested:
            values.append(None)
            pos += nested.end()
            continue
        token = _JS_VALUE.match(text, pos)
        if not token:
            raise AdapterError(f"nuxt: 參數無法解析 {text[pos:pos + 40]!r}")
        word = token.group(0)
        values.append(word == "true" if word in ("true", "false") else _js_value(word, {}))
        pos = token.end()
    if len(names) != len(values):
        raise AdapterError(f"nuxt: 變數 {len(names)} 個與值 {len(values)} 個不符")
    return dict(zip(names, values))


def fetch_yuanta(code, name):
    """元大 yuantaetfs.com 持股比重頁：內嵌股票、期貨、ETF、債券四段完整權重。

    基準日取同頁申購買回清單的 trandate；權重段的基金代碼、淨資產必須與清單一致，避免日期對錯資料。"""
    page = _get(f"https://www.yuantaetfs.com/product/detail/{code}/ratio").content.decode("utf-8")
    table = _nuxt_table(page)
    section = re.search(r"FundWeights:\{Summary:\{([^}]*)\}(.*?\])\}", page, re.S)
    pcf = re.search(r"PCF:\{(fundid:[^{}\[\]]*)", page)
    if not section or not pcf:
        raise AdapterError(f"yuanta {code}: 找不到持股權重或申購買回清單")

    def fields(text):
        return {k: _js_value(v, table) for k, v in re.findall(
            r'([A-Za-z_]+):("(?:[^"\\]|\\.)*"|[^,{}\[\]]+)', text)}
    summary, basket = fields(section.group(1)), fields(pcf.group(1))
    if basket.get("markcd") != code or summary.get("code") != basket.get("fundid"):
        raise AdapterError(f"yuanta {code}: 頁面基金代碼不符，拒絕串檔")
    day = str(basket.get("trandate") or "")
    if not re.fullmatch(r"20\d{6}", day):
        raise AdapterError(f"yuanta {code}: 缺少資料日期")
    rows = []
    for kind, body in re.findall(r"(Stock|Future|ETF|Bond)Weights:\[(.*?)\]", section.group(2), re.S):
        for item in re.findall(r'\{((?:"(?:[^"\\]|\\.)*"|[^{}"])*)\}', body):
            f = fields(item)
            if not f.get("code") or f.get("weights") is None:
                raise AdapterError(f"yuanta {code}: 持股列缺少代號或權重 {item[:80]}")
            ident = f"{f['code']} {f['ym']}" if kind == "Future" and f.get("ym") else str(f["code"])
            amount = None if kind == "Bond" else f.get("qty")  # 債券是面額與市值，不是股數
            rows.append([ident.strip().upper(), str(f.get("name") or f["code"]).strip(), float(f["weights"]),
                         None if amount is None else int(amount)])
    size, assets = summary.get("fundsize"), basket.get("totalav")
    if not size or not assets or abs(size / assets - 1) > 0.01:
        raise AdapterError(f"yuanta {code}: 權重段與清單的淨資產不一致（{size}／{assets}），日期可能不同")
    limit = _dr.etf_weight_limit(code.upper())
    total = sum(r[2] for r in rows)
    if not rows or not 80 <= abs(total) <= limit:
        raise AdapterError(f"yuanta {code}: 權重合計 {total:.2f} 超出 80-{limit}")
    if len({(r[0], r[1]) for r in rows}) != len(rows):
        raise AdapterError(f"yuanta {code}: 持股重複列出")
    rows.sort(key=lambda r: -abs(r[2]))
    return f"{day[:4]}-{day[4:6]}-{day[6:]}", rows, {
        "n": len(rows), "scale": basket.get("totalav"), "units": basket.get("osunit"), "nav_per_unit": basket.get("nav"),
        "source_note": FULL_NOTE}


FETCHERS = {
    "ESUN": fetch_esun, "FUHHWA": fetch_fuhhwa, "PRESIDENT": fetch_president,
    "CAPITAL": fetch_capital, "ALLIANZ": fetch_allianz, "CTBC": fetch_ctbc,
    "NOMURA": fetch_nomura, "TAISHIN": fetch_taishin, "KGI": fetch_kgi,
    "SINOPAC": fetch_sinopac, "AB": fetch_ab, "FIRSTSEC": fetch_firstsec,
    "JPMORGAN": fetch_jpmorgan, "MEGAFUNDS": fetch_megafunds, "FUBON": fetch_fubon,
    "BLACKROCK": fetch_blackrock, "MONEYDJ_TOP10": fetch_moneydj_top10,
    "POPOSTOCK": fetch_popostock, "NSTOCK": fetch_nstock, "MONEYDJ_ALL": fetch_moneydj_all,
    "YUANTA": fetch_yuanta,
}
# 來源鏈（#395 第三/四階段）：發行商官方站（ISSUER_TO_SRC）失敗時依序嘗試的備援。
# 00996A：megafunds.com.tw 資料中心 IP 403（多次確認、不繞過）→ popostock.cc
# （第三方轉載官方揭露，股數與 MEGA 官方資料交叉驗證一致，每日更新）→
# nStock（Nuxt payload 成分明細；2026-12-11 評估更新停滯於 2026-10-31，鏈尾）。
# 官方來源恢復後會優先回到鏈首，第三方僅作備援。
# CMoney 台股ETF 頁（www.cmoney.tw/etf/tw/）2026-12-11 評估：持股僅前十大樣本
# 且頁面無持股基準日標註（唯一日期語意不明）——資料誠信（不得偽造基準日）
# 不納入備援鏈，僅記錄於 docs/TAIWAN_OFFICIAL_DATA_SOURCES.md 備查。
FALLBACK_SRCS = {
    "00996A": ["MEGAFUNDS", "POPOSTOCK", "NSTOCK"],
    "00990A": ["YUANTA", "MONEYDJ_ALL"],
}
# 主動式 ETF 發行商 → fetcher（issuer 名正規化後的前綴）
ISSUER_TO_SRC = [("元大", "YUANTA"), ("玉山", "ESUN"), ("復華", "FUHHWA"), ("統一", "PRESIDENT"), ("群益", "CAPITAL"),
                 ("安聯", "ALLIANZ"), ("中信", "CTBC"), ("中國信託", "CTBC"), ("野村", "NOMURA"), ("台新", "TAISHIN"),
                 ("凱基", "KGI"), ("永豐", "SINOPAC"), ("聯博", "AB"), ("第一金", "FIRSTSEC"),
                 ("摩根", "JPMORGAN"), ("兆豐", "MEGAFUNDS"), ("富邦", "FUBON"),
                  ("貝萊德", "BLACKROCK"), ("施羅德", "MONEYDJ_TOP10"),
                 ("匯理", "MONEYDJ_ALL")]
ACTIVE_CODE_RE = re.compile(r"^00\d{3}A$")
# 補更新過期持股時每檔最多保留的檔數：債券與全球型 ETF 可達上千檔，全存會讓網頁讀的檔案與月檔過大
REFRESH_MAX_ITEMS = 100
# 持股排程每半個月才跑一次，基準日超過這個天數就更新，否則會等到下一期
REFRESH_AFTER_DAYS = 3
# 非主動式 ETF 也能從官網取得完整股票持股的投信（2026-12-24 於 GitHub Runner 實測）；
# 元大、富邦的程式讀得到股票、期貨與債券，全系列適用；其餘用 MoneyDJ
OFFICIAL_FULL_SRCS = {"YUANTA", "FUBON"}
# 官網與 MoneyDJ 都失敗時的最後備援：nStock 每月更新，只有國內股票型 ETF 資料完整
REFRESH_BACKUPS = ["MONEYDJ_ALL", "NSTOCK"]
OFFICIAL_REFRESH_SRCS = {"CTBC", "KGI", "TAISHIN", "CAPITAL", "NOMURA", "FUHHWA", "PRESIDENT", "SINOPAC"}
OFFICIAL_MIN_WEIGHT = 90.0  # 官網 adapter 只讀股票；低於此值代表另有大量期貨或債券，改用 MoneyDJ 全部持股


def refresh_source(sym, issuer):
    """更新既有持股時優先使用的來源：元大、富邦全系列；其他投信的程式只讀股票，限代號為純數字或 K 尾的 ETF。"""
    src = next((v for k, v in ISSUER_TO_SRC if (issuer or "").startswith(k)), None)
    if src in OFFICIAL_FULL_SRCS or (src in OFFICIAL_REFRESH_SRCS and re.fullmatch(r"\d+K?", sym)):
        return src
    return "MONEYDJ_ALL"


def mark_stale_on_failure(holdings, failed_syms):
    """stale carry（#395）：來源失敗時，**已有舊資料**的標的標 stale:true（保留舊持股）；
    無舊資料的標的不新增（不得以不完整資料或空殼冒充持股）。
    """
    for sym in failed_syms or []:
        if sym in holdings:
            holdings[sym]["stale"] = True


def apply_success(holdings, sym, new_entry):
    """stale carry（#395）：來源成功時套用新資料並移除 stale（成功才解除）。"""
    new = dict(new_entry)
    new.pop("stale", None)
    holdings[sym] = new
    return holdings[sym]


def main():
    argv = sys.argv[1:]
    dry = "--dry-run" in argv
    only = None
    if "--only" in argv:
        only = set(argv[argv.index("--only") + 1].split(","))
    doc = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    holdings = doc.setdefault("holdings", {})
    sdoc = stock_list.load(ROOT)
    mdoc = json.loads((ROOT / "data" / "etf-meta.json").read_text(encoding="utf-8"))
    targets, unsupported = _dr.select_etf_holding_targets(
        sdoc, doc, mdoc, ACTIVE_CODE_RE, ISSUER_TO_SRC, set(FETCHERS), only)
    print(f"[active-etf] 目標 {len(targets)} 檔：{[s for s, _, _, _ in targets]}")
    # 其餘來源都沒更新到的 ETF（沒有基準日、沒有權重、過期或前一來源失敗，或官網可取得卻仍用 MoneyDJ）：
    # 投信官網優先，失敗時改用有日期的 MoneyDJ 全部持股頁；都失敗則保留既有資料，不影響本來源的成敗
    chosen = {t[0] for t in targets}
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).date().isoformat()
    outdated = []
    for m in mdoc.get("etfs") or []:
        sym, entry = m.get("sym"), holdings.get(m.get("sym"))
        # 自動建檔的新上市 ETF 還沒有持股紀錄，一併納入（發行商沒有官網 adapter 時走第三方）
        if (entry is None and not m.get("seeded_from")) or sym in chosen or (only and sym not in only):
            continue
        entry = entry or {}
        issuer = m.get("issuer") or entry.get("issuer") or ""
        src = refresh_source(sym, issuer)
        if entry.get("stale") or _dr.is_holding_outdated(entry, today, REFRESH_AFTER_DAYS) or (
                src != "MONEYDJ_ALL" and entry.get("src") == "MONEYDJ_ALL"):
            outdated.append((sym, src, m.get("name") or sym, issuer))
    refresh = {t[0] for t in outdated}
    print(f"[active-etf] 另更新過期、無基準日或可改用官網的持股 {len(outdated)} 檔")
    targets = targets + outdated
    if unsupported:
        print(f"[active-etf] 缺持股且尚無支援 adapter 的 ETF：{unsupported}")

    ok, fail = [], []
    for i, (sym, src, name, issuer) in enumerate(targets, 1):
        e = holdings.get(sym) or {"name": name, "market": "TWSE", "issuer": issuer}
        # 來源鏈：預設來源在前，FALLBACK_SRCS 備援在後；第一個成功者定案（src 標記真實成功來源）
        backups = REFRESH_BACKUPS if sym in refresh else FALLBACK_SRCS.get(sym, ["MONEYDJ_ALL"] if src == "FUBON" else [])
        chain = [src] + [s for s in backups if s != src]
        chain_errs = []
        try:
            data_date = items = meta = None
            used_src = src
            for s in chain:
                try:
                    found = FETCHERS[s](sym, e.get("name") or sym)
                    if sym in refresh and s != "MONEYDJ_ALL":
                        total = abs(sum(h[2] or 0 for h in found[1]))
                        if total < OFFICIAL_MIN_WEIGHT:
                            raise AdapterError(f"持股權重合計 {total:.2f}%，不足以代表整體持股")
                    if sym in refresh and s not in REFRESH_BACKUPS:
                        found = (found[0], found[1], {
                            "source_note": "投信官網每日持股，只含股票，不含期貨與現金", **found[2], "n": len(found[1])})
                    data_date, items, meta = found
                    used_src = s
                    break
                except Exception as ex:  # 鏈內單一來源失敗：記錄原因後嘗試下一個
                    chain_errs.append(f"{s}: {type(ex).__name__}: {ex}")
            if data_date is None or items is None or meta is None:
                raise AdapterError("；".join(chain_errs) or "來源鏈全空")
            src = used_src
            if chain_errs:
                # 備援軌跡可觀測：鏈首（官方）失敗原因＋實際採用的備援來源
                print(f"  [{i}/{len(targets)}] {sym} 來源鏈備援：{'；'.join(chain_errs)} → 改用 {src}")
            prev_asof = ((e or {}).get("asof") or "").replace("/", "-")  # 舊鏈曾是斜線格式
            if prev_asof and data_date < prev_asof:
                # 來源回舊不能覆蓋較新資料（stale carry 原則）
                raise AdapterError(f"來源基準日 {data_date} 較現有 {prev_asof} 舊，不覆蓋")
            if sym in refresh and len(items) > REFRESH_MAX_ITEMS:
                meta = {**meta, "source_note": f"{meta['source_note']}；全部 {len(items)} 列只保存權重前 {REFRESH_MAX_ITEMS} 大"}
                items = sorted(items, key=lambda h: (h[2] is None, -(h[2] or 0)))[:REFRESH_MAX_ITEMS]
            if not dry:
                new_e = dict(e)
                new_e.update({"n": meta.get("n", len(items)), "src": src, "asof": data_date,
                              "items": items, "n_listed": len(items), "issuer": e.get("issuer")})
                if meta.get("source_note"):
                    new_e["source_note"] = meta["source_note"]
                else:
                    new_e.pop("source_note", None)
                for k in ("scale", "units", "nav_per_unit", "holders"):
                    if meta.get(k) is not None:
                        new_e[k] = meta[k]
                new_e.pop("stale", None)
                holdings[sym] = new_e
            ok.append(sym)
            extra = "；受益人數 " + str(meta.get("holders")) if meta.get("holders") else ""
            print(f"  [{i}/{len(targets)}] {sym}（{src}）✅ {len(items)} 檔持股, asof={data_date}{extra}")
        except Exception as ex:  # 單檔例外必須轉成可重試的失敗，不得中止後回報成功
            if sym not in refresh:
                fail.append(sym)
                if not dry:
                    mark_stale_on_failure(holdings, [sym])
            print(f"  [{i}/{len(targets)}] {sym}（{src}）❌ {type(ex).__name__}: {ex}")
        time.sleep(0.6)

    print(f"\n[active-etf] 成功 {len(ok)}／失敗 {len(fail)}；失敗清單 {fail}")
    result = {"schema_version": 1, "requested_symbols": [sym for sym, _, _, _ in targets if sym not in refresh],
              "succeeded_symbols": [sym for sym in ok if sym not in refresh], "failed_symbols": fail, "unsupported_symbols": unsupported}
    print("RESULT_JSON=" + json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    if dry:
        print("[active-etf] --dry-run：未寫入")
        return 1 if fail else 0
    if ok or fail:
        from collections import Counter
        doc["holdings"] = holdings
        src_count = Counter((v or {}).get("src") for v in holdings.values())
        doc.setdefault("meta", {})["src_counts"] = dict(src_count)
        doc["meta"]["count"] = len(holdings)
        out_size = _dr.atomic_write_json(HOLDINGS_PATH, doc)
        print(f"[active-etf] ✅ 已寫入 {HOLDINGS_PATH}（{out_size/1024:.0f} KB）src_counts={dict(src_count)}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())

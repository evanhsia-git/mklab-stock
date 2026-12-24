"""一次性實測：在 GitHub Runner 上，各投信官網能否取得目前由 MoneyDJ 提供的持股。只讀不寫。"""
import collections, json, os, re, sys, time
sys.path.insert(0, "skills/data")
import requests
import fetch_etf_holdings_active as A

A.time.sleep = lambda s, _z=time.sleep: _z(min(s, 1))
UA = {"User-Agent": A.UA}
def show(tag, url, **kw):
    try:
        r = requests.get(url, headers=UA, timeout=30, **kw)
        t = r.content.decode("utf-8", "replace")
        print("RAW", tag, r.status_code, len(t), "日期", re.findall(r"20\d\d[/-]?\d\d[/-]?\d\d", t)[:3], "2330 出現", t.count("2330"), t[:300].replace("\n", " "))
        return t
    except Exception as ex:
        print("RAW", tag, type(ex).__name__, str(ex)[:150])
for c in ("0050", "00679B"):
    t = show("元大 ratio " + c, f"https://www.yuantaetfs.com/product/detail/{c}/ratio")
    if t:
        i = t.find("__NUXT__"); print("  NUXT", i, t[i:i+1500])
        for k in ("StockWeights", "stkcd", "weights", "台積電", "qty"):
            j = t.find(k); print("  ", k, t.count(k), t[max(0, j-150):j+250].replace("\n", " ") if j >= 0 else "")
    show("元大 api " + c, "https://etfapi.yuantaetfs.com/ectranslation/api/bridge", params={
        "APIType": "ETFAPI", "CompanyName": "YUANTAFUNDS", "PageName": f"/tradeInfo/pcf/{c}", "DeviceId": "null",
        "FuncId": "PCF/Daily", "AppName": "ETF", "Device": "3", "Platform": "ETF", "ticker": c})
show("國泰官網", "https://www.cathaysite.com.tw/ETF/detail/EA?tab=etf3")
show("街口", "https://www.jkoam.com/etf/etf-info/34")

t = show("凱基清單", "https://www.kgifund.com.tw/Fund/RedemptionList")
import html
print("  ", re.findall(r'<option[^>]*value="([^"]+)"[^>]*>([^<]+)</option>', html.unescape(t or ""))[:60])

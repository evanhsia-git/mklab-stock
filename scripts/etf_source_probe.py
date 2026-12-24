"""一次性實測：在 GitHub Runner 上，各投信官網能否取得目前由 MoneyDJ 提供的持股。只讀不寫。"""
import collections, json, os, re, sys, time
sys.path.insert(0, "skills/data")
import requests
import fetch_etf_holdings_active as A

A.time.sleep = lambda s, _z=time.sleep: _z(min(s, 1))
H = json.load(open("data/etf-holdings.json"))["holdings"]
SRC = [x for x in A.ISSUER_TO_SRC if x[1] not in ("MONEYDJ_TOP10", "MONEYDJ_ALL", "BLACKROCK", "JPMORGAN")]
groups = collections.defaultdict(list)
for s, e in sorted(H.items()):
    if e.get("src") == "MONEYDJ_ALL":
        src = next((v for k, v in SRC if (e.get("issuer") or "").startswith(k)), None)
        groups[src or "無:" + (e.get("issuer") or "")[:4]].append((s, e))
def run(src, lst):
    if src.startswith("無:"):
        print("SKIP", src, len(lst)); return
    ok, bad, streak = 0, [], 0
    for s, e in lst:
        t = time.time()
        try:
            d, items, _ = A.FETCHERS[src](s, e["name"])
            m = {x[0].split(".")[0].split(" ")[0]: x[2] for x in e["items"] if x[2]}
            o = {str(x[0]).split(".")[0].split(" ")[0]: x[2] for x in items}
            both = set(m) & set(o)
            diff = max((abs(m[k] - o[k]) for k in both), default=None)
            ok += 1; streak = 0
            print("OK", src, s, d, "官方檔數", len(items), "權重", round(sum(x[2] for x in items), 2),
                  "| MoneyDJ", e["asof"], len(e["items"]), "重疊", len(both), "最大差", diff and round(diff, 2), f"{time.time()-t:.1f}s")
        except Exception as ex:
            bad.append(s); streak += 1
            print("NG", src, s, e["name"], str(ex)[:160].replace("\n", " "), f"{time.time()-t:.1f}s")
        sys.stdout.flush(); time.sleep(0.5)
        if streak >= 8 and not ok:
            print("STOP", src, "連續失敗"); break
    print("SUM", src, "成功", ok, "/", len(lst), "失敗", bad)

# 每家投信各一個執行緒，同一網站仍逐檔依序抓取
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(20) as pool:
    list(pool.map(lambda kv: run(*kv), groups.items()))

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

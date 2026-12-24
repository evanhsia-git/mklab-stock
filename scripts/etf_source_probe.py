"""一次性：在 GitHub Runner 實測 MoneyDJ 以外的第三方持股來源。只讀不寫。"""
import collections, html, json, re, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "skills/data")
import requests
import fetch_etf_holdings_active as A
H = json.load(open("data/etf-holdings.json"))["holdings"]
UA = {"User-Agent": A.UA}
S = ["0050", "00878", "00919", "00679B", "00631L", "00662", "00893", "009820", "00642U", "00770", "00933B", "00981A"]

def pocket(c):
    r = requests.get("https://www.pocket.tw/api/cm/MobileService/ashx/GetDtnoData.ashx", headers=dict(UA, Referer=f"https://www.pocket.tw/etf/tw/{c}/fundholding"), timeout=30, params={
        "action": "getdtnodata", "DtNo": "59449513", "FilterNo": "0",
        "ParamStr": f"AssignID={c};MTPeriod=0;DTMode=0;DTRange=1;DTOrder=1;MajorTable=M722;"})
    j = r.json(); d = j.get("Data") or []
    w = [float(x[3] or 0) for x in d] if d else []
    mw = collections.Counter(round(x[2], 2) for x in H.get(c, {}).get("items", []) if x[2])
    return r.status_code, j.get("Title"), len(d), round(sum(w), 2), "權重同", sum((mw & collections.Counter(round(x, 2) for x in w)).values()), "現存", H.get(c, {}).get("asof"), len(H.get(c, {}).get("items", [])), d[:2], d[-1:]

def page(url, *marks):
    def f(c):
        r = requests.get(url.format(c), headers=UA, timeout=30); t = html.unescape(r.text)
        return r.status_code, len(t), re.findall(r"20\d\d[/-]\d\d[/-]\d\d", t)[:4], [(k, t.count(k), re.sub(r"\s+", " ", t[max(0, t.find(k) - 100):t.find(k) + 250]) if k in t else "") for k in marks]
    return f

def yf(c):
    import yfinance
    for sfx in (".TW", ".TWO"):
        try:
            h = yfinance.Ticker(c + sfx).funds_data.top_holdings
            return sfx, len(h), h.head(2).to_dict()
        except Exception as e:
            err = e
    return "NG", str(err)[:100]

def run(name, f, syms):
    for c in syms:
        try:
            print("3RD", name, c, str(f(c))[:900])
        except Exception as e:
            print("3RD", name, c, "NG", type(e).__name__, str(e)[:150])
        sys.stdout.flush(); time.sleep(0.8)
for h in ("www.pocket.tw", "www.cmoney.tw", "www.wantgoo.com", "tw.stock.yahoo.com", "www.nstock.tw", "www.moneydj.com"):
    try:
        r = requests.get(f"https://{h}/robots.txt", headers=UA, timeout=20); print("ROBOTS", h, r.status_code, repr(r.text[:500]))
    except Exception as e:
        print("ROBOTS", h, str(e)[:100])
J = [("口袋", pocket, S), ("CMoney", page("https://www.cmoney.tw/etf/tw/{}", "constituent", "基準日", "資料日期"), S[:4]),
     ("玩股網", page("https://www.wantgoo.com/stock/etf/{}/constituent", "台積電"), S[:3]),
     ("Yahoo股市", page("https://tw.stock.yahoo.com/quote/{}.TW/holding", "資料時間", "持股比"), S[:4]),
     ("nStock", lambda c: (lambda x: (x[0], len(x[1]), sum(i[2] for i in x[1])))(A.fetch_nstock(c, "")), S), ("yfinance", yf, S[:4])]
with ThreadPoolExecutor(len(J)) as p:
    list(p.map(lambda j: run(*j), J))

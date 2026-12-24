"""一次性：第三方備援來源第二輪。只讀不寫。"""
import html, json, re, sys
sys.path.insert(0, "skills/data")
import requests
import fetch_etf_holdings_active as A
s = requests.Session(); s.headers.update({"User-Agent": A.UA})
def show(tag, f):
    try:
        print("3RD", tag, str(f())[:1500])
    except Exception as e:
        print("3RD", tag, "NG", type(e).__name__, str(e)[:200])
def pk():
    r = s.get("https://www.pocket.tw/etf/tw/0050/fundholding", timeout=30); t = r.text
    js = [x if x.startswith("http") else "https://www.pocket.tw" + x for x in re.findall(r'src="([^"]+\.js[^"]*)"', t)]
    out = [r.status_code, len(t), len(js), re.findall(r".{0,80}(?:M722|59449513).{0,160}", t)[:3]]
    for u in js[:40]:
        try:
            b = s.get(u, timeout=20).text
        except Exception:
            continue
        for k in ("M722", "59449513", "getdtnodata", "fundholding"):
            for m in list(re.finditer(k, b))[:2]:
                out.append((u[-40:], k, b[max(0, m.start() - 200):m.start() + 250]))
    return out
def pj(ps):
    r = s.get("https://www.pocket.tw/api/cm/MobileService/ashx/GetDtnoData.ashx?action=getdtnodata&DtNo=59449513&FilterNo=0&ParamStr=" + ps, headers={"Referer": "https://www.pocket.tw/etf/tw/0050/fundholding"}, timeout=30)
    return r.status_code, r.headers.get("content-type"), len(r.text), r.text[:500]
show("口袋頁面", pk)
show("口袋API-a", lambda: pj("AssignID%3D0050%3BMTPeriod%3D0%3BDTMode%3D0%3BDTRange%3D1%3BDTOrder%3D1%3BMajorTable%3DM722%3B"))
def cm(c):
    t = s.get(f"https://www.cmoney.tw/etf/tw/{c}", timeout=30).text; i = t.find("constituent:{"); b = t[i:t.find("]}", t.find("data:[", i))]
    w = [float(x) for x in re.findall(r"weight:(\d*\.?\d+)", b)]
    return len(w), round(sum(w), 2), sorted(set(re.findall(r"2026[/-]1[12][/-]\d\d", t)))
for c in ("0050", "00878", "00679B", "00662"):
    show("CMoney " + c, lambda: cm(c))
def st(u, enc="utf-8"):
    r = s.get(u, timeout=30); t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(r.content.decode(enc, "replace"))))
    return r.status_code, len(r.content), t[:600]
show("投信投顧公會 IN2629", lambda: st("https://www.sitca.org.tw/ROC/Industry/IN2629.aspx?pid=IN22601_04"))
show("投信投顧公會 IN2630", lambda: st("https://www.sitca.org.tw/ROC/Industry/IN2630.aspx?pid=IN22601_05"))
def yh(c):
    t = html.unescape(s.get(f"https://tw.stock.yahoo.com/quote/{c}.TW/holding", timeout=30).text); x = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<[^>]+>", " ", t, flags=re.S)); i = x.find("持股分析")
    return [x[max(0, m.start() - 60):m.start() + 300] for m in re.finditer("資料時間", x)][:4]
show("Yahoo 0050", lambda: yh("0050"))

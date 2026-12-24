"""一次性：在 GitHub Runner 第二次實測資料來源頁列出的官方來源與各投信官網。只讀不寫。"""
import collections, html, io, json, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
sys.path.insert(0, "skills/data")
import requests
import fetch_etf_holdings_active as A

A.time.sleep = lambda s, _z=time.sleep: _z(min(s, 1))
H = json.load(open("data/etf-holdings.json"))["holdings"]
UA = {"User-Agent": A.UA}

def link(u):
    h = dict(UA, Referer="https://mis.twse.com.tw/stock/etf_nav.jsp") if "mis.twse" in u else UA
    try:
        r = requests.get(u, headers=h, timeout=40)
        b, note = r.content, ""
        try:
            j = json.loads(b.decode("utf-8-sig"))
            note = f"JSON {len(j)} 筆" if isinstance(j, list) else f"JSON 物件 {list(j)[:6]}"
            row = j[0] if isinstance(j, list) and j else {}
            note += " 日期 " + str({k: v for k, v in row.items() if "日期" in k or "年月" in k or k == "Date"})[:120]
        except Exception:
            note = "非 JSON " + repr(b[:60])
        return f"LINK {u} | {r.status_code} | {len(b)} | {r.headers.get('content-type')} | {note}"
    except Exception as e:
        return f"LINK {u} | 失敗 {type(e).__name__} {str(e)[:120]}"

def funds(src, syms):
    ok, bad = [], []
    for s in syms:
        try:
            d, items, m = A.FETCHERS[src](s, H[s]["name"])
            mj = H[s]
            mw = collections.Counter(round(x[2], 2) for x in mj["items"] if x[2])
            same = sum((mw & collections.Counter(round(x[2], 2) for x in items)).values())
            ok.append(s)
            print(f"FUND OK {src} {s} {d} {len(items)} 列 {sum(x[2] or 0 for x in items):.2f}% | 現存 {mj.get('src')} {mj['asof']} {len(mj['items'])} 列 權重同 {same}")
        except Exception as e:
            bad.append(s); print(f"FUND NG {src} {s} {str(e)[:150]}")
        sys.stdout.flush(); time.sleep(0.4)
    print(f"SUM {src} 成功 {len(ok)}/{len(syms)} 失敗 {bad}")

def cathay():
    B = "https://cwapi.cathaysite.com.tw/api/ETF"
    for u, p in ((B + "/GetRealTimeEstimateNavList", {}), (B + "/GetETFList", {}),
                 (B + "/DownloadETFWeightExcel", {"FundCode": "CN", "SearchDate": "2026/12/23"})):
        try:
            r = requests.get(u, params=p, headers=UA, timeout=30)
            print("CATHAY", u, r.status_code, len(r.content), r.headers.get("content-type"), repr(r.content[:150]))
        except Exception as e:
            print("CATHAY", u, type(e).__name__, str(e)[:120])

def text(t):
    return re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<[^>]+>", " ", html.unescape(t), flags=re.S))

def shape(tag, url, marks):
    """列出現有程式還讀不到的頁面表格結構，只印關鍵字附近。"""
    try:
        raw = html.unescape(A._get(url).text)
        for k in marks:
            i = raw.find(k)
            print("SHAPE", tag, k, raw.count(k), re.sub(r"\s+", " ", raw[i:i + 1300]) if i >= 0 else "")
    except Exception as e:
        print("SHAPE", tag, str(e)[:150])

def shapes():
    f = "https://websys.fsit.com.tw/FubonETF/Trade/Assets.aspx?lan=TW&stkId="
    for c in ("00662", "00694B", "00675L", "006205"):
        shape("富邦 " + c, f + c, ["資料日期", "</th>", "權重"])
    for c in ("00886", "00836B"):
        shape("永豐 " + c, "https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/" + c, ["證券代碼", "債券"])
    shape("台新 00734B", "https://www.tsit.com.tw/ETF/Home/ETFSeriesDetail/00734B", ["NAV_DATE", "債券", "面額"])
    t = html.unescape(A._get("https://www.kgifund.com.tw/Fund/RedemptionList").text)
    print("KGI", re.findall(r'<option[^>]*value="([^"]+)"[^>]*>([^<]+)</option>', t))
    print("KGIHOLD", [(s, e["name"]) for s, e in H.items() if (e.get("issuer") or "").startswith("凱基")])
    for i in (5541, 5542, 5543, 5544, 0, 1):
        try:
            j = A._post("https://www.esunam.com/ETFAPI/GetETFFundSelectList", json={"TypeID": i}).json()
            print("ESUN", i, json.dumps(j, ensure_ascii=False)[:700])
        except Exception as e:
            print("ESUN", i, str(e)[:100])

def official(name):
    p = subprocess.run([sys.executable, "skills/data/fetch_etf_holdings_official.py", name, "--dry-run"], capture_output=True, text=True)
    print("OFFICIAL", name, "rc", p.returncode, "|", " / ".join((p.stdout + p.stderr).strip().splitlines()[-9:])[:1500])

page = open("mklab-stock-sources.html").read()
urls = [u for u in dict.fromkeys(html.unescape(x) for x in re.findall(r'href="(https?://[^"]+)"', page)) if "github.com" not in u]
urls += ["https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", "https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm?etfid=0050.tw"]
hosts = collections.defaultdict(list)
for u in dict.fromkeys(urls):
    hosts[urlparse(u).netloc].append(u)
by = collections.defaultdict(list)
meta = {m["sym"]: m for m in json.load(open("data/etf-meta.json"))["etfs"]}
for s, e in sorted(H.items()):
    src = A.refresh_source(s, (meta.get(s) or {}).get("issuer") or e.get("issuer"))
    if src == "MONEYDJ_ALL":
        src = e.get("src")
    if src in A.FETCHERS and not src.startswith("MONEYDJ"):
        by[src].append(s)

def host(lst):
    for u in lst:
        print(link(u)); sys.stdout.flush(); time.sleep(0.4)
jobs = [(host, l) for l in hosts.values()] + [(cathay,), (shapes,)] + [(official, n) for n in ("usitc", "uobam", "ftft")]
jobs += [(funds, s, l) for s, l in by.items()]
with ThreadPoolExecutor(len(jobs)) as pool:
    for f in [pool.submit(*j) for j in jobs]:
        try:
            f.result()
        except Exception as e:
            print("JOBERR", type(e).__name__, str(e)[:200])

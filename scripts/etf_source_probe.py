"""一次性：驗證補強後的投信官網抓取程式。只讀不寫。"""
import collections, json, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "skills/data")
import fetch_etf_holdings_active as A
H = json.load(open("data/etf-holdings.json"))["holdings"]
M = {m["sym"]: m for m in json.load(open("data/etf-meta.json"))["etfs"]}
by = collections.defaultdict(list)
for s, e in sorted(H.items()):
    src = A.refresh_source(s, (M.get(s) or {}).get("issuer") or e.get("issuer"))
    if src in ("FUBON", "SINOPAC", "KGI", "TAISHIN", "CTBC"):
        by[src].append(s)
def run(src, syms):
    bad = []
    for s in syms:
        try:
            d, items, m = A.FETCHERS[src](s, (M.get(s) or {}).get("name") or H[s]["name"]); mj = H[s]
            mw = collections.Counter(round(x[2], 2) for x in mj["items"] if x[2])
            same = sum((mw & collections.Counter(round(x[2], 2) for x in items)).values())
            print(f"FUND OK {src} {s} {d} {len(items)} 列 {sum(x[2] or 0 for x in items):.2f}% | 現存 {mj['src']} {mj['asof']} {len(mj['items'])} 列 權重同 {same} {items[0]}")
        except Exception as e:
            bad.append(s); print(f"FUND NG {src} {s} {str(e)[:220]}")
        sys.stdout.flush(); time.sleep(0.6)
    print(f"SUM {src} 成功 {len(syms)-len(bad)}/{len(syms)} 失敗 {bad}")
with ThreadPoolExecutor(6) as p:
    list(p.map(lambda k: run(*k), by.items()))

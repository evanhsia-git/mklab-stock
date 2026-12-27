#!/usr/bin/env python3
"""官方選股資料端點的唯讀試抓。

只做 GET，回報每個端點的 HTTP 狀態、欄位、筆數、資料日期與前兩列樣本。
不寫 data/、不改任何站台檔案；結果只進 Actions 的紀錄、註記與 artifact。
用法：python3 scripts/probe_official_api.py [--out 目錄]
"""
import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request

UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
    "Accept": "application/json",
}
RECENT = "20261224"
OLD_DAYS = ("20130102", "20070102")  # 檢查能回查多久
PAUSE = 5  # 證交所連續查詢過快會擋

TWSE = "https://www.twse.com.tw/rwd/zh/"
OPENAPI = "https://openapi.twse.com.tw/v1/"
BY_DATE = {
    "T86_三大法人": TWSE + "fund/T86?date={}&selectType=ALLBUT0999&response=json",
    "MI_MARGN_融資融券": TWSE + "marginTrading/MI_MARGN?date={}&selectType=ALL&response=json",
    "TWT93U_借券賣出": TWSE + "marginTrading/TWT93U?date={}&response=json",
    "MI_QFIIS_外資持股": TWSE + "fund/MI_QFIIS?date={}&selectType=ALLBUT0999&response=json",
}
LATEST = {
    "TDCC_1-5_股權分散": "https://openapi.tdcc.com.tw/v1/opendata/1-5",
    "notice_注意股": OPENAPI + "announcement/notice",
    "punish_處置股": OPENAPI + "announcement/punish",
    "TWT48U_ALL_除權息預告": OPENAPI + "exchangeReport/TWT48U_ALL",
    "TWT96U_可借券股數": OPENAPI + "SBL/TWT96U",
    "t187ap11_L_董監持股": OPENAPI + "opendata/t187ap11_L",
    "t187ap12_L_內部人轉讓": OPENAPI + "opendata/t187ap12_L",
    "FINRA_short_interest": "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest?limit=5",
}
TPEX_SPEC = "https://www.tpex.org.tw/openapi/swagger.json"
TPEX_BASE = "https://www.tpex.org.tw/openapi/v1"
TPEX_WANTED = re.compile(r"3insti|insti|margin|sbl", re.I)
TPEX_MAX = 10


def fetch(url, retries=2):
    """回傳 (狀態, content-type, bytes)；失敗時狀態為錯誤訊息。"""
    last = "unknown"
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        if attempt + 1 < retries:
            time.sleep(PAUSE)
    return last, "", b""


def summarize(body):
    """把回應整理成摘要；支援 OpenAPI 陣列、證交所 fields/data 與 tables 格式。"""
    text = body.decode("utf-8-sig", "replace")
    try:
        doc = json.loads(text)
    except ValueError:
        return {"format": "non-json", "head": text[:200]}
    if isinstance(doc, list):
        out = {"format": "list", "rows": len(doc)}
        if doc and isinstance(doc[0], dict):
            keys = list(doc[0])
            out["fields"] = [k.lstrip("\ufeff") for k in keys]
            out["sample"] = doc[:2]
            for k in keys:
                if re.search(r"日期|date|代號|code|分級", k, re.I):
                    values = {str(r.get(k)) for r in doc if isinstance(r, dict)}
                    out.setdefault("distinct", {})[k.lstrip("\ufeff")] = (
                        sorted(values) if len(values) <= 20 else len(values))
        return out
    if not isinstance(doc, dict):
        return {"format": type(doc).__name__}
    out = {"format": "dict", "stat": doc.get("stat"), "date": doc.get("date"), "title": doc.get("title")}
    tables = doc.get("tables") or ([doc] if "fields" in doc else [])
    out["tables"] = [
        {"title": t.get("title"), "rows": len(t.get("data") or []), "fields": t.get("fields"),
         "groups": t.get("groups"), "sample": (t.get("data") or [])[:2]}
        for t in tables if t.get("fields")
    ]
    if not out["tables"]:
        out["keys"] = list(doc)[:20]
    return out


def probe(name, url, out_dir, results):
    status, ctype, body = fetch(url)
    item = {"name": name, "url": url, "status": status, "content_type": ctype, "bytes": len(body)}
    if body:
        item.update(summarize(body))
    results.append(item)
    print(json.dumps(item, ensure_ascii=False), flush=True)
    safe = re.sub(r"[^\w.-]+", "_", name)
    with open(os.path.join(out_dir, safe + ".json"), "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=1)
    time.sleep(PAUSE)
    return body


def line(item):
    """註記用的單一端點摘要（控制長度）。"""
    parts = [item["name"], f"status={item['status']}", f"bytes={item['bytes']}"]
    for key in ("format", "stat", "date", "rows", "distinct", "head", "keys", "paths"):
        if item.get(key) not in (None, "", {}, []):
            parts.append(f"{key}={json.dumps(item[key], ensure_ascii=False)[:300]}")
    if item.get("fields"):
        parts.append("fields=" + ",".join(item["fields"])[:400])
        parts.append("sample=" + json.dumps(item.get("sample"), ensure_ascii=False)[:250])
    for t in item.get("tables") or []:
        parts.append(f"table rows={t['rows']} fields=" + ",".join(map(str, t["fields"]))[:400])
        parts.append("sample=" + json.dumps(t["sample"], ensure_ascii=False)[:200])
    return " | ".join(parts)[:950]


def annotate(results, per_note=3, limit=10):
    """GitHub 註記每個步驟最多顯示 10 則，所以多個端點併成一則。"""
    per_note = max(per_note, -(-len(results) // limit))
    for i in range(0, len(results), per_note):
        text = "\n".join(line(r) for r in results[i:i + per_note])
        escaped = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice title=probe {i // per_note + 1}::{escaped}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="probe-out")
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    results = []

    for name, url in LATEST.items():
        probe(name, url, args.out, results)
    for name, url in BY_DATE.items():
        for day in (RECENT, *OLD_DAYS):
            probe(f"{name}@{day}", url.format(day), args.out, results)

    # 櫃買的端點名稱以它自己的規格檔為準，不猜
    status, ctype, body = fetch(TPEX_SPEC)
    try:
        paths = [p for p in json.loads(body.decode("utf-8-sig"))["paths"] if TPEX_WANTED.search(p)]
    except (ValueError, KeyError, TypeError):
        paths = []
    paths.sort(key=lambda p: "insti" not in p)  # 三大法人排最前面
    spec = {"name": "TPEx_swagger", "url": TPEX_SPEC, "status": status, "content_type": ctype,
            "bytes": len(body), "paths": paths}
    results.append(spec)
    print(json.dumps(spec, ensure_ascii=False), flush=True)
    for path in paths[:TPEX_MAX]:
        probe(f"TPEx{path}", TPEX_BASE + path, args.out, results)

    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    annotate(results)
    ok = sum(1 for r in results if r["status"] == 200)
    print(f"完成：{ok}/{len(results)} 個請求回 HTTP 200")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""瀏覽器真實下載檔驗證：對 /tmp/mklab_dl 的 8 情境（4 組×CSV/JSON）跑與
export_validate.py 相同的全量檢查（import 同一邏輯，P0 標準一致）。"""
import glob
import importlib.util
import os
import sys

DL = "/tmp/mklab_dl"
HERE = os.path.dirname(os.path.abspath(__file__))

spec = importlib.util.spec_from_file_location("ev", os.path.join(HERE, "export_validate.py"))
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

# 配對 4 組（csv+json 同組）
pairs = []
for stem in ("TW-個股", "TW-ETF", "US-個股", "US-ETF"):
    c = glob.glob(os.path.join(DL, f"mklab-stock-{stem}-*.csv"))
    j = glob.glob(os.path.join(DL, f"mklab-stock-{stem}-*.json"))
    assert c and j, f"缺檔: {stem} csv={c} json={j}"
    pairs.append((stem, c[0], j[0]))

# 逐組跑與 export_validate 相同的檢查：直接複用其函式（load_csv/load_json/cell_num/fmt_tolerance/check）
ev.RESULTS.clear(); ev.P0_FAIL.clear()
for stem, csv_path, json_path in pairs:
    tag = stem
    bom, rows, raw = ev.load_csv(csv_path)
    ev.check(f"[DL:{tag}] CSV UTF-8 BOM", bom, p0=True)
    ncols = len(rows[0])
    text = raw.decode("utf-8-sig")
    ev.check(f"[DL:{tag}] CSV 第一列=欄位標題", not text.splitlines()[0].startswith("#"), p0=True)
    bad = [i for i, r in enumerate(rows) if len(r) != ncols]
    ev.check(f"[DL:{tag}] CSV 欄位數一致（{ncols} 欄×{len(rows)} 列）", not bad, str(bad[:2]), p0=True)
    ev.check(f"[DL:{tag}] CSV 無 # 說明行", not any(l.startswith('#') for l in text.splitlines()), p0=True)
    ev.check(f"[DL:{tag}] CSV 無科學記號 E+", "E+" not in text, p0=True)
    ev.check(f"[DL:{tag}] CSV 中文正常", "元大" in text or "台" in text or "US" in tag, p0=True)

    doc, consts, _ = ev.load_json(json_path)
    ev.check(f"[DL:{tag}] JSON 標準 parser＋無 NaN/Infinity", not consts, str(consts[:2]), p0=True)
    cols = [c["id"] for c in doc["columns"]]
    ev.check(f"[DL:{tag}] 欄位數 CSV==JSON", ncols == len(cols), p0=True)
    ev.check(f"[DL:{tag}] 筆數 CSV==JSON==meta", len(rows) - 1 == len(doc["rows"]) == doc["meta"]["row_count"], p0=True)
    ev.check(f"[DL:{tag}] JSON 代號為字串", all(isinstance(r["sym"], str) for r in doc["rows"]), p0=True)
    ev.check(f"[DL:{tag}] JSON meta 含 db_updated/source", bool(doc["meta"].get("db_updated")) and bool(doc["meta"].get("source")), p0=True)

    # 全量逐值一致性（同 export_validate 主循環）
    nmm = nnm = 0; det = []
    for ri, (crow, jrow) in enumerate(zip(rows[1:], doc["rows"])):
        for ci, c in enumerate(doc["columns"]):
            cv = crow[ci] if ci < len(crow) else ""
            jv = jrow.get(c["id"])
            cn = ev.cell_num(cv, c["id"])
            if cn is None:
                if jv is not None and jv != "":
                    nnm += 1; det.append(f"r{ri}[{c['id']}] csv='{cv}' json={jv!r}") if len(det) < 3 else None
            elif isinstance(cn, tuple):
                got = "" if jv is None else str(jv)
                if got != cn[1]:
                    nnm += 1; det.append(f"r{ri}[{c['id']}] csv='{cn[1]}' json={jv!r}") if len(det) < 3 else None
            else:
                if not isinstance(jv, (int, float)) or abs(float(cn) - float(jv)) > ev.fmt_tolerance(cv):
                    nmm += 1; det.append(f"r{ri}[{c['id']}] csv={cn} json={jv}") if len(det) < 3 else None
    ev.check(f"[DL:{tag}] CSV↔JSON 全量逐值一致（{(len(rows)-1)*ncols:,} 值）", nmm + nnm == 0, f"mismatch={nmm+nnm} {det}", p0=True)

    if tag == "TW-ETF":
        for code in ("0050", "006208", "00631L", "00981A"):
            row = next((r for r in rows[1:] if r[0] == code), None)
            jrow = next((r for r in doc["rows"] if r["sym"] == code), None)
            ev.check(f"[DL:{tag}] 代號 {code} 前導零保留且 CSV/JSON 一致",
                     row is not None and jrow is not None and row[0] == code == jrow["sym"], p0=True)
    if tag == "TW-個股":
        r2330 = next((r for r in rows[1:] if r[0] == "2330"), None)
        j2330 = next((r for r in doc["rows"] if r["sym"] == "2330"), None)
        mi = [i for i, c in enumerate(doc["columns"]) if c["id"] == "market_cap"][0]
        csv_cap = r2330[mi].replace(",", "") if r2330 else ""
        json_cap = j2330["market_cap"] if j2330 else None
        ev.check(f"[DL:{tag}] 大數 2451120000000 級別完整（2330 市值 {csv_cap} == {json_cap}）",
                 csv_cap.isdigit() and int(csv_cap) == json_cap and int(csv_cap) > 10 ** 11, p0=True)

fails = [(n, d) for n, ok, d in ev.RESULTS if not ok]
print(f"瀏覽器真實下載驗證：{len(ev.RESULTS)} 項，PASS {len(ev.RESULTS) - len(fails)}，FAIL {len(fails)}")
for n, d in fails:
    print(f"  FAIL: {n} — {d}")
if ev.P0_FAIL:
    print("P0 FAIL:", ev.P0_FAIL)
    sys.exit(1)
print("BROWSER_DL_ALL_PASS")

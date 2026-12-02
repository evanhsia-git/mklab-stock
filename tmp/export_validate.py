#!/usr/bin/env python3
"""匯出標準化驗證（2026-12-02 Ivan 需求）：對 tmp/export_test_out/ 的 8 情境做
CSV / JSON / 一致性全量檢查——P0 資料完整性，全過才 PASS。"""
import csv
import io
import json
import os
import re
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "export_test_out")
ROOT = os.path.dirname(OUT)
RESULTS = []
P0_FAIL = []


def check(name, ok, detail="", p0=False):
    RESULTS.append((name, ok, detail))
    if p0 and not ok:
        P0_FAIL.append(name)
    return ok


def load_csv(path):
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    return bom, rows, raw


def load_json(path):
    raw = open(path, "rb").read()
    assert not raw.startswith(b"\xef\xbb\xbf"), "JSON 不應含 BOM"
    text = raw.decode("utf-8")
    consts = []
    doc = json.loads(text, parse_constant=lambda c: consts.append(c) or c)
    return doc, consts, text


ID_COLS = re.compile(r"^(sym|h\d+_code)$")  # 識別欄位：一律文字比對（前導零/字母尾），不得轉數值


def cell_num(v, col_id=""):
    """CSV 顯示值 → 數值（去千分位/%；待確認/-/空 → None）；識別欄位回 ('id', 原字串)"""
    if v is None or v == "" or v in ("-", "待確認"):
        return None
    if ID_COLS.match(col_id):
        return ("id", v)
    s = v.replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return ("str", v)


def fmt_tolerance(display):
    """依 CSV 顯示值的小數位數推導 fmt 捨入容差（'0.1'=1 位→0.05；'123.45'→0.005）"""
    s = display.replace(",", "").replace("%", "").strip()
    frac = s.split(".")[-1] if "." in s else ""
    if not frac.isdigit():
        return 0.0051
    return max(0.5 * 10 ** -len(frac), 0.0051)


def main():
    mf = json.load(open(os.path.join(OUT, "manifest.json"), encoding="utf-8"))
    total_checks = 0

    for sc in mf["scenarios"]:
        csv_path = os.path.join(OUT, sc["csv"])
        json_path = os.path.join(OUT, sc["json"])
        tag = sc["scenario"]

        # ---------- CSV 檢查 ----------
        bom, rows, raw = load_csv(csv_path)
        check(f"[{tag}] CSV UTF-8 BOM", bom, p0=True)
        ncols = len(rows[0])
        check(f"[{tag}] CSV 標題列在第一列（無 # 說明行）",
              not raw.decode("utf-8-sig").splitlines()[0].startswith("#"), p0=True)
        bad_len = [i for i, r in enumerate(rows) if len(r) != ncols]
        check(f"[{tag}] CSV 欄位數一致（{ncols} 欄×{len(rows)} 列）", not bad_len, str(bad_len[:3]), p0=True)
        hash_lines = [l for l in raw.decode("utf-8-sig").splitlines() if l.startswith("#")]
        check(f"[{tag}] CSV 無說明文字混入", not hash_lines, p0=True)
        try:
            raw.decode("utf-8-sig").encode("utf-8").decode("utf-8")
            zh_ok = any("元大" in c or "台" in c for r in rows[:20] for c in r) or "US" in tag
            check(f"[{tag}] CSV 中文正常", zh_ok, p0=True)
        except UnicodeDecodeError:
            check(f"[{tag}] CSV 中文正常", False, "decode error", p0=True)

        # ---------- JSON 檢查 ----------
        doc, consts, jtext = load_json(json_path)
        check(f"[{tag}] JSON 標準 parser 可解析", True)
        check(f"[{tag}] JSON 無 NaN/Infinity/undefined", not consts, str(consts[:2]), p0=True)
        check(f"[{tag}] JSON 無 BOM", True)
        cols_json = [c["id"] for c in doc["columns"]]
        check(f"[{tag}] 欄位數 CSV==JSON", ncols == len(cols_json), f"{ncols} vs {len(cols_json)}", p0=True)
        check(f"[{tag}] 筆數 CSV==JSON（meta.row_count）",
              len(rows) - 1 == len(doc["rows"]) == doc["meta"]["row_count"],
              f"csv {len(rows)-1} / json {len(doc['rows'])} / meta {doc['meta']['row_count']}", p0=True)

        # 代號欄（sym）一律字串
        sym_idx = cols_json.index("sym") if "sym" in cols_json else 0
        j_syms = [r["sym"] for r in doc["rows"]]
        check(f"[{tag}] JSON 股票代號為字串", all(isinstance(s, str) for s in j_syms), p0=True)

        # ---------- 一致性：CSV↔JSON 全量逐值 ----------
        n_num_mismatch = 0
        n_null_mismatch = 0
        num_detail = []
        for ri, (crow, jrow) in enumerate(zip(rows[1:], doc["rows"])):
            for ci, c in enumerate(doc["columns"]):
                cv = crow[ci] if ci < len(crow) else ""
                jv = jrow.get(c["id"])
                cn = cell_num(cv, c["id"])
                if cn is None:
                    # CSV 缺值 ↔ JSON 必為 null（null/0 嚴格區分：0 不會變成缺值）
                    if jv is not None and jv != "":
                        n_null_mismatch += 1
                        if len(num_detail) < 3:
                            num_detail.append(f"r{ri}[{c['id']}] csv='{cv}' json={jv!r}")
                elif isinstance(cn, tuple):
                    want = cn[1]
                    got = str(jv) if isinstance(jv, str) else ("" if jv is None else str(jv))
                    if cn[0] == "id":
                        # 識別欄位：文字必須完全一致（前導零/字母尾）
                        if got != want:
                            n_null_mismatch += 1
                            if len(num_detail) < 3:
                                num_detail.append(f"r{ri}[{c['id']}] csv='{want}' json={jv!r}")
                    elif got != want:  # 文字值（名稱/產業等）原樣一致
                        n_null_mismatch += 1
                        if len(num_detail) < 3:
                            num_detail.append(f"r{ri}[{c['id']}] csv='{cn[1]}' json={jv!r}")
                else:
                    if jv is None or not isinstance(jv, (int, float)):
                        n_num_mismatch += 1
                        if len(num_detail) < 3:
                            num_detail.append(f"r{ri}[{c['id']}] csv={cn} json={jv!r}")
                    else:
                        # 容差由 CSV 顯示位數推導（fmt 捨入語意）；market_cap 等原值欄自動精確
                        if abs(float(cn) - float(jv)) > fmt_tolerance(cv):
                            n_num_mismatch += 1
                            if len(num_detail) < 3:
                                num_detail.append(f"r{ri}[{c['id']}] csv={cn} json={jv}")
        total_vals = (len(rows) - 1) * ncols
        mismatch = n_num_mismatch + n_null_mismatch
        check(f"[{tag}] CSV↔JSON 全量逐值一致（{total_vals:,} 值）", mismatch == 0,
              f"mismatch={mismatch} {num_detail}", p0=True)

        # ---------- 特定代號與大數（規格補充 4/5）----------
        if tag == "TW-ETF":
            for code in ("0050", "006208", "00631L", "00981A"):
                row = next((r for r in rows[1:] if r[0] == code), None)
                jrow = next((r for r in doc["rows"] if r["sym"] == code), None)
                ok = row is not None and jrow is not None and row[0] == code == jrow["sym"]
                check(f"[{tag}] 代號 {code} 前導零保留且 CSV/JSON 一致", ok, p0=True)
        if tag == "TW-個股":
            r2330 = next((r for r in rows[1:] if r[0] == "2330"), None)
            j2330 = next((r for r in doc["rows"] if r["sym"] == "2330"), None)
            mi = doc["columns"].index(next(c for c in doc["columns"] if c["id"] == "market_cap"))
            csv_cap = r2330[mi].replace(",", "") if r2330 else ""
            json_cap = j2330["market_cap"] if j2330 else None
            ok = csv_cap.isdigit() and int(csv_cap) == json_cap
            check(f"[{tag}] 大數完整（2330 市值 CSV '{csv_cap}' == JSON {json_cap}）", ok, p0=True)
            check(f"[{tag}] 無科學記號（E+）", "E+" not in raw.decode("utf-8-sig") and "e+" not in json_cap.__str__(), p0=True)

        # 成份股最多 30 檔欄位
        if tag == "TW-ETF":
            h_max = max(int(m.group(1)) for c in doc["columns"] if (m := re.match(r"h(\d+)_", c["id"])))
            check(f"[{tag}] 成份股欄位最多 30 檔（實際 h{h_max}）", h_max <= 30, p0=True)

        total_checks += 1

    # ---------- 結果 ----------
    fails = [(n, d) for n, ok, d in RESULTS if not ok]
    print(f"驗證項目 {len(RESULTS)} 項，PASS {len(RESULTS) - len(fails)}，FAIL {len(fails)}")
    for n, d in fails:
        print(f"  FAIL: {n} — {d}")
    if P0_FAIL:
        print(f"P0 FAIL：{P0_FAIL}")
        sys.exit(1)
    print("EXPORT_VALIDATE_ALL_PASS")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""append_prices 正式寫入 QA contract（P0 修復，2026-12-04 Ivan 指示；已納入 qa-gate.yml）。

背景：daily-update 的 append_prices 曾長期只有 --dry-run 影子測試，prices 年度檔
無正式寫入 step，導致 2026-12-04 的 1,452 檔行情缺漏（kline/master/manifest 已
更新但 prices 停在前一交易日）。本測試固化作為正式寫入的品質契約。

本檔的檢查分兩類，明確區分：

【實際驗證】——本測試對正式資料真實執行的檢查（資料層）：
  1. 逐檔一致性：每檔 kline 最新有效交易日 == prices 對應檔最新交易日
     （未成交/停牌保留舊日期，但兩邊必須一致——kline 停 12-03 則 prices 也 12-03）。
  2. Manifest 一致性：tw/us 年度檔 records/SHA 與 manifest entry 逐項實算比對。
  3. 同步性（冪等的資料面）：append_prices --market tw --dry-run 判定 added=0
     ＝prices 已與 kline 同步、無待補（dry-run 唯讀，不產生副作用）。
  4. Schema 乾淨：正式年度檔逐一通過 price.schema.json 驗證。
  5. 不補 0 / 不合成：OHLC=0 僅允許 TWSE 全日未成交表示法（0+volume=null，
     kline 同源同值）；OHLC=0 且 volume>0 判為異常。

【既有程式保護】——由既有測試或程式內建機制覆蓋，本測試不重複驗證：
  - 冪等寫入行為（同 sym/date 重跑不寫檔、SHA 不變）：append_prices.py 規則 2
    ＋ tmp/p3b2a mock 測試（正式寫入兩次行為驗證）。
  - Schema 失敗時不寫年度檔、不更新 manifest：append_prices.py 規則 10
    ＋ tmp/p3b2a mock 測試（本測試僅驗證正式資料本身 schema 乾淨，見上 4）。
  - 覆蓋率門檻 fail-closed（<95% partial、<50% failed）：append_prices.py 規則 D4。
  - 歷史修正 ProvenanceLog append-only 稽核：append_prices.py 規則 3（D3）。
  - dry-run 不冒充正式寫入：workflow 轉正後 dry-run step 已不存在（結構性消除）。
"""
import glob
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
from schema_validator import validate, load_schema  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))


# ── 1) 逐檔 kline ↔ prices 最新有效交易日一致 ──
# （prices 年度檔大——載入一次建 {sym: 最後日期} 快取，避免逐檔重讀）
tw_last = {}
for path in glob.glob(os.path.join(ROOT, "data", "prices", "tw", "*.json")):
    for sym, rows in json.load(open(path, encoding="utf-8"))["stocks"].items():
        if rows:
            cur = tw_last.get(sym)
            if cur is None or rows[-1][0] > cur:
                tw_last[sym] = rows[-1][0]
kline_files = glob.glob(os.path.join(ROOT, "data", "kline", "*.json"))
mismatch, missing_in_prices = [], []
n_checked = 0
for path in kline_files:
    sym = os.path.basename(path)[:-5]
    k = json.load(open(path, encoding="utf-8"))
    rows = k.get("rows", [])
    if not rows:
        continue
    k_last = rows[-1][0]
    p_last = tw_last.get(sym)
    n_checked += 1
    if p_last is None:
        missing_in_prices.append((sym, k_last))
    elif p_last != k_last:
        mismatch.append((sym, k_last, p_last))
check(f"逐檔 kline↔prices 最新交易日一致（{n_checked} 檔）",
      not mismatch and not missing_in_prices,
      f"不一致={mismatch[:4]} prices缺檔={missing_in_prices[:4]}")

# ── 2) Manifest records/SHA 一致 ──
import hashlib
mf = json.load(open(os.path.join(ROOT, "data", "manifest.json"), encoding="utf-8"))
bad_manifest = []
for mkt in ("tw", "us"):
    entries = mf.get("markets", {}).get("prices", {}).get(mkt, {})
    for fname, e in entries.items():
        path = os.path.join(ROOT, "data", "prices", mkt, fname)
        if not os.path.exists(path):
            bad_manifest.append((fname, "檔案不存在"))
            continue
        sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
        rec = sum(len(v) for v in json.load(open(path, encoding="utf-8"))["stocks"].values())
        if e.get("sha256") != sha or e.get("records") != rec:
            bad_manifest.append((fname, f"sha={'✗' if e.get('sha256') != sha else '✓'} records={e.get('records')}(實算{rec})"))
check("manifest records/SHA 與磁碟一致（tw+us 全部年度檔）", not bad_manifest, f"{bad_manifest[:4]}")

# ── 3) 同步性（冪等的資料面）：dry-run 判定 prices 已與 kline 同步 ──
# 正式寫入是冪等的（同 sym/date 重跑無變更不寫檔、SHA 不變——規則 2）；
# 此處以 dry-run 驗證「資料面已同步」：prices 補齊後 dry-run added=0 且 exit=0。
# （正式寫入兩次的行為驗證由 p3b2a mock 測試覆蓋；正式資料以本檢查為準。）
r2 = subprocess.run([sys.executable, os.path.join(ROOT, "skills", "data", "append_prices.py"),
                     "--market", "tw", "--dry-run"], capture_output=True, text=True, cwd=ROOT)
try:
    j2 = json.loads(r2.stdout.strip().split("\n")[0])
except Exception:
    j2 = {}
check("append_prices 同步性（dry-run added=0＝prices 無待補、exit=0）",
      j2.get("added") == 0 and r2.returncode == 0 and j2.get("same", 0) > 0,
      f"dry-run added={j2.get('added')} updated={j2.get('updated')} exit={r2.returncode}")

# ── 4) 正式年度檔 schema 乾淨 ──
schema_ok, schema_bad = 0, []
price_schema = load_schema("price.schema.json")
for mkt in ("tw", "us"):
    schema = price_schema
    for path in glob.glob(os.path.join(ROOT, "data", "prices", mkt, "*.json")):
        doc = json.load(open(path, encoding="utf-8"))
        errs = validate(doc, schema)
        if errs:
            schema_bad.append((os.path.basename(path), errs[:2]))
        else:
            schema_ok += 1
check(f"prices 年度檔 schema 驗證通過（{schema_ok} 檔）", not schema_bad, f"{schema_bad[:3]}")

# ── 5) 不補 0 / 不合成：OHLC 無 0/負值、volume 允許 null ──
# 例外：TWSE 對「全日未成交」的權證回 OHLC 全 0＋volume=null（來源表示法，kline 同源
# 同值 00625K/00684R/00707R 實證）——僅當 OHLC=0 且 volume>0（有成交價 0 不可能）才算異常。
bad_ohlc, null_vol = [], 0
for path in glob.glob(os.path.join(ROOT, "data", "prices", "tw", "*.json")):
    doc = json.load(open(path, encoding="utf-8"))
    for sym, rows in doc["stocks"].items():
        for r in rows:
            o, h, l, c, v = r[1], r[2], r[3], r[4], r[5]
            if None not in (o, h, l, c) and (o <= 0 or h <= 0 or l <= 0 or c <= 0) and v:
                bad_ohlc.append((sym, r[0]))
            if v is None:
                null_vol += 1
check("台股 prices OHLC 無異常 0/負值（TWSE 未成交日 0＋volume=null 例外；不得補 0/合成）",
      not bad_ohlc, f"OHLC 異常 {bad_ohlc[:3]}、volume=null {null_vol} 筆（如實保留）")

passed = sum(1 for _, ok, _ in results if ok)
failed = [(n, d) for n, ok, d in results if not ok]
print(f"\n合計 {len(results)} 項，PASS {passed}，FAIL {len(failed)}")
for n, d in failed:
    print(f"  FAIL {n}: {d}")
sys.exit(1 if failed else 0)

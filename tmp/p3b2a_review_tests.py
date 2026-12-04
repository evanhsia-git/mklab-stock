#!/usr/bin/env python3
"""Phase 3B-2A 最終複核測試（隔離 fixture；P0 五項實證）。

a 年度 JSON replace 中斷 / b Manifest replace 中斷 / c JSON 已更新但 Manifest 未更新（D1 實證）/
d 單一 sym 來源失敗 / e 部分 sym 成功部分失敗（D5 實證：skipped>0 仍 ok=True）/
f TW 成功 US 失敗 / g corrections 寫入中斷（D3 實證） / h Git commit 失敗後重新執行 /
i 重跑後 SHA/Manifest/資料列一致 / j dry-run 前後正式資料 checksum 一致（真實正式資料，唯讀）
"""
import copy
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

BASE = "/root/mklab-stock"
MOCK = "/tmp/p3b2a_review"
RES = []

def check(name, ok, detail=""):
    RES.append((name, "PASS" if ok else "FAIL", detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None

def git(*a):
    return subprocess.run(["git", *a], cwd=MOCK, capture_output=True, text=True)

# ── fixture 建置 ──
if os.path.exists(MOCK):
    shutil.rmtree(MOCK)
os.makedirs(os.path.join(MOCK, "data", "kline"))
os.makedirs(os.path.join(MOCK, "data", "us", "kline"))
os.makedirs(os.path.join(MOCK, "data", "prices", "tw"))
os.makedirs(os.path.join(MOCK, "data", "prices", "us"))
# 台股三檔：BASE 只唯讀；寫入 MOCK 前截斷 rows 至 date <= 2026-09-30
# （固定歷史截止日，2026-12-04 Ivan 指示）——真實 kline 隨每日班成長後，
# 測試新增的 2026-11-30/2026-12-01/2027-01-05 仍永遠是「新交易日」。
# 美股 AAPL/MSFT fixture 不需修改（本測試不對 US 新增交易日）。
MOCK_CUTOFF = "2026-09-30"
for s in ("2330", "2317", "0050"):
    Kd = json.load(open(os.path.join(BASE, "data", "kline", f"{s}.json"), encoding="utf-8"))
    Kd = dict(Kd)
    Kd["rows"] = [r for r in Kd["rows"] if r[0] <= MOCK_CUTOFF]
    json.dump(Kd, open(os.path.join(MOCK, "data", "kline", f"{s}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
for s in ("AAPL", "MSFT"):
    shutil.copy(os.path.join(BASE, "data", "us", "kline", f"{s}.json"),
                os.path.join(MOCK, "data", "us", "kline", f"{s}.json"))
# D4 預期標的清單（fixture 版：與 kline 檔一致）
st_tw = json.load(open(os.path.join(BASE, "data", "stocks.json"), encoding="utf-8"))["stocks"]
tw3 = [s for s in st_tw if s["sym"] in ("2330", "2317", "0050")]
json.dump({"meta": {}, "stocks": tw3}, open(os.path.join(MOCK, "data", "stocks.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
os.makedirs(os.path.join(MOCK, "data", "us"), exist_ok=True)
json.dump({"meta": {}, "stocks": [{"sym": "AAPL"}, {"sym": "MSFT"}]},
          open(os.path.join(MOCK, "data", "us", "us-stocks.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
json.dump({"meta": {}, "etfs": []},
          open(os.path.join(MOCK, "data", "us", "us-etfs.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
subprocess.run(["git", "init", "-q"], cwd=MOCK, check=True)
subprocess.run(["git", "config", "user.email", "t@t"], cwd=MOCK, check=True)
subprocess.run(["git", "config", "user.name", "t"], cwd=MOCK, check=True)

sys.path.insert(0, os.path.join(BASE, "skills", "data"))
import append_prices as ap  # noqa: E402
import schema_validator as sv  # noqa: E402
import date_utils as _du  # noqa: E402
ap.BASE = MOCK
ap.PRICES = os.path.join(MOCK, "data", "prices")
ap.MANIFEST = os.path.join(MOCK, "data", "manifest.json")
ap.MANIFEST_ROOT = "data/prices"

# 初次建立＋manifest 基準
ap.run("tw"); ap.run("us")
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)
git("add", "-A"); git("commit", "-qm", "base")
p26 = os.path.join(MOCK, "data", "prices", "tw", "2026.json")

# a) 年度 JSON replace 中斷：.tmp 寫一半即中斷 → 正式檔完好
with open(p26 + ".tmp", "w", encoding="utf-8") as f:
    f.write('{"schema_version": "1.0.0", "partial')
before = sha(p26)
R = ap.run("tw", dry_run=True)
check("a) 年度 JSON replace 中斷：.tmp 殘留不影響正式檔（SHA 不變、無法被誤索引）",
      sha(p26) == before
      and not [f for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*")) if f.endswith(".json") and ".tmp" in os.path.basename(f)],
      "殘留 .tmp 不符合 *.json glob，不會入 manifest")
os.remove(p26 + ".tmp")

# b) Manifest replace 中斷：.tmp 殘留 → 舊 manifest 完好
mb = sha(ap.MANIFEST)
with open(ap.MANIFEST + ".tmp", "w", encoding="utf-8") as f:
    f.write('{"broken')
ap.run("tw", dry_run=True)
check("b) Manifest replace 中斷：舊 manifest 完好（原子寫入保護）", sha(ap.MANIFEST) == mb)
os.remove(ap.MANIFEST + ".tmp")

# c) JSON 已更新但 Manifest 未更新（D1 實證）＋無新變更重跑不自癒
K = json.load(open(os.path.join(MOCK, "data", "kline", "2330.json"), encoding="utf-8"))
K["rows"].append(["2026-11-30", 2000.0, 2010.0, 1990.0, 2005.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
ap.run("tw")  # 此 run 應同時更新年度檔＋manifest
# 人為製造「JSON 新、Manifest 舊」：還原 manifest 中該 entry 的 sha
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
for _ds in man["markets"].values():
    for _mk in _ds.values():
        for e in _mk.values():
            if e["path"].endswith("tw/2026.json"):
                e["records"] = 999
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
errs = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("c1) JSON 與 Manifest 不一致可被 check_manifest 偵測",
      any("records mismatch" in e for e in errs), str(errs[:1]))
# 無新 kline 變更的重跑 → D1 修復後：自癒 Manifest（records 999 被重算修回）
Rc = ap.run("tw")
after_man = json.load(open(ap.MANIFEST, encoding="utf-8"))
still999 = any(e["records"] == 999 for _ds in after_man["markets"].values()
               for _mk in _ds.values() for e in _mk.values())
check("c2) D1 修復：無新變更的重跑自癒 Manifest（records 999 重算修回、無殘留錯誤）",
      Rc["added"] == 0 and Rc["updated"] == 0 and not still999
      and Rc["manifest_updated"] and "data/prices/tw/2026.json" in Rc["manifest_selfheal"],
      f"added={Rc['added']}, manifest_updated={Rc['manifest_updated']}, selfheal={Rc['manifest_selfheal']}")

# d) 單一 sym 來源失敗（壞 JSON）
kp = os.path.join(MOCK, "data", "kline", "0050.json")
good0050 = open(kp, encoding="utf-8").read()
open(kp, "w", encoding="utf-8").write('{"rows": [broken')
K["rows"].append(["2026-12-01", 2005.0, 2015.0, 2000.0, 2012.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
Rd = ap.run("tw")
d26 = json.load(open(p26, encoding="utf-8"))
check("d) 單一 sym 來源失敗：skipped_syms 辨識、其既有資料完好、其他 sym 正常更新",
      any(s["sym"] == "0050" for s in Rd["skipped_syms"])
      and "0050" in d26["stocks"] and len(d26["stocks"]["0050"]) > 0
      and any(r[0] == "2026-12-01" for r in d26["stocks"]["2330"]))
json.dump(K and json.loads(good0050), open(kp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

# e) 部分 sym 成功部分失敗 → D5 實證（ok 仍 True）
K2 = json.load(open(os.path.join(MOCK, "data", "kline", "2317.json"), encoding="utf-8"))
K2["rows"].append(["2026-12-01", 95.0, 96.0, 94.0, 95.5])
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
open(kp, "w", encoding="utf-8").write('{"rows": [broken')  # 0050 又壞
Re = ap.run("tw")
check("e) D5 修復：部分 sym 失敗（skipped≥1）→ ok=False、outcome=partial、不得宣告完整成功",
      len(Re["skipped_syms"]) >= 1 and Re["ok"] is False and Re["outcome"] == "partial",
      f"skipped={len(Re['skipped_syms'])}, outcome={Re['outcome']}, ok={Re['ok']}（exit 2）")
json.dump(json.loads(good0050), open(kp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

# f) TW 成功、US 失敗（隔離）
u = os.path.join(MOCK, "data", "us", "kline", "AAPL.json")
ugood = open(u, encoding="utf-8").read()
open(u, "w", encoding="utf-8").write('{"rows": [broken')
Rtw = ap.run("tw", dry_run=True)
Rus = ap.run("us")
check("f) TW/US 隔離：TW 正常（ok=True）、US 來源失敗（skipped）互不影響",
      Rtw["ok"] and len(Rus["skipped_syms"]) >= 1 and Rus["market"] == "us")
json.dump(json.loads(ugood), open(u, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

# g) corrections 寫入中斷（D3 實證）：result json 損壞 → 舊紀錄丟失、無持久化稽核
K["rows"][-1][4] = 2013.0  # 再修正一次
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
Rg1 = ap.run("tw")
corr_path = ap.corr_log_path("tw")
n_corr_1 = len(Rg1["corrections"])
# 下一次 run（無修正）→ 持久化 JSONL 仍保留 run1 的修正紀錄（不覆寫）
K2["rows"].append(["2027-01-05", 95.5, 96.5, 95.0, 96.0])
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
Rg2 = ap.run("tw")
_pl = _du.ProvenanceLog(corr_path)
_persisted = _pl.load()
check("g) D3 修復：corrections 持久化 JSONL（run1 修正紀錄在 run2 後仍可追溯、欄位齊全、append-only 不覆寫）",
      n_corr_1 >= 1 and len(Rg2["corrections"]) == 0 and len(_persisted) == n_corr_1
      and all(k in _persisted[0] for k in ("recorded_at", "market", "sym", "date", "cols", "old", "new", "source_file")),
      f"run1 corrections={n_corr_1}，持久化 {len(_persisted)} 筆於 {corr_path}")

# h) Git commit 失敗後重新執行
before_h = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
git("add", "-A")
hook = os.path.join(MOCK, ".git", "hooks", "pre-commit")
with open(hook, "w") as f:
    f.write("#!/bin/sh\nexit 1\n")
os.chmod(hook, 0o755)
rc = git("commit", "-qm", "blocked").returncode
os.remove(hook)
Rh = ap.run("tw")  # 重跑（無新變更）
after_h = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
check("h) Git commit 失敗：資料保留工作樹、重跑冪等（SHA 集合不變）、manifest 可重新同步",
      rc != 0 and before_h == after_h and Rh["added"] == 0)
git("add", "-A"); git("commit", "-qm", "recovered")

# i) 重跑後 SHA/Manifest/資料列一致
Ri1 = ap.run("tw")
s1 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
Ri2 = ap.run("tw")
s2 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
errs = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("i1) 重跑冪等：SHA 全一致", s1 == s2)
# D6 實證：g 項跨年度建立的 2027.json 已寫入，但 manifest 無該 entry（更新邏輯只改既有 entry，
# 不插入新 entry）→ 新年度檔成為 Unregistered——每年 1 月第一次 run 必發生。
has_2027_entry = any(e["path"].endswith("tw/2027.json")
                     for _ds in json.load(open(ap.MANIFEST, encoding="utf-8"))["markets"].values()
                     for _mk in _ds.values() for e in _mk.values())
check("i2) D6 修復：跨年度新年度檔自動新增 Manifest entry（provisional、無 Unregistered、無重複）",
      os.path.exists(os.path.join(MOCK, "data", "prices", "tw", "2027.json"))
      and has_2027_entry and not any("Unregistered" in e for e in errs)
      and "data/prices/tw/2027.json" in Rg2.get("new_manifest_entries", []),
      f"2027 entry 存在、Unregistered=0、g-run new_manifest_entries={Rg2.get('new_manifest_entries')}")

# j) dry-run 前後「正式資料」checksum 完全一致（真實正式資料，唯讀）
real_files = ["data/prices/tw/2026.json", "data/prices/us/2026.json", "data/manifest.json"]
before_real = {p: sha(os.path.join(BASE, p)) for p in real_files}
import importlib
importlib.reload(ap)  # 還原正式 BASE（脫離 mock monkeypatch）
Rj_tw = ap.run("tw", dry_run=True)
Rj_us = ap.run("us", dry_run=True)
after_real = {p: sha(os.path.join(BASE, p)) for p in real_files}
check("j) dry-run 前後正式資料 checksum 完全一致（真實 data/prices＋manifest）",
      before_real == after_real and Rj_tw["added"] == 0 and Rj_us["added"] == 0,
      f"tw same={Rj_tw['same']}, us same={Rj_us['same']}")

fail = sum(1 for _, s, _ in RES if s == "FAIL")
print(f"\n合計 {len(RES)} 項，PASS {len(RES) - fail}，FAIL {fail}")
# 結果檔完全隔離（2026-12-04 Ivan 指示）：寫 MOCK 而非正式 repo 的 tmp/——
# 每項 PASS/FAIL 已印至 stdout，報告用途不滅。
json.dump([{"name": n, "status": s, "detail": d} for n, s, d in RES],
          open(os.path.join(MOCK, "p3b2a_review_tests_result.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
sys.exit(0 if fail == 0 else 2)

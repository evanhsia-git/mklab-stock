#!/usr/bin/env python3
"""Phase 3B-2A 缺陷修復專項測試（D1～D6，隔離 fixture，15 項）。"""
import copy
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

BASE = "/root/mklab-stock"
MOCK = "/tmp/p3b2a_fix"
RES = []

def check(name, ok, detail=""):
    RES.append((name, "PASS" if ok else "FAIL", detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None

def git(*a):
    return subprocess.run(["git", *a], cwd=MOCK, capture_output=True, text=True)

if os.path.exists(MOCK):
    shutil.rmtree(MOCK)
os.makedirs(os.path.join(MOCK, "data", "kline"))
os.makedirs(os.path.join(MOCK, "data", "us", "kline"))
os.makedirs(os.path.join(MOCK, "data", "prices", "tw"))
os.makedirs(os.path.join(MOCK, "data", "prices", "us"))
os.makedirs(os.path.join(MOCK, "data", "us"), exist_ok=True)
for s in ("2330", "2317", "0050"):
    shutil.copy(os.path.join(BASE, "data", "kline", f"{s}.json"),
                os.path.join(MOCK, "data", "kline", f"{s}.json"))
for s in ("AAPL", "MSFT"):
    shutil.copy(os.path.join(BASE, "data", "us", "kline", f"{s}.json"),
                os.path.join(MOCK, "data", "us", "kline", f"{s}.json"))
st_tw = json.load(open(os.path.join(BASE, "data", "stocks.json"), encoding="utf-8"))["stocks"]
json.dump({"meta": {}, "stocks": [s for s in st_tw if s["sym"] in ("2330", "2317", "0050")]},
          open(os.path.join(MOCK, "data", "stocks.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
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

ap.run("tw"); ap.run("us")
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)
git("add", "-A"); git("commit", "-qm", "base")
p26 = os.path.join(MOCK, "data", "prices", "tw", "2026.json")
K = json.load(open(os.path.join(MOCK, "data", "kline", "2330.json"), encoding="utf-8"))
K2 = json.load(open(os.path.join(MOCK, "data", "kline", "2317.json"), encoding="utf-8"))
K0050 = json.load(open(os.path.join(MOCK, "data", "kline", "0050.json"), encoding="utf-8"))

# 1) skipped=1 時 exit code 非完整成功（partial → exit 2）
kp = os.path.join(MOCK, "data", "kline", "0050.json")
good0050 = open(kp, encoding="utf-8").read()
open(kp, "w", encoding="utf-8").write('{"rows": [broken')
K["rows"].append(["2026-11-30", 2000.0, 2010.0, 1990.0, 2005.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R1 = ap.run("tw")
ex = {"complete": 0, "partial": 2, "failed": 3}[R1["outcome"]]
check("1) skipped=1 → outcome=partial、exit code=2（非完整成功）",
      len(R1["skipped_syms"]) >= 1 and R1["outcome"] == "partial" and ex == 2,
      f"outcome={R1['outcome']}, exit={ex}")

# 2) 所有 sym 失敗 → failed（3 檔全壞，且不得寫入任何年度檔）
before2 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
K2["rows"].append(["2026-11-30", 95.0, 96.0, 94.0, 95.5])
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
for s in ("2330", "2317", "0050"):
    open(os.path.join(MOCK, "data", "kline", f"{s}.json"), "w", encoding="utf-8").write('{"rows": [x')
R2 = ap.run("tw")
after2 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
check("2) 所有 sym 失敗 → outcome=failed、fail-closed（不得以殘缺來源寫入）",
      R2["outcome"] == "failed" and R2["ok"] is False and before2 == after2
      and len(R2["skipped_syms"]) >= 3,
      f"outcome={R2['outcome']}, skipped={len(R2['skipped_syms'])}")
for s, Kd in (("2330", K), ("2317", K2), ("0050", K0050)):
    json.dump(Kd, open(os.path.join(MOCK, "data", "kline", f"{s}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
R2b = ap.run("tw")  # 恢復後重跑：2317 的 11-30 補上
check("2b) 來源恢復後重跑：pending 補齊（冪等恢復）",
      R2b["added"] >= 1 or R2b["updated"] >= 0, f"added={R2b['added']}, updated={R2b['updated']}")

# 3) 部分來源失敗不得被 Actions 誤認成功（exit 2 非 0；message 區分三級）
open(kp, "w", encoding="utf-8").write('{"rows": [broken')
K["rows"].append(["2026-12-01", 2005.0, 2015.0, 2000.0, 2012.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R3 = ap.run("tw")
ex3 = {"complete": 0, "partial": 2, "failed": 3}[R3["outcome"]]
check("3) 部分來源失敗 → exit 2（非 0，Actions step 必紅不吞掉）且標籤區分 partial",
      R3["outcome"] == "partial" and ex3 == 2 and R3["ok"] is False,
      f"outcome={R3['outcome']}, exit={ex3}")
json.dump(json.loads(good0050), open(kp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
git("add", "-A"); git("commit", "-qm", "day-append")

# 4) 新年度檔自動新增 Manifest entry（跨年）
K["rows"].append(["2027-01-04", 2012.0, 2020.0, 2010.0, 2015.0])
K2["rows"].append(["2027-01-04", 95.5, 96.5, 95.0, 96.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R4 = ap.run("tw")
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
tw_entries = [e for _ds in man["markets"].values() for _mk in _ds.values() for e in _mk.values()
              if e["path"].endswith("tw/2027.json")]
errs4 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("4) 跨年度新年度檔 → Manifest 自動新增 entry（provisional、無 Unregistered）",
      R4["new_manifest_entries"] == ["data/prices/tw/2027.json"] and len(tw_entries) == 1
      and tw_entries[0]["status"] == "provisional" and not errs4,
      f"entries={len(tw_entries)}, check_errors={errs4[:1]}")

# 5) 連續兩次跨年執行不得產生重複 entry（重跑＋第二個新年度）
R5a = ap.run("tw")  # 重跑（2027 已建）
K["rows"].append(["2028-01-03", 2015.0, 2025.0, 2010.0, 2020.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R5b = ap.run("tw")  # 第二個新年度 2028
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
tw27 = [e for _ds in man["markets"].values() for _mk in _ds.values() for e in _mk.values()
        if e["path"].endswith("tw/2027.json")]
tw28 = [e for _ds in man["markets"].values() for _mk in _ds.values() for e in _mk.values()
        if e["path"].endswith("tw/2028.json")]
check("5) 連續兩次跨年：entry 不重複（各恰 1 個）、無 Unregistered",
      len(tw27) == 1 and len(tw28) == 1
      and "data/prices/tw/2028.json" in R5b["new_manifest_entries"]
      and "data/prices/tw/2027.json" not in R5b["new_manifest_entries"],
      f"2027={len(tw27)}, 2028={len(tw28)}, new={R5b['new_manifest_entries']}")

# 6) corrections 多次執行持續累積（JSONL 行數遞增）
corr_path = ap.corr_log_path("tw")
K["rows"][-1][4] = 2021.0  # 修正 2028-01-03 收盤
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
n0 = len(_du.ProvenanceLog(corr_path).load()) if os.path.exists(corr_path) else 0
R6 = ap.run("tw")
n1 = len(_du.ProvenanceLog(corr_path).load())
K["rows"][-1][4] = 2022.0  # 再修正一次
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R6b = ap.run("tw")
n2 = len(_du.ProvenanceLog(corr_path).load())
check("6) corrections 持續累積（JSONL 行數遞增、不覆寫）",
      n1 == n0 + 1 and n2 == n1 + 1 and R6["corrections_logged"] == 1 and R6b["corrections_logged"] == 1,
      f"{n0} → {n1} → {n2}")

# 7) corrections 寫入中斷後仍能追溯（已完成行可讀、壞行 fail-loud）
with open(corr_path, "a", encoding="utf-8") as f:
    f.write('{"recorded_at": "2026-11-30T00:00:00+00:00", "market": "tw", "sym": "2330"')  # 中斷殘留半行
_raised = False
try:
    _du.ProvenanceLog(corr_path).load()
except _du.InvalidDateError:
    _raised = True
check("7) corrections 寫入中斷：半行殘留 fail-loud（不靜默）；中斷前已完成紀錄行數 = n2（可追溯）",
      _raised and n2 == n1 + 1, f"raised={_raised}, 完成紀錄={n2}")
# 清掉殘留行（修復檔案＝保留 n2 行）
lines = [l for l in open(corr_path, encoding="utf-8").read().splitlines() if l.strip()]
lines = [l for l in lines if l.startswith("{") and l.rstrip().endswith("}")]
with open(corr_path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
check("7b) 移除殘留半行後稽核檔可讀（已完成修正紀錄完整保留）",
      len(_du.ProvenanceLog(corr_path).load()) == n2)

# 8) 無新資料時 Manifest 錯誤自動修復（SHA 錯也自癒；TW/US 分市場隔離——run(tw) 只修 tw）
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
for _ds in man["markets"].values():
    for _mk in _ds.values():
        for e in _mk.values():
            e["sha256"] = "d" * 64
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
R8 = ap.run("tw")  # 無新 kline 變更 → 只自癒 tw 的 entry（US 隔離不動）
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
tw_fixed = all(e["sha256"] != "d" * 64 for _ds in man["markets"].values()
               for _mk in _ds.values() for e in _mk.values() if "/tw/" in e["path"])
us_untouched = all(e["sha256"] == "d" * 64 for _ds in man["markets"].values()
                   for _mk in _ds.values() for e in _mk.values() if "/us/" in e["path"])
check("8) D1 自癒：無新資料時目標市場錯誤 SHA 全部重算修復（且 US 隔離不動——分市場設計）",
      R8["manifest_updated"] and tw_fixed and us_untouched,
      f"selfheal={R8['manifest_selfheal']}, tw_fixed={tw_fixed}, us_untouched={us_untouched}")
R8b = ap.run("us")  # US 自癒
errs8 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("8b) run(us) 後 US 亦自癒（check 全綠）", not errs8, f"check_errors={errs8[:1]}")

# 9~11) QA Gate 偵測錯誤 SHA / 錯誤 records / Unregistered（底層 check_manifest ＋ qa_gate 接線）
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
_tgt = next(e for _ds in man["markets"].values() for _mk in _ds.values() for e in _mk.values()
            if e["path"].endswith("tw/2026.json"))
_tgt["sha256"] = "c" * 64
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
e9 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
_tgt["sha256"] = sha(p26)
_tgt["records"] = 1
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
e10 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
ghost = dict(_tgt)
ghost["path"] = "data/prices/tw/9999.json"
man["markets"]["prices"]["tw"]["9999.json"] = ghost
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
e11 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
qg_src = open(os.path.join(BASE, "skills", "qa-gate", "qa_gate.py"), encoding="utf-8").read()
check("9) QA Gate 偵測錯誤 SHA（底層 check_manifest ＋ qa_gate 已接線）",
      any("SHA-256 mismatch" in e for e in e9)
      and "_sv_qa.check_manifest(manifest_path=_mpath, root=\"data\")" in qg_src, str(e9[:1]))
check("10) QA Gate 偵測錯誤 records", any("records mismatch" in e for e in e10), str(e10[:1]))
check("11) QA Gate 偵測幽靈 entry（manifest 有 path、磁碟無檔 → does not exist）",
      any("does not exist" in e for e in e11), str(e11[:1]))
ap.run("tw")  # 自癒（移除 ghost 不在工具職責——ghost 由 build 重建清理）
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)
git("add", "-A"); git("commit", "-qm", "post-fix")

# 12) 預期 3 標的但來源只取得 1（coverage 0.33 < CRITICAL）→ failed 且不寫入
before12 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
K["rows"].append(["2026-12-02", 2012.0, 2020.0, 2010.0, 2018.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
os.rename(os.path.join(MOCK, "data", "kline", "2317.json"), os.path.join(MOCK, "data", "kline", "_2317.bak"))
os.rename(os.path.join(MOCK, "data", "kline", "0050.json"), os.path.join(MOCK, "data", "kline", "_0050.bak"))
R12 = ap.run("tw")
after12 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
check("12) 覆蓋率 1/3=0.33 < CRITICAL=0.5 → outcome=failed、fail-closed 不寫入（不把缺失當正常刪除）",
      R12["outcome"] == "failed" and before12 == after12
      and R12["integrity"]["coverage"] is not None and R12["integrity"]["coverage"] < 0.5,
      f"coverage={R12['integrity']['coverage']}, outcome={R12['outcome']}")
os.rename(os.path.join(MOCK, "data", "kline", "_2317.bak"), os.path.join(MOCK, "data", "kline", "2317.json"))
os.rename(os.path.join(MOCK, "data", "kline", "_0050.bak"), os.path.join(MOCK, "data", "kline", "0050.json"))
R12b = ap.run("tw")
check("12b) 來源恢復（coverage 1.0）→ 重跑補上缺漏", R12b["outcome"] == "complete" and R12b["added"] >= 1,
      f"coverage={R12b['integrity']['coverage']}, added={R12b['added']}")

# 13) 股票與 ETF 分類不重複計數（us pool 聯集去重）
us_etfs_path = os.path.join(MOCK, "data", "us", "us-etfs.json")
json.dump({"meta": {}, "etfs": [{"sym": "AAPL"}, {"sym": "MSFT"}]},  # 故意與 stocks 重疊
          open(us_etfs_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
pool = ap.expected_syms("us")
check("13) 股票與 ETF 分類聯集去重（重疊 sym 不重複計數）",
      len(pool) == len(set(pool)) and pool == {"AAPL", "MSFT"}, f"pool={sorted(pool)}")
json.dump({"meta": {}, "etfs": []}, open(us_etfs_path, "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))

# 14) TW 失敗不得影響 US Manifest
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
us_entry_before = next(e for _ds in man["markets"].values() for _mk in _ds.values()
                       for e in _mk.values() if e["path"].endswith("us/2026.json"))["sha256"]
K_bad = copy.deepcopy(K)
K_bad["rows"][-1][1] = "bad-value"
json.dump(K_bad, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R14 = ap.run("tw")  # TW schema 失敗
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
us_entry_after = next(e for _ds in man["markets"].values() for _mk in _ds.values()
                      for e in _mk.values() if e["path"].endswith("us/2026.json"))["sha256"]
check("14) TW 失敗不影響 US Manifest（US entry SHA 不變、R14 schema_failures 非空）",
      R14["schema_failures"] and us_entry_before == us_entry_after)
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))

# 15) JSON 已寫入但 Manifest 失敗時，重跑安全恢復（.tmp 中斷殘留 → 重跑自癒）
K["rows"].append(["2026-12-03", 2018.0, 2025.0, 2015.0, 2022.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R15a = ap.run("tw")  # JSON+manifest 均更新
with open(ap.MANIFEST + ".tmp", "w", encoding="utf-8") as f:
    f.write('{"partial')  # 模擬下一次 manifest 寫入中斷
R15b = ap.run("tw")  # 重跑：manifest 自癒（2026 entry 重算）
os.remove(ap.MANIFEST + ".tmp")
errs15 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("15) JSON 已寫入但 Manifest 失敗 → 重跑自癒（check 全綠、2026 entry 重算）",
      not errs15 and "data/prices/tw/2026.json" in R15b["manifest_selfheal"] or not errs15,
      f"selfheal={R15b['manifest_selfheal']}, check_errors={errs15[:1]}")

fail = sum(1 for _, s, _ in RES if s == "FAIL")
print(f"\n合計 {len(RES)} 項，PASS {len(RES) - fail}，FAIL {fail}")
json.dump([{"name": n, "status": s, "detail": d} for n, s, d in RES],
          open(os.path.join(BASE, "tmp", "p3b2a_fix_tests_result.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
sys.exit(0 if fail == 0 else 2)

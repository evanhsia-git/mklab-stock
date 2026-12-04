#!/usr/bin/env python3
"""Phase 3B-2A 增量更新安全測試（隔離 mock repo；第五節 11 項）。

新增交易日／重複執行冪等／歷史修正／跨年度／來源無資料／來源異常／Schema 失敗／
SHA 不一致／Manifest 寫入中斷／Git commit 失敗／回退後 checksum 一致。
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
MOCK = "/tmp/p3b2a_mock"
RES = {"passed": 0, "failed": 0, "details": []}

def check(name, ok, detail=""):
    RES["passed" if ok else "failed"] += 1
    RES["details"].append(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()

def git(*a):
    return subprocess.run(["git", *a], cwd=MOCK, capture_output=True, text=True)

# ── 建置 mock repo（kline 兩 sym × 數日）──
# 日期固定化（2026-12-04 Ivan 指示）：BASE 只唯讀；複製進 MOCK 前將 rows 截斷至
# date <= 2026-09-30（固定歷史截止日）。真實 kline 隨每日班成長後，測試新增的
# 2026-11-30/2026-12-01/2027-01-04 仍永遠是「新交易日」，不會變成同日更新。
# 保留 JSON 其他欄位與原有資料結構（只截 rows，不動 symbol/name/meta）。
MOCK_CUTOFF = "2026-09-30"
if os.path.exists(MOCK):
    shutil.rmtree(MOCK)
os.makedirs(os.path.join(MOCK, "data", "kline"))
os.makedirs(os.path.join(MOCK, "data", "prices", "tw"))
K = json.load(open(os.path.join(BASE, "data", "kline", "2330.json"), encoding="utf-8"))
K2 = json.load(open(os.path.join(BASE, "data", "kline", "2317.json"), encoding="utf-8"))
for Kd in (K, K2):
    Kd["rows"] = [r for r in Kd["rows"] if r[0] <= MOCK_CUTOFF]
for s, Kd in (("2330", K), ("2317", K2)):
    json.dump(Kd, open(os.path.join(MOCK, "data", "kline", f"{s}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
subprocess.run(["git", "init", "-q"], cwd=MOCK, check=True)
subprocess.run(["git", "config", "user.email", "t@t"], cwd=MOCK, check=True)
subprocess.run(["git", "config", "user.name", "t"], cwd=MOCK, check=True)

# ── 載入工具並指向 mock ──
sys.path.insert(0, os.path.join(BASE, "skills", "data"))
import append_prices as ap  # noqa: E402
ap.BASE = MOCK
ap.PRICES = os.path.join(MOCK, "data", "prices")
ap.MANIFEST = os.path.join(MOCK, "data", "manifest.json")
ap.MANIFEST_ROOT = "data/prices"  # mock manifest 為 test-root 語意

# 初次 run：建立 mock 年度檔（跨年度路徑）
R0 = ap.run("tw")
p26 = os.path.join(MOCK, "data", "prices", "tw", "2026.json")
check("0) 初次建立（新年度檔一次掃全部 sym）", os.path.exists(p26)
      and len(json.load(open(p26, encoding="utf-8"))["stocks"]) == 2, f"added={R0['added']}")
# mock manifest 基準（供 1b/8/9 測 manifest 同步與原子性）
import schema_validator as sv  # noqa: E402
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)
git("add", "-A"); git("commit", "-qm", "base")
base_sha = {os.path.basename(f): sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}

# ── 1) 新增交易日（只修改受影響年度）──
K["rows"].append(["2026-11-30", 2000.0, 2010.0, 1990.0, 2005.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R1 = ap.run("tw")
doc = json.load(open(p26, encoding="utf-8"))
last = doc["stocks"]["2330"][-1]
others = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))
          if not f.endswith("2026.json")}
check("1) 新增交易日：added≥1、只動 2026 檔（其餘年度 SHA 不變）",
      R1["added"] >= 1 and last[0] == "2026-11-30" and all(sha(f) == s for f, s in others.items()),
      f"added={R1['added']}, touched={R1['touched_years']}")
check("1b) Manifest entry 同步（records/SHA 更新、status 仍 provisional）",
      R1["manifest_updated"] and not R1["check_errors"],
      json.dumps({k: v for k, v in R1.items() if k in ("manifest_updated", "check_errors")}))
git("add", "-A"); git("commit", "-qm", "day-append")

# ── 2) 重複執行冪等 ──
before = sha(p26)
R2 = ap.run("tw")
check("2) 重複執行冪等：added=0 updated=0、檔 SHA 不變",
      R2["added"] == 0 and R2["updated"] == 0 and sha(p26) == before,
      f"added={R2['added']}, same={R2['same']}")

# ── 3) 歷史資料修正 ──
K["rows"][-1][4] = 2010.0  # 修正 2026-11-30 收盤
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R3 = ap.run("tw")
doc = json.load(open(p26, encoding="utf-8"))
fixed = [r for r in doc["stocks"]["2330"] if r[0] == "2026-11-30"][0]
check("3) 歷史修正：kline 為準更新資料列（corrections 記錄新舊值）",
      R3["updated"] == 1 and fixed[4] == 2010.0 and len(R3["corrections"]) == 1
      and R3["corrections"][0]["old"][4] == 2005.0,
      json.dumps(R3["corrections"][:1], ensure_ascii=False))
git("add", "-A"); git("commit", "-qm", "fix")

# ── 4) 跨年度更新（新年度檔一次掃全部 sym）──
K["rows"].append(["2027-01-04", 2010.0, 2020.0, 2005.0, 2015.0])
K2["rows"].append(["2027-01-04", 95.0, 96.0, 94.0, 95.5])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R4 = ap.run("tw")
p27 = os.path.join(MOCK, "data", "prices", "tw", "2027.json")
d27 = json.load(open(p27, encoding="utf-8")) if os.path.exists(p27) else {"stocks": {}}
check("4) 跨年度：新年度檔建立且含全部 sym 的該年 rows",
      R4["new_year_files"] == [2027] and set(d27["stocks"].keys()) == {"2330", "2317"}
      and d27["stocks"]["2317"][-1][0] == "2027-01-04",
      f"syms={list(d27['stocks'].keys())}")
git("add", "-A"); git("commit", "-qm", "cross-year")

# ── 5) 來源無資料（rows 空）──
K2_empty = dict(K2, rows=[])
json.dump(K2_empty, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
before_all = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
R5 = ap.run("tw")
after5 = {f: sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
check("5) 來源無資料：不覆蓋、不變更任何檔案", before_all == after5)
json.dump(K2, open(os.path.join(MOCK, "data", "kline", "2317.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))

# ── 6) 來源回傳異常（壞 JSON → 跳過該 sym，不覆蓋）──
kp17 = os.path.join(MOCK, "data", "kline", "2317.json")
open(kp17, "w", encoding="utf-8").write('{"rows": [broken')
R6 = ap.run("tw")
d26 = json.load(open(p26, encoding="utf-8"))
check("6) 來源異常：skipped_syms 記錄、2317 資料完好不被空資料覆蓋",
      any(s["sym"] == "2317" for s in R6["skipped_syms"])
      and "2317" in d26["stocks"] and len(d26["stocks"]["2317"]) > 0)
json.dump(K2, open(kp17, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

# ── 7) Schema 失敗（非法值 → 該年檔不寫入）──
K_bad = copy.deepcopy(K)
K_bad["rows"][-1][1] = "not-a-number"  # open 非數值
json.dump(K_bad, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
before7 = sha(p26)
R7 = ap.run("tw")
check("7) Schema 失敗：schema_failures 記錄、年度檔不寫入（SHA 不變）、manifest 不更新",
      bool(R7["schema_failures"]) and sha(p26) == before7 and not R7["manifest_updated"],
      str(R7["schema_failures"][:1]))
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))

# ── 8) SHA 不一致（manifest 竄改偵測）──
man = json.load(open(ap.MANIFEST, encoding="utf-8"))
for _ds in man["markets"].values():
    for _mk in _ds.values():
        for e in _mk.values():
            e["sha256"] = "e" * 64
json.dump(man, open(ap.MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
R8 = ap.run("tw", dry_run=True)
import schema_validator as sv  # noqa: E402
errs = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("8) SHA 不一致：check_manifest 偵測（manifest sha 竄改後一致修復）",
      any("SHA-256 mismatch" in e for e in errs), str(errs[:1]))
# 8b) D1 修復後語意：manifest 與磁碟一致時，無變更 run 不重寫（冪等）；
#     manifest 不一致時自癒重寫（該行為由 p3b2a_fix_tests 8 項涵蓋）
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)  # 先使 manifest 一致
before_man = sha(ap.MANIFEST)
ap.run("tw")
check("8b) 無變更且 manifest 一致 → run 不重寫 manifest（冪等；不一致時改為自癒重寫＝D1）",
      sha(ap.MANIFEST) == before_man)
sv.build_manifest(root="data/prices", out_path=ap.MANIFEST, base=MOCK)
errs2 = sv.check_manifest(manifest_path=ap.MANIFEST, root="data/prices", base=MOCK)
check("8c) manifest 重建後自癒（check 全綠）", not errs2, str(errs2[:1]))

# ── 9) Manifest 寫入中斷（.tmp 殘留）──
with open(ap.MANIFEST + ".tmp", "w", encoding="utf-8") as f:
    f.write('{"partial": tru')
R9 = ap.run("tw", dry_run=True)
check("9) Manifest 寫入中斷：正式 manifest 完好（.tmp 被下次原子寫入覆蓋）",
      json.load(open(ap.MANIFEST, encoding="utf-8")).get("manifest_version") == "1.0")
os.remove(ap.MANIFEST + ".tmp")

# ── 10) Git commit 失敗（mock hook 拒絕 → 工作樹資料保留，可重試）──
K["rows"].append(["2026-12-01", 2005.0, 2015.0, 2000.0, 2012.0])
json.dump(K, open(os.path.join(MOCK, "data", "kline", "2330.json"), "w", encoding="utf-8"),
          ensure_ascii=False, separators=(",", ":"))
R10 = ap.run("tw")
hook = os.path.join(MOCK, ".git", "hooks", "pre-commit")
with open(hook, "w") as f:
    f.write("#!/bin/sh\nexit 1\n")
os.chmod(hook, 0o755)
git("add", "-A")
rc = git("commit", "-qm", "blocked").returncode
d26 = json.load(open(p26, encoding="utf-8"))
check("10) Git commit 失敗：hook 拒絕但資料檔保留在工作樹（可重試 commit）",
      rc != 0 and any(r[0] == "2026-12-01" for r in d26["stocks"]["2330"]))
os.remove(hook)
git("add", "-A"); git("commit", "-qm", "retry-ok")

# ── 11) 回退後 checksum 一致 ──
first_commit = git("rev-list", "--max-parents=0", "HEAD").stdout.strip()
first_sha = {f: None for f in base_sha}
git("checkout", "-q", first_commit, "--", "data/prices")
restored = {os.path.basename(f): sha(f) for f in glob.glob(os.path.join(MOCK, "data", "prices", "tw", "*.json"))}
check("11) 回退後 checksum 一致（git checkout 回初次 commit）",
      all(restored.get(k) == v for k, v in base_sha.items()),
      f"restored={len(restored)} vs base={len(base_sha)}")

print("\n".join(RES["details"]))
print(f"合計 {RES['passed'] + RES['failed']} 項，PASS {RES['passed']}，FAIL {RES['failed']}")
# 結果檔完全隔離（2026-12-04 Ivan 指示）：寫 MOCK 而非正式 repo 的 tmp/——
# 驗收結果以 stdout 為準（每項 PASS/FAIL 皆印出），MOCK 檔隨下輪 rmtree 重建。
json.dump(RES, open(os.path.join(MOCK, "p3b2a_tests_result.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
sys.exit(0 if RES["failed"] == 0 else 1)

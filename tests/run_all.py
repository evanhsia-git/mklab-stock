#!/usr/bin/env python3
"""統一測試入口：自動探索 tests/test_*.py 與 tests/test_*.js 並逐檔執行。

用法：
  python3 tests/run_all.py                 # 全部執行
  python3 tests/run_all.py --list          # 只列出會執行的檔案（含分類）
  python3 tests/run_all.py --check         # 驗證分類清單與 qa-gate 白名單一致
  python3 tests/run_all.py --only etf_nav  # 檔名包含關鍵字的才執行（可重複）
  python3 tests/run_all.py --timeout 300   # 單檔逾時秒數（預設 300）
  python3 tests/run_all.py --strict        # Node.js 缺失視為 FAIL（CI 預設開啟）

結束碼：全部通過為 0；任一檔案失敗/逾時、或清單不符、或（strict 時）Node.js
缺失導致 JS 測試未執行，為 1。本機無 Node.js 時 JS 檔標記 SKIP（未執行，
不等同 PASS），CI 環境（CI=true）自動 strict。
報告分兩層：檔案層級 PASS/FAIL/SKIP/TIMEOUT，與案例層級（unittest 摘要計
案例數與內部 skipped，script-style/JS 標示未知；有內部 SKIP 時列出名稱+原因）。
每個檔案以子程序執行，cwd 為 repo 根目錄，互不污染全域狀態。

分類清單（每檔恰屬一類；PR-3 起 CI 經 run_all 全量執行，分類僅記錄性質）：
  ci-gate          原 qa-gate 白名單核心檔（CI_GATE_FILES，20 檔）
  local-regression 本機回歸專項（PR-3 起亦由 CI 全量執行）
  dated-regression 日期型一次性回歸存檔（PR-3 起亦由 CI 全量執行）
  env-dependent    需外部憑證/服務（目前 0 檔，保留供未來歸類）
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)

# 原 qa-gate 白名單核心檔（PR-3 前逐行列於 qa-gate.yml 者，含以
# `-m unittest tests.test_telegram` 形式接線的 telegram）。PR-3 起 CI 改由
# run_all 全量探索執行，本集合僅作分類與完整性驗證，不再驅動 CI 選檔。
CI_GATE_FILES = {
    "test_breadth.js", "test_corporate_actions_2026_11_15.py",
    "test_data_rules_2026_11_13.py", "test_database_audit.py",
    "test_etf_fee_rules.py", "test_etf_holdings_active.py",
    "test_etf_meta_2026_11_15.py", "test_etf_nav.py",
    "test_futures_etf_scope.py", "test_historical_prices_006201.py",
    "test_known_errors.py", "test_mi_index_freshness_guard.py",
    "test_mklab_watchdog.py", "test_phase_a1_tools.py",
    "test_phase_a2_contracts.py", "test_portfolio_units.js",
    "test_screener_cols.js", "test_telegram.py",
    "test_tw_etf_b_schema.py", "test_update_state_holdings.py",
}

# 非 CI 核心測試的主要分類；新增測試檔必須歸類，否則 --check 會 FAIL。
NON_CI_CATEGORY = {
    "test_corporate_actions_lifecycle.py": "local-regression",
    "test_data_client_cache.js": "local-regression",
    "test_etf_holdings.py": "local-regression",
    "test_etf_holdings_dates.py": "local-regression",
    "test_etf_meta_preservation.py": "local-regression",
    "test_global_index_20d.py": "local-regression",
    "test_holdings_sources_395.py": "local-regression",
    "test_mklab_db_quality.py": "local-regression",
    "test_phase_b_fee_mapping.py": "local-regression",
    "test_run_all_wrapper.py": "local-regression",
    "test_return_periods.py": "local-regression",
    "test_screener_dcf.js": "local-regression",
    "test_us_returns.py": "local-regression",
    "test_us_valuation_fields.py": "local-regression",
    "test_valuation.js": "local-regression",
    "test_market_extras_2026_11_14.py": "dated-regression",
    "test_official_piotroski_2026_11_24.py": "dated-regression",
    "test_sec_edgar_2026_11_24.py": "dated-regression",
    "test_split_schedule_2026_11_15.py": "dated-regression",
}

# 環境依賴 / 副作用備註（僅非預設者）
TEST_NOTES = {
    "test_mklab_db_quality.py": "state_path→tempfile（不寫正式 scripts/db_quality_state.json）",
    "test_telegram.py": "依賴 TG 環境變數 + 網路",
    "test_phase_b_fee_mapping.py": "依賴 tests/fixtures/etf-meta-00635U-cd3415cf.json",
    "test_official_piotroski_2026_11_24.py": "依賴 repo 內 data/us/us-edgar.json",
    "test_sec_edgar_2026_11_24.py": "依賴 repo 內 data/us/us-edgar.json",
}


def discover():
    names = sorted(
        f for f in os.listdir(TESTS_DIR)
        if (f.startswith("test_") and (f.endswith(".py") or f.endswith(".js")))
    )
    return [os.path.join(TESTS_DIR, n) for n in names]


def qa_gate_wires_run_all():
    """qa-gate.yml 是否以 run_all.py 執行全部測試（PR-3 接線）。"""
    path = os.path.join(ROOT, ".github", "workflows", "qa-gate.yml")
    if not os.path.exists(path):
        return False
    return "tests/run_all.py" in open(path, encoding="utf-8").read()


def classify(name):
    if name in CI_GATE_FILES:
        return "ci-gate"
    return NON_CI_CATEGORY.get(name)


def check_classification(files):
    """驗證：每個測試檔恰有一個分類、無未分類/陳舊/重複、CI 已接線 run_all。

    回傳 (ok, lines)。"""
    names = [os.path.basename(f) for f in files]
    lines, ok = [], True
    from collections import Counter
    cats = Counter()
    for n in names:
        c = classify(n)
        if c is None:
            lines.append(f"未分類: {n}（新增測試檔須在 run_all.py 歸類）")
            ok = False
        cats[c] += 1
    stale = (CI_GATE_FILES | set(NON_CI_CATEGORY)) - set(names)
    if stale:
        lines.append(f"分類清單有已不存在的檔案: {sorted(stale)}"); ok = False
    overlap = CI_GATE_FILES & set(NON_CI_CATEGORY)
    if overlap:
        lines.append(f"同時歸類為 ci-gate 與非核心的檔案: {sorted(overlap)}"); ok = False
    wired = qa_gate_wires_run_all()
    if not wired:
        lines.append("qa-gate.yml 未呼叫 tests/run_all.py（PR-3 接線遺失）"); ok = False
    lines.append(f"總數 {len(names)} 檔：" +
                 "、".join(f"{k} {v}" for k, v in sorted(cats.items(), key=lambda kv: kv[0] or "") if k))
    lines.append(f"CI 核心清單 {len(CI_GATE_FILES)} 檔，已包含檔案 {len(CI_GATE_FILES & set(names))} 檔；"
                 f"qa-gate.yml 接線 run_all：{'是' if wired else '否'}")
    return ok, lines


def command_for(path):
    if path.endswith(".py"):
        return [sys.executable, path]
    node = shutil.which("node")
    if node is None:
        return None
    return [node, path]


# --- 案例層級解析（與檔案層級 PASS/FAIL 分開統計，單次執行不重跑）---------
# unittest 檔（含 unittest.main）以 wrapper 在「同一次」執行中以 __main__ 身份
# 執行原檔並攔截 unittest.main()，從 TextTestResult 直接取得 skipped 明細；
# 不再為了取明細而重跑整個測試檔（避免副作用操作重複觸發）。
# 其餘檔案直接執行：unittest 摘要可解析者計案例數，script-style/JS 標示未知。
_SUMMARY_RE = re.compile(r"Ran (\d+) tests?\b")
_STATUS_RE = re.compile(r"^(OK|FAILED)(?: \((.*)\))?$", re.M)
_CASEPROBE_RE = re.compile(r"CASEPROBE ran=(\d+) skipped=(\d+)")

_WRAPPER = r"""
import io, runpy, sys, unittest
import unittest.mock  # noqa: F401 — 部分測試檔未自行 import mock，靠 main() 副作用取得
path = sys.argv[1]


def _fake_main(*args, **kwargs):
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules["__main__"])
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    if not result.wasSuccessful():
        sys.stderr.write(stream.getvalue())
    for test, reason in result.skipped:
        print("SKIPPED-CASE %s :: %s" % (test.id(), reason))
    print("CASEPROBE ran=%d skipped=%d failures=%d errors=%d" % (
        result.testsRun, len(result.skipped), len(result.failures), len(result.errors)))
    raise SystemExit(0 if result.wasSuccessful() else 1)


unittest.main = _fake_main
try:
    runpy.run_path(path, run_name="__main__")
except SystemExit as e:
    # 比照 CPython 解釋器的 SystemExit 語意，不得把字串訊息誤判為成功：
    # int（含 fake_main 的 0/1）→ 原退出碼；None→0；其餘（如錯誤訊息字串）
    # → 印到 stderr 並以 1 結束，錯誤資訊保留在輸出中可追查。
    code = e.code
    if isinstance(code, int):
        sys.exit(code)
    if code is None:
        sys.exit(0)
    print(str(code), file=sys.stderr)
    sys.exit(1)
# 未呼叫 unittest.main（非本 wrapper 適用情境）→ 視為無案例可跑
print("CASEPROBE ran=0 skipped=0 failures=0 errors=0")
sys.exit(0)
"""


def _is_unittest_style(path):
    """靜態判定：檔案以 unittest.main() 執行（不 import、不執行任何測試碼）。"""
    try:
        text = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return False
    return "unittest.main" in text


def _parse_unittest(output):
    m = _SUMMARY_RE.search(output)
    if not m:
        return None
    skipped = 0
    sm = _STATUS_RE.search(output)
    if sm and sm.group(2):
        km = re.search(r"skipped=(\d+)", sm.group(2))
        if km:
            skipped = int(km.group(1))
    return {"ran": int(m.group(1)), "skipped": skipped}


def _case_info(path, output, timeout=None):
    case = {"known": False, "ran": None, "skipped": None, "skip_names": None}
    if not path.endswith(".py"):
        return case
    cm = _CASEPROBE_RE.search(output)
    if cm:
        case["known"] = True
        case["ran"] = int(cm.group(1))
        case["skipped"] = int(cm.group(2))
        case["skip_names"] = [l[len("SKIPPED-CASE "):] for l in output.splitlines()
                              if l.startswith("SKIPPED-CASE ")]
        return case
    parsed = _parse_unittest(output)
    if parsed:
        case.update(parsed)
        case["known"] = True
        # 摘要只有計數無名稱：保留計數，名稱標示未知（不重跑、不冒險取明細）
        case["skip_names"] = None
    return case


def run_one(path, timeout):
    """回傳 (status, secs, note, case)：case 為案例層級資訊（known=False 表示未知）。

    unittest 檔走單次 wrapper 執行（同時取得案例數與 skipped 明細，不重跑）；
    其餘檔案直接執行，案例數未知（或僅能由摘要解析計數）。"""
    if path.endswith(".py") and _is_unittest_style(path):
        cmd = [sys.executable, "-c", _WRAPPER, path]
    else:
        cmd = command_for(path)
    if cmd is None:
        return "SKIP", 0.0, "未執行：找不到 node", _case_info(path, "", timeout)
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.monotonic() - t0, f"超過 {timeout} 秒", _case_info(path, "", timeout)
    elapsed = time.monotonic() - t0
    case = _case_info(path, r.stdout + r.stderr, timeout)
    if r.returncode == 0:
        note = ""
        if case["known"] and case["skipped"]:
            note = f"案例 {case['ran']} 含內部 SKIP {case['skipped']} 案（見下）"
        return "PASS", elapsed, note, case
    lines = (r.stdout + r.stderr).strip().splitlines()
    # 優先摘要第一個明確的失敗行（FAIL/Error/Traceback），找不到才取最後一行
    key = next((l for l in lines if l.startswith("FAIL") or "Error" in l or "Traceback" in l), None)
    note = (key or (lines[-1] if lines else ""))[:160]
    return "FAIL", elapsed, f"exit={r.returncode} {note}", case


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="只列出檔案（含分類）")
    ap.add_argument("--check", action="store_true", help="驗證分類清單與 qa-gate 白名單一致")
    ap.add_argument("--only", action="append", default=[], help="檔名關鍵字過濾，可重複")
    ap.add_argument("--timeout", type=int, default=300, help="單檔逾時秒數（預設 300）")
    ap.add_argument("--strict", action="store_true",
                    help="Node.js 缺失時 JS 測試 SKIP 視為 FAIL（CI=true 時自動開啟）")
    args = ap.parse_args()
    strict = args.strict or os.environ.get("CI") == "true"

    files = discover()
    if args.check:
        if not files:
            print("錯誤：探索不到任何測試檔（tests/ 缺失？）")
            return 1
        ok, lines = check_classification(files)
        for l in lines:
            print(l)
        print("分類清單驗證：" + ("通過" if ok else "失敗"))
        return 0 if ok else 1

    if args.only:
        files = [f for f in files if any(k in os.path.basename(f) for k in args.only)]
        if not files:
            print(f"錯誤：找不到符合關鍵字 {args.only} 的測試檔（拼字錯誤或檔案缺失）")
            return 1
    if not files:
        print("錯誤：探索不到任何測試檔（tests/ 缺失？）")
        return 1
    if args.list:
        for f in files:
            n = os.path.basename(f)
            cat = classify(n) or "未分類"
            note = TEST_NOTES.get(n, "")
            print(f"{os.path.relpath(f, ROOT):<45} [{cat}]" + (f"  — {note}" if note else ""))
        print(f"共 {len(files)} 個檔案")
        return 0

    node_missing = shutil.which("node") is None
    results = []
    for f in files:
        name = os.path.relpath(f, ROOT)
        status, secs, note, case = run_one(f, args.timeout)
        results.append((name, status, secs, note, case))
        print(f"{status:<8} {secs:6.1f}s  {name}" + (f"  — {note}" if note else ""), flush=True)

    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0, "TIMEOUT": 0}
    for _, s, _, _, _ in results:
        counts[s] = counts.get(s, 0) + 1
    print(f"\n檔案層級合計 {len(results)} 檔：檔案 PASS {counts['PASS']}  FAIL {counts['FAIL']}  "
          f"SKIP {counts['SKIP']}  TIMEOUT {counts['TIMEOUT']}")

    # 案例層級（與檔案層級分開）：unittest 摘要可解析者計案例數與內部 SKIP；
    # script-style / JS 無法可靠計數者標示「未知」，不假裝 0。
    known = [r for r in results if r[4]["known"]]
    unknown = [r[0] for r in results if not r[4]["known"]]
    case_ran = sum(r[4]["ran"] or 0 for r in known)
    case_skip = sum(r[4]["skipped"] or 0 for r in known)
    print(f"案例層級合計：已知 {len(known)} 檔共 {case_ran} 案、內部 SKIP {case_skip} 案；"
          f"未知案例數 {len(unknown)} 檔（非 unittest 摘要/JS）")
    for name, _, _, _, case in results:
        if case["known"] and case["skipped"]:
            print(f"  內部 SKIP {name}：{case['skipped']} 案")
            if case["skip_names"]:
                for item in case["skip_names"]:
                    print(f"    - {item}")
            else:
                print("    - 名稱未知（摘要已計數，probe 重跑未能取得明細）")
    if unknown:
        print(f"  案例數未知檔案：{', '.join(unknown)}")

    bad = [r for r in results if r[1] in ("FAIL", "TIMEOUT")]
    if counts["SKIP"] and node_missing:
        msg = f"{counts['SKIP']} 個 JS 測試未執行（找不到 node）"
        if strict:
            print(f"錯誤：{msg}，且 strict 模式（CI）不允許未執行的測試冒充通過")
            bad.append(("node", "SKIP", 0, msg))
        else:
            print(f"警告：{msg} — 標記 SKIP，不計 PASS（本機允許，CI 請用 --strict 或 CI=true）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""統一測試入口：自動探索 tests/test_*.py 與 tests/test_*.js，各檔以子程序同時執行。

用法：
  python3 tests/run_all.py                 # 全部執行
  python3 tests/run_all.py --list          # 只列出會執行的檔案
  python3 tests/run_all.py --only etf_nav  # 檔名包含關鍵字的才執行（可重複）
  python3 tests/run_all.py --timeout 300   # 單檔逾時秒數（預設 300）
  python3 tests/run_all.py --jobs 1        # 同時執行的檔案數（預設為 CPU 數，上限 4）
  python3 tests/run_all.py --strict        # Node.js 缺失視為 FAIL（CI=true 時自動開啟）

結束碼：全部通過為 0；任一檔案失敗、逾時、找不到測試檔，或 strict 時 JS 測試未執行，為 1。
本機無 Node.js 時 JS 檔標記 SKIP（未執行，不等同 PASS）。
unittest 檔另計案例數並列出內部 skipped 的名稱與原因；其他檔案標示未知，不假裝 0。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)


def discover():
    names = sorted(
        f for f in os.listdir(TESTS_DIR)
        if (f.startswith("test_") and (f.endswith(".py") or f.endswith(".js")))
    )
    return [os.path.join(TESTS_DIR, n) for n in names]


def command_for(path):
    if path.endswith(".py"):
        return [sys.executable, path]
    node = shutil.which("node")
    if node is None:
        return None
    return [node, path]


# unittest 檔以 wrapper 在同一次執行中攔截 unittest.main()，取得案例數與 skipped 明細。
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


def _case_info(output):
    cm = _CASEPROBE_RE.search(output)
    if not cm:
        return {"known": False, "ran": None, "skipped": None, "skip_names": None}
    prefix = "SKIPPED-CASE "
    return {"known": True, "ran": int(cm.group(1)), "skipped": int(cm.group(2)),
            "skip_names": [l[len(prefix):] for l in output.splitlines() if l.startswith(prefix)]}


def run_one(path, timeout):
    """回傳 (status, secs, note, case)：case 為案例層級資訊（known=False 表示未知）。

    unittest 檔走單次 wrapper 執行（同時取得案例數與 skipped 明細，不重跑）；
    其餘檔案直接執行，案例數未知。"""
    if path.endswith(".py") and _is_unittest_style(path):
        cmd = [sys.executable, "-c", _WRAPPER, path]
    else:
        cmd = command_for(path)
    if cmd is None:
        return "SKIP", 0.0, "未執行：找不到 node", _case_info("")
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.monotonic() - t0, f"超過 {timeout} 秒", _case_info("")
    elapsed = time.monotonic() - t0
    case = _case_info(r.stdout + r.stderr)
    if r.returncode == 0:
        note = ""
        if case["known"] and case["skipped"]:
            note = f"案例 {case['ran']} 含內部 SKIP {case['skipped']} 案（見下）"
        return "PASS", elapsed, note, case
    lines = (r.stdout + r.stderr).strip().splitlines()
    # 只優先選真正以 FAIL 開頭的測試結果；PASS 診斷內容可能含 Error 字樣，
    # 不得因此被誤選為失敗摘要。若沒有明確 FAIL，才找 traceback / exception。
    key = next((l for l in lines if re.match(r"^\s*FAIL(?:\s|$)", l)), None)
    if key is None:
        key = next((l for l in lines if "Traceback" in l or re.search(r"\b[A-Za-z]+Error:", l)), None)
    fails = [l.strip() for l in lines if re.match(r"^\s*FAIL(?:\s|$)", l)]
    if len(fails) > 1:  # 一次列出全部失敗項，避免修一項才看到下一項
        key = f"共 {len(fails)} 項失敗\n" + "\n".join(f[:300] for f in fails)
    # 子程序輸出在失敗時不可只留 160 字：保留最後 80 行供 CI 直接定位根因。
    tail = "\n".join(lines[-80:])
    note = (key or (lines[-1] if lines else ""))
    if tail:
        note = f"{note}\n--- 子程序輸出尾段（最多 80 行）---\n{tail}"
    return "FAIL", elapsed, f"exit={r.returncode} {note}", case


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="只列出檔案")
    ap.add_argument("--only", action="append", default=[], help="檔名關鍵字過濾，可重複")
    ap.add_argument("--timeout", type=int, default=300, help="單檔逾時秒數（預設 300）")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1), help="同時執行的檔案數")
    ap.add_argument("--strict", action="store_true",
                    help="Node.js 缺失時 JS 測試 SKIP 視為 FAIL（CI=true 時自動開啟）")
    args = ap.parse_args()
    strict = args.strict or os.environ.get("CI") == "true"

    files = discover()
    if args.only:
        files = [f for f in files if any(k in os.path.basename(f) for k in args.only)]
        if not files:
            print(f"錯誤：找不到符合關鍵字 {args.only} 的測試檔（拼字錯誤或檔案缺失）")
            return 1
    if not files:
        print("錯誤：探索不到任何測試檔（tests/ 缺失？）")
        return 1
    if args.list:
        print("\n".join(os.path.relpath(f, ROOT) for f in files))
        print(f"共 {len(files)} 個檔案")
        return 0

    node_missing = shutil.which("node") is None
    results = []
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        for f, (status, secs, note, case) in zip(files, pool.map(lambda p: run_one(p, args.timeout), files)):
            name = os.path.relpath(f, ROOT)
            results.append((name, status, secs, note, case))
            print(f"{status:<8} {secs:6.1f}s  {name}" + (f"  — {note}" if note else ""), flush=True)

    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0, "TIMEOUT": 0}
    for _, s, _, _, _ in results:
        counts[s] = counts.get(s, 0) + 1
    print(f"\n檔案層級合計 {len(results)} 檔：檔案 PASS {counts['PASS']}  FAIL {counts['FAIL']}  "
          f"SKIP {counts['SKIP']}  TIMEOUT {counts['TIMEOUT']}")

    # 案例層級（與檔案層級分開）：unittest 檔計案例數與內部 SKIP；
    # script-style / JS 無法可靠計數者標示「未知」，不假裝 0。
    known = [r for r in results if r[4]["known"]]
    unknown = [r[0] for r in results if not r[4]["known"]]
    case_ran = sum(r[4]["ran"] or 0 for r in known)
    case_skip = sum(r[4]["skipped"] or 0 for r in known)
    print(f"案例層級合計：已知 {len(known)} 檔共 {case_ran} 案、內部 SKIP {case_skip} 案；"
          f"未知案例數 {len(unknown)} 檔（非 unittest／JS）")
    for name, _, _, _, case in results:
        if case["known"] and case["skipped"]:
            print(f"  內部 SKIP {name}：{case['skipped']} 案")
            for item in case["skip_names"]:
                print(f"    - {item}")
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

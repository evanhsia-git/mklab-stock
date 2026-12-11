#!/usr/bin/env python3
"""統一測試入口：自動探索 tests/test_*.py 與 tests/test_*.js 並逐檔執行。

用法：
  python3 tests/run_all.py                 # 全部執行
  python3 tests/run_all.py --list          # 只列出會執行的檔案
  python3 tests/run_all.py --only etf_nav  # 檔名包含關鍵字的才執行（可重複）
  python3 tests/run_all.py --timeout 300   # 單檔逾時秒數（預設 300）

結束碼：全部通過為 0；任一檔案失敗（非零退出或逾時）為 1。
每個檔案以子程序執行，cwd 為 repo 根目錄，互不污染全域狀態。
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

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


def run_one(path, timeout):
    cmd = command_for(path)
    if cmd is None:
        return "SKIP", 0.0, "找不到 node"
    t0 = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.monotonic() - t0, f"超過 {timeout} 秒"
    elapsed = time.monotonic() - t0
    if r.returncode == 0:
        return "PASS", elapsed, ""
    lines = (r.stdout + r.stderr).strip().splitlines()
    # 優先摘要第一個明確的失敗行（FAIL/Error/Traceback），找不到才取最後一行
    key = next((l for l in lines if l.startswith("FAIL") or "Error" in l or "Traceback" in l), None)
    note = (key or (lines[-1] if lines else ""))[:160]
    return "FAIL", elapsed, f"exit={r.returncode} {note}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="只列出檔案")
    ap.add_argument("--only", action="append", default=[], help="檔名關鍵字過濾，可重複")
    ap.add_argument("--timeout", type=int, default=300, help="單檔逾時秒數")
    args = ap.parse_args()

    files = discover()
    if args.only:
        files = [f for f in files if any(k in os.path.basename(f) for k in args.only)]
    if args.list:
        for f in files:
            print(os.path.relpath(f, ROOT))
        print(f"共 {len(files)} 個檔案")
        return 0
    if not files:
        print("沒有符合的測試檔")
        return 1

    results = []
    for f in files:
        name = os.path.relpath(f, ROOT)
        status, secs, note = run_one(f, args.timeout)
        results.append((name, status, secs, note))
        print(f"{status:<8} {secs:6.1f}s  {name}" + (f"  — {note}" if note else ""), flush=True)

    counts = {}
    for _, s, _, _ in results:
        counts[s] = counts.get(s, 0) + 1
    summary = "  ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    print(f"\n合計 {len(results)} 檔：{summary}")
    bad = [r for r in results if r[1] not in ("PASS", "SKIP")]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

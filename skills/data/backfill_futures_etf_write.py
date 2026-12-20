#!/usr/bin/env python3
"""六檔 U 尾期貨 ETF 回補——正式寫入模組（由 backfill_futures_etf_history.py --write 呼叫）。

任務書規範：
  1. 前置：主工具已確認全部六檔具備寫入資格（fail-closed 在主工具完成）。
  2. 合併既有有效資料（以日期為 key；官方不覆蓋既有值——衝突已在 dry-run 階段擋下）。
  3. kline 6 欄（date,open,high,low,close,volume）——append_prices 依來源欄數映射，
     volume 自動帶入年度行情（TW_COLS 第 6 欄），成交量不丟失。
  4. prices/manifest 更新重用專案既有 append_prices.py（Schema 驗證＋manifest 自癒＋provenance 稽核），
     不自行重寫 manifest。
  5. 寫後驗證：kline vs prices vs manifest 逐項核對。
本模組不做 git 操作（分支/commit/push 由 agent 依任務書第七節處理）。
"""

import json
import os
import subprocess
import sys
import tempfile

# P1：MKLAB 子程序 Python 解析（GitHub-first，不硬編碼 VPS 路徑）
# 優先順序：
#   1. MKLAB_PYTHON 環境變數（VPS 可設為 /root/venvs/quant/bin/python3）
#   2. sys.executable（目前執行環境的 Python，GitHub Actions Runner 適用）
# 不將 VPS 絕對路徑寫為所有環境共用的唯一執行路徑。
MKLAB_PY = os.environ.get("MKLAB_PYTHON") or sys.executable


def _resolve_mklab_python() -> str:
    """回傳 MKLAB 子程序應使用的 Python 可執行檔路徑。

    優先使用 MKLAB_PYTHON 環境變數，否則回退到目前執行環境的
    sys.executable。不檢查、不依賴 VPS 特定路徑。
    """
    return MKLAB_PY


def _ensure_mklab_python() -> None:
    """環境健康檢查：確認目前選定的 MKLAB Python 可執行並載入必要套件。

    僅在 MKLAB_PYTHON 環境變數被明確設定時才進行套件檢查；
    否則回退到 sys.executable，依賴執行環境（CI Runner）已預先安裝依賴。
    缺少套件時明確報錯，不得自動 pip install。
    """
    # 只有當使用者透過 MKLAB_PYTHON 明確指定 Python 時，才進行套件健康檢查。
    # 未設定環境變數時，使用 sys.executable，信任執行環境已妥善準備。
    if "MKLAB_PYTHON" not in os.environ:
        return
    probe = subprocess.run(
        [MKLAB_PY, "-c", "import pandas, requests, yfinance; print('mklab python OK')"],
        capture_output=True, text=True, timeout=15,
    )
    if probe.returncode != 0:
        raise RuntimeError(
            f"MKLAB Python 缺少必要套件：{MKLAB_PY}\n"
            f"stderr: {probe.stderr.strip()}\n"
            f"請手動安裝依賴，不得自動 pip install。"
        )

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
DATA = os.path.join(ROOT, "data")
KLINE_FIELDS = ["date", "open", "high", "low", "close", "volume"]


def atomic_write_json(path, doc):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def merge_rows(existing_rows, new_by_date):
    """既有列（不動）＋官方新增列（排序合併）；同日衝突絕不發生（dry-run 已 fail-closed）。"""
    have = {r[0] for r in existing_rows}
    add = [[r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"]]
           for d, r in sorted(new_by_date.items()) if d not in have]
    merged = existing_rows + add
    merged.sort(key=lambda r: r[0])
    return merged, len(add)


def write_all(per_sym):
    """寫入六檔 kline → 跑 append_prices（prices＋manifest）→ 驗證。回 exit code。"""
    # P1：執行前先確認 MKLAB Python 環境健康，缺少套件時明確報錯，不自動 pip install
    _ensure_mklab_python()
    print("[write] 開始寫入六檔 kline（6 欄含成交量，atomic）")
    for sym, rep in sorted(per_sym.items()):
        path = os.path.join(DATA, "kline", f"{sym}.json")
        if os.path.exists(path):
            old = json.load(open(path, encoding="utf-8"))
            rows, added = merge_rows(old.get("rows", []),
                                     {r["date"]: r for r in rep["new_rows"]})
            asof = rows[-1][0]
            print(f"  {sym}: 既有 {len(old.get('rows', []))}＋新增 {added} → {len(rows)} 筆")
        else:
            new_by_date = {r["date"]: r for r in rep["new_rows"]}
            rows = [[r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"]]
                    for d, r in sorted(new_by_date.items())]
            asof = rows[-1][0] if rows else None
            print(f"  {sym}: 新檔 {len(rows)} 筆（asof={asof}）")
        if not rows:
            print(f"  ✗ {sym}: 無可寫入列（不應發生——dry-run 資格已擋空檔）", file=sys.stderr)
            return 4
        doc = {"sym": sym, "asof": asof, "fields": KLINE_FIELDS, "rows": rows}
        atomic_write_json(path, doc)

    print("[write] 跑 append_prices.py --market tw（年度行情＋manifest 更新＋provenance 稽核）")
    r = subprocess.run([MKLAB_PY, os.path.join(ROOT, "skills", "data", "append_prices.py"),
                        "--market", "tw"], capture_output=True, text=True)
    sys.stdout.write(r.stdout[-2000:] if r.stdout else "")
    if r.returncode not in (0,):
        sys.stderr.write(r.stderr[-2000:] if r.stderr else "")
        print(f"✗ append_prices exit={r.returncode}（partial=2/failed=3 皆視為未完成，需人工複查）", file=sys.stderr)
        return r.returncode or 5

    print("[write] 驗證：kline vs prices vs manifest")
    import glob
    manifest = json.load(open(os.path.join(DATA, "manifest.json"), encoding="utf-8"))
    problems = []
    for sym in sorted(per_sym):
        k = json.load(open(os.path.join(DATA, "kline", f"{sym}.json"), encoding="utf-8"))
        by_year = {}
        for row in k["rows"]:
            by_year.setdefault(row[0][:4], []).append(row)
        for year, rows in by_year.items():
            pr = json.load(open(os.path.join(DATA, "prices", "tw", f"{year}.json"), encoding="utf-8"))
            pmap = {r[0]: r for r in pr["stocks"].get(sym, [])}
            for row in rows:
                p = pmap.get(row[0])
                if p is None:
                    problems.append(f"{sym} {row[0]}：kline 有、prices 缺")
                elif [row[0], row[1], row[2], row[3], row[4]] != p[:5]:
                    problems.append(f"{sym} {row[0]}：kline {row[:5]} != prices {p[:5]}")
        for year in by_year:
            entry = (manifest.get("markets", {}).get("prices", {}).get("tw", {})
                     .get(f"{year}.json") or {})
            if not entry:
                problems.append(f"{sym}：manifest 無 {year} entry")
    if problems:
        print("✗ 驗證失敗：")
        for p in problems[:20]:
            print(f"  {p}")
        return 6
    print(f"[write] 驗證通過 ✓（六檔 kline/prices/manifest 一致；glob kline 檔數={len(glob.glob(os.path.join(DATA, 'kline', '*.json')))}）")
    print("[write] 完成。請依任務書執行既有 QA（tests/test_known_errors.py＋qa_gate.py）後走分支/PR 流程。")
    return 0

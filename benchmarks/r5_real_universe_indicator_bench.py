#!/usr/bin/env python3
"""R5: benchmark the R2 numeric core across the repository's real stock universe.
Read-only: loads committed history/K-line/company-action inputs and never writes
stocks.json or any production data. Non-numeric pipeline stages remain Python.
"""
from __future__ import annotations
import argparse, hashlib, json, statistics, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "data"))
sys.path.insert(0, str(ROOT / "benchmarks"))
import compute_indicators as ci
from rust_indicator_adapter import DEFAULT_LIBRARY, FIELDS, _load_native, python_core
from rust_indicator_native_first_adapter import NativeFirstIndicatorAdapter


def digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def prepare_real_universe():
    """Mirror compute_indicators.main() data selection and price adjustment, read-only."""
    started = time.perf_counter()
    series = ci.load_series()
    actions = ci.ca.load_actions(root=ci.ROOT)
    with Path(ci.STOCKS_PATH).open(encoding="utf-8") as handle:
        stocks_doc = json.load(handle)
    prepared = []
    for stock in stocks_doc.get("stocks", []):
        sym = str(stock.get("sym") or "").strip()
        rows = series.get(sym)
        krows = ci.load_kline_rows(sym)
        if len(krows) > len(rows or []):
            rows = krows
        if rows:
            rows, _applied = ci.ca.adjust_rows(sym, rows, actions)
        prepared.append((sym, rows or []))
    elapsed = time.perf_counter() - started
    if not prepared:
        raise RuntimeError("real stock universe is empty")
    if sum(bool(rows) for _sym, rows in prepared) < 3:
        raise RuntimeError("fewer than three symbols have usable OHLC history")
    return prepared, {
        "stock_records": len(prepared),
        "symbols_with_history": sum(bool(rows) for _sym, rows in prepared),
        "symbols_without_history": sum(not rows for _sym, rows in prepared),
        "total_ohlc_rows": sum(len(rows) for _sym, rows in prepared),
        "history_snapshot_files": len(list(Path(ci.HISTORY_DIR).glob("*.json"))),
        "kline_files": len(list((ROOT / "data" / "kline").glob("*.json"))),
        "preparation_seconds": elapsed,
    }


def python_batch(prepared):
    return [python_core(rows) for _sym, rows in prepared]


def rust_batch(prepared, adapter):
    output = []
    for sym, rows in prepared:
        values = adapter.compute(rows)
        if adapter.backend != "rust":
            raise RuntimeError(f"Rust unexpectedly fell back while processing {sym}: {adapter.fallback_reason}")
        output.append(values)
    return output


def measure(fn, warmups, rounds):
    for _ in range(warmups):
        fn()
    samples, result = [], None
    for _ in range(rounds):
        started = time.perf_counter()
        result = fn()
        samples.append(time.perf_counter() - started)
    return statistics.median(samples), result, samples


def verify_parity(prepared, python_values, rust_values):
    if len(python_values) != len(rust_values):
        raise RuntimeError("Python/Rust result count differs")
    for index, ((sym, _rows), expected, actual) in enumerate(zip(prepared, python_values, rust_values)):
        if set(expected) != set(FIELDS) or set(actual) != set(FIELDS):
            raise RuntimeError(f"{sym}: indicator field set mismatch")
        for field in FIELDS:
            if expected[field] != actual[field]:
                raise RuntimeError(f"parity mismatch at index={index}, symbol={sym}, field={field}: Python={expected[field]!r}, Rust={actual[field]!r}")
    return digest([{"sym": sym, **values} for (sym, _rows), values in zip(prepared, python_values)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", default=str(DEFAULT_LIBRARY))
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--output-dir", default="benchmark-results")
    args = parser.parse_args()
    if args.warmups < 0 or args.rounds < 3:
        parser.error("warmups must be >= 0 and rounds must be >= 3")

    prepared, inventory = prepare_real_universe()
    fixtures = [rows for _sym, rows in prepared if rows][:3]
    native = _load_native(Path(args.library))
    startup_started = time.perf_counter()
    adapter = NativeFirstIndicatorAdapter(native=native, validation_batches=fixtures)
    startup_validation = time.perf_counter() - startup_started
    if adapter.backend != "rust":
        raise RuntimeError(f"startup parity validation failed: {adapter.fallback_reason}")

    python_seconds, python_values, python_samples = measure(lambda: python_batch(prepared), args.warmups, args.rounds)
    rust_seconds, rust_values, rust_samples = measure(lambda: rust_batch(prepared, adapter), args.warmups, args.rounds)
    output_sha = verify_parity(prepared, python_values, rust_values)
    speedup = python_seconds / rust_seconds if rust_seconds else None
    python_total = inventory["preparation_seconds"] + python_seconds
    rust_total = inventory["preparation_seconds"] + startup_validation + rust_seconds
    stage_speedup = python_total / rust_total if rust_total else None

    report = {
        "benchmark": "R5 real-universe compute_indicators numeric core",
        "read_only": True,
        "production_code_or_data_modified": False,
        "scope": "All stocks.json symbols; mirrors history-vs-K-line selection and corporate-action adjustment from compute_indicators.main(). Times the 10 R2 numeric fields only; trading-period calculations, 52-week position, classification, metadata recomputation and JSON serialization/write remain Python and are not included.",
        "python_version": sys.version,
        "rust_backend": adapter.backend,
        "startup_validation_fixtures": len(fixtures),
        "startup_validation_seconds": startup_validation,
        "inventory": inventory,
        "warmups": args.warmups,
        "measured_rounds": args.rounds,
        "python_core_median_seconds": python_seconds,
        "rust_first_core_median_seconds": rust_seconds,
        "core_speedup": speedup,
        "python_core_samples_seconds": python_samples,
        "rust_core_samples_seconds": rust_samples,
        "estimated_stage_seconds_including_shared_prep": {
            "python": python_total, "rust_first": rust_total, "speedup": stage_speedup,
            "note": "Upper-bound estimate for shared prep + 10 numeric fields only; excludes remaining Python stages and JSON write."
        },
        "output_sha256": output_sha,
        "all_symbols_all_10_fields_exact_match": True
    }
    output_dir = ROOT / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "r5-real-universe-indicators.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    lines = [
        "# R5：真實全標的技術指標核心 benchmark", "",
        f"- 股票紀錄：{inventory['stock_records']}",
        f"- 有歷史序列：{inventory['symbols_with_history']}",
        f"- 無歷史序列：{inventory['symbols_without_history']}",
        f"- OHLC rows：{inventory['total_ohlc_rows']}",
        f"- 準備資料：{inventory['preparation_seconds']:.6f}s",
        f"- Rust 啟動 parity：{startup_validation:.6f}s（{len(fixtures)} 組 fixtures）", "",
        "| 指標 | Python | Rust-first |", "|---|---:|---:|",
        f"| 10 欄位全標的核心中位數 | {python_seconds:.6f}s | {rust_seconds:.6f}s |",
        f"| 共用資料準備＋核心＋Rust 啟動估算 | {python_total:.6f}s | {rust_total:.6f}s |",
        f"| 核心加速 | — | {speedup:.2f}x |",
        f"| 估算階段加速 | — | {stage_speedup:.2f}x |", "",
        "- 全標的 10 欄位逐欄完全相等：PASS",
        f"- Canonical SHA-256：{output_sha}",
        "- 本測試唯讀；不寫入 stocks.json，不修改正式資料或正式計算模組。",
        "- 範圍限制：只量測 10 個數值欄位；報酬期間、52 週位階、證券分類、meta 重算與 JSON 寫回仍由 Python 處理。",
        "- 此估算不是完整 daily-update 加速率，不可直接外推為整體每日流程效能。", ""
    ]
    (output_dir / "r5-real-universe-indicators.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

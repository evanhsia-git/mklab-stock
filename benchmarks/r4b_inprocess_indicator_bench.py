#!/usr/bin/env python3
"""R4-B: measure in-process Rust call and Python parity-guard costs."""
from __future__ import annotations
import argparse, hashlib, json, statistics, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from compute_indicators_bench import load_datasets
from rust_indicator_adapter import DEFAULT_LIBRARY, IndicatorAdapter, _load_native, python_core

def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

def run_mode(mode, batches, native, iterations, warmups, rounds):
    adapter = IndicatorAdapter(native=native)
    def calculate():
        result = []
        for rows in batches:
            if mode == "python":
                value = python_core(rows)
            elif mode == "native":
                value = native(rows)
            elif mode == "parity_guard":
                expected = python_core(rows)
                value = native(rows)
                if value != expected:
                    raise RuntimeError("native/Python parity mismatch")
            elif mode == "adapter":
                value = adapter.compute(rows)
                if adapter.backend != "rust":
                    raise RuntimeError("adapter unexpectedly fell back: " + str(adapter.fallback_reason))
            else:
                raise ValueError(mode)
            result.append(value)
        return result
    expected = calculate()
    output_hash = digest(expected)
    for _ in range(warmups):
        for _ in range(iterations):
            if digest(calculate()) != output_hash:
                raise RuntimeError(mode + " output changed during warmup")
    wall, cpu = [], []
    for _ in range(rounds):
        w0, c0 = time.perf_counter_ns(), time.process_time_ns()
        result = None
        for _ in range(iterations):
            result = calculate()
        wall.append((time.perf_counter_ns() - w0) / 1e9 / iterations)
        cpu.append((time.process_time_ns() - c0) / 1e9 / iterations)
        if digest(result) != output_hash:
            raise RuntimeError(mode + " output changed during measurement")
    return {"mode": mode, "batch_size": len(batches), "iterations_per_round": iterations,
            "warmup_rounds": warmups, "measured_rounds": rounds,
            "wall_seconds_per_batch": wall,
            "wall_median_seconds_per_batch": statistics.median(wall),
            "cpu_median_seconds_per_batch": statistics.median(cpu),
            "calls_per_second": len(batches) / statistics.median(wall),
            "output_sha256": output_hash}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", default=str(DEFAULT_LIBRARY))
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--output-dir", default="benchmark-results")
    args = parser.parse_args()
    if args.iterations < 1 or args.rounds < 1 or args.warmups < 0:
        parser.error("iterations/rounds >= 1 and warmups >= 0 are required")
    datasets, sources = load_datasets()
    native = _load_native(Path(args.library))
    rows = list(datasets.values())
    results = []
    for batch_size in (1, 3, 9):
        batches = [rows[i % len(rows)] for i in range(batch_size)]
        measured = [run_mode(mode, batches, native, args.iterations, args.warmups, args.rounds)
                    for mode in ("python", "native", "parity_guard", "adapter")]
        if len({item["output_sha256"] for item in measured}) != 1:
            raise RuntimeError("Python/native/guarded/adapter output hashes differ")
        results.extend(measured)
    out = ROOT / args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    report = {"benchmark": "R4-B in-process Rust indicator boundary", "library": Path(args.library).name,
              "datasets": sources,
              "methodology": {"batch_sizes": [1, 3, 9],
                              "modes": ["python", "native", "parity_guard", "adapter"],
                              "iterations": args.iterations, "warmups": args.warmups,
                              "rounds": args.rounds, "compile_time_included": False,
                              "production_code_or_data_modified": False},
              "results": results}
    (out / "r4b-inprocess-indicator-boundary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# R4-B：Rust 原生呼叫與 Python parity guard 成本", "",
             "同一程序內比較 Python-only、Rust-native-only、Python+Rust parity guard、完整 adapter。",
             "每批使用固定 K 線資料重複 1／3／9 次；所有模式輸出 SHA-256 必須一致。", "",
             "| 批次大小 | 模式 | 每批中位數（秒） | 吞吐量（次／秒） | SHA-256 |",
             "|---:|---|---:|---:|---|"]
    for item in results:
        lines.append("| %d | %s | %.8f | %.1f | %s |" %
                     (item["batch_size"], item["mode"], item["wall_median_seconds_per_batch"],
                      item["calls_per_second"], item["output_sha256"]))
    lines += ["", "native-only 是原生計算上限；parity_guard／adapter 反映每次計算 Python oracle 並核對的成本。",
              "本結果只供整合可行性評估，不啟用正式 Rust，也不改正式資料或工作流程。", ""]
    (out / "r4b-inprocess-indicator-boundary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))

if __name__ == "__main__":
    main()

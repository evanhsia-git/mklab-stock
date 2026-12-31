#!/usr/bin/env python3
"""Read-only, reproducible baseline for compute_periods using committed K-line data."""
from __future__ import annotations
import argparse, hashlib, json, os, platform, resource, statistics, sys, time, tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "data"))
import compute_periods as cp

DATASETS = ("006201", "00858", "00877")
LABELS = ("1D", "5D", "20D", "60D", "120D", "180D", "YTD", "1Y", "3Y", "5Y", "10Y")

def load_datasets():
    loaded, source = {}, {}
    for symbol in DATASETS:
        path = ROOT / "data" / "kline" / (symbol + ".json")
        raw = path.read_bytes()
        doc = json.loads(raw)
        rows = [tuple(row) for row in doc.get("rows", [])]
        if not rows:
            raise RuntimeError("empty K-line dataset: " + str(path))
        loaded[symbol] = rows
        source[symbol] = {"path": path.relative_to(ROOT).as_posix(),
                          "sha256": hashlib.sha256(raw).hexdigest(),
                          "rows": len(rows), "asof": doc.get("asof")}
    return loaded, source

def calculate_all(datasets):
    return {symbol: {label: cp.calculate_period_return(rows, label) for label in LABELS}
            for symbol, rows in datasets.items()}

def canonical_hash(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()

def benchmark(datasets, iterations, warmups, rounds):
    expected = calculate_all(datasets)
    output_hash = canonical_hash(expected)
    for _ in range(2):
        if canonical_hash(calculate_all(datasets)) != output_hash:
            raise RuntimeError("non-deterministic output detected")
    for _ in range(warmups):
        for _ in range(iterations):
            calculate_all(datasets)
    wall_samples, cpu_samples = [], []
    for _ in range(rounds):
        wall_start, cpu_start = time.perf_counter_ns(), time.process_time_ns()
        for _ in range(iterations):
            result = calculate_all(datasets)
        cpu_samples.append((time.process_time_ns() - cpu_start) / 1e9)
        wall_samples.append((time.perf_counter_ns() - wall_start) / 1e9)
        if canonical_hash(result) != output_hash:
            raise RuntimeError("output changed during timed benchmark")
    peak_rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    tracemalloc.start()
    calculate_all(datasets)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    count = iterations * len(datasets) * len(LABELS)
    median_wall = statistics.median(wall_samples)
    return {"iterations_per_round": iterations, "warmup_rounds": warmups,
            "measured_rounds": rounds, "calculations_per_round": count,
            "wall_seconds": wall_samples, "cpu_seconds": cpu_samples,
            "wall_median_seconds": median_wall, "wall_min_seconds": min(wall_samples),
            "wall_max_seconds": max(wall_samples),
            "cpu_median_seconds": statistics.median(cpu_samples),
            "calculations_per_second": count / median_wall,
            "tracemalloc_peak_bytes_one_calculation": peak_bytes,
            "peak_rss_bytes": peak_rss_bytes,
            "output_sha256": output_hash, "output": expected}

def write_report(result, source, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {"benchmark": "compute_periods.calculate_period_return",
              "runtime": {"python": sys.version, "implementation": platform.python_implementation(),
                          "platform": platform.platform(), "machine": platform.machine(),
                          "processor": platform.processor(), "cpu_count": os.cpu_count()},
              "datasets": source,
              "measurement": {k: v for k, v in result.items() if k != "output"},
              "output": result["output"]}
    (output_dir / "compute-periods-python.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Python baseline: compute_periods", "",
             "- Output SHA-256: " + result["output_sha256"],
             "- Median wall time / round: **%.6f s**" % result["wall_median_seconds"],
             "- Min / max wall time: %.6f / %.6f s" % (result["wall_min_seconds"], result["wall_max_seconds"]),
             "- Median CPU time / round: %.6f s" % result["cpu_median_seconds"],
             "- Throughput: %.1f period calculations/s" % result["calculations_per_second"],
             "- Peak process RSS: %d bytes" % result["peak_rss_bytes"],
             "- Tracemalloc peak (one full calculation): %d bytes" % result["tracemalloc_peak_bytes_one_calculation"],
             "- Workload: %d calculations per round; %d measured rounds after %d warmups" %
             (result["calculations_per_round"], result["measured_rounds"], result["warmup_rounds"]),
             "", "## Fixed source datasets", "",
             "| Symbol | Rows | As-of | Source SHA-256 |", "|---|---:|---|---|"]
    for symbol, item in source.items():
        lines.append("| %s | %d | %s | %s |" %
                     (symbol, item["rows"], item["asof"], item["sha256"]))
    lines += ["", "## Per-round timings", "", "| Round | Wall (s) | CPU (s) |", "|---:|---:|---:|"]
    for i, (wall, cpu) in enumerate(zip(result["wall_seconds"], result["cpu_seconds"]), 1):
        lines.append("| %d | %.6f | %.6f |" % (i, wall, cpu))
    lines += ["", "Baseline only; not a CI performance gate. Shared-runner noise affects timings. "
              "Compare Rust on the same runner class, commit data, and workload. Correctness is guarded "
              "by the deterministic output hash.", ""]
    md = "\n".join(lines)
    (output_dir / "compute-periods-python.md").write_text(md, encoding="utf-8")
    print(md)
    print("JSON report: " + str(output_dir / "compute-periods-python.json"))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=2)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--output-dir", default="benchmark-results")
    args = parser.parse_args()
    if min(args.iterations, args.rounds) < 1 or args.warmups < 0:
        parser.error("iterations/rounds must be >= 1 and warmups >= 0")
    datasets, source = load_datasets()
    print("Dataset rows:", {key: len(value) for key, value in datasets.items()})
    result = benchmark(datasets, args.iterations, args.warmups, args.rounds)
    write_report(result, source, ROOT / args.output_dir)

if __name__ == "__main__":
    main()

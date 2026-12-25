#!/usr/bin/env python3
"""Compare the Rust prototype with the committed Python baseline on identical inputs."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from compute_periods_bench import ROOT, canonical_hash, calculate_all, load_datasets

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", required=True)
    parser.add_argument("--output-dir", default="benchmark-results")
    args = parser.parse_args()
    out_dir = ROOT / args.output_dir
    py_report = json.loads((out_dir / "compute-periods-python.json").read_text(encoding="utf-8"))
    datasets, _ = load_datasets()
    expected = calculate_all(datasets)
    expected_hash = canonical_hash(expected)
    if expected_hash != py_report["measurement"]["output_sha256"]:
        raise SystemExit("Python baseline hash does not match current Python calculation")

    measurement = py_report["measurement"]
    with tempfile.TemporaryDirectory() as tmp:
        input_path = Path(tmp) / "kline-input.tsv"
        with input_path.open("w", encoding="utf-8", newline="") as handle:
            for symbol, rows in datasets.items():
                for row in rows:
                    close = "" if row[4] is None else str(float(row[4]))
                    handle.write("%s\t%s\t%s\n" % (symbol, row[0], close))
        command = [args.binary, "--input", str(input_path),
                   "--iterations", str(measurement["iterations_per_round"]),
                   "--warmups", str(measurement["warmup_rounds"]),
                   "--rounds", str(measurement["measured_rounds"])]
        completed = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)
    rust_report = json.loads(completed.stdout)
    rust_output = rust_report["output"]
    rust_hash = canonical_hash(rust_output)
    if rust_output != expected or rust_hash != expected_hash:
        raise SystemExit("Rust/Python correctness mismatch: python=%s rust=%s" % (expected_hash, rust_hash))

    py_seconds = measurement["wall_median_seconds"]
    rust_seconds = rust_report["measurement"]["wall_median_seconds"]
    speedup = py_seconds / rust_seconds if rust_seconds else None
    rust_measurement = rust_report["measurement"]
    result = {"python": measurement, "rust": rust_measurement,
              "output_sha256": expected_hash, "correctness": "PASS",
              "speedup_python_over_rust": speedup}
    (out_dir / "compute-periods-python-rust-comparison.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Python vs Rust: compute_periods",
        "",
        "- Correctness: PASS; all output values and canonical SHA-256 match.",
        "- Output SHA-256: " + expected_hash,
        "",
        "| Metric | Python 3.11 | Rust release |",
        "|---|---:|---:|",
        "| Median wall time / round | %.6f s | %.6f s |" % (py_seconds, rust_seconds),
        "| Min / max wall time | %.6f / %.6f s | %.6f / %.6f s |" %
        (measurement["wall_min_seconds"], measurement["wall_max_seconds"],
         rust_measurement["wall_min_seconds"], rust_measurement["wall_max_seconds"]),
        "| Throughput | %.1f calcs/s | %.1f calcs/s |" %
        (measurement["calculations_per_second"], rust_measurement["calculations_per_second"]),
        "| Peak process memory | %s bytes | %s bytes |" %
        (measurement.get("peak_rss_bytes", "not recorded"), rust_measurement.get("peak_rss_bytes", "not available")),
        "",
        "- Rust speedup: %.2fx" % speedup,
        "- Python memory additionally reports tracemalloc peak: %s bytes (language allocator only)." %
        measurement.get("tracemalloc_peak_bytes_one_calculation", "not recorded"),
        "- Compile time is measured separately by the workflow and excluded from Rust execution time.",
        "- Same committed inputs, labels, repetition counts, and GitHub-hosted runner class.",
        "",
    ]
    md = "\n".join(lines)
    (out_dir / "compute-periods-python-rust-comparison.md").write_text(md, encoding="utf-8")
    print(md)

if __name__ == "__main__":
    main()

# MKLAB-STOCK performance benchmarks

## R0-B: Python baseline

Run from the repository root:

    python benchmarks/compute_periods_bench.py

The runner reads three committed K-line files only: 006201, 00858, and 00877. It calls
compute_periods.calculate_period_return(rows, label) for every supported period label.
It does not access the network, change source data, or invoke production update workflows.
Reports are written to benchmark-results/.

The default run uses 3 warm-up rounds and 10 measured rounds, each containing 20 repetitions
of the fixed workload. Wall-clock and process CPU time are reported separately. Peak Python
allocation is measured in a separate traced pass so tracing overhead does not contaminate timing.

The JSON report records exact source-file SHA-256 values, runtime/platform metadata, per-round
timings, outputs, and a canonical output SHA-256. A changed or nondeterministic output fails.

## Fair Rust comparison

The Rust implementation must consume the same row arrays and labels, preserve the existing
compute_periods.py semantics (date parsing, last-record-wins deduplication, invalid close
filtering, chronological sort, insufficient-history nulls, and two-decimal percentage rounding),
and emit the same canonical output values/hash.

Run Python and Rust on the same GitHub-hosted runner class and commit. Do not compare timings
from different hardware classes or include Rust compilation in execution time. Record compile
time separately. Shared-runner timing is observational; no hard performance threshold is enforced.

This benchmark is outside tests/run_all.py and all production update workflows.

## R1: isolated Rust prototype

The experimental, dependency-free Rust implementation is under
benchmarks/rust/compute-periods/. It reads the same rows from a temporary TSV emitted by
the Python comparison driver; source K-line JSON remains read-only. Rust is built in release
mode, and compilation time is recorded separately. The comparison driver verifies every output
value and the canonical output SHA-256 before reporting speedup and peak process RSS.

This prototype is benchmark-only. It is not imported by production Python, not installed by
daily workflows, and does not change the production compute_periods implementation.

## R3: ETF holdings diff

Run the read-only Python baseline and Rust Release comparison:

    python benchmarks/etf_holdings_diff_bench.py --binary benchmarks/rust/compute-periods/target/release/etf-holdings-diff-bench --iterations 3 --warmups 2 --rounds 7

The benchmark selects the latest two committed snapshots for each ETF with at least two dates
across the committed monthly TSV history. It preserves the production module's
compute_scale(), valid_scale(), thresholds, missing-share fallback, true median, and event
classification semantics. The Python benchmark emits a temporary TSV; Rust consumes the same
rows. Every output field and canonical SHA-256 must match before performance is reported.

The Rust prototype is benchmark-only. The first measured result showed only 1.13x core speedup
and materially higher process-boundary cost; this is not sufficient evidence to replace the
production Python implementation. No production data or workflow is modified.

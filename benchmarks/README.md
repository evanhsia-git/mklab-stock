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

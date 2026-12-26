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


## R4-A: optional in-process indicator adapter (prototype only)

The experimental \`benchmarks/rust_indicator_adapter.py\` loads a Rust \`cdylib\` through Python
\`ctypes\`. It tests an in-process call boundary rather than spawning a Rust process for every
calculation. The adapter compares all ten numeric outputs against the existing Python functions
and returns the Python result if the library is absent, raises an error, or produces any mismatch.

The Rust library implements only SMA, RSI, MACD, and KD. Data loading, outlier cleanup,
corporate-action adjustment, calendar/trading-day returns, 52-week window/date semantics,
security classification, JSON writing, and all production interfaces remain Python-owned.
This adapter is deliberately outside \`skills/data/compute_indicators.py\` and is not imported
by daily-update, QA Gate, Pages, or any production module.

Build and test from the repository root:

    cargo build --release --locked --manifest-path benchmarks/rust/compute-periods/Cargo.toml --lib
    python -m unittest discover -s tests -p 'test_rust_indicator_adapter.py' -v

The test suite covers compiled-library parity on the three fixed K-line datasets, missing-library
fallback, runtime failure fallback, and output-mismatch fallback. This is an integration-feasibility
prototype, not authorization to switch production execution to Rust.


## R4-B: in-process call-boundary measurement

After building the optional Rust cdylib, run:

    python benchmarks/r4b_inprocess_indicator_bench.py --iterations 20 --warmups 2 --rounds 7

The benchmark compares Python-only, Rust-native-only, Python-plus-Rust parity guard, and the complete R4-A adapter in the same process. It repeats fixed K-line workloads in batches of 1, 3, and 9 and requires identical output hashes for every mode. Native-only is an upper-bound measurement; parity-guard and adapter modes include both implementations and the exact comparison cost. This remains benchmark-only and does not enable Rust in production.


## R4-C: native-first adapter with one-time parity validation

This benchmark-only experiment validates the compiled Rust library against all three fixed K-line regression fixtures once at adapter initialization. Subsequent calls use Rust directly; a native runtime error disables Rust and falls back to Python. It measures startup validation separately from steady-state execution:

    python -m unittest discover -s tests -p 'test_rust_indicator_native_first.py' -v
    python benchmarks/r4c_native_first_indicator_bench.py --iterations 20 --warmups 2 --rounds 7

Unlike R4-A, it does not recompute Python output on every call. It therefore does not provide per-input parity checking after startup; it is strictly an integration-feasibility prototype and is not imported by production code.


## R5：真實全標的技術指標核心評估

- `benchmarks/r5_real_universe_indicator_bench.py` 以唯讀方式載入 Repository 的 `data/history/`、`data/kline/`、`data/stocks.json` 及公司行為登記。
- 股票序列選擇與公司行為調整沿用 `compute_indicators.main()` 的既有規則；不呼叫正式 `main()`，不寫入 `stocks.json`。
- 對全體 `stocks.json` 標的比較 R2 的 10 個數值欄位（MA、RSI、MACD、KD），先執行啟動 parity，再逐標的逐欄位嚴格比較。
- 分別量測資料準備、Python 核心、Rust-first 核心及 Rust 啟動驗證；報告「共用資料準備＋核心」估算。
- 交易期間報酬、YTD、52 週位階、證券分類、meta 重算與 JSON 寫回仍不在 Rust 範圍。估算不得宣稱為完整 daily-update 加速率。
- Rust 缺失、啟動驗證失敗、執行 fallback 或任何欄位不一致均使 benchmark 失敗，不會靜默把 Python fallback 當作 Rust 成績。
- 輸出寫至 `benchmark-results/` artifact；不修改正式資料、正式 Python、QA Gate、Pages 或日常 workflow。

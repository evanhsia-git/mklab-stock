#!/usr/bin/env python3
"""R6: read-only end-to-end shadow benchmark for compute_indicators.

Runs the production Python stages in memory and compares them with the same
pipeline using the optional Rust native-first adapter for only 10 numeric fields.
Never calls ci.main() and never writes stocks.json or production data.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "data"))
sys.path.insert(0, str(ROOT / "benchmarks"))
import compute_indicators as ci
from rust_indicator_adapter import FIELDS, python_core
from rust_indicator_native_first_adapter import NativeFirstIndicatorAdapter


def canonical_bytes(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sha256(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def run_shadow_pipeline(backend, adapter=None):
    """Mirror ci.main() semantics; serialize in memory rather than writing file."""
    stages = {}
    started = time.perf_counter()

    t = time.perf_counter()
    series = ci.load_series()
    actions = ci.ca.load_actions(root=ci.ROOT)
    with Path(ci.STOCKS_PATH).open(encoding="utf-8") as handle:
        stocks_doc = json.load(handle)
    stages["load_history_actions_stocks_seconds"] = time.perf_counter() - t

    stocks = stocks_doc.get("stocks", [])
    updated = 0
    t = time.perf_counter()
    for row in stocks:
        sym = row.get("sym")
        rows = series.get(sym)
        krows = ci.load_kline_rows(sym)
        if len(krows) > len(rows or []):
            rows = krows
        if rows:
            rows, applied = ci.ca.adjust_rows(sym, rows, actions)
            a0 = next((a for a in applied if a.get("adjusted_rows")), None)
            if a0:
                row["adj"] = {"r": a0["ratio"], "d": a0["event_date"]}
            else:
                row.pop("adj", None)

        if not rows:
            for key in FIELDS:
                row[key] = None
            for key in ci.CHG_PERIODS:
                row[key] = None
            for key in ci.CHG_TD_PERIODS:
                row[key] = None
            row["ytd"] = None
            row.update({"pos52w_level": None})
            continue

        closes = [r[4] for r in rows]
        highs = [r[2] for r in rows]
        lows = [r[3] for r in rows]

        for key, days in ci.CHG_PERIODS.items():
            row[key] = ci.calc_chg(rows, days)
        for key, periods in ci.CHG_TD_PERIODS.items():
            row[key] = ci.calc_chg_td(rows, periods)
        row["ytd"] = ci.calc_ytd(rows)
        row.update(ci.calc_pos52(rows))

        if backend == "python":
            dif, dea, hist = ci.calc_macd(closes)
            k, d = ci.calc_kd(highs, lows, closes, 9) if len(closes) >= ci.MIN_FOR_KD else (None, None)
            values = {
                "ma5": ci.sma(closes, 5),
                "ma10": ci.sma(closes, 10),
                "ma20": ci.sma(closes, 20),
                "ma30": ci.sma(closes, 30),
                "rsi14": ci.calc_rsi(closes, 14) if len(closes) >= ci.MIN_FOR_RSI else None,
                "macd_dif": dif, "macd_dea": dea, "macd_hist": hist,
                "kd_k": k, "kd_d": d,
            }
        elif backend == "rust":
            if adapter is None:
                raise RuntimeError("Rust adapter was not supplied")
            values = adapter.compute(rows)
            if adapter.backend != "rust":
                raise RuntimeError(
                    f"Rust fallback at {sym}: {adapter.fallback_reason}"
                )
        else:
            raise ValueError(f"unknown backend: {backend}")

        for key in FIELDS:
            row[key] = values[key]
        updated += 1
    stages["per_symbol_periods_and_numeric_fields_seconds"] = time.perf_counter() - t

    t = time.perf_counter()
    etf_official = set()
    try:
        with open(Path(ci.ROOT) / "data" / "etf-meta.json", encoding="utf-8") as handle:
            etf_official = {e["sym"] for e in json.load(handle).get("etfs", [])}
        supplement = Path(ci.ROOT) / "data" / "etf-supplement.json"
        if supplement.exists():
            with supplement.open(encoding="utf-8") as handle:
                etf_official |= {e["sym"] for e in json.load(handle).get("etfs", [])}
    except (OSError, json.JSONDecodeError):
        pass

    for row in stocks_doc.get("stocks", []):
        sym = str(row.get("sym", "")).strip().upper()
        row["security_type"] = ci.scope_rules.classify_security(sym, etf_official)
        row.pop("is_etf", None)

    before = len(stocks_doc.get("stocks", []))
    stocks_doc["stocks"] = [
        row for row in stocks_doc.get("stocks", [])
        if row.get("security_type") != "other"
    ]

    current = stocks_doc.get("stocks", [])
    meta = stocks_doc.setdefault("meta", {})
    sources, price_asof = {}, {}
    for row in current:
        sources[row.get("source")] = sources.get(row.get("source"), 0) + 1
        price_asof[row.get("price_asof")] = price_asof.get(row.get("price_asof"), 0) + 1
    meta["count"] = len(current)
    meta["sources"] = sources
    meta["price_asof_counts"] = price_asof

    required = ("sym", "name", "price", "open", "high", "low", "volume")
    stocks_doc["stocks"] = [
        {key: value for key, value in row.items()
         if value is not None or key in required}
        for row in stocks_doc.get("stocks", [])
    ]
    stages["classification_meta_and_null_compaction_seconds"] = time.perf_counter() - t

    t = time.perf_counter()
    payload = canonical_bytes(stocks_doc)
    stages["json_serialization_seconds"] = time.perf_counter() - t
    stages["end_to_end_seconds"] = time.perf_counter() - started
    stages["stock_records_before_filter"] = before
    stages["stock_records_after_filter"] = len(stocks_doc["stocks"])
    stages["symbols_with_numeric_rows"] = updated
    stages["serialized_bytes"] = len(payload)
    return hashlib.sha256(payload).hexdigest(), stages


def median_stage(samples, key):
    return statistics.median(sample[key] for sample in samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output-dir", default="benchmark-results")
    parser.add_argument("--library", default=None)
    args = parser.parse_args()
    if args.warmups < 0 or args.rounds < 3:
        parser.error("warmups must be >= 0 and rounds must be >= 3")

    # Build startup fixtures from the same committed K-line test datasets.
    from compute_indicators_bench import load_datasets
    datasets, _metadata = load_datasets()
    fixtures = list(datasets.values())
    startup_started = time.perf_counter()
    adapter = NativeFirstIndicatorAdapter(
        library_path=Path(args.library) if args.library else None,
        validation_batches=fixtures,
    )
    startup_seconds = time.perf_counter() - startup_started
    if adapter.backend != "rust":
        raise RuntimeError(f"Rust startup validation failed: {adapter.fallback_reason}")

    for _ in range(args.warmups):
        py_hash, _ = run_shadow_pipeline("python")
        rust_hash, _ = run_shadow_pipeline("rust", adapter)
        if py_hash != rust_hash:
            raise RuntimeError("full-document parity failed during warmup")

    python_samples, rust_samples = [], []
    python_hashes, rust_hashes = [], []
    for _ in range(args.rounds):
        py_hash, py_stages = run_shadow_pipeline("python")
        rust_hash, rust_stages = run_shadow_pipeline("rust", adapter)
        if py_hash != rust_hash:
            raise RuntimeError(
                f"full-document parity mismatch: Python={py_hash}, Rust={rust_hash}"
            )
        python_hashes.append(py_hash)
        rust_hashes.append(rust_hash)
        python_samples.append(py_stages)
        rust_samples.append(rust_stages)

    stage_keys = (
        "load_history_actions_stocks_seconds",
        "per_symbol_periods_and_numeric_fields_seconds",
        "classification_meta_and_null_compaction_seconds",
        "json_serialization_seconds",
        "end_to_end_seconds",
    )
    python_medians = {key: median_stage(python_samples, key) for key in stage_keys}
    rust_medians = {key: median_stage(rust_samples, key) for key in stage_keys}
    python_end = python_medians["end_to_end_seconds"]
    rust_end = rust_medians["end_to_end_seconds"]
    rust_cold_estimate = rust_end + startup_seconds
    speedup = python_end / rust_cold_estimate if rust_cold_estimate else None

    # Explicitly verify all 10 numeric outputs against the Python oracle for the
    # current committed universe; this is correctness verification, not timed work.
    series = ci.load_series()
    actions = ci.ca.load_actions(root=ci.ROOT)
    with Path(ci.STOCKS_PATH).open(encoding="utf-8") as handle:
        stocks_doc = json.load(handle)
    numeric_checks = 0
    for stock in stocks_doc.get("stocks", []):
        sym = stock.get("sym")
        rows = series.get(sym)
        krows = ci.load_kline_rows(sym)
        if len(krows) > len(rows or []):
            rows = krows
        if not rows:
            continue
        rows, _ = ci.ca.adjust_rows(sym, rows, actions)
        expected = python_core(rows)
        actual = adapter.compute(rows)
        if adapter.backend != "rust":
            raise RuntimeError(f"Rust fallback during all-symbol verification at {sym}")
        for field in FIELDS:
            if expected[field] != actual[field]:
                raise RuntimeError(
                    f"all-symbol numeric parity mismatch {sym}.{field}: "
                    f"Python={expected[field]!r}, Rust={actual[field]!r}"
                )
            numeric_checks += 1

    report = {
        "benchmark": "R6 full compute_indicators shadow pipeline",
        "read_only": True,
        "production_code_or_data_modified": False,
        "scope": "Mirrors ci.main() in memory through JSON serialization. Rust replaces only the 10 MA/RSI/MACD/KD fields; all other stages remain production Python. No stocks.json write.",
        "python_version": sys.version,
        "warmups": args.warmups,
        "measured_rounds": args.rounds,
        "startup_validation_seconds": startup_seconds,
        "startup_fixture_count": len(fixtures),
        "python_stage_medians_seconds": python_medians,
        "rust_stage_medians_seconds": rust_medians,
        "rust_cold_end_to_end_estimate_seconds": rust_cold_estimate,
        "full_pipeline_speedup_including_rust_startup": speedup,
        "full_document_hash": python_hashes[-1],
        "all_round_hashes_identical": len(set(python_hashes + rust_hashes)) == 1,
        "all_symbol_numeric_field_checks": numeric_checks,
        "all_symbol_numeric_parity": True,
        "output_records_before_filter": python_samples[-1]["stock_records_before_filter"],
        "output_records_after_filter": python_samples[-1]["stock_records_after_filter"],
        "serialized_bytes": python_samples[-1]["serialized_bytes"],
        "production_write_performed": False,
    }
    output_dir = ROOT / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "r6-full-pipeline.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# R6：compute_indicators 全流程唯讀 shadow benchmark", "",
        f"- Python full pipeline 中位數：{python_end:.6f}s",
        f"- Rust-first full pipeline 中位數：{rust_end:.6f}s",
        f"- Rust startup parity：{startup_seconds:.6f}s（{len(fixtures)} 組）",
        f"- Rust 冷啟動完整流程估算：{rust_cold_estimate:.6f}s",
        f"- 完整流程含 Rust 啟動加速比：{speedup:.3f}x",
        f"- 完整輸出 SHA-256：{python_hashes[-1]}",
        f"- 全部輪次完整輸出一致：{'PASS' if len(set(python_hashes + rust_hashes)) == 1 else 'FAIL'}",
        f"- 全標的數值欄位驗證：{numeric_checks} 個欄位 PASS",
        "- 只在記憶體中序列化；未寫入 stocks.json 或其他正式資料。",
        "",
        "| 階段 | Python 中位數 | Rust-first 中位數 |",
        "|---|---:|---:|",
    ]
    for key in stage_keys:
        lines.append(
            f"| {key} | {python_medians[key]:.6f}s | {rust_medians[key]:.6f}s |"
        )
    lines.append("")
    (output_dir / "r6-full-pipeline.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

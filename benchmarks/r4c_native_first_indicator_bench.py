#!/usr/bin/env python3
"""R4-C: benchmark one-time parity validation plus native-first steady-state calls."""
from __future__ import annotations
import argparse, hashlib, json, statistics, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from compute_indicators_bench import load_datasets
from rust_indicator_adapter import DEFAULT_LIBRARY, _load_native, python_core
from rust_indicator_native_first_adapter import NativeFirstIndicatorAdapter

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()

def measure(fn, iterations, warmups, rounds):
    expected = digest(fn())
    for _ in range(warmups):
        for _ in range(iterations):
            if digest(fn()) != expected:
                raise RuntimeError("output changed during warmup")
    times=[]
    for _ in range(rounds):
        start=time.perf_counter_ns()
        result=None
        for _ in range(iterations):
            result=fn()
        times.append((time.perf_counter_ns()-start)/1e9/iterations)
        if digest(result) != expected:
            raise RuntimeError("output changed during measurement")
    return statistics.median(times), expected

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--library",default=str(DEFAULT_LIBRARY))
    p.add_argument("--iterations",type=int,default=20)
    p.add_argument("--warmups",type=int,default=2)
    p.add_argument("--rounds",type=int,default=7)
    p.add_argument("--output-dir",default="benchmark-results")
    a=p.parse_args()
    if a.iterations<1 or a.rounds<1 or a.warmups<0:
        p.error("iterations/rounds >= 1 and warmups >= 0 required")
    datasets,sources=load_datasets()
    rows=list(datasets.values())
    native=_load_native(Path(a.library))
    output=[]
    for size in (1,3,9):
        batch=[rows[i%len(rows)] for i in range(size)]
        py=lambda: [python_core(x) for x in batch]
        start=time.perf_counter_ns()
        adapter=NativeFirstIndicatorAdapter(native=native,validation_batches=rows)
        validation=(time.perf_counter_ns()-start)/1e9
        if adapter.backend!="rust":
            raise RuntimeError("native-first startup validation failed: "+str(adapter.fallback_reason))
        rust=lambda: [native(x) for x in batch]
        native_first=lambda: [adapter.compute(x) for x in batch]
        py_s,py_hash=measure(py,a.iterations,a.warmups,a.rounds)
        rust_s,rust_hash=measure(rust,a.iterations,a.warmups,a.rounds)
        nf_s,nf_hash=measure(native_first,a.iterations,a.warmups,a.rounds)
        if len({py_hash,rust_hash,nf_hash})!=1:
            raise RuntimeError("Python/native/native-first hashes differ")
        output.append({"batch_size":size,"startup_validation_seconds":validation,
                       "python_seconds_per_batch":py_s,"rust_native_seconds_per_batch":rust_s,
                       "native_first_seconds_per_batch":nf_s,
                       "steady_state_speedup_vs_python":py_s/nf_s,
                       "output_sha256":py_hash})
    report={"benchmark":"R4-C native-first adapter with startup parity validation",
            "datasets":sources,"iterations":a.iterations,"warmups":a.warmups,
            "rounds":a.rounds,"validation_fixtures":len(rows),
            "production_code_or_data_modified":False,"results":output}
    out=ROOT/a.output_dir
    out.mkdir(parents=True,exist_ok=True)
    (out/"r4c-native-first-indicator.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    lines=["# R4-C：一次性 parity 驗證＋Rust-first steady-state","",
           "| 批次 | 啟動驗證（秒） | Python（秒） | Rust native（秒） | Rust-first（秒） | 相對 Python 加速 |",
           "|---:|---:|---:|---:|---:|---:|"]
    for x in output:
        lines.append("| %d | %.8f | %.8f | %.8f | %.8f | %.2fx |" %
          (x["batch_size"],x["startup_validation_seconds"],x["python_seconds_per_batch"],
           x["rust_native_seconds_per_batch"],x["native_first_seconds_per_batch"],
           x["steady_state_speedup_vs_python"]))
    lines += ["","每個 adapter instance 啟動時會對三組固定回歸資料做一次 parity 驗證；之後每批只呼叫 Rust。",
              "Rust 執行例外時停用 native 並回退 Python。此原型不逐筆檢查數值結果，僅供評估，不接入正式流程。",""]
    (out/"r4c-native-first-indicator.md").write_text("\n".join(lines),encoding="utf-8")
    print("\n".join(lines))
if __name__=="__main__":
    main()

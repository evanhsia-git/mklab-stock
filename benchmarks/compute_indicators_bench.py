#!/usr/bin/env python3
"""Read-only benchmark for the pure numerical core of compute_indicators.py."""
from __future__ import annotations
import argparse, hashlib, json, os, platform, resource, statistics, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"skills"/"data"))
import compute_indicators as ci
DATASETS=("006201","00858","00877")
def load_datasets():
    loaded,source={},{}
    for symbol in DATASETS:
        path=ROOT/"data"/"kline"/(symbol+".json")
        raw=path.read_bytes(); doc=json.loads(raw)
        rows=[(str(row[0]).replace("-","").replace("/",""), *row[1:]) for row in doc.get("rows",[])]
        if not rows: raise RuntimeError("empty K-line dataset: "+str(path))
        loaded[symbol]=rows
        source[symbol]={"path":path.relative_to(ROOT).as_posix(),"sha256":hashlib.sha256(raw).hexdigest(),"rows":len(rows),"asof":doc.get("asof")}
    return loaded,source
def calculate_one(rows):
    closes=[r[4] for r in rows]; highs=[r[2] for r in rows]; lows=[r[3] for r in rows]
    dif,dea,hist=ci.calc_macd(closes); kd_k,kd_d=ci.calc_kd(highs,lows,closes,9)
    out={"ma5":ci.sma(closes,5),"ma10":ci.sma(closes,10),"ma20":ci.sma(closes,20),"ma30":ci.sma(closes,30),
         "rsi14":ci.calc_rsi(closes,14),"macd_dif":dif,"macd_dea":dea,"macd_hist":hist,"kd_k":kd_k,"kd_d":kd_d}
    out.update(ci.calc_pos52(rows)); return out
def calculate_all(datasets): return {s:calculate_one(r) for s,r in datasets.items()}
def canonical_hash(value):
    raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
def benchmark(datasets,iterations,warmups,rounds):
    expected=calculate_all(datasets); digest=canonical_hash(expected)
    for _ in range(2):
        if canonical_hash(calculate_all(datasets))!=digest: raise RuntimeError("non-deterministic output")
    for _ in range(warmups):
        for _ in range(iterations): calculate_all(datasets)
    walls=[]; cpus=[]
    for _ in range(rounds):
        w,c=time.perf_counter_ns(),time.process_time_ns()
        for _ in range(iterations): result=calculate_all(datasets)
        cpus.append((time.process_time_ns()-c)/1e9); walls.append((time.perf_counter_ns()-w)/1e9)
        if canonical_hash(result)!=digest: raise RuntimeError("output changed during timing")
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
    count=iterations*len(datasets); median=statistics.median(walls)
    return {"iterations_per_round":iterations,"warmup_rounds":warmups,"measured_rounds":rounds,
            "symbol_calculations_per_round":count,"wall_seconds":walls,"cpu_seconds":cpus,
            "wall_median_seconds":median,"wall_min_seconds":min(walls),"wall_max_seconds":max(walls),
            "cpu_median_seconds":statistics.median(cpus),"calculations_per_second":count/median,
            "peak_rss_bytes":rss,"output_sha256":digest,"output":expected}
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--iterations",type=int,default=5)
    p.add_argument("--warmups",type=int,default=2); p.add_argument("--rounds",type=int,default=7)
    p.add_argument("--output-dir",default="benchmark-results"); a=p.parse_args()
    if min(a.iterations,a.rounds)<1 or a.warmups<0: p.error("iterations/rounds >=1; warmups >=0")
    datasets,source=load_datasets(); result=benchmark(datasets,a.iterations,a.warmups,a.rounds)
    out=ROOT/a.output_dir; out.mkdir(parents=True,exist_ok=True)
    report={"benchmark":"compute_indicators.pure_numeric_core",
      "runtime":{"python":sys.version,"implementation":platform.python_implementation(),"platform":platform.platform(),
                 "machine":platform.machine(),"processor":platform.processor(),"cpu_count":os.cpu_count()},
      "datasets":source,"measurement":{k:v for k,v in result.items() if k!="output"},"output":result["output"]}
    (out/"compute-indicators-python.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    lines=["# Python 基準：compute_indicators 純數值核心","","- 輸出 SHA-256："+result["output_sha256"],
      "- 每輪中位數：%.6f 秒"%result["wall_median_seconds"],
      "- 最快／最慢：%.6f／%.6f 秒"%(result["wall_min_seconds"],result["wall_max_seconds"]),
      "- CPU 中位數：%.6f 秒"%result["cpu_median_seconds"],
      "- 吞吐量：%.1f 標的計算／秒"%result["calculations_per_second"],
      "- Process RSS 峰值：%d bytes"%result["peak_rss_bytes"],
      "- 工作負載：每輪 %d 次標的計算；測量 %d 輪，預熱 %d 輪"%(result["symbol_calculations_per_round"],result["measured_rounds"],result["warmup_rounds"]),
      "","| 代號 | K 線筆數 | As-of | SHA-256 |","|---|---:|---|---|"]
    for s,v in source.items(): lines.append("| %s | %d | %s | %s |"%(s,v["rows"],v["asof"],v["sha256"]))
    lines += ["","僅涵蓋 SMA／RSI／MACD／KD／52 週位階；不含 HTTP、公司行為調整、資料讀取及 JSON 寫回。時間不作 CI 硬性門檻。",""]
    md="\n".join(lines); (out/"compute-indicators-python.md").write_text(md,encoding="utf-8"); print(md)
if __name__=="__main__": main()

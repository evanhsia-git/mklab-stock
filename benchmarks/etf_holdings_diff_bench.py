#!/usr/bin/env python3
"""Read-only Python/Rust benchmark for ETF holdings snapshot diffs."""
from __future__ import annotations
import argparse, csv, hashlib, json, os, platform, resource, statistics, subprocess, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys_path=str(ROOT/"skills"/"data")
import sys
sys.path.insert(0,sys_path)
import etf_holdings_diff as production

def load_all():
    by_etf={}
    for path in sorted((ROOT/"data"/"etf-holdings-history").glob("*.tsv")):
        with path.open(newline="",encoding="utf-8") as f:
            reader=csv.reader(f,delimiter="\t"); next(reader,None)
            for row in reader:
                if len(row)<5: continue
                shares=None
                if len(row)>=6 and row[5] not in ("","None"):
                    try: shares=int(float(row[5]))
                    except ValueError: shares=None
                by_etf.setdefault(row[1],{}).setdefault(row[0],{})[row[2]]=(row[3],float(row[4] or "nan"),shares)
    return by_etf

def choose_pairs(all_data):
    pairs=[]
    for etf,dates in sorted(all_data.items()):
        ordered=sorted(dates)
        if len(ordered)>=2:
            pairs.append((etf,ordered[-2],ordered[-1],dates[ordered[-2]],dates[ordered[-1]]))
    if not pairs: raise RuntimeError("no ETF has at least two committed snapshots")
    return pairs

def py_diff(h1,h2):
    scale,common_n=production.compute_scale(h1,h2)
    quality="ok" if production.valid_scale(scale,common_n) else "insufficient_scale"
    all_codes=set(h1)|set(h2)
    has_shares=all(h1.get(c,(None,None,None))[2] is not None and h2.get(c,(None,None,None))[2] is not None for c in all_codes)
    added=sorted(c for c in h2 if c not in h1)
    removed=sorted(c for c in h1 if c not in h2)
    events=[]
    for c in sorted(set(h1)&set(h2)):
        n2,w2,s2=h2[c]; _,w1,s1=h1[c]; dw=w2-w1
        if has_shares and quality=="ok" and s1 and s2:
            adj=s2/(s1*scale)-1.0
            if adj>=production.SHARES_THR and dw>=production.WEIGHT_THR:
                events.append(["INCREASE",c,n2,w1,w2,dw,s1,s2,int(round(s2-s1*scale))])
            elif adj<=-production.SHARES_THR and dw<=-production.WEIGHT_THR:
                events.append(["DECREASE",c,n2,w1,w2,dw,s1,s2,int(round(s2-s1*scale))])
    events.sort(key=lambda x:-abs(x[8]))
    return {"added":added,"removed":removed,"events":events,"scale":scale,"common_count":common_n,
            "quality":quality,"has_shares":has_shares,"old_count":len(h1),"new_count":len(h2)}

def calculate(pairs):
    return {etf+"|"+d1+"|"+d2:py_diff(h1,h2) for etf,d1,d2,h1,h2 in pairs}

def canonical(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def write_tsv(pairs,path):
    with path.open("w",encoding="utf-8",newline="") as f:
        for etf,d1,d2,h1,h2 in pairs:
            pid=etf+"|"+d1+"|"+d2
            for side,snapshot in (("old",h1),("new",h2)):
                for code,(name,weight,shares) in sorted(snapshot.items()):
                    f.write("\t".join((pid,side,code,name,repr(weight),"" if shares is None else str(shares)))+"\n")

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--binary"); p.add_argument("--iterations",type=int,default=3)
    p.add_argument("--warmups",type=int,default=2); p.add_argument("--rounds",type=int,default=7)
    p.add_argument("--output-dir",default="benchmark-results"); a=p.parse_args()
    all_data=load_all(); pairs=choose_pairs(all_data); expected=calculate(pairs); digest=canonical(expected)
    for _ in range(2):
        if canonical(calculate(pairs))!=digest: raise RuntimeError("non-deterministic Python output")
    for _ in range(a.warmups):
        for _ in range(a.iterations): calculate(pairs)
    samples=[]
    for _ in range(a.rounds):
        start=time.perf_counter()
        for _ in range(a.iterations): actual=calculate(pairs)
        samples.append(time.perf_counter()-start)
        if canonical(actual)!=digest: raise RuntimeError("Python output changed during benchmark")
    py_median=statistics.median(samples)
    report={"benchmark":"etf_holdings_diff.pure_comparison_core","runtime":{"python":sys.version,"platform":platform.platform(),"cpu_count":os.cpu_count()},
      "source_files":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/"data"/"etf-holdings-history").glob("*.tsv"))},
      "workload":{"etf_pairs":len(pairs),"snapshot_rows":sum(len(x[3])+len(x[4]) for x in pairs),"iterations_per_round":a.iterations,"warmup_rounds":a.warmups,"measured_rounds":a.rounds},
      "python":{"wall_seconds":samples,"wall_median_seconds":py_median,"wall_min_seconds":min(samples),"wall_max_seconds":max(samples),
        "pairs_per_second":len(pairs)*a.iterations/py_median,"peak_rss_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024},
      "output_sha256":digest,"output":expected}
    out=ROOT/a.output_dir; out.mkdir(parents=True,exist_ok=True)
    (out/"etf-holdings-python.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="output"},ensure_ascii=False,indent=2))
    if a.binary:
        with tempfile.TemporaryDirectory() as tmp:
            input_path=Path(tmp)/"holdings.tsv"; write_tsv(pairs,input_path)
            cmd=[a.binary,"--input",str(input_path),"--iterations",str(a.iterations),"--warmups",str(a.warmups),"--rounds",str(a.rounds)]
            started=time.perf_counter(); result=json.loads(subprocess.run(cmd,check=True,capture_output=True,text=True).stdout); process=time.perf_counter()-started
            if result["output"]!=expected:
                for key in expected:
                    if result["output"].get(key)!=expected[key]: print("MISMATCH",key)
                raise SystemExit("Rust/Python ETF holdings diff mismatch")
            rhash=canonical(result["output"])
            if rhash!=digest: raise SystemExit("Rust/Python canonical SHA-256 mismatch")
            rust=result["measurement"]
            comparison={"correctness":"PASS","output_sha256":digest,"python":report["python"],"rust":rust,
              "rust_process_seconds":process,"speedup_core":py_median/rust["wall_median_seconds"],
              "speedup_including_process":py_median/process}
            (out/"etf-holdings-python-rust-comparison.json").write_text(json.dumps(comparison,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            print(json.dumps(comparison,ensure_ascii=False,indent=2))
if __name__=="__main__": main()

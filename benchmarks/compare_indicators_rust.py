#!/usr/bin/env python3
import argparse,json,subprocess,tempfile,time
from pathlib import Path
from compute_indicators_bench import ROOT,canonical_hash,calculate_all,load_datasets
def main():
 p=argparse.ArgumentParser();p.add_argument("--binary",required=True);p.add_argument("--output-dir",default="benchmark-results");a=p.parse_args()
 out=ROOT/a.output_dir;py=json.loads((out/"compute-indicators-python.json").read_text(encoding="utf-8"))
 datasets,_=load_datasets();expected=calculate_all(datasets);digest=canonical_hash(expected);m=py["measurement"]
 if digest!=m["output_sha256"]:raise SystemExit("Python baseline hash mismatch")
 with tempfile.TemporaryDirectory() as tmp:
  inp=Path(tmp)/"indicators.tsv";t=time.perf_counter()
  with inp.open("w",encoding="utf-8",newline="") as f:
   for s,rows in datasets.items():
    for r in rows:f.write("%s\t%s\t%s\t%s\t%s\n"%(s,r[0],float(r[2]),float(r[3]),float(r[4])))
  prep=time.perf_counter()-t
  cmd=[a.binary,"--input",str(inp),"--iterations",str(m["iterations_per_round"]),"--warmups",str(m["warmup_rounds"]),"--rounds",str(m["measured_rounds"])]
  rust=json.loads(subprocess.run(cmd,check=True,capture_output=True,text=True).stdout)
  one=[a.binary,"--input",str(inp),"--iterations",str(m["iterations_per_round"]),"--warmups","0","--rounds","1"];t=time.perf_counter()
  single=json.loads(subprocess.run(one,check=True,capture_output=True,text=True).stdout);proc=time.perf_counter()-t
 actual=rust["output"];rd=canonical_hash(actual)
 if actual!=expected or rd!=digest or single["output"]!=expected:
  print("Rust/Python mismatch: py=%s rust=%s"%(digest,rd))
  for symbol,fields in expected.items():
   for key,py_value in fields.items():
    rust_value=actual.get(symbol,{}).get(key)
    if rust_value!=py_value: print("MISMATCH",symbol,key,"python=",py_value,"rust=",rust_value)
  raise SystemExit("Rust/Python output mismatch")
 rm=rust["measurement"];speed=m["wall_median_seconds"]/rm["wall_median_seconds"];e2e=prep+proc
 report={"python":m,"rust":rm,"rust_single_batch":{"input_prepare_seconds":prep,"process_seconds":proc,"end_to_end_seconds":e2e},"output_sha256":digest,"correctness":"PASS","speedup_python_over_rust_core":speed,"speedup_python_over_rust_single_batch":m["wall_median_seconds"]/e2e}
 (out/"compute-indicators-python-rust-comparison.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
 lines=["# Python／Rust 技術指標核心比較","","- 正確性：PASS；全部輸出值與 SHA-256 完全一致。","- 輸出 SHA-256："+digest,"","| 指標 | Python 3.11 | Rust Release |","|---|---:|---:|","| 中位數／輪 | %.6f 秒 | %.6f 秒 |"%(m["wall_median_seconds"],rm["wall_median_seconds"]),"| 最快／最慢 | %.6f／%.6f 秒 | %.6f／%.6f 秒 |"%(m["wall_min_seconds"],m["wall_max_seconds"],rm["wall_min_seconds"],rm["wall_max_seconds"]),"| 吞吐量 | %.1f 標的／秒 | %.1f 標的／秒 |"%(m["calculations_per_second"],rm["calculations_per_second"]),"| Process RSS 峰值 | %s bytes | %s bytes |"%(m["peak_rss_bytes"],rm["peak_rss_bytes"]),"","- 純計算核心加速：**%.2fx**。"%speed,"- Rust 單批端到端（TSV 準備＋程序啟動＋批次）：%.6f 秒。"%e2e,"- 單批端到端速度比：**%.2fx**。"%(m["wall_median_seconds"]/e2e),"- 編譯時間另行記錄，不計入執行時間。","","不含資料抓取、公司行為調整、JSON 寫回、前端及正式 FFI 整合成本。",""]
 md="\n".join(lines);(out/"compute-indicators-python-rust-comparison.md").write_text(md,encoding="utf-8");print(md)
if __name__=="__main__":main()

#!/usr/bin/env python3
"""Phase 2 容量測試原型 v2：輕量版（20 檔股票、2 年、實際量測）。"""
import json, os, sys, time, random, hashlib, subprocess, shutil
from datetime import date, timedelta

TMP_DIR = "/root/mklab-stock/tmp/capacity_test"
DB_DIR = os.path.join(TMP_DIR, "db")
shutil.rmtree(DB_DIR, ignore_errors=True)
os.makedirs(os.path.join(DB_DIR, "prices", "tw"), exist_ok=True)
os.makedirs(os.path.join(DB_DIR, "prices", "us"), exist_ok=True)
os.makedirs(os.path.join(DB_DIR, "master"), exist_ok=True)

TW_STOCKS = [f"{1000+i:04d}" for i in range(20)]
US_STOCKS = [f"US{i:03d}" for i in range(5)]
YEARS = [2025, 2026]
TRADING_DAYS_PER_YEAR = 100

def trading_dates(year):
    d = date(year, 1, 2)
    out = []
    while len(out) < TRADING_DAYS_PER_YEAR and d.year == year:
        if d.weekday() < 5: out.append(d.isoformat())
        d += timedelta(days=1.5)
    return out[:TRADING_DAYS_PER_YEAR]

def gen_price_row(base_close):
    o = round(base_close * random.uniform(0.98, 1.02), 2)
    c = round(random.uniform(o * 0.97, o * 1.03), 2)
    return [o, c, c, c, c, random.randint(100000, 50000000)]

def build_annual_price(market, year, stocks, dates, base_price_map):
    cols = ["date", "open", "high", "low", "close", "volume"]
    return {"schema_version": "1.0.0", "market": market, "year": year,
            "updated_at": f"{year}-12-31T12:00:00+00:00", "currency": "TWD" if market == "TW" else "USD",
            "columns": cols, "stocks": {s: [[d] + gen_price_row(base_price_map.get(s, 100.0)) for d in dates] for s in stocks}}

def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    return os.path.getsize(path)

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    return h.hexdigest()

def git(cmd, cwd=DB_DIR):
    r = subprocess.run(["git"] + cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0: print(f"[git {' '.join(cmd)}] 失敗: {r.stderr.strip()}")
    return r

print("=== 1. 初次產生年度 JSON ===")
t0 = time.perf_counter()
base_tw = {s: round(random.uniform(50, 3000), 2) for s in TW_STOCKS}
base_us = {s: round(random.uniform(10, 500), 2) for s in US_STOCKS}
for y in YEARS:
    td = trading_dates(y)
    for mkt, stocks, base in [("tw", TW_STOCKS, base_tw), ("us", US_STOCKS, base_us)]:
        path = os.path.join(DB_DIR, "prices", mkt, f"{y}.json")
        write_json(path, build_annual_price(mkt.upper(), y, stocks, td, base))
init_time = time.perf_counter() - t0
print(f"  初次產生耗時: {init_time:.3f}s")

print("=== 2. 每日新增 1 交易日 ===")
t0 = time.perf_counter()
new_date = "2027-01-04"
for mkt, stocks, base in [("tw", TW_STOCKS, base_tw), ("us", US_STOCKS, base_us)]:
    path = os.path.join(DB_DIR, "prices", mkt, "2027.json")
    td = trading_dates(2027)
    obj = build_annual_price(mkt.upper(), 2027, stocks, td, base)
    for s in stocks:
        obj["stocks"][s].append([new_date] + gen_price_row(base.get(s, 100.0)))
    write_json(path, obj)
daily_time = time.perf_counter() - t0
print(f"  每日新增耗時: {daily_time:.3f}s")

print("=== 3. JSON 大小 ===")
sizes = {}
for mkt in ["tw", "us"]:
    for y in YEARS + [2027]:
        path = os.path.join(DB_DIR, "prices", mkt, f"{y}.json")
        if os.path.exists(path): sizes[f"prices/{mkt}/{y}"] = os.path.getsize(path)
for y in YEARS:
    path = os.path.join(DB_DIR, "prices", "tw", f"{y}.json")
    sizes[f"prices/tw/{y}"] = os.path.getsize(path)
print(f"  大小: {json.dumps(sizes)}")

print("=== 4-5. Git diff / blob ===")
shutil.rmtree(os.path.join(DB_DIR, ".git"), ignore_errors=True)
git(["init"]); git(["config", "user.email", "t@t"]); git(["config", "user.name", "t"])
git(["add", "-A"]); git(["commit", "-m", "baseline"])
git(["add", "-A"]); git(["commit", "-m", "daily"])
r = git(["diff", "HEAD~1", "HEAD", "--stat"])
r2 = git(["cat-file", "-s", "HEAD:prices/tw/2025.json"])
print(f"  blob: {r2.stdout.strip()}")

print("=== 6. JSON 解析耗時 ===")
t0 = time.perf_counter()
n_files = 0
for mkt in ["tw", "us"]:
    for y in YEARS + [2027]:
        path = os.path.join(DB_DIR, "prices", mkt, f"{y}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f: json.load(f); n_files += 1
parse_time = time.perf_counter() - t0
print(f"  解析 {n_files} 檔: {parse_time:.3f}s")

print("=== 7. 單檔載入記憶體 (tracemalloc) ===")
import tracemalloc
tracemalloc.start()
path = os.path.join(DB_DIR, "prices", "tw", "2025.json")
with open(path, encoding="utf-8") as f: data = json.load(f)
cur, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
print(f"  記憶體: cur={cur/1024/1024:.2f}MB peak={peak/1024/1024:.2f}MB")

print("=== 8. 指定股票查詢耗時 (1000 次) ===")
t0 = time.perf_counter()
for _ in range(1000):
    s = random.choice(TW_STOCKS); y = random.choice(YEARS)
    path = os.path.join(DB_DIR, "prices", "tw", f"{y}.json")
    with open(path, encoding="utf-8") as f: d = json.load(f)
    _ = d["stocks"].get(s)
qt = time.perf_counter() - t0
print(f"  1000 次: {qt:.3f}s")

print("=== 9. 跨年度查詢耗時 (1000 次) ===")
t0 = time.perf_counter()
for _ in range(1000):
    s = random.choice(TW_STOCKS)
    rows = []
    for y in YEARS:
        path = os.path.join(DB_DIR, "prices", "tw", f"{y}.json")
        with open(path, encoding="utf-8") as f: d = json.load(f)
        rows.extend(d["stocks"].get(s, []))
qm = time.perf_counter() - t0
print(f"  1000 次跨年: {qm:.3f}s")

results = {"init_time_s": round(init_time,3), "daily_append_time_s": round(daily_time,3),
           "json_sizes_bytes": sizes, "parse_all_time_s": round(parse_time,3),
           "single_file_mem_mb": round(peak/1024/1024,2),
           "query_single_1000_us": round(qt/1000*1e6,1), "query_multi_1000_us": round(qm/1000*1e6,1),
           "stocks_tw": len(TW_STOCKS), "stocks_us": len(US_STOCKS), "years": len(YEARS)+1,
           "trading_days_per_year": TRADING_DAYS_PER_YEAR}
with open(os.path.join(TMP_DIR, "capacity_test_results.json"), "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=1)
print(f"\n結果已寫入: {os.path.join(TMP_DIR, 'capacity_test_results.json')}")
print(json.dumps(results))

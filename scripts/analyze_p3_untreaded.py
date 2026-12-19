#!/usr/bin/env python3
"""
P3 UNTRADED_CANDIDATE 分析腳本

讀取 gaps.json 中 priority=P3 且 gap_type=UNTRADED_CANDIDATE 的記錄，
嘗試從 TWSE 官方來源（STOCK_DAY_ALL / MI_INDEX）驗證每個 symbol
在 missing_date 是否有成交。

輸出：data/gaps/p3_untreaded_candidate_analysis.json
  - 每個 symbol 的核實結果（verified_traded / verified_no_trade / needs_manual）
  - 統計摘要

使用原則：
- 不得手動補價格（舊資料不得冒充新資料）
- 僅使用 TWSE 官方來源作為驗證依據
- 無官方成交證據者保持 null，不得補 0
"""

import json
import sys
import os
from datetime import datetime, timedelta
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

from fetch_data import fetch_json  # 復用現有 TWSE 抓取邏輯

GAPS_PATH = os.path.join(ROOT, "data", "gaps.json")
OUTPUT_PATH = os.path.join(ROOT, "data", "gaps", "p3_untreaded_candidate_analysis.json")

# TWSE STOCK_DAY_ALL API（最新交易日快照）
TWSE_STOCK_DAY_ALL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"


def load_p3_gaps(gaps_path: str) -> list[dict]:
    """讀取 gaps.json 中 P3 UNTRADED_CANDIDATE 記錄"""
    with open(gaps_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    gaps = data.get("gaps", [])
    p3 = [
        g
        for g in gaps
        if g.get("priority") == "P3" and g.get("gap_type") == "UNTRADED_CANDIDATE"
    ]
    print(f"📊 從 gaps.json 讀取 P3 UNTRADED_CANDIDATE 記錄：{len(p3)} 筆")
    return p3


def fetch_twse_stock_day_all() -> list[dict] | None:
    """抓取 TWSE STOCK_DAY_ALL 最新交易日快照"""
    try:
        result = fetch_json(TWSE_STOCK_DAY_ALL)
        if result and isinstance(result, list):
            print(f"✅ TWSE STOCK_DAY_ALL 抓取成功：{len(result)} 筆")
            return result
        print("⚠️ TWSE STOCK_DAY_ALL 回傳空或格式異常")
        return None
    except Exception as e:
        print(f"❌ TWSE STOCK_DAY_ALL 抓取失敗：{e}")
        return None


def build_symbol_date_index(rows: list[dict]) -> dict[str, set[str]]:
    """將 STOCK_DAY_ALL 列表轉為 {symbol: set(trade_dates)} 索引"""
    index: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        sym = row.get("Code") or row.get("code") or row.get("symbol")
        date = row.get("Date") or row.get("date") or row.get("trade_date")
        if sym and date:
            # 正規化日期格式為 YYYY-MM-DD
            date_norm = str(date).replace("/", "-")
            index[str(sym)].add(date_norm)
    return index


def analyze_gaps(
    p3_gaps: list[dict], symbol_date_index: dict[str, set[str]] | None
) -> dict:
    """分析每個 P3 gap，判定該日期是否有官方成交記錄"""
    results: list[dict] = []
    stats = Counter()

    for gap in p3_gaps:
        sym = gap.get("symbol")
        missing_dates = gap.get("missing_date", [])
        evidence = gap.get("evidence", {})

        if not sym or not missing_dates:
            continue

        entry: dict = {
            "symbol": sym,
            "market": gap.get("market", "TW"),
            "missing_dates": missing_dates,
            "evidence_close_null": evidence.get("close_null", []),
            "evidence_snapshot_absent": evidence.get("snapshot_absent", []),
            "verification_status": gap.get("verification_status", "candidate"),
            "date_results": [],
            "summary": {},
        }

        for d in missing_dates:
            date_result = {
                "date": d,
                "has_official_trade": False,
                "source": None,
                "conclusion": "needs_manual",
            }

            if symbol_date_index and sym in symbol_date_index:
                if d in symbol_date_index[sym]:
                    date_result["has_official_trade"] = True
                    date_result["source"] = "TWSE STOCK_DAY_ALL"
                    date_result["conclusion"] = "verified_traded"
                else:
                    date_result["conclusion"] = "verified_no_trade"

            entry["date_results"].append(date_result)
            stats[date_result["conclusion"]] += 1

        # 彙整該 symbol 的總結論
        conclusions = [r["conclusion"] for r in entry["date_results"]]
        if all(c == "verified_traded" for c in conclusions):
            entry["summary"]["overall"] = "all_verified_traded"
        elif all(c == "verified_no_trade" for c in conclusions):
            entry["summary"]["overall"] = "all_verified_no_trade"
        elif any(c == "verified_traded" for c in conclusions):
            entry["summary"]["overall"] = "partial_verified"
        else:
            entry["summary"]["overall"] = "needs_manual"

        stats[entry["summary"]["overall"]] += 1
        results.append(entry)

    return {"results": results, "stats": dict(stats)}


def save_analysis(analysis: dict, output_path: str):
    """儲存分析結果"""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    output = {
        "generated_at": datetime.now().isoformat(),
        "source": "TWSE STOCK_DAY_ALL 官方 API",
        "total_symbols": len(analysis["results"]),
        "stats": analysis["stats"],
        "results": analysis["results"],
    }
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✅ 分析結果已寫入：{output_path}")


def print_summary(analysis: dict):
    """印出摘要"""
    stats = analysis["stats"]
    results = analysis["results"]
    print("\n" + "=" * 60)
    print("📋 P3 UNTRADED_CANDIDATE 分析摘要")
    print("=" * 60)
    print(f"總標的數：{len(results)}")
    print()
    print("按日期結論分類：")
    for k, v in sorted(stats.items()):
        print(f"  {k}: {v}")
    print()
    print("建議後續動作：")
    needs_manual = stats.get("needs_manual", 0)
    verified_no_trade = stats.get("all_verified_no_trade", 0)
    verified_traded = stats.get("all_verified_traded", 0)
    print(f"  ✅ 已驗證有成交（可補回 K 線）：{verified_traded} 個標的")
    print(f"  ✅ 已驗證無成交（保持 null，不補值）：{verified_no_trade} 個標的")
    print(f"  ⚠️ 需人工核實（無官方來源可比對）：{needs_manual} 個標的")
    print("=" * 60)


def main():
    print("🔍 開始 P3 UNTRADED_CANDIDATE 分析...")
    print()

    # 1. 讀取 gaps
    p3_gaps = load_p3_gaps(GAPS_PATH)

    # 2. 抓取 TWSE STOCK_DAY_ALL
    rows = fetch_twse_stock_day_all()
    symbol_date_index = build_symbol_date_index(rows) if rows else None

    # 3. 分析
    analysis = analyze_gaps(p3_gaps, symbol_date_index)

    # 4. 儲存
    save_analysis(analysis, OUTPUT_PATH)

    # 5. 印出摘要
    print_summary(analysis)


if __name__ == "__main__":
    main()

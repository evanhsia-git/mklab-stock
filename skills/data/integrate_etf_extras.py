#!/usr/bin/env python3
"""Legacy compatibility entry point.

ETF fee data is owned by data/tw-etf-fees.json (and, after P5-1, its
data/tw-etf/tw-etf-fees.json mirror). Do not project fee fields into stocks.json:
that duplicates the fee SSOT and breaks the stocks.json size/field contract.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FEE_DOCS = (
    os.path.join(ROOT, "data", "tw-etf", "tw-etf-fees.json"),
    os.path.join(ROOT, "data", "tw-etf-fees.json"),
)


def main():
    for path in FEE_DOCS:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as exc:
            print(f"[integrate_etf_extras] ERROR: 費率 SSOT 無法讀取：{path}: {exc}", file=sys.stderr)
            return 1
        if not isinstance(doc, dict) or not isinstance(doc.get("funds"), dict):
            print(f"[integrate_etf_extras] ERROR: 費率 SSOT 結構無效：{path}", file=sys.stderr)
            return 1
        print(
            f"[integrate_etf_extras] 已停用 stocks.json 費率投影；"
            f"SSOT={os.path.relpath(path, ROOT)} funds={len(doc['funds'])}"
        )
        return 0
    print("[integrate_etf_extras] ERROR: 找不到 TW ETF 費率 SSOT", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

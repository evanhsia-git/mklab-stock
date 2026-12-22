#!/usr/bin/env python3
"""QA verdict v2.2 — validate the QA report structure and contract, fail closed.

Usage: python3 scripts/ci_qa_verdict.py [qa-result.json]
Exit 0: report is structurally valid, complete against the contract, and allow_deploy is true.
Exit 1: report is missing, malformed, inconsistent with the contract, or blocked.

Scope（誠實界線）：本模組驗證「結構、契約、統計一致性、完整性」，**不能**驗證個別檢查
結果是否屬實——status 的正確性來自產生端 qa_gate.py。它是防止「報告被縮減、湊數、
損壞、統計不符」的第二道守門，不是對掃描結果的獨立重算。
"""
import json
import math
import os
import sys


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重複 JSON key: {key}")
        result[key] = value
    return result


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"非法數值: {value}")
    return number


def reject_constant(value):
    raise ValueError(f"非法 JSON 常數: {value}")


# 報告完整性契約（Data Protection v2.1）— 單一真相源（2026-11-26 七檔併四檔：
# qa_checks.json 移入本檔，qa_gate.py 匯入本模組的常數；verdict 不 import qa_gate，無循環）。
# 新增/移除檢查時更新 EXPECTED_CHECKS_TOTAL 與 REQUIRED_CHECKS；資料規則的
# 條件式項（TWSE_T_MINUS_1/US_RETURNS_MISSING 等）與逐頁的 JS 語法檢查數量會浮動，各以一個群組計數；
# 其餘少跑任何一項即拒絕，上限不設（資料品質規則有問題時
# 拆多條動態名屬合法增加，交由 verdict 判定）。required 只列 name 恆穩定項
#（禁止動態/條件式 name——通過時為聚合名，有問題時以 [CODE] 動態名呈現，故不列入；
# 其保護由 expected_checks_total 總數涵蓋——漏跑任何一項都會被攔）。
# 報告自報的 required_checks 僅資訊性，且必須與此契約一致（防縮減宣告）。
_CONTRACT = {
    "schema_version": "2.0",
    "expected_checks_total": 61,  # 固定檢查 59 項＋資料規則群組＋JS 語法群組
    "conditional_check_slack": 0,
    "required_checks": [
        "股票代號唯一",
        "無髒值 (NaN/null/undefined/Infinity/空字串/非法'-')",
        "OHLC 合理性 (L<=O,C<=H, H>=L, 價格>0, 成交量>=0, 市值>0)",
        "異常漲跌檢查 (>10.5% 警示 / >30% 阻擋)",
        "meta 統計與實際陣列一致",
        "行情日期合理（非未來日期）、stale 資料明示",
        "stocks.json Schema",
        "industry.json Schema",
        "us-edgar.json Schema",
        "us-stocks.json Schema",
        "Python 第三方依賴全部登記於 requirements.txt",
        "資料檔案大小預算（膨脹監控）",
        "結構健康檢查",
        "內部連結 HTTP 200 (本地)",
    ],
    # 條件式檢查項登記（P1 制度化 2026-11-26）：新增條件式項必須登記於此
    "conditional_checks": [
        {"name": "TWSE_T_MINUS_1",
         "出現條件": "TWSE 最新日期較 TPEX 落後 1 個交易日（STOCK_DAY_ALL 只發 T-1）",
         "等級": "WARNING"},
        {"name": "US_RETURNS_MISSING",
         "出現條件": "美股個股/ETF 月漲跌缺漏 >30%（fetch_us_data returns 未涵蓋新標的）",
         "等級": "WARNING"},
        {"name": "[CODE] 動態名（資料品質規則）",
         "出現條件": "data_rules 有問題時聚合名拆多條動態名（通過時為單一聚合項）",
         "等級": "視規則而定"},
    ],
}
SCHEMA_VERSION = _CONTRACT["schema_version"]
EXPECTED_CHECKS_TOTAL = _CONTRACT["expected_checks_total"]
CONDITIONAL_CHECK_SLACK = _CONTRACT["conditional_check_slack"]
# 單一下限：總數減條件式容許量（v2.2 移除與之並存、從不生效的第二個下限 60）
EXPECTED_CHECKS_FLOOR = EXPECTED_CHECKS_TOTAL - CONDITIONAL_CHECK_SLACK
REQUIRED_CHECKS = tuple(_CONTRACT["required_checks"])


def _group(item):
    """數量會隨資料或頁面增減的檢查所屬群組；固定檢查回傳 None。"""
    cat, name = (item.get("cat"), item.get("name")) if isinstance(item, dict) else (None, None)
    if not isinstance(name, str):
        return None
    if cat == "Data" and name.startswith("[") and "]" in name:
        return "data-rules"
    if cat == "JS" and name.startswith("syntax:"):
        return "js-syntax"
    return None


def effective_check_count(checks):
    """固定檢查數＋浮動群組數（每群組計一項）。

    資料規則有問題時拆成多列 [CODE]，JS 語法依頁面的 <script> 區塊逐列；
    修好警告或增減頁面都不該被誤判為漏跑，也不該掩蓋其他檢查漏跑。
    """
    groups = [_group(item) for item in checks]
    return groups.count(None) + len(set(groups) - {None})


# 2026-11-25 整合 ChatGPT v2.1：status 枚舉常數化（產生端 qa_gate.py 的四值對應）
STATUSES = ("PASS", "WARNING", "ERROR", "MANUAL")


def validate(report):
    if not isinstance(report, dict):
        raise ValueError("報告必須為 JSON object")
    if report.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"未知 schema_version: {report.get('schema_version')!r}（期望 {SCHEMA_VERSION}）")
    if report.get("scan_completed") is not True:
        raise ValueError("scan_completed 必須為 true（掃描未完整完成）")
    if type(report.get("allow_deploy")) is not bool:
        raise ValueError("allow_deploy 必須為 boolean")
    for key in ("errors", "warnings", "expected_checks"):
        if type(report.get(key)) is not int or report[key] < 0:
            raise ValueError(f"{key} 必須為非負整數")
    checks = report.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("checks 必須為非空 list")
    if report["expected_checks"] != len(checks):
        raise ValueError(f"expected_checks({report['expected_checks']}) != len(checks)({len(checks)})")
    # Data [CODE] 動態警告先正規化為一個品質規則群組，再驗固定檢查下限。
    # 修好資料問題使 WARNING 減少時，不應被誤判為掃描漏跑。
    effective_count = effective_check_count(checks)
    if effective_count < EXPECTED_CHECKS_FLOOR:
        raise ValueError(
            f"有效檢查數 {effective_count}（原始 {len(checks)}）< 契約下限 {EXPECTED_CHECKS_FLOOR}（漏跑）")
    names = [c.get("name") if isinstance(c, dict) else None for c in checks]
    if len(names) != len(set(names)):
        raise ValueError("存在重複檢查名稱（湊數）")
    missing = [n for n in REQUIRED_CHECKS if n not in names]
    if missing:
        raise ValueError(f"必要檢查漏跑（契約真值比對）: {missing}")
    reported_required = report.get("required_checks")
    if sorted(reported_required or []) != sorted(REQUIRED_CHECKS):
        raise ValueError("報告自報 required_checks 與契約設定檔不一致（不得縮減）")
    # 2026-11-25 驗收修正：qa_gate.py 的 Check.manual() 產生合法的 MANUAL status
    # （Chart/Console/視覺回歸等人工驗證項，不計入自動阻擋）——原版會把正式報告
    # 全數誤擋（實證：現有 qa-result.json → "未知 status: 'MANUAL'"）。
    counts = {status: 0 for status in STATUSES}
    for i, check in enumerate(checks):
        if not isinstance(check, dict):
            raise ValueError(f"checks[{i}] 必須為 object")
        status = check.get("status")
        if not isinstance(status, str) or status not in counts:
            raise ValueError(f"checks[{i}] 未知 status: {status!r}")
        for key in ("cat", "name"):
            if not isinstance(check.get(key), str) or not check[key].strip():
                raise ValueError(f"checks[{i}].{key} 必須為非空字串")
        if "detail" not in check:
            raise ValueError(f"checks[{i}] 缺少 detail")
        counts[status] += 1
    for key, status in (("errors", "ERROR"), ("warnings", "WARNING")):
        if report[key] != counts[status]:
            raise ValueError(f"{key} 統計不一致: {report[key]} != {counts[status]}")
    if report["allow_deploy"] != (counts["ERROR"] == 0):
        raise ValueError("allow_deploy 與 ERROR 統計不一致")
    return counts


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print("Usage: ci_qa_verdict.py [qa-result.json]", file=sys.stderr)
        return 1
    path = args[0] if args else "qa-result.json"
    try:
        with open(path, encoding="utf-8") as stream:
            report = json.load(stream, object_pairs_hook=unique_object,
                               parse_constant=reject_constant, parse_float=finite_float)
        counts = validate(report)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"🔴 BLOCK：QA 報告無效 {path}: {exc}", file=sys.stderr)
        return 1
    allow = report["allow_deploy"]
    # 2026-11-25 整合 ChatGPT v2.1 的呈現強化：WARNING 逐項列出＋MANUAL 計數提示
    print(f"allow_deploy={allow} critical_errors={counts['ERROR']} "
          f"warnings={counts['WARNING']} manual={counts['MANUAL']}")
    for check in report["checks"]:
        if check["status"] == "ERROR":
            print(f"  ERROR   {check['cat']} / {check['name']}: {check['detail']}")
    for check in report["checks"]:
        if check["status"] == "WARNING":
            print(f"  WARNING {check['cat']} / {check['name']}: {check['detail']}")
    if counts["MANUAL"]:
        print(f"  NOTE    {counts['MANUAL']} 項需人工驗證（不阻擋自動發布）")
    if not allow:
        print("🔴 BLOCK：存在 Critical ERROR，禁止提交／發布")
        return 1
    print("🟢 ALLOW：QA 閘門通過")
    return 0


if __name__ == "__main__":
    sys.exit(main())

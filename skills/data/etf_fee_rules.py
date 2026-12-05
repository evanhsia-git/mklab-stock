#!/usr/bin/env python3
"""ETF 費率規則與級距計算（唯一計算來源）。

費率數值單位：百分比（0.15 代表 0.15%）。
資產規模單位：新台幣億元（與 etf-meta.json 的 net_assets_100m 一致）。

重要原則：
- 只對已登錄個別基金規則的 ETF 計算；不得把 0050 規則套用到其他 ETF。
- 級距採邊際累進計算，各級距金額分別乘上該級距費率後加總。
- 未登錄規則、缺少 AUM，一律回傳 null，不以預設費率補值。
- 僅登錄已由官方來源確認的個別規則；新增 ETF 前必須保存可追溯來源。
"""
from decimal import Decimal, InvalidOperation

YUANTA_0050_URL = (
    "https://www.yuantafunds.com/active/ETF0050/index.html"
)

# min_aum_100m 含下限；max_aum_100m 為不含上限；None 代表無上限。
# 例如 1,000 億含以下 = [0, 1,000)，逾 1,000 億至 5,000 億含 = [1,000, 5,000]。
import json
import os

# ── 2026-12-05 費率集中管理工程：本檔不再是費率資料的存放處 ──
# 契約費率唯一權威來源＝data/tw-etf-fees.json（Single Source of Truth）。
# 本檔保留：級距計算函式（marginal_cumulative／aum_threshold／fixed）與
# compute_fee_fields() API——FEE_RULES 改為從權威 JSON 載入的相容視圖。
FEES_SSOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "tw-etf-fees.json")


def _load_fee_rules():
    """從 data/tw-etf-fees.json 載入契約費率，組成與舊版相容的 FEE_RULES 視圖。

    相容鍵：fee_type／management_fee_method／custody_fee_method／
    management_fee_tiers／custody_fee_tiers／fee_source／fee_source_url／fee_verified
    （compute_fee_fields() 與既有呼叫端不需改動。）
    """
    try:
        with open(FEES_SSOT, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    rules = {}
    for sym, fund in (doc.get("funds") or {}).items():
        mg = fund.get("management_fee") or {}
        cu = fund.get("custody_fee") or {}
        method = mg.get("method") or "unknown"
        fee_type = ("tiered" if method in ("marginal_cumulative", "aum_threshold")
                    else "fixed" if method == "fixed" and (mg.get("tiers") or []) else "unknown")
        rules[sym] = {
            "fee_type": fee_type,
            "management_fee_method": method,
            "custody_fee_method": cu.get("method") or "unknown",
            "management_fee_tiers": mg.get("tiers") or [],
            "custody_fee_tiers": cu.get("tiers") or [],
            "fee_source": mg.get("notes") or cu.get("notes"),
            "fee_source_url": mg.get("source_url") or cu.get("source_url"),
            "fee_verified": bool(fund.get("fee_verified")),
        }
    return rules


FEE_RULES = _load_fee_rules()


def calculate_effective_fee(aum_100m, tiers):
    """以基金規模計算級距加權平均費率；輸出單位仍為百分比。"""
    if aum_100m is None:
        return None
    try:
        aum = Decimal(str(aum_100m))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not aum.is_finite() or aum <= 0 or not tiers:
        return None

    fee_amount = Decimal("0")
    for tier in tiers:
        lower = Decimal(str(tier["min_aum_100m"]))
        upper_raw = tier.get("max_aum_100m")
        upper = aum if upper_raw is None else min(aum, Decimal(str(upper_raw)))
        rate = Decimal(str(tier["rate_pct"]))
        allocated = max(Decimal("0"), upper - lower)
        fee_amount += allocated * rate

    return float((fee_amount / aum).quantize(Decimal("0.000001")))


def calculate_threshold_fee(aum_100m, tiers):
    """依基金總規模選擇單一適用費率；max_aum_100m 在此模式為含上限。

    與 calculate_effective_fee 的邊際累進不同，契約若寫明「淨資產價值於 X 以下/以上時」
    採不同費率，則依整體 AUM 所在級距選率，不把基金規模切片累進計算。
    """
    if aum_100m is None or not tiers:
        return None
    try:
        aum = Decimal(str(aum_100m))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not aum.is_finite() or aum <= 0:
        return None
    for tier in tiers:
        lower = Decimal(str(tier["min_aum_100m"]))
        upper_raw = tier.get("max_aum_100m")
        upper = None if upper_raw is None else Decimal(str(upper_raw))
        if aum >= lower and (upper is None or aum <= upper):
            return float(Decimal(str(tier["rate_pct"])))
    return None


def _calculate_rule_fee(aum_100m, tiers, method):
    if method == "aum_threshold":
        return calculate_threshold_fee(aum_100m, tiers)
    if method == "fixed":
        # 2026-12-05：單一固定費率不依賴 AUM——規則僅一個「0 至無上限」級距時，
        # 任何規模的有效費率即為該 rate_pct；AUM 暫時未知不得使已驗證固定費率
        # 消失（U 尾六檔 00635U 等實證：net_assets_100m=None 曾使費率三欄全 null）。
        if len(tiers) == 1 and tiers[0].get("min_aum_100m") == 0 \
                and tiers[0].get("max_aum_100m") is None:
            try:
                return float(Decimal(str(tiers[0]["rate_pct"])))
            except (InvalidOperation, TypeError, ValueError):
                return None
        return calculate_effective_fee(aum_100m, tiers)
    return calculate_effective_fee(aum_100m, tiers)


def compute_fee_fields(sym, aum_100m, fee_asof=None):
    """回傳可直接合併至 etf-meta 記錄的費率欄位。"""
    rule = FEE_RULES.get(str(sym or "").strip().upper())
    if not rule:
        # 保留既有三個費率欄位以清除舊估算值；其餘未知 metadata 不寫入，避免 364 檔大量 null 膨脹。
        return {
            "management_fee": None,
            "custody_fee": None,
            "total_fee": None,
        }

    management_fee = _calculate_rule_fee(
        aum_100m, rule["management_fee_tiers"], rule["management_fee_method"]
    )
    custody_fee = _calculate_rule_fee(
        aum_100m, rule["custody_fee_tiers"], rule["custody_fee_method"]
    )
    total_fee = (
        round(management_fee + custody_fee, 6)
        if management_fee is not None and custody_fee is not None
        else None
    )
    basis_aum = None
    if aum_100m is not None:
        try:
            basis_value = Decimal(str(aum_100m))
            if basis_value.is_finite() and basis_value > 0:
                basis_aum = float(basis_value)
        except (InvalidOperation, TypeError, ValueError):
            pass
    return {
        "management_fee": management_fee,
        "custody_fee": custody_fee,
        "total_fee": total_fee,
        "fee_type": rule["fee_type"],
        "management_fee_method": rule["management_fee_method"],
        "custody_fee_method": rule["custody_fee_method"],
        "fee_tiers": {
            "management_fee": rule["management_fee_tiers"],
            "custody_fee": rule["custody_fee_tiers"],
        },
        "fee_calculation_basis_aum_100m": basis_aum,
        "fee_asof": fee_asof,
        "fee_source": rule["fee_source"],
        "fee_source_url": rule["fee_source_url"],
        "fee_verified": rule["fee_verified"],
    }

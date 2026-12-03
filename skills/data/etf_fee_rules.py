#!/usr/bin/env python3
"""ETF 費率規則與級距計算（唯一計算來源）。

費率數值單位：百分比（0.15 代表 0.15%）。
資產規模單位：新台幣億元（與 etf-meta.json 的 net_assets_100m 一致）。

重要原則：
- 只對已登錄個別基金規則的 ETF 計算；不得把 0050 規則套用到其他 ETF。
- 級距採邊際累進計算，各級距金額分別乘上該級距費率後加總。
- 未登錄規則、缺少 AUM，一律回傳 null，不以預設費率補值。
- 0050 規則依使用者提供內容建檔，fee_verified 保持 pending，直到完成官方文件逐項核對。
"""
from decimal import Decimal, InvalidOperation

YUANTA_0050_URL = (
    "https://www.yuantaetfs.com/product/detail/0050/Basic_information"
)

# min_aum_100m 含下限；max_aum_100m 為不含上限；None 代表無上限。
# 例如 1,000 億含以下 = [0, 1,000)，逾 1,000 億至 5,000 億含 = [1,000, 5,000]。
FEE_RULES = {
    "0050": {
        "fee_type": "tiered",
        "management_fee_method": "marginal_cumulative",
        "custody_fee_method": "marginal_cumulative",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 1000, "rate_pct": 0.15},
            {"min_aum_100m": 1000, "max_aum_100m": 5000, "rate_pct": 0.10},
            {"min_aum_100m": 5000, "max_aum_100m": 10000, "rate_pct": 0.08},
            {"min_aum_100m": 10000, "max_aum_100m": None, "rate_pct": 0.05},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 10000, "rate_pct": 0.03},
            {"min_aum_100m": 10000, "max_aum_100m": None, "rate_pct": 0.025},
        ],
        "fee_source": "使用者提供之 0050 級距規則；待官方公開說明書逐項核對",
        "fee_source_url": YUANTA_0050_URL,
        "fee_verified": "pending",
    }
}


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


def compute_fee_fields(sym, aum_100m, fee_asof=None):
    """回傳可直接合併至 etf-meta 記錄的費率欄位。"""
    rule = FEE_RULES.get(str(sym or "").strip().upper())
    if not rule:
        return {
            "management_fee": None,
            "custody_fee": None,
            "total_fee": None,
            "fee_type": "unknown",
            "management_fee_method": None,
            "custody_fee_method": None,
            "fee_tiers": None,
            "fee_calculation_basis_aum_100m": None,
            "fee_asof": None,
            "fee_source": None,
            "fee_source_url": None,
            "fee_verified": "pending",
        }

    management_fee = calculate_effective_fee(
        aum_100m, rule["management_fee_tiers"]
    )
    custody_fee = calculate_effective_fee(
        aum_100m, rule["custody_fee_tiers"]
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

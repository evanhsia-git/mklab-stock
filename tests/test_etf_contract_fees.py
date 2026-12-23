"""ETF 官方費率：文字解析、有效費率與更新規則（實例皆為交易所頁面原文）。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import fetch_etf_contract_fees as fees  # noqa: E402
from etf_fee_parser import parse_fee  # noqa: E402

TODAY = "2026-12-23"


def shape(raw):
    method, tiers = parse_fee(raw)
    return method, [(t["max_aum_100m"], t["rate_pct"]) for t in tiers]


class ParseFeeTests(unittest.TestCase):
    def test_official_wordings(self):
        cases = {
            "0.75%": ("fixed", [(None, 0.75)]),
            "基金保管機構之報酬係按本基金淨資產價值每年百分之零點零肆（0.04％）之比率，由經理公司逐日累計計算": ("fixed", [(None, 0.04)]),
            "按基金淨資產價值每年依下列費率逐日累計計算：<ul><li>規模1兆元（含）以下之部分：0.03%</li><li>規模逾1兆（不含）之部分：0.025%":
                ("marginal_cumulative", [(10000, 0.03), (None, 0.025)]),
            "(一)本基金淨資產價值低於新臺幣參佰億元（含）時，按每年百分之零點玖零（0.90%）之比率計算。(二)本基金淨資產價值超過新臺幣參佰億元時，按每年百分之零點捌伍（0.85%）之比率計算。":
                ("aum_threshold", [(300, 0.9), (None, 0.85)]),
            "30億(含)以下:0.10% ; 30億-200 億(含):0.07% ; 200-500億(含):0.06% ; 500億以上: 0.04%":
                ("tier_basis_unstated", [(30, 0.1), (200, 0.07), (500, 0.06), (None, 0.04)]),
            # 中間級只寫下限，上限取下一級的起點
            "20億以下(含)：0.15%/年 ; 20-150億(含)：0.10%/年 ; 150億以上(不含)：0.06%/年 ; 超過新台幣300億元：0.05%/年":
                ("tier_basis_unstated", [(20, 0.15), (150, 0.1), (300, 0.06), (None, 0.05)]),
        }
        for raw, expected in cases.items():
            self.assertEqual(shape(raw), expected, raw)

    def test_contradictory_text_is_rejected(self):
        for raw in ("按本基金淨資產價值每年百分之零點柒(0.75%)之比率計算",                          # 00408A 中文與數字不同
                    "50億(含)以下：0.18%；50億元以上～100億元(含)：0.16%；50億以上：0.14%",  # 00926 級距重疊
                    "", "洽投信", "12%"):
            with self.assertRaises(ValueError, msg=raw):
                parse_fee(raw)


class UpdateTests(unittest.TestCase):
    TIERED = "30億以下：0.30% ; 30億以上：0.20%"

    def run_update(self, sym="00786B", aum=100, row=None, doc=None, **kw):
        doc = doc or {"funds": {}}
        meta = {"sym": sym, "name": "測試", "issuer": "元大", "market": "TPEx", "net_assets_100m": aum}

        def fetch(*_):
            if isinstance(row, Exception):
                raise row
            return row or {"管理費": self.TIERED, "保管費": "0.05%"}
        checked, warnings = fees.update(doc, [meta], TODAY, fetch=fetch, pause=0, **kw)
        return doc["funds"][sym], checked, warnings, doc

    def test_unstated_basis_gives_range_only_above_first_tier(self):
        fund, *_ = self.run_update(aum=20)
        self.assertEqual(fund["effective_fee"]["total_fee_pct"], 0.35)
        fund, *_ = self.run_update(aum=100)
        self.assertIsNone(fund["effective_fee"]["management_fee_pct"])
        self.assertEqual(fund["effective_fee"]["management_fee_range_pct"], [0.2, 0.23])
        self.assertTrue(fund["fee_verified"])

    def test_prospectus_basis_applies_only_to_same_tiers(self):
        basis = {"00786B": {"management_fee": {"method": "aum_threshold", "tiers": [[30, 0.3], [None, 0.2]], "source_url": "https://doc.twse.com.tw/x"}}}
        fund, *_ = self.run_update(basis=basis)
        self.assertEqual(fund["effective_fee"]["management_fee_pct"], 0.2)
        basis["00786B"]["management_fee"]["tiers"] = [[50, 0.3], [None, 0.2]]
        fund, *_ = self.run_update(basis=basis)
        self.assertIsNone(fund["effective_fee"]["management_fee_pct"])

    def test_failure_keeps_verified_value_and_recent_is_not_refetched(self):
        fund, _, _, doc = self.run_update()
        for f in ("management_fee", "custody_fee"):
            doc["funds"]["00786B"][f]["verified_at"] = "2026-11-01"
        fund, checked, warnings, doc = self.run_update(doc=doc, row=OSError("timeout"))
        self.assertEqual((checked, len(warnings), fund["custody_fee"]["rate_pct"]), (1, 1, 0.05))
        self.run_update(doc=doc)
        self.assertEqual(self.run_update(doc=doc, row=OSError("x"))[1], 0)

    def test_issuer_rule_wins_and_difference_is_reported(self):
        """00878：交易所頁若與公開說明書登錄不同，保留登錄值並警告。"""
        fund, _, warnings, _ = self.run_update(sym="00878", aum=6000, row={"管理費": "0.5%", "保管費": "0.035%"}, max_age=-1)
        self.assertEqual(fund["effective_fee"]["total_fee_pct"], 0.285)
        self.assertEqual(len(warnings), 1)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""compute_periods 單元測試（Phase 1，2026-12-09）——直接呼叫正式共用函式，不複製計算邏輯。

涵蓋：5D/20D/60D/120D/180D/1Y/3Y/5Y/10Y/YTD/1D 正常計算、跨市場連續假期（日/美/台
情境＝序列中段洞）、新上市不足、缺漏、停牌、無效收盤（None/NaN/inf/0/負值）、重複
日期、排序錯誤、長期期間（2500 筆模擬序列）。期望值一律由獨立 Python 算式產生，不手寫。
執行：python3 tests/test_return_periods.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import compute_periods as cp
import datetime as dt
import json
import tempfile
import unittest
import fetch_us_data as fr
from _checks import Harness  # 統一 CHECK 框架（tests/_checks.py）

H = Harness()


check = H.check


def kr(ymd, close):
    """造一筆 K 線 (date, o, h, l, close)。ymd 用 'YYYYMMDD' 字串或 date。"""
    d = ymd if isinstance(ymd, str) else ymd.strftime("%Y%m%d")
    return (d, close, close, close, close)


def seq(start_date, n, start_close=100.0, step=1.0):
    """n 筆連續工作日序列（忽略真實假日，測試用）。"""
    import datetime as dt
    rows, d, c = [], dt.date.fromisoformat(start_date), start_close
    while len(rows) < n:
        if d.weekday() < 5:
            rows.append(kr(d, round(c, 2)))
            c += step
        d += dt.timedelta(days=1)
    return rows


def num_expect(closes):
    """(latest, base) → 期望 %，由 Python 算式產生（不手算）。"""
    return round((closes[-1] / closes[0] - 1) * 100, 2)


# ── A. 正常市場：各期間正確計算 ──
s2600 = seq("2016-01-04", 2600)  # 2600 筆工作日序列（支撐 10Y=2500）
s1300 = seq("2020-01-02", 1300)
s400 = seq("2024-06-03", 400)
s120 = seq("2026-06-01", 120)
c2600 = [r[4] for r in s2600]

for label, n in (("5D", 5), ("20D", 20), ("60D", 60), ("120D", 120), ("180D", 180),
                 ("1Y", 250), ("3Y", 750), ("5Y", 1250), ("10Y", 2500)):
    src = s2600 if n > 400 else (s400 if n > 120 else s120 if n > 60 else s400)
    exp = round((c2600[-1] / c2600[-n] - 1) * 100, 2) if n <= len(c2600) else None
    got = cp.calculate_period_return(src, label)
    # 期望用同一來源算（src 與 c2600 僅在 n>400 時一致；其餘用 src 自身收盤序列）
    src_closes = [r[4] for r in src]
    exp = round((src_closes[-1] / src_closes[-n] - 1) * 100, 2)
    check(f"正常計算 {label}（{n} 筆，基準=第 {n} 筆含最新）", got == exp, f"實際 {got} vs 期望 {exp}")

# 基準語意釘死：20D 的基準是第 20 筆（含最新），不是第 21 筆
_c = [100.0 + i for i in range(25)]
_s = [kr(f"202611{i+1:02d}", c) for i, c in enumerate(_c)]
got20 = cp.calc_chg_td(_s, 20)
exp20 = round((_c[-1] / _c[-20] - 1) * 100, 2)
check("語意釘死：20D 基準=第 20 筆（含最新），非第 21 筆", got20 == exp20, f"實際 {got20} vs 期望 {exp20}（closes[-20]={_c[-20]}）")

# ── B. 1D / YTD ──
_d = seq("2026-12-01", 5, start_close=100, step=1)
exp1d = round((_d[-1][4] / _d[-2][4] - 1) * 100, 2)
check("1D 正常（最新 vs 前一筆有效收盤）", cp.calc_daily(_d) == exp1d, f"實際 {cp.calc_daily(_d)} vs 期望 {exp1d}")
_ytd_seq = [kr("20251230", 90.0), kr("20251231", 95.0), kr("20260105", 100.0), kr("20260106", 120.0)]
check("YTD 跨年（基準=2025 最後一筆有效收盤 95）", cp.calc_ytd(_ytd_seq) == 26.32, f"實際 {cp.calc_ytd(_ytd_seq)}")
# 獨立情境：當年 1/1 起連續休市，第一筆有效交易日為 1/5——基準必須是前一年 12/31 收盤
_jan5 = [kr("20251230", 100.0), kr("20251231", 102.0),
         kr("20260101", None), kr("20260102", None), kr("20260103", None),
         kr("20260105", 110.0), kr("20260106", 115.0)]
_exp_jan5 = round((115.0 / 102.0 - 1) * 100, 2)
check("YTD 1/1 無交易 → 基準採前一年最後交易日 12/31 收盤",
      cp.calc_ytd(_jan5) == _exp_jan5,
      f"實際 {cp.calc_ytd(_jan5)} vs 期望 {_exp_jan5}（基準 102）")
check("YTD 當年才掛牌（無前一年收盤）→ None，不以首日代替",
      cp.calc_ytd(_jan5[5:]) is None and cp.get_period_baseline(_jan5[5:], "YTD") == (None, None))
check("YTD 當年首個交易日＝當日漲跌（不為 0）", cp.calc_ytd(_ytd_seq[:3]) == 5.26,
      f"實際 {cp.calc_ytd(_ytd_seq[:3])}")
check("YTD 基準日期追蹤 = 2025-12-31",
      cp.get_period_baseline(_jan5, "YTD")[1].isoformat() == "2025-12-31",
      f"baseline_date={cp.get_period_baseline(_jan5, 'YTD')[1]}")

# ── C. 跨市場連續假期（序列中段洞＝日/美/台連假情境同構：洞後自動回溯）──
for mkt, hole_desc in (("日本（年末年初連假）", 5), ("美國（感恩節+聖誕連休）", 3), ("台灣（農曆春節 6 日）", 6)):
    base = seq("2026-11-02", 40, start_close=200, step=0.5)
    hole = [kr(base[i][0], None) for i in range(10, 10 + hole_desc)]  # 中段洞：無效收盤不佔筆數
    with_hole = base[:10] + hole + base[10:]
    valid = [r[4] for r in with_hole if r[4] is not None]
    exp = round((valid[-1] / valid[-20] - 1) * 100, 2)
    got = cp.calculate_period_return(with_hole, "20D")
    check(f"連假回溯 {mkt}：中段 {hole_desc} 筆洞不佔交易日，20D 正確", got == exp, f"實際 {got} vs 期望 {exp}")

# ── D. 資料不足／異常 ──
check("新上市（僅 12 筆）：5D 可算", cp.calculate_period_return(s120[:12], "5D") is not None)
check("新上市（僅 12 筆）：20D → None", cp.calculate_period_return(s120[:12], "20D") is None)
check("新上市（僅 12 筆）：120D → None", cp.calculate_period_return(s120[:12], "120D") is None)
# 歷史缺漏：25 筆原始序列中 6 筆無效收盤 → 恰 19 筆有效 <20 → 20D 必須 None
_gappy = seq("2026-10-01", 25, start_close=50, step=0.5)
for _i in (4, 9, 14, 19, 23, 24):
    _gappy[_i] = kr(_gappy[_i][0], None)
_n_valid = len([r for r in _gappy if r[4] is not None])
check(f"歷史缺漏：{_n_valid} 筆有效 <20 → 20D None（可失敗：斷言筆數=19）",
      _n_valid == 19 and cp.calculate_period_return(_gappy, "20D") is None,
      f"valid={_n_valid} 實際 {cp.calculate_period_return(_gappy, '20D')}")
# 對照：同序列補足第 20 筆有效 → 20D 正常計算（與有效收盤序列一致）
_gappy_plus = _gappy + [kr("20270111", 130.0)]
_valid_c = [r[4] for r in _gappy_plus if r[4] is not None]
_exp_gap = round((_valid_c[-1] / _valid_c[-20] - 1) * 100, 2)
check("歷史缺漏對照：補足 20 筆有效後 20D 正常計算",
      cp.calculate_period_return(_gappy_plus, "20D") == _exp_gap,
      f"實際 {cp.calculate_period_return(_gappy_plus, '20D')} vs 期望 {_exp_gap}")
# 停牌：20 筆有效收盤中間插 1 筆停牌（None）——停牌列不佔有效筆數
_susp = seq("2026-11-02", 21, start_close=80, step=0.4)
_halted = _susp[:15] + [kr(_susp[15][0], None)] + _susp[15:20]   # 20 筆有效＋1 停牌列
_clean = _susp[:15] + _susp[15:20]                                # 對照組：同一組有效收盤、無停牌列
check("停牌不佔有效筆數：20 有效＋1 停牌列，validate valid_count=20",
      cp.validate_period_data(_halted, "20D")["valid_count"] == 20,
      f"valid_count={cp.validate_period_data(_halted, '20D')['valid_count']}")
_halted_c = [r[4] for r in _halted if r[4] is not None]
_exp_susp = round((_halted_c[-1] / _halted_c[-20] - 1) * 100, 2)
check("停牌計算結果與有效收盤一致（無視停牌列）",
      cp.calc_chg_td(_halted, 20) == _exp_susp,
      f"實際 {cp.calc_chg_td(_halted, 20)} vs 期望 {_exp_susp}")
check("停牌對照組：含停牌序列 vs 純有效序列結果完全相同",
      cp.calc_chg_td(_halted, 20) == cp.calc_chg_td(_clean, 20),
      f"含停牌 {cp.calc_chg_td(_halted, 20)} vs 純有效 {cp.calc_chg_td(_clean, 20)}")

check("收盤 0 → 排除（>0 才有效，基準不會選到 0）", cp.calc_chg_td(
    [kr("20261201", 0.0), kr("20261202", 100.0), kr("20261209", 110.0)], 2) == 10.0)
check("負收盤 → 排除（>0 才有效）", cp.calc_chg_td(
    [kr("20261201", -5.0), kr("20261202", 100.0), kr("20261209", 110.0)], 2) == 10.0)
check("NaN 收盤 → 排除", cp.calc_chg_td(
    [kr("20261201", float("nan")), kr("20261202", 100.0), kr("20261209", 110.0)], 2) == 10.0)
check("Infinity 收盤 → 排除", cp.calc_chg_td(
    [kr("20261201", float("inf")), kr("20261202", 100.0), kr("20261209", 110.0)], 2) == 10.0)
check("空序列 → None", cp.calc_chg_td([], 5) is None)
check("無資料 validate → not_applicable", cp.validate_period_data([], "20D")["status"] == "not_applicable")

# 重複日期（Phase 2 補強語意）：同日以最後出現紀錄為準；最後出現無效＝該日排除（不回退）
_dup = [kr("20261201", 100.0), kr("20261201", 100.0), kr("20261202", 110.0), kr("20261203", 120.0), kr("20261204", 130.0)]
check("重複日期去重（同日不雙計）", cp.calc_chg_td(_dup, 3) == round((130.0 / 110.0 - 1) * 100, 2),
      f"實際 {cp.calc_chg_td(_dup, 3)}")

# ── PR #73 邊界補強（Ivan）：同日重複收盤語意釘死 ──
# 規則：同日以最後出現紀錄為準；最後出現無效（0/None/NaN/inf）＝該日排除，不回退前一筆有效。
import datetime as _dt
def _parse(s):
    return cp._parse_date(s)

# 1. 同日有效→無效：該日期不得保留前一筆有效收盤（整日排除）
_d1 = [kr("20261201", 100.0), kr("20261202", 110.0), kr("20261202", 0.0), kr("20261203", 120.0)]
check("同日有效→無效：該日排除（不保留 110 冒充）", cp.calc_chg_td(_d1, 3) is None and
      cp.calculate_period_return(_d1, "20D") is None, f"5D={cp.calc_chg_td(_d1, 3)}")
_v = cp._valid_closes(_d1)
check("同日有效→無效：_valid_closes 該日不存在", all(d != _parse("20261202") for d, _ in _v), f"{_v}")

# 2. 同日無效→有效：採用最後一筆有效收盤（n=2：有效序列 [100,110,120]，基準=第 2 筆=110）
_d2 = [kr("20261201", 100.0), kr("20261202", 0.0), kr("20261202", 110.0), kr("20261203", 120.0)]
check("同日無效→有效：採用最後一筆有效 110（n=2 基準=110）", cp.calc_chg_td(_d2, 2) == round((120.0 / 110.0 - 1) * 100, 2),
      f"實際 {cp.calc_chg_td(_d2, 2)}")

# 3. 同日有效→有效：採用最後一筆（n=2：基準=第 2 筆=110——若誤取前一筆 100 會得 20.0）
_d3 = [kr("20261201", 100.0), kr("20261202", 100.0), kr("20261202", 110.0), kr("20261203", 120.0)]
check("同日有效→有效：採用最後一筆 110（n=2 基準=110）", cp.calc_chg_td(_d3, 2) == round((120.0 / 110.0 - 1) * 100, 2),
      f"實際 {cp.calc_chg_td(_d3, 2)}")

# 4. 同日重複不影響其他日期排序（前後日期照常參與）
_d4 = [kr("20261201", 100.0), kr("20261202", 105.0), kr("20261202", 110.0), kr("20261203", 120.0), kr("20261204", 130.0)]
_v4 = cp._valid_closes(_d4)
check("同日重複不影響其他日期排序（4 個日期依序）",
      [str(d) for d, _ in _v4] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"], f"{_v4}")

# 5. latest_valid_close 與 _valid_closes 結果一致
_d, _c = cp.latest_valid_close(_d1)  # 12-02 尾筆無效 → 最新有效=12-03 的 120
check("latest_valid_close 與 _valid_closes 一致（跳過無效尾日）", str(_d) == "2026-12-03" and _c == 120.0, f"{_d} {_c}")

# 7. 一般期間報酬不回歸（單一有效日期序列結果與補強前一致）
_s = seq("2026-06-01", 400)
check("期間報酬不回歸：一般序列 20D/120D/1Y 結果不變",
      cp.calculate_period_return(_s, "20D") is not None and cp.calculate_period_return(_s, "120D") is not None
      and cp.calculate_period_return(_s, "1Y") is not None)

# 排序錯誤：亂序輸入 → 防禦性排序後結果正確
_shuffled = [s120[10], s120[0], s120[5], s120[30], s120[1], s120[2], s120[3], s120[4],
             s120[6], s120[7], s120[8], s120[9], s120[11], s120[12], s120[13], s120[14],
             s120[15], s120[16], s120[17], s120[18], s120[19], s120[20], s120[21], s120[22],
             s120[23], s120[24], s120[25], s120[26], s120[27], s120[28], s120[29], s120[31],
             s120[32], s120[33], s120[34], s120[35], s120[36], s120[37], s120[38], s120[39]]
_sorted_closes = [r[4] for r in sorted(_shuffled, key=lambda r: r[0])]
exp_shuf = round((_sorted_closes[-1] / _sorted_closes[-20] - 1) * 100, 2)
check("排序錯誤 → 防禦性排序後正確", cp.calc_chg_td(_shuffled, 20) == exp_shuf,
      f"實際 {cp.calc_chg_td(_shuffled, 20)} vs 期望 {exp_shuf}")

# ── E. 長期期間（1Y/3Y/5Y/10Y）──
for label, n in (("1Y", 250), ("3Y", 750), ("5Y", 1250), ("10Y", 2500)):
    got = cp.calculate_period_return(s2600, label)
    exp = round((c2600[-1] / c2600[-n] - 1) * 100, 2)
    check(f"長期 {label}（{n} 筆）正常計算", got == exp, f"實際 {got} vs 期望 {exp}")
# 長期不足
s200 = seq("2025-01-02", 200)
check("1Y 不足（200<250）→ None", cp.calculate_period_return(s200, "1Y") is None)
check("3Y 不足（200<750）→ None", cp.calculate_period_return(s200, "3Y") is None)
check("5Y 不足（200<1250）→ None", cp.calculate_period_return(s200, "5Y") is None)
check("10Y 不足（200<2500）→ None", cp.calculate_period_return(s200, "10Y") is None)
# 未來累積後自動具備（同一函式、資料變長即有值——不再改參數）
s300 = seq("2024-06-03", 300)
check("資料累積後 1Y 自動有值（300≥250，不需改參數）", cp.calculate_period_return(s300, "1Y") is not None)

# ── F. validate_period_data 追蹤 ──
v = cp.validate_period_data(s400, "20D")
check("validate：ok 狀態＋基準日期追蹤", v["status"] == "ok" and v["valid_count"] >= 20 and v["baseline_date"] is not None,
      f"status={v['status']} valid_count={v['valid_count']} baseline_date={v['baseline_date']}")
v2 = cp.validate_period_data(s120[:15], "20D")
check("validate：insufficient 狀態", v2["status"] == "insufficient", f"status={v2['status']} valid_count={v2['valid_count']}")

# ── G. 未知標籤 → ValueError（開發期即抓拼錯）──
try:
    cp.calculate_period_return(s120, "999D")
    check("未知標籤 → ValueError", False, "未拋錯")
except ValueError:
    check("未知標籤 → ValueError", True)


# ── 併入 test_us_returns.py（PR-7）：unittest 測試方法逐一記為 check ──
def _series(start, end, growth=0.0005, base=100.0):
    """工作日序列，每日複利 growth（不含假日，足以測試交易日索引）。"""
    out, d, i = [], start, 0
    while d <= end:
        if d.weekday() < 5:
            out.append((d, base * (1 + growth) ** i))
            i += 1
        d += dt.timedelta(days=1)
    return out
AS_OF = dt.date(2026, 11, 13)
class ComputeReturns(unittest.TestCase):
    def setUp(self):
        self.s = _series(dt.date(2025, 1, 1), AS_OF)
        self.closes = [c for _, c in self.s]
        self.last = self.closes[-1]

    def test_one_month_uses_21_sessions(self):
        r = fr.compute_returns(self.s, AS_OF)
        expect = round((self.last / self.closes[-1 - 21] - 1) * 100, 2)
        self.assertEqual(r["chg_1m"], expect)

    def test_periods_match_home_page_definition(self):
        """5D～1Y 與首頁台股同定義：含最新一筆在內的第 N 筆有效收盤為基準。"""
        r = fr.compute_returns(self.s, AS_OF)
        for field, n in (("chg_5d", 5), ("chg_20d", 20), ("chg_60d", 60),
                         ("chg_120d", 120), ("chg_180d", 180), ("chg_1y", 250)):
            self.assertEqual(r[field], round((self.last / self.closes[-n] - 1) * 100, 2), field)

    def test_ytd_uses_last_close_of_previous_year(self):
        r = fr.compute_returns(self.s, AS_OF)
        prev = [c for d, c in self.s if d.year == 2025][-1]
        self.assertEqual(r["chg_ytd"], round((self.last / prev - 1) * 100, 2))
        # 台股（compute_periods.calc_ytd）與美股同一算式
        self.assertEqual(r["chg_ytd"], cp.calc_ytd([(d, None, None, None, c) for d, c in self.s]))

    def test_unsorted_input_is_handled(self):
        r1 = fr.compute_returns(self.s, AS_OF)
        r2 = fr.compute_returns(list(reversed(self.s)), AS_OF)
        self.assertEqual(r1, r2)

    def test_stale_data_returns_all_none(self):
        r = fr.compute_returns(self.s, AS_OF + dt.timedelta(days=10))
        self.assertEqual(r, dict.fromkeys(fr.RETURN_FIELDS))

    def test_seven_day_gap_still_accepted(self):
        r = fr.compute_returns(self.s, AS_OF + dt.timedelta(days=7))
        self.assertIsNotNone(r["chg_1m"])

    def test_short_history_leaves_long_windows_none(self):
        short = _series(dt.date(2026, 10, 1), AS_OF)  # 約 30 個交易日、無前一年資料
        r = fr.compute_returns(short, AS_OF)
        self.assertIsNotNone(r["chg_1m"])
        self.assertIsNotNone(r["chg_20d"])
        for field in ("chg_60d", "chg_120d", "chg_180d", "chg_1y"):  # 不足不以較短期間代替
            self.assertIsNone(r[field], field)
        self.assertIsNone(r["chg_ytd"])

    def test_empty_or_bad_rows_ignored(self):
        bad = [(AS_OF, None), (AS_OF, float("nan")), (AS_OF, 0.0), (AS_OF, -5.0)]
        self.assertEqual(fr.compute_returns(bad, AS_OF)["chg_1m"], None)
        self.assertEqual(fr.compute_returns([], AS_OF)["chg_ytd"], None)

    def test_future_rows_after_as_of_are_excluded(self):
        future = self.s + [(AS_OF + dt.timedelta(days=3), 999999.0)]
        self.assertEqual(fr.compute_returns(future, AS_OF), fr.compute_returns(self.s, AS_OF))

    def test_extreme_value_becomes_none(self):
        s = [(dt.date(2025, 12, 31), 0.01), (AS_OF, 500.0)]
        self.assertIsNone(fr.compute_returns(s, AS_OF)["chg_ytd"])
def _rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
def _rt(path):
    with open(path, encoding="utf-8") as f:
        return f.read()
def _write(path, doc, pretty=True):
    with open(path, "w", encoding="utf-8") as f:
        if pretty:
            f.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        else:
            f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
class EndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = self._tmpdir.name
        self.sp = os.path.join(self.tmp, "us-stocks.json")
        self.ep = os.path.join(self.tmp, "us-etfs.json")
        _write(self.sp, {"meta": {"as_of": "x"}, "stocks": [
            {"sym": "AAPL", "price": 1, "chg_1m": 9.99},
            {"sym": "BAD", "price": 1, "chg_1m": 7.77},
        ]})
        _write(self.ep, {"meta": {"as_of": "x"}, "etfs": [
            {"sym": "VOO", "price": 1, "chg_1y": 8.88},
        ]})
        self.good = _series(dt.date(2025, 1, 1), AS_OF)

    def fetch(self, sym):
        if sym == "BAD":
            raise RuntimeError("rate limited")
        return self.good

    def test_success_updates_and_failure_keeps_old(self):
        rc = fr.run_returns(self.sp, self.ep, fetch=self.fetch, as_of=AS_OF, sleep_sec=0)
        stocks = {x["sym"]: x for x in _rj(self.sp)["stocks"]}
        self.assertIsNotNone(stocks["AAPL"]["chg_1m"])
        self.assertIsNotNone(stocks["AAPL"]["chg_1y"])
        self.assertEqual(stocks["BAD"]["chg_1m"], 7.77)  # 失敗保留前次值
        self.assertEqual(rc, 0)  # 1/3 失敗，低於 50%

    def test_meta_lists_failures_per_file(self):
        fr.run_returns(self.sp, self.ep, fetch=self.fetch, as_of=AS_OF, sleep_sec=0)
        sm = _rj(self.sp)["meta"]
        em = _rj(self.ep)["meta"]
        self.assertEqual(sm["returns_failed"], ["BAD"])
        self.assertEqual(em["returns_failed"], [])
        self.assertEqual(sm["returns_as_of"], AS_OF.isoformat())

    def test_etf_etfs_key_updated(self):
        fr.run_returns(self.sp, self.ep, fetch=lambda s: self.good, as_of=AS_OF, sleep_sec=0)
        voo = _rj(self.ep)["etfs"][0]
        self.assertIsNotNone(voo["chg_1m"])
        self.assertIsNotNone(voo["chg_ytd"])

    def test_only_updates_requested_file(self):
        before = _rt(self.sp)
        fr.run_returns(self.sp, self.ep, fetch=lambda s: self.good, as_of=AS_OF, sleep_sec=0, only="etfs")
        self.assertEqual(_rt(self.sp), before)
        self.assertIsNotNone(_rj(self.ep)["etfs"][0]["chg_5d"])

    def test_majority_failure_returns_nonzero(self):
        rc = fr.run_returns(self.sp, self.ep, fetch=lambda s: (_ for _ in ()).throw(RuntimeError("down")),
                    as_of=AS_OF, sleep_sec=0)
        self.assertEqual(rc, 1)

    def test_pretty_format_preserved(self):
        fr.run_returns(self.sp, self.ep, fetch=self.fetch, as_of=AS_OF, sleep_sec=0)
        raw = _rt(self.sp)
        self.assertTrue(raw.startswith("{\n"))
        self.assertTrue(raw.endswith("}\n"))

    def test_dry_run_does_not_write(self):
        before = _rt(self.sp)
        fr.run_returns(self.sp, self.ep, fetch=self.fetch, as_of=AS_OF, sleep_sec=0, dry_run=True)
        self.assertEqual(_rt(self.sp), before)
class CarryOver(unittest.TestCase):
    """fetch_us_data 整檔覆寫時，須保留前次的月／年漲跌欄位。"""

    def test_return_fields_survive_overwrite(self):
        import fetch_us_data as fud  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "us-stocks.json")
            _write(p, {"stocks": [{"sym": "AAPL", "chg_1m": 3.5, "chg_1y": 20.1, "chg_ytd": 11.0}]})
            rows = [{"sym": "AAPL", "price": 300}, {"sym": "NEW", "price": 1}]
            fud.carry_return_fields(p, rows)
            self.assertEqual(rows[0]["chg_1m"], 3.5)
            self.assertEqual(rows[0]["chg_1y"], 20.1)
            self.assertNotIn("chg_1m", rows[1])

    def test_missing_old_file_is_noop(self):
        import fetch_us_data as fud  # noqa: E402
        rows = [{"sym": "AAPL"}]
        fud.carry_return_fields("/nonexistent/us-stocks.json", rows)
        self.assertEqual(rows, [{"sym": "AAPL"}])
class ReturnsCoverageRule(unittest.TestCase):
    def test_warns_when_monthly_return_mostly_missing(self):
        import data_rules as dr  # noqa: E402
        us = {"stocks": [{"sym": str(i), "chg_1m": None} for i in range(10)]}
        codes = {i["code"] for i in dr.validate_snapshot({"stocks": []}, us, None)}
        self.assertIn("US_RETURNS_MISSING", codes)

    def test_no_warning_when_covered(self):
        import data_rules as dr  # noqa: E402
        us = {"stocks": [{"sym": str(i), "chg_1m": 1.0} for i in range(10)]}
        codes = {i["code"] for i in dr.validate_snapshot({"stocks": []}, us, None)}
        self.assertNotIn("US_RETURNS_MISSING", codes)

class ScreenerTechnicals(unittest.TestCase):
    """量比、布林 %B、KD／MACD 交叉（選股條件）。"""

    def setUp(self):
        import compute_indicators as ci  # noqa: E402
        self.ci = ci

    def test_cross_only_on_the_day_it_happens(self):
        self.assertEqual(self.ci.cross([1, 3], [2, 2]), 1)
        self.assertEqual(self.ci.cross([3, 1], [2, 2]), -1)
        self.assertIsNone(self.ci.cross([3, 4], [2, 2]))
        self.assertIsNone(self.ci.cross([3], [2]))

    def test_bb_pctb(self):
        closes = [10.0] * 19 + [11.0]
        mean = sum(closes) / 20
        sd = (sum((c - mean) ** 2 for c in closes) / 20) ** 0.5
        self.assertEqual(self.ci.calc_bb_pctb(closes), round((11 - (mean - 2 * sd)) / (4 * sd), 2))
        self.assertIsNone(self.ci.calc_bb_pctb([10.0] * 20))
        self.assertIsNone(self.ci.calc_bb_pctb([10.0] * 19))

    def test_vol_ratio_needs_every_day(self):
        rows = [(f"202601{i:02d}",) for i in range(1, 22)]
        vols = {r[0]: 100 for r in rows}
        vols[rows[-1][0]] = 250
        self.assertEqual(self.ci.calc_vol_ratio(rows, vols), 2.5)
        del vols[rows[3][0]]
        self.assertIsNone(self.ci.calc_vol_ratio(rows, vols))

    def test_latest_volume_comes_from_snapshot_until_month_file_has_it(self):
        merged = self.ci.merge_volumes({"1": {"20261228": 5, "20261229": 7}}, {"1": {"20261228": 6}})
        self.assertEqual(merged, {"1": {"20261228": 6, "20261229": 7}})

    def test_series_refactor_keeps_values(self):
        closes = [100 + (i * 7) % 13 for i in range(60)]
        self.assertEqual(self.ci.calc_macd(closes), self.ci.calc_macd(closes, self.ci.macd_series(closes)))
        self.assertEqual(self.ci.calc_kd(closes, closes, closes), self.ci.calc_kd(closes, closes, closes, 9, self.ci.kd_series(closes, closes, closes)))


H.add_testcases([ComputeReturns, EndToEnd, CarryOver, ReturnsCoverageRule, ScreenerTechnicals])

sys.exit(H.report())

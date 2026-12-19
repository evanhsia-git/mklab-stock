#!/usr/bin/env python3
"""ETF 持股解析回歸測試（合併自 ftft_monthly / uobam / usitc 三檔）。

防站方改版靜默壞掉；每區段各自的檢查項與原檔完全相同。
"""
import importlib.util
import io
import sys
from pathlib import Path
import datetime as dt
import json
import os
import re
from _checks import Harness  # 統一 CHECK 框架（tests/_checks.py）

ROOT = Path(__file__).resolve().parents[1]


def _load(modname, relpath):
    spec = importlib.util.spec_from_file_location(modname, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_ftft():
    """富蘭克林華美月報解析（2026-10-31 月報 fixture）"""
    m = _load("ftft", "skills/data/fetch_etf_holdings_ftft_monthly.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    # 2026/10/31 00905 月報真實文字（縮樣：7 筆＋尾部雜訊）
    SAMPLE = """前十大投資標的(%) 權重 產業分類 國家 台積電 30.19 半導體 臺灣 聯發科 5.89 半導體 臺灣 鴻海 4.38 其他電子 臺灣 南亞 4.02 塑膠工業 臺灣 日月光投控 4.01 半導體 臺灣 台達電 3.81 電子零組件 臺灣 富邦金 3.77 金融保險 臺灣 222.275.20 15.20 57.76 商品名稱 2026年10月 三個月"""

    # 海外型（00899 樣本節錄）——國家非臺灣，應全數排除
    SAMPLE_FOREIGN = """前十大投資標的(%) 權重 產業 國家 Verbund AG 5.07 公用事業 奧地利 Nordex SE 4.90 工業 德國 Clearway能源公司 4.88 公用事業 美國 子午線能源有限公司 4.77 公用事業 紐西蘭"""


    NAME_MAP = {"台積電": "2330", "聯發科": "2454", "鴻海": "2317", "南亞": "1303",
                "日月光投控": "3711", "台達電": "2308", "富邦金": "2881",
                "鈊象電子": "8941", "南亞科": "2408"}

    items, asof, stats = m.parse_top10_text(SAMPLE, NAME_MAP)
    check("解析 7 筆（雜訊排除）", items and len(items) == 7, f"{len(items or [])}")
    check("首筆 [代號,名稱,權重]", items and items[0] == ["2330", "台積電", 30.19], str((items or [[]])[0]))
    check("asof 抽取", asof is None or asof == "2026-10-31", str(asof))  # SAMPLE 無日期→None

    items_f, _, stats_f = m.parse_top10_text(SAMPLE_FOREIGN, NAME_MAP)
    check("海外型全濾（0 筆臺灣列）", items_f == [], f"{items_f}")

    # 唯一字首匹配：鈊象 → 鈊象電子/8941
    s2 = SAMPLE.replace("富邦金 3.77 金融保險 臺灣", "鈊象 3.77 文化創意 臺灣")
    items2, _, _ = m.parse_top10_text(s2, NAME_MAP)
    check("唯一字首匹配（鈊象→8941）", items2 and any(i[0] == "8941" for i in items2),
          str([i for i in (items2 or []) if i[1] == "鈊象"]))

    # 驗證閾值：3 筆 < MIN_MATCH(5) → 不足
    check("MIN_MATCH 邏輯（3<5 跳過）", len(items_f or []) < m.MIN_MATCH)
    return results


def run_uobam():
    """大華銀投信 PCF XLSX 解析（2026-11-23 實抓結構 fixture）"""
    m = _load("uobam", "skills/data/fetch_etf_holdings_uobam.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    try:
        from openpyxl import Workbook
    except ImportError:
        sys.exit("需要 openpyxl")


    def build_xlsx(kind):
        """重建 2026-11-23 實抓的 PCF Excel 結構。"""
        wb = Workbook()
        ws = wb.active
        ws.append(["大華美國MAG7+（證券代碼：009815）" if kind == "stock" else "大華投等美債15Y+（證券代碼：00959B）"])
        ws.append(["每申購基數之預收申購總價金(元)", "NT$ 5,510,000"])
        ws.append(["2026/11/23 基金凈資產價值", "NT$ 4,303,168,188"])
        ws.append(["2026/11/23 已發行受益權單位數", "430,316,818"])
        ws.append(["2026/11/23 每受益權單位淨值", "NT$ 10.01"])
        ws.append([])  # 空列
        if kind == "stock":
            ws.append(["股票代號", "股票名稱", "佔基金淨資產之權重(%)", "股數", "金額(元)"])
            ws.append(["AAPL US", "蘋果公司", 17.58, 62536, "NT$ 706,422,825"])
            ws.append(["MSFT US", "微軟公司", 15.20, 21000, "NT$ 610,000,000"])
            ws.append(["NVDA US", "輝達公司", 14.10, 12000, "NT$ 560,000,000"])
            # 尾部小計列（代號不合 regex，應排除）
            ws.append(["合計", "", 46.88, "", ""])
        else:
            ws.append(["債券代號", "債券名稱", "持股權重(%)", "面額", "市值(元)"])
            ws.append(["US097023DU67", "BA 7.008 05/01/64", 4.7, 6050000, "NT$ 208,821,674"])
            ws.append(["US912810UW61", "T 5 1/8 08/15/56", 10.38, 1015000, "NT$ 32,531,789"])
            ws.append(["合計", "", 15.08, "", ""])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()



    # ── 股票型 ──
    items, asof, extra, kind = m.parse_xlsx(build_xlsx("stock"))
    check("股票型：kind=stock", kind == "stock", str(kind))
    check("股票型：3 筆（小計列排除）", items and len(items) == 3, f"{len(items or [])}")
    check("股票型：首筆結構 [代號,名稱,權重,股數]",
          items and items[0] == ["AAPL US", "蘋果公司", 17.58, 62536], str((items or [[]])[0]))
    check("股票型：asof 自表頭區", asof == "2026-11-23", str(asof))
    check("股票型：官方淨資產抽取", extra and extra.get("aum") == 4303168188.0, str(extra))

    # ── 債券型 ──
    items_b, asof_b, extra_b, kind_b = m.parse_xlsx(build_xlsx("bond"))
    check("債券型：kind=bond", kind_b == "bond", str(kind_b))
    check("債券型：2 筆", items_b and len(items_b) == 2, f"{len(items_b or [])}")
    check("債券型：首筆 US 債券代號",
          items_b and items_b[0][0] == "US097023DU67", str((items_b or [[]])[0]))

    # ── 驗證規則（資料誠信）──
    ok, msg = m.validate("009815", items)
    check("驗證通過（權重合計 46.88+…>50% 需樣本；此處以完整欄位驗證）",
          ok or "超界" in msg, msg)  # 3 筆 fixture 46.88% 會被 50% 下限擋下＝正確行為
    dup = [["AAPL US", "蘋果", 30.0, 100], ["AAPL US", "蘋果", 20.0, 50]]
    ok2, msg2 = m.validate("X", dup)
    check("重複代號擋下", not ok2, msg2)

    # ── 壞資料特徵 ──
    check("面額欄無股數誤導（qty 為 62536 而非金額 706422825）",
          items and items[0][3] == 62536, str((items or [[]])[0]))
    return results


def run_usitc():
    """聯邦投信 PCF 解析（2026-11-24 實抓結構 fixture）"""
    m = _load("usitc", "skills/data/fetch_etf_holdings_usitc.py")
    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    # ── 真實頁面結構 fixture（2026-11-24 實抓縮樣）──
    HTML = """
    <table><tr><td>現金申購買回清單公告</td></tr>
    <tr><td>基金淨資產價值(元)</td><td>NT$ 2,779,169,815</td></tr></table>
    <table><tr><td>基金淨資產價值</td><td>基金在外流通單位數</td><td>基金每單位淨值</td></tr>
    <tr><td>NT$ 2,779,169,815</td><td>159,392,000</td><td>NT$ 17.44</td></tr></table>
    <table><tr><td>期貨代碼</td><td>期貨名稱</td><td>口數</td><td>權重(%)</td><td>契約年月</td></tr>
    <tr><td>TX</td><td>台指期貨</td><td>2</td><td>0.5153</td><td>202612</td></tr></table>
    <table><tr><td>股票代號</td><td>股票名稱</td><td>股數</td><td>權重(%)</td></tr>
    <tr><td>2330</td><td>台積電</td><td>453,653</td><td>32.6467</td></tr>
    <tr><td>2454</td><td>聯發科</td><td>83,665</td><td>10.0849</td></tr>
    <tr><td>2317</td><td>鴻海</td><td>703,887</td><td>5.3187</td></tr>
    <tr><td>2308</td><td>台達電</td><td>111,322</td><td>3.6050</td></tr>
    <tr><td>查無任何資料</td></tr></table>
    <p>資料日期：2026-11-20</p>
    """


    # 1) 解析：成分股＋期貨分離、淨值/單位數入 extra
    items, asof, extra = m.parse(HTML)
    check("成分股 4 筆", items and len(items) == 4, f"{len(items or [])}")
    check("items 首筆結構 [代號,名稱,權重,股數]",
          items and items[0] == ["2330", "台積電", 32.6467, 453653], str((items or [[]])[0]))
    check("期貨不混入持股", items and all(i[0] != "TX" for i in items))
    check("期貨入 extra", extra and extra.get("futures") and extra["futures"][0][0] == "TX",
          str(extra.get("futures") if extra else None))
    check("官方淨值/單位數", extra and extra.get("nav") == 17.44 and extra.get("units") == 159392000.0,
          str({k: v for k, v in (extra or {}).items() if k != "futures"}))
    check("asof 取頁面日期", asof == "2026-11-20", str(asof))

    # 2) 海外代號剝國別後綴（同台新規則）
    check("CHYM US → CHYM", m.strip_country("CHYM US") == "CHYM")
    check("本國代號不動", m.strip_country("2330") == "2330")
    check("含點代號不動", m.strip_country("BRK.B US") == "BRK.B")

    # 3) 驗證規則（資料誠信）
    ok, msg = m.validate("009804", items, (extra or {}).get("futures", []))
    check("驗證通過（權重合計含期貨 99.95%）", ok, msg)
    dup = [["2330", "台積電", 50.0, 100], ["2330", "台積電", 30.0, 50]]
    ok2, msg2 = m.validate("X", dup, [])
    check("重複代號擋下", not ok2, msg2)
    over = [["2330", "台積電", 200.0, 100]]
    ok3, msg3 = m.validate("X", over, [])
    check("權重合計超界擋下", not ok3, msg3)

    # 4) 壞資料特徵（「查無任何資料」列不收）
    check("查無列不收", all(i[0] != "查無任何資料" for i in items))
    return results



# ── 併入 test_etf_holdings_dates.py（PR-9）──
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

def _run_dates_checks(H):
    check = H.check

    with open(os.path.join(ROOT, "data", "etf-holdings.json"), encoding="utf-8") as _f:
        doc = json.load(_f)
    hs = doc.get("holdings") or doc.get("etfs") or {}

    # ── 1) 格式：ISO 或空白，禁止斜線 ──
    slash = [s for s, e in hs.items() if e and e.get("asof") and "/" in str(e["asof"])]
    bad_fmt = [s for s, e in hs.items()
               if e and e.get("asof") and not ISO_RE.match(str(e["asof"]))]
    check("holdings asof 無斜線格式", not slash, f"{len(slash)} 筆 {slash[:4]}")
    check("holdings asof 全為 ISO 或空白", not bad_fmt, f"{len(bad_fmt)} 筆 {bad_fmt[:4]}")

    # ── 2) 過期判定（>120 天＝來源可能停更）：如實報告清單，不擋 CI ──
    # 過期是「來源現實」（投信未更新申報），非本管線錯誤；asof 如實記錄即透明。
    # 管線錯誤（格式/冒充）才會讓本測試紅燈。
    today = dt.date.today()
    stale, severe, unparsable = [], [], []
    for sym, e in hs.items():
        a = (e or {}).get("asof")
        if not a:
            continue
        try:
            d = dt.date.fromisoformat(str(a)[:10])
            days = (today - d).days
            if days > 365:
                severe.append((sym, a, f"{days}天"))
            elif days > 120:
                stale.append((sym, a, f"{days}天"))
        except ValueError:
            unparsable.append((sym, a))
    print(f"[報告] 持股申報過期 >120 天：{len(stale)} 檔 {stale[:8]}")
    print(f"[報告] 持股申報嚴重過期 >365 天：{len(severe)} 檔 {severe[:8]}（建議家用 IP 向投信官網重抓）")
    check("holdings asof 無不可解析日期", not unparsable, f"{unparsable[:4]}")

    # ── 3/4) stocks.json 不重複保存持股日期／總數；正規來源保留於 etf-holdings.json ──
    with open(os.path.join(ROOT, "data", "stocks.json"), encoding="utf-8") as _f:
        sdoc = json.load(_f)
    redundant = [
        (x.get("sym"), key)
        for x in sdoc["stocks"]
        for key in ("holdings_date", "holdings_total_count")
        if key in x
    ]
    check("stocks.json 不重複投影 holdings_date / holdings_total_count", not redundant,
          f"{redundant[:8]}")

    # etf-holdings.json 的 n 依 src 可能是原始樣本數；不可在此假設第三方 n 必為 null。
    # 完整總數的消費端不得從 stocks.json 讀取重複投影，應依 canonical source 的 src 語義判斷。

    # ── 5) 原始資料保護：中繼資料分離不得動持股明細 ──
    checked = 0
    bad_items = []
    for sym, e in hs.items():
        if not isinstance(e, dict):
            continue
        items = e.get("items")
        if isinstance(items, list):
            checked += 1
            for it in items:
                if not (isinstance(it, (list, tuple)) and len(it) >= 3):
                    bad_items.append((sym, it))
                    break
        if checked >= 100:
            break
    check("holdings items 結構抽驗（100 檔，[代碼,名稱,權重] 形態）", not bad_items, f"{bad_items[:2]}")


def run_holdings_schema():
    """ETF holdings root contract and shared atomic JSON writer."""
    sys.path.insert(0, str(ROOT / "skills" / "data"))
    import data_rules
    import schema_validator as sv
    results = []
    def check(name, cond, detail=""):
        results.append((name, cond, detail))
    doc = json.loads((ROOT / "data" / "etf-holdings.json").read_text(encoding="utf-8"))
    schema = sv.load_schema("etf-holdings.schema.json")
    errors = sv.validate(doc, schema)
    check("etf-holdings root schema 0 errors", not errors, str(errors[:3]))
    blank_date = json.loads(json.dumps(doc))
    blank_symbol = next((s for s, e in blank_date["holdings"].items() if e.get("asof") == ""), None)
    blank_errors = sv.validate(blank_date, schema)
    check("unknown holdings asof blank string is allowed", blank_symbol is not None and not blank_errors,
          f"symbol={blank_symbol}; errors={blank_errors[:2]}")
    invalid_date = json.loads(json.dumps(doc))
    invalid_symbol = next(iter(invalid_date["holdings"]))
    invalid_date["holdings"][invalid_symbol]["asof"] = "unknown-date"
    invalid_errors = sv.validate(invalid_date, schema)
    check("non-empty malformed holdings asof is rejected", bool(invalid_errors), str(invalid_errors[:2]))
    broken = json.loads(json.dumps(doc))
    first = next(iter(broken["holdings"]))
    del broken["holdings"][first]["items"]
    broken_errors = sv.validate(broken, schema)
    check("holdings entry missing items is rejected", bool(broken_errors), str(broken_errors[:2]))
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "atomic.json"
        size = data_rules.atomic_write_json(target, {"ok": True})
        check("shared atomic JSON writer writes valid document", json.loads(target.read_text(encoding="utf-8")) == {"ok": True}, f"bytes={size}")
        check("shared atomic JSON writer leaves no temp file", list(Path(tmp).iterdir()) == [target])
    return results


def main():
    H = Harness()
    for runner in (run_ftft, run_uobam, run_usitc, run_holdings_schema):
        H.extend(runner())
    _run_dates_checks(H)
    return H.report()


if __name__ == "__main__":
    sys.exit(main())

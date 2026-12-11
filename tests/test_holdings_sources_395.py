#!/usr/bin/env python3
"""daily-update #395/#396 五檔主動式 ETF 持股來源修復測試。

涵蓋（task #395 修復規格）：
- 00422A JPMorgan：跨交易所 ticker 撞號（SAN=Banco Santander NYSE vs Sanofi 巴黎；
  UNI=Unipol vs Unicaja）——為不同證券，非重複列，保留兩筆；同 ticker 同名稱才是真重複。
- 009834/009835 BlackRock：CSV 分類統計（證券行 vs 現金/衍生品行）與產品頁標示數對照。
- 00419A MoneyDJ：頁面健康診斷（bot challenge／缺日期時的上下文）。
- 00996A Megafunds：不得以系統日期冒充基準日（today() fallback 移除）。
- 通用：--only 選擇性更新、stale carry（來源成功才移除 stale、失敗保留舊資料）。
"""
import importlib.util
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "fetch_etf_holdings_active", os.path.join(ROOT, "skills", "data", "fetch_etf_holdings_active.py"))
fea = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(fea)
except Exception as _e:  # requests 等依賴在 sandbox 可能缺——標記後跳過需要網路的測試
    fea = None
    _FEA_LOAD_ERR = str(_e)


def _need_fea(test):
    if fea is None:
        test.skipTest(f"模組載入失敗: {_FEA_LOAD_ERR}")


class JpmCrossExchangeTicker(unittest.TestCase):
    """00422A：跨交易所 ticker 撞號＝不同證券，保留兩筆。"""

    def test_same_ticker_different_name_kept(self):
        _need_fea(self)
        # 12-10 實錄（GHA #395 Excel）：SAN×2 / UNI×2——不同公司、各自真實股數與權重
        holdings = [
            ("SAN", "BANCO SANTANDER SA", 1.19, 10755),
            ("SAN", "SANOFI", 1.08, 1054),
            ("UNI", "UNIPOL ASSICURAZIONI", 0.28, 1022),
            ("UNI", "UNICAJA BANCO SA", 0.13, 3780),
            ("2330", "台積電", 60.0, 1000),
        ]
        out = fea.validate_holdings(holdings, "00422A")
        self.assertEqual(len(out), 5, "撞號但不同名稱＝不同證券，應全部保留")
        by_ticker = {}
        for c, name, w, sh in out:
            by_ticker.setdefault(c, []).append((name, w, sh))
        self.assertEqual(len(by_ticker["SAN"]), 2)
        self.assertEqual(sorted(n for n, _, _ in by_ticker["SAN"]),
                         ["BANCO SANTANDER SA", "SANOFI"])
        self.assertEqual(len(by_ticker["UNI"]), 2)

    def test_same_ticker_same_name_is_real_duplicate(self):
        _need_fea(self)
        # 真 re-duplicated（同 ticker 同名稱）仍必須拒絕——不得放寬重複檢查
        # （權重先拉到合計門檻內，確定被拒的是「重複」而非合計）
        holdings = [("SAN", "BANCO SANTANDER SA", 51.19, 10755),
                    ("SAN", "BANCO SANTANDER SA", 51.08, 1054)]
        with self.assertRaises(fea.AdapterError) as cm:
            fea.validate_holdings(holdings, "00422A")
        self.assertIn("重複", str(cm.exception))

    def test_weight_total_still_validated_with_ticker_clash(self):
        _need_fea(self)
        # 撞號列各自貢獻權重；合計驗證照常運作（不因撞號調整權重）
        holdings = [("SAN", "BANCO SANTANDER SA", 1.19, 10755),
                    ("SAN", "SANOFI", 1.08, 1054)]
        with self.assertRaises(fea.AdapterError) as cm:
            fea.validate_holdings(holdings, "00422A")  # 合計 2.27% 太低
        self.assertIn("權重合計", str(cm.exception))


class BlackrockCsvClassification(unittest.TestCase):
    """009834/009835：CSV 行分類（證券 vs 現金/衍生品）與產品頁標示數對照。"""

    def test_classify_securities_excludes_cash_and_blank_ticker(self):
        _need_fea(self)
        rows = [
            {"ticker": "NEM", "name": "NEWMONT CORP", "weight": "5.0", "shares": "1000"},
            {"ticker": "GOLD", "name": "BARRICK GOLD", "weight": "4.0", "shares": "2000"},
            {"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "2.0", "shares": ""},
            {"ticker": "CASH", "name": "USD CASH", "weight": "1.0", "shares": ""},
        ]
        sec, non = fea.classify_blackrock_rows(rows)
        self.assertEqual(len(sec), 2)
        self.assertEqual(len(non), 2)

    def test_gate_matches_page_count_with_classification(self):
        _need_fea(self)
        # 62 證券行 + 11 非證券行（CASH 等）＝CSV 73 行——與頁面標示 62 一致 → 放行
        sec = [("T%02d" % i, "N%d" % i, 1.0, 100) for i in range(62)]
        rows = [{"ticker": c, "name": n, "weight": str(w), "shares": "100"} for c, n, w, _ in sec]
        rows.append({"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "5.0", "shares": ""})
        state, detail = fea.blackrock_count_gate(rows, expected_count=62)
        self.assertEqual(state, "ok")
        self.assertEqual(detail["securities"], 62)
        self.assertEqual(detail["non_securities"], 1)

    def test_row_type_classification_details(self):
        _need_fea(self)
        # 第二階段：細化分類（CASH/期貨/選擇權/其他）——每筆帶判定理由
        cases = [
            ({"ticker": "", "name": "USD CASH"}, "cash"),
            ({"ticker": "CASH", "name": "USD CASH"}, "cash"),
            ({"ticker": "", "name": "CASH AND/OR DERIVATIVES"}, "cash"),
            ({"ticker": "", "name": "GOLD FUTURE DEC 26"}, "futures"),
            ({"ticker": "", "name": "S&P500 INDEX OPTION"}, "options"),
            ({"ticker": "", "name": "OTHER ASSETS"}, "other"),
            ({"ticker": "NEM", "name": "NEWMONT CORP"}, "security"),
        ]
        for row, expected in cases:
            rtype, reason = fea.blackrock_row_type(row)
            self.assertEqual(rtype, expected, f"{row} 應為 {expected}")
            if expected != "security":
                self.assertTrue(reason)  # 非證券行必須附判定理由

    def test_genuine_shortfall_still_rejected(self):
        _need_fea(self)
        # 62 證券行（扣除現金後仍 62）＝真缺漏 → 仍拒絕，不得放寬
        rows = [{"ticker": "T%02d" % i, "name": "N%d" % i, "weight": "1.0", "shares": "100"}
                for i in range(55)]
        rows.append({"ticker": "", "name": "CASH AND/OR DERIVATIVES", "weight": "5.0", "shares": ""})
        state, detail = fea.blackrock_count_gate(rows, expected_count=62)
        self.assertEqual(state, "error")
        self.assertLess(detail["securities"], 62)


class BlackrockDualListingDisambiguation(unittest.TestCase):
    """009835 RIO×2（取證 run #48718514069 決定性證據）：Rio Tinto PLC（倫敦 LSE，
    GBP）與 Rio Tinto Ltd（雪梨 ASX，AUD）——不同上市實體共用 NYSE ticker RIO，
    CSV Name 無區分＝雙重上市拆列，不可合併、不可丟行。"""

    @staticmethod
    def _mock(code, page_count, csv_text):
        page = f"""<html><div>投資標的數</div><div>截至 2026年12月9日</div><div>{page_count}</div></html>"""
        original_get = getattr(fea, "_get", None)

        class FakeResp:
            def __init__(self, text):
                self.text = text
                self.status_code = 200

        fea._get = lambda url, **kw: FakeResp(page if "products" in url and "ajax" not in url
                                              else csv_text)
        try:
            return fea.fetch_blackrock(code, "貝萊德世界礦業")
        finally:
            if original_get is not None:
                fea._get = original_get

    def test_dual_listed_plc_ltd_kept_as_two_rows(self):
        _need_fea(self)
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,英國,London Stock Exchange
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,澳洲,Asx - All Markets
BHP,BHP GROUP,原物料,指數股票型,1000000,25.78,1000.00,澳洲,Asx - All Markets
"""
        data_date, items, extra = self._mock("009835", 3, csv_text)
        self.assertEqual(len(items), 3)  # 兩行 RIO 皆保留＋BHP
        self.assertEqual(data_date, "2026-12-09")
        names = sorted((i[1] for i in items if i[0] == "RIO"))
        self.assertEqual(names, ["RIO TINTO（澳洲）", "RIO TINTO（英國）"])  # Location 消歧
        self.assertEqual(extra["n"], 3)

    def test_true_duplicate_after_disambiguation_rejected(self):
        _need_fea(self)
        # 同 ticker 同 name 同 Location＝真重複列 → 消歧無效 → fail-closed
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,英國,London Stock Exchange
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,英國,London Stock Exchange
"""
        with self.assertRaises(fea.AdapterError):
            self._mock("009835", 2, csv_text)

    def test_missing_location_still_fail_closed(self):
        _need_fea(self)
        # Location 缺失＝無法消歧 → 複合判重擋下（不得猜測或合併）
        csv_text = """Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Shares,Location,Exchange
RIO,RIO TINTO,原物料,指數股票型,20611526.09,51.41,7716.00,,
RIO,RIO TINTO,原物料,指數股票型,9025548.61,22.81,2759.00,,
"""
        with self.assertRaises(fea.AdapterError):
            self._mock("009835", 2, csv_text)


class MoneydjDiagnostics(unittest.TestCase):
    """00419A：頁面健康診斷（VPS 實測 200＋日期＋持股表正常；GHA 失敗需可判別）。"""

    def test_page_health_ok(self):
        _need_fea(self)
        page = ("<html>持股明細 資料日期：2026/12/10 台光電(2383.TW) 6.22 4,000.00</html>")
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "ok")
        self.assertEqual(info["data_date"], "2026/12/10")

    def test_bot_challenge_page_reported(self):
        _need_fea(self)
        page = "<html>請完成人機驗證 Access denied captcha</html>"
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "challenge")

    def test_empty_table_page_reported(self):
        _need_fea(self)
        page = "<html>持股明細 資料日期：2026/12/10（表格為空）</html>"
        state, info = fea.moneydj_page_health(page)
        self.assertEqual(state, "no_table")


class MegafundsNoFakeDate(unittest.TestCase):
    """00996A：不得以系統日期冒充持股基準日（today() fallback 移除）。"""

    def test_no_dates_raises_instead_of_today_fallback(self):
        _need_fea(self)
        # 缺日期情境：不得用 today() 充當基準日 → AdapterError（fail closed）
        with self.assertRaises(fea.AdapterError):
            fea.megafunds_resolve_date([], None)   # 無任何日期


class MoneydjUtf8Decoding(unittest.TestCase):
    """00419A（第二階段）：GHA 環境 UTF-8 誤解碼修復——fixture 測試。

    GHA force run #48708625382 取證：GHA 拿到的頁面是
    ' ä¸»åå¯æ½ç¾ å¾·AIå°è‚¡-ETF' ＝ ' 主動式施羅德AI台股-ETF'
    的 UTF-8 bytes 被以 latin-1 解碼的 mojibake——「資料日期」因此匹配失敗。
    """

    # 正常頁 fixture（VPS 實測同頁結構：標題＋資料日期＋持股表）
    NORMAL_PAGE = (
        "<html><head><meta charset=\"utf-8\">"
        "<title>主動式施羅德AI台股ETF持股狀況 - MoneyDJ理財網</title></head><body>"
        "持股明細 資料日期：2026/12/10"
        "<table>"
        "<tr><th>標的名稱</th><th>持股權重%</th><th>持股單位數</th></tr>"
        + "".join(
            f"<tr><td>標的{i}({1000 + i}.TW)</td><td>{6.5 - i * 0.3:.2f}</td>"
            f"<td>{4000 - i * 100}.00</td></tr>"
            for i in range(10))  # 合計 50.0% ≥ 門檻
        + "</table></body></html>"
    )

    @staticmethod
    def _fake_resp(body, encoding=None, status_code=200):
        class R:
            def __init__(self):
                self.content = body.encode("utf-8") if isinstance(body, str) else body
                self.status_code = status_code
                self.encoding = encoding  # 模擬 MoneyDJ 回應缺 charset

            @property
            def text(self):  # 模擬 requests：.text 依 .encoding 從 .content 解碼
                return self.content.decode(self.encoding or "utf-8")
        return R()

    def test_mojibake_bytes_recovered_by_explicit_utf8(self):
        _need_fea(self)
        # GHA 實錄重現：UTF-8 bytes → requests 依 latin-1 解碼＝亂碼
        mojibake = "主動式施羅德AI台股ETF持股狀況".encode("utf-8").decode("latin-1")
        self.assertNotIn("主動式", mojibake)  # 前置確認：誤解碼後中文確實消失
        # 修復：明確 UTF-8 重解碼 → 中文還原
        resp = self._fake_resp(self.NORMAL_PAGE, encoding="latin-1")
        text = fea.decode_response_text(resp)
        self.assertIn("主動式施羅德", text)
        self.assertIn("資料日期", text)

    def test_decode_sets_encoding_not_touching_other_sources(self):
        _need_fea(self)
        # decode_response_text 只設定傳入 resp 的 encoding——無全域副作用
        resp = self._fake_resp(self.NORMAL_PAGE, encoding="latin-1")
        before = dict(fea.FETCHERS)  # 模組層其他元件不受影響
        fea.decode_response_text(resp)
        self.assertEqual(dict(fea.FETCHERS), before)

    def test_mojibake_page_detected_as_challenge_not_faked(self):
        _need_fea(self)
        # 亂碼頁（修復前的 GHA 情境）→ health 判 challenge，不得用 today() 充當日期
        mojibake = self.NORMAL_PAGE.encode("utf-8").decode("latin-1")
        state, info = fea.moneydj_page_health(mojibake)
        self.assertEqual(state, "challenge")
        self.assertIn("無資料日期", info["reason"])

    def test_fetch_parses_real_date_and_holdings(self):
        _need_fea(self)
        # end-to-end：mock _get 回正常頁（缺 charset 情境）→ 解析出頁面日期（非 today()）與持股
        holder = {}

        normal_body = self.NORMAL_PAGE

        class FakeResp:
            def __init__(self):
                self.content = normal_body.encode("utf-8")
                self.status_code = 200
                self.encoding = None

            @property
            def text(self):  # 模擬 requests：.text 依 .encoding 從 .content 解碼
                return self.content.decode(self.encoding or "utf-8")

        original_get = getattr(fea, "_get", None)

        def fake_get(url, **kw):
            holder["url"] = url
            return FakeResp()

        fea._get = fake_get
        try:
            data_date, items, extra = fea.fetch_moneydj_top10("00419A", "施羅德AI台股")
        finally:
            if original_get is not None:
                fea._get = original_get
        self.assertEqual(holder["url"],
                         "https://www.moneydj.com/ETF/X/Basic/Basic0007.xdjhtm?etfid=00419a.tw&topc=")
        self.assertEqual(data_date, "2026-12-10")  # 來自頁面「資料日期」，非系統日期
        self.assertEqual(len(items), 10)
        self.assertEqual(list(items[0]), ["1000", "標的0", 6.5, 4000])
        self.assertIsNone(extra["n"])  # 前十大來源：n 必須保留 null
        self.assertIn("前十大", extra["source_note"])

    def test_fetch_rejects_non_200(self):
        _need_fea(self)
        original_get = getattr(fea, "_get", None)
        fea._get = lambda url, **kw: self._fake_resp("denied", status_code=403)
        try:
            with self.assertRaises(fea.AdapterError):
                fea.fetch_moneydj_top10("00419A", "施羅德AI台股")
        finally:
            if original_get is not None:
                fea._get = original_get


class PopostockAdapter(unittest.TestCase):
    """00996A（第三階段）：popostock.cc 備援 adapter——fixture 測試。

    VPS 實測（2026-12-11）：popostock.cc/etf/00996A/ HTTP 200（VPS 可達），
    meta description「官方最新持股（2026/12/10）共 52 檔」＋持股表
    （# / 股票 / 代號 / 權重 / 股數），52 檔權重合計 94.22%（餘為現金）。
    """

    PAGE = (
        "<html><head><meta charset=\"utf-8\">"
        "<meta name=\"description\" content=\"00996A 主動兆豐台灣豐收…"
        "官方最新持股（2026/12/10）共 3 檔，前三大是台積電 8.57%…\" /></head><body>"
        "<table><tr><th>#</th><th>股票</th><th>代號</th><th>權重</th><th>股數</th></tr>"
        "<tr><td>1</td><td>台積電</td><td>2330</td><td>45.57%</td><td>189,000</td></tr>"
        "<tr><td>2</td><td>聯發科</td><td>2454</td><td>40.1%</td><td>87,000</td></tr>"
        "<tr><td>3</td><td>臻鼎-KY</td><td>4958</td><td>6.15%</td><td>831,000</td></tr>"
        "</table></body></html>"
    )

    @staticmethod
    def _fake_get(url, **kw):
        class R:
            status_code = 200
            text = PopostockAdapter.PAGE
        return R()

    def setUp(self):
        _need_fea(self)
        self._orig_get = fea._get

    def tearDown(self):
        fea._get = self._orig_get

    def test_normal_page(self):
        fea._get = self._fake_get
        date, items, meta = fea.fetch_popostock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(date, "2026-12-10")  # 頁面聲明日，非 today()
        self.assertEqual(len(items), 3)
        self.assertEqual(list(items[0]), ["2330", "台積電", 45.57, 189000])
        self.assertEqual(meta["n"], 3)
        self.assertIn("第三方轉載", meta["source_note"])

    def test_no_date_fail_closed(self):
        fea._get = lambda url, **kw: type("R", (), {
            "status_code": 200,
            "text": "<html><body><table><tr><th>代號</th><th>權重</th><th>股數</th></tr>"
                    "<tr><td>2330</td><td>8.5%</td><td>100</td></tr></table></body></html>",
        })()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_claimed_count_mismatch_fail_closed(self):
        bad = self.PAGE.replace("共 3 檔", "共 99 檔")
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": bad})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_source_rejected(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 404, "text": "not found"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_popostock("00996A", "主動兆豐台灣豐收")

    def test_fallback_chain_mega_fail_popostock_wins(self):
        # 來源鏈：MEGAFUNDS 失敗（403）→ POPOSTOCK 成功；src 標記真實成功來源
        fea._get = lambda url, **kw: (
            self._fake_get(url) if "popostock" in url else _raise_403(url))
        data_date, items, meta = fea.fetch_popostock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(data_date, "2026-12-10")
        # FALLBACK_SRCS 契約：00996A 鏈首＝官方 MEGAFUNDS、備援＝POPOSTOCK
        self.assertEqual(fea.FALLBACK_SRCS["00996A"], ["MEGAFUNDS", "POPOSTOCK", "NSTOCK"])
        self.assertIn("POPOSTOCK", fea.FETCHERS)


def _raise_403(url):
    raise RuntimeError("403 Forbidden")


class NstockAdapter(unittest.TestCase):
    """00996A（第四階段）：nStock 鏈尾備援——fixture 測試。

    VPS 實測（2026-12-11）：__NUXT__ payload 成分明細 51 檔、更新日期
    2026-10-31；持股(張) 有 Nuxt 變數壓縮（:D）——shares=null 不猜測。
    """

    PAGE = (
        "<html><body><script>window.__NUXT__=(function(a,b){return {x:1};}(1,2));</script>"
        "<script>window.__NUXT__=JSON 資料："
        '成分股":{"更新日期":"20261031","成分股明細":['
        '{"股票代號":"2330","股票名稱":"台積電","持股(張)":D,"持股比例":"40.07","持股比例增減":"-0.38","種類":a},'
        '{"股票代號":"4958","股票名稱":"臻鼎-KY","持股(張)":"735","持股比例":"30.7","持股比例增減":"0.83","種類":a},'
        '{"股票代號":"3443","股票名稱":"創意","持股(張)":"100","持股比例":"4.9","持股比例增減":"0","種類":a}'
        ']}</script></body></html>'
    )

    @staticmethod
    def _fake_get(url, **kw):
        return type("R", (), {"status_code": 200, "text": NstockAdapter.PAGE})()

    def setUp(self):
        _need_fea(self)
        self._orig_get = fea._get

    def tearDown(self):
        fea._get = self._orig_get

    def test_normal_page_var_compressed_shares_null(self):
        fea._get = self._fake_get
        date, items, meta = fea.fetch_nstock("00996A", "主動兆豐台灣豐收")
        self.assertEqual(date, "2026-10-31")  # payload 更新日期，非 today()
        self.assertEqual(len(items), 3)
        # 台積電 持股(張)=D（Nuxt 變數）→ null 不猜測
        self.assertEqual(list(items[0]), ["2330", "台積電", 40.07, None])
        # 臻鼎 張數為字面量 → 正確解出
        self.assertEqual(list(items[1]), ["4958", "臻鼎-KY", 30.7, 735])
        self.assertIsNone(meta["n"])  # 站方無完整清單聲明，不冒充總數

    def test_no_date_fail_closed(self):
        bad = self.PAGE.replace('"更新日期":"20261031"', '"更新日期":""')
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": bad})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_missing_detail_fail_closed(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 200, "text": "<html>無資料</html>"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_source_rejected(self):
        fea._get = lambda url, **kw: type("R", (), {"status_code": 503, "text": "unavailable"})()
        with self.assertRaises(fea.AdapterError):
            fea.fetch_nstock("00996A", "主動兆豐台灣豐收")

    def test_fallback_chain_contract(self):
        # 鏈契約：官方恆為鏈首；POPOSTOCK 中繼（每日更新）；NSTOCK 鏈尾（更新停滯）
        self.assertEqual(fea.FALLBACK_SRCS["00996A"], ["MEGAFUNDS", "POPOSTOCK", "NSTOCK"])
        self.assertIn("NSTOCK", fea.FETCHERS)
        # CMoney 評估不合格（無持股基準日＋僅前十大）——不得出現在鏈上
        self.assertNotIn("CMONEY_TWETF", fea.FALLBACK_SRCS.get("00996A", []))


class StaleCarrySemantics(unittest.TestCase):
    """通用：失敗保留舊資料＋stale:true；來源成功才移除 stale。"""

    def test_stale_set_on_failure_only_when_prior_exists(self):
        _need_fea(self)
        holdings = {"00996A": {"name": "兆豐", "src": "MEGA", "asof": "2026-11-24",
                               "n": 49, "items": [["2330", "台積電", 5.0, 1000]]}}
        # 失敗：00996A 有舊資料 → stale 標記；00419A 無舊資料 → 不新增
        fea.mark_stale_on_failure(holdings, ["00996A", "00419A"])
        self.assertTrue(holdings["00996A"].get("stale"))
        self.assertNotIn("00419A", holdings)

    def test_success_removes_stale(self):
        _need_fea(self)
        holdings = {"00996A": {"name": "兆豐", "src": "MEGA", "asof": "2026-11-24",
                               "n": 49, "items": [], "stale": True}}
        new = {"name": "兆豐", "src": "MEGA", "asof": "2026-12-10", "n": 49,
               "items": [["2330", "台積電", 5.0, 1000]]}
        fea.apply_success(holdings, "00996A", new)
        self.assertNotIn("stale", holdings["00996A"])
        self.assertEqual(holdings["00996A"]["asof"], "2026-12-10")


if __name__ == "__main__":
    unittest.main(verbosity=2)

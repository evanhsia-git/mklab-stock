#!/usr/bin/env python3
"""ETF 費率規則與級距計算（唯一計算來源）。

費率數值單位：百分比（0.15 代表 0.15%）。
資產規模單位：新台幣億元（與 etf-meta.json 的 net_assets_100m 一致）。

重要原則：
- 只對已登錄個別基金規則的 ETF 計算；不得把 0050 規則套用到其他 ETF。
- 級距採邊際累進計算，各級距金額分別乘上該級距費率後加總。
- 未登錄規則、缺少 AUM，一律回傳 null，不以預設費率補值。
- 僅登錄已由官方來源確認的個別規則；新增 ETF 前必須保存可追溯來源。
- 日期語義（tw-etf-fees.json）：aum.as_of 為該筆 AUM 的觀察日期（來源以
  aum.source 標示）；effective_fee.as_of 為費率套算日期，非官方生效日。
  官方費率生效/公告日只看 source_date，未公告維持 null，不得以 as_of 冒充。
"""
from decimal import Decimal, InvalidOperation

YUANTA_0050_URL = (
    "https://www.yuantafunds.com/active/ETF0050/index.html"
)

# min_aum_100m 含下限；max_aum_100m 為不含上限；None 代表無上限。
# 例如 1,000 億含以下 = [0, 1,000)，逾 1,000 億至 5,000 億含 = [1,000, 5,000]。
FEE_RULES = {
    "00878": {
        "fee_type": "tiered",
        "management_fee_method": "aum_threshold",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 50, "rate_pct": 0.30},
            {"min_aum_100m": 50, "max_aum_100m": None, "rate_pct": 0.25},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "國泰投信 00878 公開說明書（2026-12，公開資訊觀測站）：淨資產 50 億元以下時 0.30%、超過時 0.25%"
                      "（整體適用）；保管費 0.035%。2026-12-23 更正原登錄的保管費 0.03% 與分段累進",
        "fee_source_url": "https://doc.twse.com.tw/server-java/t57sb01?step=9&kind=E&co_id=A00037&filename=202612_A00037_E73_9.pdf",
        "fee_verified": True,
    },
    "00408A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.75}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035}],
        "fee_source": "第一金投信 00408A 公開說明書（2026-10，公開資訊觀測站）：經理費 0.75%、保管費 0.035%；"
                      "證交所商品頁的中文「零點柒」為誤植",
        "fee_source_url": "https://doc.twse.com.tw/server-java/t57sb01?step=9&kind=E&co_id=5801&filename=202610_5801_E77_4.pdf",
        "fee_verified": True,
    },
    "00733": {
        "fee_type": "tiered",
        "management_fee_method": "aum_threshold",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 20, "rate_pct": 0.40},
            {"min_aum_100m": 20, "max_aum_100m": 50, "rate_pct": 0.34},
            {"min_aum_100m": 50, "max_aum_100m": None, "rate_pct": 0.30},
        ],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035}],
        "fee_source": "富邦投信 00733 公開說明書（2026-11，公開資訊觀測站）；證交所商品頁仍列 0.45%／0.35%／0.30%，"
                      "以公開說明書為準",
        "fee_source_url": "https://doc.twse.com.tw/server-java/t57sb01?step=9&kind=E&co_id=A00010&filename=202611_A00010_E80_9.pdf",
        "fee_verified": True,
    },
    "00926": {
        "fee_type": "tiered",
        "management_fee_method": "fixed",
        "custody_fee_method": "aum_threshold",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.65}],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 50, "rate_pct": 0.18},
            {"min_aum_100m": 50, "max_aum_100m": 100, "rate_pct": 0.16},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.14},
        ],
        "fee_source": "凱基投信 00926 公開說明書（2026-11，公開資訊觀測站）；證交所商品頁最後一級的「50 億以上」為誤植",
        "fee_source_url": "https://doc.twse.com.tw/server-java/t57sb01?step=9&kind=E&co_id=A00041&filename=202611_A00041_E54_9.pdf",
        "fee_verified": True,
    },
    "00919": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.30},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "群益投信官方 00919 基本資料及簡式公開說明書",
        "fee_source_url": "https://www.capitalfund.com.tw/ECStorge/fund/ec/event/00919Prospectus/SimpleProspectus.pdf#page=2",
        "fee_verified": True,
    },
    "0056": {
        "fee_type": "tiered",
        "management_fee_method": "marginal_cumulative",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.40},
            {"min_aum_100m": 100, "max_aum_100m": 300, "rate_pct": 0.34},
            {"min_aum_100m": 300, "max_aum_100m": None, "rate_pct": 0.30},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "元大投信官方 0056 月報（2025-10-31）；管理費級距、保管費與保管銀行",
        "fee_source_url": "https://www.yuantafunds.com/fund/download/1084%E5%85%83%E5%A4%A7%E5%8F%B0%E7%81%A3%E9%AB%98%E8%82%A1%E6%81%AF%E5%9F%BA%E9%87%91%E6%9C%88%E5%A0%B1.pdf#page=1",
        "fee_verified": True,
    },
    "00713": {
        "fee_type": "tiered",
        "management_fee_method": "marginal_cumulative",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 20, "rate_pct": 0.45},
            {"min_aum_100m": 20, "max_aum_100m": 50, "rate_pct": 0.35},
            {"min_aum_100m": 50, "max_aum_100m": None, "rate_pct": 0.30},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "元大投信官方 00713 月報（2026-04-30）；管理費級距、保管費與保管銀行",
        "fee_source_url": "https://www.yuantafunds.com/fund/download/1164%E5%85%83%E5%A4%A7%E5%8F%B0%E7%81%A3%E9%AB%98%E8%82%A1%E6%81%AF%E4%BD%8E%E6%B3%A2%E5%8B%95ETF%E8%AD%89%E5%88%B8%E6%8A%95%E8%B3%87%E4%BF%A1%E8%A8%97%E5%9F%BA%E9%87%91%E6%9C%88%E5%A0%B1.pdf#page=1",
        "fee_verified": True,
    },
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
        "fee_source": "元大投信官方 ETF 商品頁；費率級距經官方資料核對",
        "fee_source_url": YUANTA_0050_URL,
        "fee_verified": True,
    },
    "009808": {
        "fee_type": "tiered",
        "management_fee_method": "marginal_cumulative",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 1000, "rate_pct": 0.15},
            {"min_aum_100m": 1000, "max_aum_100m": 5000, "rate_pct": 0.10},
            {"min_aum_100m": 5000, "max_aum_100m": 10000, "rate_pct": 0.08},
            {"min_aum_100m": 10000, "max_aum_100m": None, "rate_pct": 0.05},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "臺灣證券交易所 ETF e添富 009808 商品資料（發行投信提供、證交所審閱）",
        "fee_source_url": "https://wwwc.twse.com.tw/zh/ETFortune/etfInfo/009808",
        "fee_verified": True,
    },
    "006204": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.32},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.035},
        ],
        "fee_source": "永豐投信官方 2026 年 10 月 ETF 系列基金月報",
        "fee_source_url": "https://sitc.sinopac.com/upload/sinopac/sitcReport/upload/file/E/37.pdf",
        "fee_verified": True,
    },
    "00401A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.60},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.045},
        ],
        "fee_source": "摩根投信官方 00401A 基金資料表（2026-03-31）",
        "fee_source_url": "https://am.jpmorgan.com/content/dam/jpm-am-aem/asiapacific/tw/zh/literature/fact-sheet/tw00000401a1.pdf",
        "fee_verified": True,
    },
    "00421A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.60},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.12},
        ],
        "fee_source": (
            "摩根投信官方 DM 第 4 頁產品小檔案表：經理費 0.6%/保管費 0.12%"
            "（單一費率，無級距）。PDF 文字層 CID 字型缺字（數字呈 �），"
            "300dpi 渲染＋Tesseract OCR 複核與視覺判讀一致"
        ),
        "fee_source_url": (
            "https://am.jpmorgan.com/content/dam/jpm-am-aem/asiapacific/tw/zh/"
            "twetf/funds/equity-high-income/jp-eu-00421A-00422A-dm.pdf"
        ),
        "fee_verified": True,
    },
    "00422A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.60},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.12},
        ],
        "fee_source": (
            "摩根投信官方 DM 第 4 頁產品小檔案表：經理費 0.6%/保管費 0.12%"
            "（單一費率，無級距）。PDF 文字層 CID 字型缺字（數字呈 �），"
            "300dpi 渲染＋Tesseract OCR 複核與視覺判讀一致"
        ),
        "fee_source_url": (
            "https://am.jpmorgan.com/content/dam/jpm-am-aem/asiapacific/tw/zh/"
            "twetf/funds/equity-high-income/jp-eu-00421A-00422A-dm.pdf"
        ),
        "fee_verified": True,
    },
    "009818": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.30},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.17},
        ],
        "fee_source": "臺灣證券交易所 ETF e添富 009818 商品資料（發行投信提供、證交所審閱）",
        "fee_source_url": "https://wwwc.twse.com.tw/zh/ETFortune/etfInfo/009818",
        "fee_verified": True,
    },
    "00419A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.80}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.04}],
        "fee_source": "施羅德投信官方 00419A 商品頁（2026-10）：經理費 0.80%、保管費 0.04%",
        "fee_source_url": "https://www.schroders.com/zh-tw/tw/individual/funds-and-strategies/ai-technology-taiwan-equity-active-etf/",
        "fee_verified": True,
    },
    "00420A": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.99}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "野村投信官方 00420A 商品頁：經理費 0.99%、保管費 0.15%",
        "fee_source_url": "https://www.nomurafunds.com.tw/event/ETF_00420A/index.html",
        "fee_verified": True,
    },
    "009833": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.60}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "野村投信官方 009833 簡式公開說明書：經理費 0.60%、保管費 0.15%",
        "fee_source_url": "https://www.nomurafunds.com.tw/event/ETF_009833_Material/009833_spec.PDF#page=2",
        "fee_verified": True,
    },
    "009834": {
        "fee_type": "tiered",
        "management_fee_method": "aum_threshold",
        "custody_fee_method": "aum_threshold",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.78},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.68},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.12},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.10},
        ],
        "fee_source": "貝萊德官方 009834 簡式公開說明書：經理費、保管費採總規模門檻；另列指數授權費 0.04%，不計入管理費＋保管費",
        "fee_source_url": "https://www.blackrock.com/tw/literature/prospectus/009834-umbrella-etf-prospectus-simplified.pdf#page=3",
        "fee_verified": True,
    },
    "009830": {
        "fee_type": "tiered",
        "management_fee_method": "fixed",
        "custody_fee_method": "aum_threshold",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.65},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.15},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.12},
        ],
        "fee_source": "中信投信官方 009830 ETF 商品頁：經理費(年) 0.65%；保管費(年) 新臺幣 100 億元(含)以下時：0.15%、逾新臺幣 100 億元(不含)時：0.12%（總規模門檻）",
        "fee_source_url": "https://www.ctbcinvestments.com.tw/Etf/00724888/Info",
        "fee_verified": True,
    },
    "009835": {
        "fee_type": "tiered",
        "management_fee_method": "aum_threshold",
        "custody_fee_method": "aum_threshold",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.78},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.68},
        ],
        "custody_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": 100, "rate_pct": 0.12},
            {"min_aum_100m": 100, "max_aum_100m": None, "rate_pct": 0.10},
        ],
        "fee_source": "貝萊德官方 009835 商品頁：經理費、保管費依基金淨資產規模門檻計算",
        "fee_source_url": "https://www.blackrock.com/tw/ishares/009835-world-mining-etf",
        "fee_verified": True,
    },
    "00982T": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "unknown",
        "management_fee_tiers": [
            {"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.80},
        ],
        "custody_fee_tiers": [],
        "fee_source": "臺灣證券交易所 ETF e添富 00982T 新上市 ETF 公告（發行投信提供、證交所審閱）："
                       "管理費 0.8% 已由公告確認；保管費未見於公告（custody_fee_method=unknown）——"
                       "2026-12-05 依『無官方證據維持 false』原則整體降級，待兆豐官網（家用 IP）補保管費",
        "fee_source_url": "https://wwwc.twse.com.tw/zh/ETFortune/newsDetail/8a8216d69a3d6cf9019b4907ae03059c",
        "fee_verified": False,
    },
    "00635U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "元大投信官方 00635U 基金公開說明書(115年9月版，MOPS 定期更新)：經理費 1.00%、保管費 0.15%（單一費率無級距）",
        "fee_source_url": "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
        "fee_verified": True,
    },
    "00642U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "元大投信官方 00642U 基金公開說明書(115年9月版，MOPS 定期更新)：經理費 1.00%、保管費 0.15%（單一費率無級距）",
        "fee_source_url": "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
        "fee_verified": True,
    },
    "00682U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.5}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "元大投信官方 00682U 基金公開說明書(115年9月版，MOPS 定期更新)：經理費 0.50%、保管費 0.15%（單一費率無級距）",
        "fee_source_url": "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
        "fee_verified": True,
    },
    "00693U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "街口投信官方 00693U 產品頁＋基金公開說明書(115年9月版)：經理費 1.00%、保管費 0.15%",
        "fee_source_url": "https://www.jkoam.com/etf/etf-info/34",
        "fee_verified": True,
    },
    "00738U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "元大投信官方 00738U 基金公開說明書(115年9月版，MOPS 定期更新)：經理費 1.00%、保管費 0.15%（單一費率無級距）",
        "fee_source_url": "https://mopsov.twse.com.tw/mops/web/t57sb01_q7",
        "fee_verified": True,
    },
    "00763U": {
        "fee_type": "fixed",
        "management_fee_method": "fixed",
        "custody_fee_method": "fixed",
        "management_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 1.0}],
        "custody_fee_tiers": [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": 0.15}],
        "fee_source": "街口投信官方 00763U 產品頁＋基金公開說明書(115年9月版)：經理費 1.00%、保管費 0.15%",
        "fee_source_url": "https://www.jkoam.com/etf/etf-info/51",
        "fee_verified": True,
    },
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


def fee_range(aum_100m, tiers):
    """官方有級距、但沒寫明「分段累進」或「整體適用單一費率」時，兩種算法的結果 [低, 高]。"""
    pair = [calculate_threshold_fee(aum_100m, tiers), calculate_effective_fee(aum_100m, tiers)]
    return None if None in pair else sorted(pair)


def _calculate_rule_fee(aum_100m, tiers, method):
    if method == "tier_basis_unstated":
        # 規模還在第一級時兩種算法相同，可以確定；超過第一級就不猜
        low_high = fee_range(aum_100m, tiers)
        return low_high[0] if low_high and low_high[0] == low_high[1] else None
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

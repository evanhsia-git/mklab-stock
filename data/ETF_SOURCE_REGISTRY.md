# ETF SOURCE REGISTRY

## 資料來源登錄表

| 資料模組 | 資料類型 | 原始網址 | 更新日期 | 取得時間 | 品質等級 | 驗證狀態 |
|----------|----------|----------|---------|----------|---------|---------|
| **TWSE ETF 基本面** | TWSE 投資篩選器 CSV (CP950) | https://wwwc.twse.com.tw/zh/ETFortune/etfExcel?rangeTotalAv=1&... | 2026-11-03 | 自動抓取 | ⭐⭐⭐ | 需驗證 |
| **TPEx ETF 基本面** | TPEx API (JSON) | https://info.tpex.org.tw/api/etfFilter | 2026-11-03 | 自動抓取 | ⭐⭐ | 缺 close |
| **ETF 成份股** | 投信官方持股頁 (HTML/JS) | https://www.fsit.com.tw/FubonETF/Fund/Assets.aspx?stkId=<code> | 手動下載 | 2026-11-15 | ⭐⭐⭐ | 前 10 大僅 |
| **ETF 費用** | 每檔 ETF 的官方經理費、保管費與級距 | skills/data/fetch_etf_contract_fees.py（證交所、櫃買 ETF 商品頁）；公開說明書另行核對的登錄在 etf_fee_rules.py 與 reference/etf-fee-tier-basis.json | 2026-12-23 | 每週自動更新 data/tw-etf-fees.json | ⭐⭐⭐ | 官方未寫明級距算法者只顯示範圍 |
| **ETF 價格** | TWSE/TPEx 即時報價 | TWSE: https://iftp.twse.com.tw/... ; MoneyDJ: https://www.moneydj.com/ETF/X/Basic/... | 當日 | 當日 | ⭐⭐⭐ | 需驗證 |
| **發行商** | 各投信官方網站 | 見 `references/issuer-sources.md` | 手動登錄 | 手動 | ⭐⭐⭐ | 需統一別名 |

### 來源優先順序（依 `taiwan-etf-holdings` SKILL.md）

0. **自動更新順序**（2026-12-24 起）：投信官網 → MoneyDJ 全部持股 → nStock。元大、富邦全系列用官網；中信、台新、群益、野村、復華、統一、永豐、凱基的股票型 ETF 用官網，權重不足 90% 時改用 MoneyDJ；其餘用 MoneyDJ。規則在 `fetch_etf_holdings_active.refresh_source`，各來源實測結果見 `mklab-stock-sources.html`。
1. **官方可直出**：富邦投信 (`websys.fsit.com.tw`), 元大投信 (`yuantaetfs.com/product/detail/<code>/ratio`)
2. **CMoney 備援**：`https://www.cmoney.tw/etf/tw/<代號>` — Nuxt SSR，前 10 大持股
3. **yfinance**：`yf.Ticker(code+'.TW').funds_data.top_holdings` — 股票型/主動式交叉驗證
4. **TPEx OpenAPI**：`https://info.tpex.org.tw/api/etfFilter`
5. **手動 CSV 備援**：`data/raw/*.csv`

### 已實測可用 URL 樣式

| 投信 | URL 樣式 | 取到什麼 |
|------|----------|---------|
| 富邦投信 | `https://websys.fsit.com.tw/FubonETF/Fund/Assets.aspx?stkId=<code>` | 完整清單 + 股數/金額/權重(%) |
| 元大投信 | `https://www.yuantaetfs.com/product/detail/<code>/ratio` | Vue SSR HTML（前 5 檔），完整清單需 PCF 下載 |
| 凱基投信 | `kgifund.com.tw/Fund/Detail?fundID=...` | HTML 部分代號 |
| 中信投信 | `ctbcinvestments.com` (SPA, XHR) | 需瀏覽器抓取 network |
| 貝萊德投信 | `blackrock.com` → 403 (Akamai) | 手動上傳或第三方 |
| 國泰投信 | `united.com.tw/ETFlandingpage` | 需瀏覽器 |

---

## ETF 費率資料口徑（2026-12-23 更新）

- 不得把單一 ETF（例如 0050）的費率級距套用至其他 ETF。
- `skills/data/etf_fee_rules.py` 是費率計算的唯一程式來源；商品頁有誤或需以公開說明書為準的個別規則也登錄在這裡。
- 級距有兩種算法，依官方文字判斷：寫「…之部分」是分段累進（`marginal_cumulative`）；寫「規模…時，按…計算」是整體適用該級費率（`aum_threshold`）。只列級距、沒寫算法者記為 `tier_basis_unstated`，規模超過第一級時只給兩種算法的範圍，不猜。
- 0050 級距依使用者提供內容登錄，`fee_verified=pending`，完成官方公開說明書逐項核對前不得標記已驗證。
- 官方文字無法解析或前後矛盾時不寫入，保留 null 或原核實值；MoneyDJ 費率僅作第三方交叉參考，不得用來填補。
- 費率欄位需同時保留類型、計算方式、級距、AUM 基準、基準日、來源及驗證狀態。


## SITCA 官方配息政策資料

- 來源：`https://www.sitca.org.tw/ROC/SITCA_ETF/etf_statement2.aspx?txtR1=0&txtYM=202605`
- 欄位：官方配息級別文字（例如 `不分級別/分配(月配)`、`不分級別/不分配`），可正規化為月配、季配、半年配、年配或不配息。
- 資料基準：2026-05；頁面標示更新日期 2026-11-13。這是配息頻率政策欄位，不是實際除息月份。
- 自動抓取時只補入原本空白的 `distribution_frequency`；保留已人工核實且有更新來源的欄位。
- 不由配息頻率推算 `distribution_months`；月份仍需以各 ETF 官方除息公告／歷史除息日核實。
- 若 SITCA 回傳筆數低於 250 檔，視為來源異常，不寫入該批資料，沿用既有 metadata。

## 官方 ETF 資料入口（已實測）

| 發行商／來源 | 官方網址樣式 | 可支援欄位 | 備註 |
|---|---|---|---|
| 臺灣證券交易所 ETF e添富 | `https://wwwc.twse.com.tw/zh/ETFortune/etfInfo/<代號>` | 商品資料、費率、配息頻率、預計除息月份 | 部分頁面註明資料由發行投信提供、證交所審閱；目前已用於 009808、009818 |
| 元大投信 | `https://www.yuantafunds.com/active/ETF0050/index.html` | 費率級距、保管銀行、配息頻率 | 0050 官方商品頁 |
| 元大投信配息歷史 | `https://www.yuantafunds.com/myfund/dividend/history?fundid=1066` | 實際除息日期、配息金額 | 0050 歷史配息紀錄 |
| 摩根投信 | `https://am.jpmorgan.com/tw/zh/asset-management/twetf/funds/jpmorgan-tw-equity-high-income-etf/` | 商品資料、配息政策 | 00401A 官方產品頁；費率另引用官方基金資料表 PDF |
| 永豐投信 | `https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/006204` | ETF 商品與持股頁 | 006204；費率及除息月份引用官方月報 |

## 2026-12-03 官方 ETF 基本資料補齊進度

官方資料採逐檔登錄，不以同投信其他 ETF 的條件推定：

| 代號 | 官方商品頁 | 經理費 | 保管費 | 配息頻率 | 配息月份 | 保管銀行 | 狀態 |
|---|---|---:|---:|---|---|---|---|
| 0050 | [元大投信官方商品頁](https://www.yuantafunds.com/active/ETF0050/index.html) | 階梯式，依規模累進 | 階梯式，依規模累進 | 半年配息 | 1、7（月） | 中國信託商業銀行 | 已核對官方規則；有效費率依 AUM 試算 |
| 0056 | [元大投信官方商品頁](https://www.yuantafunds.com/myfund/information/1084) | 0.30%（目前級距） | 0.035% | 季配息 | 1、4、7、10（月） | 中國信託商業銀行 | 依官方 2025-10 月報及配息歷史核對 |
| 006204 | [永豐投信官方基金頁](https://sitc.sinopac.com/SinopacEtfs/Etfs/SinglePcf/006204) | 0.32% | 0.035% | 年配 | 10（月） | 國泰世華銀行 | 依官方 2026-10 月報核對 |
| 00713 | [元大投信官方商品頁](https://www.yuantafunds.com/myfund/information/1164) | 0.30%（目前級距） | 0.035% | 季配息 | 3、6、9、12（月） | 臺灣銀行 | 依官方 2026-04 月報及配息歷史核對 |
| 00878 | [國泰投信官方商品頁](https://www.cathaysite.com.tw/ETF/detail/ECN) | 0.25%（目前級距） | 0.03% | 季配息 | 2、5、8、11（月） | 台新國際商業銀行 | 依國泰投信官方商品資料核對 |
| 00919 | [群益投信官方商品頁](https://www.capitalfund.com.tw/etf/product/detail/195/basic) | 0.30% | 0.035% | 季配息 | 2、5、8、11（月） | 中國信託商業銀行 | 依群益投信官方簡式公開說明書核對 |

### 欄位口徑
- `official_url`：ETF 官方產品／基金頁。
- `fee_source_url`：支持經理費與保管費的官方資料頁或公開說明書。
- `distribution_frequency`：投信公告配息政策，不從配息月份推算。
- `distribution_months`：以投信明示除息月份或官方歷史除息資料為準；以逗號分隔月份。
- `custodian_bank`：公開說明書／投信官方產品資料中的基金保管機構。
- `fee_verified=true` 僅用於已由官方來源支持的費率規則或費率數字；第三方來源不得標為 official。
- 目前已核實費率／配息／保管銀行組合 10/364 檔（0050、0056、006204、00713、00401A、009808、009818、00982T）；364/364 檔均已填入官方網址：241 檔證交所個別商品頁、5 檔投信個別商品頁、118 檔櫃買中心官方 API 提供的投信官網入口（部分非個別產品頁），並以 official_url_type 區分。

## 統一發行商別名對照表

| 原始名稱 | 標準別名 |
|----------|----------|
| 富邦證券投資信託股份有限公司 | 富邦投信 |
| 元大證券投資信託股份有限公司 | 元大投信 |
| 國泰證券投資信託股份有限公司 | 國泰投信 |
| 中國信託證券投資信託股份有限公司 | 中信投信 |
| 群益證券投資信託股份有限公司 | 群益投信 |
| 復華證券投資信託股份有限公司 | 復華投信 |
| 台新證券投資信託股份有限公司 | 台新投信 |
| 凱基證券投資信託股份有限公司 | 凱基投信 |
| 永豐證券投資信託股份有限公司 | 永豐投信 |
| 統一證券投資信託股份有限公司 | 統一投信 |
| 安聯證券投資信託股份有限公司 | 安聯投信 |
| 玉山證券投資信託股份有限公司 | 玉山投信 |
| 第一金證券投資信託股份有限公司 | 第一金投信 |
| 大華銀投信 | 大華銀投信 |
| 聯博證券投資信託股份有限公司 | 聯博投信 |
| 摩根證券投資信託股份有限公司 | 摩根投信 |
| 華南永昌證券投資信託股份有限公司 | 華南永昌投信 |
| 街口證券投資信託股份有限公司 | 街口投信 |
| 聯邦證券投資信託股份有限公司 | 聯邦投信 |
| 華南永昌投信 | 華南永昌投信 |
| 野村投信 | 野村投信 |
| 富蘭克林華美 | 富蘭克林華美投信 |
| 兆豐國際證券投資信託股份有限公司 | 兆豐國際投信 |
| 貝萊德投信 | 貝萊德投信 |
| 街口/聯邦/華南永昌等 | 1 筆 each |

---

*報告結束*

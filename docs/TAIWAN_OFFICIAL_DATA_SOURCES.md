# MKLAB-STOCK 台股官方資料來源與 API 整理

> **同步聲明**：與 Obsidian Wiki `resources/market-data-sources.md` 同步（本檔為程式與 GitHub 讀者的完整版本；wiki 頁首有對應指回）。
> **狀態標記**：✅ 已驗證可用 ｜ 🟡 部分驗證 ｜ ❌ 未成功 ｜ ⏸ 暫緩
> **更新**：2026-12-11（daily-update #395 五檔主動式 ETF 修復實證後——見 2.7）｜2026-12-04（街口投信／華南永昌投信／JPMorgan 持股來源調查完成後）
> **誠信原則**：所有 API 端點皆來自頁面實際請求觀察（performance entries），非猜測；調查全程唯讀 GET、未執行 POST、未繞過登入或 token。

---

## 一、已成功驗證並導入的來源（既有自動化，摘要）

| 資料類型 | 來源 | 狀態 |
|---|---|---|
| 台股每日收盤／PE／殖利率 | TWSE OpenAPI（143 端點）＋TPEx OpenAPI | ✅ 自動（daily job） |
| 台股官方財報 | MOPS opendata（`t187ap06_L_*` 等） | ✅ 自動（每月 20 日） |
| 台股公司基本資料 | TWSE `t187ap03_L`（產業碼 24=半導體） | ✅ 自動 |
| ETF 基金資料 | TWSE `t187ap47_L` | ✅ 自動 |
| 美股行情 | yfinance（adj_close 會回溯重算——見 2.3） | ✅ 自動 |
| 四大指數替代 ETF 持股 | 發行人 API＋TickerInside＋stockanalysis | ✅ 自動（每月 2 日） |
| ETF 發行人官方持股（14 家投信直出） | 各投信官網 API／PCF（`fetch_etf_holdings_active.py`） | ✅ 每日工作流 |
| 期權籌碼 | 期交所 OpenAPI（135 端點） | ✅ |
| 集保股務 | 集保 OpenAPI（134 端點） | ✅ |
| SEC EDGAR（美股財報） | XBRL API（UA=姓名+email、≤4 req/s） | ✅（us-edgar.json） |

---

## 二、ETF 持股官方來源——2026-12-04 調查結果

### 2.1 街口投信（00693U／00763U）🟡 DOM 路線可行

- **官網**：https://www.jkoam.com/（Angular SPA；同源 `/webapi/api/Fund/*` **全部 POST 型，GET 回 405**）
- **00693U 商品頁**：`/etf/etf-info/34?tab=1~6`（headless 瀏覽器渲染成功）
- **✅ 已成功（DOM 渲染實錘，資料日期 2026-12-03）**：
  - 基金資產配置：淨資產 1,010,685,733；**期貨(名目本金) 100.20%**；股票/債券 0%；保證金/存款明細（TWD/USD 分列）
  - **期貨部位**：`S_202701｜202701 黃豆期貨｜487.00 口｜100.20000%｜契約年月 202701`
  - 申購買回清單（PCF）：預收申購總價金 12,593,088、發行單位 44,166,000、每基數價金 11,441,898 等，**含日期選擇器＝歷史可查**
  - 每日淨值：22.88（12/03）＋歷史最高/最低（含日期）
- **API 端點（頁面實際請求觀察，非猜測）**：`GetFundConstituent`（資產配置+期貨部位）、`GetFundTradeInfo`（申購買回）、`GetFundNAVvsPrice`、`GetFundDetailPage`、`GetFundFileLink`（回 500，結構待解）——**全部 POST 型，未經允許不執行**
- **❌ 未成功**：00763U 商品頁 id 未定位（ETF 總覽需 SPA 內部導航）；API 直接 GET（405）
- **擷取方法**：VPS headless 瀏覽器渲染＋DOM 文字解析（**不需家用 IP**，本輪實證）
- **完整性標準**：期貨槓反 ETF＝期貨契約/名目曝險/保證金/現金，**非股票持股數**

### 2.2 華南永昌投信（009808）🟡 資料存在、DOM 定位未完成

- **官網**：https://www.hnfunds.com.tw/（Nuxt SPA）
- **009808 頁**：`/etf/overview/009808` 渲染成功（515 行；每日淨值 26.91@12-03、收盤 26.86、折溢價 -0.19%）
- **官方聲明（頁面內文）**：「**基金每日公告投資組合與即時淨值，資訊透明**」——持股資料存在
- **API**（頁面實際請求觀察）：`/WEB_API/HN_OW_PROD/ETF/FundDtl/009808`、`ETF/DivHis/009808/{page}/{?}`（配息歷史含分頁參數）——**GET 型但需 `Auth/SysLogin` 換 token（裸 GET 回 401「無效的 Token」）；不逆向、不仿造 token**
- **❌ 未成功**：資產配置 tab 的持股明細 DOM 定位（點擊後仍顯示基本資料；tab=`div.basicTab etfDetail__domainTab`，交互待深挖）
- **舊線索**：newweb-pro.hnitc.com.tw DNS 不可達（未證實）
- **擷取方法**：同 2.1（瀏覽器渲染路線，不需 token 的部分先抓）

### 2.3 JPMorgan（00989A）✅ 已解（PR #36 合併 2026-12-04）

- **根因**：摩根 Excel 權重欄是 `4.41%` 百分比字串→`to_num()` 回 None→每列被丟棄→AdapterError「連續 8 日無資料」；另資料日期只查表頭前一列（實際在 sheet 標題 row 0）
- **修復**：`fetch_jpmorgan` 內權重去 `%`（保留共用 to_num 語意）＋日期改抓 sheet 標題整段（缺日期/無效日期 fail-closed，不冒充請求日）
- **成果**：00989A 復活（2026-12-03、63 筆美股）；**00401A 同 bug 一併修復**（2026-12-04、55 筆台股）
- **無需家用 IP**（VPS 直連 am.jpmorgan.com 200）

### 2.4 TWSE 交易所產品頁 🟡

- **URL**：`https://wwwc.twse.com.tw/zh/ETFortune/etfInfo/{sym}`（009808/00693U 實測 200、32KB；已存於 etf-meta 的 official_url 欄）
- **公開說明書 PDF**：兩步式 GET（`doc.twse.com.tw/server-java/t57sb01?step=9&kind=D&filename=...` 回中間頁→解析 `/pdf/xxx_<timestamp>.pdf` 真直鏈→3.2MB 下載實測成功；無 API key、無登入）
- **❌ 限制**：PDF 為掃描式無文字層（pypdf 零文字命中）；且公開說明書**不含持股明細**——僅基金契約/費用/風險

### 2.5 SITCA 投信投顧公會 🟡

- **URL**：`https://www.sitca.org.tw/ROC/SITCA_ETF/etf_statement2.aspx?txtR1=0&txtYM=YYYYMM`（GET 200、768KB、無封鎖識別）
- 202605 期列表含 009808/00989A（含基金 ID 00583873/00610034）；**00693U/00763U 不在該期**（期貨 ETF 申報類別待查）
- **❌ 明細需 ASP.NET postback（POST）**——現行規範禁止，未執行

### 2.6 曾調查的錯誤入口（法人釐清，避免重查）

- `jkopay.com`（街口**支付**）＝行動支付公司，非街口**投信**——無投資數據
- `entrust.com.tw`（華南永昌**證券**）＝券商，非華南永昌**投信**——無持股申報
- `sfund.com.tw`（街口舊域名）NXDOMAIN 作廢；`newweb-pro.hnitc.com.tw` DNS 不可達未證實

### 2.7 daily-update #395 五檔主動式 ETF 修復實證（2026-12-11，PR #107）✅

四檔修復均經 GHA `daily-update` force dispatch 取證實證（原始欄位→對帳→消歧→成功），無一項為通過驗證而放寬規則或偽造資料。

#### 2.7.1 JPMorgan Excel——跨交易所 ticker 撞號陷阱（00422A）✅

- **端點**（不變）：`https://am.jpmorgan.com/FundsMarketingHandler/excel?type=holding_pcf&cusip=<ISIN>&country=tw&role=twetf&locale=zh-TW&date=<YYYY-MM-DD>`——`cusip` 參數實收 **ISIN**（從 etf-meta/stocks.json 取）；`date` 必填，由今日往回試至有資料日
- **實證**（VPS 下載 Excel 取證 2026-12-10）：00422A 持股 222 列中 **SAN×2、UNI×2 為跨交易所撞號，非重複列**：
  - `SAN`＝Banco Santander SA（NYSE）**與** Sanofi（Euronext 巴黎）——兩家不同公司
  - `UNI`＝Unipol Assicurazioni（米蘭）**與** Unicaja Banco SA（馬德里）
- **教訓**：Excel 只給 ticker 不給交易所/ISIN——**同一 ticker 出現多列且名稱不同＝不同證券，不可合併、不可丟行**；判重必須用 `(ticker, name)` 複合 key（同 ticker 同名稱才是真重複）
- **GHA 實證**（force run #48718514069）：`00422A ✅ 222 檔持股, asof=2026-12-10`

#### 2.7.2 BlackRock iShares 台灣站——CSV 口徑與雙重上市（009834/009835）✅

- **IP 可達性（重要修正）**：VPS 403（Akamai 資料中心 IP 封鎖）**但 GitHub Actions runner 200 可達**——「資料中心全封」結論僅對 VPS 成立；本來源實作於 GHA 每日工作流即可用，不需家用 IP
- **產品頁**：`https://www.blackrock.com/tw/products/{product_id}/blackrock-ishares-{slug}`
  - 009834 世界黃金＝`354408`／`world-gold-etf`；009835 世界礦業＝`354409`／`world-mining-etf`
  - 「投資標的數 N」與「截至 YYYY年M月D日」在頁面文字段
- **holdings CSV**：`https://www.blackrock.com/tw/products/{product_id}/fund/1480664180144.ajax?dataType=fund&fileName={code}_holdings&fileType=csv`（帶 `Referer: 產品頁`；標頭列含 Ticker/Name/Sector/Asset Class/Market Value/Weight/Shares/Location/Exchange/Currency 等）
- **統計口徑（GHA 取證 run #48712966149 對帳實證）**：
  - 009834：CSV 73 行＝**62 指數股票型**＋3 FX（外匯避險）＋8 現金（USD/CAD/ZAR/COP/TWD/HKD/GBP/AUD CASH）
  - 009835：CSV 132 行＝**100 指數股票型**＋15 FX＋17 現金
  - 產品頁「投資標的數」＝ Asset Class「**指數股票型**」行數——**FX 避險與多幣別現金行不是投資標的**（iShares 頁面口徑即排除）
- **雙重上市拆列（run #48718514069 原始列取證）**：009835 的 `RIO`×2＝Rio Tinto **PLC**（London Stock Exchange、Market Currency GBP、Price 2,670.98、7,716 股、6.41%）與 Rio Tinto **Ltd**（ASX、AUD、Price 3,271.40、2,759 股、2.81%）——**不同上市實體、不同股份、各自真實部位**；CSV Name 與 Ticker 皆無區分（皆 `RIO`/`RIO TINTO`），需以 **Location/Exchange/Currency 欄**識別；消歧做法＝name 組入 CSV 原生 Location（`RIO TINTO（英國）/（澳洲）`），ticker 保持真實值；Location 缺失→複合判重 fail-closed
- **GHA 實證**：`009834 ✅ 62 檔, asof=2026-12-09`；009835 於消歧 commit 後同模式（驗證 run #48720484961）

#### 2.7.3 MoneyDJ——GHA 環境 UTF-8 誤解碼陷阱（00419A）✅

- **端點**：`https://www.moneydj.com/ETF/X/Basic/Basic0007.xdjhtm?etfid={code}.tw&topc=`——前十大持股＋「資料日期：YYYY/MM/DD」（第三方來源，n 保留 null）
- **陷阱（GHA force run #48708625382 取證實錄）**：GHA 環境取得的回應被 requests 依 latin-1 解碼成 mojibake（`ä¸»åå¯æ½ç¾`＝`主動式施羅德` 的 UTF-8 bytes 誤解碼）——「資料日期」「持股明細」等中文關鍵字**永遠匹配失敗**；VPS 同頁完全正常（依 response header 正確判 UTF-8）——**同一段代碼兩種環境不同結果**的典型
- **解法**：`resp.encoding = "utf-8"` 明確解碼（僅 moneydj adapter 使用，不影響 JPM Excel bytes／BlackRock CSV／其他投信來源的編碼處理）＋HTTP 非 200 直接 AdapterError
- **GHA 實證**（run #48711027880）：`00419A ✅ 10 檔持股, asof=2026-12-10`

#### 2.7.4 施羅德官網 🟡（00419A 官方替代來源評估中）

- 主頁與 ETF 專區（`schroders.com.tw/zh-tw/tw/individual/fund-centre/etf/`）為 **React SPA**——「投資組合」文字存在但 PCF/持股清單未公開露出（無直接下載連結、資料走內部 API）——持續觀察；未取得替代來源前 00419A 維持 MoneyDJ 前十大

#### 2.7.5 兆豐 MegaFunds 🔒（00996A，三次確認）

- `megafunds.com.tw/MEGA/etf/trade_pcf.aspx` 對資料中心 IP 回 **403**（GHA 與 VPS 皆實測；2026-11-24／12-10／12-11 三次確認）——依紅線不繞過；既有 2026-11-24 資料保留 `stale:true`

#### 2.7.6 GHA 環境取證工具鏈（新工作流，可重用）

```
gh workflow run daily-update --ref <fix-branch> -f group=tw-etf -f mode=force
```

- **mode=dry-run**：只記錄不執行（holdings-run 的 dry 語意）——適合路徑/選擇驗證
- **mode=force**：真跑全部來源；**branch 上 job 不推送**（推送條件 `github.ref_name == 'main'` 擋住）＝**零副作用的遠端環境取證**（結果棄置）
- **方法論**：adapter 加分類統計／原始欄位 print（不得截斷）→ push branch → dispatch → 從 GHA log 取證 → 依證據改判 → 再 dispatch 驗證——本任務四輪迭代（mojibake 診斷→現金分類→Asset Class 對帳→RIO Exchange 消歧）全程由此驅動
- 適用情境：**VPS 不可達但 GHA 可達的來源**（如 BlackRock Akamai 分流）、需要判別「同代碼不同環境行為差異」（如 MoneyDJ charset）

#### 2.7.7 持股資料補齊工作流（2026-12-11 第二階段，可重用）

**VPS 403 來源的完整 items 取得（artifact 路線）**：

- **GitHub 平台限制**：feature branch 的獨立 workflow **無法 workflow_dispatch**（workflow 檔必須存在 default branch 才能被 API 解析——404）
- **解法**：在 daily-update.yml 的 tw-etf job 加**條件式 artifact step**：
  ```yaml
  if: always() && github.event_name == 'workflow_dispatch' && github.ref_name != 'main'
  ```
  （main 與 schedule 永不觸發＝合併後零影響）→ dispatch branch → `actions/upload-artifact` 上傳 `data/etf-holdings.json` → `gh run download <run-id> -n <name> -R <repo>` 下載 → 本機合併條目
- **互補分工**：VPS 可達來源（MoneyDJ/JPMorgan/投信）＝VPS 直跑 `--only`；VPS 403 來源（BlackRock）＝GHA artifact——兩路結果合併進同一份 etf-holdings.json

**--safe-write 附帶變更陷阱**：

- `build_tw_etf_b.py --safe-write` 重建**整個** status 檔——會把 `price.trading_status` 一併刷成 stocks.json 上游最新值（如 stocks 已恢復 active 但 status 仍 suspended 時，重建＝靜默改狀態）
- **補資料時若只需更新 holdings 段**：回退 --safe-write 結果，改用**手工精準 patch**（只動 holdings 欄位、trading_status 保持原狀）——避免超出授權範圍的附帶變更

**history 快照撞號丟行**：

- `accumulate_etf_holdings_history.py` 舊唯一鍵 `(record_date, etf_code, stock_code)`——同 ticker 撞號列（SAN×2、RIO×2）在 upsert 時**後值靜默覆蓋前值**（快照少 2/1 列且無警示）
- **修復**：唯一鍵改 `(record_date, etf_code, stock_code, stock_name)`——撞號不同名稱＝不同列各自保留；同名同日才算真重複（冪等重跑行數不變）

**其他**：
- `fetch_etf_holdings_active.py --only` 手動跑**不更新 meta.as_of**（保持「上次正式班次」語意，不偽造更新日）——僅 `--write` 寫入 holdings 與 src_counts
- 修復未合併前，**main 的班次/dispatch 會用舊代碼繼續失敗**（run #48730145033 五檔全敗實證）——資料補齊以 PR branch 的修復版跑
- TWSE OpenAPI `exchangeReport/ETFPF`（申贖）回 HTML 錯誤頁＝端點無效；兆豐官網**整站含 robots.txt/sitemap.xml 皆 403**（資料中心 IP）

#### 2.7.8 四網站可爬性評估（00996A 持股，2026-12-11 實測）

| 網站 | HTTP | 持股資料 | 檔數 | 資料基準日 | 可爬性 | 結論 |
| --- | --- | --- | --- | --- | --- | --- |
| CMoney (cmoney.tw/etf/tw/00996A) | 200 ✅ | ✅ 頁面內嵌 JSON | 僅前十大（10 檔）、權重合計 52.02% | 2026/10/19（舊近 2 月，頁面僅見日期語意不明） | 高（正則直解） | **不進備援鏈**：無持股基準日標註（資料誠信紅線：不得偽造基準日）＋僅前十大樣本（n=null）；僅記錄備查，不新增 adapter |
| MoneyDJ (Basic0007?etfid=00996A.TW) | 200 ✅ | ❌ 頁無 00996A 持股（00419A 有、00996A 未收錄） | — | — | 不適用 | 站方未收錄，非封鎖；不納入，不新增 adapter |
| 鉅亨網 (cnyes.com/twstock/00996A/summary/overview) | 200 ✅ | ❌ overview 無持股表（持股字僅出現在 meta 描述「外資持股」） | — | — | 此 URL 不可用 | overview／holding／profile／ETF 四路徑＋__NEXT_DATA__＋api.cnyes.com 均無；不納入，不新增 adapter |
| nStock (nstock.tw/stock_info?stock_id=00996A&status=10) | 200 ✅ | ✅ __NUXT__ payload 內嵌完整成分明細 | 51 檔（含持股張數/比例/增減）——欄位最完整 | 2026-10-31（舊 6 週，站方停滯） | 中（Nuxt payload 有變數壓縮，需參數表還原） | **鏈尾備援**：FALLBACK_SRCS=[MEGAFUNDS, POPOSTOCK, NSTOCK]；站方無完整清單聲明（n=None），資料較舊，僅在 POPOSTOCK 失敗且本地資料舊於 2026-10-31 前啟用 |

**總結**：00996A 保留 popostock.cc 作主備援（每日更新＋與 MEGA 官方股數交叉驗證一致），不為 MoneyDJ、鉅亨網、CMoney 新增 adapter；nStock 已作為 `fetch_etf_holdings_active.py` 的鏈尾備援（版本在 `fix/etf-holdings-sources-395`，PR #107 待審查合併）。

#### 2.7.9 009834 / 009835 補資料評估（2026-12-11 實測，Ivan 提供 nStock＋CMoney 網址）

現有正式資料已為官方完整版（009834：62 檔 asof=2026-12-10；009835：100 檔 asof=2026-12-10，src=BLACKROCK），以下兩站經實測**無法補齊、也不應覆寫**：

| 網站 | 009834 | 009835 | 結論 |
| --- | --- | --- | --- |
| nStock (`nstock.tw/{code}?status=10`，短網址自動轉 `stock_info?stock_id=`） | HTTP 200；`__NUXT__` payload 為 `"成分股":{}` **空殼**——僅有產業分佈（更新日期 20261204），無任何持股明細 | 同左（空殼，產業分佈 20261204） | **不可取得**：國外成分證券型 ETF 在 nStock 無成分明細（與國內型 00996A 有完整明細不同）；不新增 adapter、不進備援鏈 |
| CMoney (`cmoney.tw/etf/tw/{code}`） | HTTP 200；內嵌 JSON 僅 **constituent 前十大**（9 檔股票＋C_NTD 現金 6.33%，權重合計 69.46%）；**整頁無任何日期字串** | HTTP 200；前十大（權重合計 52.68%，RIO 6.46% 對應官方 PLC 英國列）；**整頁無任何日期字串** | **僅作交叉驗證參考，不進備援鏈**：前十大逐筆權重與官方 2026-12-10 資料**完全一致**（證明資料即時性無礙），但無持股基準日標註——不得以系統日期或推定日期冒充 asof（資料誠信紅線，與 §2.7.8 CMoney 對 00996A 同一結論）；且樣本不完整，不得覆寫官方 62/100 檔 |

**總結**：009834/009835 維持 BLACKROCK 官方鏈（VPS 403 時由 GHA runner 取得，見 §2.7.7）；nStock 對此二檔無資料、CMoney 僅無日期前十大樣本——兩者都不新增 adapter，評估結論存檔備查。CMoney 前十大權重與官方逐筆一致，僅供日後手動交叉驗證時參考。

---

#### 2.7.10 輕量 PDF 架構定案（2026-12-12）

PDF 文字擷取採低資源三層架構，正式定案：

1. **pypdf（主要）**：原生文字 PDF 直接抽文字層。正式流程僅 FTFT 月報解析（`skills/data/fetch_etf_holdings_official.py ftft`），不改動。實測 0.3–0.8 秒/頁、記憶體 ~35 MB，中文/數字/百分比正確、零缺字。
2. **Tesseract（備援）**：文字層失敗才啟用——偵測條件為 `extract_text()` 出現 U+FFFD 缺字（CID 字型，如摩根 DM 費率格數字全滅）或總字數 ≈ 0（掃描件）。`tesseract 5.3.4`，語言包 `chi_tra`＋`eng`。實測（300 dpi 單頁）：FTFT 模擬掃描費率數字 2/2 正確、中文字召回 95.0%；摩根 DM 第 4 頁 `0.6% / 0.12%` 與視覺判讀一致。
3. **PyMuPDF（按需渲染）**：僅渲染指定頁面（300 dpi PNG）供 OCR／視覺判讀，不批次渲染整份 PDF；裝於 quant venv，未登記 `requirements.txt`（OCR 僅作核實證據，不進 CI 正式管線）。

硬限制：OCR 只作核實證據，**不得**直接餵入既有 holdings regex 解析（實測欄位順序問題僅命中 2/10）；不批次 OCR、不執行常駐服務；Docling 不採用（103 套依賴含 torch，VPS 2GB RAM 不可行）；OCRmyPDF/Ghostscript 經評估卸載（無其他用途）。資源實測（2026-12-12）：單頁 300dpi OCR 85 秒、峰值 RSS ~225MB；subprocess 一律加逾時上限（如 timeout 180s），結束後確認無殘留程序。

## 三、整合建議與優先順序（待確認後執行）

1. **00693U 先行**：VPS browser 渲染 `/etf/etf-info/34` → 解析資產配置＋期貨部位段 → etf-holdings（src=官方官網、asof=頁面資料日期，不推定）
2. **00763U**：從 ETF 總覽定位商品頁 id 後同模式
3. **009808**：資產配置 tab DOM 深挖後同模式
4. **採集頻率保守**（日一次）；腳本放 VPS 手動執行（Actions 無瀏覽器環境、不新增依賴）

## 四、未解問題

- 00763U 商品頁 id
- 009808 持股明細 DOM 位置（tab 交互）
- jkoam PCF 歷史查詢的日期範圍
- 兩站使用條款未見明文的自動化限制（建議保守頻率）
- SITCA 期貨 ETF 申報類別

## 相關文件

- Obsidian Wiki：`resources/market-data-sources.md`（同步頁）
- skill：`taiwan-etf-holdings`（附錄 A：13 家投信官方端點速查）
- `docs/DATA_SUPPLEMENT_PLAN.md`（TWSE/MOPS 官方財報補齊計畫）
- PR #36（JPMorgan parser 修復）

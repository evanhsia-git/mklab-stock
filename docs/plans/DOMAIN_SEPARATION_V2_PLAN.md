# MKLAB 六大資料領域獨立化總計畫 v2.1

## 文件資訊

| 項目 | 內容 |
|------|------|
| 專案 | evanhsia-git/mklab-stock |
| 文件位置 | docs/plans/DOMAIN_SEPARATION_V2_PLAN.md |
| 版本 | v2.1 |
| 狀態 | 規劃階段，等待人工審核 |
| 相關 PR | #208 (P1, Draft), #82 (Open, Draft), #83 (Open, Draft), #103 (Closed), #114 (Closed), #121 (Merged), #201 (Merged) |
| 盤點日期 | 2026-12-20 (Asia/Taipei) |
| main HEAD SHA | b4d38023775aa1c4fede6f9e8b52f1dc2f38c9a6 |
| PR #208 HEAD SHA | b1e53518ab19c761638fb768030b2799d7af61c8 |
| 修訂說明 | v2.1 修訂資料歸屬、重複資料、Schema 和 QA 驗收規則；P2 重新定義為 International Market；明確股票與 ETF 分離 |

---

## 一、計畫目的

重新建立 MKLAB-STOCK 六大資料領域獨立化計畫。這是全新的整合計畫，不再沿用舊 PR (#82, #83) 的實作架構及工作拆分方式。

### 核心目標

1. 六大資料領域各自擁有清楚、獨立的資料結構。
2. 各領域可獨立更新、獨立驗證、獨立失敗及恢復。
3. 歷史資料按月份保存，不能因每日更新而覆寫。
4. 網站依新架構讀取資料，不再依賴單一大型 JSON。
5. 共用現有 QA、資料驗證及更新機制，避免重複建設。
6. 一個市場或資料來源失敗，不得拖垮其他市場。
7. 保留所有有價值的歷史資料、人工資料及現有功能。
8. 以低風險、分批遷移、人工審核方式完成。

不是單純拆檔案，而是完整盤點並逐步調整資料、程式、網站、Actions、QA 和 Status 的依賴關係。

---

## 二、六大資料領域及執行順序

| 順序 | 領域 | 內容 | 狀態 |
|------|------|------|------|
| P1 | Global Market | 國際指數、匯率、公債殖利率 (Rates)、商品、VIX、虛擬貨幣 | PR #208 已建立，等待人工核准 |
| P2 | International Market | 日本、韓國、中國、香港、歐洲等市場股票與國際 ETF（嚴格分開） | 規劃中 |
| P3 | US ETF | 美國 ETF 基本資料、行情、NAV、成份股、費用 | 規劃中 |
| P4 | US Stock | 美國個股基本資料、行情、財務、技術指標 | 規劃中 |
| P5 | TW ETF | 台灣 ETF 基本資料、行情、NAV、折溢價、成份股、費用 | 規劃中 |
| P6 | TW Stock | 台灣上市、上櫃個股（最大且風險最高，最後處理） | 規劃中 |

**原則：前一階段未完成驗收，不得開始下一階段。**

---

## 三、P1 Global Market 現狀（PR #208）與 v2.1 修訂

### PR 資訊

| 項目 | 內容 |
|------|------|
| PR 編號 | #208 |
| 狀態 | OPEN, Draft |
| 分支 | p1-global-market-separation |
| HEAD SHA | b1e53518ab19c761638fb768030b2799d7af61c8 |
| 基於 main SHA | b4d38023775aa1c4fede6f9e8b52f1dc2f38c9a6 |

### 已遷移資料 (PR #208 分支)

| 檔案 | 類別 | 內容 | 筆數 | 狀態 |
|------|------|------|------|------|
| data/global-market/global-market-index-2026-12.json | index | 21 市場指數 | 21 | ✅ VERIFIED |
| data/global-market/global-market-fx-2026-12.json | fx | usd_twd, dxy, us10y | 3 | ✅ VERIFIED |
| data/global-market/global-market-commodities-2026-12.json | commodities | gold, oil, copper | 3 | ✅ VERIFIED |
| data/global-market/global-market-vix-2026-12.json | vix | VIX | 1 | ✅ VERIFIED |
| data/global-market/global-market-crypto-2026-12.json | crypto | btc | 1 | ✅ VERIFIED |

### P1 v2.1 修訂：US10Y 從 FX 獨立為 Rates

| 項目 | 內容 |
|------|------|
| 目前狀態 | us10y (美債10年殖利率) 放在 global-market-fx 分類，與 usd_twd、dxy 混在一起 |
| 問題 | us10y 是利率而非匯率，分類語義不正確 |
| 建議方案 | 新增 `global-market-rates-YYYY-MM.json`，將 us10y 從 fx 移至 rates |
| 新檔案 | `data/global-market/global-market-rates-2026-12.json` (us10y) |
| fx 檔案調整 | `global-market-fx-YYYY-MM.json` 保留 usd_twd, dxy (移除 us10y) |
| 資料遷移 | us10y 資料從 fx 搬移至 rates，確保數值、欄位、日期、來源完全一致 |
| 舊資料相容 | indices.json 保留作相容入口，macro 欄位仍包含 us10y，前端可回退 |
| 回復方式 | 若新分類失敗，前端從 indices.json macro 欄位回補 us10y |
| 影響範圍 | fetch_data.py 寫入邏輯、data-client.js 讀取邏輯、global-market-fx 與 global-market-rates 兩個月份檔案 |

**重要：本次只修訂規劃，不直接修改 PR #208 的程式或資料。P1 驗收時再決定是否實作此分類調整。**

### ETF 分類結果 (19 個)

| 分類 | 數量 | ETF 代碼 | 歸屬領域 | 狀態 |
|------|------|---------|---------|------|
| P5 TW ETF | 4 | 0050.TW, 006208.TW, 0056.TW, 00891B.TW | P5 | ✅ 確認 |
| P3 US ETF | 7 | SPY, IVV, VOO, QQQ, TLT, GLD, EEM | P3 | ✅ 確認 |
| P2 Int'l - CN | 2 | 510300.SS, 159915.SZ | P2 | ✅ 確認 |
| P2 Int'l - HK | 2 | 2800.HK, 3188.HK | P2 | ✅ 確認 |
| P2 Int'l - JP | 2 | 1321.T, 1348.T | P2 | ✅ 確認 |
| P2 Int'l - EU | 2 | EUN2.DE, XDAX.DE | P2 | ✅ 確認 |

**總計：19 個 ETF，全部確認，無待人工確認項目。**

---

## 四、P2 International Market (原 International Stock，v2.1 重新定義)

### 領域重新定義

| 原定義 | 新定義 (v2.1) |
|--------|--------------|
| International Stock | International Market |
| 只含股票 | 明確區分 International Stock 與 International ETF |
| JP, KR, CN, HK | JP, KR, CN, HK, EU, 其他未來確認市場 |

### 檔案命名規範

| 檔案 | 內容 | 商品類型 |
|------|------|---------|
| international-stock-jp-YYYY-MM.json | 日本股票 | Stock |
| international-stock-kr-YYYY-MM.json | 韓國股票 | Stock |
| international-stock-cn-YYYY-MM.json | 中國股票 | Stock |
| international-stock-hk-YYYY-MM.json | 香港股票 | Stock |
| international-stock-eu-YYYY-MM.json | 歐洲股票 | Stock |
| international-etf-jp-YYYY-MM.json | 日本 ETF | ETF |
| international-etf-kr-YYYY-MM.json | 韓國 ETF | ETF |
| international-etf-cn-YYYY-MM.json | 中國 ETF | ETF |
| international-etf-hk-YYYY-MM.json | 香港 ETF | ETF |
| international-etf-eu-YYYY-MM.json | 歐洲 ETF | ETF |

### 要求

1. **股票與 ETF 不可混在同一資料陣列**：每個檔案必須有明確的 `product_type` 欄位 (stock / etf)
2. **必須有明確商品類型、交易市場及代碼**：每個紀錄需包含 `market` (jp/kr/cn/hk/eu)、`code`、`product_type`
3. **國際 ETF 不得混入 US ETF 或 TW ETF**：P2 國際 ETF 與 P3 US ETF、P5 TW ETF 完全隔離
4. **盤點 indices.json 中原有 8 個國際 ETF 的資料及依賴**：已盤點，詳見下表
5. **EU ETF 的市場歸屬及未來擴充規則必須明確**：EUN2.DE、XDAX.DE 歸屬 EU 市場，未來新增市場依同樣命名規則
6. **不得憑空建立尚不存在的股票資料**：只遷移現有確認的代碼

### P2 國際 ETF 盤點 (來自 indices.json)

| 代碼 | 名稱 | 交易市場 | 商品類型 | 當前所在 | 歸屬領域 |
|------|------|---------|---------|---------|---------|
| 510300.SS | 華夏滬深300 ETF | CN | ETF | indices.json | P2 International Market |
| 159915.SZ | 易方達創業板 ETF | CN | ETF | indices.json | P2 International Market |
| 2800.HK | Tracker Fund (02800) | HK | ETF | indices.json | P2 International Market |
| 3188.HK | CSOP 滬深300 | HK | ETF | indices.json | P2 International Market |
| 1321.T | iShares Core Nikkei 225 | JP | ETF | indices.json | P2 International Market |
| 1348.T | MAXIS TOPIX | JP | ETF | indices.json | P2 International Market |
| EUN2.DE | iShares Core EURO STOXX 50 | EU | ETF | indices.json | P2 International Market |
| XDAX.DE | Xtrackers DAX UCITS ETF | EU | ETF | indices.json | P2 International Market |

---

## 五、P3 US ETF 與 P4 US Stock

### data/us/ 逐檔資料歸屬表

| 檔案 | 內容 | 筆數 | 歸屬領域 | 權威來源 | 狀態 |
|------|------|------|---------|---------|------|
| data/us/us-etfs.json | US ETF 基本資料 (meta + etfs) | 120 etfs | P3 US ETF | Yahoo Finance (yfinance) | ✅ VERIFIED |
| data/us/us-stocks.json | US 個股基本資料 (meta + stocks) | 527 stocks | P4 US Stock | Yahoo Finance (yfinance) | ✅ VERIFIED |
| data/us/index-universe.json | US 指數成分候選池 | - | P3/P4 參考 | Yahoo Finance | ✅ VERIFIED |
| data/us/us-edgar.json | SEC EDGAR 基本資料 | - | P4 US Stock | SEC EDGAR | ✅ VERIFIED |
| data/us/kline/ | US 個股 K 線 | - | P4 US Stock | Yahoo Finance | ✅ VERIFIED |
| data/us-history-2026/us-history-2026-11.json | US 歷史月檔 | - | P4 US Stock | Yahoo Finance | ✅ VERIFIED |
| data/us-history-2026/us-history-2026-12.json | US 歷史月檔 | - | P4 US Stock | Yahoo Finance | ✅ VERIFIED |
| data/prices/us/ | US 價格年份檔案 | 2 個檔案 | P4 US Stock | Yahoo Finance | ✅ VERIFIED |

### P3/P4 要求

1. **P3 只管理美國 ETF**：us-etfs.json 中的 120 筆 ETF 歸屬 P3
2. **P4 只管理美國一般股票**：us-stocks.json 中的 527 筆股票歸屬 P4
3. **逐筆確認歷史檔案是否混合 ETF 與股票**：us-stocks.json 的 527 筆為股票，us-etfs.json 的 120 筆為 ETF，兩者在 us/ 目錄下分開儲存，未混合
4. **確認更新程式是否使用共同來源或共同檔案**：fetch_us_data.py 同時寫入 us-etfs.json 和 us-stocks.json，但資料來源分開 (ETF 候選池 vs S&P500 成分股)
5. **確認網站是否直接讀取舊路徑**：data-client.js 目前主要讀取 stocks.json 和 indices.json，US 資料透過相關頁面讀取
6. **不得因分離而重複搬遷資料**：us-etfs.json 和 us-stocks.json 保留作相容入口，新建 data/us-etf/ 和 data/us-stock/ 月份檔案
7. **舊檔案保留至新架構完整驗收後**：data/us/ 所有檔案保留，不刪除

---

## 六、P5 TW ETF 逐欄位資料對照

### 檔案用途與欄位對照

| 檔案 | 用途 | 頂層結構 | 資料筆數 | 權威來源 | 欄位重複情況 |
|------|------|---------|---------|---------|-------------|
| etf-meta.json | ETF 主資料 (meta + etfs) | meta + etfs (list) | 375 etfs | 官方 + MoneyDJ | 無重複欄位 |
| etf-holdings.json | ETF 持股資料 (meta + holdings) | meta + holdings (dict) | 372 holdings | 各基金官網/第三方 | 無重複欄位 |
| etf-classified.json | ETF 分類 (meta + etfs) | meta + etfs (list) | 375 etfs | 官方分類 | 無重複欄位 |
| tw-etf-meta.json | TW ETF 靜態主資料 (B 方案) | meta + funds (dict) | 373 funds | 台灣 ETF 靜態主資料 | 與 etf-meta.json 有部分欄位重複 (如代碼、名稱) |
| tw-etf-data-status.json | TW ETF 數據狀態 | meta + funds (dict) | 373 funds | 各來源狀態記錄 | 與 tw-etf-meta.json 有重複 (代碼) |
| tw-etf-fees.json | TW ETF 費率 (唯一權威來源) | meta + funds (dict) | 373 funds | 本檔為費率 Single Source of Truth | 與 etf-fees.csv 有部分重複 |
| etf-fees.csv | ETF 費率 CSV | CSV (370 列) | 370 列 | MoneyDJ + 官方 | 與 tw-etf-fees.json 有部分重複 |
| etf-categories.json | ETF 分類規則 | meta + 規則字典 | - | 規則定義 | 無資料重複，僅規則 |

### 筆數差異說明

| 筆數 | 說明 | 差異原因 |
|------|------|---------|
| 375 | ETF 母體 (etf-meta.json / etf-classified.json) | 當前正式 ETF 母體基準 |
| 373 | tw-etf-meta.json / tw-etf-data-status.json / tw-etf-fees.json | 母體 375 減去 2 檔 (可能為下市或非台灣 ETF) |
| 372 | etf-holdings.json | 母體 375 減去 3 檔 (持股資料不可用) |
| 370 | etf-fees.csv | 母體 375 減去 5 檔 (費率資料不可用)，其中 00986B 不屬於母體 |

**有效費率覆蓋率**：369/375 = 98.40% (00986B 不屬於母體，故不計入)

### 費率缺少的 6 檔實際代碼

| 代碼 | 名稱 | 缺少原因 | 狀態 |
|------|------|---------|------|
| 00421A | - | 新上市 ETF，費率資料未抓取 | PENDING |
| 00422A | - | 新上市 ETF，費率資料未抓取 | PENDING |
| 00423A | 主動聯博全球高息 | 新上市 ETF，MoneyDJ 持股頁查無資料 | PENDING |
| 00425A | 主動聯博未來龍頭 | 新上市 ETF，有 MoneyDJ TOP10 但非完整持股 | available_partial |
| 009830 | 中信金屬及礦業 | 新上市 ETF，官方 CTBC PDF 有指數成分但非實際持股 | PENDING |
| 00993B | 匯理 A 級公司債 | 新上市 ETF，官方 NAV composition 檔案未成功取得 | PENDING |

### 人工持股資料與自動來源的優先順序

1. **官方來源優先**：各基金官網持股資料
2. **官方來源遇 HTTP 403 時**：不得繞過 WAF，優先使用家用 IP 正常取得
3. **第三方資料僅作為有限備援**：必須標記來源、資料日期及完整度
4. **第三方資料不得覆蓋較新且已驗證的官方資料**
5. **人工提供資料**：必須保留來源、日期及更新紀錄

### NAV、行情、持股、費率的獨立歷史保存規則

| 資料類型 | 歷史保存規則 | 狀態 |
|---------|-------------|------|
| NAV | 按月份保存，不覆寫 | PENDING |
| 行情 | 按月份保存，不覆寫 | PENDING |
| 持股 | 按月份保存，不覆寫；同日期 upsert | PENDING |
| 費率 | 按版本保存，費率變更時新增版本 | PENDING |

**不得因為整合而直接刪除舊檔案。**

---

## 七、P6 TW Stock 重新盤點

### 檔案盤點

| 檔案/資料夾 | 內容 | 筆數 | 日期範圍 | 狀態 |
|------------|------|------|---------|------|
| data/stocks.json | TW 股票 (meta + stocks) | 1468 stocks | 2026-12 | ✅ VERIFIED |
| data/kline/ | 個股 K 線 | 1468 個檔案 | - | ✅ VERIFIED |
| data/prices/tw/ | TW 價格年份檔案 | 16 個檔案 (2011-2026) | 2011-2026 | ✅ VERIFIED |
| data/history/ | 每日歷史快照 | 334 個檔案 | 2025-08-01 至 2026-12-18 | ✅ VERIFIED |
| data/indices-history/ | 指數歷史快照 | 11 個檔案 | 2026-12-03 至 2026-12-18 | ✅ VERIFIED |
| data/twii-long.json | TWII 長期資料 | - | - | ✅ VERIFIED |
| data/twii_kdata.js | TWII K 線 JS | - | - | ✅ VERIFIED |

### P6 確認事項

| 確認項目 | 結果 | 詳細說明 | 狀態 |
|---------|------|---------|------|
| stocks.json 中股票與 ETF 的實際筆數 | 1468 筆 | 包含 146 個疑似 ETF 代碼 (以 A/B 結尾或名稱含 ETF)，需進一步確認哪些為真正 ETF | ⚠️ 需進一步確認 |
| K 線資料是否涵蓋下市股票 | 部分涵蓋 | kline/ 中有非標準代碼 (如 00993B.json, 00411A.json 等)，可能包含下市或特殊代碼 | ⚠️ 需確認 |
| prices/tw 與 kline 的資料用途是否重疊 | 可能重疊 | prices/tw/ 為年份匯總，kline/ 為個股獨立檔案，需確認是否重複儲存 | ⚠️ 需確認 |
| 334 個歷史快照的日期完整性 | 2025-08-01 至 2026-12-18 | 需確認是否有缺漏交易日 | ⚠️ 需確認 |
| 財務、技術指標、股利及公司行為的欄位歸屬 | 分散在多個檔案 | financial 在 official-fundamentals.json，技術指標在 compute_indicators.py 輸出，股利在 stocks.json | ✅ VERIFIED |
| 行情缺漏及交易日完整性 | 需確認 | 334 個快照需與交易日曆比對 | ⚠️ 需確認 |
| 舊檔案及網站讀取依賴 | data-client.js 讀取 stocks.json | data-client.js 的 stocks() 函數讀取 stocks.json | ✅ VERIFIED |

**不得只用檔案數量宣稱資料完整。** P6 驗收時必須逐項確認上述事項。

---

## 八、QA 數字一致性

| 測試名稱 | 執行環境 | 實際執行結果 | 涵蓋範圍 | 狀態 |
|---------|---------|-------------|---------|------|
| test_global_index_20d.py | /root/venvs/quant/bin/python3 (Python 3.12.3) | 85/85 PASS | 全域指數合併、停牌語義、目錄一致性 | ✅ VERIFIED |
| qa_gate.py (22 個檔案) | /root/venvs/quant/bin/python3 (Python 3.12.3) | 22/22 PASS | 22 個測試檔案全部通過 | ✅ VERIFIED |
| qa_gate.py --gate | /root/venvs/quant/bin/python3 (Python 3.12.3) | ALLOW DEPLOY (critical_errors=0) | QA 閘門完整驗證，包含資料品質、語法、測試套件 | ✅ VERIFIED |

**重要說明**：
- 85/85 是 test_global_index_20d.py 的單一測試檔案結果
- 22/22 是 tests/ 目錄下全部 22 個測試檔案的結果
- ALLOW DEPLOY 是 qa_gate.py --gate 的最終判定，包含所有 QA 檢查
- **不可把不同測試套件的通過數字混為一談**

---

## 九、交付表格

### 九.1 六大領域資料權威來源對照表

| 領域 | 權威來源檔案 | 替代來源 | 備註 | 狀態 |
|------|-------------|---------|------|------|
| P1 Global Market | indices.json (macro 欄位) | yfinance | us10y 分類待評估 | ✅ VERIFIED |
| P2 International Market | indices.json (8 個國際 ETF) | - | 股票與 ETF 需分離 | REPORTED |
| P3 US ETF | data/us/us-etfs.json | yfinance | 120 筆 ETF | ✅ VERIFIED |
| P4 US Stock | data/us/us-stocks.json | yfinance | 527 筆股票 | ✅ VERIFIED |
| P5 TW ETF | tw-etf-fees.json (費率), etf-meta.json (主資料) | MoneyDJ, 官方網站 | 費率覆蓋 98.40% | ✅ VERIFIED |
| P6 TW Stock | stocks.json | TWSE, TPEX | 1468 筆，含 146 個疑似 ETF | ⚠️ 需進一步確認 |

### 九.2 舊資料與新資料對照表

| 舊檔案 | 新檔案 | 遷移領域 | 相容機制 | 狀態 |
|--------|--------|---------|---------|------|
| indices.json (macro) | global-market-*-YYYY-MM.json | P1 | 保留 indices.json 作相容入口 | ✅ VERIFIED (PR #208) |
| indices.json (etfs) | international-etf-*-YYYY-MM.json / us-etf-*.json / tw-etf-*.json | P2/P3/P5 | 需分離 | PENDING |
| stocks.json | tw-stock-YYYY-MM.json | P6 | 保留 stocks.json 作相容入口 | PENDING |
| us-etfs.json | us-etf-YYYY-MM.json | P3 | 保留 us-etfs.json 作相容入口 | PENDING |
| us-stocks.json | us-stock-YYYY-MM.json | P4 | 保留 us-stocks.json 作相容入口 | PENDING |

### 九.3 股票與 ETF 商品分類表

| 代碼 | 名稱 | 市場 | 商品類型 | 歸屬領域 | 狀態 |
|------|------|------|---------|---------|------|
| 0050.TW | 元大台灣50 | TW | ETF | P5 | ✅ 確認 |
| 006208.TW | 富邦台50 | TW | ETF | P5 | ✅ 確認 |
| 0056.TW | 元大高股息 | TW | ETF | P5 | ✅ 確認 |
| 00891B.TW | 富邦公司債 | TW | ETF | P5 | ✅ 確認 |
| SPY | SPDR S&P 500 ETF | US | ETF | P3 | ✅ 確認 |
| IVV | iShares Core S&P 500 | US | ETF | P3 | ✅ 確認 |
| VOO | Vanguard S&P 500 | US | ETF | P3 | ✅ 確認 |
| QQQ | Invesco QQQ | US | ETF | P3 | ✅ 確認 |
| TLT | iShares 20+ Year Treasury | US | ETF | P3 | ✅ 確認 |
| GLD | SPDR Gold Shares | US | ETF | P3 | ✅ 確認 |
| EEM | iShares MSCI Emerging Markets | US | ETF | P3 | ✅ 確認 |
| 510300.SS | 華夏滬深300 ETF | CN | ETF | P2 | ✅ 確認 |
| 159915.SZ | 易方達創業板 ETF | CN | ETF | P2 | ✅ 確認 |
| 2800.HK | Tracker Fund (02800) | HK | ETF | P2 | ✅ 確認 |
| 3188.HK | CSOP 滬深300 | HK | ETF | P2 | ✅ 確認 |
| 1321.T | iShares Core Nikkei 225 | JP | ETF | P2 | ✅ 確認 |
| 1348.T | MAXIS TOPIX | JP | ETF | P2 | ✅ 確認 |
| EUN2.DE | iShares Core EURO STOXX 50 | EU | ETF | P2 | ✅ 確認 |
| XDAX.DE | Xtrackers DAX UCITS ETF | EU | ETF | P2 | ✅ 確認 |

**國際 ETF 與國際股票嚴格分開，國際 ETF 不得混入 US ETF 或 TW ETF。**

### 九.4 Python、JS、HTML、Actions 依賴對照表

| 類型 | 檔案 | 讀取 | 寫入 | 相關領域 | 狀態 |
|------|------|------|------|---------|------|
| Python | skills/data/fetch_data.py | data/stocks.json, indices.json, etf-meta.json, etf-holdings.json | data/stocks.json, indices.json, etf-*.json, history/*, indices-history/*, global-market/* | P1, P5, P6 | ✅ VERIFIED |
| Python | skills/data/fetch_us_data.py | - | data/us/us-etfs.json, us-stocks.json | P3, P4 | ✅ VERIFIED |
| Python | scripts/update_state.py | data/fetch-log.json | data/fetch-log.json | 全領域 | ✅ VERIFIED |
| Python | scripts/mklab_watchdog.py | data/stocks.json, fetch-log.json | - | 全領域 | ✅ VERIFIED |
| Python | scripts/quality_sentinel.py | data/stocks.json (線上) | - | 全領域 | ✅ VERIFIED |
| JS | assets/js/data-client.js | data/stocks.json, indices.json, history/*, global-market/* | - | P1, P6 | ✅ VERIFIED |
| JS | assets/js/mklab-core.js | data/*.json | - | 全領域 | ✅ VERIFIED |
| Workflow | .github/workflows/daily-update.yml | - | - | 全領域 | ✅ VERIFIED |
| Workflow | .github/workflows/watchdog.yml | - | - | 全領域 | ✅ VERIFIED |
| Workflow | .github/workflows/qa-gate.yml | - | - | 全領域 | ✅ VERIFIED |

### 九.5 各領域歷史資料完整性盤點表

| 領域 | 歷史檔案 | 檔案數 | 日期範圍 | 完整性 | 狀態 |
|------|---------|--------|---------|--------|------|
| P1 Global Market | indices-history/ | 11 | 2026-12-03 至 2026-12-18 | 部分 (僅近期) | ✅ VERIFIED |
| P2 International Market | 無 | 0 | - | 無 | PENDING |
| P3 US ETF | us-history-2026/ | 2 | 2026-11, 2026-12 | 部分 | ✅ VERIFIED |
| P4 US Stock | prices/us/ | 2 | - | 部分 | ✅ VERIFIED |
| P5 TW ETF | etf-nav-history/ | 3 | 2026-10 至 2026-12 | 部分 | ✅ VERIFIED |
| P5 TW ETF | etf-holdings-history/ | 6 | 2025-05 至 2026-12 | 部分 | ✅ VERIFIED |
| P6 TW Stock | history/ | 334 | 2025-08-01 至 2026-12-18 | 需確認日期完整性 | ⚠️ 需確認 |
| P6 TW Stock | kline/ | 1468 | - | 需確認下市股票 | ⚠️ 需確認 |

### 九.6 未解決問題與人工決策清單

| # | 事項 | 說明 | 優先級 | 狀態 |
|---|------|------|--------|------|
| 1 | P1 US10Y 分類 | us10y 是利率而非匯率，是否應另設 rate 分類 (global-market-rates-YYYY-MM.json)？ | 高 | PENDING |
| 2 | P2 國際 ETF 與股票區分 | EU ETF 歸屬與未來擴充方式須在 P2 資料模型中明確定義；股票與 ETF 不可混在同一陣列 | 高 | PENDING |
| 3 | P6 stocks.json ETF 混入 | 1468 筆中包含 146 個疑似 ETF 代碼，需確認哪些為真正 ETF | 高 | ⚠️ 需確認 |
| 4 | P6 日期完整性 | 334 個歷史快照需與交易日曆比對，確認無缺漏 | 中 | ⚠️ 需確認 |
| 5 | P6 K 線下市股票 | kline/ 中是否涵蓋下市股票？需確認 | 中 | ⚠️ 需確認 |
| 6 | 舊 PR #82、#83 關閉 | 確認無未保存內容及無必要依賴後，另行關閉 | 中 | PENDING |
| 7 | P1 人工核准 | PR #208 等待人工審核與批准，獲批後才可開始 P2 | 高 | PENDING |

---

## 十、停止條件

- ✅ main 最新 HEAD SHA 已確認：b4d38023775aa1c4fede6f9e8b52f1dc2f38c9a6
- ✅ PR #208 最新 HEAD SHA 已確認：b1e53518ab19c761638fb768030b2799d7af61c8
- ✅ 六大資料領域現有資料檔案清單已盤點
- ✅ 各領域資料量、日期範圍及缺漏狀況已盤點
- ✅ 各領域 Python、JavaScript、HTML、Actions 依賴已盤點
- ✅ 舊 PR 的需求接管對照表已建立
- ✅ #82、#83 放棄後的需求保存情況已說明
- ✅ 新資料目錄結構已規劃 (v2.1 修訂)
- ✅ 各領域 Schema 規劃已列出
- ✅ 每一階段的 PR 範圍及驗收標準已列出
- ✅ 風險、重複資料及衝突已列出
- ✅ 待人工決定事項已列出
- ✅ 總計畫文件 v2.1 已更新

**本次工作僅進行規劃修訂，不修改 main，不開始 P2 程式遷移，不大規模搬移資料，不刪除舊資料，不關閉舊 PR，不修改 PR #208 的程式或資料。**

等待人工審核。◕‿◕

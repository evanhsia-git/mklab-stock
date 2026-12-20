# MKLAB 六大領域舊資料退役總清單與遷移文件整理

## 文件資訊

| 項目 | 內容 |
|------|------|
| 專案 | evanhsia-git/mklab-stock |
| 文件位置 | docs/plans/V2_2_RETIREMENT_INVENTORY.md |
| 版本 | v2.2 |
| 狀態 | 規劃階段，等待人工審核 |
| 相關 PR | #211 (v2.2 批次 A, Draft), #208 (P1 global-market, Draft) |
| 盤點日期 | 2026-12-20 (Asia/Taipei) |
| main HEAD SHA | b4d38023775aa1c4fede6f9e8b52f1dc2f38c9a6 |
| 分支 | plan/v2.2-retirement-inventory |

---

## 一、監獻原則（不可違反）

1. **只提交文件盤點及文件整理**，不執行任何正式資料遷移。
2. **不刪除、不改名、不覆蓋正式資料**。
3. **不切換正式讀寫入口**。
4. **不合併 PR**。
5. **維持 Draft，等待人工審查**。
6. PR #211 繼續維持 Draft，不合併，不開始批次 B。
7. 不修改 daily-update.yml。
8. 不停止舊資料讀取或寫入。

---

## 二、六大領域舊資料退役總清單

### 2.1 P1 Global Market

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/indices.json | 全球市場指數、ETF、宏觀指標綜合檔 (21指數+19ETF+8macro) | P1 | data/global-market/global-market-indices-YYYY-MM.json + global-market-macro-YYYY-MM.json | Python (fetch_data.py) | JS data-client.js, QA | 與新架構部分重複 (macro 部分) | 高 (包含歷史 macro 資料) | 遷移後退役 | 新架構 global-market 月份檔案 QA 通過，前端回退機制驗證通過 | skills/data/fetch_data.py run_indices(), assets/js/data-client.js indices()/macro() |
| data/indices-history/ | 每日全球市場歷史快照 (11個檔案, 2026-12-03 至 2026-12-18) | P1 | 新架構月份檔案本身保存歷史 (無需獨立 history) | Python (fetch_data.py) | QA, 分析 | 不重複 (每日快照) | 高 | 遷移後退役 | 新架構月份檔案涵蓋相同日期範圍 | skills/data/fetch_data.py 歷史快照區塊 |
| data/global-history-2026/ | 全球市場歷史月檔 (2個檔案, 2026-11, 2026-12) | P1 | data/global-market/*-YYYY-MM.json | Python (fetch_global_history.py) | QA | 不重複 | 中 | 遷移後退役 | 新架構 global-market 月份檔案驗證通過 | skills/data/fetch_global_history.py |

### 2.2 P2 International Market

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/indices.json (etfs 欄位, 8個國際 ETF) | 國際 ETF 基本資料 (CN/HK/JP/EU) | P2 | data/international-market/international-etfs-YYYY-MM.json + international-etfs-info.json | Python (fetch_data.py) | JS data-client.js | 與新架構部分重複 | 中 | 遷移後退役 | P2 架構驗證通過，國際 ETF 與股票分離確認 | skills/data/fetch_data.py, assets/js/data-client.js |
| data/index-holdings/ | 指數成分持股 (DIA, QQQ, SOXX, VOO) | P2/P3 | 待確認 (P3 US ETF holdings) | Python (fetch_index_holdings.py) | 網頁 | 不重複 | 中 | 待確認 | P3 US ETF 架構確認 | skills/data/fetch_index_holdings.py |
| data/index-proxy.json | 指數代理資料 | P2 | 待確認 | 未知 | 網頁 | 未知 | 中 | 待確認 | 確認資料來源及用途 | data/index-proxy.json |
| data/global-history-2026/ | 全球市場歷史月檔 (含國際市場) | P2 | data/international-market/*-YYYY-MM.json | Python (fetch_global_history.py) | QA | 不重複 | 中 | 遷移後退役 | P2 架構驗證通過 | skills/data/fetch_global_history.py |

### 2.3 P3 US ETF

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/us/us-etfs.json | 美國 ETF 基本資料 (120 筆) | P3 | data/us-etf/us-etf-info.json + us-etf-market-YYYY-MM.json | Python (fetch_us_data.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P3 架構驗證通過，ETF 與股票分離確認 | skills/data/fetch_us_data.py |
| data/us/kline/*.json | 美國 ETF/股票 K 線 (約 500+ 個檔案) | P3/P4 | data/us-etf/*-market-YYYY-MM.json + data/us-stock/*-market-YYYY-MM.json | Python (fetch_us_kline.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P3/P4 架構驗證通過 | skills/data/fetch_us_kline.py |
| data/us-history-2026/ | 美國歷史月檔 (2個檔案, 2026-11, 2026-12) | P3/P4 | data/us-etf/*-YYYY-MM.json + data/us-stock/*-YYYY-MM.json | Python | QA | 不重複 | 中 | 遷移後退役 | P3/P4 架構驗證通過 | data/us-history-2026/ |
| data/us/index-universe.json | 美國指數成分候選池 | P3/P4 | 待確認 | Python | 網頁 | 未知 | 中 | 待確認 | 確認資料用途 | data/us/index-universe.json |

### 2.4 P4 US Stock

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/us/us-stocks.json | 美國個股基本資料 (527 筆) | P4 | data/us-stock/us-stock-info.json + us-stock-market-YYYY-MM.json | Python (fetch_us_data.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P4 架構驗證通過 | skills/data/fetch_us_data.py |
| data/prices/us/ | 美國價格年份檔案 (2個檔案, 2025, 2026) | P4 | data/us-stock/*-market-YYYY-MM.json | Python | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P4 架構驗證通過 | data/prices/us/ |
| data/us/us-edgar.json | SEC EDGAR 基本資料 | P4 | data/us-stock/*-corporate-YYYY-MM.json | Python (fetch_sec_edgar.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P4 架構驗證通過 | skills/data/fetch_sec_edgar.py |

### 2.5 P5 TW ETF

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/etf-meta.json | ETF 主資料 (375 筆) | P5 | data/tw-etf/tw-etf-info.json + tw-etf-market-YYYY-MM.json | Python (fetch_etf_meta.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P5 架構驗證通過 | skills/data/fetch_etf_meta.py |
| data/etf-holdings.json | ETF 持股資料 (372 筆) | P5 | data/tw-etf/tw-etf-holdings-YYYY-MM.json | Python (fetch_etf_holdings_*.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P5 架構驗證通過 | skills/data/fetch_etf_holdings_*.py |
| data/etf-nav.json | ETF NAV 資料 | P5 | data/tw-etf/tw-etf-market-YYYY-MM.json | Python (fetch_etf_nav.py) | 網頁, QA | 與新架構部分重複 | 高 | 遷移後退役 | P5 架構驗證通過 | skills/data/fetch_etf_nav.py |
| data/tw-etf-meta.json | TW ETF 靜態主資料 (373 筆) | P5 | data/tw-etf/tw-etf-info.json | Python | 網頁 | 與 etf-meta.json 部分重複 | 高 | 整合後退役 | P5 架構驗證通過 | data/tw-etf-meta.json |
| data/tw-etf-data-status.json | TW ETF 數據狀態 (373 筆) | P5 | data/tw-etf/*-YYYY-MM.json | Python | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P5 架構驗證通過 | data/tw-etf-data-status.json |
| data/tw-etf-fees.json | TW ETF 費率 (373 筆) | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | Python (fetch_etf_fees.py) | 網頁, QA | 與 etf-fees.csv 部分重複 | 高 | 保留 (費率 SSOT) | 費率單一來源確認 | skills/data/fetch_etf_fees.py |
| data/etf-fees.csv | ETF 費率 CSV (370 列) | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | Python/MoneyDJ | 網頁, QA | 與 tw-etf-fees.json 部分重複 | 高 | 保留 (費率來源) | 費率單一來源確認 | data/etf-fees.csv |
| data/etf-holdings-history/ | ETF 持股歷史 (6個 TSV 檔案) | P5 | data/tw-etf/tw-etf-holdings-YYYY-MM.json | Python | 網頁 | 不重複 | 高 | 遷移後退役 | P5 架構驗證通過 | data/etf-holdings-history/ |
| data/etf-nav-history/ | ETF NAV 歷史 (3個 CSV 檔案) | P5 | data/tw-etf/tw-etf-market-YYYY-MM.json | Python | 網頁 | 不重複 | 高 | 遷移後退役 | P5 架構驗證通過 | data/etf-nav-history/ |
| data/etf-classified.json | ETF 分類 (375 筆) | P5 | data/tw-etf/tw-etf-info.json | Python (classify_etf.py) | 網頁 | 與 etf-meta.json 部分重複 | 中 | 整合後退役 | P5 架構驗證通過 | skills/data/classify_etf.py |
| data/etf-yield.json | ETF 配息資料 | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | Python (fetch_etf_yield.py) | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P5 架構驗證通過 | skills/data/fetch_etf_yield.py |
| data/etf-shares.json | ETF  shares 資料 | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | Python | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P5 架構驗證通過 | data/etf-shares.json |
| data/etf-official.json | ETF 官方資料 | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | Python | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P5 架構驗證通過 | data/etf-official.json |
| data/etf-supplement.json | ETF 補充資料 | P5 | 待確認 | Python | 網頁 | 未知 | 低 | 待確認 | 確認資料用途 | data/etf-supplement.json |
| data/etf-source-urls.json | ETF 來源 URL 登記 | P5 | 待確認 (設定類, 永久保留) | 人工 | 網頁 | 不重複 | 高 | 永久保留 (D 類) | 確認無等效替代 | data/etf-source-urls.json |
| data/ETF_SOURCE_REGISTRY.md | ETF 來源登記文件 | P5 | 待確認 (設定類, 永久保留) | 人工 | 網頁 | 不重複 | 高 | 永久保留 (D 類) | 確認無等效替代 | data/ETF_SOURCE_REGISTRY.md |
| data/etf-categories.json | ETF 分類規則 | P5 | data/tw-etf/tw-etf-info.json | 人工/Python | 網頁 | 與新架構部分重複 | 中 | 整合後退役 | P5 架構驗證通過 | data/etf-categories.json |
| data/ETF_DATA_ENHANCEMENT_PLAN.md | ETF 數據增強計畫 | P5 | 待確認 (文件類) | 人工 | 網頁 | 不重複 | 中 | 封存 | 確認無等效替代 | data/ETF_DATA_ENHANCEMENT_PLAN.md |
| data/ETF_FEE_CORRECTION_LIST.csv | ETF 費率修正清單 | P5 | data/tw-etf/tw-etf-corporate-YYYY-MM.json | 人工 | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P5 架構驗證通過 | data/ETF_FEE_CORRECTION_LIST.csv |

### 2.6 P6 TW Stock (最大且風險最高)

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/stocks.json | TW 股票基本資料 (1468 筆) | P6 | data/tw-stock/tw-stock-info.json + tw-stock-market-YYYY-MM.json | Python (fetch_data.py) | JS, QA | 與新架構部分重複 | 極高 | 遷移後退役 | P6 架構驗證通過，1468 筆完整比對 | skills/data/fetch_data.py |
| data/kline/*.json | TW 個股 K 線 (1468 個檔案) | P6 | data/tw-stock/tw-stock-market-YYYY-MM.json | Python (build_kline.py) | JS, QA | 與新架構部分重複 | 極高 | 遷移後退役 | P6 架構驗證通過，逐代碼比對 | skills/data/build_kline.py |
| data/prices/tw/ | TW 價格年份檔案 (16個檔案, 2011-2026) | P6 | data/tw-stock/tw-stock-market-YYYY-MM.json | Python (append_prices.py) | JS, QA | 與 kline/ 部分重複 | 極高 | 遷移後退役 | P6 架構驗證通過 | skills/data/append_prices.py |
| data/history/ | 每日歷史快照 (334個檔案, 2025-08 至 2026-12) | P6 | data/tw-stock/*-YYYY-MM.json | Python (sanitize_snapshot.py) | QA | 不重複 | 極高 | 遷移後退役 | P6 架構驗證通過 | skills/data/sanitize_snapshot.py |
| data/official-fundamentals.json | 官方基本面資料 | P6 | data/tw-stock/tw-stock-financial-YYYY-MM.json | Python (fetch_official_fundamentals.py) | QA | 與新架構部分重複 | 高 | 遷移後退役 | P6 架構驗證通過 | skills/data/fetch_official_fundamentals.py |
| data/market-extras.json | 官方加值資料 | P6 | data/tw-stock/tw-stock-financial-YYYY-MM.json | Python (fetch_market_extras.py) | QA | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | skills/data/fetch_market_extras.py |
| data/corporate-actions.json | 公司行為資料 | P6 | data/tw-stock/tw-stock-corporate-YYYY-MM.json | Python (corporate_actions.py) | QA | 與新架構部分重複 | 高 | 遷移後退役 | P6 架構驗證通過 | skills/data/corporate_actions.py |
| data/corporate-actions-candidates.json | 公司行為候選資料 | P6 | data/tw-stock/tw-stock-corporate-YYYY-MM.json | Python | QA | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | skills/data/corporate_actions.py |
| data/corporate-actions-schedule.json | 公司行為排程 | P6 | data/tw-stock/tw-stock-corporate-YYYY-MM.json | Python | QA | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | skills/data/corporate_actions.py |
| data/twii-long.json | TWII 長期資料 | P6 | data/tw-stock/tw-stock-market-YYYY-MM.json | Python | JS, QA | 與新架構部分重複 | 高 | 遷移後退役 | P6 架構驗證通過 | data/twii-long.json |
| data/twii_kdata.js | TWII K 線 JS | P6 | data/tw-stock/tw-stock-market-YYYY-MM.json | Python | JS | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | data/twii_kdata.js |
| data/indices-config.json | 指數設定 | P6 | data/tw-stock/tw-stock-info.json | 人工 | 網頁 | 與新架構部分重複 | 低 | 整合後退役 | P6 架構驗證通過 | data/indices-config.json |
| data/symbol-map.json | 代碼映射 | P6 | data/tw-stock/tw-stock-info.json | 人工 | 網頁 | 與新架構部分重複 | 低 | 整合後退役 | P6 架構驗證通過 | data/symbol-map.json |
| data/industry.json | 產業分類 | P6 | data/tw-stock/tw-stock-info.json | Python (compute_industry.py) | 網頁 | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | skills/data/compute_industry.py |
| data/industry-codes.json | 產業代碼對照 | P6 | data/tw-stock/tw-stock-info.json | 人工 | 網頁 | 與新架構部分重複 | 中 | 整合後退役 | P6 架構驗證通過 | data/industry-codes.json |
| data/coverage.json | 覆蓋率報告 | P6 | data/tw-stock/*-YYYY-MM.json | Python | QA | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | data/coverage.json |
| data/gaps.json | 缺漏報告 | P6 | data/tw-stock/*-YYYY-MM.json | Python | QA | 與新架構部分重複 | 中 | 遷移後退役 | P6 架構驗證通過 | data/gaps.json |
| data/gaps/p3_untreaded_candidate_analysis.json | P3 未交易候選分析 | P6 | 待確認 | Python | QA | 未知 | 低 | 待確認 | 確認資料用途 | data/gaps/p3_untreaded_candidate_analysis.json |

### 2.7 通用/共享資料 (不屬於單一領域)

| 舊路徑 | 資料用途 | 所屬領域 | 新架構對應 | 寫入者 | 讀取者 | 資料重複情況 | 歷史價值 | 退役建議 | 退役條件 | 證據 |
|--------|---------|---------|-----------|--------|--------|-------------|---------|---------|---------|------|
| data/fetch-log.json | 抓取狀態日誌 | 通用 | 待確認 (Status 系統) | Python (update_state.py) | QA, Watchdog | 不重複 | 高 | 永久保留 (D 類) | 確認 Status 系統獨立性 | scripts/update_state.py |
| data/manifest.json | 資料清單 | 通用 | 待確認 | Python | QA | 與新架構部分重複 | 中 | 遷移後退役 | 新架構 manifest 驗證通過 | data/manifest.json |
| data/qa-report.md | QA 報告 | 通用 | 待確認 | 人工 | 網頁 | 不重複 | 中 | 封存 | 確認無等效替代 | data/qa-report.md |
| data/qa-result.json | QA 結果 | 通用 | 待確認 | QA Gate | 網頁 | 不重複 | 中 | 封存 | 確認無等效替代 | data/qa-result.json |
| data/digest/ | 每日摘要 (約 80個檔案) | 通用 | 待確認 | Python (build_digest.py) | 網頁 | 不重複 | 中 | 封存 | 確認無等效替代 | skills/data/build_digest.py |
| data/raw/ | 原始資料 (TWSE/TPEX/官方) | 通用 | 待確認 | 人工/Python | 網頁 | 不重複 | 高 | 永久保留 (C 類) | 確認原始資料封存 | data/raw/ |
| data/reference/ | 參考資料 (除牌、上市日期、交易日曆) | 通用 | 待確認 | 人工 | 網頁 | 不重複 | 高 | 永久保留 (D 類) | 確認無等效替代 | data/reference/ |
| data/schema/ | JSON Schema 定義 (11個檔案) | 通用 | data/schema/v2.2-domain-separation.schema.json | 人工 | QA, Python | 與新架構部分重複 | 高 | 整合後退役 | 新架構 Schema 驗證通過 | data/schema/ |
| data/tmp/ | 臨時檔案 (prices_audit) | 通用 | 待確認 | Python | 開發 | 不重複 | 低 | 評估刪除 | 確認無正在進行的審計 | data/tmp/ |

---

## 三、程式與腳本依賴盤點

### 3.1 skills/data/ Python 寫入程式

| 程式 | 寫入目標 | 所屬領域 | 新架構對應 | 退役建議 |
|------|---------|---------|-----------|---------|
| skills/data/fetch_data.py | data/indices.json, data/stocks.json, data/history/*, data/global-market/* | P1, P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_us_data.py | data/us/us-etfs.json, data/us/us-stocks.json | P3, P4 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_etf_meta.py | data/etf-meta.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_etf_holdings_*.py | data/etf-holdings.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_etf_nav.py | data/etf-nav.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_etf_fees.py | data/etf-fees.csv, data/tw-etf-fees.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_etf_yield.py | data/etf-yield.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/build_kline.py | data/kline/* | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/compute_indicators.py | 技術指標 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_official_fundamentals.py | data/official-fundamentals.json | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_market_extras.py | data/market-extras.json | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_index_holdings.py | data/index-holdings/* | P2/P3 | 待確認 | 重構為共用 writer |
| skills/data/fetch_sec_edgar.py | data/us/us-edgar.json | P4 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_global_history.py | data/global-history-2026/ | P1/P2 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/append_prices.py | data/prices/tw/*, data/prices/us/* | P6, P4 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/corporate_actions.py | data/corporate-actions.json | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/compute_industry.py | data/industry.json | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/classify_etf.py | data/etf-classified.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/integrate_etf_holdings.py | data/etf-holdings.json | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/integrate_etf_extras.py | 額外 ETF 資料 | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/integrate_market_extras.py | data/market-extras.json | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/integrate_official_company.py | 官方公司資料 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/import_official_fundamentals.py | 官方基本面匯入 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/parse_etf_meta.py | ETF meta 解析 | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/repair_history.py | 歷史修復 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/sanitize_snapshot.py | 快照清理 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/schema_validator.py | Schema 驗證 | 通用 | v2.2 Schema | 保留 (QA 機制) |
| skills/data/data_rules.py | 資料品質規則 | 通用 | v2.2 QA | 保留 (QA 機制) |
| skills/data/scope_rules.py | 範圍規則 | 通用 | v2.2 QA | 保留 (QA 機制) |
| skills/data/compute_periods.py | 漲跌幅期間 | P6 | v2.2 QA | 保留 (QA 機制) |
| skills/data/fetch_split_schedule.py | 股利除權息排程 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/accumulate_etf_holdings_history.py | ETF 持股歷史累積 | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/etf_fee_rules.py | ETF 費率規則 | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/etf_holdings_diff.py | ETF 持股差異 | P5 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/detect_corporate_actions.py | 公司行為偵測 | P6 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/backfill_history.py | 歷史回補 | 通用 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/backfill_futures_etf_history.py | 期貨 ETF 歷史回補 | P3 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/backfill_futures_etf_write.py | 期貨 ETF 寫入 | P3 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/build_digest.py | 每日摘要 | 通用 | 待確認 | 重構為共用 writer |
| skills/data/fetch_us_universe.py | 美國指數成分池 | P3/P4 | 待確認 | 重構為共用 writer |
| skills/data/fetch_us_returns.py | 美股報酬率 | P4 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/fetch_us_kline.py | 美股 K 線 | P4 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/date_utils.py | 日期工具 | 通用 | v2.2 shared_writer | 重構為共用 writer |
| skills/data/v2_2_shared_writer.py | 共用寫入器 (新) | 通用 | v2.2 架構 | 新建立 (PR #211) |

### 3.2 scripts/ 讀取及整合程式

| 程式 | 用途 | 所屬領域 | 新架構對應 | 退役建議 |
|------|------|---------|-----------|---------|
| scripts/update_state.py | 狀態管理 | 通用 | 待確認 (Status 系統) | 保留 (Status 系統) |
| scripts/mklab_watchdog.py | 看門狗監控 | 通用 | 待確認 | 保留 (Watchdog 機制) |
| scripts/quality_sentinel.py | 品質哨兵 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/ci_qa_verdict.py | CI QA 判定 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/database_audit.py | 資料庫稽核 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/mklab_db_quality.py | 資料庫品質 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/build_pages.py | 頁面建置 | 通用 | 待確認 | 保留 (網站建置) |
| scripts/build_tw_etf_b.py | TW ETF B 方案建置 | P5 | 待確認 | 保留 (P5 專用) |
| scripts/compare_etf_b.py | ETF B 比較 | P5 | 待確認 | 保留 (P5 專用) |
| scripts/lkg_manager.py | LKG 管理 | 通用 | 待確認 | 保留 (LKG 機制) |
| scripts/retry_classifier.py | 重試分類 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/telegram_notify.py | Telegram 通知 | 通用 | 待確認 | 保留 (通知機制) |
| scripts/telegram_report.py | Telegram 報告 | 通用 | 待確認 | 保留 (通知機制) |
| scripts/watchdog_telegram.py | Watchdog Telegram | 通用 | 待確認 | 保留 (Watchdog 機制) |
| scripts/sync_quality_sentinel.sh | 哨兵同步腳本 | 通用 | v2.2 QA | 保留 (QA 機制) |
| scripts/verify_pcf_nav.py | PCF NAV 驗證 | P5 | 待確認 | 保留 (P5 專用) |
| scripts/analyze_p3_untreaded.py | P3 未交易分析 | P6 | 待確認 | 保留 (P3 專用) |
| scripts/db_status_message.py | 資料庫狀態訊息 | 通用 | 待確認 | 保留 (Status 系統) |

### 3.3 assets/js/ 前端讀取程式

| 程式 | 讀取目標 | 所屬領域 | 新架構對應 | 退役建議 |
|------|---------|---------|-----------|---------|
| assets/js/data-client.js | data/indices.json, data/stocks.json, data/history/*, data/global-market/* | P1, P6 | v2.2 新架構 | 重構 (已在 PR #211 修正) |
| assets/js/mklab-core.js | data/*.json | 全領域 | v2.2 新架構 | 重構 |
| assets/js/mklab-chart.js | data/*.json | 全領域 | v2.2 新架構 | 重構 |
| assets/js/mklab-returns.js | data/*.json | 全領域 | v2.2 新架構 | 重構 |
| assets/js/screener-dcf.js | data/*.json | 全領域 | v2.2 新架構 | 重構 |
| assets/js/valuation.js | data/*.json | 全領域 | v2.2 新架構 | 重構 |

### 3.4 HTML 頁面

| 頁面 | 用途 | 所屬領域 | 新架構對應 | 退役建議 |
|------|------|---------|-----------|---------|
| index.html | 主頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-screener.html | 篩選器 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-us.html | 美股頁面 | P3/P4 | v2.2 新架構 | 重構 |
| mklab-stock-status.html | 狀態頁面 | 通用 | v2.2 新架構 | 重構 |
| mklab-stock-backtest.html | 回測頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-research.html | 研究頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-compare.html | 比較頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-sources.html | 來源頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-industry.html | 產業頁面 | P6 | v2.2 新架構 | 重構 |
| mklab-stock-digest.html | 摘要頁面 | 通用 | v2.2 新架構 | 重構 |
| mklab-stock-log.html | 日誌頁面 | 通用 | v2.2 新架構 | 重構 |
| mklab-stock-portfolio.html | 投資組合頁面 | 全領域 | v2.2 新架構 | 重構 |
| mklab-stock-help.html | 說明頁面 | 通用 | v2.2 新架構 | 重構 |
| mklab-stock-watchlist.html | 觀察清單頁面 | 全領域 | v2.2 新架構 | 重構 |

### 3.5 GitHub Actions Workflows

| Workflow | 用途 | 所屬領域 | 新架構對應 | 退役建議 |
|----------|------|---------|-----------|---------|
| .github/workflows/daily-update.yml | 每日資料更新 | 全領域 | v2.2 架構 | 重構 (新架構寫入目標) |
| .github/workflows/watchdog.yml | 看門狗監控 | 通用 | v2.2 架構 | 保留 (Watchdog 機制) |
| .github/workflows/qa-gate.yml | QA 閘門 | 通用 | v2.2 QA | 保留 (QA 機制) |
| .github/workflows/github-pages.yml | GitHub Pages 建置 | 通用 | v2.2 架構 | 保留 (網站建置) |
| .github/workflows/backfill-futures-etf.yml | 期貨 ETF 回補 | P3 | v2.2 架構 | 保留 (P3 專用) |
| .github/workflows/lkg-promote.yml | LKG 提升 | 通用 | v2.2 架構 | 保留 (LKG 機制) |
| .github/workflows/telegram-notify.yml | Telegram 通知 | 通用 | v2.2 架構 | 保留 (通知機制) |
| .github/workflows/telegram-test.yml | Telegram 測試 | 通用 | v2.2 架構 | 保留 (通知機制) |

---

## 四、舊檔案與新架構對照表

| 舊檔案類別 | 舊路徑範例 | 新架構路徑 | 狀態 |
|-----------|-----------|-----------|------|
| Global Market 指數 | data/indices.json (indices 欄位) | data/global-market/global-market-indices-YYYY-MM.json | ⏳ 待遷移 (PR #208) |
| Global Market Macro | data/indices.json (macro 欄位) | data/global-market/global-market-macro-YYYY-MM.json | ⏳ 待遷移 (PR #208) |
| Global Market Sentiment | 無 | data/global-market/global-market-sentiment-YYYY-MM.json | ⏳ 預留空 |
| Global Market Economics | 無 | data/global-market/global-market-economics-YYYY-MM.json | ⏳ 預留空 |
| International Stock | data/indices.json (部分) | data/international-market/international-stocks-YYYY-MM.json | ⏳ P2 規劃中 |
| International ETF | data/indices.json (etfs 欄位, 8個) | data/international-market/international-etfs-YYYY-MM.json | ⏳ P2 規劃中 |
| US ETF Info | data/us/us-etfs.json | data/us-etf/us-etf-info.json | ⏳ P3 規劃中 |
| US ETF Market | data/us/kline/*.json | data/us-etf/us-etf-market-YYYY-MM.json | ⏳ P3 規劃中 |
| US ETF Holdings | data/etf-holdings.json (部分) | data/us-etf/us-etf-holdings-YYYY-MM.json | ⏳ P3 規劃中 |
| US ETF Corporate | data/us/index-universe.json | data/us-etf/us-etf-corporate-YYYY-MM.json | ⏳ P3 規劃中 |
| US Stock Info | data/us/us-stocks.json | data/us-stock/us-stock-info.json | ⏳ P4 規劃中 |
| US Stock Market | data/prices/us/* | data/us-stock/us-stock-market-YYYY-MM.json | ⏳ P4 規劃中 |
| US Stock Financial | data/us/us-edgar.json | data/us-stock/us-stock-financial-YYYY-MM.json | ⏳ P4 規劃中 |
| US Stock Corporate | data/us/index-universe.json | data/us-stock/us-stock-corporate-YYYY-MM.json | ⏳ P4 規劃中 |
| TW ETF Info | data/etf-meta.json, data/tw-etf-meta.json | data/tw-etf/tw-etf-info.json | ⏳ P5 規劃中 |
| TW ETF Market | data/etf-nav.json, data/prices/tw/* | data/tw-etf/tw-etf-market-YYYY-MM.json | ⏳ P5 規劃中 |
| TW ETF Holdings | data/etf-holdings.json | data/tw-etf/tw-etf-holdings-YYYY-MM.json | ⏳ P5 規劃中 |
| TW ETF Corporate | data/tw-etf-fees.json, data/etf-fees.csv | data/tw-etf/tw-etf-corporate-YYYY-MM.json | ⏳ P5 規劃中 |
| TW Stock Info | data/stocks.json | data/tw-stock/tw-stock-info.json | ⏳ P6 規劃中 |
| TW Stock Market | data/kline/*, data/prices/tw/* | data/tw-stock/tw-stock-market-YYYY-MM.json | ⏳ P6 規劃中 |
| TW Stock Financial | data/official-fundamentals.json | data/tw-stock/tw-stock-financial-YYYY-MM.json | ⏳ P6 規劃中 |
| TW Stock Corporate | data/corporate-actions.json | data/tw-stock/tw-stock-corporate-YYYY-MM.json | ⏳ P6 規劃中 |

---

## 五、Python/JS/HTML/Actions 依賴矩陣

| 依賴類型 | 檔案 | 讀取 | 寫入 | 相關領域 | 退役風險 |
|---------|------|------|------|---------|---------|
| Python | skills/data/fetch_data.py | data/stocks.json, indices.json, etf-meta.json, etf-holdings.json | data/stocks.json, indices.json, etf-*.json, history/*, indices-history/*, global-market/* | P1, P5, P6 | 高 (核心寫入) |
| Python | skills/data/fetch_us_data.py | - | data/us/us-etfs.json, us-stocks.json | P3, P4 | 高 (核心寫入) |
| Python | scripts/update_state.py | data/fetch-log.json | data/fetch-log.json | 全領域 | 高 (Status 系統) |
| Python | scripts/mklab_watchdog.py | data/stocks.json, fetch-log.json | - | 全領域 | 中 (監控) |
| Python | scripts/quality_sentinel.py | data/stocks.json (線上) | - | 全領域 | 中 (QA) |
| JS | assets/js/data-client.js | data/stocks.json, indices.json, history/*, global-market/* | - | P1, P6 | 高 (前端讀取) |
| JS | assets/js/mklab-core.js | data/*.json | - | 全領域 | 高 (前端核心) |
| Workflow | .github/workflows/daily-update.yml | - | - | 全領域 | 高 (CI 寫入) |
| Workflow | .github/workflows/watchdog.yml | - | - | 全領域 | 中 (CI 監控) |
| Workflow | .github/workflows/qa-gate.yml | - | - | 全領域 | 中 (QA 閘門) |

---

## 六、歷史資料保留與遷移策略

### 6.1 保留原則

| 分類 | 說明 | 檔案範例 |
|------|------|---------|
| A. 相容入口 | 新架構讀寫切換後才可評估移除 | data/indices.json, data/stocks.json |
| B. 重複資料 | 必須完成逐欄位及逐筆核對後才可評估移除 | data/etf-meta.json vs data/tw-etf-meta.json |
| C. 歷史資料 | 原則上保留封存；不得只因格式改變而刪除 | data/history/*, data/kline/*, data/us/kline/* |
| D. 設定／規則／來源登記 | 沒有等效替代機制就永久保留 | data/etf-source-urls.json, data/reference/*, data/raw/* |

### 6.2 遷移策略

| 階段 | 內容 | 依賴 | 風險 |
|------|------|------|------|
| 階段 1 | P1 Global Market 架構驗證 | PR #208 QA 通過 | 中 |
| 階段 2 | P2 International Market 架構規劃 | P1 驗收 | 中 |
| 階段 3 | P3 US ETF 架構規劃 | P1 驗收 | 中 |
| 階段 4 | P4 US Stock 架構規劃 | P1 驗收 | 中 |
| 階段 5 | P5 TW ETF 架構規劃 | P1 驗收 | 中 |
| 階段 6 | P6 TW Stock 架構規劃 (最後) | P1-P5 驗收 | 高 |

### 6.3 退役順序建議

| 順序 | 領域 | 原因 |
|------|------|------|
| 1 | P1 Global Market | 已有 PR #208 基礎，風險較低 |
| 2 | P2 International Market | 資料量較小，國際 ETF 只有 8 個 |
| 3 | P3 US ETF | 與 TW ETF 完全隔離，風險可控 |
| 4 | P4 US Stock | 與 US ETF 隔離，資料量中等 |
| 5 | P5 TW ETF | 與 TW Stock 隔離，有官方來源保護 |
| 6 | P6 TW Stock | 最大且風險最高，必須最後處理 |

---

## 七、未來退役順序及阻擋條件

| 領域 | 阻擋條件 | 狀態 |
|------|---------|------|
| P1 Global Market | 新架構月份檔案 QA 通過，前端回退機制驗證通過，indices.json 相容讀取驗證通過 | ⏳ PR #208 Draft |
| P2 International Market | 國際 ETF 與股票分離確認，EU ETF 歸屬明確 | ⏳ P1 驗收後 |
| P3 US ETF | ETF 與股票完全隔離，持股依官方公告頻率 | ⏳ P1 驗收後 |
| P4 US Stock | 與 US ETF 完全隔離，財務資料完整性 | ⏳ P1 驗收後 |
| P5 TW ETF | 費率單一來源確認，持股更新頻率依官方公告 | ⏳ P1 驗收後 |
| P6 TW Stock | 1468 筆完整比對，K 線逐代碼比對，每日更新不中斷 | ⏳ P1-P5 驗收後 |

---

## 八、尚待人工決策事項

| # | 事項 | 說明 | 優先級 | 狀態 |
|---|------|------|--------|------|
| 1 | P1 US10Y 分類 | us10y 是利率而非匯率，是否應另設 rate 分類？ | 高 | PENDING (PR #211 已評估) |
| 2 | P2 國際 ETF 與股票區分 | EU ETF 歸屬與未來擴充方式須在 P2 資料模型中明確定義 | 高 | PENDING |
| 3 | P6 stocks.json ETF 混入 | 1468 筆中包含 146 個疑似 ETF 代碼，需確認哪些為真正 ETF | 高 | PENDING |
| 4 | P6 日期完整性 | 334 個歷史快照需與交易日曆比對，確認無缺漏 | 中 | PENDING |
| 5 | 舊 PR #82、#83 關閉 | 確認無未保存內容及無必要依賴後，另行關閉 | 中 | PENDING |
| 6 | data/raw/ 原始資料封存 | 確認原始資料永久保存機制 | 中 | PENDING |
| 7 | data/reference/ 參考資料 | 確認除牌、上市日期、交易日曆永久保存 | 中 | PENDING |
| 8 | data/etf-source-urls.json | 確認 ETF 來源 URL 登記永久保留 | 中 | PENDING |

---

## 九、現有遷移/計畫文件盤點

| 文件 | 位置 | 內容摘要 | 是否為正式遷移報告 | 狀態 |
|------|------|---------|------------------|------|
| DOMAIN_SEPARATION_V2_PLAN.md | docs/plans/ | 六大領域獨立化總計畫 v2.1 | 否 (規劃文件) | ✅ VERIFIED |
| V2_2_BATCH_PLAN.md | docs/plans/ | 批次實施方案 A-E | 否 (規劃文件) | ✅ VERIFIED |
| ETF_B_PLAN_PREPARATION_REPORT.md | docs/etf-audit/ | ETF B 方案遷移準備報告 | 否 (ETF B 專項) | ✅ VERIFIED |
| ETF_TW_US_UNIFICATION_PLAN.md | docs/etf-audit/ | TW/US ETF 統一計畫 | 否 (ETF 專項) | ✅ VERIFIED |
| ETF_B_PRE_MIGRATION_ACCEPTANCE.md | docs/etf-audit/ | ETF B 遷移前驗收 | 否 (ETF B 專項) | ✅ VERIFIED |
| DATABASE_GAP_REMEDIATION_PLAN.md | docs/plans/ | 資料庫缺口修復計畫 | 否 (資料庫專項) | ✅ VERIFIED |
| DATABASE_GAP_BATCH2_3_PLAN.md | docs/plans/ | 資料庫缺口 Batch 2/3 計畫 | 否 (資料庫專項) | ✅ VERIFIED |
| DATABASE_CONTROL_CENTER_DESIGN.md | docs/plans/ | 資料庫控制中心設計 | 否 (設計文件) | ✅ VERIFIED |
| DATA_SUPPLEMENT_PLAN.md | docs/plans/ | 數據補充計畫 | 否 (數據補充) | ✅ VERIFIED |
| ARCHIVE.md | docs/ | 歸檔說明 | 否 (歸檔) | ✅ VERIFIED |
| DATABASE_CHECKLIST.md | docs/ | 資料庫檢查清單 | 否 (檢查清單) | ✅ VERIFIED |

**結論**：目前沒有單一的「六大領域舊資料遷移正式報告」。現有文件分散於不同專項，無統一遷移報告。建議在批次 A 驗收後，建立統一的遷移報告文件。

---

## 十、停止條件確認

| 條件 | 狀態 |
|------|------|
| 只提交文件盤點及文件整理 | ✅ |
| 不執行任何正式資料遷移 | ✅ |
| 不刪除、不改名、不覆蓋正式資料 | ✅ |
| 不切換正式讀寫入口 | ✅ |
| 不合併 PR | ✅ |
| 維持 Draft，等待人工審查 | ✅ |
| PR #211 繼續維持 Draft | ✅ |
| 不開始批次 B | ✅ |
| 不修改 daily-update.yml | ✅ |

---

## 十一、交付檔案清單

| 檔案 | 用途 | 狀態 |
|------|------|------|
| docs/plans/V2_2_RETIREMENT_INVENTORY.md | 六大領域舊資料退役總清單 | ✅ 已建立 |
| docs/plans/V2_2_BATCH_PLAN.md | 批次實施方案 (PR #211) | ✅ 已建立 (PR #211) |
| docs/plans/DOMAIN_SEPARATION_V2_PLAN.md | 六大領域獨立化總計畫 (PR #210) | ✅ 已建立 (PR #210) |

等待人工審核。◕‿◕

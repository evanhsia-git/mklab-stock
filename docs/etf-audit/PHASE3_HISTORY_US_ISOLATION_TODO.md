# ETF Phase 3 執行待辦｜TW 歷史月檔與 US ETF 獨立化

狀態：規劃 PR／尚未開始實作  
基準：Phase 2 合併並完成至少 5 個台股交易日觀察後  
風險：高；若範圍或驗收負擔過大，必須拆成 Phase 3A（TW 歷史）與 Phase 3B（US 隔離）兩個獨立 PR。

## 啟動前置條件
- [ ] Phase 1、Phase 2 均已合併且完成各自觀察期。
- [ ] TW 動態狀態與 holdings 欄位/母體穩定，QA 與正式更新流程無回歸。
- [ ] 重新盤點當時 main 的歷史資料、US ETF 母體、讀寫端及 Actions；不得直接沿用過時清冊。
- [ ] 提出獨立的回填範圍、資料量估算、dry-run 與回復方案。

## A. TW 歷史行情/NAV 月檔
### 歷史 ETF 代碼證據
- [ ] 建立含歷史/下市標的的 ETF 代碼登錄表，逐筆保存官方/可信來源與證據日期。
- [ ] 交叉比對現行 ETF metadata、官方清單、NAV history、holdings、期貨 ETF 清單及上市/下市證據。
- [ ] 不得只靠 `00` 前綴判定 ETF；不得只依目前母體漏掉歷史/下市標的。
- [ ] 對無法判定的歷史列標記待查，不可靜默丟棄或錯誤分類。

### 月檔結構與資料語義
- [ ] 建立 `data/tw-etf-history-YYYY/` 年度目錄及月 JSON。
- [ ] `prices[]` 唯一鍵為 `(date, symbol)`；`navs[]` 唯一鍵為 `(record_date, symbol)`。
- [ ] 行情 OHLCV close 與 NAV 來源市場 close 分欄保存，例如 `prices[].close`、`navs[].market_close`。
- [ ] 保留 NAV 真實公告/記錄日期、來源、來源優先級與修正 provenance。
- [ ] NAV 日期落後行情日期時，兩組資料仍獨立鍵控，不得把 NAV 日期改成行情日期。
- [ ] `data/history/YYYYMMDD.json` 全市場日快照維持原用途，不可被 ETF 月檔取代。

### 合併器與安全測試
- [ ] 使用既有資料處理架構，建立純函式 schema/merge/validate；避免新增重複框架。
- [ ] 測試 idempotent upsert、同鍵去重、舊 NAV 日期保留、單一來源更新不破壞另一集合。
- [ ] 測試來源缺檔/失敗、異常輸入 fail-closed、原子寫入失敗保留舊檔。
- [ ] 測試歷史修正追蹤、來源優先級、兩個更新 job 併發與先後推送。
- [ ] 先做指定月份 dry-run，產出逐列、逐代碼、欄位與日期差異報告。
- [ ] 未通過歷史代碼證據、dry-run、併發及回復測試前，不得接入正式 workflow。

## B. US ETF 獨立化
- [ ] 以當時 `data/us/us-etfs.json` 實際資料重新核對母體、欄位、幣別、交易所及來源。
- [ ] 規劃 `data/us/us-etf-meta.json`、`data/us/us-etf-data-status.json` 專屬 schema/validator。
- [ ] 盤點 US ETF 採集器、歷史資料、前端、QA、Actions 及所有讀寫者。
- [ ] 將 `etf-source-urls.json` 中 VOO/VTI/VUG/VTV/BND 設定移轉前，先逐一核實消費者與測試。
- [ ] TW/US 資料母體、來源、輸出路徑、更新流程及 QA 必須隔離。
- [ ] 共用程式必須明確傳入 market，並有 TW/US 不交叉寫入的隔離測試。
- [ ] 先雙寫/compare，再分批切換 US 讀取端；保留舊路徑與回復方式。

## 明確排除
- 不取代全市場 `data/history/YYYYMMDD.json`。
- 不把 TW 與 US ETF 寫入同一管理資料文件。
- 不在證據不足時猜測歷史 ETF 代碼。
- 不在同一 PR 順手刪除舊檔、停止舊 writer 或清理 Actions。
- 舊檔退場仍需獨立 PR 與明確批准。

## 驗收條件
- [ ] 歷史代碼全集有可追溯證據，未知列有明確處置。
- [ ] 歷史月檔逐列比對完成，日期、唯一鍵、來源與 close 語義正確。
- [ ] dry-run、idempotency、來源失敗、原子寫入、修正追蹤及併發測試通過。
- [ ] US ETF 母體與來源逐項核對；TW/US 隔離測試通過。
- [ ] 所有受影響 consumer、QA、Actions 與前端相容。
- [ ] QA Gate、GitHub Pages、相關測試全綠。
- [ ] 提供完整差異報告、回復方案及風險評估。
- [ ] 使用者另行明確批准後才合併。
- [ ] 合併後觀察 5–10 個台股交易日；有來源異常或資料回歸則延長。

## 舊檔退場獨立閘門
任何舊檔均不得因 Phase 3 完成而自動刪除。需逐檔證明正式 reader/writer 已遷移或明確保留為原始/歷史來源、Actions 不再重建、資料逐筆比對通過、至少 14 個排程週期無回歸，並另開 PR 取得使用者明確批准。

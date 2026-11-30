# MKLAB-STOCK JSON-ONLY ARCHITECTURE (Phase 2, 2026-11-29)

## 1. 方案目標
正式資料分類採用 A 方案（市場＋年度），每個市場每個年度原則上使用一個 JSON 檔案。  
核心分類（10 類）：
1. master：股票及 ETF 基本資料
2. prices：每日 OHLCV
3. fundamentals：季度及年度財務資料
4. valuations：每日 PE、PB、殖利率及估值資料
5. etf：ETF 持股、費率、配息及歷史持股
6. indicators：技術指標
7. events：市場及公司事件
8. metadata：資料來源、更新狀態及品質資訊
9. raw：官方原始資料存證
10. digest：每日摘要

## 2. JSON Schema (Draft 2020-12)
6 份檔案（data/schema/）：
- manifest.schema.json：Manifest 結構定義（records、size_bytes、sha256、status）
- price.schema.json：行情欄位固定順序（date,open,high,low,close,volume[,adj_close]）
- master.schema.json：股票/ETF 基本資料主檔（sym, name, market, listing_date...）
- fundamental.schema.json：財務資料（period_type, fundamentals, unit, source）
- valuation.schema.json：每日估值（pe_ratio, pb_ratio, dividend_yield）
- etf.schema.json：ETF 持股/費率/配息（n, items, fees, distributions）

## 3. Manifest (data/manifest.json)
- 結構：manifest_version、schema_version、updated_at、markets（data/.../.json）
- 規則：
  1. 由程式自動產生（不手動填寫筆數）
  2. 不索引不存在的檔案
  3. 支援未來年度
  4. 不預先建立不存在的歷史資料
  5. 未通過 QA 的正式資料不得登錄

## 4. 容量測試原型 (tmp/capacity_test_results.json)
- 1,300 檔台股 + 650 檔美股 × 2 年行情
- 測量 10 項指標（初次產生耗時、每日新增耗時、JSON 大小、Git diff、Git blob、Git pack、JSON 解析、單檔記憶體、單股查詢、跨年度查詢）
- 結果：init_time 0.05s，daily_append 0.025s，單檔記憶體 0.75MB，查詢 3.39s (1000 次)

## 5. 完成條件
- Schema 全部可驗證
- Manifest 自動產生並驗證
- 容量測試有實際數據
- Git 更新成本有實際數據
- 原始正式資料未被修改
- 現有前端未受影響
- Critical = 0

## 6. 未來步驟 (Phase 3)
- 正式資料遷移（雙軌並存）
- Manifest 填充正式資料
- 完整驗收 (Phase 8)

## 7. Phase 2.1 補強結果（2026-11-29，全部實測）

### 7.1 Validator（skills/data/schema_validator.py）
- 未支援關鍵字（oneOf/anyOf/allOf/if-then-else/uniqueItems/multipleOf 等 17 個）→ **fail-loud** 拋 `SchemaUnsupportedKeywordError`，不再靜默回成功
- 新增 maxLength 支援；uniqueItems 列為明確拒絕（無法在零依賴子集正確實作，拒絕優於靜默錯誤）；現行 6 份 Schema 所用關鍵字全數可執行

### 7.2 Manifest
- `build-manifest --root/--output`：支援任意測試目錄，自動 records/size/SHA-256/year，**原子寫入**
- `check-manifest --root`：路徑/SHA/size/QA 狀態/未登錄檔案五項驗證
- 負向實測：SHA 竄改、未登錄、路徑消失、status=failed → **全部偵測**；還原後通過

### 7.3 容量實測（A 方案，模擬 1,300+650 檔 × 10 年）
- 年度 JSON：台 72.5 KB／美 37.6 KB（每檔 1 交易日模擬）；解析 2.6ms；記憶體 0.65MB
- Git（獨立 repo，31 commits + gc）：pack 46 KiB；每 commit ~1.5 KiB；10 年推估 ~5.3 MB（外推值）
- 查詢（5 次平均）：單股 10 年 0.003ms；全市場指定日期 10 年 1.76ms；冷讀取 2.67ms
- 詳見 docs/JSON_DATABASE_CAPACITY_TEST.md §0；測試資料為**模擬資料**，已與真實歷史資料明確區分

### 7.4 對正式環境零影響聲明
- 正式資料（data/ 根下既有檔案）零變更；前端讀取零變更；GitHub Actions 零變更
- 測試資料置於 data/tmp/ 與 /tmp/p21_git_test（獨立 git repo），驗收後清除，不入 commit
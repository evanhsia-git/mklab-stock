# ETF TW/US 管理整合｜執行基準與遷移驗收

基準分支：`main`
基準 commit：`82fbc747db792e6ec49c00c4e8d5bd9e085fb2ed`
執行分支：`feat/etf-tw-us-management-unification`
狀態：Draft／執行中；本文件是單一持續更新的專案紀錄，不代表遷移已完成。

## 目標與硬性邊界

1. 降低台股 ETF 管理檔案數量，將靜態管理資料集中到 TW 管理文件。
2. TW ETF 與 US ETF 的管理資料、資料來源、更新工作及 QA 邊界完全分離。
3. 保留可共用的程式、Schema 驗證器及通用 QA 邏輯；不得共用 TW/US 市場資料文件。
4. 不丟失 NAV、持股、歷史價格、費率來源與查證 provenance。
5. 先遷移、雙讀/比對、切換、觀察；舊檔只有在正式流程不再讀寫且 QA/Actions 證明不會重建後才可淘汰。
6. 不直接修改 main、不 force-push、不刪除既有分支；所有實作經 Draft PR、Diff 審查、QA 與使用者明確批准後才可合併。

## main 現況基線（唯讀盤點）

### 台股 ETF 管理文件

- `data/tw-etf-meta.json`：373 funds。
- `data/tw-etf-data-status.json`：373 funds。
- `data/tw-etf-fees.json`：370 funds。
- 三者不是完全同一母體；在確認新增/保留標的及費率缺漏前，不可覆蓋或宣稱一致。

### 美股 ETF

- `data/us/us-etfs.json`：120 ETFs（現有行情/規模主資料）。
- `data/us/us-etf-meta.json`：尚不存在。
- `data/us/us-etf-data-status.json`：尚不存在。
- `daily-update.yml` 已有獨立 `us-etf` job；`fetch_us_data.py`、`fetch_us_kline.py`、`fetch_us_returns.py` 使用 `data/us/us-etfs.json`。
- 不可將美股 ETF 資料併入 TW 的 `tw-etf-*.json`。

### 12 個舊檔案及處置方向

| 舊檔案 | 已知用途／風險 | 暫定處置 |
|---|---|---|
| `etf-categories.json` | 分類規則 | 評估併入 TW 靜態 metadata；先盤點所有讀取者 |
| `etf-classified.json` | 373 檔分類輸出 | 併入 TW metadata 或由其衍生；切換前保留 |
| `etf-fees.csv` | MoneyDJ/參考費率與稽核 | 不作權威費率；保留稽核/歷史用途直至引用遷移完成 |
| `etf-holdings.json` | 368 檔持股快照，含歷史與多個採集器依賴 | 保留獨立資料集，不塞入大型 metadata |
| `etf-meta.json` | 373 檔核心靜態資料；採集、QA、前端多處依賴 | TW 新 metadata 完成切換後才退場 |
| `etf-nav.json` | 333 檔最新 NAV 快照；另有月歷史檔 | 可將最新狀態投影至 status；保留歷史資料，確認所有消費者後再評估退場 |
| `etf-official.json` | 283 檔官方資料 | 欄位/來源 provenance 比對後併入 TW metadata 或保留為來源快照 |
| `etf-price-history-bfill.json` | 102 個 symbols 的價格回補設定/資料 | 不當作 metadata；先釐清用途及消費者，必要時保留專用檔 |
| `etf-shares.json` | 395 檔股數/單位資料 | 評估納入動態狀態，先釐清市場範圍及欄位語義 |
| `etf-source-urls.json` | 5 筆來源 URL 與共用設定 | 逐項確認是否已被新來源登錄取代；不可只因程式碼搜尋少就刪除 |
| `etf-supplement.json` | 8 檔 TW 補充清單 | 併入 TW metadata，並保留來源/更新語義 |
| `etf-yield.json` | 308 檔殖利率動態資料 | 可投影至 TW status；先確認前端/QA/排程讀取者 |

## 已確認的高風險相依性

- `daily-update.yml` 的 TW ETF job 依序執行 NAV/yield、holdings、metadata/classification/indicators/extras，接著執行 `build_tw_etf_b.py --safe-write`；ETF QA 目前仍直接讀取 `stocks.json`、`etf-holdings.json`、`etf-meta.json`。
- `fetch_etf_meta.py` 仍以 `etf-meta.json` 作為 fallback/保留資料來源。
- `fetch_etf_nav.py`、`fetch_etf_yield.py`、`fetch_etf_holdings_active.py`、`integrate_etf_extras.py` 均有舊資料檔依賴。
- `integrate_etf_extras.py` 仍讀取 `etf-fees.csv`，不可在費率參考與舊讀取者處置前刪除 CSV。
- 現有 `build_tw_etf_b.py` 文件標示為遷移草稿，但 workflow 已執行 `--safe-write`。需先釐清實際寫入行為、輸入來源及失敗語義，再改造；不可把「已執行雙寫」誤判成讀取端已切換。
- B 方案的 schema/validator 擴充、fee SSOT 吸收與正式讀取端切換，必須依 main 實際內容重新核實；先前未合併分支的報告不能當作 main 已部署證據。

## 目標資料邊界

### TW

- `data/tw-etf-meta.json`：台股 ETF 靜態管理資料（識別、分類、官方來源、發行商、費率契約參照、配息政策及必要 provenance）。
- `data/tw-etf-fees.json`：台股 ETF 費率 SSOT；除非後續證明可無損合併且使用者批准，否則先保留獨立。
- `data/tw-etf-data-status.json`：台股 ETF 最新動態狀態（NAV、價格、殖利率、股數/規模、持股完整性、品質與 gaps 的適當投影）。
- 歷史 NAV、持股及價格時間序列仍維持適合的歷史儲存，不得把大體積時間序列塞進 metadata/status。

### US

- `data/us/us-etf-meta.json`：美股 ETF 靜態管理資料，僅美股代碼/分類/發行商/來源等。
- `data/us/us-etf-data-status.json`：美股 ETF 動態狀態及品質。
- `data/us/us-etfs.json`：現有行情/規模資料先維持相容；待消費者遷移後決定是否成為 status 的衍生輸出或保留獨立行情資料。
- 美股持股與歷史價格繼續使用 US 專屬目錄/資料集。

## 執行階段與完成條件

### Phase 0 — 唯讀盤點（已完成初步盤點，實作前仍需補齊完整讀寫清冊）
- 對 12 檔舊檔、3 檔 TW 新檔、US ETF 檔案逐一列出所有讀取者/寫入者/Actions/QA/前端。
- 檢查實際資料欄位、代碼母體、來源及更新頻率。
- 所有未知/未核實事項標為待查，不猜測。

### Phase 1 — TW 靜態 metadata 遷移
- 先處理 373/370 母體差異、費率 SSOT 與分類/官方來源欄位映射。
- 雙寫期間同源、原子寫入、schema 驗證及每日差異報告。
- 逐一切換採集器、QA、前端及稽核讀取端。
- 舊資料與新資料逐代碼/欄位比對；不允許靜默丟棄未知欄位。

### Phase 2 — TW 動態狀態遷移
- NAV/yield/shares/price/holdings/gaps 逐欄映射並標示來源與 as-of。
- 歷史序列不搬入大 JSON；保持現有歷史檔/目錄。
- 更新正式讀取端與 QA，保留相容輸出直到驗收。

### Phase 3 — US metadata/status 獨立建立
- 以現有 `data/us/us-etfs.json` 為資料來源，建立 US 專屬 schema/metadata/status。
- 確認 120 檔 ETF 母體、交易所代碼、幣別、來源及欄位語義。
- 獨立更新、QA、狀態紀錄與前端讀取；TW 流程不可寫入 US 管理檔。

### Phase 4 — 舊讀取者退場與 Actions 清理
- 每個舊檔均需證明正式讀取者=0、正式寫入者=0，或明確保留為歷史/原始來源。
- Actions 不再重建已淘汰檔案。
- 連續至少 14 個排程週期比對無差異，且無 fallback/回退觸發。
- 保留 git history；刪除前在 PR 中列出每檔證據與回復方式。

### Phase 5 — 最終 QA/部署驗收
- schema、資料母體、唯一鍵、欄位/來源/日期、費率 SSOT、歷史資料完整性全部通過。
- 既有 QA contracts 不得刪減或降級；known-errors 與主測試套件回歸。
- TW/US 更新及 QA 隔離測試通過。
- Draft PR 經審查後仍須使用者明確批准才可轉 Ready/合併。

## 每階段 PR 報告格式

- 基準 SHA、分支 HEAD、變更檔案與逐檔 Diff 摘要。
- 讀寫相依性清冊更新。
- 舊新資料筆數、代碼集合差異、欄位差異及未知欄位。
- 測試/Schema/QA Gate/Actions 結果；未執行項目明確標示。
- 風險、回復方式、是否需要使用者決策。
- 不得宣稱未實際執行的測試或部署已通過。

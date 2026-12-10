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


## Phase 0 補充：逐檔資料母體與讀取端實證（2026-12-10）

### 資料集合比對（以 main 當前檔案直接解析）

| 檔案 | 筆數 | 與 TW meta 373 檔的比對 | 判讀 |
|---|---:|---|---|
| etf-meta.json | 373 | 基準母體 | TW 主清單 |
| etf-classified.json | 373 | 373/373 完全相同 | 可合併分類結果，但分類規則來源需保留/可追溯 |
| etf-supplement.json | 8 | 8/8 均已包含在 373 | 不應再把這 8 檔重複 append；應合併來源/備註 provenance |
| etf-official.json | 283 | 252 overlap；31 不在目前 meta；121 meta 沒有 official record | 不可直接覆蓋；保留 31 筆來源快照，欄位逐項合併 |
| etf-shares.json | 395 | 365 overlap；30 不在目前 meta；8 meta 無 shares | 動態欄位候選；395 不能當作目前 ETF 母體 |
| etf-yield.json | 308 | 308 全部在 meta；65 meta 無 yield | 最新動態資料，缺值必須保留 null/unknown，不補 0 |
| etf-nav.json | 333 | 331 overlap；2 不在 meta（00423A、00425A）；42 meta 無 NAV | 最新動態資料；非母體來源，兩個額外代碼須確認保留語義 |
| tw-etf-meta.json | 373 | 與 etf-meta 代碼集合 373/373 相同 | 已有雙寫輸出，尚非讀取端 SSOT |
| tw-etf-data-status.json | 373 | 與 etf-meta 代碼集合 373/373 相同 | 已有雙寫輸出，尚非讀取端 SSOT |
| tw-etf-fees.json | 370 | 370 在 meta；3 meta 缺 fees entry | 費率 SSOT 已被 builder 載入；3 檔須保留 unknown/缺項語義 |
| etf-price-history-bfill.json | 102 | 代碼樣本為 TW 代碼（例如 00953B、00865B） | TW 價格回補專用，不應誤移至 US |
| etf-source-urls.json | 5 | VOO/VTI/VUG/VTV/BND | 美股 ETF 來源設定，應移入 US 專屬目錄/設定，不得併入 TW metadata |

### 已核實的程式讀取端（GitHub code search + 逐檔內容檢查）

- 分類：`skills/data/classify_etf.py` 讀取 `etf-meta.json`、`etf-categories.json`、`etf-supplement.json`，輸出 `etf-classified.json`；前端 `index.html`、`mklab-stock-screener.html` 讀取分類輸出。
- 基本資料：`skills/data/fetch_etf_meta.py` 產生 `etf-meta.json`；`fetch_etf_nav.py`、`fetch_etf_yield.py`、`fetch_data.py`、`database_audit.py`、`qa_gate.py`、`data_rules.py`、`sanitize_snapshot.py`、前端仍有舊檔引用。
- 持股：`etf-holdings.json` 被多個採集器、`accumulate_etf_holdings_history.py`、`verify_pcf_nav.py`、`update_state.py`、`database_audit.py`、`qa_gate.py`、`mklab_watchdog.py`、`mklab_db_quality.py`、前端讀取；不可視為可併入 metadata 後刪除。
- NAV/yield：`fetch_etf_nav.py` 寫 `etf-nav.json` 並維護 `etf-nav-history/`；`fetch_etf_yield.py` 寫 `etf-yield.json`；`mklab-core.js`、`index.html`、screener 等仍讀舊輸出。
- shares：`fetch_data.py` 讀 `etf-shares.json`，`mklab_db_quality.py` 與測試也引用。
- 官方資料：`import_official_fundamentals.py` 產生/使用 `etf-official.json`；DB quality 及測試引用。
- US 來源網址：`etf-source-urls.json` 是 VOO/VTI/VUG/VTV/BND 的來源設定；其消費者包含 `tests/test_known_errors.py` 及相關美股資料程式/文件，後續需逐一切換到 US 專屬路徑。

### 更正：B 方案已部署到哪裡

本次重新檢查 main 的實際程式後，確認：

1. `daily-update.yml` 的 TW ETF metadata job 已執行 `scripts/build_tw_etf_b.py --safe-write`。
2. `safe_publish()` 會讀舊 `etf-meta.json`、`stocks.json`、`etf-nav.json`、`etf-holdings.json`、`gaps.json` 及 `tw-etf-fees.json`，產生並安全寫入 `tw-etf-meta.json`、`tw-etf-data-status.json`。
3. builder 的 `_load_fee_ssot()` 已載入 `tw-etf-fees.json`，MoneyDJ 註記的非權威資料不會升格為權威費率。
4. 這代表 B 方案目前是「正式排程雙寫 + SSOT 輸入 + Schema/QA/compare/原子寫/寫後重驗」，不是只有未部署草稿。
5. 但 workflow 的 ETF QA 仍呼叫 `data_rules.validate_snapshot(..., etf-holdings.json, etf-meta.json)`；前端、採集器、DB audit 仍讀舊檔。故仍屬雙寫過渡期，尚未完成 read-side cutover，也未達舊檔退場條件。
6. builder 內 `identification.category` 目前仍固定為 null；`etf-classified.json` 的 373 檔分類尚未併入新 metadata。官方欄位、shares、yield 等也尚未全部遷入 status/meta。

### US 邊界更正

- `data/us/us-etfs.json` 目前 120 檔，是 US ETF 現有行情/規模主資料。
- `data/etf-source-urls.json` 5 筆來源網址實際對應 VOO/VTI/VUG/VTV/BND，屬 US，不屬 TW。
- `data/etf-price-history-bfill.json` 的代碼樣本為 TW ETF，不應移到 US。
- 因此 12 個舊檔並非全部都是 TW；必須按資料語義分流，而非按檔名一律併入 TW。



## 架構決策紀錄（2026-12-10｜討論計畫-1，使用者已確認）

本節為後續實作的正式設計基準；若與前文「暫定」描述不同，以本節決策為準。這是設計決策，不代表已完成資料遷移、讀取端切換或部署。

### 決策 A：TW ETF 主要管理單位採 5 個

台股 ETF 管理資料以以下五個主要單位分工，避免把大型時間序列或高頻更新資料塞進靜態 metadata：

1. `data/tw-etf-meta.json` — 靜態主檔：代碼識別、名稱、分類、發行商、官方來源及其他低頻變動資料與 provenance。
2. `data/tw-etf-data-status.json` — 最新動態狀態：最新行情摘要、NAV、折溢價、殖利率、股數/規模、資料日期、完整性、品質狀態及 gaps 的適當投影。
3. `data/tw-etf-fees.json` — 費率 SSOT：管理費、保管費及其他費率欄位、官方查證來源、查證日期與 unknown 狀態。不得以未查證的參考值覆蓋已驗證值。
4. `data/tw-etf-holdings.json` — 最新持股快照：因資料量、更新頻率及既有採集器/QA/前端相依性，維持獨立管理單位。
5. `data/tw-etf-history-YYYY/` — 台股 ETF 月歷史資料：每月一個檔案，整合每日行情與 NAV 時序資料。

「5 個」指五個主要管理單位/資料域；第 5 項依年份分資料夾、每月一個檔案，不是只建立單一固定檔案。現有持股月歷史 `data/etf-holdings-history/YYYY-MM.tsv` 暫時維持原格式與路徑，不為了檔案命名一致而做高風險搬遷；是否納入未來同一歷史資料域，需另行評估且不得破壞既有消費者。

### 決策 B：每日行情與 NAV 合併月檔

- 目標目錄採年份分層，例如 `data/tw-etf-history-2026/`。
- 月檔採明確年月命名，例如 `data/tw-etf-history-2026/tw-etf-history-2026-12.json`、`...-2026-11.json`。
- 每筆至少保留交易日期、ETF 代碼、當日行情欄位（依正式來源可得的 OHLCV/成交資訊）及當日 NAV/折溢價欄位（依正式來源可得）；各欄位必須保留來源、as-of/資料日期及缺值語義，不得把缺值補成 0。
- 以 `date + symbol` 作為穩定唯一鍵；同日重跑須 idempotent，不得重複 append。當月允許正常增補及明確校正；已封存月份原則上唯讀，若需歷史更正須留下可追溯紀錄。
- 每月檔案必須由 schema/validator 驗證唯一鍵、日期格式、代碼、欄位型別、行情合理性、NAV/價格日期一致性及來源完整性。
- 不可把持股明細、靜態 metadata 或費率歷史混入每日行情/NAV 月檔；維持各資料域責任清楚。
- 實作前須盤點目前 `data/history/YYYYMMDD.json`、`data/stocks.json`、`data/etf-nav.json`、`data/etf-nav-history/YYYY-MM.csv` 的所有讀寫者與前端依賴，先新增月檔並做逐日/逐代碼比對，再切換讀取端。舊日快照不得在本階段刪除。
- 既有 `data/etf-nav-history/YYYY-MM.csv` 在新月檔經過完整比對、讀取端切換與觀察前繼續保留；不得因新格式建立就直接停寫或刪除。

### TW/US 隔離規則補充

- 上述五個單位只定義 TW 管理邊界。US ETF 必須使用獨立的 `data/us/` 管理檔與歷史目錄、獨立更新工作及 QA；不得共用 TW 的資料檔、代碼母體或市場欄位語義。
- 共用程式、Schema 驗證器及通用 QA 可抽象共用，但必須以明確市場參數/Schema 分流，且測試需證明 TW job 不會寫 US 檔、US job 不會寫 TW 檔。
- `etf-source-urls.json` 已知包含 US ETF 來源網址，應依實際讀取者遷移至 US 專屬管理區，不得併入 TW 五個單位。

### 本次批准範圍與禁止事項

- 本次只確認並更新設計計畫；後續實作仍在 PR #81 的獨立分支進行。
- 不合併 main、不部署正式環境、不刪除/改名舊檔、不停用舊寫入流程。
- 每一階段仍須提供 Diff、資料集合/欄位比對、讀寫者切換證據、QA/Actions 結果及回復方案；只有在讀寫端全數切換、至少 14 個排程週期觀察無回歸且使用者另行批准後，才可提出舊檔退場。


## Phase 0 補充：TW 每日行情＋NAV 月檔整合相依性盤點（2026-12-10）

本節依 main 實際程式、Schema 文件、Actions workflow 及程式搜尋結果核實。這是設計盤點，未改動任何正式資料檔或排程。

### 1. 目前行情與 NAV 的實際來源

- TW 每日行情由 `skills/data/fetch_data.py daily` 抓取 TWSE/TPEX 全市場資料。台股個股與 ETF 共用同一批行情來源請求；不可為了拆出 ETF 月檔而另發一份重複的全市場行情請求。
- `data/stocks.json` 是最新全市場快照；`data/history/YYYYMMDD.json` 是每日全市場歷史快照，並非 ETF 專用。
- 歷史快照的 ETF 行情列目前與個股列放在同一個 `stocks[]` 陣列，欄位包括 `stock_id`、`stock_name`、`close`、`open`、`high`、`low`、`volume`，另有 `pe_ratio`、`pb_ratio`、`dividend_yield`、`industry`。歷史列只由 `price_asof == trade_date` 的有效當日行情生成。
- `skills/data/fetch_etf_nav.py` 使用獨立的 TWSE MIS `all_etf.txt` 請求；最新資料寫入 `data/etf-nav.json`，歷史資料寫入 `data/etf-nav-history/YYYY-MM.csv`。
- NAV 月 CSV 欄位為 `record_date, etf_code, nav, close, premium_discount_pct, prev_nav, source`，唯一鍵為 `(record_date, etf_code)`；MoneyDJ fallback 保留實際公告日期及來源，不得偽裝成 MIS 或當日 NAV。
- NAV 的 `close` 是 NAV 來源紀錄內的市價欄位，與全市場快照的 OHLCV close 來源/日期語義不同；兩者不得互相覆蓋或只留其中一個。

### 2. 已核實的歷史資料消費者

| 消費者 | 目前讀取內容 | 遷移要求 |
|---|---|---|
| `skills/data/compute_indicators.py` | 讀取 `data/history/*.json` 全市場 OHLC，計算均線/RSI/MACD/KD，寫回 stocks | 必須保留全市場日快照介面；ETF 月檔不能取代全市場來源 |
| `skills/data/build_kline.py` | 透過 `compute_indicators.load_series(limit=None)` 讀全量 history，建立/合併個別標的 K 線；保留更長回補歷史 | ETF K 線仍須可由原始全市場歷史建置，月檔不能造成歷史截短 |
| `skills/data/compute_industry.py` | 使用 stocks 最新行情及 history 歷史收盤計算產業區間表現 | 原始全市場 history 不可停止產生 |
| `skills/data/detect_corporate_actions.py` | 以 history 檔名作為交易日曆 | 不得改變原始交易日檔案集合及日期語義 |
| `scripts/database_audit.py` | 掃描每日 history 檔，核對交易日覆蓋、標的完整率及缺口 | 保留原始來源，新增月檔另設 ETF 專屬完整性檢查 |
| `tests/test_known_errors.py` | 比對 stocks 最新價格與 history 最新交易日，並檢查歷史異常 | 原有全市場一致性測試不可移除或弱化 |
| `assets/js/data-client.js` → `historyOn(date)` | 讀取 `data/history/YYYYMMDD.json` 全市場快照；`mklab-stock-backtest.html` 呼叫 | 保持舊 API/路徑相容，回測不可改成只下載 ETF 月檔 |
| `mklab-stock-screener.html` | 技術篩選說明及相關技術數值依 history 計算 | 不可因 ETF 歷史搬移而破壞全市場技術面資料 |

### 3. 新月檔的安全資料模型

新月檔只作 ETF 專用的歷史查詢/管理副本，不取代 `data/history/YYYYMMDD.json` 的全市場原始快照。建議一個月檔內分開保存兩組具各自日期語義的資料：

- `prices[]`：從原始每日全市場快照篩出 ETF 行情，至少保留 `date`、`symbol`、`open`、`high`、`low`、`close`、`volume`，並保留可追溯的行情來源/資料日期。
- `navs[]`：從 NAV 月 CSV 匯入，保留 `record_date`、`symbol`、`nav`、NAV 來源中的 `close`、`premium_discount_pct`、`prev_nav`、`source`。
- `prices` 唯一鍵為 `(date, symbol)`；`navs` 唯一鍵為 `(record_date, symbol)`。兩組資料各自排序、各自去重。
- 不強制將 NAV 硬配到同日行情列：MoneyDJ 或海外成分 ETF 的 NAV 可能延遲公告；若將 NAV 附掛在行情日，必須另保留真實 `record_date`，不能把公告日改成行情日。
- 同一 symbol/date 的行情 close 與 NAV 來源 close 均保留，分別命名，不互相覆蓋。缺值維持 null/缺欄語義，不補 0。
- 月檔按年份分層，例如 `data/tw-etf-history-2026/tw-etf-history-2026-12.json`。重跑以各自唯一鍵 upsert，避免重複列；來源更新/修正須可追溯。
- 月檔只包含 ETF 專用行情與 NAV；不放個股、持股明細、metadata 或費率。

### 4. 排程與併發風險

- TW 全市場行情與 ETF NAV 目前由不同 job/不同來源更新：前者在台股日行情工作，後者在 `tw-etf` 工作。
- 合併月檔需要同時取得兩邊最新資料；不可假設兩個 job 每次都同時執行，也不可在其中一邊失敗時以空資料覆蓋另一邊已有的月資料。
- 後續實作需採「讀取現有月檔＋讀取來源資料＋依兩組唯一鍵增量 upsert＋原子寫入」；行情/NAV 任一來源不存在或讀取失敗時，保留既有對應資料並將該次更新標記為 partial/error，不得清空月檔。
- 需確認兩個 job 的 push concurrency、更新順序與推送白名單，決定是否由兩個 job 各自安全重建受影響月份，或由單一後置 job 統一建置。未完成併發測試前，不加入正式 workflow。
- 現有 `data/etf-nav-history/YYYY-MM.csv` 及 `data/history/YYYYMMDD.json` 全數保留；新月檔完成歷史回填、逐列比對、消費者驗收及至少 14 個排程週期觀察前，不停寫、不刪除、不改名。

### 5. 本次盤點結論與下一步

1. 不拆分 TWSE/TPEX 全市場行情請求；新月檔是從既有全市場日快照抽取 ETF 行情的專用投影。
2. NAV 使用獨立 MIS/MoneyDJ 資料來源；新月檔保留 NAV 自己的 `record_date`、`source`，並與市場行情 close 分欄保存。
3. `data/history/` 維持全市場原始快照及既有交易日曆功能，不納入本次退場範圍。
4. 下一個可實作的低風險步驟：新增 ETF 月檔 schema、純資料合併/驗證邏輯及固定 fixture 測試；先不接入正式 workflow、不改現有資料輸出。待測試通過後，再評估安全接入兩個排程 job。


### 6. 尚未解決、不可自行假設的事項

- **歷史 ETF 代碼母體**：目前歷史快照列只有 `stock_id`，沒有歷史當下的 `security_type`。單靠 `00` 前綴會把未驗證證券誤當正式 ETF；單靠目前 373 檔 meta 又可能漏掉已下市/已移出目前母體、但仍有歷史行情的 ETF。實作前必須定義可追溯的 ETF 代碼全集（含歷史/下市標的）及來源，不能只用字首猜測，也不能靜默丟棄歷史列。
- **兩個 close 欄位**：全市場行情 `close` 與 NAV 歷史中的 `close` 必須分別命名/保存，例如 `prices[].close` 與 `navs[].market_close`，不得共用同一欄位。
- **NAV 日期落後**：MoneyDJ fallback 的 `record_date` 可能早於當日行情日期；兩組陣列必須獨立鍵控。不可把 NAV 複製到當日行情日期後丟掉原公告日期。
- **歷史修正策略**：既有 NAV CSV 同鍵資料目前允許新值覆蓋；新月檔需保留來源優先級、修正前後差異及更新時間，不能直接假設「最後寫入者永遠正確」。
- **workflow 併發**：台股行情與 ETF NAV 由不同 job 更新，雖有共用 push concurrency group，仍須用模擬測試驗證「一側失敗/缺檔、另一側已更新、兩個 job 先後推送」不會清空或覆蓋對方資料。

### 7. 歷史月檔實作閘門（未達成前不接入排程）

1. 明確建立含歷史/下市 ETF 的代碼來源與 fixture，證明所有歷史 ETF 行情可分類、非 ETF 不會混入。
2. 定義 `prices[]`、`navs[]` 雙集合 Schema，兩者各自驗證日期、代碼、唯一鍵、數值與來源；保留獨立 close 欄位。
3. 純函式合併器需測試：同鍵重跑不重複、較舊 NAV 日期不被改寫、來源缺檔不清空、單一來源更新不破壞另一集合、異常輸入 fail-closed、原子寫入失敗保留舊檔。
4. 先以指定月份 fixture 做 dry-run/compare，確認來源列數、代碼集合、欄位及差異全部可解釋。
5. 上述通過後才提出 workflow 接入 PR diff；正式 workflow 仍須在 PR 分支測試，不直接動 main。

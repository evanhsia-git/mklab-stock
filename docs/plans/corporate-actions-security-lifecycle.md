# 公司行為與證券生命週期統一管理計畫

> 狀態：Draft 待辦計畫（本 PR 僅記錄盤點結果與執行方案，不實作程式、不修改行情資料）
> 盤點日期：2026-12-10（初版）；**2026-12-11（本次補完：官方來源實測驗證、parity 逐筆對帳、母體重對帳）**
> 盤點基準：main `72ec0ee33720acc92fada148cc6ce1963bb28856`（含 PR #102 null 序列化、#105 Schema 契約對齊）
> 範圍：台灣上市股票、上市／上櫃 ETF；美股生命週期列為後續擴充評估。

## 1. 目的與預期結果

避免股票／ETF 發生分割、反分割、減資、停牌、復牌、下市、合併或代號變更時，造成：

- 歷史 OHLC、K 線、均線、報酬率及技術指標錯誤或重複調整。
- 正常公司行為被誤判為暴漲暴跌、資料缺漏或 stale。
- 已下市標的被當成仍應每日更新的活躍標的，或歷史資料被意外刪除。
- 公司行為登記表、行情快照、ETF 主檔與 QA／Watchdog 對同一標的保存不同狀態。
- 排程預告把「暫停當沖」誤當成「全面停止交易」。

最終目標：讓每個證券標的具有可追溯的生命週期狀態；公司行為有單一可信登記來源；採集、計算、QA、Watchdog 與前端使用一致的事件語意。未經官方證據確認的候選事件不得自動調整行情。

## 2. 唯讀盤點結果（2026-12-10 初版；2026-12-11 補完）

### 2.1 現有公司行為能力

已存在的主要檔案與功能：

- `data/corporate-actions.json`：目前公司行為登記 SSOT，登記分割、反分割、減資。
- `skills/data/corporate_actions.py`：載入事件、調整歷史 OHLC、處理現金減資退還款、偵測死值列及價格跳空。
- `skills/data/detect_corporate_actions.py`：每日掃描 K 線跳空，產生待人工確認候選；不直接將候選套用到行情。
- `skills/data/fetch_split_schedule.py`：抓取官方預告並可將事件以 `planned` 登記。
- `skills/data/sanitize_snapshot.py`：將登記事件寫入 `stocks.json` 的 `corporate_action` 欄位；符合條件的 pending 事件會標記 suspended。
- `skills/qa-gate/qa_gate.py`：已有登記來源／欄位完整性、死值列、跳空候選、官方預告等檢查。
- `skills/data/data_rules.py`、`scripts/mklab_watchdog.py`：已有停牌、新上市成熟度與資料新鮮度分類。

目前登記表共 33 筆：13 筆 split、4 筆 reverse_split、16 筆 capital_reduction；狀態為 28 done、2 pending、3 planned。候選檔目前 0 筆。這代表「分割／反分割／減資」已有部分處理能力，不應另起一套平行系統；應先補足資料一致性與生命週期缺口。

**2026-12-11 管線現況補充**：`daily-update.yml` L156-158 的實際順序已是 `fetch_split_schedule.py --register` → `sanitize_snapshot.py` → `repair_history.py` && `detect_corporate_actions.py`（登記 → 套用 → 修復 → 偵測），初版盤點所述「先 sanitize 後 register」的順序問題已由其他變更修正。registry 欄位也已擴充（official_ratio、cash_refund、evidence、source_url），品質高於初版盤點時的認知。

### 2.2 registry ↔ stocks snapshot parity（高優先；2026-12-11 逐筆重對帳）

以 main `72ec0ee33` 逐一比對 `data/corporate-actions.json` 33 筆事件與 `data/stocks.json` 內嵌 `corporate_action`（type／ratio／halt_from／resume_date／status 五欄位）：**31 筆完全一致，2 筆不一致**：

| 標的 | registry（較新） | stocks.json 內嵌（較舊） | 差異 |
|---|---|---|---|
| 0053 | split、ratio=8、halt_from=2026-12-02、resume_date=2026-12-08、**done**、TWSE 官方來源＋evidence（K 線復牌首日已驗證） | status=**pending**、halt_from=null、來源仍是較早的使用者預告 | 狀態、停止日、來源不同 |
| 2431 | capital_reduction、ratio=0.7276355244、halt_from=2026-12-03、resume_date=2026-12-14、**pending**、TWSE 官方來源 | status=**planned**、ratio/halt/resume 全 null | 比率、日期、狀態、來源均不同 |

初版盤點（12-10）時的兩筆不一致**本質相同但方向相反**：當時 registry 落後快照，如今快照落後 registry。這證明問題不在單一資料點，而在**registry 更新後缺乏強制回寫快照的機制**：registry 由人工核實或官方來源更新後，stocks.json 只會在下一次 daily-update 重新 sanitize 時被動刷新，且沒有 parity QA 在兩者不一致時攔截。

trading_status 面向的同步則較好：0053 已因復牌回到 active、2431 為 suspended 且 `suspended_reason=corporate_action`；2314 台揚 2026-11-10~11 停牌與官方 `TWTAWU` 端點完全吻合。缺口集中在 `corporate_action` 內嵌欄位與 `halt_date/halt_resume` 欄位的對帳（2431 的 `halt_date` 在 stocks.json 為 null，registry 有 2026-12-03~12-14）。

**管線順序**：初版盤點所述「先 sanitize 後 register」已由其他變更修正（見 2.1 補充）；本項剩餘工作為 **registry ↔ snapshot 欄位級 parity QA**（type／ratio／日期／status／halt_date），以及 pending→done 的狀態收斂（見 §2.6 後的 00662 案例）。

### 2.3 官方預告來源語意不等於全面停牌（高優先）

`fetch_split_schedule.py` 使用的來源是：

- TWSE TWTBAU1／TWTBAU2
- TPEx `tpex_intraday_trading_pre`

這些端點的正式意義是「暫停先賣後買當日沖銷交易標的預告」，提供的是當沖限制期間，不是證券全面停止交易／復牌的正式日期。

**2026-12-11 現況**：6108 競國在 registry 仍為 planned 的 capital_reduction（`ratio=null`、無停牌日期），source 已明確標注 TWTBAU1 當沖預告、source_note 註明「減資，暫停當沖區間 2026-12-07~12-11，尚未有官方比率，事件完成後補登才會套用還原價」——資訊層面已有區分，但**事件類型本身仍用 capital_reduction 表達**，type 系統尚未分離「當沖限制」與「全面停牌」，stocks.json 也無當沖限制欄位。初版盤點的結論維持有效：需重新命名或拆分資料語意，並檢查 QA Gate 的 upcoming 提醒文案。

處理原則：保留官方當沖預告的監控價值，但不得用當沖限制日期填入正式 `halt_from/resume_date`，也不得據此清除價格、標記 suspended 或當成已確認公司行為。需重新命名或拆分資料語意，並檢查 QA Gate 的 upcoming 提醒文案。

### 2.4 證券主檔與下市生命週期缺口

`data/stocks.json`（main `72ec0ee33`，meta.as_of=2026-12-09；#102 null 序列化需待 12-11 班次重寫後容量才落地）：

- 共 1,461 檔：1,088 檔一般股票、373 檔 ETF。
- `trading_status` 為 active 1,459 檔、suspended 2 檔（2431 聯昌公司行為停牌、009830 新上市未開盤）。
- 1,453 檔有 `listing_date`；缺漏 8 檔均為 ETF：00635U、00738U、00642U、00763U、00693U、00682U（六檔期信貨型）＋00420A、009833（主動式新檔）。
- **8 檔缺漏已於 2026-12-11 完成對帳**：`tw-etf-meta.json` 的 `identification.listing_date` 全部有對應值（00635U=2015-04-15、00738U=2018-06-01、00642U=2015-09-07、00763U=2018-12-19、00693U=2017-04-25、00682U=2017-03-14、00420A=2026-11-19、009833=2026-11-19），修復路徑確立：以既有 metadata 對寫 stocks.json，不需新來源。
- 未找到 `delist_date`、`delisting_date`、`delisted_at` 等下市日期欄位；`trading_status` 僅 active／suspended 二值，無 delisted 狀態。
- `data/kline/` 有 1,460 個標的檔，與 stocks.json 1,461 檔母體相差 1 檔（初版為相差 3 檔）：唯一差異 009830（2026-12-10 新上市、尚無行情、`listing_date` 已有值、由 `sanitize_snapshot.restore_missing_etfs` 補進母體）——屬新上市待補行情的正常狀態，非缺漏；watchdog 已有新上市成熟度豁免（NEW_LISTED_NO_PRICE）。
- `data/history/` 有 330 個日期快照檔；歷史快照對下市標的的保留政策仍待定義。

**下市標的母體移除現況（2026-12-11 實測）**：以 TWSE 官方「終止上市公司」266 筆名單對帳，最近下市標的（1589 永冠-KY 2026-11-18、2867 三商壽、6806 森崴能源、3454 晶睿）均已從 stocks.json 與 K 線母體自然移除，daily-update 依官方母體重建已能處理下市；但**下市事件本身無登記**（無 delist_date／原因／官方證據）、**歷史 K 線與快照不保留**（kline 檔案一併消失），且 266 筆中有 2 檔（2432、2301）因**代號重用**仍在現行母體 active——舊下市事件與同代號新證券的承接關係完全缺失，是 CA-04 的活案例。

目前無法從現有欄位明確區分：正常交易、當日無成交、暫停交易、公司行為停牌、長期停牌、終止上市／上櫃、合併消滅、代號變更及尚未上市。這會使「下市後停止追蹤」與「歷史資料繼續保留」缺少可稽核的規則。（009830 案例即顯示「新上市未開盤」目前被標為 suspended 且無 `suspended_reason`，語意上有待區分。）

### 2.5 偵測與價格調整限制

- 自動偵測依賴 K 線相鄰收盤價跳空門檻（目前 20%）及缺少至少 2 個交易日等條件；可降低週末／一般波動誤報，但無法保證捕捉沒有明顯跳空、缺少 K 線或事件資料不足的事件。
- 自動偵測結果是候選，不是官方確認；這項 fail-safe 必須保留。
- `corporate_actions.py` 目前以事件邊界價格是否已連續作為避免重複調整的防護之一。後續應評估明確的調整基準／版本紀錄，避免只靠價格形態推測資料是否已調整。
- 目前 registry 的主要事件類型是 split、reverse_split、capital_reduction；下市、合併、代號變更及重新上市尚未形成統一事件模型。
- 事件日期目前主要依 `halt_from/resume_date`；需清楚區分公告日、最後交易日、停止交易日、換發基準日、復牌日、生效日及資料來源日期，並支援日期精度與未確定狀態。

### 2.6 官方生命週期資料來源驗證（2026-12-11 實測）

Phase 0 初版的「官方來源待驗證」項目已完成：TWSE OpenAPI（`openapi.twse.com.tw/v1/swagger.json`，143 端點）與 TPEx OpenAPI（`www.tpex.org.tw/openapi/swagger.json`，225 端點）全量掃描，以下端點已實際抓取並確認欄位（User-Agent 規範同 SEC 慣例，免金鑰、無頻率限制壓力在既有 ≤4 req/s 紀律內）：

**TWSE（上市）**

| 生命週期事件 | 端點 | 實測欄位 | 更新頻率 | 歷史深度 | 自動化適性 |
|---|---|---|---|---|---|
| 一般停牌／復牌 | `/exchangeReport/TWTAWU` | Code/Name/TradingHaltDate/TradingHaltTime/TradingResumptionDate/TradingResumptionTime | 每日 | 目前停牌中的標的 | 高——2314 台揚 2026-11-10~11 實測與 stocks.json 完全吻合 |
| 減資等復牌參考價 | `exchangeReport/TWTAUU?response=json` | 恢復買賣日期/股票代號/停止買賣前收盤價/恢復買賣參考價/漲跌停價/除權參考價/**減資原因**/詳細資料 | 每日（復牌預告） | 預告性質，隨復牌翻動 | 高——registry 2431 來源已在用；6141 柏承 12-21 復牌在列 |
| **終止上市** | `/company/suspendListingCsvAndHtml` | DelistingDate（民國）/Company/Code | 不定期 | **266 筆完整歷史** | 高——下市生命週期的官方骨幹來源 |
| 新上市（股票 IPO） | `/company/newlisting` | Code/Company/ApplicationDate/ApprovedDate/**ListingDate**/ApprovedListingDate/UnderwritingPrice/Note 等 13 欄 | 不定期 | 797 筆 | 高——僅涵蓋股票，**不含 ETF** |
| 變更交易（全額交割/分盤） | `/exchangeReport/TWT85U` | Code/Name/PeriodicCallAuctionTrading | 每日 | 現況 | 高 |
| 當沖暫停預告/歷史 | `/exchangeReport/TWTBAU1`、`TWTBAU2` | 既有使用中 | 每日 | 有 | 已在用（語意見 2.3） |
| 減資換股計畫（重大訊息） | `/opendata/t187ap04_L` | 既有使用中 | 每日 | - | 已在用 |
| 除權除息預告 | `/exchangeReport/TWT48U_ALL` | 分割/減資預告之官方預告來源 | 每日 | - | 高 |

**TPEx（上櫃）**

| 生命週期事件 | 端點 | 實測欄位 | 歷史深度 | 自動化適性 |
|---|---|---|---|---|
| 暫停／恢復交易 | `/tpex_spendi_today`＋`/tpex_spendi_history` | DateOfSuspendedTrading/TimeOfSuspendedTrading/DateOfResumedTrading/TimeOfResumedTrading | today 即時＋**history 372 筆** | 高——與 TWTAWU 對等 |
| 變更交易/管理股票/停止交易 | `/tpex_cmode` | AlteredTrading/PeriodicTrading/ManagedStock/MatchingFrequency/**SuspensionOfTrading**/FinancialAnnouncements | 現況 | 高——單表涵蓋多種狀態 |
| 當沖暫停 | `/tpex_intraday_trading_pre`＋`/tpex_intraday_trading_his` | 既有使用中 | 有 | 已在用 |

**仍缺口的官方來源（列入 Phase 2 待辦）**：

- TPEx 終止上櫃：OpenAPI 無直接端點（swagger 掃描無 terminate/delist 端點），需另查 TPEx 官網公告頁或以母體差異偵測。
- ETF 上市日：`newlisting` 僅含股票；8 檔缺漏已可由既有 `tw-etf-meta.json` 對應值修復（見 2.4），未來新 ETF 上市日以 e添富／期交所公告為來源。
- 合併：無專用端點，依 `t187ap04_L` 重大訊息與 MOPS 公告（merge 為重大訊息類別）。
- 代號變更：無專用 API；可行偵測路徑＝官方母體 sym 消失＋新 sym 出現的成對變化，輔以 t187ap03_L 基本資料公司名比對。

**pending→done 狀態收斂案例（00662；Phase 0 調查時點＝2026-12-10，現況見註）**：registry 與 stocks.json 內嵌當時均為 `pending`（split、resume_date=2026-11-17），但標的早已復牌（trading_status=active、price_asof=2026-12-09）——watchdog 的 `resume_date_missed()` 預定復牌日逾期檢查**機制存在**（pending/planned＋resume_date 已過 → 通知），但**通知之後沒有狀態收斂的自動化**：復牌事實明確（行情已恢復多日）事件仍停留 pending。Phase 1 需補「復牌行情已恢復 N 日 → 提議轉 done（待人工或白名條件自動確認）」的收斂流程，否則 registry 會持續累積過期 pending。
> **【Phase 1 已收斂（2026-12-11，HEAD ba1068d8c）】**00662 已依 `collapse_resumed()` 四條件（ratio 量化＋復牌日已過＋快照 active＋price 非 null 且 price_asof 晚於復牌日）收斂為 **done**（registry 與 stocks.json 內嵌同步），evidence 補 K 線復牌首日 2026-11-17 OHLC（開23.0／收23.1，5:1 換算 117.8/5=23.56 吻合）。本節以上文字保留為 Phase 0 調查記錄；現況以 registry 為準。

## 3. 問題清單與優先級

| ID | 問題 | 優先級 | 狀態（2026-12-11 重評） | 待處理方向 |
|---|---|---|---|---|
| CA-01 | registry 與 stocks 快照不同步 | P0 | **部分解決**：管線順序已修正；parity 現況 31/33 一致（0053、2431 內嵌欄位仍落後 registry）；trading_status 面已同步 | 新增欄位級 parity QA（type/ratio/日期/status/halt_date）；registry 更新後強制回寫快照 |
| CA-02 | 當沖限制預告與全面停牌語意容易混淆 | P0 | **部分解決**：6108 的 source_note 已區分；type 系統仍共用 capital_reduction | 分離事件類型／日期欄位，禁止當沖日期觸發停牌邏輯 |
| CA-03 | 無正式下市／終止上市生命週期 | P1 | **部分解決**：官方來源已驗證（TWSE suspendListingCsvAndHtml 266 筆；母體移除機制實測有效）；欄位/事件模型/歷史保留未建 | 建立下市日期、原因、狀態、官方證據及歷史保留規則（Phase 2） |
| CA-04 | 代號變更、合併、重新上市缺少承接關係 | P1 | **未解決**，且發現代號重用活案例（2432、2301 同代號在現行母體 active，舊下市事件無承接） | 建立可追溯的 security identity／前後代號關係 |
| CA-05 | 新上市、停牌、無成交、下市的狀態需要明確區分 | P1 | **部分解決**：watchdog 已有新上市成熟度豁免、停牌保留最後成交日分類；009830（新上市未開盤）被標 suspended 無 suspended_reason 顯示仍有語意縫隙 | 定義統一生命週期狀態與轉換規則 |
| CA-06 | 價格調整冪等性仍部分依賴邊界價格推斷 | P1 | 未解決（維持原評估） | 加入調整基準／版本或可重建的調整流程 |
| CA-07 | 8 檔 ETF 的 stocks.json listing_date 缺漏 | P2 | **對帳完成**：8 檔對應值全部在 tw-etf-meta `identification.listing_date` 確認；stocks.json 本身尚未補 | Phase 1 順手修：以既有 metadata 對寫，不需新來源 |
| CA-08 | stocks.json 與 K 線母體差異未對帳 | P2 | **大部分解決**：3 檔差縮為 1 檔（009830 新上市待補行情，正常狀態非缺漏） | 觀察 009830 首日行情後自然閉合；保持母體差偵測 |
| CA-09 | QA／Watchdog 未驗證下市狀態與事件狀態一致性 | P1 | **部分解決**：registry 品質檢查、跳空未登記警告、resume_date_missed 逾期檢查、新上市豁免均已存在；缺 halt_date 欄位級 parity、pending→done 收斂、下市狀態規則 | 新增狀態收斂與 parity 規則（Phase 1）；下市規則歸 Phase 2 |
| CA-10 | 美股公司行為來源與生命週期尚未納入本次台股盤點 | P3 | 維持待辦 | 台股架構穩定後另行評估美股來源及事件映射 |

## 4. 建議目標資料模型

### 4.1 單一事件登記來源

優先擴充既有 `data/corporate-actions.json`，不先建立第二份平行 registry。實作前先定義 schema 與向後相容策略。每筆事件至少應能表達：

- 穩定事件識別碼、證券代號、交易市場及可取得的穩定證券識別資訊。
- 事件類型：split、reverse_split、capital_reduction、delisting、merger、symbol_change、relisting；其他事件先保留擴充能力。
- 公告日、最後交易日、全面停牌起日、換發／生效日、復牌日、終止上市日；不適用或未知必須明確為 null。
- ratio 語意（固定為新股／舊股）、cash_refund、日期精度與計算基準。
- 狀態：announced／planned／approved／pending／done／cancelled 等，需定義合法轉換，不允許只靠字串猜測。
- 官方來源 URL、來源類型、來源日期、驗證日期及人工覆核紀錄。

當沖限制應是獨立的交易限制資訊，不得與證券全面停牌事件共用欄位或狀態。

### 4.2 證券生命週期

先定義並驗證以下狀態，不直接把所有狀態塞進目前 active／suspended 二分法：

- pre_listing：尚未上市。
- active：正常上市櫃。
- suspended：全面停止交易，保留最後成交價及日期，但不得冒充現價。
- delisted：已終止上市／上櫃，不再要求每日新行情。
- merged／cancelled：因合併或其他法定原因終止原證券，保留承接關係。
- relisted：重新上市／上櫃，需保留前後生命週期及代號關係。
- needs_review：官方資料不足或來源衝突，不能猜測。

狀態應帶有生效日期與官方證據；「今天無成交」不能自動等於 suspended 或 delisted。

### 4.3 原始行情與調整行情

- 保留原始行情作為可追溯依據，不以重複覆寫原始 OHLC 的方式累積調整。
- 調整後序列應能從原始行情及已確認事件確定性重建；若既有架構暫時不能分離，先提出相容方案與回復策略。
- 每個調整事件須可追溯其事件 ID、ratio、日期、來源與調整版本。
- 同一事件重跑、重建 K 線、重新計算指標均不得二次調整。
- 分割、反分割、減資（含／不含現金退還）需各自有理論價格與股數驗證。
- 不把真實市場漲跌、除權息或其他價格變動誤認為分割。

## 5. 分階段執行計畫（未授權實作）

### Phase 0：盤點補完與規格確認（2026-12-11 補完；本 PR 記錄）

- [x] 盤點現有公司行為模組、registry、偵測器及 QA／Watchdog。（12-10 初版＋12-11 複查：管線鏈、registry 欄位演進）
- [x] 比對 33 筆 registry 與 stocks 快照，記錄 0053、2431 不一致。（12-10 初版；12-11 逐筆五欄位 parity 重對帳：31/33 一致）
- [x] 確認 TWTBAU1／TWTBAU2／TPEx 當沖限制資料的真實語意。
- [x] 盤點 stocks／ETF metadata 的標的數、listing_date 及下市欄位缺口。
- [x] 逐一核對 8 檔 ETF listing_date 缺漏與 metadata 的對應值。（12-11：`identification.listing_date` 全數確認，值見 §2.4）
- [x] 對帳 stocks.json 與 K 線母體差異。（12-11：3 檔差縮為 1 檔＝009830 新上市待補行情，正常狀態非缺漏）
- [x] 釐清 0053、2431 兩筆不同步的形成時點與正確修復來源。（12-11：問題本質＝registry 更新後缺強制回寫快照機制，方向可反轉（12-10 registry 落後、12-11 快照落後）；0053 registry 已 done＋official 來源＋K 線復牌驗證，2431 registry 已 pending＋官方來源——修復＝parity QA＋回寫，非手補單筆）
- [x] 找出 TWSE／TPEx 官方下市、停復牌、合併、代號變更資料來源及可用欄位。（12-11 實測：TWSE 8 端點＋TPEx 4 端點，見 §2.6；TPEx 終止上櫃與代號變更無專用 API，已記錄替代路徑）
- [ ] 確認歷史快照、K 線、年度價格檔對下市標的的保留政策。（已實測現況：下市標的 K 線檔一併消失、無保留；政策定義留 Phase 2）

**Phase 0 完成度：8/9（89%）**——僅剩歷史保留政策定義（屬 Phase 2 設計工作的一部分，不阻塞 Phase 1）。

### Phase 1：公司行為 SSOT 與資料一致性（第一個實作 PR；2026-12-11 修訂）

- 定義事件 schema、合法狀態轉換及欄位語意；優先相容擴充現有 registry（含 6108 的當沖語意分離：新增 `daytrade_restriction` 事件類型或獨立交易限制結構，不得與 halt_from/resume_date 共用欄位）。
- ~~修正 daily-update 順序~~（**已由其他變更解決**：L156-158 已是 register → sanitize → repair → detect；驗收時確認即可，不需重作）。
- 新增 registry ↔ stocks snapshot parity QA（**縮小範圍**：現有 qa_gate 已有 registry 品質檢查與跳空未登記警告；本項補**欄位級 parity**——type/ratio/halt_from/resume_date/status/halt_date——0053/2431 為現行違規案例）。
- ~~新增 pending／planned 事件逾期檢查~~（**已由 watchdog `resume_date_missed()` 解決**）；改為補 **pending→done 狀態收斂**：復牌行情已恢復 N 日 → 提議轉 done（00662 為 Phase 0 案例：復牌逾 3 週仍 pending；**已於 Phase 1 收斂為 done**——collapse_resumed＋qa_gate COLLAPSE Check）。
- 將當沖限制資料與全面停牌資料分離；先修正 6108 類型語意，不得把當沖限制當作停牌。
- 8 檔 ETF listing_date 以 `tw-etf-meta.json` identification 對寫補齊（小範圍、來源已驗證）。
- 明確處理日期精度、事件取消、事件延期及官方資料修正。
- 不在本階段批次改寫所有歷史價格。

**Phase 1 驗收標準**：parity QA 對 0053/2431 案例能攔截並回報差異；6108 事件在 registry 中不再以 capital_reduction 表達當沖限制；00662 類案例有收斂路徑；8 檔 listing_date 補齊且 checksum 前後可對帳。

### Phase 2：股票／ETF 下市與證券生命週期（第二個實作 PR；來源已在 Phase 0 驗證）

- 以官方來源建立上市、停牌、復牌、終止上市／上櫃、合併、代號變更與重新上市事件。**主幹來源已實測**：下市＝TWSE `suspendListingCsvAndHtml`（266 筆歷史）＋TPEx 替代路徑待查；停復牌＝`TWTAWU`（上市）＋`tpex_spendi_today/history`（上櫃，372 筆歷史）＋`TWTAUU`（減資復牌參考價）；變更交易＝`TWT85U`＋`tpex_cmode`；合併／代號變更＝重大訊息＋母體成對變化偵測（見 §2.6 完整來源地圖與缺口）。
- 建立穩定證券識別與前後代號承接關係，避免只靠 ticker 將不同證券混為一談。
- 定義下市標的從活躍行情母體移出的條件；保留最後交易日、下市原因、官方來源、歷史 K 線、歷史快照及年度價格資料。
- 下市後停止要求每日行情，不觸發一般 stale／missing-price 錯誤；但仍保留歷史查詢與稽核。
- 區分停牌、當日無成交、資料源失敗、下市及合併終止，不得互相代替。
- 先台股／台灣 ETF，完成後再評估美股生命週期來源。

### Phase 3：價格調整、QA／Watchdog 與歷史資料驗證（第三個實作 PR）

- 檢查所有既有 split／reverse_split／capital_reduction 事件的日期、比例、來源與調整結果。
- 建立可重建、可回滾、可驗證的調整基準；確保不重複調整。
- QA Gate 加入事件與生命週期一致性、事件逾期、下市母體排除、歷史資料保留、事件邊界 OHLC 及價格／股數合理性檢查。
- Watchdog 使用相同的狀態分類，不再自行建立平行定義。
- 新上市成熟度、停牌及下市狀態需共同影響覆蓋率分母，避免假警報。
- 先唯讀產生歷史稽核報告，再逐批修正；未經核對不批次覆寫正式行情。

### Phase 4：上線觀察與結案

- 各階段獨立 PR，先 QA、Diff 審查，再由使用者核准合併。
- 每個 PR 合併後觀察至少一個正常 daily-update 週期；有疑慮先停止後續階段。
- 驗證 GitHub Pages、QA Gate、Watchdog、歷史 K 線及資料覆蓋率。
- 不為了驗證而任意 force 重跑完整 daily-update；補跑需先評估資料副作用並取得確認。

## 6. 驗收標準

- 同一公司行為在 registry、stocks 快照、K 線及 QA 報告中具有一致事件識別、日期、比例與狀態。
- 當沖限制不會造成全面停牌、清空現價或延長 stale 狀態。
- 未確認候選不會自動調整行情；官方來源不足時進入 needs_review。
- 分割、反分割、減資資料重跑多次結果完全一致，原始行情可追溯。
- 下市後標的停止列入活躍行情更新要求，但歷史資料與承接關係不遺失。
- 代號變更／合併不會將不同證券歷史錯誤串接。
- 新上市、停牌、無成交、資料源故障、下市能被 QA／Watchdog 正確區分。
- 所有新增規則均有測試；既有 QA Gate、Build Check 及部署流程全綠。
- 前端與報表不把下市證券當成現行活躍標的，也不抹除歷史績效。

## 7. 風險與執行限制

- 本次補完盤點以 main `72ec0ee33` 為基準（2026-12-11 實測）；stocks 快照 meta.as_of=2026-12-09，#102 的 null 序列化要待 12-11 班次重寫後容量數字才落地。資料持續更新，Phase 1 實作 PR 開工前仍需確認當時最新 main。
- 官方下市／停復牌來源**已完成實測驗證**（§2.6），但僅確認欄位與可得性；合併／代號變更／TPEx 終止上櫃仍無專用 API，不得先以新聞、價格消失或第三方資料直接自動下市。
- 不以 20% 跳空偵測取代官方事件確認。
- 不將事件預告、受益人大會提案、當沖限制、正式通過、停牌及復牌混為同一狀態。
- 不新增第三方資料庫、付費 API、必要 token 或新的執行框架；優先使用現有官方免費來源（TWSE/TPEx OpenAPI 均免金鑰）與既有模組。
- 優先擴充既有 JSON／Schema／QA／Watchdog，不建立平行 registry 或重複管理檔。
- 本 PR 僅修改本計畫文件；不修改 `main`、正式資料、workflow、程式或部署設定。

## 8. 待辦入口

Phase 0 已於 2026-12-11 補完至 8/9。下一步＝Phase 1 實作 PR（範圍已修訂，見 §5）；不可直接跳到批次修正歷史行情。

- [x] Phase 0：官方下市／停復牌／合併來源驗證（§2.6）。
- [x] Phase 0：0053／2431 狀態不同步原因追查（§2.2）。
- [x] Phase 0：8 檔 ETF listing_date 與 K 線母體差異對帳（§2.4）。
- [ ] Phase 0 殘項：歷史快照／K 線對下市標的的保留政策（併入 Phase 2 設計）。
- [ ] Phase 1：公司行為 SSOT 與快照一致性（欄位級 parity QA、當沖語意分離、pending→done 收斂、8 檔 listing_date 補齊）。
- [ ] Phase 2：證券生命週期與下市歷史保留（官方來源已備，含 2432/2301 代號重用承接）。
- [ ] Phase 3：調整冪等性、QA／Watchdog 與歷史資料稽核。
- [ ] Phase 4：分階段上線觀察與驗收。

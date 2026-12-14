# 資料庫 60 筆缺口分類與修正計畫

> 狀態：Draft 計畫，唯讀盤點後提出；尚未執行資料回補、行情改寫或正式流程切換。
> 基準：data/gaps.json generated_at=2026-12-10T15:32:47+08:00，audit_cutoff=2026-11-27。
> 母體：60 筆登錄項目（最新註冊狀態見附錄 A：304 筆母體，2026-12-12 同步 main da58ef05f）。

## 1. 盤點結果

| 分類 | 筆數 | 登錄狀態 | 初步處置 |
|---|---:|---|---|
| ETF NAV | 42 | 41 open / 1 suspended | 逐檔比對母體、上市日、停牌狀態、既有 NAV 與官方來源；確認後才補抓 |
| ETF holdings | 5 | 4 open / 1 suspended | 核對發行商 PCF/持股來源與既有資料 |
| ETF fees | 3 | 2 open / 1 suspended | 只接受官方費率文件/頁面，沿用 tw-etf-fees.json SSOT |
| TW snapshot | 1 | candidate / pending_verification | 重新驗證既有 MI_INDEX 無成交證據，正確分類為無成交/正常缺口或來源異常 |
| TW K-line | 1 | candidate / pending_verification | 00682U 與其餘五檔 U 尾 ETF 逐交易日對照 MI_INDEX；不先重寫行情 |
| US EDGAR | 3 | candidate / open | EA、KVUE、WBD 核對 SEC 發行人識別、請求限制、既有 fundamentals；無可靠來源則保留 unknown |
| Global indices | 5 | confirmed / open | ^TWIIE、^TWIIF、^HSTECH、^HSCEI、^TPX 評估官方來源與可維護性，不新增付費 API |
| **合計** | **60** | | |

注意：ETF NAV 42 筆包含 41 筆 MISSING_DATASET_ENTRY 與 1 筆停牌豁免；ETF holdings 5 筆包含 4 筆缺漏與 1 筆停牌豁免；ETF fees 3 筆包含 2 筆缺漏與 1 筆停牌豁免。三筆停牌紀錄不可當成需補值錯誤。

## 2. 優先級與執行批次

### Batch 0 — 稽核狀態校正（低風險，先做）

1. 針對 TW snapshot 的既有官方 MI_INDEX 證據，檢查 database_audit.py 是否把已確認無成交仍輸出 candidate/pending_verification。
2. 檢查 gaps.json 的狀態生命週期：candidate、confirmed、suspended、resolved 的轉換條件及重複登錄去重鍵。
3. 對 suspended 項目保留豁免，不自動改成 open，不以推測值補齊。
4. 對已存在且符合來源/日期/格式條件的資料，重新驗證後才可標 resolved。
5. 不以「缺口歸零」作為成功標準；允許合理 unknown / suspended / no-trade。

驗收：新增/調整既有 database_audit 測試，證明官方無成交證據不會被錯標為抓取失敗，且未驗證項目不會被自動 resolved。

### Batch 1 — ETF NAV / holdings / fees（與 Batch 0 同一 PR）

1. 41 筆 NAV 缺漏先按實際資料比對：目前缺漏集中於國泰 ETF，須逐檔查明 MIS 是否未提供、官方 NAV 是否公告延遲；不得把市價當 NAV，也不得直接擴大 MoneyDJ 備援範圍。
2. 4 筆 holdings 缺漏包含近期掛牌 ETF（00419A、00422A、009834、009835）；逐檔核對官方發行商 PCF 公告週期與現有 active holdings 管線，未到公告日者保留待公告，不可造資料。
3. 2 筆 fees 缺漏（00421A、00422A）逐檔核對官方公開說明書/費率頁；寫入只走 tw-etf-fees.json SSOT，不得以參考值覆蓋已核實費率。
4. 修正 database_audit.py 費率存在性檢查改讀 tw-etf-fees.json SSOT；舊 etf-fees.csv 僅保留歷史對照用途。
5. 先 dry-run 輸出預計變更，再逐筆回補；來源失敗、空回應、日期不合理或 schema 不符時 fail-closed。
6. 保留來源 URL、資料日期、查證日期與驗證狀態；沒有官方證據的欄位保持 null/unknown。
7. 以既有 builder、validator、Schema、QA Gate 和 safe-publish 流程為主，不另建平行資料檔或新排程。

驗收：逐筆對照回補前後差異；有效舊值不被覆蓋；重跑結果具冪等性；Schema、既有 ETF QA、QA Gate 與 Pages 全綠。

### Batch 2 — TW K-line 與 US EDGAR

1. 00682U 逐日對照 MI_INDEX type=00，判定缺列是無成交或實際漏抓；未完成證據核對前不改寫 K 線。
2. EA、KVUE、WBD 檢查 SEC CIK/公司識別、現有請求 UA/節流、端點可用性及資料期間。
3. SEC 來源不可用時保留 unknown，不能用空值或其他公司資料冒充；不為此引入付費服務。

驗收：K 線差異有逐日證據；EDGAR 有可重現來源/失敗分類；不破壞既有 adj_close、歷史資料或年度檔案。

### Batch 3 — 全球指數來源改善

1. 先確認五個代號的實際指數定義、交易所及官方發布頁。
2. 優先使用 TWSE、恒生指數公司、JPX 等官方來源；若官方無免費可用端點，明確登錄 SOURCE_UNAVAILABLE 及替代方案。
3. 維持既有指數代號/資料格式相容，不改變已存在指數歷史序列的語義。
4. 不新增付費 API、第三方資料庫或多餘依賴。

驗收：來源可追溯、日期與指數定義正確、舊資料無非預期改寫。

## 3. PR 拆分與風險控制

- 本 PR 僅保存盤點與執行計畫，不修改正式 JSON、行情、採集器、Workflow、排程或部署。
- **Batch 0 + Batch 1 合併在同一個實作 PR（本 PR）**：先校正稽核，再核對 ETF 資料與安全回補。
- Batch 2、Batch 3 後續各自獨立 PR；若單批差異過大再拆小，不建立大量短命分支。
- 每批先 dry-run / 測試 / Diff 審查，再進入 QA；使用者確認後才合併。
- 不 force-push、不刪除備份分支、不直接推 main。
- 不移除舊檔或舊流程；只有完成遷移、觀察與明確驗收後才另案評估。

## 4. 全域驗收標準

- 60 筆逐筆有處置結論：resolved、open、candidate、suspended、unknown 或 source_unavailable。
- resolved 必須有實際資料與重新驗證證據，不得只改狀態字串。
- 合理無成交、停牌、尚未上市及來源不可用不得視為資料錯誤。
- 不填入推測數值、不覆蓋有效值、不破壞歷史行情。
- 稽核輸出可重複執行且結果穩定；QA Gate、必要測試與 GitHub Pages 全綠。
- PR 摘要記錄實際修復數、保留數、來源不可用數及未解決原因。

## 5. 本次唯讀盤點結論

60 筆不是 60 個需要直接補值的錯誤。最大宗是 ETF NAV 登錄（41 筆真正缺漏候選 + 1 筆停牌豁免）；第一步應先核實母體與來源，再做資料修復。優先修正稽核分類與狀態語義，可避免錯誤告警及無效重抓。


## 6. 管理中心 P0–P2 改善路線（2026-12-10 更新）

> 本節是既有 60 筆缺口治理計畫的優先級補充，不另建第二份管理中心計畫。P0 是管理中心可靠性驗收；P1 是既有 60 筆登錄項目的逐筆治理；P2 是更大範圍的待驗證候選與長期來源改善。

### 6.1 最新資料基準與數字口徑

以最新 main（da58ef05f，含 PR #104 後至 PR #120 合併的推進）唯讀檢查：

- data/gaps.json：generated_at=2026-12-12T15:21:57+08:00、audit_cutoff=2026-12-10、共 304 筆。
- 目前狀態分布：open 15 筆、pending_verification 289 筆、suspended 0 筆。
- 344 筆為 2026-12-10 舊快照，已由附錄 A 的 304 筆最新登錄取代；上述 304 筆是 gaps.json 的最新登錄母體；本文件原先列出的 60 筆是 2026-12-10 15:32 的稽核快照，不是另一批額外問題。
- 兩次快照間，database_audit.py 的 c43fb8f（2026-12-10 18:41 +08:00）刻意將 TW K-line UNTRADED 候選由彙總/少量登錄改為逐 symbol 登錄，因此 tw-kline 從 1 筆擴展為 289 筆。這是稽核登錄粒度改變，不代表新增 288 個已確認行情錯誤。
- 最新 289 筆 tw-kline 全部為 pending_verification，其中 288 筆 UNTRADED_CANDIDATE、1 筆 PARTIAL_KLINE_CANDIDATE；涵蓋 7,499 個 missing_date。每筆是候選標的紀錄，日期仍須官方證據逐日核實。
- 原 60 筆中的 tw-snapshot 1 筆在最新 gaps.json 不再出現；僅憑登錄消失不能直接宣稱已修復，須另查 audit 證據與狀態轉換。
- open 只代表登錄狀態，不等同已證實的 15 個資料錯誤；仍須按來源證據逐筆確認。
- 本文件原列 60 筆的分類是：ETF NAV 42、ETF holdings 5、ETF fees 3、TW snapshot 1、TW K-line 1、US EDGAR 3、Global indices 5。該分類作為本計畫工作包基準，執行前仍須重跑 audit 並逐項比對最新 main。

### 6.2 P0 — 管理中心可靠性與快取驗收

**目標：確保管理中心顯示的資料、分類與更新時間可信。**

1. 驗收 PR #104 已合併的 IndexedDB 一小時快取：首次讀取建立快取、一小時內重開讀取快取、到期重新讀取、手動按鈕略過快取。
2. 驗收頁面持續開啟時的自動更新計時；計時須依快取 savedAt 的剩餘 TTL 計算，不可每次重開都重新延後完整一小時。
3. 驗收更新失敗時保留舊快取，清楚顯示最後成功讀取時間與失敗狀態。
4. 逐一點選缺口分類，確認分類筆數、篩選結果與明細一致；檢查空值、來源等待、待驗證、暫不適用與已解決的呈現語義。
5. 確認頁面載入失敗或快取不可用時可回退網路讀取，不得以假資料或預設成功狀態掩蓋錯誤。

**驗收界線：** PR #104 的 CI 已通過並合併；瀏覽器 IndexedDB、手動更新及定時器仍須由實際使用者瀏覽器驗收。P0 驗收只讀，不改正式 JSON 或資料管線。若發現程式缺陷，另列最小修正，不把未驗證功能宣稱為完成。

### 6.3 P1 — 既有 60 筆治理清單

**目標：完成逐筆證據核對與處置，不以填滿資料或降低缺口數字為目標。**

| 工作包 | 基準數 | 執行要求 |
|---|---:|---|
| ETF NAV | 42 | 區分 41 筆缺漏候選與 1 筆停牌豁免；核對上市日、公告週期、官方來源與現有 NAV |
| ETF holdings | 5 | 區分 4 筆缺漏與 1 筆停牌豁免；核對發行商 PCF／持股公告週期 |
| ETF fees | 3 | 區分 2 筆缺漏與 1 筆停牌豁免；只接受官方費率證據，沿用 tw-etf-fees.json SSOT |
| TW snapshot | 1 | 依 MI_INDEX 官方證據判定無成交、正常缺列或來源異常 |
| TW K-line | 1 | 逐交易日核對官方月表；未確認真缺口前不得回補或重寫 |
| US EDGAR | 3 | 核對 EA、KVUE、WBD 的 SEC CIK、資料涵蓋及既有抓取清單 |
| Global indices | 5 | 核對正式指數定義、發布機構及免費官方資料可用性 |

執行步驟：

1. 從最新 main 重新產生缺口清單，對照本表逐項標記仍存在、已自然補齊、已不適用或需重新分類。
2. 每筆記錄至少包含 symbol/dataset、缺漏欄位或日期、證據來源、最後核查日期、判定理由及建議處置。
3. 只有官方證據與 schema 均通過時才可提出資料回補；先 dry-run，再檢查 diff、舊值保護與冪等性。
4. suspended、未上市、未公告、官方無成交及來源不可用項目須保留各自狀態，不得強制轉成 open 或 resolved。
5. 實作依工作包拆 PR；小型且同一資料契約的變更可整合，不為單一 symbol 建立短命分支。

**P1 完成條件：** 60 筆工作清單逐筆有可追溯處置結論；實際修復數以重新驗證的資料為準；未修復項目保留正確狀態。不得以「60 筆歸零」作為驗收門檻。

### 6.4 P2 — 大範圍候選驗證與長期改善

**目標：處理最新註冊母體 304 筆（見附錄 A）中尚待證據核實的項目，以及不適合與 P1 混做的來源改善。**

1. **289 筆 TW K-line 候選登錄：** 這是 c43fb8f 將 UNTRADED 逐 symbol 登錄後的結果（288 筆 UNTRADED_CANDIDATE、1 筆 PARTIAL_KLINE_CANDIDATE；共 7,499 個候選日期），不是 289 個已確認錯誤。依 close_null／snapshot_absent、標的與日期分組，先抽樣驗證分類規則，再按官方月表核實；不得直接全數重抓或自動升級狀態。
2. **K-line 候選：** 區分 close_null 與 snapshot_absent，依官方 MI_INDEX 月表逐日核實；沒有官方證據維持 candidate/unknown。
3. **SEC EDGAR：** 以既有 fetch_sec_edgar.py 為基礎檢查 CIK 映射、抓取清單與年度資料驗證，不新增平行 fundamentals SSOT 或排程。
4. **Global indices：** 先完成正式定義與官方來源矩陣；代理商品不得冒充指數本身。
5. **ETF 費率與來源證據：** 補官方 URL、生效日期及查證日期；沿用既有 tw-etf-fees.json，不恢復多份費率 SSOT。
6. **欄位完整率與資料成熟度：** 區分尚未上市、尚未公告、停牌、官方未提供、抓取失敗及真正資料缺漏，避免新標的被誤判為 stale。

**P2 驗收：** 分組規則可重現、來源可追溯、抽樣結果支持批次分類；不可靠來源允許維持 unknown／source_unavailable，不以猜測值補齊。

### 6.5 執行順序、風險與 PR 管理

1. 先完成 P0 瀏覽器驗收；如有缺陷，僅針對已證實問題提出最小修正。
2. P1 先做唯讀重新盤點與 60 筆逐項對照，再決定哪些工作包需要實作 PR。
3. P2 先做分類抽樣與來源可行性研究，不與 P1 的正式資料修復混在同一 PR。
4. 計畫文件沿用本檔，不新增重複 roadmap、平行 JSON、資料庫或排程。
5. 所有正式資料變更遵循唯讀盤點 → 官方來源驗證 → dry-run → Diff 審查 → 測試/QA → 使用者審查 → 明確授權合併。
6. 不直接推 main、不 force-push、不刪除備份分支；PR CI 全綠不代表已完成瀏覽器或資料來源的實際驗收。
7. 本計畫 PR 僅更新文件，不修改正式 JSON、行情、採集器、Workflow、排程或部署設定。

---

## 附錄：原始 60 筆缺口歷史追蹤與改善成效盤點（2026-12-12 唯讀盤點）

> **分類更正提示（2026-12-12 同步最新 main 時補記）**：本附錄為初版盤點，其中 00419A（序號 02）「FIXED_VERIFIED」及 §B「FIXED_VERIFIED 4 筆」已分別由附錄二 E1.2／E1.4 更正為 `PARTIALLY_FIXED_VERIFIED` 與「FIXED 3＋PARTIALLY 1」；本附錄其餘逐筆結論維持有效，分類最終值以附錄二為準。

### A. 盤點基準與方法

- 原始基準：`data/gaps.json` @ `bea372a9892794f34d2ed086aa4e134fcbd27c14`（generated_at 2026-12-10T15:32:47+08:00，audit_cutoff 2026-11-27，共 60 筆）。原始檔**無 `gap_id` 欄位**，逐筆以「`dataset`＋`symbol`＋欄位/日期」交叉比對，序號為原始陣列順序 01–60。
- 最新比對基準：`origin/main` HEAD `da58ef05f` 的 `data/gaps.json`（generated 2026-12-12T15:21:57+08:00，audit_cutoff 2026-12-10，共 304 筆）與各正式資料檔本體（etf-nav / etf-holdings / tw-etf-fees / kline / indices / us-edgar）。
- 判定原則：gap 登錄消失≠修復。每筆須以「正式資料存在＋日期/數值有效＋可追溯來源＋最新稽核不再登錄」或「官方證據確認不適用」為據；稽核規則/母體/登錄方式改變而資料未變者，一律列 `RULE_CHANGED_NOT_FIXED`。
- 304 筆最新登錄含 289 筆 tw-kline 候選（UNTRADED/PARTIAL，治理登錄逐檔展開）與 2 筆新 dataset（official-fundamentals、tw-trade-calendar），均非原始 60 的新增錯誤，不與 60 相加。

### B. 總體成果統計（合計 60）

| 狀態 | 筆數 | 說明 |
|---|---:|---|
| FIXED_VERIFIED | 3 | 正式資料經 PR #107 修復入庫並經最新稽核確認清除（holdings 3 筆；00419A 降級 PARTIALLY，見附錄二 E1.4） |
| PARTIALLY_FIXED_VERIFIED | 1 | 00419A 僅前十大入庫、n=null（見附錄二 E1.2） |
| NATURALLY_RESOLVED | 42 | 例行管線（TWSE MIS）12-11 起自然回補（etf-nav 42 筆） |
| RULE_CHANGED_NOT_FIXED | 1 | 稽核分母/發射條件改變而消失，資料未變（snapshot 1 筆） |
| STILL_OPEN | 10 | 仍缺漏（holdings 009830、fees 3、00682U、指數 5，共 10 筆） |
| BLOCKED_SOURCE | 0 | 無（未解決項目的官方來源均存在，屬未接線/未核實，非不可得） |
| NOT_APPLICABLE_VERIFIED | 3 | SEC 官方 25-NSE+15-12G 證明已下市（EA/KVUE/WBD） |
| **合計** | **60** | |

### C. 分類改善成效矩陣

| 分類 | FIXED | NATURALLY | RULE | STILL | BLOCKED | NOT | 小計 |
|---|---:|---:|---:|---:|---:|---:|---:|
| ETF NAV（etf-nav） | 0 | 42 | 0 | 0 | 0 | 0 | 42 |
| ETF holdings（etf-holdings） | 4 | 0 | 0 | 1 | 0 | 0 | 5 |
| ETF fees（etf-fees） | 0 | 0 | 0 | 3 | 0 | 0 | 3 |
| TW snapshot（tw-snapshot） | 0 | 0 | 1 | 0 | 0 | 0 | 1 |
| TW K-line（tw-kline） | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| US EDGAR（us-edgar） | 0 | 0 | 0 | 0 | 0 | 3 | 3 |
| Global indices（global-indices） | 0 | 0 | 0 | 5 | 0 | 0 | 5 |
| **合計** | **4** | **42** | **1** | **10** | **0** | **3** | **60** |

（欄序：FIXED / NATURALLY / RULE_CHANGED / STILL_OPEN / BLOCKED / NOT_APPLICABLE）

### D. 逐筆追蹤表

「最新登錄」= origin/main `data/gaps.json`（cutoff 2026-12-10）是否仍登錄該 (dataset, symbol)。

#### D1. ETF NAV（items 07–48，共 42 筆，全數 NATURALLY_RESOLVED）

機制：原始基準時點 `data/etf-nav.json`（bea372a，meta as_of=2026-12-10、count=333）42 檔全數缺列，屬基準時點真實缺漏（非稽核誤報）；其後例行 daily-update tw-etf 管線（TWSE MIS `all_etf.txt`）於 commit `591710b6d`（2026-12-11 台股 ETF 更新）一次回補全體，最新 snapshot count=375、42 檔皆 record_date=2026-12-11、source=TWSE_MIS、nav 為正數非 null。`fetch_etf_nav.py` 區間內無變更，PR #100 亦未修 NAV 資料，故非程式修復、非規則消隱。統一殘餘：歷史檔 `data/etf-nav-history/2026-12.csv` 每檔缺 2026-12-07 一列（41 檔；另 1 檔缺 12-01），009830 僅 12-11 一列（12-10 新上市），屬歷史列層小缺口，不影響 snapshot 已回補之判定。

| # | symbol | 原始狀態 | 最新登錄 | 最新 NAV（origin/main） | 判定 |
|---:|---|---|---|---|---|
| 07 | 00400A | open | 無 | nav=10.39, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 08 | 00636 | open | 無 | nav=25.11, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 09 | 00636K | open | 無 | nav=7.59, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 10 | 00655L | open | 無 | nav=26.69, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 11 | 00656R | open | 無 | nav=6.69, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 12 | 00663L | open | 無 | nav=59.82, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 13 | 00664R | open | 無 | nav=1.94, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 14 | 00668 | open | 無 | nav=59.42, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 15 | 00668K | open | 無 | nav=17.95, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 16 | 00669R | open | 無 | nav=5.76, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 17 | 00687B | open | 無 | nav=28.0971, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 18 | 00687C | open | 無 | nav=9.1563, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 19 | 00688L | open | 無 | nav=6.3937, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 20 | 00689R | open | 無 | nav=23.2029, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 21 | 00701 | open | 無 | nav=38.47, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 22 | 00702 | open | 無 | nav=25.55, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 23 | 00725B | open | 無 | nav=34.4825, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 24 | 00726B | open | 無 | nav=32.3202, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 25 | 00727B | open | 無 | nav=39.5576, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 26 | 00735 | open | 無 | nav=78.55, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 27 | 00736 | open | 無 | nav=29.12, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 28 | 00737 | open | 無 | nav=36.68, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 29 | 00761B | open | 無 | nav=33.992, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 30 | 00770 | open | 無 | nav=54.87, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 31 | 00780B | open | 無 | nav=37.2903, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 32 | 00781B | open | 無 | nav=27.5793, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 33 | 00782B | open | 無 | nav=30.1827, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 34 | 00799B | open | 無 | nav=29.4988, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 35 | 00830 | open | 無 | nav=64.41, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 36 | 00852L | open | 無 | nav=29.55, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 37 | 00865B | open | 無 | nav=51.2344, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 38 | 00875 | open | 無 | nav=67.33, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 39 | 00878 | open | 無 | nav=27.37, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 40 | 00881 | open | 無 | nav=37.63, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 41 | 00893 | open | 無 | nav=35.83, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 42 | 00898 | open | 無 | nav=10.66, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 43 | 00909 | open | 無 | nav=28.55, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 44 | 00916 | open | 無 | nav=26.83, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 45 | 00922 | open | 無 | nav=31.29, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 46 | 00933B | open | 無 | nav=15.9055, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 47 | 009830 | suspended | 無 | nav=9.52, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |
| 48 | 00990B | open | 無 | nav=9.836, date=2026-12-11, src=TWSE_MIS | NATURALLY_RESOLVED |

#### D2. ETF holdings（items 02–06，共 5 筆）

| # | symbol | 缺漏欄位/日期 | 原始狀態 | 最新登錄 | 判定 | 證據（正式資料） | PR/commit | 說明/殘餘 |
|---:|---|---|---|---|---|---|---|---|
| 02 | 00419A | etf-holdings | open | 無 | PARTIALLY_FIXED_VERIFIED（附錄二 E1.2 更正） | data/etf-holdings.json：asof=2026-12-11、n=null、10 筆、src=MONEYDJ_TOP10（僅前十大，完整總數未知故 n 保留 null）；最新 gaps 已清除 | PR #107（merge 179a388a7；1ec9653b0） | 正式條目已入庫；殘餘：非完整持股，完整清單待發行人官方揭露；tw-etf-data-status.json 已同步（2026-12-12 重新生成驗證：holdings gaps=[]） |
| 03 | 00422A | etf-holdings | open | 無 | FIXED_VERIFIED | data/etf-holdings.json：asof=2026-12-10、222 筆、src=JPMORGAN（摩根官方）；最新 gaps 已清除 | PR #107（179a388a7；1ec9653b0） | 官方完整持股入庫；同檔 fees 另計（仍 STILL_OPEN）；data-status 登錄同步落後 |
| 04 | 009830 | etf-holdings | suspended | 有（open） | STILL_OPEN | data/etf-holdings.json 無此鍵；最新 gaps 仍 open。已於 2026-12-10 上市（active），原 suspended 前提失效 | 無（PR #107 明示維持缺漏，不新增空殼） | 待中信投信官方持股揭露寫入後重驗；禁止空殼/推測值 |
| 05 | 009834 | etf-holdings | open | 無 | FIXED_VERIFIED | data/etf-holdings.json：asof=2026-12-10、62 筆、src=BLACKROCK（CSV 76 行含 14 行 FX/現金排除）；最新 gaps 已清除 | PR #107（179a388a7；1ec9653b0） | 官方持股入庫；FX/現金排除屬官方口徑，非缺漏 |
| 06 | 009835 | etf-holdings | open | 無 | FIXED_VERIFIED | data/etf-holdings.json：asof=2026-12-10、100 筆、src=BLACKROCK（CSV 134 行含 34 行 FX/現金排除）；最新 gaps 已清除 | PR #107（179a388a7；1ec9653b0） | 官方持股入庫；FX/現金排除屬官方口徑，非缺漏 |

#### D3. ETF fees（items 49–51，共 3 筆）

| # | symbol | 缺漏欄位/日期 | 原始狀態 | 最新登錄 | 判定 | 證據（正式資料） | PR/commit | 說明/殘餘 |
|---:|---|---|---|---|---|---|---|---|
| 49 | 00421A | etf-fees | open | 有（open） | STILL_OPEN | data/tw-etf-fees.json（唯一權威，updated_at=2026-12-05、370 檔）無此鍵；最新 gaps 仍 open | 無（SSOT 遷移 fb04675b2 早於 2026-12-09 上市） | 待摩根官方費率＋official URL＋official_verified 寫入後重驗 |
| 50 | 00422A | etf-fees | open | 有（open） | STILL_OPEN | data/tw-etf-fees.json 無此鍵；最新 gaps 仍 open（holdings 已修不抵銷 fees） | 無（PR #107 僅修 holdings） | 待摩根官方費率正式寫入並查證後重驗 |
| 51 | 009830 | etf-fees | suspended | 有（open） | STILL_OPEN | data/tw-etf-fees.json 無此鍵；已上市 active，原 suspended 失效，最新稽核列 open | 無 | 待中信官方費率寫入（含 official_verified/查證日）後重驗 |

#### D4. TW snapshot 與 TW K-line（items 01、52）

| # | symbol | 缺漏欄位/日期 | 原始狀態 | 最新登錄 | 判定 | 證據（正式資料） | PR/commit | 說明/殘餘 |
|---:|---|---|---|---|---|---|---|---|
| 01 | （全體） | snapshot_symbols 2026-12-09 | pending_verification | 無 | RULE_CHANGED_NOT_FIXED | 資料未變：data/history/20261209.json blob 於 bea 與 35a32e82 相同（2165ddb15f7f）；coverage breakdown {stock:1,etf:0,unknown:4,total:5}→{0,0,4,4}。stock 1 檔=2431 聯昌（suspended，halt 2026-12-03、resume 2026-12-14）；unknown 4 檔=00793B、00847B、2867、6806 仍缺列且不再登錄 | PR #100（09416eb8c＋89978953f，merge 2f80a452a）：suspended 排除限最新快照日＋發射條件沿用 stock/etf>0 | 純規則變更而消失，非修復、非被取代。待決策：unknown>0 是否恢復登錄；2431 於 12-14 復牌後重新驗證是否回快照 |
| 52 | 00682U | kline | pending_verification | 有（pending_verification,pending_verification） | STILL_OPEN | data/kline/00682U.json：243→245 根 vs 其餘五檔 U 尾 330→332 根；87 缺日（2025-08-11~2026-12-09；close_null 72＋snapshot_absent 15，內部快照分級全數無成交候選、無一落入 HEAD/MIDDLE/TAIL） | PR #32（411352efe，六檔 U 尾官方歷史寫入 241 根基線）；PR #100（efbcc4b4f 證據分級、c43fb8f 候選登錄） | 未修復亦未定性：待官方 MI_INDEX type=00 月表逐日核實（Batch 2A）；全數無成交→關閉不適用，任一日有成交→真缺回補 |

#### D5. US EDGAR（items 53–55）與 Global indices（items 56–60）

| # | symbol | 缺漏欄位/日期 | 原始狀態 | 最新登錄 | 判定 | 證據（正式資料） | PR/commit | 說明/殘餘 |
|---:|---|---|---|---|---|---|---|---|
| 53 | EA | edgar_scores | open | 有（open） | NOT_APPLICABLE_VERIFIED | SEC CIK 0000712515：Form 25-NSE 2026-08-04（Acc. 0001354457-26-000757）、15-12G 2026-08-14；submissions tickers=[]（2026-12-12 獨立複驗）；company_tickers 無映射；us-edgar.json 無鍵 | 無修復 commit；官方下市 filing 為結案依據 | fail-closed 正確；建議 universe 層註記 delisted 並結案 gap 標記，避免每日重複 open |
| 54 | KVUE | edgar_scores | open | 有（open） | NOT_APPLICABLE_VERIFIED | SEC CIK 0001944048：Form 25-NSE 2026-11-02（Acc. 0000876661-26-000879，NYSE 申報）、15-12G 2026-11-12；company_tickers 無映射；us-edgar.json 無鍵 | 無修復 commit；25-NSE/15-12G 為結案依據 | 併購下市，非漏抓；結案註記 filing 日期即可，不得回補或以母公司數據冒充 |
| 55 | WBD | edgar_scores | open | 有（open） | NOT_APPLICABLE_VERIFIED | SEC CIK 0001437107：Form 25-NSE 2026-10-06、15-12G 2026-10-16（另有 15-15D）；submissions tickers=[]；company_tickers 無映射；us-edgar.json 無鍵 | 無修復 commit；25-NSE/15-12G 為結案依據 | 已下市終止申報；結案註記即可；若代號 WBD 未來重用須以新 CIK 重建 universe |
| 56 | ^TWIIE | close | open | 有（open） | STILL_OPEN | data/indices.json close 全 null；曾以 TWSE BFIAMU 一次性回補（3523494c3，close=1685421.0）惟翌日被 yfinance 空值覆寫失效；最新 gaps 仍 open | 3523494c3（一次性資料回補，非管線接線） | 來源可用（BFIAMU 官方電子類指數）；待 run_indices() 串接 BFIAMU 為主來源/備援，不得以 ETF 代理冒充 |
| 57 | ^TWIIF | close | open | 有（open） | STILL_OPEN | data/indices.json close 全 null；3523494c3 曾回補 close=267197.0（BFIAMU 金融類指數）後被覆寫失效；最新 gaps 仍 open | 3523494c3（一次性資料回補） | 同 ^TWIIE：待 BFIAMU 常態接線；不得以金融 ETF 替代指數值 |
| 58 | ^HSTECH | close | open | 有（open） | STILL_OPEN | data/indices.json close 全 null；管線僅 yfinance，Yahoo 未提供；最新 gaps 仍 open | 無 | 待串接恒生指數公司官網收盤（來源標記＋限流/條款確認）；不得以 3067.HK 等 ETF 冒充 |
| 59 | ^HSCEI | close | open | 有（open） | STILL_OPEN | data/indices.json close 全 null；管線僅 yfinance 無值；最新 gaps 仍 open | 無 | 與 ^HSTECH 同批串接恒生官網備援來源；不得以國企 ETF 冒充 |
| 60 | ^TPX | close | open | 有（open） | STILL_OPEN | data/indices.json close 全 null；管線僅 yfinance 無值；最新 gaps 仍 open | 無 | 待串接 JPX 官網 TOPIX 收盤（東京時區 as_of 對齊）；不得以 1348.T 等 ETF 冒充 |

### E. 已完成 PR（#32～#100）的實際貢獻

| PR | 性質 | 對原始 60 的直接關閉 | 實際貢獻說明 |
|---|---|---:|---|
| #32（merge 4861169b4） | 資料寫入＋工具 | 0 | 六檔 U 尾官方歷史行情寫入（411352efe，00682U 基線 241 根）＋append_prices 空值保護；00682U 的 87 日落差未關閉，僅建立基線 |
| #33（merge f2abcb052） | 資料品質修復 | 0 | holdings 日期 ISO 統一與補缺同步；原始 5 筆 holdings 為整條目缺失，非日期問題，未關閉 |
| #36（merge 43297700b） | 程式修復 | 0 | JPMorgan holdings parser 修復（使能性）；正式資料寫入發生於後續 #107 |
| #38（merge a1aee2803） | 文件/盤點 | 0 | 118 檔 ETF 官方網址稽核；原文存查，無資料變更 |
| #40（merge f100165ef） | 資料＋稽核治理 | 0 | 母體動態化、coverage/gaps 重算、費率集中管理前身（fb04675b2，2026-12-05）；原始三檔 fees 與 009830 上市日均晚於該時點，未涵蓋 |
| #48（merge 013638bbb） | 治理/監控 | 0 | watchdog 與 quality sentinel 整合；不產生缺口關閉 |
| #49（merge efce0fd8a） | 程式防護 | 0 | MI_INDEX 未定稿資料防護，降低污染風險；不關閉任何原始缺口 |
| #100（merge 2f80a452a） | 稽核規則變更 | 0（間接造成 1 筆消失） | cutoff 動態化、suspended 分母校正（09416eb8c/89978953f）使 snapshot 缺口消失（RULE_CHANGED）、286 筆 K 線候選治理登錄（c43fb8f/efbcc4b）、費率 SSOT 讀取；直接修復正式資料 0 筆（trade-calendar 擴日期屬範圍外資料） |
| #101（補記） | 稽核查證 | 3（定性） | SEC 下市查證提供 EDGAR 3 筆 N/A 證據基礎；本次已獨立複驗（EA 抽驗通過） |
| #107（補記，merge 179a388a7） | 資料修復 | 4 | holdings 四檔寫入正式資料（1ec9653b0），FIXED_VERIFIED；009830 明示維持缺漏 |
| 例行排程（補記） | 自然更新 | 42 | daily-update tw-etf（591710b6d 等）回補 NAV 全體，NATURALLY_RESOLVED |

結論：#32～#100 的工作多為程式修復、品質治理與稽核規則改善，對原始 60 而言**直接修復正式資料 0 筆**；真正的資料層關閉來自例行排程自然更新（NAV 42）與 #107（holdings 4）；#100 的規則變更同時造成 snapshot 1 筆以 `RULE_CHANGED_NOT_FIXED` 消失，須避免誤報為改善。

### F. 後續工作排序

**P0（影響管理中心可信度）**

1. **Snapshot unknown_market 4 檔靜默除註冊**（00793B、00847B、2867、6806）：資料仍缺但 gaps 不再登錄。建議決策：PARTIAL_SNAPSHOT 發射條件納入 `unknown_market_otc_etc>0`（或新增獨立登錄），並於 2431 復牌（2026-12-14）後重新驗證其是否回復快照。依賴：稽核程式小修＋dry-run 對照舊輸出。風險：低（僅登錄層）。

**P1（官方來源存在、可合理完成）**

2. **^TWIIE/^TWIIF 接線 TWSE BFIAMU**：來源已實測（3523494c3），現行管線每日以 yfinance 空值覆寫正確值。建議：`run_indices()` 以 BFIAMU 為台股類指數主來源（保留 src 標記），杜絕覆寫。依賴：BFIAMU 欄位綁定確認。風險：中低。
3. **009830 holdings**：已上市 active，需中信投信官方持股揭露寫入 `etf-holdings.json`（禁止空殼）。依賴：官方揭露取得。風險：低。
4. **ETF fees 三檔**（00421A、00422A 摩根；009830 中信）：以官方產品頁/公開說明書取得管理費、保管費、official URL、生效日，標 official_verified 與查證日寫入 `tw-etf-fees.json`（唯一權威，不用舊 CSV）。依賴：官方費率查證。風險：低。
5. **00682U 87 日官方核實**（Batch 2A）：以 TWSE MI_INDEX type=00 月表逐日核實 87 個候選日。全數無成交→關閉為不適用；任一日有成交→真缺回補。依賴：MI_INDEX 月表取得與逐日比對。風險：中（屬驗證工時）。

**P2（來源受限或長期建置）**

6. **^HSTECH/^HSCEI/^TPX**：串接恒生官網/JPX 官網收盤備援來源（條款、限流、時區 as_of 對齊）；不得以 ETF 代理冒充。
7. **00419A 完整持股**：逾越前十大（現 n=null、MONEYDJ_TOP10），待發行人完整官方揭露；另 `tw-etf-data-status.json` 已於 2026-12-12 重新生成後同步（已修 4 檔 holdings gaps=[]；00422A 僅剩 fees open、009830 holdings＋fees open 屬實未修）。
8. **EDGAR gaps 文件結案**：3 筆已由官方 filing 證明不適用，建議於 universe 層註記 delisted 並結案 gap 標記，避免每日重複列 open；屬文件/登錄小修，無需抓取。

### G. 限制與聲明

- 本附錄為唯讀盤點：未修改任何正式 JSON、程式、Workflow、排程，未觸發補抓或部署。
- EDGAR 三筆中 EA 經本次獨立 SEC submissions 複驗（tickers=[]、25-NSE accession 在列）；KVUE/WBD 採 PR #101 稽核之 SEC filing accession 並與 `company_tickers` 無映射、us-edgar.json 無鍵之 fail-closed 事實交叉一致。
- 原始 60 檔無 `gap_id` 欄位，序號為原始陣列順序；新版 gaps 亦無穩定 gap_id，後續追蹤請續用 (dataset, symbol, 欄位/日期) 鍵。
- 00419A 判 FIXED_VERIFIED 係以原始缺口定義（MISSING_DATASET_ENTRY 條目存在且有有效資料）為準；其僅前十大、n=null 之殘餘已明列，不得解讀為完整持股已取得。

---

## 附錄二：分類精確度修正、snapshot unknown 核實與下一階段計畫（2026-12-12 補強）

> 本附錄補強附錄一之分類精確度，逐筆結論仍以原始序號 01–60 為鍵，不遺漏、不重複。基準：PR HEAD `217e8f8b8`；比對基準 `origin/main` HEAD `da58ef05f`。

### E1. 分類修正

#### E1.1 新增狀態 `PARTIALLY_FIXED_VERIFIED`

定義：正式資料已部分入庫且可驗證（條目存在、日期有效、來源可追溯），但**完整性或官方性未達 `FIXED_VERIFIED` 門檻**，仍有明示殘餘。本狀態只用於已入庫但不完整的項目，不得用於掩蓋尚未動工的缺口。

#### E1.2 00419A：`FIXED_VERIFIED` → `PARTIALLY_FIXED_VERIFIED`（序號 02，唯一狀態變更筆）

證據（`data/etf-holdings.json` @ origin/main）：

| 欄位 | 值 | 判定涵義 |
|---|---|---|
| name / issuer | 主動施羅德AI台股 / 施羅德證券投資信託 | 身份明確 |
| items | 10 筆（n_listed=10） | 僅前十大 |
| n | null | 完整持股總數未知，殘餘存在 |
| src | `MONEYDJ_TOP10` | **MoneyDJ 第三方來源，非官方**（附錄一「官方前十大」表述不精確，本節更正） |
| asof | 2026-12-11 | 日期新鮮 |
| source_note | 「MoneyDJ 第三方來源僅揭露前十大；完整持股總數未知，n 保留 null」 | 資料檔自明殘餘 |

降級理由三項：(1) 來源為第三方 MoneyDJ 而非發行商官方完整持股；(2) 僅前十大，非全量；(3) `n=null` 殘餘未解。升級條件：取得施羅德官方完整持股入庫且 `n` 非 null → 升回 `FIXED_VERIFIED`（見第二批 F）。

#### E1.3 ETF NAV 42 筆：原始缺口完整解決，歷史殘餘另計（狀態不變）

原始缺口定義複核（bea372a 原始紀錄）：`gap_type=MISSING_DATASET_ENTRY`、`field=etf-nav`、`missing_date=null` —— 定義為「基準時點（audit_cutoff 2026-11-27）資料集無此檔條目」，非特定歷史日期缺列。

逐筆複核結果：

- **最新 NAV 已補齊（原始定義已完整解決）**：42/42 於最新 snapshot（record_date=2026-12-11、count=375）有條目、nav 為正數非 null、來源 TWSE_MIS。原始缺口判定成立，維持 `NATURALLY_RESOLVED` 42 筆。
- **歷史序列仍不完整（殘餘，非原始缺口的一部分）**：`data/etf-nav-history/2026-12.csv` 中 2026-12-07 僅 10/375 檔有列；原 42 檔 **42/42 全缺 12-07 列**，且與全體 365/375 缺列屬同一事件（12-07 為交易日，trade-calendar 有此日；當日管線整體僅成功 10 檔，屬整日性缺口，非原 42 筆特性）。

處置：原分類維持 `NATURALLY_RESOLVED`，歷史殘餘標記為治理項 **G-NAV-HIST**（第二批 F），不回溯改寫原始 42 筆判定。不得以「最新已補齊」宣稱歷史序列完整，反之亦不得以歷史缺列推翻原始缺口之解決。

#### E1.4 修正後統計（合計仍為 60）

| 狀態 | 附錄一 | 修正後 | 差異說明 |
|---|---:|---:|---|
| FIXED_VERIFIED | 4 | **3** | 00419A 降級至 PARTIALLY（餘 00422A JPMORGAN 222 筆、009834/009835 BLACKROCK 官方持股） |
| PARTIALLY_FIXED_VERIFIED | — | **1** | 新增狀態，承接 00419A |
| NATURALLY_RESOLVED | 42 | 42 | 不變；另加歷史殘餘標記（12-07 缺列 42/42，治理項 G-NAV-HIST） |
| RULE_CHANGED_NOT_FIXED | 1 | 1 | 不變（見 E2） |
| STILL_OPEN | 10 | 10 | 不變 |
| BLOCKED_SOURCE | 0 | 0 | 不變 |
| NOT_APPLICABLE_VERIFIED | 3 | 3 | 不變 |
| **合計** | **60** | **60** | 序號 01–60 一對一，無遺漏、無重複；狀態變更僅 1 筆 |

分類矩陣僅 holdings 列變動：ETF holdings（5）= FIXED 3 + PARTIALLY 1 + STILL_OPEN 1（009830）。

### E2. snapshot unknown 4 檔核實（00793B、00847B、2867、6806）

#### E2.0 為何 gap 消失（機制證據，先於逐檔結論）

稽核程式 `scripts/database_audit.py`（PR #100，35a32e8）機制：

1. `unknown_market = universe_seen − twse_ld − etf_ld`，其中 `twse_ld` = `data/reference/listing-dates-twse.json`（TWSE 官方上市日）、`etf_ld` = etf-meta 官方上市日。快照出現過但不在官方上市名單者，歸 UNKNOWN_MARKET，並自首次出現日起**每日持續期待**（`exp_unknown` 無退場機制）。
2. 最新日 PARTIAL_SNAPSHOT 發射條件（L392）：`miss_breakdown["etf"] > 0 or miss_breakdown["stock_twse_listed"] > 0` —— **unknown_market 計數永不觸發發射**。
3. PR #100 新增 `current_suspended` 排除：最新日分母剔除停牌中個股。原唯一 stock 缺口 2431（停牌）因此出分母，stock 計數 1→0，發射條件不滿足 → gap 消失。

結論：4 檔之「消失」是規則改變（`RULE_CHANGED_NOT_FIXED`，原始 1 筆維持此判定），**其資料從未被修復**；4 檔已離開快照 feed 本身（見下表末次日），且均不在任何現行母體（stocks.json / tw-etf-meta / etf-meta / tw-etf-fees / tw-etf-data-status 四檔皆無註冊）。

#### E2.1 逐檔證據表

| 代號 | 名稱（快照末次） | 快照在場期間（自證） | stocks.json 註冊史 | 官方狀態證據 | 本輪判定 |
|---|---|---|---|---|---|
| 00793B | 群益AAA-A醫療債 | 2026-07-09 ~ 2026-09-16（33 交易日） | 曾註冊，2026-09-18 例行更新 `00ab8ba46` 移除（母體重建剔除） | **TPEx 官方公告**：終止櫃檯買賣日 2026-09-18、最後交易日 2026-09-17（公告 11500053401） | DELISTED_VERIFIED；自 2026-09-18 起停止期待 |
| 00847B | 中信美國市政債 | 2026-07-09 ~ 2026-10-01（41 交易日） | 曾註冊，2026-10-05 例行更新 `717bb3f80` 移除 | **TPEx 官方公告**：終止櫃檯買賣日 2026-10-05、最後交易日 2026-10-02（公告 11500053691） | DELISTED_VERIFIED；自 2026-10-05 起停止期待 |
| 2867 | 三商壽 | 2025-08-01 ~ 2026-08-19（255 交易日） | 曾註冊，2026-08-21 例行更新 `04416048e` 移除 | **TWSE 官方終止上市公司清單**列示 2026-09-01 | DELISTED_VERIFIED；自 2026-09-01 起停止期待 |
| 6806 | 森崴能源 | 2025-08-01 ~ 2026-06-22（214 交易日） | **從未註冊**（git pickaxe 0 觸及）——出現於 feed 但從未入母體 | **TWSE 官方終止上市公司清單**列示 2026-06-23 | DELISTED_VERIFIED；自 2026-06-23 起停止期待 |
| 2431 | 聯昌（對照組，非 unknown） | 至 2026-12-02（停牌前，325 交易日） | 現行註冊中，`trading_status=suspended`（corporate_action／減資換股） | stocks.json 記載：`halt_from=2026-12-03`、`resume_date=2026-12-14`、`status=pending`（來源 TWSE t187ap04_L、TWTAUU 及公司公告） | 12-14 前規則性排除成立，復牌後須重驗（見 E2.2） |

共同事實：4 檔皆離開 feed 後 2–4 日內被例行母體重建剔除（6806 除外，其從未入冊）；剔除屬管線依官方名單重建之結果，非人工刪除決策，亦非 PR #100 所為（PR #100 前後母體定義不變，僅停牌排除與發射條件改變）。

#### E2.2 2431 停牌／復牌重新驗證條件（2026-12-14）

12-14 復牌後須同時滿足才恢復期待並重算覆蓋率：

1. `data/stocks.json` 中 2431 `trading_status` 由 `suspended` 轉 `active`（須經正常管線更新，不得手改）；
2. 快照 feed 重現 2431 列；
3. 稽核最新日分母重含 2431 並重算 snapshot 覆蓋（若仍缺席則依 E2.0 條件重新發射 PARTIAL_SNAPSHOT）。

若復牌後首個交易日仍未滿足 (1)(2)，升級人工確認（查 TWSE 復牌公告是否延期）。

#### E2.3 處置建議（不恢復、不刪除代號，待裁決）

1. **稽核退場規則**：採官方退市生效日登錄；未知市場代號自首次出現日起納入歷史期待，退市生效日起停止期待。不得只依連續缺席推定退市。此規則由本 PR 以 `data/reference/delisted-securities.json` 與回歸測試實作。
2. **逐檔官方證據已補齊**：00793B、00847B 已取得 TPEx 終止櫃檯買賣公告；2867、6806 已取得 TWSE 官方終止上市清單。四檔均登錄正式退市生效日，不再列為最新日 UNKNOWN_MARKET 待確認。
3. **unknown-only 是否發射 gap（政策問題）**：(a) 維持現行不發射，僅於 breakdown 呈現；(b) 改發射 UNKNOWN_MARKET 類別 gap。此 PR 不改變既有發射政策。

### E3. 下一階段修復計畫

排序原則：資料影響明確、路徑短者先行；需官方揭露盤點者中段；逐日核實工時最大者殿後但可並行盤點。每項含修改檔案／正式資料影響／來源與驗證／測試要求／風險／可否併入既有 PR／批次順序。

#### 第一批（可立即動工）

**A. ^TWIIE / ^TWIIF 串接 TWSE BFIAMU（候選來源先驗證）**

- 修改檔案：indices 抓取流程（`data/indices.json` 寫入點，串接前先定位）＋ `data/indices.json`
- 正式資料影響：^TWIIE（電子指數）、^TWIIF（金融指數）`close` 由 null 補值、`as_of` 補日期（現況：定義存在但 close/as_of 皆 null，^TWII 加權指數正常）
- 來源與驗證：先驗證 TWSE BFIAMU 是否提供電子/金融分類指數收盤與日期欄位；若無，改走 TWSE 其他官方類股指數來源，不得以 ^TWII 或 yfinance 代理冒充
- 測試要求：indices schema 完整性檢查；重跑 `database_audit.py` 確認 2 筆 global-indices 清除且數值非 null
- 風險：BFIAMU 欄位與更新頻率未驗證；分類指數口徑混用
- 併入既有 PR：否。程式接線＋資料同行，獨立 fix PR
- 順序：第一批第 1 位（影響面最小、路徑明確）

**B. 009830 官方 holdings（中信投信）**

- 修改檔案：`data/etf-holdings.json`（必要時連動 etf-meta 核對）
- 正式資料影響：新增 009830 holdings 條目（現況：無鍵缺漏；該檔 2026-12-10 上市，屬 active）
- 來源與驗證：先盤點中信投信官方持股揭露管道（網頁/PDF）與揭露頻率；入庫須有 asof 日期與官方檔數比對；若官方僅揭露前十大，比照 00419A 標 `PARTIALLY_FIXED_VERIFIED`，禁止宣稱完整
- 測試要求：holdings 品質門檻（日期新鮮度、空清單檢查）；audit 重跑確認該筆清除
- 風險：主動式 ETF 揭露延遲或格式不穩；僅前十大之結構性限制
- 併入既有 PR：可與 C 同批資料 PR（同為官方資料入庫），程式面若需改 parser 則獨立
- 順序：第一批第 2 位（與 C 同批）

**C. ETF fees 3 檔官方驗證（00421A、00422A、009830）**

- 修改檔案：`data/tw-etf-fees.json`（唯一權威來源，370 檔現無此三檔紀錄）
- 正式資料影響：三檔費率紀錄新增（管理費＋保管費雙欄位）
- 來源與驗證：權威順序＝發行商公告 ＞ MoneyDJ；每筆須含官方 URL、`official_verified=true`、生效日、查證日期；查不到官方費率者留 null，不得以推測值或舊 CSV 回填
- 測試要求：fees 品質檢查；audit 重跑確認 etf-fees 三筆清除
- 風險：新發主動式 ETF 費率未公告（尤其 009830 剛上市）
- 併入既有 PR：可與 B 同批資料 PR
- 順序：第一批第 2 位（與 B 同批）

**D. 00682U 87 個候選日期逐日核實**

- 修改檔案：`data/kline/00682U.json`（現況：245 列，2025-08-01 ~ 2026-12-11）
- 正式資料影響：僅於有官方證據之日期補列；確認無成交者保留缺口並標記核實結果
- 來源與驗證：逐候選日比對 TWSE MI_INDEX type=00 原始列——有列＝真缺補入，無列＝UNTRADED 確認。**候選 ≠ 錯誤**，禁止整批推測回補
- 測試要求：補列後 kline 連續性與 OHLC 合理性檢查；audit 重跑（候選數應下降且可解釋）
- 風險：工時最大（逐日）；官方月表缺漏時仍無法定案
- 併入既有 PR：資料修復隨例行管線，不另開程式 PR；若需核實腳本改動則獨立 PR
- 順序：第一批第 3 位（可與 A 並行盤點）

#### 第二批（盤點/裁決後動工）

**E. Global indices 其餘問題（^HSTECH、^HSCEI、^TPX）**

- 修改檔案：indices 抓取流程 ＋ `data/indices.json`
- 正式資料影響：三指數 close/as_of 補齊（現有 yfinance ticker 定義，逐檔複核現值後定接法）
- 來源與驗證：優先官方/授權來源；yfinance 為現行來源者須標示來源層級，不得以代理商品冒充指數
- 測試要求：同 A（schema＋audit 重跑）
- 風險：海外休市日差異、來源授權條款
- 併入既有 PR：建議併 A 之獨立 fix PR（同一管線、同一驗收方式）
- 順序：第二批第 1 位（隨 A 收尾）

**F. 原始 60 剩餘治理**

- **G-NAV-HIST（NAV 歷史列回補評估）**：先查 2026-12-07 當日 history 管線失敗原因（全體 365/375 缺列、僅 10 檔成功）；根因釐清前不回補。修正後評估是否回補 12-07 全體歷史列。檔案：`data/etf-nav-history/2026-12.csv`（經管線產出）
- **00419A 升級條件**：施羅德官方完整持股入庫且 n 非 null → `PARTIALLY_FIXED_VERIFIED` 升 `FIXED_VERIFIED`；在此之前維持部分狀態（6889 型揭露限制屬結構性，不得以時間自動升級）
- **unknown 4 檔稽核退場規則**：依 E2.3 建議設計（連續缺席＋官方證據雙條件），含是否發射 UNKNOWN_MARKET gap 之政策裁決，裁決後改 `scripts/database_audit.py` 並補回歸測試
- **2431 復牌重驗**：12-14 後依 E2.2 三條件執行（例行管線＋稽核重跑），不另開工項
- 測試要求：audit 回歸（母體/分母案例）、history 完整性抽查
- 風險：退場規則過寬會重蹈「規則消隱」誤判；過嚴則 unknown 噪音持續
- 併入既有 PR：否，獨立 fix PR（稽核邏輯變更）
- 順序：第二批第 2 位（裁決後）

#### 建議執行順序總覽

| 批次 | 項目 | 類型 | 前置條件 |
|---|---|---|---|
| 第一批-1 | A. ^TWIIE/^TWIIF（BFIAMU 先驗證） | 程式＋資料 | 無 |
| 第一批-2 | B＋C. 009830 holdings＋fees 3 檔 | 資料（同批 PR） | 發行商管道盤點 |
| 第一批-3 | D. 00682U 87 候選逐日核實 | 資料 | 無（可並行 A） |
| 第二批-1 | E. ^HSTECH/^HSCEI/^TPX | 程式＋資料 | 併 A 之 PR |
| 第二批-2 | F. G-NAV-HIST、00419A 升級、unknown 退場規則、2431 重驗 | 治理/稽核 | Ivan 裁決 unknown 政策 |

本附錄僅修正分類、核實 unknown 4 檔並規劃下一階段；未修改任何正式 JSON、採集程式或 Workflow，未觸發資料更新或回補。PR #106 維持 Draft。

---

## 附錄三：第一批實作執行計畫（A／B／C 三獨立工作；僅計畫，未授權執行）

> 本附錄依 2026-12-12 使用者指示，將附錄二 E3「第一批」收斂為三個可獨立交付、獨立驗收的工作：A（E3-A）、B（E3-B＋C 合併：009830 holdings＋3 檔 fees）、C（E3-D）。E3-E（境外指數）、E3-F（治理與 unknown 退場）維持第二批，不併入本批。**本附錄只建立執行計畫：未修改任何正式 JSON，未執行任何採集或回填；每項工作完成唯讀盤點與來源驗證後，須經使用者明確授權才可寫入正式資料（§6.5 步驟 5）。**

### A. ^TWIIE／^TWIIF 串接 TWSE BFIAMU（對應 E3-A）

- **現況（已驗證）**：`data/indices.json` 中 ^TWIIE（電子指數）、^TWIIF（金融指數）`close=null`（同檔 ^TWII=36814.39 正常，as_of 2026-12-11）；gaps 登錄 SOURCE_UNAVAILABLE×2。
- **步驟**：
  1. 唯讀探針：抓取一次 TWSE BFIAMU 官方檔（不寫入），記錄內容型別、欄位標題（中英）、日期格式；確認含電子／金融子指數列且日期序列連續。**欄位綁定必須以標題名稱對應既有 schema 欄位**（`yf`／`close`／`as_of`），禁止以欄位順序猜測；探針證據須隨執行 PR 提交並凍結欄位對照表。
  2. 驗證指數定義：BFIAMU 的電子／金融子指數定義須與 ^TWIIE／^TWIIF（TAIEX 電子、金融子指數）一致；僅更新當期 `close`／`as_of`，不改既有歷史序列語義。
  3. 授權後以最小程式變更接線（沿用既有指數收集器／註冊表，不另建平行管線）；dry-run 驗證 diff 預期僅 ^TWIIE／^TWIIF 兩列 `close` 由 null 變有值，其餘列不變。
  4. 驗證：以檔名直跑 run_all 登錄之相關套件，並重新產生 gaps——預期此 2 筆 SOURCE_UNAVAILABLE 消失；首頁指數卡渲染檢查。
- **風險**：欄位語言／順序誤綁（guard：探針證據＋值域合理性，如 close 應與 ^TWII 同量級）；BFIAMU 更新時滯（as_of 落後屬正常，保留 null 不猜值）。
- **回滾**：接線前保存 indices.json 快照；綁定有疑義時維持 null（status quo），不寫入。

### B. 009830 holdings＋3 檔 ETF 費率核實（對應 E3-B＋C）

**B1（先行，風險低）3 檔費率 00421A／00422A／009830**：現況 `tw-etf-fees.json`（updated 2026-12-05，370 檔）三鍵皆無；gaps fees open×3。

1. 查發行商官方費率公告，逐檔記錄：全額費率、級距（須完整記錄，不得只取首行）、生效日、公告 URL、查證日。
2. 授權後寫入 `tw-etf-fees.json` 既有 schema（沿用 SSOT 慣例），dry-run diff 預期僅新增 3 鍵。
3. 驗證：gaps 預期 fees open 3→0；data-status 中 00422A 的 fees gap 預期消失（009830 尚有 holdings gap，維持 open）。
- 風險：費率級距欄位與既有 370 檔 schema 不對齊（先對照）；公告版本混用（以最新生效版為準並註明）。

**B2（次行，管道待盤點）009830 holdings**：現況 `etf-holdings.json` 無 009830 鍵；gaps holdings open×1（data-status holdings `complete=false`）。

1. 盤點發行人官方持股揭露管道（官網 HTML／PDF、揭露頻率、欄位）；本案屬 SPA DOM 路線可行、無需家用 IP，或由使用者提供官方 HTML／PDF 樣本交由解析入庫；被擋時改以人工提供樣本，**不繞 WAF**。
2. 授權後寫入 `etf-holdings.json`（items＋asof＋n＋src 慣例，data-status 隨重生同步）；官方僅揭露部分時比照部分狀態標示，禁止宣稱完整。
3. 驗證：gaps 預期 holdings open 1→0；入庫筆數與官方檔數比對。
- 風險：揭露頻率落後（月揭露屬正常，asof 如實標示）；揭露欄位完整性（n 是否可得須以官方檔為準）。

### C. 00682U 87 個候選日期逐日核實（對應 E3-D；與 A／B 完全獨立）

- **現況（已驗證）**：`data/kline/00682U.json` 245 列（2025-08-01～2026-12-11）；gaps 兩筆：UNTRADED_CANDIDATE 87 日期（2025-08-11～2026-12-09，close_null 72＋snapshot_absent 15）＋PARTIAL_KLINE_CANDIDATE（`missing_date=None`，欄位級）。
- **步驟**：
  1. 以 MI_INDEX `type=00` 月表為權威基準（逐月抓取，注意其約 12 小時滯後、須於收盤後隔日），建立 2025-08-11～2026-12-09 全部交易日集合 T。
  2. 逐日三分類：(i) ∈T 且官方 close 存在 → 真缺口候選（唯一回補對象）；(ii) ∈T 但官方 close 缺失 → 來源異常，保留 candidate；(iii) ∉T → 非交易日／停牌，維持並註記（停牌另以 TWSE 停牌名單佐證）。
  3. **對照組驗證**：87 日之外約 251 個非候選交易日應全數 ∈T 且 close 存在；若對照組大量不符，先停下來檢討分類法，禁止繼續判定。
  4. 欄位級 PARTIAL 與日期回補分開處理：逐欄比對 245 列與官方 OHLCV，缺欄才補，不得借回補之名整表重寫。
  5. 先產出逐日期判定報告（每列：日期／官方狀態／判定／證據 URL）供審查；僅 (i) 類進入授權後的小型回補 PR，gaps 隨回補逐筆消減，**不得先改狀態字串**。
- **風險**：最大風險為假陽性批次誤撤（雙閘：對照組檢查＋「(i) 類占比異常高即停」）；snapshot_absent 15 日疑含停牌，誤判會回補出假行情，必須以停牌證據排除；MI_INDEX 12 小時滯後影響邊界日（最近日期須等官方表完整再判）。
- **回滾**：回補前保存 kline 快照；驗證不通過整批不寫入（維持 candidate）。

### 執行順序與相依

| 順序 | 工作 | 相依 | 理由 |
|---|---|---|---|
| 1 | B1 費率 3 檔 | 無 | 範圍最小、官方公告可查、風險最低 |
| 2 | A BFIAMU 串接 | 無 | 探針先行；綁定有疑義即可停下維持 null |
| 3 | B2 009830 holdings | 揭露管道盤點 | 需先確認路線（DOM 或人工樣本） |
| 4 | C 00682U 逐日核實 | 無（可與 A 並行） | 範圍最大、誤判風險最高，放最後並分段審查 |

三工作互不相依（僅共用 gaps 這本帳，欄位不重疊）；任一工作可獨立授權、獨立交付、獨立回滾，不需綁成單一 PR。本附錄未修改任何正式 JSON、程式或排程；PR #106 維持 Draft，待使用者核准後才進入任一工作的授權審查。

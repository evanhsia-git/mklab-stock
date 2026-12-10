# 資料庫 60 筆缺口分類與修正計畫

> 狀態：Draft 計畫，唯讀盤點後提出；尚未執行資料回補、行情改寫或正式流程切換。
> 基準：data/gaps.json generated_at=2026-12-10T15:32:47+08:00，audit_cutoff=2026-11-27。
> 母體：60 筆登錄項目。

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

以合併 PR #104 後的 main（e35714aaf4a8cfef9a4c7711c18b3897b6aaed70）唯讀檢查：

- data/gaps.json：generated_at=2026-12-10T19:47:57+08:00、audit_cutoff=2026-12-09、共 344 筆。
- 目前狀態分布：open 55 筆、pending_verification 286 筆、suspended 3 筆。
- 上述 344 筆是 gaps.json 的最新登錄母體；本文件原先列出的 60 筆是 2026-12-10 15:32 的稽核快照，不是另一批額外問題。
- 兩次快照間，database_audit.py 的 c43fb8f（2026-12-10 18:41 +08:00）刻意將 TW K-line UNTRADED 候選由彙總/少量登錄改為逐 symbol 登錄，因此 tw-kline 從 1 筆擴展為 286 筆。這是稽核登錄粒度改變，不代表新增 285 個已確認行情錯誤。
- 最新 286 筆 tw-kline 全部為 pending_verification，其中 285 筆 UNTRADED_CANDIDATE、1 筆 PARTIAL_KLINE_CANDIDATE；涵蓋 7,485 個 missing_date。每筆是候選標的紀錄，日期仍須官方證據逐日核實。
- 原 60 筆中的 tw-snapshot 1 筆在最新 gaps.json 不再出現；僅憑登錄消失不能直接宣稱已修復，須另查 audit 證據與狀態轉換。
- open 只代表登錄狀態，不等同已證實的 55 個資料錯誤；仍須按來源證據逐筆確認。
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

**目標：處理 344 筆登錄母體中尚待證據核實的項目，以及不適合與 P1 混做的來源改善。**

1. **286 筆 TW K-line 候選登錄：** 這是 c43fb8f 將 UNTRADED 逐 symbol 登錄後的結果（285 筆 UNTRADED_CANDIDATE、1 筆 PARTIAL_KLINE_CANDIDATE；共 7,485 個候選日期），不是 286 個已確認錯誤。依 close_null／snapshot_absent、標的與日期分組，先抽樣驗證分類規則，再按官方月表核實；不得直接全數重抓或自動升級狀態。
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

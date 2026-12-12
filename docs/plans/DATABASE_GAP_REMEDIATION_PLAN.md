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

---

## 附錄：原始 60 筆缺口歷史追蹤與改善成效盤點（2026-12-12 唯讀盤點）

### A. 盤點基準與方法

- 原始基準：`data/gaps.json` @ `bea372a9892794f34d2ed086aa4e134fcbd27c14`（generated_at 2026-12-10T15:32:47+08:00，audit_cutoff 2026-11-27，共 60 筆）。原始檔**無 `gap_id` 欄位**，逐筆以「`dataset`＋`symbol`＋欄位/日期」交叉比對，序號為原始陣列順序 01–60。
- 最新比對基準：`origin/main` HEAD `75e4aacac` 的 `data/gaps.json`（generated 2026-12-12T10:59:17+08:00，audit_cutoff 2026-12-10，共 304 筆）與各正式資料檔本體（etf-nav / etf-holdings / tw-etf-fees / kline / indices / us-edgar）。
- 判定原則：gap 登錄消失≠修復。每筆須以「正式資料存在＋日期/數值有效＋可追溯來源＋最新稽核不再登錄」或「官方證據確認不適用」為據；稽核規則/母體/登錄方式改變而資料未變者，一律列 `RULE_CHANGED_NOT_FIXED`。
- 304 筆最新登錄含 289 筆 tw-kline 候選（UNTRADED/PARTIAL，治理登錄逐檔展開）與 2 筆新 dataset（official-fundamentals、tw-trade-calendar），均非原始 60 的新增錯誤，不與 60 相加。

### B. 總體成果統計（合計 60）

| 狀態 | 筆數 | 說明 |
|---|---:|---|
| FIXED_VERIFIED | 4 | 正式資料經 PR #107 修復入庫並經最新稽核確認清除（holdings 4 筆） |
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
| 02 | 00419A | etf-holdings | open | 無 | FIXED_VERIFIED | data/etf-holdings.json：asof=2026-12-11、n=null、10 筆、src=MONEYDJ_TOP10（僅前十大，完整總數未知故 n 保留 null）；最新 gaps 已清除 | PR #107（merge 179a388a7；1ec9653b0） | 正式條目已入庫；殘餘：非完整持股，完整清單待發行人官方揭露；tw-etf-data-status.json 仍殘留 open 登錄（同步落後） |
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
7. **00419A 完整持股**：逾越前十大（現 n=null、MONEYDJ_TOP10），待發行人完整官方揭露；另 `tw-etf-data-status.json` 對已修 4 檔仍殘留 open 登錄，應隨重生同步（登錄落後，非資料缺漏）。
8. **EDGAR gaps 文件結案**：3 筆已由官方 filing 證明不適用，建議於 universe 層註記 delisted 並結案 gap 標記，避免每日重複列 open；屬文件/登錄小修，無需抓取。

### G. 限制與聲明

- 本附錄為唯讀盤點：未修改任何正式 JSON、程式、Workflow、排程，未觸發補抓或部署。
- EDGAR 三筆中 EA 經本次獨立 SEC submissions 複驗（tickers=[]、25-NSE accession 在列）；KVUE/WBD 採 PR #101 稽核之 SEC filing accession 並與 `company_tickers` 無映射、us-edgar.json 無鍵之 fail-closed 事實交叉一致。
- 原始 60 檔無 `gap_id` 欄位，序號為原始陣列順序；新版 gaps 亦無穩定 gap_id，後續追蹤請續用 (dataset, symbol, 欄位/日期) 鍵。
- 00419A 判 FIXED_VERIFIED 係以原始缺口定義（MISSING_DATASET_ENTRY 條目存在且有有效資料）為準；其僅前十大、n=null 之殘餘已明列，不得解讀為完整持股已取得。


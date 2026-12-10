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

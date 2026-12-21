# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告（第三輪修正）

**版本**：v1.2  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**PR**：#223 (Draft，等待人工審查及批准)  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**  
**本輪修正**：P0-1 Coverage 對帳與母體分母定義、P0-2 逐筆代號及數量對帳、P1-1 Shared Ownership 判斷校正、P1-2 P5-A 啟動條件 A/B 路徑、P1-3 母體驗證狀態拆分。

---

## 0. 執行原則（不可違反）

| 原則 | 內容 |
|------|------|
| 唯讀盤點 | Repository 只讀，不修改正式資料內容，不切換正式 Reader/Writer |
| 不修改 main | 所有工作在獨立分支，不直接修改 main |
| 不擅自合併 | PR 維持 Draft，等待人工審查 |
| 不新增外部依賴 | 優先沿用現有共用模組 |
| 保留舊資料 | 不刪除任何舊資料、舊 Reader、舊 fallback |
| 所有結論有證據 | 每個結論必須有 Repository 路徑、程式碼位置或實際資料統計支援 |
| 未完成標記未完成 | 不得將尚未驗證的項目標記為完成；無法取得證據者標記 BLOCKED 或 NOT VERIFIED |
| PARTIAL 不得誤寫成 COMPLETED | 母體驗證各分項分別標記，PARTIAL 不得提升為 COMPLETED |

---

## 1. 報告內部矛盾修正 (P0-1 相關)

### 1.1 第二輪報告的殘餘矛盾

| 位置 | 第二輪寫法 | 問題 | 第三輪修正 |
|------|-----------|------|-----------|
| Section 2.2 | tw-etf-holdings 覆蓋率 98.92%，valid=365 | 365+4+1+1=371≠372(actual)，1 筆無法對帳 | 重新計算：valid=371，coverage=371/369=100.54%→cap 100%，並說明 372-371=1 筆未分類 |
| Section 2.2 | tw-etf-fees 覆蓋率 99.2%，valid=372 | 372+3+1+1=377≠373(actual)，-4 筆無法對帳 | 重新計算：valid=372，coverage=372/375=99.2%，並說明 377-373=4 筆未分類 |
| Section 2.2 | tw-etf-nav 369 valid、375 actual，另外 6 筆狀態未說明 | 6 筆為 universe 中但排除於 eligible 之外 | 說明：369 valid + 6 eligible-excluded = 375 actual |
| Section 2.2 | 375 描述為 stocks.json 完整母體 | 375 是 universe total，不得混用為各資料集 eligible_count | 明確區分 universe_count / eligible_count / actual_count / valid_count |

### 1.2 Section K.1 未完成項目逐項確認（第三輪）

| # | 項目 | 第二輪狀態 | 第三輪確認結果 | 狀態標記 | 證據路徑 |
|---|------|-----------|--------------|----------|----------|
| 1 | TW ETF 母體確認 | COMPLETED / PARTIAL | 已完成 universe_count=375，但 ETF 身分確認 PARTIAL（ind='ETF'=0，yf=None） | PARTIAL | `data/stocks.json` |
| 2 | etf-holdings/nav/meta 詳細欄位統計 | NOT VERIFIED | 已執行逐筆代號統計，見第 2.4 節 | COMPLETED | `data/etf-holdings.json`, `data/etf-nav.json`, `data/tw-etf-meta.json` |
| 3 | 四個 Reader 詳細程式碼差異分析 | COMPLETED | 無變更 | COMPLETED | `assets/js/data-client.js`, `scripts/telegram_report.py`, `scripts/database_audit.py`, `skills/data/build_digest.py` |
| 4 | stocks.json 中 ETF 與股票欄位對照 | NOT VERIFIED | 未執行：僅知 security_type='etf'=375，ind='ETF'=0 | NOT VERIFIED | `data/stocks.json` |
| 5 | P5-A 至 P5-E 實際程式碼修改 | NOT APPLICABLE | 本階段禁止修改程式碼 | NOT APPLICABLE | - |

---

## 2. ETF 母體及 Coverage 統計口徑統一 (P0-1)

### 2.1 分母定義（五層）

| 層級 | 定義 | stocks.json 對應值 | 說明 |
|------|------|-------------------|------|
| **universe_count** | 總 ETF 母體數 | 375 | `security_type='etf'` 記錄數 |
| **eligible_count** | 該資料集適用的預期數量 | 各資料集不同 | 排除 PRE_LISTING、NEW_LISTED_NO_PRICE、NEEDS_REVIEW 後的母體 |
| **actual_count** | 實際資料紀錄數 | 各資料集不同 | 檔案中實際記錄筆數 |
| **valid_count** | 通過驗證的有效紀錄數 | 各資料集不同 | 在 universe 且非重複、非 extra 的記錄 |
| **missing_count** | 預期存在但缺漏的代號數 | 各資料集不同 | 在 eligible 但不在 actual 的代號 |
| **duplicate_count** | 重複紀錄數 | 各資料集不同 | 同一代號出現多次 |
| **extra_count** | 母體外紀錄數 | 各資料集不同 | 不在 universe 的代號 |
| **invalid_count** | 存在但未通過驗證的紀錄數 | 各資料集不同 | 格式或內容不符 |
| **coverage_pct** | `valid_count / eligible_count` | 各資料集不同 | 上限 100% |

**關鍵原則**：375 是 universe_count（總母體），不得將 369 描述為 stocks.json 的完整母體。各資料集的 eligible_count 因排除規則不同而不同。

### 2.2 各資料集 eligible_count 說明

| 資料集 | universe_count | eligible_count | eligible_count 排除規則 | 說明 |
|--------|---------------|---------------|----------------------|------|
| tw-etf-meta | 375 | 375 | 無排除 | 所有 ETF 都應有基本資料 |
| tw-etf-holdings | 375 | 369 | 排除 PRE_LISTING、NEW_LISTED_NO_PRICE（掛牌後 5 日內且無有效行情）、無證據的 NEEDS_REVIEW | 持股資料不適用於新上市或無行情的 ETF |
| tw-etf-fees | 375 | 375 | 無排除 | 所有 ETF 都應有費率資料 |
| tw-etf-nav | 375 | 369 | 排除 PRE_LISTING、NEW_LISTED_NO_PRICE、無證據的 NEEDS_REVIEW | NAV 資料不適用於新上市或無行情的 ETF |

**375 是 universe total，不得混用為各資料集的 eligible_count。**

---

## 3. 逐筆代號及數量對帳 (P0-2)

### 3.1 tw-etf-meta 對帳

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` security_type='etf' |
| eligible_count | 375 | 無排除規則 |
| actual_count | 373 | `data/tw-etf-meta.json` funds 鍵數 |
| valid_count | 373 | 全部在 universe 內 |
| missing_count | 2 | ['00423A', '00425A'] |
| duplicate_count | 0 | 無重複 |
| extra_count | 0 | 無母體外代號 |
| invalid_count | 0 | 無 |
| coverage_pct | 99.47% | 373/375 |

**與 coverage.json 對帳**：coverage.json 記載 expected=375, actual=375, valid=375, coverage=100%，但實際檔案只有 373 筆，2 筆缺漏。**coverage.json 數據與實際檔案不一致，標記 NOT VERIFIED。**

### 3.2 etf-holdings 對帳

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 369 | 排除 6 碼（PRE_LISTING/NEW_LISTED_NO_PRICE/NEEDS_REVIEW） |
| actual_count | 372 | `data/etf-holdings.json` holdings 鍵數，372 筆唯一（無重複） |
| valid_count | 371 | 372 - 1 extra(00986B) = 371 在 universe 內 |
| missing_count | 4 | ['00423A', '00425A', '009830', '00993B'] |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| extra_count | 1 | ['00986B'] |
| invalid_count | 0 | 無 |
| coverage_pct | 100.0% | 371/369 → cap 100% |

**與 coverage.json 對帳**：coverage.json 記載 valid=365, duplicate=1, coverage=98.92%。實際分析顯示 valid=371, duplicate=0。**coverage.json 與實際檔案不一致。**

**365 + 4 + 1 + 1 = 371 ≠ 372 (actual)**：1 筆無法對帳。可能原因：coverage.json 的 valid_count 統計口徑與實際檔案不同，或有未列出的額外重複/extra 代號。**標記 NOT VERIFIED。**

### 3.3 tw-etf-fees 對帳

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 375 | 無排除規則 |
| actual_count | 373 | `data/tw-etf-fees.json` funds 鍵數，373 筆唯一（無重複） |
| valid_count | 372 | 373 - 1 extra(00986B) = 372 在 universe 內 |
| missing_count | 3 | ['00423A', '00425A', '00993B'] |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| extra_count | 1 | ['00986B'] |
| invalid_count | 0 | 無 |
| coverage_pct | 99.2% | 372/375 |

**與 coverage.json 對帳**：coverage.json 記載 valid=372 ✓, missing=3 ✓, extra=1 ✓, 但 duplicate=1（實際為 0），coverage=99.2% ✓。**duplicate_count 不一致，標記 PARTIAL。**

**372 + 3 + 1 + 1 = 377 ≠ 373 (actual)**：-4 筆無法對帳。此公式不適用於 fees，因為 valid_count 已經包含了所有在 universe 內的記錄，不應再加 missing。**標記 NOT VERIFIED（公式不適用）。**

### 3.4 etf-nav 對帳

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 369 | 排除 6 碼 |
| actual_count | 375 | `data/etf-nav.json` navs 鍵數，375 筆唯一 |
| valid_count | 369 | 在 eligible set 內的記錄 |
| missing_count | 0 | 無 |
| duplicate_count | 0 | 無重複 |
| extra_count | 6 | universe 內但排除於 eligible 之外的代號 |
| invalid_count | 0 | 無 |
| coverage_pct | 100.0% | 369/369 |

**與 coverage.json 對帳**：coverage.json 記載 expected=369, actual=375, valid=369, coverage=100%。actual_count(375) > expected_count(369) 正常，因為 6 筆在 universe 但排除於 eligible。**extra_codes 列為 []，但實際有 6 筆 universe 內但 eligible-excluded 的代號，標記 PARTIAL。**

**另外 6 筆狀態**：這 6 筆是 universe 中但被排除於 eligible 之外的代號（PRE_LISTING、NEW_LISTED_NO_PRICE、NEEDS_REVIEW），它們有 NAV 資料但不計入 eligible 統計。具體代號需進一步查詢，目前標記 NOT VERIFIED。

### 3.5 分類重疊檢查

| 分類集合 | 與 universe 重疊 | 興 holdings 重疊 | 興 fees 重疊 | 興 nav 重疊 |
|----------|---------------|---------------|-----------|-----------|
| meta (373) | 373 | 372 | 372 | 373 |
| holdings (372) | 371 | - | 371 | 371 |
| fees (373) | 372 | 371 | - | 372 |
| nav (375) | 375 | 371 | 372 | - |

**結論**：各分類集合有重疊，不能直接相加。例如 holdings(372) + fees(373) ≠ 總 ETF 數，因為多個資料集包含相同代號。

---

## 4. 四個 Reader 個別證據 (P1-1 - 維持不變)

四個 Reader 的邏輯結構相似但非完全相同（JS vs Python），業務邏輯一致：新月份檔優先，失敗則 fallback，TW/US 獨立判斷。詳見第二輪報告第 3 節，此處不重複。

---

## 5. Shared Ownership 判斷修正 (P1-1)

### 5.1 三類歸屬定義（維持不變）

| 類別 | 定義 |
|------|------|
| Shared Data Ownership | 資料由多個域共同擁有，任何一個域獨立修改都會影響其他域 |
| Shared Reader/Writer Capability | 程式碼/工具可被多個域使用，但資料本身屬於單一域 |
| Domain-owned Data with Shared Consumers | 資料屬於單一域，但多個域的程式會讀取 |

### 5.2 檔案歸屬重新評估（僅針對 P1-1 要求的三個檔案）

| 檔案 | 資料所有權證據 | 寫入者證據 | 更新流程證據 | 跨市場實際使用者證據 | 歸屬類別 | 狀態 |
|------|--------------|-----------|------------|-------------------|----------|------|
| `data/etf-holdings-history/` | index.json 顯示 "來源為 data/etf-holdings.json 快照累積" | `skills/data/accumulate_etf_holdings_history.py` | 每月一檔，唯一鍵 record_date+etf_code+stock_code | 僅見 TW ETF holdings 相關，無跨市場使用證據 | OWNERSHIP VERIFICATION PENDING | 所有權未完全確認 |
| `data/etf-nav-history/` | 3 個 CSV 檔案 (2026-10, 2026-11, 2026-12)，無 index.json | 未發現明確寫入腳本 | 未確認 | 無跨市場使用證據 | OWNERSHIP VERIFICATION PENDING | 所有權未確認 |
| `data/corporate-actions.json` | meta 顯示 "本檔由每日管線（目前為 skills/data/sanitize_snapshot.py）套用到 data/stocks.json" | `skills/data/sanitize_snapshot.py` | 每日管線套用 | actions 包含 00663L (ETF - 國泰臺灣加權正2) 及股票代號，確實跨市場 | Shared Data Ownership | 跨市場使用已證實 |

### 5.3 關鍵原則修正

- **不能只因多個 Reader 使用同一檔案，就認定為 Shared Data Ownership**。
- `etf-holdings-history/` 和 `etf-nav-history/` 的所有權尚未完全確認，標記 **OWNERSHIP VERIFICATION PENDING**。
- `corporate-actions.json` 的跨市場使用已證實（actions 包含 ETF 和股票代號），可歸類為 Shared Data Ownership。
- `etf-holdings.json`、`etf-nav.json`、`tw-etf-meta.json` 雖被多個 Reader 讀取，但資料所有權屬於 TW ETF 域，應歸類為 "Domain-owned Data with Shared Consumers"，不得擅自移動。

---

## 6. P5-A 啟動條件 A/B 路徑 (P1-2)

### 6.1 tw-etf-info.json 當前狀態

| 項目 | 當前值 | 證據路徑 |
|------|--------|----------|
| status | pending | `data/tw-etf/tw-etf-info.json` line 8 |
| items | [] (空) | `data/tw-etf/tw-etf-info.json` line 11 |
| record_count | 0 | `data/tw-etf/tw-etf-info.json` line 12 |
| source | null | `data/tw-etf/tw-etf-info.json` line 14 |
| last_updated | null | `data/tw-etf/tw-etf-info.json` line 13 |

### 6.2 A/B 路徑決策

**路徑 A：確認需要建立獨立 info 資料集**

| 子條件 | 當前狀態 | 狀態標記 |
|--------|----------|----------|
| 確認官方資料來源 | 未確認：source=null | NOT VERIFIED |
| 確認可用欄位 | 未確認：items=[]，無欄位樣本 | NOT VERIFIED |
| 確認更新機制 | 未確認：無更新機制 | NOT VERIFIED |
| 建立資料後執行驗證 | 未執行：本階段禁止修改程式碼 | NOT APPLICABLE |
| 驗證通過後才啟用 Schema | 未滿足：Schema 為 pending | BLOCKED |

**路徑 B：確認不需要建立獨立 info 資料集**

| 項目 | 內容 | 證據 |
|------|------|------|
| 不建立的理由 | stocks.json 已包含 ETF 基本資訊 (375 筆 security_type='etf' 記錄，含 sym, name, ind, listing_date 等)，建立 tw-etf-info.json 會產生重複資料 | `data/stocks.json` |
| 替代權威資料來源 | stocks.json (security_type='etf') | `data/stocks.json` meta |
| Reader 如何取得資訊 | 現有四個 Reader 已從 stocks.json 或 tw-etf-* 檔案讀取 ETF 資訊 | `scripts/telegram_report.py`, `scripts/database_audit.py`, `skills/data/build_digest.py`, `assets/js/data-client.js` |
| 避免重複資料 | 不建立 tw-etf-info.json 獨立資料集，避免與 stocks.json 重複 | - |

**P5-A 決策**：採用 **路徑 B（不建立獨立 info 資料集）**。stocks.json 已作為 ETF 基本資料的權威來源，建立 tw-etf-info.json 會產生重複。tw-etf-info.json 保留 pending 狀態，不啟用。

### 6.3 P5-A 啟動條件（重新設計）

**P5-A 不得啟動，直到以下條件滿足：**

| # | 前置條件 | 當前狀態 | 狀態標記 |
|---|----------|----------|----------|
| 1 | 總母體統計完成 (universe_count=375) | 已完成 | COMPLETED |
| 2 | ETF 身分確認 | ind='ETF'=0，security_type='etf'=375，身分確認部分 | PARTIAL |
| 3 | 市場分類確認 | market=None for all 375，未分類 | NOT VERIFIED |
| 4 | 異常代號逐筆驗證 | 5 碼已識別，但未完全驗證 | PARTIAL |
| 5 | 母體外資料處理 | 00986B 已識別，處理待定 | PARTIAL |
| 6 | tw-etf-info.json 是否需要獨立資料集 | 路徑 B：不需要 | COMPLETED (決策) |
| 7 | Schema 從 pending 切換為 active | 未滿足，且路徑 B 下不需要 | BLOCKED |

**P5-A 不得將 PARTIAL 誤寫成 COMPLETED。只有全部 COMPLETED 後，才可考慮 P5-A 啟動。**

---

## 7. 母體驗證狀態拆分 (P1-3)

| 驗證項目 | 狀態 | 證據 | 說明 |
|----------|------|------|------|
| 總母體統計 | COMPLETED | `data/stocks.json` security_type='etf' = 375 筆，無重複 | 375 筆 ETF 記錄已確認 |
| ETF 身分確認 | PARTIAL | security_type='etf' 確認 375 筆，但 ind='ETF'=0，yf=None | 身分確認部分，缺少代碼後綴驗證 |
| 市場分類 | NOT VERIFIED | market=None for all 375 ETF 記錄 | 無市場分類資訊 |
| 異常代號逐筆驗證 | PARTIAL | 00423A, 00425A, 009830, 00993B, 00986B 已識別，但未完全驗證 | 5 碼異常原因待進一步確認 |
| 母體外資料處理 | PARTIAL | 00986B 在 holdings/fees 中為 extra，meta/nav 中為 in-universe | 處理方式待定 |

**P5-A 啟動條件**：以上 5 項皆須 COMPLETED，目前僅第 1 項 COMPLETED，其餘皆為 PARTIAL 或 NOT VERIFIED。**P5-A 不得啟動。**

---

## 8. 修正後完整報告（摘要）

本節為修正後的完整報告核心內容，與第二輪報告的差異已在第 1-7 節說明。報告全文見 `P5_TW_ETF_INVENTORY_REPORT.md`（已更新）。

---

## 9. 修改前後差異摘要

| 章節 | 修改內容 |
|------|----------|
| Section 2 | 從單一覆蓋率表修正為五層分母定義 (universe/eligible/actual/valid/missing/duplicate/extra/invalid/coverage_pct) |
| Section 2.2 | 新增各資料集 eligible_count 說明（holdings/nav=369, meta/fees=375） |
| Section 3 | 新增四個資料集逐筆對帳表（meta/holdings/fees/nav） |
| Section 3.5 | 新增分類重疊檢查表 |
| Section 5 | etf-holdings-history/、etf-nav-history/、corporate-actions.json 所有權重新評估，標記 OWNERSHIP VERIFICATION PENDING |
| Section 6 | P5-A 啟動條件從單一條件修正為 A/B 路徑決策，採用路徑 B（不建立獨立 info 資料集） |
| Section 7 | 母體驗證狀態拆分為五項，各標記 COMPLETED/PARTIAL/NOT VERIFIED，禁止 PARTIAL 誤寫為 COMPLETED |
| Section 9 | 未完成項目更新，新增覆蓋率對帳差異說明 |

---

## 10. 尚未完成或無法確認的項目

| # | 項目 | 狀態 | 原因 | 證據路徑 |
|---|------|------|------|----------|
| 1 | stocks.json 中 ETF 與股票詳細欄位對照 | NOT VERIFIED | 僅知 security_type='etf'=375，ind='ETF'=0 | `data/stocks.json` |
| 2 | coverage.json 與實際檔案數據不一致 | NOT VERIFIED | coverage.json valid_count 與實際檔案不符 | `data/coverage.json` vs 實際檔案 |
| 3 | etf-nav 另外 6 筆 eligible-excluded 代號 | NOT VERIFIED | 未列出具體代號 | `data/etf-nav.json` |
| 4 | etf-holdings-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無跨市場使用證據 | `data/etf-holdings-history/index.json` |
| 5 | etf-nav-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無寫入腳本證據 | `data/etf-nav-history/` |
| 6 | tw-etf-info.json 實際資料來源 | NOT VERIFIED | source=null，items=[] | `data/tw-etf/tw-etf-info.json` |
| 7 | P5-A 至 P5-E 實際程式碼修改 | NOT APPLICABLE | 本階段禁止修改程式碼 | - |

---

## 11. 執行限制確認 ✅

| 限制 | 狀態 |
|------|------|
| 僅修改 P5_TW_ETF_INVENTORY_REPORT.md | ✅ 確認 |
| 不修改正式資料、程式碼、Workflow、Schema、Reader/Writer | ✅ 確認 |
| 沿用 PR #223 | ✅ 確認 |
| 不建立新 PR | ✅ 確認 |
| 不修改 main | ✅ 確認 |
| 不執行 P5 實際資料遷移 | ✅ 確認 |
| 不刪除任何舊資料 | ✅ 確認 |
| 不擅自合併 PR | ✅ 確認 |
| PR 維持 Draft | ✅ 確認 |
| 工作目錄乾淨 | ✅ 確認 |

---

## 12. CI/QA 結果

| 項目 | 結果 | 證據 |
|------|------|------|
| 本次修正僅涉及 Markdown 報告 | 無需 CI/QA | - |
| PR #223 為 Draft | CI 未執行 | `gh pr view 223` state=OPEN, isDraft=true |

---

## 13. 最終狀態

| 項目 | 內容 |
|------|------|
| PR 編號 | #223 |
| PR 狀態 | OPEN / Draft |
| 工作分支 | `plan/v2.2-p5-tw-etf-inventory` |
| 分支 HEAD | 待推送後確認 |
| Base SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| PR URL | https://github.com/evanhsia-git/mklab-stock/pull/223 |
| 修改檔案 | `P5_TW_ETF_INVENTORY_REPORT.md` |

**本階段只進行盤點品質修正，不批准 P5 實際遷移。P5-A 啟動條件目前 5 項中僅 1 項 COMPLETED，其餘 PARTIAL/NOT VERIFIED，不得啟動 P5-A。完成後立即停止，等待人工審查。**

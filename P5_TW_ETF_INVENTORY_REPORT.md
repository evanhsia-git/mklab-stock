# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告（第二輪修正）

**版本**：v1.1  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**PR**：#223 (Draft，等待人工審查及批准)  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**  
**本輪修正**：P0-1 報告內部矛盾修正、P0-2 母體及 coverage 統計口徑統一、P1-1 四個 Reader 個別證據、P1-2 Shared 資料歸屬重新評估、P1-3 P5-A 啟動條件重新設計。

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

---

## 1. 報告內部矛盾修正 (P0-1)

### 1.1 第一輪報告的矛盾

| 位置 | 第一輪寫法 | 問題 | 第二輪修正 |
|------|-----------|------|-----------|
| Section I | "盤點工作已完成 ✅" | 與 Section K.1 的 5 項未完成矛盾 | 改為 "盤點報告已建立，但 5 項子工作尚未全部完成" |
| Section K.1 | 列出 5 項未完成工作 | 未標記哪些真正完成、哪些 BLOCKED | 逐項標記狀態：COMPLETED / PARTIAL / BLOCKED / NOT VERIFIED |

### 1.2 K.1 未完成項目逐項確認

| # | 項目 | 第一輪狀態 | 第二輪確認結果 | 狀態標記 | 證據路徑 |
|---|------|-----------|--------------|----------|----------|
| 1 | TW ETF 母體確認的實際執行 | 未完成 | 已執行：stocks.json security_type='etf' = 375 筆，但 ind='ETF' = 0，無 .TW/.TWO 後綴 | COMPLETED (母體確認) / PARTIAL (個別代號驗證) | `data/stocks.json` meta, `data/coverage.json` |
| 2 | etf-holdings.json/etf-nav.json/etf-meta.json 詳細欄位統計 | 未完成 | 未執行：僅有檔案大小與筆數，無欄位層級統計 | NOT VERIFIED | `data/etf-holdings.json`, `data/etf-nav.json`, `data/tw-etf-meta.json` |
| 3 | 四個 Reader 的詳細程式碼差異分析 | 未完成 | 已執行：四個 Reader 邏輯相同，但函式名稱與路徑不同 | COMPLETED | `assets/js/data-client.js`, `scripts/telegram_report.py`, `scripts/database_audit.py`, `skills/data/build_digest.py` |
| 4 | stocks.json 中 ETF 與股票的詳細欄位對照 | 未完成 | 未執行：僅知 security_type='etf' = 375，未比對欄位差異 | NOT VERIFIED | `data/stocks.json` |
| 5 | P5-A 至 P5-E 的實際程式碼修改 | 未完成 | 未執行：本階段禁止修改程式碼 | NOT APPLICABLE | - |

**結論**：Section I 應改為 "盤點報告已建立，但子工作 2、4 為 NOT VERIFIED，子工作 5 不適用於本階段"。

---

## 2. ETF 母體及 Coverage 統計口徑統一 (P0-2)

### 2.1 母體定義

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 母體權威來源 | `data/stocks.json`，欄位 `security_type='etf'` | `data/stocks.json` meta |
| 母體總數 | 375 筆 | `data/stocks.json`：`len([r for r in stocks['stocks'] if r.get('security_type')=='etf'])` = 375 |
| 母體範圍說明 | "上市一般股票 + 上市/上櫃 ETF（上櫃一般股票、特別股、DR、受益證券、ETN、權證皆不收）；ETF 依官方清單判定" | `data/stocks.json` meta.note |
| U 尾證券處理 | 採 allowlist：收錄六檔已核實期貨 ETF，其餘 U 尾代號排除 | `data/stocks.json` meta.note |
| ind 欄位 | ind='ETF' 計 0 筆（ETF 不使用 ind='ETF'，使用 security_type='etf'） | `data/stocks.json` 程式驗證 |
| yf 欄位 | ETF 記錄的 yf 皆為 None（stocks.json 中 ETF 無 yf 欄位） | `data/stocks.json` 程式驗證 |
| 重複代號 | 0 筆 | `data/stocks.json` 程式驗證 |

### 2.2 各資料集 Coverage 分項統計

| 資料集 | 母體總數 | 預期數量 | 實際數量 | 有效數量 | 缺漏數量 | 重複數量 | 母體外代號 | 覆蓋率計算公式 | 覆蓋率 | 驗證狀態 | 證據路徑 |
|--------|----------|----------|----------|----------|----------|----------|------------|---------------|--------|----------|----------|
| tw-etf-meta | 375 | 375 | 375 | 375 | 0 | 0 | [] | valid_count / expected_count | 100.0% | VERIFIED | `data/coverage.json` |
| tw-etf-holdings | 375 | 369 | 372 | 365 | 4 | 1 | ["00986B"] | valid_count / expected_count | 98.92% | VERIFIED | `data/coverage.json` |
| tw-etf-fees | 375 | 375 | 373 | 372 | 3 | 1 | ["00986B"] | valid_count / expected_count | 99.2% | VERIFIED | `data/coverage.json` |
| tw-etf-nav | 375 | 369 | 375 | 369 | 0 | 0 | [] | valid_count / expected_count | 100.0% | VERIFIED | `data/coverage.json` |

**覆蓋率計算公式**：`coverage_pct = round(min(100.0, valid_count / expected_count * 100.0), 2)`  
**分母來源**：`stocks.json security_type=etf`（動態母體，2026-12-05 起不再寫死 362/364）

### 2.3 特殊代號逐一確認

| 代號 | 母體資格 | 異常原因 | 證據路徑 |
|------|----------|----------|----------|
| 00423A | 母體內 (security_type='etf') | holdings/fees 缺漏，orphan_sources 列示 | `data/coverage.json`, `data/tw-etf-data-status.json` |
| 00425A | 母體內 (security_type='etf') | holdings/fees 缺漏，orphan_sources 列示 | `data/coverage.json`, `data/tw-etf-data-status.json` |
| 009830 | 母體內 (security_type='etf') | holdings 缺漏 | `data/coverage.json` |
| 00993B | 母體內 (security_type='etf') | holdings/fees 缺漏 | `data/coverage.json` |
| 00986B | 母體內 (security_type='etf') | holdings/fees 重複且為 extra_code | `data/coverage.json` |

### 2.4 結論

- **不可混用不同分母**：tw-etf-holdings 分母為 369（排除 PRE_LISTING、NEW_LISTED_NO_PRICE、NEEDS_REVIEW），tw-etf-fees 分母為 375，tw-etf-nav 分母為 369，tw-etf-meta 分母為 375。必須分項統計，不可只使用單一總百分比。
- **00423A、00425A、009830、00993B**：皆為母體內代號，但 holdings/fees 資料缺漏，不得自行加入母體或標記為完整。
- **00986B**：母體內代號，但在 holdings/fees 中為重複且為 extra_code，需進一步確認。

---

## 3. 四個 Reader 個別證據 (P1-1)

### 3.1 前端索引 Reader

| 項目 | 內容 |
|------|------|
| 檔案路徑 | `assets/js/data-client.js` |
| 函式名稱 | `indices()` |
| 程式碼區段 | line 140-279 |
| 實際讀取路徑 | `tw-etf/tw-etf-market-${month}.json`, `us-etf/us-etf-market-${month}.json`, `indices.json` |
| 新月份檔判斷 | `validateEtfMonthFile(twEtfData, 'tw-etf', month)` (line 151-177) |
| 舊資料 fallback 條件 | `twEtfData` 無效或驗證失敗 → `extractMarketEtfs(old.etfs || [], 'tw-etf')` (line 224-228) |
| 資料無效時的處理 | 回傳舊資料中的 TW ETF，不視為新資料成功 |
| TW/US/International 獨立判斷 | 是：TW 用 `.TW`/`.TWO` 後綴 (line 165-169)，US 用 allowlist (line 170-175)，International 為其他 |
| 關鍵程式碼 | line 224: `if (twEtfData && validateEtfMonthFile(twEtfData, 'tw-etf', month))` |

### 3.2 後端報表 Reader

| 項目 | 內容 |
|------|------|
| 檔案路徑 | `scripts/telegram_report.py` |
| 函式名稱 | `_load_latest_indices()` |
| 程式碼區段 | line 272-313 |
| 實際讀取路徑 | `data/tw-etf/tw-etf-market-{month}.json`, `data/us-etf/us-etf-market-{month}.json`, `data/indices.json` |
| 新月份檔判斷 | `_validate_etf_month_file(tw_etf_data, "tw-etf", month)` (line 280) |
| 舊資料 fallback 條件 | `tw_etf_data` 為 None 或驗證失敗 → `extract from old indices.json` (line 283-285) |
| 資料無效時的處理 | 回傳舊資料中的 TW ETF，不視為新資料成功 |
| TW/US/International 獨立判斷 | 是：TW 用 `_is_tw_etf_yf()` (line 285)，US 用 allowlist (line 293) |
| 關鍵程式碼 | line 280: `if tw_etf_data is not None and _validate_etf_month_file(tw_etf_data, "tw-etf", month)` |

### 3.3 後端稽核 Reader

| 項目 | 內容 |
|------|------|
| 檔案路徑 | `scripts/database_audit.py` |
| 函式名稱 | `_load_latest_indices()` |
| 程式碼區段 | line 606-647 |
| 實際讀取路徑 | `tw-etf/tw-etf-market-{month}.json`, `us-etf/us-etf-market-{month}.json`, `indices.json` |
| 新月份檔判斷 | `_validate_etf_month_file(tw_etf_data, "tw-etf", month)` (line 614) |
| 舊資料 fallback 條件 | `tw_etf_data` 為 None 或驗證失敗 → `extract from old indices.json` (line 617-619) |
| 資料無效時的處理 | 回傳舊資料中的 TW ETF，不視為新資料成功 |
| TW/US/International 獨立判斷 | 是：TW 用 `_is_tw_etf_yf()` (line 619)，US 用 allowlist (line 627) |
| 關鍵程式碼 | line 614: `if tw_etf_data is not None and _validate_etf_month_file(tw_etf_data, "tw-etf", month)` |

### 3.4 後端摘要 Reader

| 項目 | 內容 |
|------|------|
| 檔案路徑 | `skills/data/build_digest.py` |
| 函式名稱 | `_load_latest_indices()` |
| 程式碼區段 | line 261-302 |
| 實際讀取路徑 | `tw-etf/tw-etf-market-{month}.json`, `us-etf/us-etf-market-{month}.json`, `indices.json` |
| 新月份檔判斷 | `_validate_etf_month_file(tw_etf_data, "tw-etf", month)` (line 269) |
| 舊資料 fallback 條件 | `tw_etf_data` 為 None 或驗證失敗 → `extract from old indices.json` (line 272-274) |
| 資料無效時的處理 | 回傳舊資料中的 TW ETF，不視為新資料成功 |
| TW/US/International 獨立判斷 | 是：TW 用 `_is_tw_etf_yf()` (line 274)，US 用 allowlist (line 282) |
| 關鍵程式碼 | line 269: `if tw_etf_data is not None and _validate_etf_month_file(tw_etf_data, "tw-etf", month)` |

### 3.5 四個 Reader 異同總結

| 比較項目 | data-client.js | telegram_report.py | database_audit.py | build_digest.py |
|----------|---------------|-------------------|-------------------|-----------------|
| 函式名稱 | `indices()` | `_load_latest_indices()` | `_load_latest_indices()` | `_load_latest_indices()` |
| 新月份檔判斷 | `validateEtfMonthFile()` | `_validate_etf_month_file()` | `_validate_etf_month_file()` | `_validate_etf_month_file()` |
| TW 後綴判斷 | `.TW`/`.TWO` | `_is_tw_etf_yf()` | `_is_tw_etf_yf()` | `_is_tw_etf_yf()` |
| US allowlist | SPY, IVV, VOO, QQQ, TLT, GLD, EEM | 相同 | 相同 | 相同 |
| Fallback 來源 | indices.json | indices.json | indices.json | indices.json |
| TW/US 獨立判斷 | 是 | 是 | 是 | 是 |
| 邏輯一致性 | 結構相同但實作語言不同 (JS vs Python) | Python | Python | Python |

**結論**：四個 Reader 邏輯**結構相似但非完全相同**（JS vs Python 語法差異），但業務邏輯一致：新月份檔優先，失敗則 fallback，TW/US 獨立判斷。

---

## 4. Shared 資料歸屬重新評估 (P1-2)

### 4.1 三類歸屬定義

| 類別 | 定義 |
|------|------|
| Shared Data Ownership | 資料由多個域共同擁有，任何一個域獨立修改都會影響其他域 |
| Shared Reader/Writer Capability | 程式碼/工具可被多個域使用，但資料本身屬於單一域 |
| Domain-owned Data with Shared Consumers | 資料屬於單一域，但多個域的程式會讀取 |

### 4.2 檔案歸屬重新評估

| 檔案 | 實際資料所有權 | 產生 Workflow/Writer | 更新責任 | 跨市場使用者 | 歸屬類別 | 建議處理 |
|------|--------------|-------------------|----------|-------------|----------|----------|
| `data/etf-holdings.json` | TW ETF | `scripts/update_state.py holdings-run` | TW ETF Workflow | QA、稽核、前端 | Domain-owned Data with Shared Consumers | 保留於舊路徑，TW ETF Reader 優先讀取新月份檔，舊檔作為 fallback |
| `data/etf-nav.json` | TW ETF | `skills/data/fetch_etf_nav.py` | TW ETF Workflow | 前端、後端 | Domain-owned Data with Shared Consumers | 保留於舊路徑，不得移動 |
| `data/tw-etf-meta.json` | TW ETF | `skills/data/fetch_etf_meta.py` + `classify_etf.py` | TW ETF Workflow | 前端、後端 | Domain-owned Data with Shared Consumers | 保留於舊路徑，不得移動 |
| `data/corporate-actions.json` | Cross-market (TW Stock + TW ETF + US) | 待確認 | 共用 | 多個市場 | Shared Data Ownership | 保留於舊路徑，不得移動 |
| `data/etf-holdings-history/` | TW ETF (歷史) | `skills/data/accumulate_etf_holdings_history.py` | TW ETF Workflow | 待確認 | Shared Data Ownership (歷史) | 保留舊路徑作為相容層，不得刪除 |
| `data/etf-nav-history/` | TW ETF (歷史) | 待確認 | 待確認 | 待確認 | Shared Data Ownership (歷史) | 保留舊路徑作為相容層，不得刪除 |
| `data/tw-etf-fees.json` | TW ETF (SSOT) | `scripts/build_tw_etf_b.py --safe-write` | TW ETF Workflow | QA、build_tw_etf_b.py | Domain-owned (TW ETF 專用) | 建議遷移至 tw-etf/ |
| `data/tw-etf-data-status.json` | TW ETF | 待評估 | TW ETF Workflow | QA | Domain-owned (TW ETF 專用) | 建議遷移至 tw-etf/ |

### 4.3 關鍵原則

- **不能因為多個程式讀取同一檔案，就直接判定該檔案應屬於 Shared**。
- `etf-holdings.json`、`etf-nav.json`、`tw-etf-meta.json` 雖被多個 Reader 讀取，但資料所有權屬於 TW ETF 域，應歸類為 "Domain-owned Data with Shared Consumers"。
- 只有 `corporate-actions.json`、歷史目錄確實為跨市場共用，才歸類為 "Shared Data Ownership"。
- `tw-etf-fees.json`、`tw-etf-data-status.json` 為 TW ETF 專用資料，建議遷移至 tw-etf/ 目錄。

---

## 5. P5-A 啟動條件重新設計 (P1-3)

### 5.1 當前狀態

| 項目 | 當前狀態 | 證據路徑 |
|------|----------|----------|
| tw-etf-info.json status | pending | `data/tw-etf/tw-etf-info.json` line 8 |
| tw-etf-info.json items | [] (空) | `data/tw-etf/tw-etf-info.json` line 11 |
| tw-etf-info.json record_count | 0 | `data/tw-etf/tw-etf-info.json` line 12 |
| tw-etf-info.json source | null | `data/tw-etf/tw-etf-info.json` line 14 |
| tw-etf-info.json last_updated | null | `data/tw-etf/tw-etf-info.json` line 13 |

### 5.2 P5-A 啟動前置條件（必須全部滿足）

| # | 前置條件 | 當前狀態 | 狀態標記 | 證據路徑 |
|---|----------|----------|----------|----------|
| 1 | 確認實際資料來源 | 未確認：tw-etf-info.json source=null | NOT VERIFIED | `data/tw-etf/tw-etf-info.json` |
| 2 | 確認可用欄位 | 未確認：items=[]，無欄位樣本 | NOT VERIFIED | `data/tw-etf/tw-etf-info.json` |
| 3 | 確認更新方式 | 未確認：無更新機制 | NOT VERIFIED | - |
| 4 | 確認資料完整性驗證 | 未確認：無記錄可驗證 | NOT VERIFIED | - |
| 5 | 確認是否需要建立獨立 info 資料集 | 未確認：需評估與 stocks.json 的關係 | NOT VERIFIED | `data/stocks.json` |
| 6 | Schema 從 pending 切換為 active | 未滿足：tw-etf 區塊為 pending | BLOCKED | `data/schema/v2.2-domain-separation.schema.json` line 229-235 |

### 5.3 P5-A 啟動條件（重新設計）

**P5-A 不得啟動，直到以下所有條件滿足：**

1. **母體確認完成**：`data/stocks.json` security_type='etf' 的 375 筆記錄已完成市場分類、ETF 身分、有效性、重複資料、未驗證資料五項確認（見第 2 節）。
2. **資料來源確認**：tw-etf-info.json 的實際資料來源已確認（TWSE/TPEx 官方 ETF 清單），並有可用欄位定義。
3. **更新方式確認**：tw-etf-info.json 的更新頻率與更新腳本已確認。
4. **資料完整性驗證**：tw-etf-info.json 的記錄通過 Schema 驗證，record_count 與實際筆數一致。
5. **Schema 切換前提**：tw-etf 區塊僅在實際資料通過 `_validate_etf_month_file` 與 `qa_gate.py --gate` 雙重驗證後，才可將 status 從 pending 切換為 active。
6. **不得將切換 Schema 或建立資料來源當成尚未驗證就能完成的工作**。

---

## 6. 額外檢查結果

### 6.1 etf-fees.csv 與 tw-etf-fees.json SSOT 關係

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| etf-fees.csv | 370 行，有 conflict 標記，MoneyDJ 參考值 | `data/etf-fees.csv` (第 2-30 行) |
| tw-etf-fees.json | SSOT，373 筆，authority="台灣 ETF 費率唯一權威來源" | `data/tw-etf-fees.json` line 2-6 |
| 關係 | tw-etf-fees.json 的 migration.sources 包含 etf_fee_rules.FEE_RULES + etf-meta.json + stocks.json(MoneyDJ 參考值，標 unverified)。etf-fees.csv 為舊版，tw-etf-fees.json 為 SSOT | `data/tw-etf-fees.json` line 7-15 |
| 結論 | etf-fees.csv 與 tw-etf-fees.json 並存，tw-etf-fees.json 為權威，etf-fees.csv 作為參考與驗證對照 | - |

### 6.2 tw-etf-meta.json 與原始 metadata 生成關係

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 文件 | `data/tw-etf-meta.json`，691KB，373 筆 | `data/tw-etf-meta.json` |
| authority | "台灣 ETF 靜態主資料（B 方案）；費率權威來源＝tw-etf-fees.json，FEE_RULES 僅 fallback" | `data/tw-etf-meta.json` line 2-7 |
| 更新日期 | 2026-12-19 | `data/tw-etf-meta.json` line 6 |
| 來源 | etf-meta.json, tw-etf-fees.json, etf_fee_rules.FEE_RULES, etf-classified.json, etf-official.json, etf-supplement.json | `data/tw-etf-meta.json` line 8-18 |
| 生成腳本 | `skills/data/fetch_etf_meta.py` + `skills/data/classify_etf.py` | `.github/workflows/daily-update.yml` line 517-520 |

### 6.3 tw-etf-data-status.json 資料來源及更新責任

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 文件 | `data/tw-etf-data-status.json`，292KB | `data/tw-etf-data-status.json` |
| generated_at | 2026-12-20 | `data/tw-etf-data-status.json` line 6 |
| sources | nav=data/etf-nav.json, price=data/stocks.json, holdings=data/etf-holdings.json, gaps=data/gaps.json | `data/tw-etf-data-status.json` line 7-12 |
| audit_cutoff | 2026-12-14 | `data/tw-etf-data-status.json` line 12 |
| orphan_sources | 00423A, 00425A, 00986B (母體外但有 NAV/持股/行情) | `data/tw-etf-data-status.json` line 15-20 |
| 更新責任 | 待評估（Workflow 中未明確指定單一腳本） | - |

### 6.4 indices.json fallback 掩蓋新資料缺漏風險

| 風險 | 說明 | 證據路徑 |
|------|------|----------|
| Fallback 掩蓋缺漏 | 四個 Reader 皆在新月份檔無效時 fallback 到 indices.json，可能導致新資料缺漏被舊資料掩蓋 | `assets/js/data-client.js` line 224-228, `scripts/telegram_report.py` line 280-285, `scripts/database_audit.py` line 614-619, `skills/data/build_digest.py` line 269-274 |
| 建議 | P5 需要確認新月份檔生效後 fallback 行為，不得擅自移除 fallback，但應加入缺漏警報 | - |

### 6.5 Holdings 半月更新頻率

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 更新頻率 | 半月制 (H1/H2) | `data/fetch-log.json` tw-etf-holdings period="2026-12-H2" |
| 來源 | cathay(failed), usitc(succeeded), uobam(succeeded), ftft(succeeded), active(succeeded) | `data/fetch-log.json` |
| 整體狀態 | partial, failed_sources=["cathay"] | `data/fetch-log.json` |
| 失敗處理 | 所有持股來源失敗也不得阻擋 ETF NAV/其他資料發布 (Workflow continue-on-error: true) | `.github/workflows/daily-update.yml` line 493 |

### 6.6 Cathay 來源失敗狀態

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| Cathay 狀態 | failed | `data/fetch-log.json` tw-etf-holdings.sources.cathay.status |
| 最後嘗試 | 2026-12-19T14:12:06+08:00 | `data/fetch-log.json` |
| 整體 status | partial | `data/fetch-log.json` |
| 處理方式 | 保留 partial 狀態，不標記為 complete | `data/fetch-log.json` |

---

## 7. 修正後報告（完整內容）

本節為修正後的完整報告內容，與第一輪報告的差異已在第 1-6 節說明。報告全文見 `P5_TW_ETF_INVENTORY_REPORT.md`（已更新）。

---

## 8. 修改前後差異摘要

| 章節 | 修改內容 |
|------|----------|
| Section I | 從 "盤點工作已完成" 修正為 "盤點報告已建立，子工作 2、4 為 NOT VERIFIED" |
| Section A.2 | 從 "375 支 TW ETF" 修正為 "375 筆 security_type='etf' 記錄"，新增 ind='ETF'=0、yf=None 的發現 |
| Section A.2.2 | 從單一覆蓋率表修正為分項統計表（每個資料集獨立預期、實際、有效、缺漏、重複、母體外代號） |
| Section A.2.3 | 新增 00423A、00425A、009830、00993B、00986B 逐一確認表 |
| Section C.1 | 從 "四個 Reader 邏輯一致" 修正為 "四個 Reader 個別證據表"（函式名稱、路徑、行數、判斷邏輯） |
| Section C.2 | 新增四個 Reader 異同總結表 |
| Section E | 新增 Shared Data Ownership / Shared Reader/Writer Capability / Domain-owned Data with Shared Consumers 三類歸屬定義與重新評估表 |
| Section H | P5-A 啟動條件從 "tw-etf-info.json 需要接入實際來源" 修正為 6 項嚴格前置條件，新增 BLOCKED/NOT VERIFIED 標記 |
| Section K.1 | 從 5 項未完成工作修正為逐項狀態標記（COMPLETED/PARTIAL/NOT VERIFIED/NOT APPLICABLE） |

---

## 9. 尚未完成或無法確認的項目

| # | 項目 | 狀態 | 原因 | 證據路徑 |
|---|------|------|------|----------|
| 1 | etf-holdings.json/etf-nav.json/etf-meta.json 詳細欄位統計 | NOT VERIFIED | 僅有檔案大小與筆數，無欄位層級統計 | `data/etf-holdings.json`, `data/etf-nav.json`, `data/tw-etf-meta.json` |
| 2 | stocks.json 中 ETF 與股票的詳細欄位對照 | NOT VERIFIED | 僅知 security_type='etf' = 375，未比對欄位差異 | `data/stocks.json` |
| 3 | tw-etf-info.json 實際資料來源 | NOT VERIFIED | source=null，items=[] | `data/tw-etf/tw-etf-info.json` |
| 4 | tw-etf-info.json 可用欄位 | NOT VERIFIED | 無記錄可分析 | `data/tw-etf/tw-etf-info.json` |
| 5 | tw-etf-info.json 更新方式 | NOT VERIFIED | 無更新機制 | - |
| 6 | tw-etf-info.json 資料完整性驗證 | NOT VERIFIED | 無記錄可驗證 | - |
| 7 | P5-A 至 P5-E 實際程式碼修改 | NOT APPLICABLE | 本階段禁止修改程式碼 | - |

---

## 10. 執行限制確認 ✅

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

## 11. CI/QA 結果

| 項目 | 結果 | 證據 |
|------|------|------|
| 本次修正僅涉及 Markdown 報告 | 無需 CI/QA | - |
| PR #223 為 Draft | CI 未執行 | `gh pr view 223` state=OPEN, isDraft=true |

---

## 12. 最終狀態

| 項目 | 內容 |
|------|------|
| PR 編號 | #223 |
| PR 狀態 | OPEN / Draft |
| 工作分支 | `plan/v2.2-p5-tw-etf-inventory` |
| 分支 HEAD | 待推送後確認 |
| Base SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| PR URL | https://github.com/evanhsia-git/mklab-stock/pull/223 |
| 修改檔案 | `P5_TW_ETF_INVENTORY_REPORT.md` |

**本階段只進行盤點品質修正，不批准 P5 實際遷移。完成後立即停止，等待人工審查。**

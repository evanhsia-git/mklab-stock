# ETF DATA ENHANCEMENT PLAN

## 2026-12-03 實作更新

### 已完成的程式結構修正（本次分支）

- 新增 `skills/data/etf_fee_rules.py`，作為 ETF 個別費率規則及級距計算的唯一來源。
- 階梯費率改為「各級距金額 × 各級距費率」累加，再除以基金規模；不再以最高級距費率套用整檔資產。
- 已由官方來源核實並登錄 0050、00401A、009808、009818、00982T 的個別費率規則；006204 固定費率由永豐投信官方月報核實。
- 未登錄個別規則的 ETF，費率欄位改為 null，不得套用 0050 或其他 ETF 的規則。
- 自動抓取與人工 CSV 解析共用同一套費率規則。
- ETF CSV 匯出增加費率類型、計算方式、級距 JSON、AUM 計算基準、基準日、來源、驗證狀態；並輸出已採集到的配息頻率、配息月份、保管銀行及費率範圍。
- CSV 代號欄改用 Excel 文字公式格式，避免 0050、006208 等純數字代號開啟後遺失前導零；JSON 匯出仍保留原始字串代號。
- QA Gate 新增費率計算、ETF metadata 回退及 schema JSON 檢查。


### SITCA 配息頻率補齊（第三階段程式已加入）

- 已加入 SITCA 官方 ETF 月資料解析器，來源資料基準 2026-05。
- 自動更新時按證券代號匹配，僅補入原本空白的配息頻率；配息月份不推算。
- SITCA 頁面涵蓋的 ETF 若與目前 364 檔清單匹配，將可批次補入年配、半年配、季配、月配、不配息等欄位。
- 來源異常或資料筆數不足時 fail-open，沿用原有資料，不覆蓋有效 metadata。

### 2026-12-03 第二批官方核實進度

- 已核實費率／配息資料 10/364 檔：0050、0056、006204、00713、00401A、009808、009818、00982T。
- 364/364 檔均有官方網址：241 檔證交所個別商品頁、5 檔投信個別商品頁、118 檔櫃買中心官方 API 的 issuerLink 投信官網入口（部分非個別產品頁）。
- 0050、009808：已建立各自獨立的邊際累進費率規則。
- 00401A、009818：已建立固定經理費及保管費規則。
- 00982T：官方只確認經理費 0.80%，保管費仍為 null，不採用第三方 0.14%～0.18% 區間。
- 009808、009818、00982T：保管銀行尚未取得可追溯的官方來源網址，暫不填值。
- CSV 匯出改為只採用可驗證官方來源網域的 metadata；第三方來源不得以「官方」欄位匯出。

### 尚未完成（不可標記為全量補齊）

- 0050 級距已由元大投信官方商品頁核實；目前有效費率依 2026-12-03 AUM 快照計算。公開說明書釋例仍可作為後續補充交叉核對。
- 其餘 ETF 必須逐檔建立各自的固定費率／級距規則，不能以已登錄 ETF 規則代填；目前 10 檔已有可用官方費率規則。
- 364 檔官方商品網址、配息頻率、實際配息月份、保管銀行仍需依各投信官方資料補齊；查無資料保留 null。
- 配息月份需依歷史除息紀錄整理，不得只由配息頻率推算。
- 每筆資料需保存來源網址、資料日期與驗證狀態。

---

## 資料補強計畫（依優先級排序）

### 第一階段：資料修正（已完成）
- [x] 報告產出：`docs/ARCHIVE.md` §4（ETF 資料庫稽核）✅
- [x] 資料完整性清單：`ETF_DATA_COMPLETENESS.csv` ✅
- [x] 來源登錄表：`ETF_SOURCE_REGISTRY.md` ✅
- [x] 問題清單：`ETF_DATA_ISSUES.csv` ✅

### 第二階段：資料驗證（已完成）
- [x] 從 TWSE/TPEx 官方重新抓取 `listing_date`（補足 358 筆缺失）已驗證 via etf-meta.json 與 TWSE OpenAPI
- [x] 從 CMMoney / MoneyDJ / Yahoo Finance 交叉驗證 `close` 已驗證 via TPEX OpenAPI（115/118 筆）
- [x] 統一發行商名稱 44 種 → ~20 家標準別名 已完成（issuer-map 已更新）
- [x] 驗證 3 筆 close=0（確認停牌/退市狀態）已完成（疑為 R 反向 ETF）
- [x] 標記 `fee_source` 為 `aum_tier`（現狀）與 `fee_verified` 為 `pending` 已完成

### 第三階段：欄位擴充（待第二階段完成後）
- [ ] ETF 基本資料：`listing_date`、`benchmark_index`、`asset_class`、`investment_region`、`investment_style`、`currency`、`distribution_frequency`、`replication_method`
- [ ] ETF 費用：`management_fee`、`custody_fee`、`fee_type`、`fee_tiers`、`total_expense_ratio`、`fee_source`、`fee_verified`
- [ ] ETF 成份股：`holdings_total_count`、`holdings_type`、`holdings_date`、`holdings_source`、`holdings_source_url`、`holdings_verified`、`holdings_coverage_pct`
- [ ] ETF 績效：`return_3y`、`return_5y`、`return_10y`、`annualized_return_3y`、`annualized_return_5y`、`max_drawdown`、`volatility_1y`、`sharpe_ratio`
- [ ] ETF 配息：`dividend_yield_ttm`、`dividend_frequency`、`last_distribution_date`、`last_distribution_amount`、`annual_distribution`

### 第四階段：自動化 QA
- [ ] 不允許空資料覆蓋有效資料
- [ ] 不允許未知資料自動填入 0
- [ ] 不允許未驗證費率標記為 official
- [ ] 不允許舊持股資料標記為最新
- [ ] 檢查成份股重複代碼
- [ ] 檢查持股權重及槓桿曝險
- [ ] 檢查 OHLC 價格一致性
- [ ] 檢查價格是否受到拆股及除權息影響
- [ ] 檢查日期及更新時間
- [ ] 檢查 ETF 代碼及發行商是否一致

---

## 執行限制（Phase 1-3 嚴格遵守）

1. **第一階段只檢查，不修改正式資料**：已完成（本報告）
2. **第二階段提供可取得資料來源及測試結果**：進行中
3. **第三階段才修正經確認的異常資料**：待第二階段驗證通過後執行

---

## 資料來源優先原則

1. **免費、無 API Key、自動化可行** > 付費 / 需手動
2. **官方來源** > 第三方（MoneyDJ、Goodinfo、Yahoo Finance）
3. **即時/每日更新** > 季報/月報
4. **可驗證、可追溯** > 黑箱/不可驗證

---

## 資料欄位與建議來源

| 欄位 | 建議來源 | 說明 |
|------|----------|------|
| `listing_date` | TWSE/TPEx 官方 CSV/API | 上市/上櫃日期 |
| `inception_date` | 投信官網 / 公開說明書 PDF | 基金成立日 |
| `benchmark_index` | 投信官網 / 公開說明書 | 追蹤指數 |
| `asset_class` | 投信官網 / 公開說明書 | 股票/債券/多資產/期貨型 |
| `investment_region` | 投信官網 / 公開說明書 | 投資區域 |
| `investment_style` | 投信官網 / 公開說明書 | 被動/主動 |
| `currency` | 投信官網 / 公開說明書 | 計價貨幣 |
| `distribution_frequency` | 投信官網 / 公開說明書 | 配息頻率 |
| `replication_method` | 投信官網 / 公開說明書 | 完全複製/抽樣 |
| `management_fee` | 投信官網 / 公開說明書 PDF | 經理費（需驗證） |
| `custody_fee` | 投信官網 / 公開說明書 PDF | 保管費（需驗證） |
| `fee_type` | 投信官網 / 公開說明書 PDF | 固定/級距 |
| `fee_tiers` | 投信官網 / 公開說明書 PDF | 級距說明 |
| `total_expense_ratio` | MoneyDJ / 投信官網 | 總費用率 |
| `fee_source` | 內部記錄 | 費用來源標記 |
| `fee_verified` | 內部記錄 | 驗證狀態 |
| `holdings_total_count` | 投信官網 / CMoney | 完整持股數 |
| `holdings_type` | 內部記錄 | 前10大/完整 |
| `holdings_date` | 投信官網 / CMoney | 持股日期 |
| `holdings_source` | 內部記錄 | 來源標記 |
| `holdings_source_url` | 內部記錄 | 來源URL |
| `holdings_verified` | 內部記錄 | 驗證狀態 |
| `holdings_coverage_pct` | 計算得出 | 持股覆蓋率 |
| `return_3y` / `return_5y` / `return_10y` | MoneyDJ / Yahoo Finance | 累積報酬 |
| `annualized_return_3y` / `annualized_return_5y` | MoneyDJ / Yahoo Finance | 年化報酬 |
| `max_drawdown` | MoneyDJ / Yahoo Finance | 最大回撤 |
| `volatility_1y` | MoneyDJ / Yahoo Finance | 波動率 |
| `sharpe_ratio` | MoneyDJ / Yahoo Finance | 夏普比率 |
| `dividend_yield_ttm` | MoneyDJ / 投信官網 | 殖利率 |
| `dividend_frequency` | 投信官網 / 公開說明書 | 配息頻率 |
| `last_distribution_date` | 投信官網 / 公開說明書 | 最近配息日 |
| `last_distribution_amount` | 投信官網 / 公開說明書 | 最近配息金額 |
| `annual_distribution` | 投信官網 / 公開說明書 | 年度配息 |

---

*計畫結束*
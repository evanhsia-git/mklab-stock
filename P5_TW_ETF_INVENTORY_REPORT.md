# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告

**版本**：v1.0  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**狀態**：Draft，等待人工審查及批准  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**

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

---

## A. TW ETF 母體確認

### A.1 權威來源

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 權威母體 | `data/stocks.json` | `data/stocks.json` meta: count=1468, sources: TWSE 1349 + TPEX 119 |
| ETF 範圍說明 | "上市一般股票 + 上市/上櫃 ETF（上櫃一般股票、特別股、DR、受益證券、ETN、權證皆不收）；ETF 依官方清單判定" | `data/stocks.json` meta.note |
| U 尾證券處理 | 採 allowlist：收錄六檔已核實期貨 ETF，其餘 U 尾代號排除 | `data/stocks.json` meta.note |

### A.2 實際有效 ETF 數量統計

| 資料集 | 預期筆數 | 實際筆數 | 有效筆數 | 缺漏 | 重複 | 覆蓋率 | 驗證狀態 | 證據路徑 |
|--------|----------|----------|----------|------|------|--------|----------|----------|
| tw-etf-meta | 375 | 375 | 375 | 0 | 0 | 100.0% | VERIFIED | `data/coverage.json` |
| tw-etf-holdings | 369 | 372 | 365 | 4 | 1 | 98.92% | VERIFIED | `data/coverage.json` |
| tw-etf-fees | 375 | 373 | 372 | 3 | 1 | 99.2% | VERIFIED | `data/coverage.json` |
| tw-etf-nav | 369 | 375 | 369 | 0 | 0 | 100.0% | VERIFIED | `data/coverage.json` |

**缺漏代號**：00423A, 00425A, 009830, 00993B (holdings)；00423A, 00425A, 00993B (fees)  
**重複代號**：00986B (holdings, fees)  
**額外代號**：00986B (holdings, fees)  
**母體外但有 NAV/持股/行情**：00423A, 00425A, 00986B (`data/tw-etf-data-status.json` orphan_sources)

### A.3 異常代號與狀態

| 代號 | 狀態 | 說明 | 證據路徑 |
|------|------|------|----------|
| 00423A | 待確認 | 官方已上市但未進入 etf-meta.json 篩選器，為暫時分類登錄 | `data/reference/etf-classification-overrides.json` |
| 00425A | 待確認 | 同上 | `data/reference/etf-classification-overrides.json` |
| 00986B | 母體外 | NAV/持股/行情已存在但 meta.funds 無，新 ETF 須先經官方確認 | `data/tw-etf-data-status.json` orphan_sources |
| 00891B.TW | 行情缺漏 | tw-etf-market-2026-12.json 中 close=null, prev_close=null | `data/tw-etf/tw-etf-market-2026-12.json` |

### A.4 結論

- **ETF 母體權威來源**：`data/stocks.json` (security_type=etf)，375 筆
- **tw-etf-info.json**：status=pending, items=[], record_count=0，**尚未接入實際資料來源**，不能作為遷移基準
- **tw-etf-market-2026-12.json**：僅 4 檔 (0050.TW, 006208.TW, 0056.TW, 00891B.TW)，為 P4 階段機制驗證產物，不代表完整 ETF 遷移
- **不得以檔案筆數推定 ETF 數量**，必須依 coverage.json 的分項統計及母體確認結果

---

## B. TW ETF 資料檔案盤點

| # | 項目 | 路徑 | 用途 | 格式 | 筆數 | 容量 | 更新方式 | 資料來源 | 讀取者 | 寫入者 | 狀態 | 建議歸屬 |
|---|------|------|------|------|------|------|----------|----------|--------|--------|------|----------|
| 1 | ETF 基本資料 | `data/tw-etf/tw-etf-info.json` | TW ETF 靜態基本資料 | JSON | 0 | 460B | 待接入 | 待確認 | 待確認 | 待確認 | pending | TW ETF |
| 2 | ETF 月份行情 | `data/tw-etf/tw-etf-market-2026-12.json` | TW ETF 行情及 NAV 月份檔 | JSON | 4 | 1,584B | P4 Writer (fetch_data.py) | yfinance (免 key) + TWSE/TPEx | 4 個 Reader | fetch_data.py | 已產生 (P4 機制驗證) | TW ETF |
| 3 | ETF 持股 | `data/etf-holdings.json` | 13 家投信持股 | JSON | 372 | 686KB | 半月制 | 投信官網 + CMoney/yfinance/MoneyDJ 備援 | QA、稽核、前端 | scripts/update_state.py | partial (cathay 失敗) | Shared |
| 4 | ETF 淨值 | `data/etf-nav.json` | ETF NAV 與折溢價 | JSON | 375 | 50KB | 每日 | TWSE MIS (366) + MoneyDJ (9 備援) | 前端、後端 | fetch_etf_nav.py | 正常 | Shared |
| 5 | ETF 費用 (舊) | `data/etf-fees.csv` | ETF 費用率 | CSV | 370 行 | 60KB | 待評估 | MoneyDJ + 官方契約 | QA | 待評估 | 有 conflict 標記 | Shared |
| 6 | ETF 費用 (SSOT) | `data/tw-etf-fees.json` | 台灣 ETF 費率唯一權威來源 | JSON | 373 | 485KB | 遷移腳本 | etf_fee_rules.FEE_RULES + etf-meta.json + stocks.json | QA、build_tw_etf_b.py | build_tw_etf_b.py | SSOT | TW ETF (建議遷移) |
| 7 | ETF 元資料 | `data/tw-etf-meta.json` | 台灣 ETF 靜態主資料 (B 方案) | JSON | 373 | 691KB | 週日 | etf-meta, tw-etf-fees, etf_fee_rules, etf-classified, etf-official, etf-supplement | 前端、後端 | fetch_etf_meta.py | 正常 | Shared (建議評估) |
| 8 | ETF 狀態追蹤 | `data/tw-etf-data-status.json` | 動態狀態 (NAV/行情/持股/gaps/品質評級) | JSON | 待統計 | 292KB | 每日 | nav/price/holdings/gaps | QA | 待評估 | 正常 | TW ETF (建議遷移) |
| 9 | ETF 分類覆蓋 | `data/reference/etf-classification-overrides.json` | 暫時分類登錄 | JSON | 2 | 1,202B | 人工 | TWSE ETF e添富官方商品公告 | 行情管線 | 人工 | 暫時 | Shared |
| 10 | ETF 類別 | `data/etf-categories.json` | ETF 類別定義 | JSON | 未統計 | 2KB | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared |
| 11 | ETF 收益 | `data/etf-yield.json` | ETF 收益率資料 | JSON | 未統計 | 22KB | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared |
| 12 | ETF 補充 | `data/etf-supplement.json` | ETF 補充資訊 | JSON | 未統計 | 3KB | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared |
| 13 | ETF 來源 URL | `data/etf-source-urls.json` | ETF 資料來源 URL | JSON | 未統計 | 12KB | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared |
| 14 | ETF 持股來源 | `data/index-holdings/` | US ETF 指數替代持股 (跨市場共用) | 目錄 | 未統計 | 未統計 | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared (不得移動) |
| 15 | ETF 持股歷史 | `data/etf-holdings-history/` | ETF 持股歷史資料 | 目錄 | 未統計 | 未統計 | 每日累積 | accumulate_etf_holdings_history.py | 待確認 | accumulate_etf_holdings_history.py | 正常 | Shared (相容層，不得刪除) |
| 16 | ETF 淨值歷史 | `data/etf-nav-history/` | ETF 淨值歷史資料 | 目錄 | 未統計 | 未統計 | 每日累積 | 待確認 | 待確認 | 待確認 | 正常 | Shared (相容層，不得刪除) |
| 17 | ETF 公司行動 | `data/corporate-actions.json` | ETF 公司事件 | JSON | 未統計 | 30KB | 待評估 | 待確認 | 待確認 | 待確認 | 待評估 | Shared (跨市場共用) |
| 18 | TW ETF 費率 Schema | `data/schema/tw-etf-fees.schema.json` | 費率 Schema 驗證 | JSON | Schema | 未統計 | 靜態 | 靜態 | qa_gate.py | 靜態 | active | Shared |
| 19 | TW ETF B Schema | `data/schema/tw-etf-b.schema.json` | TW ETF B 方案 Schema | JSON | Schema | 12KB | 靜態 | 靜態 | qa_gate.py | 靜態 | active | Shared |
| 20 | 域分離 Schema (tw-etf 區塊) | `data/schema/v2.2-domain-separation.schema.json` | 六大領域 Schema 模板 | JSON | Schema | 16KB | 靜態 | 靜態 | qa_gate.py | 靜態 | tw-etf 區塊 pending | Shared (需切換 active) |

> ⚠️ **重要**：etf-holdings.json、etf-nav.json、etf-meta.json 目前仍被 QA Gate、前端、後端直接讀取，標記為「保留共用」，P5 不得擅自移動或刪除。tw-etf-fees.json、tw-etf-data-status.json 是 TW ETF 專用資料，建議遷移至 tw-etf/。etf-holdings-history/、etf-nav-history/ 為歷史資料，保留舊路徑作為相容層，不得刪除。

### B.1 缺漏、過期及異常清單

| 項目 | 問述 | 嚴重度 | 證據路徑 |
|------|------|--------|----------|
| tw-etf-info.json 為 pending | items=[], record_count=0, source=null，尚未接入實際資料來源 | 中 | `data/tw-etf/tw-etf-info.json` |
| 00891B.TW 行情缺漏 | close=null, prev_close=null, as_of=null，來源缺漏，未偽造 | 低 | `data/tw-etf/tw-etf-market-2026-12.json` |
| etf-holdings cathay 來源失敗 | fetch-log.json 顯示 cathay 來源 status=failed | 中 | `data/fetch-log.json` |
| etf-fees.csv 有 conflict 標記 | 多檔費率與 MoneyDJ 不一致 (mgmt=DIFF, total=DIFF) | 中 | `data/etf-fees.csv` (第 2-15 行) |
| tw-etf-fees.json 缺漏 3 碼 | 00423A, 00425A, 00993B 未收錄 | 低 | `data/coverage.json` |
| tw-etf-holdings 缺漏 4 碼 | 00423A, 00425A, 009830, 00993B | 低 | `data/coverage.json` |
| tw-etf-info.json 尚未產生 | P5 需要接入 TWSE/投信官網來源 | 高 | `data/tw-etf/tw-etf-info.json` |

---

## C. Reader / Writer / Fallback 依賴盤點

### C.1 Reader 使用者清單

| # | Reader | 路徑 | 函式/區段 | 讀取市場 | 目前使用方式 | 未來遷移影響 | 建議處理方式 |
|---|--------|------|-----------|----------|-------------|-------------|-------------|
| 1 | 前端索引 | `assets/js/data-client.js` | `indices()` (line 145-274) | TW/US ETF, Global, International | 新月份檔優先，失敗則 fallback 到舊 indices.json | 需確認 tw-etf 新月份檔優先，TW/US 獨立判斷 | 保留邏輯，確認 tw-etf 月份檔路徑正確 |
| 2 | 後端報表 | `scripts/telegram_report.py` | `_load_latest_indices()` (line 272-306) | TW/US ETF, Global, Macro | 同上 | 同上 | 同上 |
| 3 | 後端稽核 | `scripts/database_audit.py` | `_load_latest_indices()` (line 606-640) | TW/US ETF, Global | 同上 | 同上 | 同上 |
| 4 | 後端摘要 | `skills/data/build_digest.py` | `_load_latest_indices()` (line 261-295) | TW/US ETF, Global | 同上 | 同上 | 同上 |

### C.2 Writer 使用者清單

| # | Writer | 路徑 | 函式/區段 | 寫入市場 | 目前使用方式 | 未來遷移影響 | 建議處理方式 |
|---|--------|------|-----------|----------|-------------|-------------|-------------|
| 1 | 共用 Writer | `skills/data/v2_2_shared_writer.py` | `write_month_file()` | tw-etf/market, holdings, corporate | Schema Registry 內嵌，支援六大領域 | 需確認 tw-etf Schema 狀態從 pending 切換為 active | 保留共用機制，切換 Schema 狀態 |
| 2 | P4 Writer | `skills/data/fetch_data.py` | P4 區塊 (line 2395-2455) | tw-etf/market | 從 etfs 分離 TW/US/International，寫入月份檔 | 需確認 classify_etf_market() 分類規則一致 | 保留，作為 P5 Writer 基礎 |

### C.3 Fallback 依賴

| Fallback 檔案 | 讀取者 | 條件 | 風險 | 建議處理 |
|--------------|--------|------|------|----------|
| `data/indices.json` | 4 個 Reader | 新月份檔無效時全部 fallback | 舊資料可能過期，Reader 可能誤認為新資料有效 | P5 需要確認新月份檔生效後 fallback 行為，不得擅自移除 |
| `data/indices.json` | 前端 data-client.js | `indices()` 函式 | 同上 | 同上 |

### C.4 程式碼證據（關鍵片段）

**Reader 邏輯一致性**（4 個 Reader 相同邏輯）：
```javascript
// assets/js/data-client.js line 222-228
if (twEtfData && validateEtfMonthFile(twEtfData, 'tw-etf', month)) {
  twEtfs = twEtfData.market_data || [];
} else {
  twEtfs = extractMarketEtfs(old.etfs || [], 'tw-etf');
}
```

**Writer 邏輯**（fetch_data.py line 2405-2418）：
```python
for _e in etfs:
    _market = classify_etf_market(_e.get("yf", ""), _e.get("market"))
    if _market == "TW":
        _e["symbol"] = _e.get("yf", "")
        _e["date"] = _e.get("as_of") or stamp
        _e["market"] = "TW"
        _tw_etfs.append(_e)
```

**QA Gate 驗證**（qa_gate.py line 907-954）：
```python
def _validate_etf_month_file(doc, expected_domain, expected_month):
    # 檢查：root 為 object，meta 為 object，data_domain 符合預期，
    # data_category 為 market，month 相符，market_data 為非空 list，
    # record_count 存在且等於實際筆數，無重複識別碼，市場歸屬正確
    if expected_domain == "tw-etf":
        for e in market_data:
            yf = e.get("yf", "")
            if not (yf.endswith(".TW") or yf.endswith(".TWO")):
                return False
```

---

## D. 資料來源及更新流程盤點

| 資料類別 | 原始來源 | 官方來源 | 免費無 API Key | 更新頻率 | 實際更新 Workflow | 失敗時的處理方式 | 單一來源失敗影響 |
|----------|----------|----------|----------------|----------|-------------------|------------------|------------------|
| 基本資料 | TWSE/TPEx | 是 | 是 | 低頻 | 待建立 (P5) | 待評估 | 待評估 |
| 每日價格 | TWSE MIS all_etf.txt | 是 | 是 | 每日 | fetch_data.py daily | 失敗隔離，不影響整批 | 不影響 |
| NAV | TWSE MIS (366) + MoneyDJ (9 備援) | 是 | 是 | 每日 | fetch_etf_nav.py + fetch_etf_yield.py | 單一失敗不阻擋 NAV 發布 | 不影響 NAV |
| Holdings | 投信官網 (Cathay, Fubon, 等 13 家) | 是 | 是 | 半月制 | scripts/update_state.py holdings-run | continue-on-error，來源失敗不阻擋 | 不阻擋 NAV/其他資料 |
| 費用率 | 基金發行商官網 | 是 | 是 | 低頻 | build_tw_etf_b.py | 待評估 | 待評估 |
| Metadata | 多源合併 (etf-meta, tw-etf-fees, 等) | 混合 | 是 | 週日 | fetch_etf_meta.py + classify_etf.py | 待評估 | 待評估 |
| Data Status | nav/price/holdings/gaps 合併 | 混合 | 是 | 每日 | 待評估 | 待評估 | 待評估 |

### D.1 特別注意：ETF Holdings 更新頻率

ETF Holdings **不是每日都更新**，採半月制 (H1/H2)。fetch_log.json 顯示：
- tw-etf-holdings: period="2026-12-H2", sources: cathay(failed), usitc(succeeded), uobam(succeeded), ftft(succeeded), active(succeeded)
- 整體 status="partial", failed_sources=["cathay"]
- 所有持股來源失敗也不得阻擋 ETF NAV/其他資料發布 (Workflow line 493: continue-on-error: true)

**不得為了形式上的每日更新而增加不必要的抓取。**

---

## E. Schema 與共用模組盤點

### E.1 Schema 狀態

| Schema | 路徑 | 狀態 | P5/P6 相關性 | 備註 |
|--------|------|------|-------------|------|
| v2.2-domain-separation.schema.json (tw-etf 區塊) | `data/schema/v2.2-domain-separation.schema.json` | pending | P5 需要切換為 active | 僅在實際驗證通過後切換 |
| v2.2-domain-separation.schema.json (tw-stock 區塊) | `data/schema/v2.2-domain-separation.schema.json` | pending | P6 需要切換為 active | 僅在實際驗證通過後切換 |
| tw-etf-b.schema.json | `data/schema/tw-etf-b.schema.json` | active | P5 相關 | 費率 SSOT Schema |
| tw-etf-fees.schema.json | `data/schema/tw-etf-fees.schema.json` | active | P5 相關 | 費率驗證 Schema |

### E.2 Shared Writer 依賴分析

| 模組 | 路徑 | P5 使用 | P6 使用 | 建議處理 |
|------|------|---------|---------|----------|
| 共用 Writer | `skills/data/v2_2_shared_writer.py` | ✅ | ✅ | 保留共用機制，切換 tw-etf Schema 狀態為 active |
| QA Gate | `skills/qa-gate/qa_gate.py` | ✅ | ✅ | 保留，增加 tw-etf 專屬驗證規則 |
| 資料庫稽核 | `scripts/database_audit.py` | ✅ | ✅ | 保留 |
| 狀態紀錄 | `scripts/update_state.py` | ✅ | ✅ | 保留 |

**不得為了 ETF 獨立化而複製整套共用 Writer 或 QA 系統。優先沿用現有共用機制，只有在確實有必要時才提出修改。**

### E.3 Schema active 依據

- tw-etf 區塊目前 status=pending，**僅在實際驗證通過後切換為 active**
- 驗證依據：tw-etf-monthly 檔案通過 _validate_etf_month_file，QA Gate --gate 通過
- tw-stock 區塊同樣 pending，P6 才處理

---

## F. TW Stock 與 Shared 邊界分析

### F.1 stocks.json 現況

| 項目 | 內容 | 證據路徑 |
|------|------|----------|
| 總記錄數 | 1,468 | `data/stocks.json` meta.count |
| 來源 | TWSE 1,349 + TPEX 119 | `data/stocks.json` meta.sources |
| 範圍 | 上市一般股票 + 上市/上櫃 ETF | `data/stocks.json` meta.note |
| ETF 記錄 | 375 筆 (security_type=etf) | `data/coverage.json` tw-etf-meta |
| 公司資訊匹配 | 1,092 檔 | `data/stocks.json` meta.integration.company_info_matched |

### F.2 邊界分析

| 問題 | 分析 | 建議 |
|------|------|------|
| stocks.json 是否仍需要包含 ETF | 目前 ETF 與股票混在同一檔案，1,468 記錄中 375 筆為 ETF | P6 需要完整盤點欄位、讀取者、寫入者；建立新舊對照 |
| TW Stock 是否可完全不依賴 ETF 資料 | 需確認前端/後端是否從 stocks.json 讀取 ETF 資料 | P6 需要盤點所有 Reader 引用 |
| TW ETF 是否仍需要從 TW Stock 取得共用資訊 | 目前 tw-etf-* 檔案與 stocks.json 有交叉引用 | P5 需要確認共用資料邊界 |
| 共用市場日曆、交易日、代號 | 所有市場共用交易日曆 | 保留在 Shared 層，不得複製 |

### F.3 建議處理

- **不得直接刪除或大幅縮減 stocks.json**
- **必須先建立新舊資料對照及相容性策略**
- **若需要保留相容 Reader 或過渡索引，必須說明原因及退役條件**

---

## G. 資料缺漏、過期及異常清單

| # | 項目 | 問述 | 嚴重度 | 證據路徑 | 建議處理 |
|---|------|------|--------|----------|----------|
| 1 | tw-etf-info.json 為 pending | items=[], record_count=0, source=null，尚未接入實際資料來源 | 高 | `data/tw-etf/tw-etf-info.json` | P5 需要接入 TWSE/投信官網來源 |
| 2 | 00891B.TW 行情缺漏 | close=null, prev_close=null, as_of=null，來源缺漏，未偽造 | 低 | `data/tw-etf/tw-etf-market-2026-12.json` | 保留 null 語義，不補 0 |
| 3 | etf-holdings cathay 來源失敗 | fetch-log.json 顯示 cathay 來源 status=failed | 中 | `data/fetch-log.json` | 保留 partial 狀態，不標記為 complete |
| 4 | etf-fees.csv 有 conflict 標記 | 多檔費率與 MoneyDJ 不一致 | 中 | `data/etf-fees.csv` | 保留 conflict，不以 MoneyDJ 升格為權威 |
| 5 | tw-etf-fees.json 缺漏 3 碼 | 00423A, 00425A, 00993B | 低 | `data/coverage.json` | P5 母體確認時處理 |
| 6 | tw-etf-holdings 缺漏 4 碼 | 00423A, 00425A, 009830, 00993B | 低 | `data/coverage.json` | P5 母體確認時處理 |
| 7 | tw-etf-fees.json 重複 1 碼 | 00986B | 低 | `data/coverage.json` | P5 母體確認時處理 |
| 8 | orphan_sources 3 碼 | 00423A, 00425A, 00986B (母體外但有 NAV/持股/行情) | 中 | `data/tw-etf-data-status.json` | 新 ETF 須先經官方確認進 meta.funds |

---

## H. P5 分階段遷移方案

### H.1 P5-A：資料邊界與 Schema

| 項目 | 內容 |
|------|------|
| 修改範圍 | `data/schema/v2.2-domain-separation.schema.json` (tw-etf 區塊 status pending→active)、`data/tw-etf/tw-etf-info.json` (接入實際資料) |
| 風險 | Schema 切換前必須確保實際驗證通過；tw-etf-info.json 尚未有實際資料來源 |
| 前置條件 | TW ETF 母體確認完成 (4.6.1)、資料來源盤點完成 |
| QA 項目 | qa_gate.py --gate 通過、Schema 驗證通過 |
| 回滾方式 | 將 Schema 狀態改回 pending，tw-etf-info.json 保留 pending 結構 |
| 完成標準 | tw-etf 區塊 status=active，tw-etf-info.json 有實際資料 |

### H.2 P5-B：資料遷移

| 項目 | 內容 |
|------|------|
| 修改範圍 | `data/tw-etf/` 目錄下產生完整月份檔、holdings、corporate 檔案 |
| 風險 | 資料不完整、重複代號、來源缺漏不得偽造 |
| 前置條件 | P5-A 完成、ETF 母體確認完成 |
| QA 項目 | record_count 與實際筆數一致、Schema 驗證通過、QA Gate --gate 通過 |
| 回滾方式 | 舊資料保留，新月份檔失敗時 fallback 到舊 indices.json |
| 完成標準 | TW ETF 資料已獨立、Writer 正常、Reader 正常 |

### H.3 P5-C：Reader / Writer 遷移

| 項目 | 內容 |
|------|------|
| 修改範圍 | 4 個 Reader (data-client.js, telegram_report.py, database_audit.py, build_digest.py)、fetch_data.py P4 Writer |
| 風險 | Reader 切換後舊前端不受影響、fallback 行為正確 |
| 前置條件 | P5-B 完成、QA Gate 通過 |
| QA 項目 | 四個 Reader 優先讀取新月份檔、失敗則 fallback、TW/US 獨立判斷 |
| 回滾方式 | Reader 回退到舊 indices.json fallback |
| 完成標準 | 四個 Reader 切換驗證通過、不重複合併新舊資料 |

### H.4 P5-D：Workflow / QA 遷移

| 項目 | 內容 |
|------|------|
| 修改範圍 | `.github/workflows/daily-update.yml` (tw-etf job)、`skills/qa-gate/qa_gate.py` |
| 風險 | Workflow 修改後每日更新不受影響、QA 標準不得降低 |
| 前置條件 | P5-C 完成 |
| QA 項目 | QA Gate --gate 通過、Workflow CI 通過、Status 頁面正常 |
| 回滾方式 | Workflow 回退到舊設定 |
| 完成標準 | GitHub Actions 正常、QA 通過、Status 頁面正常 |

### H.5 P5-E：整合驗收

| 項目 | 內容 |
|------|------|
| 修改範圍 | 全 Repository 整體驗收 |
| 風險 | 無 VPS 仍可透過 GitHub 重建、舊資料依賴已清楚掌握 |
| 前置條件 | P5-D 完成 |
| QA 項目 | 網站正常、每日更新正常、資料數量與完整性、舊資料依賴清楚掌握 |
| 回滾方式 | 若發現問題，回退到 P5-C 狀態 |
| 完成標準 | 六大資料域邊界清楚、無不必要跨市場耦合、Repository 可在沒有 VPS 的情況下重建 |

---

## I. 執行方式與 PR 規範

### I.1 本階段允許

- Repository 只讀盤點 ✅ (已完成)
- 搜尋及追蹤程式依賴 ✅ (已完成)
- 執行不修改資料的分析腳本 ✅ (已完成)
- 建立盤點報告 ✅ (本文件)
- 提出遷移方案 ✅ (第 H 節)
- 建立獨立 Draft PR (下一步)

### I.2 PR 原則

- 優先沿用現有分支及 PR 工作方式
- 不建立不必要的新分支
- 只新增或修改本階段必要的盤點文件
- 不新增一次性 QA 基礎設施
- 不引入新外部依賴
- 不修改 main
- 不擅自合併

---

## J. 嚴格禁止事項（本階段）

| 禁止事項 | 執行狀態 |
|----------|----------|
| 實際搬移 TW ETF 資料 | ❌ 未執行 |
| 修改正式資料內容 | ❌ 未執行 |
| 切換正式 Reader / Writer | ❌ 未執行 |
| 修改每日更新流程 | ❌ 未執行 |
| 啟用新的 Schema | ❌ 未執行 (僅在設計階段提出建議) |
| 刪除舊資料 | ❌ 未執行 |
| 刪除舊 Reader / Writer | ❌ 未執行 |
| 修改 TW Stock 正式流程 | ❌ 未執行 |
| 直接修改 main | ❌ 未執行 |
| 擅自合併 PR | ❌ 未執行 |
| 將尚未驗證的資料標記為完成 | ❌ 未執行 |

---

## K. 未完成項目與本次未執行的操作

### K.1 未完成項目

1. TW ETF 母體確認的實際執行 (需要程式碼分析 stocks.json 的 security_type=etf 記錄)
2. etf-holdings.json、etf-nav.json、etf-meta.json 的詳細欄位統計
3. 4 個 Reader 的詳細程式碼差異分析
4. stocks.json 中 ETF 與股票的詳細欄位對照
5. P5-A 至 P5-E 的實際程式碼修改

### K.2 本次未執行的實際遷移及刪除操作

- ✅ 未搬移任何 TW ETF 資料
- ✅ 未修改任何正式資料內容
- ✅ 未切換任何正式 Reader / Writer
- ✅ 未修改每日更新流程
- ✅ 未啟用新的 Schema
- ✅ 未刪除任何舊資料
- ✅ 未刪除任何舊 Reader / Writer
- ✅ 未修改 TW Stock 正式流程
- ✅ 未直接修改 main
- ✅ 未擅自合併 PR

---

## L. 最終目標

如果未來要讓 TW ETF 完全獨立運作：

1. **哪些資料要遷移**：tw-etf-fees.json、tw-etf-data-status.json 建議遷移至 tw-etf/；tw-etf-info.json 需要接入實際資料來源
2. **哪些程式要修改**：4 個 Reader (確認 tw-etf 月份檔優先)、fetch_data.py P4 Writer (確認分類規則)、qa_gate.py (tw-etf Schema 切換為 active)
3. **哪些共用模組要保留**：v2_2_shared_writer.py、qa_gate.py、database_audit.py、update_state.py、etf-holdings.json、etf-nav.json、etf-meta.json (保留共用，不得擅自移動)
4. **如何確保現有網站和每日更新流程不受影響**：保留 indices.json 作為 fallback，Reader 失敗時自動回退，Workflow 失敗隔離 (continue-on-error: true)

---

**本階段只進行盤點、證據蒐集、依賴分析及遷移方案設計。不得直接執行實際資料遷移。**

**完成後建立 Draft PR，等待人工審查及批准。** 批准後，才進入 P5 實際遷移階段。

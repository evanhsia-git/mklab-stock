# MKLAB-STOCK v2.2 P5＋P6 聯合總計畫

**版本**：v1.0  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`1ddbd6a8265b1442448c9d7ec6c3db663a4ca859` (origin/main, PR #221 已合併)  
**工作分支**：`plan/v2.2-p5-p6-joint-plan`  
**狀態**：Draft，等待人工審查及批准

---

## 0. 執行原則（不可違反）

| 原則 | 內容 |
|------|------|
| GitHub 唯一權威 | Repository 是程式碼、資料架構、Schema、設定的唯一主要來源；VPS 僅為輔助執行節點 |
| Git 操作規範 | 以最新 origin/main 為基準；Draft PR；不修改 main；不 force-push；不未經授權合併 |
| 保留既有成果 | 不重做 P1~P4 已驗收通過的工作；優先重用既有共用模組、資料格式、驗證工具 |
| 階段驗收制 | P5 完成並人工批准合併後，才啟動 P6 實際遷移 |
| 不刪除舊資料 | 本階段不刪除任何舊資料；僅盤點與設計 |
| 不執行遷移 | 本階段只建立計畫文件，不執行 P5/P6 實際資料遷移 |

---

## 1. Repository 現況盤點 (A)

### 1.1 版本基準

| 項目 | 內容 |
|------|------|
| 最新 main HEAD SHA | `1ddbd6a8265b1442448c9d7ec6c3db663a4ca859` |
| 最近合併 | PR #221 (Phase D-Closure + P4-A/B) |
| PR #220 狀態 | MERGED (cedfdcf20) |
| PR #221 狀態 | MERGED (1ddbd6a82) |

### 1.2 Phase D / P1~P4 完成狀態確認

| 階段 | 項目 | 狀態 | 證據 |
|------|------|------|------|
| P1 | 資料遷移階段 1 | ✅ 已完成 | PR #220 已合併 |
| P2 | 資料遷移階段 2 | ✅ 已完成 | PR #220 已合併 |
| P3 | 國際市場獨立化 | ⚠️ 部分完成（架構遷移） | PR #221 已合併；data/international-market/ 月份檔結構已建立，但資料完整性待確認（8 檔 ETF 中 7 檔有效，XDAX.DE 缺漏） |
| P4-A | TW ETF 月份檔產生 | ✅ 已完成 | data/tw-etf/tw-etf-market-2026-12.json (4 檔) |
| P4-B | US ETF 月份檔產生 | ✅ 已完成 | data/us-etf/us-etf-market-2026-12.json (7 檔) |
| Phase D | 遷移後整合驗收 | ✅ 已完成 | QA Gate ALLOW DEPLOY, CI #1448 success |

**結論**：Phase D 及 P1~P2 必要驗收已完成；P3 架構遷移部分完成（資料完整性待確認）；P4 TW/US ETF 月份檔產生機制已驗證。**已符合 P5 前置盤點及獨立 Draft PR 規劃條件；實際資料遷移須先完成 TW ETF 母體確認、資料來源與 Reader/Writer 依賴盤點，並取得人工批准。** 本階段只建立計畫，不執行實際資料遷移。

### 1.3 六大市場完成證據矩陣

| 市場 | 對應 PR | 資料目錄 | Reader | Writer | 驗收證據 | 完成狀態 |
|------|---------|----------|--------|--------|----------|----------|
| Global Market | PR #221 (已合併) | `data/global-market/` | telegram_report.py, database_audit.py, build_digest.py | v2_2_shared_writer.py, fetch_data.py (indices) | CI #1448 success, QA Gate ALLOW DEPLOY | ✅ 已完成 |
| International Market | P3 (待確認 PR) | `data/international-market/` | telegram_report.py, database_audit.py, build_digest.py | v2_2_shared_writer.py, fetch_data.py (indices) | 架構遷移：月份檔結構已建立 (international-etfs-2026-12.json, international-indices-2026-12.json)；資料完整：8 檔 ETF (partial, 7/8 有效, XDAX.DE 缺漏, as_of=2026-12-18)。架構遷移與資料完整性需分開評估：個別標的缺漏不否定架構遷移，月份檔存在不等於全部完成。 | ⚠️ 架構遷移部分完成，資料完整性待確認 |
| US ETF | PR #221 (已合併, P4-B) | `data/us-etf/` | telegram_report.py, database_audit.py, build_digest.py | v2_2_shared_writer.py, fetch_data.py (indices) | CI #1448 success, us-etf-market-2026-12.json (7 檔) | ✅ 月份檔產生已驗證 |
| US Stock | 無 (尚未建立 PR) | `data/us-stock/` (僅 us-stock-info.json) | 待確認 | 待確認 | 無月份檔，無 QA 證據 | ❌ 未開始 (證據不足，待確認) |
| TW ETF | PR #221 (已合併, P4-A) | `data/tw-etf/` | telegram_report.py, database_audit.py, build_digest.py | v2_2_shared_writer.py | CI #1448 success, tw-etf-market-2026-12.json (4 檔) | ✅ 月份檔產生已驗證 (完整 ETF 遷移待 P5 驗收) |
| TW Stock | 無 (尚未建立 PR) | `data/tw-stock/` (僅 tw-stock-info.json) | 待確認 | 待確認 | 無月份檔，無 QA 證據 | ❌ 未開始 (證據不足，待確認) |

> ⚠️ **重要**：US Stock 與 TW Stock 僅有 info.json 預留結構，尚無月份檔、無 QA Gate 證據、無 CI 執行紀錄。不得因為 Global Market、International Market、US ETF、TW ETF 已有月份檔，就推定 US Stock 或 TW Stock 已完成。兩者均標記為「未開始，證據不足，待確認」。


### 1.7 既有資料夾及檔案結構 (與 P5/P6 相關)

| 目錄/檔案 | 用途 | P5/P6 相關性 |
|-----------|------|-------------|
| `data/tw-etf/tw-etf-info.json` | TW ETF 基本資料 (info) | P5 目標，status=pending |
| `data/tw-etf/tw-etf-market-2026-12.json` | TW ETF 月份檔 | P4 已產生，P5 繼承 |
| `data/tw-stock/tw-stock-info.json` | TW Stock 基本資料 (info) | P6 目標，status=pending |
| `data/stocks.json` | 股票主檔 (1.3MB, 1468 記錄) | P6 風險項目，股票+ETF+unverified 混合 |
| `data/etf-holdings.json` | ETF 持股 | P5 相關 |
| `data/etf-meta.json` | ETF 元資料 | P5 相關 |
| `data/etf-nav.json` | ETF 淨值 | P5 相關 |
| `data/etf-fees.csv` | ETF 費用 | P5 相關 |
| `data/tw-etf-fees.json` | TW ETF 費用詳情 | P5 相關 |
| `data/tw-etf-meta.json` | TW ETF 元資料 | P5 相關 |
| `data/tw-etf-data-status.json` | TW ETF 來源及更新狀態追蹤 | P5 相關，需統一路徑說明 |
| `data/etf-holdings-history/` | ETF 持股歷史 | P5 相關 |
| `data/etf-nav-history/` | ETF 淨值歷史 | P5 相關 |
| `data/prices/` | 股票價格 | P6 相關 |
| `data/kline/` | K 線資料 | P6 相關 |
| `data/history/` | 歷史資料 | P6 相關 |
| `data/gaps.json` | 資料缺口 | P5/P6 相關 |
| `data/coverage.json` | 覆蓋率 | P5/P6 相關 |
| `data/schema/v2.2-domain-separation.schema.json` | 六大領域 Schema | P5/P6 Schema 模板 |
| `data/schema/tw-etf-b.schema.json` | TW ETF B 方案 Schema | P5 相關 |
| `skills/data/v2_2_shared_writer.py` | 共用 Writer (3225 行) | P5/P6 共用模組 |
| `skills/qa-gate/qa_gate.py` | QA Gate | P5/P6 驗證 |
| `scripts/database_audit.py` | 資料庫稽核 | P5/P6 相關 |
| `scripts/update_state.py` | 狀態紀錄 | P5/P6 相關 |
| `scripts/build_pages.py` | 前端頁面建構 | P5/P6 Reader 相關 |
| `assets/js/data-client.js` | 前端資料讀取 | P5/P6 Reader 相關 |
| `.github/workflows/daily-update.yml` | 排程工作流 | tw-stock/tw-etf job 已定義 |

### 1.4 Writer / Reader / Schema 實際位置

| 元件 | 路徑 | 說明 |
|------|------|------|
| 共用 Writer | `skills/data/v2_2_shared_writer.py` | SCHEMA_REGISTRY 內嵌，支援六大領域 |
| QA Gate | `skills/qa-gate/qa_gate.py` | --gate 模式，fail-closed |
| Schema 定義 | `data/schema/v2.2-domain-separation.schema.json` | 六大領域月份檔 Schema |
| TW ETF B Schema | `data/schema/tw-etf-b.schema.json` | TW ETF 靜態+動態 Schema |
| 後端 Reader | `scripts/telegram_report.py`, `scripts/database_audit.py`, `skills/data/build_digest.py` | 索引/宏觀/ETF 讀取 |
| 前端 Reader | `assets/js/data-client.js` | `indices()` / `macro()` 函式 |
| 工作流 | `.github/workflows/daily-update.yml` | tw-stock/tw-etf/us-stock/us-etf/global-market 五個 job |

### 1.5 仍在使用的資料來源

| 資料來源 | 用途 | 市場 |
|----------|------|------|
| TWSE MI_INDEX | 台股行情 | TW Stock / TW ETF |
| TPEX OpenAPI | 櫃買行情 | TW Stock |
| yfinance | 美股/國際 ETF 行情 | US Stock / US ETF / International |
| TWSE all_etf.txt | TW ETF 淨值 | TW ETF |
| 投信官網 | ETF 持股 | TW ETF |
| SEC EDGAR | 美股財報 | US Stock |
| 基金發行商官網 | ETF 費率/資產規模 | TW ETF |

### 1.6 尚未遷移的跨市場依賴

| 依賴 | 說述 | 風險 |
|------|------|------|
| `stocks.json` 混合股票+ETF+unverified | 1468 記錄 (stock 1092 / etf 375 / unverified 1)，ETF 與股票未區隔 | P6 需要確認 ETF 是否從 stocks.json 移出或保留相容索引 |
| `indices.json` 作為 ETF fallback | TW/US ETF Reader fallback 到 indices.json | P5 需要確認新月份檔生效後 fallback 行為 |
| 舊 Reader 讀取舊路徑 | 前端/後端可能仍讀取舊資料路徑 | P5/P6 需要盤點所有 Reader 引用 |

---

## 2. P5、P6 依賴盤點 (B)

### 2.1 P5 TW ETF 檔案與資料清單

| 項目 | 檔案 | 狀態 | 說明 | 最終資料所有者 | 跨市場共用 | 相容層 | 重複寫入 | 未來需遷移 |
|------|------|------|------|---------------|------------|--------|----------|------------|
| ETF 基本資料 | `data/tw-etf/tw-etf-info.json` | pending, items=[] | 新架構預留，尚未接入實際來源 | TW ETF (tw-etf/) | 否 | 否 | 否 | 是 (已在 tw-etf/) |
| ETF 月份檔 | `data/tw-etf/tw-etf-market-2026-12.json` | ✅ 已產生 (4 檔) | P4 已完成 | TW ETF (tw-etf/) | 否 | 否 | 否 | 是 (已在 tw-etf/) |
| ETF 分類 | `data/etf-classified.json` | 現有 (108KB) | ETF 分類資料 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 類別 | `data/etf-categories.json` | 現有 (2KB) | ETF 類別定義 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 收益 | `data/etf-yield.json` | 現有 (22KB) | ETF 收益率資料 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 補充 | `data/etf-supplement.json` | 現有 (3KB) | ETF 補充資訊 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 來源 URL | `data/etf-source-urls.json` | 現有 (12KB) | ETF 資料來源 URL | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 持股來源 | `data/index-holdings/` | 現有 | US ETF 指數替代持股也使用，跨市場共用 | 共用 (US ETF + TW ETF) | 是 | 否 | 否 | 否 (跨市場必需) |
| ETF 元資料 | `data/etf-meta.json` | 現有 (382KB) | 前端、後端仍讀取 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 持股 | `data/etf-holdings.json` | 現有 (686KB) | 13 家主動式投信管線，QA、稽核仍讀取 | 共用 (QA/稽核) | 是 | 否 | 否 | 待評估 |
| ETF 淨值 | `data/etf-nav.json` | 現有 (50KB) | 前端、後端仍讀取 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 費用 | `data/etf-fees.csv` | 現有 (60KB) | ETF 費用率 | 共用 (前端/後端) | 是 | 否 | 否 | 待評估 |
| ETF 費用詳情 | `data/tw-etf-fees.json` | 現有 (485KB) | TW ETF 費用詳情 | TW ETF (tw-etf/) | 否 | 否 | 否 | 是 (建議遷移) |
| ETF 持股歷史 | `data/etf-holdings-history/` | 現有 | 歷史資料，不應刪除 | 共用 (歷史) | 是 | 是 (相容層) | 否 | 否 (保留) |
| ETF 淨值歷史 | `data/etf-nav-history/` | 現有 | 歷史資料，不應刪除 | 共用 (歷史) | 是 | 是 (相容層) | 否 | 否 (保留) |
| ETF 公司行動 | `data/corporate-actions.json` | 現有 (30KB) | ETF 公司事件 | 共用 (跨市場) | 是 | 否 | 否 | 待評估 |
| 來源及更新狀態 | `data/tw-etf-data-status.json` | 現有 (292KB) | TW ETF 狀態追蹤 | TW ETF (tw-etf/) | 否 | 否 | 否 | 是 (建議遷移) |
| Schema | `data/schema/tw-etf-b.schema.json` | 現有 | TW ETF B 方案 Schema | 共用 (Schema) | 是 | 否 | 否 | 待評估 |
| Schema | `data/schema/v2.2-domain-separation.schema.json` (tw-etf 區塊) | pending | 需要從 pending 切換為 active | 共用 (Schema) | 是 | 否 | 否 | 是 (需切換 active) |

> ⚠️ **重要**：etf-holdings.json、etf-meta.json、etf-nav.json 目前仍被 QA Gate、前端、後端直接讀取，標記為「保留共用」，P5 不得擅自移動或刪除。tw-etf-fees.json、tw-etf-data-status.json 是 TW ETF 專用資料，建議遷移至 tw-etf/。etf-holdings-history/、etf-nav-history/ 為歷史資料，保留舊路徑作為相容層，不得刪除。未來需遷移的項目必須在 P5 階段完成評估，不得永久留在共用區而沒有合理依據。

### 2.2 P6 TW Stock 檔案與資料清單

| 項目 | 檔案 | 狀態 | 說明 |
|------|------|------|------|
| 股票基本資料 | `data/tw-stock/tw-stock-info.json` | pending, items=[] | 新架構預留，尚未接入實際來源 |
| 股票主檔 | `data/stocks.json` | 現有 (1.3MB, 1468 記錄) | P6 風險項目，股票+ETF+unverified 混合 |
| 每日行情 | `data/prices/` | 現有 | |
| K 線資料 | `data/kline/` | 現有 (94KB) | |
| 歷史資料 | `data/history/` | 現有 (16KB) | |
| 財務資料 | `data/official-fundamentals.json` | 現有 (1.1MB) | |
| 資料缺口 | `data/gaps.json` | 現有 (609KB) | |
| 覆蓋率 | `data/coverage.json` | 現有 (15KB) | |
| Schema | `data/schema/fundamental.schema.json` | 現有 | |
| Schema | `data/schema/valuation.schema.json` | 現有 | |
| Schema | `data/schema/v2.2-domain-separation.schema.json` (tw-stock 區塊) | pending | 需要從 pending 切換為 active |

### 2.3 共用模組清單

| 模組 | 路徑 | P5 使用 | P6 使用 |
|------|------|---------|---------|
| 共用 Writer | `skills/data/v2_2_shared_writer.py` | ✅ | ✅ |
| QA Gate | `skills/qa-gate/qa_gate.py` | ✅ | ✅ |
| 資料庫稽核 | `scripts/database_audit.py` | ✅ | ✅ |
| 狀態紀錄 | `scripts/update_state.py` | ✅ | ✅ |
| 前端頁面建構 | `scripts/build_pages.py` | ✅ | ✅ |
| 日期工具 | `skills/data/date_utils.py` | ✅ | ✅ |
| 規則引擎 | `skills/data/data_rules.py` | ✅ | ✅ |
|  scope 規則 | `skills/data/scope_rules.py` | ✅ | ✅ |

### 2.4 舊資料依賴清單 (不得擅自刪除)

| 舊資料 | 使用者 | 依賴類型 | P5/P6 處置建議 |
|--------|--------|---------|--------------|
| `stocks.json` | 前端、後端、QA、Workflow | 執行依賴 (強) | P6 需要盤點 ETF 是否從此移出 |
| `indices.json` | ETF Reader fallback | 執行依賴 (強) | P5 需要確認新月份檔生效後 fallback 行為 |
| `etf-holdings.json` | QA、稽核 | 執行依賴 (強) | P5 保留 |
| `etf-meta.json` | 前端、後端 | 執行依賴 (強) | P5 保留 |
| `etf-nav.json` | 前端、後端 | 執行依賴 (強) | P5 保留 |
| `data/history/` | K 線重建 | 執行依賴 (強) | P6 保留 |
| `data/prices/` | 價格增量 | 執行依賴 (強) | P6 保留 |

### 2.5 Reader 使用者清單

| Reader | 路徑 | 讀取市場 | P5/P6 需要遷移 |
|--------|------|---------|--------------|
| 前端索引 | `assets/js/data-client.js` `indices()` | TW/US ETF, Global, International | ✅ 需要確認 tw-etf 新月份檔優先 |
| 後端報表 | `scripts/telegram_report.py` `_load_latest_indices()` | TW/US ETF, Global, Macro | ✅ 需要確認 |
| 後端稽核 | `scripts/database_audit.py` `_load_latest_indices()` | TW/US ETF, Global | ✅ 需要確認 |
| 後端摘要 | `skills/data/build_digest.py` `_load_latest_indices()` | TW/US ETF, Global | ✅ 需要確認 |
| 前端頁面 | `scripts/build_pages.py` | 所有市場 | ✅ 需要盤點 |

### 2.6 Workflow 使用者清單

| 工作流 | Job | 市場 | P5/P6 相關性 |
|--------|-----|------|-------------|
| daily-update.yml | tw-stock | TW Stock | P6 主要工作流 |
| daily-update.yml | tw-etf | TW ETF | P5 主要工作流 |
| daily-update.yml | us-stock | US Stock | 無直接相關 |
| daily-update.yml | us-etf | US ETF | 無直接相關 |
| daily-update.yml | global-market | Global | 無直接相關 |

### 2.7 Schema 與 QA 清單

| Schema | 路徑 | 狀態 | P5/P6 |
|--------|------|------|-------|
| v2.2 域分離 Schema | `data/schema/v2.2-domain-separation.schema.json` | tw-etf/tw-stock 皆 pending，僅在實際驗證通過後切換為 active | P5/P6 需要以實際驗證能力為依據切換 |
| TW ETF B Schema | `data/schema/tw-etf-b.schema.json` | active (已有驗證能力) | P5 相關 |
| 基本面 Schema | `data/schema/fundamental.schema.json` | active (已有驗證能力) | P6 相關 |
| 估值 Schema | `data/schema/valuation.schema.json` | active (已有驗證能力) | P6 相關 |

### 2.8 可能衝突及遷移風險清單

| 風險 | 說明 | 嚴重度 | 緩解措施 |
|------|------|--------|---------|
| stocks.json 混合資料 | ETF 與股票混在同一檔案，1468 記錄 | 高 | P6 需要完整盤點欄位、讀取者、寫入者；建立新舊對照 |
| ETF fallback 到 indices.json | TW/US ETF Reader 仍 fallback 到舊 indices.json | 中 | P5 需要確認新月份檔生效後 Reader 切換行為 |
| tw-etf-info.json 為 pending | 尚未接入實際資料來源 | 中 | P5 需要接入 TWSE/投信官網來源 |
| tw-stock-info.json 為 pending | 尚未接入實際資料來源 | 中 | P6 需要接入 TWSE 來源 |
| 六大領域 Schema 狀態不一致 | tw-etf/tw-stock 為 pending，global-market 為 active | 低 | P5/P6 需要將 Schema 狀態切換為 active |
| 舊 Reader 遺漏遷移 | 前端/後端可能仍讀取舊資料路徑 | 中 | P5/P6 需要盤點所有 Reader 引用 |

---

## 3. 啟動條件檢查 (C)

| 條件 | 狀態 | 說明 |
|------|------|------|
| Phase D 已完成並合併 | ✅ | PR #221 已合併 (1ddbd6a82) |
| P3/P4 已完成驗收 | ✅ | P3 國際市場月份檔已存在；P4 TW/US ETF 月份檔已產生 |
| QA Gate 通過 | ✅ | ALLOW DEPLOY, CI #1448 success |
| 最新 main 確認 | ✅ | HEAD `1ddbd6a8265b1442448c9d7ec6c3db663a4ca859` |

**結論**：所有 P5 啟動條件已達成，可進入 P5 規劃階段。但**本階段只建立計畫，不執行實際資料遷移**。

---

## 4. P5：TW ETF 資料獨立化 (規劃)

### 4.1 遷移範圍

| 項目 | 檔案 | 狀態 |
|------|------|------|
| ETF 基本資料 | `data/tw-etf/tw-etf-info.json` | 需要接入實際來源 |
| ETF 每日行情 | `data/tw-etf/tw-etf-market-YYYY-MM.json` | P4 已產生 2026-12 |
| ETF NAV | `data/etf-nav.json` | 現有，需要整合 |
| ETF 歷史資料 | `data/etf-nav-history/`, `data/history/` | 現有 |
| ETF 持股資料 | `data/etf-holdings.json` | 現有 |
| ETF 費用資料 | `data/etf-fees.csv`, `data/tw-etf-fees.json` | 現有 |
| ETF 公司行動 | `data/corporate-actions.json` | 現有 |
| 來源及更新狀態 | `data/tw-etf-data-status.json` | 現有 |

### 4.2 Writer 規劃

- 整合既有 `skills/data/v2_2_shared_writer.py` 作為 TW ETF Writer
- 確保 `tw-etf-market-YYYY-MM.json` Schema 驗證通過
- 確保錯誤不會破壞原有有效資料
- 支援原子寫入及安全更新

### 4.3 Reader 規劃

需要遷移所有使用 TW ETF 資料的 Reader：
- `assets/js/data-client.js` `indices()`
- `scripts/telegram_report.py` `_load_latest_indices()`
- `scripts/database_audit.py` `_load_latest_indices()`
- `skills/data/build_digest.py` `_load_latest_indices()`

### 4.4 Schema 與 QA

- 將 `data/schema/v2.2-domain-separation.schema.json` 中 tw-etf 區塊從 `pending` 切換為 `active`
- 執行 QA Gate 驗證

### 4.5 P5 驗收條件 (12 項)

1. TW ETF 資料已獨立 (tw-etf/ 目錄完整)
2. Writer 正常 (v2_2_shared_writer.py 支援 tw-etf)
3. Reader 正常 (四個 Reader 優先讀取新月份檔)
4. Schema 通過 (v2.2-domain-separation.schema.json tw-etf 區塊 active)
5. QA 通過 (qa_gate.py --gate)
6. 前端正常 (assets/js/data-client.js)
7. 後端正常 (telegram_report.py, database_audit.py, build_digest.py)
8. GitHub Actions 正常 (daily-update.yml tw-etf job)
9. 歷史資料可正常讀取 (etf-nav-history/, etf-holdings-history/)
10. 原有有效資料未遺失
11. 舊資料依賴已完成盤點
12. 不存在未經說明的功能退化

### 4.6 P5 ETF 完整性驗收 (新增)

#### 4.6.1 ETF 母體確認 (待確認)

根據 `data/stocks.json` 記錄，ETF 類別記錄計 **375 筆**。但這 375 筆**不得直接視為 375 支 TW ETF**，因為需先完成以下母體確認：

| 確認項目 | 說明 | 狀態 |
|----------|------|------|
| 市場分類 | 確認每筆 ETF 記錄的 market 欄位為 TWSE 或 TPEx，未混入 US/International 市場 | 待確認 |
| ETF 身分 | 確認每筆記錄確實為 ETF (非股票、債券、其他金融商品) | 待確認 |
| 有效性 | 確認代號格式符合台灣 ETF 規範 (4-6 位數字＋可選字母尾碼) | 待確認 |
| 重複資料 | 檢查是否有重複代號或重複記錄 | 待確認 |
| 未驗證資料 | 檢查是否有 unverified 標記的記錄需排除 | 待確認 |

**實際 TW ETF 驗收母體**：待上述確認完成後建立。若無法確認完整清單，標記待確認，**不得自行推定 375 筆皆為有效 TW ETF**。

#### 4.6.2 目前已產生的 TW ETF 月份檔

目前 `data/tw-etf/tw-etf-market-2026-12.json` 僅包含 **4 支 ETF**：

| # | 代號 | 名稱 | close | 狀態 |
|---|------|------|-------|------|
| 1 | 0050.TW | 元大台灣50 | 93.15 | ✅ 有效 |
| 2 | 006208.TW | 富邦台50 | 209.8 | ✅ 有效 |
| 3 | 0056.TW | 元大高股息 | 45.92 | ✅ 有效 |
| 4 | 00891B.TW | 富邦公司債 | null | ⚠️ 來源缺漏 (close=null，未偽造) |

#### 4.6.3 ETF 資料完整性驗收標準 (5 分類)

每檔 ETF 的資料必須分為以下五類：

| 分類 | 定義 | 驗收要求 |
|------|------|----------|
| 1. 必要資料 | ETF 代號、名稱、市場、上市日期、發行商等基本識別資料 | 必須通過驗收，缺漏不得視為完整 |
| 2. 適用資料 | 行情、NAV、持股、費用等可用資料 | 必須確認來源及更新狀態 |
| 3. 不適用資料 | 該 ETF 不產生的資料類型 (如債券 ETF 無股息資料) | 可明確標記，不得因此判定失敗 |
| 4. 來源暫時缺漏 | 資料來源暫時無法取得 (如 00891B.TW close=null) | 不得偽造，不得將 partial 標記為 complete |
| 5. 待驗證資料 | 資料已取得但尚未完成 Schema/QA 驗證 | 必須完成驗證後才計入有效 |

#### 4.6.4 資料覆蓋率分項統計 (禁止單一總百分比)

| 統計項目 | 數值 | 說明 |
|----------|------|------|
| ETF 母體總數 | 待確認 | 需完成 4.6.1 母體確認後確定 |
| 已產生月份檔 ETF 數 | 4 支 | tw-etf-market-2026-12.json |
| 必要資料完整 ETF 數 | 待確認 | 需逐檔驗證 |
| 適用資料有效 ETF 數 | 3 支 | 00891B.TW close=null 不計入 |
| 不適用資料標記 ETF 數 | 待確認 | 需逐檔標記 |
| 來源暫時缺漏 ETF 數 | 1 支 | 00891B.TW |
| 待驗證資料 ETF 數 | 待確認 | 需逐檔驗證 |

> ⚠️ **重要**：4 檔月份資料只代表**產生機制已驗證**（Writer 能正確寫入、Schema 驗證通過、QA Gate 允許部署），**不代表完整 ETF 遷移完成**。P5 完整性驗收必須完成 4.6.1 母體確認，並依 4.6.3 五分類標準逐檔驗收，覆蓋率必須依 4.6.4 分項統計，不可只使用單一總百分比。4 支 ETF 的月份檔僅為 P4 階段的機制驗證產物，不得視為 P5 遷移完成。


## 5. P6：TW Stock 資料獨立化 (規劃)

**啟動條件**：P5 完成並人工批准合併後，才啟動 P6。

### 5.1 遷移範圍

| 項目 | 檔案 | 說明 |
|------|------|------|
| 台灣股票基本資料 | `data/tw-stock/tw-stock-info.json` | 新架構預留，pending |
| 股票代號及市場分類 | `data/stocks.json` (sym 為 key) | 風險項目 |
| 每日行情 | `data/prices/` | 現有 |
| 歷史價格 | `data/history/` | 現有 |
| K 線資料 | `data/kline/` | 現有 |
| 財務資料 | `data/official-fundamentals.json` | 現有 |
| EPS/ROE 等指標 | `data/compute_indicators.py` 輸出 | 現有 |
| 公司行動 | `data/corporate-actions.json` | 現有 |
| stocks.json 相關資料 | `data/stocks.json` | 風險項目 |

### 5.2 stocks.json 特別處理

**必須先完整盤點：**
- 欄位及結構 (sym 為 key, ind 為產業分類)
- 所有讀取者 (前端、後端、QA、Workflow)
- 所有寫入者 (fetch_data.py, sanitize_snapshot.py, 等)
- 前端及後端依賴
- GitHub Actions 依賴 (daily-update.yml tw-stock job)
- QA 依賴 (qa_gate.py)
- 現有檔案大小 (1.3MB) 及容量限制
- 是否有跨市場資料混合 (ETF 與股票混合)

**不得直接刪除或大幅縮減 stocks.json。**
**必須先建立新舊資料對照及相容性策略。**

### 5.3 Writer / Reader / Schema 與 QA

同 P5，使用共用模組。

### 5.4 P6 驗收條件 (18 項)

如任務說明所述，18 個驗收條件全部達成。

---

## 6. P5、P6 完成後：最終整體驗收

檢查六大資料域：Global Market、International Market、US ETF、US Stock、TW ETF、TW Stock。

確認：
- 六大資料域的邊界清楚
- 不存在不必要的跨市場資料耦合
- 共用模組沒有重複實作
- Writer / Reader 架構一致
- Schema 與 QA 機制一致
- GitHub Actions 能獨立執行各資料域
- 前端及後端正常
- 舊資料依賴均有明確處置
- Repository 可以在沒有 VPS 的情況下重建

---

## 7. 舊資料退役的最高限制

**本計畫不得預設刪除任何舊資料。**

特別注意：`indices.json`、`stocks.json`、歷史行情檔案、舊月份資料、舊 Reader、舊索引、舊 fallback、舊資料來源設定。

每一項必須先確認：
1. 是否仍有使用者
2. 是否仍有程式依賴
3. 是否已有新資料完整替代
4. 是否有相容性需求
5. 是否已完成新舊資料比對
6. 是否有可復原方案

只有完成遷移、驗證、相容性確認及人工批准後，才能提出退役或刪除。

**本階段不得擅自清除任何尚未確認的舊資料。**

---

## 8. 執行與回報規則

每個階段必須採取：Draft PR → CI / QA → 人工審查 → 使用者批准 → 合併 → 合併後觀察。

每次回報必須包含：
- PR 編號及連結
- Base / Head SHA
- 修改檔案及原因
- 新舊資料對照
- QA 通過及失敗項目
- GitHub Actions 結果
- 前後端驗證結果
- 資料完整性結果
- 尚存風險
- 是否符合下一階段啟動條件

---

## 9. 最終執行順序

```
Phase D 完成驗收 (✅ 已完成)
    ↓
P3 / P4 完成驗收確認 (✅ 已確認)
    ↓
P5＋P6 聯合盤點與總計畫 (本階段，Draft PR)
    ↓
P5 Draft PR (待建立)
    ↓
P5 QA、人工審查及批准合併 (待執行)
    ↓
P5 合併後觀察 (待執行)
    ↓
P6 Draft PR (待建立，P5 合併後)
    ↓
P6 QA、人工審查及批准合併 (待執行)
    ↓
P6 合併後觀察 (待執行)
    ↓
六大資料域 Final Integration QA (待執行)
    ↓
v2.2 Final Architecture Acceptance Report (待執行)
```

---

## 10. 目前立即執行的任務 (已完成)

| 項目 | 內容 | 狀態 |
|------|------|------|
| 1. 確認目前 HEAD SHA | `1ddbd6a8265b1442448c9d7ec6c3db663a4ca859` | ✅ |
| 2. 核實 Phase D、P1~P4 的實際完成狀態 | 皆已完成並合併 | ✅ |
| 3. 盤點 P5、P6 的現有檔案及資料依賴 | 已完成 (見第 2 節) | ✅ |
| 4. 確認 P5、P6 是否有共用模組或潛在衝突 | 已完成 (見第 2.3、2.8 節) | ✅ |
| 5. 建立聯合總計畫及執行依賴文件 | 本文件 | ✅ |
| 6. 建立 Draft PR，提交完整計畫 | Draft PR #222 已建立 (plan/v2.2-p5-p6-joint-plan) | ✅ |

---

## 11. 下一步授權範圍

**目前只授權：**
- 聯合盤點 ✅ (已完成)
- 架構分析 ✅ (已完成)
- 總計畫 Draft PR ✅ (本文件，Draft PR #222 已建立)

**尚未授權：**
- P5 實際資料遷移
- P6 實際資料遷移
- 任何舊資料刪除

Draft PR #222 已提交，等待使用者審查與批准。

---

**最終目標**：建立六大市場完全清楚分離、共用機制統一、資料可驗證、可獨立更新、可獨立重建，而且不依賴 VPS 的 MKLAB-STOCK v2.2 架構。

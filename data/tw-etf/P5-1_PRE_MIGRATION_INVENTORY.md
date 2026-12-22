# MKLAB-STOCK v2.2 P5-1：TW ETF 核心資料遷移 — 執行前盤點報告

**版本**：v1.0  
**日期**：2026-12-22 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**當前 HEAD**：`4aa665ed2012c4c3bbe27a927b658386af9707ee`  
**PR #223**：OPEN / Draft / MERGEABLE（P5 前置盤點報告）  
**本階段性質**：執行前盤點、依賴分析、遷移方案設計。**不執行任何實際資料遷移。**  
**下一步**：等待人工審查及批准，才啟動 P5-1 實際資料遷移 Draft PR。

---

## 0. 執行原則（不可違反）

| 原則 | 內容 |
|------|------|
| GitHub 唯一權威 | Repository 是程式碼、資料架構、Schema、設定的唯一主要來源；VPS 僅為輔助執行節點 |
| Git 操作規範 | 以最新 origin/main 為基準；Draft PR；不修改 main；不 force-push；不未經授權合併 |
| 保留既有成果 | 不重做 P1~P4 已驗收通過的工作；優先重用既有共用模組、資料格式、驗證工具 |
| 階段驗收制 | P5 完成並人工批准合併後，才啟動 P6 實際遷移 |
| 不刪除舊資料 | 本階段不刪除任何舊資料；僅盤點與設計 |
| 不執行遷移 | 本階段只建立盤點報告，不執行 P5-1 實際資料遷移 |
| 共用架構優先 | 必須沿用 v2.2_shared_writer.py、既有 Schema、既有 QA Gate |
| 外部來源失敗隔離 | 單一來源失敗不得阻止其他 ETF 繼續更新；保留最後一份有效資料 |

---

## 1. 執行前基準確認

| 項目 | 內容 | 證據 |
|------|------|------|
| Repository | evanhsia-git/mklab-stock | `git remote -v` |
| 當前分支 | `plan/v2.2-p5-tw-etf-inventory` | `git branch --show-current` |
| 當前 HEAD | `4aa665ed2012c4c3bbe27a927b658386af9707ee` | `git rev-parse HEAD` |
| main HEAD | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` | `git rev-parse main` |
| PR #223 狀態 | OPEN / Draft / MERGEABLE | `gh pr view 223` |
| PR #223 URL | https://github.com/evanhsia-git/mklab-stock/pull/223 | `gh pr view 223` |
| 工作目錄 | 乾淨 | `git status --short` |

---

## 2. 現有 ETF 資料檔案盤點

| # | 檔案 | 大小 | 筆數 | 結構類型 | 資料來源 | 狀態 | 備註 |
|---|------|------|------|----------|----------|------|------|
| 1 | `data/etf-meta.json` | 382KB | 375 筆 | `{meta, etfs: [...]}` | TWSE ETF投資篩選器（官方 CSV）＋ TPEx ETF投資篩選器（官方 api/etfFilter） | 現有 | 前端、後端仍讀取 |
| 2 | `data/etf-holdings.json` | 686KB | 372 筆 | `{meta, holdings: {...}}` | 富邦/元大/貝萊德等投信官方持股頁 + CMoney/yfinance 備援 + MoneyDJ 第三方備援 | 現有 | 13 家主動式投信管線，QA、稽核仍讀取 |
| 3 | `data/etf-nav.json` | 50KB | 375 筆 | `{meta, navs: {...}}` | https://mis.twse.com.tw/stock/data/all_etf.txt (TWSE_MIS 366 檔，MONEYDJ 9 檔備援) | 現有 | 前端、後端仍讀取 |
| 4 | `data/tw-etf-fees.json` | 485KB | 373 筆 | `{schema_version, market, currency, updated_at, authority, migration, funds: {...}}` | etf_fee_rules.FEE_RULES（21 檔官方契約）、etf-meta.json、stocks.json | 現有 SSOT | 費率權威來源 |
| 5 | `data/tw-etf-meta.json` | 691KB | 373 筆 | `{schema_version, doc_type, market, currency, updated_at, authority, meta, funds: {...}}` | etf-meta.json, tw-etf-fees.json, etf_fee_rules.FEE_RULES, etf-classified.json, etf-official.json, etf-supplement.json | 現有 | TW ETF 靜態主資料（B 方案） |
| 6 | `data/tw-etf-data-status.json` | 292KB | - | `{schema_version, doc_type, market, currency, generated_at, sources, orphan_sources, funds: {...}}` | nav: data/etf-nav.json, price: data/stocks.json, holdings: data/etf-holdings.json, gaps: data/gaps.json | 現有 | TW ETF 來源及更新狀態追蹤 |
| 7 | `data/tw-etf/tw-etf-info.json` | 460 bytes | 0 筆 (items=[]) | `{meta, items: [], record_count: 0, last_updated: null, source: null}` | 預留結構，尚未接入實際來源 | pending | 新架構預留，status=pending |
| 8 | `data/tw-etf/tw-etf-market-2026-12.json` | 1,584 bytes | 4 檔 | `{meta, market_data: [...]}` | yfinance (免 key) + TWSE/TPEx | ✅ 已產生 | P4-A 已完成，月份檔 |
| 9 | `data/etf-holdings-history/` | 7 個月份檔 | - | 每月 TSV 檔 | 來自 data/etf-holdings.json 快照累積 | 現有 | 歷史資料，不應刪除 |
| 10 | `data/etf-nav-history/` | 3 個月份檔 | - | 每月 CSV 檔 | 來自 etf-nav.json 快照累積 | 現有 | 歷史資料，不應刪除 |
| 11 | `data/stocks.json` | 1.3MB | 1,468 記錄 (stock 1092 / etf 375 / unverified 1) | 混合股票+ETF+unverified | 多源 | 現有 | P6 風險項目，股票+ETF+unverified 混合 |
| 12 | `data/etf-classified.json` | 108KB | - | 分類規則 | 使用者 2026-11 指定 | 現有 | 多標籤可並存 |
| 13 | `data/etf-categories.json` | 2KB | - | 類別定義 | - | 現有 | 多標籤可並存 |
| 14 | `data/etf-yield.json` | 22KB | - | ETF 收益率 | - | 現有 | 共用 |
| 15 | `data/etf-supplement.json` | 3KB | - | ETF 補充資訊 | - | 現有 | 共用 |
| 16 | `data/etf-source-urls.json` | 12KB | - | ETF 資料來源 URL | - | 現有 | 共用 |
| 17 | `data/corporate-actions.json` | 30KB | - | 公司行動登記表 | 每日管線 (skills/data/sanitize_snapshot.py) | 現有 | 跨市場共用 |
| 18 | `data/gaps.json` | 609KB | - | 資料缺口 | - | 現有 | P5/P6 相關 |
| 19 | `data/coverage.json` | 15KB | - | 覆蓋率報告 | - | 現有 | P5/P6 相關 |
| 20 | `data/schema/tw-etf-b.schema.json` | 12KB | - | TW ETF B 方案 Schema | - | 現有 | P5 相關 |
| 21 | `data/schema/v2.2-domain-separation.schema.json` | 16KB | - | 六大領域 Schema | - | 現有 | tw-etf 區塊為 pending |

---

## 3. 目標檔案規劃

| # | 目標檔案 | 類型 | 說明 | 資料來源 | 對應 P5-1 子項 |
|---|--------|------|------|----------|---------------|
| 1 | `data/tw-etf/tw-etf-info.json` | 靜態主資料 (info) | ETF 基本識別資料，不再依賴 stocks.json 承載 ETF 專屬欄位 | etf-meta.json, tw-etf-meta.json, etf-official.json, etf-supplement.json | P5-1-A |
| 2 | `data/tw-etf/tw-etf-holdings-YYYY-MM.json` | 動態狀態 (月份檔) | ETF 持股資料，半月更新頻率 | 投信官方持股頁 + CMoney/yfinance 備援 + MoneyDJ 第三方備援 | P5-1-B |
| 3 | `data/tw-etf/tw-etf-fees.json` | 靜態主資料 (費率) | ETF 費用資料，保留管理費、保管費及其他既有費用欄位 | tw-etf-fees.json (SSOT), etf_fee_rules.FEE_RULES | P5-1-C |
| 4 | `data/tw-etf/tw-etf-nav-YYYY-MM.json` | 動態狀態 (月份檔) | ETF 淨值資料，與 Daily Price 資料語意明確區分 | TWSE_MIS (all_etf.txt), MONEYDJ 備援 | P5-1-D |
| 5 | `data/tw-etf/tw-etf-data-status.json` | 動態狀態 | 來源及更新狀態追蹤 | 現有 data/tw-etf-data-status.json | P5-1-A/B/C/D |

---

## 4. 資料來源盤點

| 資料來源 | 用途 | 市場 | 可用性 | 備註 |
|----------|------|------|--------|------|
| TWSE ETF投資篩選器（官方 CSV） | ETF 基本資料 | TW ETF | ✅ 可用 | https://wwwc.twse.com.tw/zh/ETFortune/etfExcel |
| TPEx ETF投資篩選器（官方 api/etfFilter） | ETF 基本資料 | TW ETF | ✅ 可用 | https://info.tpex.org.tw/api/etfFilter |
| https://mis.twse.com.tw/stock/data/all_etf.txt | ETF 淨值 | TW ETF | ✅ 可用 (366 檔) | TWSE_MIS 主要來源 |
| MoneyDJ | ETF 淨值備援 | TW ETF | ⚠️ 備援 (9 檔) | 僅對兆豐 ETF 使用，保留原始公告日 |
| 投信官網 (富邦/元大/貝萊德等) | ETF 持股 | TW ETF | ⚠️ 部分 (13 家) | 各投信官網持股頁 |
| CMoney/yfinance | ETF 持股備援 | TW ETF | ⚠️ 第三方 | n=null 時前端顯示「—」 |
| MoneyDJ 前十大/全部持股頁 | ETF 持股備援 | TW ETF | ⚠️ 第三方 | 第三方來源 n=null |
| 官方契約 (21 檔) | ETF 費率 | TW ETF | ⚠️ 部分 (21 檔) | FEE_RULES，其餘為 MoneyDJ 參考值 (unverified) |
| TWSE MI_INDEX | 台股行情 | TW Stock / TW ETF | ✅ 可用 | 股票價格來源 |
| SEC EDGAR | 美股財報 | US Stock | ✅ 可用 | 不相關 P5-1 |
| 基金發行商官網 | ETF 費率/資產規模 | TW ETF | ⚠️ 部分 | 需人工確認 |

---

## 5. Writer / Reader / Schema / QA 盤點

### 5.1 Writer

| 元件 | 路徑 | 行數 | P5-1 使用 | 說明 |
|------|------|------|-----------|------|
| 共用 Writer | `skills/data/v2_2_shared_writer.py` | 3225 | ✅ | SCHEMA_REGISTRY 內嵌，支援六大領域，支援 list/object 類型 Upsert |
| B 方案建置 | `scripts/build_tw_etf_b.py` | 655 | ⚠️ 參考 | ETF B 方案遷移/建置程式草稿，--dry-run 預設，--write-data 僅正式遷移階段 |

### 5.2 Reader

| 元件 | 路徑 | 行數 | P5-1 使用 | 讀取資料 | 說明 |
|------|------|------|-----------|----------|------|
| 後端報表 | `scripts/telegram_report.py` | 997 | ✅ | indices, macro, ETF 月份檔 | 優先新月份檔，失敗 fallback 到 indices.json |
| 後端稽核 | `scripts/database_audit.py` | 1389 | ✅ | 資料庫覆蓋率稽核 | 覆蓋率、缺口分析、歷史回補 |
| 後端摘要 | `skills/data/build_digest.py` | 587 | ✅ | 每日市場摘要 + RSS | 優先新月份檔，失敗 fallback |
| 前端讀取 | `assets/js/data-client.js` | 371 | ✅ | indices(), etfs(), macro() | 優先新月份檔，失敗 fallback 到 indices.json |

### 5.3 Schema

| 元件 | 路徑 | 行數 | P5-1 使用 | 狀態 |
|------|------|------|-----------|------|
| 六大領域 Schema | `data/schema/v2.2-domain-separation.schema.json` | 310 | ✅ | tw-etf 區塊為 pending，需切換為 active |
| TW ETF B Schema | `data/schema/tw-etf-b.schema.json` | 254 | ✅ | twEtfMeta + twEtfDataStatus，oneOf + doc_type 判別 |

### 5.4 QA Gate

| 元件 | 路徑 | 行數 | P5-1 使用 | 說明 |
|------|------|------|-----------|------|
| QA Gate | `skills/qa-gate/qa_gate.py` | 2336 | ✅ | --json, --gate, --freshness, --recover 模式，fail-closed |
| QA Gate 結論 | `scripts/ci_qa_verdict.py` | - | ✅ | SCHEMA_VERSION, EXPECTED_CHECKS_TOTAL, REQUIRED_CHECKS |

### 5.5 工作流程

| 元件 | 路徑 | 行數 | P5-1 使用 | 說明 |
|------|------|------|-----------|------|
| 每日更新 Workflow | `.github/workflows/daily-update.yml` | 1175 | ✅ | 五個 job：tw-stock, tw-etf, us-stock, us-etf, global-market |
| CI/QA 判定 | `scripts/ci_qa_verdict.py` | - | ✅ | PR 合併前 QA 驗收 |

### 5.6 狀態紀錄

| 元件 | 路徑 | 行數 | P5-1 使用 | 說明 |
|------|------|------|-----------|------|
| 狀態紀錄 | `scripts/update_state.py` | 700 | ✅ | check, record, holdings-run 子命令，狀態存放於 data/fetch-log.json |

---

## 6. 所有讀取者盤點（需確認是否需要切換至新資料路徑）

| # | 讀取者 | 路徑 | 讀取路徑 | 是否需切換 | 備註 |
|---|--------|------|----------|-----------|------|
| 1 | 前端索引 | `assets/js/data-client.js` | `data/indices.json` (fallback), `data/tw-etf/tw-etf-market-YYYY-MM.json` (優先) | 是 | 優先新月份檔，失敗 fallback |
| 2 | 後端報表 | `scripts/telegram_report.py` | `data/indices.json` (fallback), 新月份檔 (優先) | 是 | 優先新月份檔，失敗 fallback |
| 3 | 後端稽核 | `scripts/database_audit.py` | `data/stocks.json`, `data/etf-*.json` | 是 | 資料庫覆蓋率稽核 |
| 4 | 後端摘要 | `skills/data/build_digest.py` | `data/indices.json` (fallback), 新月份檔 (優先) | 是 | 優先新月份檔，失敗 fallback |
| 5 | QA Gate | `skills/qa-gate/qa_gate.py` | `data/coverage.json`, `data/gaps.json` | 是 | 唯讀掃描 |
| 6 | 日常更新 | `.github/workflows/daily-update.yml` | `data/etf-*.json`, `data/stocks.json` | 是 | 五個 job，tw-etf job 處理 ETF |
| 7 | 持股更新 | `scripts/update_state.py` | `data/etf-holdings.json` | 是 | holdings-run 半月制 |
| 8 | 前端頁面 | `index.html`, `*.html` | 間接透過 data-client.js | 是 | 前端頁面間接讀取 |

---

## 7. 現有 Holdings 更新頻率與來源設定

| 項目 | 內容 | 證據 |
|------|------|------|
| 更新頻率 | 半月制（上半月 1-15 日 / 下半月 16-月底） | `scripts/update_state.py` holdings-run 子命令 |
| 來源設定 | CATHAY, JPMORGAN, ALLIANZ, PRESIDENT, AB, FUBON, CTBC, KGI, FIRSTSEC, FUHHWA, SINOPAC, CAPITAL, TAISHIN, YUANTA_PCF, FUBON+CMONEY, CMONEY, YFINANCE, MEGA, FTFT_MONTHLY, UOBAM, USITC, MONEYDJ_TOP10, NOMURA, MONEYDJ_ALL, POPOSTOCK, ESUN, BLACKROCK | `data/etf-holdings.json` meta.src_counts |
| 更新條件 | 每來源獨立狀態，本期已成功的不重抓，只補失敗與未跑來源 | `scripts/update_state.py` holdings-run |
| 錯誤處理 | 所有持股來源失敗也不得阻擋 ETF NAV；continue-on-error: true | `.github/workflows/daily-update.yml` tw-etf job |
| 失敗隔離 | 單一來源 HTTP 403 不得造成整個 Workflow 失敗 | P5-1 核心需求 |
| 重試機制 | 保留最後一份有效資料；失敗不覆蓋有效資料 | P5-1 核心需求 |

---

## 8. 外部來源錯誤處理方式

| 項目 | 內容 | 證據 |
|------|------|------|
| Cathay HTTP 403 | 不應透過無限重試或其他不穩定方式處理 | P5-1 核心需求 |
| 單一來源失敗 | 不得阻止其他 ETF 繼續更新 | P5-1 核心需求 |
| 單一 ETF 抓取失敗 | 不得阻止其他 ETF 繼續更新 | P5-1 核心需求 |
| 格式改變 | 不得污染其他 ETF 資料 | P5-1 核心需求 |
| 保留最後有效資料 | 失敗不覆蓋有效資料 | P5-1 核心需求 |
| 記錄失敗 | 失敗原因、ETF 代號、來源及發生日期 | P5-1 核心需求 |
| 狀態區分 | complete / partial / deferred / failed | v2_2_shared_writer.py 狀態語意 |
| 實際寫入 | 不得在實際沒有成功寫入資料時回報 complete | v2_2_shared_writer.py 安全性原則 |
| 重試能力 | 保留重試及後續補資料能力 | P5-1 核心需求 |

---

## 9. 對照既有 P1/P2 遷移成果

| 項目 | 內容 | 避免重複遷移 |
|------|------|-------------|
| P1 | 資料遷移階段 1 | ✅ 已完成 (PR #220 已合併) |
| P2 | 資料遷移階段 2 | ✅ 已完成 (PR #220 已合併) |
| P3 | 國際市場獨立化 | ⚠️ 部分完成 (架構遷移，資料完整性待確認) |
| P4-A | TW ETF 月份檔產生 | ✅ 已完成 (data/tw-etf/tw-etf-market-2026-12.json, 4 檔) |
| P4-B | US ETF 月份檔產生 | ✅ 已完成 (data/us-etf/us-etf-market-2026-12.json, 7 檔) |
| Phase D | 遷移後整合驗收 | ✅ 已完成 (QA Gate ALLOW DEPLOY, CI #1448 success) |

**結論**：P1~P4 已完成，P5-1 不得重複遷移或覆蓋既有資料。P5-1 僅處理 TW ETF 核心資料（Meta/Holdings/Fees/NAV）的獨立化。

---

## 10. 遷移風險評估

| # | 風險項目 | 風險等級 | 說明 | 緩和措施 |
|---|----------|----------|------|----------|
| 1 | `stocks.json` 混合股票+ETF+unverified (1468 記錄) | 高 | ETF 與股票未區隔，ETF 可能被誤當作股票處理 | P5-1-A 建立獨立 ETF Meta，不移除 stocks.json 中的 ETF 記錄（保留相容層） |
| 2 | `indices.json` 作為 ETF fallback | 中 | TW/US ETF Reader fallback 到 indices.json，新月份檔生效後 fallback 行為需確認 | P5-1 遷移期間保留舊 Reader 與舊資料，新資料通過驗證後再切換 |
| 3 | 舊 Reader 讀取舊路徑 | 中 | 前端/後端可能仍讀取舊資料路徑 | 逐步切換 Reader，保留舊 Reader 作為相容層 |
| 4 | Cathay HTTP 403 | 中 | 單一來源失敗可能造成整個 Workflow 失敗 | 失敗隔離：單一 ETF 來源失敗不得阻止其他 ETF 繼續更新 |
| 5 | 費率驗證狀態 | 中 | 21 檔官方契約，其餘為 MoneyDJ 參考值 (unverified) | 保留 unverified 狀態，不將 MoneyDJ 參考值升格為權威 |
| 6 | Holdings 半月更新 | 低 | 每 15 天更新一次，不因每日 Daily Update 而強制重新抓取全部 Holdings | 保留半月更新頻率，已有有效資料且尚未到更新期限時不重複抓取 |
| 7 | NAV 與 Daily Price 語意區分 | 中 | 不得將市場成交價誤當成 NAV | P5-1-D 明確區分 NAV 與 Daily Price 資料語意 |

---

## 11. 回滾方式

| 風險項目 | 回滾方式 | 說明 |
|----------|----------|------|
| 新資料驗證失敗 | 保留舊資料不刪除，舊 Reader 繼續使用 | 不得在新資料尚未通過驗證前，直接移除舊 Reader 或舊資料 |
| 寫入失敗 | 原子寫入失敗時原檔不動，無殘留暫存 | v2_2_shared_writer.py atomic_write_json |
| Schema 驗證失敗 | validate(doc) 非空 → 拒絕替換，原檔完整保留 | v2_2_shared_writer.py atomic_write_json |
| 外部來源失敗 | 保留最後一份有效資料，狀態標記為 failed/deferred | 單一來源失敗不得阻止其他 ETF 繼續更新 |
| 遷移後資料不一致 | 新舊資料對帳，差異記錄並人工確認 | 遷移前保留舊資料，新舊資料必須進行對帳 |

---

## 12. 執行前盤點結論

| 項目 | 內容 |
|------|------|
| 現有 ETF 檔案數 | 21 個相關檔案/目錄 |
| 目標檔案數 | 5 個新獨立檔案 (tw-etf-info.json, tw-etf-holdings-YYYY-MM.json, tw-etf-fees.json, tw-etf-nav-YYYY-MM.json, tw-etf-data-status.json) |
| 資料來源 | TWSE/TPEx 官方、投信官網、CMoney/yfinance、MoneyDJ、基金發行商官網 |
| Writer | skills/data/v2_2_shared_writer.py (必須沿用，不得另建) |
| Reader | 4 個後端/前端 Reader，需逐步切換至新資料路徑 |
| Workflow | .github/workflows/daily-update.yml，tw-etf job 處理 ETF |
| QA | skills/qa-gate/qa_gate.py，fail-closed |
| 遷移風險 | 7 項已識別，均有緩和措施 |
| 回滾方式 | 保留舊資料、原子寫入、Schema 驗證失敗拒絕、外部來源失敗隔離 |

---

## 13. 執行前盤點完成確認

| 確認項目 | 狀態 |
|----------|------|
| 現有檔案盤點 | ✅ 完成 (21 個檔案/目錄) |
| 目標檔案規劃 | ✅ 完成 (5 個新獨立檔案) |
| 資料來源盤點 | ✅ 完成 |
| Writer/Reader/Schema/QA 盤點 | ✅ 完成 |
| 所有讀取者盤點 | ✅ 完成 (8 個讀取者) |
| Holdings 更新頻率確認 | ✅ 完成 (半月制) |
| 外部來源錯誤處理確認 | ✅ 完成 |
| 對照 P1/P2 遷移成果 | ✅ 完成 (P1~P4 已完成，不重複) |
| 遷移風險評估 | ✅ 完成 (7 項風險，均有緩和措施) |
| 回滾方式規劃 | ✅ 完成 |
| 不刪除舊資料 | ✅ 確認 |
| 不執行實際遷移 | ✅ 確認 |
| 不修改 main | ✅ 確認 |
| 不建立新 PR | ✅ 確認 (沿用 PR #223) |

---

## 14. 下一步

本執行前盤點報告已完成。P5-1 實際資料遷移**不得在此階段啟動**，必須等待：

1. 人工審查及批准本執行前盤點報告
2. 人工批准 P5-1 實際遷移 Draft PR
3. P5-1 Draft PR 建立後，才能開始實際資料遷移

遷移期間必須維持網站正常運作，不得在新資料尚未通過驗證前，直接移除舊 Reader 或舊資料。

◕‿◕ 執行前盤點報告已完成，停止等待人工審查。

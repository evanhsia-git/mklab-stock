# ETF 資料庫第二階段（Phase 2）重啟前完整環境盤點報告

**報告日期**：2026-12-19 (Asia/Taipei)
**盤點範圍**：evanhsia-git/mklab-stock Repository 僅讀盤點
**基準 SHA**：a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0 (main HEAD) —— **歷史紀錄：盤點於 2026-12-19，已非最新 main**
**報告目錄**：docs/etf-audit/PHASE2_CURRENT_STATE_AUDIT.md (本檔)

---

## 1. main HEAD SHA 及盤點時間

**基準核對說明**：本報告首版建立於 2026-12-19 23:31（Asia/Taipei）。當時 main HEAD 為 `a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0`（PR #201 的 merge commit）；PR #201 功能 commit `a1a22be75988f5c2a9e8bd15e54011fee8b4baa7` 與該 merge commit 的 Git tree SHA 相同（`21b0332594f63dbecf177b31cc07883ba86c4754`），因此其檔案內容一致，但本報告統一以當時 main HEAD `a232dc3` 作為可追溯基準。`01d4748f82fb54fd66283236bb2d675f241bcda0` 是之後更新 main 的 commit，不是本報告首版建立時的基準。

| 項目 | 值 |
|------|-----|
| main HEAD SHA | `a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0` (歷史：2026-12-19 盤點時) |
| 工作目錄狀態 | 乾淨 (無未提交變更) |
| 盤點時間 | 2026-12-19 (Asia/Taipei) |
| 盤點模式 | 唯讀，不修改任何正式程式或資料 |

---

## 2. PR #82 原始規劃及目前狀態

### 2.1 PR #82 基本信息

| 項目 | 值 |
|------|-----|
| PR 編號 | #82 |
| 標題 | `[Draft] plan(etf): Phase 2 TW 動態狀態與持股管理(三天觀察12/14執行)` |
| 狀態 | OPEN (Draft) |
| Mergeable | MERGEABLE |
| Head Branch | `plan/etf-phase2-tw-dynamic-holdings` |
| Base Branch | `main` |
| Commits | 1 筆 (`c297da14839485a256210f12cce1b4d3ab2f4889`) |
| 變更檔案 | 1 個 (`docs/etf-audit/PHASE2_TW_DYNAMIC_HOLDINGS_TODO.md`, +52/-0) |
| PR 網址 | https://github.com/evanhsia-git/mklab-stock/pull/82 |

### 2.2 PR #82 TODO 文件內容

PR #82 僅新增一個 TODO 檢查清單文件 `docs/etf-audit/PHASE2_TW_DYNAMIC_HOLDINGS_TODO.md` (52 行)，位於 PR 分支中，未合併到 main。該文件為 Phase 2 執行檢查清單，未在 main 上實作任何程式碼。

### 2.3 相關開啟的 PR

| PR 編號 | 狀態 | 標題 | 與 Phase 2 關聯 |
|---------|------|------|----------------|
| #82 | OPEN (Draft) | Phase 2 TW 動態狀態與持股管理 | 本 PR 本身 |
| #83 | OPEN (Draft) | Phase 3 TW 歷史月檔與 US ETF 獨立化 | 後續階段，與 Phase 2 有依賴 |
| #56 | OPEN (Draft) | Dots AI 維運主管與受控自動修復架構 | 與 ETF Phase 2 無直接關聯 |

---

## 3. Phase 1 完成狀態

Phase 1 (P0-P4) 的詳細完成情況記錄於 `docs/etf-audit/PHASE2_HANDOFF.md` (2026-12-05)，基於分支 `agent-hermes-etf-phase2-20261205`。以下為該 HANDOFF 中記錄的 Phase 1 完成項目：

### 3.1 Phase 1 已完成項目 (P0-P4)

| 分類 | 項目 | 狀態 | 證據 |
|------|------|------|------|
| P0 | 稽核文字/邏輯動態化 | ✅ 已完成 | PHASE2_HANDOFF.md Section G |
| P0 | fee_verified 跨檔一致性 | ✅ 已完成 | PHASE2_HANDOFF.md Section G |
| P0 | 0053 NAV gap 狀態重新核對 | ✅ 已完成 | data/etf-nav.json（record_date=2026-12-18） |
| P0 | coverage/gaps 重算 | ✅ 已完成 | PHASE2_HANDOFF.md Section G |
| P1 | 006204 持股修復 (n=0→277 筆) | ✅ 已完成 | PHASE2_HANDOFF.md Section C |
| P1 | JPMorgan 本地入庫 (55/63 筆) | ✅ 已完成 | PHASE2_HANDOFF.md Section C |
| P1 | U 尾品質標記 | ✅ 已完成 | PHASE2_HANDOFF.md Section C |
| P2 | U6 meta 六檔 (00635U/00642U/00738U/00682U/00693U/00763U) | ✅ 已完成 | PHASE2_HANDOFF.md Section D |
| P3 | 費率 11 檔 official_verified | ✅ 已完成 | PHASE2_HANDOFF.md Section D |
| P4 | 官方網址 11 檔 verified (107/118 verified, 11 partial) | ✅ 已完成 | docs/etf-audit/HANDOFF.md |

### 3.2 Phase 1 資料完整度 (母體 = 375 檔 ETF，2026-12-19 統計)

**重要註記**：370 僅能作為歷史基準（PHASE2_HANDOFF.md 記錄的 2026-12-05 狀態）。目前正式母體為 **375 檔 ETF**。

| 資料集 | 歷史基準 (2026-12-05) | 目前 (2026-12-19) | 備註 |
|--------|--------|--------|------|
| etf-meta | 364 (98.38%) | **375 (100%)** | +U6 六檔 + 4 檔新上市 ETF |
| etf-holdings | 365 鍵 | **372 條目** | 371 檔三者共有 + 4 檔缺 Holdings + 1 檔孤兒 00986B |
| etf-nav | 369/370 (99.73%)（2026-12-05 歷史基準） | **375/375 (100%)** | 2026-12-19 基準資料：375 筆均有 NAV 數值；TWSE_MIS 366、MoneyDJ 備援 9；0053 record_date=2026-12-18 |
| etf-fees | 359 (97.03%) | **369 (98.40%)** | +11 檔 official_verified；缺 6 檔新上市 ETF (00421A/00422A/00423A/00425A/009830/00993B)，尚未抓取費率。etf-fees.csv 共 370 列，其中 00986B 不屬於 ETF 母體，有效覆蓋 369/375 |
| 官方網址 | 107/118 verified | **107 verified, 11 partial** | 118 檔總數，11 檔保持 partial |

**ETF 母體分布 (2026-12-19)**：
- **371 檔**：三者共有 (etf-meta / stocks.json / etf-holdings)
- **4 檔缺少 Holdings**：00423A, 00425A, 00993B, 009830 (新上市 ETF，尚未抓取持股)
- **1 檔 Holdings 孤兒資料**：00986B (n=None, src=CMONEY, items=10，不在 etf-meta/stocks.json，可能為舊資料或已下市 ETF，**不可直接刪除**)

**關於 364 + 6 + 4 與 375 的差異**：歷史基準 364 檔 + U6 六檔 + 4 檔新上市 ETF = 374 檔，與目前 375 檔相差 1 檔。此差異目前**未完成集合層級的逐檔核對**，暫列為未解事項。不得將推測寫成事實。以最新 main 實際檔案盤點出的 **375 檔 ETF 母體**為目前統計基準。後續若要修正數字，必須提供逐檔代碼及集合差異清單。

### 3.3 Phase 1 未完成事項 (代碼/問題/原因)

| # | 問題 | 原因 | 已嘗試 | 下一步 |
|---|------|------|--------|--------|
| 1 | 00420A、009833 持股 | 野村 API 502 (暫態) | 本地重試 3 次 | 例行班自然補上 |
| 2 | 00419A 持股 | 施羅德官網 403 (WAF 擋 datacenter IP) | MoneyDJ_TOP10 備援但無日期 | 家用 IP 採集官方持股頁 |
| 3 | 009834/009835 持股 | VPS 403；CSV 72 檔 vs 頁面 61 檔 fail-closed | Actions 能抓但拒寫 | 家用 IP 下載 CSV＋頁面比對 |
| 4 | 00996A 持股 | 兆豐 trade_pcf.aspx 403 | VPS＋Actions 皆然 | 家用 IP 採集或 CMoney 備援 |
| 5 | JPMorgan 正式排程班入庫 | **非 fail-closed 問題** — partial 狀態可正常推送，失敗來源由 21:00 補跑班自癒 | parser 本地驗證通過 | 觀察部分失敗後的補跑結果，不修改 workflow |
| 6 | 00682U K 線 242 根 | 低流動性無成交日或母庫缺失 | 三源核實上市日 | PARTIAL_KLINE_CANDIDATE gap (P3) |
| 7 | coverage audit_cutoff=2026-11-27 | 政策決策，維持現狀 | — | — |

### 3.4 Phase 1 QA 結果

| 檢查 | 結果 |
|------|------|
| pytest tests/（排除 7 個腳本型檔；獨立 pytest 執行口徑） | 271 passed, 14 subtests passed（此數字是 pytest 輸出，不與下列 run_all 檔案數相加） |
| qa_gate.py --gate | ALLOW DEPLOY (Critical 0; warnings 9 為既有項) |
| test_known_errors.py | 231/231 PASS |
| database_audit.py (full) | coverage 23 區塊／gaps 16 條重算完成 |
| 母體雙向比對 | meta 375/375、fees 369/375 (98.40%)、holdings 372/375、nav 375/375 (100%) |
| CSV 驗證 | etf-fees.csv 370 列（其中 00986B 不屬於 ETF 母體，有效覆蓋 369/375，缺 6 檔新上市 ETF）、sym 全非空、utf-8-sig 欄序不變 |
| 禁區檢查 | git diff 含 prices/kline/history/manifest 者＝0 |

---

## 4. TW ETF 現有資料檔案清單

### 4.1 主要 ETF 資料檔案

| 檔案 | 大小 | 資料筆數 | 結構 | 最後更新 | 主要讀取端 | 主要寫入端 | 容量風險 |
|------|------|---------|------|---------|-----------|-----------|---------|
| data/stocks.json | 1,320,697 bytes | 1,468 筆 (ETF 375) | {meta, stocks} | 2026-12-19 | 前端、QA、測試 | fetch_data.py, integrate_etf_holdings.py | 中 (接近 1,200 KiB 目標) |
| data/etf-meta.json | 353,044 bytes | 375 檔 ETF | {meta, etfs} | 2026-12-19 | 前端、QA、測試 | fetch_etf_meta.py, classify_etf.py | 低 |
| data/etf-holdings.json | 682,984 bytes | 372 條目 | {meta, holdings} | meta.as_of=2026-11-05（語意未證實） | integrate_etf_holdings.py, data_rules.py, 前端 | fetch_etf_holdings_*.py, accumulate_etf_holdings_history.py | 低 |
| data/etf-nav.json | 50,751 bytes | NAV 資料 | {meta, navs} | 2026-12-19 | 前端、QA | fetch_etf_nav.py | 低 |
| data/etf-yield.json | 22,024 bytes | 績效資料 | — | 2026-12-19 | 前端 | fetch_etf_yield.py | 低 |
| data/etf-fees.csv | 60,080 bytes | 370 列 | CSV | 2026-12-19 | QA、測試 | fetch_etf_fees.py | 低 |
| data/etf-official.json | 140,034 bytes | 官方資料 | — | 2026-12-19 | — | — | 低 |
| data/etf-shares.json | 125,812 bytes | 股數資料 | — | 2026-12-04 | — | — | 低 |
| data/etf-categories.json | 2,296 bytes | 分類資料 | — | 2026-12-04 | — | classify_etf.py | 低 |
| data/etf-supplement.json | 3,536 bytes | 補充資料 | — | 2026-12-04 | — | — | 低 |
| data/etf-source-urls.json | 12,548 bytes | 來源網址 | — | 2026-11-03 | — | — | 低 |
| data/tw-etf-data-status.json | 292,741 bytes | 狀態資料 | {schema_version, doc_type, ...} | 2026-12-19 | QA、前端 | — | 低 |
| data/tw-etf-fees.json | 485,702 bytes | 費用資料 | — | 2026-12-12 | — | — | 低 |
| data/tw-etf-meta.json | 691,489 bytes | Meta 資料 | — | 2026-12-19 | — | — | 低 |
| data/etf-price-history-bfill.json | 2,636,032 bytes | 價格歷史 | — | 2026-12-09 | — | — | 高 (2.6 MB) |
| data/etf-holdings-history/index.json | 4,096 bytes | 歷史索引 | — | — | — | accumulate_etf_holdings_history.py | 低 |

### 4.2 stocks.json 與 etf-holdings.json 的資料邊界

**stocks.json 中的 ETF 欄位** (375 筆 ETF 記錄)：
```
sym, name, price, open, high, low, volume, market_cap, ind, chg, rank,
listing_date, source, quality, price_asof, trading_status, security_type,
chg_1m, chg_3m, chg_6m, chg_5d, chg_20d, chg_60d, chg_120d, chg_180d, chg_1y,
ytd, pos52w_level, ma5, ma10, ma20, ma30, rsi14, macd_dif, macd_dea, macd_hist,
kd_k, kd_d, corporate_action
```

**etf-holdings.json 中的 ETF 持股欄位** (372 條目)：
```
asof, aum, distributions, extra, fees_official, futures, holders, issuer,
items, market, n, n_listed, name, nav, nav_official, nav_per_unit, note,
official_url, scale, source_note, src, units
```

**資料邊界評估**：
- stocks.json 中 **不再包含** `holdings_count` 和 `holdings_source` (PR #201 已移除)
- stocks.json 中 **不包含** ETF 持股明細 (items)，持股明細完全獨立於 etf-holdings.json
- stocks.json 中的 ETF 記錄僅包含基本行情、財務、技術指標欄位
- etf-holdings.json 包含完整的持股明細 (items)、NAV、費用等持股相關資料
- **結論**：ETF 持股資料已完全獨立於 stocks.json，沒有不必要的資料混入股票主資料

---

## 5. Holdings 現況及資料流

### 5.1 Holdings 檔案資訊

| 項目 | 值 | 說明 |
|------|-----|------|
| 檔案 | `data/etf-holdings.json` | 獨立 ETF 持股資料檔 |
| 條目數 | 372 | `holdings` 物件的鍵數 |
| meta.as_of | 2026-11-05 | **原始欄位值**；語意未由寫入端證實，不可視為最後完整更新日 |
| n 欄位不為 null | 190/372 | 可證實的成份股總數 (官方直出完整清單) |
| n 欄位為 null | 182/372 | 僅取得權重前 10 大，無法證實總數，前端顯示「—」 |
| src 欄位完整度 | 372/372 | 所有條目都有來源標記 |
| items 欄位完整度 | 372/372 | 所有條目都有成份股列表 |
| SHA-256 | `d3d7033174f7539be63e2fe7bee2eb5970ee18fa5172cb017a632d45690bc38a` | 檔案內容雜湊 |
| 來源 | 富邦/元大/貝萊德官方持股頁 + CMoney/yfinance 備援 + MoneyDJ 前十大備援 | — |

#### Holdings 新鮮度統計 (基於個別 holdings.asof)

| 統計項目 | 數值 | 說明 |
|---------|------|------|
| 最新 asof 日期 | 2026-12-16 | 個別資料所屬日期 |
| 最舊 asof 日期 | 2025-05-06 | 個別資料所屬日期 |
| 30 天內筆數 | 146 筆 | asof >= 2026-11-19；僅計有 asof 的 200 筆 |
| 60 天內筆數 | 197 筆 | asof >= 2026-10-20；僅計有 asof 的 200 筆 |
| 90 天以上筆數 | 3 筆 | asof < 2026-09-20；僅計有 asof 的 200 筆 |
| 180 天以上筆數 | 3 筆 | asof < 2026-06-22；僅計有 asof 的 200 筆 |
| 缺少 asof 筆數 | 172 筆 | 372 條目中有 200 筆具備 asof；172 筆日期缺漏，不能直接視為新鮮或 stale |
| meta.as_of 欄位值 | 2026-11-05 | 原始欄位值；語意未證實，不可視為最後完整更新日 |

**日期定義區分**：
- **meta.as_of (2026-11-05)**：檔案中的既有欄位值；本次查核的歷史程式碼未能證實其代表最後完整更新日
- **個別資料所屬日期 (holdings[].asof)**：各條目持股資料的實際日期，範圍 2025-05-06 ~ 2026-12-16
- **實際抓取時間**：執行 fetch_etf_holdings_*.py 的時間點，不等於 asof 日期

**關鍵發現**：不得將 meta.as_of 誤用為資料新鮮度指標。372 筆中有 172 筆缺少個別 asof，應列為「新鮮度未知」；有 asof 的 200 筆中，146 筆在 30 天內、197 筆在 60 天內，3 筆超過 90 天（亦有 3 筆超過 180 天）。缺少日期不得直接推定資料 stale。

### 5.2 Holdings 來源分布

| 來源 | 條目數 |
|------|-------|
| CMoney | 206 |
| YUANTA_PCF | 37 |
| FUBON+CMONEY | 13 |
| CATHAY | 31 |
| FUBON | 19 |
| MEGA | 9 |
| JPMORGAN | 4 |
| ALLIANZ | 4 |
| PRESIDENT | 4 |
| FUHHWA | 4 |
| CAPITAL | 4 |
| TAISHIN | 3 |
| CTBC | 3 |
| HUA NAN | 3 |
| NOMURA | 5 |
| ALL Others | ≤2 each |

### 5.3 Holdings 資料流 (GitHub Actions daily-update.yml)

```
tw-etf-holdings (半月制：1-15 日 / 16-月底)
    │
    ▼
scripts/update_state.py holdings-run --defer-final-status
    │
    ▼
skills/data/accumulate_etf_holdings_history.py  (累積歷史快照)
    │
    ▼
scripts/verify_pcf_nav.py  (驗證 PCF 與 NAV 一致性)
    │
    ▼
(QA Gate: qa_gate.py --gate)
    │
    ▼
scripts/update_state.py holdings-finalize  (QA 通過後標記成功)
    │
    ▼
git push 到 main
```

**失敗處理**：
- **partial 狀態可正常推送**：部分來源失敗時，status 為 "partial"，job 不 fail，資料仍可推送至 main
- **只有全部來源失敗**才會 status = "failed"，導致 job fail，不推送資料
- 失敗狀態僅記錄在 workspace，不 push 到遠端，下個 run 由 due-gate 自癒重跑
- **不修改現有 workflow**：保持 fail-closed 於「全部來源失敗」的情境，對部分失敗採 partial 允許推送

---


## 5.4 ETF Holdings 狀態管理 (設計層面)

為了正確區分不同類型的 Holdings 資料狀態，提出以下分類：

| 狀態 | 定義 | 適用情境 | 是否需要抓取 |
|------|------|---------|---------|
| **available** | 有完整持股明細 (items 不為空且覆蓋完整持股清單，非僅 TOP10) | 正常交易 ETF，持股資料已官方完整揭露 | 定期重新驗證 |
| **available_partial** | 僅有 TOP10 部分持股資料，非完整清單 | 來源僅提供前十大成分股，無法取得完整持股 | 是，優先補抓完整清單 |
| **pending_disclosure** | 新上市 ETF，尚未揭露持股資料 | 00423A, 00425A, 00993B, 009830 等新上市 ETF | 是，但非失敗，等待官方揭露 |
| **source_failed** | 抓取嘗試但來源失敗 (403, 502 等) | 施羅德/貝萊德/兆豐官網 403 | 是，需替代策略 |
| **stale** | 持股資料超過 90 天未更新 | 部分 ETF asof 超過 90 天 | 是，優先補抓 |
| **suspended_not_applicable** | 有明確官方證據確認停牌，且因此不適用持股資料 | 僅限逐檔核實的停牌 ETF；不得因 NAV/holdings 缺值推定停牌 | 否，保持 null |

**stale 與 source_failed 同時發生時的處理方式**：
- 若某檔 ETF 同時為 stale 且 source_failed，優先標記為 **source_failed**，因為這表示資料來源本身不可用，而非僅是時間過久。
- 21:00 補跑班會先嘗試 source_failed 的來源，若來源恢復則更新資料並移除 stale 標記；若來源仍失敗，則維持 source_failed 狀態，stale 時間繼續累計。
- 不將 stale 誤判為資料可用，不將 source_failed 誤判為資料缺失。

**關鍵原則**：
- 新上市 ETF 尚未揭露資料，**不得視為抓取失敗**，應標記為 pending_disclosure
- **不得產生假持股或空白有效資料**，n=null 時前端顯示「—」而非錯誤的 0
- available 與 available_partial 必須嚴格區分：僅有 TOP10 資料的 ETF 不得宣稱為「完整持股資料」
- 舊資料保護：未驗證的第三方資料不得覆蓋較新的有效官方資料

### 5.4.1 Holdings 狀態儲存位置評估

必須能表達「沒有 holdings 條目的 ETF」狀態（如新上市 ETF 尚未揭露持股），不新增重複資料檔，不修改正式程式。

| 儲存位置 | 優點 | 缺點 | 結論 |
|---------|------|------|------|
| **data/etf-meta.json** | 已有 375 檔 ETF 完整清單，每個 ETF 已有 sym、name、listing_date 等欄位，可擴充 holdings_status 欄位 | 需在每個 etf 條目中新增 holdings_status 欄位，不改變既有結構 | **建議採用** — 自然的 ETF 主資料載體，可直接關聯 sym |
| **data/etf-holdings.json** | 已有持股資料結構 | 僅保存實際持股資料，**不應**儲存狀態，因為沒有 holdings 條目的 ETF 無法在此表達狀態 | 不採用為主要狀態儲存 |
| 新增獨立狀態檔案 | 結構清晰，不影響現有檔案 | 違反「不新增重複資料檔」原則 | **不採用** |

**建議**：沿用 `data/etf-meta.json`，在每個 ETF 條目中新增 `holdings_status` 欄位（available / available_partial / pending_disclosure / source_failed / stale / suspended_not_applicable），並保留 `holdings_asof` 記錄最後抓取日期。`data/etf-holdings.json` 僅保存實際持股資料，不建立空白 holdings 假資料。這樣可以：
1. 表達「沒有 holdings 條目的 ETF」狀態（pending_disclosure）
2. 不新增重複資料檔
3. 不修改正式程式（僅擴充現有欄位）
4. 與 stocks.json 的 ETF 記錄透過 sym 對應

## 6. Builder / Validator / Reader / Writer 盤點

### 6.1 ETF 資料抓取程式 (Builder)

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| skills/data/fetch_etf_meta.py | ETF 基本資料抓取 | TWSE/MOPS API | data/etf-meta.json | 週日 (tw-etf-meta) |
| skills/data/fetch_etf_nav.py | ETF NAV 抓取 | TWSE MIS all_etf.txt | data/etf-nav.json | 每日 (tw-etf-nav) |
| skills/data/fetch_etf_yield.py | ETF 績效抓取 | — | data/etf-yield.json | 每日 (tw-etf-nav) |
| skills/data/fetch_etf_holdings_cathay.py | 國泰持股抓取 | 國泰官網 | data/etf-holdings.json | 半月制 |
| skills/data/fetch_etf_holdings_active.py | 主動式 ETF 持股 | 多個來源 | data/etf-holdings.json | 半月制 |
| skills/data/fetch_etf_holdings_ftft_monthly.py | 富邦月線持股 | 富邦官網 | data/etf-holdings.json | 半月制 |
| skills/data/fetch_etf_holdings_uobam.py | 聯博持股 | 聯博官網 | data/etf-holdings.json | 半月制 |
| skills/data/fetch_etf_holdings_usitc.py | USITC 持股 | USITC 官網 | data/etf-holdings.json | 半月制 |

### 6.2 ETF Holdings Builder

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| skills/data/integrate_etf_holdings.py | 將 holdings 寫入 stocks.json | data/etf-holdings.json, data/stocks.json | data/stocks.json | 半月制 (整合到 tw-etf-holdings job) |
| skills/data/integrate_etf_extras.py | ETF 補充資料 (規模/受益人數/分類/保管費) | — | data/stocks.json | 週日 (tw-etf-meta) |
| skills/data/accumulate_etf_holdings_history.py | 持股歷史累積 | data/etf-holdings.json | data/etf-holdings-history/ | 半月制 |

### 6.3 ETF 資料整合程式

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| skills/data/classify_etf.py | ETF 分類 | data/etf-meta.json | data/etf-categories.json | 週日 (tw-etf-meta) |
| skills/data/compute_indicators.py | 技術指標計算 | data/stocks.json | data/stocks.json | 週日 (tw-etf-meta) |

### 6.4 Validator

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| skills/qa-gate/qa_gate.py | QA Gate 閘門 | 所有 data/*.json | 判定 ALLOW/BLOCK | 每個 tw-etf job 結束前 |
| skills/data/data_rules.py | 資料品質規則 (ETF_) | data/stocks.json, data/etf-holdings.json, data/etf-meta.json | 錯誤清單 | tw-etf-qa 步驟 |
| scripts/verify_pcf_nav.py | PCF 與 NAV 驗證 | data/etf-holdings.json, data/etf-nav.json | 驗證結果 | 半月制 (tw-etf-holdings) |
| scripts/database_audit.py | 資料庫覆蓋率稽核 | 所有 data/*.json | coverage/gaps 報告 | QA Gate |

### 6.5 Reader

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| 前端 HTML/JavaScript | ETF 顯示 | data/etf-*.json, data/stocks.json | 網頁呈現 | 用戶瀏覽 |
| scripts/update_state.py | 狀態查詢 | data/etf-holdings.json (間接) | 狀態紀錄 | 每個 workflow job |

### 6.6 Writer

| 程式 | 責任 | 輸入 | 輸出 | 執行條件 |
|------|------|------|------|---------|
| skills/data/fetch_etf_meta.py | 寫入 etf-meta | TWSE/MOPS API | data/etf-meta.json | 週日 |
| skills/data/fetch_etf_nav.py | 寫入 etf-nav | TWSE MIS | data/etf-nav.json | 每日 |
| skills/data/fetch_etf_holdings_*.py | 寫入 etf-holdings | 各官網 | data/etf-holdings.json | 半月制 |
| skills/data/integrate_etf_holdings.py | 寫入 stocks.json (holdings 欄位) | data/etf-holdings.json | data/stocks.json | 半月制 |

---

## 7. GitHub Actions 排程及執行機制

### 7.1 daily-update.yml 排程

| Cron (Taipei) | 週別 | 觸發的 tw-etf 子任務 | 說明 |
|---------------|------|---------------------|------|
| 30 9 * * 1-5 | 週一~五 17:30 | tw-etf-nav, tw-etf-holdings (+ tw-etf-qa 如果週一) | 台股晚班 |
| 30 10 * * 6,0 | 週六 18:30 / 週日 18:30 | tw-etf-meta (如果週日) | 週末班 (週日更新 ETF Meta) |
| 0 13 * * * | 每日 21:00 | ckd tw-etf-nav/holdings/meta/qa | 到期補跑班 |
| 0 15 * * 0-4 | 週一~五 23:00 | ckd tw-etf-nav/holdings/meta/qa | 最終補跑 |
| 30 22 * * 1-5 | 週二~六 06:30 | ckd tw-etf-nav/holdings/meta/qa | 跨市場自癒 (美股班補檢台股 ETF NAV) |

### 7.2 tw-etf 資料流 (依序)

```
schedule-guard (驗證排程時段)
    │
    ▼
tw-etf job (concurrency: mklab-git-push)
    │
    ├─ 同步至最新 origin/main
    ├─ 到期判斷 (due-gate)
    │   ├─ tw-etf-nav (每日 NAV + 績效)
    │   ├─ tw-etf-holdings (半月制持股)
    │   ├─ tw-etf-meta (週日 Meta + 分類 + 指標 + ETF B 雙寫)
    │   └─ tw-etf-qa (週一 ETF 品質規則)
    ├─ QA Gate (qa_gate.py --gate)
    ├─ 記錄成功/失敗狀態
    └─ git push (ci_commit_push.sh v2.2)
```

### 7.3 失敗處理機制

| 機制 | 說明 |
|------|------|
| due-gate | 檢查每個子任務是否到期，未到期不執行 |
| partial 推送 | 部分來源失敗時，status = "partial"，job 不 fail，資料仍可推送 |
| 全部失敗 | 只有當所有來源都失敗時，status = "failed"，job fail，不推送 |
| fail-open | 僅適用於 due-gate 檢查器異常時，採 fail-open 執行更新 |
| 自癒 | 下個 run 由 due-gate 判斷自癒重跑失敗任務 |
| 狀態記錄 | 失敗狀態僅記錄在 workspace，不 push 到遠端 |
| concurrency | workflow 層：data-update (single)，job 層：mklab-git-push (max) |
| push 腳本 | scripts/ci_commit_push.sh v2.2 (白名單、衝突中止、重試 5 次) |

---

## 8. QA Gate 覆蓋狀況

### 8.1 QA Gate 檢查項目 (qa_gate.py --gate)

| 檢查類別 | 覆蓋範圍 | ETF 相關 |
|---------|---------|---------|
| JSON 語法 | 所有 data/*.json | ✅ |
| Schema 驗證 | data/stocks.json (master.schema.json) | ✅ |
| 資料檔案大小預算 | etf-holdings.json 使用 gzip 容量 | ✅ |
| security_type 檢查 | stocks.json 每筆記錄 | ✅ (stock/etf/bond_etf/...) |
| etf-meta 計數 | etf-meta.json etfs 陣列長度 | ✅ |
| 其他 QA 檢查 | 見 qa_gate.py | ✅ |

### 8.2 ETF 資料品質規則 (data_rules.py)

| 規則函數 | 責任 |
|---------|------|
| sanitize_etf_holdings_doc(doc) | ETF holdings 文件清理驗證 |
| etf_holdings_n(items_len, src) | ETF 持股數量計算 |
| select_etf_holding_targets(stocks, holdings, meta) | ETF 持股目標選取 |
| sanitize_us_etfs_doc(doc) | US ETF 文件清理 |

### 8.3 ETF 相關測試文件

| 測試文件 | 目的 |
|---------|------|
| tests/test_etf_holdings.py | ETF 持股基本測試 |
| tests/test_etf_holdings_active.py | 主動式 ETF 持股測試 |
| tests/test_etf_meta_2026_11_15.py | ETF Meta 測試 |
| tests/test_etf_meta_preservation.py | ETF Meta 保護測試 (5 組回歸測試) |
| tests/test_etf_nav.py | ETF NAV 測試 |
| tests/test_futures_etf_scope.py | 期貨 ETF 範圍測試 |
| tests/test_tw_etf_b_schema.py | ETF B Schema 測試 |

---

## 9. 已完成、部分完成、未完成項目 (Phase 2 需求重新評估)

基於 PR #82 原始計畫重新評估：

| 項目 | 分類 | 說明 | 證據 |
|------|------|------|------|
| 欄位與讀寫端盤點 | 已完成 | stocks.json 與 etf-holdings.json 欄位邊界清晰，PR #201 已移除重複欄位 | 第 4.2 節 |
| 缺值語義 | 已完成 | null = 停牌/缺值合法，缺席不驗證 | master.schema.json x-notes |
| 資料來源與日期 | 已完成 | 每個欄位都有 source/price_asof/asof | etf-meta.json, etf-holdings.json |
| Holdings 獨立資料域 | 已完成 | etf-holdings.json 獨於 stocks.json | PR #201 已移除 holdings_count/source |
| 來源失敗保護 | 已完成 | partial 狀態可正常推送，只有全部來源失敗才阻止推送，無需修改 workflow | Section 7.3、15.6 |
| 舊新資料比對 | 部分完成 | coverage/gaps 重算，但未對所有欄位進行舊新比對 | PHASE2_HANDOFF.md Section G |
| 相容切換 | 未完成 | 無明確的舊新架構切換機制 | — |
| QA Gate 與 Pages 驗證 | 已完成 | qa_gate.py --gate 通過，GitHub Pages 部署機制存在 | 第 8 節 |
| 回復方案 | 未完成 | 無明確的回復方案文件 | — |

---

## 10. 現有架構問題與風險

| 風險項目 | 說明 | 嚴重度 | 證據 |
|---------|------|--------|------|
| 持股來源 403 | 施羅德/貝萊德/兆豐官網 403 (WAF 擋 datacenter IP)，無法從 VPS/Actions 抓取 | 高 | PHASE2_HANDOFF.md Section E 項目 2-4 |
| Holdings 新鮮度 | 372 筆中 172 筆缺少個別 asof（新鮮度未知）；有日期的 200 筆中 3 筆超過 90 天 | 中 | 第 5.1 節 |
| ETF 母體一致性 | 371 檔三者共有，4 檔缺 Holdings (00423A/00425A/00993B/009830)，1 檔孤兒 00986B | 中 | 第 3.2、15.3 節 |
| stocks.json 體積 | 1,320,697 bytes (1,289.74 KiB)，接近 1,200 KiB 目標 | 中 | 第 4.1、15.7 節 |
| etf-price-history-bfill.json 體積 | 2,636,032 bytes (2.6 MB)，大檔案可能影響效能 | 低 | 第 4.1 節 |
| 持股來源單一依賴 | 206/372 條目來自 CMoney，單一來源風險 | 中 | 第 5.2 節 |

**已解決的風險**：
- **JPMorgan 正式排程阻塞**：經核實，partial 狀態可正常推送，只有全部來源失敗才會阻止推送。此風險已不存在，無需修改 workflow。

---

## 11. 新版 Phase 2 P1/P2/P3 計畫

### 11.1 設計原則

1. 優先沿用現有程式及資料架構
2. 避免新增重複的管理檔案
3. TW ETF 與 US ETF 維持資料管理邊界
4. Holdings 獨立管理，不讓 stocks.json 無限制膨脹
5. 保留舊資料及舊 writer，直到新架構完整驗證
6. 不允許來源失敗造成有效資料遺失
7. 不允許缺值被誤認為零或有效數值
8. 保留資料來源、更新日期及資料可信度
9. 優先採用免費、免 API Key 的資料來源
10. 不新增不必要的外部依賴或第三方服務
11. 沿用現有 QA Gate，不建立另一套重複測試系統
12. 控制 GitHub Actions 執行次數及資源消耗

### 11.2 P1：低風險、必要基礎修正

| # | 目標 | 現況問題 | 涉及檔案 | 預期修改 | 相依工作 | 風險 | QA 驗收條件 | 回復方式 |
|---|------|---------|---------|---------|---------|------|------------|---------|
| P1-1 | 403 資料採集策略 | 施羅德/貝萊德/兆豐官網 403，VPS/Actions 無法抓取 | skills/data/fetch_etf_holdings_*.py | 家用 IP 採集官方持股頁，或 CMoney/MoneyDJ 第三方來源標記 | 無 | 中 (資料誠信紅線：不繞 WAF) | 受影響 ETF 持股資料可補齊，未驗證的第三方資料不覆蓋較新官方資料 | 回滾至現有狀態 |
| P1-2 | Holdings 日期完整度 | 172/372 筆缺少 asof；有日期的 200 筆中 3 筆超過 90 天，meta.as_of 僅為文件標記 | data/etf-holdings.json, skills/data/fetch_etf_holdings_*.py | 先釐清並補齊可驗證的個別 asof；再針對 3 筆舊資料確認是否需更新，不得將缺日期直接標成 stale | P1-1 | 低 | 日期缺漏有來源證據或明確未知狀態；舊資料逐筆處理 | 回滾至舊資料 |
| P1-3 | 實際來源失敗及補跑驗證 | 確認 partial 狀態可正常推送，失敗來源由 21:00 補跑班自癒 | scripts/update_state.py, .github/workflows/daily-update.yml | 僅觀察，不修改程式，驗證 partial 推送機制正常運作 | 無 | 低 | 部分失敗後資料仍可推送，失敗來源自癒 | 保持現狀 |

### 11.3 P2：中風險、架構及資料管理改善

| # | 目標 | 現況問題 | 涉及檔案 | 預期修改 | 相依工作 | 風險 | QA 驗收條件 | 回復方式 |
|---|------|---------|---------|---------|---------|------|------------|---------|
| P2-1 | ETF 母體一致性 | 371 檔三者共有，4 檔缺 Holdings (00423A/00425A/00993B/009830)，1 檔孤兒 00986B | data/stocks.json, data/etf-holdings.json | 對齊 ETF 清單，標記 pending_disclosure 狀態 | P2-2 | 低 | ETF 清單一致性 | 回滾至現有狀態 |
| P2-2 | Holdings 狀態分類 | 需區分 available / available_partial / pending_disclosure / source_failed / stale / suspended_not_applicable | data/etf-meta.json (holdings_status 欄位) | 在每個 etf 條目中新增 holdings_status，etf-holdings.json 僅保存實際持股資料 | P2-1 | 低 | 狀態分類正確反映每檔 ETF 持股情況 | 回滾至現有狀態 |
| P2-3 | 費率規則修復 | 00982T fee_verified=true 但 total_fee=null | skills/data/etf_fee_rules.py, data/etf-fees.csv | 修復 _calculate_rule_fee() fixed 方法 AUM=null 問題 | 無 | 中 (費率錯誤) | fee_verified=true 必須有非 null total_fee | 回滾費率規則 |

### 11.4 P3：高風險、相容切換及舊機制退場

| # | 目標 | 現況問題 | 涉及檔案 | 預期修改 | 相依工作 | 風險 | QA 驗收條件 | 回復方式 |
|---|------|---------|---------|---------|---------|------|------------|---------|
| P3-1 | TW 歷史月檔及 US ETF 隔離 | 與 Phase 3 (PR #83) 有重疊 | data/etf-price-history-bfill.json | 與 PR #83 協調，避免重複開發 | PR #83 | 高 (資料結構改變) | 歷史月檔可獨立查詢 | 保留現有結構 |
| P3-2 | stocks.json 進階瘦身 | 1,320,697 bytes，接近 1,200 KiB 目標 | data/stocks.json | 進階欄位瘦身 (參見 P0 分析報告) | P1-P2 完成後 | 高 (可能破壞前端功能) | 檔案 < 1,100 KiB 且 QA 通過 | 回滾至 1,320,697 bytes |

---

## 12. 舊架構相容及回復策略

| 策略 | 說明 | 檔案 |
|------|------|------|
| 保留舊 writer | 新架構驗證前，保留現有的 integrate_etf_holdings.py 寫入邏輯 | skills/data/integrate_etf_holdings.py |
| 保留舊資料 | 不刪除任何現有 JSON 資料檔 | data/*.json |
| 回復點 | main HEAD SHA `a232dc34a` 為回復基準 | Git |
| QA Gate 閘門 | 任何修改必須通過 qa_gate.py --gate (Critical ERROR: 0) | skills/qa-gate/qa_gate.py |
| 測試回歸 | 所有現有測試必須繼續通過 (22/22 PASS) | tests/ |

---

## 13. 建議實施順序

1. **P1-1**：403 資料採集策略 (家用 IP 採集或 CMoney/MoneyDJ 備援)
2. **P1-2**：Holdings 新鮮度 (執行持股更新，優先處理 stale ETF)
3. **P1-3**：實際來源失敗及補跑驗證 (確認 partial 推送機制正常)
4. **P2-1**：ETF 母體一致性 (標記 pending_disclosure 狀態)
5. **P2-2**：Holdings 狀態分類 (available / available_partial / pending_disclosure / source_failed / stale / suspended_not_applicable)
6. **P2-3**：修復費率規則 (00982T 等)
7. **P3-1**：與 PR #83 協調 TW 歷史月檔及 US ETF 隔離
8. **P3-2**：評估 stocks.json 進階瘦身 (僅在 P1-P2 完成後)

---

## 14. 需要使用者決策的事項

| 決策事項 | 說明 | 選項 |
|---------|------|------|
| 持股來源 403 處理方式 | 施羅德/貝萊德/兆豐官網無法從 VPS 抓取 | A) 家用 IP 採集；B) CMoney 第三方來源標記；C) 保持現狀 (gap) |
| Phase 2 與 PR #83 協調 | Phase 2 與 Phase 3 有重疊 (歷史月檔) | A) 先完成 Phase 2 再做 Phase 3；B) 協同開發；C) 合併為一個 PR |
| stocks.json 體積目標 | 是否需要進一步壓縮至 1,100 KiB | A) 執行 P3-2 進階瘦身；B) 維持現狀 (1,289.74 KiB) |

---

## 15. 第二輪驗收結果 (2026-12-19)

本輪驗收針對第一輪盤點報告的 10 項關鍵問題進行了逐項核對，所有證據均來自 main HEAD `a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0` 的實際程式碼與資料檔案。

### 15.1 報告提交狀態 (歷史紀錄)

**以下為第二輪驗收時的歷史紀錄，已於第四輪修正後過時，僅供參考，不應與目前 PR #202 狀態混淆。**

| 項目 | 歷史值 | 目前狀態 |
|------|--------|---------|
| 報告文件 | `docs/etf-audit/PHASE2_CURRENT_STATE_AUDIT.md` | 681 行，38,365 bytes |
| Git 狀態 | untracked (未 commit) | 已 commit 於分支 `audit/etf-phase2-current-state-20261219` |
| 分支 | `perf/remove-redundant-etf-holdings-projections` | `audit/etf-phase2-current-state-20261219` |
| Draft PR | 待建立 | PR #202 (Draft)，已建立 |

### 15.2 main HEAD 核對

| 項目 | 預期值 | 實際值 | 結果 |
|------|--------|--------|------|
| main HEAD SHA | `a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0` | `a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0` | ✅ 一致 |
| 工作目錄 | 乾淨 | 乾淨 | ✅ 一致 |

### 15.3 ETF 母體集合關係 (2026-12-19 統計)

| 分類 | 數量 | 說明 |
|------|------|------|
| etf-meta.json | 375 筆 | ETF 基本資料母體 |
| stocks.json | 375 筆 ETF | 與 etf-meta 完全一致 |
| etf-holdings.json | 372 條目 | 持股資料，371 共用 + 4 缺 + 1 孤兒 |

**ETF 母體集合關係**：
- **371 檔**：三者共有 (etf-meta / stocks.json / etf-holdings)
- **4 檔缺少 Holdings**：00423A, 00425A, 00993B, 009830 (新上市 ETF，尚未抓取持股)
- **1 檔 Holdings 孤兒資料**：00986B (n=None, src=CMONEY, items=10；不在 etf-meta/stocks.json，可能為舊資料或已下市 ETF，**不可直接刪除**)

**費率覆蓋率**：369/375 = 98.40%，缺 6 檔新上市 ETF (00421A/00422A/00423A/00425A/009830/00993B)，尚未抓取費率；所有 6 檔均為新上市 ETF，費率資料仍在蒐集中。etf-fees.csv 共 370 列，其中 00986B 不屬於 ETF 母體，有效覆蓋 369 檔。

### 15.4 Holdings 條目數量及有效鍵定義 (2026-12-19)

| 指標 | 數值 | 定義 | 證據 |
|------|------|------|------|
| holdings 條目總數 | 372 | `data/etf-holdings.json` 中 `holdings` 物件的鍵數 | 實際檔案讀取 |
| n 欄位不為 null | 190/372 | 可證實的成份股總數 (官方直出完整清單) | meta.note 說明 |
| n 欄位為 null | 182/372 | 僅取得權重前 10 大，無法證實總數 | meta.note 說明 |
| src 欄位完整度 | 372/372 | 所有條目都有來源標記 | 實際檢查 |
| items 欄位完整度 | 372/372 | 所有條目都有成份股列表 | 實際檢查 |
| asof 日期範圍 | 2025-05-06 ~ 2026-12-16 | 各條目有各自的 asof 日期，非統一日期 | 實際統計 |

**meta.as_of = 2026-11-05 的含義尚未證實**：這只是檔案中的原始欄位值，不能稱為「最後成功更新日期」或「最後完整更新日期」。各 holdings 條目有各自的 `asof` 日期，範圍從 2025-05-06 到 2026-12-16。查核 `accumulate_etf_holdings_history.py` 可確認歷史累積使用各條目的 `holdings[].asof`；但該程式不負責更新 `data/etf-holdings.json` 的 `meta.as_of`，因此目前沒有足夠證據為此欄位賦予更新日期語意。

### 15.5 施羅德、貝萊德、兆豐 403 替代資料品質契約

| 發行商 | 官方來源 | 替代來源 | 資料所屬日期 | 抓取時間 | 完整度 | 驗證方式 | 舊資料保護方式 |
|--------|---------|---------|------------|---------|--------|---------|-------------|
| 施羅德 (Schroder) | 官網 403 (WAF 擋) | MoneyDJ_TOP10 備援 (無日期) / 家用 IP 採集 | 未知 (MoneyDJ 無日期) / 家用 IP 抓取日 | 家用 IP 採集時 | 部分 (MoneyDJ 僅前十大) | 人工比對官方公告 | 未驗證的第三方資料不得覆蓋較新官方資料 |
| 貝萊德 (BlackRock) | 官網 403 (VPS) | 家用 IP 下載 CSV + 頁面比對 | CSV 內標註日期 | 家用 IP 抓取時 | 完整 (CSV 72 檔 vs 頁面 61 檔需口徑確認) | CSV 與頁面逐列比對 | 保持舊資料至口徑確認後再更新 |
| 兆豐 (Mega) | trade_pcf.aspx 403 | popostock.cc 備援 (已實作) / 家用 IP 採集 | popostock 顯示日期 / 家用 IP 抓取日 | 家用 IP 抓取時 | 部分 (第三方來源) | 與官方來源交叉核對 | 標記為第三方來源，低可信度 |

**關鍵原則**：
1. **不繞過 WAF** (資料誠信紅線)
2. **不使用不穩定的第三方抓取服務**
3. **未驗證的第三方資料不得覆蓋較新的有效官方資料**
4. 家用 IP 採集為唯一正道，需 Ivan 授權後執行

---


### 15.6 JPMorgan 四檔失敗對整班的影響

**結論：JPMorgan 四檔失敗不會導致整班其他 ETF 無法寫入或推送。**

**證據**：
- `scripts/update_state.py` 第 571-575 行：只有當「沒有任何來源有驗證成功」且「所有運行的來源都失敗」時，才返回退出碼 1（fail the job）。
- 第 560 行：status 可以是 "partial" (有成功的來源) 或 "failed" (所有來源都失敗)。
- 第 287-291 行：部分失敗（succeeded 但 failed_sources 非空）→ due（21:00 補跑班補失敗來源）。
- `daily-update.yml` 第 487 行：`holdings-run --defer-final-status`，來源級結果先保存，任務級成功延後到 QA 通過後才執行 `holdings-finalize`。

**機制**：
1. 部分來源失敗 → status = "partial" → job 不 fail → 資料仍可推送
2. 只有所有來源都失敗 → status = "failed" → job fail → 不推送
3. 失敗來源會在下一個 21:00 補跑班由 due-gate 自癒重跑

### 15.7 stocks.json 375 筆 ETF 欄位及容量組成

| 項目 | 值 | 證據 |
|------|-----|------|
| 檔案大小 | 1,320,697 bytes (1,289.74 KiB) | `wc -c data/stocks.json` |
| 總記錄數 | 1,468 | `len(stocks)` |
| ETF 記錄數 | 375 | `security_type == 'etf'` |
| 股票記錄數 | 1,092 | `security_type == 'stock'` |
| unverified 記錄數 | 1 | `security_type == 'unverified'` |
| ETF 欄位數 | 39 個 | 實際欄位列表 |
| holdings_count 殘留 | 0 筆 | 已完全移除 |
| holdings_source 殘留 | 0 筆 | 已完全移除 |
| JSON 結構開銷 | 約 105,303 bytes | 括號、逗號等結構字符 |

**ETF 39 個欄位**：chg, chg_120d, chg_180d, chg_1m, chg_1y, chg_20d, chg_3m, chg_5d, chg_60d, chg_6m, corporate_action, high, ind, kd_d, kd_k, listing_date, low, ma10, ma20, ma30, ma5, macd_dea, macd_dif, macd_hist, market_cap, name, open, pos52w_level, price, price_asof, quality, rank, rsi14, security_type, source, sym, trading_status, volume, ytd

### 15.8 PR #201 移除後讀寫端及 QA 一致性核對

| 檢查項目 | 結果 | 證據 |
|---------|------|------|
| integrate_etf_holdings.py 無 holdings_count/holdings_source | ✅ 無引用 | 實際檢查文件內容 |
| 所有 Python 腳本無這兩個欄位寫入 | ✅ 只有測試文件名引用 | `tests/test_database_audit.py:1164` 是測試函數名，`tests/run_all.py:58` 是測試文件列表 |
| stocks.json 無這兩個欄位 | ✅ 0 筆記錄有此欄位 | 實際檢查 1,468 筆記錄 |
| QA Gate --gate | ✅ ALLOW DEPLOY (Critical ERROR: 0) | 實際執行結果 |
| `tests/run_all.py` | ✅ 22/22 個測試檔案 PASS（檔案層級；不是 22 個測試案例） | 依 `run_all.py` 探索 22 個 `test_*.py` / `test_*.js` 檔案逐檔執行；此口徑與 pytest 的 271 passed / 14 subtests 分開記錄，不可相加或視為同一統計 |

### 15.9 P1/P2/P3 優先順序與依賴關係

**P1 (低風險、必要基礎修正)**：
1. P1-1: 403 資料採集策略 (施羅德/貝萊德/兆豐) - 依賴：無
2. P1-2: Holdings 日期完整度 (172 筆缺 asof；另有 3 筆超過 90 天) - 依賴：P1-1
3. P1-3: 實際來源失敗及補跑驗證 (確認 partial 推送) - 依賴：無

**P2 (中風險、架構及資料管理改善)**：
1. P2-1: ETF 母體一致性 (371 共用 + 4 缺 Holdings + 1 孤兒) - 依賴：無
2. P2-2: Holdings 狀態分類 (available / available_partial / pending_disclosure / source_failed / stale / suspended_not_applicable) - 依賴：P2-1
3. P2-3: 修復費率規則 (00982T 等) - 依賴：無

**P3 (高風險、相容切換及舊機制退場)**：
1. P3-1: 與 PR #83 協調 TW 歷史月檔及 US ETF 隔離 - 依賴：PR #83
2. P3-2: 評估 stocks.json 進階瘦身 (至 1,100 KiB) - 依賴：P1-P2 完成後

**依賴關係總結**：P1 → P2 → P3，P1-2 依賴 P1-1，P2-2 依賴 P2-1，P3-2 依賴 P1-P2 完成。

**已取消**：JPMorgan fail-open 修改 (無證據支持，partial 已可正常推送)。

---

## 15.10 新 ETF 與特殊來源盤點

以下為針對新上市 ETF 與特殊來源之資料盤點與評估。所有資料僅供盤點參考，**不修改正式資料**、**不產生假持股**。

### A. 00423A 主動聯博全球高息

| 項目 | 內容 |
|------|------|
| ETF 代碼 | 00423A |
| 資料來源 | MoneyDJ 基本資料頁 |
| 資料日期 | 成立日 2026/12/01、上市日 2026/12/10 |
| 資料完整度 | 基本資料可查；持股頁查無資料或讀取失敗；成分股數顯示 0 |
| 是否為基金實際持股 | **否** — 成分股數為 0 不得認定基金沒有持股 |
| 建議狀態 | pending_disclosure |
| 後續驗證工作 | 等待基金公司正式揭露持股；或以官方資料重新核實 |

**限制**：不得自行推測或產生持股資料。

### B. 00425A 主動聯博未來龍頭

| 項目 | 內容 |
|------|------|
| ETF 代碼 | 00425A |
| 資料來源 | MoneyDJ (第三方 TOP10) |
| 資料日期 | 2026/12/16 |
| 資料完整度 | 僅前十大成分股，非完整持股清單 |
| 前十大成分 | Meta 3.30%、Broadcom 3.15%、Eli Lilly 2.34%、Amazon 2.24%、NVIDIA 2.15%、SpaceX 2.12%、Palo Alto 1.99%、CrowdStrike Holdings 1.76%、Anthropic 1.72%、Microsoft 1.64% |
| 是否為基金實際持股 | **否** — 這是第三方 TOP10，不是完整持股清單 |
| 建議狀態 | available_partial |
| 後續驗證工作 | 須確認現有程式對 available_partial 的定義與來源標記欄位能否完整表達這種情況；本次只盤點，不修改正式資料 |

**限制**：SpaceX、Anthropic 不得任意轉換成上市股票代碼；不得將 TOP10 說成官方完整持股；若納入正式資料流程，應標示第三方來源及資料日期。

### C. 00993B 匯理 A 級公司債

| 項目 | 內容 |
|------|------|
| ETF 代碼 | 00993B |
| 資料來源 | 官方頁面 (Bloomberg TPEx US Corporate 20-35 Yr AAA-A Index) |
| 資料日期 | 成立日 2026/12/03、上櫃日 2026/12/15 |
| 資料完整度 | 官方頁面有 NAV composition 下載資訊，但尚未成功取得實際檔案 |
| 是否為基金實際持股 | **否** — 指數成分檔數並非固定，不得直接當成基金實際持股 |
| 建議狀態 | pending_disclosure |
| 後續驗證工作 | 優先由官方 NAV composition 檔案核對；取得資料時必須保留實際資料日期與來源 |

### D. 009830 中信金屬及礦業

| 項目 | 內容 |
|------|------|
| ETF 代碼 | 009830 |
| 資料來源 | 官方 CTBC PDF (指數前十大成分股) |
| 資料日期 | 未明確標示 |
| 資料完整度 | 指數前十大成分股參考資料 |
| 是否為基金實際持股 | **否** — 文件內容是指數成分股參考資料，不代表基金實際持股 |
| 建議狀態 | pending_disclosure |
| 後續驗證工作 | 等待基金正式持股揭露 |

**限制**：不得將這十檔直接寫入 ETF 實際持股資料。

### E. 00986B FT 金融債 10+

| 項目 | 內容 |
|------|------|
| ETF 代碼 | 00986B |
| 資料來源 | Pocket 第三方頁面 (2026/12/10 持股片段)；官方 FT 頁面 (僅基本資訊) |
| 資料日期 | 2026/12/10 |
| 資料完整度 | 包含部分債券 ISIN、名稱、權重與數量；資料並不完整 |
| 是否為基金實際持股 | **否** — 第三方資料只作為比對線索，不得宣稱為官方 verified |
| 建議狀態 | 目前先保留既有 orphan 條目供後續核對 |
| 後續驗證工作 | 確認其是否屬於目前 375 檔 ETF 母體，以及是否有官方持股檔案 |

**限制**：不得因為第三方資料存在就直接將 00986B 納入正式 ETF 母體；不得刪除既有 orphan 條目。

---

## 15.11 其他管理公司來源問題

以下項目尚未取得足以確認基金代碼及實際持股的完整證據，標示為「待補代碼／待取得原始資料」：

| 管理公司 | 現況 | 建議處理 |
|---------|------|---------|
| 施羅德 | 曾找到施羅德 AI 科技台股主動 ETF 的官方資料線索，但尚未確認是否為本次待處理標的 | 待補代碼，待確認標的 |
| 貝萊德 | 已有家用 IP 官方 CSV 與頁面數量不一致的問題線索，曾出現 CSV 72 筆、頁面 61 筆；尚待取得原始 CSV 實檔才能核對 | 待取得原始 CSV 實檔，進行核對 |
| 兆豐 | 目前仍需確認對應 ETF 代碼，並評估官方來源或第三方備援 | 待補代碼，評估來源 |

**限制**：不得猜測 ETF 代碼或持股內容；不得將未驗證的資料納入正式資料流程。

---

## 15.12 資料來源政策再次確認

報告明確保留以下原則：

1. **官方來源優先**：所有資料採集以官方來源為第一優先。
2. **HTTP 403 不得繞過**：官方來源遇到 HTTP 403 時，不得嘗試繞過 WAF 或安全限制。
3. **家用 IP 優先**：優先使用家用 IP 正常取得官方資料。
4. **第三方僅作有限備援**：第三方資料只作為有限備援，必須標記來源、資料日期及完整度。
5. **第三方不得覆蓋官方**：第三方資料不得覆蓋較新且已驗證的官方資料。
6. **分類分離**：指數成分、基金實際持股、第三方 TOP10 必須分開分類，不得混為一談。
7. **狀態標準嚴格**：available、available_partial、pending_disclosure、source_failed 等狀態必須符合報告既有定義，不得為了填補資料而放寬標準。

---

## 16. 停止條件確認

本報告目前狀態：

- PR #202 已存在於分支 `audit/etf-phase2-current-state-20261219`，且仍為 **Draft**
- 本文件為唯讀盤點報告，已完成多輪內容與版本資訊整理，尚待使用者審查
- 尚未取得合併批准
- Phase 2 尚未獲准開始

以下事項**已完成**，不得繼續列為待辦：

- [x] 不開始 Phase 2 實作
- [x] 不自動建立實作 PR
- [x] 不合併 PR #82
- [x] 不刪除 PR #82 或其歷史文件
- [x] 盤點報告已提交至 PR #202 Draft，供使用者審查
- [ ] 取得使用者批准後，才進入下一階段 (待批准)

---

## 結論

經過環境盤點與多輪文件校正，確認：

1. **PR #82 仍為開啟 Draft 狀態**，僅包含 TODO 文件，未在 main 上實作任何程式碼。
2. **Phase 1 (P0-P4) 已大幅完成**，ETF meta 375/375，holdings 372 條目 (371 共用 + 4 新上市缺 holdings)，fees 369/375 (98.40%)，NAV 375/375 (100%)，官方網址 107 verified/11 partial。
3. **ETF 資料架構清晰**，stocks.json 與 etf-holdings.json 已分離 (PR #201 已移除重複欄位)。
4. **JPMorgan 風險已解消**：partial 狀態可正常推送，只有全部來源失敗才會阻止推送，無需修改 workflow。
5. **主要風險**在於持股來源 403 (施羅德/貝萊德/兆豐)，以及 Holdings 日期完整度（172 筆缺少個別 asof；另有 3 筆超過 90 天）。
6. **建議採用 P1/P2/P3 階段式計畫**，優先解決 P1 必要基礎修正，再進行 P2 架構改善，最後評估 P3 高風險項目。

7. **盤點基準與版本資訊（歷史快照，非即時 PR 狀態）**：
   - 本報告首版建立時的 main HEAD：`a232dc34aa790bb237f6aff2b6c3d4bfd6bc37f0`（2026-12-19 23:31 Asia/Taipei）
   - 本報告盤點時記錄的 Merge base：`ca1e8e588275a344a7c1916c8c185488de23d821`
   - 本節不記錄 PR #202 的 HEAD SHA、Ahead / Behind 或 Compare status，因為這些是會隨分支新 commit 及 main 更新而改變的即時資訊；請以 [PR #202](https://github.com/evanhsia-git/mklab-stock/pull/202) 頁面及 GitHub Compare API 為準。
   - 上述 main SHA 與 Merge base 僅供追溯本次盤點所依據的歷史基準，不代表目前最新 main 或目前 PR 比較結果。
   - 正式 Phase 2 必須以啟動當時最新 main 重新盤點，不可直接沿用本次歷史快照。

本報告僅供盤點與規劃參考，不構成實作授權。◕‿◕

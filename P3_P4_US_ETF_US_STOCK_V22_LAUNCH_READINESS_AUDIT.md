# P3/P4 US ETF & US Stock v2.2 上線缺口稽核報告

## 一、GitHub 基準

| 項目 | 內容 |
|------|------|
| 稽核日期 | 2026-12-22 (Asia/Taipei) |
| main HEAD SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| 稽核分支 | `plan/v2.2-qa-gate-output-isolation` (以 main 為基礎) |
| 相關 PR | #222 (MERGED): P5+P6 聯合總計畫；#224 (OPEN/Draft): P5-1 TW ETF 遷移；#226 (OPEN/Draft): QA Gate --output-dir 隔離 |
| P5/P6 進度 | PR #222 已合併 P5+P6 聯合計畫，P5-1 進行中 (PR #224)，P5-2/P6 未啟動 |
| 可能衝突 | P5-1 (TW ETF 遷移) 與 P3/P4 (US ETF/US Stock 遷移) 為獨立領域，無直接衝突；共用 QA Gate、Shared Writer、database_audit 需協調 |

---

## 二、P3：US ETF 現況

### 已完成
| 項目 | 內容 | 證據 |
|------|------|------|
| US ETF 主檔 | `data/us/us-etfs.json`，120 檔 ETF，來自 yfinance 規模前 120 大 | 檔案存在，55284 bytes |
| US ETF 每日行情月檔 | `data/us-etf/us-etf-market-2026-12.json`，7 檔 (SPY, IVV, VOO, QQQ 等) | 檔案存在，2518 bytes |
| US ETF 基本資料預留結構 | `data/us-etf/us-etf-info.json`，空 items，status "pending" | 檔案存在，394 bytes |
| US ETF 持股月檔 | `data/index-holdings/`：DIA, QQQ, SOXX, VOO | 4 個檔案存在 |
| Frontend Reader | `assets/js/data-client.js` 讀取 `us-etf/us-etf-market-YYYY-MM.json`，fallback 到 `indices.json` | 已驗證 (test_p2_international_market.py) |
| Backend Reader | `scripts/database_audit.py` 讀取 `us-etf/us-etf-market-{month}.json` 和 `us/us-etfs.json` | 已驗證 |
| Telegram Reader | `scripts/telegram_report.py` 讀取 `us-etf/us-etf-market-{month}.json` | 已驗證 |
| QA Schema | `ci_qa_verdict.py` 包含 `us-edgar.json Schema`、`us-stocks.json Schema`；`us-etfs.json` 在 core JSON 檢查 | 已驗證 |
| GitHub Actions | `us-etf` job：`fetch_us_data.py etfs` + `fetch_index_holdings.py` + QA gate + push | 已驗證 (workflow YAML) |
| 失敗隔離 | `continue-on-error: true`，單一 ETF 來源失敗不阻擋其他 | 已驗證 |
| partial/failed 語義 | `append_prices.py` exit 2/3，`update_state.py record --status failed` | 已驗證 |
| TW/US ETF 獨立 | 前端 `data-client.js` 獨立驗證 TW/US ETF，互不影響 | 已驗證 (test_p2_international_market.py) |

### 部分完成
| 項目 | 內容 | 缺口 |
|------|------|------|
| US ETF 月份檔 Writer | 僅 `us-etf-market-2026-12.json` 存在 (7 檔)，無自動 Writer 產生此格式 | `fetch_us_data.py etfs` 寫入 `us/us-etfs.json` (舊 flat 格式)，非 v2.2 月份檔 |
| US ETF 持股月檔 Writer | `data/index-holdings/` 有 4 檔，無 `us-etf-holdings-YYYY-MM.json` | 缺少自動 Writer |
| US ETF 公司事件月檔 | 無 `us-etf-corporate-YYYY-MM.json` | 缺少 Writer |
| US ETF 基本資料 SSOT | `us-etf-info.json` 空 items，status "pending" | 尚未接入實際資料來源 |
| Schema 狀態 | v2.2-domain-separation.schema.json 中 us-etf 各檔 status="pending" | Schema 定義存在但未啟用 |

### 尚未完成
| 項目 | 說明 |
|------|------|
| v2.2 Shared Writer 寫入 US ETF 月份檔 | 無專屬 Writer 將 `us/us-etfs.json` 資料轉寫為 `us-etf/us-etf-market-YYYY-MM.json` |
| us-etf-info.json 實際資料 | 空陣列，source=null，尚未從 yfinance 或官方來源匯入 |
| US ETF NAV 資料 | 無 NAV 月份檔，無 NAV 價格/NAV 異常保護 |
| US ETF 歷史價格月累積 | 無 `us-etf-market-YYYY-MM.json` 的跨月累積機制 |
| QA Gate 對 US ETF 月份檔 | Schema status "pending"，未列入 REQUIRED_CHECKS |

### 不需要再做
| 項目 | 說明 |
|------|------|
| 重新建立 us/us-etfs.json | 已存在且由 fetch_us_data.py 維護 |
| 重新建立 index-holdings/ | 已存在 DIA/QQQ/SOXX/VOO |

---

## 三、P4：US Stock 現況

### 已完成
| 項目 | 內容 | 證據 |
|------|------|------|
| US Stock 主檔 | `data/us/us-stocks.json`，600 檔個股，來自 yfinance 市值前 600 大 | 檔案存在，444853 bytes |
| US Stock 基本資料預留結構 | `data/us-stock/us-stock-info.json`，空 items，status "pending" | 檔案存在，401 bytes |
| US Stock 每日行情 | `fetch_us_data.py stocks` + `fetch_us_returns.py` 寫入 `us-stocks.json` | 已驗證 |
| US Stock K 線 | `fetch_us_kline.py` 增量更新 K 緿 | 已驗證 (workflow step) |
| US Stock 追蹤價格 | `append_prices.py` 寫入 prices 年度檔 + manifest | 已驗證 (workflow step, fail-closed) |
| SEC EDGAR 財報 | `fetch_sec_edgar.py` 寫入 `us/us-edgar.json` (2.8MB) | 已驗證 |
| SEC 下市股票處理 | `database_audit.py` 使用 `reference/us-delisted-securities.json` 過濾 | 已驗證 |
| Frontend Reader | `assets/js/screener-dcf.js` 讀取 `us/us-stocks.json` | 已驗證 |
| Backend Reader | `scripts/database_audit.py` 讀取 `us/us-stocks.json`, `us/us-etfs.json`, `us/us-edgar.json` | 已驗證 |
| Telegram Reader | `scripts/telegram_report.py` 讀取 `us-stocks.json`, `us-etfs.json` | 已驗證 |
| QA Schema | `us-stocks.json Schema`、`us-edgar.json Schema` 在 REQUIRED_CHECKS | 已驗證 |
| GitHub Actions | `us-stock` job：stocks + returns + EDGAR + kline + append_prices + QA + push | 已驗證 |

### 部分完成
| 項目 | 內容 | 缺口 |
|------|------|------|
| v2.2 月份檔 Writer | 僅寫入 `us/us-stocks.json` (舊 flat 格式)，無 `us-stock-market-YYYY-MM.json` | 缺少 v2.2 月份檔 Writer |
| us-stock-info.json 實際資料 | 空 items，status "pending" | 尚未接入實際資料來源 |
| US Stock 財務月份檔 | 無 `us-stock-financial-YYYY-MM.json` | 缺少 Writer |
| US Stock 公司事件月份檔 | 無 `us-stock-corporate-YYYY-MM.json` | 缺少 Writer |

### 尚未完成
| 項目 | 說明 |
|------|------|
| v2.2 Shared Writer 寫入 US Stock 月份檔 | 無專屬 Writer |
| us-stock-info.json 實際資料 | 空陣列，source=null |
| Schema 狀態 | v2.2-domain-separation.schema.json 中 us-stock 各檔 status="pending" |

### 不需要再做
| 項目 | 說明 |
|------|------|
| 重新建立 us/us-stocks.json | 已存在 |
| 重新建立 SEC EDGAR 流程 | 已存在 |

---

## 四、實際檔案清單

| 路徑 | 用途 | 資料歸屬 | Writer | Reader | 是否仍被使用 | 是否需要遷移 |
|------|------|----------|--------|--------|-----------|-----------|
| `data/us/us-stocks.json` | US Stock 個股行情＋基本資料 | P4 US Stock | `fetch_us_data.py stocks` | 前端 screener-dcf.js, 後端 database_audit.py, telegram_report.py | 是 | 是 (需 v2.2 月份檔) |
| `data/us/us-etfs.json` | US ETF 基本資料＋行情 | P3 US ETF | `fetch_us_data.py etfs` | 後端 database_audit.py, telegram_report.py | 是 | 是 (需 v2.2 月份檔) |
| `data/us/us-edgar.json` | SEC EDGAR 財報評分 | P4 US Stock | `fetch_sec_edgar.py` | 後端 database_audit.py | 是 | 否 (SEC EDGAR 獨立領域) |
| `data/us-etf/us-etf-info.json` | US ETF 基本資料 SSOT (預留) | P3 US ETF | 無 | 無 (空) | 否 | 是 (需填入實際資料) |
| `data/us-etf/us-etf-market-2026-12.json` | US ETF 行情月份檔 | P3 US ETF | 無 (手動/未知) | 前端 data-client.js, 後端 database_audit.py, telegram_report.py | 是 | 是 (需自動 Writer) |
| `data/us-stock/us-stock-info.json` | US Stock 基本資料 SSOT (預留) | P4 US Stock | 無 | 無 (空) | 否 | 是 (需填入實際資料) |
| `data/index-holdings/DIA.json` | 指數替代 ETF 持股 | P3 US ETF | `fetch_index_holdings.py` | 無直接 Reader | 是 | 否 |
| `data/index-holdings/QQQ.json` | 指數替代 ETF 持股 | P3 US ETF | `fetch_index_holdings.py` | 無直接 Reader | 是 | 否 |
| `data/index-holdings/SOXX.json` | 指數替代 ETF 持股 | P3 US ETF | `fetch_index_holdings.py` | 無直接 Reader | 是 | 否 |
| `data/index-holdings/VOO.json` | 指數替代 ETF 持股 | P3 US ETF | `fetch_index_holdings.py` | 無直接 Reader | 是 | 否 |

---

## 五、上線缺口清單

### P0：會阻止正式上線的問題

| 問題 | 影響 | 最小修正方案 | 涉及檔案 | 驗收方式 | 與 P5/P6 衝突 |
|------|------|-------------|---------|---------|-----------|
| 無 v2.2 US ETF 月份檔 Writer | 新架構無資料可讀，Frontend 必須 fallback 到舊 indices.json | 建立 `fetch_us_etf_market.py` 將 `us/us-etfs.json` 轉寫為 `us-etf/us-etf-market-YYYY-MM.json`，沿用 v2_2_shared_writer | 新檔案 `skills/data/fetch_us_etf_market.py` | QA 驗證月份檔 Schema，前端能讀取 | 無 |
| 無 v2.2 US Stock 月份檔 Writer | 新架構無資料可讀 | 建立 `fetch_us_stock_market.py` 將 `us/us-stocks.json` 轉寫為 `us-stock/us-stock-market-YYYY-MM.json` | 新檔案 `skills/data/fetch_us_stock_market.py` | QA 驗證月份檔 Schema | 無 |
| us-etf-info.json 空資料 | 前端/後端無法取得 ETF 基本資料 | 從 `us/us-etfs.json` 匯入項目至 `us-etf-info.json` | `data/us-etf/us-etf-info.json` | record_count > 0，source 不為 null | 無 |
| us-stock-info.json 空資料 | 前端/後端無法取得 Stock 基本資料 | 從 `us/us-stocks.json` 匯入項目至 `us-stock-info.json` | `data/us-stock/us-stock-info.json` | record_count > 0，source 不為 null | 無 |

### P1：正式上線前應完成

| 問題 | 影響 | 最小修正方案 | 涉及檔案 | 驗收方式 | 與 P5/P6 衝突 |
|------|------|-------------|---------|---------|-----------|
| us-etf-holdings-YYYY-MM.json 缺失 | ETF 持股資料無月份檔 | 建立 Writer 從 `data/index-holdings/` 轉寫 | 新檔案 | QA 驗證持股月份檔 | 無 |
| us-stock-financial-YYYY-MM.json 缺失 | 財務資料無月份檔 | 建立 Writer 從 SEC EDGAR 轉寫 | 新檔案 | QA 驗證財務月份檔 | 無 |
| Schema status "pending" | QA Gate 不驗證新月份檔 | 將 us-etf/us-stock 各檔 status 改為 "active" | `data/schema/v2.2-domain-separation.schema.json` | QA Gate 通過 | 與 P5/P6 共用 Schema，需協調 |
| GitHub Actions 推送白名單缺新月份檔路徑 | 新月份檔無法 push 至 main | 將 `data/us-etf/`、`data/us-stock/` 加入 ci_commit_push.sh 白名單 | `.github/workflows/daily-update.yml`, `scripts/ci_commit_push.sh` | 推送步驟不失敗 | 與 P5/P6 共用 workflow，需協調 |

### P2：上線後可改善

| 問題 | 影響 | 最小修正方案 | 涉及檔案 | 驗收方式 | 與 P5/P6 衝突 |
|------|------|-------------|---------|---------|-----------|
| US ETF NAV 資料缺失 | 無 NAV 價格/NAV 異常保護 | 建立 NAV 月份檔 Writer | 新檔案 | QA 驗證 NAV 月份檔 | 無 |
| US Stock 歷史 K 線月累積 | 無跨月累積機制 | 建立 K 線月份檔累積 | 新檔案 | QA 驗證歷史完整性 | 與 P5/P6 共用 K 線架構 |

---

## 六、既有成果可直接沿用

| 成果 | 說明 | 適用領域 |
|------|------|----------|
| `fetch_us_data.py` (stocks/etfs) | 已有 Writer，寫入 `us/us-stocks.json`、`us/us-etfs.json` | P3/P4 |
| `fetch_us_returns.py` | 已有月/年漲跌計算 | P3/P4 |
| `fetch_sec_edgar.py` | 已有 SEC EDGAR 財報抓取 | P4 |
| `fetch_us_kline.py` | 已有 K 線增量更新 | P4 |
| `append_prices.py` | 已有 prices 年度檔寫入 | P4 |
| `fetch_index_holdings.py` | 已有指數替代 ETF 持股抓取 | P3 |
| `database_audit.py` | 已有 US coverage/gaps 稽核 | P3/P4 |
| `ci_qa_verdict.py` | 已有 us-stocks.json/us-edgar.json Schema 檢查 | P3/P4 |
| `data-client.js` | 已有 TW/US ETF 獨立 Reader，fallback 機制 | P3/P4 |
| `test_p2_international_market.py` | 已有 TW/US ETF 獨立 fallback 測試 | P3/P4 |
| `update_state.py` TASKS | 已有 us-stock-daily、us-etf-daily、us-etf-holdings 任務定義 | P3/P4 |

---

## 七、建議執行順序

建議分三個獨立 Draft PR，避免單一大型 PR：

### PR 1：P3 US ETF 上線（最小風險）

1. 建立 `skills/data/fetch_us_etf_market.py`：從 `us/us-etfs.json` 產生 `us-etf/us-etf-market-YYYY-MM.json`
2. 填入 `data/us-etf/us-etf-info.json` 實際資料 (從 us-etfs.json 匯入)
3. 將 us-etf Schema status 從 "pending" 改為 "active"
4. 將 `data/us-etf/` 加入 ci_commit_push.sh 推送白名單
5. 驗收：QA Gate 通過，前端能讀取新月份檔

### PR 2：P4 US Stock 上線

1. 建立 `skills/data/fetch_us_stock_market.py`：從 `us/us-stocks.json` 產生 `us-stock/us-stock-market-YYYY-MM.json`
2. 填入 `data/us-stock/us-stock-info.json` 實際資料 (從 us-stocks.json 匯入)
3. 將 us-stock Schema status 從 "pending" 改為 "active"
4. 將 `data/us-stock/` 加入 ci_commit_push.sh 推送白名單
5. 驗收：QA Gate 通過，前端能讀取新月份檔

### PR 3：P3/P4 整合驗證

1. 執行完整 QA Gate，確認 cross-domain isolation (TW/US 不混)
2. 執行 GitHub Actions 排程驗證 (us-stock, us-etf job)
3. 驗收：complete/partial/failed 語義正確，失敗保護有效

### 舊資料退役評估（僅建議，不執行）

- 所有 Reader 切換到新月份檔後，才評估 `us/us-stocks.json`、`us/us-etfs.json` 退役
- 舊資料保留作為 fallback，不刪除

---

## 八、正式上線驗收標準

| 項目 | 標準 |
|------|------|
| 資料完整性 | us-etf/us-stock 月份檔 record_count > 0，與來源一致 |
| Writer 正常 | `fetch_us_data.py` + 新月份檔 Writer 能正常產生資料 |
| Reader 全面切換 | 前端/後端/Telegram/Audit Reader 優先讀取新月份檔，fallback 正常 |
| QA Gate 通過 | `allow_deploy=True`，`critical_errors=0` |
| GitHub Actions 正常 | us-stock、us-etf job 能正常執行並推送 |
| 網站顯示正常 | 前端能正確顯示 US ETF/US Stock 資料 |
| 失敗保護有效 | 單一來源失敗不阻擋其他，partial/failed 語義正確 |
| 舊資料可回退 | 舊檔案完整保留，Reader fallback 正常 |
| 至少一輪真實排程更新驗證 | GitHub Actions 排程實際執行成功 |

---

## 九、PR 要求

| 項目 | 內容 |
|------|------|
| PR 標題 | `docs(audit): P3/P4 US ETF and US Stock v2.2 launch readiness audit` |
| PR 狀態 | Draft |
| 基準 | main (`dc574d1f31c0afcf7b782a1795aa88ec189bf966`) |
| 修改檔案 | 僅新增本稽核報告文件，不修改正式程式及資料 |
| 合併 | 不自動合併，等待使用者核准 |

---

## 十、結論

| 問題 | P3 US ETF | P4 US Stock |
|------|-----------|-------------|
| 還缺什麼 | v2.2 月份檔 Writer、us-etf-info.json 實際資料、us-etf-holdings 月份檔、Schema 啟用、推送白名單 | v2.2 月份檔 Writer、us-stock-info.json 實際資料、us-stock-financial/corporate 月份檔、Schema 啟用、推送白名單 |
| 既有成果可沿用 | fetch_us_data.py, fetch_us_returns.py, fetch_index_holdings.py, database_audit.py, data-client.js Reader, test_p2_international_market.py | fetch_us_data.py, fetch_us_returns.py, fetch_sec_edgar.py, fetch_us_kline.py, append_prices.py, database_audit.py, screener-dcf.js Reader |
| 會阻止上線的問題 | 無 v2.2 月份檔 Writer、us-etf-info.json 空資料 | 無 v2.2 月份檔 Writer、us-stock-info.json 空資料 |
| 建議先做哪個 PR | PR 1 (P3 US ETF 上線)，因為 US ETF 已有 us-etf-market-2026-12.json 部分資料，較容易遷移 | PR 2 (P4 US Stock 上線)，依 PR 1 經驗 |
| 是否能在不影響 P5/P6 的前提下完成 | 是，P3/P4 與 P5/P6 (TW ETF/TW Stock) 為獨立資料領域，共用 QA Gate 和 Schema 需協調 | 是，同上 |

◕‿◕ 報告完成，準備建立 Draft PR。◕‿◕
<tool_call>
<function=terminal>
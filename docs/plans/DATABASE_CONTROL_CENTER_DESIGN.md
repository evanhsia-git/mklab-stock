# MKLAB-STOCK 資料庫管理中心（Draft 設計與資料盤點）

日期：2026-12-09  
狀態：Draft PR / 討論中  
原則：不改 main、不更動既有資料管線、不新增外部執行依賴。

## 目標

新增獨立的 `mklab-stock-status.html`，作為 Database Control Center。視覺參考卡片式資料庫健康度／容量分布面板。

## 已確認可用資料

| 來源 | 已知結構／用途 | 面板 |
|---|---|---|
| `data/stocks.json` | `meta.as_of`、`meta.count`、`stocks[]` | 台股個股資料筆數、日期、下載 |
| `data/etf-meta.json` | `meta.as_of`、`meta.count`、`etfs[]` | 台股 ETF 母體、日期、下載 |
| `data/us/us-stocks.json` | `meta` 與 `stocks[]` | 美股個股 |
| `data/us/us-etfs.json` | `meta` 與 `etfs[]` | 美股 ETF |
| `data/coverage.json` | 覆蓋率、有效／缺漏／無效／重複數 | 覆蓋率與欄位完整率 |
| `data/gaps.json` | `gaps[]` 缺口紀錄 | 缺口摘要 |
| `data/fetch-log.json` | `update_state` 工作狀態 | 更新狀態 |

stocks.json 的 `meta.count`、`stocks.length`、ETF 母體及市場分類應分開呈現；不得以單一總數推導所有市場檔數。母體數字以載入時的正式資料為準。

## 本版已實作

- 獨立 HTML 呈現資料庫總覽、四市場資料區、覆蓋率、更新狀態、缺口摘要及八種下載。
- 下載按鈕使用現有 JSON；CSV 由前端轉換，使用 UTF-8 BOM。
- 讀取 coverage/gaps/fetch-log；缺少或載入失敗的資料顯示 N/A／錯誤，不以假資料補值。
- 管理中心八種下載：台股個股 CSV／JSON、台股 ETF CSV／JSON、美股個股 CSV／JSON、美股 ETF CSV／JSON。
- 設定抽屜已移除舊版「資料匯出」入口及其 Excel 說明；下載統一由本管理中心提供。
- 本版不觸發資料更新、不修改資料、不執行自動修復。

## Pages 建置與發布範圍

- GitHub Pages Source 使用 GitHub Actions。
- PR 事件只執行建置檢查，使用一次性測試密碼，不讀取 Repository Secret、不部署。
- 正式部署只允許 `refs/heads/main`；非 main 的 `workflow_dispatch` 不得部署。
- `scripts/build_pages.py` 僅複製網站所需的根目錄 HTML、`assets/`、`data/`、`vendor/`，以及存在時的 RSS／robots／sitemap／CNAME。
- 不將 `.github/`、`scripts/`、`skills/`、`tests/`、`docs/` 等開發與維運內容放入 Pages artifact。
- 建置時檢查必要網站檔案存在，並檢查上述非網站目錄未被複製。

## 管理員驗證方案 B（已實作）

- GitHub Actions 從 Repository Secret `ADMIN_PASSWORD` 讀取密碼。
- Python 標準庫產生隨機 salt 與 PBKDF2-HMAC-SHA256 verifier（600,000 iterations），輸出為 `assets/admin-auth.json`。
- 前端 Web Crypto 使用同一演算法驗證密碼；解鎖狀態存於 sessionStorage，限目前分頁工作階段。
- 密碼至少 12 字元；未設定或過短時網站照常建置，只停用下載區（`admin-auth.json` 為 `{"enabled":false}`）。建議實際設定至少 16 字元的高強度隨機密碼。
- PR 建置使用一次性測試密碼，不使用真實 Secret。

### 必須明確揭露的安全限制

GitHub Pages 是靜態網站，前端 PBKDF2 驗證只用於隱藏下載 UI，不能形成真正存取控制。verifier 會公開，原始 JSON／CSV URL 仍可直接存取；具技術能力者可繞過 UI。不得將此機制描述為安全的資料保護或伺服器端權限控管，也不得把真正機密、token、API key 或敏感個資放入公開 Repository／Pages。

## 後續規劃（不屬於本版已完成範圍）

1. 優先擴充既有 database_audit／QA／部署產物，產生單一 `dashboard-status.json`；不得建立平行排程。
2. 容量統計區分 Git tracked files、data/ 容量、history 容量與資料檔數。
3. 以 GitHub Actions API 顯示最近 workflow run、job、結論及連結；錯誤事件須可回溯。
4. gaps.json 是資料缺口清單，不等同 Actions 錯誤。事件歷史需先定義去重鍵、保留期限及生命週期。
5. 網站流程圖以實際 workflow job graph、QA Gate、schema/data_rules、safe publish、Pages deploy、watchdog 結果為依據。
6. 自動刷新以小型狀態快照為主，避免瀏覽器掃描大量歷史檔案。

## 驗收與安全界線

- 僅修改本 PR 分支，不修改 main。
- 不更動既有資料、QA 規則或日常資料排程。
- 無新增外部執行依賴；沿用純 HTML/CSS/JS 與 Python 標準庫。
- 八種下載需逐一驗證筆數、JSON parse、CSV 欄位及中文編碼。
- 缺少資料來源的欄位明確顯示 N/A。
- Draft PR 不代表已部署正式網站；正式部署須在合併後由 main workflow 執行。

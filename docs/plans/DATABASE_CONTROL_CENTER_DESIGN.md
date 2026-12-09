# MKLAB-STOCK 資料庫管理中心（Draft 設計與資料盤點）

日期：2026-12-09  
狀態：Draft PR / 討論中  
原則：不改 main、不更動既有資料管線、不新增外部執行依賴。

## 目標

新增獨立的 `mklab-stock-admin.html`，作為 Database Control Center。視覺參考 Crible Status 與使用者提供的卡片式健康度／容量分布面板。

## 已確認可用資料

| 來源 | 已知結構／用途 | 面板 |
|---|---|---|
| `data/stocks.json` | `meta.as_of`、`meta.count`、`stocks[]` | 台股資料筆數、日期、下載 |
| `data/etf-meta.json` | `meta.as_of`、`meta.count`、`etfs[]` | 台股 ETF 母體、日期、下載 |
| `data/us/us-stocks.json` | database_audit.py 已讀取 `meta` 與 `stocks[]` | 美股個股 |
| `data/us/us-etfs.json` | database_audit.py 已讀取 `meta` 與 `etfs[]` | 美股 ETF |
| `data/coverage.json` | `coverage[]` 含 expected/actual/valid/missing/invalid/duplicate/coverage_pct/verification_status | 覆蓋率與欄位完整率 |
| `data/gaps.json` | `gaps[]` 含 dataset/symbol/priority/status/gap_type 等 | 缺口與錯誤追蹤 |
| `data/fetch-log.json` | `update_state` 含各工作 last_attempt/status/last_success/data_as_of | 更新工作狀態 |

注意：stocks.json 的 `meta.count`、`stocks.length`、ETF 母體及 market 分類應分開呈現；不要以單一總數推導所有市場檔數。2026-12-09 的 stocks.json meta.count 為 1461，etf-meta.json meta.count 為 373；應由正式欄位與 symbol 集合交叉驗證，避免舊報告中的母體數字被當成即時值。

## 本版原型

- 以獨立 HTML 呈現卡片式總覽、四市場資料區、八種下載按鈕。
- 下載按鈕使用現有 JSON；CSV 由前端轉換，不產生新的永久資料檔。
- 讀取 coverage/gaps/fetch-log，顯示已存在的稽核與排程狀態。
- 未接通資料集顯示 N/A 並停用下載，不以假資料補位。
- 不觸發 Actions、不修改資料、不執行自動修復。

## 下一階段建議（討論後才實作）

1. **統一狀態快照**：由既有 database_audit／QA／部署流程產生 `data/dashboard-status.json`，供前端一次讀取。不得新增平行排程；優先擴充既有產生器。
2. **容量面板**：從 manifest / GitHub API 或既有稽核產物計算 tracked 檔案數、data/ 容量、history 容量、資料檔數。區分 Git tracked files、資料檔案數與目錄數，避免截圖中統計口徑混淆。
3. **Actions 面板**：以 GitHub Actions API 顯示最近 workflow run、job、結論及連結；失敗事件要能回溯 run_id、workflow、日期及錯誤摘要。
4. **錯誤歷史**：gaps.json 是資料缺口清單，不等同 Actions 錯誤。新增事件歷史前，先定義保留期限、去重鍵、狀態生命週期（open/acknowledged/resolved）及告警來源。
5. **網站運作流程**：以實際 workflow job graph、QA Gate、schema/data_rules、safe publish、Pages deploy、watchdog 結果為依據；流程圖不得把文件描述當成執行成功。
6. **自動刷新**：頁面定時重新讀取小型 status JSON；更新資料仍由現有 Actions 負責。避免瀏覽器掃描整個 history。
7. **下載**：八種市場／商品類別分開；先核對母體定義、欄位清單、資料日期及 CSV 編碼（UTF-8 BOM）。

## 密碼與權限（重要）

GitHub Pages 是靜態網站。前端密碼框、JS 密碼比對、混淆 HTML、localStorage 均不能構成安全的管理員認證；原始 HTML/JSON 仍可直接讀取。

建議：
- 公開面板只顯示本來就公開的資料與健康摘要。
- 真正管理功能／敏感錯誤細節需伺服器端驗證或 Cloudflare Access 等存取閘道。
- 若堅持零外部服務，僅能把管理功能留在 GitHub 權限保護的 PR／Actions，不可宣稱靜態頁密碼鎖安全。

## 安全界線與驗收

- 僅新增管理面板與設計文件。
- 不修改 main、既有 JSON、QA 規則、workflow、排程或網站首頁。
- 無新依賴；沿用純 HTML/CSS/JS。
- 八種下載必須逐一驗證筆數、JSON parse、CSV 欄位及中文編碼。
- 任何缺少資料來源的卡片明確顯示 N/A。
- 錯誤紀錄需能辨識資料缺口與 Actions 執行失敗。
- Draft 階段不啟用管理員登入，不宣稱安全防護已完成。

## 預覽限制

GitHub Pages 正式網址目前只會呈現已部署版本；Draft PR 分支本身不會自動成為 Pages 預覽。需另設 PR preview 部署機制或使用隔離的預覽主機，不能為了預覽而直接修改 main／正式網站。

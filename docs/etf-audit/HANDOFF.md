# HANDOFF｜ETF 118 檔官方網址稽核

更新日期：2026-12-05  
分支：`agent-chatgpt-etf-official-url-audit-20261205`  
Base：`main`

## 本次已完成

1. 唯讀確認 main 的 `data/etf-meta.json`：
   - SHA：`6983099c9068cf00d9b01359fec785fddb28ecad`
   - `as_of=2026-12-04`
   - ETF 數量 370
   - 目標 `official_url_type=issuer_site` 118 檔。
2. 搜尋 GitHub PR／分支，未找到既有 ETF official URL audit 專用 PR 或稽核文件。
3. 建立本專用分支，僅從 main 分出，未改 main。
4. 本 Draft PR 初始文件整理前五批查證成果，共 60 檔；將批次級證據與單檔頁面證據分開描述。
5. 整理剩餘 58 檔待查清單與已知風險。

## 尚未完成

- 尚未逐檔重驗前五批所有 URL 的頁面代碼／名稱與可用狀態。
- 尚有 58 檔待逐檔查證。
- 尚未將 118 檔結果完整落實為逐檔、可追溯的結構化證據紀錄。
- 尚未做費率、保管費、配息政策或持股資料稽核。
- 尚未執行 repo 內自動化 QA；本 PR 目前是文件初始提交。
- 尚未修改 `data/etf-meta.json` 或其他正式資料。

## 下一步

1. 依投信批次完成台新、凱基、復華、統一、永豐、第一金、大華銀、富蘭克林華美、兆豐、聯博、華南永昌、聯邦、貝萊德、野村、玉山、街口官方來源查證。
2. 對每檔 ETF 記錄：代碼、名稱、issuer、原始 URL、核實 URL、頁面類型、證據摘錄、查證日期、HTTP／頁面可用性、結果狀態。
3. 每一筆 URL 必須在頁面內容核對代碼或基金名稱；不能只依 URL pattern。
4. 重新核驗前五批現有 URL；修正失效、錯碼或錯誤層級。
5. 完成 118 檔覆蓋率、重複 URL、錯碼、未確認項目、官方來源網域與證據完整性 QA。
6. QA 全通過後才將 Draft PR 轉 Ready for review；未經明確批准不合併。

## 安全界線

- 不修改 main、不 force push。
- 不修改 ETF 正式資料、價格、NAV、持股或費率。
- 不觸發 daily-update、歷史回補或其他資料寫入 workflow。
- 不猜測 URL，不把第三方來源標成官方。
- 無法確認者保留 `unverified`，並記錄原因。

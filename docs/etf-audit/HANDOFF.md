# HANDOFF｜ETF 118 檔官方網址稽核

更新日期：2026-12-05  
PR：#38（Draft）  
分支：`agent-chatgpt-etf-official-url-audit-20261205`  
Base：`main`

## 基準與範圍

- Repository：`evanhsia-git/mklab-stock`
- 基準檔：`data/etf-meta.json`
- 基準 SHA：`6983099c9068cf00d9b01359fec785fddb28ecad`
- `as_of=2026-12-04`，ETF 總數 370。
- `official_url_type=issuer_site` 目標 118 檔。

## 本階段完成

1. 建立並持續沿用 PR #38，沒有另開 PR。
2. 初始前五批 60 檔保留在 `batches`，分清楚批次級證據與單檔頁面證據。
3. 剩餘 58 檔建立 58 筆 `review_records`，每筆包含代碼、名稱、投信、原始 URL、證據 URL、頁面層級、查證註記、日期及狀態。
4. 以 main 的 118 檔清單驗證：60 個初始批次代碼 + 58 筆 review_records = 118；合併後 118 個唯一代碼，與基準清單完全一致。
5. 剩餘 58 檔均已有可追溯官方來源線索；統一投信 00411A、00987D、00853B、00931B 已補入使用者提供的官方單檔基金資訊頁 URL，四筆暫列 partial，等待頁面內容與 HTTP／redirect 獨立重測。
6. 已找到華南永昌 009822 商品頁及街口 00992B 官方專案頁；統一 00966B 有直接列代碼之官方 PDF；統一四檔單檔頁 URL 已補入 JSON 與稽核報告，但外部讀取端無法載入，尚未視為頁面內容驗證完成。
7. PR 描述更新進度；Draft 保持開啟，未合併。

## 剩餘 58 檔證據分布

以 JSON 最新紀錄為準；「有官方證據」不等於全部都有單檔商品頁。總覽、文件、專案頁、交易所資料均依實際層級標示。搜尋索引不等於即時 HTTP 可用性測試。

## 尚未完成

1. 統一投信四檔（00411A、00987D、00853B、00931B）已補入官方單檔頁 URL；外部讀取端回報 Site is not available，頁面內代碼／名稱、HTTP 狀態與 redirect 尚未獨立驗證。
2. 前五批 60 檔尚未逐檔重驗 URL、頁面內代碼／名稱及重新導向。
3. 目前仍未完成 118 檔 URL 即時 HTTP／redirect／HTTPS 與頁面內容一致性測試。
4. 尚未將前五批 60 檔補成逐檔結構化紀錄；目前 JSON 有 60 檔批次資料與 58 筆逐檔 review_records。
5. 尚未進行費率、配息政策、持股、NAV 稽核；本 PR 範圍僅為官方網址。
6. PR 對應的 qa-gate 尚需針對最新 HEAD 確認最終結果。

## 下一步

1. 對統一投信四個單檔頁 URL 重測 HTTP 狀態、redirect，並確認頁面內代碼／名稱與 fundCode 對應。
2. 對前五批 60 檔逐檔重驗 URL、商品代碼／名稱、頁面層級。
3. 對 118 檔執行 HTTP 狀態、redirect、HTTPS、官方網域、代碼／名稱一致性測試。
4. 將初始 60 檔補成逐檔結構化紀錄，讓 JSON 最終具備 118 筆可追溯記錄。
5. 完成 QA 後更新 HANDOFF；只有 118 檔都有明確結果（已確認或未確認）且檢查通過，才轉 Ready for review。

## 安全界線

- 不修改 main、不 force push、不合併 PR。
- 不修改 `data/etf-meta.json`、行情、NAV、持股、費率或抓取程式。
- 不觸發 daily-update、歷史回補或其他資料寫入 workflow。
- 不猜測 URL，不把總覽／專案／交易所頁冒稱單檔商品頁。
- 無法確認者保留 `unverified`，並記錄原因。


## 第四輪補充（2026-12-05）

使用者提供統一投信 00411A、00987D、00853B、00931B 四檔單檔基金資訊頁 URL，已登錄於 `official-url-audit.json`，並更新稽核 Markdown。四檔均暫列 partial；外部頁面讀取端回報 Site is not available，因此仍需獨立 HTTP／redirect 與頁面內代碼／名稱核驗。
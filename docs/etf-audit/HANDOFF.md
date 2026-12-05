# HANDOFF｜ETF 118 檔官方網址稽核

更新日期：2026-12-05  
PR：#38（Draft）  
分支：`agent-chatgpt-etf-official-url-audit-20261205`  
Base：`main`

## 最新狀態摘要（2026-12-05；PR #38 HEAD 6bd656f），未取得即時頁面核驗，維持 partial。
- 統一投信四檔：另找到第三方 ETF 資料頁及交易所 ISIN 搜尋索引可作交叉參考，但不是投信官方頁面，不足以升級官方網址稽核狀態；四筆維持 partial。
- 本輪不將搜尋索引等同即時 HTTP／頁面驗證，不調整 verified／partial 數量；仍為 83 verified、35 partial。未修改正式 ETF 資料、程式或觸發 daily-update／歷史回補。


## 第十五輪補充（2026-12-05；QA #672 success）

- QA #672（run ID 47458641761）已完成，qa-gate 全部 17 個步驟 success，驗收 HEAD 為 6bd656f9a5c8ef5448adb84ca5ebf8efafc0f297。
- 中信 12 檔已補官方配息專區搜尋索引證據；00955 尚未找到可直接核對的官方頁。直接頁仍受 JavaScript 限制，12 檔均維持 partial。
- 國泰 10 檔官方單檔頁搜尋索引可見代碼／名稱，但直接開啟多數為 0 readable lines；00687C、00990B 另有官方總覽／配息頁線索。12 檔均維持 partial。
- 大華銀 4 檔官方 ETF 總覽索引可見代碼／名稱，但直接頁仍 Internal Error；維持 partial。
- 元大 00870B 官方單檔頁搜尋索引可見代碼／名稱及基本資料，但直接頁仍不可讀；維持 partial。
- 統一 4 檔及華南永昌 009822 仍待取得可直接核對的官方頁面內容或官方文件證據。
- 本輪只補強證據 URL／註記，沒有升級任何狀態；仍為 83 verified、35 partial。未修改正式 ETF 資料或程式，未觸發 daily-update／歷史回補。

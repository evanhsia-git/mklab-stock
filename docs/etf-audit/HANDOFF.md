# HANDOFF｜ETF 118 檔官方網址稽核

更新日期：2026-12-05  
PR：#38（Draft）  
分支：`agent-chatgpt-etf-official-url-audit-20261205`  
Base：`main`

## 最新狀態摘要（2026-12-05；PR #38 HEAD 0b44679；QA #677 success）

- 目標 118 檔，與 main 基準代碼／名稱／issuer 逐筆比對無 mismatch；正式 ETF 資料與程式未修改。
- 截至 QA #676 驗收 HEAD 6aaf99f，最新逐筆統計為 **107 verified、11 partial**。第十九輪新增元大 00870B 官方可讀單檔分頁，升級 verified。
- QA #676：run ID 47467576083，驗收 HEAD 6aaf99f8488ab6e31ed2f716d48795c50479d2a2，qa-gate success；本輪新增文件變更需等待下一次 QA。
- PR #38 保持 Draft、未合併；變更範圍仍為 5 份稽核文件。
- 不將第三方資料或單純搜尋摘要當作官方頁面直接驗證；不觸發 daily-update、歷史回補或正式資料寫入。


## 第十五輪補充（2026-12-05；QA #672 success）

- QA #672（run ID 47458641761）已完成，qa-gate 全部 17 個步驟 success，驗收 HEAD 為 6bd656f9a5c8ef5448adb84ca5ebf8efafc0f297。
- 中信 12 檔已補官方配息專區搜尋索引證據；00955 尚未找到可直接核對的官方頁。直接頁仍受 JavaScript 限制，12 檔均維持 partial。
- 國泰 10 檔官方單檔頁搜尋索引可見代碼／名稱，但直接開啟多數為 0 readable lines；00687C、00990B 另有官方總覽／配息頁線索。12 檔均維持 partial。
- 大華銀 4 檔官方 ETF 總覽索引可見代碼／名稱，但直接頁仍 Internal Error；維持 partial。
- 元大 00870B 官方單檔頁搜尋索引可見代碼／名稱及基本資料，但直接頁仍不可讀；維持 partial。
- 統一 4 檔及華南永昌 009822 仍待取得可直接核對的官方頁面內容或官方文件證據。
- 本輪只補強證據 URL／註記，沒有升級任何狀態；仍為 83 verified、35 partial。未修改正式 ETF 資料或程式，未觸發 daily-update／歷史回補。


## 第十六輪補充（2026-12-05；QA #673 success）

- QA #673（run ID 47466400789）已完成，qa-gate 全部步驟 success，驗收 HEAD 為 367d618a14afd125d2e48d99edd6ce2c47458019。
- **00955 中信日本商社**：中國信託投信官方 DM PDF 直接可讀，明列代碼 00955 與證券簡稱中信日本商社；已由 partial 更新為 verified，頁面層級 issuer_document。官方 PDF：`https://www.ctbcinvestments.com/fund/pdf/ETF_eDM/00955_DM.pdf`。
- **00990B 國泰收益非投等債**：國泰投信官方專案頁直接可讀，明列證券代碼 00990B 及對應基金名稱；已由 partial 更新為 verified，頁面層級 issuer_project。官方頁：`https://www.cathaysite.com.tw/proj/gdiubond/index.html`。
- 最新狀態：85 verified、33 partial。僅確認官方來源與代碼／名稱對應，不延伸為 NAV、費率、配息、持股等資料驗證。
- 本輪只更新 ETF 官方網址稽核文件；正式 ETF 資料、行情、NAV、持股及抓取程式均未修改，不觸發 daily-update 或歷史回補。PR #38 保持 Draft，不合併。


## 第十七輪補充（2026-12-05；QA #674 success）

- QA #674（run ID 47466928166）已完成，qa-gate 全部步驟 success，驗收 HEAD 為 4a61665008f09b7862c53ce9a481c183971f9bd5。
- **國泰投信 10 檔**：00687B、00725B、00726B、00727B、00761B、00780B、00781B、00782B、00799B、00933B。國泰官方 ETF 配息行事曆 PDF 第 5 頁直接列出證券代碼及證券簡稱，已更新為 issuer_document／verified。官方 PDF：`https://www.cathaysite.com.tw/proj/202201dividends/etf/api/Media/Get?f=73b8dbc2-5cec-446d-bb2c-efc37956f13e.pdf`。
- **中信投信 9 檔**：00772B、00773B、00848B、00849B、00862B、00884B、00928 由官方風險揭露 PDF 直接核對；00948B、00981D 由官方配息公告 PDF 直接核對。9 筆已更新為 issuer_document／verified。
- 最新狀態：102 verified、16 partial。只確認官方文件與代碼／名稱對應，不延伸為費率、NAV、配息或持股等欄位驗證。
- 本輪僅更新 ETF 官方網址稽核文件，不修改正式 ETF 資料、行情、NAV、持股或抓取程式；不觸發 daily-update／歷史回補。PR #38 保持 Draft，不合併。


## 第十八輪補充（2026-12-05；QA #675 success）

- QA #675（run ID 47467270173）已完成，qa-gate success，驗收 HEAD 為 4354740904318703c45e8664e1536b5bd433d2e8。
- **009822 華南永昌未來金融**：華南永昌官方產品專案頁已可直接讀取；TPEx 官方公告明列代碼 009822、簡稱及完整基金名稱，兩個官方來源交叉確認，已更新為 issuer_project／verified。官方頁：`https://www.hnfunds.com.tw/pdf_file/009822/index.htm`；TPEx公告：`https://www.tpex.org.tw/storage/eb_data/11401/11400000051.html`。
- **00687C 國泰20年美債+櫃U**：國泰投信官方 PDF 第 9 頁直接列出證券簡稱及代碼，已更新為 issuer_document／verified。官方 PDF：`https://www.cathaysite.com.tw/uploads/202501.pdf`。
- **大華銀 009815、00983B、00984B**：補入各自官方單檔商品 URL，但直接開啟仍 Internal Error，保留 partial。
- 第十七輪摘要的數字誤植已更正；逐筆 JSON 統計在上一版為 104 verified、14 partial，本輪後為 **106 verified、12 partial**。
- 本輪只更新 ETF 官方網址稽核文件，不修改正式 ETF 資料、行情、NAV、持股或抓取程式；不觸發 daily-update／歷史回補。PR #38 保持 Draft，不合併。


## 第十九輪補充（2026-12-05；QA #676 success）

- QA #676（run ID 47467576083）已完成，qa-gate success，驗收 HEAD 為 `6aaf99f8488ab6e31ed2f716d48795c50479d2a2`。
- **元大 00870B**：原 `Basic_information` 頁仍導向 maintenance；同一檔官方持股比重分頁 `https://www.yuantaetfs.com/product/detail/00870B/ratio` 可直接讀取，頁面標題與第 42–44 行明列代碼 00870B 及基金簡稱，已改用此可讀官方單檔 URL，升級 `issuer_product`／`verified`。
- **統一 00411A、00853B、00931B、00987D**：補充 SITCA 官方 ETF 專區代碼／簡稱登錄證據；統一投信單檔 URL 仍不可直接讀取，4 筆維持 partial。
- **中信 00795B、00863B、00864B**：補充中國信託銀行官方 ETF 文件與 SITCA 官方 ETF 專區交叉資料；中信投信頁仍受 JavaScript 限制，3 筆維持 partial。
- 大華銀 00959B、009815、00983B、00984B 官方網址直接開啟仍 Internal Error，維持 partial。
- 最新統計：**107 verified、11 partial**（118 檔）。只確認官方網址／文件與代碼名稱對應，不延伸為 NAV、費率、配息、持股等欄位驗證。
- 本輪僅更新稽核文件，不修改正式 ETF 資料、行情、NAV、持股或抓取程式；不觸發 daily-update／歷史回補。PR #38 保持 Draft，不合併。


## 第二十輪補充（2026-12-05；QA #677 success）

- QA #677（run ID 47469040489）已完成，qa-gate success，驗收 HEAD 為 `0b44679e6814f1066e809367a9b0ff466f3f7558`。
- **大華銀 4 檔**：00959B 找到官方單檔專案頁；009815、00983B、00984B 找到官方單檔商品頁。搜尋索引可直接列出代碼與名稱，但本輪直接開啟仍回 Internal Error。已將 00959B 的網址更新為專案頁，另三檔維持專屬產品頁 URL，四筆皆維持 partial。
- **中信 3 檔**：00795B、00863B、00864B 改用中國信託投信官方 ETF 基金總覽 URL。搜尋索引列出代碼與名稱；直接開啟仍受 JavaScript 限制，維持 partial。
- **統一 4 檔**：官方單檔頁仍不可直接讀取，維持 partial。
- 最新統計：**107 verified、11 partial**（118 檔）。本輪不把搜尋索引或第三方／公會交叉資料當成發行商頁面直接驗證。
- 本輪只更新稽核文件，不修改正式 ETF 資料、行情、NAV、持股或抓取程式；不觸發 daily-update／歷史回補。PR #38 保持 Draft，不合併。


## 封存快照（2026-12-05；本次文件更新後待 QA）

- 範圍：main 基準 370 檔 ETF 中，118 檔 `official_url_type=issuer_site` 官方網址稽核。
- 逐筆紀錄：118 筆、代碼唯一；目前 **107 verified、11 partial**。此狀態只代表官方網址／文件與代碼名稱對應的證據層級，不代表 NAV、費率、配息、持股已驗證。
- 本次集中封存 11 筆未完成紀錄的所有已取得線索；不將搜尋摘要、SITCA／交易所／集團交叉資料或非發行商網域 PDF 冒充投信官方單檔驗證。

### 11 筆保留待補

| 發行商 | 代碼 | 已保存內容 | 尚缺／待補 |
|---|---|---|---|
| 統一投信 | 00411A、00853B、00931B、00987D | 官方 fundCode 單檔 URL、SITCA 代碼／簡稱交叉資料 | 可直接讀取的統一投信官方頁或官方文件 |
| 大華銀投信 | 00959B | 官方專案／產品頁及文件入口 | 可讀取的官方公開說明書／簡式公開說明書 PDF |
| 大華銀投信 | 009815 | 官方產品頁；非發行商網域簡式說明書副本線索 | 大華銀官方網域可追溯的正式文件 |
| 大華銀投信 | 00983B、00984B | 官方 DM PDF，兩檔代碼及名稱可核對 | 各檔完整公開說明書或官方月報；DM 不等同公開說明書 |
| 中信投信 | 00795B、00863B、00864B | 官方 ETF 總覽／配息頁搜尋索引、SITCA 及集團文件交叉資料 | 可直接讀取的中信投信官方頁或官方 PDF |

### 封存原則

1. 11 筆全部維持 `partial`，不補造缺漏欄位、不降格或升格證據。
2. 非發行商網域的文件僅列補充線索；不當作 issuer_document。
3. 官方 DM、官方公告、基金總覽、配息頁及公會資料均按實際文件層級標記，不冒充完整公開說明書。
4. 後續補件只更新相應逐筆紀錄；新證據取得前不修改正式 ETF 資料、NAV、費率、持股或行情。
5. 本次是文件封存更新，需以本次 commit 的 QA 結果作為驗收；先前 QA #677 不涵蓋本次新增內容。

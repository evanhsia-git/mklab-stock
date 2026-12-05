# HANDOFF｜ETF 118 檔官方網址稽核

更新日期：2026-12-05  
PR：#38（Draft）  
分支：`agent-chatgpt-etf-official-url-audit-20261205`  
Base：`main`

## 最新狀態摘要（2026-12-05；PR #38 HEAD 214c79c）

- GitHub Actions QA #665：**success**（run ID：47384649096）；Quality Gate 與本次列入的回歸測試全部通過。
- 目標 118 檔，`review_records` 共 118 筆、118 個唯一代碼；與 main 基準代碼／名稱／issuer 比對 0 mismatch。
- 最新狀態：**83 verified、35 partial**；頁面層級：issuer_product 60、issuer_overview 52、issuer_document 3、issuer_project 3。
- 35 筆 partial：統一 4、大華銀 4、華南永昌 1、元大 1、中信 13、國泰 12。逐檔原因見本文件「尚餘 35 筆 partial 明細」。
- PR #38 維持 Draft、未合併；HEAD 與 QA #665 驗收版本一致。未修改正式 ETF 資料、未觸發 daily-update 或歷史回補。
- QA #665 通過僅代表自動化品質閘門通過；118 檔即時 HTTP／redirect／HTTPS 及所有頁面內容一致性仍未全部完成，因此不可轉 Ready for review。

## 基準與範圍

- Repository：`evanhsia-git/mklab-stock`
- 基準檔：`data/etf-meta.json`
- 基準 SHA：`6983099c9068cf00d9b01359fec785fddb28ecad`
- `as_of=2026-12-04`，ETF 總數 370。
- `official_url_type=issuer_site` 目標 118 檔。

## 本階段完成

1. 建立並持續沿用 PR #38，沒有另開 PR。
2. 初始前五批 60 檔已展開為逐檔結構化紀錄；群益 12 檔與部分元大／國泰單檔頁列為 `issuer_product` 候選，其餘明確保留總覽層級，不冒稱單檔頁。
3. 剩餘 58 檔建立 58 筆 `review_records`，每筆包含代碼、名稱、投信、原始 URL、證據 URL、頁面層級、查證註記、日期及狀態。
4. 以 main 的 118 檔清單驗證：前五批 60 檔 + 原有 58 檔現已全部轉為 `review_records`，合計 118 筆唯一代碼，與基準清單完全一致。
5. 剩餘 58 檔均已有可追溯官方來源線索；統一投信 00411A、00987D、00853B、00931B 已補入使用者提供的官方單檔基金資訊頁 URL，四筆暫列 partial，等待頁面內容與 HTTP／redirect 獨立重測。
6. 已找到華南永昌 009822 商品頁及街口 00992B 官方專案頁；統一 00966B 有直接列代碼之官方 PDF；統一四檔單檔頁 URL 已補入 JSON 與稽核報告，但外部讀取端無法載入，尚未視為頁面內容驗證完成。
7. PR 描述更新進度；Draft 保持開啟，未合併。

## 早期階段快照（已被最新狀態摘要取代）

本文件後續第十三輪及上方最新狀態摘要為目前有效統計；早期輪次中的 verified／partial 數字僅供追溯歷程，不得當作目前進度。

## 尚未完成

1. 統一投信四檔（00411A、00987D、00853B、00931B）已補入官方單檔頁 URL；外部讀取端回報 Site is not available，頁面內代碼／名稱、HTTP 狀態與 redirect 尚未獨立驗證。
2. 前五批已完成核驗：元大 12 檔、群益 12 檔、富邦 10 檔、台新 10 檔、永豐 8 檔、復華 9 檔、凱基 10 檔。元大 00870B 導向 maintenance 頁，仍為 partial；中信 13 檔有官方總覽／配息頁線索，但直接讀取受 JavaScript 限制，全部保留 partial。
3. 目前仍未完成 118 檔 URL 即時 HTTP／redirect／HTTPS 與頁面內容一致性測試。
4. 目前 JSON 共 118 筆 review_records；逐檔狀態以最新狀態摘要及 JSON 為準。
5. 尚未進行費率、配息政策、持股、NAV 稽核；本 PR 範圍僅為官方網址。
6. 結構性 QA 已完成：118/118 代碼唯一、名稱及 issuer 與 main 基準一致，必填欄位及 enum 合法；URL 可用性與頁面內容 QA 尚未完成。PR 最新 HEAD 的 Actions 結果請以本文最新輪次摘要為準。

## 下一步

1. 對統一投信四個單檔頁 URL 重測 HTTP 狀態、redirect，並確認頁面內代碼／名稱與 fundCode 對應。
2. 對前五批 60 檔逐檔重驗 URL、商品代碼／名稱、頁面層級。
3. 對 118 檔執行 HTTP 狀態、redirect、HTTPS、官方網域、代碼／名稱一致性測試。
4. 完成 118 筆紀錄的頁面證據補強，尤其元大、中信、富邦總覽型紀錄，以及國泰 00990B、中信 00981D 的專案／配息頁精確 URL。
5. 完成 QA 後更新 HANDOFF；只有 118 檔都有明確結果（已確認或未確認）且檢查通過，才轉 Ready for review。

## 安全界線

- 不修改 main、不 force push、不合併 PR。
- 不修改 `data/etf-meta.json`、行情、NAV、持股、費率或抓取程式。
- 不觸發 daily-update、歷史回補或其他資料寫入 workflow。
- 不猜測 URL，不把總覽／專案／交易所頁冒稱單檔商品頁。
- 無法確認者保留 `unverified`，並記錄原因。


## 第四輪補充（2026-12-05）

使用者提供統一投信 00411A、00987D、00853B、00931B 四檔單檔基金資訊頁 URL，已登錄於 `official-url-audit.json`，並更新稽核 Markdown。四檔均暫列 partial；外部頁面讀取端回報 Site is not available，因此仍需獨立 HTTP／redirect 與頁面內代碼／名稱核驗。

## 第五輪補充（2026-12-05）

前五批 60 檔已展開為逐檔 `review_records`，與原 58 筆合計 118 筆唯一代碼，與 main 基準 118 檔一致。這次只將既有官方來源線索結構化；未做 60 檔 HTTP／redirect 即時重測，故全部保留 partial。元大 12 檔、群益 12 檔及富邦 10 檔已記錄各自單檔 URL，且頁面代碼與名稱核驗通過；元大／中信／富邦大多為總覽線索，國泰多數有單檔 URL，00687C 與 00990B 仍需補強。


### 結構性 QA 結果

- main 基準目標：118 檔；review_records：118 筆；唯一代碼：118。
- 代碼、名稱、issuer 與 main 基準逐筆比對：0 mismatch。
- 必填欄位、page_type enum、status enum：全部通過。
- 狀態統計：verified 83、partial 35；頁面層級：issuer_product 60、issuer_overview 52、issuer_document 3、issuer_project 3。元大 12 檔、群益 12 檔及富邦 10 檔官方單檔頁已實際開啟，頁面代碼與名稱一致；台新 10 檔、永豐 8 檔、復華 9 檔官方總覽已直接列出代碼／名稱；凱基另有 8 檔完成官方來源核驗。
- 尚未通過／尚未執行：118 檔即時 HTTP／redirect、HTTPS 及頁面內代碼／名稱驗證；因此不可轉 Ready for review。


## 第六輪補充（2026-12-05）

- 群益投信 12 檔（00722B、00723B、00724B、00754B、00755B、00756B、00764B、00792B、00859B、00860B、00937B、009823）官方單檔頁均可讀取，頁面標題明確列出相符代碼及商品名稱，JSON 狀態更新為 verified。
- 國泰投信 10 個單檔頁在外部讀取時均為 0 readable lines；不據此判定失效，也不標 verified，維持 partial。
- 更新後狀態：verified 20、partial 98；HTTP／redirect 及其餘頁面核驗仍未完成。


## 第七輪補充（2026-12-05）

- 富邦投信 10 檔（00694B、00695B、00696B、00740B、00741B、00746B、00785B、00845B、00846B、009814）官方單檔基金頁均可讀取，頁面列出代碼與基金名稱，JSON 狀態更新為 verified。
- 更新後狀態：verified 30、partial 88；頁面層級 issuer_product 48、issuer_overview 64、issuer_document 3、issuer_project 3。


## 第八輪補充（2026-12-05）

- 元大投信 13 檔均已記錄單檔商品頁 URL；006201、00679B、00697B、00719B、00720B、00751B、00786B、00787B、00788B、00967B、00968B、00969B 共 12 檔頁面可讀取且代碼／名稱相符，更新為 verified。
- 00870B 官方單檔頁直接開啟時導向 maintenance 頁，搜尋索引雖可見商品資訊，但不以索引取代即時頁面核驗，保留 partial。
- 更新後狀態：verified 77、partial 41；頁面層級 issuer_product 60、issuer_overview 52、issuer_document 3、issuer_project 3。


## 第九輪補充（2026-12-05）

中信投信 13 檔已補上更精確官方來源 URL：12 檔為官方基金總覽，00981D 為官方配息專區。搜尋索引可見代碼／名稱，但直接開啟頁面受 JavaScript 限制，因此不升級為 verified，維持 partial。

## 第十輪補充（2026-12-05）

- 台新 10 檔、永豐 8 檔、復華 9 檔官方總覽可讀取且列出目標代碼與名稱，均更新為 verified（issuer_overview）。
- 凱基 8 檔完成核驗：00749B、00777B、00778B、00779B、00950B（官方 ETF 首頁）；00750B、00980T（官方單檔頁）；00840B（官方月報 PDF）。00841B、00890B 尚待補直接可核對來源。
- 更新後狀態：verified 83、partial 35。


## 第十一輪補充（2026-12-05）

- 第一金 00981B 與街口 00992B 官方專案頁已直接讀取，頁面內容可核對 ETF 代碼及基金名稱，更新為 verified；頁面層級維持 issuer_project，不冒稱標準單檔商品頁。
- 更新後狀態：verified 79、partial 39。


## 第十二輪補充（2026-12-05）

- 統一 00966B 官方 ESG 基金資訊揭露 PDF 直接列出代碼及名稱；玉山 00988B 官方上櫃公告 PDF 直接列出代碼、證券簡稱及基金名稱。兩筆均更新為 verified，頁面層級維持 issuer_document。
- 更新後狀態：verified 81、partial 37。


## 尚餘 35 筆 partial 明細（2026-12-05）

| 投信 | 代碼 | 目前原因 |
|---|---|---|
| 統一投信 | 00411A、00853B、00931B、00987D | 使用者提供官方單檔頁 URL，但外部讀取端回報 Site is not available；待驗證 HTTP／redirect／頁面內容 |
| 大華銀投信 | 00959B、009815、00983B、00984B | 官方搜尋索引有單檔資料與代碼名稱，但直接讀取頁面受限制；保留 partial |
| 華南永昌投信 | 009822 | 官方專案頁可讀取且產品名稱可核對，但頁面文字未直接列證券代碼；待補代碼同頁證據 |
| 元大投信 | 00870B | 單檔頁直接開啟導向 maintenance 頁；待重測 |
| 中信投信 | 00772B、00773B、00795B、00848B、00849B、00862B、00863B、00864B、00884B、00928、00948B、00955、00981D | 官方總覽／配息頁搜尋索引有代碼名稱線索，但直接頁面受 JavaScript 限制；保留 partial |
| 國泰投信 | 00687B、00687C、00725B、00726B、00727B、00761B、00780B、00781B、00782B、00799B、00933B、00990B | 10 個單檔頁本次讀取無可讀文字；00687C、00990B 分別只有總覽／專案線索；待替代方式核驗 |

以上合計 35 筆；不得將 partial 直接升級為 verified，須補上實際頁面內容或可靠官方文件證據。


## 第十三輪補充（2026-12-05）

凱基 00841B、00890B 官方單檔商品頁均可直接讀取，頁面標題及基本資料列出代碼與基金名稱，更新為 verified。凱基未完成項目已清零。更新後狀態：verified 83、partial 35。


## 第十四輪補充（2026-12-05）

- PR #38 最新 QA #671 已通過（run ID：47454145271；驗收 commit：ae7d14f62602c42da9115416da7127111d3cac3d）。
- 大華銀投信官方 ETF 總覽搜尋索引可逐筆看到 00959B、009815、00983B、00984B 的證券代碼及基金名稱；官方網址為 https://www.uobam.com.tw/fund/etf/。但直接開啟該網址仍回 Internal Error，尚未完成 HTTP／redirect／頁面即時內容核驗，四筆維持 partial。
- 元大 00870B 官方單檔商品頁搜尋索引可看到代碼及基金簡稱；直接開啟本輪仍回 Internal Error（先前曾導向 maintenance），未取得即時頁面核驗，維持 partial。
- 統一投信四檔：另找到第三方 ETF 資料頁及交易所 ISIN 搜尋索引可作交叉參考，但不是投信官方頁面，不足以升級官方網址稽核狀態；四筆維持 partial。
- 本輪不將搜尋索引等同即時 HTTP／頁面驗證，不調整 verified／partial 數量；仍為 83 verified、35 partial。未修改正式 ETF 資料、程式或觸發 daily-update／歷史回補。

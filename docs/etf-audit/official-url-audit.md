# ETF 官方網址稽核紀錄

最後整理：2026-12-05  
資料基準：`data/etf-meta.json`，main，SHA `6983099c9068cf00d9b01359fec785fddb28ecad`，`as_of=2026-12-04`，370 檔 ETF。目標 118 檔（`official_url_type=issuer_site`）。

## 最新進度（2026-12-05；PR #38 HEAD 0b44679；QA #677 success）

以下表格保留早期前五批的基準快照（當時 60 筆均暫列 partial）；後續各輪已逐步補入官方文件與頁面證據，最新狀態：**107 verified、11 partial**（118 檔），以 JSON 逐筆統計為準。

| 代碼 | ETF 名稱 | 投信 | 頁面層級 | 目前保存 URL |
|---|---|---|---|---|
| 006201 | 元大富櫃50 | 元大投信 | issuer_product | https://www.yuantaetfs.com/product/detail/006201/Basic_information |
| 00679B | 元大美債20年 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00697B | 元大美債7-10 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00719B | 元大美債1-3 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00720B | 元大投資級公司債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00751B | 元大AAA至A公司債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00786B | 元大10年IG銀行債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00787B | 元大10年IG醫療債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00788B | 元大10年IG電能債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00870B | 元大15年EM主權債 | 元大投信 | issuer_product | https://www.yuantaetfs.com/product/detail/00870B/ratio |
| 00967B | 元大優息美債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00968B | 元大優息投等債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00969B | 元大零息超長美債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
| 00772B | 中信高評級公司債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00773B | 中信優先金融債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00795B | 中信美國公債20年 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00848B | 中信新興亞洲債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00849B | 中信EM主權債0-5 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00862B | 中信投資級公司債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00863B | 中信全球電信債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00864B | 中信美國公債0-1 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00884B | 中信低碳新興債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00928 | 中信上櫃ESG30 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00948B | 中信優息投資級債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00955 | 中信日本商社 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00981D | 主動中信非投等債 | 中信投信 | issuer_overview | https://www.ctbcinvestments.com.tw/ |
| 00687B | 國泰20年美債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EA8 |
| 00687C | 國泰20年美債+櫃U(美元) | 國泰投信 | issuer_overview | https://www.cathaysite.com.tw/funds/etf/index.aspx |
| 00725B | 國泰投資級公司債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EAJ |
| 00726B | 國泰新興投等債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EAK |
| 00727B | 國泰優選非投等債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EAL |
| 00761B | 國泰A級公司債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EBE |
| 00780B | 國泰A級金融債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EBI |
| 00781B | 國泰A級科技債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EBJ |
| 00782B | 國泰A級公用債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EBK |
| 00799B | 國泰A級醫療債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EBQ |
| 00933B | 國泰10Y+金融債 | 國泰投信 | issuer_product | https://www.cathaysite.com.tw/fund-details/EDT |
| 00990B | 國泰收益非投等債 | 國泰投信 | issuer_project | https://www.cathaysite.com.tw/funds/etf/index.aspx |
| 00722B | 群益投資級電信債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/103/basic |
| 00723B | 群益投資級科技債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/104/basic |
| 00724B | 群益投資級金融債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/105/basic |
| 00754B | 群益AAA-AA公司債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/171/basic |
| 00755B | 群益投資級公用債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/172/basic |
| 00756B | 群益投等新興公債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/173/basic |
| 00764B | 群益25年美債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/175/basic |
| 00792B | 群益A級公司債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/189/basic |
| 00859B | 群益0-1年美債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/192/basic |
| 00860B | 群益1-5Y投資級債 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/193/basic |
| 00937B | 群益ESG投等債20+ | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/378/basic |
| 009823 | 群益 S&P500 | 群益投信 | issuer_product | https://www.capitalfund.com.tw/etf/product/detail/501/basic |
| 00694B | 富邦美債1-3 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00695B | 富邦美債7-10 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00696B | 富邦美債20年 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00740B | 富邦全球投等債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00741B | 富邦全球非投等債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00746B | 富邦A級公司債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00785B | 富邦金融投等債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00845B | 富邦新興投等債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 00846B | 富邦歐洲銀行債 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |
| 009814 | 富邦標普500 | 富邦投信 | issuer_overview | https://websys.fsit.com.tw/FubonETF/index.aspx |


## 第五輪進度總結（2026-12-05）

- 118 檔均已建立逐檔 `review_records`，與 main 基準清單完全一致。
- 結構性比對：118 筆／118 唯一；代碼、名稱、issuer 比對 0 mismatch；必填欄位及 enum 合法。
- 狀態統計：verified 8、partial 110。頁面層級：issuer_product 38、issuer_overview 74、issuer_document 3、issuer_project 3。
- 尚未完成 118 檔即時 HTTP／redirect、HTTPS 與頁面內容驗證；因此此階段只完成逐檔建檔與結構性 QA，並非整體稽核完成。


## 第六輪：群益投信 12 檔單檔頁實際核驗（2026-12-05）

12 個群益投信官方商品頁均可讀取，頁面標題明確列出與資料清單一致的 ETF 代碼；這 12 筆已由 partial 升為 verified。此結果只確認官方單檔頁與代碼／名稱對應，不延伸至費率、配息、NAV 或持股。

| 代碼 | 官方商品頁標題 | 核驗結果 |
|---|---|---|
| 00722B | 群益15年期以上電信業公司債ETF基金 | verified |
| 00723B | 群益15年期以上科技業公司債ETF基金 | verified |
| 00724B | 群益10年期以上金融債ETF基金 | verified |
| 00754B | 群益15年期以上高評等公司債ETF基金 | verified |
| 00755B | 群益15年期以上公用事業公司債ETF基金 | verified |
| 00756B | 群益15年期以上新興市場主權債ETF基金 | verified |
| 00764B | 群益25年期以上美國政府債券ETF基金 | verified |
| 00792B | 群益15年期以上A級美元公司債ETF基金 | verified |
| 00859B | 群益0-1年期美國政府債券ETF基金 | verified |
| 00860B | 群益1-5年期投資等級公司債ETF基金 | verified |
| 00937B | 群益ESG投等債20+ | verified |
| 009823 | 群益標普500ETF | verified |

國泰投信 10 個單檔網址在本次讀取時皆未提供可讀取的頁面文字（0 readable lines），因此不判定為網址失效或驗證通過，仍保留 partial，待替代方式核驗頁面內容。

## 第七輪：富邦投信 10 檔單檔頁實際核驗（2026-12-05）

富邦投信官方 ETF 單檔基金頁均可讀取，頁面可見證券代號及正式基金名稱，10 檔由 partial 更新為 verified。

| 代碼 | 官方頁面顯示名稱 | 核驗結果 |
|---|---|---|
| 00694B | 富邦美債1-3／美國政府債券1-3年期基金 | verified |
| 00695B | 富邦美債7-10／美國政府債券7-10年期基金 | verified |
| 00696B | 富邦美債20年／美國政府債券20年期以上基金 | verified |
| 00740B | 富邦全球投等債／彭博10年期(以上)BBB美元息收公司債券ETF基金 | verified |
| 00741B | 富邦全球非投等債／彭博優選1-5年非投資等級債券ETF基金 | verified |
| 00746B | 富邦A級公司債／彭博9-35年A級美元息收公司債券ETF基金 | verified |
| 00785B | 富邦金融投等債／全球金融業10年以上美元投等債券ETF基金 | verified |
| 00845B | 富邦新興投等債／中國以外新興市場美元5年以上投資等級債券ETF基金 | verified |
| 00846B | 富邦歐洲銀行債／彭博歐洲區美元7-15年期銀行債ETF基金 | verified |
| 009814 | 富邦標普500／標普500 ETF基金 | verified |

此項只確認投信官方單檔頁、代碼與基金名稱一致，不延伸為費率、配息、NAV 或持股已驗證。

## 第八輪：元大投信 13 檔單檔頁核驗（2026-12-05）

元大投信 13 檔均已補入逐檔官方商品頁 URL；其中 12 檔直接開啟可讀取，頁面列出相符代碼及基金名稱，更新為 verified。00870B 的頁面本次直接開啟時重新導向 maintenance 頁，雖搜尋索引有官方商品資料，仍保留 partial，待重測。

| 代碼 | 官方基金簡稱 | 核驗狀態 |
|---|---|---|
| 006201 | 元大富櫃50基金 | verified |
| 00679B | 元大美國政府20年期(以上)債券基金 | verified |
| 00697B | 元大美國政府7至10年期債券基金 | verified |
| 00719B | 元大美國政府1至3年期債券ETF基金 | verified |
| 00720B | 元大20年期以上BBB級美元公司債券ETF基金 | verified |
| 00751B | 元大20年期以上AAA至A級美元公司債券ETF基金 | verified |
| 00786B | 元大10年期以上美元投資級銀行債券ETF基金 | verified |
| 00787B | 元大10年期以上美元投資級醫療保健債券ETF基金 | verified |
| 00788B | 元大10年期以上美元投資級公共事業電能債券ETF基金 | verified |
| 00870B | 元大15年期以上新興市場主權債ETF基金 | partial |
| 00967B | 元大優息10年期以上美國政府債券ETF基金 | verified |
| 00968B | 元大優息10年期以上已開發市場投資級美元公司債券ETF基金 | verified |
| 00969B | 元大零息超長期美國政府債券ETF基金 | verified |

此項只確認官方單檔頁及代碼／基金名稱，不延伸為費率、配息、NAV 或持股已核實。

## 第九輪：中信投信 13 檔官方來源補強（2026-12-05）

- 12 檔（00772B、00773B、00795B、00848B、00849B、00862B、00863B、00864B、00884B、00928、00948B、00955）已補入中國信託投信官方基金總覽 URL：`https://www.ctbcinvestments.com.tw/Product/List?Kind=1&ProductEtfNo=27`。官方搜尋索引可見各檔代碼及基金名稱，但直接開啟頁面僅回傳 JavaScript 提示，因此均保留 partial，頁面層級為 issuer_overview。
- 00981D 已補入官方配息專區 URL：`https://www.ctbcinvestments.com.tw/Product/Yield?AID=CTBC&FID=31`。搜尋索引列出代碼及名稱；該頁為配息資料，不是標準單檔商品頁，且直接頁面受 JavaScript 限制，保留 partial。


## 第十輪：台新、永豐、復華及凱基官方來源核驗（2026-12-05）

- **台新投信 10 檔**：官方 ETF 商品總覽可直接讀取，基金下拉清單列出 00734B、00842B、00844B、00867B、00942B、00970B、009806、009807、00980B、00989B 及名稱；更新為 verified，頁面層級 issuer_overview。
- **永豐投信 8 檔**：官方 ETF 基金總覽表格列出 00836B、00856B、00857B、00858、00886、00887、00888、00958B 及名稱；更新為 verified，頁面層級 issuer_overview。
- **復華投信 9 檔**：官方 ETF 總覽表格列出 00758B、00759B、00760B、00768B、00789B、00791B、00877、00986D、00998A 及名稱；更新為 verified，頁面層級 issuer_overview。
- **凱基投信 8 檔**：00749B、00777B、00778B、00779B、00950B 在官方 ETF 首頁清單核對；00750B、00980T 在官方單檔商品頁核對；00840B 在官方月報 PDF 核對。8 筆更新為 verified。00841B、00890B 仍待補可直接核對的官方證據。


## 第十一輪：第一金與街口投信官方專案頁核驗（2026-12-05）

- 00981B：第一金投信官方專案頁可讀取，圖片替代文字明確列出 00981B 與基金名稱；更新為 verified，頁面層級 issuer_project。
- 00992B：街口投信官方專案頁可讀取，頁面標題及內文明確列出 00992B 與基金名稱；更新為 verified，頁面層級 issuer_project。
- 專案頁雖可確認代碼與名稱，但仍不是標準單檔商品詳情頁；不將頁面層級改為 issuer_product。


## 第十二輪：統一 00966B、玉山 00988B 官方文件核驗（2026-12-05）

- 00966B：統一投信 ESG 基金資訊揭露 PDF 可讀取，文件明確列出 ETF 代碼及基金名稱，更新為 verified，頁面層級 issuer_document。
- 00988B：玉山投信上櫃公告 PDF 可讀取，文件明確列出基金名稱、證券簡稱及代碼 00988B，更新為 verified，頁面層級 issuer_document。
- 兩筆均是官方文件證據，不標成單檔商品頁。


## 第十三輪：凱基 00841B、00890B 單檔商品頁核驗（2026-12-05）

- 00841B：凱基投信官方單檔頁 `https://www.kgifund.com.tw/Fund/Detail?fundID=J009` 可讀取，頁面標題及基本資料列出 00841B 與「凱基AAA-AA公司債」。
- 00890B：凱基投信官方單檔頁 `https://www.kgifund.com.tw/Fund/Detail?fundID=J014` 可讀取，頁面標題及基本資料列出 00890B 與「凱基ESG BBB債15+」。
- 兩筆均由 partial 更新為 verified，頁面層級 issuer_product。


## 第十四輪補充（2026-12-05）

- PR #38 最新 QA #671 已通過（run ID：47454145271；驗收 commit：ae7d14f62602c42da9115416da7127111d3cac3d）。
- 大華銀投信官方 ETF 總覽搜尋索引可逐筆看到 00959B、009815、00983B、00984B 的證券代碼及基金名稱；官方網址為 https://www.uobam.com.tw/fund/etf/。但直接開啟該網址仍回 Internal Error，尚未完成 HTTP／redirect／頁面即時內容核驗，四筆維持 partial。
- 元大 00870B 官方單檔商品頁搜尋索引可看到代碼及基金簡稱；直接開啟本輪仍回 Internal Error（先前曾導向 maintenance），未取得即時頁面核驗，維持 partial。
- 統一投信四檔：另找到第三方 ETF 資料頁及交易所 ISIN 搜尋索引可作交叉參考，但不是投信官方頁面，不足以升級官方網址稽核狀態；四筆維持 partial。
- 本輪不將搜尋索引等同即時 HTTP／頁面驗證，不調整 verified／partial 數量；仍為 83 verified、35 partial。未修改正式 ETF 資料、程式或觸發 daily-update／歷史回補。


## 第十五輪補充查證（2026-12-05；QA #672 success）

- **QA #672**：run ID 47458641761，HEAD `6bd656f9a5c8ef5448adb84ca5ebf8efafc0f297`；qa-gate job 全部 17 個步驟 success。此結果只代表自動化 QA 通過，不代表 118 檔網址即時驗證全部完成。
- **大華銀 4 檔**：官方 ETF 總覽搜尋索引可見 00959B、009815、00983B、00984B 及名稱；直接開啟總覽仍回 Internal Error，維持 partial。
- **元大 00870B**：官方單檔商品頁搜尋索引可見代碼、基金簡稱及基本資料；直接開啟仍不可讀，維持 partial。
- **中信 12 檔**：官方配息專區搜尋索引可見 00772B、00773B、00795B、00848B、00849B、00862B、00863B、00864B、00884B、00928、00948B、00981D 的代碼與名稱；頁面直接開啟仍顯示 JavaScript 限制，且配息專區不是標準單檔商品頁，維持 partial。00955 本輪仍未找到可直接核對代碼與名稱的中信官方頁。
- **國泰 10 檔單檔頁**：官方搜尋索引可見 00687B、00725B、00726B、00727B、00761B、00780B、00781B、00782B、00799B、00933B 的代碼與名稱；直接開啟多數仍為 0 readable lines，維持 partial。
- **國泰另外 2 檔**：官方預估淨值頁可見 00687C；官方配息資訊頁可見 00990B。兩者為總覽／配息頁，不冒稱單檔商品頁，維持 partial。
- 本輪只更新稽核文件，不改正式 ETF 資料／程式，不觸發 daily-update 或歷史回補；verified／partial 數量不變。


## 第十六輪：中信 00955、國泰 00990B 官方證據完成（2026-12-05；QA #673 success）

- **中信 00955**：取得中國信託投信官方 DM PDF `https://www.ctbcinvestments.com/fund/pdf/ETF_eDM/00955_DM.pdf`，直接讀取第 2 頁明列「00955 中信日本商社 ETF」，基金小檔案亦列證券簡稱「中信日本商社」與證券代碼「00955」。更新為 `issuer_document`／`verified`。中信官方單檔商品頁索引亦有相符代碼名稱，但直接開啟仍受 JavaScript 限制；升級依據是可讀取官方 PDF。
- **國泰 00990B**：國泰投信官方專案頁 `https://www.cathaysite.com.tw/proj/gdiubond/index.html` 可直接讀取，明確說明「國泰收益非投等債」為國泰全球收益非投資等級債券 ETF 基金之證券簡稱，並列出證券代碼 00990B。更新為 `issuer_project`／`verified`。
- 兩筆只確認發行商官方文件／專案頁與代碼名稱對應，不代表費率、NAV、配息、持股等其他資料已核驗。
- 最新數量：**85 verified、33 partial**（118 檔）。其餘 partial 不因第三方來源或搜尋索引單獨升級。
- QA #673：run ID 47466400789，驗收 HEAD `367d618a14afd125d2e48d99edd6ce2c47458019`，全部步驟 success。此 commit 之後的變更仍需等待新 QA。


## 第十七輪：國泰 10 檔、中信 9 檔官方文件核驗（2026-12-05；QA #674 success）

- **國泰投信 10 檔**：同一份國泰投信官方 ETF 配息行事曆 PDF 第 5 頁，直接列出證券代碼與證券簡稱，涵蓋 00687B、00725B、00726B、00727B、00761B、00780B、00781B、00782B、00799B、00933B。10 筆由 partial 更新為 `issuer_document`／`verified`。官方文件：`https://www.cathaysite.com.tw/proj/202201dividends/etf/api/Media/Get?f=73b8dbc2-5cec-446d-bb2c-efc37956f13e.pdf`。
- **中信投信 9 檔**：官方風險揭露 PDF 直接列出 00772B、00773B、00848B、00849B、00862B、00884B、00928；官方配息公告 PDF 直接列出 00948B、00981D。9 筆由 partial 更新為 `issuer_document`／`verified`。
- 中信官方文件：`https://www.ctbcinvestments.com/fund/pdf/index_risk/00772B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00773B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00848B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00849B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00862B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00884B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/index_risk/00928.pdf`、`https://www.ctbcinvestments.com/fund/pdf/ETFLatestDividend/00948B.pdf`、`https://www.ctbcinvestments.com/fund/pdf/ETFLatestDividend/00981D.pdf`。
- 最新統計：**102 verified、16 partial**（118 檔）。這些升級只確認官方文件與代碼／名稱對應，不代表費率、NAV、配息、持股等其他欄位已驗證。
- QA #674：run ID 47466928166，驗收 HEAD `4a61665008f09b7862c53ce9a481c183971f9bd5`，全部步驟 success。本輪文件變更仍需等待新 QA。


## 第十八輪：華南永昌 009822、國泰 00687C 完成核驗（2026-12-05；QA #675 success）

- **華南永昌 009822**：官方產品專案頁 `https://www.hnfunds.com.tw/pdf_file/009822/index.htm` 已可直接讀取，頁面標題及內容對應「華南永昌全球未來金融優選30 ETF」；TPEx 官方公告 `https://www.tpex.org.tw/storage/eb_data/11401/11400000051.html` 明列代碼 009822、簡稱「華南永昌未來金融」及完整基金名稱。兩個官方來源交叉確認，更新為 `issuer_project`／`verified`。
- **國泰 00687C**：國泰投信官方 PDF `https://www.cathaysite.com.tw/uploads/202501.pdf` 第 9 頁直接列出證券簡稱「國泰20年美債+櫃U」及股票代號 00687C，更新為 `issuer_document`／`verified`。
- **大華銀 3 檔**：補入 009815、00983B、00984B 各自的官方單檔商品 URL；搜尋索引可對應代碼與名稱，但直接開啟均仍 Internal Error，保留 partial。
- 第十七輪文字摘要的統計誤植已修正：JSON 逐筆計算為 104 verified、14 partial（非 102／16）。
- 最新統計：**106 verified、12 partial**（118 檔）。僅確認官方頁／文件與代碼名稱對應，不延伸為 NAV、費率、配息、持股等欄位驗證。
- QA #675：run ID 47467270173，驗收 HEAD `4354740904318703c45e8664e1536b5bd433d2e8`，qa-gate success。本輪文件更新仍需等待新 QA。


## 第十九輪：元大 00870B 官方單檔頁替代分頁完成核驗（2026-12-05；QA #676 success）

- **QA #676**：run ID 47467576083，qa-gate job success，驗收 HEAD `6aaf99f8488ab6e31ed2f716d48795c50479d2a2`。此結果只涵蓋該 HEAD；本輪新增文件變更仍需等待下一次 QA。
- **元大 00870B**：原官方基本資訊頁 `https://www.yuantaetfs.com/product/detail/00870B/Basic_information` 本次仍導向 maintenance；改查同一檔 ETF 的官方持股比重分頁 `https://www.yuantaetfs.com/product/detail/00870B/ratio`，該頁可直接讀取，頁面標題及第 42–44 行明列 00870B 與基金簡稱「元大15年期以上新興市場主權債ETF基金」。因此改用可讀的官方單檔頁 URL，更新為 `issuer_product`／`verified`。
- **統一投信 4 檔**：SITCA 官方 ETF 專區可直接列出 00411A、00853B、00931B、00987D 的證券代碼與簡稱；補充作為公會登錄交叉資料。統一投信官方單檔 URL 仍回 Site is not available，故 4 筆維持 partial。
- **中信投信 3 檔**：中國信託銀行官方 ETF 文件列出 00795B、00863B、00864B 及相符基金名稱；SITCA 官方 ETF 專區亦可直接核對證券代碼與簡稱。兩者皆屬發行商以外的官方交叉資料，中信投信產品／總覽頁直接開啟仍受 JavaScript 限制，故 3 筆維持 partial。
- **大華銀 4 檔**：官方 ETF 總覽與部分單檔頁搜尋索引可見代碼／名稱，但直接開啟仍 Internal Error，維持 partial。
- 最新統計：**107 verified、11 partial**（118 檔）。僅確認官方頁／文件與代碼名稱對應，不延伸為 NAV、費率、配息、持股等欄位驗證。
- 本輪只更新稽核文件；正式 ETF 資料、行情、NAV、持股及抓取程式均未修改，不觸發 daily-update 或歷史回補。PR #38 保持 Draft，不合併。


## 第二十輪：大華銀與中信官方 ETF 單檔／總覽網址補強（2026-12-05；QA #677 success）

- **QA #677**：run ID `47469040489`，qa-gate success，驗收 HEAD `0b44679e6814f1066e809367a9b0ff466f3f7558`。本輪新增文件變更仍需等待下一次 QA。
- **大華銀 4 檔**：
  - 00959B 改用官方單檔專案頁 `https://www.uobam.com.tw/Events/00959B/`；搜尋索引明列 00959B 與「大華投等美債15Y+」。
  - 009815 官方單檔頁 `https://www.uobam.com.tw/fund/etf/00648622` 搜尋索引明列代碼、簡稱及基金基本資料。
  - 00983B 官方單檔頁 `https://www.uobam.com.tw/fund/etf/00580860` 搜尋索引明列代碼、簡稱及基金基本資料。
  - 00984B 官方單檔頁 `https://www.uobam.com.tw/fund/etf/00580854` 搜尋索引明列代碼、簡稱及基金基本資料。
  - 四個官方頁直接開啟本輪仍回 Internal Error；只補強官方搜尋索引證據及精確單檔 URL，不將搜尋索引當作即時頁面驗證，4 筆維持 partial。
- **中信 3 檔**：00795B、00863B、00864B 改以官方 ETF 基金總覽 `https://www.ctbcinvestments.com.tw/Product/GetPsProductETFOnlineT5/Info?Kind=1&ProductEtfNo=26` 作為 evidence URL。搜尋索引清單逐筆列出代碼及相符簡稱；直接開啟只回傳需啟用 JavaScript 提示，3 筆維持 partial。
- **統一 4 檔**：SITCA／交易所資料可交叉核對代碼，但統一投信官方單檔頁仍無法由讀取端直接取得；維持 partial。
- 最新統計仍為 **107 verified、11 partial**（118 檔）。本輪沒有新增 verified，避免把官方搜尋索引誤判為直接頁面驗證。
- 本輪只更新稽核文件；正式 ETF 資料、行情、NAV、持股及抓取程式均未修改，不觸發 daily-update 或歷史回補。PR #38 保持 Draft，不合併。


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

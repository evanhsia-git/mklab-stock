# ETF 官方網址稽核紀錄

最後整理：2026-12-05  
資料基準：`data/etf-meta.json`，main，SHA `6983099c9068cf00d9b01359fec785fddb28ecad`，`as_of=2026-12-04`，370 檔 ETF。目標 118 檔（`official_url_type=issuer_site`）。

## 最新進度（2026-12-05；PR #38 HEAD ae7d14f）

- QA #671：**success**（run ID：47454145271）。
- 118 筆 review_records；83 verified、35 partial。
- 本輪補強大華銀 4 檔及元大 00870B 官方來源搜尋索引，但官方頁直接開啟仍受限，因此狀態未變。
- PR #38 維持 Draft、未合併；未修改正式 ETF 資料／程式，未觸發 daily-update 或歷史回補。
- 搜尋索引、總覽線索不等於 HTTP／redirect 與即時頁面內容驗證；不可因此升級狀態。


## 已查證批次

### 1. 元大投信（13 檔）

代碼：006201、00679B、00697B、00719B、00720B、00751B、00786B、00787B、00788B、00870B、00967B、00968B、00969B。

原始網址均指向元大 ETF 官網首頁。已找到官方債券 ETF 分類頁，可收錄多數債券 ETF；006201 已找到官方單檔商品頁。其餘 12 檔目前僅能記為分類頁／總覽層級證據，不得標成單檔頁已確認。006201 商品頁亦可見費率級距資訊，但本批未進行 13 檔費率逐檔稽核。

官方來源：
- https://www.yuantaetfs.com/
- https://www.yuantaetfs.com/product/detail/006201/Basic_information

### 2. 中信投信（13 檔）

代碼：00772B、00773B、00795B、00848B、00849B、00862B、00863B、00864B、00884B、00928、00948B、00955、00981D。

原始網址均指向中信投信官網首頁。已找到官方 ETF 總覽／基金清單，可核對該批 ETF 收錄；00928 已找到官方單檔商品頁；00981D 已找到官方配息頁。其餘項目不能僅憑總覽頁標成單檔商品頁已確認。本批未進行 13 檔費率逐檔稽核。

官方來源：
- https://www.ctbcinvestments.com/
- https://www.ctbcinvestments.com.tw/

### 3. 國泰投信（12 檔）

代碼及已找到的官方頁面：

| 代碼 | 官方頁面／目前證據 |
|---|---|
| 00687B | https://www.cathaysite.com.tw/fund-details/EA8 |
| 00687C | 尚未找到標準單檔頁；官方總覽／預估淨值可作輔助證據，需補查 |
| 00725B | https://www.cathaysite.com.tw/fund-details/EAJ |
| 00726B | https://www.cathaysite.com.tw/fund-details/EAK |
| 00727B | https://www.cathaysite.com.tw/fund-details/EAL |
| 00761B | https://www.cathaysite.com.tw/fund-details/EBE |
| 00780B | https://www.cathaysite.com.tw/fund-details/EBI |
| 00781B | https://www.cathaysite.com.tw/fund-details/EBJ |
| 00782B | https://www.cathaysite.com.tw/fund-details/EBK |
| 00799B | https://www.cathaysite.com.tw/fund-details/EBQ |
| 00933B | https://www.cathaysite.com.tw/fund-details/EDT |
| 00990B | 已找到官方專案介紹頁，但不是標準單檔詳細頁；需按專案頁層級記錄 |

### 4. 群益投信（12 檔）

代碼與已找到的官方單檔頁：

| 代碼 | 官方商品頁 |
|---|---|
| 00722B | https://www.capitalfund.com.tw/etf/product/detail/103/basic |
| 00723B | https://www.capitalfund.com.tw/etf/product/detail/104/basic |
| 00724B | https://www.capitalfund.com.tw/etf/product/detail/105/basic |
| 00754B | https://www.capitalfund.com.tw/etf/product/detail/171/basic |
| 00755B | https://www.capitalfund.com.tw/etf/product/detail/172/basic |
| 00756B | https://www.capitalfund.com.tw/etf/product/detail/173/basic |
| 00764B | https://www.capitalfund.com.tw/etf/product/detail/175/basic |
| 00792B | https://www.capitalfund.com.tw/etf/product/detail/189/basic |
| 00859B | https://www.capitalfund.com.tw/etf/product/detail/192/basic |
| 00860B | https://www.capitalfund.com.tw/etf/product/detail/193/basic |
| 00937B | https://www.capitalfund.com.tw/etf/product/detail/378/basic |
| 009823 | https://www.capitalfund.com.tw/etf/product/detail/501/basic |

已找到的頁面屬群益官方 ETF 商品頁格式；後續仍須重驗每個 URL 的 HTTP 狀態、頁面內代碼／名稱及頁面內容，避免只依 URL 規則推定。

### 5. 富邦投信（10 檔）

代碼：00694B、00695B、00696B、00740B、00741B、00746B、00785B、00845B、00846B、009814。

官方單檔頁格式：
`https://websys.fsit.com.tw/FubonETF/Fund/Profile.aspx?stkId=<代碼>`

逐檔 URL 需將代碼代入並確認頁面內商品代碼／名稱一致。00694B 頁面曾確認列有經理費及保管費級距；這不代表其餘 9 檔費率已查證。本批未完成 10 檔費率稽核。

## 原剩餘 58 檔（現已建立逐檔紀錄）

以下是本稽核第二階段原先處理的 58 檔清單；目前已建立逐檔 review_records。表格保留原始批次分組，不能視為所有網址均已核實。

| 投信 | 待查代碼 | 數量 |
|---|---|---:|
| 台新投信 | 00734B、00842B、00844B、00867B、00942B、00970B、009806、009807、00980B、00989B | 10 |
| 凱基投信 | 00749B、00750B、00777B、00778B、00779B、00840B、00841B、00890B、00950B、00980T | 10 |
| 復華投信 | 00758B、00759B、00760B、00768B、00789B、00791B、00877、00986D、00998A | 9 |
| 統一投信 | 00411A、00853B、00931B、00966B、00987D | 5 |
| 永豐投信 | 00836B、00856B、00857B、00858、00886、00887、00888、00958B | 8 |
| 第一金投信 | 00834B、00981B | 2 |
| 大華銀投信 | 00959B、009815、00983B、00984B | 4 |
| 富蘭克林華美 | 00982B、00986B | 2 |
| 兆豐投信 | 00957B | 1 |
| 聯博投信 | 00980D | 1 |
| 華南永昌投信 | 009822 | 1 |
| 聯邦投信 | 009825 | 1 |
| 貝萊德投信 | 00985D | 1 |
| 野村投信 | 00987B | 1 |
| 玉山投信 | 00988B | 1 |
| 街口投信 | 00992B | 1 |

## 已知需特別注意

- 凱基、永豐等先前曾出現的 URL／內部商品 ID 尚未在本文件中當作已核實證據；必須重新逐檔打開確認。
- 第一金：00834B 曾找到商品頁；00981B 曾找到官方專案頁，兩者層級需分開記錄並重驗。
- 大華銀：00984B 曾只有總覽頁線索；其餘三檔曾有單檔頁線索，但仍需重驗頁面代碼。
- 統一：00966B 曾找到官方 ESG 文件線索，其餘代碼尚無足夠官方商品頁證據。
- 街口 00992B 尚未確認單檔商品頁。
- 不得把搜尋摘要、第三方頁面或官網首頁當成單檔商品頁證據。

## 尚未涵蓋的工作

本稽核只處理官方網址與頁面層級，不等同費率稽核。經理費、保管費、級距、配息政策、持股及 NAV 應另設欄位與官方來源日期，不能因商品頁存在就標為已驗證。

## 6. 剩餘批次第一輪官方來源查證（2026-12-05）

> 本節只記錄目前可由官方來源搜尋結果支持的證據。搜尋引擎索引到頁面不等於已完成即時 HTTP 重測；總覽頁不等於單檔商品頁。

| 投信 | 目前可支持的結果 | 官方來源 | 證據層級 |
|---|---|---|---|
| 台新投信 | 10/10 代碼可在官方 ETF 商品總覽中核對 | https://www.tsit.com.tw/ETF/Home/ETFSeries | 官方總覽 |
| 凱基投信 | 5/10（00749B、00777B、00778B、00779B、00950B）可在官方 ETF 頁核對；另 5 檔仍待確認 | https://www.kgifund.com.tw/Home/ETF | 官方總覽 |
| 復華投信 | 9/9 代碼可在官方 ETF 總覽核對 | https://www.fhtrust.com.tw/ETF/etf_list | 官方總覽 |
| 統一投信 | 0/5 找到可核對本批代碼的投信官方頁 | https://www.ezmoney.com.tw/ | 未確認 |
| 永豐投信 | 8/8 代碼可在官方 ETF 基金總覽核對 | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo | 官方總覽 |
| 第一金投信 | 00834B 有官方單檔頁；00981B 尚待確認 | https://www.fsitc.com.tw/FundDetail.aspx?ID=101 | 單檔商品頁／未確認 |
| 大華銀投信 | 4/4 代碼可在官方 ETF 總覽核對 | https://www.uobam.com.tw/fund/etf/ | 官方總覽 |
| 富蘭克林華美 | 00982B、00986B 均有官方單檔商品頁 | https://www.ftft.com.tw/etf/product/details/?id=173 、 https://www.ftft.com.tw/etf/product/details/?id=176&tab=profile | 單檔商品頁 |
| 兆豐投信 | 00957B 有官方單檔商品頁 | https://www.megafunds.com.tw/MEGA/etf/etf_product.aspx?id=21 | 單檔商品頁 |
| 聯博投信 | 00980D 有官方單檔商品頁 | https://www.abfunds.com.tw/zh-tw/etf/active/fixed-income/abitl-ig-corp-income-active-etf.-.tw00000980d8.html | 單檔商品頁 |
| 華南永昌投信 | TPEx 公告可核對 009822 與經理公司；投信官網商品頁仍待確認 | https://www.tpex.org.tw/storage/eb_data/11505/11500034311.html | 交易所官方文件 |
| 聯邦投信 | 009825 有官方單檔基金頁 | https://www.usitc.com.tw/Fund/FundPage?FundNo=00684464 | 單檔商品頁 |
| 貝萊德投信 | 00985D 有官方單檔商品頁 | https://www.blackrock.com/tw/products/349339/fund | 單檔商品頁 |
| 野村投信 | 00987B 有官方單檔商品頁 | https://www.nomurafunds.com.tw/ETFWEB/product-description?fundNo=00987B&tab=basic | 單檔商品頁 |
| 玉山投信 | 00988B 有官方上櫃前公告 PDF，明確列出代碼與名稱 | https://www.esunam.com/UploadFiles/ManageUnitContentType1/00988B%E4%B8%8A%E6%AB%83%E5%89%8D%E5%85%AC%E5%91%8A%E7%A8%BF_final_20260324094247168992.pdf | 官方文件 |
| 街口投信 | 00992B 尚未找到可核對商品代碼的投信官方頁 | https://www.jkoam.com/ | 未確認 |

### 第一輪結論

- 剩餘 58 檔中，已有 **53 檔**取得至少一項可記錄的官方證據（單檔商品頁、官方總覽或官方文件）；此數字不代表 43 檔全部有單檔商品頁。
- 仍有 **5 檔**未取得足夠的官方逐檔證據：統一投信 5 檔（00411A、00853B、00931B、00966B、00987D）。
- 對 009822，TPEx 官方公告證明其代碼、名稱與經理公司，但仍需補找華南永昌投信自家商品頁。
- 本輪沒有進行 URL 即時 HTTP 狀態測試，需在後續 QA 階段補做。


## 原剩餘 58 檔逐檔初步紀錄

| 代碼 | ETF 名稱 | 投信 | 狀態 | 頁面層級 | 官方證據 |
|---|---|---|---|---|---|
| 00734B | 台新JPM新興債 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00842B | 台新美元銀行債 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00844B | 台新15年IG金融債 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00867B | 台新A-BBB電信債 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00942B | 台新美A公司債20+ | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00970B | 台新BBB投等債20+ | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 009806 | 台新標普500 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 009807 | 台新標普科技精選 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00980B | 台新特選IG債10+ | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00989B | 台新美國非投等債 | 台新投信 | partial | issuer_overview | https://www.tsit.com.tw/ETF/Home/ETFSeries |
| 00749B | 凱基新興債10+ | 凱基投信 | partial | issuer_overview | https://www.kgifund.com.tw/Home/ETF |
| 00777B | 凱基AAA至A公司債 | 凱基投信 | partial | issuer_overview | https://www.kgifund.com.tw/Home/ETF |
| 00778B | 凱基金融債20+ | 凱基投信 | partial | issuer_overview | https://www.kgifund.com.tw/Home/ETF |
| 00779B | 凱基美債25+ | 凱基投信 | partial | issuer_overview | https://www.kgifund.com.tw/Home/ETF |
| 00950B | 凱基A級公司債 | 凱基投信 | partial | issuer_overview | https://www.kgifund.com.tw/Home/ETF |
| 00758B | 復華能源債 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00759B | 復華製藥債 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00760B | 復華新興企業債 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00768B | 復華20年美債 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00789B | 復華公司債A3 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00791B | 復華信用債1-5Y | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00877 | 復華中國5G | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00986D | 主動復華金融債息 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00998A | 主動復華金融股息 | 復華投信 | partial | issuer_overview | https://www.fhtrust.com.tw/ETF/etf_list |
| 00836B | 永豐10年A公司債 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00856B | 永豐1-3年美公債 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00857B | 永豐20年美公債 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00858 | 永豐美國500大 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00886 | 永豐美國科技 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00887 | 永豐中國科技50大 | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00888 | 永豐台灣ESG | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00958B | 永豐ESG銀行債15+ | 永豐投信 | partial | issuer_overview | https://sitc.sinopac.com/SinopacEtfs/Funds/FundInfo |
| 00834B | 第一金金融債10+ | 第一金投信 | verified | issuer_product | https://www.fsitc.com.tw/FundDetail.aspx?ID=101 |
| 00959B | 大華投等美債15Y+ | 大華銀投信 | partial | issuer_overview | https://www.uobam.com.tw/fund/etf/ |
| 009815 | 大華美國MAG7+ | 大華銀投信 | partial | issuer_overview | https://www.uobam.com.tw/fund/etf/ |
| 00983B | 大華優利美公債20 | 大華銀投信 | partial | issuer_overview | https://www.uobam.com.tw/fund/etf/ |
| 00984B | 大華優利美A債15 | 大華銀投信 | partial | issuer_overview | https://www.uobam.com.tw/fund/etf/ |
| 00982B | FT投資級債20+ | 富蘭克林華美 | verified | issuer_product | https://www.ftft.com.tw/etf/product/details/?id=173 |
| 00986B | FT金融債10+ | 富蘭克林華美 | verified | issuer_product | https://www.ftft.com.tw/etf/product/details/?id=173 |
| 00957B | 兆豐US優選投等債 | 兆豐投信 | verified | issuer_product | https://www.megafunds.com.tw/MEGA/etf/etf_product.aspx?id=21 |
| 00980D | 主動聯博投等入息 | 聯博投信 | verified | issuer_product | https://www.abfunds.com.tw/zh-tw/etf/active/fixed-income/abitl-ig-corp-income-active-etf.-.tw00000980d8.html |
| 009822 | 華南永昌未來金融 | 華南永昌投信 | partial | issuer_document | https://www.tpex.org.tw/storage/eb_data/11505/11500034311.html |
| 009825 | 聯邦美國金融創新 | 聯邦投信 | verified | issuer_product | https://www.usitc.com.tw/Fund/FundPage?FundNo=00684464 |
| 00985D | 主動貝萊德優投等 | 貝萊德投信 | verified | issuer_product | https://www.blackrock.com/tw/products/349339/fund |
| 00987B | 野村10+澳洲公債 | 野村投信 | verified | issuer_product | https://www.nomurafunds.com.tw/ETFWEB/product-description?fundNo=00987B&tab=basic |
| 00988B | 玉山嚴選非投債 | 玉山投信 | partial | issuer_document | https://www.esunam.com/UploadFiles/ManageUnitContentType1/00988B%E4%B8%8A%E6%AB%83%E5%89%8D%E5%85%AC%E告稿_final_20260324094247168992.pdf |

未列於上表的項目均保留 `unverified`，詳見同目錄 JSON 的 `review_records`。


## 第二輪補充查證（2026-12-05）

- 凱基 10 檔均已取得投信官方證據：00750B、00980T 有單檔頁；00840B 有官方基金月報 PDF；00841B、00890B 由官方行事曆核對；其餘五檔在官方 ETF 頁面可見。總覽／行事曆／文件證據不等於所有檔案均有獨立商品詳情頁。
- 第一金 00981B 已找到官方專案頁，可確認產品與代碼；頁面類型記為 `issuer_project`。
- 街口 00992B 已由 TPEx 官方行情頁核對代碼與名稱；尚未取得街口投信自家商品頁，因此保留「部分確認」，不可把交易所頁當成投信官網。
- 玉山 00988B 的官方公告 PDF URL 已修正為正確編碼。
- 第二輪後，剩餘 58 檔中 **53 檔已有官方證據**（包含投信總覽、單檔商品頁、官方文件、專案頁或交易所資料），**5 檔仍未取得足夠官方證據**，均為統一投信：00411A、00853B、00931B、00966B、00987D。
- 以上仍未做 URL 即時 HTTP 測試；搜尋引擎索引結果不是可用性測試。


### 第二輪補充：新增逐檔證據 URL

| 代碼 | 官方證據 | 頁面層級 |
|---|---|---|
| 00750B | https://www.kgifund.com.tw/Fund/Detail?fundID=J003 | 單檔商品頁 |
| 00840B | https://www.kgifund.com.tw/Upload/Files/ManageFileUploadMonths/J007.pdf | 官方基金文件 |
| 00841B、00890B | https://line2.kgifund.com.tw/ | 官方行事曆／總覽線索 |
| 00980T | https://www.kgifund.com.tw/Fund/Detail?fundID=J021 | 單檔商品頁 |
| 00981B | https://www.fsitc.com.tw/act/202501_981BETF/index.html | 官方專案頁 |
| 00992B | https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=2026%2F11%2F12&response=html&type=DailyClose | 交易所行情資料，非投信商品頁 |


## 第三輪補充查證（2026-12-05）

- 統一投信 00966B：找到官方 ESG 基金資訊揭露 PDF，內文直接列出 00966B 與基金名稱。
- 統一投信 00853B、00931B：找到官方海外債券 ETF 系列非營業日公告，內文列出相符基金名稱；但該公告摘錄未直接列出代碼，仍屬部分證據，後續需補代碼與基金名稱同頁的直接核對。
- 街口 00992B：找到街口投信官方專案頁，頁面明確列出 00992B 與產品名稱。
- 華南永昌 009822：找到華南永昌投信官方產品頁，頁面提供產品資料與公開說明書。
- 剩餘 58 檔中，**56 檔已有至少一項官方證據，2 檔仍未取得足夠官方證據**：00411A、00987D（統一投信）。


## 第四輪補充查證（2026-12-05）

使用者提供統一投信四檔官方 ETF 基金資訊單檔頁：

| 代碼 | ETF 名稱 | 官方單檔頁 | 頁面參數 |
|---|---|---|---|
| 00411A | 主動統一前沿科技 | https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=64YTW#basic | 64YTW |
| 00987D | 主動統一美債量化 | https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=65YTW#basic | 65YTW |
| 00853B | 統一美債10年Aa-A | https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=37YTW#basic | 37YTW |
| 00931B | 統一美債20年 | https://www.ezmoney.com.tw/ETF/Fund/Info?fundCode=44YTW#basic | 44YTW |

四筆均已登錄為 `issuer_product`，但狀態暫列 `partial`：本次外部讀取端對四個網址均回報 Site is not available，尚未獨立驗證 HTTP 狀態、重新導向及頁面內代碼／名稱。使用者提供的官方網址可作為查證線索，不將其誤記為已完成即時驗證。

**更新後結論：** 58 檔均已有可追溯官方來源線索；其中仍有多筆為總覽／文件／專案頁或尚待 HTTP 重測，不能解讀為 58 檔全部已完成單檔商品頁驗證。統一投信四檔已補上單檔頁 URL，無待查代碼；仍需完成頁面內容及 HTTP／redirect 重測。


## 前五批 60 檔逐檔結構化紀錄（2026-12-05）

前五批已從批次級資料展開為逐檔紀錄，以下表格列出每檔目前保存的證據層級及 URL。**所有 60 筆均暫列 partial**：這代表已有官方頁面線索，但尚未完成即時 HTTP／redirect 與頁面內代碼、名稱核驗；總覽頁不可視為單檔商品頁。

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
| 00870B | 元大15年EM主權債 | 元大投信 | issuer_overview | https://www.yuantaetfs.com/ |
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

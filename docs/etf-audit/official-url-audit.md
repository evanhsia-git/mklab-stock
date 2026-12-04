# ETF 官方網址稽核紀錄

最後整理：2026-12-05  
資料基準：`data/etf-meta.json`，main，SHA `6983099c9068cf00d9b01359fec785fddb28ecad`，`as_of=2026-12-04`，370 檔 ETF。目標 118 檔（`official_url_type=issuer_site`）。

## 總進度

- 目標：118 檔。
- 已完成批次級初步查證：前五家投信，共 60 檔。
- 待逐檔查證：其餘 58 檔。
- 注意：60 檔是「已完成初步查證批次」而非「60 檔均已取得單檔商品頁」。各檔的證據類型仍須逐一落實到結構化紀錄。
- 尚未修改 `data/etf-meta.json`，沒有改動正式 ETF 資料或程式。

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

## 待查批次（58 檔）

以下僅是依目前 ETF 清單整理的待查範圍，不代表已確認其官方頁面存在。每檔都必須以投信官網頁面或官方文件核實代碼與名稱。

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

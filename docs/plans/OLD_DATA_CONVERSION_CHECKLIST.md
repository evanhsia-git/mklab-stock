# 舊資料轉換執行清單

盤點日期：2026-12-22。基準：main `b5c9d8d`。筆數都是當天實測，執行前必須重算。

這份清單承接 PR #212（2026-12-20 的退役盤點），保留仍有效的原則，並更正來源對應。本文件只列計畫，不執行轉換，也不刪除任何檔案。

## 使用者已決定的事

- 六大領域新架構都完成後，才從舊資料獲取與轉換。
- 歷史資料轉入各領域的月份檔，一個月一個檔案，不另設 History 檔。
- 黃金、原油、銅、VIX、比特幣放在 `global-market-alternatives`。
- 最終只留新版檔案運作。舊檔逐項核准後才退役，不提前刪除。

## 開始前必須成立

- [ ] 六個領域的每日資料都由 main 的正式排程寫入，並有連續成功紀錄
- [ ] 月份檔格式定案（使用者預定 2026-12-29 決定是否精簡）
- [ ] 行情月份檔能存放開、高、低、收、成交量，缺值可為 null（目前美股、美股 ETF 沒有成交量）
- [ ] Shared Writer 能寫入過去月份，且回補不會覆蓋較可信的既有值
- [ ] 完整備份舊資料，並試過還原
- [ ] 以一個月份試轉，確認檔案大小與 20 年容量評估相符

## 每一項的執行步驟

1. 重算來源的筆數、代號數與日期範圍，記在該項。
2. 先試轉到暫存位置，不寫入正式檔。
3. 對帳：鍵值（代號＋日期）無重複、無遺漏；數值逐筆比對；差異逐筆說明。
4. 開 PR 寫入新檔，由使用者核准。
5. 讀取端切換到新檔，舊檔保留為備援，經正式排程驗證。
6. 使用者逐項核准後，才停止寫入並退役舊檔。

轉換與退役是兩次不同的核准。「轉換」和「退役」欄由使用者核准後才打勾。

## 一、要轉換的資料

路徑省略 `data/`。月份檔省略 `-YYYY-MM.json`。

### P1 國際總體市場

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P1-1 | `twii-long.json` | `global-market-indices` | 加權指數日線 7,192 筆，1997-07-02 至 2026-11-09 | 舊檔有開高低收，沒有成交量；11-09 之後由 P1-2 接續 | [ ] | [ ] |
| P1-2 | `twii_kdata.js` | `global-market-indices` | 加權指數近 260 個交易日 | 與 P1-1 重疊的日期逐筆比對；首頁與研究頁仍直接讀取 | [ ] | [ ] |
| P1-3 | `global-history-2026/` | 指數與匯率、商品分別進 `indices`、`macro`、`alternatives`；恆生、日經、KOSPI 進 P2 | 9 個代號共 326 個收盤值，2026-11 起 | 舊檔美元兌台幣是 `TWD=X`，新檔是 `USDTWD=X`，需對應 | [ ] | [ ] |
| P1-4 | `us-history-2026/` | `global-market-indices` | 道瓊、S&P 500、那斯達克、那斯達克 100、費半共 175 個收盤值 | PR #212 誤列為 P3、P4 | [ ] | [ ] |
| P1-5 | `indices-history/` | 依類別分到 P1、P2、P3、P5 | 11 天：指數 231、ETF 209、總經 88 筆 | 收盤前抓取的值不可當收盤價；與 P1-3、P1-4 衝突時先查明再取值 | [ ] | [ ] |
| P1-6 | `indices.json` | 同上 | 21 個指數、19 檔 ETF、8 項總經 | 只有最新值，歷史由前五項提供；退役要等所有讀取端、QA 與到期判斷改讀月檔，見 `P1_P2_ACCEPTANCE_20261222.md` | [ ] | [ ] |

### P2 國際股票及 ETF

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P2-1 | P1-3 中的恆生、日經、KOSPI | `international-indices` | 含在 P1-3 | 不與 P1 指數檔重複存放 | [ ] | 隨 P1-3 |
| P2-2 | P1-5 中的國際指數與 8 檔國際 ETF | `international-indices`、`international-etfs` | 含在 P1-5 | 沿用現行備援代號對應 | [ ] | 隨 P1-5 |

國際個股沒有舊資料可轉，從新檔開始累積。

### P3 美國 ETF

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P3-1 | `prices/us/` 的 ETF | `us-etf-market` | 120 檔、31,769 筆，2025-11-28 起 | 與 P4-1 同一份檔案，兩邊筆數加上未分類代號須等於總數 | [ ] | 隨 P4-1 |
| P3-2 | `us/us-etfs.json` | `us-etf-info`、`us-etf-market` | 120 檔 | 目前仍是新檔的上游，寫入程式要先改為直接產生新檔 | [ ] | [ ] |
| P3-3 | `index-holdings/` | `us-etf-holdings` | VOO、DIA、QQQ、SOXX | 12 月已轉入 663 筆；`fetch_index_holdings.py` 仍使用舊檔 | [ ] | [ ] |

`us-etf-corporate` 沒有已確認的舊來源。費率目前在 info，配息與公告需要新的抓取來源。

### P4 美國個股

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P4-1 | `prices/us/` 的個股 | `us-stock-market` | 533 個代號、139,444 筆，2025-11-28 起 | 含還原收盤價，新檔需有對應欄位。`CTVA`、`EA`、`KVUE`、`OIH`、`SPCX`、`WBD` 不在現行名單，先分類再轉 | [ ] | [ ] |
| P4-2 | `us/us-stocks.json` | `us-stock-info`、`us-stock-market` | 527 檔 | 目前仍是新檔的上游；美股頁、觀察清單、估值頁仍讀舊檔 | [ ] | [ ] |
| P4-3 | `us/us-edgar.json` | `us-stock-financial` | 527 檔中 516 檔有資料，共 4,078 個年度 | PR #212 兩處對應互相矛盾，以財報為準；依財報期別歸月的規則待定 | [ ] | [ ] |

`us-stock-corporate` 沒有已確認的舊來源。

### P5 台灣 ETF

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P5-1 | `prices/tw/` 的 ETF | `tw-etf-market` | 375 檔、148,320 筆，最早 2011-01-27 | 2024 年以前只有少數 ETF；成交量多為 null，由 P6-2 補 | [ ] | 隨 P6-1 |
| P5-2 | `etf-nav-history/`、`etf-nav.json` | `tw-etf-market` | 歷史 5,807 筆，2026-10-15 起；最新 375 檔 | NAV、折溢價依淨值日期併入同一列 | [ ] | [ ] |
| P5-3 | `etf-price-history-bfill.json` | `tw-etf-market` | 102 檔、65,907 筆，2023-12-11 至 2026-12-09 | 有 3,968 筆不在 `prices/tw/`，另有 6,779 筆收盤價不同，必須先查明原因；PR #212 漏列 | [ ] | [ ] |
| P5-4 | `etf-holdings-history/`、`etf-holdings.json` | `tw-etf-holdings` | 歷史 31,265 筆；最新 372 檔、14,047 筆 | 部分檔缺持股基準日，不可用抓取日冒充 | [ ] | [ ] |
| P5-5 | `etf-meta.json`、`etf-official.json`、`etf-supplement.json`、`etf-shares.json`、`etf-classified.json`、`tw-etf-meta.json` | `tw-etf-info` | 375、289、8、395、375、373 檔 | 欄位重疊，先定每欄的優先來源；檔數不同要逐檔說明 | [ ] | [ ] |
| P5-6 | `tw-etf-fees.json`、`etf-fees.csv` | `tw-etf-corporate` | 373 檔 | `tw-etf-fees.json` 是費率單一來源，新檔接手並驗證前必須保留 | [ ] | [ ] |
| P5-7 | `etf-yield.json` | `tw-etf-corporate` | 258 檔有近 12 個月配息率 | 只有配息率，沒有逐次配息；逐次配息需要新的來源 | [ ] | [ ] |
| P5-8 | `corporate-actions.json` 的 ETF | `tw-etf-corporate` | 13 筆 | 與 P6-5 合計 35 筆 | [ ] | 隨 P6-5 |

### P6 台灣個股

| 編號 | 舊來源 | 新檔 | 實測內容 | 對帳與注意事項 | 轉換 | 退役 |
|---|---|---|---|---|---|---|
| P6-1 | `prices/tw/` 的個股 | `tw-stock-market` | 1,093 檔、358,971 筆，2025-07-14 起 | 有開高低收，2026 年約 99% 沒有成交量，要與 P6-2 合併 | [ ] | [ ] |
| P6-2 | `history/` | `tw-stock-market`、`tw-etf-market` | 337 天、441,747 筆（含 ETF），2025-08-01 起 | 提供成交量，約兩成有本益比。與 `prices/tw/` 收盤價只有 1 筆不同，另有 538 筆只在這裡 | [ ] | [ ] |
| P6-3 | `stocks.json` | `tw-stock-info`、`tw-stock-market` | 1,468 檔，含 375 檔 ETF | ETF 要分到 P5。這是依賴最多的舊檔，應最後退役；技術指標改為計算產生 | [ ] | [ ] |
| P6-4 | `official-fundamentals.json`、`market-extras.json` | `tw-stock-financial`；融資融券進 `tw-stock-market` | 財報、股利各 1,092 檔；月營收 1,089、融資融券 1,314 檔 | 股利、停牌進 corporate；假日屬交易日曆，不放入個股 | [ ] | [ ] |
| P6-5 | `corporate-actions.json` | `tw-stock-corporate` | 22 筆個股事件（全檔 35 筆） | 報酬計算直接使用，切換前後的還原報酬率必須一致 | [ ] | [ ] |

三大法人買賣超沒有舊資料，也沒有抓取程式，需要另外開發。

## 二、不轉換，由新資料重新產生

| 編號 | 檔案 | 說明 | 退役前需要 | 退役 |
|---|---|---|---|---|
| R-1 | `kline/` | 1,468 檔台股與 ETF K 線。與 `prices/tw/` 比對只有 1 筆缺漏、1 筆不同，須先處理 | 研究頁與報酬計算逐檔讀取，要先有替代讀法，例如建置網站時由月份檔產生 | [ ] |
| R-2 | `us/kline/` | 653 檔美股 K 線 | 同上，並與 `prices/us/` 對帳 | [ ] |
| R-3 | `industry.json` | 產業漲跌統計 | 改由 P6 新檔計算 | [ ] |
| R-4 | `tw-etf-data-status.json` | ETF 資料狀態 | 改由 P5 新檔計算 | [ ] |
| R-5 | `coverage.json`、`gaps.json`、`gaps/`、`manifest.json` | 稽核與檔案清單 | 改為檢查新檔 | [ ] |

## 三、保留

| 檔案 | 理由 |
|---|---|
| `indices-config.json`、`index-proxy.json`、`scoring-config.json`、`industry-codes.json`、`etf-categories.json` | 抓取、評分與分類設定，程式或網頁仍在使用 |
| `us/index-universe.json` | 美股指數成分名單，不是公司事件資料 |
| `corporate-actions-candidates.json`、`corporate-actions-schedule.json` | 事件偵測與預告的工作檔，目前都是空清單 |
| `reference/`、`raw/`、`etf-source-urls.json`、`ETF_SOURCE_REGISTRY.md` | 參考資料、原始來源與來源登記；`raw/official` 內有人工備援檔 |
| `schema/`、`fetch-log.json`、`history-repair-log.json` | 驗證規格、更新狀態與修復紀錄 |
| `digest/` | 每日摘要，另含使用者家用電腦執行的 `fetch_mega_nav_home.py` |
| `ETF_DATA_ENHANCEMENT_PLAN.md`、`ETF_FEE_CORRECTION_LIST.csv` | 文件與費率更正紀錄，可另行封存 |
| `tmp/` | 價格稽核檔，由美股稽核檔的工作另行決定 |

## 四、建議執行順序

1. P1-1 至 P1-5、P2：資料量小，先驗證流程。
2. P3、P4：先完成 `prices/us/` 的領域拆分。
3. P5：先查明 P5-3 的差異。
4. P6：`prices/tw/` 與 `history/` 一次合併，同時供 P5 補成交量。
5. 重新產生第二節的檔案，切換所有讀取端。
6. 最後逐項退役。`indices.json`、`stocks.json` 放在最後。

## 五、已知限制

- **舊資料沒有 20 年。** 台股個股從 2025-07-14、美股從 2025-11-28 開始。加權指數較長，從 1997 年開始。更早的個股資料要另找來源回補，不屬於本清單。
- **尚待決定：** 月份檔格式、財報歸月規則、K 線的替代讀法，以及是否回補更早的歷史。

## 與 PR #212 的關係

本清單取代 #212 的檔案對應與退役建議。#212 的程式與頁面盤點仍可參考。是否關閉 #212 由使用者決定。

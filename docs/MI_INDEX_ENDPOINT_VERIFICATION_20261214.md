# MI_INDEX 官方端點核實報告（2026-12-14）

## 任務目標
釐清 TWSE MI_INDEX `type=00` 與 `type=ALLBUT0999` 的實際資料差異，確認「官方無收盤價登錄」機制使用正確的官方來源。

## 執行範圍（已完成）
- VPS 實際連線 TWSE 官方端點（https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date=YYYYMMDD&type=…）。
- 相同日期 20261210 分別查詢 type=00 與 type=ALLBUT0999，並保存原始回應於本機 scratch（不入 repo）。
- 再抽查 20261211、20261209、20251210，確認非單日特例。
- 檢查既有檔案：skills/data/fetch_data.py、scripts/database_audit.py、data/reference/official-no-close-verified.json、data/schema/official-no-close-verified.schema.json、tests/test_database_audit.py。

## 端點原始證據（VPS 實測，HTTP 200 / stat=OK）

| 日期 | type=00 | type=ALLBUT0999 | type=IND |
|------|---------|-----------------|----------|
| 20261210 | 10 張表，T8="115年12月10日 每日收盤行情()"（無副標題），rows=41,602 | 10 張表，T8="…每日收盤行情(全部(不含權證、牛熊證、可展延牛熊證))"，rows=1,399 | 僅指數表（56/46/…），無個股 T8 |
| 20261211 | T8 rows=41,485 | T8 rows=1,399 | 無個股 T8 |
| 20261209 | T8 rows=41,522 | T8 rows=1,398 | 無個股 T8 |
| 20251210 | T8 rows=34,282 | T8 rows=1,326 | 無個股 T8 |

T8 欄位（16 欄）順序相同：證券代號、證券名稱、成交股數、成交筆數、成交金額、開盤價、最高價、最低價、收盤價、漲跌(+/-)、漲跌價差、最後揭示買價/量、最後揭示賣價/量、本益比。

## 比對結果（核心差異）

1. **代號覆蓋不同，不得視為等價**。
   - type=00 主要為權證 0xxxxx 與 K/R/L 等特殊後綴代號，少量 4 碼 ETF，**不含 1101、2330、1435 等一般上市股票**（20261210：00=41,602 列，6 碼 41,482 / 5 碼 108 / 4 碼 12）。
   - ALLBUT0999 才含一般股票（1101、2330、1435、0050 均在），但僅列「當日有成交」者（20261210：1,399 列），不含權證（030001 不在）。
   - 兩者重疊 287 列；type=00 獨有 41,315 列，ALLBUT0999 獨有 1,112 列。

2. **重疊代號資料一致，僅末欄本益比不同**。
   - 00625K / 00643K / 00707R 在兩者皆 close_raw=`--`、成交量=0、成交筆數=0，開/高/低/收盤皆 `--`；差異僅末欄（type=00 為空字串，ALLBUT0999 為 `0.00`）。

3. **1435（中福）** 只在 ALLBUT0999，20261210 收盤價 16.90、成交金額 118,997、成交筆數 15；故有官方收盤價，**不屬於無收盤登錄**。

4. **非單日特例**：20261209 / 20261211 / 20251210 結果同。

## 程式檢查（既有檔案語意）

| 檔案 | 語意 | 結論 |
|------|------|------|
| `scripts/database_audit.py` | `_is_twse_mi_index_endpoint` 參數白名單恰 `response=json&date={date}&type=00`（第 201、215-230 行）；`validate_official_registry` fail-closed，任何失敗不入 usable、維持 candidate、絕不標 resolved。 | 與 official-no-close-verified **一致，皆採用 type=00**。 |
| `data/reference/official-no-close-verified.json` | endpoint.url_template 嚴格為 `…/MI_INDEX?response=json&date={date}&type=00`；classification_rule 以 close_raw=`--` 與 volume 判定 ZERO_TRADE / DUST_TRADE。 | 端點正確；**endpoint.dataset 原描述「全部上市證券行情表」與實證不符**（type=00 不含一般上市股票），已最小校正。 |
| `data/schema/official-no-close-verified.schema.json` | endpoint 嚴格端點解析；daily_record close_raw 僅接受官方無收盤標記、volume/trades 嚴格整數、value 必要。 | 與端點語意一致。 |
| `skills/data/fetch_data.py` | `_mi_index_rows`（第 230、243-276 行）獨立採用 `type=ALLBUT0999` 抓日常行情備援（STOCK_DAY_ALL 同構 dict），與 official-no-close 驗證是分離管線。 | 各自語意自洽，**不混用，無衝突**。 |
| `tests/test_database_audit.py` | 第三輪 endpoint 嚴格驗證（缺 type=00 / 路徑錯誤 / 多餘參數 / MI_INDEX_X / http 均拒絕）；第三輪 close_raw fail-closed（空字串/null/文字/數值皆拒絕）；87 筆合法登錄仍通過。 | **211/211 PASS，FAIL 0**。 |

## 結論
- type=00 與 ALLBUT0999 有實質差異（代號覆蓋、T8 副標題、末欄本益比），**兩者不等價**，符合「不得只因兩個端點都回傳 JSON，就認定資料等價」。
- 官方無收盤價登錄機制使用 **type=00** 且由 database_audit.py 嚴格驗證端點白名單，**使用正確的官方來源**（對權證類標的有效；1435 在 ALLBUT0999 有收盤價，不納入無收盤登錄）。
- 程式邏輯無缺陷，**未提出程式修正**，僅做文件描述校正（見下文修改前後差異）。
- 未以模擬結果代替真實執行證據；未修改 gaps.json；未放寬 fail-closed；未覆蓋正確歷史行情；未直接修改 main。

## 修改前後差異（本分支）
- `data/reference/official-no-close-verified.json`：
  1. `endpoint.dataset`：由「證交所當日全部上市證券行情表」校正為「證交所部分證券每日收盤行情表（…不含 1101/2330/1435 等一般上市股票…）」。
  2. `note` 末尾補充「端點比對（2026-12-14 VPS）」說明，載列兩端點差異與兩管線不混用聲明。
- 無程式邏輯變更；gaps.json 未動；tests 未動。

## 測試結果
- `python3 tests/test_database_audit.py`：**合計 211 項，PASS 211，FAIL 0**（含第三輪 endpoint type=00 嚴格驗證與 fail-closed 測試）。
- JSON 語法：經 write_file 內建驗證合法。

## 未完成項目（待人工審查）
1. official-no-close-verified.json 僅登錄單一代號 00682U（87 日）；是否擴充至其他無收盤標的，需 Ivan 決定與提供官方逐日證據。
2. fetch_data.py 日常行情備援採用 ALLBUT0999（含一般股票），與 official-no-close 驗證採用 type=00 分離；兩管線命名/註解是否需統一說明，待審查。
3. 未觸碰 gaps.json，亦未執行任何歷史回補；合併後若需將 00682U 等 disposition 寫入 gaps，須另開任務。

## 交付
- 獨立 Draft PR（不合併、不部署、不 force-push、不與其他 PR 混合）。
- 完成 Draft PR 建立後停止，等待人工審查。

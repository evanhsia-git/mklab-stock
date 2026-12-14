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

T8 欄位（16 欄）順序相同：證券代號、證券名稱、成交股數、成交筆數、成交金額、開盤價、最高價、最低價、收盤價、漲跌(+/-)、漲跌價差、最後揭示買價/量、最後揭示賣價/量、本益比。欄位結構相同不代表整張表完全相同：兩張表標題與副標題不同（type=00 為「每日收盤行情()」，ALLBUT0999 為「每日收盤行情(全部(不含權證、牛熊證、可展延牛熊證))」），且末欄本益比在 type=00 為空字串、ALLBUT0999 為 `0.00`。

## 比對結果（核心差異）

1. **代號覆蓋不同，不得視為等價**。
   - type=00 主要為權證 0xxxxx 與 K/R/L/U 等特殊後綴代號，少量 4 碼 ETF，**不含 1101、2330、1435 等一般上市股票**（20261210：00=41,602 列，6 碼 41,482 / 5 碼 108 / 4 碼 12）。U 後綴代號（如 00682U 期元大美元指數，實測為 ETF 類標的）屬本表涵蓋範圍，但代號後綴本身不足以判定證券分類，不得把所有 U 後綴視為同一商品。
   - ALLBUT0999 才含一般股票（1101、2330、1435、0050 均在），但僅列「當日有成交」者（20261210：1,399 列），不含權證（030001 不在）。
   - 兩者重疊 287 列；type=00 獨有 41,315 列，ALLBUT0999 獨有 1,112 列。

2. **重疊代號資料一致，僅末欄本益比不同**。
   - 00625K / 00643K / 00707R 在兩者皆 close_raw=`--`、成交量=0、成交筆數=0，開/高/低/收盤皆 `--`；差異僅末欄（type=00 為空字串，ALLBUT0999 為 `0.00`）。

3. **1435（中福）** 只在 ALLBUT0999，20261210 收盤價 16.90、成交金額 118,997、成交筆數 15；故有官方收盤價，**不屬於無收盤登錄**。

4. **非單日特例**：20261209 / 20261211 / 20251210 結果同。

## C. 官方端點適用範圍限定

1. type=00 是目前 official-no-close 登錄使用的嚴格驗證端點（`scripts/database_audit.py` 參數白名單恰為 `response=json&date={date}&type=00`）。
2. 現有 00682U 的 87 日紀錄已逐日核實（29 日零成交＋58 日塵埃成交但無官方收盤價）。
3. 此結論**不代表所有上市證券都適用此驗證方式**。
4. 此結論**不代表所有無收盤標的都能使用同一端點核實**。
5. 其他證券代號必須逐日取得官方證據，經人工確認後才能擴充。fail-closed 機制維持不變。

## D. 原始證據可重現性

- VPS 抓取日期：2026-12-14 台北時間
- 查詢日期：20261210、20261211、20261209、20251210
- 完整端點：`https://www.twse.com.tw/exchangeReport/MI_INDEX?response=json&date={date}&type=00` 與 `type=ALLBUT0999`
- 原始回應檔案：保存於 `/root/.hermes/cache/scratch/mi_index_evidence/`（`MI_YYYYMMDD_type.json`）
- SHA256：
  - 20261210 type=00: `dc366521cd4aa999f7ba1b72c8406063e61f6c61a6b621e427dfe413e65f1242`
  - 20261210 type=ALLBUT0999: `d52e92cb2a981b3fa952489c33b55640a779cbf1d23aab57a2cdf062933c3d8e`
  - 20261211 type=00: `8a21ef3373dad254ddebee757b9a412aa24e528905082be6912c2df041855a67`
  - 20261211 type=ALLBUT0999: `cf51e82d0d02e30ee2eec2b080b4106a79f3cf94f40ba35eb42b523c877ef0a7`
  - 20261209 與 20251210：原始檔雖稱保存於同目錄，但目前未列出各檔 SHA256；故僅保留為抽查結果，不視為具備雜湊可重現性的證據。若需獨立重現，須由 VPS 確認原始檔仍存在並重新計算 SHA256，不得推定或補造。
- 比對表格名稱：T8（每日收盤行情）
- 重要欄位及差異摘要：見上方【端點比對】與【比對結果】
- 不必將四萬多筆原始回應提交 Git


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
  1. `endpoint.dataset`：由「證交所當日全部上市證券行情表」校正為「證交所部分證券每日收盤行情表（…不含 1101/2330/1435 等一般上市股票…）」，並補充 U 後綴代號（如 00682U 期元大美元指數）屬本表涵蓋範圍，但代號後綴本身不足以判定證券分類。
  2. `note`：補充【端點比對】（T8 欄位結構相同但兩張表標題/副標題不同，欄位結構相同不代表整張表完全相同；末欄本益比差異）、【U 後綴適用範圍】（00682U 為 ETF 類，不得把所有 U 後綴視為同一商品，不擴充其他代號）、【官方端點適用範圍限定】（type=00 僅為 official-no-close 嚴格驗證端點，不代表所有上市證券或無收盤標的皆適用；fail-closed 維持不變）、【原始證據可重現性】（查詢日期、完整端點、原始回應檔案位置、SHA256、比對表格名稱 T8）。
- 無程式邏輯變更；gaps.json 未動；tests 未動；00682U 87 日紀錄完全未變。

## 測試結果
- `python3 tests/test_database_audit.py`：**合計 211 項，PASS 211，FAIL 0**（含第三輪 endpoint type=00 嚴格驗證與 fail-closed 測試）。
- JSON 語法：合法。
- Schema 語意驗證：通過（官方登錄語意驗證）。

## 未完成項目（待人工審查）
1. official-no-close-verified.json 僅登錄單一代號 00682U（87 日）；是否擴充至其他無收盤標的，需 Ivan 決定與提供官方逐日證據。
2. fetch_data.py 日常行情備援採用 ALLBUT0999（含一般股票），與 official-no-close 驗證採用 type=00 分離；兩管線命名/註解是否需統一說明，待審查。
3. 未觸碰 gaps.json，亦未執行任何歷史回補；合併後若需將 00682U 等 disposition 寫入 gaps，須另開任務。

## 交付
- 獨立 Draft PR（不合併、不部署、不 force-push、不與其他 PR 混合）。
- 完成 Draft PR 建立後停止，等待人工審查。

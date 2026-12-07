# 台股個股行情 12/07 延遲｜唯讀根因調查（Draft PR）

調查日期：2026-12-08（Asia/Taipei）  
調查對象：daily #370（Run ID `47862796044`）  
基準 main：`a607e96185965eb440c929ce414c13d7a0dc353f`  
性質：唯讀根因調查；本 PR 僅新增調查文件，不修改程式、資料、Workflow 或排程。

## 1. 已確認事實

- daily #370（workflow_dispatch，main）整體 conclusion=success。
- `tw-stock` job 成功；`fetch_data.py daily`、`append_prices.py --market tw`、QA Gate、推送步驟均完成。
- 該次執行將更新狀態記為 `tw-stock-daily: stale`，不是資料新鮮成功。
- log 明確記錄：
  - `trade_date=2026-12-04, TWSE=1395`
  - TPEX 每日收盤取得 13,734 筆原始資料，過濾後 118 檔 ETF。
  - `定稿防護：跳過今日 2026-12-07`
  - `TWSE 日期 2026-12-04 落後 TPEX 2026-12-07`
- main 的 `data/stocks.json` 在此次驗收時仍是 `meta.as_of=2026-12-04`；行情日期分布為 12/04 共 1,338 檔、12/07 共 118 檔。
- 因此「workflow 成功」不代表台股個股行情已更新；本次 job 將過期狀態明確記錄為 stale。

## 2. 優先根因假說：UTC 日期與台北日期混用

檔案：`skills/data/fetch_data.py`，每日流程的「快照滯後備援／定稿防護」區段。

目前程式使用：

```python
_today_d = dt.date.today()
...
if _d >= _today_d:
    LOG.warn(f"定稿防護：跳過今日 {_d.isoformat()} ...")
    break
```

同一段流程前面卻以 UTC+8 計算 `stamp`，且本專案更新日期與交易日均應以 Asia/Taipei 為準。

daily #370 的 runner log 時間為 2026-12-07 16:09 UTC，即台北時間 2026-12-08 00:09。若 runner 系統時區為 UTC，則：

- `dt.date.today()` 得到 2026-12-07；
- 台北當地日期已是 2026-12-08；
- STOCK_DAY_ALL 回傳日期為 12/04，備援迴圈往後檢查 12/05、12/06，接著遇到 12/07；
- 因 `_d >= _today_d`，12/07 被錯誤當作「今日未定稿」跳過。

這與 log 的「跳過今日 2026-12-07」完全吻合，且能解釋為何跨午夜的補跑仍未取得前一個台北交易日（12/07）行情。

**目前判定：高可信度根因假說，尚未視為最終證實。** 尚須確認 runner 實際時區，以及當時 MI_INDEX 的 2026-12-07 指定日資料是否已完整可取。

## 3. 其他觀察（需分開處理）

- TWSE `STOCK_DAY_ALL` 當時回傳 12/04，log 已明確提示較 TPEX 12/07 落後；不能只憑這點就判定 API 永久故障。
- TPEX 每日收盤主端點有取得 13,734 筆，ETF 118 檔可更新；TPEX PE ratio 端點則連續 5 次回傳非 JSON，這是 PE/PB/殖利率輔助資料問題，不是 1,338 檔上市個股行情缺失的直接原因。
- 12/07 當日 MI_INDEX 是否已完成定稿，仍須以指定日期原始回應、資料筆數與交易所正式資料交叉驗證；不得用未定稿成交量回填。
- 既有 `update_state.py` 正確將行情標記為 stale；它是偵測／重試機制，不是本次抓取日期落後的直接原因。

## 4. 唯讀驗證清單

1. 確認 GitHub Runner 的系統時區，以及 daily #370 執行時 UTC 日期與台北日期的差異。
2. 對照 `fetch_data.py` 所有日期來源，確認 `dt.date.today()`、`datetime.now()` 是否有其他 UTC／台北混用。
3. 唯讀查詢 TWSE MI_INDEX 指定日期 `20261207` 的原始回應：`stat`、個股表筆數、資料日期、OHLC／成交量完整性。
4. 對照下一次台北日曆日執行時的 STOCK_DAY_ALL 與 MI_INDEX 回應，確認 12/07 是否已成為可用定稿資料。
5. 查核備援迴圈的日曆日步進是否會被週末／休市日影響，並評估是否應以正式交易日曆或逐日查詢方式判定。
6. 確認 12/07 上市個股資料缺口是日期判斷造成，還是 MI_INDEX 當時尚未公告；兩者不可混為一談。

## 5. 本 PR 範圍與限制

- 只提交本調查文件，供 PR 直接討論及補充證據。
- 不修改 `skills/data/fetch_data.py`、`scripts/update_state.py`、任何行情 JSON、prices 年度檔、manifest、Workflow、Actions 或排程。
- 不執行補抓、不重建資料、不推送資料更新。
- 根因驗證完成後，另行提出最小修正方案；修正前須確認 MI_INDEX 資料已定稿，避免重演 12/04 盤中成交量未定稿事件。


## 6. 第二輪驗證補充（2026-12-08）

### 6.1 Runner 日期差異已由執行結果反推確認

- daily #370 原始 job log 第一行時間：`2026-12-07T16:09:03Z`；job 是 GitHub-hosted Ubuntu 26.04（非自架 Runner）。
- 同一份 log 顯示 `fetch_data.py` 在台北時間 00:09 左右執行（RunLogger 明確以 UTC+8 格式輸出）。
- 程式沒有設定 `TZ` 環境變數，也沒有呼叫 `tzset()`；該流程的 `dt.date.today()` 因此取 OS 本地日期，而不是程式明確指定的 Asia/Taipei 日期。
- 執行紀錄實際走到 `_d=2026-12-07` 並觸發「跳過今日」分支。由控制流程可反推當時 `_today_d` 不晚於 12/07；但 RunLogger 的台北日期已是 12/08。
- 因此，對本次 run 而言，**程式用於定稿防護的日期比台北日曆日落後一天**，不只是抽象的時區風險。GitHub-hosted runner 的標準環境以 UTC 為基準；本案 log 的 UTC 時戳與實際分支結果相互吻合。

### 6.2 TWSE 官方 12/07 個股收盤資料已可查得

唯讀查詢 TWSE 官方歷史報表，已找到 2026-12-07（民國 115 年 12 月 07 日）「每日收盤行情（全部，不含權證、牛熊證、可展延牛熊證）」資料，頁面列出個股代號、名稱、成交股數、成交金額、開高低收及漲跌等欄位；例如 00400A、00401A、00403A 等標的均有完整 OHLC 與成交量欄位。

官方來源：
- TWSE MI_INDEX 全部（不含權證）歷史行情： https://www.twse.com.tw/exchangeReport/MI_INDEX?response=html&type=ALLBUT0999
- TWSE 每日收盤行情歷史頁： https://www.twse.com.tw/zh/trading/historical/mi-index.html

這證明 12/07 的官方日收盤資料已存在於交易所歷史報表；但這是事後查詢結果，**不能單獨證明該 JSON API 在 daily #370 的 00:09 台北時間已完成發布**。daily #370 log 中沒有 MI_INDEX 請求紀錄，因為程式在發出請求前就被日期防護擋下。

### 6.3 根因判定更新

- **已證實的程式缺陷：** `dt.date.today()` 與流程其他明確使用 UTC+8 的日期基準不一致；daily #370 在台北 12/08 凌晨卻將 12/07 當作「今日」而跳過。
- **高度可信的直接影響：** 12/07 被排除在 MI_INDEX 備援查詢之外，造成程式未嘗試使用指定日行情補齊上市個股。
- **尚未證實的部分：** MI_INDEX JSON 指定日 API 在 00:09 台北時間的即時可用性及回傳筆數。因該次執行根本沒有發出請求，歷史 job log 無法回溯其當時 HTTP 回應。
- 後續驗證應以安全的唯讀請求確認 API 的當前指定日回應結構及筆數；若要確認當時發布時刻，需取得交易所／快取的歷史時間戳，不能以目前頁面存在倒推當時已發布。

### 6.4 日期來源盤點

在目前 main 的 `skills/data/fetch_data.py` 搜尋日期取得方式，發現：
- RunLogger 的 start、log timestamp、end 使用明確 UTC+8。
- `run_daily()` 的 `stamp` 使用明確 UTC+8。
- 快照定稿防護的 `_today_d` 唯一使用 `dt.date.today()`。
- 檔案後段另一個 `stamp` 亦使用明確 UTC+8。
- 未發現該檔案自行設定 `TZ` 或呼叫 `tzset()`。

因此這是單一且具體的日期來源不一致點，不是整支程式所有日期邏輯都使用 UTC。

### 6.5 修正前仍須遵守

- 不可直接移除「當日未定稿」保護。
- 最小修正方向應是讓保護判斷與 RunLogger／交易日基準使用同一個明確 Asia/Taipei 日期來源，並補上跨 UTC 午夜的測試。
- 仍須保留「今天不做 MI_INDEX 備援」的防護語意，避免重演 12/04 盤中未定稿成交量寫入事件。
- 本 PR 仍維持唯讀調查範圍；本次補充只更新調查文件，不更動任何執行程式或資料。

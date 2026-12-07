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

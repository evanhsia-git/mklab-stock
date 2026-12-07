# MKLAB Phase 2 Batch 1｜v7 設計討論稿

> 狀態：Draft PR 討論中；不是實作完成，也不是合併授權。  
> 基準：`efce0fd8a94ac137d4c596705601080d5540b0f4`  
> 原始設計審查報告：`MKLAB_PHASE2_BATCH1_DESIGN_REVIEW_v7.md`（2026-12-07，使用者提供）

## 1. 本 PR 的目的

將 v7 設計從反覆的獨立報告改為 GitHub PR 上的持續討論與逐批修改。先確認介面、政策與測試契約，再於同一分支進行實作；每批修改集中提交並由 CI/QA 驗證。

本 PR 初始提交只建立設計討論基線，不代表任何生產程式已修改。

## 2. v7 已修正的三項核心問題

### P0-1｜MI_INDEX 是日期備援，不是 TWSE 主源失敗備援

- TWSE `STOCK_DAY_ALL` 抓取失敗或空資料：維持既有中止流程，不進入 `pre_write_check()`。
- MI_INDEX 僅在 TWSE 成功、但快照日期落後時作日期備援。
- `date_fallback_used` 僅供稽核，不改變既有日期採信政策。
- `snapshot_completeness()` 的相容介面由 `pre_write_check()` 轉換為 `{"TWSE": True, "TPEX": tpex_ok}`。

### P0-2｜TPEX 無前次資料時維持既有 WARNING 政策

`protect_existing()` 回傳：

```python
{
    "ok": bool,
    "carry_prev": bool,  # 僅代表實際有前次資料被沿用
    "carry_rows": list[dict],
    "reason": str,
}
```

- 本次通過：`ok=True`、`carry_prev=False`、空 carry。
- 本次失敗且前次資料存在：`ok=False`、`carry_prev=True`、沿用 stale 前次資料，WARNING。
- 本次失敗且前次資料不存在：`ok=False`、`carry_prev=False`、空 carry，維持既有 completeness WARNING，不新增 BLOCK。

此項是行為等價重構，不是新增資料缺失阻擋政策。

### P1｜例外處理責任

| 函式 | 例外契約 |
|---|---|
| `protect_existing()` | 不捕捉，向上拋出；呼叫端停止 TPEX 合併及寫入 |
| `snapshot_completeness()` | 不捕捉，向上拋出；由 `pre_write_check()` 捕捉 |
| `pre_write_check()` | 捕捉自身及 completeness 非預期例外，回傳 ERROR 與 type/message/traceback |

資料品質問題為 BLOCK；程式例外為 ERROR；可接受的不完整資料為 WARNING。

## 3. 設計責任邊界

- 共用品質規則與前置檢查放在 `skills/data/data_rules.py`。
- `scripts/mklab_db_quality.py` 維持事後資料庫巡檢 CLI。
- `validate_snapshot()` 維持 doc dict 輸入。
- `snapshot_completeness()` 搬移時保持既有行為。
- REQUIRED 七欄位只補存在性檢查，不擴大值域規則。
- `protect_existing()` 不處理日期、欄位繼承、停牌 null、Manifest、Schema 或 Coverage。
- TPEX 僅比較同分類後的有效 TPEX 子集。
- C5a/C5b 日期保護原位不動。
- `scripts/mklab_watchdog.py`、QA Gate 70 契約、`append_prices.py` 歷史管線及 `SELFHEAL_ENABLED=False` 均不在本批擴大範圍。

## 4. PR 討論中必須先釐清的問題

以下項目先在 PR 討論，不應默認 v7 已完全定稿：

1. **verdict 優先序**：v7 寫為「任一 BLOCK→BLOCK；否則有 ERROR→ERROR」。需確認同時出現 BLOCK 與程式例外時，是否真的要讓 BLOCK 蓋過 ERROR。兩者都必須 fail-closed，但診斷結果不應遺失 ERROR。
2. **TPEX 狀態單一真相來源**：`pre_write_check(tpex_ok=... , protect_result=...)` 同時接受兩個可能不一致的狀態。需確認是否應由 `protect_result["ok"]` 派生，或在入口驗證兩者一致。
3. **來源狀態語義**：核對 `snapshot_completeness()` 的實際呼叫與所有 source 欄位消費端，確定轉換為 TWSE=True 不會掩蓋其他呼叫情境。
4. **TPEX 無前次資料的實際 completeness 輸出**：以基準程式及固定 fixture 核對 warning/issue 的具體內容，避免只依文字註解推定。
5. **結構錯誤分類**：確認非 list、元素非 dict 屬於 ERROR，而缺少 REQUIRED 欄位屬於 BLOCK 的邊界與測試輸入。

以上是設計確認事項，不預先宣告 v7 有錯或要求改變既有政策。

## 5. 實作與驗收順序

1. 先在 PR 討論區逐項確認第 4 節。
2. 確認後才開始第一批程式修改。
3. Golden-master 必須以基準 `efce0fd8` 的舊程式和固定 fixture 凍結，不得用新實作反推。
4. 每批集中修改、集中測試、集中推送；避免頻繁 Actions。
5. 驗證 BLOCK/ERROR 不寫入、WARNING 依既有政策允許寫入、TPEX stale carry 不影響上市個股與上市 ETF。
6. CI/QA Gate 通過並觀察完成後，交由使用者審查。

## 6. 明確禁止事項

- 未經使用者明確批准，不合併、不修改 main。
- 不啟用 selfheal。
- 不修改 Cron、Telegram、部署、監控或無關 Workflow。
- 不擴大到 Watchdog 整併、QA Gate 70 契約改造或 append_prices 歷史管線。
- 若實作需要新增政策、改變既有資料行為或擴大範圍，先停下來在 PR 說明並取得批准。

---

**本文件是 Draft PR 討論基線。** 後續以 PR 討論、review threads 和同一分支的集中提交為準；不再為每次小修訂另開一份獨立設計報告。


## 7. 使用者確認的方案 A｜識別完整性寫入政策

使用者於 2026-12-07 明確確認採用方案 A：

- 當日快照重複代號 → BLOCK，列出重複代號及數量。
- 缺少、null 或空白的 sym／name → BLOCK，列出欄位與樣本列。
- 重複檢查只針對 price_asof == trade_date 的當日快照；舊日期資料不因此誤擋。
- 其他既有 completeness issues 不一律升級為 BLOCK；既有分類 BLOCK 與 WARNING 政策維持。
- 不新增價格／成交量非 null 或數值範圍限制。
- BLOCK／ERROR 仍阻止正式 stocks.json 與 history 寫入。

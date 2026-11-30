# MKLAB-STOCK Phase 3B-2A 每日行情增量更新整合報告（2026-11-29）

基準：`d2ad4c70`（3B-1.1）。本階段交付**增量更新工具＋安全測試**，不啟用排程、不接 Actions、不 push（3B-2B 另行批准）。

## 1. 現有架構盤點與整合方式（第 2 節）

既有鏈路（零重複框架，全部復用）：

```
daily-update.yml（既有班表，本階段未改）
  ├─ TW 晚班：fetch_data.py daily → history 快照 → build_kline.py → data/kline/{sym}.json
  ├─ US 班：fetch_us_data.py / fetch_us_kline.py → data/us/kline/{sym}.json
  └─ QA Gate（qa_gate.py --gate）→ ci_commit_push.sh v2.2（白名單 data/＋rss.xml、衝突中止、重試 5 次）
                                        ▲
  【本階段新增】skills/data/append_prices.py ← 掛在 kline 產生器之後（3B-2B 接班表時加一行呼叫）
```

- **push 白名單已涵蓋 `data/prices/`**（ci_commit_push.sh v2.2 白名單＝`data|data/*`）——3B-2B 接班表時 push 層零修改。
- LKG／回退：沿用 git 層（data/prices 已 tracked，checkout 即回退）＋工具層 .tmp 原子寫入（驗證失敗不落盤）。
- Manifest builder/checker、QA Gate、date_utils：全部復用既有模組，未新增依賴。

## 2. TW / US 更新流程（第 3 節規則逐條落實）

`python3 skills/data/append_prices.py --market tw|us [--date YYYY-MM-DD] [--dry-run]`

| 規則 | 實作 |
|------|------|
| 1 只更新受影響年度 | 變更集（pending）按年分組；未受影響年度檔零觸碰（測試 1 驗證 SHA 不變） |
| 2 新交易日只新增缺少的 | prices 缺的 sym/date 才 ADD |
| 3 相同 sym/date 冪等 | 值一致 → SAME 不寫檔（SHA 不變）；重複執行 added=0 |
| 4 歷史修正更新對應列 | kline 為準，逐欄比對，corrections 記錄新舊值（測試 3） |
| 5 跨年度建新檔 | 新年度檔**一次掃全部來源 sym 的該年 rows**（不逐日長出半檔）（測試 4） |
| 6 不重建未受影響年度 | 同 1 |
| 7 null 不補 0 | kline 5 欄列 volume=None 原樣保留 |
| 8 不自行補造 | 來源缺/壞 → 跳過並記錄，絕不覆蓋（測試 5、6） |
| 9 保留 adj_close 等欄位 | 按來源欄數映射（US 7 欄含 adj_close） |
| 10 日期 YYYY-MM-DD | normalize_date fail-loud |

## 3. 安全測試（第 5 節，隔離 mock repo，**15/15 PASS**）

| # | 測試 | 結果 |
|---|------|------|
| 0 | 初次建立（新年度檔一次掃全部 sym） | ✅ |
| 1 | 新增交易日：只動受影響年度（其餘 SHA 不變）＋Manifest entry 同步（records/SHA 更新、status 維持 provisional） | ✅ |
| 2 | 重複執行冪等（added=0、檔 SHA 不變） | ✅ |
| 3 | 歷史修正（kline 為準、corrections 記新舊值） | ✅ |
| 4 | 跨年度更新 | ✅ |
| 5 | 來源無資料（rows 空 → 不覆蓋） | ✅ |
| 6 | 來源異常（壞 JSON → skipped_syms 記錄、資料完好） | ✅ |
| 7 | Schema 失敗（非法值 → 該年檔不寫入、manifest 不更新） | ✅ |
| 8 | SHA 不一致偵測＋**無變更 run 不重寫 manifest**（冪等不靜默改寫）＋manifest 重建自癒 | ✅ |
| 9 | Manifest 寫入中斷（.tmp 殘留 → 正式檔完好） | ✅ |
| 10 | Git commit 失敗（hook 拒絕 → 資料保留工作樹、可重試） | ✅ |
| 11 | 回退後 checksum 一致 | ✅ |

**開發中自抓並修正 3 個真 BUG**：①`last_updated` 誤寫 ISO datetime（schema 要求 date）②`check_manifest` 呼叫漏傳 `base`（fixture 場景誤掃正式 repo）③`date_from` 誤取整列而非日期欄（`v[0][0]`）。

## 4. 真實資料 dry-run（正式資料零修改，冪等實證）

| 市場 | same | added | updated | skipped | 耗時 |
|------|------|-------|---------|---------|------|
| TW | **430,078**（100%） | 0 | 0 | 0 | 10.8s |
| US | **162,034**（100%） | 0 | 0 | 0 | 5.6s |

→ 3B-1 遷移後資料與 kline 來源**完全一致**（獨立第三驗證）；下次 kline 班有新交易日時即為真實增量來源。

## 5. Manifest 與 QA（第 4 節）

- 更新後自動：重算受影響 entry records/symbols/date_from/date_to/SHA-256/size → Manifest 整份**原子寫入**（.tmp→replace）→ 內建 check-manifest 驗證（失敗記錄 check_errors、exit 2）。
- **status 永遠 provisional**：工具不晉升 valid（測試 1b 驗證）；ALLOW DEPLOY（QA Gate 品質判定）與資料有效狀態（provisional→valid 晉升流程）維持分離。
- Schema 驗證在寫入**前**（驗證失敗不落盤）。

## 6. QA Gate 整合（新工具納入防護）

- `append_prices.py` 加入 qa_gate 的 Python syntax/import 檢查清單（實跑兩項 PASS）。
- 契約 `expected_checks_total` 70→**72**（`ci_qa_verdict.py` `_CONTRACT` 兩端同源）。
- QA Gate 實跑：**ALLOW DEPLOY**、FAIL 0。
- **回歸測試同步改善**：verdict 一致性測試的契約數字由硬編碼 69 改為**動態取 `_verdict.EXPECTED_CHECKS_TOTAL`**（單一真相源，契約調整不再使測試過時）——回歸 **228/228 PASS**。

## 7. Git 容量與執行時間

- 每日增量（引用 3B-1.1 真實全市場實測）：gc 後 **37.8 KiB/交易日**、loose ~8.2 MB/日、diff 文字 ~55 MB/日。
- 工具執行時間：TW 全量掃描 10.8s／US 5.6s（VPS 實測）——單日 `--date` 模式更快（僅處理指定日期）。
- 本階段 commit 無資料檔變更（工具＋測試＋文件）。

## 8. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/append_prices.py` | **新增**：正式增量更新工具（348 行，零新依賴） |
| `skills/qa-gate/qa_gate.py` | py_files 檢查清單加入 append_prices.py |
| `scripts/ci_qa_verdict.py` | `_CONTRACT` 70→72 |
| `tests/test_known_errors.py` | verdict 一致性測試改動態契約數字 |
| `docs/PHASE_3B_2A_INCREMENTAL_UPDATE_REPORT.md` | 本報告 |
| untracked | `tmp/p3b2a_tests.py`、`tmp/p3b2a_tests_result.json`、`tmp/append_prices_*_result.json`（測試工具與產物） |

## 9. 尚未解決的風險（3B-2B 前須知）

1. **接班表未發生**：daily-update.yml 需在 build_kline.py／fetch_us_kline.py 之後加一行 `python skills/data/append_prices.py --market tw|us`——屬 3B-2B，未經批准不動。
2. **kline fields 欄數描述不一致**（1,982 檔來源異常）未修——append_prices 按實際欄數映射容錯，但根治需修 kline 產生器。
3. US kline 更新失敗不阻擋主流程（workflow 現況 warning）——若 US kline 未更新而 TW 更新，append_prices 兩市場獨立執行互不影響（設計如此）。
4. 新年度檔建立路徑（跨年）在每日班首次觸發時才會真實執行（mock 已驗證）。
5. provisional→valid 晉升流程仍未實作（資料核准機制屬未來階段）。

## 10. Git 資訊

- 執行前 HEAD：`d2ad4c70`；本階段 commit：**見 git log（Phase 3B-2A）**，未 push。
- 正式資料（data/prices、data/manifest.json）**零修改**（dry-run 驗證）；前端/Actions/舊資料零變更。

**完成後停止——不 push、不啟用排程、不開始 3B-2B，等待使用者驗收。**

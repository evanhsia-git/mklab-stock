# MKLAB-STOCK Phase 3B-1 全市場歷史行情遷移報告（2026-11-29）

基準：`678fd942`（Phase 3B-0 補強）。遷移 commit：**`fc0eaa59`**（本地，未 push）。

## 1. 遷移數量總表

| 市場 | 來源 | 來源檔 | 來源列 | 年度檔 | 輸出列 | 唯一 symbols |
|------|------|--------|--------|--------|--------|--------------|
| TW | data/kline/{sym}.json（2011~2026） | 1,450 | 430,078 | 16（2011~2026） | 430,078 | 1,450（1,088 股票＋362 ETF） |
| US | data/us/kline/{sym}.json | 651 | 162,034 | 2（2025~2026） | 162,034 | 651 |
| **合計** | | **2,101** | **592,112** | **18** | **592,112** | **2,101** |

- 與 stocks.json 對照：TW 1,450 sym 一一對應，**缺漏股票 0**；來源列＝輸出列（**零缺漏、零多餘**）。
- 任務估「TW 約 1,300 檔」：實際正式資料庫為 1,450 檔（stocks.json 與 kline 完全一致），全數遷移。

## 2. 年度檔案明細（records / symbols / size）

- TW：2011~2018 各 1 sym（229~245 列/年）、2019~2024 逐步增至 8 sym、**2025 年 1,273 sym／130,910 列（5.3 MB）**、**2026 年 1,450 sym／290,235 列（11.7 MB）**——kline 大多數檔的歷史自 2025-08 大回補起，早期年度僅少數早期建置檔有資料（1,450 檔全部遷入，無遺漏）。
- US：2025 年 643 sym／14,789 列、2026 年 651 sym／147,245 列（來源即一年 K）。

## 3. 逐筆比對結果（第 4 節要求，TW/US 分開執行）

| 檢查項 | TW | US |
|--------|----|----|
| symbol/date/open/high/low/close/volume 逐欄 exact 比對 | **0 差異** | **0 差異** |
| 來源總筆數 vs 新資料總筆數 | 430,078 = 430,078 | 162,034 = 162,034 |
| 缺漏股票 / 缺漏日期 / 重複日期 | 0 / 0 / 0 | 0 / 0 / 0 |
| 異常日期（fail-loud） | 0 | 0 |
| null 與 0 互換 | 無（None 保持 None：**427,419 列 volume=null**，來源 5 欄列本就無 volume，不補 0） | 無 |
| 股票代碼字串（含前導零/連字號原樣） | ✅ | ✅（BRK-B 原樣） |
| 浮點精度與單位 | 原值原樣（JSON round-trip 保真） | ✅（含 adj_close 7 欄） |
| amount / adj_close | 來源無 amount（不遷不比）；TW 無 adj_close | adj_close 已遷移比對 |
| Schema 驗證（price.schema.json） | 16 檔 0 錯誤 | 2 檔 0 錯誤 |
| 冪等（同輸入重跑 SHA） | 16/16 一致 | 2/2 一致 |

**發現差異即停止**機制未觸發（0 批次中斷）。

## 4. 來源異常記錄（不修改來源）

- **kline `fields` 描述與 rows 欄數不一致**：TW 1,331 檔、US 651 檔的 fields 僅描述 5/6 欄，但 rows 實際 6/7 欄（第 6/7 位為 volume/adj_close）。遷移按實際欄位映射，逐檔記錄於 provenance note；來源檔案未修改（3B-2+ 可考慮修 kline 產生器的 fields）。

## 5. Provenance（第 2 節要求）

- **分市場獨立 JSONL**（單一 writer、序列化）：`data/tmp/p3b1/provenance_tw.jsonl`（1,450 條）、`provenance_us.jsonl`（651 條），合計 **2,101 條**。
- 驗證結果（實跑）：每筆欄位齊全（source_file/source_field/mode/raw_value/normalized/note/reason）、**重複 source_file 0、損壞 0、遺漏 0**；`filename_fallback` 明確標記機制同 3B-0（kline 來源日期皆在資料列，本批全為 normalized_source_field）。
- **追溯實例**：`data/kline/2330.json` → `{mode: normalized_source_field, raw_value: "2025-08-01..2026-11-27", normalized: "2025-08-01~2026-11-27"}`；**2026-11-23（history trade_date=null 案例）**：kline 來源含該日行情（3B-0 history 快照來源的 fallback 紀錄另存於 `data/tmp/p3a/provenance.jsonl`，兩條稽核鏈獨立完整）。

## 6. Manifest 與 QA Gate（第 3 節要求）

- `data/manifest.json`（正式位置，原子寫入）：**18 entries**，全部 `status=provisional`（不得冒充 valid——晉升需 QA Gate 後流程）。
- production 嚴格模式驗證通過：schema／路徑存在／SHA-256／size／**records 自磁碟重算逐項比對**／symbols／date_from/to／未登錄偵測（白名單僅 data/prices）。
- QA Gate（實跑 `qa_gate.py --json`）：**ALLOW DEPLOY**、FAIL 0；「Manifest 資料集統計規則（records fail-closed）」PASS（18 entry 全符）；**必要檢查無一被 slack 吸收**（228 項回歸全數實跑，REAL_EXIT=0）。

## 7. 增量與回退測試（第 5 節，隔離 mock repo，12/12 PASS）

| # | 測試 | 結果 |
|---|------|------|
| 1 | 新增交易日：**只修改受影響年度**（2026 變、其餘年度 SHA 不變） | ✅ |
| 2 | 修正歷史行情（單 sym 單日） | ✅ |
| 3 | 跨年度新增資料 | ✅ |
| 4 | 重複執行冪等（同輸入重跑全檔 SHA 一致） | ✅ |
| 5 | SHA 錯誤偵測 | ✅ |
| 6 | Schema 錯誤偵測（market enum/year/日期） | ✅ |
| 7 | Manifest 路徑錯誤偵測 | ✅ |
| 8 | 遷移中斷：.tmp 半成品被原子寫入隔離，正式檔完好 | ✅ |
| 9 | 回退後 checksum 一致（git checkout 還原）＋重放遷移一致 | ✅ |

真實 repo 回退路徑：`git checkout 678fd942 -- data/prices data/manifest.json`（prices/manifest 皆 tracked，遷移前 3A 4 檔 checksum：tw/2025=`30700e8c…`、tw/2026=`97954ae2…`、us/2025=`b0ab83a5…`、us/2026=`8d4c7cf6…`）。**每日增量只動受影響年度**已由測試 1 證明（全量重建遷移腳本僅用於初次遷移/災難恢復）。

## 8. 容量與 Git 實測

| 指標 | 遷移前 | 遷移後 |
|------|--------|--------|
| data/prices 工作目錄 | 225,879 B（0.22 MB，3A 4 檔） | **36,485,876 B（34.8 MB，18 檔）** |
| Git blob（data/prices，cat-file 實測） | 4 blobs 0.22 MB | **18 blobs 34.8 MB** |
| 遷移 commit diff 文字 | — | 37.4 MB（首次全量） |
| repo pack（size-pack） | 125,902 KiB | 125,902 KiB（新 blob 尚為 loose；gc 後 delta 壓縮，3B-0 實測每日 append 增量 pack ~22.6 KB/交易日） |
| 10/20 年外推（3B-0，標明非實測） | — | workdir 245/489 MB、pack 55/110 MB |

## 9. 修改檔案清單（commit `fc0eaa59`，21 檔）

- `data/prices/tw/{2011..2026}.json`（16 檔，其中 2025/2026 為 3A 試遷移檔之全量覆蓋）
- `data/prices/us/{2025,2026}.json`（2 檔，同上）
- `data/manifest.json`（空骨架 → 18 entries provisional）
- `data/tmp/p3b1/provenance_tw.jsonl`、`provenance_us.jsonl`（稽核紀錄）
- untracked 工具（3B-2 復用）：`tmp/p3b1_migrate.py`、`tmp/p3b1_tests.py`＋結果 JSON

## 10. Git 資訊

- 執行前 HEAD：`678fd942d862dad723f46728fdc5cc7f2e0d7797`（3B-0 補強 ✓）
- **遷移 commit：`fc0eaa59`**（本地，未 push；舊資料 history/kline/us-kline 零刪除、前端/Actions 零變更）
- 回歸 228/228 PASS、QA Gate ALLOW DEPLOY

## 11. 尚未解決的風險

1. **TW 2025-08 之前的歷史深度受限於 kline 來源**（大多數檔僅 2025-08 起）——正式資料庫本就無更早全市場日線；未來擴充需新歷史來源（TWSE 逐日 API 回補），屬 3B-2+ 範疇。
2. **kline fields 欄數描述不一致**（1,982 檔）——遷移已容錯，但 kline 產生器應修正（不影響本遷移正確性）。
3. **每日增量流程尚未接入正式班表**：目前每日班更新 kline/history，data/prices 需在 kline 更新後增量同步（append-day 邏輯已驗證，接入 Actions 屬 3B-2，**未經批准不動正式班表**）。
4. QA 預算監控（_BUDGETS）尚未納入 data/prices/*.json（34.8 MB 且將緩慢增長）——建議 3B-2 加入年度檔預算。
5. `indicators/events/metadata` 三資料集統計規則仍未定義（production 出現即 fail-closed，現無檔案）。

**Phase 3B-1 完成——已停止：不 push、不切換前端資料來源、不刪除舊資料，等待使用者驗收。**

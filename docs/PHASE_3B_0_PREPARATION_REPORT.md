# MKLAB-STOCK Phase 3B-0 正式遷移前置修正與驗收報告（2026-11-29）

## 1. 修正前問題（依 Phase 3A 驗收結果盤點）

| # | 問題 | 影響 |
|---|------|------|
| P1 | `build-manifest --root data` 會索引 `data/` 下**全部** .json（Phase 2.1 重寫時 DB_PREFIXES 過濾被移除） | 舊 history/kline/us/stocks.json 全部混入正式 Manifest |
| P2 | checker 的「未登錄偵測」掃描範圍未限定新結構目錄 | 正式 root=data 下會把數千個舊檔誤報為未登錄 |
| P3 | records 語意不明（3A 前＝檔內 sym 數），且無 symbols/date_from/date_to | Manifest 無法表達資料量與覆蓋範圍 |
| P4 | checker 不重算資料統計——records 從未被驗證 | Manifest 數字可與磁碟脫鉤而不被發現 |
| P5 | 日期正規化散落在 tmp 遷移腳本；無 provenance 記錄；衝突/非法日期無 fail-loud 模組 | 全量遷移（3B-1）會把推導日期偽裝成原始來源、衝突被靜默吞掉 |
| P6 | check CLI 無 `--manifest` 參數 | 測試 Manifest 驗證不便（預設只找 `<root>/manifest.json`） |

## 2. 修正後設計

### 2.1 Manifest 目錄白名單（二）
- 新增 `_iter_whitelisted(base, root)`：**正式 root=`data` 時僅索引 DB_PREFIXES 白名單**（`data/master|prices|fundamentals|valuations|etf|indicators|events|metadata/`）；舊 `data/history/`、`data/kline/`、`data/us/`、`data/*.json` 頂層檔案**一律不索引**。白名單是目錄前綴常數，非排除特定檔名。
- 測試 root（如 `data/prices`、隔離 fixture）＝明確指定的目錄範圍，行為不變。
- 未登錄偵測：只在白名單目錄內掃描（正式）或指定 root 內掃描（測試）——不會誤報舊檔。
- builder 一律產生 `status=provisional`；失敗路徑（JSON 解析失敗等）**raise，不静默略過**；`valid` 僅能由 QA Gate 後流程晉升。

### 2.2 records 語意統一（三）
- `_dataset_stats(path)`：`records`=JSON 資料列總數（列級）、`symbols`=不重複代碼數、`date_from`/`date_to`=最早/最晚資料日期；資料集不適用時給 **null，不填造**；JSON 解析失敗 raise。
- `manifest.schema.json`：fileEntry **required 加入 records、symbols**；新增可空 `date_from`/`date_to`；語意寫入 description 與 x-notes。
- `check_manifest` 自磁碟**重算四項統計並逐項比對**，任何不符（含缺漏＝舊語意資料）即報錯——舊語意 Manifest 不得判定為有效。

### 2.3 日期正規化與 provenance（四）
- 新模組 `skills/data/date_utils.py`（純標準庫、唯讀）：
  - `normalize_date()`：支援 `YYYYMMDD` 與 `YYYY-MM-DD`，輸出 `YYYY-MM-DD`；其他格式 raise `InvalidDateError`（fail-loud）。
  - `derive_row_date(檔名, trade_date_raw)`：缺 trade_date → 檔名日期 fallback（僅當檔名格式合法）；一致 → `normalized_source_field`；**衝突 → raise（不得靜默擇一）**。
  - provenance 記錄：`source_field`（trade_date/filename）、`mode`（normalized_source_field/filename_fallback）、`raw_value`（原樣保留）、`normalized`、`note`——推導日期不偽裝成原始來源日期。
- 不修改任何原始舊資料。

### 2.4 checker 與 CLI
- `check-manifest` 新增 `--manifest` 參數（可驗任意路徑的 Manifest）。
- 驗證鏈：schema → 路徑存在 → SHA-256 → size → **records/symbols/date_from/date_to 重算比對** → QA 狀態 → 未登錄偵測。

## 3. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/schema_validator.py` | 白名單 `_iter_whitelisted`、`_dataset_stats`、build/check 重寫、CLI `--manifest` |
| `data/schema/manifest.schema.json` | fileEntry required + records/symbols；新增 date_from/date_to；語意描述 |
| `skills/data/date_utils.py` | **新增**：normalize_date / derive_row_date / InvalidDateError / provenance |
| `tests/test_known_errors.py` | 新增 13 項 3B-0 回歸（見 §4） |
| `data/tmp/p3a/manifest.json` | 3A 試測 Manifest 以新語意重建（records 520/1090/115/1140、symbols=5、日期範圍） |
| `docs/PHASE_3B_0_PREPARATION_REPORT.md` | 本報告（新） |
| `docs/JSON_DATABASE_SCHEMA.md`、`docs/JSON_DATABASE_MIGRATION.md` | 語意與前置清單更新 |
| `tmp/p3b0_capacity_result.json` | 容量補充結果（untracked 工具，不入 commit） |

## 4. 測試案例與實際結果

### 4.1 正式回歸（tests/test_known_errors.py，**215 項全 PASS**，exit 0）

新增 13 項（`3B-0` 前綴），全部實際執行：

| 測試 | 結果 |
|------|------|
| 日期：YYYYMMDD 與 YYYY-MM-DD 正規化 | ✅ |
| 日期：非法格式 fail-loud | ✅ |
| 日期：月日超出範圍 fail-loud | ✅ |
| 日期：trade_date 與檔名一致 → normalized_source_field | ✅ |
| 日期：缺 trade_date → filename_fallback 且記錄推導 | ✅ |
| 日期：trade_date 與檔名衝突 → fail-loud | ✅ |
| Manifest 白名單：舊 history/kline/us 與 stocks.json 不被索引（**真實 data/ 實測：索引 4 檔、混入 0**） | ✅ |
| Manifest records/symbols/date 語意（獨立重算比對真實 4 檔） | ✅ |
| fixture 基線通過 | ✅ |
| records 與磁碟重算不符 → 偵測 | ✅ |
| 新增未登錄 JSON → 偵測 | ✅ |
| 登錄路徑不存在 → 偵測 | ✅ |
| 舊語意（缺 symbols）驗證失敗——不得判定有效 | ✅ |

任務書第二節之 5 項負向測試全覆蓋（history/kline/stocks.json 不入索引＝1 項、未登錄＝1、路徑不存在＝1，另加 records 竄改與舊語意拒絕）。

### 4.2 開發過程中抓到並修正的缺陷
- `_dataset_stats` 初版取 `v[0]`（整列）而非 `v[0][0]`（日期欄）→ date_from/to 全 null——冒煙測試抓到後修正。
- 測試碼巢狀 `break` 只跳內層，entry 關聯錯位（tw 誤配 us 的 1140）→ 改 `next()` 產生器後修正。

## 5. 容量及效能補充（六）——⚠️ 模擬資料（250 交易日，數值合成）

| 項目 | TW 1,300 檔 × 250 日 | US 650 檔 × 250 日 |
|------|------|------|
| 年度 JSON | 16.31 MB | 8.16 MB |
| records / symbols | 325,000 / 1,300 ✅ | 162,500 / 650 ✅ |
| 日期範圍（語意驗證） | 2026-01-01 ~ 2026-12-16 ✅ | 同左 ✅ |
| **寫入**（5 次均/中位） | 2,440.7 / 2,255.2 ms | 1,254.8 / 1,167.1 ms |
| 解析（均/中位） | 653.8 / 644.2 ms | 357.1 / 313.7 ms |
| 記憶體 peak | 109.3 MB | 54.7 MB |
| Git blob（實測 cat-file） | 17,099,676 B | 8,551,251 B |

30 天每日全市場 append（獨立 repo＋gc）：commit 均 0.308s（max 0.577s）、每日 diff 文字 ~3.1 MB、**pack 全史 699 KiB**。

### 10/20 年估算——**線性外推（非實測）**
- 工作目錄：~245 MB（10 年）/ ~489 MB（20 年）
- Git pack：每交易日 ~22.6 KB → 每年 ~5.5 MB → ~55 MB（10 年）/ ~110 MB（20 年）
- 不得宣稱為實際 20 年資料測量；對照 GitHub 100 GB 上限充足。

## 6. 真實與模擬測試區分

| 類別 | 內容 |
|------|------|
| **真實資料測試** | Manifest 白名單（root=data 掃真實 data/ 樹）、語意比對（data/prices 4 檔 520/1090/115/1140 列）、215 項回歸全數跑在真實 repo |
| **模擬資料測試** | 250 交易日容量（合成數值、結構同 schema） |
| **線性外推估算** | 10/20 年 workdir/pack（明確標記，非實測） |

## 7. 尚未解決的問題與正式遷移風險（3B-1 前須知）

1. **trade_date 衝突 fail-loud 會中止遷移**：全量遷移時若任何 history 檔出現「檔名日期 ≠ trade_date（正規化後）」，`derive_row_date` 會 raise——這是設計（不得靜默擇一），屆時需人工判讀該檔。現況 322 檔交叉驗證 0 衝突（1 檔 trade_date=null 走 fallback，已記錄）。
2. **etf/fundamentals/valuations 資料集的 records 列級語意未定義**：builder 對無法判定列數的形態給 null（不填造）；遷移該類資料集前需定案。
3. **3A 試測 Manifest 已重建為新語意**（隨本 commit 更新）；正式 `data/manifest.json` 仍為空骨架，未被任何測試寫入。
4. **CI 時點**：白名單測試需要 `data/prices/` 存在（本 commit push 後 CI 才有）——已做 SKIP 防護，push 前本地全數實跑通過。
5. 舊資料（history/kline/us-kline）雙來源並存至全面遷移完成；舊檔處置需使用者屆時明確指示。
6. `tmp/p3a_*.py`、`tmp/p3b0_capacity_result.json` 為 untracked 工具（3B-1 復用），不入 commit。

## 8. Git 資訊

- 基準：`6149a652`（Phase 3A）→ 本階段本地 commit：**見 git log（Phase 3B-0）**，未 push
- 工作樹：僅 untracked tmp 工具；tracked 檔案零意外修改；前端/Actions/舊資料零變更

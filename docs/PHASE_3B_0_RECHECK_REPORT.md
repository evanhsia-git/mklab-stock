# MKLAB-STOCK Phase 3B-0 補強驗收報告（2026-11-29）

依據 `docs/PHASE_3B_0_PREPARATION_REPORT.md` 驗收意見，補強三項問題。基準 commit：`dfaaeff1`（Phase 3B-0）。

## 1. 日期 provenance 持久化

### 修正前問題
- `date_utils.derive_row_date` 會產生 provenance dict，但**沒有持久化機制**——遷移工具不落盤，遷移後即遺失；3A 試遷移的 provenance 只散落在 `tmp/p3a_migrate_result.json`（且僅異常檔有記錄，正常檔無）。

### 修正後設計
- 新增 `date_utils.ProvenanceLog`（JSONL、append-only、原子寫入、單行損壞 fail-loud）：
  - 正式價格 JSON **保持精簡**（provenance 不寫入資料檔）。
  - 每條紀錄保存：`recorded_at`、`source_file`（來源檔案）、`source_field`（trade_date / filename / rows[i][0]）、`mode`（normalized_source_field / filename_fallback）、`raw_value`（原始日期值，**null 也保存**）、`normalized`（推導日期 YYYY-MM-DD）、`note`／`reason`（推導方式及原因）。
  - 欄位缺失即 raise（不得遺失）；稽核檔損壞行 raise（不容靜默）。
- 3A 試遷移已**補建完整稽核**（`tmp/p3b0_provenance.py`，唯讀來源、不改舊資料）：
  - `data/tmp/p3a/provenance.jsonl`：TW **322 檔全覆蓋**＋US 5 檔（normalized_source_field）。
  - `provenance_summary.json`：fallback 僅 1 檔、衝突 0、可追溯性檢查 10/10。
  - **20261123.json 案例可追溯**：`ProvenanceLog.query(source_file="data/history/20261123.json")` 命中 `{mode: filename_fallback, raw_value: null, normalized: "2026-11-23", reason: ...}`（實測輸出見 §4）。

## 2. records fail-closed（五資料集統計規則）

### 修正前問題
- `_dataset_stats` 僅實作 prices 形態；fundamentals/valuations/etf 給 partial 統計、未知形態一律 null——**null 掩蓋計算失敗**，且 records=null 的 entry 理論上可標 valid。

### 修正後設計（`STATS_RULES` 規則表，schema_validator.py）

| 資料集 | records | symbols | date_from/to |
|--------|---------|---------|--------------|
| prices | 行情列總數（Σrows） | 不重複代碼數 | rows[0][0]/rows[-1][0] min/max |
| master | 主檔列數 | 不重複 sym（缺漏/重複即 raise） | null |
| fundamentals | 期別列總數 | 代碼數 | null（period 非交易日） |
| valuations | 估值列總數 | 代碼數 | rows[0][0] min/max |
| etf | 持股列總數（Σitems） | ETF 數 | min/max(asof) |
| indicators/events/metadata | **規則未定義：production 出現即 raise** | — | — |

- **production root（data）嚴格分派**：形態不符、資料集未登錄、規則未定義 → raise（不以 null 掩蓋）；測試 root 維持形態推斷（fixture 相容）。
- `check_manifest` fail-closed：`records=null` 且 `status=valid` → 拒絕；資料集無明確統計規則 → 拒絕。
- **QA Gate 新增檢查**「Manifest 資料集統計規則（records fail-closed）」（qa_gate.py，實測 PASS）：有問題 → ERROR（BLOCK）；契約 `expected_checks_total` 69→70（`ci_qa_verdict.py` `_CONTRACT`，兩端同源同步更新）。
- **Schema 相容性零破壞**：manifest.schema.json 未改（records 仍允許 null——語意上「未判定」；不得 valid 是 checker/QA Gate 行為規則，非 schema 變更）；既有 6 份 schema 與 3A 試測 manifest 重驗通過。

## 3. CI 測試 SKIP 改善

### 修正前問題
- 白名單測試依賴正式 `data/prices/` 存在；不存在時整段 SKIP——**SKIP 會隱藏正式資料結構錯誤**。

### 修正後設計
- **(c1) 白名單功能改用獨立 mock fixture**（/tmp mock repo：data/prices/tw/2025.json＋data/history/20261123.json＋data/kline/2330.json＋data/stocks.json）：`build_manifest(root="data", base=mock)` 實測只索引 `data/prices/tw/2025.json`（history/kline/stocks.json 全不入）、check 全綠——白名單邏輯驗證**零依賴正式資料**。
- **(c2) 正式 repo 檢查改 FAIL**：必要資料目錄 `data/prices` 不存在 → `check(..., False, "正式資料結構錯誤")`（原 SKIP 分支已移除）。測試對正式 repo 同時保留真實白名單實測（4 檔、0 混入）。

## 4. 測試案例與實際結果（全部實際執行）

### 4.1 回歸全量：**228 項 PASS、0 FAIL**（原 215＋新增 13）

新增（`3B-0 補強` 前綴）：

| 測試 | 結果 |
|------|------|
| Manifest 白名單（mock fixture）：只索引 data/prices，history/kline/stocks.json 不入 | ✅ |
| Manifest 白名單（mock fixture）：check 全綠 | ✅ |
| records 規則：master＝主檔列數（2/2/dates null） | ✅ |
| records 規則：fundamentals＝期別列總數（2/1/null） | ✅ |
| records 規則：valuations＝估值列總數＋日期範圍 | ✅ |
| records 規則：etf＝持股列總數＋asof 範圍 | ✅ |
| prices 形態不符 → raise（不以 null 掩蓋） | ✅ |
| 未定義規則資料集（indicators）→ raise | ✅ |
| 未登錄資料集 → raise | ✅ |
| records=null 卻 valid → audit 偵測（QA Gate 契約） | ✅ |
| provenance：filename_fallback 紀錄可追溯（20261123 案例） | ✅ |
| provenance：normalized_source_field 紀錄不遺失（欄位齊全） | ✅ |
| provenance：稽核檔損壞行 → fail-loud | ✅ |

### 4.2 QA Gate（實跑 `qa_gate.py --json`）
- 新檢查：`Manifest 資料集統計規則（records fail-closed）｜PASS｜空骨架（無 entry）`
- exit 0、FAIL 0；契約 floor=70−3=67，executed=69（條件式項由 slack 吸收）✓

### 4.3 Provenance 重建（`tmp/p3b0_provenance.py`，exit 0）
```
TW 來源檔: 322（fallback: 1）；US 來源檔: 5；衝突: 0；可追溯性: 10/10
20261123.json → {mode: filename_fallback, raw_value: null, normalized: 2026-11-23} ✅ 可追溯
```

### 4.4 開發中自抓缺陷並修正
- `ProvenanceLog.append` 初版把 `raw_value=None` 誤判為欄位缺失（provenance 重建實跑抓到）——修正：raw_value 允許 null（來源缺值本身就是要保存的事實）。

## 5. Git 與工作樹（第四節要求）

- **完整 commit 鏈（本地，未 push）**：
  - `3226dfcf` Phase 2.1 修補（nobody spawn 直譯器）
  - `6149a652` Phase 3A（試遷移 10 檔）
  - `dfaaeff1` Phase 3B-0（白名單＋records 語意＋date_utils＋215 測試）
  - 本補強 commit：**見 git log（Phase 3B-0 補強）**
- **untracked 檔案清單**（區分如下）：

| 檔案 | 性質 |
|------|------|
| `tmp/p3a_migrate.py` / `p3a_verify.py` / `p3a_anomaly.py` / `p3a_capacity.py`（＋各自 `_result.json`） | **必要遷移工具**（3B-1 全量遷移直接擴充復用） |
| `tmp/p3b0_provenance.py` | **必要遷移工具**（provenance 稽核重建，3B-1 復用） |
| `tmp/p3b0_capacity_result.json` | 臨時測試產物（容量數據，已彙入文件） |
| `data/tmp/p3a/provenance.jsonl`、`provenance_summary.json` | **隨本 commit 入庫**（試遷移稽核紀錄，可追溯交付物） |

- **tracked 工作樹**：commit 後乾淨（僅剩上表 untracked 工具）；正式 `data/manifest.json`、前端、Actions、舊資料（history/kline/us-kline）**零變更、零刪除**。

## 6. 尚未解決／3B-1 前須知

1. `indicators/events/metadata` 三資料集尚未定義統計規則（production 出現檔案即 fail-closed）——各資料集遷移前須先補 STATS_RULES＋schema。
2. `ProvenanceLog` 為單一 writer 設計（append-only JSONL）；3B-1 多來源併發遷移時須序列化寫入或分檔。
3. QA Gate 檢查目前對空骨架 manifest 判 PASS——3B-1 產生正式 entries 後即對每個 entry 強制執行。

## 7. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/schema_validator.py` | STATS_RULES 五資料集規則、production 嚴格分派、check fail-closed、build/check base 參數、audit_manifest_stats_rules |
| `skills/data/date_utils.py` | ProvenanceLog（JSONL 稽核持久化＋查詢＋fail-loud） |
| `skills/qa-gate/qa_gate.py` | 新檢查「Manifest 資料集統計規則」 |
| `scripts/ci_qa_verdict.py` | `_CONTRACT.expected_checks_total` 69→70 |
| `tests/test_known_errors.py` | mock fixture 白名單、正式 repo FAIL 檢查、13 項新回歸 |
| `data/tmp/p3a/provenance.jsonl`、`provenance_summary.json` | 3A 試遷移日期 provenance 稽核（新） |
| `docs/JSON_DATABASE_SCHEMA.md`、`docs/PHASE_3B_0_RECHECK_REPORT.md` | 文件（§8 新增／本報告） |

**完成後停止——不 push、不開始 Phase 3B-1，等待使用者驗收與批准。**

# MKLAB-STOCK JSON-ONLY SCHEMA (Phase 2, 2026-11-29)

## 1. manifest.schema.json
- **用途**：驗證 Manifest 結構（manifest_version、schema_version、updated_at、markets、fileEntry 結構）
- **關鍵欄位**：path (data/.json)、records (筆數)、size_bytes、sha256、status (valid/partial/provisional)、year、coverage (start/end/note)

## 2. price.schema.json
- **用途**：驗證年度行情 JSON（市場+年度）
- **關鍵欄位**：schema_version (const 1.0.0)、market (TW/US)、year (int)、updated_at (ISO8601)、currency (TWD/USD)、price_basis (raw/adjusted)、columns (固定順序)、stocks (array of arrays)
- **重點**：columns 必須是固定順序，新增欄位只能 append

## 3. master.schema.json
- **用途**：驗證股票/ETF 基本資料主檔
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、stocks (array of objects)
- **每個 stock**：sym (pattern [0-9A-Z][0-9A-Z.]{0,9})、name (string)、market (enum: TWSE/TPEx/NASDAQ/NYSE/AMEX)、security_type (enum)、listing_date (date)、industry/sector (string/null)、currency (TWD/USD)

## 4. fundamental.schema.json
- **用途**：驗證季度/年度財務資料（EPS/ROE/股本等）
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、period_type (quarterly/annual)、fundamentals (object with period, source, eps/roe/roe/roa/capital_stock/revenue/unit/source/cumulative/as_reported)
- **重點**：unit 必須與來源一致，null 表示缺失（不得以 0 偽裝）

## 5. valuation.schema.json
- **用途**：驗證每日估值（PE/PB/殖利率）——非財報，市場日快照
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、year (int)、valuations (object with date, pe_ratio, pb_ratio, dividend_yield array)

## 5. etf.schema.json
- **用途**：驗證 ETF 持股/費率/配息
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、etfs (object with sym, market, asof, n, items, bond_etf_note, fees, distributions)
- **重點**：items 固定順序 [code, name, weight_pct, shares]，fees 為百分比數值，fee_verified 為 true/false/pending

## 4. 容量測試原型
- 執行環境：Python 3 標準庫
- 測試資料集：20 檔台股 + 5 檔美股 × 2 年
- 10 項量測指標：初次產生耗時、每日新增耗時、JSON 大小、Git diff、Git blob、Git pack、JSON 解析、單檔記憶體、單股查詢、跨年度查詢
- 結果已保存至 tmp/capacity_test_results.json
- **Phase 2.1 更新**：見 docs/JSON_DATABASE_CAPACITY_TEST.md §0（1,300+650 檔 × 10 年模擬實測）

## 5. Phase 2.1：Validator 關鍵字支援矩陣（實測）

`skills/data/schema_validator.py`（零依賴子集實作）：

- **已支援**：type / required / properties / additionalProperties / enum / const / pattern / minimum / maximum / minItems / maxItems / minLength / maxLength / items（tuple 式與單一 schema 式）/ $ref（#/$defs/）
- **明確拒絕（fail-loud，拋 SchemaUnsupportedKeywordError）**：oneOf / anyOf / allOf / not / if / then / else / dependencies / dependentRequired / dependentSchemas / prefixItems / contains / propertyNames / unevaluatedItems / unevaluatedProperties / multipleOf / uniqueItems
- **靜默略過（不視為錯誤）**：$ 開頭（$schema、$id、$defs 定義節點）與 x- 開頭 vendor extensions
- **實測**：maxLength 超長 → 正確報錯；uniqueItems / oneOf schema → 正確拋錯（不靜默）；合法資料 → 通過
- **結論**：現行 6 份正式 Schema 僅使用已支援關鍵字，全部規則可正確執行；若未來 schema 誤用未支援關鍵字，會在驗證時**立即報錯而非假成功**。

## 6. Phase 2.1：Manifest 產生／驗證實測

- `build-manifest --root <dir> --output <path>`：掃描年度 JSON，自動計算 records／size_bytes／SHA-256／year，原子寫入（.tmp → os.replace）
- `check-manifest --root <dir>`：驗證路徑存在、SHA-256 一致、size 一致、QA 狀態、未登錄檔案
- 實測：20 檔年度 JSON 全數索引；SHA 竄改／未登錄／路徑消失／status=failed 四種異常**全部偵測**；還原後通過；無 .tmp 殘留
- 已知限制：正式結構（data/prices/tw/2025.json）path pattern 為 `^data/.+\.json$`；測試目錄若置於 data/ 之外會觸發 pattern 錯誤（預期行為）

## 7. Phase 3B-0：Manifest 白名單與語意定案（2026-11-29）

- **目錄白名單**：正式 `root=data` 僅索引 DB_PREFIXES（master/prices/fundamentals/valuations/etf/indicators/events/metadata）；舊 `history/`、`kline/`、`us/` 與 data 頂層檔案一律不入索引。未登錄偵測只在白名單範圍掃描。
- **records 語意定案**：records＝JSON 資料**列總數**（非 sym 數）；symbols＝不重複代碼數；date_from/date_to＝資料日期範圍（可空，不填造）。fileEntry required 加入 records、symbols。
- **checker 重算比對**：records/symbols/date_from/date_to 自磁碟重算逐項比對，缺漏（舊語意 Manifest）即報錯，不得判定為有效。
- **日期正規化**：新模組 `skills/data/date_utils.py`——支援 YYYYMMDD/YYYY-MM-DD、非法與衝突 fail-loud（InvalidDateError）、缺 trade_date 僅可檔名 fallback 且必須記 provenance（source_field/mode/raw_value/normalized/note）。
- CLI：`check-manifest --manifest <path> --root <dir>`。

## 8. Phase 3B-0 補強：五資料集統計規則（records fail-closed）與 provenance 持久化（2026-11-29）

### 8.1 records 統計規則表（STATS_RULES，schema_validator.py）

| 資料集 | 資料形態（對應 schema） | records | symbols | date_from/to |
|--------|------------------------|---------|---------|--------------|
| prices | stocks: dict sym → rows | 行情列總數（Σrows） | 不重複代碼數 | rows[0][0]/rows[-1][0] min/max |
| master | stocks: array of objects | 主檔列數（len） | 不重複 sym 數（缺漏/重複即 raise） | null |
| fundamentals | fundamentals: dict sym → 期別物件列 | 期別列總數（Σrows） | 代碼數 | null（period 非交易日） |
| valuations | valuations: dict sym → [date,pe,pb,dy] | 估值列總數 | 代碼數 | rows[0][0] min/max |
| etf | etfs: dict sym → record（items 持股列） | 持股列總數（Σitems） | ETF 數 | min/max(asof) |
| indicators/events/metadata | 尚未定義規則 | **production 出現檔案即 raise** | — | — |

- production root（data）：嚴格按路徑前綴分派規則；形態不符、資料集未登錄、規則未定義 → **raise（不以 null 掩蓋）**。
- check_manifest fail-closed：`records=null` 且 `status=valid` → 拒絕；資料集無明確統計規則 → 拒絕。
- QA Gate 新增檢查「Manifest 資料集統計規則（records fail-closed）」（契約 expected_checks_total 69→70，兩端同源於 ci_qa_verdict.py `_CONTRACT`）。
- 測試 root（fixture）維持形態推斷（無法判定 → null 不填造），不受 production 嚴格分派影響。

### 8.2 日期 provenance 持久化（date_utils.ProvenanceLog）

- 正式價格 JSON **保持精簡**（provenance 不寫入資料檔）；推導紀錄落**獨立稽核檔**（JSONL、append-only、單行損壞 fail-loud）。
- 每條紀錄保存：`recorded_at`、`source_file`（來源檔案）、`source_field`（trade_date/filename/rows[i][0]）、`mode`（normalized_source_field/filename_fallback）、`raw_value`（原始值，null 也保存）、`normalized`（YYYY-MM-DD）、`note`/`reason`（推導方式及原因）。
- 3A 試遷移已補建：`data/tmp/p3a/provenance.jsonl`（TW 322 檔全覆蓋＋US 5 檔）＋ `provenance_summary.json`；fallback 僅 1 檔（20261123.json → 2026-11-23，raw_value=null），`query(source_file=...)` 可直接追溯。
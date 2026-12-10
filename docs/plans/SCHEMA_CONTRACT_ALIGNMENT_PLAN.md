# Schema 契約一致性與驗證機制治理計畫

> 基準：main `26be86afc`（PR #102 merge）｜調查方式：唯讀重現＋實碼追蹤（所有結論附程式碼位置）｜
> 本計畫為 PR #102 驗收時發現的「master.schema 1,463 項錯誤」之完整調查與改善設計——**本 PR 僅登錄計畫，不含程式或資料修改**。

## 1. 問題背景

- 2026-11-30 Phase 3B 資料遷移上線（commit `14c8885ab`）新增 5 份 Schema（manifest／master／etf／fundamental／valuation），其中 `master.schema.json` 設計為「股票/ETF 基本資料主檔」契約。
- `scripts/mklab_db_quality.py` 的 `check_schemas()`（L729-761）自 2026-12-06 起將 Schema 漂移標記 **UNVERIFIED（只記錄、不誤報）**，註明「待 repo 端 schema 對齊後轉正式」——本計畫即該待辦的執行設計。
- PR #102 驗收時實測 stocks.json ↔ master.schema = **1,463 項錯誤**，數字與「根節點 2 項＋每筆缺 market」吻合但未正式證實——本文第 2 節完成證實。

## 2. 1,463 項錯誤的實際來源與分類（可重現證據）

### 2.1 產生命令與函式

```
scripts/mklab_db_quality.py → check_schemas()（L742-744 配對 stocks.json ↔ master.schema.json）
  → sv.validate(doc, sv.load_schema("master.schema.json"))（L751）
```

PR #102 驗收時的再現方式（調查者手動）：`sv.validate(json.load(data/stocks.json), json.load(data/schema/master.schema.json))`——與 `check_schemas` 同一函式、同一 Schema。

### 2.2 完整錯誤分類（JSON Path 正規化，無遺漏）

| 錯誤數 | JSON Path | 訊息 | 實況 |
|---|---|---|---|
| 1 | `$` | missing required field schema_version | stocks.json 頂層實為 `{meta, stocks}`，無此鍵 |
| 1 | `$` | missing required field updated_at | 同上（時間戳在 `meta.asof`） |
| 1,461 | `$.stocks[*]` | missing required field market | 每筆 record 無 `market` 鍵（歷史從未有） |
| **1,463** | | | **1＋1＋1,461 恰好，無其他被掩蓋錯誤** ✓ |

- master.schema 規定：頂層 required=`[schema_version, updated_at, stocks]`；item required=`[sym, name, market]`（market enum=TWSE/TPEx/NASDAQ/NYSE/AMEX）。
- **證實**：錯誤全數來自「Schema 描述的格式 ≠ stocks.json 實際格式」，無型別錯誤、無其他缺欄。

### 2.3 根因定性

`master.schema.json` 是 11-30 Phase 3B 的**設計理想契約**，從未匹配 stocks.json 實際格式（git 抽樣 `cc1fbe85a`→`90ee3f65b` 四個歷史版本：頂層一律 `{meta, stocks}`、項內一律無 `market`）——**誕生即漂移**，非後續改版造成。前端與 QA Gate 均從未要求這些欄位（見第 4、6 節）。

## 3. 相關程式與資料集的關係（契約全景）

| 資料集 | 執行中契約（實際把關） | Schema 檔對應 | 現況 |
|---|---|---|---|
| **stocks.json** | qa_gate.py L1000-1016 自訂 7 欄存在性檢查（`{sym,name,price,open,high,low,volume}`）——**通過** | master.schema.json → **1,463 漂移** | **兩套契約並存且不一致**：qa_gate 名為「stocks.json Schema」但實為手寫欄位清單，與 master.schema 檔互不引用 |
| **etf-meta.json** | （qa_gate 無專屬 schema 檢查） | etf.schema.json → **3 漂移**：`$`×2 同上＋`$.etfs: type should be object, actual list`（schema 預期 object、實際 list） | 同型錯位 |
| **tw-etf-fees.json** | 無任何 Schema 把關 | 被配對到 tw-etf-b.schema.json → 1 漂移：`oneOf 應恰好命中 1 個分支，實際 0` | **check_schemas L742-744 配對錯誤**：tw-etf-b.schema 是 B 尾產出檔（tw-etf-b.json/tw-etf-data-status.json）的契約，套到 fees 檔註定失敗 |
| **tw-etf-b.json / tw-etf-data-status.json** | build_tw_etf_b.py `safe_publish()` 八步（load_strict＋validate_doc＋原子寫＋寫後重驗）——daily-update L321 | tw-etf-b.schema.json ✓ **通過** | **全 repo 唯一被 Schema 真正把關的資料集**，驗證失敗會中止發布 |
| prices / kline | ETL 端 price.schema（大檔 >15MB 由 check_schemas 跳過，L760 邊界模式） | price.schema.json | 運作中 |
| manifest.json | append_prices.py `check_manifest`（D2 版） | manifest.schema.json | provisional 狀態 |
| us-edgar / us-stocks | 無 Schema | 無專屬 schema | 缺口（低優先） |

**schema_validator 的全部調用者**（grep 實證）：`build_tw_etf_b.py`（L388/394，真把關）、`mklab_db_quality.py`（L751，巡檢記錄）、`append_prices.py`（manifest）。**GitHub Actions 中**：僅 daily-update L321 的 `build_tw_etf_b --safe-write`；qa-gate.yml 對 schema 檔只做 `json.tool` 語法檢查＋`test_tw_etf_b_schema.py` 單元測試。

## 4. 現況風險及網站影響

| 風險項 | 評估 | 證據 |
|---|---|---|
| Schema 失敗阻擋 daily-update／Pages？ | **否** | mklab_db_quality 是 VPS 巡檢（workflows 不引用）；漂移標 UNVERIFIED 不 ERROR；qa-gate.yml 無 master.schema 驗證步驟 |
| 錯誤資料通過 QA Gate 的可能 | **有** | qa_gate 對 stocks.json **只查欄位存在、無型別檢查**——字串型價格、負數成交量等可通過 CI（無實際案例，屬結構性缺口） |
| 真正缺少必要欄位的標的 | **0 檔** | qa_gate 7 欄檢查 1,461 檔全過（1,267,144B 瘦身版實測） |
| 前端讀取與 master.schema 衝突 | **無** | 前端（data-client.js／各頁）對 `market`、頂層 `schema_version`、`updated_at` **零存取**（`.market` 命中實為 `market_cap` 前綴誤中）；前端依賴的 `security_type` 嚴格 `===` 判斷與 master.schema 無關 |
| 未來中斷風險 | **中** | 若日後將 master.schema 接入 CI 阻擋鏈而未先對齊 → 1,463 錯會直接炸掉部署；契約文件（schema 檔）長期失真會誤導新進開發與 AI 協作者 |
| 檢查重複／矛盾 | **有** | stocks.json 同時存在 qa_gate 7 欄（寬）與 master.schema（錯位）兩套「Schema」；tw-etf-fees 被錯配到 B 尾 schema 恆 UNVERIFIED，**掩蓋「fees 實際無任何 Schema 把關」的事實** |

## 5. 建議採用的改善方案：A（修正 Schema 適用對象）＋D（對照表文件化）

### Phase 1（本計畫批准後執行，估 1 個 PR）

1. **master.schema.json 對齊 stocks.json 實際格式**：頂層改為 `{meta, stocks}`（required：`meta`、`stocks`；schema_version／updated_at 移入 meta 或移除 required）；item 移除 `market` required（該欄從未存在且無讀取端），required 保留 `[sym, name]`，其餘 66 欄以實際格式入 properties（optional）。
2. **etf.schema.json**：`$.etfs` type `object` → `array`（匹配實際 list）；頂層 required 同步對齊（etf-meta.json 頂層實為 `{schema_version, doc_type, market, currency, ...}`——保留其實際有的 required）。
3. **mklab_db_quality.py check_schemas 配對修正**：移除 `("tw-etf-fees.json", "tw-etf-b.schema.json")` 錯誤配對（fees 無 Schema → 改標 `SKIPPED: tw-etf-fees.json 尚無 Schema 契約（另案）`，不再產生假 UNVERIFIED）。
4. **Schema 對照表**（D）：本文件第 3 節表格正式化至 `data/manifest.json` meta 或 README 排程表段落，登記每份 schema 的適用資料集與狀態（active／provisional／exempt）。

**修改檔案**：`data/schema/master.schema.json`、`data/schema/etf.schema.json`、`scripts/mklab_db_quality.py`、對照表落點 1 檔＝**4 檔**；零資料遷移、零前端影響、qa-gate.yml 不變；回復＝單 PR revert。

### Phase 2（另案授權，估 1 個 PR）

**為 stocks.json 建立正式型別契約**（方案 B 精簡版）：在 master.schema.json 對齊後，為 7 個 QA 必備欄位補 type（`price/open/high/low/volume: number|null`、`sym/name: string`）＋`security_type: enum[stock,etf]`，**qa_gate 的「stocks.json Schema」檢查改調 schema_validator**（單一入口，消除名實不符）——補上型別把關（第 4 節結構性缺口）。

## 6. 不採用方案及原因

| 方案 | 不採原因 |
|---|---|
| **C. 完全統一驗證入口**（qa_gate 全面改 schema_validator） | qa_gate 各資料集檢查分散且含業務語義（如 halted 計數），全面遷移工程大、回歸風險高、收益僅「單一入口」形式一致性——Phase 2 先統一 stocks.json 一處驗證即可，其餘維持現狀 |
| **放寬 Schema 使錯誤歸零**（移除 required 但不對齊格式／改 `additionalProperties: true` 了事） | 違反本計畫原則——對齊必須以「Schema 描述實際契約」為準，不是把檢查拆掉；盲目放寬會讓 schema 失去文件價值 |
| **補造 market/schema_version 資料** | market 欄無任何讀取端，補造即「為了歸零錯誤而造資料」——直接違反資料誠信紅線 |
| **為 tw-etf-fees 新增專屬 schema** | fees 已有 SSOT（tw-etf-fees.json）＋qa 邏輯（test_etf_fee_rules），無 schema 檔屬可接受現狀；Phase 1 先移除錯配，新增契約列入待辦低優先 |

## 7. 分階段執行計畫

| 階段 | 內容 | PR | 前置 |
|---|---|---|---|
| Phase 1 | master.schema／etf.schema 對齊實際格式＋check_schemas 配對修正＋對照表 | 1 個 PR（4 檔） | 本計畫獲授權 |
| Phase 2 | stocks.json 型別契約＋qa_gate stocks.json 檢查改調 schema_validator | 1 個 PR | Phase 1 合併且觀察一班巡檢 UNVERIFIED 歸零 |
| Phase 3（可選） | tw-etf-fees 專屬 schema／us-edgar 契約 | 另案 | 依需求 |

## 8. 每階段修改檔案與驗收條件

**Phase 1**：
- 檔案：`data/schema/master.schema.json`、`data/schema/etf.schema.json`、`scripts/mklab_db_quality.py`、對照表落點
- 驗收：①`sv.validate(stocks.json, master.schema)` = **0 錯**②`sv.validate(etf-meta.json, etf.schema)` = **0 錯**③check_schemas 輸出三組 **PASS**（fees 為 SKIPPED 註記，非 UNVERIFIED）④既有測試全過（test_known_errors／test_mklab_db_quality／test_phase_a2_contracts）⑤qa_gate --gate passed⑥audit --mode full 正常⑦tw-etf-b safe_publish 仍 pass（唯一把關點不退化）

**Phase 2**：
- 檔案：`data/schema/master.schema.json`（型別補強）、`skills/qa-gate/qa_gate.py`（stocks.json 檢查改調 validator）
- 驗收：①型別錯誤注入測試（fixture 字串價格）被抓②1,461 筆正式資料 0 錯③既有測試＋qa-gate 全過

## 9. 回復策略

- Phase 1／2 均為單 PR、單 commit 粒度——`git revert` 即完整回復；Schema 檔與 qa_gate 改動不含資料遷移，回復後無殘留狀態。
- check_schemas 配對修正獨立於 Schema 檔內容——若 Schema 對齊有疑義，可僅 revert schema 檔而保留配對修正（兩者解耦 commit）。
- tw-etf-b safe_publish 不受任何 Phase 觸碰——唯一把關點零風險。

## 10. 待辦事項及優先級

| # | 事項 | 優先 |
|---|---|---|
| 1 | Phase 1：三組假漂移歸零＋配對修正（本計畫核心） | **P1**（契約失真每多一天，誤導成本累積） |
| 2 | Phase 2：stocks.json 型別把關＋qa_gate 單一入口（stocks.json 部分） | **P2**（結構性缺口，非急迫） |
| 3 | tw-etf-fees 專屬 schema 評估 | P3 |
| 4 | us-edgar／us-stocks 契約評估 | P3 |
| 5 | 大檔（prices/kline）Schema 驗證邊界模式文件化 | P3 |

## 執行原則

- 本 PR **僅為調查與改善計畫**：不修改正式程式、不修改 stocks.json 或任何正式資料、不改變現行 QA Gate；後續正式實作需另行授權。
- 對齊方向以「Schema 描述實際契約」為準——不為歸零錯誤而放寬 Schema、不補造資料。

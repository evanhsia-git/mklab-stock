# MKLAB-STOCK Phase 3B-2A 六項缺陷修復報告（2026-11-30）

依據 `docs/PHASE_3B_2A_FINAL_REVIEW_REPORT.md`（commit `87853041`）修復 D1～D6。本階段只修缺陷：不接排程、不進 3B-2B、不 push、正式資料零修改。

## 1. 完整 commit SHA

- 基準：`87853041`（最終複核報告，HEAD 確認含該報告）
- 修復 commit：**見 git log（Phase 3B-2A 缺陷修復）**，未 push

## 2. 實際修改檔案及理由

| 檔案 | 修改 | 理由 |
|------|------|------|
| `skills/data/append_prices.py` | 全面重寫（232→318 行）：結果分級 D5、Manifest 自癒 D1、新 entry 插入 D6、corrections 稽核 D3、來源健全性 D4 | 六項缺陷的主體修復 |
| `skills/data/date_utils.py` | `ProvenanceLog` 新增 `append_record(record, required)` | D3：沿用既有 JSONL 檔案管理（不另建框架），供歷史修正稽核使用 |
| `skills/qa-gate/qa_gate.py` | 「Manifest 資料集統計規則」檢查擴充：呼叫既有 `check_manifest` 重算磁碟比對 | D2：重用既有實作，QA Gate 獲得 SHA/size/records/dates/未登錄偵測能力 |
| `tmp/p3b2a_review_tests.py` | 4 個缺陷實證斷言反轉為修復後行為（c2/e/g/i2）＋fixture 補標的清單檔 | 複核測試隨修復升級 |

## 3. D1～D6 修復方式

### D5（高）：部分失敗不得宣告整體成功
- 新增 `R["outcome"]` 三級：**complete**（exit 0）／**partial**（exit 2）／**failed**（exit 3）。
- `skipped_syms>0` → 至少 partial；`schema_failures`/`check_errors` 非空、**空來源**、**全部 sym 失敗**、覆蓋率 < CRITICAL → failed；`ok = (outcome == "complete")`。
- exit code 反映分級（2/3 皆非零 → **Actions step 必紅不吞掉**）；輸出標籤區分 `APPEND_COMPLETE_OK / APPEND_PARTIAL_SUCCESS / APPEND_FAILED`。

### D6（高）：跨年度 Manifest entry 缺失
- Manifest 更新段改為「**entry 不存在 → 插入**」：新年度檔寫入後以 `setdefault` 插入 `markets.prices.{market}.{YYYY}.json` entry（全套欄位：path/size/sha/records/symbols/dates/**status=provisional**/last_updated/year）。
- 同名保護防重複；既有 entry 仍走更新路徑；不刪除任何 entry。實測 12/31→01/01 情境（測試 4、5、i2）。

### D3（中高）：corrections 持久化
- 每筆修正寫入 `data/tmp/prices_audit/corrections_{market}.jsonl`（**append-only**，沿用 `ProvenanceLog`＋新增 `append_record` 通用方法）。
- 欄位：`recorded_at`、`market`、`sym`、`date`、`cols`、`old`、`new`、`source_file`（kline 來源檔）、`mode=history_correction`——required 缺欄 raise、不可序列化 raise、半行殘留 load 時 fail-loud。
- result JSON 降級為輔助輸出，**不再是唯一稽核紀錄**。

### D1（中）：Manifest 不一致自癒
- 每次 run 在讀入年度檔後、掃來源前，對**目標市場全部 manifest entry** 做磁碟比對（records/symbols/date_from/date_to/SHA/size）→ 不一致者記入 `manifest_selfheal`；**磁碟有檔而 manifest 無 entry** → 併入 D6 插入。
- 即使無新增/修正資料，不一致也會重寫 manifest 修復；`entry 指向不存在的檔案` → 不刪除、由 check_manifest 報 `does not exist` fail-closed。分市場隔離（run(tw) 只修 tw）。

### D2（中）：QA Gate 實際驗證 Manifest
- qa_gate 的 manifest 檢查擴充：**重用既有 `check_manifest`**（SHA256/size/records/symbols/日期範圍/未登錄檔案），不一致即 `ERROR`（BLOCK）。
- provisional **不豁免**資料完整性檢查；provisional/valid 分離設計不變（status 恆 provisional）。

### D4（中）：來源數量健全性
- `expected_syms()`：TW＝stocks.json 全部 sym；US＝us-stocks.json ∪ us-etfs.json（**set 聯集去重**，分類不重複計數）。
- 覆蓋率＝成功載入 sym 數/預期池數，門檻集中於模組常數：`COVERAGE_MIN=0.95`（低於→partial）、`COVERAGE_CRITICAL=0.50`（低於→**failed，直接 return 不寫入**）。
- 清單檔缺失 → 視為異常（partial）；缺失標的只降級，**絕不當正常刪除**；不覆蓋既有資料。

## 4. 每項缺陷修復前後測試結果

| 缺陷 | 修復前（複核測試實證） | 修復後（複核測試反轉＋專項） |
|------|------------------------|------------------------------|
| D5 | skipped=1 但 ok=True（測試 e FAIL→實證缺陷） | skipped≥1 → ok=False、outcome=partial（測試 e PASS；專項 1/3：exit 2） |
| D6 | 2027.json 無 entry、Unregistered（測試 i2 FAIL→實證） | entry 自動插入、無 Unregistered（測試 i2 PASS；專項 4/5） |
| D3 | run2 覆寫即丟失（測試 g FAIL→實證） | JSONL 累積、欄位齊全（測試 g PASS；專項 6/7） |
| D1 | 錯值 999 持續（測試 c2 FAIL→實證） | 無新變更重跑自癒（測試 c2 PASS；專項 8/8b/15） |
| D2 | QA Gate 無偵測能力（程式碼檢查） | 偵測 SHA/records/幽靈 entry（專項 9/10/11 PASS） |
| D4 | 無健全性檢查（程式碼檢查） | 覆蓋率門檻降級/失敗（專項 12/12b/13 PASS） |

## 5. 全部測試統計

| 測試組 | 項數 | 結果 |
|--------|------|------|
| 複核測試（原 12 項，4 斷言隨修復反轉） | 12 | **12/12 PASS** |
| D1～D6 專項（新） | **19**（15 要求＋2b/7b/8b/12b 延伸） | **19/19 PASS** |
| 3B-2A 安全測試（原 15 項，8b 斷言隨 D1 升級） | 15 | **15/15 PASS** |
| 回歸 tests/test_known_errors.py | 228 | **228/228 PASS** |

## 6. QA Gate 結果

- 實跑 `qa_gate.py --json`：**ALLOW DEPLOY**、FAIL 0。
- D2 擴充生效：「Manifest 資料集統計規則」顯示「**18 個 entry 全符（…SHA/size/records/dates 與磁碟一致、無未登錄）**」。
- 契約 72 維持不變（D2 是擴充既有檢查內容，非新增檢查項）；QA 標準**只升未降**（新增磁碟一致性驗證）。

## 7. 真實 dry-run 結果（正式資料唯讀）

| 市場 | outcome | same | added/updated | skipped | integrity | 耗時 |
|------|---------|------|---------------|---------|-----------|------|
| TW | complete（exit 0） | 430,078 | 0/0 | 0 | expected=1,450、found=1,450、coverage=**1.0** | 10.95s |
| US | complete（exit 0） | 162,034 | 0/0 | 0 | expected=651、found=651、coverage=**1.0** | 5.20s |

## 8. 正式資料 checksum（前後比對）

| 檔案 | 修復前 | 修復後 |
|------|--------|--------|
| `data/prices/tw/2026.json` | `4ed7262eb4c187bb` | `4ed7262eb4c187bb` ✅ |
| `data/prices/us/2026.json` | `a744db54b5bae647` | `a744db54b5bae647` ✅ |
| `data/manifest.json` | `405e4b58960aba34` | `405e4b58960aba34` ✅ |

**完全一致**（dry-run 唯讀＋fixture 隔離）。

## 9. Git 工作目錄狀態

- tracked 工作樹乾淨（修復 commit 後）；untracked 僅既有工具與測試產物（`tmp/p3b2a_*.py`、`tmp/p3b2a_fix_tests_result.json` 等），未清理未覆蓋。
- 未 push；正式排程未啟用；daily-update.yml 未修改；前端零變更。

## 10. 剩餘風險

1. **D4 覆蓋率門檻值（0.95/0.50）為本階段設定**——影子測試 5 個交易日後應依實際分佈複核（若每日 kline 班常態性部分失敗高於 5%，門檻需重新校準而非放寬）。
2. corrections 稽核檔位於 `data/tmp/prices_audit/`（tracked 但 data/tmp 不在 push 白名單疑慮外——白名單含 `data/*` ✓ 可隨 push 共享；影子期應確認其被推上 main）。
3. `corrections` 的 old/new 含完整列值（JSONL 單行較大）——量大時可壓縮為差異欄位（現量極小：僅歷史修正才觸發）。
4. D1 自癒對「entry 指向不存在檔案」不刪除（fail-closed 由 check_manifest 呈現）——該情境需人工處理（正常流程不會產生：D6 保證新檔即插入、無刪除路徑）。
5. qa_gate 對 manifest 的 check_manifest 呼叫每次掃 18 檔 SHA（~1s）——CI 時間增加可忽略。

## 11. 是否具備進入 3B-2B 的條件

**具備**。D5/D6（影子測試准入阻擋項）與 D1～D4 全數修復並驗證：63 項工具測試（12+19+15+8 項延伸全綠）＋回歸 228 項＋QA Gate ALLOW＋dry-run checksum 零漂移。影子測試計畫維持最終複核報告 §8（dry-run 5 交易日 → 寫入 5 交易日 → 批准常態化），待人工批准啟動。

**完成後立即停止——不 push、不接入排程、不啟動影子排程、不切換前端，等待人工驗收。**

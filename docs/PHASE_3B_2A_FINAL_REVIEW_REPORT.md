# MKLAB-STOCK Phase 3B-2A 最終程式碼複核報告（2026-11-30）

## 1. 複核對象與工作目錄

- 複核 commit：**`ff693211`**（Phase 3B-2A，存在於本地 main 歷史 ✓）
- 執行時 HEAD：`e816a442`（ff693211 之上的測試同步 commit）；tracked 工作樹**乾淨**
- 實際檢查檔案：`skills/data/append_prices.py`（232 行全文）、`skills/data/schema_validator.py`（build/check/audit_manifest_stats_rules）、`skills/data/date_utils.py`、`skills/qa-gate/qa_gate.py`（manifest 檢查段）、`scripts/ci_qa_verdict.py`（_CONTRACT）、`.github/workflows/daily-update.yml`（kline 產生器位置）、`tests/test_known_errors.py`（契約一致性測試段）

## 2. 五項 P0 複核結果

### P0-1 年度 JSON 原子寫入 — ✅ 通過（附 2 項 P1 建議）

| 確認項 | 結果 |
|--------|------|
| 臨時檔與正式檔同一檔案系統 | ✅ 同目錄 `path+".tmp"` |
| Schema 驗證時機 | ⚠️ 驗證在**寫入前**（記憶體 doc），非寫入後驗證磁碟檔——序列化不改變值，實際風險低，但「replace 前讀回 .tmp 驗證」未做（P1 建議） |
| replace 中斷不破壞舊檔 | ✅ os.rename 原子（測試 a 實證：.tmp 寫一半中斷，正式檔 SHA 不變） |
| .tmp 殘留識別與處理 | ⚠️ 可識別（`*.json.tmp` 不符 `*.json` glob，**不會誤入 manifest**——實證）但無清掃機制（P1 建議） |
| 錯誤情況不覆蓋有效舊資料 | ✅ schema 失敗 → 該年檔不寫入（3B-2A 測試 7 + 複核測試 a） |

### P0-2 年度 JSON 與 Manifest 一致性 — ❌ 兩缺陷（D1、D2）

| 確認項 | 結果 |
|--------|------|
| JSON 寫入成功、Manifest 寫入失敗的處理 | ❌ **D1（中）**：下次重跑**無新變更時不自癒**——`touched_files` 空則整段 manifest 更新跳過，不一致持續到下筆資料（測試 c2 實證：records=999 錯值在重跑後仍存在） |
| 下次重跑能重算六項統計 | ✅ 有新變更時重算正確（records/symbols/date_from/to/SHA/size 全部自磁碟重算） |
| 不會因暫時不一致錯誤標 valid | ✅ status 恆 provisional（程式碼 L201 註解＋測試 1b） |
| Manifest 原子寫入失敗不損毀 | ✅ 測試 b 實證 |
| QA Gate 能偵測資料與 Manifest 不一致 | ❌ **D2（中）**：qa_gate 的 manifest 檢查（`audit_manifest_stats_rules`）只查「資料集有統計規則＋valid 者 records 非 null」——**不重算 SHA/records**，無法偵測不一致；偵測能力存在於 `check_manifest`（工具層）但 QA Gate 未接入 |
| 跨年度新年度檔的 Manifest entry | ❌ **D6（高）**：新年度檔寫入後，manifest 更新迴圈**只改既有 entry、不插入新 entry** → 新年度檔淪為 `Unregistered`（測試 i2 實證：2027.json 存在、manifest 無 entry、check 報 1 筆 Unregistered）——**每年 1 月第一次 run 必發生** |

### P0-3 歷史修正追蹤 — ❌ 一缺陷（D3）

| 確認項 | 結果 |
|--------|------|
| corrections 持久化 | ❌ **D3（中高）**：corrections 僅存於**當次** `tmp/append_prices_{market}_result.json`（覆寫式、untracked 工具區）——下一次 run 即覆寫丟失（測試 g 實證：run1 有 1 筆修正、run2 後 0 筆且舊紀錄不可考）；程序中斷（寫 result 前後）亦無持久稽核 |
| 記錄欄位 | ⚠️ 有 market（R 層）/sym/date/cols/old/new；**缺時間戳與來源檔案**（加重 D3） |
| 重跑不重複製造虛假修正 | ✅ prices 更新後轉 same，corrections 不重複（3B-2A 測試 2 佐證） |

### P0-4 部分來源失敗保護 — ❌ 兩缺陷（D5、D4）

| 確認項 | 結果 |
|--------|------|
| 單一 sym 失敗辨識 | ✅ skipped_syms 逐檔記錄原因（測試 d） |
| 部分來源誤認完整市場 | ❌ **D4（中）**：無來源數量健全性檢查（不對照 stocks.json 1,450 / 上次 sym 數）——kline 班大面積部分失敗時，工具靜默接受部分來源、無任何警告 |
| 空/壞 JSON/欄位缺失/日期異常 | ✅ 空列跳過、壞 JSON skipped、非法日期 skipped（fail-loud 於單列層） |
| TW / US 隔離 | ✅ `--market` 分離（測試 f 實證） |
| 失敗不刪除既有年度資料 | ✅ 合併邏輯無刪除路徑（測試 d、5、6 佐證） |
| 不得因部分成功宣告整體成功 | ❌ **D5（高）**：`R["ok"]` 不含 `skipped_syms`——**skipped>0 時 ok 仍 True、exit 0**（測試 e 實證）——直接違反本任務書 P0-4 末條 |

### P0-5 Git commit 失敗恢復 — ✅ 通過（D1 引用）

資料保留工作樹、重跑冪等（SHA 集合不變，測試 h 實證）、不自動 push（工具無 push 路徑）、不碰其他工作目錄變更（只寫 data/prices＋manifest 白名單路徑）；「Manifest 重新同步」受 D1 影響（有新變更時可同步）。

## 3. 其他複核（第 3 節）

1. **執行順序**：daily-update TW 晚班 `fetch_data.py daily → sanitize_snapshot → build_kline.py`（L138）→ …；US 班 `fetch_us_kline.py`（L341，失敗不阻擋）。`append_prices.py` **尚未接入**（3B-2B 影子測試定位點＝兩個 kline 產生器之後）。
2. **QA Gate fail-closed 未繞過**：append_prices 不觸碰 verdict/QA 流程；status 恆 provisional；QA Gate 紅燈仍能擋 push（無任何繞路）。
3. **契約 72 兩端一致**：qa_gate 以 `sys.path` 匯入 `ci_qa_verdict.EXPECTED_CHECKS_TOTAL`（同一常數物件，回歸測試有 `is` 斷言固化）——單一真相源 ✅。
4. **verdict 動態契約未降低覆蓋**：14 個一致性檢查數量不變；邊界語意等價（_E 全 PASS→ALLOW、_E−2 高於下限→ALLOW、_E−4 低於下限→拒、_E+2 上限不設）——且 `_E−4=68` 距下限 69 更貼近，邊界測試更精確 ✅。
5. **kline fields 欄數異常**：`kline_to_row` 按 **rows 實際長度**映射（完全不讀 fields）——6 欄列第 6 位→volume、US 7 欄→adj_close，**只容錯、不會錯誤映射** ✅（3B-1 全量 592,112 列逐筆 0 差異佐證）。
6. **dry-run 不寫入**：`dry_run=True` 跳過 atomic_write 與 manifest 更新（L171-172、L183）——測試 j 實證：真實正式資料 dry-run 前後 checksum 完全一致（tw same=430,078、us same=162,034）✅。

## 4. 測試案例與實際執行結果（`tmp/p3b2a_review_tests.py`，隔離 fixture，**12/12 PASS**）

| # | 測試 | 結果 | 實證 |
|---|------|------|------|
| a | 年度 JSON replace 中斷 | ✅ | .tmp 殘留不影響正式檔、不會誤入 manifest |
| b | Manifest replace 中斷 | ✅ | 舊 manifest 完好 |
| c1 | JSON 與 Manifest 不一致偵測 | ✅ | check_manifest 報 records mismatch |
| c2 | 無新變更重跑不自癒 | ✅ | **D1 實證**（999 錯值持續） |
| d | 單一 sym 來源失敗 | ✅ | skipped 辨識＋資料完好 |
| e | 部分 sym 成功部分失敗 | ✅ | **D5 實證**（skipped=1、ok=True） |
| f | TW 成功 US 失敗 | ✅ | 隔離互不影響 |
| g | corrections 寫入中斷 | ✅ | **D3 實證**（run2 覆寫即丟失） |
| h | Git commit 失敗後重新執行 | ✅ | 資料保留、重跑冪等 |
| i1 | 重跑後 SHA 一致 | ✅ | |
| i2 | 跨年度新檔 Manifest entry | ✅ | **D6 實證**（2027.json 無 entry、Unregistered） |
| j | dry-run 前後正式資料 checksum 一致 | ✅ | 真實 data/prices＋manifest 唯讀比對 |

## 5. 缺陷清單（嚴重程度排序）

| # | 缺陷 | P0 歸屬 | 嚴重度 | 實證 |
|---|------|---------|--------|------|
| D5 | 部分來源失敗（skipped>0）時 `ok=True`、exit 0——部分成功被宣告為整體成功 | P0-4 | **高** | 測試 e |
| D6 | 跨年度新年度檔寫入後 Manifest 不新增 entry → Unregistered；每年 1 月首次 run 必發生（資料檔已寫入、manifest 永缺 entry 直到重建） | P0-2 | **高** | 測試 i2 |
| D3 | corrections 不持久化（當次 result 覆寫式、無時間戳/來源欄）——中斷後無法追溯已完成的修正 | P0-3 | **中高** | 測試 g |
| D1 | JSON/Manifest 暫時不一致後，無新變更的重跑不自癒 | P0-2 | 中 | 測試 c2 |
| D2 | QA Gate 不重算 Manifest 與磁碟的一致性（偵測能力只在 check_manifest，未接進 qa_gate） | P0-2 | 中 | 程式碼檢查 |
| D4 | 無來源數量健全性檢查（kline 大面積缺失時靜默） | P0-4 | 中 | 程式碼檢查 |

P1 建議（非缺陷）：①atomic_write 在 replace 前讀回 .tmp 驗證 JSON 完整性 ②run 結束清掃同路徑 .tmp 殘留。

## 6. 是否修改程式碼

**本階段未修改任何程式碼**——依任務書停止條件「若發現 P0 缺陷，先報告，不得自行擴大修改」，6 項缺陷全部僅列報。正式資料完全未修改（dry-run 唯讀實證；fixture 全在 /tmp）。

## 7. QA Gate 與回歸

- 回歸 `tests/test_known_errors.py`：**228/228 PASS**（本地執行）
- QA Gate：本複核未觸發新 push；最近一次（f2d7075d）**success**（ALLOW DEPLOY）——注意 ALLOW DEPLOY 判定的是品質規則/新鮮度/回歸，**不代表 data/prices 資料已被核准為 valid**（兩者分離，provisional 維持）。

## 8. 是否具備進入 Phase 3B-2B 影子測試的條件

**目前不具備**。結論與條件：

- **必修（影子測試前）**：D5（部分失敗不得宣告成功——影子測試的成敗信號本身不可靠）、D6（跨年 entry 缺失——影子測試期間跨年即產生永久 Unregistered）。
- **建議同批最小修復**：D3（corrections 落入持久稽核檔，格式沿用 date_utils.ProvenanceLog 精神）、D1（run 開頭先對 manifest 做一致性比對，不一致即使無新變更也重算 entry）、D2（qa_gate 的 manifest 檢查擴充重算比對或直接呼叫 check_manifest 子集）、D4（來源 sym 數對照 stocks.json，偏離超過門檻即降級 ok）。
- 全部皆為 append_prices.py／qa_gate 內的**局部修復**（無架構變更），單一 commit 可完成；修復後重跑本複核測試（12 項）＋3B-2A 安全測試（15 項）＋回歸（228 項）作為准入。

### Phase 3B-2B 影子測試計畫（待缺陷修復並驗收後執行）

1. **接線**：daily-update.yml 的 TW 晚班 `build_kline.py` 之後、US 班 `fetch_us_kline.py` 之後，各加 `python skills/data/append_prices.py --market tw|us --dry-run`（**只 dry-run，不寫入**）——影子期僅觀察 result JSON：每日 added/updated/same/skipped/corrections 分佈與異常率。
2. **影子期 5 個交易日**：驗收標準——skipped=0、corrections=0（或逐筆人工核可）、dry-run 判定與 kline 實際內容一致；每日由 cron 彙報差異。
3. **寫入切換**：影子期乾淨後，改為真寫入（去 --dry-run）＋manifest 更新，但仍不切前端、不刪舊資料——再觀察 5 個交易日（QA Gate 綠＋check-manifest 每日全綠）。
4. **完成條件**：10 個交易日零異常後，由使用者批准常態化（該批准屬 3B-2C/正式排程啟用，另行授權）。

## 9. Git 資訊

- 複核執行時 HEAD：`e816a442`；複核對象：`ff693211`（皆在本地 main，未 push）
- 本報告 commit：**見 git log（Phase 3B-2A 最終複核）**，未 push
- 正式資料（data/prices、data/manifest.json）：**完全未修改**（測試 j checksum 實證）；前端/Actions/舊資料零變更

**完成後停止——不 push、不開始 3B-2B、不啟用排程，等待人工批准（先修 D5/D6，或指示其他處置）。**

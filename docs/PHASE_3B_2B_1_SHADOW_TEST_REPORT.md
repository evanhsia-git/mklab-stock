# MKLAB-STOCK Phase 3B-2B-1 Dry-run 影子測試報告（2026-11-30）

## 1. 基準 commit 與狀態

- 基準：`d75978d6`（3B-2A 缺陷修復，D1～D6 全部就位——`append_prices.py` 含 COVERAGE 門檻/append_record/manifest_selfheal/new_manifest_entries/outcome 分級，grep 實證 22 處）
- 執行時 HEAD（接線後）：**`cb84ec27`**，本地 main、未 push
- tracked 工作樹乾淨；untracked 工具/產物全保留
- 正式資料 checksum（接線前＝接線後，實證零漂移）：`tw/2026=4ed7262eb4c187bb`、`us/2026=a744db54b5bae647`、`manifest=405e4b58960aba34`

## 2. 影子測試接線（修改檔案：`.github/workflows/daily-update.yml` 唯一）

| 市場 | 位置 | 內容 |
|------|------|------|
| TW | tw-stock job「每日行情與指標＋市場摘要」step 之後（`build_kline.py` 產生 kline 後） | 獨立 step `python skills/data/append_prices.py --market tw --dry-run`，結果 JSON 寫入 `$GITHUB_STEP_SUMMARY` |
| US | us-stock job「美股一年 K 緿（增量）」step 之後（`fetch_us_kline.py` 後） | 獨立 step `--market us --dry-run`，同上 |

設計要點：
- **exit 2（partial）/exit 3（failed）不被吞掉**：step 使用 `continue-on-error: true`——失敗在 Actions UI **顯示為 ✗（可見、可追蹤、Step Summary 記錄完整 JSON）**，但不阻斷正式資料發布。**取捨說明**：影子測試「只觀察不寫入」，若讓 exit 2/3 直接紅掉 job，會阻斷 stocks.json 等正式資料的日常發布（影子測試反成生產風險）；轉 3B-2B-2 正式寫入時將移除 `--dry-run` 與 `continue-on-error`（改為 fail-closed 紅燈）。
- TW/US 結果**分開記錄**（各自 Step Summary 區塊＋各自 result JSON）。
- 不移除 `--dry-run`、不呼叫寫入模式、不改 QA Gate 門檻、不動既有錯誤處理（US kline step 的 `|| echo warning` 原樣保留）。
- 驗證：YAML 解析 OK（兩個影子 step 就位）；回歸 **228/228 PASS**；QA Gate **ALLOW DEPLOY**。

## 3. T+0 本地基準觀察（正式資料唯讀；接線後立即執行）

| 欄位 | TW | US |
|------|----|----|
| 執行日期/市場 | 2026-11-30 / tw | 2026-11-30 / us |
| 預期標的數（integrity.expected） | 1,450 | 651 |
| 實際取得標的數（found） | 1,450 | 651 |
| coverage | **1.0**（verdict: ok） | **1.0**（verdict: ok） |
| added / updated / same | 0 / 0 / 430,078 | 0 / 0 / 162,034 |
| skipped | 0 | 0 |
| corrections | 0 | 0 |
| result status | complete | complete |
| exit code | 0 | 0 |
| 執行時間 | 11.12s | 5.45s |
| 錯誤/異常 | 無 | 無 |

checksum 前後比對：三檔完全一致（見 §1）。

## 4. 五個交易日觀察——需要 push 授權（依任務書第六節報告）

影子測試的逐日紀錄須由 **GitHub Actions 實際執行**產生（runner 環境 + 每日新 kline），接線 commit `cb84ec27` 尚未 push，**Actions 上不會出現影子步驟**。我的 PAT 無 `actions:write`（dispatch 已驗證 403），因此：

**請求授權：push 本地 main（`f2d7075d..cb84ec27`，3 個 commit：3B-1 報告、3B-1.1 報告、影子接線）到 origin/main。**

> ⚠️ 注意：本地 main 尚含未驗收的 3B 系列（`fc0eaa59`~`ff693211` 及複核/修復 commit）——**若批准 push，這些 commit 將一併上線**（含 data/prices 18 檔 34.8MB 與 3B-2A 工具）。三個選項：
> 1. **整線 push**（3B 系列視為已由複核/修復報告驗收，影子測試啟動）
> 2. 僅 push 影子接線（cherry-pick `cb84ec27` 到 origin/main 獨立 commit——3B 系列留本地，影子測試先行；正式寫入前 3B 資料再另行驗收上線）
> 3. 維持不 push，改以**本地 cron 每日複刻**（Hermes cronjob 每日 17:40 跑 `--dry-run` 記錄——可觀察工具行為，但無法驗證 Actions 管線整合）

**建議選項 2**（影子測試隔離、3B 資料上線另行走驗收），待指示執行。

## 5. 五個交易日觀察計畫（push 授權後自動開始）

- 觸發班次：台股晚班（週一~五 09:30 UTC＝台北 17:30）產生 TW 影子紀錄；美股早班（22:30 UTC）產生 US 影子紀錄；**休市日不計入**（TW 依台北交易日、US 依美東交易日分別計數）。
- 彙整方式：`gh run list` → 逐 run `gh run view --json jobs` 取影子 step 結論＋Step Summary JSON → 逐日 13 欄位（執行日期/市場/預期/實際/coverage/added/updated/same/skipped/corrections/status/exit/耗時）。
- corrections 追溯：`data/tmp/prices_audit/corrections_{market}.jsonl`——dry-run 不寫入該檔（零修正為影子期預期）；**任何非 0 的 corrections 逐筆核對**（JSONL 欄位 + kline/history 對照）。
- 驗收條件（任務書第四節）：無未解釋 skipped、coverage ≥ 門檻、無跨年度 Manifest 異常、無錯誤 SHA/records/Unregistered、dry-run 前後 checksum 一致（每 run 由 qa_gate 的 D2 檢查自動把關）。
- 5 個實際交易日（TW/US 各計）後彙整 `docs/PHASE_3B_2B_1_SHADOW_TEST_REPORT.md` 增補逐日表格，達標則提請 3B-2B-2（正式寫入）授權。

## 6. 異常紀錄（本階段）

無。T+0 兩市場 complete、coverage 1.0、checksum 零漂移、QA Gate ALLOW、回歸 228 全綠。

## 7. 結論

- 影子測試**接線已完成並本地驗證**（YAML/回歸/QA Gate/T+0 全綠）。
- **5 個交易日實際觀察待 push 授權**（三選項見 §4，建議選項 2）——授權後即自動開始，無需進一步人工操作，彙整報告將增補至本檔。
- 本階段嚴守：未移除 `--dry-run`、未寫入正式資料、未更新 Manifest、未進 3B-2B-2、未 push。

**完成後停止——等待 push 授權與人工驗收。**

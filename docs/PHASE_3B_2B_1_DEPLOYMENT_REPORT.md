# MKLAB-STOCK Phase 3B-2B-1 影子測試接線部署報告（2026-11-30）

## 1. origin/main 原始 HEAD

- **`f2d7075d`**（CI 修復線最新；fetch 確認）

## 2. Cherry-pick 前後 commit SHA

| 項目 | SHA |
|------|-----|
| 來源 commit（本地 main 影子接線） | `cb84ec27`（parent=d75978d6，僅 daily-update.yml +25 行） |
| 部署分支 | `shadow-3b2b1` |
| cherry-pick 後 commit | **`3be0c30d`**（基於 origin/main `f2d7075d`，**乾淨套用無衝突**） |

- **未 cherry-pick** `d75978d6` 或任何 Phase 3B 資料遷移 commit（授權範圍嚴守）。
- cherry-pick 後 `git diff origin/main HEAD --stat`：**僅 `.github/workflows/daily-update.yml` +25 行**，單檔案。

## 3. 實際修改檔案與 diff 摘要

`​.github/workflows/daily-update.yml`（+25 行）：
- **TW**：tw-stock job「每日行情與指標＋市場摘要」（`build_kline.py` 之後）新增獨立 step「Phase 3B-2B-1 影子測試：append_prices dry-run（TW）」：`python skills/data/append_prices.py --market tw --dry-run`，結果 JSON 寫入 `$GITHUB_STEP_SUMMARY`。
- **US**：us-stock job「美股一年 K 緿（增量）」（`fetch_us_kline.py` 之後）新增同構 step（`--market us --dry-run`）。
- 兩 step 均 `continue-on-error: true`（exit 2/3 在 Actions UI 顯示 ✗＋Step Summary 完整 JSON——可見不吞掉；影子期不阻斷正式發布）。
- 不移除 `--dry-run`；不改 QA Gate；保留 US kline step 既有 `|| echo warning` 錯誤處理。

## 4. 測試與 QA 結果（部署分支 worktree 實跑）

| 項目 | 結果 |
|------|------|
| YAML 解析 | ✅ OK（影子 steps=2，TW/US 各一） |
| cherry-pick 衝突 | 無（乾淨套用） |
| 回歸 tests/test_known_errors.py（origin/main 線版本） | **203/203 PASS** |
| QA Gate | **ALLOW DEPLOY**、FAIL 0 |
| 正式資料 checksum（本地 main 工作樹） | `tw/2026=4ed7262eb4c187bb`、`us/2026=a744db54b5bae647`、`manifest=405e4b58960aba34`——**零變動** |

## 5. Push 分支與 PR

- **已 push**：`shadow-3b2b1`（HEAD=`3be0c30d`）→ origin（push 成功，無 force）。
- **PR**：`gh pr create` 被 PAT 權限擋下（GraphQL 403 createPullRequest）——請從下列比較連結手動開 PR（一鍵）：
  `https://github.com/evanhsia-git/mklab-stock/compare/main...shadow-3b2b1`
- **未合併至 main**（等待人工批准）；未 force push；main 未被直接修改。

## 6. 尚未完成的事項

1. **PR 建立與合併**：需你在 GitHub UI 從比較連結開 PR 並批准合併（我無 PR 寫入權限）。
2. **5 個實際交易日觀察**：合併後每日班（TW 週一~五 09:30 UTC、US 22:30 UTC）自動產生 TW/US dry-run 影子紀錄（Step Summary＋run log）；休市日不計；我將以 `gh run view` 逐日彙整 13 欄位（coverage/added/updated/same/skipped/corrections/status/exit/耗時/錯誤）增補至 `docs/PHASE_3B_2B_1_SHADOW_TEST_REPORT.md`。
3. corrections 追溯：dry-run 不寫 JSONL（預期零修正）；任何非 0 逐筆核對。
4. **3B 系列資料遷移（fc0eaa59~ff693211）仍在本地未驗收**——本部署不含，另行驗收。

## 7. 停止聲明

已完成部署分支 push 並停止：未合併 PR、未移除 dry-run、未移除 continue-on-error、未執行正式寫入、未晉升 valid、未刪除舊資料、未補 volume、未進 3B-2B-2。**等待人工驗收（開 PR→合併→影子觀察啟動）。**

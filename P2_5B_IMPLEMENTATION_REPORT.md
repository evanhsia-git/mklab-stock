# MKLAB-STOCK P2-5B Local DB Quality Checker 正式整合報告（2026-12-06）

## 分支與提交
- **開發分支：`p2-5b-dual-mode`（單一 commit `197f80d4`，基於 main cd3415cf）**——main 本地已還原至 origin 基準（cd3415cf），**未修改 main、未推送**
- 整合 diff：4 檔，+1,277/-2（scripts/mklab_db_quality.py、tests/test_mklab_db_quality.py、README.md、.gitignore）

## 一、修改／新增／刪除檔案
| 檔案 | 動作 | 內容 |
|---|---|---|
| scripts/mklab_db_quality.py | **新增**（唯一正式核心，749→765 行） | P2-4 核心搬入＋REPO 相對化＋CLI（--mode/--profile/--data-dir/--json/--state-file）＋check_generic（Generic Profile）＋run_user（人類可讀）＋user_mode 零狀態寫入 |
| tests/test_mklab_db_quality.py | **新增** | 44 項測試（P2-4 36 項全保留＋四組合/零狀態/Windows 路徑/Generic 隔離 8 項） |
| README.md | **修改** | +工具雙模式節；License 節依使用者決策改為 **No License 聲明**（移除 MIT 承諾） |
| .gitignore | **修改** | +scripts/db_quality_state.json（執行時產物不入 repo） |
| 刪除 | **0** | 既有 data/ 檔案零變動、零刪除 |

## 二、四種組合測試結果（CLI 實跑＋單元測試）
| 組合 | CLI 實跑 | 結果 |
|---|---|---|
| Agent + MKLAB | `--mode agent --profile mklab --data-dir data` | exit 0｜JSON 輸出（profile=mklab, 54 行結果） |
| User + MKLAB | `--mode user --data-dir data` | exit 0｜人類可讀＋限制說明｜**零狀態檔寫入（測試證明）** |
| Agent + Generic | `--mode agent --profile generic --data-dir <dir> --state-file <path>` | exit 0｜自動探索 *.json＋count 核對＋重複 key 偵測 |
| User + Generic | `--mode user --profile generic --data-dir <dir>` | exit 0｜⚠️ 差異項清楚列出＋SKIPPED 明示 |

誤用防護：--profile mklab 對非 MKLAB 目錄→明確 ERROR＋引導改用 --profile generic（exit 2）

## 三、原有 P2-4 能力保留（44/44 測試通過）
JSON 完整性/重複 Key/檔案清單/日期數值 sanity/OHLCV 抽樣/K-line 檢查/重複資料/狀態檔損毀處理（明確回報不視為恢復）/Schema Drift 分類（UNVERIFIED 只記錄）/Regression Detection（Agent Mode）/大檔 64MB 邊界+UNVERIFIED 標示/Exit Code 0-1-2——**SKIPPED/UNVERIFIED 均不計入 PASS**

## 四、正式資料 SHA256 前後比對
stocks.json 34eaa8a9｜etf-meta ad3dd09c｜etf-holdings 14ef0676｜etf-nav f4f74bb6｜etf-fees.csv ac044c63｜tw-etf-fees 1d8cd7ba｜coverage 9c8ac893｜gaps 4fd12fcd——**與整合前完全一致（零變動）**

## 五、Actions / QA Gate 影響檢查
- .github/workflows/**零 diff**；cron 零改動；Telegram 零接觸
- `qa_gate.py --gate`：**QA gate passed**（既有契約全綠）
- pytest tests/（除腳本型 test_etf_holdings_dates.py——模組級 sys.exit 為既有特性，非 pytest 收集對象）：通過

## 六、授權與公開範圍遵循
- **No License**：未新增任何 LICENSE 檔；README License 節依決策改寫（移除 MIT、聲明 All Rights Reserved＋Fork 不構成授權＋金融資料不在程式碼授權範圍＋使用者自行確認資料來源條款）
- **code_only**：僅程式/測試/Schema 引用/文件入 repo——零金融資料新增、零 VPS 私有資料複製、零下載/發布工作流
- VPS 薄啟動器：/root/.hermes/scripts/mklab_db_quality.py 改為 **runpy 轉呼 repo 核心**（核心不存在→exit 2 明示）——單一核心、無版本分歧；四組合經薄啟動器複驗通過

## 七、尚未解決問題
1. 既有未追蹤檔 docs/TAIWAN_OFFICIAL_DATA_SOURCES.md（調查產物，非本階段）——去留待決
2. tests/test_etf_holdings_dates.py 模組級 sys.exit（既有）——建議未來改為 pytest 相容（另案）
3. Windows 實機未測（相容性以 os.path 純度+utf-8 顯式+無 subprocess 實證——測試靜態檢查涵蓋）
4. data/ 既有已追蹤資料的再散布授權——**依指示僅列入報告待決策**（本階段零變動）

## 八、後續建議
1. 審閱分支後推送：`git push -u origin p2-5b-dual-mode`（由你執行或授權）
2. 合併方式：PR 或直接 merge——待你決定
3. 合併後：VPS 薄啟動器即生效（核心存在即轉呼）——掛 02:30 班另行核准
4. README License 節已依 No License 決策落實——若日後改主意需同步更新

**完成標準十二項全數達成；停止於本地分支，等待推送指示** ◕‿◕

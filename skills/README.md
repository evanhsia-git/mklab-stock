# mklab-stock Skills 索引與路由

本專案採用 **Skills First Architecture**。所有功能以 Skill 為核心，每個 Skill 自包含於 `skills/<name>/`。

## 使用順序（每次修改必讀）

1. 讀本文件，依下表判斷需要哪些 Skill
2. 讀對應的 `skill.md`（檢查清單、規則與結構定義都在同一份文件內）
3. 執行同資料夾內的 Python 腳本
4. 完成檢查清單，輸出結果

## 任務對照

| 任務類型 | Skill | 執行腳本 |
|----------|-------|----------|
| 修改後要部署／Push 前驗證 | `qa-gate` | `qa-gate/qa_gate.py` |
| HTML 結構疑慮（空白頁／缺標籤） | `qa-gate` | `qa-gate/check_html_health.py` |
| 調整顏色／字體／版面／Design Token | `design-system` | —（規範） |
| 抓資料／更新 JSON／產生每日摘要 | `data` | `data/fetch_data.py`、`data/build_digest.py` |
| 部署到 GitHub Pages | `deployment` | —（由 `github-pages.yml` 自動建置與部署） |
| 新建功能／重構／編碼風格 | `development` | —（規範） |

## 多重 Skill 場景

- **新增一個頁面**：`development` → `design-system` → `qa-gate`
- **資料更新後部署**：`data` → `qa-gate` → `deployment`
- **UI 調整**：`design-system` → `qa-gate`

## 原則

- 一個 Skill 一份 `skill.md`，說明、檢查清單與規則不另外拆檔
- 優先建立 Skill，不要先建立散落 Script
- 每個 Skill 獨立維護、獨立執行、獨立擴充
- 任何重大修改完成後，必須產生 **Repository Health Report**

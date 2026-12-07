# MKLAB-STOCK — Telegram 自動通知系統（v1.0）

> 2026-11-25 建立。獨立、輕量、安全：由 GitHub Actions 執行，不依賴
> Hermes Agent／VPS／外部伺服器。Fork 即可運作（未設定 Secrets 時通知
> 安全跳過，不影響任何資料更新與部署）。

## 1. 系統架構

```
┌─ GitHub Actions（全部執行環境）──────────────────────────┐
│ daily-update.yml ──┐                                      │
│ qa-gate.yml ───────┼─→ scripts/telegram_notify.py ─→ api.telegram.org
│ telegram-test.yml ─┘      │                                 │
│                           │ TELEGRAM_BOT_TOKEN / CHAT_ID    │
│                           │ （僅存於 GitHub Secrets）        │
└───────────────────────────┼─────────────────────────────────┘
                            └→ 失敗一律 exit 0，不影響主流程
```

- 核心模組 `scripts/telegram_notify.py`：純 Python 標準庫，零第三方套件
- 測試 `tests/test_telegram.py`（合併通知與報告分派測試）：unittest＋mock，**不呼叫真實 API**
- 獨立測試 `.github/workflows/telegram-test.yml`：workflow_dispatch 手動觸發，可選 dry-run／real 與 test／full-test
- 正式通知 `.github/workflows/telegram-notify.yml`：監聽 daily-update、qa-gate、Pages workflow 完成事件，按通知分級與防濫發規則決定是否發送
- 通知內容由 `scripts/telegram_report.py` 組裝，實際傳送統一經過 `scripts/telegram_notify.py`；每日報告、異常告警與人工測試共用同一發送核心
- 訊息預設**純文字**（不送 parse_mode），避免 Markdown/HTML 特殊字元解析失敗
- 已知限制：GitHub Actions 未啟動、平台故障、或 workflow 被強制取消時，
  通知**可能無法送達**；timeout 後重試在極少數情況下可能造成重複通知
  （模組不做去重，不得宣稱完全去重）。

## 2. Telegram Bot 建立（約 3 分鐘）

1. Telegram 搜尋 **@BotFather** → `/newbot`
2. 輸入顯示名稱（如 `MKLAB-STOCK 通知`）→ 輸入 bot username（須以 `bot` 結尾）
3. BotFather 回覆一組 **Token**（格式 `1234567890:AAxxxx...`）——
   **此 Token 即密碼，僅貼到 GitHub Secrets，不要貼到任何程式碼或對話**

## 3. Chat ID 取得

**方法 A（推薦）**：先把要收訊息的對話（私訊或群組）跟你的 bot 開啟，
瀏覽器開：
```
https://api.telegram.org/bot<你的Token>/getUpdates
```
在回應 JSON 中找 `"chat":{"id":8730017948,...}`——該數字即 Chat ID。
（群組的 id 為負值，如 `-1001234567890`，原樣使用。）

**方法 B**：使用 @userinfobot——私訊它即回覆你的個人 Chat ID。

## 4. GitHub Secrets 設定

repo 頁面 → **Settings → Secrets and variables → Actions → New repository secret**

| Name | Value | 必要 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | BotFather 給的完整 Token | ✅ |
| `TELEGRAM_CHAT_ID` | 取得的 Chat ID（純數字或負數） | ✅ |

**Variables（選配開關）**——同頁面 **Variables** 分頁：

| Name | 預設（未設定時） | 說明 |
|---|---|---|
| `TELEGRAM_ENABLED` | 啟用 | 設 `false`/`0` 即全域停用通知 |

⚠️ 安全規則（模組已強制，也請遵守）：
- Token 只存在於 GitHub Secrets，不寫入任何程式碼／HTML／JSON／.env.example
- 含 Token 的 `.env` 不入 Git（`.gitignore`）
- 模組所有例外訊息與日誌會自動遮蔽 token/chat_id，不輸出 API URL
- Token 不進 Artifacts、不進 Pages 部署產物、不送非官方 API

## 5. 手動測試與收件驗收

### 5.1 從 GitHub Actions 開始

1. 開啟 Repository → **Actions**。
2. 選擇 **Telegram Notification Test**（workflow：`.github/workflows/telegram-test.yml`）。
3. 點選 **Run workflow**，選擇以下兩個輸入，再執行。

| 輸入 | 選項 | 用途 | 是否真的發送 |
|---|---|---|---|
| `mode` | `dry-run` | 產生訊息並驗證 dry-run 路徑 | 否 |
| `mode` | `real` | 使用 GitHub Secrets 呼叫 Telegram Bot API | 是 |
| `message` | `test` | 固定簡易測試訊息，只確認 Bot 發件能力 | 依 mode |
| `message` | `full-test` | 共用正式 `build_daily_report()`，產生完整系統健康報告 | 依 mode |

**建議驗收順序：**
- 首次選 `mode=real`、`message=test`，先確認 Bot 能收到簡訊。
- 再選 `mode=dry-run`、`message=full-test`，檢查完整報告產生結果及分段，不會發送。
- 確認內容後，選 `mode=real`、`message=full-test`，將完整報告實際送到 Telegram。

### 5.2 四種主要組合的行為

| mode | message | 行為 |
|---|---|---|
| dry-run | test | 準備固定簡易測試訊息，不呼叫 Telegram API |
| real | test | 真正發送一則固定簡易測試訊息 |
| dry-run | full-test | 執行正式健康報告產生器並 dry-run，不發送 |
| real | full-test | 執行正式健康報告產生器並實際發送 |

### 5.3 Workflow 執行順序

1. 執行 `python -m unittest tests.test_telegram -v`：使用 mock 驗證程式邏輯，不呼叫真實 Telegram API。
2. `test` 使用 workflow 內的固定短訊息；`full-test` 透過 GitHub API 取得本次測試 run metadata，再呼叫 `scripts/telegram_report.py` 的 `build_daily_report()`。
3. 完整報告沿用正式每日報告產生器，包含網站、核心資源、核心 JSON、台美股與 ETF、指數、歷史行情、資料品質、QA、資料庫容量及部署資訊；資料檢查讀取公開 main 資料及 GitHub API。
4. 依 `mode` 執行 dry-run 或 real 發送。訊息分段沿用 `scripts/telegram_notify.py`。
5. real 模式若回傳 `FAILED`，測試 workflow 會失敗；`SKIPPED` 會明確提示 Secrets 或通知設定問題。

### 5.4 結果判讀與收件確認

| 結果 | 代表意義 | 下一步 |
|---|---|---|
| `SENT` | Telegram API 回覆成功，且回傳 `message_id` | 到目標 Telegram 對話確認實際收到訊息 |
| `SKIPPED` | 通知停用、訊息為空，或缺少必要 Secrets | 檢查 `TELEGRAM_ENABLED`、`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` |
| `FAILED` | API、權限、參數或網路重試後仍失敗 | 查看該次 Actions log 的遮蔽後錯誤資訊，依 §7 排除 |

**驗收標準：** Actions 顯示 `SENT` 並取得 message ID，且使用者在指定 Telegram 對話中看到測試訊息。只有 Actions 成功、沒有手機端確認時，應記錄為「API 已接受」，不要直接宣稱收件端已驗收。

### 5.5 兩種測試訊息的差異（避免混淆）

| 類型 | 來源 | 訊息內容 | 目的 |
|---|---|---|---|
| 簡易測試（`test`） | `telegram-test.yml` 內的固定文字 | 專案名稱、SUCCESS、執行環境、Workflow 等短訊息 | 只驗證 Bot 能否實際發件 |
| 完整測試（`full-test`） | 正式的 `scripts/telegram_report.py` → `build_daily_report()` | 與正式每日通知相同的完整健康報告格式 | 驗證完整報告產生、分段與 Telegram 收件 |

`full-test` **不是另外複製的測試模板**，而是直接呼叫正式每日報告產生器，因此格式與正式每日通知保持一致。報告中的執行時間及 Actions 連結會對應本次手動測試 run；網站、資料與 QA 狀態則依產生報告當下可取得的資料顯示。Pages builds API 若因權限不足回覆 403/404，依正式程式規則顯示 N/A，不會因此誤判網站故障。

原本的 `scripts/db_status_message.py` 暫時保留作為既有工具，但不再列為手動 workflow 的訊息選項；資料庫數量與容量等資訊已由完整健康報告涵蓋。此階段不刪除舊產生器，避免不必要的清理風險。

### 5.6 測試安全範圍

- 測試 workflow 僅有 `contents: read` 與 `actions: read`：前者讀取程式，後者只供 `full-test` 取得本次 run 與 QA workflow 狀態；沒有任何寫入權限。
- 不執行每日資料更新、不修改股票或 ETF JSON、不觸發 Pages 部署。
- 單元測試全程使用 mock；只有 `mode=real` 的發送步驟會呼叫 Telegram API。
- 未設定 Secrets 時，發送模組回傳 `SKIPPED`，不會洩漏或要求將 Token 寫入程式碼。
- `--strict` 只用於獨立測試 workflow，讓真實發送的 `FAILED` 能被 Actions 判定為失敗；正式通知仍維持失敗不阻斷主流程。


## 6. 手動測試快速入口
repo 頁面 → **Actions → Telegram Notification Test → Run workflow**。

- `test`：固定簡易訊息，快速確認 Bot 發件能力。
- `full-test`：正式格式完整健康報告；建議先 dry-run 檢查，再 real 收件驗收。
- `dry-run` 不需要 Telegram Secrets；`real` 需要兩項 Telegram Secrets。
- Workflow 會先執行單元測試（mock），再產生訊息及依 mode 決定是否發送。

## 6. 通知事件分類（v1.1 已實作——telegram-notify.yml workflow_run 監聽器）

**架構**：不修改任何既有 workflow。`.github/workflows/telegram-notify.yml`
監聽 daily-update／qa-gate／pages build and deployment 的完成事件，
呼叫 `scripts/telegram_report.py` 組訊息後發送（零侵入、單檔回退）。

| 級別 | 事件 | 通知與否 |
|---|---|---|
| P0 Critical | QA 閘門失敗、資料驗證失敗、Pages 部署失敗、發布遭阻擋 | 每事件即時單發 |
| P1 Warning | 資料源失效、備援啟用、欄位缺漏、更新停滯、容量近檻、QA Warning | 同 workflow 彙整成一則 |
| P2 Info | 每日更新成功、QA 通過、部署成功、每月稽核 | 每日一則彙總報告 |
| P3 Future | LKG 啟動／回退／版本差異 | 僅保留介面，現階段不啟用 |

**防濫發設計**：同一次 workflow 的 Warning 彙整單發；Critical 獨立發；
不做每檔股票通知；通知模組自身失敗不再觸發通知（無循環）。

## 7. 故障排除

| 症狀 | 檢查 |
|---|---|
| SKIPPED（未設定） | Secrets 名稱拼寫（`TELEGRAM_BOT_TOKEN`／`TELEGRAM_CHAT_ID`） |
| HTTP 401 | Token 錯誤或已被 revoke——重新向 BotFather 取得 |
| HTTP 403 | 封鎖了 bot，或 bot 未被加入群組——先傳 `/start` 給 bot |
| HTTP 400 | Chat ID 錯誤（檢查負號）；訊息超長會自動分段，非此原因 |
| HTTP 429 | 限流——模組會等 retry_after 重試；持續出現請降低通知頻率 |
| 持續失敗 | 先用 telegram-test workflow 的 real 模式隔離測試 |

## 8. Token 洩漏處理

1. BotFather → `/revoke` 產生新 Token（舊的立即失效）
2. 更新 GitHub Secrets 的 `TELEGRAM_BOT_TOKEN`
3. 若 Token 曾被 commit：視同已洩漏，除 revoke 外檢視 Git 歷史是否需清理
   （Token revoke 後歷史中的舊值即無效，一般無需改寫歷史）

## 9. Fork 使用方式

Fork 後**不需設定任何 Secrets 也能正常運作**——所有通知步驟會輸出
SKIPPED 並安全跳過。想要通知時，僅需設定上面兩個 Secrets。

## 10. 停用通知

- 全域：Settings → Variables → `TELEGRAM_ENABLED=false`
- 單一 workflow：移除該 workflow 內使用 `telegram_notify.py` 的 step
- 徹底移除：見 §11

## 11. 回退及移除方式

- 模組為**新增檔案**，不影響任何既有檔案：刪除
  `scripts/telegram_notify.py`、`tests/test_telegram.py`、
  `.github/workflows/telegram-test.yml`、`docs/TELEGRAM_NOTIFICATION.md`
  即完全回退（git rm 後 commit）
- 正式整合（v1.1）時，每個通知 step 皆為獨立 step，逐一刪除即可回退，
  資料更新與部署邏輯零改動

## 12. 未來 LKG 通知擴充（P3——現階段不啟用）

模組的 `send()` 為通用介面（輸入純文字即可），LKG 啟用後僅需：
1. `lkg-promote.yml` 成功／失敗 step 呼叫 `telegram_notify.py`
2. 訊息模板加入 LKG tag／manifest SHA／回退原因
3. 不修改 LKG 核心邏輯本身

# daily-update P0／P1／P2 可靠性改善計畫

## 目的與範圍

以既有 daily-update、schedule-guard、retry-or-report、Telegram 通知及 mklab_watchdog 為基礎，補齊「有沒有執行、是否準時、失敗是否值得重試」三層保障。

本計畫不新增資料來源、不改市場資料、不改資料 schema、不新增外部服務或第三方依賴。所有自動化只處理工作流程控制；資料正確性仍由既有 QA Gate、資料規則與 due-gate 把關。

## P0：排程成功但資料工作未執行時明確告警

**承接 PR：#154**

- schedule run 即使 workflow conclusion 為 success，也必須檢查五個資料群組 Job：tw-stock、tw-etf、us-stock、us-etf、global-market。
- 五組皆未成功執行時回報 NO_DATA_EXECUTED；若 Jobs API／證據無法取得，回報 EXECUTION_STATUS_UNKNOWN。
- Telegram 告警應包含 schedule-guard 判斷、Run URL、各資料群組 Job 結果。
- 不因告警自動補抓、不把 skipped 當作資料更新成功；workflow_dispatch 的刻意部分執行不誤報。
- 既有 #154 已包含 Guard Step Summary 與 Telegram 分類；此計畫不重複複製 P0 實作。

**驗收：** schedule 全 skipped、部分成功、API 查詢失敗、手動部分執行四類測試；不觸發資料更新。

## P1：排程準時性稽核與漏班告警（只監控、不重跑）

### 現況與缺口

- daily-update 有五組 cron 與 schedule-guard，Guard 依 Asia/Taipei 時間窗阻擋延遲到錯誤時段的排程。
- mklab_watchdog 已有 --mode schedule-audit，可唯讀稽核「已建立」的 schedule Runs 與 Guard log。
- 現有 schedule-audit 明確不推論預期班次是否漏跑；因此「沒有建立 Run」仍可能無法被辨識。
- schedule-audit 的 partial 雖可能 exit code 0，但 status/ok 才是完整性權威欄位，呼叫端不可只看 exit code。

### 改善內容

1. 以 daily-update.yml 的 cron 白名單建立預期班次表，統一使用 Asia/Taipei 解讀；不得複製另一份可任意漂移的 cron 設定。
2. 依預期班次與寬限時間判定：
   - ON_TIME：Run 在允許窗口內建立，Guard 證據一致。
   - DELAYED：Run 已建立但超出預期觸發寬限，且仍在可接受的延遲觀察範圍。
   - OUT_OF_WINDOW：Run 在 Guard 窗口外建立；需確認 Guard 已阻擋，不能視為資料工作成功。
   - MISSING：超過寬限時間仍找不到對應 schedule Run。
   - MONITORING_FAILURE：GitHub API、Job、log、時區或排程證據不足，無法可靠判定。
3. 只在每個預期班次過了寬限時間後判定 MISSING，避免排程建立延遲造成誤報。
4. 透過既有 Telegram 通知管線發送單一彙總告警，包含預期班次、觀察時間、Run URL／缺少證據及分類。
5. 監控程式只讀 GitHub Actions metadata/log；不修改 workflow 執行狀態、不觸發 workflow_dispatch、不補抓、不推送資料。
6. 監控器自身查詢失敗必須明確回報 MONITORING_FAILURE；不得把查不到資料解讀成 MISSING 或 HEALTHY。

### 驗收

- 五種分類均有固定時間／Run fixture 測試。
- 台北時區、跨日、週末班、休市日與 GitHub 延遲建立 Run 均有邊界測試。
- partial／failed 不得被呈現為完整成功。
- 同一預期班次重複掃描需去重，避免 Telegram 洗版。
- 不觸發任何 daily-update 或市場資料寫入。

## P2：受控重試（只重試可恢復的暫時性錯誤）

### 現況與風險

daily-update.yml 現有 retry-or-report 在任一資料 Job failure 時，會立即重觸發整個 workflow 一次；這沒有區分網路暫時錯誤與 JSON／Schema／金融資料異常、QA 失敗或程式錯誤，也未實作分段退避。

### 改善內容

1. 重試總上限為 3 次執行（初次 + 最多 2 次重試）：
   - 第一次重試前等待 1 分鐘。
   - 第二次重試前等待 3 分鐘。
   - 達上限後停止並回報人工處理。
2. 僅允許明確列入 allowlist 的暫時性錯誤觸發重試，例如連線重置、DNS／連線逾時、HTTP 429、HTTP 5xx、上游短暫不可用。
3. 下列情況一律不重試：JSON parse、Schema／資料契約、金融數值或資料一致性異常、QA Gate 不通過、程式例外／非預期 exit、權限／設定錯誤，以及無法分類的未知錯誤。
4. 分類必須依實際失敗 step／錯誤證據，不可只因 Job conclusion=failure 就推定為暫時性錯誤；證據不足時採不重試。
5. 重試採 due-only，沿用既有 update_state 與 due-gate；已成功的任務不得重跑。重試旗標／attempt 必須可追蹤且防止循環。
6. 保留 tw-stock-daily-only 等單組手動驗證保護；不得因單組手動測試而重跑其他市場。
7. 重試前後均維持既有 QA Gate、白名單 push、衝突中止及原子資料寫入保護；不降低任何品質閘門。
8. Telegram 對最終結果彙總通知；中間重試不重複洗版，並列出分類、attempt、等待時間、失敗 step 與 Run URL。

### 驗收

- 暫時性錯誤可依 1m／3m 退避，最多三次執行。
- JSON／Schema／金融異常／QA／程式錯誤／未知錯誤均驗證為零重試。
- 首次成功不重試；重試後成功不重跑已成功任務。
- 重試旗標錯誤、attempt 超限、手動單組模式、API 查詢失敗均 fail-closed。
- 使用 mock／fixture 測試，不以真實市場資料或正式 workflow_dispatch 做破壞性驗證。

## 實作順序與交付

1. P0：沿用既有 PR #154，完成檢查後獨立審查。
2. P1：先補預期班次模型與單元測試，再接入既有 watchdog／Telegram；單獨 Draft PR。
3. P2：先建立錯誤分類與 attempt 狀態測試，再替換 retry-or-report；單獨 Draft PR。
4. P1、P2 均須在 Draft PR 通過 QA Gate；未經明確批准不合併。
5. 不新增市場資料寫入、不執行正式補抓；若需觀察實際排程，只讀取既有 Actions 記錄。

## 明確不在本階段授權的事項

- 不啟用 Watchdog selfheal。
- 不自動合併 PR、不修改 main。
- 不因 P0 告警或 P1 漏班告警自動補抓。
- 不對資料／QA／程式錯誤做自動重試。
- 不新增付費 API、第三方資料庫、外部 uptime 服務或新的常駐服務。

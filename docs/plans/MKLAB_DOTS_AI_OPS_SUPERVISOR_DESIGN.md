# MKLAB-STOCK Dots AI 維運主管整合設計

- 日期：2026-12-08（Asia/Taipei）
- 性質：唯讀盤點後的設計提案；本 PR 僅新增本文件，不修改執行程式、資料、Actions、Secrets 或正式部署設定
- 目標模式：B 進階自動維運
- 通知：Telegram 即時告警＋每日健康報告＋重大故障追蹤
- 基準：main（開 PR 時以 GitHub 顯示的 base SHA 為準）

## 1. 決策摘要

採用「既有自動化底座＋外部可用性探測＋Dots AI 協調」的分層架構：

1. GitHub Actions：執行既有行情更新、QA、部署及事件通知。
2. `scripts/mklab_watchdog.py`：保留為資料品質／新鮮度診斷及受控修復的核心，不另建第二套 Watchdog。
3. `scripts/mklab_db_quality.py`：沿用唯讀資料庫品質檢查。
4. `scripts/telegram_report.py` / `scripts/telegram_notify.py` / `.github/workflows/telegram-notify.yml`：維持唯一 Telegram 通知出口，擴充重大事件追蹤及每日彙總，不新增重複通知工作流。
5. 外部 uptime 探測：補足 GitHub Actions 排程間隔內的網站可用性監控；探測失敗先由獨立告警通道通知，不依賴網站本身。
6. Dots：作為 AI 維運主管，讀取 GitHub PR、Issues、Actions logs、健康報告及授權資料；分類事件、分析根因、提出修復、執行核准範圍內的低風險動作，並建立 Draft PR。

**Dots 不應成為唯一監控器，也不應持有不受限制的 main 寫入／部署權限。**

## 2. 唯讀盤點（main 現況）

### 2.1 已存在、應重用的元件

| 元件 | 現況與角色 |
|---|---|
| `scripts/mklab_watchdog.py` | 已整合原 staleness check 與 quality sentinel；含資料不變量、來源日期、Git Guard、Actions Guard、修復後驗證及 JSON 模式。自癒預設關閉（`SELFHEAL_ENABLED=False`），需明確人工旗標。 |
| `tests/test_mklab_watchdog.py` | 已涵蓋核心不變量、Git/Actions guard、自癒 guard、恢復驗證及 JSON schema。 |
| `scripts/mklab_db_quality.py` | 唯讀、stdlib-only 資料庫檢查入口；涵蓋必要 JSON、結構、count、重複代碼、prices/kline 等檢查。 |
| `scripts/telegram_report.py` | 已組裝每日健康報告；讀取公開網站核心 JSON、manifest、Actions QA 狀態、Pages 狀態及網站核心資產。 |
| `scripts/telegram_notify.py` | Telegram 發送核心，處理狀態、分段、重試與敏感資訊遮蔽。 |
| `.github/workflows/telegram-notify.yml` | 已監聽 daily-update、qa-gate、Pages 完成事件；另有台北每日 23:30 健康巡檢。 |
| `.github/workflows/daily-update.yml` | 多市場排程、due-gate、失敗狀態記錄、一次性 retry-or-report、資料 QA 與資料發布。 |
| `skills/qa-gate/qa_gate.py` | 正式資料品質門禁；資料更新流程不得繞過。 |

### 2.2 已確認的限制與風險

1. Watchdog 的自癒仍預設停用；其本機執行設計包含 `/root/mklab-stock`、本機 venv、`gh` CLI、Linux flock 等假設，不能直接搬到 Dots 雲端電腦或 GitHub-hosted runner 執行。
2. Watchdog 的既有 selfheal 路徑包含資料管線重跑、QA 及 `ci_commit_push.sh` 推送；即使人工旗標可啟動，也不等同於適合 Dots 自動執行的修復沙盒。不得直接打開全域自癒開關。
3. Telegram 每日報告以 HEAD 檢查網站及核心 CSS/JS 靜態資產，未驗證真實瀏覽器 DOM、JavaScript runtime、主要互動流程。
4. `_expected_tw_trade_date()` 的零依賴估算未包含台灣國定休市日曆；可能把休市日判斷為 stale。美股也應獨立採美東交易日與休市日基準。
5. `telegram-notify.yml` 每日 23:30 巡檢可補足排程事件漏失的部分偵測，但不是 24/7 uptime probe；兩次排程之間的短暫故障可能無法即時發現。
6. 每日報告中的 QA 狀態目前是最近完成 run 的摘要；報告亦明示未下載 QA artifact，因此檢查數與缺漏細節不是每日報告已驗證欄位。
7. `daily-update.yml` 的 `retry-or-report` 含資料稽核輸出自動提交／推送 main 的既有流程。這是既有資料流程，不應與未來 AI 程式碼自動部署混為一談；須在設計中標示其權限與保護邊界。
8. GitHub Pages API 權限不足時，既有報告已將 403/404 分類為 N/A；未來監控不得將「無權讀取」誤判為部署失敗。
9. 台股、美股、ETF、指數的更新頻率不同；資料新鮮度必須按市場、資產類型、交易日、資料源延遲與新上市成熟度分別判定，不可用單一日曆日門檻。
10. Telegram 通知 workflow 自身失敗時，不能只依賴同一 workflow 回報；須設計獨立告警與每日報告遺失偵測。

## 3. 目標架構

```text
External Uptime Probe (1–5 min)
  ├─ Website HTTP / TLS / key assets / browser smoke test
  └─ Probe failure → independent alert
                  |
GitHub Actions events + scheduled health audit
  ├─ daily-update / qa-gate / Pages deployment
  ├─ run/job conclusion, duration, queue, missed schedule
  └─ public JSON / manifest / market freshness
                  |
Existing MKLAB checks
  ├─ mklab_watchdog.py (data invariants / freshness / guarded recovery)
  ├─ mklab_db_quality.py (read-only DB audit)
  └─ qa_gate.py (formal fail-closed release gate)
                  |
Existing Telegram notification pipeline
  ├─ immediate alert (deduplicated incident)
  ├─ daily health report
  └─ incident lifecycle: OPEN → INVESTIGATING → MITIGATED → VERIFIED → CLOSED
                  |
Dots AI Operations Supervisor
  ├─ read-only monitoring and root-cause analysis
  ├─ bounded retry / approved low-risk recovery
  ├─ isolated branch + tests + QA + Draft PR
  └─ human approval for protected actions
```

## 4. 自動維運權限矩陣（B 模式）

| 等級 | 動作 | 自動化政策 |
|---|---|---|
| L0 觀測 | 讀取 Actions、網站、JSON、manifest、QA 結果、PR/Issue | 可自動 |
| L1 可逆重試 | 對明確暫時性網路／runner 錯誤，依 allowlist 重試一次 | 可自動；限次、冷卻、去重 |
| L2 低風險復原 | 重新執行既有、冪等且有 due-gate/QA 保護的資料更新工作 | 僅明確 allowlist；不得 force、不得繞過 QA；記錄前後狀態 |
| L3 程式修復 | 修改程式、測試、建立獨立分支與 Draft PR | 可自動建立 Draft PR；不可自行轉 Ready 或合併 |
| L4 正式發布 | 合併 main、變更 branch protection/Secrets/permissions/workflow 權限、部署程式 | 必須使用者明確批准 |
| L5 高風險資料操作 | 大規模歷史回補、覆寫既有有效值、刪檔、重建資料庫、force push | 禁止 Dots 自動執行 |

### L1/L2 自動恢復必備條件

- 事件分類必須是 allowlist 中的暫時性故障；資料語意錯誤、來源內容改變、QA ERROR 不得自動修。
- 每個事件最多一次自動重試；設冷卻時間及每日上限，避免 Actions 風暴與成本失控。
- 執行前確認沒有同一資料工作正在 queued/in_progress，並確認 repo/ref/commit 與資料日期。
- 重試後重新執行既有 QA Gate；QA 未通過不得推送或部署。
- 驗證網站版本、資料 as_of、manifest、筆數及必要資產；沒有證據即標 UNKNOWN，不得報成功。
- 保存 incident ID、觸發證據、run URL、commit SHA、前後狀態、執行人／Agent、結果。
- 失敗即停止自動修復，轉人工處理；不得無限循環。

## 5. 監控契約

| 層級 | 檢查內容 | 判定原則 |
|---|---|---|
| Website | 首頁、重要頁面、TLS/HTTP、核心 CSS/JS、瀏覽器 smoke test | HTTP 可達不等於前端功能正常 |
| Actions | 預期 workflow 是否啟動、job 結果、排隊時間、耗時、取消、重試結果 | 未啟動與 SKIPPED 不可當 PASS |
| TW stocks | stocks.json as_of、交易日、有效代碼數、來源更新狀態 | 台灣交易日曆；個股停牌/無成交及新上市成熟度例外 |
| TW ETF | ETF metadata/NAV/holdings 各自頻率與 as_of | 不可要求半月持股每日更新 |
| US stocks/ETF | 美東交易日、yfinance/SEC 來源時間、覆蓋率 | 美東時區與美國休市日曆 |
| Global indices | 指數各市場交易日及來源更新時間 | 各指數市場分開判定 |
| Database | JSON parse/schema/count/duplicate/OHLC/manifest/prices-kline consistency | 沿用既有品質規則；UNKNOWN/UNVERIFIED 不當 PASS |
| Deploy | Pages build status、commit SHA、公開站點內容版本 | API 權限不足標 N/A；commit 未對齊不可宣稱部署成功 |
| Notification | 即時告警、每日報告、通知 workflow 自身失敗／漏報 | 事件去重、狀態追蹤、獨立健康檢查 |

## 6. Telegram 告警與重大事件追蹤

沿用現有唯一發送模組及 workflow，不另建第二套 bot 或重複排程。

- P0 Critical：網站 DOWN、資料庫損壞、正式 QA BLOCK、資料倒退、錯誤部署。即時告警。
- P1 High：預期更新未執行、Actions 連續失敗、核心資產失效、資料超出交易日容忍窗口。即時告警。
- P2 Warning：來源單點失效但有有效備援、部分資料 UNVERIFIED、排程延遲但尚在 SLA。彙整告警。
- Daily：台股／美股／ETF／指數資料日期、筆數、覆蓋率、QA、Actions、網站、Pages、未結事件及修復進度。
- Incident 去重鍵建議：`component + failure_class + market + workflow/job + normalized_reason`。
- 同一事件只在 OPEN、嚴重度升級、狀態改變、超過提醒間隔、恢復驗證完成時通知；避免每次重試都轟炸。
- 重大故障需保留 OPEN 至 VERIFIED/CLOSED 的完整生命週期，不以單次重試成功就立即刪除事件歷史。

## 7. 分階段實作（本 PR 不實作）

### Phase 0 — 基線與契約確認
- 以本文件作為設計基線。
- 盤點現有 workflow 事件、Telegram 報告欄位、Watchdog JSON schema、QA artifact 與 Secrets 權限。
- 定義市場交易日曆來源、SLA、告警級別及自動修復 allowlist。
- 對照現有 PR，避免與進行中的台股 stale 根因調查或 Phase 2 Batch 1 QA 設計重複修改。

### Phase 1 — 監控完整性（不啟用自癒）
- 擴充既有每日健康報告，補齊 Actions missed-run、完整 QA artifact 結果、TW/US/ETF freshness 與通知 workflow 自身健康。
- 修正交易日判定，先補測試與假日案例。
- 加入外部 uptime probe；先只告警，不執行修復。
- 補瀏覽器 smoke test（僅測核心讀取/導航，不執行交易或寫入）。

### Phase 2 — 事件與稽核一致化
- 將 incident 去重、狀態轉移、冷卻時間與審計記錄整合進既有 Telegram 報告路徑。
- 優先重用現有 JSON/Actions artifacts；若確需狀態持久化，先評估既有 update_state 或 Actions artifact，避免新增資料庫。
- 定義 UNKNOWN、UNVERIFIED、SKIPPED、CANCELLED 的統一語意。

### Phase 3 — 有界自動恢復（先限測試／低風險）
- 建立明確 allowlist：只包含可重試、冪等、既有 QA 保護的工作。
- 先 shadow/dry-run 觀察至少 3 個交易日，再開啟單次重試。
- 不直接打開 `SELFHEAL_ENABLED`，不將本機 selfheal 函式直接授權給 Dots。
- 修復結果必須通過 QA、遠端 commit、Pages 與公開資料驗證。

### Phase 4 — Dots 程式修復 PR 流程
- Dots 僅在確認程式缺陷後建立獨立分支。
- 變更限制在明確範圍；不得修改 main。
- 自動執行現有測試與 QA；失敗即保留 Draft PR 並附上證據。
- Draft PR 必須包含根因、差異、風險、測試、回滾及人工驗收項目。

### Phase 5 — 受控部署
- 只有使用者明確批准後才能合併及部署。
- 低風險自動部署需另訂可機器驗證的範圍、保護規則、回滾條件及權限隔離；不得以「B 模式」視為已授權任意部署。
- 對既有資料自動推送流程另行審核，不與 AI 程式碼部署共用權限。

## 8. 驗收條件

1. 不新增重複 Watchdog、Telegram bot、資料庫或管理檔。
2. 所有市場 freshness 測試涵蓋週末、國定假日、時區跨日、資料源延遲、停牌、無成交、新上市。
3. 網站 HTTP 可達、核心資產可載入、瀏覽器 smoke test 分層呈現，不混為單一 PASS。
4. Actions 能識別 failure、cancelled、queued/in_progress、預期排程漏跑及 retry 後仍失敗。
5. Telegram 告警去重，重大事件有 OPEN→VERIFIED/CLOSED 狀態與審計線索。
6. 自動恢復僅允許白名單工作，最多一次重試；QA 失敗、證據不足、查詢失敗均 fail-closed。
7. Dots 程式修復只能建立 Draft PR；不得自行合併、改 branch protection、Secrets 或 workflow 權限。
8. 任何自動發布均需明確批准、QA PASS、部署驗證及可回滾。
9. 完成至少 3 個交易日 shadow observation，確認誤報率、漏報率及 Actions 執行量後才擴大自動化。

## 9. 本 PR 明確不包含

- 不修改任何既有 Python、Shell、HTML、JSON 或 Workflow。
- 不啟用 Watchdog selfheal。
- 不觸發行情更新、歷史回補、QA workflow 或 Pages 部署。
- 不新增或修改 GitHub Secrets、Bot Token、Dots 連線及權限。
- 不直接修改 main、不合併、不刪除分支或既有檔案。
- 不宣稱 Dots 已完成連線、排程或 24/7 執行；Dots 產品可用性與帳號授權需另行在產品端確認。

## 10. 待 PR 討論確認

1. 外部 uptime probe 使用哪個服務／部署位置，以及告警是否直接送 Telegram。
2. 台股、美股與 ETF 各資料類型的 freshness SLA 和官方交易日曆來源。
3. L1/L2 allowlist 的首批項目、單次重試冷卻時間與每日上限。
4. Dots 透過 GitHub app/connector 的最小權限；讀取與寫入權限是否分離。
5. 哪些低風險部署可列入未來自動發布白名單；在此之前一律人工批准。

---
本文件是唯讀盤點後的設計提案，不代表上述功能已實作或已啟用。

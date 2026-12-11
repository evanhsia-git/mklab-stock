# 交易日行情完整性閉環改善計畫（Phase 1 盤點＋設計）

> 狀態：Draft 計畫文件（docs-only）。本 PR 不修改任何程式、排程或正式資料；
> 實施須另經核准分階段進行。基準 main：`06987534e`（2026-12-12）。
> 觸發事件：2026-12-11（五）台股收盤資料未及時更新，網站顯示 12-10；
> 已於 12-12 以既有專用入口 `tw-stock-daily-only` 補抓完成（commit `06987534e`）。

---

## 1. 12/11 事件已確認根因（證據鏈）

1. daily-update 排程 run `48775840593`（12-11 19:44 台北）6 個 job 全 success，
   tw-stock 產出 commit `d9d8dbc5e`「台股更新 2026-12-11」，但內容
   `written=0, skipped=true`——**執行成功 ≠ 資料完成**。
2. fetch-log 明載當晚兩次執行（15:47、19:50 台北）：
   `trade_date=2026-12-10, TWSE=1399`（TWSE STOCK_DAY_ALL 當晚仍回 12-10，延遲）；
   `定稿防護：跳過今日 2026-12-11`（設計：今日資料不經備援採信，等隔日定稿）。
3. 同日晚班無任何路徑能取得 12-11：主源延遲＋備援迴圈只補「昨日以前」。
4. 隔日備援機制本身正常（12-10 即於 12-11 11:02 由備援迴圈補入，commit `e1b63029d`），
   但需要「下一次 tw-stock 執行」才觸發；週末班（週六 18:30）僅跑 ROE，
   tw-stock-daily 的下一個自動觸發點為週六 06:30 跨市場自癒班／21:00 補跑班空窗達 ~13 小時。
5. `update_state` 已正確記錄 `tw-stock-daily: stale`（data_as_of 12-10 < 應有交易日 12-11），
   但 workflow 結論仍為 success，使用者無從由 Actions 介面分辨「已完成」與「待隔日」。

已排除：12-07 事故之 UTC 日期 bug 已於 12-08 修復（`b25551e09` #55，
`_taipei_today()` 明確 UTC+8）；QA Gate 未阻擋（全程通過）；Pages 建置正常、
忠實顯示 `stocks.meta.as_of`；PR #107–#113 未觸及 fetch/排程邏輯。

## 2. 現有架構與實際呼叫關係（盤點證據）

| 元件 | 檔案 | 職責（實查） |
|---|---|---|
| 每日抓取主流程 | `skills/data/fetch_data.py` `run_daily()` | TWSE 主源→快照滯後備援（MI_INDEX）→TPEX ETF→寫 stocks/history/prices/kline |
| 定稿防護 | 同上 L584–601 | `_d >= _taipei_today()` 跳過今日（保留，不得放寬） |
| 隔日備援迴圈 | 同上 L591–601 | 快照落後 ≥1 日時逐日向前查 MI_INDEX（最多 3 歷日），首個有資料即採信；遇今日 `break` |
| 同日跳過 | 同上 L~646 | 快照日期＝最新 history 且無缺漏群組時 `LOG.finish(True)`＋return（**written=0 仍 success**；對照 stale gate 走 `sys.exit(2)` 明確失敗） |
| 同日 TPEX 落後補齊 | 同上 L~635 `_tpex_stale` | 同日重跑時若 TPEX 群組 price_asof 落後 trade_date 則不跳過（12-04 事件一般化，僅同日情境） |
| 狀態/到期判定 | `scripts/update_state.py` | `check_due()` 以「最近有效交易日」（週一~五零依賴日曆）判定到期；`record` 時 data_as_of 落後應有日不得記 SUCCESS 改記 stale |
| 排程 | `.github/workflows/daily-update.yml` | 17:30 台股晚班（平日）、06:30 美股班跨市場自癒 `ckd tw-stock-daily`、21:00 每日補跑、23:00 平日最終補跑、週末 18:30（僅 ROE/Meta）；due-gate 檢查異常 fail-open |
| 資料完整性 | `skills/data/data_rules.py` `snapshot_completeness()` | 快照筆數/群組完整性 blocks/warnings（供 fetch 下游重建判定） |
| QA Gate | `skills/qa-gate/qa_gate.py` | schema/數字/meta 一致性、kline↔prices 日期一致、未來日期 ERROR；快照混合日期僅 WARNING |
| Watchdog | `scripts/mklab_watchdog.py` | 線上 as_of 落後 > `MAX_LAG_DAYS=5`（日曆日）才判 stale；另有來源公告日比對（MI_INDEX 證實路徑）與逐來源分組 |
| Build-Time 顯示 | `assets/js/mklab-core.js` `setFreshness()` | 頁面載入後讀 `stocks.json` meta.as_of 顯示「資料以 X 收盤為準」；build 端無完整性檢查 |

## 3. 已確認的現況缺陷

1. **執行成功與資料完成混同**：同日跳過路徑 `finish(True)`，workflow 全綠但
   `written=0`；Actions 介面無 pending/partial 訊號（僅 fetch-log 內文可考）。
2. **無交易日×市場粒度狀態**：`tw-stock-daily` 為單一任務狀態，TWSE/TPEX
   完成與否無法分別追溯（TPEX 僅有同日落後特例判斷，無跨日 pending 概念）。
3. **補抓依賴排程間隔**：無期限意識——週五晚班延後後，最快下一個觸發為
   週六 06:30 自癒班；若該班 due 判斷或來源異常，safe fallback 為週一 17:30。
4. **QA Gate 不驗交易日完整性**：只擋未來日期與格式/一致性錯誤；as_of 落後
   最近交易日不構成 WARNING 以上訊號（12-11 當晚 QA 全過是正確行為，但也代表
   完整性驗證在發布鏈上缺席）。
5. **Watchdog 門檻過寬**：stale 判定為落後 >5 日曆日，單一交易日缺口永遠不告警；
   來源比對雖有 MI_INDEX 證實路徑，但屬監控降級而非待補追蹤。
6. **Build-Time 無保護**：新鮮度徽標忠實顯示 as_of（正確），但不揭露
   「資料日落後最近交易日、待補抓中」的狀態，部分完成日期外觀與完整日期無異。

## 4. 改善設計（沿用現有機制，不新增平行系統）

### P0：執行結果與資料完成分離（可見性）

- fetch_data 新增明確 `outcome` 欄位寫入既有 fetch-log stats：
  `complete`（當日寫入）／`deferred_finalization`（定稿防護跳過今日）／
  `partial`（一市場完成一市場待補）／`failed`，並記錄 `expected_trade_date` 與各市場筆數證據。
- daily-update 的 tw-stock job 在 step summary 輸出該 outcome 分級表；
  workflow conclusion 維持 execution success（避免每日晚班例行紅燈疲勞），
  但「待補抓」在 Actions 總覽層級以 `::warning::` 註解明示。
  （是否進一步改為非零結論，屬告警強度決策，列第 9 節待核准項。）

### P1：交易日×市場狀態（擴充既有 update_state，不新增檔案）

- 於 `update_state` 的 `tw-stock-daily` 條目下新增逐市場子狀態：
  `markets.{TWSE|TPEX}.{data_as_of, rows, status: pending|partial|complete|failed, evidence}`，
  與既有 `data_as_of/stale` 欄位並存、向下相容；狀態隨 fetch-log 既有持久化路徑流動。
- 狀態判定規則（均以實際資料證據，非固定筆數）：
  TWSE complete＝主源或 MI_INDEX 備援取得交易日 D 且經 snapshot_completeness 通過；
  TPEX complete＝D 日當日來源群組 price_asof 達 D（沿用 `_tpex_stale` 既有判定一般化至跨日）；
  單邊達標＝partial。
- 完成判定沿用 `update_state` 既有「應有交易日」基準（週一~五日曆）；
  國定假日維持現行 fail-open 多跑一次的冪等行為，不引入交易日曆依賴。

### P1：有限重試與隔日補抓（沿用現有排程骨架）

- 不新增 cron/workflow；重試節奏沿用現有班次：17:30 晚班（主抓）→
  21:00 補跑班 → 23:00 最終補跑 → 次日 06:30 跨市場自癒 → 次一交易日 17:30。
- 備援迴圈保留定稿防護（今日不採信），僅將「待補交易日」寫入狀態，
  使後續班次的 due-gate `ckd` 能精確命中（既有機制，只需狀態更精細）。
- 冪等：append_prices 既有同日不重複追加、manifest 覆寫式更新，補抓不覆蓋已完成市場
  （partial 時僅補未完成市場群組，沿用同日 `_tpex_stale` 的群組判定擴大為跨日）。
- 超過「次一交易日 06:30 自癒班後仍 pending」期限 → 進入 P2 告警（見下）。

### P1：Build-Time 完整性保護（揭露待補，不偽造日期）

- `build_pages.py` 以 update_state 同一「最近有效交易日」基準（共用邏輯匯入，
  避免第二套日曆）比對 stocks meta.as_of：
  達標＝現行徽標；落後＝徽標加「待補抓中」註記（日期仍顯示實際資料日，絕不改寫）。
- 不阻擋建置（阻擋只會凍結在更舊資料），不修改 meta.as_of 偽造完整。

### P2：Watchdog 交易日粒度待補告警（沿用 mklab_watchdog）

- 新增 pending 判定：以「最近有效交易日」取代/併存 5 日曆日 MAX_LAG——
  as_of 落後最近交易日且經來源比對（MI_INDEX/TPEX）確認官方已發布 → 待補告警；
  官方未發布 → 等待狀態（不告警）。門檻建議：跨入次一交易日仍 pending 才告警（避免當晚噪音）。
- 已補齊自動解除（狀態機由 update_state 子狀態驅動），不另建 sentinel。

## 5. 預計修改檔案（實施階段，本 PR 不修改）

| 檔案 | 目的 |
|---|---|
| `skills/data/fetch_data.py` | outcome 分級、逐市場證據寫入、跨日 TPEX 落後判定一般化 |
| `scripts/update_state.py` | `markets` 子狀態欄位、`check_due` 逐市場到期判定 |
| `.github/workflows/daily-update.yml` | job summary 輸出、due-gate 註解；週末班是否加 `ckd tw-stock-daily`（待核准） |
| `scripts/mklab_watchdog.py` | 交易日粒度 pending 判定與告警解除 |
| `scripts/build_pages.py`＋`assets/js/mklab-core.js` | 待補徽標注入與顯示 |
| `tests/test_update_state_holdings.py`／`test_mklab_watchdog.py`／`test_known_errors.py` 既有檔擴充 | 狀態機、due 判定、pending 告警迴歸（不新增測試檔） |

新增檔案：**0**。新增排程：**0**（週末班擴充為可選，需核准）。
新增依賴：無。交易日曆維持週一~五零依賴既有規則。

## 6. 向下相容與風險

- fetch-log/update_state 僅「新增欄位」，既有消費者（due-gate、watchdog、狀態頁）以 `.get()` 讀取，舊紀錄缺欄位＝未判定，fail-open 行為不變。
- 歷史資料：不回寫、不改格式；新狀態欄位僅自實施日起累積。
- 主要風險：(1) 逐市場判定誤判 → 多跑冪等重抓（成本為時間，非資料損壞）；
  (2) 告警噪音 → 以「次交易日仍 pending」門檻抑制當晚誤報；
  (3) outcome 語意與既有 `skipped` 欄位並存混淆 → 文件明定新舊欄位關係，舊欄位不刪除。
- 回復方案：各階段獨立 commit，任何一檔可 `git revert` 退回單一機制（狀態欄位為附加式， revert 後舊碼忽略新欄位）。

## 7. 分階段實施順序（各階段獨立驗收、獨立核准）

1. **階段 A（狀態可見性，低風險）**：fetch_data outcome＋逐市場證據寫入 fetch-log；
   update_state `markets` 子狀態；job summary 輸出。驗收：12/11 型情境重現時
   outcome=deferred/partial 且 TWSE/TPEX 筆數可稽核；正常日 outcome=complete。
2. **階段 B（補抓閉環）**：due-gate 逐市場到期、跨日群組補齊冪等；
   （可選）週末班加 `ckd tw-stock-daily`。驗收：partial 情境只補未完成市場、不重複追加。
3. **階段 C（揭露與告警）**：Build-Time 待補徽標；watchdog pending 告警。
   驗收：落後情境徽標揭露待補、watchdog 於門檻後告警、補齊後解除。

## 8. 不做事項（邊界）

- 不放寬定稿防護、不以自訂時刻宣稱定稿；不改寫歷史資料；不新增 cron/workflow/DB；
- 不變更 ETF 持股/財務流程；不放寬 QA Gate（完整性檢查放發布前揭露層與 watchdog，不混入格式閘門）。

## 9. 待核准決策項

1. deferred（定稿延後）時 workflow 結論維持 success＋warning 註解（建議），或改非零？
2. 週末班（六 18:30）是否加入 `ckd tw-stock-daily`，把週五缺口的最遲補齊由週六 06:30
   提前至週六 18:30——注意 06:30 自癒班已存在，邊際效益僅「官方延遲超過深夜」情境。
3. Watchdog pending 告警門檻：次一交易日（建議）vs 當日 23:30。

---

## 決策紀錄（2026-12-12 核准）

1. **deferred 時 workflow 維持 success＋warning，不改非零結論**（採建議案）。
2. **週末 18:30 不新增 tw-stock-daily 執行**，沿用 06:30 自癒班與 21:00 補跑班。
3. **Watchdog 告警門檻：次一交易日仍 pending 才告警**（Phase C 實施）。

Phase A（狀態可見性）已核准實施，獨立 Draft PR 交付；Phase B/C 未核准。
判定原則：outcome 代表資料最終狀態（已完成重跑 written=0 仍 complete），
不得以 written=0 直接判 failed；完成證據須含實際資料日期、筆數與完整性驗證結果。

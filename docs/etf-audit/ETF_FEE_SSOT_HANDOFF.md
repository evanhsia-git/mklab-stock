# ETF 費率集中管理工程 HANDOFF（2026-12-05）

Branch：`agent-hermes-etf-fees-ssot-20261205`（疊堆於 PR #40 分支之上）｜Worktree：/tmp/fees-ssot｜唯一權威：`data/tw-etf-fees.json`

## 1. 原始問題（盤點結論）

- 費率分散於 **4 個資料檔＋2 個程式內嵌邏輯**：stocks.json（359 檔，fee_verified 全 null）、etf-meta.json（21 檔規則套算）、etf-fees.csv（370 列拷貝）、etf_fee_rules.py（21 檔硬編碼契約）＋ mklab-core.js／screener.html 各自一份雙源合併邏輯
- **循環依賴**：stocks.json →（fetch_etf_fees）→ CSV →（integrate_etf_extras 每日回填）→ stocks.json
- **0.03% 事實預設**：stocks.json custody_fee 值分布＝0.03×358＋0.025×1
- **概念混裝**：同名欄位跨檔不同義（0050 mgmt：stocks 0.15 契約名目 vs meta 0.0676 當期有效），19 處不一致
- **第三方覆蓋官方**：非規則 ETF 前端優先採 stocks.json（MoneyDJ）；fee_verified 兜底 'pending'
- 詳見 `ETF_FEE_ARCHITECTURE_AUDIT.md`（資料流向圖＋十二問答）

## 2. 新架構

- **Schema**（schema_version=1）：`funds[370]`＝name/issuer＋`management_fee{method,rate_pct,tiers,verification_status,source_url,source_date,verified_at,notes}`＋`custody_fee{同構}`＋`aum{net_assets_100m,as_of}`＋`effective_fee{as_of,aum_100m,mgmt,cust,total,computed_by,notes}`＋`fee_verified`＋`legacy.stocks_fee`（遷移紀錄）；468KB
- **三概念分離**：契約費率（rate_pct/tiers）≠當期有效費率（effective_fee，僅規則組計算）≠實際內扣（不冒充，無資料即無資料）
- **method 支援**：fixed／marginal_cumulative／aum_threshold／unknown／not_applicable；經理費與保管費**逐項**驗證（00982T：mgmt verified、custody unknown、整體 false）
- **Python 讀取**：`etf_fee_rules.py` FEE_RULES 改為 SSOT 視圖（`_load_fee_rules()`，API 完全相容）；`fetch_etf_meta.py`／`parse_etf_meta.py` 經 compute_fee_fields 不需改動
- **JavaScript 讀取**：mklab-core.js twLoad() 與 screener.html 均改讀 `tw-etf-fees.json`（effective 優先→契約→null；刪除 stocks.json 優先與 'pending' 兜底；驗證標籤 true→（官方）/false→（未核實）/null→無標籤）
- **fetch_etf_fees.py**：改為稽核報表產生器（current_* 一律來自 SSOT；MoneyDJ 抓取降為 `--with-moneydj` 調查線索，永不覆寫 current_*）
- **integrate_etf_extras.py**：費率回填段移除（保留 holdings_date/count），每日班不再把 MoneyDJ/0.03 回寫 stocks.json

## 3. 資料品質（遷移統計，370/370 全收錄）

| 指標 | 數值 |
|---|---|
| ETF 收錄 | **370/370**（stocks.json is_etf 全母體，缺資料者保留完整紀錄） |
| 經理費已確認（official verified） | **21**（20 規則＋00982T 管理費） |
| 保管費已確認 | **20**（00982T 保管費 unknown 待家用 IP） |
| 部分確認（partial） | **1**（00982T） |
| 固定費率（verified） | 14 |
| 級距費率（verified） | 7 |
| 整體 fee_verified=true | 20 |
| 第三方參考（unverified，MoneyDJ 值保留但如實標記） | 349 |
| 完全 unknown（無任何值） | 0（均至少有 legacy 參考值） |
| 跨檔不一致 | 19 處（遷移時以「契約為權威」解決並留 legacy 紀錄） |
| 官方來源缺漏 | verified 全數有 source_url＋verified_at（測試鎖定） |

## 4. 功能驗收

- Python／JSON 計算一致性：FEE_RULES 視圖＝JSON 契約投影（測試 test_12）；0050@24361.001億 mgmt=0.068472、009834@50=0.78/0.12（spot check）
- fixed 不依賴 AUM：驗證（test_09）；AUM 缺失級距類不產生 effective（test_10）
- 前端：node 語法驗證通過（core.js＋screener.html 全 script 區塊）；**頁面實看驗證待部署後進行**（branch 未上 Pages）——讀取欄位與 JSON 結構一一對應（eff.management_fee_pct/mg.rate_pct/mg.method/mg.tiers/fee_verified）
- ETF 詳細頁/Research/比較：同源 mklab-core.js COLUMNS，自動跟隨（total_fee 標籤語義已更新）

## 5. QA（實際執行結果）

| 檢查 | 結果 |
|---|---|
| pytest（含新 tests/test_tw_etf_fees_json.py 13 項） | **290 passed** |
| qa_gate --gate | **ALLOW DEPLOY**（Critical 0） |
| test_known_errors | **231/231** |
| database_audit | 23 區塊／16 gaps（coverage/gaps 已重算） |
| etf-fees.csv（新稽核報告） | 370 列：official_verified 20／official_partial 1／unverified 349 |
| JS 語法（node） | core.js＋screener.html OK |

## 6. GitHub

- Branch：`agent-hermes-etf-fees-ssot-20261205`（base＝`agent-hermes-etf-phase2-20261205`，疊堆——本任務依賴 PR #40 的費率規則與 370 母體）
- Draft PR：**PAT 無 createPullRequest 權限（403）**，請由 main 帳號建立（base 選 `agent-hermes-etf-phase2-20261205` 以僅顯示本工程差異；建議先合併 PR #40 後再將本 PR base 改回 main）
- 建議 PR 標題：`feat(etf-fees): 台灣 ETF 費率集中管理——tw-etf-fees.json 唯一權威（370 檔遷移＋全系統切換）`

## 7. 安全確認

- ✅ 沒有修改 main（僅 worktree＋development branch）
- ✅ 沒有 force push
- ✅ 沒有刪除原始資料（stocks.json／etf-meta.json 舊費率欄位保留為 deprecated；讀取端已切換，清理計畫另提）
- ✅ 沒有重跑 daily-update、沒有 dispatch Actions
- ✅ 沒有碰六檔 U 尾 ETF 歷史行情／K 線／NAV／prices／kline／history／manifest（git diff 零觸碰）
- ✅ 沒有以推測值填補費率（無規則者標 unverified/unknown；保管費 0.03 歷史預設已如實標記嫌疑）
- ✅ 沒有保留其他檔案作為第二權威（stocks.json/etf-meta.json/CSV 已非權威：讀取端全部改讀 tw-etf-fees.json；CSV 為報表）

## 遺留與建議

1. 舊欄位清理（stocks.json 359 檔費率欄位、etf-meta.json 費率區塊、`*_src` 欄）：待本 PR 驗收後另提清理 PR（先相容後清理）
2. 00982T 保管費：需家用 IP 抓兆豐官網（403）後補件升級 verified
3. 349 檔 unverified 的官方核實：延續既有官方持股/費率採集班表（家用 IP）逐批升級
4. 前端頁面實看：部署後對 mark/screener 兩頁做 browser 驗收

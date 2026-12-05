# ETF B 方案正式準備報告（2026-12-05）

分支：`agent-hermes-etf-b-plan-20261205`（main=`6538134b`，僅分支內 commit、**未推送**）｜worktree：/tmp/etf-b-plan

## 狀態總覽

| 類別 | 項目 |
|---|---|
| ✅ 已完成 | main 確認（6538134b）、worktree 建立且乾淨、統一 Schema 草稿、建置/dry-run 程式、測試 43 項、相依性清冊、遷移映射表、舊資料差異調查（3 項資料實值發現） |
| 🧪 已測試 | dry-run（370/370 映射、Schema 0 錯誤）、pytest 301 passed（含 B 方案專項 19 項＋validator 擴充回歸 8 項）、qa_gate ALLOW DEPLOY、known_errors 未重跑（與 A＋ 同日全綠，無程式行為變更影響——見「尚未完成」） |
| ⏳ 尚未完成 | 正式資料遷移（未授權）、讀取端切換、每日班產生者整合、fees-ssot 分支處置、known_errors 本分支重跑 |
| ⏸ 待使用者決策 | 見 §八（4 項） |

## 一、兩個 JSON 的正式設計（依現有資料實值）

### data/tw-etf-meta.json（靜態主資料）
- **必要**：sym（`^[0-9]{4,6}[A-Za-z]?$`）、name、market（TWSE/TPEx）、listing_date（ISO）、issuer、management_fee、custody_fee（fee_component）、fee_verified(bool)
- **選填**：official_url／official_url_type（issuer_product|issuer_site|exchange_product|third_party——**exchange_product 為資料實值新增**，210 檔）、tracking_index、beneficiaries、aum{net_assets_100m,as_of,source}、distribution{frequency,months(陣列化),policy_raw,source_url,asof(月或日精度)}、meta_scope（previous_preserved 保留標記）、legacy（遷移留痕）
- **fee_component**：{method: fixed|marginal_cumulative|aum_threshold|unknown|not_applicable, rate_pct|null, tiers[], verification_status: verified|unverified|unknown|partial|not_applicable, source_url, source_date, verified_at, notes}
- **跨欄強制（if/then）**：verification_status=verified ⟹ source_url（https）＋verified_at＋tiers≥1 必備
- **空值語義**：null＝未知/未取得；**空字串為髒值**（產生器已正規化 172 檔 holdings asof=""→null）

### data/tw-etf-data-status.json（動態狀態）
- **必要**：sym；**區塊**：nav{nav,record_date,prev_nav,premium_discount_pct,source}、price{close,price_asof,trading_status}、holdings{asof,n,n_listed,src,items_count,complete}、gaps[]（dataset/status/gap_type/priority）、quality_grade（A=191/B=1/C=5/unknown=173——依 gaps 與缺漏推導）、qa_status{last_gate_allow_deploy,last_gate_at}、last_updated
- 資料來源：etf-nav.json＋stocks.json（ETF 列）＋etf-holdings.json＋gaps.json

## 二、一套統一 Schema

- 檔案：`data/schema/tw-etf-b.schema.json`（draft 2020-12；**$defs** 管理共用：sym/iso_date/tier/fee_component/identification/distribution/nav_status/price_status/holdings_status/gap_item/doc_common；**頂層 oneOf**［twEtfMeta｜twEtfDataStatus］以 doc_type 判別）
- 引擎：**沿用 schema_validator.py**——但發現其 denylist 排除 oneOf/allOf/if/then/else/propertyNames/exclusiveMinimum（fail-closed 設計正確）
- **最小擴充（證據＋範圍）**：`validate()` 增量支援上述 8 個組合式關鍵字（約 30 行，`not`/`dependencies`/`contains`/`unevaluated*`/`multipleOf`/`uniqueItems` 維持 fail-closed）；**未重寫任何既有邏輯**；`tests/test_schema_validator_extensions.py` 8 項回歐（含既有 6 份 schema 載入不變）——**此擴充待你審查**

## 三、舊資料相依性清冊（讀取者/寫入者，grep＋呼叫鏈實證）

| 舊檔 | 寫入者 | 讀取者 | 不可遺失 |
|---|---|---|---|
| etf-meta.json | fetch_etf_meta.py（每日重建＋U6 保留機制） | screener.html（分類/費率合併）、qa_gate（Data 檢查載入）、data_rules.validate_snapshot、database_audit、tests×6 | 識別/分發/官方網址/費率 provenance |
| etf-fees.csv | fetch_etf_fees.py | database_audit（稽核）、integrate_etf_extras（⚠️ main 版仍有 MoneyDJ 費率回填 stocks.json——**每日回流機制存在**，fees-ssot 分支已修未合併） | MoneyDJ 參考值歷史（遷移後 CSV 轉純稽核報表） |
| etf_fee_rules.py | （人工/agent 登錄） | fetch_etf_meta、parse_etf_meta、qa-gate.yml（test_etf_fee_rules）、tests | **費率契約唯一來源**——B 方案遷移的核心輸入 |
| coverage.json/gaps.json | database_audit.py | qa-gate 回歸、人類審視 | 覆蓋率歷史 |
| etf-nav.json | fetch_etf_nav（每日班） | update_state、verify_pcf_nav、database_audit、screener、tests | NAV 時間序列（**留在原時間序列架構，不遷移**——B 方案只引用最新值） |
| etf-holdings.json | holdings fetchers（每日班） | integrate_etf_extras、database_audit、screener、tests | 持股清單+歷史快照（**不遷移**，data-status 只引用最新狀態） |

## 四、遷移映射表（舊→新）

| 舊來源 | 舊欄位 | 新 JSON/欄位 | 轉換規則 | 驗證 |
|---|---|---|---|---|
| etf-meta.etfs[] | sym/name/market/listing_date/issuer | meta.funds[].identification | 直搬 | dry-run 370/370＋schema |
| etf-meta | tracking_index/beneficiaries/official_url(+type) | identification.* | 直搬（_clean 空字串→null） | schema＋抽樣 |
| etf-meta | distribution_frequency/months/policy_raw/source_url/asof | distribution | **months 字串→整數陣列**（"3,6,9,12"→[3,6,9,12]；"每月…"→null，原文留 policy_raw）；asof 接受月/日精度 | schema（364 檔 months） |
| etf-meta | net_assets_100m | aum.net_assets_100m | 直搬（null 保持 null） | schema |
| etf_fee_rules.FEE_RULES | fee_type/methods/tiers/fee_source/fee_source_url/fee_verified | management_fee/custody_fee components | 契約為權威；verified→source_url+verified_at（verified_at 舊規則未記個別日期=**null 待補**，不造假） | if/then schema＋測試 7 |
| etf-fees.csv | current_*/moneydj_*/status | **不遷入** | MoneyDJ 參考值不進權威 JSON（避免第三方污染）；CSV 轉純稽核報表 | 一致性測試 |
| etf-nav.navs | nav/record_date/prev_nav/premium_discount_pct/source | status.funds[].nav | 直搬＋_clean | schema＋測試 8 |
| stocks.json（ETF 列） | price/price_asof/trading_status | status.funds[].price | 直搬＋_clean | schema |
| etf-holdings | asof/n/n_listed/src/items | status.funds[].holdings | _clean；n/n_listed 轉 int；complete=非 CMoney/YFinance 且 n==n_listed | 測試 9 |
| gaps.json（etf-*） | dataset/symbol/gap_type/status/priority/source | status.funds[].gaps | 按 symbol 過濾直搬 | 測試 11 |

**來源不明/無法確認**：006207/00643/00643K 等 172 檔 holdings asof=""——正規化為 null＋complete=null（**未丟棄、未猜測**）；級距型 verified（0050/0056/00878…）rate_pct=null＋tiers 完整（若/then 已放寬為 tiers 必備）。

## 五、dry-run 實際結果（--draft-dir tmp/etf_b_draft）

- 舊 370 → 新 meta **370**／status **370**｜映射成功率 **100%**｜無法映射：無｜重複代碼：無
- Schema 驗證：meta **0 錯誤**｜data_status **0 錯誤**
- 品質評級：A=191／B=1／C=5／unknown=173（unknown＝holdings asof 空值群——即先前發現的採集脆弱群，資料如實標記）
- 草稿檔：tmp/etf_b_draft/tw-etf-meta.json＋tw-etf-data-status.json（**僅草稿目錄，未寫入 data/**）

## 六、測試結果

| 套件 | 結果 |
|---|---|
| tests/test_tw_etf_b_schema.py（12 項：正常/缺必要/錯型別/日期/空值/未查證/代碼格式與重複/階梯/NAV 行情/持股完整/舊新比對/評級一致） | ✓ 全過 |
| tests/test_schema_validator_extensions.py（8 項：oneOf/allOf/if-then/propertyNames/exclusiveMinimum/fail-closed/既有 schema 回歸） | ✓ 全過 |
| tests/test_etf_fee_rules.py＋test_etf_meta_preservation.py | ✓ 23 項 |
| pytest 全套（排除 7 獨立套件） | **301 passed**（282＋19 新，無退化） |
| qa_gate --gate | **ALLOW DEPLOY**（Critical 0） |

## 七、⚠️ 停止條件觸發紀錄（如實回報）

1. **現有程式會重新生成舊檔**：fetch_etf_meta.py 每日重建 etf-meta.json（含 U6 保留機制）——B 方案上線時需設計「雙寫過渡」或新產生者，**正式遷移階段的關鍵工作**
2. **integrate_etf_extras.py（main 版）仍含 MoneyDJ 費率回填**——每日班持續把 CSV 參考值回寫 stocks.json（fees-ssot 分支已移除此段但未合併）。B 方案正式遷移前需先處置，否則新舊並行期間舊值持續回流
3. 以上不阻擋本準備階段交付；已列入正式遷移階段的前置清單

## 八、待使用者決策

| # | 決策 | 建議 |
|---|---|---|
| 1 | fees-ssot 分支（tw-etf-fees.json＋SSOT loader＋282→301 測試）先合併，或由 B 方案直接吸收？ | **先合併**：其費率契約資料（468KB 370 檔）與測試是 B 方案 meta 費率區塊的最佳來源，避免重做 |
| 2 | tw-etf-meta.json 與 etf-meta.json 的過渡模式：雙寫（每日班同時產生新舊）或一次性切換＋保留機制搬移？ | 雙寫過渡一個稽核週期，再切換讀取端 |
| 3 | MoneyDJ 參考值（349 檔）是否以 legacy 區塊保留於新 JSON？ | 建議保留（標 unverified，前端顯示用），本草稿未遷入（乾淨優先）——如需顯示再說 |
| 4 | schema_validator 擴充（8 個組合式關鍵字）是否批准併入？ | 已附專項測試 8 項＋既有 schema 回歸；建議批准 |

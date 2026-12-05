# ETF B 方案｜正式遷移前置問題修正與驗收報告（2026-12-05）

分支：`agent-hermes-etf-b-plan-20261205`（main=6538134b；本階段 commit 未推送、未 PR、未遷移）

## 總判定：🟢 PASS WITH NOTES（五項問題全部解決或有據，正式遷移待批准）

---

## 問題一：370 檔與官方清單核對 → **零差異**

以 fetch_etf_meta 同源端點實抓官方清單：**TWSE 252＋TPEx 118＝聯集 370**，與資料母體 370 檔 **1:1 完全一致**（官方有我們無：無；我們有官方無：**0 檔**）。
- 「多出的 6 檔」假設不成立：六檔 U 尾期貨 ETF（00635U/00642U/00682U/00693U/00738U/00763U）**本身就在官方清單內**（TWSE etfExcel 含期貨 ETF）——只是官方費率/持股端點不提供它們的「其他」資料，故先前被端點排除，本專案以保留機制收錄。
- 分類：370 檔＝上市 252＋上櫃 118；下市/停牌 0（0053 為 TWSE 掛牌、行情端停牌屬動態狀態非清單差異）。
- **結論：新 JSON 母體＝官方清單 370 檔，無需增刪**。未刪任何資料。

## 問題二：費率查證狀態 → 已修正＋影響筆數

- **發現**：main 的 FEE_RULES **無任何日期欄位**（grep 實證）；且原 schema 的 if/then 只檢查 `verified_at` 「鍵存在」、未檢查「值非 null」——即 verified 可無日期通過，不符「不造假」原則。
- **修正**：①schema if/then 強化：verified ⟹ source_url（非空 https）＋verified_at（非 null、ISO 日期）＋tiers≥1；②產生器：有官方來源但無查證日期 → **降級 partial**（來源保留、notes 註明），不推測日期。
- **影響筆數**：21 檔規則標的（含 6 檔 U6）之 verified 組件 → **全部改 partial**；整體 fee_verified(bool) 370→**0**。dry-run 實證 verified=0、Schema 0 錯誤。
- **回升路徑**：fees-ssot 分支的 `tw-etf-fees.json` 已實證 **41 個 verified 組件全部帶真實 verified_at**——吸收後即可恢復 verified 語義（見問題四計畫）。
- 定義已於 schema description 明確：verified=官方來源+查證日期+完整契約／partial=有官方來源缺日期／unverified=非官方或未查／unknown=無契約紀錄／not_applicable=不適用。
- 階梯費率：0050 等級距型 verified→partial 後 tiers 完整保留（4 段有序、邊界測試通過）。

## 問題三：holdings.complete 判斷 → 證據化重寫

- **發現**：原判定僅「src 非第三方＋n==n_listed」；且 items 實為 **list-rows**（`[code, name, weight, …]` PCF 慣例）——原 dict-only 抽取使全部標的誤判。
- **重寫 `holdings_complete()`（三值語義）**：true＝通過全部證據（日期 ISO 有效、每列可識別、代碼無重複、items 數==n==n_listed、來源非 CMoney/YFinance 且非空）；false＝任一證據確認缺漏/異常（重複代碼、數量不一致、無效日期、無代碼列、第三方來源）；null＝證據不足（n 未知、來源未知）。
- **實證**：0050（元大 PCF，50 列、代碼唯一）=true；00989A（JPMorgan 63 列）=true；172 檔 asof=""（髒空值）→日期無效=**false**（原先 null）——如實反映採集脆弱群；CMoney 來源=**false**（不得主張官方完整）。
- 測試 test_09：8 條證據規則逐一驗證通過。

## 問題四：fees-ssot 分支與 MoneyDJ 回流

### fees-ssot 唯讀檢查（未合併）
- `tw-etf-fees.json`：370 funds／414KB；**verified 組件 41 且 verified_at 41/41 全存在**；每組件含 method/rate_pct/tiers/verification_status/source_url/source_date/verified_at/notes——結構與 B 方案 fee_component **同源同構**（本分支 schema 即按其形狀設計）。
- 282→301 測試差異＝B 分支新增 19 項（B schema 12＋validator 擴充 8−扣重疊）；fees-ssot 自身測試（fees 一致性）在其分支，未進 main。
- 與 B 方案差異：fees-ssot 將 MoneyDJ 參考值以 `unverified`+notes 遷入（主動型 00400A 等有 0.9% 參考值）；B 方案草稿**未遷入** MoneyDJ（unknown+null）。衝突點：兩者對「MoneyDJ 值是否入權威 JSON」相反——**B 方案定義較嚴，建議以 B 為準**（見待決策）。

### MoneyDJ 回流（main 版 integrate_etf_extras.py）
- 寫入位置（grep 實證）：①L46-56 custody_fee ← CSV current_cust（MoneyDJ）當 stocks.json 該欄為 None；②L57+ management_fee ← CSV moneydj_mgmt（**2026-12-02 你確認採用**）。兩處均寫 **stocks.json**（非 etf-meta.json）。其他回填者：無（fetch_etf_fees 只寫 CSV；parse_etf_meta 只寫 etf-meta）。
- **資料相容性**：B 方案 JSON 不讀 stocks.json 費率欄位 → 回流機制與 B 並行**不衝突**；影響僅在前端費率顯示源。移除與否屬讀取端切換階段（fees-ssot 已有移除版本）。
- **最小吸收計畫（提出，未執行）**：將 `agent-hermes-etf-fees-ssot-20261205` 的單一資料檔 `data/tw-etf-fees.json` 檢出至 B 分支作為 build_tw_etf_b.py 的費率契約來源（`--fee-source tw-etf-fees.json`），FEE_RULES 降為 fallback；verified_at 由該檔帶入 → partial 21 檔回升 verified。不改 loader、不合併分支、MoneyDJ unverified 值**不入**新 JSON（維持 CSV 稽核）。

## 問題五：Validator 全面回歸 → 零退化

- **新舊引擎逐 schema 比較**（舊引擎＝main 6538134b 版動態載入）：etf（vs etf-meta.json）／manifest／master（vs stocks.json）／price（vs prices/tw/2025.json）四組、正例+錯例輸入——**結果逐一完全一致，實質差異 0**。
- valuation/fundamental schema 無對應資料檔（ valuātions/fundamentals.json 不存在）——跳過（其本身即幽靈 schema，另列待確認）。
- 新關鍵字專項：oneOf 恰一命中／allOf 疊加／if-then-else／propertyNames 格式拒絕／exclusiveMinimum——8 項單元測試通過；`not`/`dependencies`/`contains` 等未實作關鍵字**維持 fail-closed raise**（測試實證）。
- 舊引擎對 B schema 正確 raise（SchemaUnsupportedKeywordError: oneOf）——證明 fail-closed 邊界正確。
- **既有發現（非本次造成）**：etf.schema vs etf-meta.json 有 3 錯、master.schema vs stocks.json 有 1460 錯（新舊引擎一致）——既有 schema 與實際資料已漂移，列入待確認清單，不阻擋 B 方案。

## 六、雙寫過渡設計（正式遷移階段執行）

- **單一來源**：`fetch_etf_meta.py` 仍是 etf-meta.json 唯一產生者；新檔僅由 `build_tw_etf_b.py --write-data` 產生（讀 fetch_etf_meta **當日產出**＋官方端點資料），兩者輸入同源，禁各自維護。
- **寫入順序**：daily-update 內 fetch_etf_meta 重建 etf-meta.json → 成功後 build_tw_etf_b --write-data（讀新 etf-meta）→ Schema 驗證 → 原子寫（tmp+rename）。
- **失敗處理**：任一步驟失敗 → 兩檔皆維持前一日版本＋告警（絕不半寫）；Schema 驗證不過 → 不寫。
- **新舊比對＋告警**：每日自動 diff（funds 集合、識別欄位、規則費率值）——差異即告警。
- **回復**：data/*.json 均隨 git 提交，回復=checkout 前版；新檔錯誤時讀取端暫回退舊檔（讀取端封裝在單一模組，可一鍵切換）。
- **結束條件**：讀取端全部切換＋連續 N=14 比對零差異＋無 fallback 重建舊檔 → 停寫 etf-meta.json（保留於 git 歷史）。

## 七、驗收測試結果（本分支全部實跑）

| 檢查 | 結果 |
|---|---|
| dry-run 370 檔（重跑） | 370/370 映射、無重複、Schema meta 0 錯/status 0 錯、verified=0（partial 21） |
| pytest 全套（排除 7 獨立套件） | **302 passed**（301+新增 1，零退化） |
| qa_gate --gate | **ALLOW DEPLOY**（Critical 0） |
| QA Contracts | **70 項未刪未降**（ci_qa_verdict 註冊表不變；新測試不動契約） |
| test_known_errors | **231/231** |
| Validator 新舊回歸 | 4 schema×正誤例全一致、差異 0、fail-closed 保持 |

## 八、尚未解決／待決策

1. **fees-ssot 吸收**（建議批准）：tw-etf-fees.json 檢出→費率來源切換→partial 21 檔回升 verified（帶真實日期）。
2. MoneyDJ 值不入權威 JSON（B 現況）vs fees-ssot 的 unverified 遷入——**建議 B（較嚴）**。
3. 既有 schema 漂移（master.schema vs stocks.json 1460 錯）——另案處理，不阻 B。
4. valuation/fundamental schema 無資料檔（幽靈）——待確認去留。
5. verified_at 回升後，`fee_verified` 整體布林才會 >0——正式遷移前不強求。

## 九、正式遷移風險

- 雙寫期間兩檔同源但重建時點不同 → 已設計比對告警；主風險＝讀取端切換遺漏（逐一清冊切換）。
- 172 檔 holdings asof 髒空值（CMoney 群）→ data-status 如實標 false/null，品質評級已反映（unknown 173 檔）——採集端修復屬既有持股管線工作，非 B 方案阻塞項。

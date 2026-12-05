# ETF 費率架構盤點報告（第一階段唯讀盤點，2026-12-05）

基準：branch `agent-hermes-etf-fees-ssot-20261205` @ `dcaa94ab`（含 PR #40 修復）｜母體：stocks.json is_etf＝370 檔

## 一、現有資料分布（費率存在哪）

| 檔案 | 經理費 | 保管費 | 合計 | 驗證狀態 | 角色 |
|---|---|---|---|---|---|
| data/stocks.json | 358 檔非 null | **359 檔非 null（其中 0.03×358！）** | 358 | **fee_verified 全部 null（370 檔無一有驗證標記）** | 事實上的前端主要來源（MoneyDJ 參考值） |
| data/etf-meta.json | 21 檔 | 20 檔 | 20 | fee_verified=true×20（00982T 已於 PR #40 降級） | 官方規則套算結果＋provenance |
| data/etf-fees.csv | 370 列 current_mgmt | 370 列 current_cust | 370 | status 欄（conflict 322/error 36/official_verified 11/official_partial 1） | 宣稱「費率比較表」，實為第二份費率庫 |
| skills/data/etf_fee_rules.py | 21 檔登錄規則（hardcode 於程式碼） | 同 | — | fee_verified 欄 | 唯一「契約級距」知識來源 |
| 其他 JSON（supplement/official/yield/classified/categories） | 0 | 0 | 0 | — | 無費率 ✓ |

## 二、資料流向圖（現況）

```
etf_fee_rules.py（21 檔官方契約，硬編碼）
   │ fetch_etf_meta.py（compute_fee_fields；tw-etf 班 line 277）
   ▼
etf-meta.json ──────────────► 前端 mklab-core.js／screener.html（tiered 優先）
   ▲                              ▲
   │ integrate_etf_extras.py      │ 非規則 ETF：r = stocks.json 優先（MoneyDJ）
   │ （line 280；CSV→meta 回填    │ fee_verified 兜底 'pending'
   │  custody=MoneyDJ、total=加總）│
etf-fees.csv ◄── fetch_etf_fees.py ── stocks.json 費率欄位（359 檔，fee_verified 全 null）
        ▲_______________循環依賴（每日回補永續）_______________▼
```

- **寫入 stocks.json 費率者**：`integrate_etf_extras.py`（每日 tw-etf 班；custody ← CSV current_cust＝MoneyDJ、total＝mgmt+cust 自動加總）
- **寫入 CSV 者**：`fetch_etf_fees.py`（current_* ← stocks.json 費率欄位；moneydj_* 為 MoneyDJ 原始值）
- **寫入 etf-meta 費率者**：`fetch_etf_meta.py`／`parse_etf_meta.py`（FEE_RULES 套算）＋`integrate_etf_extras.py`（null 回補 MoneyDJ）

## 三、十二問答

1. 經理費保存檔案：**4 個資料檔**（stocks/etf-meta/CSV/rules）＋2 個程式（core.js、screener.html 內嵌合併邏輯）
2. 保管費保存檔案：同上 4＋2
3. 讀取程式：mklab-core.js、mklab-stock-screener.html、fetch_etf_fees.py、database_audit.py、data_rules.py（QA）
4. 寫入/覆蓋程式：fetch_etf_meta.py、parse_etf_meta.py、integrate_etf_extras.py、fetch_etf_fees.py
5. 級距計算：僅 etf_fee_rules.py（marginal_cumulative/aum_threshold/fixed）；前端只「挑選」不計算
6. 前端優先序：`fee_type==='tiered'` 時 meta 規則優先 → 否則 **stocks.json（MoneyDJ）優先於 meta** → fee_verified 兜底 `'pending'`（core.js L1078-1089、screener L562-563 各自複製一份）
7. 舊資料回填：**有**——integrate_etf_extras 每日把 CSV（MoneyDJ）回填進 meta 的 null 欄位（custody_fee_src='moneydj'）
8. 循環依賴：**有**——stocks.json →（fetch_etf_fees）→ CSV →（integrate_etf_extras）→ stocks.json
9. 跨檔不一致：**19 處**（stocks.json vs etf-meta 同名欄位不同值；本質是「契約名目費率」與「當期有效費率」兩種概念裝進同名欄位，例 0050 mgmt：stocks 0.15（契約）vs meta 0.0676（24,361 億規模的當期有效））
10. 缺值補預設：**證實**——stocks.json custody_fee 值分布＝0.03×358＋0.025×1（**358/359 為 0.03 事實預設**）；CSV 00982T current_cust=0.03/current_total=0.18 為 AUM 猜測（已於 PR #40 修為 official_partial）
11. 第三方覆蓋官方：**結構性存在**——非規則 ETF 前端優先採 stocks.json（MoneyDJ）；integrate_etf_extras 用 MoneyDJ 回填 meta null（若官方之後才登錄，需人工清理）
12. verified 無來源：PR #40 後已清（20 檔 verified 全數有 rule＋fee_verified_url＋total 非空，測試鎖定）；00982T 已降級 false

## 四、重複欄位與風險

- 同義欄位三處三義：stocks.json（契約名目？MoneyDJ 實抓？已不可考）、etf-meta（規則套算）、CSV current_*（拷貝 stocks）
- 舊值覆蓋風險：**每日班持續把 MoneyDJ/0.03 預設回寫 stocks.json 並經前端顯示**——新架構上線前任何官方修正都會被次日班稀釋
- 前端 fallback `'pending'` 把「未驗證」顯示為「估算·待核實」，語義模糊

## 五、遷移計畫（第二～七階段）

1. `data/tw-etf-fees.json`：funds[370]＝{name, issuer, management_fee{method,rate_pct,tiers,verification_status,source_url,source_date,verified_at,notes}, custody_fee{同構}, aum{net_assets_100m,as_of}, effective_fee{as_of,aum,mgmt,cust,total,computed_by}, fee_verified, legacy}
   - 契約（FEE_RULES 21 檔）→ management_fee/custody_fee 逐項（mgmt/custody 分開驗證；00982T mgmt=verified、custody=unknown）
   - 非 21 檔（349）→ MoneyDJ 參考值標 `unverified`＋source=moneydj；全無者 `unknown`
   - effective_fee：僅規則組且 AUM 存在時計算；AUM 缺失 → null（保留契約）
2. `etf_fee_rules.py`：FEE_RULES 改由 tw-etf-fees.json 載入（保留全部計算函式與 API）
3. `fetch_etf_fees.py`：CSV 改由 tw-etf-fees.json 產出（稽核報表角色）
4. `integrate_etf_extras.py`：移除費率回填段（保留 holdings_date/count）
5. `fetch_etf_meta.py`／`parse_etf_meta.py`：費率輸出改讀 tw-etf-fees.json（不再自帶計算權威）
6. `mklab-core.js`／`screener.html`：費率改讀 tw-etf-fees.json（契約＋effective＋逐項驗證），刪除雙源合併與 'pending' 兜底
7. stocks.json／etf-meta 舊欄位：本階段保留不刪（相容性），標記 deprecated——讀取端已不再使用
8. QA：新增 tw-etf-fees schema/370/逐項驗證/計算一致性測試；pytest＋qa_gate＋test_known_errors＋database_audit

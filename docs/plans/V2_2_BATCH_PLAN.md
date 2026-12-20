# MKLAB 六大資料領域 v2.2 新架構批次實施方案

## 文件資訊

| 項目 | 內容 |
|------|------|
| 專案 | evanhsia-git/mklab-stock |
| 文件位置 | docs/plans/V2_2_BATCH_PLAN.md |
| 版本 | v2.2 |
| 狀態 | 規劃階段，等待人工審核 |
| 相關 PR | #208 (P1 global-market, Draft), #210 (v2.2 架構規劃, Draft) |
| 規劃日期 | 2026-12-20 (Asia/Taipei) |
| main HEAD SHA | b4d38023775aa1c4fede6f9e8b52f1dc2f38c9a6 |

---

## 計畫策略

**先建完整新架構 → 新架構正式承接更新 → 舊資料逐步遷移 → 舊架構最後退場。**

歷史資料遷移不再是新架構上線的前置條件。新架構應先具備可運作能力，再逐步補齊歷史資料。

---

## 六大領域完整目錄（v2.2）

```
data/
├── global-market/
│   ├── global-market-indices-YYYY-MM.json    (已建立，PR #208)
│   ├── global-market-macro-YYYY-MM.json      (已建立，PR #208)
│   ├── global-market-sentiment-YYYY-MM.json  (已建立，預留空)
│   └── global-market-economics-YYYY-MM.json  (已建立，預留空)
│
├── international-market/
│   ├── international-stocks-info.json        (已建立，預留空)
│   ├── international-etfs-info.json          (已建立，預留空)
│   ├── international-stocks-YYYY-MM.json     (待建立)
│   └── international-etfs-YYYY-MM.json       (待建立)
│
├── us-etf/
│   ├── us-etf-info.json                      (已建立，預留空)
│   ├── us-etf-market-YYYY-MM.json            (待建立)
│   ├── us-etf-holdings-YYYY-MM.json          (待建立)
│   └── us-etf-corporate-YYYY-MM.json         (待建立)
│
├── us-stock/
│   ├── us-stock-info.json                    (已建立，預留空)
│   ├── us-stock-market-YYYY-MM.json          (待建立)
│   ├── us-stock-financial-YYYY-MM.json       (待建立)
│   └── us-stock-corporate-YYYY-MM.json       (待建立)
│
├── tw-etf/
│   ├── tw-etf-info.json                      (已建立，預留空)
│   ├── tw-etf-market-YYYY-MM.json            (待建立)
│   ├── tw-etf-holdings-YYYY-MM.json          (待建立)
│   └── tw-etf-corporate-YYYY-MM.json         (待建立)
│
└── tw-stock/
    ├── tw-stock-info.json                    (已建立，預留空)
    ├── tw-stock-market-YYYY-MM.json          (待建立)
    ├── tw-stock-financial-YYYY-MM.json       (待建立)
    └── tw-stock-corporate-YYYY-MM.json       (待建立)
```

**注意：**
- 六大目錄已全部建立。
- info.json 檔案已建立有效的初始結構（status: "pending"，不標記為 complete）。
- 月份檔案在有實際資料時建立，不得為了湊齊目錄而製造大量空月份檔案。
- sentiment、economics 等尚未接入資料來源的領域，已建立明確的 Schema、狀態及初始化結構。
- 不得將空資料標示為 complete。

---

## 批次實施方案

### 批次 A：六大目錄、Schema、共用讀寫基礎

| 項目 | 內容 | 狀態 |
|------|------|------|
| **目標** | 建立六大資料領域完整目錄、Schema 定義、共用讀寫基礎代碼 | 進行中 |
| **檔案變更** | `data/global-market/` (已建立), `data/international-market/`, `data/us-etf/`, `data/us-stock/`, `data/tw-etf/`, `data/tw-stock/`，`data/schema/v2.2-domain-separation.schema.json` | ✅ 已建立 |
| **程式變更** | 新建 `skills/data/v2_2_shared_writer.py`：共用 Upsert 寫入、跨月建立新檔、不覆蓋舊月份、原子性寫入、單一分類失敗隔離 | ⏳ 待建立 |
| **Workflow 變更** | 無（批次 A 不修改現有 workflow） | ⏳ 待確認 |
| **QA** | JSON 格式驗證、Schema 驗證、Upsert 不重複測試、跨月不覆蓋測試 | ⏳ 待執行 |
| **回復方式** | 刪除新建目錄與檔案，恢復 main 狀態 | ✅ 可執行 |
| **依賴及風險** | 無重複程式，不修改現有 workflow，不刪除舊資料 | ✅ 風險低 |

---

### 批次 B：六大領域資料接入及 GitHub Actions 寫入切換

| 項目 | 內容 | 狀態 |
|------|------|------|
| **目標** | 將各領域資料接入新架構，調整 GitHub Actions 寫入目標 | ⏳ 待啟動 |
| **P1 global-market** | 參考 PR #208 (HEAD 7c0e56f14)，qa-gate 已 pass。indices (21 筆)、macro (8 個 key) 已遷移。sentiment、economics 預留空。 | ✅ 已建立 |
| **P2 international-market** | 盤點現有市場、代碼、來源、資料欄位及更新頻率。indices.json 中的 8 個國際 ETF 需分離為 international-etfs。 | ⏳ 待盤點 |
| **P3 us-etf** | 盤點 data/us/us-etfs.json (120 筆 ETF)，建立 us-etf-info.json、us-etf-market-YYYY-MM.json、us-etf-holdings-YYYY-MM.json、us-etf-corporate-YYYY-MM.json | ⏳ 待盤點 |
| **P4 us-stock** | 盤點 data/us/us-stocks.json (527 筆股票)，建立 us-stock-info.json、us-stock-market-YYYY-MM.json、us-stock-financial-YYYY-MM.json、us-stock-corporate-YYYY-MM.json | ⏳ 待盤點 |
| **P5 tw-etf** | 盤點 etf-meta.json (375)、etf-holdings.json (372)、tw-etf-meta.json (373) 等，建立 tw-etf-info.json 等 | ⏳ 待盤點 |
| **P6 tw-stock** | 盤點 stocks.json (1468)、kline/ (1468)、prices/tw/ (16 個年份)、history/ (334 個快照)，建立 tw-stock-info.json 等 | ⏳ 待盤點 |
| **Workflow 變更** | 調整 daily-update.yml 的各 job，使新架構成為未來資料更新的正式寫入目標。不允許舊、新 workflow 同時寫入同一筆資料。 | ⏳ 待調整 |
| **QA** | 各領域獨立執行 QA，test_known_errors.py 不得出現新增失敗 | ⏳ 待執行 |
| **回復方式** | 回退舊 workflow 寫入目標，保留舊資料不變 | ✅ 可執行 |
| **依賴及風險** | 風險中：需確認不造成雙重寫入 | ⚠️ 需審慎 |

---

### 批次 C：網站讀取相容性及新架構整體驗收

| 項目 | 內容 | 狀態 |
|------|------|------|
| **目標** | 調整 data-client.js 等前端程式，優先讀取新架構，舊資料回退相容 | ⏳ 待啟動 |
| **前端讀取** | data-client.js indices()、macro() 已修正支援 v2.2。需新增 sentiment()、economics()。 | ⏳ 部分完成 |
| **網站相容性** | 新資料優先讀取新架構，尚未遷移的歷史資料由舊架構補足。新舊資料合併時避免重複日期及重複代碼。 | ⏳ 待測試 |
| **Workflow 變更** | 無（批次 C 不修改 workflow） | ✅ 不適用 |
| **QA** | 整體 QA 驗收，qa_gate.py --gate ALLOW DEPLOY，GitHub Actions 實際通過 | ⏳ 待執行 |
| **回復方式** | 前端回退舊 indices.json 讀取邏輯 | ✅ 可執行 |
| **依賴及風險** | 風險中：前端讀取失敗可能導致資料顯示問題 | ⚠️ 需測試 |

---

### 批次 D：舊資料分批遷移

| 項目 | 內容 | 狀態 |
|------|------|------|
| **目標** | 逐步將舊架構歷史資料遷移至新架構 | ⏳ 待啟動 |
| **遷移順序** | 依資料量、風險、依賴程度及來源可用性調整，不必硬性依 P1 至 P6 順序 | ⏳ 待決定 |
| **遷移步驟** | 1. 確認舊資料來源；2. 記錄原始筆數及日期範圍；3. 搬移至新架構；4. 比對筆數、代碼、日期、欄位及來源；5. 檢查重複資料；6. 執行 Upsert 及重跑測試；7. 確認不影響新資料的每日更新；8. 記錄完成/partial/deferred/failed；9. 保留可重跑的遷移方式；10. 驗收通過後才標記完成 | ⏳ 待執行 |
| **Workflow 變更** | 無（批次 D 是離線遷移，不修改 workflow） | ✅ 不適用 |
| **QA** | 各批遷移後執行 QA，比對新舊資料一致性 | ⏳ 待執行 |
| **回復方式** | 遷移失敗時回退舊資料，新架構繼續使用空結構 | ✅ 可執行 |
| **依賴及風險** | 風險高：大量歷史資料遷移可能造成資料遺失或重複 | ⚠️ 需嚴格驗收 |

---

### 批次 E：舊架構退場評估

| 項目 | 內容 | 狀態 |
|------|------|------|
| **目標** | 評估並執行舊架構退場 | ⏳ 待啟動 |
| **前置條件** | 新舊資料完整比對通過、程式已切換至新資料、網站及相關功能驗證通過、QA 全部通過、使用者人工驗收通過 | ⏳ 待達成 |
| **退場步驟** | 1. 停止舊架構寫入；2. 保留舊資料作為唯讀相容入口；3. 評估是否可刪除舊程式；4. 更新文件 | ⏳ 待執行 |
| **Workflow 變更** | 移除或停用舊 workflow job | ⏳ 待決定 |
| **QA** | 最終 QA 驗收 | ⏳ 待執行 |
| **回復方式** | 重新啟用舊架構寫入 | ✅ 可執行 |
| **依賴及風險** | 風險高：退場後可能無法回退 | 🔴 需人工核准 |

---

## 各批次交付要求

每一批完成後必須提供：

| 項目 | 內容 |
|------|------|
| 變更檔案及 commit SHA | 列出所有變更檔案及對應的 commit SHA |
| 資料結構及新舊資料差異 | 比對新舊資料結構差異及資料量差異 |
| Actions 實際結果 | GitHub Actions 實際執行結果，不可僅提供本地測試 |
| QA 完整結果 | 測試範圍、實際結果及失敗明細，不得只提供 PASS 數字 |
| 風險及回復方式 | 列出風險項目及對應的回復方式 |
| PR 狀態 | 保持 Draft，停止並等待人工審核 |

---

## 停止及核准條件

| 條件 | 說明 |
|------|------|
| 不修改 main | 所有變更僅在 feature 分支上 |
| 不合併 PR | 所有 PR 預設 Draft，等待人工核准 |
| 不 force-push | 禁止 force-push |
| 未驗收不刪除舊資料 | 舊資料在新架構驗收前全部保留 |
| 未驗收不停止舊讀取入口 | 舊讀取入口在新架構驗收前全部保留 |
| 未完成不標記 complete | 尚未接入的資料來源不得標記為 complete |
| 每批完成後停止 | 每一批完成後提供交付報告，等待人工審核 |

---

## 風險及回復方式總覽

| 風險項目 | 風險等級 | 回復方式 |
|---------|---------|---------|
| 雙重寫入（舊、新 workflow 同時寫入） | 中 | 停止新 workflow 寫入，回退舊 workflow |
| 資料遺失（遷移過程） | 高 | 從舊資料重新遷移，保留舊資料不刪除 |
| 前端讀取失敗 | 中 | 前端回退舊 indices.json 讀取邏輯 |
| QA 退化 | 中 | 回退至上一個通過 QA 的版本 |
| 舊架構退場後無法回退 | 高 | 退場前保留舊架構程式及資料，可重新啟用 |

---

## 停止條件

批次 A 完成後：

- ✅ 六大目錄已建立
- ✅ Schema 已建立 (data/schema/v2.2-domain-separation.schema.json)
- ✅ info.json 檔案已建立 (6 個領域)
- ✅ global-market 月份檔案已建立 (4 個，來自 PR #208)
- ⏳ 共用讀寫基礎代碼 (skills/data/v2_2_shared_writer.py) 待建立

**批次 A 完成後停止，等待人工審核。** 不開始批次 B。

---

## 當前進度摘要

| 批次 | 項目 | 狀態 |
|------|------|------|
| A | 六大目錄 | ✅ 已建立 |
| A | Schema 定義 | ✅ 已建立 (v2.2-domain-separation.schema.json) |
| A | info.json 固定基本資料 | ✅ 已建立 (6 個領域) |
| A | global-market 月份檔案 | ✅ 已建立 (PR #208, HEAD 7c0e56f14) |
| A | 共用讀寫基礎代碼 | ⏳ 待建立 |
| B | 六大領域資料接入 | ⏳ 待啟動 |
| B | GitHub Actions 寫入切換 | ⏳ 待啟動 |
| C | 網站讀取相容性 | ⏳ 待啟動 |
| D | 舊資料分批遷移 | ⏳ 待啟動 |
| E | 舊架構退場評估 | ⏳ 待啟動 |

等待人工審核批次 A。◕‿◕

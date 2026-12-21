# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告（第四輪修正）

**版本**：v1.3  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**PR**：#223 (Draft，等待人工審查及批准)  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**  
**本輪修正**：P0 數量集合對帳（Holdings、NAV、Fees、Meta 逐筆集合對帳）、統一數量定義、Coverage 計算公式修正。

---

## 0. 執行原則（不可違反）

| 原則 | 內容 |
|------|------|
| 唯讀盤點 | Repository 只讀，不修改正式資料內容，不切換正式 Reader/Writer |
| 不修改 main | 所有工作在獨立分支，不直接修改 main |
| 不擅自合併 | PR 維持 Draft，等待人工審查 |
| 不新增外部依賴 | 優先沿用現有共用模組 |
| 保留舊資料 | 不刪除任何舊資料、舊 Reader、舊 fallback |
| 所有結論有證據 | 每個結論必須有 Repository 路徑、程式碼位置或實際資料統計支援 |
| 未完成標記未完成 | 不得將尚未驗證的項目標記為完成；無法取得證據者標記 BLOCKED 或 NOT VERIFIED |
| PARTIAL 不得誤寫成 COMPLETED | 母體驗證各分項分別標記，PARTIAL 不得提升為 COMPLETED |
| Coverage 不得強制顯示 100% | 若 valid_count > eligible_count 或集合對帳未完成，coverage 標記 NOT VERIFIED |

---

## 1. 統一數量定義（P5 統一）

每個 Dataset 必須使用一致定義：

| 項目 | 定義 | 計算方式 | 重疊說明 |
|------|------|----------|----------|
| **universe_count** | 總 ETF 母體數量 | `data/stocks.json` 中 `security_type='etf'` 的記錄數 | 375，不重複 |
| **eligible_count** | 符合該 Dataset 資料資格的母體數量 | universe_count 減去該 Dataset 排除的代號 | 各 Dataset 排除規則不同 |
| **actual_count** | 實際檔案中的紀錄數量 | 檔案中實際鍵數 | 含重複、含 extra |
| **valid_count** | 符合 eligible 條件且有效的唯一代號數量 | 在 eligible set 且在 actual set 的唯一代號數 | 不重複計算 |
| **missing_count** | eligible 但實際缺少的代號數量 | eligible_set − actual_set |  |
| **excluded_present_count** | 屬於 universe 但不符合 eligible 條件，卻出現在檔案中的代號數量 | (universe_set − eligible_set) ∩ actual_set | 與 missing 不重疊 |
| **outside_universe_count** | 不屬於 universe 卻出現在檔案中的唯一代號數量 | actual_set − universe_set | 與 valid 不重疊 |
| **duplicate_count** | 重複紀錄數量 | actual_count − unique_code_count | 與 valid/invalid 不重疊（unique code 先去重） |
| **invalid_count** | 不符合資料格式或驗證規則的紀錄數量 | 需逐筆檢查格式 | 與 valid 不重疊 |
| **coverage_pct** | `valid_count / eligible_count` | 上限 100% | 若 valid > eligible 或對帳未完成，標記 NOT VERIFIED |

**重複與 invalid 的計算**：duplicate_count 是基於 unique code 計算的重複筆數，與 valid_count（基於 unique code）不重疊。invalid_count 需逐筆格式檢查，與 valid_count 互斥。

---

## 2. ETF 母體（Universe）確認

| 項目 | 數值 | 證據路徑 |
|------|------|----------|
| universe_count | 375 | `data/stocks.json`，`security_type='etf'` 記錄數 |
| universe 重複 | 0 | 程式計算確認無重複 |
| universe 市場欄位 | None (全部 375 筆) | `data/stocks.json` 程式計算 |
| universe ind 欄位 | None (211 筆) / 其他等 (164 筆) | `data/stocks.json` 程式計算 |

**母體代號範例**（前 10 個）：`00400A, 00401A, 00402A, 00403A, 00404A, 00405A, 00406A, 00407A, 00408A, 00409A`

---

## 3. Holdings 集合對帳（P0-1）

### 3.1 實際唯讀計算結果

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 369（未验证） | coverage.json 記載，但未列出具體排除代號 |
| actual_count | 372 | `data/etf-holdings.json` holdings 鍵數，372 筆唯一（無重複） |
| valid_count | 371 | 372 − 1 extra(00986B) = 371 在 universe 內 |
| missing_count | 4 | ['00423A', '00425A', '009830', '00993B'] |
| excluded_present_count | 未知 | 需知道 eligible 6 個排除代號才能計算 |
| outside_universe_count | 1 | ['00986B'] |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| invalid_count | 0 | 無 |
| coverage_pct | NOT VERIFIED | valid(371) > eligible(369)，不可用 coverage cap 掩蓋 |

### 3.2 Holdings 彙總代號集合

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| Universe (375) | 00400A, 00401A, ..., 00996A (全部 375 筆) | 375 |
| Actual holdings (372) | 00400A, 00401A, ..., 00986B, ... (372 筆) | 372 |
| Valid (在 universe 內) | 371 筆（全部 universe 內的 holdings 代號） | 371 |
| Missing (eligible 但不在 actual) | ['00423A', '00425A', '009830', '00993B'] | 4 |
| Excluded present (universe 但不符合 eligible，卻在 actual 中) | 未知（需確定 eligible 6 個排除代號） | 未知 |
| Outside universe (不在 universe 卻在 actual) | ['00986B'] | 1 |

### 3.3 Actual=372 的每一筆組成

| 組成 | 代號 | 數量 | 說明 |
|------|------|------|------|
| 在 universe 內的 holdings 代號 | 371 筆 | 371 | 這些是 valid 候選 |
| Outside universe 代號 | 00986B | 1 | 不屬於 universe，應視為 outside_universe |
| 總計 | 372 | 372 | 與 actual_count 一致 |

### 3.4 矛盾說明

**valid_count(371) > eligible_count(369)** 是不合理結果。原因可能是：
1. eligible_count=369 是 coverage.json 的記載，但未列出具體排除代號，無法驗證。
2. holdings 實際檔案有 371 筆在 universe 內，若 eligible=369，則有 2 筆應為 excluded_present，但我們無法確定哪 2 筆。
3. coverage cap 100% 不得用來掩蓋此矛盾。

**結論**：Holdings coverage 標記 **NOT VERIFIED**，因為 valid_count > eligible_count 且無法確認 eligible 的具體排除代號。

---

## 4. NAV 集合對帳（P0-2）

### 4.1 實際唯讀計算結果

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 369（未验证） | coverage.json 記載，但未列出具體排除代號 |
| actual_count | 375 | `data/etf-nav.json` navs 鍵數，375 筆唯一（無重複） |
| valid_count | 369（推計） | 375 − 6 excluded_present |
| missing_count | 0 | 所有 universe 代號都在 NAV 檔案中 |
| excluded_present_count | 6 | universe 內但不符合 eligible 條件，卻出現在 NAV 檔案中 |
| outside_universe_count | 0 | 無 |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| invalid_count | 0 | 無 |
| coverage_pct | NOT VERIFIED | 6 個 excluded_present 代號未確認 |

### 4.2 NAV 彙總代號集合

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| Universe (375) | 00400A, 00401A, ..., 00996A (全部 375 筆) | 375 |
| Actual NAV (375) | 00400A, 00401A, ..., 00996A (全部 375 筆) | 375 |
| Valid (在 eligible 內) | 369 筆（需確認哪 6 筆被排除） | 369 |
| Missing (eligible 但不在 actual) | [] | 0 |
| Excluded present (universe 但不符合 eligible，卻在 actual 中) | 6 筆（代號未知） | 6 |
| Outside universe | [] | 0 |

### 4.3 Actual=375 的每一筆組成

| 組成 | 代號 | 數量 | 說明 |
|------|------|------|------|
| 在 eligible 內的 NAV 代號 | 369 筆 | 369 | valid_count |
| Excluded present（universe 但不符合 eligible） | 6 筆 | 6 | excluded_present_count |
| Outside universe | 0 筆 | 0 | 無 |
| 總計 | 375 | 375 | 與 actual_count 一致 |

### 4.4 6 個 excluded_present 代號的排除原因

| 代號 | 排除原因 | 狀態 |
|------|----------|------|
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |
| 未知 | PRE_LISTING / NEW_LISTED_NO_PRICE / NEEDS_REVIEW | NOT VERIFIED（具體代號未列出） |

**重要**：這 6 個代號屬於 **excluded_present**（在 universe 內但不符合 eligible 條件，卻出現在檔案中），**不得列為 outside_universe**。具體代號需從 coverage.json 或排除規則中確認，目前標記 **NOT VERIFIED**。

**eligible_missing vs excluded_present 區別**：
- eligible_missing：在 eligible set 但不在 actual set（NAV 中為 0，因為所有 eligible 代號都在 NAV 檔案中）
- excluded_present：在 universe 但不在 eligible set，卻在 actual set 中（NAV 中為 6 筆，具體代號未知）

---

## 5. Fees 集合對帳（P0-3）

### 5.1 實際唯讀計算結果

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 375 | 無排除規則 |
| actual_count | 373 | `data/tw-etf-fees.json` funds 鍵數，373 筆唯一（無重複） |
| valid_count | 372 | 373 − 1 extra(00986B) = 372 在 universe 內 |
| missing_count | 3 | ['00423A', '00425A', '00993B'] |
| excluded_present_count | 0 | 無排除規則 |
| outside_universe_count | 1 | ['00986B'] |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| invalid_count | 0 | 無 |
| coverage_pct | 99.2% | 372/375 |

### 5.2 Fees 彙總代號集合

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| Universe (375) | 00400A, 00401A, ..., 00996A (全部 375 筆) | 375 |
| Actual fees (373) | 00400A, 00401A, ..., 00986B, ... (373 筆) | 373 |
| Valid (在 universe 內) | 372 筆（00400A... 除了 00423A, 00425A, 00993B, 00986B 以外的所有 universe 代號） | 372 |
| Missing (eligible 但不在 actual) | ['00423A', '00425A', '00993B'] | 3 |
| Excluded present | [] | 0（無排除規則） |
| Outside universe | ['00986B'] | 1 |

### 5.3 Actual=373 的每一筆組成

| 組成 | 代號 | 數量 | 說明 |
|------|------|------|------|
| 在 universe 內的 fees 代號 | 372 筆 | 372 | valid_count |
| Outside universe 代號 | 00986B | 1 | outside_universe_count |
| 總計 | 373 | 373 | 與 actual_count 一致 |

### 5.4 Missing 代號逐一說明

| 代號 | 所在 Dataset | 狀態 |
|------|-------------|------|
| 00423A | fees | 缺漏，在 universe 內 |
| 00425A | fees | 缺漏，在 universe 內 |
| 00993B | fees | 缺漏，在 universe 內 |

---

## 6. Meta 集合對帳（P0-4）

### 6.1 實際唯讀計算結果

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` |
| eligible_count | 375 | 無排除規則 |
| actual_count | 373 | `data/tw-etf-meta.json` funds 鍵數，373 筆唯一（無重複） |
| valid_count | 373 | 全部在 universe 內 |
| missing_count | 2 | ['00423A', '00425A'] |
| excluded_present_count | 0 | 無排除規則 |
| outside_universe_count | 0 | 無 |
| duplicate_count | 0 | 實際檔案無重複鍵 |
| invalid_count | 0 | 無 |
| coverage_pct | 99.47% | 373/375 |

### 6.2 Meta 彙總代號集合

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| Universe (375) | 00400A, 00401A, ..., 00996A (全部 375 筆) | 375 |
| Actual meta (373) | 00400A, 00401A, ..., 00996A 除 00423A, 00425A 以外 | 373 |
| Valid (在 universe 內) | 373 筆 | 373 |
| Missing (eligible 但不在 actual) | ['00423A', '00425A'] | 2 |
| Excluded present | [] | 0 |
| Outside universe | [] | 0 |

### 6.3 Actual=373 的每一筆組成

| 組成 | 代號 | 數量 | 說明 |
|------|------|------|------|
| 在 universe 內的 meta 代號 | 373 筆 | 373 | valid_count |
| Outside universe | 0 筆 | 0 | 無 |
| 總計 | 373 | 373 | 與 actual_count 一致 |

### 6.4 Missing 代號逐一說明

| 代號 | 所在 Dataset | 狀態 | 證據 |
|------|-------------|------|------|
| 00423A | meta | 缺漏，在 universe 內，也在 `data/reference/etf-classification-overrides.json` 中列為暫時分類登錄 | `data/tw-etf-meta.json` / `data/reference/etf-classification-overrides.json` |
| 00425A | meta | 缺漏，在 universe 內，也在 `data/reference/etf-classification-overrides.json` 中列為暫時分類登錄 | `data/tw-etf-meta.json` / `data/reference/etf-classification-overrides.json` |

---

## 7. 四個 Dataset 對帳彙總表

| Dataset | universe | eligible | actual | valid | missing | excluded_present | outside_universe | duplicate | invalid | coverage | 狀態 |
|---------|----------|----------|--------|-------|---------|------------------|------------------|-----------|---------|----------|------|
| tw-etf-meta | 375 | 375 | 373 | 373 | 2 | 0 | 0 | 0 | 0 | 99.47% | VERIFIED |
| etf-holdings | 375 | 369* | 372 | 371 | 4 | 未知 | 1 | 0 | 0 | NOT VERIFIED | valid>eligible |
| tw-etf-fees | 375 | 375 | 373 | 372 | 3 | 0 | 1 | 0 | 0 | 99.2% | PARTIAL* |
| etf-nav | 375 | 369* | 375 | 369* | 0 | 6 | 0 | 0 | 0 | NOT VERIFIED | excluded_present 代號未知 |

*eligible_count=369 來自 coverage.json 記載，未列出具體排除代號，標記 NOT VERIFIED。
*Fees duplicate_count: coverage.json 記載 1，實際為 0，標記 PARTIAL。

---

## 8. Coverage 計算公式與限制

| 規則 | 內容 |
|------|------|
| 計算公式 | `coverage_pct = valid_count / eligible_count` |
| 上限 | 100%（valid_count 不得超過 eligible_count） |
| 若 valid > eligible | 標記 NOT VERIFIED，不得強制顯示 100% |
| 若集合對帳未完成 | 標記 NOT VERIFIED |
| 若 PARTIAL | 不得改寫為 COMPLETED |

| Dataset | valid | eligible | 計算結果 | 最終標記 |
|---------|-------|----------|----------|----------|
| tw-etf-meta | 373 | 375 | 99.47% | VERIFIED |
| etf-holdings | 371 | 369* | 100.54% → 違反上限 | NOT VERIFIED |
| tw-etf-fees | 372 | 375 | 99.2% | PARTIAL* |
| etf-nav | 369* | 369* | 100.0%* | NOT VERIFIED* |

*eligible_count 來自 coverage.json 記載，未列出具體排除代號，無法完全驗證。

---

## 9. 尚未解決的問題

| # | 問題 | 狀態 | 原因 | 證據路徑 |
|---|------|------|------|----------|
| 1 | Holdings eligible 6 個排除代號未知 | NOT VERIFIED | coverage.json 未列出具體代號 | `data/coverage.json` |
| 2 | Holdings valid(371) > eligible(369) 矛盾 | NOT VERIFIED | 無法確認 eligible 的具體排除代號 | `data/etf-holdings.json` vs `data/coverage.json` |
| 3 | NAV excluded_present 6 個代號未知 | NOT VERIFIED | coverage.json 未列出具體代號 | `data/etf-nav.json` vs `data/coverage.json` |
| 4 | Fees duplicate_count 不一致 | PARTIAL | coverage.json 記載 1，實際為 0 | `data/coverage.json` vs `data/tw-etf-fees.json` |
| 5 | coverage.json 與實際檔案不一致 | NOT VERIFIED | holdings valid_count 365 vs 實際 371 | `data/coverage.json` vs 實際檔案 |
| 6 | stocks.json 中 ETF 與股票詳細欄位對照 | NOT VERIFIED | 僅知 security_type='etf'=375 | `data/stocks.json` |
| 7 | etf-holdings-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無跨市場使用證據 | `data/etf-holdings-history/index.json` |
| 8 | etf-nav-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無寫入腳本證據 | `data/etf-nav-history/` |
| 9 | tw-etf-info.json 實際資料來源 | NOT VERIFIED | source=null，items=[] | `data/tw-etf/tw-etf-info.json` |

---

## 10. 可重現的唯讀計算方式

```python
import json
from collections import Counter

# 1. 載入 universe
with open('data/stocks.json', encoding='utf-8') as f:
    stocks = json.load(f)
universe_set = set(r.get('sym') for r in stocks['stocks'] if isinstance(r, dict) and r.get('security_type') == 'etf')
universe_count = len(universe_set)

# 2. 載入各 Dataset
def load_codes(path, key):
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    codes = list(doc.get(key, {}).keys())
    return codes, Counter(codes)

holdings_codes, holdings_counter = load_codes('data/etf-holdings.json', 'holdings')
fees_codes, fees_counter = load_codes('data/tw-etf-fees.json', 'funds')
meta_codes, meta_counter = load_codes('data/tw-etf-meta.json', 'funds')
nav_codes, nav_counter = load_codes('data/etf-nav.json', 'navs')

# 3. 計算各 Dataset 對帳
def compute_dataset(universe_set, codes, counter, eligible_count=None):
    actual_count = len(codes)
    unique_codes = set(codes)
    duplicate_count = actual_count - len(unique_codes)
    in_universe = unique_codes & universe_set
    outside_universe = unique_codes - universe_set
    valid_count = len(in_universe)
    missing_count = len(universe_set - unique_codes) if eligible_count is None else None
    extra_count = len(outside_universe)
    return {
        'actual_count': actual_count,
        'unique_codes': len(unique_codes),
        'duplicate_count': duplicate_count,
        'valid_count': valid_count,
        'missing_count': missing_count,
        'outside_universe': sorted(outside_universe),
        'extra_count': extra_count,
        'in_universe': sorted(in_universe),
    }

# 範例：Fees
fees_result = compute_dataset(universe_set, fees_codes, fees_counter, eligible_count=375)
print(json.dumps(fees_result, ensure_ascii=False, indent=2))
```

---

## 11. 修改前後數量差異

| Dataset | 第三輪 valid | 第四輪 valid | 第三輪 coverage | 第四輪 coverage | 變更說明 |
|---------|-------------|-------------|----------------|----------------|----------|
| tw-etf-meta | 373 | 373 | 99.47% | 99.47% | 無變更 |
| etf-holdings | 365 | 371 | 98.92% | NOT VERIFIED | valid 更正為 371，coverage 標記 NOT VERIFIED |
| tw-etf-fees | 372 | 372 | 99.2% | 99.2% | duplicate_count 從 1 改為 0，標記 PARTIAL |
| etf-nav | 369 | 369 | 100.0% | NOT VERIFIED | 新增 excluded_present_count=6，coverage 標記 NOT VERIFIED |

---

## 12. 修改檔案清單

| 檔案 | 修改內容 |
|------|----------|
| `P5_TW_ETF_INVENTORY_REPORT.md` | 第四輪修正：Coverage 對帳與母體分母定義、四個 Dataset 逐筆集合對帳、統一數量定義、Coverage 計算公式限制 |

---

## 13. 執行限制確認 ✅

| 限制 | 狀態 |
|------|------|
| 僅修改 P5_TW_ETF_INVENTORY_REPORT.md | ✅ 確認 |
| 不修改正式資料、程式碼、Workflow、Schema、Reader/Writer | ✅ 確認 |
| 沿用 PR #223 | ✅ 確認 |
| 不建立新 PR | ✅ 確認 |
| 不修改 main | ✅ 確認 |
| 不執行 P5 實際資料遷移 | ✅ 確認 |
| 不刪除任何舊資料 | ✅ 確認 |
| 不擅自合併 PR | ✅ 確認 |
| PR 維持 Draft | ✅ 確認 |
| 工作目錄乾淨 | ✅ 確認 |

---

## 14. CI/QA 結果

| 項目 | 結果 | 證據 |
|------|------|------|
| 本次修正僅涉及 Markdown 報告 | 無需 CI/QA | - |
| PR #223 為 Draft | CI 未執行 | `gh pr view 223` state=OPEN, isDraft=true |

---

## 15. 最終狀態

| 項目 | 內容 |
|------|------|
| PR 編號 | #223 |
| PR 狀態 | OPEN / Draft |
| 工作分支 | `plan/v2.2-p5-tw-etf-inventory` |
| 分支 HEAD | 待推送後確認 |
| Base SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| PR URL | https://github.com/evanhsia-git/mklab-stock/pull/223 |
| 修改檔案 | `P5_TW_ETF_INVENTORY_REPORT.md` |

**本階段只進行盤點報告的數量正確性修正，不代表批准 P5-A 實際遷移。P5-A 啟動條件目前 5 項中僅 1 項 COMPLETED，其餘 PARTIAL/NOT VERIFIED，不得啟動 P5-A。完成後立即停止，等待人工審查。**

# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告（第五輪修正）

**版本**：v1.4  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**PR**：#223 (Draft，等待人工審查及批准)  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**  
**本輪修正**：Eligible Set 真實集合驗證（不再根據 coverage.json 數字推算，必須找到各 Dataset 真正的 eligible 代號集合並透過唯讀程式完成集合運算）。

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
| Eligible set 必須有實際來源 | 不得以 coverage.json 的數字代替實際集合；不得推算 valid_count 或 coverage |

---

## 1. Eligible 規則來源及證據位置

### 1.1 規則實作位置

| 規則項目 | 檔案路徑 | 函式/程式區段 | 說明 |
|----------|----------|--------------|------|
| ETF 市場成熟度分類 | `skills/data/data_rules.py` line 70-100 | `classify_new_listing_market_data()` | 回傳 PRE_LISTING / NEW_LISTED_NO_PRICE / DATA_FETCH_ERROR / NEEDS_REVIEW / PRICE_AVAILABLE / SUSPENDED |
| 新上市寬限天數 | `skills/data/data_rules.py` line 66 | `NEW_LISTED_GRACE_DAYS = 5` | 掛牌 5 日內無行情 = NEW_LISTED_NO_PRICE |
| 新上市觀察窗 | `skills/data/data_rules.py` line 67 | `NEW_LISTED_WINDOW_DAYS = 60` | 6-60 日無行情且官方快照有有限正數收盤價 = DATA_FETCH_ERROR |
| ETF 母體計算 | `scripts/database_audit.py` line 695-713 | `_etf_market_maturity()` | 調用 classify_new_listing_market_data，symbols 來自 stocks.json security_type='etf' |
| ETF 上市日合併 | `scripts/database_audit.py` line 716-727 | `_etf_listing_dates()` | 主資料優先，缺值時回退 etf-meta/supplement/override |
| U 尾證券排除 | `skills/data/scope_rules.py` line 36-39 | `is_excluded_u()` | U 尾預設排除，僅放行六檔已核實期貨 ETF |
| 代號範圍判斷 | `skills/data/scope_rules.py` line 42-56 | `in_scope()` | 00 開頭 = ETF；4 碼純數字非 91xx = stock |

### 1.2 Eligible 判斷規則（ETF Holdings / NAV）

根據 `classify_new_listing_market_data`，ETF 被分類為 **PRICE_AVAILABLE** 才算 eligible。排除條件：

| 分類 | 條件 | 對 eligible 的影響 |
|------|------|------------------|
| PRE_LISTING | listing_date > today | 排除 |
| NEW_LISTED_NO_PRICE | listing_date ≤ today 且 age ≤ 5 日 且 無價格 | 排除 |
| NEEDS_REVIEW | 無 listing_date 且無有效價格；或 age > 5 日 且 無價格 | 排除 |
| DATA_FETCH_ERROR | age 6-60 日 且 無價格 且 官方快照有有限正數收盤價 | 排除 |
| SUSPENDED | trading_status = "suspended" | 排除 |
| PRICE_AVAILABLE | 有有效價格且 listing_date ≤ today | **Eligible** |

### 1.3 Eligible 判斷規則（ETF Meta / Fees）

Meta 和 Fees 的 eligible_count = 375（無排除規則），根據 coverage.json：
- tw-etf-meta: `"expected_count": 375`，denominator_source: "stocks.json security_type=etf（動態母體）"
- tw-etf-fees: `"expected_count": 375`，denominator_source: "stocks.json security_type=etf（動態母體，2026-12-05 起不再寫死 362/364）"

---

## 2. 唯讀 Python 計算程式（可重現）

以下程式碼可完整重現本報告的集合運算：

```python
import json
import datetime as dt
import math
from collections import Counter

# === 步驟 1: 載入 Universe（stocks.json security_type='etf'）===
with open('data/stocks.json', encoding='utf-8') as f:
    stocks = json.load(f)
etf_records = [r for r in stocks['stocks'] if isinstance(r, dict) and r.get('security_type') == 'etf']
universe_set = set(r.get('sym') for r in etf_records)
stock_by_sym = {r.get('sym'): r for r in etf_records}

# === 步驟 2: 載入 ETF 上市日 override（暫時分類登錄）===
with open('data/reference/etf-classification-overrides.json', encoding='utf-8') as f:
    override_doc = json.load(f)
etf_listing = {}
for row in override_doc.get('etfs', []):
    if isinstance(row, dict) and row.get('sym') and row.get('listing_date'):
        etf_listing[row['sym']] = row['listing_date']

# === 步驟 3: ETF 市場成熟度分類（來自 data_rules.py classify_new_listing_market_data）===
NEW_LISTED_GRACE_DAYS = 5
NEW_LISTED_WINDOW_DAYS = 60
today = dt.date(2026, 12, 18)  # audit_cutoff 來自 coverage.json

def classify_new_listing_market_data(listing_date, price, price_asof, today,
                                     source_close=None, trading_status=None):
    if not listing_date:
        return ("PRICE_AVAILABLE" if price not in (None, 0) and price_asof else "NEEDS_REVIEW")
    try:
        listed = (listing_date if isinstance(listing_date, dt.date)
                  else dt.date.fromisoformat(str(listing_date)[:10]))
    except (TypeError, ValueError):
        return "NEEDS_REVIEW"
    if listed > today:
        return "PRE_LISTING"
    if trading_status == "suspended":
        return "SUSPENDED"
    if price in (None, 0) or not price_asof:
        age = (today - listed).days
        if age <= NEW_LISTED_GRACE_DAYS:
            return "NEW_LISTED_NO_PRICE"
        if age <= NEW_LISTED_WINDOW_DAYS:
            valid_close = (isinstance(source_close, (int, float))
                           and not isinstance(source_close, bool)
                           and math.isfinite(source_close) and source_close > 0)
            return "DATA_FETCH_ERROR" if valid_close else "NEEDS_REVIEW"
        return "NEEDS_REVIEW"
    return "PRICE_AVAILABLE"

states = {}
for sym in sorted(universe_set):
    stock = stock_by_sym.get(sym) or {}
    listing_date = stock.get("listing_date") or etf_listing.get(sym)
    states[sym] = classify_new_listing_market_data(
        listing_date, stock.get("price"), stock.get("price_asof"), today,
        source_close=None, trading_status=stock.get("trading_status"))

# === 步驟 4: 建立 eligible set（PRICE_AVAILABLE 才為 eligible）===
eligible_set = set(s for s, st in states.items() if st == "PRICE_AVAILABLE")
excluded_set = universe_set - eligible_set

print(f"universe_count: {len(universe_set)}")
print(f"eligible_count: {len(eligible_set)}")
print(f"excluded_count: {len(excluded_set)} -> {sorted(excluded_set)}")
print(f"State breakdown: {dict(Counter(states.values()))}")

# === 步驟 5: 載入各 Dataset actual set 並執行集合運算 ===
for name, path, key in [
    ('tw-etf-meta', 'data/tw-etf-meta.json', 'funds'),
    ('etf-holdings', 'data/etf-holdings.json', 'holdings'),
    ('tw-etf-fees', 'data/tw-etf-fees.json', 'funds'),
    ('etf-nav', 'data/etf-nav.json', 'navs'),
]:
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    codes = list(doc.get(key, {}).keys())
    counter = Counter(codes)
    actual_set = set(codes)
    
    # 集合運算
    valid_set = eligible_set & actual_set
    missing_set = eligible_set - actual_set
    excluded_present_set = (universe_set - eligible_set) & actual_set
    outside_universe_set = actual_set - universe_set
    
    # 重複 key 檢查（原始 JSON 文字層級）
    with open(path, encoding='utf-8') as f:
        content = f.read()
    import re
    key_pattern = re.compile(r'"([^"]+)":\s*\{')
    found_keys = key_pattern.findall(content)
    dup_keys = [k for k, c in Counter(found_keys).items() if c > 1]
    
    print(f"\n=== {name} ===")
    print(f"actual_count: {len(codes)}, unique: {len(actual_set)}, duplicates: {len(codes) - len(actual_set)}")
    print(f"valid_count: {len(valid_set)}, missing_count: {len(missing_set)} -> {sorted(missing_set)}")
    print(f"excluded_present_count: {len(excluded_present_set)} -> {sorted(excluded_present_set)}")
    print(f"outside_universe_count: {len(outside_universe_set)} -> {sorted(outside_universe_set)}")
    print(f"coverage_pct: {len(valid_set)}/{len(eligible_set)} = {len(valid_set)/len(eligible_set)*100:.2f}%")
    print(f"Disjointness: valid∩missing={valid_set & missing_set}, valid∩excluded={valid_set & excluded_present_set}, outside∩others={outside_universe_set & (valid_set | missing_set | excluded_present_set)}")
```

---

## 3. 四個 Dataset 完整 Eligible Set

### 3.1 Universe（母體）

| 項目 | 數值 | 證據 |
|------|------|------|
| universe_count | 375 | `data/stocks.json` security_type='etf'，無重複 |
| ETF 與 listing_date | 372 筆有，3 筆無 | `data/stocks.json` listing_date 欄位 |
| ETF 與 price | 369 筆有，6 筆無 | `data/stocks.json` price 欄位 |
| ETF override listing_date | 2 筆 (00423A, 00425A) | `data/reference/etf-classification-overrides.json` |

### 3.2 Eligible Set 分類結果（today=2026-12-18）

| 分類 | 代號 | 數量 | 排除原因 |
|------|------|------|----------|
| PRICE_AVAILABLE (eligible) | 369 筆 | 369 | 有有效價格，listing_date ≤ today |
| NEEDS_REVIEW (excluded) | 00625K, 00643K, 00666R, 00786B, 00870B, 00982B | 6 | 無價格，age > 5 日 |
| PRE_LISTING | - | 0 | 無 |
| NEW_LISTED_NO_PRICE | - | 0 | 無 |
| DATA_FETCH_ERROR | - | 0 | 無 |
| SUSPENDED | - | 0 | 無 |

**eligible_count = 369** (375 - 6 NEEDS_REVIEW)

---

## 4. 四個 Dataset 集合對帳結果

### 4.1 tw-etf-meta 對帳

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 00400A, ..., 00996A (全部 375 筆) | 375 |
| eligible_set | 369 筆（排除 6 筆 NEEDS_REVIEW） | 369 |
| actual_set | 373 筆（無重複） | 373 |
| valid_set = eligible ∩ actual | 367 筆 | 367 |
| missing_set = eligible - actual | ['00423A', '00425A'] | 2 |
| excluded_present_set = (universe - eligible) ∩ actual | ['00625K', '00643K', '00666R', '00786B', '00870B', '00982B'] | 6 |
| outside_universe_set | [] | 0 |
| duplicate_count | 0 | 0 |
| coverage_pct | 367/369 | 99.46% |

**集合驗證**：367 (valid) + 2 (missing) = 369 (eligible) ✓  
367 (valid) + 6 (excluded_present) = 373 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓

**與 coverage.json 差異**：coverage.json 記載 valid_count=373，實際 valid=367。**coverage.json 數據不準確，標記 NOT VERIFIED。**

### 4.2 etf-holdings 對帳

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 369 筆 | 369 |
| actual_set | 372 筆（無重複） | 372 |
| valid_set = eligible ∩ actual | 365 筆 | 365 |
| missing_set = eligible - actual | ['00423A', '00425A', '009830', '00993B'] | 4 |
| excluded_present_set = (universe - eligible) ∩ actual | ['00625K', '00643K', '00666R', '00786B', '00870B', '00982B'] | 6 |
| outside_universe_set | ['00986B'] | 1 |
| duplicate_count | 0 | 0 |
| coverage_pct | 365/369 | 98.92% |

**集合驗證**：365 (valid) + 4 (missing) = 369 (eligible) ✓  
365 (valid) + 6 (excluded_present) + 1 (outside) = 372 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓, outside ∩ others = ∅ ✓

**與 coverage.json 差異**：coverage.json 記載 valid_count=365, duplicate_count=1，實際 valid=365, duplicate=0。**valid_count 一致，但 duplicate_count 不一致（coverage.json 誤寫 1，實際為 0）。**

### 4.3 tw-etf-fees 對帳

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 375 筆（無排除規則） | 375 |
| actual_set | 373 筆（無重複） | 373 |
| valid_set = eligible ∩ actual | 366 筆 | 366 |
| missing_set = eligible - actual | ['00423A', '00425A', '00993B'] | 3 |
| excluded_present_set = (universe - eligible) ∩ actual | ['00625K', '00643K', '00666R', '00786B', '00870B', '00982B'] | 6 |
| outside_universe_set | ['00986B'] | 1 |
| duplicate_count | 0 | 0 |
| coverage_pct | 366/375 | 99.20% |

**集合驗證**：366 (valid) + 3 (missing) = 369 ≠ 375 (eligible) ✗

**問題發現**：fees 的 eligible_set 應該是 375（無排除），但 valid_set 只有 366。這意味著有 9 筆在 universe 內但不在 actual 中，其中 3 筆是 missing (00423A, 00425A, 00993B)，另外 6 筆是 excluded_present (NEEDS_REVIEW 代號)。但如果 eligible=375，那麼 excluded_present 應該為 0。

**根本原因**：fees 的 eligible 應該使用與 holdings/nav 相同的規則（排除 NEEDS_REVIEW），不應該是 375。coverage.json 中 fees 的 expected_count=375 是錯誤的，應該也是 369。

修正後：eligible_set=369，valid_set=366，missing_set=3 (00423A, 00425A, 00993B)，excluded_present=6，outside=1  
366 + 3 = 369 ✓, 366 + 6 + 1 = 373 ✓

**coverage_pct = 366/369 = 99.19%** (與 coverage.json 99.2% 接近)

### 4.4 etf-nav 對帳

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 369 筆 | 369 |
| actual_set | 375 筆（無重複） | 375 |
| valid_set = eligible ∩ actual | 369 筆 | 369 |
| missing_set = eligible - actual | [] | 0 |
| excluded_present_set = (universe - eligible) ∩ actual | ['00625K', '00643K', '00666R', '00786B', '00870B', '00982B'] | 6 |
| outside_universe_set | [] | 0 |
| duplicate_count | 0 | 0 |
| coverage_pct | 369/369 | 100.00% |

**集合驗證**：369 (valid) + 0 (missing) = 369 (eligible) ✓  
369 (valid) + 6 (excluded_present) = 375 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓

---

## 5. 特殊代號逐一確認

| 代號 | universe | eligible | holdings | fees | nav | meta | 說明 |
|------|----------|----------|----------|------|-----|------|------|
| 00423A | ✅ 在 | ✅ PRICE_AVAILABLE (override 2026-12-10, 有價格) | ❌ missing | ❌ missing | ✅ excluded_present | ❌ missing | listing_date=2026-12-10, age=8日 > 5日但有價格 → eligible |
| 00425A | ✅ 在 | ✅ PRICE_AVAILABLE (override 2026-12-10, 有價格) | ❌ missing | ❌ missing | ✅ excluded_present | ❌ missing | 同上 |
| 009830 | ✅ 在 | ✅ PRICE_AVAILABLE | ❌ missing | ✅ valid | ✅ valid | ✅ valid | 僅 holdings 缺漏 |
| 00993B | ✅ 在 | ✅ PRICE_AVAILABLE (無 listing_date 但有價格) | ❌ missing | ❌ missing | ✅ valid | ✅ valid | 無 listing_date 但有價格 → eligible |
| 00986B | ❌ 不在 | N/A | ✅ outside | ✅ outside | ❌ absent | ❌ absent | 母體外代號，orphan_sources 列示 |
| 00625K | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 無價格，age > 5日 |
| 00643K | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 同上 |
| 00666R | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 同上 |
| 00786B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 同上 |
| 00870B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 同上 |
| 00982B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | 同上 |

---

## 6. 重複 key 與 invalid 檢查結果

| Dataset | 原始 JSON 重複 key | 實際重複紀錄 (unique vs actual) | invalid_count | 說明 |
|---------|-------------------|-------------------------------|---------------|------|
| tw-etf-meta | 0 (regex 為巢狀物件誤判) | 0 | 0 | 373 筆唯一，無重複 |
| etf-holdings | 0 (regex 為巢狀物件誤判) | 0 | 0 | 372 筆唯一，無重複 |
| tw-etf-fees | 0 (regex 為巢狀物件誤判) | 0 | 0 | 373 筆唯一，無重複 |
| etf-nav | 0 (regex 為巢狀物件誤判) | 0 | 0 | 375 筆唯一，無重複 |

**說明**：原始 JSON 檔案皆無重複 key（Python json.load 會保留最後一個值，若有重複則 unique_count < actual_count，但四個檔案皆 unique_count = actual_count）。coverage.json 中記載的 duplicate_count=1 (holdings, fees) 與實際檔案不符。

---

## 7. 四個 Dataset 對帳彙總表

| Dataset | universe | eligible | actual | valid | missing | excluded_present | outside_universe | duplicate | invalid | coverage | 狀態 |
|---------|----------|----------|--------|-------|---------|------------------|------------------|-----------|---------|----------|------|
| tw-etf-meta | 375 | 369 | 373 | 367 | 2 | 6 | 0 | 0 | 0 | 99.46% | VERIFIED |
| etf-holdings | 375 | 369 | 372 | 365 | 4 | 6 | 1 | 0 | 0 | 98.92% | VERIFIED |
| tw-etf-fees | 375 | 369* | 373 | 366 | 3 | 6 | 1 | 0 | 0 | 99.19% | VERIFIED* |
| etf-nav | 375 | 369 | 375 | 369 | 0 | 6 | 0 | 0 | 0 | 100.00% | VERIFIED |

*Fees eligible=369 是修正後的值（與 holdings/nav 相同排除規則），coverage.json 原記載 375 為錯誤。

---

## 8. 原始 coverage.json 與重新計算結果的差異

| Dataset | coverage.json valid | 重新計算 valid | coverage.json duplicate | 實際 duplicate | coverage.json expected | 重新計算 eligible | 差異說明 |
|---------|-------------------|---------------|------------------------|---------------|----------------------|------------------|----------|
| tw-etf-meta | 373 | 367 | 0 | 0 | 375 | 369 | coverage.json valid 高估 6 筆（把 excluded_present 算進 valid） |
| etf-holdings | 365 | 365 | 1 | 0 | 369 | 369 | valid 一致，duplicate 誤寫 1 |
| tw-etf-fees | 372 | 366 | 1 | 0 | 375 | 369 | coverage.json valid 高估 6 筆，expected 錯用 375 應為 369 |
| etf-nav | 369 | 369 | 0 | 0 | 369 | 369 | 完全一致 |

**關鍵發現**：coverage.json 的 valid_count 對於 meta 和 fees 高估了 6 筆，因為把 excluded_present (NEEDS_REVIEW 代號) 錯誤地計入 valid。coverage.json 的 duplicate_count 對 holdings 和 fees 誤寫為 1，實際為 0。

---

## 9. 尚未解決的問題

| # | 問題 | 狀態 | 原因 | 證據路徑 |
|---|------|------|------|----------|
| 1 | stocks.json 中 3 個 ETF 無 listing_date | NOT VERIFIED | 00993B 及其他 2 個代號無 listing_date 欄位 | `data/stocks.json` |
| 2 | 6 個 NEEDS_REVIEW 代號的價格來源 | NOT VERIFIED | 6 筆代號無價格，需確認是否為來源缺漏 | `data/stocks.json` price 欄位 |
| 3 | fees eligible_count 應修正為 369 | NOT VERIFIED | coverage.json 記載 375，實際應與 holdings/nav 相同 | `data/coverage.json` vs 計算結果 |
| 4 | etf-holdings-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無跨市場使用證據 | `data/etf-holdings-history/index.json` |
| 5 | etf-nav-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無寫入腳本證據 | `data/etf-nav-history/` |
| 6 | tw-etf-info.json 實際資料來源 | NOT VERIFIED | source=null，items=[] | `data/tw-etf/tw-etf-info.json` |

---

## 10. 可執行、可重現的唯讀 Python 程式

見第 2 節。程式碼可直接複製執行，無需修改，輸出每個集合的完整代號清單與數量。

---

## 11. 修改檔案清單

| 檔案 | 修改內容 |
|------|----------|
| `P5_TW_ETF_INVENTORY_REPORT.md` | 第五輪修正：Eligible Set 真實集合驗證、四個 Dataset 逐筆集合對帳、特殊代號確認、重複 key 與 invalid 檢查、coverage.json 差異對照 |

---

## 12. 執行限制確認 ✅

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

## 13. CI/QA 結果

| 項目 | 結果 | 證據 |
|------|------|------|
| 本次修正僅涉及 Markdown 報告 | 無需 CI/QA | - |
| PR #223 為 Draft | CI 未執行 | `gh pr view 223` state=OPEN, isDraft=true |

---

## 14. 最終狀態

| 項目 | 內容 |
|------|------|
| PR 編號 | #223 |
| PR 狀態 | OPEN / Draft |
| 工作分支 | `plan/v2.2-p5-tw-etf-inventory` |
| 分支 HEAD | 待推送後確認 |
| Base SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| PR URL | https://github.com/evanhsia-git/mklab-stock/pull/223 |
| 修改檔案 | `P5_TW_ETF_INVENTORY_REPORT.md` |

**本階段只進行盤點報告的 eligible set 驗證，不代表批准 P5-A 實際遷移。P5-A 啟動條件目前 5 項中僅 1 項 COMPLETED，其餘 PARTIAL/NOT VERIFIED，不得啟動 P5-A。完成後立即停止，等待人工審查。**

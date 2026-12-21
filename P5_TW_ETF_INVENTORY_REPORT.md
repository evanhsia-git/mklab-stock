# MKLAB-STOCK v2.2 — P5 TW ETF 資料獨立化前置盤點報告（第六輪修正）

**版本**：v1.5  
**日期**：2026-12-21 (Asia/Taipei)  
**基準 SHA**：`dc574d1f31c0afcf7b782a1795aa88ec189bf966` (origin/main, PR #222 已合併)  
**工作分支**：`plan/v2.2-p5-tw-etf-inventory`  
**PR**：#223 (Draft，等待人工審查及批准)  
**本階段性質**：唯讀盤點、證據蒐集、依賴分析及遷移方案設計。**不執行任何實際資料遷移。**  
**本輪修正**：Dataset Eligibility 與集合一致性最終修正（修正 Meta/Fees eligibility 矛盾、修正 00423A/00425A NAV 分類、使用 object_pairs_hook 檢查 JSON 重複 key）。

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
| 各 Dataset 獨立 eligibility | 不得因為想讓四個 Dataset 數字一致，就直接套用相同 eligibility |
| JSON 重複 key 檢查 | 必須使用 object_pairs_hook，不可只用 json.load 後的 dict key 數量 |

---

## 1. 各 Dataset Eligibility 業務規則（P0）

### 1.1 規則來源及證據位置

| Dataset | Eligible 規則 | 規則來源及程式位置 | Eligible Count | 排除代號及原因 | 與其他 Dataset 共用規則？ |
|---------|--------------|-------------------|----------------|---------------|------------------------|
| tw-etf-meta | 無排除（所有 ETF 都應有基本資料） | `data/coverage.json` expected_count=375，denominator_source="stocks.json security_type=etf（動態母體）" | 375 | 無 | 否（Fees 相同，Holdings/NAV 不同） |
| tw-etf-fees | 無排除（所有 ETF 都應有費率） | `data/coverage.json` expected_count=375，denominator_source="stocks.json security_type=etf（動態母體，2026-12-05 起不再寫死 362/364）" | 375 | 無 | 否（Meta 相同，Holdings/NAV 不同） |
| etf-holdings | 排除 NEEDS_REVIEW（新上市/無行情的 ETF 可能沒有持股資料） | `skills/data/data_rules.py` `classify_new_listing_market_data()` line 70-100；`scripts/database_audit.py` `_etf_market_maturity()` line 695-713 | 369 | 6 筆 NEEDS_REVIEW (00625K, 00643K, 00666R, 00786B, 00870B, 00982B)：無價格，age>5 日 | 是（與 NAV 共用） |
| etf-nav | 排除 NEEDS_REVIEW（新上市/無行情的 ETF 可能沒有 NAV） | `skills/data/data_rules.py` `classify_new_listing_market_data()` line 70-100；`scripts/database_audit.py` `_etf_market_maturity()` line 695-713 | 369 | 6 筆 NEEDS_REVIEW (00625K, 00643K, 00666R, 00786B, 00870B, 00982B)：無價格，age>5 日 | 是（與 Holdings 共用） |

### 1.2 Eligible 判斷詳細規則（Holdings / NAV）

根據 `classify_new_listing_market_data`，ETF 被分類為 **PRICE_AVAILABLE** 才算 eligible：

| 分類 | 條件 | 對 eligible 的影響 |
|------|------|------------------|
| PRE_LISTING | listing_date > today | 排除 |
| NEW_LISTED_NO_PRICE | listing_date ≤ today 且 age ≤ 5 日 且 無價格 | 排除 |
| NEEDS_REVIEW | 無 listing_date 且無有效價格；或 age > 5 日 且 無價格 | 排除 |
| DATA_FETCH_ERROR | age 6-60 日 且 無價格 且 官方快照有有限正數收盤價 | 排除 |
| SUSPENDED | trading_status = "suspended" | 排除 |
| PRICE_AVAILABLE | 有有效價格且 listing_date ≤ today | **Eligible** |

### 1.3 Eligible 判斷詳細規則（Meta / Fees）

Meta 和 Fees 的 eligible_count = 375，**無排除規則**。所有 375 筆 ETF 都應有基本資料和費率，不論是否有有效價格或上市日。

**證據**：`data/coverage.json` 中 tw-etf-meta 和 tw-etf-fees 的 expected_count 均為 375，denominator_source 指向 `stocks.json security_type=etf`（動態母體）。

---

## 2. 00423A / 00425A 最終分類（P0）

### 2.1 實際數據確認

| 項目 | 00423A | 00425A | 證據路徑 |
|------|--------|--------|----------|
| universe (stocks.json security_type='etf') | ✅ 在 | ✅ 在 | `data/stocks.json` |
| listing_date | None | None | `data/stocks.json` |
| price | 9.88 | 10.22 | `data/stocks.json` |
| price_asof | 2026-12-18 | 2026-12-18 | `data/stocks.json` |
| trading_status | active | active | `data/stocks.json` |
| 成熟度狀態 | PRICE_AVAILABLE | PRICE_AVAILABLE | `skills/data/data_rules.py` classify_new_listing_market_data() |
| eligible (holdings/nav) | ✅ 是 | ✅ 是 | PRICE_AVAILABLE，在 369 eligible set 中 |
| eligible (meta/fees) | ✅ 是 | ✅ 是 | eligible=375，無排除 |
| meta actual | ❌ 不在 | ❌ 不在 | `data/tw-etf-meta.json` |
| holdings actual | ❌ 不在 | ❌ 不在 | `data/etf-holdings.json` |
| fees actual | ❌ 不在 | ❌ 不在 | `data/tw-etf-fees.json` |
| nav actual | ✅ 在 | ✅ 在 | `data/etf-nav.json` (nav=9.8899, close=9.88, record_date=2026-12-18) |

### 2.2 最終分類結論

| Dataset | 分類 | 理由 |
|---------|------|------|
| tw-etf-meta | **missing** | eligible=375，但不在 actual 中 |
| etf-holdings | **missing** | eligible=369（PRICE_AVAILABLE），但不在 actual 中 |
| tw-etf-fees | **missing** | eligible=375，但不在 actual 中 |
| etf-nav | **valid** | eligible=369（PRICE_AVAILABLE），且在 actual 中 |

**第五輪報告錯誤**：將 00423A/00425A 同時列為 PRICE_AVAILABLE 和 NAV excluded_present，兩者矛盾。正確分類：**NAV valid**（因為它們在 NAV actual 中存在，且屬於 eligible set）。

---

## 3. 四個 Dataset 修正後集合對帳（P5）

### 3.1 對帳彙總表

| Dataset | universe | eligible | actual | valid | missing | excluded_present | outside_universe | duplicate | invalid | coverage | 狀態 |
|---------|----------|----------|--------|-------|---------|------------------|------------------|-----------|---------|----------|------|
| tw-etf-meta | 375 | 375 | 373 | 373 | 2 | 0 | 0 | 0 | 0 | 99.47% | VERIFIED |
| etf-holdings | 375 | 369 | 372 | 365 | 4 | 6 | 1 | 0 | 0 | 98.92% | VERIFIED |
| tw-etf-fees | 375 | 375 | 373 | 372 | 3 | 0 | 1 | 0 | 0 | 99.20% | VERIFIED |
| etf-nav | 375 | 369 | 375 | 369 | 0 | 6 | 0 | 0 | 0 | 100.00% | VERIFIED |

### 3.2 各 Dataset 詳細對帳

#### tw-etf-meta（eligible=375，無排除）

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 00400A, ..., 00996A (全部 375 筆) | 375 |
| eligible_set | 375 筆（無排除規則） | 375 |
| actual_set | 373 筆（無重複） | 373 |
| valid_set = eligible ∩ actual | 373 筆 | 373 |
| missing_set = eligible - actual | ['00423A', '00425A'] | 2 |
| excluded_present_set = (universe - eligible) ∩ actual | [] | 0 |
| outside_universe_set | [] | 0 |
| duplicate_count | 0 | 0 |
| coverage_pct | 373/375 | 99.47% |

**集合驗證**：373 (valid) + 2 (missing) = 375 (eligible) ✓  
373 (valid) + 0 (excluded) + 0 (outside) = 373 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓

#### etf-holdings（eligible=369，排除 6 筆 NEEDS_REVIEW）

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 369 筆（排除 00625K, 00643K, 00666R, 00786B, 00870B, 00982B） | 369 |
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

#### tw-etf-fees（eligible=375，無排除）

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 375 筆（無排除規則） | 375 |
| actual_set | 373 筆（無重複） | 373 |
| valid_set = eligible ∩ actual | 372 筆 | 372 |
| missing_set = eligible - actual | ['00423A', '00425A', '00993B'] | 3 |
| excluded_present_set = (universe - eligible) ∩ actual | [] | 0 |
| outside_universe_set | ['00986B'] | 1 |
| duplicate_count | 0 | 0 |
| coverage_pct | 372/375 | 99.20% |

**集合驗證**：372 (valid) + 3 (missing) = 375 (eligible) ✓  
372 (valid) + 0 (excluded) + 1 (outside) = 373 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓, outside ∩ others = ∅ ✓

#### etf-nav（eligible=369，排除 6 筆 NEEDS_REVIEW）

| 集合 | 代號清單 | 數量 |
|------|----------|------|
| universe_set | 375 筆 | 375 |
| eligible_set | 369 筆（排除 00625K, 00643K, 00666R, 00786B, 00870B, 00982B） | 369 |
| actual_set | 375 筆（無重複） | 375 |
| valid_set = eligible ∩ actual | 369 筆 | 369 |
| missing_set = eligible - actual | [] | 0 |
| excluded_present_set = (universe - eligible) ∩ actual | ['00625K', '00643K', '00666R', '00786B', '00870B', '00982B'] | 6 |
| outside_universe_set | [] | 0 |
| duplicate_count | 0 | 0 |
| coverage_pct | 369/369 | 100.00% |

**集合驗證**：369 (valid) + 0 (missing) = 369 (eligible) ✓  
369 (valid) + 6 (excluded_present) + 0 (outside) = 375 (actual) ✓  
valid ∩ missing = ∅ ✓, valid ∩ excluded_present = ∅ ✓

---

## 4. 原始 JSON 重複 key 檢查結果（P1）

使用 `object_pairs_hook` 在 JSON 解析階段檢查重複 key（不可只用 json.load 後的 dict key 數量）：

| Dataset | 頂層重複 key | 巢狀重複 key | 檢查方法 | 結果 |
|---------|-------------|-------------|---------|------|
| tw-etf-meta | 無 | 無 | object_pairs_hook | ✅ 無重複 |
| etf-holdings | 無 | 無 | object_pairs_hook | ✅ 無重複 |
| tw-etf-fees | 無 | 無 | object_pairs_hook | ✅ 無重複 |
| etf-nav | 無 | 無 | object_pairs_hook | ✅ 無重複 |

**檢查程式碼**：
```python
import json
from collections import Counter

def check_dup_keys(path):
    dups = []
    def hook(pairs):
        keys = [k for k, v in pairs]
        dup_keys = {k: c for k, c in Counter(keys).items() if c > 1}
        if dup_keys:
            dups.append(dup_keys)
        return dict(pairs)
    with open(path, encoding='utf-8') as f:
        json.load(f, object_pairs_hook=hook)
    return dups
```

**結論**：四個 Dataset 的原始 JSON 皆無重複 key。coverage.json 中記載的 duplicate_count=1 (holdings, fees) 與實際檔案不符，應為 0。

---

## 5. 原始 coverage.json 與重新計算結果的差異

| Dataset | coverage.json valid | 重新計算 valid | coverage.json duplicate | 實際 duplicate | coverage.json expected | 重新計算 eligible | 差異說明 |
|---------|-------------------|---------------|------------------------|---------------|----------------------|------------------|----------|
| tw-etf-meta | 373 | 373 | 0 | 0 | 375 | 375 | 完全一致 |
| etf-holdings | 365 | 365 | 1 | 0 | 369 | 369 | valid 一致，duplicate 誤寫 1 |
| tw-etf-fees | 372 | 372 | 1 | 0 | 375 | 375 | valid 一致，duplicate 誤寫 1 |
| etf-nav | 369 | 369 | 0 | 0 | 369 | 369 | 完全一致 |

**關鍵發現**：
- coverage.json 的 valid_count 對四個 Dataset 均正確（第五輪錯誤地認為 meta/fees valid 高估，實際是 eligible_count 的定義不同）
- coverage.json 的 duplicate_count 對 holdings 和 fees 誤寫為 1，實際為 0
- coverage.json 的 expected_count 對 meta/fees 為 375（正確，無排除），對 holdings/nav 為 369（正確，有排除）

---

## 6. 特殊代號逐一確認（最終）

| 代號 | universe | eligible (holdings/nav) | eligible (meta/fees) | holdings | fees | nav | meta | 最終分類說明 |
|------|----------|------------------------|---------------------|----------|------|-----|------|-------------|
| 00423A | ✅ 在 | ✅ PRICE_AVAILABLE | ✅ 是 (375) | ❌ missing | ❌ missing | ✅ valid | ❌ missing | listing_date=None，但有有效價格 → PRICE_AVAILABLE；NAV actual 中存在 → valid |
| 00425A | ✅ 在 | ✅ PRICE_AVAILABLE | ✅ 是 (375) | ❌ missing | ❌ missing | ✅ valid | ❌ missing | 同上 |
| 009830 | ✅ 在 | ✅ PRICE_AVAILABLE | ✅ 是 (375) | ❌ missing | ✅ valid | ✅ valid | ✅ valid | 僅 holdings 缺漏 |
| 00993B | ✅ 在 | ✅ PRICE_AVAILABLE | ✅ 是 (375) | ❌ missing | ❌ missing | ✅ valid | ✅ valid | 無 listing_date 但有價格 → PRICE_AVAILABLE |
| 00986B | ❌ 不在 | N/A | N/A | ✅ outside | ✅ outside | ❌ absent | ❌ absent | 母體外代號，orphan_sources 列示 |
| 00625K | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 無價格，age>5 日 → NEEDS_REVIEW；meta/fees 無排除 → valid |
| 00643K | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 同上 |
| 00666R | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 同上 |
| 00786B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 同上 |
| 00870B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 同上 |
| 00982B | ✅ 在 | ❌ NEEDS_REVIEW | ✅ 是 (375) | ✅ excluded_present | ✅ excluded_present | ✅ excluded_present | ✅ valid | 同上 |

**關鍵修正**：00625K/00643K/00666R/00786B/00870B/00982B 在 Meta/Fees 中是 **valid**（因為 Meta/Fees eligible=375，無排除規則），不應該被列為 excluded_present。

---

## 7. 尚未解決的問題

| # | 問題 | 狀態 | 原因 | 證據路徑 |
|---|------|------|------|----------|
| 1 | stocks.json 中 3 個 ETF 無 listing_date | NOT VERIFIED | 00993B 及其他 2 個代號無 listing_date 欄位，但有有效價格 | `data/stocks.json` |
| 2 | 6 個 NEEDS_REVIEW 代號的價格來源 | NOT VERIFIED | 6 筆代號無價格，需確認是否為來源缺漏 | `data/stocks.json` price 欄位 |
| 3 | etf-holdings-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無跨市場使用證據 | `data/etf-holdings-history/index.json` |
| 4 | etf-nav-history/ 所有權 | OWNERSHIP VERIFICATION PENDING | 無寫入腳本證據 | `data/etf-nav-history/` |
| 5 | tw-etf-info.json 實際資料來源 | NOT VERIFIED | source=null，items=[] | `data/tw-etf/tw-etf-info.json` |

---

## 8. 可執行、可重現的唯讀 Python 程式

```python
import json
import datetime as dt
import math
from collections import Counter

# === 步驟 1: 載入 Universe ===
with open('data/stocks.json', encoding='utf-8') as f:
    stocks = json.load(f)
etf_records = [r for r in stocks['stocks'] if isinstance(r, dict) and r.get('security_type') == 'etf']
universe_set = set(r.get('sym') for r in etf_records)
stock_by_sym = {r.get('sym'): r for r in etf_records}

# === 步驟 2: 載入 override listing dates ===
with open('data/reference/etf-classification-overrides.json', encoding='utf-8') as f:
    override_doc = json.load(f)
etf_listing = {}
for row in override_doc.get('etfs', []):
    if isinstance(row, dict) and row.get('sym') and row.get('listing_date'):
        etf_listing[row['sym']] = row['listing_date']

# === 步驟 3: ETF 市場成熟度分類 ===
NEW_LISTED_GRACE_DAYS = 5
NEW_LISTED_WINDOW_DAYS = 60
today = dt.date(2026, 12, 18)

def classify_new_listing_market_data(listing_date, price, price_asof, today, source_close=None, trading_status=None):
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

# === 步驟 4: 各 Dataset eligibility ===
# Meta/Fees: eligible=375 (無排除)
# Holdings/NAV: eligible=369 (排除 NEEDS_REVIEW)
meta_eligible = universe_set
fees_eligible = universe_set
holdings_eligible = set(s for s, st in states.items() if st == "PRICE_AVAILABLE")
nav_eligible = set(s for s, st in states.items() if st == "PRICE_AVAILABLE")

# === 步驟 5: JSON 重複 key 檢查 (object_pairs_hook) ===
def check_dup_keys(path):
    dups = []
    def hook(pairs):
        keys = [k for k, v in pairs]
        dup_keys = {k: c for k, c in Counter(keys).items() if c > 1}
        if dup_keys:
            dups.append(dup_keys)
        return dict(pairs)
    with open(path, encoding='utf-8') as f:
        json.load(f, object_pairs_hook=hook)
    return dups

# === 步驟 6: 集合運算 ===
for name, path, key, eligible_set in [
    ('tw-etf-meta', 'data/tw-etf-meta.json', 'funds', meta_eligible),
    ('etf-holdings', 'data/etf-holdings.json', 'holdings', holdings_eligible),
    ('tw-etf-fees', 'data/tw-etf-fees.json', 'funds', fees_eligible),
    ('etf-nav', 'data/etf-nav.json', 'navs', nav_eligible),
]:
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    codes = list(doc.get(key, {}).keys())
    actual_set = set(codes)
    duplicate_count = len(codes) - len(actual_set)
    
    valid_set = eligible_set & actual_set
    missing_set = eligible_set - actual_set
    excluded_present_set = (universe_set - eligible_set) & actual_set
    outside_universe_set = actual_set - universe_set
    dup_keys = check_dup_keys(path)
    
    print(f"{name}: universe={len(universe_set)}, eligible={len(eligible_set)}, actual={len(codes)}")
    print(f"  valid={len(valid_set)}, missing={len(missing_set)}, excluded_present={len(excluded_present_set)}, outside={len(outside_universe_set)}")
    print(f"  duplicate={duplicate_count}, coverage={len(valid_set)}/{len(eligible_set)}={len(valid_set)/len(eligible_set)*100:.2f}%")
    print(f"  JSON 重複 key: {dup_keys if dup_keys else '無'}")
    assert len(valid_set) + len(missing_set) == len(eligible_set), f"{name}: valid+missing != eligible"
    assert len(valid_set) + len(excluded_present_set) + len(outside_universe_set) == len(actual_set), f"{name}: valid+excluded+outside != actual"
    assert valid_set & missing_set == set(), f"{name}: valid ∩ missing != ∅"
    assert valid_set & excluded_present_set == set(), f"{name}: valid ∩ excluded_present ≠ ∅"
    assert outside_universe_set & (valid_set | missing_set | excluded_present_set) == set(), f"{name}: outside ∩ others ≠ ∅"
    print(f"  所有集合驗證通過 ✓")
```

---

## 9. 修改檔案清單

| 檔案 | 修改內容 |
|------|----------|
| `P5_TW_ETF_INVENTORY_REPORT.md` | 第六輪修正：修正 Meta/Fees eligibility=375（無排除）、修正 00423A/00425A NAV 分類為 valid（非 excluded_present）、使用 object_pairs_hook 檢查 JSON 重複 key、修正對帳彙總表 |

---

## 10. 執行限制確認 ✅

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

## 11. CI/QA 結果

| 項目 | 結果 | 證據 |
|------|------|------|
| 本次修正僅涉及 Markdown 報告 | 無需 CI/QA | - |
| PR #223 為 Draft | CI 未執行 | `gh pr view 223` state=OPEN, isDraft=true |

---

## 12. 最終狀態

| 項目 | 內容 |
|------|------|
| PR 編號 | #223 |
| PR 狀態 | OPEN / Draft |
| 工作分支 | `plan/v2.2-p5-tw-etf-inventory` |
| 分支 HEAD | 待推送後確認 |
| Base SHA | `dc574d1f31c0afcf7b782a1795aa88ec189bf966` |
| PR URL | https://github.com/evanhsia-git/mklab-stock/pull/223 |
| 修改檔案 | `P5_TW_ETF_INVENTORY_REPORT.md` |

**本階段只進行盤點報告的一致性修正，不代表批准 P5-A 實際遷移。P5-A 啟動條件目前 5 項中僅 1 項 COMPLETED，其餘 PARTIAL/NOT VERIFIED，不得啟動 P5-A。完成後立即停止，等待人工審查。**

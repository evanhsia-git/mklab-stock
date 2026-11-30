# MKLAB-STOCK Phase 3B-1.1 全市場資料覆蓋率與遷移後複核報告（2026-11-29）

獨立唯讀稽核：不重新遷移、不修改正式資料。基準 HEAD：`30fd338e06f32c6486c9a9579bc99456fcfc2b80`（tracked 工作樹乾淨）。稽核工具：`tmp/p3b1_1_coverage.py`、`tmp/p3b1_1_git_capacity.py`（隔離目錄／clone 執行）。

## 1. 全市場資料覆蓋率（data/prices，18 檔 592,112 列）

### 標的構成（instrument_type 以可靠來源判定；無來源不填）

| 市場 | stock | ETF | 判定來源 |
|------|-------|-----|----------|
| TW | 1,088 | 362 | stocks.json security_type（stock/etf/bond_etf 等，100% 可判定） |
| US | 531 | 120 | us-stocks.json 股票池 ∩ us-etfs.json ETF 清單（100% 可判定） |
| **合計** | **1,619** | **482** | 2,101 標的、無 unknown |

### 各年度資料筆數與不重複標的數

| 年度 | TW records | TW symbols | US records | US symbols |
|------|-----------|-----------|-----------|-----------|
| 2011~2018 | 229~246/年 | 1 | — | — |
| 2019~2024 | 305→1,742 | 2→8 | — | — |
| 2025 | 130,910 | 1,273 | 14,789 | 643 |
| 2026 | 290,235 | 1,450 | 147,245 | 651 |

### 歷史起始日期分布

- **107 個不同起始日**；最大宗 **1,222 個標的始於 2025-08-01**（kline 2025-08 大回補）、2,101 標的全部有資料（無資料標的＝0）。
- 早期年度（2011~2024）僅少數早期建置檔有歷史（1~8 標的/年）——**來源（kline）本身如此，非遷移缺漏**；3B-1 逐筆比對已證明來源列＝輸出列（430,078／162,034 全數到齊）。

## 2. 台股成交量缺失調查（430,078 列）

| 項目 | 列數 | 佔比 |
|------|------|------|
| volume null | **427,419** | **99.38%** |
| volume non-null | 2,659 | 0.62% |

### 來源區分（第 3.4 節要求）

| 來源形態 | 列數 |
|----------|------|
| 來源（kline）**原本就沒有 volume 欄位**（5 欄列） | **427,419** |
| 來源有欄位但值為 null | **0** |
| 來源有欄位且有值（6 欄列） | 2,659 |

→ 缺失 **100% 源自 kline 來源本身無 volume 欄位**，非遷移過程造成；新資料庫以 null 忠實表示（不補 0）。

### 缺失比例最高標的（TOP 10 全為 100% 缺失）

`006201、00858、00877、00886、00887、00888、00889、00891、00892、00893B`（全部僅 5 欄列來源）——完整清單見 `tmp/p3b1_1_coverage.json`。

### 既有來源可補性研究（只研究，不補抓、不改資料）

- **417,227 列（99.38% 缺失中的 97.6%）可從既有 history 快照補 volume**：322 個全市場快照（2025-08-01~2026-11-27）含完整 volume，且 3A 已交叉驗證 kline/history 的 OHLC 完全一致——若未來決定補 volume，**不需任何新抓取**，純本地合併即可（schema columns 不變，volume 由 null 轉實值）。
- 其餘 10,192 列（2025-08 之前）目前無既有來源可補（保持 null）。
- **本階段未執行補值**（屬資料變更，需另行批准）。

## 3. 歷史覆蓋率（用實際來源日期，不假設每年 250 筆）

| 歷史跨度 | 標的數（span ≥ N 年） |
|----------|----------------------|
| ≥1 年 | 2,101（100%） |
| ≥3 年 | 8 |
| ≥5 年 | 6 |
| ≥10 年 | 1 |

- 每標的 1/3/5/10 年/全部的實際日期範圍與筆數：見 `tmp/p3b1_1_coverage.json` `symbols` 明細（first_date/last_date/records/first_year/last_year 逐標的）。
- 狀態區分：**有資料** 2,101（100%）；**無資料** 0；**原始來源不完整**（2025-08 前全市場日線不存在於正式資料庫）＝已知事實；**新舊不一致**＝**0**（獨立抽查 20 檔 kline vs 新庫逐列逐欄，mismatch 0；3B-1 全量逐筆比對亦為 0）。

## 4. Git 容量實測（隔離 clone，未動正式 repo）

全部在隔離 clone（/tmp/p3b1_1_clone，測後已刪除）執行，正式 repo 未動。⚠️ 初測「遷移前 pack」因 clone 的 `origin/main` remote ref＋`main` branch 釘住遷移物件、`gc --prune=now` 無法清除而誤得 delta=0——**重測已刪除兩 ref＋reflog expire 後僅保留 678fd942 可達**，以下為修正後實測：

| 指標 | 實測值 |
|------|--------|
| 遷移前全史 pack（678fd942 可達，gc aggressive 後） | **64,290 KiB（62.8 MB）** |
| 遷移後全史 pack（HEAD，gc aggressive 後） | **72,447 KiB（70.7 MB）** |
| **首次全量遷移 pack 增量** | **8,157 KiB（8.0 MB）**——34.8 MB 工作目錄 blob 經 zlib＋delta 壓縮僅佔 8 MB（壓縮比 ~4.3x） |
| loose objects | gc 後 0（gc 前：每日模擬期間 ~8 個 objects/日、~8.2 MB/日累積） |
| workdir data/prices | 34.8 MB（18 檔） |

### 模擬每日 append（真實全市場實測——非 3B-0 的 22.6 KB 模型值）

- 方法：2,101 標的（TW 1,450＋US 651）× **5 個實際工作日**（2026-11-30~12-04）每日 append 一列 → commit → gc。
- **每日 diff 文字（未壓縮）：~55.3 MB/日**（每檔年度 JSON 追加一列的文字 diff）。
- **每日 loose 累積：~8.2 MB/日**（重寫的 2 個年度檔 blob＋tree＋commit）。
- **gc 後 pack 增量：37.8 KiB/交易日**（5 日平均實測，delta 壓縮）——與 3B-0 模擬模型 22.6 KB 同量級（標的數已增至 2,101）。
- 實務含義：Actions 每日 push 的網路傳輸量約數 MB（loose 新增為主），全年 pack 增量 ~9 MB（250 交易日 × 37.8 KiB）——**10 年 pack 額外 ~90 MB、20 年 ~180 MB**（外推，非實測），遠低於 GitHub 限制。

## 5. Manifest / QA 複核（第 6 節要求）

| 檢查 | 結果 |
|------|------|
| 18 entries 全部 provisional | ✅（status 集合＝{provisional}） |
| records/symbols/date_from/date_to 可重算 | ✅（check_manifest 自磁碟重算逐項比對通過） |
| SHA / size 正確 | ✅ |
| 無未登錄 JSON | ✅（白名單掃描 0 報錯） |
| provisional 不會被前端誤認 valid | ✅（實測：前端 HTML/JS **零引用** manifest.json——前端不讀 Manifest，資料有效狀態僅存在於 DB 工具層） |
| ALLOW DEPLOY 與資料有效狀態分開判定 | ✅（QA Gate verdict 判定的是品質規則/新鮮度/回歸；provisional→valid 晉升是 DB 層未來的獨立流程，兩者互不影響） |
| 前端是否讀 data/prices | ✅ 不讀（零引用——資料來源切換未發生） |

## 6. 問題清單與改善建議

1. **TW volume 缺失 99.38%**——建議 3B-2 以 history 快照合併補值（417,227 列、零新抓取、3A 交叉驗證背書），補後 records/SHA/manifest 同步更新；需另行批准。
2. **kline `fields` 欄數描述不一致（1,982 檔）**——建議修正 kline 產生器 fields 輸出（volume/adj_close 納入描述）。
3. **每日增量尚未接入正式班表**——data/prices 需在 kline 每日班後增量同步（append-day 已驗證；接入 Actions 需批准）。
4. **QA 預算（_BUDGETS）未含 data/prices**——建議加入年度檔大小預算監控。
5. **US volume 100% 有值**（162,034/162,034），TW/US 缺失差異純屬來源差異，無需處理。
6. amount 欄位：TW/US 來源皆無（amount_column_exists=false）——未來來源提供時 schema 需 append（columns 只能追加）。

## 7. 修改檔案與 commit

- 本階段新增：`docs/PHASE_3B_1_1_COVERAGE_AUDIT_REPORT.md`（本報告）＋稽核工具 `tmp/p3b1_1_coverage.py`、`tmp/p3b1_1_git_capacity.py`（untracked，獨立稽核工具）＋明細 `tmp/p3b1_1_coverage.json`、`tmp/p3b1_1_git_capacity.json`（untracked 產物）。
- **正式資料零修改**：data/prices/manifest 均未變動（唯讀稽核）。
- 本報告 commit：**見 git log（Phase 3B-1.1）**。

**本階段完成——不 push、不開始 3B-2，停止等待驗收。**

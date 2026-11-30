# MKLAB-STOCK JSON-ONLY MIGRATION — Phase 3A 小規模試遷移驗收報告（2026-11-29）

## 0. 結論

| 驗收條件 | 結果 |
|----------|------|
| 試遷移 10 檔全部逐筆比對完成 | ✅ 2,865 筆 × 全欄位，**0 差異** |
| 關鍵欄位差異為零 | ✅（含 null/0 保留、字串代碼、前導零、無重複日期、精度/單位不變） |
| Manifest 驗證通過 | ✅ 4 檔索引＋schema/SHA/路徑/QA 全過（試測 Manifest，正式 manifest.json 未動） |
| SHA-256 通過 | ✅ |
| 回退測試通過 | ✅ 七項異常情境 ALL_PASS |
| 正式資料未被破壞 | ✅ `git diff HEAD` 空（tracked 全零修改）；舊 history/kline/us-kline 原封 |
| Critical = 0 | ✅ |

**本地 commit，未 push；未進入 Phase 3B。**

## 1. 試遷移範圍與來源映射

| 市場 | 股票 | 來源 | 欄位 | 結果 |
|------|------|------|------|------|
| TW | 2330、2454、2308、2317、2885 | `data/history/*.json`（322 日快照，OHLCV 完整） | date,open,high,low,close,volume | tw/2025（104 日/檔）、tw/2026（218 日/檔） |
| US | AMZN、MSFT、AAPL、NVDA、**BRK-B** | `data/us/kline/*.json`（251 列，7 欄） | ＋adj_close（來源第 7 欄，yfinance 還原值，未調整口徑分離） | us/2025（23 日）、us/2026（228 日） |

- 任務書寫「BRK.B」：正式資料庫官方代碼為 **BRK-B**（`data/us/us-stocks.json` 531 檔與 kline 檔名一致），遷移採官方代碼，未擅自改寫。
- PE/PB/殖利率/industry 依 Phase 2 分類**不屬行情資料集**，本階段未遷移（valuations/master 為 Phase 3B 範圍）。
- `amount`：所有來源皆未提供，未遷移、未虛造。

### 來源結構陷阱（遷移時已處理並記錄）

1. **history 檔名 vs trade_date**：322 檔中混合兩種 `trade_date` 格式（`20250801` 緊湊式與 `2025-08-01`），另 **1 檔（20261123.json）trade_date=null**。處理：以檔名正規化日期為準，並以 kline 同日 OHLC 吻合佐證（1,610 列交叉驗證 0 差異）。
2. **TW kline fields 宣告 5 欄但部分列 6 欄**（2026-11-20 起含 volume）：以 history（全期含 volume）為行情來源，kline 6 欄列的 volume 與 history 逐列比對一致。
3. **US kline 無 fields 宣告**：7 欄語意經含股息標的（T/VZ/MO：adj_close ≠ close）實證確認後映射。

## 2. 逐筆比對（獨立程式重讀來源 vs 已寫檔）

- 來源列數 **2,865**（TW 1,610 ＋ US 1,255）＝新檔列數 2,865；正向（遺失/欄位值）與反向（多出）雙向比對，**差異清單為空**。
- null／0 統計：來源與新檔均為 0（本 10 檔皆活躍標的、無缺失日）——不存在 null↔0 互換。
- 代碼：全部字串；TW 集合與來源 `stock_id` 字串完全一致（無前導零損耗）；US 集合含 BRK-B。
- 每檔內無重複日期、日期遞增、`year_scope` 全過；columns 與來源可用欄位一致（TW 6 欄、US 7 欄，欄序未變）。
- 數值精度：JSON 來回浮點逐值 `==` 相等（非近似），成交量單位原樣保留（股，來源口徑）。

## 3. 試測 Manifest（正式 data/manifest.json 未動）

`data/tmp/p3a/manifest.json`（build-manifest --root data/prices）：

| 檔 | records(註1) | size_bytes | sha256(前12) | year | status |
|----|------|-----------|--------------|------|--------|
| data/prices/tw/2025.json | 5 | 26,796 | 30700e8c2cfd | 2025 | provisional |
| data/prices/tw/2026.json | 5 | 56,470 | 97954ae26c09 | 2026 | provisional |
| data/prices/us/2025.json | 5 | 13,442 | b0ab83a5b36b | 2025 | provisional |
| data/prices/us/2026.json | 5 | 129,171 | 8d4c7cf633a7 | 2026 | provisional |

註1：records 目前沿用 Phase 2.1 語意＝檔內 sym 數（非列數）；列數如上節。status=provisional（完整 QA Gate 留待 Phase 3B 後晉升 valid）。

## 4. 異常及回退測試（隔離副本 data/tmp/p3a_anom/，測後已清除）

| # | 情境 | 結果 |
|---|------|------|
| 1 | 單一股票歷史行情修正 → 重建 manifest | ✅ 通過；修正未重建 → SHA 不一致被偵測 |
| 2 | 單一股票新增交易日 → 重建 | ✅ 通過 |
| 3 | 跨年度（2025 末 2025-12-31 → 2026 首 2026-01-02 連續；錯置年份偵測） | ✅ |
| 4 | SHA-256 不一致（位元組竄改） | ✅ 偵測 |
| 5 | Manifest 路徑不存在（刪檔） | ✅ 偵測；重建後一致 |
| 6 | Schema 驗證失敗（非法枚舉/列數不足/日期格式/volume 字串） | ✅ 全部 fail-loud |
| 7 | 遷移中斷（半截 .tmp）＋回退 | ✅ .tmp 未晉升正式檔；舊資料 checksum 全等 |

## 5. 容量補充：完整年度行情（⚠️ 模擬資料，結構同正式 schema、數值合成）

| 項目 | TW（1,300 檔 × 250 日 = 325,000 列） | US（650 檔 × 250 日 = 162,500 列） |
|------|------|------|
| 年度 JSON 大小 | **16.31 MB** | **8.16 MB** |
| 解析時間（5 次均/中位） | 700.3 / 685.9 ms | 404.4 / 320.1 ms |
| 記憶體（tracemalloc peak） | 109.3 MB | 54.7 MB |
| Git blob（=檔案原大小，實測 cat-file） | 17,099,676 B | 8,551,251 B |

30 天每日全市場 append 模擬（獨立 repo，31 commits＋gc）：avg commit 0.365s（max 0.985s）、每日 diff 文字 ~3.1 MB（JSON 單行特性，**儲存成本以 pack 為準**）、**gc 後 pack 全史僅 699 KiB**。

### 10/20 年推估（外推，非實測）

- 工作目錄：**~245 MB（10 年）/ ~489 MB（20 年）**（≈24.5 MB/年）
- Git pack：每交易日 ~22.6 KB → 每年 ~5.5 MB → **~55 MB（10 年）/ ~110 MB（20 年）**（delta 壓縮下實際應更低）
- 對照 GitHub 上限（repo/site 100 GB）：充足；Pages 頻寬 10 GB/月之評估見 JSON_DATABASE_CAPACITY_TEST.md。

## 6. 已知限制與 Phase 3B 建議

> **Phase 3B-0 已完成下列前置修正（2026-11-29，見 docs/PHASE_3B_0_PREPARATION_REPORT.md）**：
> ✅ 項目 1——`build-manifest --root data` 已恢復 DB_PREFIXES 目錄白名單（舊結構不入索引，未登錄偵測限白名單範圍）
> ✅ 項目 2——records 語意已定案為「資料列總數」，新增 symbols/date_from/date_to，checker 自磁碟重算比對，schema required 已更新

1. ~~`build-manifest --root data`（正式全庫）目前會索引 data/ 下所有 .json~~ → 已修復（3B-0）
2. ~~records 語意（sym 數 vs 列數）應在 Phase 3B 定案~~ → 已定案（3B-0）
3. 試遷移檔已位於正式目標 `data/prices/`（本地 commit 未 push）——批准 push 後將隨 repo 上線，唯前端不讀取該路徑、不影響現有服務。
4. 遷移/驗證腳本暫存 `tmp/p3a_*.py`（untracked），Phase 3B 全量遷移可直接擴充（1,300＋650 檔）復用；日期正規化改用 `skills/data/date_utils.py`（provenance＋fail-loud）。
5. 正式 history/kline 雙來源並存至 Phase 3B 全面遷移完成後，才依使用者指示處理舊資料（本階段零刪除）。

## 7. 變更清單（本地 commit，未 push）

- `data/prices/tw/2025.json`、`data/prices/tw/2026.json`、`data/prices/us/2025.json`、`data/prices/us/2026.json`（試遷移產出，真實資料）
- `data/tmp/p3a/manifest.json`（試測 Manifest）
- `docs/JSON_DATABASE_MIGRATION.md`（本報告）、`docs/JSON_DATABASE_CAPACITY_TEST.md`（容量補充）
- 未納入：`tmp/p3a_*.py`（工具，供 3B 重用）、正式 `data/manifest.json`（未動）

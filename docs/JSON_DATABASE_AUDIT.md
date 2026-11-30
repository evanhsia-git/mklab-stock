# JSON 資料庫盤點報告（Phase 1・唯讀）

> 基準 commit：db40001f（2026-11-29）。全站 2,704 tracked 檔、139.2MB，其中 **data/ 2,547 檔、134.5MB（96%）**。
> 本報告為 JSON-only 資料庫架構重整（A 方案：市場＋年度）的第一階段產出。**只盤點，未做任何破壞性修改。**

## 一、現有資料檔案總表

| 類別 | 路徑 | 檔數 | 容量 | 結構 | 來源 | 更新頻率 | 涵蓋 |
|---|---|---|---|---|---|---|---|
| 台股每日快照 | `data/history/YYYYMMDD.json` | 322 | 81.7MB | 11 欄×1,235~1,303 筆 | TWSE MI_INDEX＋TPEX | 每日 17:30 | 2025-08-01~2026-11-27 |
| 台股 K 線 | `data/kline/{sym}.json` | 1,450 | 16.2MB | fields[date,o,h,l,c]×322 根 | 由 history 派生 | 隨快照更新 | 2025-08-01~2026-11-27 |
| 當日快照 | `data/stocks.json` | 1 | 1.24MB | 1,450 檔×54 欄 | TWSE/TPEX/MOPS/FinMind | 每日 | 當日 |
| 美股 K 線 | `data/us/kline/{sym}.json` | 651 | 21.8MB | 8 欄×251 根 | yfinance | 每日增量 | 2025-11-28~2026-11-27（1 年） |
| 美股快照 | `data/us/us-stocks.json` | 1 | 448KB | 531 檔×28 欄 | yfinance＋SEC EDGAR | 每日 | 當日 |
| 美股 ETF | `data/us/us-etfs.json` | 1 | 55KB | 120 檔 | yfinance | 每日 | 當日 |
| 美股 EDGAR | `data/us/us-edgar.json` | 1 | 2.8MB | 財報原始 | SEC EDGAR | 每日 | 多期 |
| ETF meta | `data/etf-meta.json` | 1 | 142KB | 370 檔 | TWSE ETFortune＋人工 CSV | 每日 18:30（六日班） | — |
| ETF 持股 | `data/etf-holdings.json` | 1 | 642KB | 每檔 items | FUBON/YUANTA/CMONEY | 每日班次 | 最新月 |
| ETF 持股歷史 | `data/etf-holdings-history/2026-11.tsv` | 3 | 865KB | TSV | 同上 | 月檔 | 2026-09~11 |
| ETF 費率 | `data/etf-fees.csv` | 1 | 58KB | CSV | MoneyDJ＋官方 | 手動/批次 | — |
| ETF NAV | `data/etf-nav.json`＋`etf-nav-history/*.csv` | 13 | 107KB | 淨值歷史 | MoneyDJ＋官方 | 每日 | 2026-10~11 |
| ETF 其他 | etf-official/etf-shares/etf-classified/etf-source-urls/etf-supplement | 5 | 384KB | — | 官方/派生 | 班次 | — |
| 全球指數 | `data/indices.json`＋`twii-long.json`＋`global-history-2026/` | 3 | 365KB | — | TWSE BFIAMU/yfinance | 每日 | ~20 年（TWII） |
| 日摘要 | `data/digest/YYYYMMDD.json` | 56 | 126KB | 8 欄×5 節 | 派生 | 每日 | 2026-09-09~11-26 |
| 公司行為 | `data/corporate-actions*.json` | 3 | 30KB | 32 筆登記 | 人工＋偵測 | 事件驅動 | — |
| 官方原始 | `data/raw/official/` | 19 | 8.6MB | CSV/XLS/JSON | MOPS/TWSE/SOXX | 班次 | 最新期 |
| 財報 | `data/official-fundamentals.json` | 1 | 1.18MB | MOPS 資產負債/綜合損益 | MOPS openapi | 每季 | 多季 |
| 加值市場 | `data/market-extras.json` | 1 | 818KB | — | TWSE/其他 | 每日 | — |
| 基準 | `data/reference/`（交易日曆＋上市日期） | 2 | 131KB | — | yfinance代理＋TWSE | 半靜態 | 2024-12~2026-11 |
| 稽核 | coverage.json＋gaps.json | 2 | 25KB | — | database_audit.py | 每日 | — |
| 其他索引 | indices-config/industry-codes/index-holdings/index-proxy/history-repair-log/fetch-log | ~10 | ~500KB | — | 派生/設定 | 班次 | — |

**前端讀取面**：13 頁面經 `assets/js/data-client.js`（fetch 集中）＋`mklab-core.js` 讀取 stocks.json、etf-holdings.json、us-stocks.json、indices.json、digest 等。

## 二、重複資料（Phase 1 最重要的發現）

1. **台股行情雙份儲存**：`data/history/*.json`（每日快照，含 OHLCV＋PE/PB/殖利率/產業）與 `data/kline/*.json`（每檔時間序列，純 OHLC）**涵蓋完全相同的日期（2025-08-01~2026-11-27、322 天）**。OHLCV 部分是同一行情的兩份拷貝（快照式 vs 序列式）；history 多出的是**每日基本面欄位**（pe_ratio/pb_ratio/dividend_yield/industry）。
2. **stocks.json（54 欄）的行情欄位**（price/open/high/low/volume）與 history 最新一天、kline 尾根重疊——三份現值。
3. **美股同構**：`us/kline/*.json`（651 檔序列）＋`us-stocks.json`（當日快照 28 欄）——現值重疊，序列唯一。
4. `data/etf-holdings-history/*.tsv` 與 `etf-holdings.json` 為月檔與現值的正常雙軌（非重複）。

**A 方案正好統一此重複**：行情主體（OHLCV）以 `prices/{market}/YYYY.json`（columns 陣列式）為唯一來源；每日基本面（PE/PB/殖利率）拆到 `fundamentals/{market}/YYYY.json`；公司主檔（name/industry/上市日）進 `master/`。kline 派生檔在年度檔上線後可淘汰（前端改由年度檔切片）。

## 三、缺失資料（引用既有稽核，2026-11-27 audit_cutoff）

- coverage.json：23 條目（full 模式）；gaps.json：25 條目（confirmed/candidate 分級）
- 已定案缺口：金控財報 2881/2882/2887（待公告，fh 端點自動抓）、ETF 持股 3 檔（00419A/00420A/009833，VPS 不可達）、kline 實質覆蓋率 100%（27,502 全為官方未成交日）
- 台股快照標的完整率：平均 93.17%（11-27 為 91.61%，缺 122 檔分類完畢：ETF 118 為官方未成交常態）

## 四、可合併／可簡化項目

| 項目 | 現況 | 建議 |
|---|---|---|
| history＋kline | 1,772 檔、97.9MB，行情雙份 | **A 方案最大收益點**：prices/tw/2025.json＋2026.json（估 ~38MB/2 年）＋fundamentals 拆分後，原 1,772 檔可縮至 4 檔行情＋~6 檔基本面 |
| etf-* 群（8 檔） | meta/holdings/fees/nav/official/shares/classified/source-urls | 語意清晰、保留；holdings-history TSV 與 fees.csv 為非 JSON（Phase 1 不改，遷移時轉 JSON） |
| us/ 群 | kline 651 檔＋快照 2 檔 | prices/us/2025-2026.json＋master/——kline 淘汰 |
| digest/ | 56 檔日摘要 | 保留（獨立資料型態） |
| scripts/ 群 | 17 py（含 6 組 fetch/integrate/parse 成簇） | 評估成簇整合（Phase 10 評估已列）；**不因重整開發新爬蟲** |
| twii_kdata.js | 443KB 資料檔在 repo 根 | 遷移時歸位 data/ 或改由 manifest 索引 |

## 五、歷史資料量與 10~20 年容量估算

| 資料集 | 現況 | 10 年 | 20 年 |
|---|---|---|---|
| 台股每日快照 | 322 天＝81.7MB | 2,430 天 ≈ **565MB** | ≈ 1,130MB |
| 台股 K 線（每檔累計） | 322 根＝16.2MB | ≈ 54MB | ≈ 108MB |
| 美股 K 線（651 檔×1 年） | 21.8MB | ≈ 218MB | ≈ 436MB |
| 每年新增快照 | — | ≈ 56MB/年 | — |

- **JSON 實際儲存**（repo）：20 年 ≈ 1.8~2.2GB（未壓縮）
- **Git 歷史累積**：每日 commit 改寫快照/年度檔——快照式會讓 Git pack 每年成長 ~2×年增量；**年度檔（A 方案）讓行情只寫一次、增量 append，Git 成長更線性**
- **使用者下載**：GitHub Pages 已傳輸 gzip（stocks.json 1.24MB→255KB，-81%）——前端按需切片下載年度檔即可（一次年度檔 gzip 後估 3~5MB）
- **前端記憶體**：年度檔 columns 陣列式×1,300 檔×243 天≈32 萬筆/年——瀏覽器 JSON.parse 約 40-60MB 尖峰，可接受；**不得一次下載全部年度**（manifest 供按需取）

## 六、A 方案遷移對照表（Phase 2~4 的執行藍圖）

| 現有檔案 | 目標位置 | 處理 |
|---|---|---|
| data/history/*.json（322 檔） | **prices/tw/2025.json＋2026.json**（OHLCV）＋**fundamentals/tw/2025/2026.json**（pe/pb/div）＋**master/tw-stocks.json**（name/industry） | 遷移（雙軌並存驗證後切換） |
| data/kline/*.json（1,450 檔） | （由年度檔派生） | **遷移後淘汰** |
| data/stocks.json | **master/tw-stocks.json**＋prices 當日 | 遷移（保留為過渡期唯讀快照） |
| data/us/kline/*.json（651 檔） | **prices/us/2025.json＋2026.json** | 遷移後淘汰 |
| data/us/us-stocks.json／us-etfs.json | **master/us-stocks.json／us-etfs.json** | 遷移（改名） |
| data/etf-meta／holdings／fees／nav／official／shares | **etf/tw/holdings.json、fees.json、distributions.json**＋master/tw-etfs.json | 遷移（holdings-history TSV→JSON） |
| data/indices.json／twii-long.json／global-history | events/＋indicators/（或保留原位） | 評估後定 |
| data/digest/ | 保留原位 | 不遷移 |
| data/raw/ | 保留原位 | 不遷移（官方原始存證） |
| data/coverage／gaps | metadata/data-quality.json（選項） | Phase 3 評估 |
| data/reference/ | metadata/ | 遷移 |

## 七、風險清單

1. **前端契約**：13 頁面讀 stocks.json/kline 的路徑寫死在 data-client.js——切換前須完成統一讀取模組（Phase 6）並雙軌並存
2. **年度檔 Git 更新成本**：2026.json 每日改寫（append 1 天）——Git delta 小，但 2025.json 應凍結（歷史年度原則不重產生）
3. **數值精度**：history 的 pe_ratio 等為浮點——遷移時**保留原值不四捨五入**；null 不得轉 0
4. **ETF 債券型**：無一般股票成分股（00717 等 PERP 結構）不得被排除
5. **更新流程相依**：fetch_data→sanitize_snapshot→build_kline→…的既有鏈在雙軌期須同時餵養新舊結構或明確切換點
6. **Git 歷史膨脹**：雙軌期 repo 會暫時加倍（舊 134MB＋新年度檔）——切換完成、舊檔淘汰後回落
7. **Windows 家用備援腳本**：若未來輸出新結構，須同步（現僅兆豐 NAV，不影響）

## 八、最精簡實施方式（建議）

1. **Phase 2~3（架構＋Schema＋Manifest）**：只新增 `data/schema/*.json`＋`data/manifest.json`＋一個 `build_manifest` 程式（併入 database_audit 或 skills/data/）——不動任何現有資料
2. **Phase 4（遷移）**：一次性遷移腳本（讀 history→產生 prices/fundamentals/master）＋記錄級比對報告（JSON_DATABASE_MIGRATION_REPORT.md）——**雙軌並存、舊檔不刪**
3. **Phase 5~6（更新流程＋前端）**：fetch_data 寫入路徑加雙寫開關；data-client.js 加 manifest 讀取（保留舊路徑 fallback）——13 頁面零改動
4. **Phase 7~8（Viewer＋驗收）**：唯讀 viewer 單頁；驗收通過（Critical=0、抽樣 80 檔對帳）後才刪除舊 kline/歷史快照並切換

## 九、建議保留／遷移／淘汰總表

- **保留原位**：digest/、raw/、corporate-actions*、etf-holdings-history（暫）、schema/、manifest.json（新增）
- **遷移**：history→prices+fundamentals+master、us/kline→prices/us、us-stocks/etfs→master、etf-群→etf/tw/、reference→metadata、stocks.json→master＋派生
- **淘汰（驗收後）**：kline/ 1,450 檔、us/kline/ 651 檔（年度檔取代）、twii_kdata.js（歸位）
- **不建議遷移**：raw/（官方原始存證，JSON-only 原則的合理例外——供稽核重放）、digest/（派生快取）

## 十、結論

現有架構的核心問題是**行情雙份儲存**（history 81.7MB＋kline 16.2MB 涵蓋相同日期）與**每檔一 JSON 的檔案碎片化**（台股 1,450＋美股 651 檔）。A 方案（市場＋年度、columns 陣列式）以 **4 個行情年度檔＋~6 個基本面年度檔**取代 2,122 個序列檔，行情容量從 ~98MB/2 年降到 ~38MB/2 年，且天然支援 10~20 年累積（20 年約 1.8~2.2GB，Git/Pages/前端均可承載）。風險集中在**前端契約與更新鏈**，以雙軌並存＋Manifest 索引＋驗收後切換控管。

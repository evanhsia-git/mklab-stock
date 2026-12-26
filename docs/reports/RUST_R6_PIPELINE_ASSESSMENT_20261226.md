# R6：compute_indicators 全流程效益與 Rust 正式整合風險評估

- 日期：2026-12-26（Asia/Taipei）
- PR：[#350](https://github.com/evanhsia-git/mklab-stock/pull/350)（Draft，未合併）
- 分支：`experiment/r0b-python-benchmark`
- 基準 head：`0d02a1d576982e337343c3e6f94b770eebbb2fa0`
- 範圍：唯讀程式碼審查與效益／風險決策；不修改正式程式、正式資料、daily workflow、QA Gate、Pages 或 VPS。

## 1. R6-A：正式流程 source audit

已逐段檢查 `skills/data/compute_indicators.py` 的 `main()` 與被呼叫函式。正式流程可拆成以下階段：

| 階段 | 正式程式工作 | R5 是否計時 | Rust 化決策 |
|---|---|---:|---|
| A. History 載入 | 掃描最多 280 個 history 快照、JSON 解析、allowlist 排除、離群值清理 | 部分（資料準備） | 保留 Python；I/O 與規則耦合 |
| B. 公司行為／股票清單 | 載入 actions、stocks.json | 部分 | 保留 Python |
| C. 每檔 K 線選擇 | history 與完整 K-line 比較長度，選較長序列 | 部分 | 保留 Python |
| D. 公司行為還原 | `ca.adjust_rows()`，記錄 adj 註記 | 部分 | 保留 Python；規則與來源資料耦合 |
| E. 指標與報酬計算 | 日曆日報酬、交易日報酬、YTD、52 週位階、MA／RSI／MACD／KD | 只有 MA／RSI／MACD／KD 核心 | Rust 目前只具備 10 個數值欄位原型 |
| F. 證券分類與過濾 | ETF 官方清單、supplement、`classify_security()`、移除 other | 否 | 保留 Python |
| G. Meta 重算 | count、sources、price_asof_counts | 否 | 保留 Python |
| H. JSON 瘦身與寫檔 | 移除非必要 null 欄位、序列化並覆寫 stocks.json | 否 | 保留 Python；正式寫檔風險高 |

### 重要結論

R5 的 1.65x 是「共用資料準備＋10 個數值欄位」估算，並非整個 `compute_indicators.py` 或 daily-update 的加速率。A～D 的準備成本雖部分被計時，但 E 以外的報酬計算、F～H 尚未完整納入同一輪 end-to-end 計時。現在沒有足夠資料宣稱正式流程能加速 1.65 倍。

## 2. R5 已知量測基線

資料來源：R5 workflow artifact（run 51904219969，artifact 17894602665）。

- 1,468 個股票紀錄；1,468 個有 history；0 個無 history。
- 517,577 筆 OHLC rows。
- 資料準備：1.495089 秒。
- Python 10 欄位核心中位數：1.242745 秒。
- Rust-first 10 欄位核心中位數：0.166178 秒。
- Rust 啟動 parity：0.002524 秒（3 組固定 fixtures）。
- 核心加速：7.478x。
- 共用資料準備＋核心＋Rust 啟動估算：Python 2.737835 秒、Rust-first 1.663792 秒，約 1.6455x。
- 全部 1,468 個標的、10 個欄位逐欄完全相等；SHA-256：`2d1385621032d0af25bda4efb648d89c6d15c5aa519044eb1601849ad01c9987`。

上述數字只代表 R5 定義的工作範圍，不能當成完整流程實測。

## 3. R6-B：尚需完成的全流程 benchmark

為避免把「核心速度」誤當「整體速度」，下一個 benchmark 必須使用同一份唯讀輸入、同一 runner、相同 warmup／rounds，分別量測：

1. 完整 Python 參考路徑：資料載入至輸出 JSON bytes（只在記憶體序列化，不覆寫正式 stocks.json）。
2. 完整 Python＋Rust-first 候選路徑：只有 10 個 MA／RSI／MACD／KD 欄位使用 Rust，其餘階段完全維持 Python。
3. 各階段獨立時間：history 載入、公司行為／K-line 準備、期間報酬與 52 週位階、10 個數值欄位、分類／meta／null 瘦身、JSON 序列化。
4. 每輪比較完整輸出文件的 canonical SHA-256，不只比較 10 個 Rust 欄位。
5. 報告 Python/Rust-first 的完整記憶體處理時間、Rust 初始化時間、序列化時間與中位數；不將 Rust 編譯時間混入執行時間。
6. 在輸入快照與程式碼 hash 相同的條件下至少做三輪，避免單次共享 runner 波動造成錯誤結論。

已新增唯讀執行器 `benchmarks/r6_full_pipeline_bench.py`，並接入隔離的 `rust-benchmark.yml`。執行器會鏡像正式流程至記憶體 JSON 序列化、比較完整文件 SHA-256，並額外逐標的驗證 10 個數值欄位；Rust startup 時間會計入冷啟動估算。R6-B 尚待 GitHub Actions 實際執行與 artifact 審查，因此目前仍不宣稱全流程時間或加速率。

## 4. 已確認的 Rust 整合風險

### 4.1 R4-C Native-first adapter 的安全缺口

檢查 `benchmarks/rust_indicator_native_first_adapter.py` 後，確認：

- 初始化時只對固定 fixtures 做 Python/Rust 精確 parity。
- 正式每次 `compute()` 呼叫時，只檢查輸出欄位集合；不再與 Python oracle 比對數值。
- native 回傳錯誤會 fallback，但若 native 對某個真實輸入「成功回傳錯誤數值」，目前 adapter 不會偵測。
- R5 的 1,468 標的 parity 是 benchmark 腳本額外逐標的比較，不代表 R4-C adapter 在正式執行時具有相同保護。

因此 R4-C 可作為速度上限實驗，不可直接視為正式安全 adapter。

### 4.2 現有 fallback 測試覆蓋

現有 R4-A／R4-C 測試涵蓋 missing library、啟動 mismatch、runtime exception、一般輸出 mismatch。但仍需補強：

- native 輸出含 NaN／Infinity、錯誤型別、缺欄位／多欄位。
- 空序列、短序列、極端價格／極大數值、非有限輸入。
- Rust status code 錯誤、載入 ABI 不相容、函式庫存在但無法載入。
- 一次 runtime fallback 後，後續標的是否確實持續走 Python。
- 完整輸出 parity，包括 null 欄位省略、adj、security_type、meta、JSON canonicalization。

特別注意：現有 native-first adapter 對非有限輸出沒有完整的值域驗證；即使沒有例外，也不能推論輸出一定符合 Python 語意。

## 5. 建議的正式安全架構（尚未實作）

若未來要正式整合，建議採以下原則：

1. **預設 Python**：沒有明確啟用旗標時，永遠走現有 Python。
2. **Rust 選配且非必要**：Rust library 不存在、編譯失敗、載入失敗、ABI 不相容時，更新流程照常走 Python。
3. **每次輸入 parity 才能保證數值一致**：若每筆都計算 Python oracle 再比 Rust，R4-B 已顯示 parity guard 約比 Python-only 慢 5～6%；目前不值得為此增加維護複雜度。
4. **不能把三組 startup fixtures 當作所有未來輸入的正確性證明**：R5 全標的 parity 是特定資料快照的證據，不涵蓋未來新標的、新型態資料與未來程式版本。
5. **不允許 silent mismatch**：只做啟動 parity、之後完全信任 Rust 的方案不符合目前資料正確性要求。
6. **Python 是唯一 fallback／回復路徑**：任何 Rust 問題不得影響資料抓取、stocks.json 寫入、QA Gate、Pages 或網站服務。
7. **GitHub Actions 為唯一建置環境**：不要求 VPS、Hermes 或使用者機器安裝 Rust。

## 6. R6 暫定決策

- R1（compute_periods）與 R2（指標數值核心）可保留為研究候選。
- R3（ETF holdings diff）維持 Python，不建議 Rust 化。
- R4-C Rust-first 的速度表現亮眼，但目前的 per-input silent mismatch 風險尚未解決。
- **目前不建議將 Rust 接入正式 compute_indicators.py。**
- 先完成 R6-B 完整流程唯讀 benchmark，再決定是否值得設計正式 opt-in prototype。
- 即使 R6-B 顯示速度提升，也必須另外通過全流程輸出 parity、異常輸入測試與 Python fallback 驗證；不得自動合併或啟用。

## 7. 變更與驗證聲明

本階段只新增本評估文件。沒有修改：

- `skills/data/compute_indicators.py`
- `data/stocks.json`、`data/history/`、`data/kline/`
- daily-update、QA Gate、Pages workflow
- 正式依賴、VPS 設定或 Hermes 設定

PR #350 維持 Draft；不合併，等待使用者審查與明確授權。

# MKLAB-STOCK Python／Rust 效能評估與交接報告

- 報告日期：2026-12-26（Asia/Taipei）
- Repository：evanhsia-git/mklab-stock
- 工作分支：experiment/r0b-python-benchmark
- 對應 PR：#350（Draft，尚未合併）
- 原則：GitHub Repository 是唯一權威來源；VPS/Hermes 不得成為建置或執行依賴。

## 一、目的與決策原則

以相同 GitHub-hosted Ubuntu runner、相同固定資料、相同輸出語意比較 Python 與 Rust。先測純計算核心，再測單次批次的資料準備與程序啟動成本。編譯時間獨立記錄，不混入執行時間。

效能門檻是評估指引，不是自動採用規則：
- 加速超過 30%：優先評估 Rust 化。
- 加速 10%～30%：衡量維護、整合成本及執行頻率。
- 加速低於 10%：通常保留 Python。
- Rust 較慢或輸出不一致：不採用。
- 未通過完整輸出一致性、異常資料及 fallback 驗證，不得取代正式 Python。

## 二、R0-B／R1：compute_periods

### 實作範圍
新增唯讀 Python baseline、無第三方 crate 的 Rust Release 原型、固定 K 線資料集（006201、00858、00877）、11 種期間標籤、輸出雜湊驗證及隔離 benchmark workflow。未接入正式資料更新，未修改正式資料檔。

### 實測結果（2026-12-25，GitHub-hosted Ubuntu）
| 指標 | Python 3.11 | Rust Release |
|---|---:|---:|
| 中位數／輪（66 次計算） | 0.658817 秒 | 0.031789 秒 |
| 吞吐量 | 100.2 次／秒 | 2,076.2 次／秒 |
| Process RSS 峰值 | 24,100,864 bytes | 3,592,192 bytes |

- 純計算核心加速：20.72 倍。
- Rust 單批端到端（TSV 準備＋程序啟動＋批次）：0.036579 秒；相對 Python 同工作量約 18.01 倍。
- Release 編譯時間：約 0.44 秒，另行量測。
- 正確性：PASS；全部輸出相同。
- SHA-256：eab2b887a1cd063f43d3b8c4cec777f96920633d75663094750ab5db897ec9f6
- Rust 單元測試：4/4 PASS。
- Benchmark workflow：PASS；Pages build-check：PASS；QA Gate quality checks：PASS；完整 tests/run_all.py：PASS。

實測連結：
- Workflow：https://github.com/evanhsia-git/mklab-stock/actions/runs/51815334066
- Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51815334066/artifacts/17859829315

## 三、R2：compute_indicators 純數值核心（本次新增）

選擇原因：compute_indicators.py 有可隔離的 SMA、RSI、MACD、KD、52 週位階等純數值函式。資料讀取、外部來源、公司行為調整、證券分類及 stocks.json 寫回不在這一輪改寫範圍。

固定工作負載：
- 使用已提交 K 線資料：006201、00858、00877。
- 使用各標的完整 K 線序列。
- 比較 MA5／10／20／30、RSI14、MACD DIF／DEA／Histogram、KD K／D、52 週位階。
- Python 與 Rust 使用相同資料、欄位、預熱與測量輪數。
- 要求逐欄位輸出相等及 canonical SHA-256 一致。
- 單批端到端另計資料序列化與 Rust 程序啟動成本。

### R2 實測結果（2026-12-25，GitHub-hosted Ubuntu）
| 指標 | Python 3.11 | Rust Release |
|---|---:|---:|
| 指標 | 第一次 | 第二次 | 第三次 |
|---|---:|---:|---:|
| Python 中位數／輪 | 0.567838 秒 | 0.279577 秒 | 0.570357 秒 |
| Rust 中位數／輪 | 0.002646 秒 | 0.001908 秒 | 0.004411 秒 |
| Python 吞吐量 | 26.4 標的／秒 | 53.7 標的／秒 | 26.3 標的／秒 |
| Rust 吞吐量 | 5,669.4 標的／秒 | 7,862.4 標的／秒 | 3,400.7 標的／秒 |
| Python Process RSS 峰值 | 23,461,888 bytes | 23,457,792 bytes | 23,457,792 bytes |
| Rust Process RSS 峰值 | 3,268,608 bytes | 3,284,992 bytes | 3,289,088 bytes |

- 純計算核心加速：第一次 214.62 倍；第二次 146.54 倍；第三次 129.31 倍。
- Rust 單批端到端：第一次 0.012031 秒（47.20 倍）；第二次 0.008650 秒（32.32 倍）；第三次 0.012064 秒（47.28 倍）。
- 三次均通過所有輸出欄位及 canonical SHA-256 一致性檢查。
- SHA-256：0b02ca51bcf11f3f26abfb921f9ceb93db8c8f20b9a5712f79a38856c782d204
- Rust 指標原型單元測試：6/6 PASS；R1 compute_periods 測試：4/4 PASS。
- Release build：PASS；R2 benchmark workflow 三次均 PASS；Pages build-check：PASS。
- 共享 runner 時間波動明顯，故保留全部三次量測；純計算加速範圍 129.31～214.62 倍，單批端到端速度比 32.32～47.28 倍。
- 第一次 Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51821995577/artifacts/17861644021
- 第二次 Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51822258515/artifacts/17862626711
- 第三次 Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51822477475/artifacts/17863240748
- 第三次 Workflow：https://github.com/evanhsia-git/mklab-stock/actions/runs/51822477475
- QA Gate Quality Gate：PASS；完整 tests/run_all.py：PASS（run 51894220610）。

R2 初次比對曾發現兩項原型問題：Gregorian 日期換算影響 52 週窗口，以及 52 週位階應輸出整數而非浮點數。已修正並補測；嚴格輸出雜湊比對目前 PASS。這些修正只影響 benchmark 原型，未改正式 compute_indicators.py。

R1 同一 workflow 的後續重跑中位數為 Python 0.653618 秒、Rust 0.031875 秒，純計算加速 20.51 倍；單批端到端速度比 17.68 倍。與首次報告的 20.72 倍／18.01 倍接近，差異反映共享 runner 的正常波動。


## 四、R3：etf_holdings_diff.py 持倉差異核心

### 工作負載與實作
- 使用 Repository 已提交的 6 個月度 TSV 檔案；每檔 ETF 選最近兩期快照。
- 共 220 組 ETF 比對、26,672 筆快照列；每輪 3 次重複，2 輪預熱、7 輪測量。
- Python benchmark 使用正式模組的 `compute_scale()`、`valid_scale()`、門檻常數與真中位數規則，將差異分類邏輯整理成可測的純計算 oracle；Rust 讀取同一批暫存 TSV。
- 比對新增／移除、共同持股、scale、quality、shares fallback、主動加減碼事件及所有輸出欄位；canonical SHA-256 必須完全相同。
- 正式 `skills/data/etf_holdings_diff.py`、正式資料及每日工作流程均未修改。

### R3 實測結果（GitHub-hosted Ubuntu）
| 指標 | 第一次 Python | 第一次 Rust | 第二次 Python | 第二次 Rust | 第三次 Python | 第三次 Rust |
|---|---:|---:|---:|---:|---:|---:|
| 中位數／輪（660 組比對） | 0.020288 秒 | 0.017987 秒 | 0.024301 秒 | 0.023674 秒 | 0.020148 秒 | 0.017176 秒 |
| 吞吐量 | 32,531.7 組／秒 | 36,694.1 組／秒 | 27,159.3 組／秒 | 27,879.0 組／秒 | 32,757.7 組／秒 | 38,426.2 組／秒 |
| Process RSS 峰值 | 43,307,008 bytes | 11,083,776 bytes | 43,307,008 bytes | 11,210,752 bytes | 43,315,200 bytes | 11,186,176 bytes |

- 純核心速度比：第一次 **1.13 倍**（12.8% 加速）；第二次 **1.03 倍**（2.6% 加速）；第三次 **1.17 倍**（17.3% 加速）。
- 單批端到端（TSV 準備、程序啟動及 JSON 結果讀取）：第一次 Python 0.020288 秒、Rust 0.183916 秒（慢 9.06 倍）；第二次 Python 0.024301 秒、Rust 0.245533 秒（慢 10.11 倍）；第三次 Python 0.020148 秒、Rust 0.173110 秒（慢 8.59 倍）。
- 三次輸出逐欄位相等，SHA-256 完全相同：`636d3f74db5d5f4fb04f1617d3233d979fdda15cccecaf6e032b86a992e62fdb`。
- Rust R3 單元測試 3/3 PASS；R1/R2/R3 全部 Rust parity tests、Release build 及比較步驟 PASS。
- 第一次 Workflow：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894220545；Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894220545/artifacts/17891321442
- 第二次 Workflow：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894622761；Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894622761/artifacts/17891132464
- 第三次 Workflow：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894783005；Artifact：https://github.com/evanhsia-git/mklab-stock/actions/runs/51894783005/artifacts/17891441589

### 決策
R3 **不建議進入正式 Rust 整合**。三次純核心加速約 2.6%～17.3%，均未達優先門檻 30%；程序邊界成本則比 Python 高約 8.6～10.1 倍。保留正式 Python 實作；Rust 原型只作 benchmark。若未來改用長駐 Rust 程序或 FFI，必須以真正整合邊界重新量測，不得以純核心速度推定效益。

## 五、風險與不在本輪範圍內

- 不改正式 skills/data/compute_indicators.py。
- 不改正式 JSON、前端、資料夾結構、每日更新 workflow。
- 不加入 Rust 對正式流程的必要依賴。
- 不依賴 VPS/Hermes。
- 本輪不含公司行為還原、離群值清理、資料載入、股票分類及 Shared Writer。
- Rust 程序啟動測量不等於未來 PyO3／FFI 整合成本；正式整合前必須另外 benchmark 真實呼叫邊界。
- GitHub-hosted runner 是共享硬體，時間可能受負載影響；以多輪中位數為主，不設 CI 效能硬門檻。

## 六、後續計畫

1. R1～R3 隔離 benchmark 已完成；R1/R2 效益明顯，R3 效益不足。
2. 維持 R3 正式 Python 實作，不導入 Rust。
3. 綜合 R1～R3 結果，僅將 R1/R2 列為未來可評估的整合候選；尚不直接修改正式流程。
4. 若未來整合 R1/R2，先建立 Python fallback、Rust 缺失／編譯失敗降級路徑、輸出回歸測試及乾淨 GitHub Actions 建置。
5. Shared Writer、QA Gate、前端 WASM 屬後續高風險項目，不能因單一 benchmark 高速就直接改寫。
6. 正式程式改動仍以 Draft PR、審查、使用者明確同意後合併。

## 七、Handoff（下一位執行者接手清單）

- [x] 確認 PR #350 仍為 Draft、未合併；head SHA：`6256c0b3767058f7fbd1e0c06486a6d5ec2fd3bd`。
- [x] R1/R2/R3 benchmark workflows、輸出 SHA-256、逐欄位相等及 Rust parity tests 均已檢查。
- [x] R2 實測結果已補入本報告與 PR 說明。
- [x] R3 ETF holdings diff 隔離 benchmark 已完成；效益不足，不建議正式整合。
- [x] QA Gate Quality Gate、完整 `tests/run_all.py`、Pages build-check 均 PASS。
- [ ] 不 merge PR #350；等待使用者審查及明確同意。

## 八、目前狀態

R1 已取得約 20.5～20.7 倍純計算加速；R2 三次有效量測取得 129.31～214.62 倍純計算加速，所有輸出及 SHA-256 一致。R3 以 220 組真實 ETF 快照比對，三次核心速度比為 1.03～1.17 倍，但單批程序邊界慢約 8.6～10.1 倍，因此不建議正式 Rust 化。R3 benchmark workflow、Pages build-check、QA Gate Quality Gate 及完整 tests/run_all.py 均 PASS（R3 run 51894220545、QA run 51894220610、head 6a18d10）。所有工作仍在 Draft PR 分支，未進入正式生產流程。


## 九、R4-A：R2 原生擴充與 Python fallback 隔離原型

### 實作範圍
- 新增 benchmark-only Rust \`cdylib\`，由 Python \`ctypes\` 在同一程序內呼叫；不採每次計算啟動子程序的方式。
- Rust 僅實作 SMA5/10/20/30、RSI14、MACD DIF/DEA/Histogram、KD K/D 共 10 個數值輸出。
- Python 保留資料讀取、離群值清理、公司行為調整、交易日／日曆日報酬、YTD、52 週日期窗口、證券分類、stocks.json 寫回及所有正式流程。
- 實驗 adapter 每次先計算 Python oracle，再比對 Rust 全欄位輸出；缺少共享函式庫、載入失敗、native 執行錯誤或輸出不一致時，一律回退 Python。
- 新增測試覆蓋三組固定 K 線資料的 native parity，以及缺少函式庫、執行例外、輸出不一致三種 fallback。
- 正式 \`skills/data/compute_indicators.py\`、每日 workflow、QA Gate、Pages、正式 JSON 與 VPS 均未修改或新增依賴。

### 驗證狀態
- [ ] Rust cdylib Release build
- [ ] 三組固定資料逐欄位 parity
- [ ] 缺少 library → Python fallback
- [ ] Rust runtime error → Python fallback
- [ ] 輸出不一致 → Python fallback
- [ ] 完整 QA Gate／Pages／tests/run_all.py

本節僅記錄 R4-A 原型與待 CI 驗證項目。即使全部通過，也不代表已批准正式啟用 Rust；後續仍需量測 native 呼叫與 Python oracle 比對成本，並由使用者審查 Draft PR。



## 十、R5：真實全標的核心效益驗證（新增）

R5 使用 Repository 當前真實標的清單與歷史資料，依正式 `compute_indicators.main()` 的 history／K-line 選擇及公司行為還原規則建立唯讀輸入。比較 Python 與 Rust-first 的 10 個數值欄位，要求全標的逐欄位完全相等及 canonical SHA-256 一致。

本階段只量測 MA／RSI／MACD／KD 核心；期間報酬、YTD、52 週位階、分類、meta 重算及 JSON 寫回仍留在 Python。報告會分列資料準備、Rust 啟動 parity、Python／Rust 核心時間，以及共用資料準備加核心的估算。該估算不代表完整 daily-update 加速率。

- [ ] R5 真實全標的 benchmark workflow PASS。
- [ ] 全標的十欄位 parity 與 SHA-256 PASS。
- [ ] 檢查 artifact、核心與估算階段加速率。
- [ ] 依全標位實測決定是否保留 Rust 為選配候選；不得因此自動進入正式流程。

R5 benchmark 不修改正式 `skills/data/compute_indicators.py`、stocks.json、daily-update、QA Gate、Pages 或 VPS；PR #350 維持 Draft，等待使用者審查與明確合併授權。

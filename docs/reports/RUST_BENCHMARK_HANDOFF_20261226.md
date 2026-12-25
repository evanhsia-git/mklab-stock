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

R2 數據以 GitHub Actions 成功完成後的 Artifact 為準；結果完成前不得宣稱 Rust 加速或建議正式導入。

## 四、風險與不在本輪範圍內

- 不改正式 skills/data/compute_indicators.py。
- 不改正式 JSON、前端、資料夾結構、每日更新 workflow。
- 不加入 Rust 對正式流程的必要依賴。
- 不依賴 VPS/Hermes。
- 本輪不含公司行為還原、離群值清理、資料載入、股票分類及 Shared Writer。
- Rust 程序啟動測量不等於未來 PyO3／FFI 整合成本；正式整合前必須另外 benchmark 真實呼叫邊界。
- GitHub-hosted runner 是共享硬體，時間可能受負載影響；以多輪中位數為主，不設 CI 效能硬門檻。

## 五、後續計畫

1. 完成 R2 指標核心實測，確認正確性、速度、記憶體及端到端成本。
2. 若 R2 效益成立，再評估 R3 etf_holdings_diff.py；先分離資料載入、比對與輸出。
3. 綜合 R1～R3 結果，選出值得正式整合的少數核心。
4. 正式整合前建立 Python fallback、Rust 缺失／編譯失敗降級路徑、輸出回歸測試及乾淨 GitHub Actions 建置。
5. Shared Writer、QA Gate、前端 WASM 屬後續高風險項目，不能因單一 benchmark 高速就直接改寫。
6. 正式程式改動仍以 Draft PR、審查、使用者明確同意後合併。

## 六、Handoff（下一位執行者接手清單）

- [ ] 確認 PR #350 仍為 Draft、未合併；確認最新 head SHA 與 main SHA，不可使用舊 SHA 強推。
- [ ] 等待並檢查 R2 benchmark workflow，下載 python-rust-core-benchmark Artifact。
- [ ] 檢查 R2 輸出 SHA-256、逐欄位相等、Rust parity tests、Python baseline 資料集 SHA-256。
- [ ] 若輸出不一致，停止效能結論，先定位 Python round／Rust 浮點捨入、日期窗口、EMA 初始化、KD 迭代或 52 週位階邊界；不可放寬成只看速度。
- [ ] 若 workflow 失敗，保留 log，修正後重跑，不要改正式資料或生產模組。
- [ ] 將 R2 實測結果補入本報告與 PR 說明。
- [ ] R2 通過後，才啟動 R3 ETF holdings diff 基準設計。
- [ ] 不 merge PR #350；等待使用者審查及明確同意。

## 七、目前狀態

R1 已取得可重現的 20.72 倍純計算加速與完整輸出一致性證據。R2 已加入隔離式 Python／Rust benchmark 原型，實測結果待 CI 完成。所有工作仍在 Draft PR 分支，未進入正式生產流程。

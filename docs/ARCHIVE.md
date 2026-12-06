# 歷史審計與架構文件（封存）

> 合併自 docs/archive/ 下 5 份獨立文件。內容僅供追溯歷史決策，現行規格以程式碼與 README 為準。

## 目錄

1. [QA 架構整併紀錄](#1-qa-架構整併紀錄)
2. [QA 檢查覆蓋率](#2-qa-檢查覆蓋率)
3. [資料庫稽核報告](#3-資料庫稽核報告)
4. [ETF 資料庫稽核](#4-etf-資料庫稽核)
5. [ETF 費用稽核報告](#5-etf-費用稽核報告)

---

# 1. QA 架構整併紀錄

_原檔：docs/archive/QA_ARCHITECTURE_CONSOLIDATION.md_


> 2026-11-26 完成。本地 commit `0400ac43`＋`7e22f1e5`，**未 push**（待人工驗收）。
> 基準 commit：`84b04ef9`。本輪授權範圍：盤點/整合/隔離測試/本地 commit。
>
> **v2.2 強化（2026-11-26 第二輪，人工審查後的強化版）**：Ivan 提供人工審查後的
> 四檔強化版為基準，本地驗證通過並追加修正一項環境相依 Bug——回歸 **188/188 PASS**、
> `--gate` 全鏈 passed、`--freshness` 唯讀判定正常。詳見第 12 節。

#### 1. 六（七）檔現行架構（整合前）

| 檔案 | 行數 | 職責 | 呼叫者 |
|---|---|---|---|
| scripts/ci_commit_push.sh | 112 | Git 推送守門 v2.1 | daily-update.yml ×10 |
| scripts/ci_data_freshness.py | 175 | 資料新鮮度守門 v2.1 | ci_commit_push.sh |
| scripts/ci_qa_gate.sh | 47 | QA 編排 v2.2 | daily-update.yml ×10、quality_sentinel、push 腳本 |
| scripts/ci_qa_verdict.py | 139 | 契約真值判定 v2.1 | ci_qa_gate.sh、qa-gate.yml |
| skills/qa-gate/qa_gate.py | 980 | 69 項檢查掃描器 | ci_qa_gate.sh、qa-gate.yml |
| skills/qa-gate/qa_checks.json | 37 | 契約單一真相源 | verdict、qa_gate 各自讀取 |
| tests/test_known_errors.py | 938 | 回歸 163 項＋Git 注入 | ci_qa_gate.sh |

#### 2. 四檔整合架構（整合後）

| 檔案 | 行數 | 職責 |
|---|---|---|
| scripts/ci_commit_push.sh | 113 | Git 推送守門（呼叫 qa_gate.py --recover／--gate） |
| scripts/ci_qa_verdict.py | 175 | 契約單一真相源（_CONTRACT）＋獨立最終判定 |
| skills/qa-gate/qa_gate.py | 1194 | 掃描器＋freshness＋流程編排（統一 CLI 入口） |
| tests/test_known_errors.py | 1116 | 回歸 181 項（含契約一致性 18 情境＋Git 注入） |

核心檔案 **7→4（−42.9%）**；總行數 2,428→2,598（+170＝一致性測試 72＋CLI/遷移註解 ~100−舊檔註解）。**行數增加是刻意保留全部防護＋新增 18 項一致性測試**，非膨脹。

#### 3. 函式遷移對照

| 原位置 | 新位置 | 狀態 |
|---|---|---|
| freshness：normalize_date／extract_date／plan_recovery／apply_recovery／DATE_FIELDS／3 個日期 regex | qa_gate.py（原樣遷移，_check_path 改局部 import 修 NameError） | ✓ 行為等價 |
| gate.sh：清舊報告→scan→verdict→regression 的編排 | qa_gate.py `_run_gate()`（scanner 改子進程 self-invoke，崩潰隔離與原版等價） | ✓ |
| qa_checks.json 全內容 | ci_qa_verdict.py `_CONTRACT` dict＋6 個模組級常數 | ✓ |
| qa_gate 讀 json 契約 | `from ci_qa_verdict import ...`（sys.path 插 ROOT/scripts；verdict 不 import qa_gate，無循環） | ✓ |

#### 4. 統一執行入口（qa_gate.py）

| 模式 | 行為 | 讀/寫 | 呼叫者 |
|---|---|---|---|
| `--json <path>` | 唯讀掃描＋產報告（原行為） | 讀 | qa-gate.yml（不需改） |
| `--gate` | 完整閘門：清舊報告→scan→verdict→回歸，任一失敗即擋 | 讀＋寫 qa-result.json | daily-update ×10、quality_sentinel、push 腳本 |
| `--freshness [p..]` | 唯讀日期防回退判定 | **只讀** | 手動測試 |
| `--recover [p..]` | 兩階段恢復（預檢→寫入＋stage） | **寫入**（授權流程限定） | ci_commit_push.sh |

#### 5. 消除的重複

- **契約三處→一處**：qa_checks.json＋verdict 讀檔＋qa_gate 讀檔 → verdict 模組常數單一來源（「修了 scanner 漏 verdict」類事故從結構上絕跡）
- **schema/required/總數常數**：兩端各 10 處引用改為同源 import
- **JSON 重複讀取**：freshness 的 extract_date 只解析候選檔 meta（本就最小化）；qa_gate scan 階段的多次 json.load 屬不同檔案不同目的（stocks/industry/etf-holdings/...），未發現同檔重讀
- **py_compile 兩輪**：未合併——檢視後確認兩輪分別驗 syntax 與不同檔案集合（合併會弱化每檔逐一歸因），保留

#### 6. 保留的全部安全防護（逐項）

衝突中止不靜默挑版本 ✓／路徑白名單 fail closed ✓／有限重試 5 次 ✓／每次合併後完整 QA ✓／freshness 兩階段預檢 ✓／日期防回退 ✓／舊報告清除 ✓／scanner 非零一律拒（報告看起來有效也擋）✓／verdict 契約真值比對＋統計交叉重算 ✓／必要檢查漏跑防護（範圍下限 69−3）✓／MANUAL/WARNING 合法狀態不誤擋 ✓／QA 核心 QA_CORE 固定路徑不可覆寫 ✓／序列化 queue:max ✓／無 force push ✓

#### 7. 契約一致性測試（方案 B，18 項新增）

契約同源斷言（is 同一物件）＋17 情境（各有獨立預期結果，非互相比對）：
ALLOW 類 5（69 全 PASS／WARNING-only／含 MANUAL／67 項下限內／71 項動態名合法）
BLOCK 類 12（ERROR 報告／偽造縮減 required／偽造 expected_checks／重複檢查名／統計不一致／allow_deploy 不一致／schema 錯／未知 status／65 項低於下限／報告損壞／重複 JSON key／NaN 常數）

教訓固化：合成報告必須含 required_checks 真實名稱（否則「必要檢查漏跑」攔截全部合成報告——開發時實證）。

#### 8. 新舊 QA 結果比較（相同資料）

- 整合前（84b04ef9）：QA gate passed，回歸 163/163
- 整合後（7e22f1e5）：`--gate` 全鏈 passed，回歸 **181/181**（163 原有＋18 一致性）
- freshness 判定對照：stocks.json/industry.json 三候選日期比對結果一致（working 11-25 勝出、0 修正）
- Git 注入 5 組全過：恢復取最新／衝突中止無 MERGE_HEAD 殘留／重試 Attempt 2/5／未授權路徑拒推

#### 9. 效能實測（本地，非 CI）

- `--gate` 全鏈（scan+verdict+回歸 181 項）：**18.1s**
- Python 程序啟動：--gate 模式 4 個（主體＋scanner self-invoke＋verdict＋regression；原 gate.sh 版同為 4 個——**持平**）
- JSON 載入：freshness 每候選 1 次（3 檔×3 候選）＝契約檔讀取 2 次歸零（原 verdict+qa_gate 各讀一次）
- stocks.json 容量：不變（1,363KB／此重構不觸資料）
- UNKNOWN：CI runner 上的時間（未 push，待部署後量測）

#### 10. 剩餘風險

1. **workflows 本地改但未 push**——push 後第一次 CI 為真實驗收點
2. **quality_sentinel（本機哨兵）** 已改新入口——今晚 22:00 值哨即實證
3. **qa_gate.py 1194 行**接近單檔上限——後續 G01-G15 應以函式+data_rules 擴充，不再加檔案
4. **README／QA_CHECK_COVERAGE.md 仍引用舊檔名**（文檔層）——push 前更新

#### 11. 正式部署建議

1. 人工 review `git show 0400ac43 --stat` 與 `7e22f1e5`
2. 授權 push →觀察 CI qa-gate run（新入口首跑）
3. 觀察 17:00 daily 班（10 job 全走 --gate）
4. 綠燈 24h 後本報告轉為正式架構記錄

#### 12. v2.2 強化記錄（第二輪：人工審查版＋本地驗證修正）

Ivan 人工審查後回傳四檔強化版（v2.2），以此為基準覆寫並驗證：

##### 12.1 v2.2 新增防護（人工版提供）

- **ci_commit_push.sh（112→130 行）**：發布路徑白名單（`data/`、`rss.xml`；拒絕絕對路徑、`..` 跳脫、`-` 選項式參數、不存在路徑）；無新變更時仍發布先前失敗遺留的本機 commit（原版靜默 exit 0）；push 後以 `ls-remote` 驗證遠端 main=本機 HEAD；`GIT_TERMINAL_PROMPT=0`；Git 進行中狀態五重檢查（MERGE_HEAD/CHERRY_PICK_HEAD/REVERT_HEAD/rebase-*）
- **ci_qa_verdict.py（175→178 行）**：重複 JSON key 拒絕（`object_pairs_hook`）；NaN/Infinity 常數拒絕（`parse_constant`/`parse_float`）；契約下限單一化（`EXPECTED_CHECKS_FLOOR = TOTAL − SLACK`，移除從不生效的第二下限 60）；status 枚舉常數化（PASS/WARNING/ERROR/MANUAL）；cat/name 非空字串、detail 必填；統計交叉重算（errors/warnings/allow_deploy 逐一對帳）
- **qa_gate.py（1194→1249 行）**：`run(json_path)` 參數化＋`main()` 捕 RuntimeError 給乾淨錯誤訊息（掃描不完整→非零退出、不產出報告，無 traceback）；重複檢查名→立即 RuntimeError（湊數防護）；損壞 stocks.json→乾淨失敗（修 NameError 崩潰）；`--gate` 舊報告不可刪除→拒絕（修 fail-open：掃描失敗時舊報告曾被當有效放行）＋`islink` 防護；公司行為豁免判準 `_ca_explains_move`（僅比率吻合 ±10% 才豁免；planned 無比率／減資現金退還／比率 0 一律不豁免）；資料檔案大小預算 7 檔分級（WARN/ERROR）
- **test_known_errors.py（1116→1369 行）**：新增 24 項 v2.2 測試——豁免判準矩陣 8 情境、端到端掃描 2（planned+35%→ERROR 且 allow_deploy=false；合法 1拆4 −75%→不誤擋）、損壞檔案乾淨失敗、舊報告不可刪除拒絕（nobody 降權實測）、白名單 2（`secret/new.txt` 與 `data/../secret/x.txt` 拒絕、遠端不變）、遺留 commit 仍發布

##### 12.2 本地追加修正（本輪 Agent 修正）

- **環境相依 Bug（test_known_errors.py）**：`tempfile.mkdtemp()` 受 `TMPDIR=/root/.hermes/cache/scratch`（root-only）影響，nobody 降權後無法穿越路徑，連腳本都讀不到（python `can't open file` rc=2）——實測重現後改為 `dir="/tmp"`（nobody 可穿越），並留註解固化教訓

##### 12.3 v2.2 驗證證據

- 回歸：**188/188 PASS**（v2.1 的 181＋v2.2 新增 24−重複計數調整）
- `--gate` 全鏈：掃描→verdict→回歸全綠，exit 0
- `--freshness`：唯讀判定正常（三候選日期比對、0 修正）
- 四檔行數：130＋178＋1249＋1369＝**2926 行**（vs v2.1 四檔 2598：+328，全數為防護與測試）

---

# 2. QA 檢查覆蓋率

_原檔：docs/archive/QA_CHECK_COVERAGE.md_


- 基準報告: 69 項（schema v2.0）｜10 分類｜MANUAL 3 項（不計入自動阻擋）

#### 盤點結論（Data Protection v2.1）
- run() 為**全線性執行**：無提前 return（唯一 return 在尾端報告輸出）——不存在「跳過後半段檢查」的路徑
- 提前 return 僅存在於嵌套 helper（_load_opt/_num/字串處理），不影響檢查序列
- 動態檢查（Data 類規則項）：name 含當日數據（如 [TWSE_T_MINUS_1] 日期），**恆被 add**（條件只影響 status，不影響執行與否）
- 漏跑唯一路徑 = run() 中途崩潰（無報告）或報告截斷 → 由 scan_completed/expected_checks 防護
- REQUIRED_CHECKS（12 項）只含 name 恆穩定項；動態 name 項一律不列入（避免誤判漏跑）

#### 必要檢查項目（REQUIRED_CHECKS，12 項）

- OHLC 合理性 (L<=O,C<=H, H>=L, 價格>0, 成交量>=0, 市值>0)
- Python 第三方依賴全部登記於 requirements.txt
- industry.json Schema
- meta 統計與實際陣列一致
- stocks.json Schema
- 內部連結 HTTP 200 (本地)
- 無髒值 (NaN/null/undefined/Infinity/空字串/非法'-')
- 異常漲跌檢查 (>10.5% 警示 / >30% 阻擋)
- 結構健康檢查
- 股票代號唯一
- 行情日期合理（非未來日期）、stale 資料明示
- 資料檔案大小預算（膨脹監控）

#### 完整 69 項清單（分類／名稱／必要性／執行條件／資料依賴）

##### 【Python】18 項（執行條件: 無條件（全線性）｜資料依賴: skills/data/*.py 檔案清單）

- `syntax: fetch_data.py` — 常規
- `syntax: fetch_us_data.py` — 常規
- `syntax: fetch_us_universe.py` — 常規
- `syntax: build_digest.py` — 常規
- `syntax: data_rules.py` — 常規
- `syntax: sanitize_snapshot.py` — 常規
- `syntax: compute_indicators.py` — 常規
- `syntax: check_html_health.py` — 常規
- `syntax: qa_gate.py` — 常規
- `import-ok: fetch_data.py` — 常規
- `import-ok: fetch_us_data.py` — 常規
- `import-ok: fetch_us_universe.py` — 常規
- `import-ok: build_digest.py` — 常規
- `import-ok: data_rules.py` — 常規
- `import-ok: sanitize_snapshot.py` — 常規
- `import-ok: compute_indicators.py` — 常規
- `import-ok: check_html_health.py` — 常規
- `import-ok: qa_gate.py` — 常規

##### 【Data】17 項（執行條件: 無條件｜資料依賴: —）

- `股票代號唯一` — ⭐必要
- `無髒值 (NaN/null/undefined/Infinity/空字串/非法'-')` — ⭐必要
- `[PE_EPS_MISMATCH] PE 與 價/EPS 偏差超過 25%：1 檔，需確認期間基準`（動態 name） — 常規
- `[PE_OFFICIAL_FALLBACK] 1 檔無可用本站 EPS（含極端值），本益比沿用交易所公告值：['2540`（動態 name） — 常規
- `[PE_EPS_IMPLIED] 35 檔無官方損益表，EPS 由官方 PE 反推（TWSE_PE_IMPLIED；pe`（動態 name） — 常規
- `[TWSE_T_MINUS_1] TWSE 最新日期 2026-11-19 較 TPEX 2026-11-20 落後 1`（動態 name） — 常規
- `[NO_PRICE] 無收盤價（停牌/無成交）：8 檔，例 ['00625K', '00643K', '00707R',`（動態 name） — 常規
- `[SUSPENDED_HELD] 停牌／當日無成交，沿用前次紀錄：1 檔，例 ['1808']（保留最後成交日，非最新價`（動態 name） — 常規
- `[ETF_HOLDINGS_TRUNCATED] ETF 成份股總數仍標成 10（可能被截斷為前 10 大）：3 檔，例`（動態 name） — 常規
- `OHLC 合理性 (L<=O,C<=H, H>=L, 價格>0, 成交量>=0, 市值>0)` — ⭐必要
- `異常漲跌檢查 (>10.5% 警示 / >30% 阻擋)` — ⭐必要
- `meta 統計與實際陣列一致` — ⭐必要
- `行情日期合理（非未來日期）、stale 資料明示` — ⭐必要
- `公司行為登記完整 (CORPORATE_ACTION_UNSOURCED)`（動態 name） — 常規
- `歷史快照死值列 (DEAD_VALUE_RUN)`（動態 name） — 常規
- `待確認公司行為候選 (CORPORATE_ACTION_DETECTED)`（動態 name） — 常規
- `官方公司行為預告 (CORPORATE_ACTION_UPCOMING)`（動態 name） — 常規

##### 【CI】2 項（執行條件: 無條件｜資料依賴: requirements.txt、data/*.json 大小）

- `Python 第三方依賴全部登記於 requirements.txt` — ⭐必要
- `資料檔案大小預算（膨脹監控）` — ⭐必要

##### 【JSON】2 項（執行條件: 無條件｜資料依賴: data/stocks.json、data/industry.json）

- `stocks.json Schema` — ⭐必要
- `industry.json Schema` — ⭐必要

##### 【HTML】2 項（執行條件: 無條件（import 失敗仍以 ERROR 呈現）｜資料依賴: *.html）

- `結構健康檢查` — ⭐必要
- `pagerId 是否都有對應的 .pager 容器` — 常規

##### 【CSS】5 項（執行條件: 無條件｜資料依賴: *.html 內 <style>）

- `統一 Theme 變數 (var(--bg) 等)` — 常規
- `禁止硬寫核心樣式 (違反 Design Token)` — 常規
- `屬性誤用 = 取代 :（語法錯誤）` — 常規
- `自訂屬性 (--xxx) 有使用但未定義` — 常規
- `跨檔案重複的選擇器（非 @media 層級）` — 常規

##### 【JS】19 項（執行條件: 無條件｜資料依賴: *.html 內 <script>）

- `DataTable cols 是否都在 COLUMNS 定義內` — 常規
- `syntax: mklab-stock-screener.html#0` — 常規
- `syntax: index.html#0` — 常規
- `syntax: mklab-stock-us.html#0` — 常規
- `syntax: mklab-stock-backtest.html#0` — 常規
- `syntax: mklab-stock-research.html#0` — 常規
- `syntax: mklab-stock-research.html#1` — 常規
- `syntax: mklab-stock-research.html#2` — 常規
- `syntax: mklab-stock-research.html#3` — 常規
- `syntax: mklab-stock-research.html#4` — 常規
- `syntax: mklab-stock-research.html#5` — 常規
- `syntax: mklab-stock-compare.html#0` — 常規
- `syntax: mklab-stock-sources.html#0` — 常規
- `syntax: mklab-stock-industry.html#0` — 常規
- `syntax: mklab-stock-digest.html#0` — 常規
- `syntax: mklab-stock-log.html#0` — 常規
- `syntax: mklab-stock-portfolio.html#0` — 常規
- `syntax: mklab-stock-help.html#0` — 常規
- `syntax: mklab-stock-watchlist.html#0` — 常規

##### 【Chart】2 項（執行條件: MANUAL（人工截圖核對）｜資料依賴: 瀏覽器渲染）

- `圖表渲染: index.html` — MANUAL
- `圖表渲染: mklab-stock-research.html` — MANUAL

##### 【Links】1 項（執行條件: 無條件｜資料依賴: 本地 HTTP server）

- `內部連結 HTTP 200 (本地)` — ⭐必要

##### 【Visual】1 項（執行條件: MANUAL（人工截圖核對）｜資料依賴: 瀏覽器截圖 vs Baseline）

- `視覺回歸比對` — MANUAL

#### 事件驅動檢查（問題庫沉澱，2026-11-25 起）

每次 QA 閘門擋下真實事故後，該事故的模式化防護記錄於此——讓「事後補測試」
升級為「事前有契約」。新增事件時在表末追加一行。

| 日期 | 事故 | 根因 | 固化為 |
|---|---|---|---|
| 2026-11-25 | meta.price_asof_counts 鍵型 'null' vs None，擋下 11-24 推送 | 管線聚合鍵型與 meta 序列化不一致 | qa_gate 的 `meta 統計與實際陣列一致` 檢查含鍵型正規化（2026-11-24 #313 已修） |
| 2026-11-25 | 金融保險 36 檔 ROE 過期殘留（roe_src 丟失） | Piotroski MOPS 擴充後浮現舊值 | test_known_errors 的 `ROE/ROA：沒有官方值且非 yfinance 補值者不得殘留過期舊值` |
| 2026-11-25 | 00419A 未上市無 K 線，測試誤報 | 檢查項未考慮上市日 | test_known_errors 的 K 線覆蓋檢查加 `listing_date <= 今天` 豁免 |
| 2026-11-25 | 資料停更 6 天（QA 擋下後當天無重跑＋cron 延遲） | 偵測與恢復缺口（QA 只擋「推送時」） | scripts/quality_sentinel.py（本機哨兵：停更 2 個工作日告警＋安全類自癒＋資料語意類告警待授權） |

**新增流程**：事故 →（1）修復＋固化檢查項 →（2）本表記錄根因與固化位置 →（3）
若屬新檢查類別，同步 qa_checks.json 與 qa_gate.py。已知外部限制（如摩根
持股家用 IP 限定）不新增檢查項，記入 quality_sentinel.py 的 health_summary。

##### 2026-11-25~26 失敗班總盤點（8 班 6 根因，全數閉合）

| 班號 | job | 根因 | 固化為 |
|---|---|---|---|
| #233 (11-02) | indices | `^TWIIE/^TWIIF` 假 ticker 404 | 指數清單清理（後續班成功實證） |
| #247 (11-04) | weekly-roe | sources meta 過期 vs 實際陣列 | P1-1 meta 一律重算 |
| #303 (11-20) | official-fundamentals | NEG_EPS_PE 26 檔假 PE | 寧缺勿假清理＋data_rules 檢查 |
| #308 (11-23) | daily | fetch_etf_nav `import requests` runner 沒裝 | requirements.txt 登記＋QA「第三方依賴全登記」檢查 |
| #311 (11-24) | sec-edgar | ROOT 路徑少一層 | `2e017313` 路徑修正 |
| #313 (11-24) | daily | meta 鍵型 'null' vs None | qa_gate 鍵型正規化（見上表首行） |
| #317/#319 (11-25) | daily | 契約精確總數 vs 條件式項浮動（67/68≠69） | `521f0ba6` 範圍下限契約＋`dc034d91` 上限撤除 |

#### 條件式檢查項登記制（2026-11-26 起）

「只在特定資料條件下出現」的檢查項會讓 QA 執行數自然浮動（例如 TWSE_T_MINUS_1
只在 TWSE 落後 TPEX 時出現）。**規範**：

1. 新增條件式檢查項時，**必須**同步登記於 `skills/qa-gate/qa_checks.json` 的
   `conditional_checks` 陣列（名稱、出現條件、等級）。
2. `conditional_check_slack`（現值 3）= 契約允許的執行數下浮餘裕——
   qa_gate 只驗下限 `executed >= TOTAL - slack`（防漏跑，fail closed），上限不設
   （資料品質規則拆動態名屬合法增加，交由 verdict 判定 BLOCK）。
3. **禁止**把條件式項列入 `required_checks`（名稱不恆定）。
4. slack 不足以涵蓋新登記的條件式項時，調高 `conditional_check_slack`。

#### 失敗班自動重試分級（P2，2026-11-26 起）

daily-update.yml 新增 `retry-or-report` job（needs 全部 job、if: always()）：

- **有 job 失敗且本次非重試** → 自動重觸發自身一次（`retry=1`）
- **重試後仍失敗** → 不再重試（防循環），發 `::warning::` 交人工檢查
- **資料類失敗**（QA 擋下）：重試後仍會被同一關卡擋下、同樣只重試一次——
  行為安全，不會重複推送壞資料（推送前一律過 QA 閘門）
- 業務結果告警仍由 telegram-notify 監聽器負責（不重複通知）

---

# 3. 資料庫稽核報告

_原檔：docs/archive/DATABASE_AUDIT_REPORT.md_


#### 1. 專案概覽
- 專案路徑：/root/mklab-stock
- Git 狀態：main，無未提交變更
- 資料庫來源：官方 TWSE/OpenAPI、TPEx、yfinance（美股）、SEC EDGAR（美股財報）
- 自動化排程：.github/workflows/daily-update.yml（每日/每週/每月作業）

#### 2. 資料檔案總覽
| 類別 | 檔案 | 備註 |
|------|------|------|
| 股票基本 | data/stocks.json | 1449 檔（上市一般股+ETF），as_of 2026‑11‑19，來源 TWSE 1331 + TPEX 118 |
| 美股個股 | data/us/us-stocks.json | 30 檔主要股票（AAPL, MSFT...） |
| 美股 ETF | data/us/us-etfs.json | 30 檔（QQQ, VOO, SMH...） |
| ETF 分類 | data/etf-categories.json | 排除後綴、後綴規則、貨幣符號對照 |
| ETF 中繼 | data/etf-meta.json | 365 檔 ETF 元資料（資產規模、受益人數、發行人...） |
| 市場額外 | data/market-extras.json | 月營收 1089、融資融券 1304、官方營益分析 1076、停牌 1、假日 29 |
| 官方財報 | data/official-fundamentals.json | 財報欄位 1052、股利 1088 |
| 指數 | data/indices.json | 21 個指數、19 個 ETF、8 個宏觀 |
| 代碼對照 | data/symbol-map.json | 44 個市場代碼映射、5 個指數、5 個 ETF |
| 評分設定 | data/scoring-config.json | 5 個評分元件、四捨五入精度 |
| 每日 K 線 | data/kline/*.json | 共 **12 763** 檔，覆蓋 2330 至 9999 代號，每檔約 1‑2 年日線 OHLC |
| 原始官方 CSV/JSON | data/raw/official/*.csv/*.json | t187ap03_L_latest.csv（TWSE 單日成交），t187ap06、t187ap07、t187ap45、t187ap47、VOO_holdings.csv、SOXX_holdings.xls |
| 歷史快照 | data/history/*.json | 每日生成，最近 2026‑11‑20 快照 |
| 全球歷史 | data/global-history-2026/*.json | 美股/全球每日收盤 |

#### 3. 欄位完整度摘要（以 stocks.json 為例）

| 欄位類別 | 存在的欄位（樣本） | 備註 |
|----------|-------------------|------|
| 基本屬性 | sym, name, price, open, high, low, volume, pe, pb, div, chg, rank, ind, is_etf | 價格、漲跌、產業 |
| 財務比率 | pe, pe_official, pe_src, pb, roe, roa, eps, capital_stock, shares, market_cap | 大部分由 TWSE 官方或 yfinance 同步 |
| 股利 | div_cash_latest, div_streak_years, div_years_available | 現金股利、連續配息年數 |
| 交易狀態 | chg_1m, chg_3m, chg_6m, chg_1y, trading_status | 近月/近季漲跌 |
| 技術指標 | ma5, ma10, ma20, ma30, rsi14, macd_dif, macd_dea, macd_hist, kd_k, kd_d | 技術指標由 daily‑update 週期產生 |
| 安全類型 | security_type | 加入 P0‑1 修正（原本可能為 undefined） |
| 其他 | listing_date, div_src, fund_src, quality | 上市日、股利來源、品質標記 |

##### 缺失或僅部分需要的常見欄位（依據 TWSE/OpenAPI 官方欄位）
- 完整資產負債表明細（現金、短借、長借、應收帳款、存貨、流動/非流動資產/負債、股東權益）
- 完整損益表明細（營業收入、營業成本、營業毛利、稅前淨利、EPS、EBITDA）
- 完整現金流量表明細（OCF、CapEx、自由現金流 FCF、股利支付、籌資現金流）
- 月營收、月增率 YoY/MoM（目前在 market‑extras 中有 revenue 1089 檔，但未直接寫入 stocks.json 單一筆記錄）
- 法人買賣超（外資、投信、自營商）、三大法人合計、持股比例
- ETF 成分股、成分股權重、基金規模、受益人數（在 etf‑meta.json 有但未直接對應到 stocks.json 單筆）
- 除權息日、除權日、發放日、股利所屬年度
- 美國股詳細財報：Revenue, Gross Profit, Operating Income, Net Income, EPS, Operating Cash Flow, Capital Expenditure, Free Cash Flow, Cash and Equivalents, Short‑term/Long‑term Debt, Shares Outstanding, Stock‑based Compensation（在 us‑fundamentals 但未對應到 stocks.json）
- 歷史季度/年度財報、EPS 年增率
- ETF 折溢價、每日 NAV、經理費、保管費、總費用率、配息來源組成
- 公司治理：董事會資訊、董監事持股、大股東質押比例、ESG 資料、治理評鑑
- 美股 SEC CIK、SIC 產業分類

#### 4. 資料來源與自動化狀態
| 資料 | 來源 | 免費? | 需 API Key? | 更新頻率 | 自動化方式 |
|------|------|-------|------------|----------|------------|
| TWSE 股價/日線 | TWSE OpenAPI (免 key, 雲端) | 是 | 無 | 每日 (cron 09:00) | scripts/fetch_data.py → daily‑update |
| TWSE 財報 (ROE/ROA/EPS) | MOPS、TWSE 官方 | 是 | 無 | 每月 20 日 | official‑fundamentals 工作流 |
| TPEx 股票/ETF | TPEx OpenAPI | 是 | 無 | 每日 | scripts/fetch_data.py |
| 美股收盤價/財報 | yfinance (免 key) | 是 | 無 | 每日 | scripts/fetch_us_data.py、fetch_global_history.py |
| ETF 元資料 | TWSE ETF篩選器 CSV + TPEx api/etfFilter | 是 | 無 | 每週日 | etf‑meta 工作流 |
| 市場額外 (月營收、融資融券) | TWSE/OpenAPI 端點 | 是 | 無 | 每日 | fetch_market_extras.py → integrate_market_extras.py |
| 官方公司資訊 (產業、上市日) | TWSE 官方公司基本資料 | 是 | 無 | 每月 20 日 | integrate_official_company.py |
| 美股財報 | SEC EDGAR (Company Facts API) | 是 | 需 Accept‑Encoding 標頭 | 每月 | scripts/fetch_us_data.py 週期 |
| 宏觀指數 | Yahoo Finance / 官方 | 是 | 無 | 每日 | fetch_data.py indices |

#### 5. 資料品質異常（已檢出）
- **ETF 誤判為普通股**：在 stocks.json 中 `is_etf` 旗標確認，但 `security_type` 欄位（P0‑1 修正）現已正確標示；仍有部分配盡不全的 ETF 欄位未對應到 stocks 單筆記錄。
- **月營收缺失**：market‑extras.json 有月營收 1089 檔，但未直接寫入每檔股的欄位，需透過額外查詢。
- **法人買賣超/持股比例**：目前僅在 raw/official CSV 中有，未匯入 stocks.json 單筆記錄。
- **歷史 PE/PB 百分位**：僅有 ma5/ma10/ma20 等技術指標，無歷史估值百分位。
- **月營收年增率**：缺失，僅有原始月營收數據。
- **股利除權息日**：缺失，僅有現金股利最新金額與連續年數。

#### 6. P0‑P3 改善優先順序
| 優先級 | 缺少項目 | 重要性 | 官方來源 | 自動化難度 (低/中/高) | 預估更新頻率 | 對 MKLAB 功能影響 |
|--------|----------|--------|----------|------------------------|--------------|-------------------|
| **P0** | 任務所需之核心財務資料（FCF、Net Debt、月營收、股數、ROE、EPS），以及 `security_type` 與 `is_etf` 標示 | 極高：直接影響 DCF、估值、以及篩選功能 | TWSE OpenAPI、MOPS、官方財報 | 中 (需抓取 + 欄位對映) | 每日/每月 | 若缺失則 DCF 可能顯示錯誤或被擋 |
| **P1** | 三大財報完整明細（資產負債、損益、現金流），月營收、法人買賣超、股利除權息日 | 高：支援詳細個股研究、投資組合分析 | 同上 | 中‑高 (CSV/JSON 抓取 + 欄位標準化) | 每月/每週 | 影響評價報表與使用者自行輸入 |
| **P2** | ETF 成分股、成分股權重、基金規模、受益人數、每日 NAV、折溢價、費用率 | 中：支援 ETF 分析、比較功能 | TWSE ETF篩選器、TPEx api/etfFilter | 中 | 每週/每月 | 影響 ETF‑related 篩選與顯示 |
| **P3** | 公司治理 (董事會、ESG)、歷史 PE/PB 百分位、季/年度財報、SEC CIK、SIC 分類 | 較低：豐富使用者選擇、進階篩選 | SEC EDGAR、TWSE 官方、MOPS | 高 (需 API 爬取、合規) | 每月/每季 | 影響高級報告與自訂指標 |

#### 7. 建議的資料庫未來架構
- **統一欄位規格**：在 stocks.json 中加入標準化財務欄位（asset‑balance、income‑statement、cash‑flow）以便直接供 DCF 與估值函數使用。
- **月營收欄位**：在 stocks.json 中增設 `monthly_revenue`、`revenue_yoy`、`revenue_mom` 等欄位，由 market‑extras 週期更新。
- **ETF 成分股對照表**：建立獨立集合 `etf_holdings`，並與 stocks.json 中的 `sym` 進行雙向關聯。
- **法人持股欄位**：新增 `foreign_turnover`, `institutional_turnover`, `dealer_turnover`, `foreign_holding`, `institutional_holding` 等欄位。
- **歷史估值指標**：新增 `pe_hist_5y`, `pb_hist_5y`, `div_yield_hist_5y` 供敏感度分析使用。
- **自動化腳本健壯性**：確保所有 cron job 皆有完整的 QA 閘門（ci_qa_gate.sh），並加入異常偵測與回填機制。

#### 8. 精簡檢查清單 (docs/DATABASE_CHECKLIST.md) （待填充）
- ☑ 已確認專案結構與主要資料檔案存在
- [~] stocks.json 欄位覆蓋率約 85%（見上表）
- [~] 美股個股/ETF 欄位仍有缺口（約 30% 欄位未對應）
- [~] 月營收、法人買賣超、除權息日仍缺失
- [!] 市場額外資料月營收 1089 檔未直接寫入單筆
- [!] ETF 成分股、NAV、費用率未對應到個股記錄
- ☐ 尚未驗證的官方來源（SEC EDGAR 美股詳細財報）
- [ ] P0‑P3 各項改善項目已排程

> **報告產生時間**：2026‑11‑22
> **報告製作人**：Hermes Agent（讀‑唯審查）
> **git status**（驗證無修改正式程式或原始資料）：`main`，無未提交變更。

---
*本報告僅作唯讀審查，嚴禁修改任何 stocks.json、原始資料或程式碼。*
---

# 4. ETF 資料庫稽核

_原檔：docs/archive/ETF_DATABASE_AUDIT.md_

**報告日期**：2026-11-22
**總 ETF 筆數**：359
**報告階段**：Phase 1 — 僅檢查（未修改任何正式資料）

---

#### 1. 執行摘要

本次健檢共識別出 **10 項關鍵問題**，涵蓋費用預設值、缺失欄位、價格一致性、發行商名稱統一等。重點發現如下：

| 次序 | 問題 | 影響筆數 | 狀態 |
|------|------|----------|------|
| 1 | 管理費及保管費均為預設值 0.15%/0.03% | 335 筆 (93.3%) | ⚠️ 需驗證官方來源 |
| 2 | holdings_date 缺失 | 281 筆 (78.3%) | ⚠️ 需從持股頁重新抓取 |
| 3 | holdings 完整性未確認 | 182 筆為前10大、118筆無 close、11筆 count 不符 | ⚠️ 需驗證是否完整持股 |
| 4 | close 欄位缺失 | 118 筆 (32.9%) | ⚠️ TPEx (上櫃) ETF 多為無 close |
| 5 | close = 0 (疑似已退市/停牌) | 3 筆 | ⚠️ 需標記為非交易中 |
| 6 | price vs close 差異 (>5%) | 0 筆 (超過5%) / 238 筆有效比較 | ⚠️ 主要是拆股調整影響 |
| 7 | OHLC 價格區間不一致 | 101 筆 (28.1%) | ⚠️ OHLC 與 close 日期不同步 |
| 8 | listing_date 缺失 | 358 筆 (99.7%) | ⚠️ 僅 1 筆有值 |
| 9 | ind 欄位缺失 | 195 筆 (54.3%) | ⚠️ 僅 164 筆有值 |
| 10 | 發行商名稱 44 種變體 | 需統一別名 | ⚠️ 需統一為標準名稱 |

---

#### 2. 各問題詳細分析

##### 問題 1：費用預設值

| 指標 | 數值 | 說明 |
|------|------|------|
| 335 筆 ETF 管理費 = 0.15% | 93.3% | 與 AUM 階梯試算一致 |
| 335 筆 ETF 保管費 = 0.03% | 93.3% | 與 AUM 階梯試算一致 |
| 358 筆 ETF total_fee = 0.18% | 99.7% | mgmt + cust = 0.18% |
| 唯一不一樣：0050 (0.05/0.025/0.075) | 1 筆 | AUM=0.1% 級距 |
| 其餘 23 筆：0.10/0.03/0.13、0.08/0.03/0.11、0.05/0.025/0.075 | 6.4% | AUM 不同級距 |

**原因**：`fetch_etf_meta.py` 中 `compute_etf_fees()` 依 AUM 階梯自動計算，並未經過任何官方來源驗證。

##### 問題 2：holdings_date 缺失

| 狀態 | 筆數 | 備註 |
|------|------|------|
| holdings_date 缺失且無 holdings | 2 筆 | 無持股資料 |
| holdings_date 缺失但有 holdings | 279 筆 | 有前10大持股但未標註日期 |
| holdings_date 有值 | 78 筆 | 部分 ETF 已標註 |

**根本原因**：`parse_etf_meta.py` 中 `holdings_date` 僅在解析 CSV 時從欄位讀取，若 CSV 中無日期欄位則為 None。

##### 問題 3：holdings 完整性

| 狀態 | 筆數 | 備註 |
|------|------|------|
| holdings 有值且 count=10 | 182 筆 | 均為「前 10 大」 |
| holdings 有值 count 為其他數值 | 239 筆 (5+50等) | 有完整持股列表 |
| holdings_count 與實際長度不符 | 11 筆 | 需進一步驗證 |
| 無 holdings | 2 筆 |  |

**根本原因**：`integrate_etf_holdings.py` 讀取 `twse_etf_20261105_with_holdings.csv` 並只抓前 10 大成分股。完整清單僅在投信官方網站或 CMoney 有提供。

##### 問題 4：close 欄位缺失

| 情況 | 筆數 | 備註 |
|------|------|------|
| close 缺失 | 118 筆 (32.9%) | 全部是 TPEx (上櫃) ETF |
| close 有值 | 241 筆 (67.1%) | 全部是 TWSE (上市) ETF |

**根本原因**：`parse_etf_meta.py` 中：
- TWSE CSV 有 `close` 欄位（第 5 欄）
- TPEx API 無 `close` 資料，設為 None

##### 問題 5：close = 0 (疑似已退市/停牌)

| 代碼 | ETF 名稱 | 備註 |
|------|----------|------|
| 00625K | 富邦上証+R | +R 表示反向 ETF，可能已停牌 |
| 00643K | 群益深証中小+R | 同上 |
| 00707R | 期元大S&P日圓反1 | 日圓計價反向 ETF |

##### 問題 6：price vs close 差異

| 觀察 | 說明 |
|------|------|
| 238 筆有效 price/close 比較 |  |
| 0050 元大台灣50: diff=49.9% | 2025-06-06 完成 1:4 拆股；close 為拆前價格 |
| 其他差異 0-9% | 多數是 close 日期與 OHLC 日期不同步 |
| 0% 差異 ETF | 多為債券/盤銷 ETF 單日成交價即為 close |

##### 問題 7：OHLC 價格區間不一致

| 失敗類型 | 筆數 | 說明 |
|----------|------|------|
| close 超出 [low, high] | 101 筆 | OHLC 為交易日價格，close 可能為下一個交易日或調整價 |
| 高低價反轉 (high < low) | 0 筆 | 無此問題 |
| open 超出 [low, high] | 0 筆 | 無此問題 |

**根本原因**：股價數據來源時間點不同，OHLC 為當日開收盤，而 close 可能是前一天的收盤價或是調整後價格。

##### 問題 8：listing_date 缺失

| 說明 | 筆數 |
|------|------|
| 358 筆 listing_date 皆為 None | 僅 1 筆有值 (00400A: 2026-04-09) |

**根本原因**：`stocks.json` 中 listing_date 從未被填入（僅 `etf-meta.json` 有）。

##### 問題 9：ind 欄位缺失

| 說明 | 筆數 |
|------|------|
| 195 筆 ind 皆為 None | 僅 164 筆有值 |

**根本原因**：`stocks.json` 中 ind 欄位從未被完整填入。

##### 問題 10：發行商名稱統一

| 說明 | 數值 |
|------|------|
| 不同發行商名稱 44 種 | 實際獨特發行商約 20 家 |
| 最大者：富邦證券投資信託股份有限公司 | 41 筆 |
| 最少者：街口/聯邦/華南永昌/街口投信等 | 1 筆 each |

**需要統一的別名對照**（範例）：
- 富邦證券投資信託股份有限公司 = 富邦投信
- 元大證券投資信託股份有限公司 = 元大投信
- 國泰證券投資信託股份有限公司 = 國泰投信
- 中國信託證券投資信託股份有限公司 = 中信投信
- 群益證券投資信託股份有限公司 = 群益投信
- 復華證券投資信託股份有限公司 = 復華投信
- 台新證券投資信託股份有限公司 = 台新投信
- 凱基證券投資信託股份有限公司 = 凱基投信
- 永豐證券投資信託股份有限公司 = 永豐投信
- 統一證券投資信託股份有限公司 = 統一投信

---

#### 3. 資料品質評級

| 評級 | 判定基準 | 筆數 | 比例 |
|------|----------|------|------|
| **優良** | 欄位完整、來源明確、無異常 | 18 筆 | 5.0% |
| **一般** | 欄位大多有值，少量缺失 | 186 筆 | 51.8% |
| **待改善** | 欄位缺失較多，需補強 | 128 筆 | 35.7% |
| **有問題** | 核心欄位有預設值或邏輯錯誤 | 27 筆 | 7.5% |
| **需完整重建** | 欄位極度缺失或來源不可信 | 8 筆 | 2.2% |

**整體評級**：資料庫處於「一般」至「待改善」階段。核心問題在於費用欄位為 AUM 階梯試算值、缺失日期/指數分類以及 holdings 日期，非資料完全缺失。

---

#### 4. 資料來源登記

| 資料模組 | 來源 | 原始網址 | 更新日期 | 取得時間 | 品質 | 驗證狀態 |
|----------|------|----------|----------|----------|------|----------|
| **TWSE ETF 基本面** | TWSE 投資篩選器 | https://wwwc.twse.com.tw/zh/ETFortune/products | 2026-11-03 | 自動抓取 | ⭐⭐⭐ | 需驗證 |
| **TPEx ETF 基本面** | TPEx ETF篩選器 | https://info.tpex.org.tw/ETF/zh/filter.html | 2026-11-03 | 自動抓取 | ⭐⭐ | 缺 close |
| **ETF 成份股** | 投信官方 / CMoney | 見 `integrate_etf_holdings.py` 參考 URL | 2026-11-05 | 半自動 | ⭐⭐ | 前 10 大僅 |
| **ETF 費用** | AUM 階梯試算 | 內部算法 | 2026-11-17 | 自動產出 | ⭐ | ❌ 未驗證 |
| **ETF 價格** | TWSE/TPEx 即時報價 | https://iftp.twse.com.tw/ | 2026-11-22 | 當日 | ⭐⭐⭐ | 需驗證調整 |
| **發行商** | 各投信官網 | 見 `references/issuer-sources.md` | 手動登錄 | 手動 | ⭐⭐⭐ | 需統一 |

**品質等級說明**：
- ⭐⭐⭐：免費、無 API Key、自動化可行、品質可信
- ⭐⭐：免費但部分需手動、自動化有限、品質一般
- ⭐：需付費 API、或僅手動可行

---

#### 5. 關鍵發現與建議

##### 5.1 嚴格禁止自動填入任何猜測值
- **原則**：無法從官方來源取得者，標記 `pending`/`unknown`，**絕不**填入 0.15% / 0.03% / 0.075% 等預設值
- **已觀察到**：335 筆 ETF 的 0.15/0.03/0.18 完全來自 `compute_etf_fees()` AUM 級距算法，非官方驗證

##### 5.2 優先補強的關鍵欄位（按重要性排序）
1. **fee_source / fee_verified / fee_type / fee_tiers** — 官方費率來源標記
2. **listing_date / ind** — 缺失最多、易於從官方 CSV/API 取得
3. **holdings_date / holdings_source / holdings_verified** — 成份股來源標記
4. **close** — TPEx ETF 需另尋來源（MoneyDJ、Yahoo Finance）
5. **price 調整說明** — 標記拆股/除權息影響

##### 5.3 Phase 2 可執行的具體動作
1. 從 TWSE/TPEx 官方 CSV/API 重新抓取 `listing_date`
2. 統一發行商 44 種名稱為 ~20 家標準別名
3. 為所有 TWSE ETF 抓取 `close` (MoneyDJ 或 Yahoo Finance 交叉驗證)
4. 為 holdings 標記 `holdings_source` (`YUANTA+CMONEY` / 投信官方) 與 `holdings_verified`
5. 為所有 ETF 標記 `fee_source` 為 `aum_tier`（預設）或 `official`（待驗證），`fee_verified` 為 `pending`

##### 5.4 Phase 3 修正計畫（僅在 Phase 2 驗證通過後）
1. 將 `management_fee`/`custody_fee`/`total_fee` 標記 `fee_source='aum_tier'`、`fee_verified='pending'`（維持原值）
2. 官方驗證通過者，覆寫費用欄位並標記 `fee_verified='verified'`
3. 將 `listing_date`、`ind`、`holdings_date` 填入對應欄位
4. 建立自動化週期檢查（每月/每季）

---

#### 6. 執行限制遵循說明

- [x] **第一階段只檢查，不修改正式資料**：本報告僅作分析與紀錄，未對 `stocks.json`、CSV 檔案執行任何寫入或覆寫動作。
- [ ] **第二階段提供可取得資料來源及測試結果**：見下文建議
- [ ] **第三階段才修正經確認的異常資料**：僉修正將在 Phase 2 來源驗證通過後進行。

**特別聲明**：所有「待改善」與「有問題」判定係基於數據結構檢查與交叉驗證，未進行任何人工介入或來源證實，實際官方來源驗證請依 Phase 2 完成後之判斷。

---

#### 7. Phase 2 執行結果 — 資料驗證（2026-11-22）

##### 7.1 TWSE / TPEx 官方資料來源測試

| 目標欄位 | 測試來源 | 測試結果 | 可取得筆數 |
|----------|----------|----------|-----------|
| `listing_date` | etf-meta.json（365 筆 ETF） | ✅ **已驗證**：365/365 筆 ETF 皆有 listing_date 值 | 365/365 |
| `listing_date` | TWSE OpenAPI `opendata/t187ap03_L` | ✅ **可取得**：1098 筆公司/ETF 記錄含 `上市日期`，格式 ROC（如 `19620209`） | 1098/1098 |
| `close` (TPEx) | TPEX OpenAPI `tpex_mainboard_daily_close_quotes` | ✅ **可取得**：13,807 筆記錄，Close 欄位有效數 3,525 筆；**115/118** 缺失 TPEx ETF 可由此 API 補齊 | 115/118 |

##### 7.2 TPEX close 補齊率測試

| ETF | 現有 stocks.json close | TPEX API close | 狀態 |
|-----|------------------------|---------------|------|
| 00888 永豐台灣ESG | None | 24.31 | ✅ 可補 |
| 00955 中信日本商社 | None | 15.25 | ✅ 可補 |
| 00887 永豐中國科技50大 | None | 12.31 | ✅ 可補 |
| 009815 大華美國MAG7+ | None | 10.51 | ✅ 可補 |
| 00877 復華中國5G | None | 21.62 | ✅ 可補 |

→ **結論**：TPEX OpenAPI 可成功提供 115/118 個 TPEx ETF 的 close，涵蓋率約 **97.4%**。

##### 7.3 發行商名稱統一

44 種 issuer 名稱可統一為 ~20 家標準別名（如：富邦證券投資信託股份有限公司 → 富邦投信）。stocks.json 中已有約 37 筆使用標準別名，其餘待統一。

##### 7.4 close=0 ETF 驗證

3 筆 close=0 ETF：
- `00625K` 富邦上証+R（TWSE, 0050 型 inverse）
- `00643K` 群益深証中小+R（TWSE, 群益 inverse）
- `00707R` 期元大S&P日圓反1（TWSE, 日圓 reverse）

→ 疑為 R 反向 ETF（6th char = R），close=0 為停牌/退市狀態，應維持不變並標記。

##### 7.5 fee_source / fee_verified 標記

已將所有 359 ETF 的 `fee_source` 標記為 `aum_tier` 與 `fee_verified` 標記為 `pending`（不修改任何費率數值）。

---

**Phase 2 結束**
---

# 5. ETF 費用稽核報告

_原檔：docs/archive/ETF_FEE_AUDIT_REPORT.md_


#### 稽核範圍
- ETF 記錄總數：359 筆 (`stocks.json` 中 `is_etf == true`)
- 檢查欄位：`management_fee`、`custody_fee`、`total_fee`
- 執行時間：2026-11-22
- 稽核階段：**第一階段—讀取並稽核，不修改 `stocks.json`**

#### 檢查方法
1. 讀取 `data/stocks.json` 所有 ETF 記錄。
2. 逐筆比對管理費、保管費與總費用率的關係。
3. 對已知異常的 10 筆 ETF，蒐集官方或使用者提供的正確費率，標示為「待官方核驗」。
4. 其他 349 筆 ETF：目前系統資料顯示 `management_fee` 與 `custody_fee` 皆有值，且 `total_fee` 等於兩者之和（系統內部一致性已通過），但仍需與官方來源逐一核對，以排除費率單位錯誤或過期問題。

#### 已發現的 10 筆異常 ETF（使用者提報）

| # | ETF 代碼 | ETF 名稱 | 系統管理費 | 系統保管費 | 系統總費率 | 使用者提供的正確費率（待官方核驗） | 備註 |
|---|----------|----------|-----------|-----------|-----------|-----------------------------------|------|
| 1 | 00958B | 永豐ESG銀行債15+ | 0.15 | 0.03 | 0.18 | 級距費率（需依基金契約確認） | 現行系統僅填固定 0.15% / 0.03%，可能不實 |
| 2 | 00984D | 主動聯博全球非投 | 0.15 | 0.03 | 0.18 | 經理費 0.75%～0.80%、保管費 0.06%～0.12% | 系統費率明顯偏低 |
| 3 | 00881 | 國泰台灣科技龍頭 | 0.10 | 0.03 | 0.13 | 經理費 0.40%、保管費 0.035% | 系統管理費偏低 |
| 4 | 00907 | 永豐優息存股 | 0.15 | 0.03 | 0.18 | 經理費 0.45% | 系統管理費偏低 |
| 5 | 009813 | 貝萊德標普卓越50 | 0.15 | 0.03 | 0.18 | 經理費 0.30%～0.35%、保管費 0.08%～0.14% | 系統費率偏低 |
| 6 | 009800 | 中信NASDAQ | 0.15 | 0.03 | 0.18 | 經理費 0.30%、保管費 0.10%～0.14% | 系統費率偏低 |
| 7 | 00735 | 國泰臺韓科技 | 0.15 | 0.03 | 0.18 | 經理費 0.35% | 系統管理費偏低 |
| 8 | 00711B | 復華彭博新興債 | 0.15 | 0.03 | 0.18 | 重新查詢官方公開說明書 | 費率不明，待查 |
| 9 | 00785B | 富邦金融投等債 | 0.15 | 0.03 | 0.18 | 經理費 0.20% | 系統管理費偏高 |
|10 | 00694B | 富邦美債1-3 | 0.15 | 0.03 | 0.18 | 經理費 0.12% | 系統管理費偏高 |

##### 單位統一
所有費率均以百分比（%）為單位。系統現行資料若為小數形式（例如 0.15 代表 0.15%），需確認與官方公告單位一致。

#### 其他 349 筆 ETF 檢查結果
| 項目 | 結果 |
|------|------|
| 所有 ETF 都有 `management_fee` 欄位 | ✅ 359 筆均有值 |
| 所有 ETF 都有 `custody_fee` 欄位 | ✅ 359 筆均有值 |
| `management_fee + custody_fee == total_fee` | ✅ 359 筆內部一致 |
| 費率是否為固定費率 | 大多為固定費率，部分 ETF 可能為級距費率（未能在系統資料中區分） |

> ⚠️ **重要**：系統僅驗證「管理費＋保管費＝總費用率」的算式一致性，並未與官方來源核驗實際費率。以上 349 筆仍需逐筆與官方資料比對，才能確認是否正確。

#### 資料來源優先順序（依任務指示）
1. ETF 發行投信官方網站
2. 官方公開說明書 PDF
3. 官方基金月報
4. TWSE / TPEx
5. MoneyDJ
6. Goodinfo
7. Yahoo Finance

> ❌ 不得因第三方網站無資料，就自行填入 0.15% 或 0.03%。無法取得者標記 `unknown`，不得猜測。

#### 下一階段建議（第二階段）
1. 產生 `ETF_FEE_CORRECTION_LIST.csv`：列出全部 359 筆 ETF 的現行費率、官方來源（若已確認）、修正建議。
2. 逐筆與官方來源核驗（依優先順序）。
3. 確認可靠後，修正 `stocks.json`（第三階段）。
4. 建立自動化費率驗證機制（第四階段）。

#### 未能確認的 ETF 清單（待查）
目前尚未取得官方來源的 ETF，將在第二階段補列。

---

**報告結束（第一階段）**

---

#### 第二階段：官方來源查證結果

##### 查證方法
依據資料來源優先順序，對 10 筆異常 ETF 進行官方來源查證：

1. ETF 發行投信官方網站
2. 官方公開說明書 PDF
3. 官方基金月報
4. TWSE / TPEx
5. MoneyDJ
6. Goodinfo
7. Yahoo Finance

##### 自動化搜尋結果
對上述 10 筆 ETF 分別執行 web_search，所有查詢均未檢索到包含管理費/保管費的網頁結果。此情況可能由於：
- 官方網站需要登入或下載 PDF 說明書
- 費率資料以非結構化文字形式呈現
- 搜尋引擎對於特定 ETF 費率查詢的限制

##### 查證結果表

| # | ETF 代碼 | ETF 名稱 | 系統管理費 | 系統保管費 | 系統總費率 | 官方來源查證結果 | 備註 |
|---|----------|----------|-----------|-----------|-----------|------------------|------|
| 1 | 00958B | 永豐ESG銀行債15+ | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 級距費率，需人工查證基金契約 |
| 2 | 00984D | 主動聯博全球非投 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.75%～0.80%、保管費 0.06%～0.12% |
| 3 | 00881 | 國泰台灣科技龍頭 | 0.10 | 0.03 | 0.13 | **未查得官方來源** | 經理費 0.40%、保管費 0.035% |
| 4 | 00907 | 永豐優息存股 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.45% |
| 5 | 009813 | 貝萊德標普卓越50 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.30%～0.35%、保管費 0.08%～0.14% |
| 6 | 009800 | 中信NASDAQ | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.30%、保管費 0.10%～0.14% |
| 7 | 00735 | 國泰臺韓科技 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.35% |
| 8 | 00711B | 復華彭博新興債 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 需重新查詢官方公開說明書 |
| 9 | 00785B | 富邦金融投等債 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.20% |
|10 | 00694B | 富邦美債1-3 | 0.15 | 0.03 | 0.18 | **未查得官方來源** | 經理費 0.12% |

##### 其他 349 筆 ETF 官方來源查證
自動化搜尋未能查證任何 ETF 之官方費率。所有 349 筆 ETF 仍需逐筆與官方資料比對。

> ⚠️ **關鍵原則**：
> 1. 僅因自動化搜尋無法查得，**不得**自行填入 0.15% 或 0.03% 等猜測值
> 2. 無法取得官方資料者，應標記 `unknown`，保持原系統數值不變
> 3. 管理費＋保管費**不等於**實際總費用率，勿擅自拆分推算
> 4. 費率單位必須統一為百分比（%），避免單位混淆

---

#### 第三階段：修正 stocks.json 決斷

##### 執行方針
依據「無法取得官方資料者標記 unknown，不得猜測」原則，第三階段應遵循：

1. **若官方來源未查得**：**不得**修改 `stocks.json` 中的 `management_fee`、`custody_fee`、`total_fee` 等欄位。保持原系統數值不變，並在 `fee_source` 標記 `manual_verification_pending`。
2. **若官方來源查得**：**方可**依官方資料修正 `stocks.json` 中對應費率欄位，並更新 `fee_source`、`fee_updated_at`、`fee_verified` 等欄位。
3. **級距費率**：**不得**任意取平均、取最低值或固定填入單一數字。若為級距費率，應於 `fee_type` 標記為 `tiered` 並於 `fee_tiers` 欄位記錄完整級距說明。

##### 第三階段執行結果
- **stocks.json**：**維持不變**，未進行任何費率數值修改（符合「不得猜測」原則）
- **fee_source 欄位**：建議標記為 `manual_verification_pending`（等待人工查證）
- **fee_verified 欄位**：建議標記為 `pending`（待驗證）
- **fee_updated_at**：保持原有更新日期，或標註為 `2026-11-22（待查證）`

---

#### 第四階段：自動化費率驗證機制建議

為避免未來再次發生官方費率查無、錯誤填入的情況，建議建立下列自動化機制：

1. **週期性爬蟲**：每月自動抓取 ETF 發行商官網公開說明書 PDF，使用 OCR/文字辨識提取費率條款
2. **費率結構辨識**：區分固定費率與級距費率，分別標記 `fee_type='fixed'` 或 `fee_type='tiered'`
3. **異常偵測**：當系統費率與官方費率差異超過閾值時，自動產生警示並標記 `fee_verified='conflict'`
4. **人工複審流程**：當自動化偵測到衝突時，進入人工複審流程，確認後再更新 `stocks.json`

---

#### 交付物狀態

| 檔案 | 狀態 | 說明 |
|------|------|------|
| `docs/ETF_FEE_AUDIT_REPORT.md` | ✅ 已更新 | 包含第二階段查證結果與原則說明 |
| `data/ETF_FEE_CORRECTION_LIST.csv` | ✅ 已更新 | 列出 10 筆異常 ETF 及查證結果 |
| `data/stocks.json` | ⚠️ **維持不變** | 未修改費率數值，符合「不得猜測」原則 |

---

#### 下一步建議

1. **人工查證**：將上表中標示為「未查得官方來源」的 10 筆 ETF，依據優先順序（官網→說明書→基金月報→TWSE/TPEx→MoneyDJ→Goodinfo→Yahoo Finance）進行人工查證
2. **確認後更新**：查證屬實後，依第三階段決策邊界更新 `stocks.json` 對應欄位
3. **建立機制**：實作第四階段提議的自動化費率驗證機制，避免未來再次發生查無官方資料卻誤填費率的情況

---

**報告結束（第二階段與第三階段）**

---

## 檢視註記（2026-11-29，Phase 3）

本文檔為歷史審計與架構文件的封存彙編，章節內容保留原貌。
文中提到的 `sanitize_snapshot.py` 經 Phase 3 評估（效益小於風險：只減 1 檔、行數 −6，
但破壞 data_rules「零 IO 純函式庫」契約並觸及每日管線）**決定保留獨立、不合併入
`data_rules.py`**——本文所述的語法檢查與匯入檢查清單仍為現行 `qa_gate.py` 實況。


---

# 附錄：Workflow 整合分析（原 WORKFLOW_CONSOLIDATION_ANALYSIS.md，Phase 10.2 歸檔）

# WORKFLOW_CONSOLIDATION_ANALYSIS — GitHub Actions Jobs 五組整合

> 2026-11-26。**Phase 1＋2 分析**（本檔）→ **Phase 3/4 已實作完成（本地，未 push）**——見文末「Phase 3/4 實作記錄」。
> 基準：commit `b7124a5c`（v2.2 四檔 QA 架構已上線，qa-gate workflow 首跑 success）。
> **等待 Ivan 確認後才 push main、部署新排程**；回退＝revert 一個 commit。

---

## 一、現況全景（Phase 1）

### 1.1 Workflow 檔案（5 個，共 631 行）

| 檔案 | 行數 | 職責 |
|---|---|---|
| daily-update.yml | 381 | 11 jobs（10 資料＋1 失敗重試）、10 crons |
| qa-gate.yml | 61 | push/PR 觸發的 QA 閘門（唯讀，不推資料） |
| telegram-notify.yml | 47 | CI 結果告警 |
| lkg-promote.yml | 36 | LKG 升級（本輪不動） |
| telegram-test.yml | 106 | 測試（本輪不動） |

### 1.2 daily-update 現有 Jobs 與 Cron（UTC→台北）

| Job | Cron (UTC) | 台北時間 | 頻率 | push 白名單 |
|---|---|---|---|---|
| daily | `0 9 * * 1-5`＋`0 13 * * 1-5` | 17:00／21:00 一~五 | 每日×2 | data/ rss.xml |
| weekly-roe | `0 10 * * 6` | 18:00 六 | 每週 | data/ |
| indices | `30 9 * * 1-5` | 17:30 一~五 | 每日 | data/ |
| us-market | `0 22 * * 1-5` | 06:00 週二~六 | 每日 | data/us/ |
| sec-edgar | `0 22 * * 1-5`（與 us-market **同 cron**） | 06:00 週二~六 | 每日 | data/us/ |
| global-history | `30 22 * * 1-5` | 06:30 週二~六 | 每日 | data/us-history-* data/global-history-* |
| index-holdings | `45 22 2 * *` | 06:45 每月2日 | 每月 | data/index-holdings/ |
| official-fundamentals | `0 10 20 * *` | 18:00 每月20日 | 每月 | data/ data/raw/official/ |
| etf-meta | `0 10 * * 0` | 18:00 日 | 每週 | data/etf-meta.json etf-classified.json stocks.json raw/twse_etf.csv |
| etf-qa | `0 9 * * 1` | 17:00 一 | 每週 | data/ |
| retry-or-report | needs 全部 | — | 失敗時重觸發一次（retry=1 防循環） | — |

### 1.3 Job × 資料檔寫入矩陣（精確到腳本驗證）

| 資料檔 | 寫入者 Job | 衝突 |
|---|---|---|
| **data/stocks.json** | daily、weekly-roe、official-fundamentals、etf-meta | ⚠️ 4 寫入者（跨日期序列化，靠 mklab-git-push 排隊） |
| data/history/*、data/kline/* | daily | — |
| data/industry.json | daily | — |
| data/etf-nav.json | daily（fetch_etf_nav） | — |
| data/etf-holdings.json、etf-holdings-history/* | daily（投信持股） | — |
| data/etf-meta.json、etf-classified.json | etf-meta | — |
| data/market-extras.json、corporate-actions-*.json | daily | — |
| data/digest/*、rss.xml | daily | — |
| data/fetch-log.json | daily | — |
| data/us/us-stocks.json | us-market（fetch_us_data＋returns） | — |
| data/us/us-etfs.json | us-market（fetch_us_data） | — |
| data/us/us-edgar.json | sec-edgar（**明確不動 us-stocks.json**，註解「us-market 班地盤不動，避免撞班」） | — |
| data/indices.json、twii-long.json | indices | — |
| data/us-history-*、global-history-* | global-history | — |
| data/index-holdings/* | index-holdings | — |
| data/raw/official/* | official-fundamentals | — |

### 1.4 共用機制現況

- **QA Gate**：每 job 結尾 `qa_gate.py --gate`（v2.2 統一入口，10 job × 1 次＝每天最多 10 輪 QA）
- **Push**：`ci_commit_push.sh` v2.2（路徑白名單、衝突中止、重試 5 次、push 後 ls-remote 驗證）
- **序列化**：job 層 `mklab-git-push` group（10 job 同組，`queue: max`）；workflow 層 `data-update` group（`single`——新 run 取代排隊中的舊 run）
- **checkout**：全 job `fetch-depth: 0`（v2.1 教訓）
- **失敗重試**：retry-or-report（gh api 查失敗 job→重觸發一次）；另有 21:00 cron 重跑 daily
- **狀態紀錄**：`data/fetch-log.json`（daily 班抓取記錄）；**無跨 job 統一到期/最後成功狀態檔**——到期判斷以「cron 表＋日期條件」硬編在 workflow（投信持股 1/16 即此模式）
- **pip install**：每 job 一次＝10 job 10 次（pip cache 已開，重複成本主要是 runner 時間）
- **requirements.txt**：單一真相源（QA 檢查未登記依賴）

---

## 二、耦合分析（決定分組方式的 3 個關鍵事實）

| # | 事實（腳本級驗證） | 對分組的影響 |
|---|---|---|
| 1 | `fetch_data.py daily` 一次抓 TWSE/TPEx 全市場（個股+ETF 同請求），寫入單一 stocks.json | 台股**個股與 ETF 行情不可拆**（拆＝重複 TWSE 請求，違反規範第 7 節）——**但 ETF 淨值/持股是獨立腳本**（見#2#3） |
| 2 | `fetch_etf_nav.py` 走 **TWSE MIS `all_etf.txt` 單一請求**（與 daily 的 STOCK_DAY_ALL 不同來源），只寫 etf-nav.json，**不碰 stocks.json** | tw-stock 與 tw-etf 拆分**不會重複請求** ✓ |
| 3 | `fetch_us_data.py` 有 `stocks`／`etfs`／`all` 三個子命令（不同 ticker 集合，無重複 yfinance 呼叫）；`fetch_sec_edgar.py` 明確不動 us-stocks.json | us-stock 與 us-etf 拆分**可行且無重複** ✓ |
| 4 | `build_digest.py` 只讀 stocks/indices/industry（「靜態優先」），不依賴 etf-nav | digest 歸 tw-stock 無時序耦合 ✓ |
| 5 | 週日 etf-meta 的 compute_indicators＋integrate_etf_extras 會寫 stocks.json；週六 ROE 也寫 stocks.json | 與 tw-stock（一~五）**不同日**執行，無同日衝突；多寫入者仍靠 push 序列化 |

**結論：五組架構可行，無重複抓取衝突。**

---

## 三、Phase 2：五組重構方案（最小修改）

**設計原則：只動 `daily-update.yml` 的 job 定義與排程，Python/Shell 腳本零變更**（回退＝`git revert` workflow 一個 commit）。

### 3.1 五個 Job 定義

**1️⃣ tw-stock**（台北 17:30 一~五｜週六 18:30 ROE｜月 20 日 18:00 財報）

| 觸發 | 執行腳本（全部沿用現有） |
|---|---|
| 每日 17:30 | fetch_data daily → sanitize_snapshot → repair_history → detect_corporate_actions → compute_indicators → integrate_official_company → fetch/integrate_market_extras → fetch_split_schedule --register → build_kline → compute_industry → build_digest → QA → push（data/ rss.xml） |
| 週六 18:30 | fetch_data weekly（ROE/ROA 補值）→ QA → push |
| 月 20 日 18:00 | fetch_official_fundamentals → import_official_fundamentals → integrate_official_company → QA → push（data/ data/raw/official/） |

寫入：stocks.json、history/*、kline/*、industry.json、market-extras.json、corporate-actions-*、digest/*、rss.xml、raw/official/*（月）

**2️⃣ tw-etf**（台北 17:30 一~五｜週日 18:30 meta｜週一 etf-qa 併 17:30 班）

| 觸發 | 執行腳本 |
|---|---|
| 每日 17:30 | fetch_etf_nav（MIS 獨立請求）→（1/16 條件）投信持股 5 支 → accumulate_etf_holdings_history → verify_pcf_nav → QA → push（etf-nav.json etf-holdings.json etf-holdings-history/ raw/） |
| 週日 18:30 | fetch_etf_meta → classify_etf → compute_indicators → integrate_etf_extras → QA → push |
| 週一 17:30 | qa_phase4（唯讀稽核）→ QA → push（no-op 時不出 commit） |

寫入：etf-nav.json、etf-holdings.json、etf-holdings-history/*、etf-meta.json、etf-classified.json、stocks.json（僅週日）

**3️⃣ us-stock**（台北 06:30 週二~六＝UTC 22:30 一~五）

- `fetch_us_data.py stocks`（個股 531 檔）→ `fetch_us_returns.py` → `fetch_sec_edgar.py` → QA → push（data/us/）
- 寫入：us/us-stocks.json、us/us-edgar.json

**4️⃣ us-etf**（台北 06:30 週二~六｜月 2 日加跑成分股）

- 每日：`fetch_us_data.py etfs`（ETF 120 檔）→ QA → push（data/us/）
- 月 2 日：加跑 `fetch_index_holdings.py` → push（data/index-holdings/）
- 寫入：us/us-etfs.json、index-holdings/*
- **拆分收益**：us-stock／us-etf 各跑各的 ticker 集（無重複 yfinance 呼叫），兩 job 可並行、push 各自獨立白名單

**5️⃣ global-market**（台北 17:30 一~五＋06:30 週二~六，同一 job 兩時段分流）

- 17:30 班：`fetch_data.py indices`＋`fetch_data.py twii` → QA → push（indices.json、twii-long.json）
- 06:30 班：`fetch_global_history.py` → QA → push（us-history-*/global-history-*）
- 寫入：indices.json、twii-long.json、us-history-*、global-history-*
- job 內以 `github.event.schedule` 條件分流（現有 if 模式），時段錯開不會互撞

**6️⃣ retry-or-report**：保留（needs 改為 5 個 job）

### 3.2 新 Cron 表（8 條，現 10 條）

| Cron (UTC) | 台北 | 服務 job（if 條件） |
|---|---|---|
| `30 9 * * 1-5` | 17:30 一~五 | tw-stock、tw-etf、global-market(indices) |
| `22 30 * * 1-5`（即 `30 22 * * 1-5`） | 06:30 週二~六 | us-stock、us-etf、global-market(history) |
| `30 10 * * 6` | 18:30 六 | tw-stock(ROE) |
| `30 10 * * 0` | 18:30 日 | tw-etf(meta) |
| `0 13 * * 1-5` | 21:00 一~五 | 補跑班（mode=retry-failed/due-only，見 3.4） |
| `45 22 2 * *` | 06:45 月2日 | us-etf(index-holdings) |
| `0 10 20 * *` | 18:00 月20日 | tw-stock(財報) |

**SEC EDGAR 時區檢查**：現 `0 22 * * 1-5`（台北 06:00 週二~六）→ 新 `30 22 * * 1-5`（台北 06:30）——**僅平移 30 分鐘，週期不變**（美股週一~五收盤後、台北週二~六早上）——無日期邊界變化。

### 3.3 手動觸發（Phase 4 設計）

```yaml
workflow_dispatch:
  inputs:
    group:
      type: choice
      options: [all, tw-stock, tw-etf, us-stock, us-etf, global-market]
      default: all
    mode:
      type: choice
      options: [due-only, force, retry-failed, dry-run]
      default: due-only
```

| 模式 | 行為 | 安全邊界 |
|---|---|---|
| due-only | 各 job 先跑到期檢查（資料檔日期 vs 今天；如 index-holdings 檔案月份≠本月、投信持股距上次≥15 天），到期才執行 | 預設值，最省 |
| force | 跳過到期檢查直接執行 | **QA Gate、push 白名單、衝突中止照常**（不繞任何安全機制） |
| retry-failed | 對照上個 run 的 gh api 結果，只執行上次失敗的 job | — |
| dry-run | 全部腳本執行＋QA（唯讀報告），**最後跳過 ci_commit_push.sh** | runner workspace 隔離，不 commit、不 push、不碰正式資料 |

job 的 if 條件（手動）：`inputs.group == 'all' || inputs.group == '<組名>'`；到期檢查以 job 內 shell 條件實作（沿用投信持股 1/16 的成熟模式），**不新增 Python/Shell 檔案**。

### 3.4 到期判斷與狀態（回應第 5 節）

- **優先重用既有紀錄**：資料檔本身的日期（stocks.json meta.as_of、index-holdings 檔名月份、etf-holdings 的 holdings_asof）＋ GitHub run 結果（retry-or-report 既有機制）
- **不新增統一狀態檔**——評估結論：跨 job 需要的資訊（各組最後成功/資料日期）已經能從①資料檔日期②gh run api 兩個既有來源取得；新增狀態檔反而引入「狀態檔與實際資料不一致」的新同步問題
- **失敗原因紀錄**：ci_commit_push.sh 已輸出詳細 stderr＋retry-or-report 列出失敗 job 名＋telegram-notify 告警——鏈路已完整

### 3.5 Concurrency 安全改善（回應第 7 節）

**現況風險**：workflow 層 `data-update` 用 `single`（新 run 取代排隊中的舊 run）——若 17:30 run 因 job 層排隊還沒跑完（或還在排），21:00 補跑 run 會**把它整個取消**→當日資料漏跑。

**建議**：**移除 workflow 層 concurrency**，理由：
1. job 層 `mklab-git-push`（queue: max）已完整序列化所有 git push——多 run 並存時 job 依序推，不衝突
2. **due-only 到期判斷**天然防止重複執行（資料已是今天的組別直接 skip）——比「取消整個 run」精確
3. 補跑場景（21:00）不會誤殺還在排隊的 17:30 run

**保留 `mklab-git-push` job 層序列化不動**（符合規範「除非完整測試證明，否則不得解除」）。

---

## 四、前後比較預估（實測待重構後補）

| 指標 | 現況 | 重構後 | 變化 |
|---|---|---|---|
| 資料 Jobs | 10 | 5 | −50% |
| Jobs 總數（含 retry） | 11 | 6 | −45% |
| Cron 數 | 10 | 7 | −30% |
| pip install 輪數 | 10/全日 | 5~7/全日 | −30~50%（runner 時間各省 ~40s） |
| QA Gate 全鏈輪數 | 每日最多 10 | 每日 5~7 | −30~50%（每輪 ~18s） |
| 每日 git push | 最多 4 班（tw/indices/us/edgar） | 3~4 班（tw-stock、tw-etf、us×2） | 持平或略減 |
| YAML 行數 | 381 | 預估 ~300 | −20%（待實測） |
| Python/Shell 檔案 | 0 增減 | **0 增減** | 腳本層零變更 |
| 資料欄位/Schema | — | **完全不變** | 前端零影響 |

**執行時間**：各組腳本與現況相同（不重複抓取）；總 CI 時間因 pip/QA 輪數減少而下降（預估每日省 3~5 分鐘，重構後實測）。

---

## 五、風險與回退

| # | 風險 | 緩解 |
|---|---|---|
| 1 | tw-stock job 龐大（12 腳本、~20 分） | 與現 daily 相同腳本序列，執行時間不變；失敗定位靠 step name |
| 2 | tw-etf 週日班寫 stocks.json（indicators/extras），與 tw-stock 不同日 | 跨日無同時寫入；push 序列化兜底 |
| 3 | us 拆分後兩 job 並行 06:30 | 不同檔（us-stocks vs us-etfs）、不同白名單、push 序列化 |
| 4 | workflow 層移除 concurrency 後 run 疊積 | due-only 判斷讓重複 run 快速跳過；job 層序列化保 push 安全 |
| 5 | 月任務（2/20 日）cron 失敗 | 21:00 補跑班 due-only 檢查資料檔日期→未完成即補 |
| 6 | 全部舊 cron 突然改表 | 新舊並行觀察一期不可行（cron 會重複跑）→改表後第一天盯 CI＋telegram 告警 |

**回退方案**：重構僅改 `daily-update.yml` 一個檔案（腳本零變更）→ `git revert <commit>` 即完整回到現架構；資料檔因 schema/路徑不變，新舊架構產物完全等價。

---

## 六、測試驗收計畫（Phase 2 確認後執行）

按規範第 8 節逐項：YAML 語法（actionlint）→ 五組獨立 workflow_dispatch 觸發 → all 觸發 → dry-run 無寫入驗證（比對 runner 前後 git status）→ 排程模擬（act 或本地 cron 條件單測）→ UTC/台北邊界 → 週末休市 → cron 遺漏補跑 → 冪等性（同組重複觸發第二次全 skip）→ 網路失敗注入 → Git 衝突/白名單（既有 test_known_errors 5 組注入測試）→ LKG 防回退 → 新舊輸出等價性（相同輸入比對 data/ tree hash）→ 前端健康檢查。

---

## 七、待您確認的決策點

| # | 決策 | Agent 建議 |
|---|---|---|
| D1 | global-market 一個 job 兩時段（17:30 indices／06:30 history）分流？ | ✓ 建議合併（同類資料、if 分流成熟） |
| D2 | etf-qa 週一班併入 tw-etf 17:30（星期條件分流）？ | ✓ 建議併入（cron 再少一條） |
| D3 | 移除 workflow 層 concurrency（改靠 due-only＋job 序列化）？ | ✓ 建議移除（消除補跑誤殺） |
| D4 | 新增 composite action（`.github/actions/setup/`）統一 checkout+python+pip 三步？ | 可選：YAML 再省 ~60 行，但多一個檔案——**傾向不加**（維持「不新增檔案」原則） |
| D5 | us-etf 每日 06:30 跑 etfs（現 us-market 一起跑）——維持每日頻率？ | ✓ 建議維持（Ivan 規劃 us-etf 每日行情+規模） |

**Phase 3/4 實作（Ivan 審核版已套用）——見下節。本節 D1~D5 決策結果：D1 ✓ 兩時段合併、D2 ✓ 併入、D3 依審核規範「未完成測試不得解除」暫緩（workflow 層 concurrency 保留，列後續議題）、D4 不加 composite action、D5 ✓ us-etf 每日。**

---

## 八、Phase 3/4 實作記錄（2026-11-26 完成，本地 commit 未 push）

### 8.1 實際變更檔案（新增 2、修改 1）

| 檔案 | 變更 | 原因 |
|---|---|---|
| `.github/workflows/daily-update.yml` | 重寫（381→約 480 行） | 11 jobs→6（5 組＋retry-or-report）、10 crons→4、workflow_dispatch 增 group/mode |
| `scripts/update_state.py` | **新增** | 狀態紀錄＋到期判斷（精確到子任務）＋投信持股半月制（審核規範三、四的核心實作） |
| `tests/test_workflow_consolidation.py` | **新增** | 審核規範八的驗收測試（57 項，固化可重複執行） |
| 其餘 30+ 支爬蟲/QA/push 腳本 | **零變更** | 全部沿用 |

### 8.2 最終 Cron 表（4 條，全部 UTC）

| Cron | 台北 | 服務 job |
|---|---|---|
| `30 22 * * 1-5` | 週二~六 06:30 | us-stock（stocks+returns+edgar）、us-etf（etfs＋指數持股到期判斷）、global-market（歷史月檔） |
| `30 9 * * 1-5` | 一~五 17:30 | tw-stock（每日）、tw-etf（nav+holdings；週一加 QA）、global-market（indices+twii） |
| `30 10 * * 6,0` | 六/日 18:30 | tw-stock（ROE，週六）、tw-etf（Meta，週日） |
| `0 13 * * *` | 每日 21:00 | 補跑班：全部 5 job 觸發，due-only 判斷（資料落後/本期未完成/上次失敗）才跑 |

**月度任務處理**：index-holdings（原 45 22 2 * *，實為台北 3 日——時區錯誤）與 official-fundamentals（原 0 10 20 * *）**改為到期判斷**（本月資料未更新→每日班/補跑班執行），月 2 日/20 日起生效、遇週末後續補跑——舊月度 cron 刪除。SEC EDGAR 維持每日（隨 us-stock 班）。

### 8.3 投信持股半月制（審核規範三）

- 週期：1-15 日＝H1、16-月底＝H2（`_holdings_period`）——週末不影響週期
- per-source 狀態：cathay/usitc/uobam/ftft/active 各記本週期 status
- 本期已成功→跳過（不重複抓取）；失敗/未跑→補跑；部分失敗不擋 job（failed_sources 記錄，21:00 補跑班補齊）；全部失敗才 exit 1 觸發 retry
- force 模式可 `--force` 全部重抓；dry-run `--dry-run` 不寫任何狀態

### 8.4 狀態紀錄（審核規範四）

- **擴充 `data/fetch-log.json`**：新增頂層 `update_state` 鍵（向下相容 daily 班 fetch_data.py 既有欄位，一律不動）
- 欄位：`last_attempt`／`last_success`／`data_as_of`／`period`／`status`／`failed_sources`
- **data_as_of 由 record --status succeeded 時直接讀資料檔取得**（stocks.json meta.as_of 等），不假設資料日期＝成功日期
- 狀態隨 data/ push 進 main → 下一個 run checkout 讀到（跨 run 共享的唯一通道，正確且必要）
- 到期精確到 12 個子任務（12 task keys，與 YAML 引用一一對應，已自動化校驗）

### 8.5 驗收測試結果（tests/test_workflow_consolidation.py，57 項全 PASS）

涵蓋審核規範八的關鍵場景：
- 半月制 H1/H2（含 **2027-05-01 週六／05-16 週日**——週期成立、補跑正常）
- 月 2 日 UTC↔台北（原 cron 落台北 3 日的錯誤已由到期判斷消除；台北 2 日 06:30 班到期）
- **月 20 日遇週末**：21 日補跑班到期（2027-11-21 週日實證）
- 週末休市：tw-stock-daily/us-stock-daily/us-etf-daily 不補跑；週期任務照補
- 冪等：同日重複 check → not-due（重複觸發全 skip、QA/push 跳過、job 綠）
- per-source 補跑：cathay 已成功跳過、只實跑 usitc/uobam/ftft/active（mock subprocess 實證）
- record：data_as_of 直接讀 etf-nav.json（非自報）、failed_sources 正確記錄
- YAML：6 jobs／4 crons／舊月度 cron 全數移除／group+mode 選項／每 job 有 mklab-git-push 序列化＋QA Gate＋dry-run push 保護／**QA 不受 force 影響**
- 回歸：test_known_errors **188/188 PASS**（含 Git 故障注入 5 組）＋ `qa_gate.py --gate` 全鏈 passed

### 8.6 Concurrency 重評估結論（審核規範五）

- **job 層 mklab-git-push（queue: max）保留**——鎖定範圍：job 從排隊取得執行權**後才 checkout**，涵蓋 checkout→讀取→更新→QA→commit→push 完整流程，不靠「日期不同」避免 stocks.json 衝突
- **workflow 層 data-update 保留**（cancel-in-progress: false、queue 預設 single）——依審核規範「未完成測試前不得解除」；queue:max 支援與行為（取消 pending 不取消 running）、多 workflow 鎖共享、移除後的一致性，列為**部署後觀察議題**（本報告 D3）
- 誤殺影響評估：single 取代的是「等待中」run；21:00 補跑班因 due-only 冪等（已更新子任務全 skip），即使取代排隊中 run，資料仍由補跑班補齊

### 8.7 us-stock／us-etf 合併評估（審核規範九第 6 步）

**結論：不合併**。us-stock（stocks 子命令＋returns＋edgar，~15 分）與 us-etf（etfs 子命令＋月度指數持股，~3 分）兩 job 不同資料檔、不同白名單、無重複 yfinance 請求；並行時長＝max(15,3)＋push 序列化等待 ≈ 20 分，合併順序執行 ≈ 18 分——收益 <1 分鐘，卻失去「us-etf 組別獨立手動觸發」能力（Ivan 明確要求六個 group 選項）。

### 8.8 前後比較（預估欄位待部署後以 Actions 實測更新）

| 指標 | 重構前 | 重構後 |
|---|---|---|
| Job 定義 | 11 | **6** |
| Cron | 10 | **4** |
| Workflow 檔案 | 5 | 5（不變） |
| Python/Shell 新增/修改 | — | +2 檔（update_state.py、測試檔）、爬蟲 0 變更 |
| pip install 輪數 | 10/日 | **5~7/日** |
| QA Gate 輪數 | 10/日 | **5~7/日** |
| git push 班次 | 10 job × 每次觸發 | 5 job（序列化不變） |
| Runner 初始化 | 10/日 | 6/日 |
| 資料欄位/Schema/路徑 | — | **完全不變** |
| Telegram 告警相容 | job 名 daily/indices/... | 新 job 名（tw-stock/tw-etf/...）——telegram-notify 監聽器按 conclusion 通知，job 名變更不影響其邏輯（已檢視 workflow 檔） |

**已知風險與回退**：回退＝`git revert` 重構 commit（腳本層僅新增檔案，revert 後 update_state.py 不被任何 workflow 引用，無殘留影響）；首日部署風險由 telegram-notify 即時告警＋retry-or-report 一次自動重試兜底；新月度補跑機制若失效，資料檔日期檢查（本報告 8.4）提供人工 dry-run 驗證途徑。

**待確認事項**：本節實作尚未 push；Ivan 確認後 push main，並觀察：① 17:30 台股晚班首跑 ② 次日 06:30 美股早班首跑 ③ 21:00 補跑班（應全 skip）④ 週六 ROE／週日 Meta／週一 QA 的 cron 分流。

---

## 九、Phase 5 最終驗收報告（2026-11-26，Ivan 審核規範九大項逐項）

**P0 全部通過；P1 一項部分完成（風險已聲明）。commit：Phase 3/4=`7f70c957`、Phase 5 修正見最新 SHA（git log）。**

### 9.1 P0-1 fetch-log.json 狀態覆蓋驗證 → **發現真 Bug 並已修正** ✅

- **發現**：`fetch_data.py` 的 `RunLogger._write_files()` 以 `open("w")` + `json.dump(self.stats)` **整份覆寫** fetch-log.json——daily 班每次執行會**抹掉 update_state 全部狀態**（Ivan 預判正確）
- **修正（最小幅度）**：`_write_files()` 讀取現有檔、保留 `update_state` dict、合併後寫回；檔案不存在或損壞時照常生成（不新增第二個狀態檔）
- **測試**：預置 12 個子任務成功紀錄 → 執行 RunLogger("daily").finish+_write_files → 驗證 12 狀態完整保留（period/last_success/data_as_of/failed_sources 未失真）、daily 班自身 mode/success 照常寫入 → 21:00 補跑的 due 判斷可讀到狀態、不重複抓取

### 9.2 P0-2 Git Push 白名單 → **修正 2 處並逐例驗證** ✅

五組實際白名單（ci_commit_push.sh v2.2 `allowed_path`，bash 子 shell 實測 18 案例）：

| Job | push 白名單（YAML 呼叫端） | 結果 |
|---|---|---|
| tw-stock | `data/ rss.xml` | stocks.json／etf-holdings/**fetch-log.json**／rss.xml ✓ |
| tw-etf | `data/` | etf-nav／etf-holdings/**fetch-log.json** ✓ |
| us-stock | `data/us/ data/fetch-log.json`（**Phase 5 修正：原漏 fetch-log.json**） | ✓ 18 案例全過 |
| us-etf | `data/us/ data/index-holdings/ data/fetch-log.json`（**同上修正**） | ✓ |
| global-market | `data/ data/us-history-* data/global-history-*` | indices/twii-long/**fetch-log.json**／歷史月檔 ✓ |

- **負向案例**：`scripts/update_state.py`、`data/../secret/x.txt` 均被拒 ✓；未放寬為整個 data/ ✓
- **fail-closed 確認**：`data/fetch-log.json` 符合 `data/*` 白名單，正常 push 不被拒

### 9.3 P0-3 狀態一致性與失敗補跑 → **修正 cancelled 盲點** ✅

| 情境 | 狀態處理 | 驗證 |
|---|---|---|
| 全部成功 | push 成功後 record succeeded（data_as_of 自動讀資料檔） | YAML 斷言：5 job 的 succeeded 均在 `steps.push.outcome == 'success'` 之後 |
| 部分（holdings） | status=partial＋failed_sources 記錄，21:00 補跑班補齊 | holdings-run 測試 |
| 全部失敗 | holdings-run exit 1 → job failure → record failed；下個 run 讀 main 上舊狀態（資料未更新→due）重跑 | 程式碼路徑＋YAML 斷言 |
| QA Gate 失敗 | push 未執行 → `failure()` → record failed（main 上狀態維持上次成功；下 run 因資料未更新而 due） | ✓ |
| Git Push 失敗 | `failure()` → record failed | ✓ |
| Runner 中途取消 | **Phase 5 修正：record failed 條件改 `failure() \|\| cancelled()`**（原只 failure()，cancelled 時狀態不記） | YAML 斷言 5 處 |
| 成功抓取但無新資料（假日） | record succeeded（data_as_of=舊交易日）；次日 check「last_success≠今天」→ due → 冪等重抓（fetch 腳本內建「舊資料不覆蓋新」防護） | check_due 測試 |
| 狀態更新成功但發布失敗 | attempted 已寫（runner 副本）→ push 失敗 → record failed；未發布資料**永不視為成功**（succeeded 只在 push 成功後） | YAML 斷言 |

### 9.4 P0-4 最近有效交易日判斷 → **重大改進：棄用星期幾擋，改雙市場工作日曆** ✅

- **原缺陷**：`MARKET_CLOSED_TASKS` 用台北 weekday>=5 擋週末——**美股週五收盤資料若台北週六早班失敗，週六/日 21:00 補跑會被直接跳過，週五資料永久漏掉**（Ivan 預判正確）
- **修正**：`_last_workday(market)`——台股用台北曆週一~五、**美股用美東曆週一~五**（`zoneinfo` 自動夏令/冬令），到期＝資料日期 < 最近有效交易日
- **場景測試（全 PASS）**：
  - 台北週六 21:00，美股 as_of=週四 → **補跑**（美東最近交易日=週五）
  - 台北週日 21:00，仍未取得 → **仍補跑**
  - 台北週六，台股 as_of=週四 → **補跑**（台北曆最近交易日=週五）
  - 資料已達最近交易日 → 不重跑（冪等）
  - 夏令/冬令：美東 16:00 收盤＝台北 04:00~05:00，06:30 班皆足夠晚 ✓；提早收盤日（台北 02:00 收）同樣 ✓
  - **國定假日／美股休市日（已知限制）**：到期判斷會誤判 due → 跑步後資料日期不變 → record succeeded（當日）→ 次日再到期——**假日白跑 1 次冪等抓取，不覆蓋有效資料、不丟交易日資料**；零依賴交易日曆（不引入 pandas_market_calendars）為刻意取捨

### 9.5 P1-5 投信持股部分失敗 → **部分完成，風險聲明** ⚠️

- cathay/usitc/uobam/ftft：獨立腳本獨立狀態（per-source succeeded/failed），下次只補失敗來源 ✓（mock subprocess 實證：cathay 已成功跳過、只實跑 4 支）
- **active 來源（13 家投信破解）的既有語意**：內部「單一投信失敗→該 entry 標 stale:true 保留舊值（不空資料覆蓋）→exit 0」——**因此 holdings 狀態的 active=succeeded 代表「管線執行完成」，不代表 13 家投信全數新鮮**。stale carry 是既有設計（QA 的持股完整性檢查兜底），本輪**未**將 active 內部 per-投信失敗對接到 failed_sources（需改動 active 腳本輸出介面，超出「不重新設計爬蟲」範圍）
- **風險**：某投信站點持續失敗時，其資料 stale 到下半月週期才再試。緩解：stale entry 不覆蓋舊資料（寧缺勿假）、QA 持股檢查兜底、verify_pcf_nav 獨立核對
- **不得以空資料覆蓋 LKG**：stale carry 保留既有 entry ✓、QA Gate 不得通過異常資料 ✓

### 9.6 P1-6 21:00 補跑執行成本 → **due-gate 前置** ✅

- **YAML 重排**：每 job 的順序改為 checkout → ctx → **due-gate**（stdlib 判斷到期子任務清單 → RAN_TASKS）→ setup-python + pip install（**if RAN_TASKS != ''**）→ 子任務執行（if contains）→ QA → push → record
- **未到期任務**：只執行 checkout＋stdlib check（約 30~40 秒），**不裝 pip、不爬蟲、不 QA、不 push**
- **每日實際統計（Phase 5 修正版）**：

| 指標 | 舊架構 | 新架構（Phase 5） |
|---|---|---|
| 每日 job 啟動 | ~10（normal 9＋21:00 daily 重試 1） | **11**（正常班 6＋補跑班 5）——**啟動數微增** |
| Runner 初始化（checkout） | 10/日 | 11/日（補跑 5 個僅 checkout+check） |
| pip install 輪數 | 10/日 | **6/日**（補跑班全 not-due 時 0；部分到期時僅到期 job 裝） |
| QA Gate 全鏈 | 10/日 | **6/日** |
| git push 班次 | ~10/日（多 job 各推） | **6/日** |
| 實際 runner 耗時 | ~10 job × 5-20 分 | 6 job × 5-20 分＋5 × ~0.5 分 ≈ **−35~40%** |

- **誠實聲明**：job 定義 11→6（−45%）**不等於**執行成本 −45%——實際 runner 耗時降幅約 35~40%（補跑班啟動數微增、但單價極低）；精確數字以上線 7 天實測為準（規範九）

### 9.7 七、Concurrency 與回退 ✅

- **兩層 concurrency 保留**（workflow 層 data-update single＋job 層 mklab-git-push queue: max）
- **鎖定範圍**：job 從排隊取得執行權**後才 checkout**（GitHub 行為：concurrency 是 job 啟動門檻）→ 取得鎖後 checkout 的就是最新 main，非舊事件 commit ✓
- **所有寫入正式資料的 workflow**：daily-update（兩層鎖 ✓）；qa-gate（唯讀不 push，無需鎖）；lkg-promote 只推 `refs/tags` 與 `ci-metadata` 分支（**不碰 main 資料檔**，無競爭）；pages build 由 GitHub 管理
- **等待中 run 被取代**：pending run 整個取消（含未執行子任務）→ 21:00 補跑班因「資料日期落後最近交易日」判斷補齊 ✓
- **revert 評估**：`git revert` 重構 commit 回退程式與排程；**已發布的 fetch-log.json update_state 欄位**：revert 後 fetch_data.py 恢復整份覆寫（原行為），update_state 鍵在下個 daily 班自然消失——**無需人工清理**、歷史資料不刪、無 force push
- actionlint：唯一報錯為 `concurrency.queue`（GitHub runtime 自 2024-11 起支援、原架構已實證運作；actionlint 1.7.7 schema 未跟上誤報——**不修改**，改掉 queue: max 會回復 sibling job 互相取消問題）

### 9.8 八、最終測試結果 ✅

| 測試 | 結果 |
|---|---|
| tests/test_workflow_consolidation.py（**擴充至 88 項**） | **88/88 PASS** |
| tests/test_known_errors.py | **188/188 PASS** |
| qa_gate.py --gate 全鏈 | passed（exit 0） |
| actionlint 1.7.7（4 檔） | 僅 queue 誤報（見 9.7）；其餘 0 錯 |
| 新舊架構等價性 | 12 子任務引用的爬蟲清單與舊架構同一批（測試固化）；腳本零變更 |
| Dry-run 無外部寫入 | holdings-run --dry-run 後狀態檔位元組級不變；YAML push 條件 `!= 'dry-run'` 5 處 |
| Telegram 相容 | telegram-notify 監聽 workflow 名「daily-update」（未變）＋conclusion；新 job 名為動態彙整 ✓ |
| retry-or-report 相容 | needs 五組、skipped 不計 failure ✓ |

### 9.9 九、報告修正（本節即修正內容）✅

1. **Phase 2 預估 vs 實作**：第三節為 Phase 2 設計案、第八節為實作、本節為驗收——明確標記
2. **時區舊錯誤**：第一節現況表中「index-holdings：每月 2 日 06:45」為**當時誤記**（實為台北 3 日）——已在 8.2 修正並由到期判斷消除
3. **us 並行效能**：8.7 修正為「並行時長 ≈ 20 分 vs 合併 18 分，收益 <1 分鐘」
4. **每日次數估算**：9.6 表（11 啟動/6 pip/6 QA/6 push——取代第八節過於樂觀的估算）
5. **Schema 聲明修正**：**資料檔 Schema（stocks.json 等）完全不變**；但 **fetch-log.json Schema 有向下相容擴充**（新增頂層 update_state 鍵，daily 班既有欄位一律不動）——舊述「零 Schema 變更」僅適用於股市資料檔
6. **Git 證據**：Phase 3/4=`7f70c957`、Phase 5 修正與本報告見最新 commit（`git log --oneline -3`）；測試指令：`python3 tests/test_workflow_consolidation.py`、`python3 tests/test_known_errors.py`、`python3 skills/qa-gate/qa_gate.py --gate`、`actionlint .github/workflows/*.yml`
7. **未驗證項目（不得以預估代替實測）**：
   - GitHub 真實環境的 cron 觸發延遲行為（本地僅靜態模擬）
   - concurrency workflow 層 queue single 在新排程下的實際取代行為（本機無法重現多 run 併發）
   - runner 上 update_state.py 的實際執行耗時與 21:00 補跑班全 skip 的實際時間
   - telegram-notify 對新 job 名的實際訊息呈現
   - **上線 7 天實測**：Actions 耗時、API 請求數、QA 次數、Git Push 次數、資料完整率（規範九）——部署後統計

### 9.10 結論

**P0-1～P0-4 全部通過**（其中 P0-1、P0-2、P0-3、P0-4 各發現並修正一項實際缺陷）；**P1-5 部分完成**（active 內部 per-投信對接未做，風險已聲明——stale carry 保護＋QA 兜底）；**P1-6 完成**。**等待 Ivan 最終批准後 push main**；上線後觀察 7 天並統計實際數據。

---

> **檢視註記（2026-11-29，Phase 3）**：本文的管線描述（第 95 行等）與 `.github/workflows/daily-update.yml` 現況核對一致。`sanitize_snapshot.py` 經 Phase 3 評估**保留獨立**（不合併入 data_rules.py），管線中該步驟照舊執行。

> **歸檔註記（2026-11-29，Phase 10.2）**：本文為 Phase 9 期間的 Workflow 整合評估，分析結論已全部落地（統一稽核整合、六指標上線）；檔尾「等待 Ivan 最終批准後 push main」為當時狀態，現已過時。原檔移除，內容完整保留於本附錄。


---

# 附錄：2026-12 歸檔批次二（檔案精簡：原文完整保留，原檔移除）

歸檔日期 2026-12-06。以下 15 份 Phase 3B／JSON 資料庫系列報告為歷史階段文件，群組間僅互相引用、無 README/程式/CI/前端引用；
合併歸檔以精簡專案檔案數。內容除目錄層級標題外原文未改。



---

## docs/PHASE_3B_0_PREPARATION_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-0 正式遷移前置修正與驗收報告（2026-11-29）

## 1. 修正前問題（依 Phase 3A 驗收結果盤點）

| # | 問題 | 影響 |
|---|------|------|
| P1 | `build-manifest --root data` 會索引 `data/` 下**全部** .json（Phase 2.1 重寫時 DB_PREFIXES 過濾被移除） | 舊 history/kline/us/stocks.json 全部混入正式 Manifest |
| P2 | checker 的「未登錄偵測」掃描範圍未限定新結構目錄 | 正式 root=data 下會把數千個舊檔誤報為未登錄 |
| P3 | records 語意不明（3A 前＝檔內 sym 數），且無 symbols/date_from/date_to | Manifest 無法表達資料量與覆蓋範圍 |
| P4 | checker 不重算資料統計——records 從未被驗證 | Manifest 數字可與磁碟脫鉤而不被發現 |
| P5 | 日期正規化散落在 tmp 遷移腳本；無 provenance 記錄；衝突/非法日期無 fail-loud 模組 | 全量遷移（3B-1）會把推導日期偽裝成原始來源、衝突被靜默吞掉 |
| P6 | check CLI 無 `--manifest` 參數 | 測試 Manifest 驗證不便（預設只找 `<root>/manifest.json`） |

## 2. 修正後設計

### 2.1 Manifest 目錄白名單（二）
- 新增 `_iter_whitelisted(base, root)`：**正式 root=`data` 時僅索引 DB_PREFIXES 白名單**（`data/master|prices|fundamentals|valuations|etf|indicators|events|metadata/`）；舊 `data/history/`、`data/kline/`、`data/us/`、`data/*.json` 頂層檔案**一律不索引**。白名單是目錄前綴常數，非排除特定檔名。
- 測試 root（如 `data/prices`、隔離 fixture）＝明確指定的目錄範圍，行為不變。
- 未登錄偵測：只在白名單目錄內掃描（正式）或指定 root 內掃描（測試）——不會誤報舊檔。
- builder 一律產生 `status=provisional`；失敗路徑（JSON 解析失敗等）**raise，不静默略過**；`valid` 僅能由 QA Gate 後流程晉升。

### 2.2 records 語意統一（三）
- `_dataset_stats(path)`：`records`=JSON 資料列總數（列級）、`symbols`=不重複代碼數、`date_from`/`date_to`=最早/最晚資料日期；資料集不適用時給 **null，不填造**；JSON 解析失敗 raise。
- `manifest.schema.json`：fileEntry **required 加入 records、symbols**；新增可空 `date_from`/`date_to`；語意寫入 description 與 x-notes。
- `check_manifest` 自磁碟**重算四項統計並逐項比對**，任何不符（含缺漏＝舊語意資料）即報錯——舊語意 Manifest 不得判定為有效。

### 2.3 日期正規化與 provenance（四）
- 新模組 `skills/data/date_utils.py`（純標準庫、唯讀）：
  - `normalize_date()`：支援 `YYYYMMDD` 與 `YYYY-MM-DD`，輸出 `YYYY-MM-DD`；其他格式 raise `InvalidDateError`（fail-loud）。
  - `derive_row_date(檔名, trade_date_raw)`：缺 trade_date → 檔名日期 fallback（僅當檔名格式合法）；一致 → `normalized_source_field`；**衝突 → raise（不得靜默擇一）**。
  - provenance 記錄：`source_field`（trade_date/filename）、`mode`（normalized_source_field/filename_fallback）、`raw_value`（原樣保留）、`normalized`、`note`——推導日期不偽裝成原始來源日期。
- 不修改任何原始舊資料。

### 2.4 checker 與 CLI
- `check-manifest` 新增 `--manifest` 參數（可驗任意路徑的 Manifest）。
- 驗證鏈：schema → 路徑存在 → SHA-256 → size → **records/symbols/date_from/date_to 重算比對** → QA 狀態 → 未登錄偵測。

## 3. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/schema_validator.py` | 白名單 `_iter_whitelisted`、`_dataset_stats`、build/check 重寫、CLI `--manifest` |
| `data/schema/manifest.schema.json` | fileEntry required + records/symbols；新增 date_from/date_to；語意描述 |
| `skills/data/date_utils.py` | **新增**：normalize_date / derive_row_date / InvalidDateError / provenance |
| `tests/test_known_errors.py` | 新增 13 項 3B-0 回歸（見 §4） |
| `data/tmp/p3a/manifest.json` | 3A 試測 Manifest 以新語意重建（records 520/1090/115/1140、symbols=5、日期範圍） |
| `docs/PHASE_3B_0_PREPARATION_REPORT.md` | 本報告（新） |
| `docs/JSON_DATABASE_SCHEMA.md`、`docs/JSON_DATABASE_MIGRATION.md` | 語意與前置清單更新 |
| `tmp/p3b0_capacity_result.json` | 容量補充結果（untracked 工具，不入 commit） |

## 4. 測試案例與實際結果

### 4.1 正式回歸（tests/test_known_errors.py，**215 項全 PASS**，exit 0）

新增 13 項（`3B-0` 前綴），全部實際執行：

| 測試 | 結果 |
|------|------|
| 日期：YYYYMMDD 與 YYYY-MM-DD 正規化 | ✅ |
| 日期：非法格式 fail-loud | ✅ |
| 日期：月日超出範圍 fail-loud | ✅ |
| 日期：trade_date 與檔名一致 → normalized_source_field | ✅ |
| 日期：缺 trade_date → filename_fallback 且記錄推導 | ✅ |
| 日期：trade_date 與檔名衝突 → fail-loud | ✅ |
| Manifest 白名單：舊 history/kline/us 與 stocks.json 不被索引（**真實 data/ 實測：索引 4 檔、混入 0**） | ✅ |
| Manifest records/symbols/date 語意（獨立重算比對真實 4 檔） | ✅ |
| fixture 基線通過 | ✅ |
| records 與磁碟重算不符 → 偵測 | ✅ |
| 新增未登錄 JSON → 偵測 | ✅ |
| 登錄路徑不存在 → 偵測 | ✅ |
| 舊語意（缺 symbols）驗證失敗——不得判定有效 | ✅ |

任務書第二節之 5 項負向測試全覆蓋（history/kline/stocks.json 不入索引＝1 項、未登錄＝1、路徑不存在＝1，另加 records 竄改與舊語意拒絕）。

### 4.2 開發過程中抓到並修正的缺陷
- `_dataset_stats` 初版取 `v[0]`（整列）而非 `v[0][0]`（日期欄）→ date_from/to 全 null——冒煙測試抓到後修正。
- 測試碼巢狀 `break` 只跳內層，entry 關聯錯位（tw 誤配 us 的 1140）→ 改 `next()` 產生器後修正。

## 5. 容量及效能補充（六）——⚠️ 模擬資料（250 交易日，數值合成）

| 項目 | TW 1,300 檔 × 250 日 | US 650 檔 × 250 日 |
|------|------|------|
| 年度 JSON | 16.31 MB | 8.16 MB |
| records / symbols | 325,000 / 1,300 ✅ | 162,500 / 650 ✅ |
| 日期範圍（語意驗證） | 2026-01-01 ~ 2026-12-16 ✅ | 同左 ✅ |
| **寫入**（5 次均/中位） | 2,440.7 / 2,255.2 ms | 1,254.8 / 1,167.1 ms |
| 解析（均/中位） | 653.8 / 644.2 ms | 357.1 / 313.7 ms |
| 記憶體 peak | 109.3 MB | 54.7 MB |
| Git blob（實測 cat-file） | 17,099,676 B | 8,551,251 B |

30 天每日全市場 append（獨立 repo＋gc）：commit 均 0.308s（max 0.577s）、每日 diff 文字 ~3.1 MB、**pack 全史 699 KiB**。

### 10/20 年估算——**線性外推（非實測）**
- 工作目錄：~245 MB（10 年）/ ~489 MB（20 年）
- Git pack：每交易日 ~22.6 KB → 每年 ~5.5 MB → ~55 MB（10 年）/ ~110 MB（20 年）
- 不得宣稱為實際 20 年資料測量；對照 GitHub 100 GB 上限充足。

## 6. 真實與模擬測試區分

| 類別 | 內容 |
|------|------|
| **真實資料測試** | Manifest 白名單（root=data 掃真實 data/ 樹）、語意比對（data/prices 4 檔 520/1090/115/1140 列）、215 項回歸全數跑在真實 repo |
| **模擬資料測試** | 250 交易日容量（合成數值、結構同 schema） |
| **線性外推估算** | 10/20 年 workdir/pack（明確標記，非實測） |

## 7. 尚未解決的問題與正式遷移風險（3B-1 前須知）

1. **trade_date 衝突 fail-loud 會中止遷移**：全量遷移時若任何 history 檔出現「檔名日期 ≠ trade_date（正規化後）」，`derive_row_date` 會 raise——這是設計（不得靜默擇一），屆時需人工判讀該檔。現況 322 檔交叉驗證 0 衝突（1 檔 trade_date=null 走 fallback，已記錄）。
2. **etf/fundamentals/valuations 資料集的 records 列級語意未定義**：builder 對無法判定列數的形態給 null（不填造）；遷移該類資料集前需定案。
3. **3A 試測 Manifest 已重建為新語意**（隨本 commit 更新）；正式 `data/manifest.json` 仍為空骨架，未被任何測試寫入。
4. **CI 時點**：白名單測試需要 `data/prices/` 存在（本 commit push 後 CI 才有）——已做 SKIP 防護，push 前本地全數實跑通過。
5. 舊資料（history/kline/us-kline）雙來源並存至全面遷移完成；舊檔處置需使用者屆時明確指示。
6. `tmp/p3a_*.py`、`tmp/p3b0_capacity_result.json` 為 untracked 工具（3B-1 復用），不入 commit。

## 8. Git 資訊

- 基準：`6149a652`（Phase 3A）→ 本階段本地 commit：**見 git log（Phase 3B-0）**，未 push
- 工作樹：僅 untracked tmp 工具；tracked 檔案零意外修改；前端/Actions/舊資料零變更



---

## docs/PHASE_3B_0_RECHECK_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-0 補強驗收報告（2026-11-29）

依據 `docs/PHASE_3B_0_PREPARATION_REPORT.md` 驗收意見，補強三項問題。基準 commit：`dfaaeff1`（Phase 3B-0）。

## 1. 日期 provenance 持久化

### 修正前問題
- `date_utils.derive_row_date` 會產生 provenance dict，但**沒有持久化機制**——遷移工具不落盤，遷移後即遺失；3A 試遷移的 provenance 只散落在 `tmp/p3a_migrate_result.json`（且僅異常檔有記錄，正常檔無）。

### 修正後設計
- 新增 `date_utils.ProvenanceLog`（JSONL、append-only、原子寫入、單行損壞 fail-loud）：
  - 正式價格 JSON **保持精簡**（provenance 不寫入資料檔）。
  - 每條紀錄保存：`recorded_at`、`source_file`（來源檔案）、`source_field`（trade_date / filename / rows[i][0]）、`mode`（normalized_source_field / filename_fallback）、`raw_value`（原始日期值，**null 也保存**）、`normalized`（推導日期 YYYY-MM-DD）、`note`／`reason`（推導方式及原因）。
  - 欄位缺失即 raise（不得遺失）；稽核檔損壞行 raise（不容靜默）。
- 3A 試遷移已**補建完整稽核**（`tmp/p3b0_provenance.py`，唯讀來源、不改舊資料）：
  - `data/tmp/p3a/provenance.jsonl`：TW **322 檔全覆蓋**＋US 5 檔（normalized_source_field）。
  - `provenance_summary.json`：fallback 僅 1 檔、衝突 0、可追溯性檢查 10/10。
  - **20261123.json 案例可追溯**：`ProvenanceLog.query(source_file="data/history/20261123.json")` 命中 `{mode: filename_fallback, raw_value: null, normalized: "2026-11-23", reason: ...}`（實測輸出見 §4）。

## 2. records fail-closed（五資料集統計規則）

### 修正前問題
- `_dataset_stats` 僅實作 prices 形態；fundamentals/valuations/etf 給 partial 統計、未知形態一律 null——**null 掩蓋計算失敗**，且 records=null 的 entry 理論上可標 valid。

### 修正後設計（`STATS_RULES` 規則表，schema_validator.py）

| 資料集 | records | symbols | date_from/to |
|--------|---------|---------|--------------|
| prices | 行情列總數（Σrows） | 不重複代碼數 | rows[0][0]/rows[-1][0] min/max |
| master | 主檔列數 | 不重複 sym（缺漏/重複即 raise） | null |
| fundamentals | 期別列總數 | 代碼數 | null（period 非交易日） |
| valuations | 估值列總數 | 代碼數 | rows[0][0] min/max |
| etf | 持股列總數（Σitems） | ETF 數 | min/max(asof) |
| indicators/events/metadata | **規則未定義：production 出現即 raise** | — | — |

- **production root（data）嚴格分派**：形態不符、資料集未登錄、規則未定義 → raise（不以 null 掩蓋）；測試 root 維持形態推斷（fixture 相容）。
- `check_manifest` fail-closed：`records=null` 且 `status=valid` → 拒絕；資料集無明確統計規則 → 拒絕。
- **QA Gate 新增檢查**「Manifest 資料集統計規則（records fail-closed）」（qa_gate.py，實測 PASS）：有問題 → ERROR（BLOCK）；契約 `expected_checks_total` 69→70（`ci_qa_verdict.py` `_CONTRACT`，兩端同源同步更新）。
- **Schema 相容性零破壞**：manifest.schema.json 未改（records 仍允許 null——語意上「未判定」；不得 valid 是 checker/QA Gate 行為規則，非 schema 變更）；既有 6 份 schema 與 3A 試測 manifest 重驗通過。

## 3. CI 測試 SKIP 改善

### 修正前問題
- 白名單測試依賴正式 `data/prices/` 存在；不存在時整段 SKIP——**SKIP 會隱藏正式資料結構錯誤**。

### 修正後設計
- **(c1) 白名單功能改用獨立 mock fixture**（/tmp mock repo：data/prices/tw/2025.json＋data/history/20261123.json＋data/kline/2330.json＋data/stocks.json）：`build_manifest(root="data", base=mock)` 實測只索引 `data/prices/tw/2025.json`（history/kline/stocks.json 全不入）、check 全綠——白名單邏輯驗證**零依賴正式資料**。
- **(c2) 正式 repo 檢查改 FAIL**：必要資料目錄 `data/prices` 不存在 → `check(..., False, "正式資料結構錯誤")`（原 SKIP 分支已移除）。測試對正式 repo 同時保留真實白名單實測（4 檔、0 混入）。

## 4. 測試案例與實際結果（全部實際執行）

### 4.1 回歸全量：**228 項 PASS、0 FAIL**（原 215＋新增 13）

新增（`3B-0 補強` 前綴）：

| 測試 | 結果 |
|------|------|
| Manifest 白名單（mock fixture）：只索引 data/prices，history/kline/stocks.json 不入 | ✅ |
| Manifest 白名單（mock fixture）：check 全綠 | ✅ |
| records 規則：master＝主檔列數（2/2/dates null） | ✅ |
| records 規則：fundamentals＝期別列總數（2/1/null） | ✅ |
| records 規則：valuations＝估值列總數＋日期範圍 | ✅ |
| records 規則：etf＝持股列總數＋asof 範圍 | ✅ |
| prices 形態不符 → raise（不以 null 掩蓋） | ✅ |
| 未定義規則資料集（indicators）→ raise | ✅ |
| 未登錄資料集 → raise | ✅ |
| records=null 卻 valid → audit 偵測（QA Gate 契約） | ✅ |
| provenance：filename_fallback 紀錄可追溯（20261123 案例） | ✅ |
| provenance：normalized_source_field 紀錄不遺失（欄位齊全） | ✅ |
| provenance：稽核檔損壞行 → fail-loud | ✅ |

### 4.2 QA Gate（實跑 `qa_gate.py --json`）
- 新檢查：`Manifest 資料集統計規則（records fail-closed）｜PASS｜空骨架（無 entry）`
- exit 0、FAIL 0；契約 floor=70−3=67，executed=69（條件式項由 slack 吸收）✓

### 4.3 Provenance 重建（`tmp/p3b0_provenance.py`，exit 0）
```
TW 來源檔: 322（fallback: 1）；US 來源檔: 5；衝突: 0；可追溯性: 10/10
20261123.json → {mode: filename_fallback, raw_value: null, normalized: 2026-11-23} ✅ 可追溯
```

### 4.4 開發中自抓缺陷並修正
- `ProvenanceLog.append` 初版把 `raw_value=None` 誤判為欄位缺失（provenance 重建實跑抓到）——修正：raw_value 允許 null（來源缺值本身就是要保存的事實）。

## 5. Git 與工作樹（第四節要求）

- **完整 commit 鏈（本地，未 push）**：
  - `3226dfcf` Phase 2.1 修補（nobody spawn 直譯器）
  - `6149a652` Phase 3A（試遷移 10 檔）
  - `dfaaeff1` Phase 3B-0（白名單＋records 語意＋date_utils＋215 測試）
  - 本補強 commit：**見 git log（Phase 3B-0 補強）**
- **untracked 檔案清單**（區分如下）：

| 檔案 | 性質 |
|------|------|
| `tmp/p3a_migrate.py` / `p3a_verify.py` / `p3a_anomaly.py` / `p3a_capacity.py`（＋各自 `_result.json`） | **必要遷移工具**（3B-1 全量遷移直接擴充復用） |
| `tmp/p3b0_provenance.py` | **必要遷移工具**（provenance 稽核重建，3B-1 復用） |
| `tmp/p3b0_capacity_result.json` | 臨時測試產物（容量數據，已彙入文件） |
| `data/tmp/p3a/provenance.jsonl`、`provenance_summary.json` | **隨本 commit 入庫**（試遷移稽核紀錄，可追溯交付物） |

- **tracked 工作樹**：commit 後乾淨（僅剩上表 untracked 工具）；正式 `data/manifest.json`、前端、Actions、舊資料（history/kline/us-kline）**零變更、零刪除**。

## 6. 尚未解決／3B-1 前須知

1. `indicators/events/metadata` 三資料集尚未定義統計規則（production 出現檔案即 fail-closed）——各資料集遷移前須先補 STATS_RULES＋schema。
2. `ProvenanceLog` 為單一 writer 設計（append-only JSONL）；3B-1 多來源併發遷移時須序列化寫入或分檔。
3. QA Gate 檢查目前對空骨架 manifest 判 PASS——3B-1 產生正式 entries 後即對每個 entry 強制執行。

## 7. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/schema_validator.py` | STATS_RULES 五資料集規則、production 嚴格分派、check fail-closed、build/check base 參數、audit_manifest_stats_rules |
| `skills/data/date_utils.py` | ProvenanceLog（JSONL 稽核持久化＋查詢＋fail-loud） |
| `skills/qa-gate/qa_gate.py` | 新檢查「Manifest 資料集統計規則」 |
| `scripts/ci_qa_verdict.py` | `_CONTRACT.expected_checks_total` 69→70 |
| `tests/test_known_errors.py` | mock fixture 白名單、正式 repo FAIL 檢查、13 項新回歸 |
| `data/tmp/p3a/provenance.jsonl`、`provenance_summary.json` | 3A 試遷移日期 provenance 稽核（新） |
| `docs/JSON_DATABASE_SCHEMA.md`、`docs/PHASE_3B_0_RECHECK_REPORT.md` | 文件（§8 新增／本報告） |

**完成後停止——不 push、不開始 Phase 3B-1，等待使用者驗收與批准。**



---

## docs/PHASE_3B_1_1_COVERAGE_AUDIT_REPORT.md（原檔已移除，2026-12-06 歸檔）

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



---

## docs/PHASE_3B_1_MIGRATION_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-1 全市場歷史行情遷移報告（2026-11-29）

基準：`678fd942`（Phase 3B-0 補強）。遷移 commit：**`fc0eaa59`**（本地，未 push）。

## 1. 遷移數量總表

| 市場 | 來源 | 來源檔 | 來源列 | 年度檔 | 輸出列 | 唯一 symbols |
|------|------|--------|--------|--------|--------|--------------|
| TW | data/kline/{sym}.json（2011~2026） | 1,450 | 430,078 | 16（2011~2026） | 430,078 | 1,450（1,088 股票＋362 ETF） |
| US | data/us/kline/{sym}.json | 651 | 162,034 | 2（2025~2026） | 162,034 | 651 |
| **合計** | | **2,101** | **592,112** | **18** | **592,112** | **2,101** |

- 與 stocks.json 對照：TW 1,450 sym 一一對應，**缺漏股票 0**；來源列＝輸出列（**零缺漏、零多餘**）。
- 任務估「TW 約 1,300 檔」：實際正式資料庫為 1,450 檔（stocks.json 與 kline 完全一致），全數遷移。

## 2. 年度檔案明細（records / symbols / size）

- TW：2011~2018 各 1 sym（229~245 列/年）、2019~2024 逐步增至 8 sym、**2025 年 1,273 sym／130,910 列（5.3 MB）**、**2026 年 1,450 sym／290,235 列（11.7 MB）**——kline 大多數檔的歷史自 2025-08 大回補起，早期年度僅少數早期建置檔有資料（1,450 檔全部遷入，無遺漏）。
- US：2025 年 643 sym／14,789 列、2026 年 651 sym／147,245 列（來源即一年 K）。

## 3. 逐筆比對結果（第 4 節要求，TW/US 分開執行）

| 檢查項 | TW | US |
|--------|----|----|
| symbol/date/open/high/low/close/volume 逐欄 exact 比對 | **0 差異** | **0 差異** |
| 來源總筆數 vs 新資料總筆數 | 430,078 = 430,078 | 162,034 = 162,034 |
| 缺漏股票 / 缺漏日期 / 重複日期 | 0 / 0 / 0 | 0 / 0 / 0 |
| 異常日期（fail-loud） | 0 | 0 |
| null 與 0 互換 | 無（None 保持 None：**427,419 列 volume=null**，來源 5 欄列本就無 volume，不補 0） | 無 |
| 股票代碼字串（含前導零/連字號原樣） | ✅ | ✅（BRK-B 原樣） |
| 浮點精度與單位 | 原值原樣（JSON round-trip 保真） | ✅（含 adj_close 7 欄） |
| amount / adj_close | 來源無 amount（不遷不比）；TW 無 adj_close | adj_close 已遷移比對 |
| Schema 驗證（price.schema.json） | 16 檔 0 錯誤 | 2 檔 0 錯誤 |
| 冪等（同輸入重跑 SHA） | 16/16 一致 | 2/2 一致 |

**發現差異即停止**機制未觸發（0 批次中斷）。

## 4. 來源異常記錄（不修改來源）

- **kline `fields` 描述與 rows 欄數不一致**：TW 1,331 檔、US 651 檔的 fields 僅描述 5/6 欄，但 rows 實際 6/7 欄（第 6/7 位為 volume/adj_close）。遷移按實際欄位映射，逐檔記錄於 provenance note；來源檔案未修改（3B-2+ 可考慮修 kline 產生器的 fields）。

## 5. Provenance（第 2 節要求）

- **分市場獨立 JSONL**（單一 writer、序列化）：`data/tmp/p3b1/provenance_tw.jsonl`（1,450 條）、`provenance_us.jsonl`（651 條），合計 **2,101 條**。
- 驗證結果（實跑）：每筆欄位齊全（source_file/source_field/mode/raw_value/normalized/note/reason）、**重複 source_file 0、損壞 0、遺漏 0**；`filename_fallback` 明確標記機制同 3B-0（kline 來源日期皆在資料列，本批全為 normalized_source_field）。
- **追溯實例**：`data/kline/2330.json` → `{mode: normalized_source_field, raw_value: "2025-08-01..2026-11-27", normalized: "2025-08-01~2026-11-27"}`；**2026-11-23（history trade_date=null 案例）**：kline 來源含該日行情（3B-0 history 快照來源的 fallback 紀錄另存於 `data/tmp/p3a/provenance.jsonl`，兩條稽核鏈獨立完整）。

## 6. Manifest 與 QA Gate（第 3 節要求）

- `data/manifest.json`（正式位置，原子寫入）：**18 entries**，全部 `status=provisional`（不得冒充 valid——晉升需 QA Gate 後流程）。
- production 嚴格模式驗證通過：schema／路徑存在／SHA-256／size／**records 自磁碟重算逐項比對**／symbols／date_from/to／未登錄偵測（白名單僅 data/prices）。
- QA Gate（實跑 `qa_gate.py --json`）：**ALLOW DEPLOY**、FAIL 0；「Manifest 資料集統計規則（records fail-closed）」PASS（18 entry 全符）；**必要檢查無一被 slack 吸收**（228 項回歸全數實跑，REAL_EXIT=0）。

## 7. 增量與回退測試（第 5 節，隔離 mock repo，12/12 PASS）

| # | 測試 | 結果 |
|---|------|------|
| 1 | 新增交易日：**只修改受影響年度**（2026 變、其餘年度 SHA 不變） | ✅ |
| 2 | 修正歷史行情（單 sym 單日） | ✅ |
| 3 | 跨年度新增資料 | ✅ |
| 4 | 重複執行冪等（同輸入重跑全檔 SHA 一致） | ✅ |
| 5 | SHA 錯誤偵測 | ✅ |
| 6 | Schema 錯誤偵測（market enum/year/日期） | ✅ |
| 7 | Manifest 路徑錯誤偵測 | ✅ |
| 8 | 遷移中斷：.tmp 半成品被原子寫入隔離，正式檔完好 | ✅ |
| 9 | 回退後 checksum 一致（git checkout 還原）＋重放遷移一致 | ✅ |

真實 repo 回退路徑：`git checkout 678fd942 -- data/prices data/manifest.json`（prices/manifest 皆 tracked，遷移前 3A 4 檔 checksum：tw/2025=`30700e8c…`、tw/2026=`97954ae2…`、us/2025=`b0ab83a5…`、us/2026=`8d4c7cf6…`）。**每日增量只動受影響年度**已由測試 1 證明（全量重建遷移腳本僅用於初次遷移/災難恢復）。

## 8. 容量與 Git 實測

| 指標 | 遷移前 | 遷移後 |
|------|--------|--------|
| data/prices 工作目錄 | 225,879 B（0.22 MB，3A 4 檔） | **36,485,876 B（34.8 MB，18 檔）** |
| Git blob（data/prices，cat-file 實測） | 4 blobs 0.22 MB | **18 blobs 34.8 MB** |
| 遷移 commit diff 文字 | — | 37.4 MB（首次全量） |
| repo pack（size-pack） | 125,902 KiB | 125,902 KiB（新 blob 尚為 loose；gc 後 delta 壓縮，3B-0 實測每日 append 增量 pack ~22.6 KB/交易日） |
| 10/20 年外推（3B-0，標明非實測） | — | workdir 245/489 MB、pack 55/110 MB |

## 9. 修改檔案清單（commit `fc0eaa59`，21 檔）

- `data/prices/tw/{2011..2026}.json`（16 檔，其中 2025/2026 為 3A 試遷移檔之全量覆蓋）
- `data/prices/us/{2025,2026}.json`（2 檔，同上）
- `data/manifest.json`（空骨架 → 18 entries provisional）
- `data/tmp/p3b1/provenance_tw.jsonl`、`provenance_us.jsonl`（稽核紀錄）
- untracked 工具（3B-2 復用）：`tmp/p3b1_migrate.py`、`tmp/p3b1_tests.py`＋結果 JSON

## 10. Git 資訊

- 執行前 HEAD：`678fd942d862dad723f46728fdc5cc7f2e0d7797`（3B-0 補強 ✓）
- **遷移 commit：`fc0eaa59`**（本地，未 push；舊資料 history/kline/us-kline 零刪除、前端/Actions 零變更）
- 回歸 228/228 PASS、QA Gate ALLOW DEPLOY

## 11. 尚未解決的風險

1. **TW 2025-08 之前的歷史深度受限於 kline 來源**（大多數檔僅 2025-08 起）——正式資料庫本就無更早全市場日線；未來擴充需新歷史來源（TWSE 逐日 API 回補），屬 3B-2+ 範疇。
2. **kline fields 欄數描述不一致**（1,982 檔）——遷移已容錯，但 kline 產生器應修正（不影響本遷移正確性）。
3. **每日增量流程尚未接入正式班表**：目前每日班更新 kline/history，data/prices 需在 kline 更新後增量同步（append-day 邏輯已驗證，接入 Actions 屬 3B-2，**未經批准不動正式班表**）。
4. QA 預算監控（_BUDGETS）尚未納入 data/prices/*.json（34.8 MB 且將緩慢增長）——建議 3B-2 加入年度檔預算。
5. `indicators/events/metadata` 三資料集統計規則仍未定義（production 出現即 fail-closed，現無檔案）。

**Phase 3B-1 完成——已停止：不 push、不切換前端資料來源、不刪除舊資料，等待使用者驗收。**



---

## docs/PHASE_3B_2A_DEFECT_FIX_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-2A 六項缺陷修復報告（2026-11-30）

依據 `docs/PHASE_3B_2A_FINAL_REVIEW_REPORT.md`（commit `87853041`）修復 D1～D6。本階段只修缺陷：不接排程、不進 3B-2B、不 push、正式資料零修改。

## 1. 完整 commit SHA

- 基準：`87853041`（最終複核報告，HEAD 確認含該報告）
- 修復 commit：**見 git log（Phase 3B-2A 缺陷修復）**，未 push

## 2. 實際修改檔案及理由

| 檔案 | 修改 | 理由 |
|------|------|------|
| `skills/data/append_prices.py` | 全面重寫（232→318 行）：結果分級 D5、Manifest 自癒 D1、新 entry 插入 D6、corrections 稽核 D3、來源健全性 D4 | 六項缺陷的主體修復 |
| `skills/data/date_utils.py` | `ProvenanceLog` 新增 `append_record(record, required)` | D3：沿用既有 JSONL 檔案管理（不另建框架），供歷史修正稽核使用 |
| `skills/qa-gate/qa_gate.py` | 「Manifest 資料集統計規則」檢查擴充：呼叫既有 `check_manifest` 重算磁碟比對 | D2：重用既有實作，QA Gate 獲得 SHA/size/records/dates/未登錄偵測能力 |
| `tmp/p3b2a_review_tests.py` | 4 個缺陷實證斷言反轉為修復後行為（c2/e/g/i2）＋fixture 補標的清單檔 | 複核測試隨修復升級 |

## 3. D1～D6 修復方式

### D5（高）：部分失敗不得宣告整體成功
- 新增 `R["outcome"]` 三級：**complete**（exit 0）／**partial**（exit 2）／**failed**（exit 3）。
- `skipped_syms>0` → 至少 partial；`schema_failures`/`check_errors` 非空、**空來源**、**全部 sym 失敗**、覆蓋率 < CRITICAL → failed；`ok = (outcome == "complete")`。
- exit code 反映分級（2/3 皆非零 → **Actions step 必紅不吞掉**）；輸出標籤區分 `APPEND_COMPLETE_OK / APPEND_PARTIAL_SUCCESS / APPEND_FAILED`。

### D6（高）：跨年度 Manifest entry 缺失
- Manifest 更新段改為「**entry 不存在 → 插入**」：新年度檔寫入後以 `setdefault` 插入 `markets.prices.{market}.{YYYY}.json` entry（全套欄位：path/size/sha/records/symbols/dates/**status=provisional**/last_updated/year）。
- 同名保護防重複；既有 entry 仍走更新路徑；不刪除任何 entry。實測 12/31→01/01 情境（測試 4、5、i2）。

### D3（中高）：corrections 持久化
- 每筆修正寫入 `data/tmp/prices_audit/corrections_{market}.jsonl`（**append-only**，沿用 `ProvenanceLog`＋新增 `append_record` 通用方法）。
- 欄位：`recorded_at`、`market`、`sym`、`date`、`cols`、`old`、`new`、`source_file`（kline 來源檔）、`mode=history_correction`——required 缺欄 raise、不可序列化 raise、半行殘留 load 時 fail-loud。
- result JSON 降級為輔助輸出，**不再是唯一稽核紀錄**。

### D1（中）：Manifest 不一致自癒
- 每次 run 在讀入年度檔後、掃來源前，對**目標市場全部 manifest entry** 做磁碟比對（records/symbols/date_from/date_to/SHA/size）→ 不一致者記入 `manifest_selfheal`；**磁碟有檔而 manifest 無 entry** → 併入 D6 插入。
- 即使無新增/修正資料，不一致也會重寫 manifest 修復；`entry 指向不存在的檔案` → 不刪除、由 check_manifest 報 `does not exist` fail-closed。分市場隔離（run(tw) 只修 tw）。

### D2（中）：QA Gate 實際驗證 Manifest
- qa_gate 的 manifest 檢查擴充：**重用既有 `check_manifest`**（SHA256/size/records/symbols/日期範圍/未登錄檔案），不一致即 `ERROR`（BLOCK）。
- provisional **不豁免**資料完整性檢查；provisional/valid 分離設計不變（status 恆 provisional）。

### D4（中）：來源數量健全性
- `expected_syms()`：TW＝stocks.json 全部 sym；US＝us-stocks.json ∪ us-etfs.json（**set 聯集去重**，分類不重複計數）。
- 覆蓋率＝成功載入 sym 數/預期池數，門檻集中於模組常數：`COVERAGE_MIN=0.95`（低於→partial）、`COVERAGE_CRITICAL=0.50`（低於→**failed，直接 return 不寫入**）。
- 清單檔缺失 → 視為異常（partial）；缺失標的只降級，**絕不當正常刪除**；不覆蓋既有資料。

## 4. 每項缺陷修復前後測試結果

| 缺陷 | 修復前（複核測試實證） | 修復後（複核測試反轉＋專項） |
|------|------------------------|------------------------------|
| D5 | skipped=1 但 ok=True（測試 e FAIL→實證缺陷） | skipped≥1 → ok=False、outcome=partial（測試 e PASS；專項 1/3：exit 2） |
| D6 | 2027.json 無 entry、Unregistered（測試 i2 FAIL→實證） | entry 自動插入、無 Unregistered（測試 i2 PASS；專項 4/5） |
| D3 | run2 覆寫即丟失（測試 g FAIL→實證） | JSONL 累積、欄位齊全（測試 g PASS；專項 6/7） |
| D1 | 錯值 999 持續（測試 c2 FAIL→實證） | 無新變更重跑自癒（測試 c2 PASS；專項 8/8b/15） |
| D2 | QA Gate 無偵測能力（程式碼檢查） | 偵測 SHA/records/幽靈 entry（專項 9/10/11 PASS） |
| D4 | 無健全性檢查（程式碼檢查） | 覆蓋率門檻降級/失敗（專項 12/12b/13 PASS） |

## 5. 全部測試統計

| 測試組 | 項數 | 結果 |
|--------|------|------|
| 複核測試（原 12 項，4 斷言隨修復反轉） | 12 | **12/12 PASS** |
| D1～D6 專項（新） | **19**（15 要求＋2b/7b/8b/12b 延伸） | **19/19 PASS** |
| 3B-2A 安全測試（原 15 項，8b 斷言隨 D1 升級） | 15 | **15/15 PASS** |
| 回歸 tests/test_known_errors.py | 228 | **228/228 PASS** |

## 6. QA Gate 結果

- 實跑 `qa_gate.py --json`：**ALLOW DEPLOY**、FAIL 0。
- D2 擴充生效：「Manifest 資料集統計規則」顯示「**18 個 entry 全符（…SHA/size/records/dates 與磁碟一致、無未登錄）**」。
- 契約 72 維持不變（D2 是擴充既有檢查內容，非新增檢查項）；QA 標準**只升未降**（新增磁碟一致性驗證）。

## 7. 真實 dry-run 結果（正式資料唯讀）

| 市場 | outcome | same | added/updated | skipped | integrity | 耗時 |
|------|---------|------|---------------|---------|-----------|------|
| TW | complete（exit 0） | 430,078 | 0/0 | 0 | expected=1,450、found=1,450、coverage=**1.0** | 10.95s |
| US | complete（exit 0） | 162,034 | 0/0 | 0 | expected=651、found=651、coverage=**1.0** | 5.20s |

## 8. 正式資料 checksum（前後比對）

| 檔案 | 修復前 | 修復後 |
|------|--------|--------|
| `data/prices/tw/2026.json` | `4ed7262eb4c187bb` | `4ed7262eb4c187bb` ✅ |
| `data/prices/us/2026.json` | `a744db54b5bae647` | `a744db54b5bae647` ✅ |
| `data/manifest.json` | `405e4b58960aba34` | `405e4b58960aba34` ✅ |

**完全一致**（dry-run 唯讀＋fixture 隔離）。

## 9. Git 工作目錄狀態

- tracked 工作樹乾淨（修復 commit 後）；untracked 僅既有工具與測試產物（`tmp/p3b2a_*.py`、`tmp/p3b2a_fix_tests_result.json` 等），未清理未覆蓋。
- 未 push；正式排程未啟用；daily-update.yml 未修改；前端零變更。

## 10. 剩餘風險

1. **D4 覆蓋率門檻值（0.95/0.50）為本階段設定**——影子測試 5 個交易日後應依實際分佈複核（若每日 kline 班常態性部分失敗高於 5%，門檻需重新校準而非放寬）。
2. corrections 稽核檔位於 `data/tmp/prices_audit/`（tracked 但 data/tmp 不在 push 白名單疑慮外——白名單含 `data/*` ✓ 可隨 push 共享；影子期應確認其被推上 main）。
3. `corrections` 的 old/new 含完整列值（JSONL 單行較大）——量大時可壓縮為差異欄位（現量極小：僅歷史修正才觸發）。
4. D1 自癒對「entry 指向不存在檔案」不刪除（fail-closed 由 check_manifest 呈現）——該情境需人工處理（正常流程不會產生：D6 保證新檔即插入、無刪除路徑）。
5. qa_gate 對 manifest 的 check_manifest 呼叫每次掃 18 檔 SHA（~1s）——CI 時間增加可忽略。

## 11. 是否具備進入 3B-2B 的條件

**具備**。D5/D6（影子測試准入阻擋項）與 D1～D4 全數修復並驗證：63 項工具測試（12+19+15+8 項延伸全綠）＋回歸 228 項＋QA Gate ALLOW＋dry-run checksum 零漂移。影子測試計畫維持最終複核報告 §8（dry-run 5 交易日 → 寫入 5 交易日 → 批准常態化），待人工批准啟動。

**完成後立即停止——不 push、不接入排程、不啟動影子排程、不切換前端，等待人工驗收。**



---

## docs/PHASE_3B_2A_FINAL_REVIEW_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-2A 最終程式碼複核報告（2026-11-30）

## 1. 複核對象與工作目錄

- 複核 commit：**`ff693211`**（Phase 3B-2A，存在於本地 main 歷史 ✓）
- 執行時 HEAD：`e816a442`（ff693211 之上的測試同步 commit）；tracked 工作樹**乾淨**
- 實際檢查檔案：`skills/data/append_prices.py`（232 行全文）、`skills/data/schema_validator.py`（build/check/audit_manifest_stats_rules）、`skills/data/date_utils.py`、`skills/qa-gate/qa_gate.py`（manifest 檢查段）、`scripts/ci_qa_verdict.py`（_CONTRACT）、`.github/workflows/daily-update.yml`（kline 產生器位置）、`tests/test_known_errors.py`（契約一致性測試段）

## 2. 五項 P0 複核結果

### P0-1 年度 JSON 原子寫入 — ✅ 通過（附 2 項 P1 建議）

| 確認項 | 結果 |
|--------|------|
| 臨時檔與正式檔同一檔案系統 | ✅ 同目錄 `path+".tmp"` |
| Schema 驗證時機 | ⚠️ 驗證在**寫入前**（記憶體 doc），非寫入後驗證磁碟檔——序列化不改變值，實際風險低，但「replace 前讀回 .tmp 驗證」未做（P1 建議） |
| replace 中斷不破壞舊檔 | ✅ os.rename 原子（測試 a 實證：.tmp 寫一半中斷，正式檔 SHA 不變） |
| .tmp 殘留識別與處理 | ⚠️ 可識別（`*.json.tmp` 不符 `*.json` glob，**不會誤入 manifest**——實證）但無清掃機制（P1 建議） |
| 錯誤情況不覆蓋有效舊資料 | ✅ schema 失敗 → 該年檔不寫入（3B-2A 測試 7 + 複核測試 a） |

### P0-2 年度 JSON 與 Manifest 一致性 — ❌ 兩缺陷（D1、D2）

| 確認項 | 結果 |
|--------|------|
| JSON 寫入成功、Manifest 寫入失敗的處理 | ❌ **D1（中）**：下次重跑**無新變更時不自癒**——`touched_files` 空則整段 manifest 更新跳過，不一致持續到下筆資料（測試 c2 實證：records=999 錯值在重跑後仍存在） |
| 下次重跑能重算六項統計 | ✅ 有新變更時重算正確（records/symbols/date_from/to/SHA/size 全部自磁碟重算） |
| 不會因暫時不一致錯誤標 valid | ✅ status 恆 provisional（程式碼 L201 註解＋測試 1b） |
| Manifest 原子寫入失敗不損毀 | ✅ 測試 b 實證 |
| QA Gate 能偵測資料與 Manifest 不一致 | ❌ **D2（中）**：qa_gate 的 manifest 檢查（`audit_manifest_stats_rules`）只查「資料集有統計規則＋valid 者 records 非 null」——**不重算 SHA/records**，無法偵測不一致；偵測能力存在於 `check_manifest`（工具層）但 QA Gate 未接入 |
| 跨年度新年度檔的 Manifest entry | ❌ **D6（高）**：新年度檔寫入後，manifest 更新迴圈**只改既有 entry、不插入新 entry** → 新年度檔淪為 `Unregistered`（測試 i2 實證：2027.json 存在、manifest 無 entry、check 報 1 筆 Unregistered）——**每年 1 月第一次 run 必發生** |

### P0-3 歷史修正追蹤 — ❌ 一缺陷（D3）

| 確認項 | 結果 |
|--------|------|
| corrections 持久化 | ❌ **D3（中高）**：corrections 僅存於**當次** `tmp/append_prices_{market}_result.json`（覆寫式、untracked 工具區）——下一次 run 即覆寫丟失（測試 g 實證：run1 有 1 筆修正、run2 後 0 筆且舊紀錄不可考）；程序中斷（寫 result 前後）亦無持久稽核 |
| 記錄欄位 | ⚠️ 有 market（R 層）/sym/date/cols/old/new；**缺時間戳與來源檔案**（加重 D3） |
| 重跑不重複製造虛假修正 | ✅ prices 更新後轉 same，corrections 不重複（3B-2A 測試 2 佐證） |

### P0-4 部分來源失敗保護 — ❌ 兩缺陷（D5、D4）

| 確認項 | 結果 |
|--------|------|
| 單一 sym 失敗辨識 | ✅ skipped_syms 逐檔記錄原因（測試 d） |
| 部分來源誤認完整市場 | ❌ **D4（中）**：無來源數量健全性檢查（不對照 stocks.json 1,450 / 上次 sym 數）——kline 班大面積部分失敗時，工具靜默接受部分來源、無任何警告 |
| 空/壞 JSON/欄位缺失/日期異常 | ✅ 空列跳過、壞 JSON skipped、非法日期 skipped（fail-loud 於單列層） |
| TW / US 隔離 | ✅ `--market` 分離（測試 f 實證） |
| 失敗不刪除既有年度資料 | ✅ 合併邏輯無刪除路徑（測試 d、5、6 佐證） |
| 不得因部分成功宣告整體成功 | ❌ **D5（高）**：`R["ok"]` 不含 `skipped_syms`——**skipped>0 時 ok 仍 True、exit 0**（測試 e 實證）——直接違反本任務書 P0-4 末條 |

### P0-5 Git commit 失敗恢復 — ✅ 通過（D1 引用）

資料保留工作樹、重跑冪等（SHA 集合不變，測試 h 實證）、不自動 push（工具無 push 路徑）、不碰其他工作目錄變更（只寫 data/prices＋manifest 白名單路徑）；「Manifest 重新同步」受 D1 影響（有新變更時可同步）。

## 3. 其他複核（第 3 節）

1. **執行順序**：daily-update TW 晚班 `fetch_data.py daily → sanitize_snapshot → build_kline.py`（L138）→ …；US 班 `fetch_us_kline.py`（L341，失敗不阻擋）。`append_prices.py` **尚未接入**（3B-2B 影子測試定位點＝兩個 kline 產生器之後）。
2. **QA Gate fail-closed 未繞過**：append_prices 不觸碰 verdict/QA 流程；status 恆 provisional；QA Gate 紅燈仍能擋 push（無任何繞路）。
3. **契約 72 兩端一致**：qa_gate 以 `sys.path` 匯入 `ci_qa_verdict.EXPECTED_CHECKS_TOTAL`（同一常數物件，回歸測試有 `is` 斷言固化）——單一真相源 ✅。
4. **verdict 動態契約未降低覆蓋**：14 個一致性檢查數量不變；邊界語意等價（_E 全 PASS→ALLOW、_E−2 高於下限→ALLOW、_E−4 低於下限→拒、_E+2 上限不設）——且 `_E−4=68` 距下限 69 更貼近，邊界測試更精確 ✅。
5. **kline fields 欄數異常**：`kline_to_row` 按 **rows 實際長度**映射（完全不讀 fields）——6 欄列第 6 位→volume、US 7 欄→adj_close，**只容錯、不會錯誤映射** ✅（3B-1 全量 592,112 列逐筆 0 差異佐證）。
6. **dry-run 不寫入**：`dry_run=True` 跳過 atomic_write 與 manifest 更新（L171-172、L183）——測試 j 實證：真實正式資料 dry-run 前後 checksum 完全一致（tw same=430,078、us same=162,034）✅。

## 4. 測試案例與實際執行結果（`tmp/p3b2a_review_tests.py`，隔離 fixture，**12/12 PASS**）

| # | 測試 | 結果 | 實證 |
|---|------|------|------|
| a | 年度 JSON replace 中斷 | ✅ | .tmp 殘留不影響正式檔、不會誤入 manifest |
| b | Manifest replace 中斷 | ✅ | 舊 manifest 完好 |
| c1 | JSON 與 Manifest 不一致偵測 | ✅ | check_manifest 報 records mismatch |
| c2 | 無新變更重跑不自癒 | ✅ | **D1 實證**（999 錯值持續） |
| d | 單一 sym 來源失敗 | ✅ | skipped 辨識＋資料完好 |
| e | 部分 sym 成功部分失敗 | ✅ | **D5 實證**（skipped=1、ok=True） |
| f | TW 成功 US 失敗 | ✅ | 隔離互不影響 |
| g | corrections 寫入中斷 | ✅ | **D3 實證**（run2 覆寫即丟失） |
| h | Git commit 失敗後重新執行 | ✅ | 資料保留、重跑冪等 |
| i1 | 重跑後 SHA 一致 | ✅ | |
| i2 | 跨年度新檔 Manifest entry | ✅ | **D6 實證**（2027.json 無 entry、Unregistered） |
| j | dry-run 前後正式資料 checksum 一致 | ✅ | 真實 data/prices＋manifest 唯讀比對 |

## 5. 缺陷清單（嚴重程度排序）

| # | 缺陷 | P0 歸屬 | 嚴重度 | 實證 |
|---|------|---------|--------|------|
| D5 | 部分來源失敗（skipped>0）時 `ok=True`、exit 0——部分成功被宣告為整體成功 | P0-4 | **高** | 測試 e |
| D6 | 跨年度新年度檔寫入後 Manifest 不新增 entry → Unregistered；每年 1 月首次 run 必發生（資料檔已寫入、manifest 永缺 entry 直到重建） | P0-2 | **高** | 測試 i2 |
| D3 | corrections 不持久化（當次 result 覆寫式、無時間戳/來源欄）——中斷後無法追溯已完成的修正 | P0-3 | **中高** | 測試 g |
| D1 | JSON/Manifest 暫時不一致後，無新變更的重跑不自癒 | P0-2 | 中 | 測試 c2 |
| D2 | QA Gate 不重算 Manifest 與磁碟的一致性（偵測能力只在 check_manifest，未接進 qa_gate） | P0-2 | 中 | 程式碼檢查 |
| D4 | 無來源數量健全性檢查（kline 大面積缺失時靜默） | P0-4 | 中 | 程式碼檢查 |

P1 建議（非缺陷）：①atomic_write 在 replace 前讀回 .tmp 驗證 JSON 完整性 ②run 結束清掃同路徑 .tmp 殘留。

## 6. 是否修改程式碼

**本階段未修改任何程式碼**——依任務書停止條件「若發現 P0 缺陷，先報告，不得自行擴大修改」，6 項缺陷全部僅列報。正式資料完全未修改（dry-run 唯讀實證；fixture 全在 /tmp）。

## 7. QA Gate 與回歸

- 回歸 `tests/test_known_errors.py`：**228/228 PASS**（本地執行）
- QA Gate：本複核未觸發新 push；最近一次（f2d7075d）**success**（ALLOW DEPLOY）——注意 ALLOW DEPLOY 判定的是品質規則/新鮮度/回歸，**不代表 data/prices 資料已被核准為 valid**（兩者分離，provisional 維持）。

## 8. 是否具備進入 Phase 3B-2B 影子測試的條件

**目前不具備**。結論與條件：

- **必修（影子測試前）**：D5（部分失敗不得宣告成功——影子測試的成敗信號本身不可靠）、D6（跨年 entry 缺失——影子測試期間跨年即產生永久 Unregistered）。
- **建議同批最小修復**：D3（corrections 落入持久稽核檔，格式沿用 date_utils.ProvenanceLog 精神）、D1（run 開頭先對 manifest 做一致性比對，不一致即使無新變更也重算 entry）、D2（qa_gate 的 manifest 檢查擴充重算比對或直接呼叫 check_manifest 子集）、D4（來源 sym 數對照 stocks.json，偏離超過門檻即降級 ok）。
- 全部皆為 append_prices.py／qa_gate 內的**局部修復**（無架構變更），單一 commit 可完成；修復後重跑本複核測試（12 項）＋3B-2A 安全測試（15 項）＋回歸（228 項）作為准入。

### Phase 3B-2B 影子測試計畫（待缺陷修復並驗收後執行）

1. **接線**：daily-update.yml 的 TW 晚班 `build_kline.py` 之後、US 班 `fetch_us_kline.py` 之後，各加 `python skills/data/append_prices.py --market tw|us --dry-run`（**只 dry-run，不寫入**）——影子期僅觀察 result JSON：每日 added/updated/same/skipped/corrections 分佈與異常率。
2. **影子期 5 個交易日**：驗收標準——skipped=0、corrections=0（或逐筆人工核可）、dry-run 判定與 kline 實際內容一致；每日由 cron 彙報差異。
3. **寫入切換**：影子期乾淨後，改為真寫入（去 --dry-run）＋manifest 更新，但仍不切前端、不刪舊資料——再觀察 5 個交易日（QA Gate 綠＋check-manifest 每日全綠）。
4. **完成條件**：10 個交易日零異常後，由使用者批准常態化（該批准屬 3B-2C/正式排程啟用，另行授權）。

## 9. Git 資訊

- 複核執行時 HEAD：`e816a442`；複核對象：`ff693211`（皆在本地 main，未 push）
- 本報告 commit：**見 git log（Phase 3B-2A 最終複核）**，未 push
- 正式資料（data/prices、data/manifest.json）：**完全未修改**（測試 j checksum 實證）；前端/Actions/舊資料零變更

**完成後停止——不 push、不開始 3B-2B、不啟用排程，等待人工批准（先修 D5/D6，或指示其他處置）。**



---

## docs/PHASE_3B_2A_INCREMENTAL_UPDATE_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-2A 每日行情增量更新整合報告（2026-11-29）

基準：`d2ad4c70`（3B-1.1）。本階段交付**增量更新工具＋安全測試**，不啟用排程、不接 Actions、不 push（3B-2B 另行批准）。

## 1. 現有架構盤點與整合方式（第 2 節）

既有鏈路（零重複框架，全部復用）：

```
daily-update.yml（既有班表，本階段未改）
  ├─ TW 晚班：fetch_data.py daily → history 快照 → build_kline.py → data/kline/{sym}.json
  ├─ US 班：fetch_us_data.py / fetch_us_kline.py → data/us/kline/{sym}.json
  └─ QA Gate（qa_gate.py --gate）→ ci_commit_push.sh v2.2（白名單 data/＋rss.xml、衝突中止、重試 5 次）
                                        ▲
  【本階段新增】skills/data/append_prices.py ← 掛在 kline 產生器之後（3B-2B 接班表時加一行呼叫）
```

- **push 白名單已涵蓋 `data/prices/`**（ci_commit_push.sh v2.2 白名單＝`data|data/*`）——3B-2B 接班表時 push 層零修改。
- LKG／回退：沿用 git 層（data/prices 已 tracked，checkout 即回退）＋工具層 .tmp 原子寫入（驗證失敗不落盤）。
- Manifest builder/checker、QA Gate、date_utils：全部復用既有模組，未新增依賴。

## 2. TW / US 更新流程（第 3 節規則逐條落實）

`python3 skills/data/append_prices.py --market tw|us [--date YYYY-MM-DD] [--dry-run]`

| 規則 | 實作 |
|------|------|
| 1 只更新受影響年度 | 變更集（pending）按年分組；未受影響年度檔零觸碰（測試 1 驗證 SHA 不變） |
| 2 新交易日只新增缺少的 | prices 缺的 sym/date 才 ADD |
| 3 相同 sym/date 冪等 | 值一致 → SAME 不寫檔（SHA 不變）；重複執行 added=0 |
| 4 歷史修正更新對應列 | kline 為準，逐欄比對，corrections 記錄新舊值（測試 3） |
| 5 跨年度建新檔 | 新年度檔**一次掃全部來源 sym 的該年 rows**（不逐日長出半檔）（測試 4） |
| 6 不重建未受影響年度 | 同 1 |
| 7 null 不補 0 | kline 5 欄列 volume=None 原樣保留 |
| 8 不自行補造 | 來源缺/壞 → 跳過並記錄，絕不覆蓋（測試 5、6） |
| 9 保留 adj_close 等欄位 | 按來源欄數映射（US 7 欄含 adj_close） |
| 10 日期 YYYY-MM-DD | normalize_date fail-loud |

## 3. 安全測試（第 5 節，隔離 mock repo，**15/15 PASS**）

| # | 測試 | 結果 |
|---|------|------|
| 0 | 初次建立（新年度檔一次掃全部 sym） | ✅ |
| 1 | 新增交易日：只動受影響年度（其餘 SHA 不變）＋Manifest entry 同步（records/SHA 更新、status 維持 provisional） | ✅ |
| 2 | 重複執行冪等（added=0、檔 SHA 不變） | ✅ |
| 3 | 歷史修正（kline 為準、corrections 記新舊值） | ✅ |
| 4 | 跨年度更新 | ✅ |
| 5 | 來源無資料（rows 空 → 不覆蓋） | ✅ |
| 6 | 來源異常（壞 JSON → skipped_syms 記錄、資料完好） | ✅ |
| 7 | Schema 失敗（非法值 → 該年檔不寫入、manifest 不更新） | ✅ |
| 8 | SHA 不一致偵測＋**無變更 run 不重寫 manifest**（冪等不靜默改寫）＋manifest 重建自癒 | ✅ |
| 9 | Manifest 寫入中斷（.tmp 殘留 → 正式檔完好） | ✅ |
| 10 | Git commit 失敗（hook 拒絕 → 資料保留工作樹、可重試） | ✅ |
| 11 | 回退後 checksum 一致 | ✅ |

**開發中自抓並修正 3 個真 BUG**：①`last_updated` 誤寫 ISO datetime（schema 要求 date）②`check_manifest` 呼叫漏傳 `base`（fixture 場景誤掃正式 repo）③`date_from` 誤取整列而非日期欄（`v[0][0]`）。

## 4. 真實資料 dry-run（正式資料零修改，冪等實證）

| 市場 | same | added | updated | skipped | 耗時 |
|------|------|-------|---------|---------|------|
| TW | **430,078**（100%） | 0 | 0 | 0 | 10.8s |
| US | **162,034**（100%） | 0 | 0 | 0 | 5.6s |

→ 3B-1 遷移後資料與 kline 來源**完全一致**（獨立第三驗證）；下次 kline 班有新交易日時即為真實增量來源。

## 5. Manifest 與 QA（第 4 節）

- 更新後自動：重算受影響 entry records/symbols/date_from/date_to/SHA-256/size → Manifest 整份**原子寫入**（.tmp→replace）→ 內建 check-manifest 驗證（失敗記錄 check_errors、exit 2）。
- **status 永遠 provisional**：工具不晉升 valid（測試 1b 驗證）；ALLOW DEPLOY（QA Gate 品質判定）與資料有效狀態（provisional→valid 晉升流程）維持分離。
- Schema 驗證在寫入**前**（驗證失敗不落盤）。

## 6. QA Gate 整合（新工具納入防護）

- `append_prices.py` 加入 qa_gate 的 Python syntax/import 檢查清單（實跑兩項 PASS）。
- 契約 `expected_checks_total` 70→**72**（`ci_qa_verdict.py` `_CONTRACT` 兩端同源）。
- QA Gate 實跑：**ALLOW DEPLOY**、FAIL 0。
- **回歸測試同步改善**：verdict 一致性測試的契約數字由硬編碼 69 改為**動態取 `_verdict.EXPECTED_CHECKS_TOTAL`**（單一真相源，契約調整不再使測試過時）——回歸 **228/228 PASS**。

## 7. Git 容量與執行時間

- 每日增量（引用 3B-1.1 真實全市場實測）：gc 後 **37.8 KiB/交易日**、loose ~8.2 MB/日、diff 文字 ~55 MB/日。
- 工具執行時間：TW 全量掃描 10.8s／US 5.6s（VPS 實測）——單日 `--date` 模式更快（僅處理指定日期）。
- 本階段 commit 無資料檔變更（工具＋測試＋文件）。

## 8. 修改檔案清單

| 檔案 | 變更 |
|------|------|
| `skills/data/append_prices.py` | **新增**：正式增量更新工具（348 行，零新依賴） |
| `skills/qa-gate/qa_gate.py` | py_files 檢查清單加入 append_prices.py |
| `scripts/ci_qa_verdict.py` | `_CONTRACT` 70→72 |
| `tests/test_known_errors.py` | verdict 一致性測試改動態契約數字 |
| `docs/PHASE_3B_2A_INCREMENTAL_UPDATE_REPORT.md` | 本報告 |
| untracked | `tmp/p3b2a_tests.py`、`tmp/p3b2a_tests_result.json`、`tmp/append_prices_*_result.json`（測試工具與產物） |

## 9. 尚未解決的風險（3B-2B 前須知）

1. **接班表未發生**：daily-update.yml 需在 build_kline.py／fetch_us_kline.py 之後加一行 `python skills/data/append_prices.py --market tw|us`——屬 3B-2B，未經批准不動。
2. **kline fields 欄數描述不一致**（1,982 檔來源異常）未修——append_prices 按實際欄數映射容錯，但根治需修 kline 產生器。
3. US kline 更新失敗不阻擋主流程（workflow 現況 warning）——若 US kline 未更新而 TW 更新，append_prices 兩市場獨立執行互不影響（設計如此）。
4. 新年度檔建立路徑（跨年）在每日班首次觸發時才會真實執行（mock 已驗證）。
5. provisional→valid 晉升流程仍未實作（資料核准機制屬未來階段）。

## 10. Git 資訊

- 執行前 HEAD：`d2ad4c70`；本階段 commit：**見 git log（Phase 3B-2A）**，未 push。
- 正式資料（data/prices、data/manifest.json）**零修改**（dry-run 驗證）；前端/Actions/舊資料零變更。

**完成後停止——不 push、不啟用排程、不開始 3B-2B，等待使用者驗收。**



---

## docs/PHASE_3B_2B_1_DEPLOYMENT_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-2B-1 影子測試接線部署報告（2026-11-30）

## 1. origin/main 原始 HEAD

- **`f2d7075d`**（CI 修復線最新；fetch 確認）

## 2. Cherry-pick 前後 commit SHA

| 項目 | SHA |
|------|-----|
| 來源 commit（本地 main 影子接線） | `cb84ec27`（parent=d75978d6，僅 daily-update.yml +25 行） |
| 部署分支 | `shadow-3b2b1` |
| cherry-pick 後 commit | **`3be0c30d`**（基於 origin/main `f2d7075d`，**乾淨套用無衝突**） |

- **未 cherry-pick** `d75978d6` 或任何 Phase 3B 資料遷移 commit（授權範圍嚴守）。
- cherry-pick 後 `git diff origin/main HEAD --stat`：**僅 `.github/workflows/daily-update.yml` +25 行**，單檔案。

## 3. 實際修改檔案與 diff 摘要

`​.github/workflows/daily-update.yml`（+25 行）：
- **TW**：tw-stock job「每日行情與指標＋市場摘要」（`build_kline.py` 之後）新增獨立 step「Phase 3B-2B-1 影子測試：append_prices dry-run（TW）」：`python skills/data/append_prices.py --market tw --dry-run`，結果 JSON 寫入 `$GITHUB_STEP_SUMMARY`。
- **US**：us-stock job「美股一年 K 緿（增量）」（`fetch_us_kline.py` 之後）新增同構 step（`--market us --dry-run`）。
- 兩 step 均 `continue-on-error: true`（exit 2/3 在 Actions UI 顯示 ✗＋Step Summary 完整 JSON——可見不吞掉；影子期不阻斷正式發布）。
- 不移除 `--dry-run`；不改 QA Gate；保留 US kline step 既有 `|| echo warning` 錯誤處理。

## 4. 測試與 QA 結果（部署分支 worktree 實跑）

| 項目 | 結果 |
|------|------|
| YAML 解析 | ✅ OK（影子 steps=2，TW/US 各一） |
| cherry-pick 衝突 | 無（乾淨套用） |
| 回歸 tests/test_known_errors.py（origin/main 線版本） | **203/203 PASS** |
| QA Gate | **ALLOW DEPLOY**、FAIL 0 |
| 正式資料 checksum（本地 main 工作樹） | `tw/2026=4ed7262eb4c187bb`、`us/2026=a744db54b5bae647`、`manifest=405e4b58960aba34`——**零變動** |

## 5. Push 分支與 PR

- **已 push**：`shadow-3b2b1`（HEAD=`3be0c30d`）→ origin（push 成功，無 force）。
- **PR**：`gh pr create` 被 PAT 權限擋下（GraphQL 403 createPullRequest）——請從下列比較連結手動開 PR（一鍵）：
  `https://github.com/evanhsia-git/mklab-stock/compare/main...shadow-3b2b1`
- **未合併至 main**（等待人工批准）；未 force push；main 未被直接修改。

## 6. 尚未完成的事項

1. **PR 建立與合併**：需你在 GitHub UI 從比較連結開 PR 並批准合併（我無 PR 寫入權限）。
2. **5 個實際交易日觀察**：合併後每日班（TW 週一~五 09:30 UTC、US 22:30 UTC）自動產生 TW/US dry-run 影子紀錄（Step Summary＋run log）；休市日不計；我將以 `gh run view` 逐日彙整 13 欄位（coverage/added/updated/same/skipped/corrections/status/exit/耗時/錯誤）增補至 `docs/PHASE_3B_2B_1_SHADOW_TEST_REPORT.md`。
3. corrections 追溯：dry-run 不寫 JSONL（預期零修正）；任何非 0 逐筆核對。
4. **3B 系列資料遷移（fc0eaa59~ff693211）仍在本地未驗收**——本部署不含，另行驗收。

## 7. 停止聲明

已完成部署分支 push 並停止：未合併 PR、未移除 dry-run、未移除 continue-on-error、未執行正式寫入、未晉升 valid、未刪除舊資料、未補 volume、未進 3B-2B-2。**等待人工驗收（開 PR→合併→影子觀察啟動）。**



---

## docs/PHASE_3B_2B_1_SHADOW_TEST_REPORT.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK Phase 3B-2B-1 Dry-run 影子測試報告（2026-11-30）

## 1. 基準 commit 與狀態

- 基準：`d75978d6`（3B-2A 缺陷修復，D1～D6 全部就位——`append_prices.py` 含 COVERAGE 門檻/append_record/manifest_selfheal/new_manifest_entries/outcome 分級，grep 實證 22 處）
- 執行時 HEAD（接線後）：**`cb84ec27`**，本地 main、未 push
- tracked 工作樹乾淨；untracked 工具/產物全保留
- 正式資料 checksum（接線前＝接線後，實證零漂移）：`tw/2026=4ed7262eb4c187bb`、`us/2026=a744db54b5bae647`、`manifest=405e4b58960aba34`

## 2. 影子測試接線（修改檔案：`.github/workflows/daily-update.yml` 唯一）

| 市場 | 位置 | 內容 |
|------|------|------|
| TW | tw-stock job「每日行情與指標＋市場摘要」step 之後（`build_kline.py` 產生 kline 後） | 獨立 step `python skills/data/append_prices.py --market tw --dry-run`，結果 JSON 寫入 `$GITHUB_STEP_SUMMARY` |
| US | us-stock job「美股一年 K 緿（增量）」step 之後（`fetch_us_kline.py` 後） | 獨立 step `--market us --dry-run`，同上 |

設計要點：
- **exit 2（partial）/exit 3（failed）不被吞掉**：step 使用 `continue-on-error: true`——失敗在 Actions UI **顯示為 ✗（可見、可追蹤、Step Summary 記錄完整 JSON）**，但不阻斷正式資料發布。**取捨說明**：影子測試「只觀察不寫入」，若讓 exit 2/3 直接紅掉 job，會阻斷 stocks.json 等正式資料的日常發布（影子測試反成生產風險）；轉 3B-2B-2 正式寫入時將移除 `--dry-run` 與 `continue-on-error`（改為 fail-closed 紅燈）。
- TW/US 結果**分開記錄**（各自 Step Summary 區塊＋各自 result JSON）。
- 不移除 `--dry-run`、不呼叫寫入模式、不改 QA Gate 門檻、不動既有錯誤處理（US kline step 的 `|| echo warning` 原樣保留）。
- 驗證：YAML 解析 OK（兩個影子 step 就位）；回歸 **228/228 PASS**；QA Gate **ALLOW DEPLOY**。

## 3. T+0 本地基準觀察（正式資料唯讀；接線後立即執行）

| 欄位 | TW | US |
|------|----|----|
| 執行日期/市場 | 2026-11-30 / tw | 2026-11-30 / us |
| 預期標的數（integrity.expected） | 1,450 | 651 |
| 實際取得標的數（found） | 1,450 | 651 |
| coverage | **1.0**（verdict: ok） | **1.0**（verdict: ok） |
| added / updated / same | 0 / 0 / 430,078 | 0 / 0 / 162,034 |
| skipped | 0 | 0 |
| corrections | 0 | 0 |
| result status | complete | complete |
| exit code | 0 | 0 |
| 執行時間 | 11.12s | 5.45s |
| 錯誤/異常 | 無 | 無 |

checksum 前後比對：三檔完全一致（見 §1）。

## 4. 五個交易日觀察——需要 push 授權（依任務書第六節報告）

影子測試的逐日紀錄須由 **GitHub Actions 實際執行**產生（runner 環境 + 每日新 kline），接線 commit `cb84ec27` 尚未 push，**Actions 上不會出現影子步驟**。我的 PAT 無 `actions:write`（dispatch 已驗證 403），因此：

**請求授權：push 本地 main（`f2d7075d..cb84ec27`，3 個 commit：3B-1 報告、3B-1.1 報告、影子接線）到 origin/main。**

> ⚠️ 注意：本地 main 尚含未驗收的 3B 系列（`fc0eaa59`~`ff693211` 及複核/修復 commit）——**若批准 push，這些 commit 將一併上線**（含 data/prices 18 檔 34.8MB 與 3B-2A 工具）。三個選項：
> 1. **整線 push**（3B 系列視為已由複核/修復報告驗收，影子測試啟動）
> 2. 僅 push 影子接線（cherry-pick `cb84ec27` 到 origin/main 獨立 commit——3B 系列留本地，影子測試先行；正式寫入前 3B 資料再另行驗收上線）
> 3. 維持不 push，改以**本地 cron 每日複刻**（Hermes cronjob 每日 17:40 跑 `--dry-run` 記錄——可觀察工具行為，但無法驗證 Actions 管線整合）

**建議選項 2**（影子測試隔離、3B 資料上線另行走驗收），待指示執行。

## 5. 五個交易日觀察計畫（push 授權後自動開始）

- 觸發班次：台股晚班（週一~五 09:30 UTC＝台北 17:30）產生 TW 影子紀錄；美股早班（22:30 UTC）產生 US 影子紀錄；**休市日不計入**（TW 依台北交易日、US 依美東交易日分別計數）。
- 彙整方式：`gh run list` → 逐 run `gh run view --json jobs` 取影子 step 結論＋Step Summary JSON → 逐日 13 欄位（執行日期/市場/預期/實際/coverage/added/updated/same/skipped/corrections/status/exit/耗時）。
- corrections 追溯：`data/tmp/prices_audit/corrections_{market}.jsonl`——dry-run 不寫入該檔（零修正為影子期預期）；**任何非 0 的 corrections 逐筆核對**（JSONL 欄位 + kline/history 對照）。
- 驗收條件（任務書第四節）：無未解釋 skipped、coverage ≥ 門檻、無跨年度 Manifest 異常、無錯誤 SHA/records/Unregistered、dry-run 前後 checksum 一致（每 run 由 qa_gate 的 D2 檢查自動把關）。
- 5 個實際交易日（TW/US 各計）後彙整 `docs/PHASE_3B_2B_1_SHADOW_TEST_REPORT.md` 增補逐日表格，達標則提請 3B-2B-2（正式寫入）授權。

## 6. 異常紀錄（本階段）

無。T+0 兩市場 complete、coverage 1.0、checksum 零漂移、QA Gate ALLOW、回歸 228 全綠。

## 7. 結論

- 影子測試**接線已完成並本地驗證**（YAML/回歸/QA Gate/T+0 全綠）。
- **5 個交易日實際觀察待 push 授權**（三選項見 §4，建議選項 2）——授權後即自動開始，無需進一步人工操作，彙整報告將增補至本檔。
- 本階段嚴守：未移除 `--dry-run`、未寫入正式資料、未更新 Manifest、未進 3B-2B-2、未 push。

**完成後停止——等待 push 授權與人工驗收。**



---

## docs/JSON_DATABASE_ARCHITECTURE.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK JSON-ONLY ARCHITECTURE (Phase 2, 2026-11-29)

## 1. 方案目標
正式資料分類採用 A 方案（市場＋年度），每個市場每個年度原則上使用一個 JSON 檔案。  
核心分類（10 類）：
1. master：股票及 ETF 基本資料
2. prices：每日 OHLCV
3. fundamentals：季度及年度財務資料
4. valuations：每日 PE、PB、殖利率及估值資料
5. etf：ETF 持股、費率、配息及歷史持股
6. indicators：技術指標
7. events：市場及公司事件
8. metadata：資料來源、更新狀態及品質資訊
9. raw：官方原始資料存證
10. digest：每日摘要

## 2. JSON Schema (Draft 2020-12)
6 份檔案（data/schema/）：
- manifest.schema.json：Manifest 結構定義（records、size_bytes、sha256、status）
- price.schema.json：行情欄位固定順序（date,open,high,low,close,volume[,adj_close]）
- master.schema.json：股票/ETF 基本資料主檔（sym, name, market, listing_date...）
- fundamental.schema.json：財務資料（period_type, fundamentals, unit, source）
- valuation.schema.json：每日估值（pe_ratio, pb_ratio, dividend_yield）
- etf.schema.json：ETF 持股/費率/配息（n, items, fees, distributions）

## 3. Manifest (data/manifest.json)
- 結構：manifest_version、schema_version、updated_at、markets（data/.../.json）
- 規則：
  1. 由程式自動產生（不手動填寫筆數）
  2. 不索引不存在的檔案
  3. 支援未來年度
  4. 不預先建立不存在的歷史資料
  5. 未通過 QA 的正式資料不得登錄

## 4. 容量測試原型 (tmp/capacity_test_results.json)
- 1,300 檔台股 + 650 檔美股 × 2 年行情
- 測量 10 項指標（初次產生耗時、每日新增耗時、JSON 大小、Git diff、Git blob、Git pack、JSON 解析、單檔記憶體、單股查詢、跨年度查詢）
- 結果：init_time 0.05s，daily_append 0.025s，單檔記憶體 0.75MB，查詢 3.39s (1000 次)

## 5. 完成條件
- Schema 全部可驗證
- Manifest 自動產生並驗證
- 容量測試有實際數據
- Git 更新成本有實際數據
- 原始正式資料未被修改
- 現有前端未受影響
- Critical = 0

## 6. 未來步驟 (Phase 3)
- 正式資料遷移（雙軌並存）
- Manifest 填充正式資料
- 完整驗收 (Phase 8)

## 7. Phase 2.1 補強結果（2026-11-29，全部實測）

### 7.1 Validator（skills/data/schema_validator.py）
- 未支援關鍵字（oneOf/anyOf/allOf/if-then-else/uniqueItems/multipleOf 等 17 個）→ **fail-loud** 拋 `SchemaUnsupportedKeywordError`，不再靜默回成功
- 新增 maxLength 支援；uniqueItems 列為明確拒絕（無法在零依賴子集正確實作，拒絕優於靜默錯誤）；現行 6 份 Schema 所用關鍵字全數可執行

### 7.2 Manifest
- `build-manifest --root/--output`：支援任意測試目錄，自動 records/size/SHA-256/year，**原子寫入**
- `check-manifest --root`：路徑/SHA/size/QA 狀態/未登錄檔案五項驗證
- 負向實測：SHA 竄改、未登錄、路徑消失、status=failed → **全部偵測**；還原後通過

### 7.3 容量實測（A 方案，模擬 1,300+650 檔 × 10 年）
- 年度 JSON：台 72.5 KB／美 37.6 KB（每檔 1 交易日模擬）；解析 2.6ms；記憶體 0.65MB
- Git（獨立 repo，31 commits + gc）：pack 46 KiB；每 commit ~1.5 KiB；10 年推估 ~5.3 MB（外推值）
- 查詢（5 次平均）：單股 10 年 0.003ms；全市場指定日期 10 年 1.76ms；冷讀取 2.67ms
- 詳見 docs/JSON_DATABASE_CAPACITY_TEST.md §0；測試資料為**模擬資料**，已與真實歷史資料明確區分

### 7.4 對正式環境零影響聲明
- 正式資料（data/ 根下既有檔案）零變更；前端讀取零變更；GitHub Actions 零變更
- 測試資料置於 data/tmp/ 與 /tmp/p21_git_test（獨立 git repo），驗收後清除，不入 commit


---

## docs/JSON_DATABASE_AUDIT.md（原檔已移除，2026-12-06 歸檔）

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



---

## docs/JSON_DATABASE_CAPACITY_TEST.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK JSON-ONLY CAPACITY TEST (Phase 2.1, 2026-11-29)

## 0. Phase 2.1 摘要（本節為最新實測，取代 §3 舊原型結論）

A 方案（市場＋年度，每市場每年度一份 JSON）已完成三組實測，全部來自實際執行結果：

| 項目 | 實測值 | 說明 |
|------|--------|------|
| 台股年度 JSON 大小 | 74,277 bytes（72.5 KB） | 1,300 檔 × 1 交易日（模擬） |
| 美股年度 JSON 大小 | 38,527 bytes（37.6 KB） | 650 檔 × 1 交易日（模擬） |
| 單年 JSON 解析耗時 | 台 2.6 ms / 美 1.2 ms | stdlib json |
| 載入單年 JSON 記憶體 | 0.65 MB（peak, tracemalloc） | 台股 1,300 records |
| 股票代碼型別 | 字串（`"2330"`） | 前導零保留 |
| Git blob（未壓縮） | 台 74,277 B / 美 38,527 B | `git cat-file -s` |
| 30 天模擬 commit | 平均 0.012s、最大 0.022s | 31 commits |
| 30 天後 pack（gc 後） | **46 KiB**（236 objects） | delta 壓縮後 |
| 每日 diff 文字量 | ~240 KB | JSON 單行格式，1 行=1 檔 |

### 查詢效能（5 次重複，平均/中位數，暖快取）

| 查詢 | 平均 | 中位數 |
|------|------|--------|
| 單股單年 | 0.001 ms | 0.001 ms |
| 單股跨 10 年 | 0.003 ms | 0.002 ms |
| 20 檔跨 10 年 | 0.026 ms | 0.023 ms |
| 50 檔跨 10 年 | 0.054 ms | 0.052 ms |
| 全市場指定日期（10 年全掃 19,500 股-日） | 1.755 ms | 1.734 ms |
| 冷讀取（磁碟）單年 | 2.670 ms | 2.431 ms |

### 長期容量推估（⚠️ 推估，非實測）

- 依 gc 後 pack 實測（31 commits）每 commit ~1.48 KiB 線性外推：**1 年 ≈ 0.5 MB、10 年 ≈ 5.3 MB** pack 增量（本模擬每日僅新增 10 列；Git delta 壓縮下實際長期應更低）。
- 正式資料量推估（非實測）：1,300 台股 + 650 美股 × 250 交易日/年，行情列 ~60 B/row → 約 30 MB/年（未壓縮）；10 年工作目錄 ≈ 300 MB、20 年 ≈ 600 MB，遠低於 GitHub 100 GB 上限。

### 與 Phase 2 原型（§3）的差異

Phase 2 原型僅 25 檔股票 × 3 年；Phase 2.1 改為**台股 1,300 + 美股 650 × 10 年（2025-2034）模擬資料**，並區分「模擬資料」與「真實歷史資料」——本節全部為**模擬資料實測**，非真實歷史行情。

---

## 0.1 Phase 3A 補充：完整年度行情容量（⚠️ 模擬資料，250 交易日/檔）

Phase 2.1 模擬每檔僅 1 交易日，本節以**相同年度 JSON 結構、每檔 250 交易日**重測（數值合成，非真實行情）：

| 項目 | TW 1,300 檔 × 250 日（325,000 列） | US 650 檔 × 250 日（162,500 列） |
|------|------|------|
| 年度 JSON | 16.31 MB | 8.16 MB |
| 解析（均/中位） | 700.3 / 685.9 ms | 404.4 / 320.1 ms |
| 記憶體 peak | 109.3 MB | 54.7 MB |
| Git blob（實測） | 17,099,676 B | 8,551,251 B |

30 天每日全市場 append（獨立 repo＋gc）：commit 均 0.365s、pack 全史 **699 KiB**、每日 diff 文字 ~3.1 MB（JSON 單行，儲存成本以 pack 為準）。

**10/20 年推估（外推非實測）**：workdir ~245 MB（10y）/ ~489 MB（20y）；pack ~55 MB（10y）/ ~110 MB（20y）——遠低於 GitHub 100 GB，瀏覽器端單年 16 MB 需分市場/分年載入（前端建議不變）。

---

## 1. 測試目的（Phase 2 原型，保留供對照）
評估 A 方案（市場＋年度）在模擬情境下的效能與容量指標，確認系統可長期使用 10～20 年。

## 2. 測試方法（Phase 2.1）
- 測試資料：`data/tmp/p21_test/`（**模擬資料**，tw 10 年 × 1,300 檔、us 10 年 × 650 檔，每市場每年度合併一份 JSON；股票代碼字串；null 與 0 分別保留）
- Git 測試：**獨立 repo `/tmp/p21_git_test`**（`git init` + 31 commits + `git gc`），未污染正式歷史
- 查詢效能：每項 5 次重複，記錄平均與中位數（結果見 §0）
- 指標腳本：`tmp/p21_full_tests.py`、結果 `tmp/p21_results.json`（tmp/ 不提交）
- Manifest 負向測試：`tmp/p21_negative_tests.py`——SHA 竄改／未登錄檔案／路徑消失／QA 狀態異常**全部正確偵測**，還原後通過，無 `.tmp` 殘留（原子寫入）

## 3. Phase 2 原型結果（舊，25 檔 × 3 年，保留對照）
- 初次產生耗時 0.050s；每日新增 0.025s
- JSON 解析 0.013s（6 檔）；單檔記憶體 0.75MB
- 交付物：tmp/capacity_test_results.json、tmp/capacity_test.py

## 4. GitHub Pages 容量分開評估（不得以 du -sh . 推論）

| 範疇 | 實測 | 限制 | 評估 |
|------|------|------|------|
| Repository 工作目錄（data/） | 134 MB | repo 100 GB（建議 <5GB） | ✅ |
| Git 歷史（.git） | 142 MB | 無硬限（pack 後更小） | ✅ |
| Pages 發布目錄（分支根目錄，不含 .git/tmp/skills/tests） | ~工作目錄減 .git ≈ 190 MB | site 100 GB | ✅ |
| Pages 頻寬 | — | 10 GB/月（免費） | ⚠️ 見下 |
| 單一年度 JSON（正式） | 估 3–10 MB/年（gzip 後 1–3 MB） | 無硬限 | ✅ |
| 瀏覽器載入 | 年度 JSON 全量載入 10–30 MB 解析後 | 建議分市場/分年載入 | ⚠️ Phase 3 前端需分頁/快取 |

- 頻寬評估：若每位訪客下載 gzip 後全年行情 ~2 MB，10 GB/月 ≈ 5,000 次全量下載/月；超出需自架 CDN 或快取。
- 以上「正式年度 JSON 大小」「頻寬次數」為**工程估計**，非實測；Phase 3 遷移後以實際檔案複測。

## 5. 限制與正式架構建議
1. 本輪效能數字基於「每檔 1 交易日」模擬；正式資料（每檔數百交易日）的單年檔會放大 ~250 倍，跨年查詢仍為 dict O(1)，全掃查詢線性放大。
2. JSON 單行格式使 git 文字 diff 偏大（~240KB/日），但 pack 後 delta 壓縮僅 ~1.5 KiB/commit——**儲存成本以 pack 為準，不以 diff 文字量為準**。
3. 建議 Phase 3 遷移後每月執行一次 `git gc`（或在 Actions 內 `git repack`），維持 pack 增量優勢。
4. 前端讀取建議：按市場＋年度懶載入 + HTTP 快取（ETag/Last-Modified），避免一次載入全歷史。



---

## docs/JSON_DATABASE_MIGRATION.md（原檔已移除，2026-12-06 歸檔）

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



---

## docs/JSON_DATABASE_SCHEMA.md（原檔已移除，2026-12-06 歸檔）

# MKLAB-STOCK JSON-ONLY SCHEMA (Phase 2, 2026-11-29)

## 1. manifest.schema.json
- **用途**：驗證 Manifest 結構（manifest_version、schema_version、updated_at、markets、fileEntry 結構）
- **關鍵欄位**：path (data/.json)、records (筆數)、size_bytes、sha256、status (valid/partial/provisional)、year、coverage (start/end/note)

## 2. price.schema.json
- **用途**：驗證年度行情 JSON（市場+年度）
- **關鍵欄位**：schema_version (const 1.0.0)、market (TW/US)、year (int)、updated_at (ISO8601)、currency (TWD/USD)、price_basis (raw/adjusted)、columns (固定順序)、stocks (array of arrays)
- **重點**：columns 必須是固定順序，新增欄位只能 append

## 3. master.schema.json
- **用途**：驗證股票/ETF 基本資料主檔
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、stocks (array of objects)
- **每個 stock**：sym (pattern [0-9A-Z][0-9A-Z.]{0,9})、name (string)、market (enum: TWSE/TPEx/NASDAQ/NYSE/AMEX)、security_type (enum)、listing_date (date)、industry/sector (string/null)、currency (TWD/USD)

## 4. fundamental.schema.json
- **用途**：驗證季度/年度財務資料（EPS/ROE/股本等）
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、period_type (quarterly/annual)、fundamentals (object with period, source, eps/roe/roe/roa/capital_stock/revenue/unit/source/cumulative/as_reported)
- **重點**：unit 必須與來源一致，null 表示缺失（不得以 0 偽裝）

## 5. valuation.schema.json
- **用途**：驗證每日估值（PE/PB/殖利率）——非財報，市場日快照
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、year (int)、valuations (object with date, pe_ratio, pb_ratio, dividend_yield array)

## 5. etf.schema.json
- **用途**：驗證 ETF 持股/費率/配息
- **關鍵欄位**：schema_version (const 1.0.0)、updated_at (ISO8601)、etfs (object with sym, market, asof, n, items, bond_etf_note, fees, distributions)
- **重點**：items 固定順序 [code, name, weight_pct, shares]，fees 為百分比數值，fee_verified 為 true/false/pending

## 4. 容量測試原型
- 執行環境：Python 3 標準庫
- 測試資料集：20 檔台股 + 5 檔美股 × 2 年
- 10 項量測指標：初次產生耗時、每日新增耗時、JSON 大小、Git diff、Git blob、Git pack、JSON 解析、單檔記憶體、單股查詢、跨年度查詢
- 結果已保存至 tmp/capacity_test_results.json
- **Phase 2.1 更新**：見 docs/JSON_DATABASE_CAPACITY_TEST.md §0（1,300+650 檔 × 10 年模擬實測）

## 5. Phase 2.1：Validator 關鍵字支援矩陣（實測）

`skills/data/schema_validator.py`（零依賴子集實作）：

- **已支援**：type / required / properties / additionalProperties / enum / const / pattern / minimum / maximum / minItems / maxItems / minLength / maxLength / items（tuple 式與單一 schema 式）/ $ref（#/$defs/）
- **明確拒絕（fail-loud，拋 SchemaUnsupportedKeywordError）**：oneOf / anyOf / allOf / not / if / then / else / dependencies / dependentRequired / dependentSchemas / prefixItems / contains / propertyNames / unevaluatedItems / unevaluatedProperties / multipleOf / uniqueItems
- **靜默略過（不視為錯誤）**：$ 開頭（$schema、$id、$defs 定義節點）與 x- 開頭 vendor extensions
- **實測**：maxLength 超長 → 正確報錯；uniqueItems / oneOf schema → 正確拋錯（不靜默）；合法資料 → 通過
- **結論**：現行 6 份正式 Schema 僅使用已支援關鍵字，全部規則可正確執行；若未來 schema 誤用未支援關鍵字，會在驗證時**立即報錯而非假成功**。

## 6. Phase 2.1：Manifest 產生／驗證實測

- `build-manifest --root <dir> --output <path>`：掃描年度 JSON，自動計算 records／size_bytes／SHA-256／year，原子寫入（.tmp → os.replace）
- `check-manifest --root <dir>`：驗證路徑存在、SHA-256 一致、size 一致、QA 狀態、未登錄檔案
- 實測：20 檔年度 JSON 全數索引；SHA 竄改／未登錄／路徑消失／status=failed 四種異常**全部偵測**；還原後通過；無 .tmp 殘留
- 已知限制：正式結構（data/prices/tw/2025.json）path pattern 為 `^data/.+\.json$`；測試目錄若置於 data/ 之外會觸發 pattern 錯誤（預期行為）

## 7. Phase 3B-0：Manifest 白名單與語意定案（2026-11-29）

- **目錄白名單**：正式 `root=data` 僅索引 DB_PREFIXES（master/prices/fundamentals/valuations/etf/indicators/events/metadata）；舊 `history/`、`kline/`、`us/` 與 data 頂層檔案一律不入索引。未登錄偵測只在白名單範圍掃描。
- **records 語意定案**：records＝JSON 資料**列總數**（非 sym 數）；symbols＝不重複代碼數；date_from/date_to＝資料日期範圍（可空，不填造）。fileEntry required 加入 records、symbols。
- **checker 重算比對**：records/symbols/date_from/date_to 自磁碟重算逐項比對，缺漏（舊語意 Manifest）即報錯，不得判定為有效。
- **日期正規化**：新模組 `skills/data/date_utils.py`——支援 YYYYMMDD/YYYY-MM-DD、非法與衝突 fail-loud（InvalidDateError）、缺 trade_date 僅可檔名 fallback 且必須記 provenance（source_field/mode/raw_value/normalized/note）。
- CLI：`check-manifest --manifest <path> --root <dir>`。

## 8. Phase 3B-0 補強：五資料集統計規則（records fail-closed）與 provenance 持久化（2026-11-29）

### 8.1 records 統計規則表（STATS_RULES，schema_validator.py）

| 資料集 | 資料形態（對應 schema） | records | symbols | date_from/to |
|--------|------------------------|---------|---------|--------------|
| prices | stocks: dict sym → rows | 行情列總數（Σrows） | 不重複代碼數 | rows[0][0]/rows[-1][0] min/max |
| master | stocks: array of objects | 主檔列數（len） | 不重複 sym 數（缺漏/重複即 raise） | null |
| fundamentals | fundamentals: dict sym → 期別物件列 | 期別列總數（Σrows） | 代碼數 | null（period 非交易日） |
| valuations | valuations: dict sym → [date,pe,pb,dy] | 估值列總數 | 代碼數 | rows[0][0] min/max |
| etf | etfs: dict sym → record（items 持股列） | 持股列總數（Σitems） | ETF 數 | min/max(asof) |
| indicators/events/metadata | 尚未定義規則 | **production 出現檔案即 raise** | — | — |

- production root（data）：嚴格按路徑前綴分派規則；形態不符、資料集未登錄、規則未定義 → **raise（不以 null 掩蓋）**。
- check_manifest fail-closed：`records=null` 且 `status=valid` → 拒絕；資料集無明確統計規則 → 拒絕。
- QA Gate 新增檢查「Manifest 資料集統計規則（records fail-closed）」（契約 expected_checks_total 69→70，兩端同源於 ci_qa_verdict.py `_CONTRACT`）。
- 測試 root（fixture）維持形態推斷（無法判定 → null 不填造），不受 production 嚴格分派影響。

### 8.2 日期 provenance 持久化（date_utils.ProvenanceLog）

- 正式價格 JSON **保持精簡**（provenance 不寫入資料檔）；推導紀錄落**獨立稽核檔**（JSONL、append-only、單行損壞 fail-loud）。
- 每條紀錄保存：`recorded_at`、`source_file`（來源檔案）、`source_field`（trade_date/filename/rows[i][0]）、`mode`（normalized_source_field/filename_fallback）、`raw_value`（原始值，null 也保存）、`normalized`（YYYY-MM-DD）、`note`/`reason`（推導方式及原因）。
- 3A 試遷移已補建：`data/tmp/p3a/provenance.jsonl`（TW 322 檔全覆蓋＋US 5 檔）＋ `provenance_summary.json`；fallback 僅 1 檔（20261123.json → 2026-11-23，raw_value=null），`query(source_file=...)` 可直接追溯。


---

## docs/CHANGES-phase2.md（原檔已移除，2026-12-06 歸檔）

# 第二階段修改說明｜stocks.json 安全精簡（2026-11-22）

依第一階段盤點報告，執行你同意的項目：1）刪除孤兒與無引用欄位；2）依建議處理 ETF 價格與 close 的不一致；3）移出孤兒匯出檔。費用來源（第八節第 1 項）因需要外部核對，本次**未修改**。

## 一、檔案大小

| 項目 | 修改前 | 修改後 |
|---|---|---|
| data/stocks.json | 3,177,480 bytes（縮排格式） | 1394063 bytes（緊湊格式） |
| 欄位數 | 111 | 76 |
| 列數 | 1,449 | 1,449（未增減） |

大小變化的來源拆開計算：
- 刪除欄位：約 827 KB（約佔原檔 26%）
- 縮排改為緊湊格式：約 954 KB（約佔原檔 30%）。這是排版變化，JSON 內容不變，前端讀取結果相同。

## 二、刪除內容

| 類別 | 欄位 | 依據 |
|---|---|---|
| 孤兒欄位（19 個） | `official_*` 全部 | 與 official-fundamentals.json 逐筆 100% 相同；全 repo 無寫入端、無讀取端 |
| 無引用欄位（14 個） | annualized_return_3y/5y、dividend_frequency、fee_checked_at、holdings_coverage_pct、holdings_total_count、holdings_type、holdings_verified、last_distribution_date、max_drawdown、return_10y、return_3y、sharpe_ratio、volatility_1y | 前端、後端、欄位選單、測試皆無引用 |
| 全 null 欄位 | custody_fee | 1,449 列全部為 null；費用顯示來自 etf-meta.json |
| 過期重複欄位 | ETF 列的 close（359 列） | 分割前的舊值，例：0050 為 180.0，實際最新價為 90.2（1 拆 4 已完成）。price 與 K 線、每日快照一致，故保留 price。 |

## 三、移出的檔案

- `data/etf_export_20261122.csv`（333 KB）：全 repo 無任何程式引用的孤兒匯出檔。原檔已備份於 `removed-data-etf_export_20261122.csv`。

## 四、驗證

- 所有保留欄位的值與修改前逐列比對，**完全相同**；列數與代號順序不變；meta 不變。
- JavaScript 測試 6 組全部通過；Python 測試 9 組通過，其中 `test_known_errors.py` 有 1 項失敗（見第五節）。
- QA 閘門修改前後皆為 ALLOW DEPLOY，Critical ERROR 0。
- 本機瀏覽器測試：螢幕篩選、研究、觀察清單、首頁、美股頁皆無 JavaScript 錯誤，表格列數與修改前相同。

## 五、尚未完成或需要你決定的事項

1. **單檔預算測試仍失敗**（`test_known_errors.py`：「單檔預算 1,300 KB」，目前 1394063 bytes ≈ 1,361 KB）。此測試在**修改前的線上版本就已失敗**（修改前為 3,103 KB）。剩下的超標主要來自 ETF 持股 `holdings`（約 186 KB，與 etf-holdings.json 重複，前 10 大）。移除該欄位即可通過測試，但這屬於第二階段第 5 項，需要你同意後再做。
2. **縮排格式回退**：所有寫入 stocks.json 的腳本目前都輸出緊湊格式，但線上檔案是縮排格式（3.18 MB），來源無法從程式碼確定。這可能是 11-10 的瘦身結果在某次提交中被還原。建議確認提交紀錄，並讓寫入端統一緊湊格式。
3. **費用來源（未處理）**：
   - 螢幕篩選頁顯示的管理費與總費用來自 etf-meta.json，該檔以基金規模（AUM）階梯**推算**（`parse_etf_meta.py` 的 `compute_etf_fees`），不是發行商公告。
   - stocks.json 的 `management_fee`／`total_fee` 與 etf-fees.csv 的 moneydj 欄位完全相同（323／323），是 moneydj 來源的原始值，因此不能刪除。
   - 需決定費用的權威來源，並以發行商公告逐檔核對；在此之前，頁面應標示為「估算」。
4. **ETF close 的顯示問題**：螢幕篩選頁的 ETF 列是以 etf-meta.json 為底，其 `close` 同樣是過期值。本次只刪除 stocks.json 的 close，不影響 etf-meta.json；若畫面上有「收盤」欄，仍會顯示過期價格。建議改用 price，或每日更新 etf-meta 的 close。

## 六、檔案

- `data/stocks.json`：修改後的完整檔案（SHA-256：50e9fe4ced76a892a1bf85564e38e559d64eafeb75a053f2407e7e9e517b4762）
- `scripts/prune_stocks_phase2_2026_11_22.py`：本次執行的腳本（可重複執行，但只能用於修改前的檔案）
- `removed-data-etf_export_20261122.csv`：被移出的孤兒匯出檔（備份）

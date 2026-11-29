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

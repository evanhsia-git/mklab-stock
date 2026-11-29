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


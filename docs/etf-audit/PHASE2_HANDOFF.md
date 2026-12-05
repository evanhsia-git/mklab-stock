# ETF 資料庫第二階段修復 HANDOFF（2026-12-05）

分支：`agent-hermes-etf-phase2-20261205`（worktree /tmp/etf-p2，基準 origin/main=`9c5b544a`）
前置報告：`ETF_PHASE1_AUDIT_REPORT_20261205.md`（唯讀稽核）

## A-1. 合併前驗收修復（2026-12-05 第二輪）

**BLOCK 修復**：驗收發現 `fetch_etf_meta.py` 仍殘留 2026-12-02「U 尾排除」舊規則且重建模式不保留僅存在於舊檔的標的——合併後每日 tw-etf 班（17:30 台北）會洗掉六檔 U6 Meta。修復：
- 移除過時排除，改用與 `fetch_data.py` **同源 allowlist**（`scope_rules.FUTURES_ETF_SYMBOLS`＋`is_excluded_u`，單一清單）
- 純函式 `build_etfs()`：端點有回傳 → 官方新資料為準；端點未回傳 → 上次紀錄**完整保留**（費率/來源/驗證狀態全欄位）＋`meta_scope="previous_preserved"` 標記
- 新增 5 組回歸測試 `tests/test_etf_meta_preservation.py`（端點缺失全保留／端點優先／一般 ETF 不受影響／無重複／連續重建冪等）
- 驗證：pytest **282 passed**（無退化）｜qa_gate **ALLOW DEPLOY**｜known_errors **231/231**｜覆蓋風險解除

## A. Git 狀態

- main 起始 commit：`9c5b544a`
- worktree：/tmp/etf-p2（隔離；主工作目錄其他 Agent 未提交檔案未觸碰）
- branch：`agent-hermes-etf-phase2-20261205`
- **GitHub HEAD＝`67bdb5ed`**（＝本分支單一修復 commit；先前口頭回報「7b931bf5」為 amend 前誤值，已勘正）
- **同步 main（2026-12-05）**：origin/main 前進 3 筆（`74c88e7b`＋`a418dab1` 統一稽核 weekly、`2bfb8bdb` us-stock 推送白名單 CI 修正）→ 以 `git merge origin/main` 同步（**非 rebase、無 force push**）：
  - coverage.json／gaps.json 衝突（雙方皆為機器產生的稽核輸出）→ 以**分支側（修復後）**為基礎，並在合併工作樹**重跑 database_audit.py** 重算——重算結果涵蓋 main 稽核的快照統計（如 2026-11-20 快照日明細），無遺漏
  - 最終 merge commit：**`af3c4d4b`**（GitHub HEAD 亦為此）
- PR：**PAT 無 createPullRequest 權限（403）**——請由 main 帳號開 Draft PR（#40 已由使用者建立並轉 Draft）：
  https://github.com/evanhsia-git/mklab-stock/pull/40
- Actions：分支 push 不觸發 qa-gate（僅 push main 觸發，屬既定設計）；未重跑 daily-update、未 dispatch、未重跑六檔 U 尾回補

## B. 資料完整度（母體＝stocks.json is_etf 370 檔）

| 資料集 | 前 | 後 | 備註 |
|---|---|---|---|
| etf-meta | 364（98.38%） | **370（100%）** | +U6 六檔（上市日 TWSE e添富＋MOPS 彙總表交叉核實；費率依公開說明書 115年9月版） |
| etf-holdings | 365 鍵（006204 空值＋JPM 舊值） | 365 鍵（**全部有效**，5 檔真缺保留 open gap） | 006204 0→277 筆；JPMorgan 55/63 筆入庫；00693U/00763U 標記 CMoney 品質 |
| etf-nav | 369（99.73%） | 369（99.73%） | 0053 停牌（12-08 換發）——gap 改定性 **SUSPENDED_NOT_APPLICABLE**，資料保持 null |
| etf-fees | 359（97.03%） | **370（100%）** | +11 檔 official_verified；fee_verified=true 共 21 檔（15＋U6 6），provenance（source/url/at）全數補齊 |
| kline / prices / history / manifest | 100% | **未動** | 禁區零觸碰（git diff 驗證＝0） |
| 官方網址 | 107/118 verified | **118/118 verified** | 11 檔 partial 全數以發行商官方頁面核實轉 verified |

## C. 持股修復（逐檔）

| 代碼 | 前 | 後 | 來源 | 官方 | QA |
|---|---|---|---|---|---|
| 006204 | n=0／空清單@10-31 | **277 筆@2026-12-04** | SINOPAC（永豐官方） | ✅ | dry-run 驗證後寫入；10-31 空清單為暫態 |
| 00989A | 10 筆@2025-10-22（舊前十大） | **63 筆@2026-12-03** | JPMORGAN 官方 PCF | ✅ | 正式 parser（PR #36 修復碼）寫入 |
| 00401A | 10 筆@2026-04-10（舊前十大） | **55 筆@2026-12-04** | JPMORGAN 官方 PCF | ✅ | 同上 |
| 00693U/00763U | CMoney n=1 asof 空白 | 保留＋source_note 品質標記 | CMoney（第三方） | ❌ | 官方路線（街口 jkoam.com）待導入，已記錄 |

## D. 費率修復（逐檔；CSV status=official_verified、MoneyDJ 欄留空）

| 代碼 | 管理費 | 保管費 | 合計 | 官方證據 | fee_verified |
|---|---|---|---|---|---|
| 00419A | 0.80 | 0.04 | 0.84 | 施羅德官方商品頁＋簡式公開說明書（子代理 12-05 獨立複核一致） | true＋provenance 補齊 |
| 00420A | 0.99 | 0.15 | 1.14 | 野村官方商品頁（wayback 11-17 存檔核實） | 同上 |
| 009833 | 0.60 | 0.15 | 0.75 | 野村簡式公開說明書（wayback 10-20 存檔核實） | 同上 |
| 009834 | 0.78/0.68 級距 | 0.12/0.10 級距 | 0.90（現行規模≤100億） | 貝萊德官方頁＋簡式公開說明書（live） | 同上 |
| 009835 | 同 009834 | 同 | 0.90 | 貝萊德官方頁＋說明書（live） | 同上 |
| 00635U/00642U/00738U | 1.00 | 0.15 | 1.15 | 公開說明書 115年9月版（MOPS t57sb01_q7） | true（etf_fee_rules 新登錄） |
| 00682U | 0.50 | 0.15 | 0.65 | 傘型公開說明書（元大美元 ER 子基金） | true |
| 00693U/00763U | 1.00 | 0.15 | 1.15 | 街口官網產品頁＋公開說明書 | true |

### D-1. 費率計算修復（2026-12-05 第二輪，Ivan 實查發現）

**問題**：`_calculate_rule_fee()` 的 `fixed` 方法落入 `calculate_effective_fee`（依賴 AUM），U 尾六檔 `net_assets_100m=null` → **meta/CSV 費率三欄實際全空**，但 fee_verified=true（矛盾狀態）。coverage 顯示 370/370 掩蓋了此問題——Ivan 逐檔實查發現。

**修復**（唯一規則來源 etf_fee_rules.py）：
- `fixed` 方法新增分支：單一「0 至無上限」級距時直接回傳 `rate_pct`，不依賴 AUM；`aum_threshold` 與邊際累進邏輯不變（測試鎖定）
- 六檔 meta `management_fee/custody_fee/total_fee` 與 CSV `current_*` 由 `compute_fee_fields()` 重產（非手填）

**修復前→後（六檔實際欄位）**：

| 代碼 | 前（meta/CSV） | 後（meta/CSV） |
|---|---|---|
| 00635U | null / 空白 | **1.00 / 0.15 / 1.15** |
| 00642U | null / 空白 | **1.00 / 0.15 / 1.15** |
| 00682U | null / 空白 | **0.50 / 0.15 / 0.65** |
| 00693U | null / 空白 | **1.00 / 0.15 / 1.15** |
| 00738U | null / 空白 | **1.00 / 0.15 / 1.15** |
| 00763U | null / 空白 | **1.00 / 0.15 / 1.15** |

**附帶發現（同類第五處）**：`00982T` fee_verified=true 但 total_fee=null（規則 custody_fee_method=unknown、custody tiers 空）——e添富新上市公告（已實抓核實）僅載管理費 0.8%，保管費未載且兆豐官網 403。依「無官方證據維持 false」原則：**00982T fee_verified 降級 false**（meta＋規則同步）、CSV 改 status=official_partial（current_mgmt=0.8 官方值、保管/合計清空原 AUM 猜測值 0.03/0.18）——待家用 IP 補保管費後方可整體 verified。新增測試 `fee_verified=true 必須有登錄規則＋來源 URL＋非 null total`（本修正由該測試自己抓出）。

**新增測試**（tests/test_etf_fee_rules.py，8 項）：fixed 於 AUM=null 正確回傳、fixed 不受 AUM 影響、aum_threshold/邊際累進原有 AUM 依賴不變、U6 meta↔CSV↔rule 三方一致回歸防護、fee_verified 不變量。

## E. 未完成事項（代碼／問題／原因／已嘗試／下一步）

1. **00420A、009833（持股）**：野村 API 502（暫態；02:13 Actions 班曾成功）——已試 3 次本地重試；下一步：例行班自然補上
2. **00419A（持股）**：施羅德官網 403（WAF 擋 datacenter IP）；管線以 MoneyDJ_TOP10 備援但無日期——不繞 WAF（資料誠信紅線）；下一步：家用 IP 採集官方持股頁
3. **009834/009835（持股）**：VPS 403；Actions 能抓但「CSV 72 檔 vs 頁面 61 檔」fail-closed 拒寫（**行為正確，不得降低標準**）——需官方文件確認 CSV 是否含現金/衍生品列；下一步：家用 IP 下載 CSV＋頁面逐列比對後修正解析口徑
4. **00996A（持股）**：兆豐 trade_pcf.aspx 403（VPS＋Actions 皆然）——下一步：家用 IP 採集或 CMoney 備援（標記第三方）
5. **JPMorgan 正式排程驗收**：parser 本地驗證通過並已以正式 parser 寫入本 PR（55/63 筆）；**正式排程班入庫**需先解除持股班 4 檔失敗（否則整班 fail-closed 不推送）——上列 2~4 項完成後自然解封
6. **00682U K 線 242 根**：上市日 2017-03-14 三源核實（e添富＋MOPS＋STOCK_DAY 首日 106/03/14）；建置窗口內 242 vs 同窗其他五檔 327 根——可能為低流動性無成交日或母庫缺失，已登錄 **PARTIAL_KLINE_CANDIDATE** gap（P3，待 MI_INDEX type=00 逐日核實）；**本階段禁止重寫行情，未回補**
7. **coverage audit_cutoff=2026-11-27**：kline/快照歷史比對窗口未前移（政策決策，維持現狀）；ETF 集合比對為即時母體，不受影響

## F. QA 結果（實際執行；合併 main 後全數重跑，結果相同）

| 檢查 | 結果 |
|---|---|
| `pytest tests/`（排除 7 個腳本型檔） | **271 passed, 14 subtests passed** |
| `qa_gate.py --gate` | **ALLOW DEPLOY**（Critical 0；warnings 9 為既有項） |
| `test_known_errors.py` | **231/231 PASS** |
| `database_audit.py`（full） | coverage 23 區塊／gaps 16 條重算完成 |
| 母體雙向比對 | meta 370/370、fees 370/370、holdings 365/370（5 檔 open gap）、nav 369/370（0053 suspended） |
| CSV 驗證 | etf-fees.csv 370 列、sym 全非空、utf-8-sig 欄序不變 |
| 禁區檢查 | `git diff` 含 prices/kline/history/manifest 者＝**0** |
| JSON 可解析性 | 5 個修改 JSON 全部通過 |

## G. 結論分類

- **已完成**：P0 全部（稽核文字/邏輯動態化、fee_verified 跨檔一致性、0053 gap 定性、coverage/gaps 重算）；P1 的 006204 修復、JPMorgan 本地入庫、U 尾品質標記；P2 U6 meta 六檔；P3 費率 11 檔；P4 網址 11 檔
- **部分完成**：P1 持股 5 檔缺漏（00420A/009833 暫態 502 待重試；00419A/009834/009835/00996A 需家用 IP 或口徑確認）
- **未完成**：JPMorgan 正式排程班入庫（阻於持股班 fail-closed，隨上項解封）
- **因官方來源限制無法完成**：施羅德/貝萊德/兆豐官網自 datacenter IP 之 403（家用 IP 採集為唯一正道）

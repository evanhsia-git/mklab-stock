# PR #40 BLOCK 修復報告：六檔 U 尾 ETF Meta 排程存續保護（2026-12-05）

分支：`agent-hermes-etf-phase2-20261205`｜Worktree：/tmp/etf-p2｜修復 commit：見「Git 狀態」

## 1. 原始問題及根因

- 合併前驗收（PR40_PRE_MERGE_ACCEPTANCE.md）唯一 BLOCK：`skills/data/fetch_etf_meta.py` L292 殘留 2026-12-02「U 尾排除」舊指示 `endswith("U")`，且每日 Meta 更新採**端點重建**模式（TWSE/TPEx 投資篩選器端點結構性不含 U 尾期貨 ETF）→ 合併後每日 17:30 台北班會把 PR #40 剛補齊的六檔 U6 Meta（官方費率/來源/驗證狀態）整批刪除
- 對照矛盾：`fetch_data.py` 已依 PR #32（12-04）改用 allowlist **恢復**六檔——兩程式口徑不一致

## 2. 修正前後程式差異

| 項目 | 修正前 | 修正後 |
|---|---|---|
| 端點清單過濾 | `if not sym.endswith("U")`（六檔+權證全砍） | `scope_rules.is_excluded_u()`（僅排除非 allowlist U 尾；六檔恢復） |
| 端點缺 U6 | 直接消失（重建不保留） | 從上次 etf-meta.json **完整原紀錄保留**＋`meta_scope="previous_preserved"` |
| 端點有回傳 U6 | （不可能發生） | 正常官方流程，官方新資料為準（不無條件用舊資料覆蓋） |
| 結構 | 邏輯內嵌 main() | 抽出純函式 `build_etfs(twse, tpex, prev_etfs, notes)`——可單元測試、零網路依賴 |
| 一般 U 尾（7xxxxU 權證） | 排除 | 仍排除（口徑與 fetch_data.py 一致） |

## 3. Allowlist 共用方式

**直接引用既有單一來源**：`scope_rules.FUTURES_ETF_SYMBOLS`（frozenset 六檔）＋`scope_rules.is_excluded_u()`——`fetch_data.py` L673/L1177 已使用同一來源，未新增第二份清單、未引入新依賴。未來增減標的只改 `scope_rules.py` 一處。

## 4. U6 六檔保留結果

00635U、00642U、00682U、00693U、00738U、00763U——保留欄位含：management_fee／custody_fee／total_fee／fee_verified／fee_verified_source／fee_verified_url／fee_verified_at／fee_type／official_url／official_url_type／issuer／category／listing_date 等全部既有欄位（測試 A 逐欄斷言）。

## 5. 五組回歸測試（tests/test_etf_meta_preservation.py，純函式隔離，不碰正式 JSON）

| 測試 | 情境 | 結果 |
|---|---|---|
| A | 端點完全無 U6 → 上次紀錄保留 | ✓ PASS（12 個欄位逐項比對一致＋meta_scope 標記） |
| B | 端點回傳 00635U（改名/改費率） | ✓ PASS（官方新值為準、無 previous_preserved 標記；其餘五檔保留） |
| C | 一般 ETF 新增/更新/缺漏 | ✓ PASS（0050 更新為準、0056/006208 新增、00700U 權證不復活、只保留 allowlist 六檔） |
| D | 完整性與重複 | ✓ PASS（六檔各恰好一次、必要欄位非 null） |
| E | 連續重建兩次 | ✓ PASS（費率/來源/meta_scope 冪等一致、無重複、無逐次遺失） |

## 6. ETF 一般更新相容性

- merge_existing_metadata（官方網址/配息/保管銀行保留）邏輯未動，行為不變
- 核心存在性/檔數驟降防護（_twse_ok）未動
- integrate_etf_extras.py 不寫 meta（僅 stocks.json holdings）→ 不會二次覆蓋
- 覆蓋風險檢查以單元測試模擬重建流程完成（未執行 daily-update、未觸發 Actions）

## 7. 完整測試結果（本次實跑）

| 命令 | 結果 |
|---|---|
| `pytest tests/test_etf_meta_preservation.py tests/test_etf_fee_rules.py -q` | **24 passed** |
| `pytest tests/ -q`（排除 7 個獨立套件） | **282 passed, 14 subtests**（原 277 無退化＋新增 5） |
| `qa_gate.py --gate` | **ALLOW DEPLOY**（Critical 0／warnings 9／manual 3——與修復前相同，無新增） |
| `test_known_errors.py` | **231/231 PASS**（無新增失敗） |
| coverage/gaps | 未觸碰（修復僅動程式與測試，無資料檔變更） |

## 8. Git 狀態

- 修改檔案：`skills/data/fetch_etf_meta.py`、`tests/test_etf_meta_preservation.py`（新增）、`docs/etf-audit/PHASE2_HANDOFF.md`、`docs/etf-audit/PR40_U6_META_PRESERVATION_FIX.md`（本報告）——**無非本任務修改混入**（未用 git add -A，逐檔 add）
- Commit SHA：見 git log 首筆（推送後同步更新 GitHub PR HEAD）
- 推送後 GitHub qa-gate 將自動驗證新 HEAD（pull_request 觸發）

## 9. 每日排程覆蓋風險：**已解除**

- 端點不回傳 U6 → 重建後六檔完整保留（測試 A/E）
- 六檔官方費率不會消失（費率欄位逐項斷言）
- integrate_etf_extras 不寫 meta → 無二次覆蓋
- 一般 ETF 更新邏輯不變（測試 B/C）

## 10. 最終結論

## ✅ PASS

修復完整：BLOCK 覆蓋風險解除、allowlist 單一來源、五組回歸測試＋全量 QA 全綠、無資料回退。**可交由使用者進行 PR #40 合併決策**（本報告完成後即停止——未轉 Ready、未合併、未執行 daily-update）。

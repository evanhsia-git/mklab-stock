# ETF B 方案｜費率 SSOT 吸收與遷移前最終驗收（2026-12-05）

分支：agent-hermes-etf-b-plan-20261205｜main 基準：6538134b｜本階段 commit：見 §A（未推送、未 PR、未遷移）

## A. Git 狀態
- 工作分支 agent-hermes-etf-b-plan-20261205（2+1 commits：7f372fc2 準備→b1237595 前置驗收→本階段）
- 修改檔案：**data/tw-etf-fees.json（新增，479KB，單檔檢出自 fees-ssot 分支——非合併）**、scripts/build_tw_etf_b.py（--fee-source 邏輯）、tests/test_tw_etf_b_schema.py（09b 反映 SSOT 路徑）、本報告
- 工作樹最終僅餘 tmp/（草稿輸出，untracked）；data/raw 副作用已還原

## B. 費率資料吸收
- 原始比對：SSOT funds=370 與母體代碼集合**完全一致**；組件鍵與 B fee_component **同構零映射**（method/rate_pct/tiers/verification_status/source_url/source_date/verified_at/notes）
- **41 verified 組件逐項驗證：全部資格相符**——https 官方來源＋verified_at=2026-12-05（fees-ssot 當日查證記錄，非造）＋完整 tiers；資格不符=0
- **21 檔 partial 回升**：非預設——逐組件憑證據（來源+日期+契約）回升；結果=verified 41／partial 0／fee_verified(整體) **20 檔**（20 檔雙組件 verified＋1 檔單邊，故 41≠40）
- 0050 階梯費率：marginal_cumulative **4 段完整**（0.15/0.1/…）＋verified_at＋官方來源 ✓
- **MoneyDJ 排除**：SSOT 中 unverified+MoneyDJ 註記組件→回 unknown+null（不進權威 JSON；保留於 etf-fees.csv 稽核）；實證統計 unknown 699＋verified 41（無 unverified/partial 殘留）

## C. ETF 資料完整性
- TWSE 252＋TPEx 118＝**370**｜無重複｜無非官方混入｜**六檔 U 尾全在 SSOT 且 verified**（00635U/00642U/00738U/00763U=1.0、00682U=0.5、00693U=1.0）
- dry-run：370/370 映射、Schema meta 0 錯/status 0 錯

## D. QA（全部實跑）
- pytest 全套 **302 passed**（含 SSOT 吸收後更新之 test_09b：0050 verified+日期+4 段；FEE_RULES fallback 路徑仍驗證 partial 語義；schema 拒絕 verified+null 日期不變）
- Schema：B meta/status 雙文件 **0 錯誤**｜QA Gate：**ALLOW DEPLOY**｜QA Contracts：**70 項完整**（ci_qa_verdict L49 實證）｜Known Errors：**231/231**（基準未修改）
- Validator 回歸：延續上階段實證（4 schema×正誤例新舊引擎零差異）；git diff --check ✓

## E. 風險與未完成事項
1. verified_at=2026-12-05 全部同日——為 fees-ssot 建檔當日批次查證日，真實但批次性質；後續各費率個別複查時應更新個別日期
2. SSOT 與 FEE_RULES 並存雙來源（SSOT 優先、FEE_RULES fallback）——正式遷移後應擇一維護（決策）
3. 讀取端切換、雙寫啟動、daily-update 整合——皆未執行（本階段明確禁止），列入正式遷移階段
4. 既有 schema 漂移（master 1460 錯等）與 valuation/fundamental 幽靈 schema——另案
5. 172 檔 holdings asof 髒空值——持股管線修復屬既有工作

## F. PR 建議
- **具備建立單一 PR 條件**：工作樹乾淨、diff 正確（4 檔）、全部測試通過
- 建議標題：`feat(etf-b): B 方案準備＋費率 SSOT 吸收——統一 Schema、建置程式、前置驗收與 SSOT 切換`
- 變更摘要：B 統一 Schema＋validator 最小擴充（8 關鍵字）＋build/dry-run 程式＋測試 20 項＋tw-etf-fees.json 吸收＋驗收報告 3 份
- Actions 驗收條件：push 後 main qa-gate success（qa-gate 只在 main 觸發，PR 無 checks 為預期）
- **待人工批准**：①推送＋建立單一 PR ②正式遷移階段（雙寫/讀取端切換）③SSOT 與 FEE_RULES 終局去留

## 完成條件對照：14/14 ☑（370 零差異／SSOT 吸收／verified 有日期來源／U6 保留／0050 階梯／MoneyDJ 零污染／Schema／pytest／QA Gate／Contracts／Known Errors／Validator 零退化／讀取端未切換／無未批准 main 修改）

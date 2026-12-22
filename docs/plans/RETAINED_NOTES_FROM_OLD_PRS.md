# 舊規劃 PR 的保留內容

整理日期：2026-12-22。比對基準：main `9cb0eaab5`。

PR #56、#82、#83、#208、#210 都沒有合併，由後來的工作取代。本文件只收錄其中**仍有用、而 main 尚未記載**的內容，不代表已實作或已核准。

使用者 2026-12-22 的決定優先於舊 PR：黃金、原油、銅、VIX、比特幣放在 `global-market-alternatives`；歷史資料轉入各領域月份檔；舊資料的轉換與退役依 [OLD_DATA_CONVERSION_CHECKLIST.md](OLD_DATA_CONVERSION_CHECKLIST.md)。

## 一、六大領域的更新頻率（#210）

| 頻率 | 資料 |
|---|---|
| 每交易日 | 股票與 ETF 行情、成交量、NAV、折溢價、指數、台股法人與融資融券 |
| 每日，依來源 | 匯率、利率、債券殖利率、商品、VIX、CNN Fear & Greed |
| 約每 14 天檢查 | 台灣 ETF 持股。這是檢查頻率，不代表基金每 14 天公告 |
| 依官方公告 | 美國及國際 ETF 持股 |
| 每月 | 台股月營收、國發會景氣燈號、PMI、CPI、PPI、失業率；各領域 info 核對 |
| 每季、年度 | 財報、EPS、ROE、GDP |
| 公告時 | 股利、除權息、配息、重大訊息、公司與基金異動 |
| 每年核對 | ETF 費率等低頻資料；官方異動時仍須立即更新 |

`global-market-sentiment` 預定放 CNN Fear & Greed，`global-market-economics` 預定放景氣燈號、PMI、CPI、PPI、GDP、失業率。兩者目前都沒有抓取程式。

## 二、月份檔規則（#210）

1. `*-info.json` 固定一份，不按月複製；其餘依日期累積的資料採 `領域-類型-YYYY-MM.json`。
2. 不另建泛用的 `latest.json`、`index.json` 或重複的快取檔。
3. 不同頻率的資料可放在同一類檔案，但每筆都要保留資料日期或期間、來源與發布時間。不可用舊值或空值冒充新發布的資料。
4. US10Y 是利率，不可標示為匯率。
5. TWSE、TPEx、MOPS 是資料來源，不是資料夾分類；欄位依性質放入 info、market、financial、holdings 或 corporate。
6. `stocks.json` 的 1,300 KB 警戒值不直接套用到月份檔。需要拆檔時，先提出實測容量。

## 三、P5 台灣 ETF 開工時的檢查項目（#82、#83）

基本的遷移步驟、唯一鍵、來源失敗保護與併發測試，已記在 [ETF_TW_US_UNIFICATION_PLAN.md](../etf-audit/ETF_TW_US_UNIFICATION_PLAN.md) 與 [PHASE2_CURRENT_STATE_AUDIT.md](../etf-audit/PHASE2_CURRENT_STATE_AUDIT.md)。以下是補充：

- [ ] 缺值要分成四種：來源沒有提供、尚未上市或尚無資料、來源抓取失敗、資料過期。不可用 0 或空陣列代替。
- [ ] 無法判定是不是 ETF 的歷史列要標記待查，不可直接丟棄或猜測分類。
- [ ] 部分持股資料不可覆蓋既有的完整持股。
- [ ] 讀取端分批切換，每批都保留舊路徑與回復方式。
- [ ] 出現以下任一情況就停止切換，回到最後驗證過的版本：母體變少、有效值被清空、NAV 或行情日期錯置、完整持股被部分資料覆蓋、QA 失敗。

舊 PR 的檔案結構（五個管理檔、`data/tw-etf-history-YYYY/`、`data/us/us-etf-meta.json`）已由 v2.2 六大領域架構取代，不再採用。

## 四、自動監控與修復的權限界線（#56）

日後若讓 AI 或排程自動處理故障，以此為設計起點。

| 等級 | 動作 | 原則 |
|---|---|---|
| L0 觀測 | 讀取 Actions、網站、資料檔、QA 結果 | 可自動 |
| L1 重試 | 對明確的暫時性網路或 runner 錯誤重試 | 可自動；限次數、有冷卻時間、同事件不重複 |
| L2 復原 | 重跑既有、可重複執行且有 QA 保護的更新工作 | 只限白名單；不可強制執行或繞過 QA |
| L3 程式修復 | 建立獨立分支與草稿 PR | 可自動建立，不可自行合併 |
| L4 正式發布 | 合併 main，變更 Secrets、權限或 workflow 權限 | 必須由使用者核准 |
| L5 高風險資料操作 | 大規模回補、覆寫有效值、刪檔、重建資料庫、force push | 禁止自動執行 |

L1、L2 執行前要確認沒有同一工作正在排隊或執行，執行後要重跑 QA，並核對資料日期與筆數。證據不足時標示 UNKNOWN，不可回報成功。開放自動復原前，先只觀察、不動作至少 3 個交易日。重試次數與等待時間見 [DAILY_UPDATE_P1_P2_HARDENING.md](DAILY_UPDATE_P1_P2_HARDENING.md)。

`mklab_watchdog.py` 的自癒功能依賴特定主機路徑，目前預設關閉，不可直接打開給雲端環境使用。

### 尚未補上的監控缺口

- [ ] `scripts/telegram_report.py` 的 `_expected_tw_trade_date()` 只排除週末，國定休市日可能誤報資料過期。`mklab_watchdog.py` 已有休市日曆可重用。
- [ ] 每日報告只用 HTTP HEAD 檢查網站與核心檔案，沒有用瀏覽器確認頁面能正常顯示。
- [ ] 每日報告沒有下載 QA artifact，檢查總數與缺漏欄位顯示為未取得。
- [ ] 沒有獨立於 GitHub Actions 的網站可用性檢查；Telegram 通知 workflow 自己故障時，缺少另一條告警路徑。

## 五、舊 PR 對照

| PR | 內容 | 取代它的工作 | 最後 commit |
|---|---|---|---|
| #56 | AI 維運主管設計 | 部分由 watchdog 與排程稽核實作，其餘見第四節 | `938e324ddf4ad23ab5acd88b7b8460bdeff83e5a` |
| #82 | 台灣 ETF 狀態與持股待辦 | v2.2 的 P5，補充見第三節 | `c297da14839485a256210f12cce1b4d3ab2f4889` |
| #83 | 台灣 ETF 歷史月檔與美股 ETF 分離 | v2.2 的 P3、P5，補充見第三節 | `6105af38b4ad6e1d4681d254f2c738565c2209f5` |
| #208 | P1 月份檔與讀寫程式 | #211、#213 至 #219、#242；程式與資料都已過時，沒有需要另外保留的部分 | `7c0e56f14ef1e77b99c98980ed0d94d52edddcbe` |
| #210 | 六大領域總計畫 | `V2_2_BATCH_PLAN.md` 與舊資料轉換清單，補充見第一、二節 | `af2f4f29d60cf2eda1c15aaaf6ee6ba81147aafe` |

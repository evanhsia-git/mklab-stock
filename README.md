# mklab-stock

台股、美股與全球指數的收盤資料儀表板，手機優先。資料由 GitHub Actions 每日抓取、檢查後存成 JSON，網頁只負責讀取顯示，不需要伺服器或資料庫。

**線上網站：https://evanhsia-git.github.io/mklab-stock/**

- 前端是純 HTML、CSS 與 JavaScript，沒有框架。
- 股市資料全部來自公開來源，不需要 API key。
- 品質檢查有錯誤時停止發布，網站保留上一版資料。

## 頁面

| 頁面 | 檔案 | 內容 |
|---|---|---|
| Market 首頁 | `index.html` | 全球主要股市、台股大盤走勢、加權指數均線位置、上市融資融券餘額、美國總經（Fed 利率、CPI）、匯率與原物料、市值與 ETF 前 10 大、加權指數／台指期／富台指均線位置 |
| Screener 篩選 | `mklab-stock-screener.html` | 多條件篩選、策略模板、個股估值與 DCF 試算、每日精選 TOP 10 |
| Research 研究 | `mklab-stock-research.html` | 台股／美股個股 K 線與成交量、策略訊號、技術指標、基本面、區間報酬率比較 |
| Industry 產業 | `mklab-stock-industry.html` | 33 個官方產業大類的績效與成分股 |
| US 美股 | `mklab-stock-us.html` | 美國大型股與 ETF 行情 |
| Watchlist 自選 | `mklab-stock-watchlist.html` | 自選股追蹤、目標價與停損價提醒 |
| Compare 比較 | `mklab-stock-compare.html` | 最多 4 檔個股的指標與報酬率比較 |
| Backtest 回測 | `mklab-stock-backtest.html` | 台股、美股的單筆、定期定額試算、策略回測、固定比例再平衡與強勢股輪動 |
| Portfolio 投資組合 | `mklab-stock-portfolio.html` | 持股損益、持股佔比、ETF 成分股、個股筆記 |
| Strength 強勢股 | `mklab-stock-strength.html` | 台股相對強度評分、趨勢模板、進出榜、訊號成績單、市場寬度歷史 |
| Digest 每日摘要 | `mklab-stock-digest.html` | 每日市場摘要、年度報酬率、RSS（`rss.xml`） |
| 美國總經 | `mklab-stock-macro.html` | Fed 利率與 FOMC 決議、CPI 近 6 個月數據（由首頁卡片進入） |
| 資料庫管理中心 | `mklab-stock-status.html` | 資料健康、覆蓋率、更新狀態、待處理缺口 |
| Sources／Help／Log | `mklab-stock-{sources,help,log}.html` | 資料來源、使用說明與評分公式、開發日誌 |

自選股、持股與筆記只存在瀏覽器的 localStorage，換裝置或清除瀏覽資料後會消失。

## 資料範圍與來源

檔數為 2026-12-22 的數字，會隨更新變動，最新狀況見[資料庫管理中心](https://evanhsia-git.github.io/mklab-stock/mklab-stock-status.html)。

| 資料 | 範圍 | 主要來源 |
|---|---|---|
| 台股個股 | 上市一般股票約 1,090 檔（不含上櫃個股、特別股、DR、權證） | TWSE OpenAPI、MOPS；ROE／ROA 缺值以 yfinance 補充 |
| 台股 ETF | 上市與上櫃約 375 檔 | TWSE、TPEx、各投信官網；持股缺漏時用 CMoney、MoneyDJ 備援 |
| 美股個股 | 市值較大的 527 檔 | yfinance；財報取自 SEC EDGAR（每 15 天更新） |
| 美股 ETF | 規模前 120 大 | yfinance |
| 全球市場 | 21 個指數、19 檔 ETF、8 項匯率與原物料等指標 | yfinance；台股指數取自 TWSE |
| 美國總經 | Fed 利率決議最近 10 次、CPI 最近 13 個月 | 聯準會官網、美國勞工統計局公開 API |
| 指數 ETF 持股 | VOO、QQQ、SOXX、DIA | 發行商官網；QQQ 目前使用 TickerInside 備援，SOXX 需人工下載 |

台股每日歷史切片從 2025-08-01 開始累積。

## 更新時間

時間皆為台灣時間。

| 班次 | 日期 | Workflow | 內容 |
|---|---|---|---|
| 06:30 | 週二至週六 | `daily-update` | 美股個股、美股 ETF、全球與國際市場、台股 ETF 補檢 |
| 17:30 | 週一至週五 | `daily-update` | 台股個股、台股 ETF、全球與國際市場 |
| 18:30 | 週六、週日 | `daily-update` | 週六補 ROE／ROA；週日更新 ETF 規模與分類 |
| 21:00 | 每日 | `daily-update` | 補跑到期、過期或失敗的項目 |
| 23:00 | 週一至週五 | `daily-update` | 最後一次補跑 |
| 09:00 | 每月 1 日 | `daily-update` | 核實資料缺口 |
| 10:00 | 週六、日、一 | `tdcc-weekly` | 集保股權分散（每週一份） |
| 23:30 | 每日 | `telegram-notify` | 系統健康報告（需設定 Telegram） |

GitHub 排程不保證準時，可能延遲數小時；`watchdog` 發現班次逾時且資料過期時會啟動補跑。需要立即更新時，可在 Actions 頁面手動執行 `daily-update`。

## 檔案結構

【】內是資料的更新頻率，依目前的 workflow 標註：

- 【每日】有交易或有新資料的日子更新，內容沒變時不改寫檔案。
- 【半月】每月 1–15 日、16 日至月底各一次，失敗的來源在補跑班重試。
- 【手動】沒有任何排程會寫入，需要人工或隨程式修改更新。

`YYYY-MM` 代表每月一個檔案。

```text
mklab-stock/
├── index.html、mklab-stock-*.html          【手動】首頁與其他 15 個頁面
├── rss.xml                                 【每日】每日摘要 RSS
├── app.webmanifest                         【手動】手機安裝版設定（圖示在 assets/icons/）
├── requirements.txt                        【手動】Python 套件
├── assets/                                 【手動】樣式、字型、共用 JavaScript
├── vendor/echarts.min.js                   【手動】圖表套件
├── skills/                                 【手動】抓取與寫入資料（data/）、品質檢查（qa-gate/）、開發規範
├── scripts/                                【手動】發布、稽核、監控、通知、網站建置
├── tests/                                  【手動】自動測試，入口為 run_all.py
├── docs/                                   【手動】設計、資料欄位、計畫與歷史文件
├── .github/workflows/
│   ├── daily-update.yml                    每日資料更新
│   ├── tdcc-weekly.yml                     每週集保股權分散
│   ├── qa-gate.yml                         品質檢查與測試
│   ├── github-pages.yml                    檢查通過後建置與部署網站
│   ├── watchdog.yml                        檢查排程是否漏跑，逾時時啟動補跑
│   ├── telegram-notify.yml、telegram-test.yml   通知
│   └── lkg-promote.yml                     手動維護工具
│
└── data/
    │   ── 六大領域月份檔 ──
    ├── global-market/                      # P1 國際總體市場
    │   ├── indices/global-market-indices-YYYY-MM.json            【每日】全球股價指數
    │   ├── macro/global-market-macro-YYYY-MM.json                【每日】匯率、利率
    │   ├── alternatives/global-market-alternatives-YYYY-MM.json  【每日】黃金、原油、銅、VIX、比特幣
    │   ├── futures/global-market-futures-YYYY-MM.json            【每日】台指期、富台指近月收盤
    │   ├── margin/global-market-margin-YYYY-MM.json              【每日】上市融資融券市場合計
    │   ├── sentiment/global-market-sentiment-YYYY-MM.json        【每日】美股恐懼與貪婪（本站自算）
    │   ├── economics/global-market-economics-YYYY-MM.json        【每日檢查／官方每月下旬發布】景氣對策信號
    │   ├── fomc/global-market-fomc-YYYY-MM.json                  【每日檢查／有會議決議時變動】Fed 利率決議
    │   └── cpi/global-market-cpi-YYYY-MM.json                    【每日檢查／官方每月發布】美國 CPI
    │
    ├── international-market/               # P2 國際股票及 ETF
    │   ├── international-{indices,stocks,etfs}-info.json         【手動】基本資料
    │   ├── indices/international-indices-YYYY-MM.json            【每日】國際指數
    │   ├── stocks/international-stocks-YYYY-MM.json              【每日】國際個股行情（網站未顯示）
    │   └── etfs/international-etfs-YYYY-MM.json                  【每日】國際 ETF 行情
    │
    ├── us-etf/                             # P3 美國 ETF
    │   ├── us-etf-info.json                                      【每日】基本資料
    │   ├── market/us-etf-market-YYYY-MM.json                     【每日】行情
    │   ├── holdings/us-etf-holdings-YYYY-MM.json                 【每月 2 日起】VOO、QQQ、SOXX、DIA 持股
    │   └── corporate/us-etf-corporate-YYYY-MM.json               【每日檢查】配息、分割
    │
    ├── us-stock/                           # P4 美國個股
    │   ├── us-stock-info.json                                    【每日】基本資料與最新估值
    │   ├── market/us-stock-market-YYYY-MM.json                   【每日】行情、本益比、股價淨值比、市值
    │   ├── financial/us-stock-financial-YYYY-MM.json             【每家每 15 天】營收、財報、EPS、ROE
    │   └── corporate/us-stock-corporate-YYYY-MM.json             【每日檢查】股利、分割、8-K 公告
    │
    ├── tw-etf/                             # P5 台灣 ETF
    │   ├── tw-etf-info.json                                      【每日】基本資料
    │   ├── market/tw-etf-market-YYYY-MM.json                     【每日】行情、預估淨值、折溢價
    │   ├── holdings/tw-etf-holdings-YYYY-MM.json                 【半月】成分股與權重
    │   └── corporate/tw-etf-corporate-YYYY-MM.json               【每日檢查】配息、分割
    │
    ├── tw-stock-twse/                      # P6 台灣上市個股（上櫃日後放 tw-stock-tpex）
    │   ├── tw-stock-twse-info.json                               【每日】基本資料
    │   ├── market/tw-stock-twse-market-YYYY-MM.json              【每日】行情、本益比、股價淨值比、殖利率
    │   ├── financial/tw-stock-twse-financial-YYYY-MM.json        【每日檢查／公告後】月營收、季財報、EPS、ROE
    │   ├── corporate/tw-stock-twse-corporate-YYYY-MM.json        【每日檢查】股利、除權息、減資、停牌、重大訊息
    │   └── shareholders/tw-stock-twse-shareholders-YYYY-MM.json  【每週】集保股權分散
    │
    │   ── 網站目前仍在使用的資料：台股行情與指標 ──
    ├── stocks.json                         【每日】台股個股與 ETF 最新行情
    ├── industry.json                       【每日】產業績效
    ├── market-extras.json                  【每日】台股補充市場資料
    ├── history/YYYYMMDD.json               【每日】台股每日切片
    ├── kline/{代號}.json                   【每日】台股個股 K 線
    ├── digest/                             【每日】每日摘要
    ├── twii_kdata.js                       【每日】加權指數 K 線
    ├── twii-long.json                      【手動】加權指數長期資料
    ├── official-fundamentals.json          【每月 20 日起】台股官方財報
    │
    │
    │   ── 六大領域下的計算結果 ──
    ├── tw-stock-twse/summary/tw-stock-twse-signals.json   【每日】相對強度、趨勢模板、市場寬度
    ├── tw-stock-twse/valuation/             【每日分批補】研究頁估價用的舊月份本益比、ETF 收盤價與除權息（補滿 5 年為止）
    ├── tw-etf/summary/、us-etf/summary/     【每日】ETF 指標與評分
    │
    │   ── 台股 ETF ──
    ├── etf-nav.json、etf-yield.json        【每日】淨值、折溢價、殖利率
    ├── etf-nav-history/YYYY-MM.csv         【每日】淨值歷史
    ├── etf-meta.json、etf-shares.json      【每日】規模、受益人數、發行單位數
    ├── etf-classified.json                 【每日】分類結果
    ├── tw-etf-fees.json                    【每日】經理費、保管費
    ├── tw-etf-meta.json、tw-etf-data-status.json   【每日】ETF 整合資料與狀態
    ├── etf-holdings.json                   【半月】最新持股
    ├── etf-holdings-history/YYYY-MM.tsv    【半月】持股歷史
    ├── etf-official.json                   【每月 20 日起】官方基本資料
    ├── ETF_SOURCE_REGISTRY.md              【手動】持股來源登記
    ├── etf-categories.json、etf-supplement.json、etf-fees.csv、
    │   etf-source-urls.json   【手動】分類規則與補充資料
    │
    │   ── 全球與美股 ──
    ├── indices.json                        【每日】全球指數、ETF、匯率與原物料
    ├── indices-history/YYYYMMDD.json       【每日】上述資料的每日快照
    ├── us-history-2026/、global-history-2026/   【每日】美股與全球指數月檔
    ├── us/
    │   ├── us-stocks.json、us-etfs.json    【每日】最新行情
    │   ├── kline/{代號}.json               【每日】個股 K 線
    │   └── index-universe.json             【每月 2 日起】指數成分股名單
    ├── index-holdings/                     【每月 2 日起】VOO、QQQ、SOXX、DIA 持股
    │
    │   ── 股價、公司行為與系統紀錄 ──
    ├── prices/{tw,us}/YYYY.json            【每日】年度股價檔
    ├── manifest.json                       【每日】年度股價檔清單
    ├── corporate-actions*.json             【每日】分割、減資登記、候選與預告
    ├── coverage.json、gaps.json            【每日】資料覆蓋率與缺口
    ├── gaps/                               【每月】缺口核實結果
    ├── fetch-log.json、history-repair-log.json、tmp/prices_audit/   【每日】執行與更正紀錄
    ├── indices-config.json、index-proxy.json、
    │   industry-codes.json、scoring-config.json   【手動】設定檔
    ├── reference/
    │   ├── trade-calendar.json、official-no-close-*.json、
    │   │   market-holidays.json            【每日檢查】交易日曆、官方無成交紀錄、休市日
    │   ├── us-macro-calendar.json          【每日／CPI 公布時間手動】FOMC 與 CPI 時程
    │   └── 其餘                            【手動】上市下市日期、分類例外、費率級距等
    ├── raw/
    │   ├── official/                       【每月 20 日起】官方財報原始檔；持股原始檔手動
    │   ├── tdcc/                           【每週】集保原始檔
    │   └── 其餘                            【手動】備援與說明檔（twse_etf.csv 每日更新）
    └── schema/                             【手動】資料格式規格，共 11 份
```

新上市台股 ETF 在交易所篩選器收錄前，由 `skills/data/seed_new_etfs.py` 依證交所基金清單自動建檔（台股 ETF 班次）。

六大領域月份檔共用一份規格 `data/schema/v2.2-domain-separation.schema.json`，路徑由 `skills/data/market_months.py` 的 `month_path()` 統一產生；舊資料在新架構完成並驗證後才會退役。網站建置時由 `market` 月份檔另外產生 `data/{領域}/history/{代號}.json`，不存進儲存庫。研究頁三價位的 `data/valuation-bands.json` 也是建置時產生（`skills/data/valuation_history.py`）。

## 本機使用

預覽網站不需安裝套件：

```bash
git clone https://github.com/evanhsia-git/mklab-stock.git
cd mklab-stock
python -m http.server 8000    # 開啟 http://localhost:8000/
```

執行檢查與測試（需要 Python 3.11 以上，部分測試需要 Node.js）：

```bash
pip install -r requirements.txt
python skills/qa-gate/qa_gate.py --json qa-result.json    # 品質檢查
python tests/run_all.py             # 全部測試
```

## 部署

1. 在 GitHub 的 Settings → Pages，將 Source 設為 **GitHub Actions**。
2. 推送到 `main`，或等 `daily-update` 成功後（包括看門狗補跑與自動重試），`github-pages.yml` 會先跑品質檢查與測試，通過才部署；沒通過時網站停在上一版。

以下 Repository secret 都是選用，未設定時只停用該項功能，網站與資料更新照常運作：

- `SEC_CONTACT`（聯絡信箱）：啟用美股財報與 8-K 公告。SEC 要求抓取程式附上信箱。
- `ADMIN_PASSWORD`（至少 12 個字元）：啟用資料庫管理中心的下載區。
- `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID`：啟用 Telegram 通知，見[設定說明](docs/TELEGRAM_NOTIFICATION.md)。
- `ALERT_RULES`（自選股頁產生）與 `ALERT_EMAIL_USER`、`ALERT_EMAIL_PASSWORD`：啟用到價通知，見[示警說明](docs/ALERTS.md)。

## 更多文件

- [開發流程與任務對照](skills/README.md)
- [資料欄位說明](docs/DATA_FIELDS.md)
- [台灣官方資料來源](docs/TAIWAN_OFFICIAL_DATA_SOURCES.md)
- [舊資料轉換清單](docs/plans/OLD_DATA_CONVERSION_CHECKLIST.md)
- [歷史文件](docs/ARCHIVE.md)

## 免責聲明與授權

本網站資料與評分僅供研究與教育參考，不構成投資建議。

本專案未採用開源授權，保留所有權利。Fork 不代表取得重製、散布、修改或商業使用的授權。金融資料另受各來源的使用條款約束，使用前請自行確認。

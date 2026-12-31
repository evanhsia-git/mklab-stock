---
name: data
title: mklab-stock Data Skill
description: 資料抓取/每日摘要/結構管理。統一所有 JSON 於 data/，Schema 定義見文末。當用戶要求「更新資料/抓收盤/產生每日摘要/調整 schema」時使用。
version: 1.0
---

# Data Skill（資料管理）

所有執行資料與 Schema 統一放 `data/`，不得建立 `config/`。

## 腳本（自包含於本 Skill）

- `fetch_data.py` — GitHub Actions 每日抓取（daily/weekly/indices/twii）
- `build_digest.py` — 每日市場摘要 + RSS Feed 產生（只讀既有 data/*.json，不呼叫外部 API）
- `backfill_digest.py` — 以證交所 MI_INDEX 補上缺少的每日摘要（標記 `backfilled`；綜合評分留空）
- `parse_etf_meta.py` — 解析使用者手動匯出的 TWSE/TPEx ETF 投資篩選器 CSV（`data/raw/twse_etf.csv`、
  `data/raw/tpex_etf.csv`），輸出 `data/etf-meta.json`（上市/上櫃日期、發行人、受益人數等）。
  **半自動、不在排程裡**：這兩個網站表格是前端 JS 動態載入，沒有公開 JSON API，且使用條款
  禁止自動化擷取，改用網站本身提供的「CSV 下載」功能手動匯出，故本腳本需要人工先放好 CSV
  再執行，不會被 daily-update.yml 自動呼叫
- `fetch_us_universe.py` — 美股四大指數（道瓊/那斯達克100/S&P500/SOX）成分股清單，
  輸出 `data/us/index-universe.json`；資料源 Wikipedia（CC BY-SA，無官方免費API時的合規替代方案）
- `fetch_us_data.py` — 美股個股/ETF 市值前 30 大抓取（會優先讀取 index-universe.json 當候選池，沒有則退回內建清單）（僅 yfinance），輸出至獨立的 `data/us/`
  資料夾，與台股資料完全分開管理、互不呼叫、互不匯入（排程也獨立：UTC 22:00）
- `compute_indicators.py` — 技術指標計算（MA5/10/20/30、RSI14、MACD、KD），純讀取本地
  `data/history/*.json` 逐日快照做數學計算，不對外發送任何請求，計算結果直接寫回
  `data/stocks.json` 既有紀錄，不新增任何前端下載檔案
- `compute_signals.py` — 相對強度評分、趨勢模板、進出榜、訊號成績單、市場寬度歷史，只讀
  `data/tw-stock-twse/` 的行情與公司事件月份檔，輸出 `data/tw-stock-twse/summary/tw-stock-twse-signals.json`（`mklab-stock-strength.html` 使用）
- `fetch_tdcc_shareholders.py` — 集保股權分散每週存檔（`.github/workflows/tdcc-weekly.yml`，週六日一）：
  原始各級資料存 `data/raw/tdcc/`，上市個股週摘要存 `data/tw-stock-twse/shareholders/`，兩者都不上網站

## 執行方式

```bash
python3 skills/data/fetch_data.py daily      # 每日收盤+PE/PB/殖利率
python3 skills/data/fetch_data.py weekly     # 每週 yfinance 補 ROE/ROA
python3 skills/data/fetch_data.py indices    # 全球指數+ETF
python3 skills/data/fetch_data.py twii       # ^TWII K 線
python3 skills/data/compute_indicators.py    # MA/RSI/MACD/KD（緊接在 daily 之後執行）
python3 skills/data/build_digest.py          # 每日摘要 + RSS
python3 skills/data/fetch_us_data.py all     # 美股個股+ETF 前30大（獨立於台股管線）
python3 skills/data/parse_etf_meta.py        # 解析 data/raw/*.csv → data/etf-meta.json（需先手動放好 CSV，見腳本檔頭說明）
```

## 資料源優先順序

TWSE → TPEX → Yahoo Finance (yfinance) → FinMind（選用，不依賴）

## 輸出

- `data/stocks.json`（含 MA/RSI/MACD/KD 技術指標欄位）/ `data/industry.json` / `data/indices.json`
- `data/history/YYYYMMDD.json` 每日切片
- `data/us/us-stocks.json` / `data/us/us-etfs.json`（美股專用，與台股資料完全分開）
- `data/us-etf/`（P3 US ETF：info、行情月檔、持股月檔；只由 us-etf job 寫入）
- `data/etf-meta.json`（ETF 上市/上櫃日期、發行人、受益人數；`data/raw/` 底下放人工匯出的原始 CSV）

## 結構定義（stocks.json）

### stocks.json

```json
{
  "meta": { "as_of": "YYYY-MM-DD", "source": "...", "schema_version": "1.0.0", "count": N },
  "stocks": [
    {
      "sym": "2330", "name": "台積電",
      "price": 1050.0, "open": 1045.0, "high": 1060.0, "low": 1040.0,
      "volume": 1234567, "pe": 24.1, "pb": 5.2, "div": 1.8,
      "roe": 28.5, "roa": 15.2, "eps": 43.6, "capital_stock": 259293870000,
      "market_cap": 2720000000000, "ind": "半導體業", "is_etf": false,
      "chg": 1.2, "rank": 1, "source": "TWSE", "quality": "official",
      "last_updated": "YYYY-MM-DD"
    }
  ]
}
```

### 欄位規則

- OHLC：`price>0`、`high>=low`、`high>=open`、`high>=close`、`low<=open`、`low<=close`、`volume>=0`、`market_cap>0`
- 可為 null（ETF/外股）：`pe/pb/div/roe/eps/rank/capital_stock`
- `ind` 用 33 類產業代碼（見 `data/industry-codes.json`）

### 禁止

- 不得建立 `config/`（設定 JSON 統一放 `data/`）
- 任意修改 JSON Schema 需同步更新本節與 `fetch_data.py`

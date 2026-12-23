---
name: qa-gate
title: mklab-stock QA Gate (Quality Assurance)
description: 在 mklab-stock 每次 Push/Deploy 前執行完整品質驗證的 Quality Gate。涵蓋 Python、資料、JSON、HTML、CSS、JS 與內部連結檢查，任一 Critical 未過即 BLOCK DEPLOY。當用戶要求「檢查/驗證/lint/mklab-stock 品質/部署前確認」時使用。
version: 2.0
---

# QA Gate（品質門禁）

每次 Push／Deploy 前執行。任一 ERROR 即不允許部署；WARNING 不阻擋，但要看過。

## 檔案

- `qa_gate.py`：主程式
- `check_html_health.py`：HTML 結構檢查，由 `qa_gate.py` 匯入，也可單獨執行
- `scripts/ci_qa_verdict.py`：判定報告是否完整。固定檢查少跑任何一項即拒絕

## 執行方式

```bash
python3 skills/qa-gate/qa_gate.py --json qa-result.json   # 唯讀掃描，另產生 data/qa-report.md
python3 skills/qa-gate/qa_gate.py --gate                  # 掃描、判定、回歸測試（每日更新發布前使用）
python3 skills/qa-gate/check_html_health.py [檔案]         # 只查 HTML 結構
# 退出碼：0 = ALLOW DEPLOY，1 = BLOCK DEPLOY
```

## 檢查項目

| 類別 | 內容 |
|------|------|
| Python | 全部腳本的語法、核心模組受控匯入、第三方套件登記 |
| 資料 | 代號唯一、OHLC、髒值、異常漲跌、日期、年度行情檔、各領域月份檔、公司行為登記、檔案大小 |
| JSON | 各資料檔的 Schema 與欄位一致性 |
| HTML | 結構、pagerId 容器 |
| CSS | Theme 變數、語法、未定義的自訂屬性、跨檔重複選擇器 |
| JS | 頁面 `<script>` 語法、DataTable 欄位 |
| 連結 | 內部連結與資源檔存在 |

圖表與版面不在自動檢查內。改動畫面時，請用瀏覽器確認圖表有資料、console 沒有錯誤。

## 新增或移除檢查

1. 用 `with checking(類別, 名稱, 位置, 建議) as c:` 包住檢查內容。區塊內的例外會自動記為 ERROR。
2. 同一項目的結果只升級、不降級，先記錄的 ERROR 不會被後面的 `c.ok()` 蓋掉。
3. 同步更新 `scripts/ci_qa_verdict.py` 的 `expected_checks_total`。
4. 每日更新發布前都會執行本閘門。單一來源缺漏應記為 WARNING，避免擋下其他領域的更新。

## 髒值規則

- `null` 代表缺資料，不算錯誤；空字串、`-`、NaN、Infinity 會警告。
- OHLC 任一欄為 `null` 視為停牌或無成交，不檢查高低關係；有完整數值時必須合理，否則 ERROR。

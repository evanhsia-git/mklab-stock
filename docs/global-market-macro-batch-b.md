# Batch B — Global Market Macro 後端獨立寫入

> 狀態：Draft / 實作與驗收中。此文件是本批範圍契約，不代表功能已完成。

## 範圍

- 以 main 為基礎，將 Global Market Macro 接入既有 Shared Writer。
- 保留舊 `data/indices.json` 輸出及其中的 19 ETFs。
- 將月檔累積 `record_count` 與本輪 `success_count`、`expected_count` 分開。
- 設計 Macro 專屬的 0/N 狀態保存；必須通過完整 Schema 驗證，不得跳過驗證。
- 保護損壞或 Schema 不合格的既有檔案。
- 對 Writer 與資料擷取流程加入必要測試。

## 明確排除

- 不修改 `assets/js/data-client.js` 或任何前端 JS。
- 不切換前端讀取來源；本批新 Macro 月檔僅為後端並行輸出。
- 不修改其他市場/資料領域，不刪除舊資料，不合併 main。

## 狀態契約

- `record_count`：月檔合併後保存的 Macro 紀錄總數。
- `success_count`：本輪成功取得且符合資料要求的指標數。
- `expected_count`：由現有 Macro 設定項目數計算，不得硬編碼。
- `failed_indicators`：本輪失敗指標清單，每輪完整替換，不累積舊失敗。
- `overall_status`：依本輪成功數及預期數判定 complete / partial / failed；未執行或刻意跳過才可為 deferred。

## 0/N 安全要求

1. 既有正常月檔 0/N：保留歷史值，只更新可信的本輪狀態。
2. 首次 0/N：必須能建立 Schema 合法的狀態檔。
3. 損壞或 Schema 不合格的既有檔案：拒絕覆蓋，原檔案保持不變。
4. 空資料特例僅限 `global-market/macro`，不得放寬其他類別。
5. 不得以跳過完整 Schema 驗證的方式讓空狀態寫入成功。

## 驗收限制

前端仍讀取舊 `data/indices.json`。本批不得宣稱讀寫端整合完成；前端舊值有效性判斷風險留待後續讀取切換批次處理。

必要測試涵蓋 8/N、部分成功、0/N、恢復、首次 0/N、損壞檔案、Schema 不合格檔案、19 ETFs 不變、寫入失敗隔離，以及其他類別空資料仍拒絕。

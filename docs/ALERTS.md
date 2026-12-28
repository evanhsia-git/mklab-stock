# 示警通知（Telegram／Email）

每日股票資料更新後，GitHub Actions 依你的條件檢查，達到時發送通知。全程在 GitHub 上執行，不需要自己的電腦或伺服器。

## 設定步驟

1. **開啟排程（只有 fork 需要）**：到自己儲存庫的 **Actions** 頁啟用 workflows。GitHub 對 fork 預設停用排程。網站也要先依 [README](../README.md) 部署一次。
2. **至少設定一種管道**：到 **Settings → Secrets and variables → Actions → New repository secret**。

| 管道 | Secret 名稱 | 內容 |
|---|---|---|
| Telegram | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` | 取得方式見 [Telegram 設定說明](TELEGRAM_NOTIFICATION.md) 第 2～4 節 |
| Email | `ALERT_EMAIL_USER` | 寄件的 Gmail 地址 |
| | `ALERT_EMAIL_PASSWORD` | Google 的[應用程式密碼](https://support.google.com/accounts/answer/2461835)（帳號要先開兩步驟驗證），不是登入密碼 |
| | `ALERT_EMAIL_TO`（選填） | 收件地址；未填就寄給自己 |

3. **設定條件**（依需要）：
   - 到價：自選股頁儲存目標價或停損價。
   - 技術指標與策略：回測頁「策略回測」選股票與策略，按「這檔股票達到此策略時通知我」。
   - 選股：篩選頁調好條件，按「把目前條件加入示警」。
   - 每日策略結果：自選股頁勾選。

   最後在自選股頁按「複製通知設定」，貼到 Secret `ALERT_RULES`。
4. **測試**：**Actions → telegram-test → Run workflow**，`mode` 選 `real`、`message` 選 `alerts`。會收到每條條件目前的狀態。

修改條件後，要重新複製並更新 `ALERT_RULES`。

## 通知規則

- 目標價看當天最高價，停損價看當天最低價。
- 每個條件在達到時通知一次；回到條件外之後再次達到，才會再通知。
- 策略訊號與回測頁用同一份程式，以收盤判斷；條件持續成立時只通知第一天。突破類策略只通知買進訊號，停損停利請用到價通知（系統不知道你的買進價）。逢跌加碼不提供示警。
- 選股條件只涵蓋台股個股。第一次通知目前符合的名單，之後只通知新符合的股票。
- 每日策略結果：台股、美股各在行情日期更新時寄一次。
- 這是收盤後通知。排程可能延遲數小時，需要盤中到價請用券商 App。
- 最新行情超過 14 天沒更新的標的（停牌、下市）不判斷。
- 分割、減資後價格基準會改變，請重新設定目標價與停損價。

## 隱私

- 條件與收件資訊只放在 GitHub Secrets，不寫進儲存庫。
- Actions 日誌只顯示條件數量與發送結果。
- 「已通知紀錄」存在 Actions cache，只有雜湊值與日期。

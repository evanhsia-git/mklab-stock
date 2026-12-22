#!/usr/bin/env python3
"""品質哨兵 v1.0（2026-11-25）——P0 新鮮度監控＋P2 依賴健康度。

背景：2026-11-21~25 資料停更 6 天才被發現（QA 擋下後當天無重跑機會、
GitHub cron 延遲 10.8h）。本哨兵與 CI 路徑完全獨立（本機 cron），
任何一端出事都能叫人。

# 輸出契約（Hermes cronjob no_agent / watchdog 模式，job 7ad116fa5fe3，每日 22:00 台北）：
# - stdout 空＝一切正常（不發任何訊息，避免噪音）
# - 有輸出＝異常告警（逐字發送 Telegram）
# ⚠️ cronjob 從 ~/.hermes/scripts/quality_sentinel.py 執行「真實複本」（symlink 會被
#    traversal 防護拒絕）——本檔（repo）是主檔，任何改動後必須同步該副本。

安全邊界（2026-12-22 使用者決定）：
- 本哨兵是 VPS 上的選用輔助，只讀取並告警；不重抓資料、不 commit、不 push
- 資料補跑一律由 GitHub Actions 負責，避免兩邊同時修改 main
"""
import datetime as dt
import gzip
import io
import json
import sys
import urllib.request

# 新鮮度告警門檻（2026-12-05 門檻常數化——A＋ 方案定點小修）：
# 線上 as_of 停更滿「3 個工作日」才告警；<3 靜默（11-20 型事故會在停更滿
# 2 個交易日後告警＝第 3 天觸發）。語義登記見 skills/data/scope_rules.py
# 「新鮮度門檻登記表」；repo 主檔改動後務必跑 scripts/sync_quality_sentinel.sh。
SENTINEL_ALERT_WORKDAYS = 3

REPO = "/root/mklab-stock"
ONLINE_URL = "https://evanhsia-git.github.io/mklab-stock/data/stocks.json"


def online_asof():
    req = urllib.request.Request(ONLINE_URL, headers={"Accept-Encoding": "gzip", "User-Agent": "mklab-sentinel/1.0"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return json.loads(io.BytesIO(raw).read().decode("utf-8"))["meta"]["as_of"][:10]


def workday_gap(asof_str, today=None):
    """as_of 之後到今天為止的工作日數（剔除週六日；國定假日保守多算→寧可誤報）。
    例：as_of=週五、今天=下週三 → gap=3（11-20 型事故會在停更滿 2 個交易日後告警）。"""
    today = today or dt.date.today()
    a = dt.date.fromisoformat(asof_str)
    return sum(1 for i in range(1, (today - a).days + 1)
               if (a + dt.timedelta(days=i)).weekday() < 5)


def health_summary():
    """P2：當下資料源健康度——fetch_data 錯誤＋持股 stale 檔（實測 schema：
    fetch-log.json 為單次物件；etf-holdings.json 的 holdings[sym].stale）。
    所有持股 stale 均列為新問題，不對特定發行商或代碼提供未經證實的 IP 限制豁免。"""
    parts = []
    try:
        log = json.load(open(f"{REPO}/data/fetch-log.json", encoding="utf-8"))
        if log.get("success") is False and log.get("error"):
            parts.append(f"fetch_data: {str(log['error'])[:80]}")
    except Exception:
        pass
    new_stale = []
    try:
        h = json.load(open(f"{REPO}/data/etf-holdings.json", encoding="utf-8"))
        for sym, v in (h.get("holdings") or {}).items():
            if not (isinstance(v, dict) and v.get("stale")):
                continue
            new_stale.append(sym)
    except Exception:
        pass
    if new_stale:
        parts.append(f"新 stale 檔 {len(new_stale)}: {new_stale[:6]}")
    return f"（{'; '.join(parts)}）" if parts else ""


def main():
    lines = []
    try:
        asof = online_asof()
    except Exception as exc:
        print(f"🔴 哨兵無法讀取線上 stocks.json（Pages 掛了或網路異常）: {exc}")
        return 1
    gap = workday_gap(asof)
    if gap < SENTINEL_ALERT_WORKDAYS:
        # P2：資料源健康度只在正常時的週日快照輸出（每週一次，不日日吵）
        if dt.date.today().weekday() == 6:
            hs = health_summary()
            if hs:
                print(f"ℹ️ 每週健康度快照: as_of={asof} {hs}")
        return 0  # 靜默
    lines.append(f"🔴 資料新鮮度告警：線上 as_of={asof}，已 {gap} 個工作日未推進（今日 {dt.date.today()}）")
    lines.append("GitHub 會由排程自動補跑；哨兵只告警，不修改資料。請查看 GitHub Actions 的 daily-update 與 watchdog。")
    hs = health_summary()
    if hs:
        lines.append(f"資料源健康度: {hs}")
    lines.append("（哨兵 scripts/quality_sentinel.py｜本機 cron，與 CI 路徑獨立）")
    print("\n".join(lines))
    return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""本站資料範圍的唯一來源（Single Source of Truth）。

範圍：上市一般股票（4 碼純數字、非 91xx）＋ ETF（00 開頭，允許字母尾碼如 00631L／00981A）。
不收：特別股（2881A／2881B／2887E…）、權證、DR / TDR（91xx）、受益證券（01001T）、
      ETN（0200xx）、上櫃一般股票。

為什麼要有這支：這條規則原本散在 3 個地方各寫一份（fetch_data.classify_security、
compute_indicators、purge_out_of_scope_data），結果 2026-11-10 發現 DR（9103/9105/9110/9136）
因為「剛好是 4 碼純數字」被前兩者判成 stock，而清理腳本又用同一個出錯的欄位判斷 → 三方一起漏。
統一成這裡之後，改規則只改一處。

⚠️ 新增任何「以代號為鍵」的資料檔時，寫入前都要先過 in_scope()，否則範圍外證券會慢慢長回來
   （實例：official-fundamentals.json 的 .dividend 由官方 t187ap45 重建，該檔本來就含特別股，
    沒有過濾就會每次 CI 都種回 28 個特別股死鍵）。
"""

# 使用者指定恢復的六檔上市期貨 ETF（代碼以 U 結尾）。
# 只允許這六檔進入本站；其他 U 尾證券（尤其 7xxxxU 權證）仍排除。
# ── 新鮮度門檻登記表（2026-12-05 A＋ 方案定點小修：語義登記，單一文檔入口）──
# 各層「新鮮度」語義不同，不共用同一常數；本表僅登記位置與值，防門檻漂移：
#   1. data_rules.py TWSE_STALE／TWSE_T_MINUS_1：相對比較——TWSE 較 TPEX 落後
#      >1 個交易日 → ERROR（<=1 屬 STOCK_DAY_ALL 只發 T-1 的預期行為）
#   2. scripts/quality_sentinel.py SENTINEL_ALERT_WORKDAYS=3：本機看門狗，
#      線上 as_of 停更滿 3 個工作日 → Telegram 告警（與 CI 完全獨立）
#   3. scripts/update_state.py：due-gate 排程語義（每任務到期規則，Ivan
#      2026-11-26 審核規範第四節）——非「stale 天數」，不在此統一
#   4. scripts/database_audit.py：coverage 報告的日期範圍——報告性，不阻擋
#   5. ~/.hermes/scripts/mklab_staleness_check.py（repo 外）：Hermes 看門狗 v3
#      分布告警——改動需同步該副本
FUTURES_ETF_SYMBOLS = frozenset({
    "00635U", "00642U", "00682U", "00693U", "00738U", "00763U",
})


def is_excluded_u(sym):
    """U 尾證券預設排除；僅放行已核實的六檔期貨 ETF。"""
    s = str(sym or "").strip().upper()
    return s.endswith("U") and s not in FUTURES_ETF_SYMBOLS


def in_scope(sym):
    """回傳該代號是否屬於本站收錄範圍。

    >>> in_scope("2330"), in_scope("0050"), in_scope("00631L")
    (True, True, True)
    >>> in_scope("2881A"), in_scope("9103"), in_scope("01001T"), in_scope("02001L")
    (False, False, False, False)
    """
    s = str(sym or "").strip().upper()
    if not s or is_excluded_u(s):
        return False
    if s.startswith("00"):          # ETF（含 00631L／00981A 這類字母尾碼）
        return True
    # 上市一般股票：4 碼純數字且非 91xx（TWSE 產業別代碼 91 = 存託憑證）
    return len(s) == 4 and s.isdigit() and not s.startswith("91")


def is_etf_shaped(sym):
    """只判斷『長得像 ETF』（00 開頭）；是否為真 ETF 仍以官方清單為準。"""
    return str(sym or "").startswith("00")


def classify_security(sym, etf_symbols):
    """統一證券分類；未授權 U 尾必須先於 00 ETF 形狀判斷而排除。"""
    s = str(sym or "").strip().upper()
    if not s:
        return "other"
    if is_excluded_u(s):
        return "other"
    # 六檔已由官方資料核實的期貨 ETF，即使呼叫端未載入 supplement 也必須分類為 ETF。
    if s in FUTURES_ETF_SYMBOLS or s in (etf_symbols or ()):
        return "etf"
    if s.startswith("00"):
        return "unverified"
    if in_scope(s):
        return "stock"
    return "other"

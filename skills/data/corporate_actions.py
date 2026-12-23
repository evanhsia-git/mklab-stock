#!/usr/bin/env python3
"""公司行為（股票分割／反分割）的單一來源：還原價、死值列剔除、跳空自動偵測。

為什麼需要（2026-11-15，Ivan 指示）：
  K 線／MA／RSI／漲跌幅原本全用「原始價」。ETF 分割後價格從 117.8 變約 23.5，
  指標會把分割當成「崩跌 80%」而失真。本模組讓指標改用**還原價**（原始價 ÷ 分割倍數），
  前端仍顯示原始價，只加「已分割 N:1」標註。

三件事：
  1. load_actions()  —— 讀 data/corporate-actions.json。**沒有來源者一律不套用**；
     自動偵測但未經確認（status=detected）者預設不套用（避免把真實崩跌當分割還原掉）。
  2. adjust_rows()   —— 事件日（含）之前的 OHLC ÷ ratio，供技術指標使用。只依日期判定，
     冪等（重複套用不會二次除）。
  3. find_dead_runs() —— 找出「連續同價且成交量完全相同」的死值列。實測停牌期間會出現
     （0052 五列 60.6／vol 完全相同、00631L 四列 35.26／vol 完全相同），它們不是真實成交。
  4. scan_for_discontinuity() —— 掃 K 線找跳空（>閾值），供自動偵測未來分割。

⚠️ 不可把「跳空」直接當成「分割」套用：價格腰斬也可能是真實崩跌。自動偵測結果一律
   以 status=detected 寫入、待人確認（detect_corporate_actions.py），不直接改指標。
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REGISTRY = os.path.join(ROOT, "data", "corporate-actions.json")

# 死值列的判定門檻：連續 >=3 天 o=h=l=c 且成交量與該段首列完全相同
DEAD_MIN_RUN = 3
# 跳空偵測門檻：單日收盤比值偏離 20% 以上（正常個股／ETF 不可能如此）
JUMP_THRESHOLD = 0.2


def _registry_path(root=None):
    return os.path.join(root, "data", "corporate-actions.json") if root else REGISTRY


# ══════════ Phase 1（PR #90）：Schema、狀態轉換、parity、收斂 ══════════

# P0-1：合法事件類型與狀態。day_trade_only＝true 的事件來自「暫停先賣後買當沖交易
# 預告」（TWTBAU1/TWTBAU2/tpex_intraday_trading_*），是交易限制、不是全面停牌：
# 不得據此填 halt_from/resume_date、不得標 suspended、不得清現價（P0-2，6108 案例）。
# stock_dividend＝無償配股（除權）：持股變多、股價等比例下修，還原方式與分割相同。
LEGAL_TYPES = ("split", "reverse_split", "capital_reduction", "stock_dividend")
LEGAL_STATUSES = ("planned", "pending", "done", "cancelled")
# 合法狀態轉換（P0-1）：planned 經人工補登量化資料後轉 pending；done 只能由
# pending（事件已生效）或明確收斂（collapse_resumed，P1-2）進入；cancelled 表取消/延期。
LEGAL_TRANSITIONS = {
    "planned": {"pending", "cancelled"},
    "pending": {"done", "cancelled"},
    "done": set(),
    "cancelled": {"planned", "pending"},   # 延期重啟：取消後可重新排程
}

# parity 比對的欄位（P0-3）：registry ↔ stocks.json 內嵌 corporate_action 逐欄一致。
# day_trade_only 為 registry 管理欄位，不要求內嵌。
PARITY_FIELDS = ("type", "ratio", "cash_refund", "halt_from", "resume_date", "status", "source")


def validate_action(a):
    """單筆事件 schema 驗證 → 錯誤清單（空 = 合法）。向後相容既有 33 筆。"""
    errs = []
    sym = str(a.get("sym") or "")
    if not sym:
        errs.append("sym: 必填")
    if a.get("type") not in LEGAL_TYPES:
        errs.append(f"type: {a.get('type')!r} 非法（合法值 {LEGAL_TYPES}）")
    if a.get("status") not in LEGAL_STATUSES:
        errs.append(f"status: {a.get('status')!r} 非法（合法值 {LEGAL_STATUSES}）")
    if not str(a.get("source") or "").strip():
        errs.append("source: 必填（每一筆都必須有來源）")
    ratio = a.get("ratio")
    if ratio is not None:
        try:
            r = float(ratio)
            if not (0 < r < 1000):
                errs.append(f"ratio: {ratio} 超出合理範圍 (0,1000)")
        except (TypeError, ValueError):
            errs.append(f"ratio: {ratio!r} 非數值")
    # 日期欄位：YYYY-MM-DD（日精度）或 YYYY-MM（月精度，如 00663L '2025-06'）皆合法；
    # 格式之外還驗日曆有效性（2026-02-30／2025-13 這類字串合法但不存在的日期必須拒絕，
    # 2026-12-11 複核補強）；day_trade_only 事件不得填停牌日期（P0-2）
    import datetime as _dt
    for k in ("halt_from", "resume_date"):
        v = a.get(k)
        if not v:
            continue
        sv = str(v)
        fmt_ok = len(sv) in (7, 10) and sv[4] == "-" and (len(sv) == 7 or sv[7] == "-")
        if not fmt_ok:
            errs.append(f"{k}: {v!r} 非日期格式（YYYY-MM-DD／YYYY-MM 或 null）")
            continue
        try:
            _dt.date.fromisoformat(sv if len(sv) == 10 else sv + "-01")
        except ValueError:
            errs.append(f"{k}: {v!r} 日曆上不存在（非有效日期）")
    if a.get("day_trade_only") and (a.get("halt_from") or a.get("resume_date")):
        errs.append("day_trade_only: 當沖限制事件不得填 halt_from/resume_date（P0-2）")
    if a.get("day_trade_only") and a.get("status") == "pending":
        errs.append("day_trade_only: 當沖限制不得進入 pending（不觸發停牌）")
    return errs


def legal_transition(old_status, new_status):
    """P0-1：狀態轉換是否合法。"""
    return new_status in LEGAL_TRANSITIONS.get(old_status, set())


def schema_gate(doc):
    """P0 fail-closed 核心（2026-12-11 Ivan 指示）：已載入 registry 的結構與逐筆驗證。

    回傳 (state, message, invalid)：
    - state="error"：根結構錯誤（非物件／actions 非陣列）或有條目不通過 validate_action
      ——缺少 actions 或結構錯誤**不得視為零筆合法事件**。
    - state="ok"：actions 為陣列且全部條目通過驗證（invalid=[]）。
    檔案不存在／JSON 解析失敗由 schema_gate_from_file 一併以 error 回報（同樣 fail-closed）。
    """
    if not isinstance(doc, dict):
        return ("error", f"registry 根結構錯誤：應為物件，實得 {type(doc).__name__}", None)
    actions = doc.get("actions")
    if not isinstance(actions, list):
        return ("error",
                f"registry 根結構錯誤：actions 必須為陣列，實得 {type(actions).__name__}", None)
    invalid = []
    for a in actions:
        errs = validate_action(a) if isinstance(a, dict) else ["事件必須為物件"]
        if errs:
            sym = a.get("sym") if isinstance(a, dict) else str(a)[:20]
            invalid.append({"sym": sym, "errors": errs})
    if invalid:
        return ("error", f"{len(invalid)} 筆事件不通過 Schema 驗證", invalid)
    return ("ok", f"{len(actions)} 筆事件 Schema 驗證全部通過", [])


def schema_gate_from_file(path):
    """P0 fail-closed（2026-12-11 Ivan 指示）：從檔案執行 schema 檢查。

    檔案不存在／無法讀取／JSON 解析失敗／結構錯誤／逐筆驗證失敗——**一律回
    ("error", 原因, None|invalid)**，呼叫端（qa_gate）必須 c.error()，不得把缺少
    registry 或解析失敗當成零筆合法事件。
    """
    if not path or not os.path.exists(str(path)):
        return ("error", "registry 檔案不存在（data/corporate-actions.json）", None)
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeError) as e:
        return ("error", f"registry JSON 解析失敗: {e}", None)
    except Exception as e:  # noqa: BLE001 — 任何讀取例外同樣 fail-closed
        return ("error", f"registry 讀取例外: {e}", None)
    try:
        return schema_gate(doc)
    except Exception as e:  # noqa: BLE001 — 驗證階段非預期例外（如欄位型別異常）同樣 fail-closed：
        # 不得向外拋出（呼叫端 qa_gate 的 error 分支會被跳過），一律轉為 error 回報。
        return ("error", f"Schema 驗證發生非預期例外: {e}", None)


def _norm(v):
    """parity 比對的正規化：ratio 數值容差、其餘字串嚴格。"""
    if v is None:
        return None
    try:
        return round(float(v), 9)
    except (TypeError, ValueError):
        return str(v)


def snapshot_actions(actions):
    """每檔挑一筆寫入 stocks.json 內嵌 corporate_action（該欄位只能放一筆）。

    同一檔可有多次事件（例如逐年配股）：未完成的 pending 優先（停牌狀態依它判定），
    其次取事件日最新者；尚無日期的預告視為最新。
    其餘事件仍保留在 registry，還原價一律讀 registry 全部事件，不受此挑選影響。
    """
    def rank(a):
        return (a.get("status") == "pending", event_date(a) or "9999")

    best = {}
    for a in actions:
        if a.get("status") == "detected":
            continue
        sym = str(a.get("sym"))
        if sym not in best or rank(a) >= rank(best[sym]):
            best[sym] = a
    return list(best.values())


def notice_registered(actions, sym, suspend_from):
    """官方預告（當沖暫停起日 suspend_from）是否已有對應登記。

    進行中（planned／pending）的事件，或事件日不早於預告起日者，視為同一事件；
    更早已完成的事件是另一次，不可擋掉新預告。
    """
    for a in actions_for(sym, actions):
        if a.get("status") in ("planned", "pending"):
            return True
        if (event_date(a) or "") >= str(suspend_from or ""):
            return True
    return False


def parity_diffs(reg, stocks):
    """P0-3：registry ↔ stocks.json 內嵌 corporate_action 欄位級比對。

    回傳 [{sym, fields, registry, snapshot}]；fields 為不一致欄位清單。
    規則：
    - registry 有、快照無此標的 → 不報（事件不適用於目前快照，如已下市）。
    - 快照無 corporate_action 內嵌而 registry 事件存在 → 每一欄都算差異（快照落後）。
    - ratio 以數值容差比對；其餘欄位嚴格比對。
    - 較新的官方資料（registry）不被覆寫：本函式唯讀，只回報不自改。
    """
    smap = {str(s.get("sym")): s for s in stocks}
    out = []
    for a in snapshot_actions(reg.get("actions", [])):
        sym = str(a.get("sym"))
        s = smap.get(sym)
        if not s:
            continue
        snap = s.get("corporate_action") or {}
        bad = []
        reg_vals, snap_vals = {}, {}
        for k in PARITY_FIELDS:
            rv, sv = _norm(a.get(k)), _norm(snap.get(k))
            if rv != sv:
                bad.append(k)
                reg_vals[k] = a.get(k)
                snap_vals[k] = snap.get(k)
        if bad:
            out.append({"sym": sym, "fields": bad,
                        "registry": reg_vals, "snapshot": snap_vals})
    return out


def collapse_resumed(reg, stocks, today=None):
    """P1-2：pending→done 收斂提議（00662 案例）。

    提議條件（全部滿足，缺一不可）：
    1. status=pending 且 ratio 已量化（未量化者先補登，不得直接收斂）；
    2. 轉換經 legal_transition 約束（pending→done；2026-12-11 複核補強）；
    3. resume_date 已過（ISO 比較）；
    4. 快照中該標的 trading_status=active（行情事實：已恢復交易）；
    5. **price 非 null 且 price_asof 晚於 resume_date**（有效新行情，非停牌前舊價——
       active 但 price=null 的標的（00625K/00643K 型）不算復牌證據，2026-12-11 複核補強）。
    不得單純依日期經過自動完成；cancelled 一律不提議；done 冪等（重跑不變）。
    回傳 [{sym, from_status, to_status, evidence}]——提議清單，由呼叫端（QA/人工）確認後套用。
    """
    import datetime as dt
    today = today or dt.date.today().isoformat()
    smap = {str(s.get("sym")): s for s in stocks}
    out = []
    for a in reg.get("actions", []):
        if a.get("status") != "pending" or a.get("ratio") is None:
            continue
        if a.get("day_trade_only"):
            continue
        if not legal_transition(a.get("status"), "done"):
            continue
        resume = str(a.get("resume_date") or "").strip()
        if not (len(resume) == 10 and resume < today):
            continue
        s = smap.get(str(a.get("sym"))) or {}
        if s.get("trading_status") != "active":
            continue
        if s.get("price") is None:          # 有效行情防禦：null 價不得當復牌證據
            continue
        pasof = str(s.get("price_asof") or "").strip()
        if not (len(pasof) == 10 and pasof > resume):
            continue
        out.append({
            "sym": a["sym"],
            "from_status": "pending",
            "to_status": "done",
            "evidence": (f"復牌日 {resume} 已過；快照 trading_status=active、"
                         f"price_asof={pasof}（晚於復牌日，非停牌前舊價）"),
        })
    return out


def load_actions(root=None, include_unconfirmed=False, statuses=("done", "pending")):
    """讀公司行為登記表 → 可用於還原的事件清單。

    只回傳「有來源 + 有倍數 + 有事件日期 + 狀態屬 statuses」者。
    自動偵測的 status=detected 僅在 include_unconfirmed=True 時回傳（供 QA／清單顯示用，
    仍不應拿去算指標——呼叫端負責區分）。
    """
    try:
        with open(_registry_path(root), encoding="utf-8") as f:
            reg = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    out = []
    for a in reg.get("actions", []):
        st = a.get("status")
        if st == "detected":
            if not include_unconfirmed:
                continue
        elif st not in statuses:
            continue
        if not str(a.get("source") or "").strip():
            continue          # 沒有來源 → 不套用（Ivan 的資料原則）
        if a.get("ratio") is None:
            continue          # 沒有倍數 → 無法還原
        if not (a.get("resume_date") or a.get("halt_from")):
            continue          # 沒有事件日期 → 無法判定還原分界
        out.append(a)
    out.sort(key=lambda a: (a.get("resume_date") or a.get("halt_from") or "", str(a.get("sym"))))
    return out


def event_date(action):
    """還原分界日（YYYY-MM-DD）：復牌日優先，沒有則用停止交易日。該日（含）之後為新價。"""
    return action.get("resume_date") or action.get("halt_from")


def actions_for(sym, actions):
    return [a for a in actions if str(a.get("sym")) == str(sym)]


def _boundary_already_continuous(rows, cut, tol=1.2, action=None):
    """事件邊界（事件日前最後一根 vs 事件日起第一根）是否已無跳空 → 序列已還原過。

    登記了 pre_close（官方事件前收盤）時直接比對：事件前最後一根較接近 pre_close＝原始價，
    較接近還原後的值＝已還原過。配股 2% 這類小幅事件的跳空小於日常波動，只能這樣判斷。

    還原後 0052：35.04 → 35.35（比值 1.009）；未還原：245.3 → 35.35（6.94）。
    找不到邊界（序列缺該段）時回 False＝照常套用。
    """
    prev = cur = None
    for r in rows:
        if str(r[0]).replace("-", "") < cut:
            prev = r[4]
        elif cur is None:
            cur = r[4]
            break
    if not prev or not cur:
        return False
    pre = (action or {}).get("pre_close")
    if pre:
        ref = (float(pre) - _cash_refund(action)) / float(action["ratio"])
        return abs(prev - ref) < abs(prev - float(pre))
    return max(prev / cur, cur / prev) < tol


def _has_post_event_rows(rows, cut):
    """序列是否含「事件當日（含）之後」的列。

    沒有就代表事件還沒發生在這份資料裡（分割已通過但未執行、或已停牌未復牌）——
    此時不可還原，否則整段歷史會被同除，MA 等絕對值與畫面上的原始價脫節。
    還原價的意義是「讓事件前後兩段接得起來」，只有單邊時沒有任何東西要接。
    """
    return any(str(r[0]).replace("-", "") >= cut for r in rows)


def _cash_refund(action):
    """每股退還股款（元／舊股）；沒有就是 0。

    現金減資一定要用到：瑞儀 6176 是 25% 現金減資、每股退 2.5 元，事件後理論價
    =(前收 − 2.5) ÷ 0.75，若只除 0.75 會高估 3.3 元（2026-11-15 實測）。
    """
    v = action.get("cash_refund")
    if v in (None, ""):
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def adjust_rows(sym, rows, actions):
    """把事件日之前的 OHLC 還原到「事件後」的價格基準（供指標使用）。

    registry 的 ratio 語意統一為**新股／舊股**：
      分割 7（1 股拆 7 股）→ 事件前價 ÷ 7
      反分割 0.25（4 股併 1 股）→ 事件前價 ÷ 0.25（＝×4）
      減資 0.75（25% 減資）→ 事件前價 ÷ 0.75（＝×1.333）
    現金減資再加 `cash_refund`：事件前價先扣掉退還款再除，才是持有人財富等值
    （1 股 × 前收 = 0.75 股 × 事件後價 + 2.5 元退還款 → 事件後價 =(前收 − 2.5) ÷ 0.75）。

    rows: [(YYYYMMDD, open, high, low, close), ...]（日期由舊到新）。
    回傳 (adjusted_rows, applied)；applied 為實際套用的事件（附 ratio 與分界日）。
    只處理「日期 < 事件日」的列，因此重複呼叫結果相同。
    """
    hits = [a for a in actions_for(sym, actions) if event_date(a)]
    if not hits:
        return rows, []
    out = list(rows)
    applied = []
    for a in hits:
        ratio = float(a["ratio"])
        if ratio <= 0:
            continue
        refund = _cash_refund(a)
        cut = str(event_date(a)).replace("-", "")
        if _boundary_already_continuous(out, cut, action=a):
            # 事件邊界已無跳空 → 這份序列已還原過，不再二次除（冪等守門）
            continue
        if not _has_post_event_rows(out, cut):
            # 序列裡沒有「事件當日之後」的列 → 事件還沒落在這份資料裡（分割尚未執行／
            # 還沒復牌），此時若照除，會把整段歷史同除以倍數，讓 MA 等絕對值與畫面
            # 上的原始價脫節（2026-11-15 實測：0053 尚未分割、00662 未復牌皆被誤除）。
            continue
        n = 0
        for i, r in enumerate(out):
            if str(r[0]).replace("-", "") >= cut:
                continue
            o, h, l, c = r[1], r[2], r[3], r[4]
            def _adj(x, _r=ratio, _c=refund):
                return round((x - _c) / _r, 4) if x is not None else None
            out[i] = (r[0], _adj(o), _adj(h), _adj(l), _adj(c))
            n += 1
        if n == 0:
            continue   # 保險：沒有列被還原到就不算套用（不宣稱已還原）
        applied.append({"sym": sym, "type": a.get("type"), "ratio": ratio,
                        "cash_refund": refund or None,
                        "event_date": event_date(a), "adjusted_rows": n,
                        "status": a.get("status"), "source": a.get("source")})
    return out, applied


def adjust_series_map(series, actions, trace=None):
    """對 {sym: rows} 全體套用還原價 → (新 map, 套用清單)。"""
    out, applied = {}, []
    for sym, rows in series.items():
        adj, hits = adjust_rows(sym, rows, actions)
        out[sym] = adj
        applied.extend(hits)
    if trace is not None:
        trace.extend(applied)
    return out, applied


def implied_ratio(before_close, after_close):
    """由「事件前最後真實收盤 ÷ 復牌後第一筆」推出隱含倍數（含復牌當日行情變動，故為近似）。"""
    try:
        b, a = float(before_close), float(after_close)
    except (TypeError, ValueError):
        return None
    if a <= 0 or b <= 0:
        return None
    return round(b / a, 2)


def _official_daily_cells(root, *kinds):
    """official-no-close-daily.json 指定類別的 {(YYYYMMDD, 代號)}；登錄檔不存在時為空集合。"""
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    path = os.path.join(root, "data", "reference", "official-no-close-daily.json")
    try:
        with open(path, encoding="utf-8") as f:
            symbols = json.load(f).get("symbols") or {}
    except FileNotFoundError:
        return set()
    return {(d.replace("-", ""), s) for s, rec in symbols.items() for k in kinds for d in rec.get(k) or []}


def load_official_no_trades(root=None):
    """官方日行情證實沒有收盤價的 (YYYYMMDD, 代號)；歷史快照只有這些格子可以刪除。"""
    return _official_daily_cells(root, "no_close", "no_row")


def load_confirmed_trades(root=None):
    """官方日行情證實有成交的 (YYYYMMDD, 代號)（official-no-close-daily.json 的 traded）。

    死值、補值與離群值規則只看數字形狀，會誤傷真實成交：低流動性 ETF 復牌後首筆與殘值同價同量
    （00643K 2025-09-12）、無漲跌幅限制的 ETF 單日暴漲暴跌（009828 2026-11-24）。
    這些格子一律保留官方值。
    """
    return _official_daily_cells(root, "traded")


def load_quarantined(path=None):
    """官方尚未核對的可疑列 {(YYYYMMDD, 代號): 原始列}（history-repair-log.json 的 quarantined_rows）。

    使用者原則（2026-12-23）：未證實的數據先移出資料庫，原始列完整保存，官方證實後補回。
    """
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        with open(path or os.path.join(root, "data", "history-repair-log.json"), encoding="utf-8") as f:
            rows = json.load(f).get("quarantined_rows") or {}
    except FileNotFoundError:
        return {}
    return {(d, str(r.get("stock_id"))): r for d, items in rows.items() for r in items}


def find_dead_runs(rows, min_run=DEAD_MIN_RUN):
    """找出「連續同價且成交量完全相同」的死值列（停牌期間的補值／殘值）。

    rows: [(date, open, high, low, close, volume), ...]（history 快照格式）。
    判定：同一段內每天都 ①o=h=l=c ②volume 與該段首列相同。真實平盤的成交量不會
    連續多日一字不差（2026-07-13 整檔 o=h=l=c 但量各不相同 → 是真實資料，不可刪）。
    回傳 [{dates, close, volume, length}]。
    """
    runs, cur = [], []
    for r in rows:
        if len(r) < 6:
            cur = []
            continue
        date, o, h, l, c, v = r[0], r[1], r[2], r[3], r[4], r[5]
        flat = o == h == l == c
        if cur:
            same = cur[0][4] == c and cur[0][5] == v
        else:
            same = True
        if flat and same and c is not None:
            cur.append((date, o, h, l, c, v))
        else:
            if len(cur) >= min_run:
                runs.append({"dates": [x[0] for x in cur], "close": cur[0][4],
                             "volume": cur[0][5], "length": len(cur)})
            cur = [(date, o, h, l, c, v)] if flat and c is not None else []
    if len(cur) >= min_run:
        runs.append({"dates": [x[0] for x in cur], "close": cur[0][4],
                     "volume": cur[0][5], "length": len(cur)})
    return runs


def scan_for_discontinuity(sym, rows, threshold=JUMP_THRESHOLD, min_gap_days=0,
                           trading_days=None, min_missing_trading_days=2):
    """掃單一序列的跳空：相鄰收盤比值偏離 > threshold 即視為疑似公司行為。

    停牌判定優先看**真的沒交易的交易日**（`trading_days` 提供時）：公司行為一定伴隨
    停止交易，停牌期間該標的沒有任何 K 線列。原本只用「日曆日 ≥3 天」會有漏洞——
    週五→週一剛好 3 天，槓桿／反向 ETF 一天就能跳 20~30% 的正常行情會被誤報
    （2026-11-15 實測：29 檔候選裡有 8 筆是純週末跳空、缺 0 個交易日）。

    trading_days：可用交易日集合（YYYYMMDD）。提供時，兩列之間必須有
      >= min_missing_trading_days 個交易日是「該標的沒資料」的，才算停牌跳空。
    min_gap_days：相容用的日曆日門檻，只在沒提供 trading_days 時生效。

    回傳 [{sym, before_date, before_close, after_date, after_close, implied_ratio,
           drop_pct, gap_days, missing_trading_days, halt_from}]。
    只回報事實，不判定是否為分割（需人確認或官方來源）。
    """
    import bisect
    import datetime as _dt
    cal = sorted(str(d).replace("-", "") for d in trading_days) if trading_days else None
    hits = []
    for i in range(1, len(rows)):
        prev, cur = rows[i - 1][4], rows[i][4]
        if not prev or not cur:
            continue
        try:
            chg = cur / prev - 1
        except ZeroDivisionError:
            continue
        if abs(chg) <= threshold:
            continue
        b, a = str(rows[i - 1][0]).replace("-", ""), str(rows[i][0]).replace("-", "")
        try:
            gap = (_dt.date(int(a[:4]), int(a[4:6]), int(a[6:8]))
                   - _dt.date(int(b[:4]), int(b[4:6]), int(b[6:8]))).days
        except ValueError:
            gap = None
        miss_n, halt_from = None, None
        if cal is not None:
            lo, hi = bisect.bisect_right(cal, b), bisect.bisect_left(cal, a)
            miss_n = max(0, hi - lo)
            if miss_n < min_missing_trading_days:
                continue
            if hi > lo:
                first = cal[lo]
                halt_from = f"{first[:4]}-{first[4:6]}-{first[6:8]}"
        elif min_gap_days and (gap is None or gap < min_gap_days):
            continue
        hits.append({
            "sym": sym,
            "before_date": b,
            "before_close": prev,
            "after_date": a,
            "after_close": cur,
            "implied_ratio": implied_ratio(prev, cur),
            "drop_pct": round(chg * 100, 2),
            "gap_days": gap,
            "missing_trading_days": miss_n,
            "halt_from": halt_from,
        })
    return hits

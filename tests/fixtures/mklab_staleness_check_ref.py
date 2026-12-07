#!/usr/bin/env python3
"""mklab-stock 線上資料新鮮度與來源日期一致性檢查（唯讀）。

不變量（2026-12-06 P1 修訂版，歷程見各節）：

  1. 同來源的 price_asof 必須一致 → 抓「逐筆被塞快照日期」那類 bug（P1：實際報告分布）
  2. price_asof 不得新於該來源的發布日 → 宣稱未來日期＝真錯
     （TWSE 例外：MI_INDEX 指定日行情可證實者＝快照滯後備援合法來源 → ℹ️）
  3. price_asof 舊於快照 as_of → 停牌/無成交豁免（ℹ️）；「還在交易卻拿舊價」→ ❌
     （2026-11-17 設計決策：比較基準＝快照 as_of，非來源公告日）
  4. meta.count 必須等於實際筆數（P1 新增：缺漏/非數字/不一致分類報錯）
  5. source 僅接受 TWSE/TPEX（P1 新增：未知→UNKNOWN 分組，不預設歸 TPEX）
  6. meta.as_of 無效/空白/未來日期 → 明確報錯，不得讓字串比較跳過舊價檢查（P1 新增）
  7. 來源健康逐項記錄（HTTP/逾時/空回應/非 JSON/無有效日期）（P1 新增）；
     單一來源失敗→內部檢查照跑（⚠️ MONITORING）；全部失敗→exit 2

Exit Code 契約（P1）：
  0 = 檢查完成，無確定資料錯誤（ℹ️/⚠️ 資訊級不影響）
  1 = 發現確定資料完整性或品質錯誤（DATA ERROR）
  2 = 必要監控程序無法完成（輸入不可解析）或關鍵來源全部不可判定（MONITORING FAILURE）

歷史沿革：2026-11-02 事故（TPEx 殘值被塞 TWSE 日期）→原代理指標於 2026-11-15 週末
誤報 118 筆（TWSE 與 TPEx 合法收斂同日）→改為直接比對各來源公告日；2026-11-17 舊價
比較基準改為快照 as_of；2026-12-05 新增 TPEX 無成交豁免（feed 逐檔核對）。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.error
import urllib.request

TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
MI_INDEX_URL = ("https://www.twse.com.tw/exchangeReport/MI_INDEX"
                "?response=json&date={d}&type=ALLBUT0999")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

MAX_LAG_DAYS = 5
VALID_SOURCES = ("TWSE", "TPEX")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_mi_index_cache: "dict[str, bool | None]" = {}


def roc_to_iso(v):
    """民國日期（1151113）→ ISO（2026-11-13）。非 7 碼數字回 None。"""
    s = str(v or "").strip()
    if not s.isdigit() or len(s) != 7:
        return None
    try:
        return f"{int(s[:3]) + 1911:04d}-{int(s[3:5]):02d}-{int(s[5:7]):02d}"
    except ValueError:
        return None


def _num(v):
    if v in (None, "", "-", "--", "X"):
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def fetch_source_dates(timeout=30):
    """取各來源公告的最新資料日與最新日逐檔成交快照；逐來源記錄健康狀態。

    回傳 {"TWSE": date|None, "TPEX": date|None,
          "feed": {src: {code: close}},
          "health": {src: {"ok": bool, "error": str|None, "rows": int, "dates_seen": [...]}}}
    任一來源失敗不影響另一來源；錯誤分類：HTTP/連線/逾時/空回應/非 JSON/無有效日期。
    """
    out = {"TWSE": None, "TPEX": None,
           "feed": {"TWSE": {}, "TPEX": {}}, "health": {}}
    for key, url in (("TWSE", TWSE_URL), ("TPEX", TPEX_URL)):
        h = {"ok": False, "error": None, "rows": 0, "dates_seen": []}
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as f:
                raw = f.read().decode("utf-8", "ignore")
            try:
                rows = json.loads(raw)
            except json.JSONDecodeError as e:
                h["error"] = f"回應非合法 JSON（{str(e)[:60]}；前 40 字元={raw[:40]!r}）"
                out["health"][key] = h
                continue
            if not isinstance(rows, list):
                h["error"] = f"回應非陣列（型別 {type(rows).__name__}）"
                out["health"][key] = h
                continue
            if not rows:
                h["error"] = "空回應（0 列）"
                out["health"][key] = h
                continue
            h["rows"] = len(rows)
            dates = [roc_to_iso(r.get("Date")) for r in rows]
            valid = [x for x in dates if x]
            if not valid:
                sample = [str((r or {}).get("Date"))[:24] for r in rows[:3]]
                h["error"] = f"全部 {len(rows)} 列無有效日期（樣本 Date={sample}）"
                out["health"][key] = h
                continue
            # P1-G：不假設第一筆最新——解析所有有效日期取 max
            out[key] = max(valid)
            h["dates_seen"] = sorted(set(valid))[-3:]
            feed = {}
            for r in rows:
                code = str(r.get("Code") or r.get("SecuritiesCompanyCode") or "").strip()
                if code:
                    feed[code] = _num(r.get("ClosingPrice") or r.get("Close"))
            out["feed"][key] = feed
            h["ok"] = True
        except urllib.error.HTTPError as e:
            h["error"] = f"HTTP {e.code}"
        except urllib.error.URLError as e:
            h["error"] = f"連線失敗：{getattr(e, 'reason', e)}"
        except Exception as e:  # noqa: BLE001 逾時/其他
            h["error"] = f"{type(e).__name__}: {str(e)[:80]}"
        out["health"][key] = h
    return out


def mi_index_has_date(d_iso, timeout=30):
    """MI_INDEX 指定日是否有個股行情（>500 列）＝快照滯後備援的合法來源證據。"""
    d = d_iso.replace("-", "")
    if d in _mi_index_cache:
        return _mi_index_cache[d]
    ok = None
    try:
        req = urllib.request.Request(MI_INDEX_URL.format(d=d), headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as f:
            raw = json.loads(f.read().decode("utf-8", "ignore"))
        if isinstance(raw, dict) and raw.get("stat") == "OK":
            ok = any(len(t.get("data") or []) > 500 for t in (raw.get("tables") or []))
        else:
            ok = False
    except Exception:  # noqa: BLE001
        ok = None
    _mi_index_cache[d] = ok
    return ok


def source_of(rec):
    """P1-D：僅接受明確定義的來源；未知 → UNKNOWN（不預設歸 TPEX）。"""
    s = rec.get("source")
    return s if s in VALID_SOURCES else "UNKNOWN"


def _tpex_traded_on_latest(feed_tpex: dict, sym: str) -> bool | None:
    if not feed_tpex:
        return None
    if sym not in feed_tpex:
        return False
    c = feed_tpex.get(sym)
    return bool(c is not None and c > 0)


def analyse(doc, src_dates=None, today=None):
    """回傳 (lines, data_errors, mon_warns, monitoring_failure, stale)。

    data_errors：確定資料錯誤（exit 1）；mon_warns：監控降級警告（⚠️，不決定 exit）；
    monitoring_failure：關鍵來源全部不可判定（exit 2）；stale：快照落後超過門檻（exit 1）。
    """
    m = doc.get("meta", {}) if isinstance(doc, dict) else {}
    stocks = doc.get("stocks", []) if isinstance(doc, dict) else []
    today = today or dt.date.today()
    errs: list[str] = []
    mon_warns: list[str] = []

    # ── P1-C：meta.count 完整性（分類：缺漏／非數字／不一致；不靜默用預設值）──
    raw_cnt = m.get("count", None)
    actual = len(stocks)
    if "count" not in m or raw_cnt is None:
        errs.append(f"❌ meta.count 缺漏（實際 {actual} 筆）——無法核對宣告檔數")
    elif isinstance(raw_cnt, bool) or not isinstance(raw_cnt, (int, float)):
        errs.append(f"❌ meta.count 非數字（值={raw_cnt!r}，實際 {actual} 筆）")
    elif int(raw_cnt) != actual:
        errs.append(f"❌ meta.count {int(raw_cnt)} ≠ 實際 {actual} 筆")

    # ── P1-E：as_of 有效性（無效/空白/未來 → 明確報錯；不得靜默跳過檢查）──
    as_of = str(m.get("as_of") or "").strip()
    asof_d = None
    if not as_of:
        errs.append("❌ meta.as_of 空白或缺漏——舊價/落後/一致性檢查無法執行")
    elif not ISO_RE.match(as_of):
        errs.append(f"❌ meta.as_of 非有效 ISO 日期（值={as_of!r}）——舊價/落後檢查無法執行")
    else:
        try:
            asof_d = dt.date.fromisoformat(as_of)
        except ValueError:
            errs.append(f"❌ meta.as_of 非有效日期（值={as_of!r}，如 2026-13-40）")
    if asof_d is not None and asof_d > today:
        errs.append(f"❌ meta.as_of {as_of} 新於今日 {today.isoformat()}（不可能，必為真錯）")

    lag = (today - asof_d).days if asof_d is not None else None

    # ── 逐來源分組（含 UNKNOWN）──
    groups: dict = {s: {} for s in VALID_SOURCES}
    groups["UNKNOWN"] = {}
    for s in stocks:
        d = s.get("price_asof")
        if not d:
            continue
        groups.setdefault(source_of(s), {}).setdefault(str(d), []).append(s)

    unknown_n = sum(len(v) for v in groups.get("UNKNOWN", {}).values())
    if unknown_n:
        syms = sorted({r.get("sym") for recs in groups["UNKNOWN"].values() for r in recs})
        errs.append(f"❌ UNKNOWN source {unknown_n} 檔（不預設歸 TPEX）: {syms[:5]}")

    lines = [f"mklab-stock 資料檢查｜線上 as_of={as_of or '?'}｜{actual} 檔｜落後 {lag if lag is not None else '無法判定'} 天"]
    pa = m.get("price_asof_counts") or {}
    if pa:
        lines.append("price_asof 分布：" + ", ".join(
            f"{k}×{v}" for k, v in sorted(pa.items(), key=lambda x: str(x[0]), reverse=True)))

    # ── 來源比對（as_of 無效時明確標示跳過，不靜默）──
    feed = (src_dates or {}).get("feed") or {}
    health = (src_dates or {}).get("health") or {}
    parts = []
    src_ok_n = 0
    if src_dates:
        for src in VALID_SOURCES:
            h = health.get(src) or {}
            sd = src_dates.get(src)
            if not sd:
                parts.append(f"{src}=取不到（{h.get('error', '未知原因')}）")
                mon_warns.append(f"{src}_unavailable")
                lines.append(f"　 ⚠️ MONITORING: {src} 來源取不到（{h.get('error', '未知原因')}）"
                             f"——內部檢查照跑，不判定為股票資料錯誤")
                continue
            src_ok_n += 1
            parts.append(f"{src} 公告 {sd}／記錄 {max(sorted(groups[src]), default='無')}"
                         f"（健康：{h.get('rows', 0)} 列，日期集合 {h.get('dates_seen', [])}）")
            if not groups[src]:
                continue
            # 規則 2：不得宣稱新於來源公告日
            mine = sorted(groups[src], reverse=True)
            if mine[0] > sd:
                bad = [r["sym"] for r in groups[src][mine[0]][:5]]
                if src == "TWSE" and mi_index_has_date(mine[0]) is True:
                    lines.append(f"　 ℹ️ {src} 記錄 {mine[0]} 新於 STOCK_DAY_ALL 公告 {sd}，"
                                 f"但 MI_INDEX {mine[0]} 已有個股行情（快照滯後備援，合法）：{bad}")
                else:
                    errs.append(f"❌ {src} 宣稱比公告日更新的日期 {mine[0]} > {sd}：{bad}")
            # 規則 3：比快照 as_of 舊者——停牌/無成交豁免（ℹ️），仍交易持舊價（❌）
            suspended, unexplained, no_trade = [], [], []
            for d, recs in groups[src].items():
                if asof_d is None or d >= as_of:
                    continue
                for r in recs:
                    if r.get("trading_status") == "suspended" or r.get("price") is None:
                        suspended.append(f"{r.get('sym')}({d})")
                    elif (src == "TPEX"
                          and _tpex_traded_on_latest(feed.get("TPEX") or {}, r.get("sym")) is False):
                        no_trade.append(f"{r.get('sym')}({d})")
                    else:
                        unexplained.append(f"{r.get('sym')}({d})")
            if suspended:
                lines.append(f"　 ℹ️ {src} 停牌保留最後成交日：{', '.join(sorted(suspended)[:5])}"
                             + (f" 等 {len(suspended)} 檔" if len(suspended) > 5 else ""))
            if no_trade:
                lines.append(f"　 ℹ️ {src} 最新公告日無成交，保留最後成交日 {len(no_trade)} 檔："
                             f"{', '.join(sorted(no_trade)[:5])}")
            if unexplained:
                errs.append(f"❌ {src} 有 {len(unexplained)} 檔仍在交易卻持有較舊價格"
                            f"（{as_of} 之前）：{sorted(unexplained)[:5]}")
        # ── P1-B：同來源日期一致性（分布報告；合理豁免不判錯，異常由 unexplained 抓）──
        for src in VALID_SOURCES:
            ds = groups[src]
            if len(ds) > 1:
                detail = ", ".join(f"{d}×{len(recs)}" for d, recs in sorted(ds.items(), reverse=True))
                lines.append(f"　 ℹ️ {src} 同來源 {len(ds)} 個 price_asof 日期：{detail}"
                             f"（<as_of 者已逐檔分類：停牌/無成交=ℹ️，仍交易持舊價=❌）")
        if asof_d is None and stocks:
            lines.append("　 ⚠️ MONITORING: as_of 無效——舊價一致性檢查已跳過（資料錯誤已列）")
        lines.append("來源公告日：" + "、".join(parts))
    else:
        lines.append("（來源公告日取不到，跳過來源比對，只檢查內部一致性）")
        mon_warns.append("all_sources_unavailable")

    stale = bool(lag is not None and lag > MAX_LAG_DAYS)
    lines.extend(errs)
    if stale:
        lines.append(f"❌ 資料落後 {lag} 天（超過門檻 {MAX_LAG_DAYS}），"
                     f"請檢查 GitHub Actions daily-update 是否失敗")
    # P1-F：全部來源不可判定 → MONITORING FAILURE（exit 2）；單一來源失敗已 ⚠️ 不升級
    monitoring_failure = bool(src_dates is not None and src_ok_n == 0 and stocks)
    return lines, errs, mon_warns, monitoring_failure, stale


def main(inp, src_dates=None, today=None):
    try:
        doc = json.loads(inp)
    except Exception as e:  # noqa: BLE001
        print(f"❌ MONITORING FAILURE: mklab-stock 看門狗：線上 stocks.json 不是合法 JSON（{str(e)[:120]}）")
        return 2
    lines, errs, mon_warns, mon_fail, stale = analyse(doc, src_dates, today)
    header = "❌ DATA ERROR " if (errs or stale) else ("⚠️ MONITORING " if (mon_warns or mon_fail) else "✅ ")
    print(header + lines[0])
    for ln in lines[1:]:
        print("   " + ln)
    if mon_fail:
        print("❌ MONITORING FAILURE: 全部官方來源不可判定——無法完成來源比對（內部檢查結果如上）")
        return 2
    if errs or stale:
        print(f"❌ DATA ERROR：{len(errs) + (1 if stale else 0)} 項確定錯誤（見 ❌ 行）")
        return 1
    return 0


if __name__ == "__main__":
    import sys
    text = sys.stdin.read()
    if not text.strip():
        print("❌ MONITORING FAILURE: mklab-stock 看門狗：取不到線上資料（輸入為空）")
        sys.exit(2)
    sys.exit(main(text, fetch_source_dates()))

#!/usr/bin/env python3
"""資料庫覆蓋率稽核（Phase 7C，2026-11-28）——唯讀掃描，產出 data/coverage.json 與 data/gaps.json。

口徑鐵律（Ivan 規範＋skill mklab-stock-db-audit）：
- 交易日分母＝資料集建置範圍內應有交易日（reference/trade-calendar.json）；
- 欄位完整率：PE/PB/ROE/殖利率以個股總數為分母（ETF 無這些數值不計入）；price/market_cap 全檔；
- K 線缺口分類（無任意門檻，依應有交易日集合）：
  HEAD＝應有起始日至第一筆有效紀錄之前；MIDDLE＝首尾之間；TAIL＝最後一筆至最新應有日；FULL_MISSING＝整段無資料；
- K 線首日≠上市日：上市日取 reference/listing-dates-twse.json（官方）或 etf-meta.json；取不到 → 該檔上市至今覆蓋率 UNKNOWN；
- 分母未知一律 null／UNKNOWN；覆蓋率＝有效∩應有 ÷ 應有，禁止 >100%；
- 停牌、無成交、尚未公告、不適用（OUT_OF_SCOPE/NOT_APPLICABLE/NOT_DUE）不得列為真正缺失；
- 唯讀：不修改任何正式資料；QA Gate／LKG／Freshness Guard 不受影響。
"""
import json, os, sys, glob, csv, re, datetime as dt
from urllib.parse import parse_qsl, urlparse
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
from verify_no_close import SOURCES as OFFICIAL_DAILY_SOURCES  # noqa: E402
from data_rules import classify_new_listing_market_data, verified_delisted_symbols  # noqa: E402
NOW = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
SCHEMA = "1.1.0"
TPE = dt.timezone(dt.timedelta(hours=8))
BUILD_START = "2025-08-01"  # K 線/快照集建置起點（建置決策，上市前不得計入缺失）
CUTOFF_MANUAL_MIN = BUILD_START  # 人工 --cutoff 合理範圍下界
# 統一稽核截止（動態化，2026-12-10 Ivan 授權 PR #100）：
# D 日日終批次於「隔個曆日 06:00（台北）」完成定稿（STOCK_DAY 隔日 06:00 刷新——
# 原 cutoff=11-27 即依「11-27 批次於 11-28 06:00 完成」人工選定，resolver 將其一般化）。
# 預設 cutoff 只依官方交易日曆＋台北時鐘推導，不得以 K 緿/stocks.json 最新資料日期作
# 唯一依據（整批資料缺失時會縮短分母）；資料最新日另以新鮮度檢查獨立呈現（A6）。
BATCH_COMPLETE_HOUR = 6
PENDING_DISCLOSURE_DAYS = 45  # 新上市 ETF 等待首次月底持股揭露的寬限


def resolve_cutoff(now, cal_days, batch_complete_hour=BATCH_COMPLETE_HOUR):
    """預設稽核截止日推導（純函式，now 可注入——測試以固定日期進行，不依賴執行當天）。

    cutoff = max{ D ∈ 交易日曆 | 隔個曆日 batch_complete_hour:00（台北）≤ now }
    今天的批次未過隔日 06:00 定稿期限前不納入分母；批次完成後自動採用最近完成交易日；
    週末／國定假日非交易日永不入選。
    """
    now_tpe = now.astimezone(TPE)
    cutoff = None
    for d in sorted(cal_days):
        deadline = dt.datetime.combine(
            dt.date.fromisoformat(d) + dt.timedelta(days=1),
            dt.time(batch_complete_hour, 0)).replace(tzinfo=TPE)
        if deadline <= now_tpe:
            cutoff = d
        else:
            break
    return cutoff


def validate_cutoff(value, cal_days, now=None):
    """人工 --cutoff 驗證：格式／交易日曆有效性／合理範圍——無效即 ValueError，不得靜默 fallback。"""
    now_tpe = (now or dt.datetime.now(dt.timezone.utc)).astimezone(TPE)
    try:
        dt.date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError(f"--cutoff 格式錯誤：{value!r}（需 YYYY-MM-DD）")
    if value not in set(cal_days):
        raise ValueError(f"--cutoff {value} 非交易日曆內交易日（週末／假日／曆外日期不得作為稽核截止）")
    if value > now_tpe.date().isoformat():
        raise ValueError(f"--cutoff {value} 為未來日期（台北今日 {now_tpe.date().isoformat()}）")
    if value < CUTOFF_MANUAL_MIN:
        raise ValueError(f"--cutoff {value} 早於建置起點 {CUTOFF_MANUAL_MIN}（該區間無應有分母）")
    return value


def _lag_trading_days(cutoff, data_latest, cal_days):
    """資料最新日落後 cutoff 的交易日數（新鮮度獨立檢查；分母不因資料落後而縮短）。"""
    return sum(1 for c in cal_days if data_latest < c <= cutoff)


def calendar_stale_candidates(now, cal_days, batch_complete_hour=BATCH_COMPLETE_HOUR):
    """日曆過期候選：已過批次完成期限卻不在日曆內的平日（可能為假日或日曆待更新）。"""
    now_tpe = now.astimezone(TPE)
    days = set(cal_days)
    if not days:
        return []
    out = []
    d = max(dt.date.fromisoformat(x) for x in days) + dt.timedelta(days=1)
    while d <= now_tpe.date() and len(out) < 60:
        iso = d.isoformat()
        deadline = dt.datetime.combine(d + dt.timedelta(days=1),
                                       dt.time(batch_complete_hour, 0)).replace(tzinfo=TPE)
        if d.weekday() < 5 and iso not in days and deadline <= now_tpe:
            out.append(iso)
        d += dt.timedelta(days=1)
    return out


def classify_kline_gap_date(m, first, last, snap_close, sym):
    """K 緿缺日分類（證據分級，2026-12-10 PR #100 審查要求）——回傳 (category, evidence)。

    - 該日快照檔不存在（m ∉ snap_close）→ 維持 HEAD/MIDDLE/TAIL 位置分類（真缺候選），
      不得推論無成交（整日快照缺失不可列 UNTRADED）
    - 快照存在且該標的有列、close=null → ("UNTRADED", "close_null")（明確無成交證據）
    - 快照存在但無該標的列 → ("UNTRADED", "snapshot_absent")（MI_INDEX type=00 語義候選：
      無成交者不列（2026-11-29 定案）；個別缺席無法區分「無成交」與「快照不完整」，
      維持 candidate 證據等級，不自行升級為已證實）
    - 快照存在且有成交價 → 位置分類（真缺：快照有成交而 K 緿缺）
    """
    cat = "HEAD" if m < first else ("MIDDLE" if m <= last else "TAIL")
    day_close = snap_close.get(m)
    if day_close is None:
        return cat, None
    if sym in day_close:
        if day_close[sym] is None:
            return "UNTRADED", "close_null"
        return cat, None
    return "UNTRADED", "snapshot_absent"


def kline_reconciliation(kstat, missing_total):
    """K 緿分類對帳（鐵律）：missing_total 必須等於五分類總和——差額即明確報錯，不可忽略。

    回傳 reconciliation 字串（含 UNTRADED 分類）。"""
    total = (kstat["HEAD"] + kstat["MIDDLE"] + kstat["TAIL"]
             + kstat["FULL_MISSING"] + kstat["UNTRADED"])
    if total != missing_total:
        raise ValueError(
            f"K 緿分類對帳失敗：missing_total {missing_total:,} ≠ 五分類總和 {total:,} "
            f"（HEAD {kstat['HEAD']:,}＋MIDDLE {kstat['MIDDLE']:,}＋TAIL {kstat['TAIL']:,}"
            f"＋FULL_MISSING {kstat['FULL_MISSING']:,}＋UNTRADED {kstat['UNTRADED']:,}）——不可忽略差額")
    return (f"missing {missing_total:,} ＝ HEAD {kstat['HEAD']:,} ＋ MIDDLE {kstat['MIDDLE']:,}"
            f" ＋ TAIL {kstat['TAIL']:,} ＋ FULL_MISSING {kstat['FULL_MISSING']:,}"
            f" ＋ UNTRADED {kstat['UNTRADED']:,}")


def untraded_gap_entry(sym, ev_dates, is_suspended, official=None):
    """UNTRADED 候選 gap（治理補強，2026-12-10 PR #100）：evidence 分級日期明細可追蹤。

    預設 verification_status=candidate、status=pending_verification——close_null／
    snapshot_absent 兩級證據均待官方月表逐日核實，不得自動升級；MI_INDEX type=00 語義
    推論（無成交者不列，2026-11-29 定案）僅為候選依據，不作為逐筆官方成交證據。
    official 參數（第一階段 2026-12-12）：ev_dates 已由呼叫端依官方逐日核實登錄
    （data/reference/official-no-close-verified.json）分割，僅含登錄覆蓋日期時傳入，
    本筆改登錄 verified/resolved 並保留官方分類證據；未傳入恆維持 candidate
    （fail-closed）。同一 symbol/date 不得重複登錄：兩級日期集合必須互斥，違反即報錯。"""
    cn = sorted(set(ev_dates.get("close_null") or []))
    sa = sorted(set(ev_dates.get("snapshot_absent") or []))
    overlap = sorted(set(cn) & set(sa))
    if overlap:
        raise ValueError(f"UNTRADED 登錄重複：{sym} 在 close_null 與 snapshot_absent 同時出現 {overlap}")
    all_dates = sorted(cn + sa)
    if not all_dates:
        raise ValueError(f"UNTRADED 登錄空明細：{sym}（無可登錄缺日）")
    entry = {"dataset": "tw-kline", "market": "TW", "symbol": sym,
             "missing_date": all_dates, "field": "kline",
             "gap_type": "UNTRADED_CANDIDATE",
             "verification_status": "candidate", "priority": "P3",
             "source": ("K 緿缺日且快照證據為未成交——close_null＝快照有列 close=null（明確無成交）；"
                        "snapshot_absent＝快照無該標的列（MI_INDEX type=00 語義候選：無成交者不列，"
                        "2026-11-29 定案）——均待官方月表逐日核實，不得自動升級"),
             "status": "pending_verification",
             "retry_count": 0, "last_attempt": None, "resolved_at": None,
             "evidence": {"close_null": cn, "snapshot_absent": sa},
             "suspended": bool(is_suspended)}
    if official:
        _dset = set(all_dates)
        entry["verification_status"] = "verified"
        entry["status"] = "resolved"
        entry["resolved_at"] = official.get("verified_at")
        entry["source"] += (f"；官方逐日核實（{official.get('source')}，登錄於"
                            f" {official.get('verified_at')}，"
                            f"data/reference/official-no-close-verified.json）："
                            f"本段日期全數經官方核實無收盤價、可回補清單為空，非資料錯誤；"
                            f"歷史 K 線不回補、不改寫")
        entry["official_verification"] = {
            "source": official.get("source"), "verified_at": official.get("verified_at"),
            "zero_trade_dates": sorted(_dset & set(official.get("zero_trade_dates") or [])),
            "no_close_dust_dates": sorted(_dset & set(official.get("no_close_dust_dates") or []))}
    return entry


def split_officially_verified(ev_dates, verified_dates):
    """候選證據日期依官方核實登錄日期集合分割（第一階段 2026-12-12）。

    回傳 (verified, remainder) 兩組 evidence dict（鍵 close_null／snapshot_absent）：
    verified＝日期 ∈ 登錄集合者（呼叫端據此登錄 resolved 段），remainder＝其餘者
    （維持 candidate，fail-closed——部分核實不得連帶升級未核實日期）。兩段不相交、
    聯集恆等於原候選；登錄集合為空時 verified 恆空、remainder ＝原候選。"""
    vset = set(verified_dates or [])

    def _part(pred):
        return {k: sorted(d for d in (ev_dates.get(k) or []) if pred(d))
                for k in ("close_null", "snapshot_absent")}

    return _part(lambda d: d in vset), _part(lambda d: d not in vset)


_OFFICIAL_REGISTRY_REL = "reference/official-no-close-verified.json"
_OFFICIAL_REGISTRY_SCHEMA = "official-no-close-verified.schema.json"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SYM_RE = re.compile(r"^[0-9A-Z][0-9A-Z.]{0,9}$")
_SYM_ERR_PATH_RE = re.compile(r"^\$\.symbols\.([^.\[]+)")
_VALUE_RE = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$|^\d+(\.\d+)?$")  # 非負數字（可含千分位逗號）
_NO_CLOSE_MARKERS = ("--", "—")  # 官方無收盤價標記（TWSE 原始 '--'；'—' 為同義寫法）
_MI_INDEX_QS = [("date", "{date}"), ("response", "json"), ("type", "00")]  # 查詢參數白名單（恰此三組）


def _is_valid_iso_date(v):
    """YYYY-MM-DD 且為真實曆法日（拒絕 2026-02-30／斜線格式／空字串／非字串）。"""
    if not isinstance(v, str) or not _DATE_RE.match(v):
        return False
    try:
        dt.date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _is_twse_mi_index_endpoint(tmpl):
    """嚴格驗證 TWSE MI_INDEX 官方查詢端點（第三輪補強，2026-12-12）。

    scheme/host/path 精確匹配，查詢參數集合恰為
    response=json&date={date}&type=00——不接受其他路徑、近似路徑冒充
    （如 MI_INDEX_X）、缺參數、多餘參數或 http。"""
    if not isinstance(tmpl, str):
        return False
    try:
        u = urlparse(tmpl)
    except ValueError:
        return False
    if (u.scheme != "https" or u.netloc != "www.twse.com.tw"
            or u.path != "/exchangeReport/MI_INDEX" or u.fragment):
        return False
    return sorted(parse_qsl(u.query, keep_blank_values=True)) == sorted(_MI_INDEX_QS)


def validate_official_registry(doc, known_syms=None):
    """官方核實登錄檔 fail-closed 驗證（第二輪補強，2026-12-12）。

    回傳 (usable, errors)：usable = {sym: {"zero_trade_dates": [...],
    "no_close_dust_dates": [...]}}，僅含通過全部驗證的代號；errors 為明確
    錯誤訊息清單。結構驗證重用既有 schema_validator＋
    data/schema/official-no-close-verified.schema.json（頂層結構錯誤→整檔
    拒絕；代號級錯誤→逐代號拒絕）；日期唯一性／分類不重疊／總數一致／
    daily_records 逐筆交叉核對（第三輪嚴格化：close_raw 僅接受官方無收盤標記、
    volume/trades 僅接受真整數且與分類一致、value 必要＋格式＋合理性）／
    endpoint 嚴格端點解析／代號母體存在性為語意驗證。
    任何失敗 → 該代號不入 usable，呼叫端維持 candidate，絕不標 resolved。
    known_syms=None 時跳過母體存在性檢查。"""
    errors = []
    if not isinstance(doc, dict):
        return {}, ["登錄檔根節點非 object"]
    # ── 結構驗證（既有 schema 機制）──
    try:
        import schema_validator as _sv
        _serrs = _sv.validate(doc, _sv.load_schema(_OFFICIAL_REGISTRY_SCHEMA))
    except Exception as e:  # noqa: BLE001 — 載入/執行失敗即 fail-closed
        return {}, [f"schema 驗證無法執行（fail-closed）：{e}"]
    _sym_schema_errs = {}
    for _se in _serrs:
        _m = _SYM_ERR_PATH_RE.match(_se)
        if _m:
            _sym_schema_errs.setdefault(_m.group(1), []).append(_se)
        else:
            errors.append(f"schema 驗證失敗：{_se}")
    if errors:  # 頂層結構錯誤 → 整檔拒絕
        return {}, errors
    # ── endpoint 可追溯性（語意，第三輪嚴格化）：嚴格解析 TWSE MI_INDEX 官方端點，
    # 參數白名單恰 response=json&date={date}&type=00，禁止捏造/冒充連結 ──
    _tmpl = (doc.get("endpoint") or {}).get("url_template") or ""
    if not _is_twse_mi_index_endpoint(_tmpl):
        return {}, ["endpoint.url_template 不合法（須嚴格為 https://www.twse.com.tw/exchangeReport/MI_INDEX 且查詢參數恰為 response=json&date={date}&type=00）"]
    if not _is_valid_iso_date(doc.get("verified_at")):
        return {}, [f"verified_at 不合法（須 YYYY-MM-DD 真實日期）：{doc.get('verified_at')!r}"]
    _syms = doc.get("symbols")
    if not isinstance(_syms, dict) or not _syms:
        return {}, ["symbols 缺失或為空"]
    usable = {}
    for sym, ent in _syms.items():
        _errs = [f"schema 驗證失敗：{_se}" for _se in _sym_schema_errs.get(sym, [])]
        if not _SYM_RE.match(str(sym)):
            _errs.append(f"{sym}: 代號格式不合法")
        if known_syms is not None and sym not in known_syms:
            _errs.append(f"{sym}: 代號不存在於母體")
        if not isinstance(ent, dict):
            _errs.append(f"{sym}: 登錄條目非 object")
        else:
            zero, dust = ent.get("zero_trade_dates"), ent.get("no_close_dust_dates")
            recs, total = ent.get("daily_records"), ent.get("total_dates")
            _zs, _ds = set(), set()
            if not (isinstance(zero, list) and isinstance(dust, list) and isinstance(recs, list)):
                _errs.append(f"{sym}: zero/no_close 清單或 daily_records 缺失或非陣列")
            else:
                for _nm, _lst in (("zero_trade_dates", zero), ("no_close_dust_dates", dust)):
                    for _d in _lst:
                        if not _is_valid_iso_date(_d):
                            _errs.append(f"{sym}: {_nm} 日期不合法 {_d!r}（須 YYYY-MM-DD 真實日期）")
                _zs = {d for d in zero if isinstance(d, str)}
                _ds = {d for d in dust if isinstance(d, str)}
                for _nm, _lst in (("zero_trade_dates", zero), ("no_close_dust_dates", dust)):
                    _dups = sorted(d for d, c in Counter(x for x in _lst if isinstance(x, str)).items() if c > 1)
                    if _dups:
                        _errs.append(f"{sym}: {_nm} 日期重複 {_dups}")
                _inter = sorted(_zs & _ds)
                if _inter:
                    _errs.append(f"{sym}: zero_trade_dates 與 no_close_dust_dates 重疊 {_inter}")
                if total != len(zero) + len(dust):
                    _errs.append(f"{sym}: total_dates={total!r} 與分類清單合計（zero {len(zero)}＋dust {len(dust)}）不一致")
                if len(recs) != len(zero) + len(dust):
                    _errs.append(f"{sym}: daily_records={len(recs)} 筆與分類清單總數不一致")
                _rec_dates = []
                for _r in recs:
                    if not isinstance(_r, dict):
                        _errs.append(f"{sym}: daily_records 條目非 object")
                        continue
                    _rd = _r.get("date")
                    _rec_dates.append(_rd)
                    if not _is_valid_iso_date(_rd):
                        _errs.append(f"{sym}: daily_records 日期不合法 {_rd!r}")
                        continue
                    _expect = ("ZERO_TRADE_NO_CLOSE" if _rd in _zs
                               else "DUST_TRADE_NO_CLOSE" if _rd in _ds else None)
                    if _expect is None:
                        _errs.append(f"{sym}: {_rd} 未列入 zero/no_close 清單")
                    elif _r.get("classification") != _expect:
                        _errs.append(f"{sym}: {_rd} 分類 {_r.get('classification')!r} 與清單歸屬 {_expect} 不一致")
                    _cls = _r.get("classification")
                    # close_raw：僅接受官方無收盤價標記（TWSE 原始 '--'，'—' 為同義寫法）；
                    # null／空字串／任意文字／數值一律拒絕——不得以 float 轉換失敗反推無收盤價。
                    if _r.get("close_raw") not in _NO_CLOSE_MARKERS:
                        _errs.append(f"{sym}: {_rd} close_raw={_r.get('close_raw')!r} 非官方無收盤價標記（僅接受 '--'）")
                    # volume/trades：僅接受真整數（type is int；負數由分類一致性或下列規則拒絕，
                    # 浮點／字串／bool／null 一律拒絕）。
                    _vol, _trd = _r.get("volume"), _r.get("trades")
                    _vol_int, _trd_int = type(_vol) is int, type(_trd) is int
                    if not _vol_int:
                        _errs.append(f"{sym}: {_rd} volume={_vol!r} 非整數（浮點／字串／bool／null 皆拒絕）")
                    if not _trd_int:
                        _errs.append(f"{sym}: {_rd} trades={_trd!r} 非整數（浮點／字串／bool／null 皆拒絕）")
                    if _vol_int and _vol < 0:
                        _errs.append(f"{sym}: {_rd} volume 為負數 {_vol}")
                    if _trd_int and _trd < 0:
                        _errs.append(f"{sym}: {_rd} trades 為負數 {_trd}")
                    if _cls == "ZERO_TRADE_NO_CLOSE":
                        if _vol_int and _vol != 0:
                            _errs.append(f"{sym}: {_rd} 零成交分類但 volume={_vol!r}（須等於 0）")
                        if _trd_int and _trd != 0:
                            _errs.append(f"{sym}: {_rd} 零成交分類但 trades={_trd!r}（須等於 0）")
                    if _cls == "DUST_TRADE_NO_CLOSE":
                        if _vol_int and _vol <= 0:
                            _errs.append(f"{sym}: {_rd} 塵埃成交分類但 volume={_vol!r}（須大於 0 的整數）")
                        if _trd_int and _trd <= 0:
                            _errs.append(f"{sym}: {_rd} 塵埃成交分類但 trades={_trd!r}（須大於 0 的整數）")
                    # value：必要欄位（schema required）＋數字格式＋分類合理性（ZERO→0／DUST→>0）
                    _val = _r.get("value")
                    if not (isinstance(_val, str) and _VALUE_RE.match(_val)):
                        _errs.append(f"{sym}: {_rd} value={_val!r} 缺失或格式不合法（須非負數字字串，可含千分位逗號）")
                    else:
                        _vnum = float(_val.replace(",", ""))
                        if _cls == "ZERO_TRADE_NO_CLOSE" and _vnum != 0:
                            _errs.append(f"{sym}: {_rd} 零成交分類但 value={_val!r}（須等於 0）")
                        if _cls == "DUST_TRADE_NO_CLOSE" and _vnum <= 0:
                            _errs.append(f"{sym}: {_rd} 塵埃成交分類但 value={_val!r}（須大於 0）")
                _rdups = sorted(d for d, c in Counter(x for x in _rec_dates if isinstance(x, str)).items() if c > 1)
                if _rdups:
                    _errs.append(f"{sym}: daily_records 日期重複 {_rdups}")
                if set(x for x in _rec_dates if isinstance(x, str)) != (_zs | _ds):
                    _errs.append(f"{sym}: daily_records 日期集合與分類清單不一致")
        if _errs:
            errors.extend(_errs)
            continue
        usable[sym] = {"zero_trade_dates": sorted(_zs), "no_close_dust_dates": sorted(_ds)}
    return usable, errors


def load_official_registry(known_syms=None, rel=_OFFICIAL_REGISTRY_REL):
    """讀取＋驗證官方核實登錄檔。回傳 (usable, meta, errors)。

    檔案不存在／JSON 損毀／驗證未過 → usable={}（fail-closed，該代號維持
    candidate）＋明確 errors；meta 僅於 usable 非空時回傳 verified_at/source。"""
    _path = os.path.join(DATA, rel)
    if not os.path.exists(_path):
        return {}, {}, [f"登錄檔不存在：{rel}"]
    try:
        with open(_path, encoding="utf-8") as f:
            _doc = json.load(f)
    except (OSError, ValueError) as e:
        return {}, {}, [f"登錄檔解析失敗：{e}"]
    _usable, _errors = validate_official_registry(_doc, known_syms)
    _meta = {"verified_at": _doc.get("verified_at"), "source": _doc.get("source")} if _usable else {}
    return _usable, _meta, _errors


def load_official_daily_registry(rel="reference/official-no-close-daily.json"):
    """讀取逐日核對登錄（skills/data/verify_no_close.py 產出）→ ({sym: {no_close, no_row}}, meta, errors)。

    fail-closed：來源網址不符、日期不合法、重複或兩類重疊者不採用，該代號維持 candidate。"""
    doc = _load(rel)
    if doc is None:
        return {}, {}, []
    if not isinstance(doc, dict) or doc.get("sources") != OFFICIAL_DAILY_SOURCES \
            or not _is_valid_iso_date(doc.get("verified_at")) or not isinstance(doc.get("symbols"), dict):
        return {}, {}, [f"{rel}: 結構、來源網址或 verified_at 不合法"]
    usable, errors = {}, []
    for sym, rec in doc["symbols"].items():
        lists = [rec.get(k) for k in ("no_close", "no_row")] if isinstance(rec, dict) else [None]
        dates = [d for x in lists if isinstance(x, list) for d in x]
        if (not all(isinstance(x, list) for x in lists) or rec.get("market") not in OFFICIAL_DAILY_SOURCES
                or not all(_is_valid_iso_date(d) for d in dates) or len(dates) != len(set(dates))):
            errors.append(f"{sym}: 市場或日期清單不合法／重複")
            continue
        usable[sym] = {"market": rec["market"], "no_close": lists[0], "no_row": lists[1]}
    return usable, {"verified_at": doc["verified_at"]}, errors


def daily_verified_entry(sym, ev_dates, is_suspended, rec, meta):
    """逐日核對確認無收盤價的缺日 → 已解決登錄（K 線不補值、不改寫）。"""
    entry = untraded_gap_entry(sym, ev_dates, is_suspended)
    dates = set(entry["missing_date"])
    entry.update(verification_status="verified", status="resolved", resolved_at=meta["verified_at"],
                 source=f"{rec['market']} 官方全市場日行情逐日核對：當日無收盤價或無該代號，非資料漏收；K 線不補值")
    entry["official_verification"] = {
        "source": OFFICIAL_DAILY_SOURCES[rec["market"]], "verified_at": meta["verified_at"],
        "no_close_dates": sorted(dates & set(rec["no_close"])),
        "no_row_dates": sorted(dates & set(rec["no_row"]))}
    return entry


def pending_disclosure_symbols(etf_meta_doc, today, max_days=PENDING_DISCLOSURE_DAYS):
    """上市未滿 max_days 天、官方母體標示持股尚待揭露的 ETF；逾期即回到一般缺漏。"""
    out = set()
    for e in (etf_meta_doc or {}).get("etfs", []):
        if e.get("holdings_status") == "pending_disclosure" and _is_valid_iso_date(e.get("listing_date")):
            if 0 <= (today - dt.date.fromisoformat(e["listing_date"])).days <= max_days:
                out.add(e.get("sym"))
    return out


def _load(rel):
    try:
        return json.load(open(os.path.join(DATA, rel), encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ===== Phase C-3：新月份檔優先讀取輔助 =====
def _current_month() -> str:
    """回傳 Asia/Taipei YYYY-MM，供月份檔名稱解析。"""
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m")


def _canonical_key(item: dict) -> str | None:
    """標的識別鍵：統一使用 code || yf，避免不同檔案採不同順序導致錯誤去重。"""
    if not isinstance(item, dict):
        return None
    return item.get("code") or item.get("yf")


def _validate_indices_structure(doc) -> bool:
    """驗證新月份檔結構：根節點為 dict，indices 為 list，且每個元素為 dict。"""
    if not isinstance(doc, dict):
        return False
    indices = doc.get("indices")
    if not isinstance(indices, list):
        return False
    for item in indices:
        if not isinstance(item, dict):
            return False
    return True


def _validate_etfs_structure(doc) -> bool:
    """驗證 ETF 月份檔結構：根節點為 dict，etfs 為 list，且每個元素為 dict。"""
    if not isinstance(doc, dict):
        return False
    etfs = doc.get("etfs")
    if not isinstance(etfs, list):
        return False
    for item in etfs:
        if not isinstance(item, dict):
            return False
    return True


def _validate_macro_structure(doc) -> bool:
    """驗證 Macro 月份檔結構：根節點為 dict，meta 為 dict，data_domain=data_category=正確，macro 為非空 dict。"""
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    if meta.get("data_domain") != "global-market":
        return False
    if meta.get("data_category") != "macro":
        return False
    macro = doc.get("macro")
    if not isinstance(macro, dict):
        return False
    if len(macro) < 1:
        return False
    return True


def _load_latest_macro() -> dict:
    """優先讀取新 Macro 月份檔，失敗則 fallback 到舊 data/indices.json.macro。

    回傳：{"macro": {...}, "_source": "new-monthly" | "fallback" | "missing"}
    新檔無效時（錯誤領域/月份/結構），不視為新資料成功，轉為 fallback。
    """
    month = _current_month()
    macro_file = f"global-market/global-market-macro-{month}.json"

    # 優先讀取新 Macro 月份檔
    try:
        data = _load(macro_file)
        if data is not None and _validate_macro_structure(data):
            # 驗證 meta.month 與讀取月份相符
            meta_month = data.get("meta", {}).get("month")
            if meta_month != month:
                # 月份不符，不視為新資料成功，轉 fallback
                pass
            else:
                return {"macro": data.get("macro", {}), "_source": "new-monthly"}
    except Exception:
        pass

    # Fallback 到舊 indices.json.macro
    try:
        old = _load("indices.json") or {}
        macro = old.get("macro", {})
        if isinstance(macro, dict) and len(macro) > 0:
            return {"macro": macro, "_source": "fallback"}
    except Exception:
        pass

    # 兩者都失敗，回傳空
    return {"macro": {}, "_source": "missing"}


def _validate_etf_month_file(doc, expected_domain: str, expected_month: str) -> bool:
    """驗證 TW/US ETF 月份檔結構。

    檢查：root 為 object，meta 為 object，data_domain 符合預期，
    data_category 為 market，month 相符，market_data 為非空 list，
    record_count 存在且等於實際筆數，無重複識別碼，市場歸屬正確。
    """
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    if meta.get("data_domain") != expected_domain:
        return False
    if meta.get("data_category") != "market":
        return False
    if meta.get("month") != expected_month:
        return False
    market_data = doc.get("market_data")
    if not isinstance(market_data, list):
        return False
    if len(market_data) < 1:
        return False
    # record_count 嚴格驗證
    record_count = meta.get("record_count")
    if record_count is None:
        return False
    if isinstance(record_count, bool) or not isinstance(record_count, int):
        return False
    if record_count != len(market_data):
        return False
    # 無重複識別碼（US ETF 月檔按交易日累積，識別碼為代號＋日期）
    if expected_domain == "us-etf":
        codes = [(_canonical_key(e), e.get("date")) for e in market_data if _canonical_key(e)]
    else:
        codes = [_canonical_key(e) for e in market_data if _canonical_key(e)]
    if len(codes) != len(set(codes)):
        return False
    # 市場歸屬正確
    if expected_domain == "tw-etf":
        for e in market_data:
            yf = e.get("yf", "")
            if not (yf.endswith(".TW") or yf.endswith(".TWO")):
                return False
    elif expected_domain == "us-etf":
        # 月檔涵蓋全部美股 ETF，不限總覽的 7 檔；只排除帶交易所後綴的台灣／國際標的
        for e in market_data:
            yf = e.get("yf")
            if not isinstance(yf, str) or not yf or "." in yf:
                return False
    return True


_US_ETF_OVERVIEW = {"SPY", "IVV", "VOO", "QQQ", "TLT", "GLD", "EEM"}


def _us_etf_overview(doc) -> list:
    """US ETF 月檔中總覽用的 7 檔，各取最新交易日一列（與 data-client.js 一致）。"""
    latest = {}
    for e in _extract_etf_market_data(doc):
        key = _canonical_key(e)
        if key in _US_ETF_OVERVIEW and (key not in latest or (e.get("date") or "") > (latest[key].get("date") or "")):
            latest[key] = e
    return list(latest.values())


def _extract_etf_market_data(doc) -> list:
    """從驗證通過的 ETF 月份檔中提取 market_data。"""
    if not isinstance(doc, dict):
        return []
    return doc.get("market_data", []) or []


def _is_tw_etf_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於台灣 ETF（.TW 或 .TWO 結尾）。"""
    if not isinstance(yf, str) or not yf:
        return False
    return yf.endswith(".TW") or yf.endswith(".TWO")


def _load_latest_indices() -> dict:
    """優先讀取新獨立月份檔（global-market / international-market），
    任一失敗則 fallback 到舊 data/indices.json。

    合併規則（與 data-client.js indices() 一致）：
    - International Market 指數/ETF 優先保留（含 CN/HK/JP/KR/EU 分類）
    - Global Market 僅補充不重疊的項目
    - macro 與未遷移類別（TW/US ETF）保留自舊 indices.json
    """
    month = _current_month()
    new_files = [
        f"global-market/global-market-indices-{month}.json",
        f"international-market/international-indices-{month}.json",
        f"international-market/international-etfs-{month}.json",
    ]

    fetched = {}
    for name in new_files:
        try:
            fetched[name] = _load(name)
        except Exception:
            fetched[name] = None

    # 結構驗證：根節點為 dict，indices/etfs 為 list；不符則視為該檔失敗
    gm = fetched.get(new_files[0])
    intl_idx = fetched.get(new_files[1])
    intl_etf = fetched.get(new_files[2])
    if gm is not None and not _validate_indices_structure(gm):
        gm = None
    if intl_idx is not None and not _validate_indices_structure(intl_idx):
        intl_idx = None
    if intl_etf is not None and not _validate_etfs_structure(intl_etf):
        intl_etf = None

    # 三個新月份檔皆可用時，優先使用新資料
    if gm is not None and intl_idx is not None and intl_etf is not None:
        old = _load("indices.json") or {}

        gm_indices = gm.get("indices", []) or []
        intl_indices = intl_idx.get("indices", []) or []
        intl_etfs = intl_etf.get("etfs", []) or []

        # International Market 指數優先；GM 僅補充不重疊項目（統一 code || yf）
        intl_codes = {_canonical_key(i) for i in intl_indices if _canonical_key(i)}
        gm_only = [i for i in gm_indices if _canonical_key(i) not in intl_codes]
        indices = intl_indices + gm_only

        # International Market ETF 優先；舊 etfs 僅補充不重疊項目（統一 code || yf）
        intl_etf_codes = {_canonical_key(e) for e in intl_etfs if _canonical_key(e)}
        other_etfs = [e for e in (old.get("etfs") or []) if _canonical_key(e) not in intl_etf_codes]

        # P4: TW ETF / US ETF 從新月份檔讀取（獨立驗證，互不影響）
        tw_etf_data = _load(f"tw-etf/tw-etf-market-{month}.json")
        us_etf_data = _load(f"us-etf/us-etf-market-{month}.json")

        tw_etfs = []
        us_etfs = []

        # TW ETF：新檔有效則使用，否則 fallback 到舊資料中的 TW ETF
        if tw_etf_data is not None and _validate_etf_month_file(tw_etf_data, "tw-etf", month):
            tw_etfs = _extract_etf_market_data(tw_etf_data)
        else:
            # Fallback：僅從舊 indices.json 中提取 TW ETF
            old_etfs = old.get("etfs", []) or []
            tw_etfs = [e for e in old_etfs if _is_tw_etf_yf(e.get("yf", ""))]

        # US ETF：新檔有效則使用，否則 fallback 到舊資料中的 US ETF
        if us_etf_data is not None and _validate_etf_month_file(us_etf_data, "us-etf", month):
            us_etfs = _us_etf_overview(us_etf_data)
        else:
            # Fallback：僅從舊 indices.json 中提取 US ETF
            old_etfs = old.get("etfs", []) or []
            us_etfs = [e for e in old_etfs if e.get("yf", "") in _US_ETF_OVERVIEW]

        tw_etf_codes = {_canonical_key(e) for e in tw_etfs if _canonical_key(e)}
        us_etf_codes = {_canonical_key(e) for e in us_etfs if _canonical_key(e)}

        # 從 other_etfs 中移除已在 TW/US ETF 新檔/fallback 中的項目
        other_etfs = [e for e in other_etfs if _canonical_key(e) not in tw_etf_codes and _canonical_key(e) not in us_etf_codes]

        etfs = intl_etfs + tw_etfs + us_etfs + other_etfs

        return {
            "meta": {
                **gm.get("meta", {}),
                "source": "新月份檔優先（global-market / international-market / tw-etf / us-etf）+ indices.json fallback",
                "month": month,
            },
            "indices": indices,
            "etfs": etfs,
            "macro": old.get("macro", {}),
            "unavailable_indices": gm.get("unavailable_indices", []),
        }

    # 任一新資料失敗 → 全部 fallback 到舊 indices.json
    return _load("indices.json") or {}


def _pct(valid, expected):
    if expected is None:
        return None
    if expected <= 0:
        return None
    return round(min(100.0, valid / expected * 100.0), 2)


def snapshot_gap_flags(miss_breakdown):
    """最新快照母體差額的發射判定（第一階段 2026-12-12）。

    回傳 (partial, needs_review)：
    - partial：一般 ETF／個股缺口存在 → 發射 PARTIAL_SNAPSHOT（原行為不變）；
    - needs_review：UNKNOWN_MARKET 差額存在 → 獨立發射 NEEDS_REVIEW（分類待人工核實，
      非行情缺漏；與一般缺口併存時各自獨立登錄）。
    unknown-only 時一般缺口為 0 亦須發射，否則該類標的完全不可見。
    缺鍵／None 以 0 計（fail-safe：資料不完整時不發射、不崩潰）。
    不觸及分母與覆蓋率計算，僅決定是否登錄稽核紀錄。"""
    b = miss_breakdown or {}
    partial = (b.get("etf") or 0) > 0 or (b.get("stock_twse_listed") or 0) > 0
    needs_review = (b.get("unknown_market_otc_etc") or 0) > 0
    return partial, needs_review


def _entry(dataset, market, scope, start, end, expected, actual, valid, missing, invalid=0,
           dup=0, denom_source=None, vstatus=None, extra=None):
    e = {
        "dataset": dataset, "market": market, "scope": scope,
        "start_date": start, "end_date": end,
        "expected_count": expected, "actual_count": actual,
        "valid_count": valid, "missing_count": missing,
        "invalid_count": invalid, "duplicate_count": dup,
        "coverage_pct": _pct(valid, expected),
        "denominator_source": denom_source or "UNKNOWN",
        "verification_status": vstatus or ("VERIFIED" if expected is not None else "UNKNOWN"),
        "audited_at": NOW,
    }
    if extra:
        e.update(extra)
    return e


def _etf_market_maturity(stocks, etf_listing, today=None, latest_closes=None, etf_symbols=None):
    """依共用成熟度契約分類 ETF；override 中尚未進入 stocks.json 的標的亦納入。

    listing_date 優先使用 stocks.json；缺值時回退官方 etf-meta／supplement／override。
    latest_closes 取自最近一份已保存的官方市場快照，僅用於 DATA_FETCH_ERROR 證據。
    """
    latest_closes = latest_closes or {}
    stock_by_sym = {s.get("sym"): s for s in stocks if s.get("sym")}
    symbols = ({s.get("sym") for s in stocks if s.get("security_type") == "etf"}
               | set(etf_symbols or ()))
    states = {}
    for sym in sorted(symbols):
        stock = stock_by_sym.get(sym) or {}
        listing_date = stock.get("listing_date") or etf_listing.get(sym)
        states[sym] = classify_new_listing_market_data(
            listing_date, stock.get("price"), stock.get("price_asof"), today,
            source_close=latest_closes.get(sym),
            trading_status=stock.get("trading_status"))
    return states


def _etf_listing_dates(etf_meta_doc, supplement_doc=None, override_doc=None):
    """合併 ETF 主清單、既有補充來源及暫時分類 override 的上市日；主資料優先。"""
    out = {}
    for row in (etf_meta_doc or {}).get("etfs", []):
        if isinstance(row, dict) and row.get("sym") and row.get("listing_date"):
            out[row["sym"]] = row["listing_date"]
    for doc in (supplement_doc or {}, override_doc or {}):
        for row in doc.get("etfs", []):
            if (isinstance(row, dict) and row.get("sym") and row.get("listing_date")
                    and row["sym"] not in out):
                out[row["sym"]] = row["listing_date"]
    return out


def _etf_universe_symbols(stocks, etf_listing):
    """ETF 母體＝stocks.json 已分類 ETF＋官方上市日登錄（含暫時分類 override）。"""
    current = {s.get("sym") for s in stocks
               if s.get("sym") and s.get("security_type") == "etf"}
    return current | set(etf_listing or {})


def _stock_universe_symbols(stocks, etf_symbols):
    """個股母體排除 ETF，以及 unverified（00 開頭但已不在官方 ETF 清單，例如下櫃 ETF；它們沒有財報）。"""
    etfs = set(etf_symbols or ())
    return {s.get("sym") for s in stocks
            if s.get("sym") and s.get("security_type") not in ("etf", "unverified")
            and s.get("sym") not in etfs}


def _etf_fee_symbols(fee_doc):
    """ETF 費率資料存在性以 tw-etf-fees.json SSOT 為準，不再讀取舊 MoneyDJ 對照 CSV。"""
    funds = (fee_doc or {}).get("funds") or {}
    if not isinstance(funds, dict):
        return set()
    return {sym for sym, row in funds.items() if isinstance(sym, str) and sym and isinstance(row, dict)}


def _official_delisting_dates(doc):
    """讀取具官方來源的退市登錄；欄位、日期、網域及端點均須符合白名單。"""
    if not isinstance(doc, dict) or doc.get("schema_version") != "1.0.0":
        return {}
    securities = doc.get("securities")
    if not isinstance(securities, dict):
        return {}
    out = {}
    for sym, row in securities.items():
        if not isinstance(sym, str) or not _SYM_RE.match(sym) or not isinstance(row, dict):
            continue
        market = row.get("market")
        if market not in ("TWSE", "TPEx") or not _is_valid_iso_date(row.get("delisting_date")):
            continue
        name = row.get("name")
        note = row.get("source_note")
        if not isinstance(name, str) or not name.strip() or not isinstance(note, str) or not note.strip():
            continue
        try:
            u = urlparse(row.get("source_url") or "")
            if (u.scheme != "https" or u.username or u.password or u.port is not None
                    or u.fragment or not u.hostname):
                continue
        except (TypeError, ValueError):
            continue
        path = u.path.rstrip("/")
        if market == "TWSE":
            allowed = (
                (u.hostname == "www.twse.com.tw"
                 and path == "/rwd/en/company/suspendListing"
                 and sorted(u.query.split("&")) == ["response=html"])
                or (u.hostname == "openapi.twse.com.tw"
                    and path == "/v1/company/suspendListingCsvAndHtml"
                    and not u.query)
            )
        else:
            allowed = (
                u.hostname == "www.tpex.org.tw"
                and path.startswith("/storage/eb_data/")
                and path.endswith(".html")
                and not u.query
            )
        if not allowed:
            continue
        out[sym] = row["delisting_date"]
    return out


def _snapshot_symbol_coverage(snap_dates, snap_ids, twse_ld, etf_ld,
                             stock_universe, etf_universe, unknown_market, sym_meta, delisted_dates=None):
    """逐日計算個股/ETF/未知市場覆蓋率；官方退市生效日起停止期待。"""
    unknown_first_seen = {}
    for day in snap_dates:
        for sym in (snap_ids.get(day) or set()) & unknown_market:
            unknown_first_seen.setdefault(sym, day)

    delisted_dates = delisted_dates or {}
    exp_stk, exp_etf = set(), set()
    stats = {"all": [], "stock": [], "etf": []}
    incomplete = []
    for day in snap_dates:
        ids = snap_ids.get(day) or set()
        exp_stk.update({k for k, ld in twse_ld.items() if ld and day >= ld} & stock_universe)
        exp_etf.update({k for k, ld in etf_ld.items() if ld and day >= ld} & etf_universe)
        # stocks.json 只代表目前交易狀態：只在最新快照日排除目前停牌標的，
        # 不得把目前停牌狀態回溯套用到歷史日期，避免低估歷史應有母體。
        current_suspended = ({s for s, meta in sym_meta.items()
                              if meta.get("trading_status") == "suspended"}
                             if day == snap_dates[-1] else set())
        exp_stk.difference_update(current_suspended)
        exp_etf.difference_update(current_suspended)
        exp_unknown = {s for s, first in unknown_first_seen.items()
                       if first and day >= first and s not in current_suspended
                       and (not delisted_dates.get(s) or day < delisted_dates[s])}
        expected_all = exp_stk | exp_etf | exp_unknown
        p_stk = _pct(len(exp_stk & ids), len(exp_stk))
        p_etf = _pct(len(exp_etf & ids), len(exp_etf))
        p_all = _pct(len(expected_all & ids), len(expected_all))
        for key, value in (("stock", p_stk), ("etf", p_etf), ("all", p_all)):
            if value is not None:
                stats[key].append(value)
        if p_all is not None and p_all < 99.0:
            missing_syms = expected_all - ids
            counts = Counter((sym_meta.get(s) or {}).get("security_type") or "UNKNOWN_MARKET"
                             for s in missing_syms)
            incomplete.append({
                "date": day, "expected": len(expected_all), "actual": len(ids),
                "coverage_pct": p_all, "missing_stock": counts.get("stock", 0),
                "missing_etf": counts.get("etf", 0),
                "missing_unknown_market": counts.get("UNKNOWN_MARKET", 0),
                "total_missing": len(missing_syms),
            })
    return stats, incomplete, exp_stk, exp_etf, unknown_first_seen


def audit(mode="full", cutoff_override=None, now=None):
    """稽核模式（Phase 8 稽核自動化）：
    daily   = 最新交易日快照＋欄位＋NAV 新鮮度（增量抽查，跳過 1,450 檔 K 線掃描）
    weekly  = daily＋全 K 線歷史缺口＋ETF 資料集合
    monthly = 完整（全項＋官方來源核對清單）（預設）

    cutoff：人工 --cutoff 優先（validate_cutoff 驗證）；否則 resolve_cutoff 依官方交易日曆
    推導最近已完成批次日。單一 cutoff 契約：coverage/gaps/K 緿 expected/valid/missing 全用此值。"""
    coverage, gaps = [], []

    # ── 基準：交易日曆（官方代理＋交叉驗證）──
    cal_doc = _load("reference/trade-calendar.json") or {}
    cal = (cal_doc.get("tw") or {}).get("trading_days") or []
    cal_us = (cal_doc.get("us") or {}).get("trading_days") or []
    calendar_status = (cal_doc.get("tw") or {}).get("verification_status", "UNKNOWN")
    # ── 統一 cutoff（單一來源契約，2026-12-10 PR #100 動態化）──
    now_dt = now or dt.datetime.now(dt.timezone.utc)
    if cutoff_override is not None:
        cutoff = validate_cutoff(cutoff_override, cal, now_dt)
    else:
        cutoff = resolve_cutoff(now_dt, cal)
    if cutoff is None:
        raise ValueError("交易日曆為空或無已完成資料批次——無法推導預設 cutoff，請以 --cutoff 人工指定")
    listing_doc = _load("reference/listing-dates-twse.json") or {}
    listing = listing_doc.get("stocks") or {}

    # ── 1. 台股每日快照交易日 ──
    snaps = sorted(glob.glob(os.path.join(DATA, "history", "*.json")))
    snap_dates = [dt.datetime.strptime(os.path.basename(p)[:8], "%Y%m%d").date().isoformat() for p in snaps]
    snapset = set(snap_dates)
    # 公告期限：統計截止＝最新快照日（快照集自身的 as-of）；次一交易日若已過公告期限（隔日 06:00 日終批次）
    # 且今日為其後的第一個工作日之後，列為 TAIL 候選缺（candidate，需確認日終批次已跑）。
    if snap_dates:
        # 快照集自身的統計截止（＝最新快照日）——與稽核 cutoff 為不同語意，命名區分避免混淆
        snap_stat_end = max(snap_dates)
        expected_days = [c for c in cal if "2025-08-01" <= c <= snap_stat_end]
        missing_days = sorted(set(expected_days) - snapset)
        coverage.append(_entry(
            "tw-snapshot-days", "TW", "history 每日快照（建置範圍 2025-08-01 起）",
            min(snap_dates), snap_stat_end, len(expected_days), len(snap_dates), len(snap_dates),
            len(missing_days), denom_source=f"reference trade-calendar（{calendar_status}）",
            extra={"missing_dates": missing_days}))
        for d in missing_days:
            gaps.append({"dataset": "tw-snapshot", "market": "TW", "symbol": None,
                         "missing_date": d, "field": "daily_snapshot", "gap_type": "MIDDLE_OR_TAIL",
                         "verification_status": "confirmed", "priority": "P0",
                         "source": "TWSE STOCK_DAY 逐檔月表（實測可行）", "status": "open",
                         "retry_count": 0, "last_attempt": None, "resolved_at": None})

    # ── 1b. 快照標的完整率（P0-3，Phase 8B）：日期覆蓋≠標的完整 ──
    # 逐日使用「當時應有母體」：TWSE 上市個股（官方 listing-dates）、ETF（etf-meta 官方日）、
    # 其餘（上櫃等）＝UNKNOWN_MARKET（官方日不可得 → 以快照全集近似，分母 PARTIALLY_VERIFIED）。
    # 歷史下市/停牌母體無法完整重建 → 覆蓋率最高標 PARTIALLY_VERIFIED，不得標 VERIFIED。
    stocks = (_load("stocks.json") or {}).get("stocks", [])  # 1b 先行使用（K 線段亦複用）
    sym_meta = {s.get("sym"): s for s in stocks if s.get("sym")}
    twse_ld = {k: (v or {}).get("listing_date") for k, v in listing.items() if isinstance(v, dict)}
    etf_ld = _etf_listing_dates(
        _load("etf-meta.json") or {}, _load("etf-supplement.json") or {},
        _load("reference/etf-classification-overrides.json") or {})
    # 官方退市生效日只停止該日及之後的 UNKNOWN_MARKET 期待，不回溯改寫歷史母體。
    delisted_dates = _official_delisting_dates(_load("reference/delisted-securities.json") or {})
    etf_universe = _etf_universe_symbols(stocks, etf_ld)
    stock_universe = _stock_universe_symbols(stocks, etf_universe)
    # 只正規化本次 audit 的記憶體副本；不改寫 stocks.json。
    for _sym in etf_universe:
        if _sym in sym_meta and sym_meta[_sym].get("security_type") != "etf":
            sym_meta[_sym] = {**sym_meta[_sym], "security_type": "etf", "is_etf": True}
    snap_ids = {}
    snap_close = {}  # P0-2（Phase 8B）：K 緿缺日的官方成交證據（快照 close 非 null＝當日有成交）
    for p in snaps:
        d_iso = dt.datetime.strptime(os.path.basename(p)[:8], "%Y%m%d").date().isoformat()
        doc = _load(os.path.relpath(p, DATA)) or {}
        rows = [r for r in doc.get("stocks", []) if isinstance(r, dict)]
        snap_ids[d_iso] = {r.get("stock_id") for r in rows}
        snap_close[d_iso] = {r.get("stock_id"): r.get("close") for r in rows}
    universe_seen = set().union(*snap_ids.values()) if snap_ids else set()
    unknown_market = universe_seen - set(twse_ld) - etf_universe
    # 個股與 ETF 使用獨立分母；UNKNOWN_MARKET 只從首次在快照出現日起納入。
    stats, incomplete, exp_stk, exp_etf, unknown_first_seen = _snapshot_symbol_coverage(
        snap_dates, snap_ids, twse_ld, etf_ld, stock_universe, etf_universe, unknown_market, sym_meta,
        delisted_dates=delisted_dates)
    def _avg(xs):
        return round(sum(xs) / len(xs), 2) if xs else None
    if snap_dates:
        last_d = snap_dates[-1]
        coverage.append(_entry(
            "tw-snapshot-symbol-coverage", "TW", f"快照標的完整率（逐日當時母體，{len(snap_dates)} 日平均）",
            snap_dates[0], last_d, len(snap_dates), len(snap_dates), len(snap_dates), 0,
            denom_source="listing-dates（TWSE 官方）＋etf-meta（官方）＋UNKNOWN_MARKET 近似",
            vstatus="PARTIALLY_VERIFIED",
            extra={"avg_symbol_coverage_pct": _avg(stats["all"]), "min_days_below_99": len(incomplete),
                   "incomplete_days": incomplete[-5:], "unknown_market_count": len(unknown_market)}))
        coverage.append(_entry(
            "tw-snapshot-stock-coverage", "TW", "快照個股完整率（TWSE 官方母體逐日）",
            snap_dates[0], last_d, len(snap_dates), len(snap_dates), len(snap_dates), 0,
            denom_source="listing-dates-twse（官方）", vstatus="VERIFIED",
            extra={"avg_stock_coverage_pct": _avg(stats["stock"])}))
        coverage.append(_entry(
            "tw-snapshot-etf-coverage", "TW", "快照 ETF 完整率（etf-meta 官方母體逐日）",
            snap_dates[0], last_d, len(snap_dates), len(snap_dates), len(snap_dates), 0,
            denom_source="etf-meta.json listing_date", vstatus="VERIFIED",
            extra={"avg_etf_coverage_pct": _avg(stats["etf"])}))
        # 最新快照欄位完整率（快照紀錄內欄位非 null 比例）
        last_rows = [r for r in (_load(os.path.relpath(snaps[-1], DATA)) or {}).get("stocks", []) if isinstance(r, dict)]
        n = len(last_rows)
        fstats = {c: sum(1 for r in last_rows if r.get(c) is not None)
                  for c in ("price", "open", "high", "low", "close", "volume")}
        coverage.append(_entry(
            "tw-snapshot-field-coverage", "TW", "最新快照欄位完整率（行情欄位）",
            last_d, last_d, n * len(fstats), n * len(fstats), sum(fstats.values()),
            n * len(fstats) - sum(fstats.values()),
            denom_source="最新快照 rows", vstatus="VERIFIED", extra={"fields": fstats}))
        # complete_snapshot_rate：標的完整率 ≥99% 的天數比例（母體含 UNKNOWN_MARKET 近似 → 閾值制）
        cdays = sum(1 for d in snap_dates if d not in {x["date"] for x in incomplete})
        coverage.append(_entry(
            "tw-snapshot-complete-rate", "TW", "完整快照天數比例（標的完整率 ≥99%）",
            snap_dates[0], last_d, len(snap_dates), len(snap_dates), cdays, len(snap_dates) - cdays,
            denom_source="同 tw-snapshot-symbol-coverage", vstatus="PARTIALLY_VERIFIED",
            extra={"complete_days": cdays, "incomplete_days_total": len(incomplete)}))
        # 最新快照母體差額分類（P0-3 特查：11-27 的 118 檔性質）
        ids_last = snap_ids[last_d]
        unknown_latest = {s for s, first in unknown_first_seen.items()
                           if first and last_d >= first
                           and (not delisted_dates.get(s) or last_d < delisted_dates[s])}
        miss_last = (exp_stk | exp_etf | unknown_latest) - ids_last
        # 分類用 security_type 單一依據（TWSE listing 清單含 ETF，集合交集會重複計數）
        cat_cnt = Counter(sym_meta.get(s, {}).get("security_type") or "UNKNOWN_MARKET" for s in miss_last)
        miss_breakdown = {
            "stock_twse_listed": cat_cnt.get("stock", 0),
            "etf": cat_cnt.get("etf", 0),
            "unknown_market_otc_etc": cat_cnt.get("UNKNOWN_MARKET", 0),
            "total": len(miss_last),
        }
        coverage[-1]["extra"] = {**(coverage[-1].get("extra") or {}),
                                 "latest_snapshot_gap_breakdown": miss_breakdown}
        _partial, _needs_review = snapshot_gap_flags(miss_breakdown)
        if _partial:
            gaps.append({"dataset": "tw-snapshot", "market": "TW", "symbol": None,
                         "missing_date": last_d, "field": "snapshot_symbols",
                         "gap_type": "PARTIAL_SNAPSHOT", "verification_status": "candidate",
                         "priority": "P1",
                         "source": "已定案（2026-11-29）：118 檔經 MI_INDEX type=00（當日全部證券 41,512 列）逐檔核對全數無行＝官方確認無成交日，跨中信/元大/群益/國泰/富邦/台新等 8+ 家發行商＝低流動性 ETF 常態，非抓取失敗；可由例行 MI_INDEX 班次自然補齊有成交日",
                         "status": "pending_verification",
                         "retry_count": 0, "last_attempt": None, "resolved_at": None,
                         "affected_symbols": miss_breakdown["total"],
                         "breakdown": miss_breakdown})
        if _needs_review:
            # UNKNOWN_MARKET 獨立發射 NEEDS_REVIEW（第一階段 2026-12-12）：分類待人工核實，
            # 非一般行情缺漏；unknown-only 時一般缺口為 0 亦須可見。僅登錄、不刪停任何代號。
            _unknown_syms = sorted(s for s in miss_last
                                   if not (sym_meta.get(s) or {}).get("security_type"))
            gaps.append({"dataset": "tw-snapshot", "market": "TW", "symbol": None,
                         "missing_date": last_d, "field": "snapshot_symbols",
                         "gap_type": "NEEDS_REVIEW", "verification_status": "candidate",
                         "priority": "P2",
                         "source": "最新快照母體差額含 UNKNOWN_MARKET 類別（快照存在但不在 TWSE "
                                   "上市名單／etf-meta 官方母體：OTC／興櫃／待確認或退場待查代號）"
                                   "——非行情缺漏，須人工分類核實（查官方上市／退場名單後另行登錄）"
                                   "；不得自動刪除代號、不得自動恢復歷史期待（第一階段治理 2026-12-12）",
                         "status": "pending_verification",
                         "retry_count": 0, "last_attempt": None, "resolved_at": None,
                         "affected_symbols": miss_breakdown["unknown_market_otc_etc"],
                         "unknown_symbols": _unknown_syms,
                         "breakdown": miss_breakdown})

    # ── 2. 台股 K 線（四類缺口；上市日＝官方 listing-dates 或 etf-meta；無者 UNKNOWN）──
    etf_meta = _load("etf-meta.json") or {}
    etf_supplement = _load("etf-supplement.json") or {}
    etf_classification = _load("reference/etf-classification-overrides.json") or {}
    etf_listing = _etf_listing_dates(etf_meta, etf_supplement, etf_classification)
    stocks_doc = _load("stocks.json") or {}
    stocks = stocks_doc.get("stocks", [])
    suspended = {s.get("sym") for s in stocks if s.get("trading_status") == "suspended"}
    kstat = {"HEAD": 0, "MIDDLE": 0, "TAIL": 0, "FULL_MISSING": 0, "UNTRADED": 0}
    untraded_evidence = {"close_null": 0, "snapshot_absent": 0}  # UNTRADED 證據分級計數
    untraded_by_sym = {}  # 治理補強：sym → {close_null: [dates], snapshot_absent: [dates]}——gaps 逐檔登錄用
    # P0-2（Phase 8B）：逐類收集受影響標的與缺日明細（gaps 不得只報數量）
    ksyms = {"HEAD": {}, "MIDDLE": {}, "TAIL": {}, "FULL_MISSING": {}, "UNTRADED": {}}  # cat → sym → [dates]
    kfiles = sorted(glob.glob(os.path.join(DATA, "kline", "*.json")))
    expected_total = actual_total = missing_total = 0
    unknown_listing = 0
    per_dataset_first = None
    kline_latest = None  # 資料新鮮度獨立檢查用（A6：與 cutoff 的落差另外呈現，不縮短分母）
    for p in kfiles:
        d = _load(os.path.relpath(p, DATA)) or {}
        rows = d.get("rows") or []
        dates = [r[0] for r in rows if r and r[0]]
        sym = os.path.basename(p)[:-5]
        ld = listing.get(sym, {}).get("listing_date") or etf_listing.get(sym)
        if not ld:
            unknown_listing += 1
        # 應有起始日：上市日（官方）與建置起點（2025-08-01）取較晚者——建置決策：不回補建置前
        start = max(ld, BUILD_START) if ld else None
        if start is None:
            # 上市日 UNKNOWN：以首筆有效紀錄近似，標記 APPROX_LISTING
            start = min(dates) if dates else BUILD_START
        exp = [c for c in cal if start <= c <= cutoff and dt.date.fromisoformat(c).weekday() < 5]
        # Phase 8A 對帳修正：valid 只數目標區間內的根——
        # 區間外的歷史根（如 006201 的 2025-08 前資料）不得計入 valid（會虛增覆蓋率）
        valid_set = set(x for x in dates if start <= x <= cutoff)
        miss = sorted(set(exp) - valid_set)
        expected_total += len(exp)
        actual_total += len(valid_set)
        missing_total += len(miss)
        if not dates:
            # 全檔無資料：以「缺日數」計入 FULL_MISSING——對帳單位＝日（與其他分類一致）；
            # 原以檔數計入會使 missing_total 對帳等式在混合情境失效（PR #100 最終輪修正）
            kstat["FULL_MISSING"] += len(miss)
            continue
        first, last = min(dates), max(dates)
        kline_latest = max(kline_latest, last) if kline_latest else last
        for m in miss:
            # P0-2（Phase 8B）官方成交證據分離＋證據分級（2026-12-10 PR #100 審查要求）：
            # UNTRADED 以「該日快照檔存在」為前提，分兩級證據——
            #   close_null＝快照有該標的列且 close=null（明確無成交）；
            #   snapshot_absent＝快照存在但無該標的列（MI_INDEX type=00 語義候選：無成交者不列，
            #   2026-11-29 定案；個別缺席無法區分「無成交」與「快照不完整」，維持 candidate 不升級）。
            # 整日快照檔不存在 → 維持 HEAD/MIDDLE/TAIL 位置分類，不得推論無成交。
            cat, ev = classify_kline_gap_date(m, first, last, snap_close, sym)
            kstat[cat] += 1
            ksyms[cat].setdefault(sym, []).append(m)
            if ev:
                untraded_evidence[ev] += 1
                # 治理補強：UNTRADED 缺日登錄（gaps 逐檔追蹤用）——每個 (sym, date) 只歸一級證據
                untraded_by_sym.setdefault(sym, {"close_null": [], "snapshot_absent": []})[ev].append(m)
            if per_dataset_first is None:
                per_dataset_first = first
    for cat, key in (("HEAD", "backfill-candidate（目標期建置前缺）"), ("MIDDLE", None), ("TAIL", None)):
        if kstat[cat]:
            gaps.append({"dataset": "tw-kline", "market": "TW", "symbol": None,
                         "missing_date": None, "field": f"kline_gap_{cat}",
                         "gap_type": cat, "verification_status": "candidate" if cat == "HEAD" else "confirmed",
                         "priority": {"HEAD": "P3", "MIDDLE": "P0", "TAIL": "P0"}[cat],
                         "source": "TWSE STOCK_DAY 逐檔月表", "status": "open" if cat != "HEAD" else "deferred",
                         "retry_count": 0, "last_attempt": None, "resolved_at": None,
                         "missing_records": kstat[cat],
                         "affected_symbols": len(ksyms[cat]),
                         "symbols": {s: len(ds) if len(ds) > 8 else ds
                                     for s, ds in sorted(ksyms[cat].items())},
                         "note": key})
    # ── UNTRADED 候選登錄（治理補強 2026-12-10 PR #100）：一般標的與停牌標的統一逐檔登錄 ──
    # 一 symbol 一筆（不重複計數；第一階段官方核實段除外）；evidence 分 close_null／
    # snapshot_absent 兩級、日期明細全量保留可追蹤（非僅總數）。
    # 第一階段 2026-12-12：官方逐日核實登錄（reference/official-no-close-verified.json）
    # 覆蓋之日期段改登錄 verified/resolved；未覆蓋段維持 candidate（fail-closed）。
    # 第二輪補強：登錄檔經 schema＋語意驗證（validate_official_registry）——
    # 不存在／損毀／驗證失敗 → 可用集為空（全數維持 candidate）並印出明確錯誤。
    # gaps.json 每輪整份重產——disposition 只能存於登錄檔，禁止手改 gaps.json 標記。
    _off_syms, _off_meta, _off_errors = load_official_registry(
        {s.get("sym") for s in stocks if s.get("sym")})
    for _oe in _off_errors:
        print(f"[audit] ⚠️ 官方核實登錄驗證失敗（該代號維持 candidate）：{_oe}")
    _day_syms, _day_meta, _day_errors = load_official_daily_registry()
    for _oe in _day_errors:
        print(f"[audit] ⚠️ 逐日核對登錄驗證失敗（維持 candidate）：{_oe}")

    def _append_untraded(sym, ev_dates):
        """先扣掉逐日核對已確認的日期，其餘維持 candidate。"""
        _rec = _day_syms.get(sym) or {"no_close": [], "no_row": []}
        _done, _left = split_officially_verified(ev_dates, _rec["no_close"] + _rec["no_row"])
        if any(_done.values()):
            gaps.append(daily_verified_entry(sym, _done, sym in suspended, _rec, _day_meta))
        if any(_left.values()):
            gaps.append(untraded_gap_entry(sym, _left, sym in suspended))
    _fully_verified = set()  # 候選日期全數官方核實之 sym（供 PARTIAL_KLINE disposition 判定）
    for sym, ev_dates in sorted(untraded_by_sym.items()):
        _off = _off_syms.get(sym) or {}
        _vdates = sorted(set(_off.get("zero_trade_dates") or [])
                         | set(_off.get("no_close_dust_dates") or []))
        if _vdates:
            _ver, _rem = split_officially_verified(ev_dates, _vdates)
            if _ver["close_null"] or _ver["snapshot_absent"]:
                gaps.append(untraded_gap_entry(sym, _ver, sym in suspended, official={
                    "verified_at": _off_meta.get("verified_at"), "source": _off_meta.get("source"),
                    "zero_trade_dates": _off.get("zero_trade_dates") or [],
                    "no_close_dust_dates": _off.get("no_close_dust_dates") or []}))
            if _rem["close_null"] or _rem["snapshot_absent"]:
                _append_untraded(sym, _rem)
            else:
                _fully_verified.add(sym)
        else:
            _append_untraded(sym, ev_dates)
    coverage.append(_entry(
        "tw-kline", "TW", f"kline {len(kfiles)} 檔（HEAD/MIDDLE/TAIL/UNTRADED 分類，valid 只數目標區間內）",
        BUILD_START, cutoff, expected_total, actual_total, actual_total,
        missing_total, denom_source="listing-dates-twse（官方上市日）＋建置起點 2025-08-01",
        vstatus="VERIFIED_WITH_APPROX" if unknown_listing else "VERIFIED",
        extra={"gaps_by_category": kstat, "unknown_listing_count": unknown_listing,
               "data_latest": kline_latest, "untraded_evidence": untraded_evidence,
               "reconciliation": kline_reconciliation(kstat, missing_total)}))

    # ── 2b. 資料新鮮度獨立檢查（A6）：資料最新日落後 cutoff → 警告，分母不縮短 ──
    data_latest = max([x for x in (snap_dates[-1] if snap_dates else None, kline_latest) if x],
                      default=None)
    lag_days = _lag_trading_days(cutoff, data_latest, cal) if (cutoff and data_latest) else None
    if lag_days:
        gaps.append({"dataset": "tw-data-freshness", "market": "TW", "symbol": None,
                     "missing_date": None, "field": "data_latest",
                     "gap_type": "DATA_STALE_BEYOND_CUTOFF",
                     "verification_status": "candidate", "priority": "P2",
                     "source": f"最新資料日 {data_latest} 落後 cutoff {cutoff} 共 {lag_days} 個交易日——"
                               "分母維持 cutoff 全區間，缺口獨立呈現不得縮短",
                     "status": "open", "retry_count": 0, "last_attempt": None, "resolved_at": None})
    # ── 2c. 交易日曆過期候選：日曆未涵蓋已過批次期限的工作日（可能假日或日曆待更新）──
    stale = calendar_stale_candidates(now_dt, cal)
    if stale:
        gaps.append({"dataset": "tw-trade-calendar", "market": "TW", "symbol": None,
                     "missing_date": None, "field": "trading_days",
                     "gap_type": "CALENDAR_STALE_CANDIDATE",
                     "verification_status": "candidate", "priority": "P3",
                     "source": f"交易日曆止於 {cal[-1]}；已過批次期限的工作日 {stale} 未涵蓋"
                               "（分母止於日曆末，不虛擬補日——請更新日曆或以 --cutoff 人工指定）",
                     "status": "open", "retry_count": 0, "last_attempt": None, "resolved_at": None,
                     "candidates": stale})

    # ── 3. 台股欄位完整率（個股分母）──
    etf_set = _etf_universe_symbols(stocks, etf_listing)
    stk_syms = _stock_universe_symbols(stocks, etf_set)
    stk = [s for s in stocks if s.get("sym") in stk_syms]
    n_stk = len(stk)
    for col, scope in (("price", "全檔"), ("market_cap", "全檔"), ("pe", "個股"), ("pb", "個股"),
                       ("roe", "個股"), ("div", "個股")):
        pool = stocks if scope == "全檔" else stk
        n = len(pool)
        v = sum(1 for s in pool if s.get(col) is not None)
        coverage.append(_entry(f"tw-stocks-field:{col}", "TW", f"欄位完整率（{scope}口徑）",
                               None, (stocks_doc.get("meta") or {}).get("as_of"),
                               n, n, v, n - v,
                               denom_source="個股總數（ETF 無此數值不計入）" if scope == "個股" else "stocks.json 全檔",
                               vstatus="VERIFIED"))

    # ── 4. 台股 ETF 資料集集合 ──
    # etf_set 已含官方上市日來源與暫時分類 override，與個股母體使用同一分類口徑。
    H = (_load("etf-holdings.json") or {}).get("holdings", {})
    nav = (_load("etf-nav.json") or {}).get("navs", {})
    # 費率資料集存在性以已定案的 SSOT 為準；MoneyDJ CSV 僅供歷史比對，不可作為正式母體。
    fees = _etf_fee_symbols(_load("tw-etf-fees.json"))
    meta_set = {e.get("sym") for e in etf_meta.get("etfs", [])}
    # 共用 data_rules 成熟度契約，避免「預上市／新掛牌尚無行情」被當成 NAV/持股故障。
    # 使用台北日期；listing_date 優先 stocks.json，缺值時回退官方 etf-meta。
    audit_today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    latest_closes = snap_close.get(snap_dates[-1], {}) if snap_dates else {}
    market_maturity = _etf_market_maturity(
        stocks, etf_listing, today=audit_today, latest_closes=latest_closes,
        etf_symbols=etf_set)
    deferred_market = {s for s, state in market_maturity.items()
                       if state in ("PRE_LISTING", "NEW_LISTED_NO_PRICE")}
    awaiting_holdings = pending_disclosure_symbols(etf_meta, audit_today)
    review_market = {s for s, state in market_maturity.items() if state == "NEEDS_REVIEW"}
    for name, ds in (("etf-meta", meta_set), ("etf-holdings", set(H)), ("etf-nav", set(nav)), ("etf-fees", fees)):
        # 僅 NAV／持股屬市場資料；meta／費率缺漏仍照常稽核，不因新掛牌而豁免。
        applicable = (etf_set - deferred_market - review_market
                      if name in ("etf-holdings", "etf-nav") else etf_set)
        missing_syms = sorted(s for s in (applicable - ds) if s)
        deferred_missing = sorted(s for s in ((etf_set & deferred_market) - ds)
                                  if name in ("etf-holdings", "etf-nav"))
        review_missing = sorted(s for s in ((etf_set & review_market) - ds)
                                if name in ("etf-holdings", "etf-nav"))
        coverage.append(_entry(f"tw-{name}", "TW",
                               f"ETF 母體 {len(etf_set)} 檔集合比對（本站母體＝stocks.json security_type=etf，動態；"
                               f"各資料集實收 {len(ds)}；etf-meta 抓取範圍為投資篩選器端點，結構性不含 U 尾期貨 ETF）",
                               None, None, len(applicable), len(ds), len(applicable & ds),
                               len(missing_syms), 0, max(0, len(ds) - len(etf_set & ds)),
                               denom_source=("stocks.json security_type=etf；NAV/持股分母排除 PRE_LISTING 與 "
                                             "NEW_LISTED_NO_PRICE（掛牌後 5 日內且無有效行情）及無證據的 NEEDS_REVIEW"
                                             if name in ("etf-holdings", "etf-nav") else
                                             "stocks.json security_type=etf（動態母體，2026-12-05 起不再寫死 362/364）"),
                               vstatus=("PARTIALLY_VERIFIED" if review_missing else "VERIFIED")
                               if name in ("etf-holdings", "etf-nav") else "VERIFIED",
                               extra={"missing_codes": missing_syms,
                                      "deferred_codes": deferred_missing,
                                      "review_codes": review_missing,
                                      "deferred_present_codes": sorted((etf_set & deferred_market) & ds)
                                      if name in ("etf-holdings", "etf-nav") else [],
                                      "extra_codes": sorted(ds - etf_set)}))
        for sym in missing_syms:
            if sym in suspended:
                # 2026-12-05（P0.3）：停牌標的缺 NAV/持股屬「非抓取失敗」——保留缺值、不補造；
                # 恢復交易後由例行 MIS 管線自然回補（實例 0053：2026-12-01 起停牌、2026-12-08 換發）。
                gaps.append({"dataset": name, "market": "TW", "symbol": sym, "missing_date": None,
                             "field": name, "gap_type": "SUSPENDED_NOT_APPLICABLE",
                             "verification_status": "confirmed", "priority": "P3",
                             "source": "suspended 標的（trading_status=suspended）；停牌期間官方無行情/淨值，"
                                       "恢復交易後 MIS 自然回補，不得以市價或推測值填充",
                             "status": "suspended", "retry_count": 0,
                             "last_attempt": None, "resolved_at": None})
                continue
            if name == "etf-holdings" and sym in awaiting_holdings:
                gaps.append({"dataset": name, "market": "TW", "symbol": sym, "missing_date": None,
                             "field": name, "gap_type": "PENDING_DISCLOSURE",
                             "verification_status": "confirmed", "priority": "P3",
                             "source": f"新上市 ETF，投信尚未揭露首次持股；上市滿 {PENDING_DISCLOSURE_DAYS} 天仍無資料才列為缺漏",
                             "status": "deferred", "retry_count": 0,
                             "last_attempt": None, "resolved_at": None})
                continue
            gaps.append({"dataset": name, "market": "TW", "symbol": sym, "missing_date": None,
                         "field": name, "gap_type": "MISSING_DATASET_ENTRY",
                         "verification_status": "confirmed", "priority": "P2",
                         "source": "官方發行商或既有管線重跑", "status": "open",
                         "retry_count": 0, "last_attempt": None, "resolved_at": None})
    # NAV 新鮮度（record_date）
    rds = Counter(str(v.get("record_date"))[:10] for v in nav.values() if isinstance(v, dict))
    coverage.append(_entry("tw-etf-nav-freshness", "TW", "NAV record_date 分布（最新）",
                           None, None, len(nav), len(nav), sum(v for k, v in rds.items() if k >= "2026-11-20"),
                           len(nav) - sum(v for k, v in rds.items() if k >= "2026-11-20"),
                           denom_source="etf-nav.json record_date", vstatus="VERIFIED",
                           extra={"record_date_top": rds.most_common(3)}))

    # ── 4a-2. U 尾期貨 ETF K 線根數一致性（2026-12-05 P2 新增）──
    # 同建置窗口（BUILD_START 起）六檔根數應相近；異常偏低者可能為低流動性無成交日
    # （2026-11-29 定案方法論：MI_INDEX type=00 逐日核實）或母庫覆蓋缺失——
    # 僅登錄 candidate gap，本階段禁止重寫行情（PR #32 驗收結果不得覆寫）。
    _u6_syms = ("00635U", "00642U", "00682U", "00693U", "00738U", "00763U")
    _u6_counts = {}
    for _sym in _u6_syms:
        _p = os.path.join(DATA, "kline", f"{_sym}.json")
        if os.path.exists(_p):
            try:
                _u6_counts[_sym] = len(json.load(open(_p, encoding="utf-8")).get("rows", []))
            except (OSError, ValueError):
                pass
    if _u6_counts and max(_u6_counts.values()) - min(_u6_counts.values()) >= 20:
        _lo = min(_u6_counts, key=lambda k: _u6_counts[k])
        _pk = {"dataset": "tw-kline", "market": "TW", "symbol": _lo,
               "missing_date": None, "field": "kline",
               "gap_type": "PARTIAL_KLINE_CANDIDATE",
               "verification_status": "candidate", "priority": "P3",
               "source": f"六檔 U 尾 K 線根數不一致（{_u6_counts}）；可能為低流動性無成交日"
                         f"（11-29 定案方法論）或母庫覆蓋缺失，需以 MI_INDEX type=00 逐日核實後定性；"
                         f"本階段禁止重寫行情，僅登錄待驗",
               "status": "pending_verification", "retry_count": 0,
               "last_attempt": None, "resolved_at": None}
        if _lo in _fully_verified:
            # 根數落差已由官方逐日核實解釋（候選缺日全數無官方收盤價）→ 定性為已核實，
            # 非母庫覆蓋缺失；不回補價格、不改寫歷史 K 線（第一階段 2026-12-12）。
            # 未全覆蓋者維持 candidate（fail-closed）。
            _pk["verification_status"] = "verified"
            _pk["status"] = "resolved"
            _pk["resolved_at"] = _off_meta.get("verified_at")
            _pk["source"] = (f"六檔 U 尾 K 線根數不一致（{_u6_counts}）已定性：{_lo} 候選缺日全數經"
                             f"官方逐日核實無收盤價（{_off_meta.get('source')}，登錄 "
                             f"{_off_meta.get('verified_at')}，"
                             f"data/reference/official-no-close-verified.json），"
                             f"屬低流動性無成交常態，非母庫覆蓋缺失；不回補價格、不改寫歷史 K 線")
            _pk["official_verification"] = {"source": _off_meta.get("source"),
                                            "verified_at": _off_meta.get("verified_at")}
        gaps.append(_pk)

    # ── 4b. 台股官方財報（financial/dividend 對個股母體）──
    fund = _load("official-fundamentals.json") or {}
    fin = set((fund.get("financial") or {}).keys())
    div = set((fund.get("dividend") or {}).keys())
    stk_syms = _stock_universe_symbols(stocks, etf_set)
    coverage.append(_entry("tw-official-fundamentals:financial", "TW", "官方財報（2026Q3，MOPS 彙總表）",
                           None, (fund.get("meta") or {}).get("financial_period"),
                           len(stk_syms), len(fin), len(stk_syms & fin), len(stk_syms - fin),
                           denom_source="stocks.json 個股母體", vstatus="PARTIALLY_VERIFIED",
                           extra={"missing_codes": sorted(stk_syms - fin)}))
    for sym in sorted(stk_syms - fin):
        gaps.append({"dataset": "official-fundamentals", "market": "TW", "symbol": sym, "missing_date": None,
                     "field": "financial", "gap_type": "MISSING",
                     "verification_status": "confirmed", "priority": "P1",
                     "source": "MOPS 金融業彙總表（t163sb05/06/07 皆不含金控母公司且舊 API 被 WAF 擋——來源待定位：公開資訊觀測站金融業下載檔）",
                     "status": "open", "retry_count": 0, "last_attempt": None, "resolved_at": None})

    # ── 5. 美股 ──
    us = _load("us/us-stocks.json") or {}
    us_stocks = us.get("stocks", [])
    ue = _load("us/us-etfs.json") or {}
    ed = _load("us/us-edgar.json") or {}
    eds = ed.get("stocks") if isinstance(ed.get("stocks"), (list, dict)) else ed.get("data")
    ed_keys = set(eds.keys() if isinstance(eds, dict) else [x.get("sym") for x in eds if isinstance(x, dict)]) if eds else set()
    us_all_syms = {s.get("sym") for s in us_stocks}
    us_delisted = verified_delisted_symbols(
        _load("reference/us-delisted-securities.json") or {}, market="US")
    us_syms = us_all_syms - us_delisted
    coverage.append(_entry("us-stocks", "US", "美股個股", None, (us.get("meta") or {}).get("as_of"),
                           len(us_stocks), len(us_stocks), len(us_all_syms), 0, 0,
                           len(us_stocks) - len(us_all_syms), denom_source="us-stocks.json", vstatus="VERIFIED"))
    coverage.append(_entry("us-etfs", "US", "美股 ETF", None, (ue.get("meta") or {}).get("as_of"),
                           len(ue.get("etfs", [])), len(ue.get("etfs", [])), len(ue.get("etfs", [])), 0,
                           denom_source="us-etfs.json", vstatus="VERIFIED"))
    ed_active_keys = ed_keys - us_delisted
    cov_ed = _entry("us-edgar", "US", "SEC EDGAR 財報評分", None, None, len(us_syms),
                    len(ed_active_keys), len(us_syms & ed_active_keys), len(us_syms - ed_active_keys),
                    denom_source="us-stocks.json 母體－SEC 官方退市登錄",
                    vstatus="VERIFIED" if not (us_syms - ed_active_keys) else "PARTIAL",
                    extra={"not_applicable_codes": sorted(us_all_syms & us_delisted)})
    coverage.append(cov_ed)
    for sym in sorted(us_syms - ed_active_keys):
        gaps.append({"dataset": "us-edgar", "market": "US", "symbol": sym, "missing_date": None,
                     "field": "edgar_scores", "gap_type": "MISSING",
                     "verification_status": "candidate", "priority": "P2",
                     "source": "sec-edgar-fundamentals 重跑", "status": "open",
                     "retry_count": 0, "last_attempt": None, "resolved_at": None})

    # ── 6. 全球指數 ──
    idx = _load_latest_indices() or {}
    idx_rows = idx.get("indices", [])
    none_close = [x.get("yf") for x in idx_rows if x.get("close") is None]
    coverage.append(_entry("global-indices", "GLOBAL", "全球指數收盤", None, (idx.get("meta") or {}).get("as_of"),
                           len(idx_rows), len(idx_rows), len(idx_rows) - len(none_close), len(none_close),
                           denom_source="indices-config.json", vstatus="VERIFIED" if not none_close else "PARTIAL",
                           extra={"missing_symbols": none_close}))
    for yf_sym in none_close:
        gaps.append({"dataset": "global-indices", "market": "GLOBAL", "symbol": yf_sym, "missing_date": None,
                     "field": "close", "gap_type": "SOURCE_UNAVAILABLE",
                     "verification_status": "confirmed", "priority": "P2",
                     "source": "TWSE BFIAMU（台股類指數✓實測）/恒生官網/JPX 官網", "status": "open",
                     "retry_count": 0, "last_attempt": None, "resolved_at": None})

    # ── 輸出 ──
    cov_doc = {"schema_version": SCHEMA, "audited_at": NOW, "audit_cutoff": cutoff,
               "calendar_source": f"reference/trade-calendar.json（{calendar_status}）",
               "coverage": coverage}
    gaps_doc = {"schema_version": SCHEMA, "generated_at": NOW, "audit_cutoff": cutoff,
                "note": "candidate=待確認（停牌/無成交/待官方對照）；confirmed=已確認缺失；回補後須重新驗證才能標 resolved",
                "gaps": gaps}
    for rel, doc in (("coverage.json", cov_doc), ("gaps.json", gaps_doc)):
        p = os.path.join(DATA, rel)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    # 模式過濾（Phase 8 稽核自動化）：daily=快照＋欄位＋NAV 新鮮度（增量抽查）；
    # weekly=daily＋K 線＋ETF 資料集；monthly=full＋來源核對。掃描一律完整執行（1,450 檔 IO 僅數秒）。
    if mode == "daily":
        keep = ("tw-snapshot-days", "tw-snapshot-symbol-coverage", "tw-snapshot-complete-rate",
                "tw-etf-nav-freshness")
        coverage = [e for e in coverage if e["dataset"] in keep or e["dataset"].startswith("tw-stocks-field")]
        gaps = [g for g in gaps if g["dataset"] in ("tw-snapshot", "etf-holdings") or g.get("priority") == "P0"]
    elif mode == "weekly":
        keep = ("tw-snapshot-days", "tw-snapshot-symbol-coverage", "tw-snapshot-stock-coverage",
                "tw-snapshot-etf-coverage", "tw-snapshot-field-coverage", "tw-snapshot-complete-rate",
                "tw-kline", "tw-etf-meta", "tw-etf-holdings", "tw-etf-nav",
                "tw-etf-fees", "tw-etf-nav-freshness", "tw-stocks-field:price", "tw-stocks-field:pe")
        coverage = [e for e in coverage if e["dataset"] in keep]
    print(f"[{mode}] coverage.json: {len(coverage)} 條目｜gaps.json: {len(gaps)} 條目（audit_cutoff={cutoff}）")
    # 容量預警（Phase 10.2）：stocks.json 既有 1,330KB 品質限制（Bytes 口徑）——
    # 85% 預警 / 95% 警告 / 100% 滿。利用既有稽核輸出，不新增監控腳本。
    # 變數用 _cap_* 前綴，避免與本函式上方既有 _pct 本地變數衝突（Python 函式級作用域）。
    _cap_bytes = os.path.getsize(os.path.join(DATA, "stocks.json"))
    _cap_limit = 1330 * 1024
    _cap_pct = _cap_bytes * 100 // _cap_limit
    _cap_level = ("100% 滿（超限，必須瘦身）" if _cap_bytes >= _cap_limit else
                  "95% 警告（接近上限）" if _cap_bytes >= _cap_limit * 95 // 100 else
                  "85% 預警" if _cap_bytes >= _cap_limit * 85 // 100 else "正常")
    print(f"[{mode}] stocks.json 容量: {_cap_bytes:,}B / {_cap_limit:,}B（{_cap_pct}%）——{_cap_level}")
    return cov_doc, gaps_doc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="資料庫覆蓋率稽核（唯讀）")
    ap.add_argument("--mode", choices=["daily", "weekly", "monthly", "full"], default="full")
    ap.add_argument("--cutoff", default=None,
                    help="人工指定稽核截止日 YYYY-MM-DD（預設：依官方交易日曆推導最近已完成批次日；"
                         "無效日期明確報錯，不靜默 fallback）")
    a = ap.parse_args()
    try:
        audit(mode=a.mode, cutoff_override=a.cutoff)
    except ValueError as exc:
        print(f"[audit] {exc}", file=sys.stderr)
        sys.exit(2)

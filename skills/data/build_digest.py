#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_digest.py — 每日市場摘要 + RSS Feed 產生器

設計原則（遵循本專案架構憲法）：
  - 靜態優先：只讀既有的 data/stocks.json / data/indices.json / data/industry.json，
    不呼叫任何外部 API，不需要網路。
  - 零密鑰：完全不需要任何 API key 或第三方服務。
  - Fork First：純 Python stdlib（json / datetime / os / glob / xml escape），
    不需要 pip install 任何套件。
  - 低維護：RSS 每次執行都從 data/digest/ 的月份檔「重新完整產生」，而不是對舊的
    rss.xml 做增量修改，避免累積性的 XML 損毀風險；舊摘要只保留最近 30 篇。

用法：
  python skills/data/build_digest.py

輸出：
  data/digest/digest-{YYYY-MM}.json   每日摘要月份檔，digests 以 YYYYMMDD 為鍵（digest 頁與 RSS 使用）
  rss.xml                       repo 根目錄，GitHub Pages 直接可訂閱
"""
import json
import os
import glob
import hashlib
import math
import sys
from datetime import datetime, timezone, timedelta
from xml.sax.saxutils import escape as xml_escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_months  # noqa: E402
from data_rules import atomic_write_json  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, 'data')
DIGEST_DIR = os.path.join(DATA_DIR, 'digest')
RSS_PATH = os.path.join(ROOT, 'rss.xml')
SITE_URL = 'https://evanhsia-git.github.io/mklab-stock/'
MAX_RSS_ITEMS = 30


def load_json(path):
    full = os.path.join(DATA_DIR, path)
    if not os.path.exists(full):
        print(f'[build_digest] 找不到 {path}，略過相關區塊')
        return None
    with open(full, encoding='utf-8') as f:
        return json.load(f)


# ===== Phase C-3：新月份檔優先讀取輔助 =====
def _current_month() -> str:
    """回傳 Asia/Taipei YYYY-MM，供月份檔名稱解析。"""
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m")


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
    """讀取 macro＋alternatives 月檔最新值，缺漏時由舊 indices.json.macro 補上。

    回傳：{"macro": {...}, "_source": "new-monthly" | "fallback" | "missing"}
    """
    return market_months.read_macro(load_json, _current_month())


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
    core = market_months.read_core(load_json, month)

    # 三類新月份檔皆可用時，優先使用新資料
    if core is not None:
        old = load_json("indices.json") or {}
        indices, intl_etfs = core["indices"], core["etfs"]

        # International Market ETF 優先；舊 etfs 僅補充不重疊項目（統一 code || yf）
        intl_etf_codes = {_canonical_key(e) for e in intl_etfs if _canonical_key(e)}
        other_etfs = [e for e in (old.get("etfs") or []) if _canonical_key(e) not in intl_etf_codes]

        # P4: TW ETF / US ETF 從新月份檔讀取（獨立驗證，互不影響）
        tw_etf_data = market_months.try_expand_rows(load_json(f"tw-etf/tw-etf-market-{month}.json"))
        us_etf_data = market_months.try_expand_rows(load_json(f"us-etf/us-etf-market-{month}.json"))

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
                **core["meta"],
                "source": "新月份檔優先（global-market / international-market / tw-etf / us-etf）+ indices.json fallback",
                "month": month,
            },
            "indices": indices,
            "etfs": etfs,
            "macro": old.get("macro", {}),
            "unavailable_indices": core["unavailable_indices"],
        }

    # 任一新資料失敗 → 全部 fallback 到舊 indices.json
    return load_json("indices.json") or {}


# 綜合評分公式的唯一來源：data/scoring-config.json
# 前端 index.html 的 computeScore() 與 mklab-stock-help.html 的說明表都必須跟這份一致
# （由 tests/test_known_errors.py 的「評分設定單一來源」檢查把關）。
SCORE_CFG = json.load(open(os.path.join(DATA_DIR, 'scoring-config.json'), encoding='utf-8'))


def effective_fundamentals(s):
    """回傳與前端 data-client.js 相同口徑的財報欄位（官方累計年化優先）。
    - ROE/ROA：有 roe_off/roa_off 者以官方值覆蓋
    - EPS：只用官方年化 eps_off；沒有官方值時為 None（舊版殘留的 eps 是過期值，不可用）"""
    e = dict(s)
    if s.get('roe_off') is not None:
        e['roe'] = s['roe_off']
    if s.get('roa_off') is not None:
        e['roa'] = s['roa_off']
    e['eps'] = s.get('eps_off')
    return e


def compute_score(s):
    """依 data/scoring-config.json 計算綜合評分；任一欄位缺漏則不計分。"""
    vals = {}
    for c in SCORE_CFG['components']:
        v = s.get(c['key'])
        if v is None:
            return None
        vals[c['key']] = v
    score = 0.0
    for c in SCORE_CFG['components']:
        v = vals[c['key']]
        x = (c['base'] - v) if c.get('direction') == 'low' else (v - c['base'])
        score += min(c['max'], x * c['coef'])
    if SCORE_CFG.get('min_zero', True):
        score = max(0.0, score)
    return round(score, SCORE_CFG.get('round_decimals', 1))



def _market_summary_from_twii(twii, digest_date):
    """Digest 只接受同日、TWSE 官方已定稿且數值有效的 TAIEX。"""
    if not isinstance(twii, dict):
        return None
    close = twii.get("close")
    chg_pct = twii.get("chg_pct")
    if (twii.get("finalized") is not True
            or twii.get("source") != "TWSE MI_INDEX"
            or str(twii.get("as_of") or "")[:10] != str(digest_date)[:10]
            or isinstance(close, bool) or not isinstance(close, (int, float))
            or not math.isfinite(close) or close <= 0
            or isinstance(chg_pct, bool) or not isinstance(chg_pct, (int, float))
            or not math.isfinite(chg_pct)):
        return None
    return {
        "name": twii.get("name") or "加權股價指數 (TAIEX)",
        "close": close,
        "chg_pct": chg_pct,
        "as_of": str(twii["as_of"])[:10],
        "source": "TWSE MI_INDEX",
        "finalized": True,
    }


def _source_provenance(indices_path=None, indices_data=None):
    """記錄 Digest 實際讀取的 indices.json 位元組雜湊與 TAIEX 定稿欄位。"""
    if indices_path is None:
        indices_path = os.path.join(DATA_DIR, "indices.json")
    try:
        with open(indices_path, "rb") as _f:
            raw = _f.read()
        sha256 = hashlib.sha256(raw).hexdigest()
    except OSError:
        sha256 = None
    if indices_data is None:
        indices_data = load_json("indices.json")
    rows = (indices_data or {}).get("indices") or []
    twii = next((r for r in rows if isinstance(r, dict) and r.get("yf") == "^TWII"), None)
    meta = (indices_data or {}).get("meta") or {}
    return {
        "indices_sha256": sha256,
        "indices_meta_as_of": meta.get("as_of"),
        "taiex_as_of": twii.get("as_of") if twii else None,
        "taiex_source": twii.get("source") if twii else None,
        "taiex_finalized": twii.get("finalized") is True if twii else False,
    }


def build_digest():
    stocks_data = load_json('stocks.json')
    indices_data = _load_latest_indices()
    industry_data = load_json('industry.json')

    stocks = (stocks_data or {}).get('stocks', [])
    as_of = (stocks_data or {}).get('meta', {}).get('as_of') or datetime.now().strftime('%Y-%m-%d')

    # 漲幅 / 跌幅前 5 大（排除 ETF、排除缺漲跌資料）
    # 只算一般股票（security_type=stock）；排除 ETF、DR、特別股、權證等其他證券，並套用與前端相同的財報口徑
    real_stocks = [effective_fundamentals(s) for s in stocks if s.get('security_type') == 'stock' and s.get('chg') is not None]
    top_gainers = sorted(real_stocks, key=lambda s: s['chg'], reverse=True)[:5]
    top_losers = sorted(real_stocks, key=lambda s: s['chg'])[:5]

    # 綜合評分 TOP10
    scored = []
    for s in real_stocks:
        sc = compute_score(s)
        if sc is not None and sc > 0:
            scored.append({**s, 'score': sc})
    top_score = sorted(scored, key=lambda s: s['score'], reverse=True)[:10]

    # 大盤摘要：日期相同仍不足以證明已收盤；只接受 fetch_data.py 附上的 TWSE 定稿證據。
    market_summary = None
    if indices_data and isinstance(indices_data.get('indices'), list):
        twii = next((i for i in indices_data['indices'] if i.get('yf') == '^TWII'), None)
        market_summary = _market_summary_from_twii(twii, as_of)

    # 產業表現前 3 / 後 3
    ind_top, ind_bottom = [], []
    if industry_data and isinstance(industry_data.get('industry'), list):
        inds = sorted(industry_data['industry'], key=lambda i: (i.get('chg') if i.get('chg') is not None else 0), reverse=True)
        ind_top = inds[:3]
        ind_bottom = inds[-3:][::-1]

    digest = {
        'date': as_of,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'market': market_summary,
        'source_provenance': _source_provenance(indices_data=indices_data),
        'top_gainers': [{'sym': s['sym'], 'name': s.get('name'), 'chg': s['chg']} for s in top_gainers],
        'top_losers': [{'sym': s['sym'], 'name': s.get('name'), 'chg': s['chg']} for s in top_losers],
        'top_score': [{'sym': s['sym'], 'name': s.get('name'), 'score': s['score']} for s in top_score],
        'industry_top': [{'nm': i['nm'], 'chg': i.get('chg')} for i in ind_top],
        'industry_bottom': [{'nm': i['nm'], 'chg': i.get('chg')} for i in ind_bottom],
    }
    return digest


def month_path(date):
    """某日（YYYY-MM-DD 或 YYYYMMDD）摘要所在的月份檔路徑。"""
    key = str(date).replace('-', '')
    return os.path.join(DIGEST_DIR, f'digest-{key[:4]}-{key[4:6]}.json')


def load_month(path):
    """讀取月份檔；不存在回傳空白月份。

    檔案損壞或結構不符時直接拋出，不當成空白：一個檔案存放整個月，
    若照常寫回會清掉當月其他日期的摘要。
    """
    if not os.path.exists(path):
        return {'schema_version': '1.0.0', 'month': os.path.basename(path)[7:14], 'digests': {}}
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get('digests'), dict):
        raise ValueError(f'摘要月份檔結構不符：{path}')
    return doc


def save_digest(digest):
    key = digest['date'].replace('-', '')
    path = month_path(key)
    month_doc = load_month(path)
    _old = month_doc['digests'].get(key)
    # 同一 Digest 日期重跑時，來源暫時失敗不得清空既有有效 market。
    # 已核驗值原樣保留；舊版未帶定稿證據的有效值也保留原數值，但明確降為未核驗，
    # 不跨日期補值、不把舊版資料升級成官方 finalized。
    if digest.get("market") is None and _old is not None:
        try:
            _old_market = _old.get("market")
            _close = _old_market.get("close") if isinstance(_old_market, dict) else None
            _chg = _old_market.get("chg_pct") if isinstance(_old_market, dict) else None
            _old_as_of = _old_market.get("as_of") if isinstance(_old_market, dict) else None
            _same_market_date = (not _old_as_of
                                 or str(_old_as_of)[:10] == str(digest.get("date"))[:10])
            _valid_old = (
                isinstance(_close, (int, float)) and not isinstance(_close, bool)
                and math.isfinite(_close) and _close > 0
                and isinstance(_chg, (int, float)) and not isinstance(_chg, bool)
                and math.isfinite(_chg)
                and _same_market_date
            )
            if _old.get("date") == digest.get("date") and _valid_old:
                if _market_summary_from_twii(_old_market, digest.get("date")):
                    digest["market"] = _old_market
                    print("[build_digest] 官方來源暫不可用：保留同日既有已核驗 market")
                else:
                    _legacy = dict(_old_market)
                    _legacy.setdefault("as_of", digest.get("date"))
                    _legacy.setdefault("source", "legacy-preserved-unverified")
                    _legacy["finalized"] = False
                    _legacy["verification"] = "legacy-preserved-unverified"
                    digest["market"] = _legacy
                    print("[build_digest] 官方來源暫不可用：保留同日既有 market（標記未重新核驗）")
        except (ValueError, TypeError, AttributeError):
            pass
    # 無論 market 是本次新建或沿用舊值，provenance 的 TAIEX 欄位
    # 都必須描述最終寫入的 market；indices SHA/meta 仍保留本次讀取證據。
    _provenance = digest.get("source_provenance")
    _final_market = digest.get("market")
    if isinstance(_provenance, dict):
        _provenance["taiex_as_of"] = _final_market.get("as_of") if isinstance(_final_market, dict) else None
        _provenance["taiex_source"] = _final_market.get("source") if isinstance(_final_market, dict) else None
        _provenance["taiex_finalized"] = _final_market.get("finalized") is True if isinstance(_final_market, dict) else False
    month_doc['digests'][key] = digest
    month_doc['digests'] = dict(sorted(month_doc['digests'].items()))
    atomic_write_json(path, month_doc, compact=False)
    print(f'[build_digest] 已寫入 {path}（{key}）')
    return path


def digest_to_text(d):
    lines = []
    if d.get('market'):
        m = d['market']
        chg = m.get('chg_pct')
        arrow = '📈' if (chg or 0) >= 0 else '📉'
        lines.append(f"{arrow} {m.get('name','大盤')} {m.get('close','-')}（{'+' if (chg or 0) >= 0 else ''}{chg}%）")
    if d.get('top_gainers'):
        lines.append('漲幅前5：' + '、'.join(f"{s['sym']}{s.get('name','')} +{s['chg']}%" for s in d['top_gainers']))
    if d.get('top_losers'):
        lines.append('跌幅前5：' + '、'.join(f"{s['sym']}{s.get('name','')} {s['chg']}%" for s in d['top_losers']))
    if d.get('industry_top'):
        lines.append('產業領漲：' + '、'.join(f"{i['nm']} +{i.get('chg')}%" for i in d['industry_top']))
    if d.get('top_score'):
        lines.append('綜合評分TOP：' + '、'.join(f"{s['sym']}{s.get('name','')}({s['score']})" for s in d['top_score'][:5]))
    return '\n'.join(lines) if lines else '今日無足夠資料產生摘要。'


def _official_digests():
    """只回傳鍵與內容日期一致、具有效生成時間的正式摘要，新到舊排序。"""
    valid = []
    for fp in glob.glob(os.path.join(DIGEST_DIR, 'digest-[0-9][0-9][0-9][0-9]-[0-9][0-9].json')):
        for key, d in load_month(fp)['digests'].items():
            try:
                key_date = datetime.strptime(key, '%Y%m%d').date()
                digest_date = datetime.strptime(str(d.get('date') or ''), '%Y-%m-%d').date()
                generated_at = d.get('generated_at')
                if digest_date != key_date or month_path(key) != fp or not isinstance(generated_at, str):
                    continue
                datetime.fromisoformat(generated_at.replace('Z', '+00:00'))
            except (ValueError, TypeError, AttributeError):
                continue  # 單筆日期不符或格式錯誤不得污染整份索引／RSS
            valid.append((key, d))
    return sorted(valid, key=lambda item: item[0], reverse=True)


def build_rss():
    """只從有效正式日期摘要產生 RSS，排除日期不符的項目。"""
    records = _official_digests()[:MAX_RSS_ITEMS]
    items = []
    for date_key, d in records:
        title = f"mklab-stock 每日摘要 {d['date']}"
        desc = digest_to_text(d).replace('\n', ' / ')
        link = f"{SITE_URL}mklab-stock-digest.html?date={date_key}"
        pub_date = datetime.fromisoformat(d['generated_at'].replace('Z', '+00:00')).strftime('%a, %d %b %Y %H:%M:%S %z')
        items.append(f"""    <item>
      <title>{xml_escape(title)}</title>
      <link>{xml_escape(link)}</link>
      <guid isPermaLink="false">mklab-stock-digest-{d['date']}</guid>
      <pubDate>{pub_date}</pubDate>
      <description>{xml_escape(desc)}</description>
    </item>""")

    now_str = datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S %z')
    rss = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>mklab-stock 每日市場摘要</title>
    <link>{xml_escape(SITE_URL)}</link>
    <description>台股每日收盤摘要：大盤、漲跌幅前5大、產業動態、綜合評分 TOP10（僅供研究參考，非投資建議）</description>
    <language>zh-tw</language>
    <lastBuildDate>{now_str}</lastBuildDate>
{chr(10).join(items)}
  </channel>
</rss>
"""
    with open(RSS_PATH, 'w', encoding='utf-8') as f:
        f.write(rss)
    print(f'[build_digest] 已寫入 {RSS_PATH}（{len(items)} 篇）')


def build_index():
    """建立最近 60 筆有效正式摘要索引；不刪除任何月份檔。"""
    records = _official_digests()
    dates = [date_key for date_key, _ in records[:60]]
    index_path = os.path.join(DIGEST_DIR, 'index.json')
    with open(index_path, 'w', encoding='utf-8') as f:
        json.dump({'dates': dates}, f, ensure_ascii=False, indent=2)
    print(f'[build_digest] 已更新索引 {index_path}（{len(dates)} 筆正式摘要；歷史檔案保留）')

def main():
    digest = build_digest()
    save_digest(digest)
    build_index()
    build_rss()


if __name__ == '__main__':
    main()

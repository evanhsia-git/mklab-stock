"""已知錯誤防錯測試：直接驗證實際資料與程式碼（不是只檢查程式可執行）。執行：python3 tests/test_known_errors.py"""
import glob, json, os, re, statistics, subprocess, sys, collections, tempfile
from types import SimpleNamespace as _SimpleNS
from _checks import Harness  # 統一 CHECK 框架（tests/_checks.py）
def _rtext(path):
    """讀取文字（UTF-8，以 with 關閉檔案）。"""
    with open(path, encoding="utf-8") as f:
        return f.read()

def _jload(path):
    """讀取 JSON：以 with 關閉檔案（路徑相對於 ROOT）。"""
    with open(path, encoding="utf-8") as f:
        return json.load(f)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
H = Harness()
check = H.check

stocks_doc = _jload('data/stocks.json')
S = stocks_doc['stocks']
etf_official = {e['sym'] for e in _jload('data/etf-meta.json')['etfs']}
if os.path.exists('data/etf-supplement.json'):
    etf_official |= {e['sym'] for e in _jload('data/etf-supplement.json')['etfs']}

# ── 2026-11-27 事故回歸：美股 ETF info 價格等於淨值 → 日 K 收盤備援（run 45940073429）──
def _test_us_etf_nav_fallback():
    import types
    try:
        sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
        import fetch_us_data as fu
    except Exception:
        return check("US_ETF_NAV_FALLBACK：模組無法載入（缺 yfinance）→ SKIP", True, "SKIP")
    # 模擬 yfinance：currentPrice==navPrice（盤後 iNAV）＋ history 回真實收盤。
    # 注意：不使用 pandas——CI 的 qa-gate runner 無 pandas，mock 必須 duck-typing
    # 模擬 fetch 程式實際用到的最小 DataFrame/Series 介面（empty、dropna、["Close"]、len、iloc[-1]）。
    class _FakeSeries:
        def __init__(self, vals): self._v = list(vals)
        def __len__(self): return len(self._v)
        @property
        def iloc(self):
            _v = self._v
            class _I:
                def __getitem__(self, i): return _v[i]
            return _I()
    class _FakeHist:
        def __init__(self, vals): self._s = _FakeSeries(vals); self.empty = False
        def dropna(self, subset=None): return self
        def __getitem__(self, k): return self._s
    class _T:
        def __init__(self, info, closes):
            self._info, self._closes = info, closes
        info = property(lambda self: self._info)
        def history(self, period=None, interval=None, keepna=False):
            return _FakeHist(self._closes)
    fu._yf_ticker_factory = getattr(fu, "_yf_ticker_factory", None)
    orig = fu.yf.Ticker if hasattr(fu, "yf") and fu.yf else None
    try:
        class _YF:
            def Ticker(self, sym):
                return _T({"currentPrice": 27.61, "navPrice": 27.61, "previousClose": 27.66},
                          [27.9, 27.66, 27.610000610351562])
        fu.yf = types.SimpleNamespace(Ticker=lambda s: _YF().Ticker(s))
        r = fu._fetch_one_etf(_YF(), "SCHB")
        check("US_ETF_NAV_FALLBACK：info price==nav 時改用日 K 收盤（QA 不再攔截）",
              r is not None and r["price"] is not None and r["nav"] is not None
              and abs(r["price"] - r["nav"]) >= 1e-9,
              f"price={r['price'] if r else None} nav={r['nav'] if r else None}")
    finally:
        if orig is not None:
            fu.yf = types.SimpleNamespace(Ticker=orig)


_test_us_etf_nav_fallback()


# ── 2026-12-16 回歸：yfinance OHLC NaN 不得污染年度 prices（daily-update #436）──
def _test_us_kline_nonfinite_ohlc():
    sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
    import fetch_us_kline as fk

    class _FakeFrame:
        def __init__(self, rows):
            self._rows = rows

        def iterrows(self):
            return iter(self._rows)

    old = ["2026-12-15", 174.0, 178.0, 173.0, 176.0, 1000.0, 175.0]
    bad = {"Open": 174.91, "High": 178.03, "Low": 173.55,
           "Close": float("nan"), "Volume": 1000.0, "Adj Close": 175.0}
    rows, rejected = fk._build_rows(_FakeFrame([("2026-12-15", bad)]), [old])
    check("US_KLINE_NAN_CLOSE：來源 close=NaN 時保留同日舊有效列、不輸出 NaN",
          rejected == 1 and rows == [old],
          f"rejected={rejected} rows={rows!r}")

    rows_new, rejected_new = fk._build_rows(
        _FakeFrame([("2026-12-16", bad)]), [])
    check("US_KLINE_NAN_CLOSE：沒有舊有效列時捨棄不完整交易日",
          rejected_new == 1 and rows_new == [],
          f"rejected={rejected_new} rows={rows_new!r}")

    good = {"Open": 10, "High": 12, "Low": 9, "Close": 11,
            "Volume": float("nan"), "Adj Close": float("inf")}
    rows_good, rejected_good = fk._build_rows(_FakeFrame([("2026-12-16", good)]), [])
    check("US_KLINE_NONFINITE_OPTIONAL：非有限 Volume/Adj Close 轉 null，不影響有效 OHLC",
          rejected_good == 0 and len(rows_good) == 1
          and rows_good[0] == ["2026-12-16", 10.0, 12.0, 9.0, 11.0, None, None],
          f"rejected={rejected_good} rows={rows_good!r}")


_test_us_kline_nonfinite_ohlc()


# P2 atomic JSON writes: same-directory unique temp + fsync + replace.
def _test_fetch_data_atomic_json_write():
    import importlib.util as _atomic_ilu
    _fd_path = os.path.join(ROOT, "skills", "data", "fetch_data.py")
    _fd_spec = _atomic_ilu.spec_from_file_location("_fetch_data_atomic_under_test", _fd_path)
    _fd = _atomic_ilu.module_from_spec(_fd_spec)
    _fd_spec.loader.exec_module(_fd)
    with tempfile.TemporaryDirectory() as _td:
        _target = os.path.join(_td, "snapshot.json")
        with open(_target, "w", encoding="utf-8") as _f:
            _f.write('{"keep":true}')
        _fd._atomic_write_json(_target, {"value": float("nan"), "nested": [float("inf")]})
        with open(_target, encoding="utf-8") as _f:
            _saved = json.load(_f)
        _residue = [x for x in os.listdir(_td) if x != "snapshot.json"]
        check("P2 atomic JSON：NaN/Infinity 轉 null、輸出可解析且無暫存殘留",
              _saved == {"value": None, "nested": [None]} and not _residue,
              f"saved={_saved!r} residue={_residue}")
        with open(_target, encoding="utf-8") as _f:
            _before = _f.read()
        _raised = False
        try:
            _fd._atomic_write_json(_target, {"bad": object()})
        except (TypeError, ValueError):
            _raised = True
        with open(_target, encoding="utf-8") as _f:
            _after = _f.read()
        _residue_after = [x for x in os.listdir(_td) if x != "snapshot.json"]
        check("P2 atomic JSON：序列化失敗保留原檔並清除暫存檔",
              _raised and _after == _before and not _residue_after,
              f"raised={_raised} unchanged={_after == _before} residue={_residue_after}")


_test_fetch_data_atomic_json_write()

_fd_source = _rtext("skills/data/fetch_data.py")
check("P2 fetch_data JSON 輸出統一經 atomic writer（不留直接 json.dump 覆寫路徑）",
      "json.dump(" not in _fd_source and _fd_source.count("_atomic_write_json(") >= 8,
      f"direct_json_dump={'json.dump(' in _fd_source} atomic_calls={_fd_source.count('_atomic_write_json(')}")

# P0-1 ETF 分類
types = collections.Counter(s.get('security_type') for s in S)
check("P0-1 每檔都有 security_type", all(s.get('security_type') for s in S), str(dict(types)))
check("P0-1 etf 只能是官方清單內代號", all((s['security_type'] != 'etf') or (s['sym'] in etf_official) for s in S))
check("P0-1 官方清單內代號都標為 etf（在資料庫中的部分）", all(s['security_type'] == 'etf' for s in S if s['sym'] in etf_official))
check("P0-1 0050/006208/009816/00981A 為 etf", all(next(s for s in S if s['sym']==x)['security_type']=='etf' for x in ['0050','006208','009816','00981A']))
check("P0-1 一般股票未被誤標為 etf", all(s.get('security_type') in ('stock','etf','unverified','other') for s in S))

# P0-4 股票完整性（以代號去重；不以固定筆數判斷）
syms = [s['sym'] for s in S]
check("P0-4 代號無重複", len(syms) == len(set(syms)), f"重複 {len(syms)-len(set(syms))}")
check("P0-4 來源計數與股票清單一致", stocks_doc['meta'].get('count') == len(S), f"meta={stocks_doc['meta'].get('count')} actual={len(S)}")

# P0-3 行情一致性：stocks.json 價格 vs history 最後一個交易日收盤
hist_files = sorted(glob.glob('data/history/*.json'))
latest = _jload(hist_files[-1])
hmap = {r['stock_id']: r['close'] for r in latest['stocks']}
# close 可能為 None（停牌／當日無成交，例如 20261030 有 13 檔）→ 必須先判 None，否則 TypeError 直接崩潰
# 上櫃 ETF 常比上市早一天更新（price_asof 晚於 history 最新快照日，屬已揭露的混合日期）：
# 只比對「行情日 = 快照日」的列；行情日較新者在下一次快照寫入後才可比對
_hist_day = os.path.basename(hist_files[-1])[:8]
mism = [s['sym'] for s in S if s['sym'] in hmap and hmap[s['sym']] is not None
        and s.get('price') is not None and str(s.get('price_asof', '')).replace('-', '') == _hist_day
        and abs(hmap[s['sym']] - s['price']) > 1e-6]
check("P0-3 stocks.json 價格與 history 最新交易日一致", len(mism) == 0, f"不一致 {len(mism)} 檔")
check("P0-3 stocks.json 日期與 history 最新交易日一致", stocks_doc['meta']['as_of'].replace('-', '') == os.path.basename(hist_files[-1])[:8])
dates = [os.path.basename(f)[:8] for f in hist_files]
check("P0-3 history 無重複交易日", len(dates) == len(set(dates)))

# 歷史快照品質：不得有高低價整日缺失的快照（休市或來源不完整）
bad = []
for f in hist_files:
    rs = _jload(f)['stocks']
    if rs and sum(1 for r in rs if r.get('high') is None) / len(rs) > 0.5:
        bad.append(os.path.basename(f))
check("歷史快照無高低價缺失日", len(bad) == 0, f"{len(bad)} 個")

# P0-6 產業日期
ind = _jload('data/industry.json')
check("P0-6 industry.json 日期與股票資料一致", ind['meta']['as_of'] == stocks_doc['meta']['as_of'], f"industry={ind['meta']['as_of']} stocks={stocks_doc['meta']['as_of']}")

# P0-5 Research 不得含硬編碼測試行情
rh = _rtext('mklab-stock-research.html')
check("P0-5 Research 無硬編碼價格（1050/215/1280）", not re.search(r'price\s*:\s*(1050|215|1280)\b', rh))

# P0-2 篩選函式（抽出實際程式碼在 Node 執行）
sh = _rtext('mklab-stock-screener.html')
m = re.search(r'  function passStock\(s, f\)\{.*?\n  \}\n', sh, re.S)
check("P0-2 passStock 函式存在", m is not None)
if m:
    js = m.group(0) + """
const T = (s,f) => passStock(s, Object.assign({pe:60,pb:20,div:0,roe:0,roa:0,rsi:0,chg:-10,cap:0,ma:'any',ind:'any'}, f));
const out = {
  pe_null_limited: T({pe:null}, {pe:15}),
  pe_10_pass: T({pe:10}, {pe:15}),
  pe_20_fail: T({pe:20}, {pe:15}),
  pe_negative_fail: T({pe:-3}, {pe:15}),
  roe_null_fail: T({roe:null}, {roe:15}),
  roe_20_pass: T({roe:20}, {roe:15}),
  roe_10_fail: T({roe:10}, {roe:15}),
  inactive_null_pass: T({pe:null, roe:null}, {}),
  zero_roe_ok_when_inactive: T({roe:0}, {}),
};
console.log(JSON.stringify(out));
"""
    open('/tmp/pass_test.js', 'w').write(js)
    r = subprocess.run(['node', '/tmp/pass_test.js'], capture_output=True, text=True)
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
        exp = {'pe_null_limited': False, 'pe_10_pass': True, 'pe_20_fail': False, 'pe_negative_fail': False,
               'roe_null_fail': False, 'roe_20_pass': True, 'roe_10_fail': False,
               'inactive_null_pass': True, 'zero_roe_ok_when_inactive': True}
        # 注意：roe_10_fail 在 roe≥15 的函式中應為 False
        bad = {k: (o.get(k), v) for k, v in exp.items() if o.get(k) != v}
        check("P0-2 篩選案例（null/0/負PE/上下限）", not bad, str(bad) if bad else "全部符合")
    except Exception as e:
        check("P0-2 篩選案例執行", False, str(e) + r.stderr[:200])

# 所有 JS 語法
errs = []
for f in glob.glob('*.html'):
    h = _rtext(f)
    for i, s in enumerate(re.findall(r'<script>([\s\S]*?)</script>', h)):
        open('/tmp/_s.js', 'w', encoding='utf-8').write(s)
        r = subprocess.run(['node', '--check', '/tmp/_s.js'], capture_output=True, text=True)
        if r.returncode: errs.append(f"{f}#{i}")
for f in glob.glob('assets/js/*.js'):
    r = subprocess.run(['node', '--check', f], capture_output=True, text=True)
    if r.returncode: errs.append(f)
check("JavaScript 語法（所有頁面與 assets/js）", not errs, ",".join(errs))

# ── Git 故障注入測試共用：QA 核心測試替身 ──
# 2026-11-26 七檔併四檔：push 腳本改呼叫 skills/qa-gate/qa_gate.py（--recover/--gate）。
# seed repo 的替身 = --recover 委託「正式 qa_gate.py 的真實 freshness 邏輯」
#（驗證恢復行為本身）＋ --gate mock PASS（本組測試驗 Git/freshness 行為，QA 內容由
# --gate 正式流程把關）。替身只存在於 seed repo，正式流程一律用正式檔（不可繞過）。
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REAL_SKILLS = os.path.join(_REPO_ROOT, "skills")
_QA_CORE_STUB = '''#!/usr/bin/env python3
"""測試替身：--recover 委託正式 qa_gate.py 的 freshness 實作；--gate mock PASS。"""
import os, sys
sys.path.insert(0, r"{real_skills}")
sys.path.insert(0, r"{real_scripts}")
import qa_gate as real
args = sys.argv[1:]
if "--recover" in args or "--freshness" in args:
    write = "--recover" in args
    i = args.index("--recover" if write else "--freshness")
    paths = [a for a in args[i + 1:] if not a.startswith("--")] or list(real.FRESHNESS_DEFAULT_PATHS)
    try:
        restores = real.plan_recovery(paths)
        if write:
            real.apply_recovery(restores)
    except Exception as e:
        print(f"[freshness] ERROR: {{e}}", file=sys.stderr)
        sys.exit(1)
    print(f"[freshness] OK: {{len(restores)}} correction(s)")
    sys.exit(0)
print("[mock-qa] PASS")
sys.exit(0)
'''.format(real_skills=os.path.join(_REAL_SKILLS, "qa-gate"),
           real_scripts=os.path.join(os.path.dirname(_REAL_SKILLS), "scripts"))


def _seed_qa_core(seed):
    """在 seed repo 佈署 QA 核心測試替身（skills/qa-gate/qa_gate.py）。"""
    qd = os.path.join(seed, "skills", "qa-gate")
    os.makedirs(qd, exist_ok=True)
    q = os.path.join(qd, "qa_gate.py")
    with open(q, "w") as f:
        f.write(_QA_CORE_STUB)
    os.chmod(q, 0o755)


# GitHub Actions 手動執行不得被 schedule 條件跳過
# 僅檢查可能因 schedule 條件跳過的資料工作；always() 的後處理工作
# 即使排除某個 schedule，也不代表它缺少 workflow_dispatch 支援。
wf = _rtext('.github/workflows/daily-update.yml')
jobs_if = []
wf_lines = wf.splitlines()
for _i, _line in enumerate(wf_lines):
    if _line.startswith("    if: "):
        _condition = _line.split("if: ", 1)[1]
        if _condition == ">-":
            _parts = []
            for _next in wf_lines[_i + 1:]:
                if _next.startswith("      ") or not _next.strip():
                    _parts.append(_next)
                else:
                    break
            _condition = "\\n".join(_parts)
        jobs_if.append(_condition)
jobs_if = [x for x in jobs_if if 'github.event.schedule' in x and 'always()' not in x and "15 11 * * 1-5" not in x]
check("P1-2 手動執行條件涵蓋 workflow_dispatch",
      bool(jobs_if) and all("workflow_dispatch" in x for x in jobs_if),
      f"{len(jobs_if)} 個非 always() 的 schedule 條件 job")
audit_section = wf.split("  schedule-miss-audit:", 1)[1].split(chr(10) + "  retry-or-report:", 1)[0] if "  schedule-miss-audit:" in wf and chr(10) + "  retry-or-report:" in wf else ""
audit_condition = audit_section.split("    if: >-" + chr(10), 1)[1].split(chr(10) + "    runs-on:", 1)[0] if "    if: >-" + chr(10) in audit_section and chr(10) + "    runs-on:" in audit_section else ""
check("P1-2 schedule-miss-audit 僅限 19:15 schedule，且不受資料 Guard 延遲阻擋",
      "github.event_name == 'schedule'" in audit_condition
      and "github.event.schedule == '15 11 * * 1-5'" in audit_condition
      and "needs.schedule-guard.outputs.allowed" not in audit_condition
      and "needs: [schedule-guard]" not in audit_section
      and "Asia/Taipei" in audit_section
      and "len(eligible) == 5" in audit_section,
      audit_condition.strip() or "schedule-miss-audit condition 未找到")
check("Digest P1：tw-stock 與 global-market 獨立執行，仍保留 schedule-guard 與班次限制",
      re.search(r"needs:\s*\[\s*schedule-guard\s*\]", wf) is not None
      and "needs.global-market.result" not in wf
      and "schedule-guard" in wf
      and "30 10 * * 6,0" in wf,
      "tw-stock 未解除 global-market 依賴，或 schedule-guard／班次限制遺失")
check("Digest P1：Digest 重建後才啟用來源 provenance QA",
      'echo "DIGEST_REBUILT=true" >> "$GITHUB_ENV"' in wf
      and "--gate --digest-provenance" in wf)
qa = _rtext('.github/workflows/qa-gate.yml')
# 正式版本必須先通過檢查才部署，且檢查與部署是同一個 commit
pages_wf = _rtext('.github/workflows/github-pages.yml')
_deploy_job = pages_wf.split("\n  deploy:\n", 1)[1]
check("部署必須等同一版本的 QA 通過",
      "uses: ./.github/workflows/qa-gate.yml" in pages_wf and "\n  workflow_call:\n" in qa
      and _deploy_job.startswith("    needs: verify ")
      and not re.search(r"^    if:", _deploy_job, re.M)
      and not re.search(r"^\s+ref:", pages_wf + qa, re.M)
      and "continue-on-error" not in pages_wf + qa
      and "cancel-in-progress: true" not in pages_wf,
      "github-pages 的 deploy 必須 needs: verify、不得加 if 或 ref，否則未檢查的內容可能上線")
check("P1-1 QA 觸發涵蓋 assets/js 與 assets/css", "assets/js/**" in qa and "assets/css/**" in qa)

# P1 頁面標題不得重複
titles = [re.search(r'<title>(.*?)</title>', _rtext(f)).group(1) for f in glob.glob('*.html') if '<title>' in _rtext(f)]
check("P1-3 頁面標題各頁不同", len(titles) == len(set(titles)))


# 研究頁啟動流程（導覽、抽屜、個股清單、資料日期）
check("Research 啟動流程含 initDrawer/Shell.mount/loadAll", all(k in rh for k in ["MKLAB.initDrawer()", "MKLAB.Shell.mount({ active: 'research' })", "loadAll();"]))
# 較慢的大盤檔或舊的個股請求不得蓋掉目前選取的個股 K 線（標題是個股、圖卻是大盤）
check("Research 大盤 K 線不覆蓋已選個股", "if (klShowIndex) loadKLine();" in rh and rh.count("if (req !== klReq) return;") == 2)
# 產業頁日期以行情日期為準
ih = _rtext('mklab-stock-industry.html')
check("產業頁資料日期改用股票行情日期", "MKLAB.data.json('stocks')" in ih and "產業統計日期" in ih)
# 產業與行情日期一致
check("產業統計日期與行情日期一致", ind['meta']['as_of'] == stocks_doc['meta']['as_of'])
# 產業補值：一般股票不得出現空產業（ETF 不適用）
# 新掛牌 3 天內官方公司基本資料可能尚未收錄（實例：7874 於 2026-12-22 掛牌）
from data_rules import is_capital_pending as _is_new_listing_pending  # noqa: E402
empty_stock = [s['sym'] for s in S if s.get('security_type') == 'stock' and not s.get('ind')
               and not _is_new_listing_pending(s, stocks_doc['meta'].get('as_of'))]
check("一般股票產業分類完整", len(empty_stock) == 0, f"缺 {len(empty_stock)} 檔：{empty_stock}")


# 資料範圍（本站原始設計）：上市一般股票 + 上市 ETF + 上櫃 ETF；上櫃一般股票、權證等不收
tpex_rows = [s for s in S if s.get('source') == 'TPEX']
tpex_bad = [s['sym'] for s in tpex_rows if s.get('security_type') not in ('etf', 'unverified')]
check("範圍：上櫃只收 ETF（不得有上櫃一般股票／權證／其他）", len(tpex_bad) == 0, f"違規 {len(tpex_bad)} 檔：{tpex_bad[:8]}")
check("範圍：上櫃 ETF 至少 50 檔（來源異常防護）", len(tpex_rows) >= 50, f"上櫃 ETF {len(tpex_rows)} 檔")
twse_stock_n = sum(1 for s in S if s.get('source') == 'TWSE' and s.get('security_type') == 'stock')
check("範圍：上市一般股票 >= 900 檔", twse_stock_n >= 900, f"上市一般股票 {twse_stock_n} 檔")
others = [s['sym'] for s in S if s.get('security_type') == 'other']
check("範圍：不收特別股／DR／受益證券／ETN／權證（security_type=other 必須為 0）", len(others) == 0, f"{len(others)} 檔：{others[:8]}")
bad_code = [s['sym'] for s in S if s.get('security_type') == 'stock' and not (len(s['sym']) == 4 and s['sym'].isdigit())]
check("範圍：一般股票代號皆為 4 碼純數字（排除 2881A 特別股等）", len(bad_code) == 0, f"{bad_code[:8]}")
_ci = _rtext('skills/data/compute_indicators.py')
check("範圍：fetch_data 與 compute_indicators 都會整批排除 other 類",
      'excluded_other' in _rtext('skills/data/fetch_data.py') and '!= "other"' in _ci)
# 2026-11-10 修：上面兩條「範圍」檢查曾經一起白過 —— DR（9103/9105/9110/9136）剛好是
# 4 碼純數字，所以 bad_code 抓不到；它又被錯誤分類成 stock，所以 others（只看
# security_type）也抓不到。以下三條改用「不依賴 security_type」的判斷，才算真的關卡。
_dr_rows = [s['sym'] for s in S
            if (len(s['sym']) == 4 and s['sym'].isdigit() and s['sym'].startswith('91'))
            or '-DR' in (s.get('name') or '') or '存託' in (s.get('name') or '')
            or s.get('ind') == '存託憑證']
check("範圍：DR／存託憑證不得存在（用代號形狀＋名稱＋產業別判斷，不依賴 security_type）",
      len(_dr_rows) == 0, f"仍殘留 {len(_dr_rows)} 檔：{_dr_rows[:8]}")
# 範圍規則的唯一來源：skills/data/scope_rules.py（原本散在 4 處各寫一份，結果一起漏掉 DR）
sys.path.insert(0, os.path.join(ROOT, 'skills', 'data'))
import scope_rules as _scope  # noqa: E402
check("範圍：規則集中在 scope_rules.py（單一來源，含 91xx 排除）",
      'def in_scope(' in _rtext('skills/data/scope_rules.py')
      and 'not s.startswith("91")' in _rtext('skills/data/scope_rules.py'))
check("範圍：三個使用處都改用 scope_rules.in_scope（不得各寫一份）",
      all('scope_rules' in _rtext(f) for f in
          ('skills/data/fetch_data.py', 'skills/data/compute_indicators.py',
           'skills/data/import_official_fundamentals.py')))
check("範圍：in_scope() 對已知特殊證券回 False、對正常標的回 True",
      not any(_scope.in_scope(x) for x in ('9103', '9105', '9110', '9136', '2881A', '2881B',
                                           '2887E', '1312A', '01001T', '02001L', '6592B',
                                           '72996U', '2891C', ''))
      and all(_scope.in_scope(x) for x in ('2330', '0050', '00631L', '00981A', '2882', '2412')))
# 以代號為鍵的衍生 store 也必須遵守同一條規則（否則範圍外證券會慢慢長回來）
_sh = _jload('data/etf-shares.json').get('etf', {})
_shbad = sorted(k for k in _sh if re.match(r'^\d', str(k)) and not _scope.in_scope(k))
check("範圍：etf-shares.json 不得有範圍外鍵（特別股／ETN）", not _shbad, f"{len(_shbad)} 檔：{_shbad[:6]}")
_ofbad = {}
for _sec, _v in _jload('data/official-fundamentals.json').items():
    if isinstance(_v, dict):
        # 只檢查「看起來像代號的鍵」（meta 區塊的 files／method／source 不是代號）
        _b = sorted(k for k in _v if re.match(r'^\d', str(k)) and not _scope.in_scope(k))
        if _b:
            _ofbad[_sec] = _b
check("範圍：official-fundamentals.json 不得有範圍外鍵（官方股利檔含特別股，需在寫入端過濾）",
      not _ofbad, f"{_ofbad}")
_dgbad, _dg_days = {}, 0
for _p in sorted(glob.glob('data/digest/digest-*.json')):
    _dg_days += len(_jload(_p)['digests'])
    for _day, _d in _jload(_p)['digests'].items():
        _b = sorted({x.get('sym') for _k in ('top_gainers', 'top_losers', 'top_score')
                     for x in (_d.get(_k) or []) if not _scope.in_scope(x.get('sym'))})
        if _b:
            _dgbad[_day] = _b
check("範圍：digest 榜單不得出現範圍外證券（ETN／DR）", _dg_days > 0 and not _dgbad, f"days={_dg_days} {_dgbad}")
check("範圍：股利寫入端必須過濾（import_dividends 呼叫 in_scope）",
      'scope_rules.in_scope(sym)' in _rtext('skills/data/import_official_fundamentals.py'))


# 資料範圍：history 與 kline 也必須遵守同一條範圍規則，不能只有 stocks.json 乾淨。
# 2026-11-10 實測發現：stocks.json 清乾淨了，但 317/321 份 history 快照仍殘留 20,419 列
# 範圍外證券（特別股 2891C／6592B、受益證券 01001T、ETN 0200xx…），kline 也還有 12 個。
# 根因：清理腳本只清「stocks.json 裡還在」的代號，早被移出的就永遠留在 history／kline。
def _in_scope(sym):
    s = str(sym or '')
    return s.startswith('00') or (len(s) == 4 and s.isdigit() and not s.startswith('91'))

_hbad = {}
for _p in sorted(glob.glob('data/history/*.json')):
    _d = _jload(_p)
    _b = [r.get('stock_id') for r in _d.get('stocks', []) if not _in_scope(r.get('stock_id'))]
    if _b:
        _hbad[os.path.basename(_p)] = len(_b)
check("範圍：history 快照不得含範圍外證券（特別股／權證／DR／受益證券／ETN）",
      not _hbad, f"{len(_hbad)} 份殘留，共 {sum(_hbad.values())} 列：{list(_hbad)[:3]}")
_kbad = [os.path.basename(x) for x in glob.glob('data/kline/*.json')
         if not _in_scope(os.path.basename(x)[:-5])]
check("範圍：kline 不得有範圍外證券的檔案", not _kbad, f"{len(_kbad)} 檔：{_kbad[:6]}")

# 資料真實性：不得有「補值列」（2026-11-12）
# 症狀：連續多日同價「且同量」＝偽造補值（真實一字漲跌停的成交量仍會變動）。
# 實測曾被補 26,905 列——14 份快照（2025-07-14~07-31）每份 1309/1311 列，
# 另有 73 檔 ETF／個股在「上市前」被補了最多 226 天，導致 research 頁的 YTD
# 基準價算成假值（009816 凱基台灣TOP50 顯示 15.0，實際首日 2026-02-03 為 10.27）。
# 官方核對為準：任一天已證實無成交卻仍在庫 → 失敗；尚未核對者保留待核對，但大量出現仍視為補值。
from corporate_actions import load_official_no_trades as _load_no_trades
_no_trades = _load_no_trades(ROOT)


def _pad_report(found):
    """[(代號, 日期清單)] → 應判失敗的項目。"""
    proven = [(s, len(ds)) for s, ds in found if any((d.replace("-", ""), s) in _no_trades for d in ds)]
    return proven or ([(s, len(ds)) for s, ds in found] if len(found) > 10 else [])


_snaps2 = {}
for _p in sorted(glob.glob('data/history/*.json')):
    _dt = os.path.basename(_p)[:-5]
    for _r in _jload(_p).get('stocks', []):
        if _r.get('close') is None:
            continue  # 官方當日無成交的紀錄（00625K），沒有價格可言，不是補值
        _snaps2.setdefault(str(_r.get('stock_id')), []).append((_dt, _r))
_hpad = []
for _sym, _items in _snaps2.items():
    _items.sort(key=lambda x: x[0])
    if len(_items) < 3:
        continue
    _c0, _v0 = _items[0][1].get('close'), _items[0][1].get('volume')
    _n = 0
    for _, _r in _items:
        if (_r.get('open') == _r.get('high') == _r.get('low') == _r.get('close')
                and _r.get('close') == _c0 and _r.get('volume') == _v0):
            _n += 1
        else:
            break
    if _n >= 3:
        _hpad.append((_sym, [_x[0] for _x in _items[:_n]]))
_hpad = _pad_report(_hpad)
check("真實性：history 不得有『前導同價同量』補值列（真實平盤的量會變動）",
      not _hpad, f"{len(_hpad)} 檔：{_hpad[:5]}")
_kpad = []
for _p in sorted(glob.glob('data/kline/*.json')):
    _rr = _jload(_p).get('rows', [])
    if len(_rr) < 3:
        continue
    _c0, _n = _rr[0][4], 0
    for _r in _rr:
        if _r[1] == _r[2] == _r[3] == _r[4] == _c0:
            _n += 1
        else:
            break
    if _n >= 3:
        _kpad.append((os.path.basename(_p)[:-5], [_x[0] for _x in _rr[:_n]]))
_kpad = _pad_report(_kpad)
check("真實性：kline 不得有『前導同價』補值列（history 清掉後 kline 也不得殘留）",
      not _kpad, f"{len(_kpad)} 檔：{_kpad[:5]}")
check("真實性：build_kline 必須剔除 merge 保留下來的前導補值（防回退）",
      'def strip_padded_prefix' in _rtext('skills/data/build_kline.py')
      and 'strip_padded_prefix(out, keep=in_history)' in _rtext('skills/data/build_kline.py'))
check("真實性：repair_history 必須以『同價且同量』偵測補值（只同價會誤殺 OHLC 回填日）",
      'PAD_MIN_RUN' in _rtext('skills/data/repair_history.py')
      and 'volume' in _rtext('skills/data/repair_history.py'))
_ret2 = _rtext('assets/js/mklab-returns.js')
check("前端：『基準日早於該標的首個交易日』時改用首個交易日並標示（不得顯示假基準價）",
      'listedBase' in _ret2 and '（上市首日）' in _ret2)

# meta 一致性：任何寫入 stocks.json 的地方都必須讓 meta 跟著陣列走。
# 2026-11-10 實測：清掉 4 檔 DR 後 meta.count 仍停在 1448（陣列已是 1444）。
_meta_now = stocks_doc.get('meta', {})
check("meta：count 必須等於實際檔數", _meta_now.get('count') == len(S),
      f"meta.count={_meta_now.get('count')} 實際={len(S)}")
check("meta：sources 加總必須等於 count",
      sum((_meta_now.get('sources') or {}).values()) == len(S),
      f"sources={_meta_now.get('sources')}")
# Phase 2（2026-12-09 Ivan 定案）：chg_1y/chg_3y 移至交易日口徑（CHG_TD_PERIODS）——
# 契約改為：日曆天欄（1m/3m/6m/2y）由 calc_chg 計算；交易日欄（5d~1y/3y）由 CHG_TD_PERIODS 計算。
check("報酬欄位（Phase 2）：日曆天欄 1/3/6 月、2 年由 calc_chg 計算（CHG_PERIODS）",
      'CHG_PERIODS = {"chg_1m": 30, "chg_3m": 91, "chg_6m": 182, "chg_2y": 730}' in _ci)
check("報酬欄位（Phase 2）：交易日欄 5/20/60/120/180D、1Y、3Y 由 _CHG_TD_LABELS 圈定（共用模組產生映射）",
      '_CHG_TD_LABELS = ("5D", "20D", "60D", "120D", "180D", "1Y", "3Y")' in _ci
      and 'CHG_TD_PERIODS = {_CHG_TD_FIELD[_l]: cp.TRADING_DAY_PERIODS[_l]' in _ci)
_ret = [s for s in S if s.get('security_type') == 'stock']
for _k in ('chg_1m', 'chg_3m', 'chg_6m', 'chg_1y'):
    _n = sum(1 for s in _ret if s.get(_k) is not None)
    check(f"報酬欄位：{_k} 一般股票覆蓋率 >= 85%（歷史不足者為 null，不補 0）", _n >= 0.85 * len(_ret), f"{_n}/{len(_ret)}")
check("報酬欄位：缺資料為 null、不得為 0 冒充（3 月/6 月為 0.0 的比例不得異常）",
      sum(1 for s in _ret if s.get('chg_3m') == 0) < 0.03 * len(_ret))
_fd_src = _rtext('skills/data/fetch_data.py')
check("範圍：fetch_data 上櫃只保留 ETF（TPEX_KEEP_TYPES）且沿用舊資料也套用同一規則",
      'TPEX_KEEP_TYPES = ("etf", "unverified")' in _fd_src and _fd_src.count('in TPEX_KEEP_TYPES') >= 2)
check("範圍：不再抓取上櫃股票基本資料（t187ap03_O）",
      't187ap03_O' not in _rtext('skills/data/fetch_official_fundamentals.py')
      and 't187ap03_O' not in _rtext('skills/data/integrate_official_company.py').split('"""')[2])
# P0-1 分類：每檔 security_type 必須與代碼規則 + 官方 ETF 清單一致（與 classify_security 相同）
def _expect(sym):
    if sym in etf_official: return 'etf'
    if sym.startswith('00'): return 'unverified'
    if len(sym) == 4 and sym.isdigit(): return 'stock'
    return 'other'
mismatch = [s['sym'] for s in S if s.get('security_type') != _expect(s['sym'])]
check("P0-1 證券分類與官方 ETF 清單+代碼規則一致", not mismatch, f"不一致 {len(mismatch)} 檔 {mismatch[:5]}")
# P0-2 來源狀態：不得有 stale 資料冒充今日行情
stale_fresh = [s['sym'] for s in S if s.get('quality') == 'stale' and s.get('price_asof') == stocks_doc['meta'].get('as_of')]
check("P0-2 stale 資料的行情日期不得等於快照日期", not stale_fresh, f"{len(stale_fresh)} 檔")
# CI 修復：weekly（ROE 補充）不得覆寫 source（行情來源），寫入前必須重算 meta
fd_text = _rtext('skills/data/fetch_data.py')
check("CI weekly 不覆寫 source 為 Yahoo Finance（ROE 來源改記 roe_src）", 's["source"] = "Yahoo Finance"' not in fd_text and '"roe_src"' in fd_text)
check("CI weekly 寫入前呼叫 recompute_meta", 'recompute_meta(data)' in fd_text)
# CI 修復：權證／其他證券不參與漲跌異常檢查
qg_text = _rtext('skills/qa-gate/qa_gate.py')
check("CI QA 漲跌檢查排除 security_type=other", 'security_type") not in ("stock", "etf")' in qg_text)
# CI 修復（#190）：上櫃全量檔常被截斷；必須「重試到完整」，不得採用 partial bytes，也不得因截斷而整批失敗
check("CI 上櫃下載不採用 IncompleteRead partial bytes（程式不存取 .partial）", 'getattr(e, "partial"' not in fd_text and 'e.partial' not in fd_text)
check("CI fetch_json 以 Content-Length 驗證完整性且要求 identity 編碼", 'Content-Length' in fd_text and '"Accept-Encoding": "identity"' in fd_text)
check("CI 上櫃下載使用 5 次重試", 'fetch_json(TPEX_DAILY, timeout=120, attempts=5)' in fd_text)
# 官方公司資料整合：一般股票具備產業與上市日期
# 新上市且官方公司基本資料尚未收錄者，在 3 天寬限期內豁免（滿 3 天仍缺由 CAPITAL_ZERO 擋下）
import data_rules as _dr_listing  # noqa: E402
_st_asof = json.load(open('data/stocks.json', encoding='utf-8'))['meta']['as_of']
st_rows = [s for s in S if s.get('security_type') == 'stock' and not _dr_listing.is_capital_pending(s, _st_asof)]
check("一般股票具備上市日期（官方）", all(s.get('listing_date') for s in st_rows), f"缺 {sum(1 for s in st_rows if not s.get('listing_date'))} 檔")

# 一般股票一律來自上市（上櫃一般股票不收）。
# 2026-11-10 起不再逐列寫 ind_src（前端與測試都沒讀，stocks.json 瘦身 −161 KB），
# 改成直接驗證「值」本身 ＋ 驗證來源仍由管線獨佔讀官方檔 —— 比比對來源字串更實在。
_ind_doc = _jload('data/industry-codes.json')
# 2026-11-10：DR 已不收，'存託憑證' 不再放行（留著會變成掩護違規的洞）
_ind_allowed = set(_ind_doc['codes'].values()) | {_ind_doc['fallback']}
check("一般股票皆為上市（source=TWSE，上櫃一般股票不收）",
      all(s.get('source') == 'TWSE' for s in st_rows),
      f"source 非 TWSE {sum(1 for s in st_rows if s.get('source') != 'TWSE')} 檔")
check("一般股票產業別必為官方類別（33 類／fallback）",
      all(s.get('ind') in _ind_allowed for s in st_rows),
      f"不在官方清單 {[s['sym'] for s in st_rows if s.get('ind') not in _ind_allowed][:8]}")
check("產業別來源仍由管線讀官方 t187ap03_L（不得改成猜測或留空）",
      't187ap03_L' in _rtext('skills/data/integrate_official_company.py'))

# EPS 口徑：JSON 原始 eps 為最近單季，前端與後端評分都只能用官方年化 eps_off（沒有就顯示 -）
_fund_rows = [s for s in S if s.get('security_type') == 'stock']
_mis = [s['sym'] for s in _fund_rows if s.get('roe_off') is not None and (s.get('roe') != s['roe_off'] or s.get('roa') != s.get('roa_off'))]
check("ROE/ROA：有官方年化值者，roe/roa 必須等於 roe_off/roa_off（單一口徑）", len(_mis) == 0, f"{len(_mis)} 檔不一致：{_mis[:6]}")
_stale = [s['sym'] for s in _fund_rows if s.get('roe_off') is None and s.get('roe') is not None and s.get('roe_src') != 'yfinance']
check("ROE/ROA：沒有官方值且非 yfinance 補值者不得殘留過期舊值（應為 null 顯示 -）", len(_stale) == 0, f"{len(_stale)} 檔：{_stale[:6]}")
# 2026-11-14：金融保險類（金控／銀行／保險）在免費官方管道沒有損益表，
# 經 Ivan 決策後允許「由官方 PE 反推 TTM EPS」（TWSE 的 PE 定義＝收盤 ÷ 最近四季 EPS，反推屬精確還原），
# 且必須以 eps_src='TWSE_PE_IMPLIED' 標示；其餘情況仍必須嚴格等於官方年化 eps_off。
_eps_mis = [s['sym'] for s in _fund_rows
            if s.get('eps') != s.get('eps_off')
            and not (s.get('eps_off') is None and s.get('eps_src') == 'TWSE_PE_IMPLIED')]
check("EPS：等於官方年化 eps_off；無官方財報者只能是官方 PE 反推值（TWSE_PE_IMPLIED）或 null",
      len(_eps_mis) == 0, f"{len(_eps_mis)} 檔：{_eps_mis[:6]}")
_eps_src_bad = [s['sym'] for s in _fund_rows
                if s.get('eps_src') == 'TWSE_PE_IMPLIED' and s.get('pe_src') != 'computed']
check("EPS：反推值必須同時讓 pe 由本站算出（pe_src=computed），不得與官方 PE 各說各話",
      len(_eps_src_bad) == 0, f"{len(_eps_src_bad)} 檔：{_eps_src_bad[:6]}")
_fd2 = _rtext('skills/data/fetch_data.py')
check("財報：fetch_data 不再呼叫已失效的 t187ap06_L 營益分析（舊版殘值來源）",
      'fetch_profitability' not in _fd2 and 'TWSE_PROFITABILITY' not in _fd2)
_dc = _rtext('assets/js/data-client.js')
# EPS/ROE/ROA 口徑：顯示值由資料管線決定，前端只負責呈現。
# 2026-11-10 修正此檢查：原本是比對 data-client.js 內有沒有那行覆寫字串，但那段程式的
# 條件寫成 `name === 'stocks'`，而 json() 會先把 name 補成 'stocks.json' → 條件永遠不成立
# （死碼、從未生效）。等於在測一段不會執行的程式碼，還給了假的安全感。
# 而且實測直接把它「修好」啟用會改掉 66 檔的 roa（weekly-roe job 以 yfinance 覆寫部分列），
# 屬行為變更。故改成兩個真正的斷言：
#   ① 後端管線確實持有該規則（security_type=='stock' 才處理，且 eps 只用官方年化值）
#   ② 前端不得自行再算一次（負向斷言，防止有人重新接上而與管線漂移）
_fin = _rtext('skills/data/import_official_fundamentals.py')
check("EPS 口徑：後端管線以官方年化 eps 覆蓋，且只處理一般股票",
      'row["eps"] = row["eps_off"]' in _fin
      and 'if row.get("security_type") == "stock":' in _fin
      and 'data_rules.apply_pe_from_eps(row)' in _fin)
_fd3 = _rtext('skills/data/fetch_data.py')
check("EPS 口徑：金融保險類由官方 PE 反推 EPS（eps_from_official_pe）並標示 TWSE_PE_IMPLIED",
      'data_rules.eps_from_official_pe' in _fd3 and 'EPS_SRC_PE_IMPLIED' in _fd3)
check("EPS 口徑：前端不得自行改寫 eps/roe/roa（避免與管線口徑漂移）",
      '.eps_off != null' not in _dc and 's.roe = s.roe_off' not in _dc and 's.roa = s.roa_off' not in _dc)

# stocks.json 瘦身（2026-11-10）：這 9 欄前端與測試都沒有讀，已在寫入端移除。
# 防回退：若有人把寫入端加回來，這裡立刻紅燈（並附大小預算，避免又長回去）。
_SLIM_BANNED = ["last_updated", "company_short", "ind_src", "fund_period", "fund_asof",
                "div_latest_year", "operating_margin", "high52w", "low52w"]
_slim_bytes = open('data/stocks.json', 'rb').read()
_slim_doc = json.loads(_slim_bytes)
_slim_present = sorted({k for s in _slim_doc['stocks'] for k in s if k in _SLIM_BANNED})
check("stocks.json 瘦身：9 個未使用欄位不得回歸", not _slim_present, f"又出現了 {_slim_present}")
# 2026-12-23：is_etf 與 security_type 重複，逐列寫入約 21 KB，曾使台股更新超過預算而被擋下
check("stocks.json 瘦身：指標計算不寫入 is_etf（分類以 security_type 為準）",
      'row["is_etf"] =' not in _rtext('skills/data/compute_indicators.py')
      and '"is_etf":' not in _rtext('skills/data/fetch_data.py'))
# Phase 2（2026-12-09）：+chg_120d（120D 半年新欄，全站期間統一）——預算 1300→1330 KB
# （qa_gate 官方預算 WARN 1500 KB 不變；此處是瘦身防回退的更緊警戒線）
# 2026-12-24：1330→1450 KB，使用者同意暫時調高，到新架構取代 stocks.json 為止
_slim_limit = _dr_listing.STOCKS_JSON_LIMIT_KB
check(f"stocks.json 瘦身：單檔預算 {_slim_limit:,} KB", len(_slim_bytes) < _slim_limit * 1024,
      f"目前 {len(_slim_bytes)/1024:.0f} KB")
_status_html = _rtext('mklab-stock-status.html')
check("stocks.json 瘦身：管理中心顯示的上限與 data_rules 一致",
      f'kb/{_slim_limit}*100' in _status_html and f'上限 {_slim_limit:,} KB' in _status_html)
# 防縮排回歸（2026-11-22）：檔案必須與緊湊序列化逐位元組一致。
# 考古：11-10 瘦身後為緊湊格式，但 agent session 的臨時腳本用 json.dump(indent=2)
# 重寫（11-21 c4533446、11-22 3236efea），使檔案膨脹回 3,103 KB。
check("stocks.json 格式：必須為緊湊格式（防縮排回歸）",
      _slim_bytes == json.dumps(_slim_doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
# 防回歸（2026-11-22 瘦身 phase 2）：孤兒／無引用／全 null／重複欄位已移除，不得再出現。
# official_* 與 data/official-fundamentals.json 逐筆重複；holdings 與 data/etf-holdings.json 重複；
# 其餘為全 repo 無引用或全 null。
# ETF 費率已由 data/tw-etf-fees.json
# 獨立 SSOT 管理；不得再投影回 stocks.json，避免重複資料與容量膨脹。
_PRUNED_P2 = ["annualized_return_3y", "annualized_return_5y", "dividend_frequency",
              "fee_checked_at", "management_fee", "custody_fee", "total_fee",
              "management_fee_src", "custody_fee_src", "holdings", "holdings_coverage_pct",
              "holdings_type", "holdings_verified", "last_distribution_date", "max_drawdown",
              "return_10y", "return_3y", "sharpe_ratio", "volatility_1y"]
_p2_present = sorted({k for s in _slim_doc['stocks'] for k in s
                      if k in _PRUNED_P2 or k.startswith('official_')})
check("stocks.json 瘦身 phase 2：已移除欄位不得回歸（official_*、無引用、ETF 費率、holdings）",
      not _p2_present, f"又出現了 {_p2_present[:8]}")
_fee_writer = _rtext("skills/data/integrate_etf_extras.py")
check("ETF 費率：整合腳本不得再寫入 stocks.json",
      not re.search(r"\br\s*\[\s*['\"](?:management_fee|custody_fee|total_fee|management_fee_src|custody_fee_src)['\"]\s*\]\s*=", _fee_writer))
_screener_source = _rtext("mklab-stock-screener.html")
check("ETF 費率：Screener 必須從獨立 SSOT 讀取，並用共用的 MKLAB.etfFee",
      "MKLAB.data.json('tw-etf-fees')" in _screener_source
      and "MKLAB.etfFee(feeMap[m.sym])" in _screener_source
      and "live.management_fee" not in _screener_source
      and "live.custody_fee" not in _screener_source)

# ETF 每日淨值快照（2026-11-22 新增：TWSE MIS 反向 API，每日盤後累積）
_nav_bytes = open('data/etf-nav.json', 'rb').read()
_nav_doc = json.loads(_nav_bytes)
check("ETF 每日淨值：快照涵蓋 ≥300 檔", len(_nav_doc.get('navs') or {}) >= 300,
      f"目前 {len((_nav_doc.get('navs') or {}))} 檔")
check("ETF 每日淨值：檔案為緊湊格式",
      _nav_bytes == json.dumps(_nav_doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

# ETF 持股歷史（2026-11-22 新增：月檔 TSV 累積，供 compare 頁換股比對；唯一鍵 record_date+etf_code+stock_code）
_hidx = json.loads(open('data/etf-holdings-history/index.json', 'rb').read())
check("ETF 持股歷史：索引含 ≥1 個月份檔", len(_hidx.get('months') or []) >= 1,
      f"months={(_hidx.get('months') or [])}")
_hhdr = open('data/etf-holdings-history/' + (_hidx['months'][0]) + '.tsv', encoding='utf-8').readline().strip()
check("ETF 持股歷史：TSV 欄位正確（含 shares，供 scale 校正）",
      _hhdr == "record_date\tetf_code\tstock_code\tstock_name\tweight\tshares", f"header={_hhdr!r}")

# ETF 持股內容驗證（2026-11-22，規則學自 active-etf adapter 層：重複代號會讓 diff 少算、反查多算）
_ah_doc = json.loads(open('data/etf-holdings.json', 'rb').read())
_ah = _ah_doc.get('holdings') or {}
_dup, _badw = [], []
for _sym, _e in _ah.items():
    if not isinstance(_e, dict):
        continue
    # 2026-11-25：重複判定改為 (代號, 權重) 對——特別股/債券型同一 ticker 會有多檔真實持倉
    # （實證 00717 富邦美國特別股：WFC MTN 與 WFC 一般債權重不同＝不同檔，非解析錯誤）；
    # 完全同列（同代號且同權重）才是解析錯誤（重複計數會讓 diff 少算、反查多算）。
    _pairs = [(it[0], it[2]) for it in (_e.get('items') or []) if it]
    if len(_pairs) != len(set(_pairs)):
        _dup.append(_sym)
    for it in (_e.get('items') or []):
        # 只驗台股個股代碼（純數字 4-6 碼）：期貨/黃金等衍生品列的「權重」是名目部位，可 >100%
        if it and len(it) >= 3 and isinstance(it[2], (int, float)) \
                and re.match(r'^\d{4}[A-Z]?$', str(it[0])) and not (0 <= it[2] <= 100):
            _badw.append((_sym, it[0], it[2]))
            break
check("ETF 持股：每檔內無重複成份股代號", not _dup, f"重複檔 {_dup[:6]}")
check("ETF 持股：單筆權重均在 0~100%", not _badw, f"異常 {_badw[:4]}")

# 換股比對 scale 校正（2026-11-22，學自 active-etf diffengine）：申贖等比例增減要用真中位數分離
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("etf_diff", "skills/data/etf_holdings_diff.py")
_etf_diff = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_etf_diff)
# 4 檔共同持股全部 ×1.2（申購造成），經理人僅對 2330 主動加碼至 ×1.5
_h1 = {"2330": ("台積電", 10.0, 1000), "2454": ("聯發科", 5.0, 500), "2308": ("鴻海", 3.0, 300), "0056": ("X", 1.0, 100)}
_h2 = {"2330": ("台積電", 12.0, 1500), "2454": ("聯發科", 6.0, 600), "2308": ("鴻海", 3.6, 360), "0056": ("X", 1.2, 120)}
_scale, _common = _etf_diff.compute_scale(_h1, _h2)
check("換股比對 scale：偶數筆取真中位數（1.2 而非右側 1.5）", _scale == 1.2, f"scale={_scale}")
check("換股比對 scale：common≥3 且範圍內 → ok", _etf_diff.valid_scale(_scale, _common) is True)
_h3 = {"2330": ("台積電", 10.0, 1000), "2454": ("聯發科", 5.0, 500)}
_, _common3 = _etf_diff.compute_scale(_h3, _h3)
check("換股比對 scale：共同持股 <3 → insufficient（寧缺勿假）",
      not _etf_diff.valid_scale(1.0, _common3), f"common={_common3}")

# 國泰 ETF MoneyDJ 遷移後日期契約測試（舊官方 Excel 來源已停用）
import importlib.util as _ilu2
_spec2 = _ilu2.spec_from_file_location("cathay_moneydj", "skills/data/fetch_etf_holdings_official.py")
_cathay = _ilu2.module_from_spec(_spec2)
_spec2.loader.exec_module(_cathay)
check("國泰持股：缺少明確基準日不得視為有效", not _cathay.valid_asof(None))
check("國泰持股：無效或非 ISO 基準日不得視為有效",
      not _cathay.valid_asof("2026/12/18") and not _cathay.valid_asof("not-a-date"))
check("國泰持股：有效 ISO 基準日可通過",
      _cathay.valid_asof("2026-12-18"))

# 2026-11-23 閘門升級：虧損公司不得有 PE（11-20 official-fundamentals 班 NEG_EPS_PE 26 檔
# BLOCK 的根因＝apply_pe_from_eps 退回分支在 EPS≤0 時仍套用官方公告 PE）
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
import data_rules as _dr  # noqa: E402
_us_delisted_doc = _jload("data/reference/us-delisted-securities.json")
_us_delisted = _dr.verified_delisted_symbols(_us_delisted_doc, market="US")
check("SEC 退市登錄：每檔均有官方文件與有效日期",
      _us_delisted == set(_us_delisted_doc["securities"]) and {"EA", "KVUE", "WBD"} <= _us_delisted, f"delisted={sorted(_us_delisted)}")
check("美股候選池：排除已退市代號但保留仍在市股票",
      _dr.filter_delisted_symbols(["EA", "AAPL", "KVUE", "MSFT", "WBD"],
                                  _us_delisted_doc, market="US") == ["AAPL", "MSFT"])
_fake_delisted = {"schema_version": "1.0.0", "market": "US", "securities": {
    "FAKE": {"status": "delisted", "cik": "0000000001",
             "delisting_date": "2026-01-01", "filing_form": "25",
             "source_url": "https://example.com/fake", "source_note": "not SEC"}
}}
check("SEC 退市登錄：非 SEC 網域不得排除代號",
      _dr.verified_delisted_symbols(_fake_delisted, market="US") == set())
import import_official_fundamentals as _iof  # noqa: E402
_pa = lambda **row: _iof.parent_amount(row, _iof.EQ_PARENT_COLS, _iof.EQ_MINORITY_COLS, _iof.EQ_TOTAL_COLS)
check("母公司權益：各產業欄名皆可讀，無子公司者用合計，有非控制權益卻缺母公司金額則不推算",
      _pa(歸屬於母公司業主權益合計="50", 權益總計="60", 非控制權益="10") == 50
      and _pa(歸屬於母公司業主之權益="70", 權益總額="80") == 70
      and _pa(權益總計="60", 非控制權益="") == 60 and _pa(權益總計="60", 非控制權益="0.00") == 60
      and _pa(權益總計="60", 非控制權益="10") is None)
_rev = lambda *v: _iof.revenue_amount(dict(zip(("營業收入", "營業成本", "營業費用", "營業利益（損失）"), v)))
check("營收：產險的保險服務結果被放在營業收入欄時不採用，一般公司與缺成本者照常",
      _rev("1527731", "1380306", "-350598", "2557439") is None
      and _rev("100", "60", "10", "30") == 100 and _rev("100", "0", "0", "100") == 100 and _rev("100", "", "10", "90") == 100)
_r = {"price": 20.0, "eps": -1.5, "pe_official": 15.0}
_dr.apply_pe_from_eps(_r)
check("虧損公司（EPS≤0）pe 必為 null（不退回官方公告 PE）",
      _r.get("pe") is None and _r.get("pe_src") is None, f"pe={_r.get('pe')}, src={_r.get('pe_src')}")

# 2026-11-22 etf-meta 班曾推進缺 0050 的資料（本測試層當時不在排程閘門內）——
# 核心 ETF 必須存在於官方清單與 stocks.json，缺任一即擋（與 fetch_etf_meta 的
# count-drop guard 互為雙保險：來源端擋寫入、測試端擋推送）。
for _sym in ("0050", "006208", "009816"):
    check(f"etf-meta.json 必須含核心 ETF {_sym}",
          any(e.get("sym") == _sym for e in _jload("data/etf-meta.json")["etfs"]))
_slim_writers = (_fd2 + _fin
                 + _rtext('skills/data/compute_indicators.py')
                 + _rtext('skills/data/integrate_official_company.py'))
check("stocks.json 瘦身：寫入端不得再寫這 9 欄",
      not [k for k in _SLIM_BANNED if f'"{k}"' in _slim_writers],
      f"寫入端殘留 {[k for k in _SLIM_BANNED if chr(34)+k+chr(34) in _slim_writers]}")
import importlib.util as _iu
_spec = _iu.spec_from_file_location('build_digest', 'skills/data/build_digest.py'); _bd = _iu.module_from_spec(_spec); _spec.loader.exec_module(_bd)
_sign_text = _bd.digest_to_text({"industry_top": [{"nm": "甲", "chg": -1.24}, {"nm": "乙", "chg": 2.5}, {"nm": "丙", "chg": 0}]})
check("摘要漲跌幅正負號：負值不得顯示成「+-」（RSS）", _sign_text == "產業領漲：甲 -1.24%、乙 +2.5%、丙 0%", _sign_text)

# Digest P0：盤中/未核驗 TAIEX 不得進歷史；同日已核驗值不得被 None 清空。
_fd_spec = _iu.spec_from_file_location('fetch_data_digest_test', 'skills/data/fetch_data.py')
_fd = _iu.module_from_spec(_fd_spec)
_fd_spec.loader.exec_module(_fd)
_taiex_fixture = {
    "stat": "OK",
    "date": "20261211",
    "tables": [{
        "title": "115年12月11日 價格指數(臺灣證券交易所)",
        "fields": ["指數", "收盤指數", "漲跌(+/-)", "漲跌點數"],
        "data": [["發行量加權股價指數", "28123.45", "<p>+</p>", "123.45"]],
    }],
}
_taiex_official = _fd._parse_twse_taiex_close(_taiex_fixture, "2026-12-11")
check("Digest P0：TWSE 指定日官方 TAIEX 價格指數解析為 finalized",
      bool(_taiex_official and _taiex_official.get("finalized") is True
           and _taiex_official.get("source") == "TWSE MI_INDEX"
           and _taiex_official.get("close") == 28123.45
           and _taiex_official.get("as_of") == "2026-12-11"),
      str(_taiex_official))
_taiex_wrong_date = dict(_taiex_fixture, date="20261210")
check("Digest P0：TWSE 回傳日期不符時拒絕 TAIEX",
      _fd._parse_twse_taiex_close(_taiex_wrong_date, "2026-12-11") is None)
import unittest.mock as _mock_taiex_endpoint
with _mock_taiex_endpoint.patch.object(_fd, "fetch_json", return_value=_taiex_fixture) as _fetch_taiex:
    _fetched_taiex = _fd._fetch_twse_taiex_close("2026-12-11")
    _fetch_taiex.assert_called_once_with(
        _fd.TWSE_MI_INDEX_IND_URL.format(d="20261211"), timeout=30, attempts=2)
check("Digest P0：TAIEX 官方收盤查詢使用已驗證的 MI_INDEX type=IND 指數端點",
      bool(_fetched_taiex and _fetched_taiex.get("finalized") is True),
      str(_fetched_taiex))
# TAIEX 目標日必須採最近已完成交易日：13:30 前使用前一交易日，收盤後使用當日。
with _mock_taiex_endpoint.patch.object(
        _fd, "_load_trade_calendar_days",
        return_value=["2026-12-11", "2026-12-15", "2026-12-16"]):
    _tz_tpe = _fd.dt.timezone(_fd.dt.timedelta(hours=8))
    _before_close = _fd._expected_trade_day(
        _fd.dt.datetime(2026, 12, 16, 11, 11, tzinfo=_tz_tpe))
    _after_close = _fd._expected_trade_day(
        _fd.dt.datetime(2026, 12, 16, 17, 30, tzinfo=_tz_tpe))
check("Digest P0：TAIEX 盤中目標日回到最近已完成交易日",
      _before_close == "2026-12-15", f"before_close={_before_close}")
check("Digest P0：TAIEX 收盤後目標日使用當日交易日",
      _after_close == "2026-12-16", f"after_close={_after_close}")
check("Digest P0：未 finalized 的 yfinance TAIEX 不進正式摘要",
      _bd._market_summary_from_twii({
          "close": 28123.45, "chg_pct": 0.44, "as_of": "2026-12-11",
          "source": "yfinance", "finalized": False,
      }, "2026-12-11") is None)
check("Digest P0：同日 TWSE finalized TAIEX 可進正式摘要",
      bool(_bd._market_summary_from_twii(_taiex_official, "2026-12-11")))
with tempfile.TemporaryDirectory() as _prov_tmp:
    _indices_path = os.path.join(_prov_tmp, "indices.json")
    _indices_doc = {"meta": {"as_of": "2026-12-11"}, "indices": [
        dict(_taiex_official, yf="^TWII")
    ]}
    with open(_indices_path, "w", encoding="utf-8") as _f:
        json.dump(_indices_doc, _f, ensure_ascii=False)
    _prov = _bd._source_provenance(_indices_path, _indices_doc)
    import hashlib as _hashlib_digest
    with open(_indices_path, "rb") as _f:
        _raw_indices = _f.read()
    check("Digest P1：provenance 記錄實際 indices.json SHA256 與 TAIEX 定稿欄位",
          _prov.get("indices_sha256") == _hashlib_digest.sha256(_raw_indices).hexdigest()
          and _prov.get("taiex_as_of") == "2026-12-11"
          and _prov.get("taiex_source") == "TWSE MI_INDEX"
          and _prov.get("taiex_finalized") is True, str(_prov))
    # 實例：12/23 凌晨補跑時 indices.json 為 12-23、月檔為 12-22，QA 因日期不一致擋下整班台股更新
    _prov_late = _bd._source_provenance(_indices_path, {"meta": {"as_of": "2026-12-10"}, "indices": _indices_doc["indices"]})
    check("Digest P1：provenance 日期取自雜湊的同一份 indices.json，不取月檔合併日期",
          _prov_late.get("indices_meta_as_of") == "2026-12-11", str(_prov_late))
import unittest.mock as _mock_digest


def _put_digest(directory, rows):
    """以月份檔格式寫入測試用摘要；rows 以 YYYYMMDD 為鍵。"""
    months = {}
    for key, row in rows.items():
        months.setdefault(f"{key[:4]}-{key[4:6]}", {})[key] = row
    for month, digests in months.items():
        with open(os.path.join(directory, f"digest-{month}.json"), "w", encoding="utf-8") as f:
            json.dump({"schema_version": "1.0.0", "month": month, "digests": digests}, f)


def _get_digest(directory, key):
    with open(os.path.join(directory, f"digest-{key[:4]}-{key[4:6]}.json"), encoding="utf-8") as f:
        return json.load(f)["digests"][key]


# Digest 索引/RSS：只收鍵與內容日期一致的正式摘要；backfill/dryrun 檔不得佔位。
with tempfile.TemporaryDirectory() as _digest_index_tmp:
    _digest_dir = os.path.join(_digest_index_tmp, "digest")
    os.makedirs(_digest_dir)
    _rss_path = os.path.join(_digest_index_tmp, "rss.xml")
    _digest_rows = {
        "20261211": {"date": "2026-12-11", "generated_at": "2026-12-12T02:00:00+00:00"},
        "20261210": {"date": "2026-12-10", "generated_at": "2026-12-11T02:00:00+00:00"},
        "backfill-2026-12-04": {"date": "2026-12-04", "generated_at": "2026-12-05T02:00:00+00:00"},
        "backfill-dryrun-2026-11-20": {"date": "2026-11-20", "generated_at": "2026-11-21T02:00:00+00:00"},
        "20261209": {"date": "2026-12-08", "generated_at": "2026-12-09T02:00:00+00:00"},
        "20261399": {"date": "2026-13-99", "generated_at": "2026-13-99T02:00:00+00:00"},
    }
    _put_digest(_digest_dir, {k: v for k, v in _digest_rows.items() if k.isdigit()})
    for _name in ("backfill-2026-12-04", "backfill-dryrun-2026-11-20"):
        with open(os.path.join(_digest_dir, _name + ".json"), "w", encoding="utf-8") as _f:
            json.dump(_digest_rows[_name], _f)
    _digest_files_before = set(os.listdir(_digest_dir))
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _digest_dir), _mock_digest.patch.object(_bd, "RSS_PATH", _rss_path):
        _bd.build_index()
        _bd.build_rss()
    with open(os.path.join(_digest_dir, "index.json"), encoding="utf-8") as _f:
        _digest_index_dates = json.load(_f)["dates"]
    with open(_rss_path, encoding="utf-8") as _f:
        _digest_rss_text = _f.read()
    check("Digest 索引只列有效正式日期且新到舊排序",
          _digest_index_dates == ["20261211", "20261210"], str(_digest_index_dates))
    check("Digest RSS 排除 backfill/dryrun 與檔名日期不符資料",
          _digest_rss_text.count("<item>") == 2
          and "backfill" not in _digest_rss_text
          and "2026-12-08" not in _digest_rss_text,
          f"items={_digest_rss_text.count('<item>')}")
    check("Digest 索引重建保留 backfill 與舊檔（不做資料刪除）",
          _digest_files_before <= set(os.listdir(_digest_dir)), "歷史/暫存來源檔應保留")

with tempfile.TemporaryDirectory() as _digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _digest_tmp):
        _prior_market = dict(_taiex_official, name="加權股價指數 (TAIEX)")
        _put_digest(_digest_tmp, {"20261211": {"date": "2026-12-11", "market": _prior_market}})
        _current_provenance = {
            "indices_sha256": "current-indices-sha256",
            "indices_meta_as_of": "2026-12-16",
            "taiex_as_of": "2026-12-16",
            "taiex_source": "yfinance",
            "taiex_finalized": False,
        }
        _bd.save_digest({"date": "2026-12-11", "generated_at": "2026-12-13T00:00:00+00:00",
                         "market": None, "source_provenance": _current_provenance,
                         "top_gainers": [], "top_losers": [], "top_score": [],
                         "industry_top": [], "industry_bottom": []})
        _saved_digest = _get_digest(_digest_tmp, "20261211")
        check("Digest P0：None 重跑保留同日既有已核驗 market",
              _saved_digest.get("market") == _prior_market, str(_saved_digest.get("market")))
        check("Digest P0：保留舊 market 時 provenance TAIEX 欄位同步舊 market、indices SHA/meta 保留本次值",
              _saved_digest.get("source_provenance", {}).get("indices_sha256") == "current-indices-sha256"
              and _saved_digest.get("source_provenance", {}).get("indices_meta_as_of") == "2026-12-16"
              and _saved_digest.get("source_provenance", {}).get("taiex_as_of") == _prior_market.get("as_of")
              and _saved_digest.get("source_provenance", {}).get("taiex_source") == _prior_market.get("source")
              and _saved_digest.get("source_provenance", {}).get("taiex_finalized") is True,
              str(_saved_digest.get("source_provenance")))
with tempfile.TemporaryDirectory() as _legacy_digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _legacy_digest_tmp):
        _legacy_market = {"name": "加權股價指數 (TAIEX)", "close": 28000.0, "chg_pct": 0.5}
        _put_digest(_legacy_digest_tmp, {"20261211": {"date": "2026-12-11", "market": _legacy_market}})
        _bd.save_digest({"date": "2026-12-11", "generated_at": "2026-12-13T00:00:00+00:00",
                         "market": None, "top_gainers": [], "top_losers": [],
                         "top_score": [], "industry_top": [], "industry_bottom": []})
        _legacy_saved = _get_digest(_legacy_digest_tmp, "20261211").get("market") or {}
        check("Digest P0：舊版同日有效 market 不被 None 清空，且明確標記未核驗",
              _legacy_saved.get("close") == 28000.0
              and _legacy_saved.get("finalized") is False
              and _legacy_saved.get("verification") == "legacy-preserved-unverified",
              str(_legacy_saved))
with tempfile.TemporaryDirectory() as _cross_date_digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _cross_date_digest_tmp):
        _put_digest(_cross_date_digest_tmp, {"20261211": {"date": "2026-12-11", "market": {
                "name": "加權股價指數 (TAIEX)", "close": 28000.0, "chg_pct": 0.5,
                "as_of": "2026-12-10",
            }}})
        _bd.save_digest({"date": "2026-12-11", "generated_at": "2026-12-13T00:00:00+00:00",
                         "market": None, "top_gainers": [], "top_losers": [],
                         "top_score": [], "industry_top": [], "industry_bottom": []})
        _cross_date_saved = _get_digest(_cross_date_digest_tmp, "20261211")
        check("Digest P0：不同日期的既有 market 不得跨日補入",
              _cross_date_saved.get("market") is None, str(_cross_date_saved.get("market")))
# Digest P0 回歸：本次新建 market 時 provenance 也必須與正規化後的 market 一致。
with tempfile.TemporaryDirectory() as _fresh_digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _fresh_digest_tmp):
        _fresh_market = dict(_taiex_official, as_of="2026-12-11", source="TWSE MI_INDEX")
        _fresh_provenance = {
            "indices_sha256": "fresh-indices-sha256",
            "indices_meta_as_of": "2026-12-11",
            "taiex_as_of": "2026/12/11",
            "taiex_source": "TWSE MI_INDEX raw variant",
            "taiex_finalized": True,
        }
        _bd.save_digest({"date": "2026-12-11", "generated_at": "2026-12-11T10:00:00+00:00",
                         "market": _fresh_market, "source_provenance": _fresh_provenance,
                         "top_gainers": [], "top_losers": [], "top_score": [],
                         "industry_top": [], "industry_bottom": []})
        _fresh_saved = _get_digest(_fresh_digest_tmp, "20261211")
        _fresh_saved_prov = _fresh_saved.get("source_provenance", {})
        check("Digest P0 回歸：新建 market 時 provenance TAIEX 欄位同步最終 market",
              _fresh_saved_prov.get("taiex_as_of") == _fresh_market.get("as_of")
              and _fresh_saved_prov.get("taiex_source") == _fresh_market.get("source")
              and _fresh_saved_prov.get("taiex_finalized") is True
              and _fresh_saved_prov.get("indices_sha256") == "fresh-indices-sha256"
              and _fresh_saved_prov.get("indices_meta_as_of") == "2026-12-11",
              str(_fresh_saved_prov))
# Digest P0 回歸：market 缺失時 provenance 也必須表達 None/False，不能殘留原始 indices 值。
with tempfile.TemporaryDirectory() as _empty_market_digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _empty_market_digest_tmp):
        _empty_market_provenance = {
            "indices_sha256": "empty-market-indices-sha256",
            "indices_meta_as_of": "2026-12-11",
            "taiex_as_of": "2026/12/11",
            "taiex_source": "yfinance",
            "taiex_finalized": False,
        }
        _bd.save_digest({"date": "2026-12-11", "generated_at": "2026-12-11T10:00:00+00:00",
                         "market": None, "source_provenance": _empty_market_provenance,
                         "top_gainers": [], "top_losers": [], "top_score": [],
                         "industry_top": [], "industry_bottom": []})
        _empty_market_saved = _get_digest(_empty_market_digest_tmp, "20261211")
        _empty_market_saved_prov = _empty_market_saved.get("source_provenance", {})
        check("Digest P0 回歸：market 缺失時 provenance TAIEX 欄位清空但 SHA/meta 保留",
              _empty_market_saved_prov.get("taiex_as_of") is None
              and _empty_market_saved_prov.get("taiex_source") is None
              and _empty_market_saved_prov.get("taiex_finalized") is False
              and _empty_market_saved_prov.get("indices_sha256") == "empty-market-indices-sha256"
              and _empty_market_saved_prov.get("indices_meta_as_of") == "2026-12-11",
              str(_empty_market_saved_prov))
# 月份檔：同月其他日期不得因重跑被清掉；損壞的月份檔不得被當成空白覆寫。
with tempfile.TemporaryDirectory() as _month_digest_tmp:
    with _mock_digest.patch.object(_bd, "DIGEST_DIR", _month_digest_tmp):
        for _day in ("2026-12-11", "2026-12-10", "2027-01-04"):
            _bd.save_digest({"date": _day, "generated_at": "2027-01-05T00:00:00+00:00", "market": None})
        check("Digest 月份檔：依月份分檔，同月其他日期保留",
              sorted(os.listdir(_month_digest_tmp)) == ["digest-2026-12.json", "digest-2027-01.json"]
              and _get_digest(_month_digest_tmp, "20261211")["date"] == "2026-12-11"
              and _get_digest(_month_digest_tmp, "20261210")["date"] == "2026-12-10",
              str(os.listdir(_month_digest_tmp)))
        _broken_month = os.path.join(_month_digest_tmp, "digest-2026-12.json")
        with open(_broken_month, "w", encoding="utf-8") as _f:
            _f.write('{"digests": {')
        try:
            _bd.save_digest({"date": "2026-12-14", "generated_at": "2027-01-05T00:00:00+00:00", "market": None})
            _broken_rejected = False
        except ValueError:
            _broken_rejected = True
        with open(_broken_month, encoding="utf-8") as _f:
            check("Digest 月份檔：檔案損壞時中止寫入並保留原檔",
                  _broken_rejected and _f.read() == '{"digests": {')
_e1 = _bd.effective_fundamentals({'eps': 22.08, 'eps_off': 98.66, 'roe': 31.7, 'roe_off': 39.77})
_e2 = _bd.effective_fundamentals({'eps': 3.0, 'eps_off': None, 'roe': 10.0, 'roe_off': None})
check("EPS 口徑：後端評分與前端同口徑（有官方年化→用年化；無→None；ROE 有官方→用官方）",
      _e1['eps'] == 98.66 and _e1['roe'] == 39.77 and _e2['eps'] is None and _e2['roe'] == 10.0,
      f"{_e1['eps']}/{_e1['roe']}/{_e2['eps']}/{_e2['roe']}")
check("EPS 口徑：摘要只計一般股票（不含 ETF／DR／特別股／權證）", "s.get('security_type') == 'stock'" in _rtext('skills/data/build_digest.py'))
check("共用：市場寬度面板只存在 mklab-core.js（industry 頁不得重寫）",
      'const BreadthPanel' in _rtext('assets/js/mklab-core.js')
      and 'const BUCKETS' not in _rtext('mklab-stock-industry.html'))
_shell_pages = {f: _rtext(f) for f in glob.glob('*.html')}
check("共用：每頁的頁首／抽屜／頁尾都來自 assets/js/page-shell.js（頁面不得另寫一份）",
      all('<script src="assets/js/page-shell.js"' in t and 'id="utilbar"' not in t
          and 'id="drawer"' not in t and 'class="footer"' not in t for t in _shell_pages.values()),
      ",".join(f for f, t in _shell_pages.items() if 'page-shell.js' not in t))
sys.path.insert(0, os.path.join(ROOT, "skills", "qa-gate"))
from check_html_health import StructureChecker as _ShellHealth


def _shell_msgs(body):
    _h = _ShellHealth()
    _src = f"<html><head></head><body>{body}<main><table></table></main></body></html>"
    _h.feed(_src)
    return _h.report("fake.html", _src)


_shell_tag = '<script src="assets/js/page-shell.js"></script>'
check("HTML 健康檢查：共用外框可通過；位置錯、加 defer、重複寫或完全沒有外框都要擋下",
      not _shell_msgs(_shell_tag) and _shell_msgs("<p></p>" + _shell_tag)
      and _shell_msgs('<script src="assets/js/page-shell.js" defer></script>')
      and _shell_msgs(_shell_tag + '<nav></nav>') and _shell_msgs(""))
check("共用：ETF 成份股只讀 data/etf-holdings.json（頁面不得內嵌一份會過期的副本）",
      not any('etfHoldingsEmbedded' in t for t in _shell_pages.values()))
check("共用：黃標資料日期由 MKLAB.loadFreshness 統一載入，且失敗不顯示『示意資料』",
      'async function loadFreshness' in _rtext('assets/js/mklab-core.js')
      and '示意資料' not in _rtext('assets/js/mklab-core.js'))

# 評分公式單一來源：data/scoring-config.json（前端 index.html、後端 build_digest.py、文件 help.html）
_sc = _jload('data/scoring-config.json')
check("評分設定含 5 個評分項", len(_sc.get('components', [])) == 5, f"實際 {len(_sc.get('components', []))} 項")
check("評分設定含公式說明與更新日",
      bool(_sc.get('meta', {}).get('formula')) and bool(_sc.get('meta', {}).get('updated')))
_idx_txt = _rtext('index.html')
check("前端 index.html 讀取評分設定（未硬寫舊公式）",
      'scoring-config' in _idx_txt and 'Math.min(40, roe * 1.2)' not in _idx_txt)
_bd_txt = _rtext('skills/data/build_digest.py')
check("後端 build_digest.py 讀取評分設定（未硬寫舊公式）",
      'scoring-config' in _bd_txt and 'min(40, roe * 1.2)' not in _bd_txt)
check("help.html 標示評分設定的唯一來源",
      'scoring-config' in _rtext('mklab-stock-help.html'))
# 依設定試算：roe=20 / pe=15 / pb=2 / eps=10 / chg=5 → 24+15+12+3+5 = 59.0
_smp = {'roe': 20, 'pe': 15, 'pb': 2, 'eps': 10, 'chg': 5}
_tot = 0.0
for _c in _sc['components']:
    _v = _smp[_c['key']]
    _x = (_c['base'] - _v) if _c.get('direction') == 'low' else (_v - _c['base'])
    _tot += min(_c['max'], _x * _c['coef'])
check("評分公式試算符合預期（59.0）", round(_tot, 1) == 59.0, f"實算 {round(_tot, 1)}")
# 缺欄位不得計分（不得補 0）：compute_score 只要有一個欄位是 None 就回 None
def _score_or_none(row):
    for _c in _sc['components']:
        if row.get(_c['key']) is None:
            return None
    return 1.0
check("評分公式缺欄位不計分（不補 0）",
      _score_or_none({'roe': 20, 'pe': None, 'pb': 2, 'eps': 10, 'chg': 5}) is None
      and _score_or_none(_smp) is not None)


# ── 契約一致性測試（2026-11-26 方案 B）：scanner(qa_gate) 與 verdict 對同一報告
#    的行為必須符合各自獨立的預期結果（不只互相比對）。契約已併入
#    ci_qa_verdict.py（qa_gate 匯入同一常數），此組測試固化「兩端不漂移」。
sys.path.insert(0, os.path.join(_REPO_ROOT, "scripts"))
sys.path.insert(0, os.path.join(_REPO_ROOT, "skills", "qa-gate"))
import ci_qa_verdict as _verdict  # noqa: E402
import qa_gate as _qg  # noqa: E402

check("契約匯入一致：qa_gate 與 verdict 的 EXPECTED_CHECKS_TOTAL 同源",
      _qg.EXPECTED_CHECKS_TOTAL is _verdict.EXPECTED_CHECKS_TOTAL
      and _qg.REQUIRED_CHECKS == _verdict.REQUIRED_CHECKS,
      f"TOTAL={_verdict.EXPECTED_CHECKS_TOTAL} required={len(_verdict.REQUIRED_CHECKS)}")

def _mk_report(nc=69, statuses=None, errors=None, warnings=None, allow=None,
               required=None, schema="2.0", expected=None, names=None):
    """產出合成 QA 報告（獨立預期結果的基準）。

    前 len(required) 檢查使用 required_checks 的真實名稱（否則 verdict 的
    「必要檢查漏跑」會擋掉一切合成報告），其餘為 c{i}。statuses 依序取用或輪替。
    """
    st = list(statuses or [])
    req = list(_verdict.REQUIRED_CHECKS)
    rows = []
    for i in range(nc):
        if i < len(req):
            name = req[i]
        else:
            name = names[i] if names and i < len(names) else f"c{i}"
        s = st[i % len(st)] if st else "PASS"
        rows.append({"cat": "T", "name": name, "status": s, "detail": "x"})
    e = sum(1 for r in rows if r["status"] == "ERROR") if errors is None else errors
    w = sum(1 for r in rows if r["status"] == "WARNING") if warnings is None else warnings
    return {"schema_version": schema, "scan_completed": True,
            "allow_deploy": (e == 0) if allow is None else allow,
            "errors": e, "warnings": w,
            "expected_checks": nc if expected is None else expected,
            "required_checks": list(_verdict.REQUIRED_CHECKS) if required is None else required,
            "checks": rows}

def _v(report_bytes):
    """跑 verdict main()，回傳 exit code（0=ALLOW、1=BLOCK/無效）。"""
    p = "/tmp/qa-consistency-report.json"
    with open(p, "wb") as f:
        f.write(report_bytes)
    r = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0,'scripts'); "
                        "sys.exit(__import__('ci_qa_verdict').main([sys.argv[1]]))", p],
                       capture_output=True, text=True, timeout=120)
    return r.returncode

_E = _verdict.EXPECTED_CHECKS_TOTAL  # 契約單一真相源（2026-11-29 起不再硬編碼，防契約調整時測試過時）
check(f"一致性：{_E} 項全 PASS → verdict ALLOW", _v(json.dumps(_mk_report(_E)).encode()) == 0, "ALLOW")
check("一致性：WARNING-only → verdict ALLOW（allow_deploy 不誤擋）",
      _v(json.dumps(_mk_report(_E, statuses=["WARNING"])).encode()) == 0, "ALLOW")
check("一致性：ERROR 報告 → verdict BLOCK（fail closed）",
      _v(json.dumps(_mk_report(_E, statuses=["ERROR"])).encode()) == 1, "BLOCK")
check("一致性：偽造縮減 required_checks → 拒（契約真值比對）",
      _v(json.dumps(_mk_report(_E, required=_verdict.REQUIRED_CHECKS[:3])).encode()) == 1, "拒")
check("一致性：偽造 expected_checks（自報 60 實總）→ 拒（統計交叉重算）",
      _v(json.dumps(_mk_report(_E, expected=60)).encode()) == 1, "拒")
check("一致性：重複檢查名 → 拒（湊數）",
      _v(json.dumps(_mk_report(_E, names=[f"n{i % 5}" for i in range(_E)])).encode()) == 1, "拒")
check("一致性：統計不一致（errors 欄 0 但含 ERROR）→ 拒",
      _v(json.dumps(_mk_report(_E, statuses=["ERROR"], errors=0)).encode()) == 1, "拒")
check("一致性：allow_deploy 與 ERROR 不一致 → 拒",
      _v(json.dumps(_mk_report(_E, statuses=["ERROR"], allow=True)).encode()) == 1, "拒")
check("一致性：錯誤 schema_version → 拒",
      _v(json.dumps(_mk_report(_E, schema="9.9")).encode()) == 1, "拒")
check("一致性：未知 status 字串 → 拒",
      _v(json.dumps(_mk_report(_E, statuses=["OK!"])).encode()) == 1, "拒")
check(f"一致性：少跑一項（{_E - 1}/{_E}）→ 拒（漏跑防護）",
      _v(json.dumps(_mk_report(_E - 1)).encode()) == 1, "拒")
check(f"一致性：{_E + 2} 項（條件式項合法增加，上限不設）→ ALLOW",
      _v(json.dumps(_mk_report(_E + 2)).encode()) == 0, "ALLOW")

def _grouped_report(fixed, dynamic):
    """fixed 項固定檢查＋dynamic 條資料規則警告。"""
    names = [f"[DYNAMIC_{i}] 動態資料警告" for i in range(dynamic)]
    report = _mk_report(fixed + dynamic, names=[f"c{i}" for i in range(fixed)] + names)
    for row in report["checks"][fixed:]:
        row["cat"] = "Data"
    return report

check("一致性：資料警告數量不影響固定檢查完整性",
      all(_v(json.dumps(_grouped_report(_E - 1, d)).encode()) == 0 for d in (1, 4, 9)), "ALLOW")
check("一致性：固定檢查少一項仍拒絕（即使有多條資料警告）",
      _v(json.dumps(_grouped_report(_E - 2, 9)).encode()) == 1, "拒")
check("一致性：報告損壞（非法 JSON）→ 拒", _v(b"{broken") == 1, "拒")
check("一致性：重複 JSON key → 拒", _v(b'{"a":1,"a":2}') == 1, "拒")
check("一致性：NaN 常數 → 拒", _v(b'{"schema_version":"2.0","x":NaN}') == 1, "拒")

# 個股 K 線檔：每檔行情都有對應 K 線，且最後一筆與行情收盤一致
import os as _os
# 2026-11-25：尚未上市的標的（listing_date 晚於今天）沒有行情→不應要求 K 線檔
# （實證 00419A 主動施羅德AI台股：官方清單已登錄、11-26 掛牌）
# 2026-11-26：掛牌日「當天」收盤前也沒有 K 線（第一根要收盤後才有）→豁免條件
# 收緊為「昨天以前掛牌才要求」；當天掛牌的明天 kline 班自然納入
import datetime as _dt_mod
_today = _dt_mod.date.today().isoformat()
# 2026-12-02（Ivan 指示）：掛牌日起 3 天寬限期（data_rules.LISTING_GRACE_DAYS）——
# 新掛牌標的的快照/kline/官方收錄都有延遲，3 天內不應讓 Actions 紅燈；滿 3 天仍缺才報錯。
_kl_eligible = [x for x in S if _dr.listing_date_eligible(x.get('listing_date'), _today)]
kl_missing = [x['sym'] for x in _kl_eligible
              if not _os.path.exists(f"data/kline/{x['sym']}.json")]
check("個股 K 線檔覆蓋所有已上市股票（未上市＋掛牌 3 天內豁免）", len(kl_missing)==0, f"缺 {len(kl_missing)} 檔")
bad_last=[]
for x in S[:200]:
    pth=f"data/kline/{x['sym']}.json"
    if _os.path.exists(pth):
        kd=_jload(pth)
        if kd['rows'] and abs(kd['rows'][-1][4]-x['price'])>1e-6: bad_last.append(x['sym'])
check("個股 K 線最新收盤與行情一致（抽樣 200 檔）", len(bad_last)==0, f"不一致 {bad_last[:5]}")


# ETF 分類新規則
cl={e['sym']:e['categories'] for e in _jload('data/etf-classified.json')['etfs']}
check("分類：0050 為被動市值型", 'market_cap' in cl.get('0050',[]))
check("分類：00850/00923 為被動市值型+主題型", all(x in cl.get(k,[]) for k in ['00850','00923'] for x in ['market_cap','theme']))
check("分類：0052、00757 為主題型", 'theme' in cl.get('0052',[]) and 'theme' in cl.get('00757',[]))
check("分類：A 尾碼寬基為主動市值型", all('active_cap' in cl.get(k,[]) for k in ['00985A','00991A','00994A','00403A','00415A']))
check("分類：K/C/M/S/V 尾碼為外幣型", all('fx' in v for k,v in cl.items() if k[-1:] in 'KCMSV'))


# TPEx ETF 篩選：官方清單內代號必須保留（修正純數字 ETF 漏抓）
fd=_rtext('skills/data/fetch_data.py')
check("P0-1 TPEx 分類以官方 ETF 清單判定（classify_security + load_etf_reference）", "def classify_security" in fd and "def load_etf_reference" in fd and "etf-meta.json" in fd and "tpex_candidates" in fd and "if keep_record(sid) and (sid in _etf_ref" not in fd)
# 價格提醒：儲存邏輯存在且會判斷是否觸發
wl=_rtext('mklab-stock-watchlist.html')
check("Watchlist 價格提醒已實作（儲存與觸發判斷）", "function alertText" in wl and "mklab-price-alerts" in wl and "尚未啟用" not in wl)


# 指數替代 ETF 持股：設定與解析
import importlib.util as _ilu
_spec=_ilu.spec_from_file_location("fih","skills/data/fetch_index_holdings.py"); _fih=_ilu.module_from_spec(_spec); _spec.loader.exec_module(_fih)
_cfg=_jload('data/index-proxy.json')
check("指數替代 ETF 設定含 VOO/DIA/QQQ/SOXX", {f['key'] for f in _cfg['funds']}=={'VOO','DIA','QQQ','SOXX'})
def _su(srcs):  # 來源可能是字串，或 {"url": ..., "expected_min": ...} 物件
    return [s["url"] if isinstance(s, dict) else s for s in srcs]
_voo=[f for f in _cfg['funds'] if f['key']=='VOO'][0]
if os.path.exists('data/raw/official/VOO_holdings.csv'):
    _man=[x for x in _su(_voo['sources']) if x.startswith('manual_upload:')][0]; _d,_u=_fih.load_source(_man); _h=_fih.parse_bytes(_d,_u)
    check("VOO 持股檔解析並通過驗證（真實檔）", len(_h)>=480 and (_fih.validate(_voo,_h) or True))
check("持股解析：iShares 型表頭", len(_fih.parse_table([["Ticker","Name","Weight (%)"],["NVDA","NVIDIA","8.5"]]))==1)
_bad_ok=False
try:
    _fih.validate(_voo,[{'ticker':'A%d'%i,'name':'','weight_pct':1.0} for i in range(500)])
except ValueError:
    _bad_ok=True
check("持股驗證：權重加總異常會被擋下（真實邏輯）", _bad_ok)


# 排程：資料 job 併發排隊；每週 ROE 只補非官方的一般股票
wf2=_rtext('.github/workflows/daily-update.yml')
check("排程併發控制（資料工作維持 data-update 群組，監控獨立隔離）", "concurrency:" in wf2 and "data-update" in wf2 and "schedule-miss-audit" in wf2)
fd2=_rtext('skills/data/fetch_data.py')
check("每週 ROE 補值排除官方財報與 ETF", 'fund_src") != "TWSE_OFFICIAL"' in fd2)
_pr=_jload('data/index-proxy.json')
check("VOO 設定為每月更新", any(f['key']=='VOO' and f.get('freq')=='monthly' for f in _pr['funds']))
check("ETF 資料網址已記錄（VOO/VTI/VUG/VTV/BND）", {e['ticker'] for e in _jload('data/etf-source-urls.json')['etfs']}=={'VOO','VTI','VUG','VTV','BND'})
check("說明頁含 ETF 資料網址表", 'ETF 資料來源網址' in _rtext('mklab-stock-help.html'))

# 排程註冊一致性：job 的 if 條件引用的 cron 必須真的註冊在 on.schedule，否則該 job 永遠不會自動執行
# （曾發生：global-history「30 22」與 index-holdings「45 22」兩個 job 條件有寫、排程從來沒註冊 → 從未自動跑過）
_reg = set(re.findall(r'^\s+- cron:\s*"([^"]+)"', wf2, re.M))
_ref = set(re.findall(r"github\.event\.schedule\s*==\s*'([^']+)'", wf2))
check("排程：job 引用的 cron 都已註冊在 on.schedule", _ref <= _reg and bool(_ref), f"未註冊 {sorted(_ref - _reg)}")

# CI 併發與推送（2026-11-02）
# 曾發生：為了序列化 push 而給 8 個 job 加上同一個 job 級 concurrency group，但 queue 預設 single
# （同 group 只能 1 執行中 + 1 pending），workflow_dispatch 一次觸發 8 個 job 時 6 個 sibling
# 在 2 秒內被 "Canceling since a higher priority waiting request for mklab-git-push exists" 取消。
_job_ct = len(re.findall(r'^    concurrency:$', wf2, re.M))  # 每個 job 恰好一個 job 級 concurrency 區塊（workflow 層級縮排為 0，不會被算到）
_group_ct = len(re.findall(r'^\s+group:\s*mklab-git-push\s*$', wf2, re.M))
_queue_ct = len(re.findall(r'^\s+queue:\s*max\s*$', wf2, re.M))
check("CI：job 級 concurrency 每個 group 都必須有 queue: max（否則 sibling job 互相取消）",
      _group_ct == _job_ct and _queue_ct == _job_ct, f"jobs={_job_ct} group={_group_ct} queue:max={_queue_ct}")

# 五個資料 job 共用同一把推送鎖：到期判斷只留一份，且每個 job 都要有執行上限（否則卡住會占鎖 6 小時）
_data_jobs = ("tw-stock", "tw-etf", "us-stock", "us-etf", "global-market")
_job_bodies = [re.split(r'\n  [a-z0-9-]+:\n', wf2.split(f"\n  {j}:\n", 1)[1], maxsplit=1)[0] for j in _data_jobs]
check("CI：資料 job 都用共用 scripts/due_gate.sh 且設定 timeout-minutes",
      "ckd(){" not in wf2 and all("source scripts/due_gate.sh" in b and re.search(r"^    timeout-minutes: \d+", b, re.M)
                                    for b in _job_bodies))

# 推送腳本會 git merge 遠端分岔歷史 → 淺層 checkout（預設 depth=1）合併必定失敗，必須 fetch-depth: 0
# 2026-11-30 修正：原斷言「fetch-depth:0 次數 == concurrency 數」在 retry-or-report 補 checkout 後誤報
# （該 job 無 job 級 concurrency 但也需要完整歷史）——改為「每個 actions/checkout 都配 fetch-depth: 0，
#   且資料 job（有 concurrency 者）至少各一個 checkout」。
_co_ct = len(re.findall(r'uses:\s*actions/checkout@', wf2))
_fd_ct = len(re.findall(r'^\s+fetch-depth:\s*0\s*$', wf2, re.M))
check("CI：每個 actions/checkout 都要 fetch-depth: 0（淺層歷史無法 merge 遠端分岔，推送會失敗）",
      _co_ct == _fd_ct and _fd_ct >= _job_ct, f"jobs={_job_ct} checkout={_co_ct} fetch-depth:0={_fd_ct}")

# 推送邏輯單一實作：8 個 job 共用 scripts/ci_commit_push.sh，且不得再用會被舊 checkout 覆蓋新資料的 -X ours
_ci_push_raw = _rtext('scripts/ci_commit_push.sh')
_ci_push = re.sub(r'^\s*#.*$', '', _ci_push_raw, flags=re.M)  # 註解裡會提到 -X ours 這個「錯誤示範」，比對要排除註解
check("CI：每個 job 的推送步驟都走共用腳本 scripts/ci_commit_push.sh（不再各 job 各寫一套）",
      wf2.count('bash scripts/ci_commit_push.sh') == _job_ct and 'git config user.name' not in wf2,
      f"jobs={_job_ct} 呼叫={wf2.count('bash scripts/ci_commit_push.sh')}")
# 2026-11-25 設計決策（採納 ChatGPT v2.1 push 腳本）：合併衝突不再以 -X theirs 自動挑版本
# （theirs 會靜默丟棄本次新產生的資料）——衝突即中止、不推送，由人工或下一輪排程處理。
# 正常排程的遠端基準是自己的祖先（無 merge 需求），過時重寫會被下一輪正常資料以
# fast-forward 取代——「資料新鮮度守門」行為測試在衝突中止設計下依然通過。
check("CI：推送合併衝突中止（不得用 -X ours／-X theirs 自動挑版本，見 _conflict_abort_ok）",
      '-X ours' not in wf2 and '-X ours' not in _ci_push and '-X theirs' not in _ci_push)
# 2026-11-25 整合（ChatGPT 版決策）：推送重試改由 _push_retry_ok「行為測試」驗證
# （pre-receive 拒絕一次→Attempt 2/5→成功發布），不再比對腳本字面語法——
# 字面斷言在重試語法調整時會碎（原 until→for 已碎過一次），行為測試驗的是真正結果。

# 資料新鮮度守門：重現 2026-11-03 事故
# （過時 checkout 的整檔重寫在 merge 時勝出，讓 stocks.json 由 11-02 退回 10-30，
#   造成 stocks.json 與 history/industry 不一致）→ 推送前必須比對日期、只採最新版本。
def _freshness_guard_ok():
    import shutil as _sh
    t = tempfile.mkdtemp()

    def git(*a, cwd=t):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    try:
        git("init", "-q", "--bare", "--initial-branch=main", "origin.git")
        seed = os.path.join(t, "seed")
        os.makedirs(os.path.join(seed, "data")); os.makedirs(os.path.join(seed, "scripts"))
        with open(os.path.join(seed, "data/stocks.json"), "w") as f:
            f.write('{"meta":{"as_of":"2026-10-30"},"stocks":[{"sym":"2330","price":100}]}')
        # 2026-11-25：freshness v2 對守門範圍內檔案不存在採 fail closed（exit 1）——
        # fixture 必須齊備 data/industry.json（正式 repo 中為 tracked 檔，永遠存在）。
        with open(os.path.join(seed, "data/industry.json"), "w") as f:
            f.write('{"meta":{"as_of":"2026-10-30"},"industries":{}}')
        git("init", "-q", "-b", "main", cwd=seed)
        # 2026-11-25：v2.0 push 腳本要求 QA gate 存在（合併後必跑）——fixture 以 stub
        # 佈署 QA 核心測試替身（--recover 委託正式 freshness 實作、--gate mock PASS）。
        # （2026-11-25 整合 ChatGPT 版：stub 直接覆寫副本比 QA_GATE_PATH 間接層更簡潔。）
        for fn in ("ci_commit_push.sh",):
            _sh.copy(os.path.join("scripts", fn), os.path.join(seed, "scripts", fn))
        _seed_qa_core(seed)
        idn = ["-c", "user.email=t@t", "-c", "user.name=t"]
        git(*idn, "add", "-A", cwd=seed); git(*idn, "commit", "-q", "-m", "seed", cwd=seed)
        git("remote", "add", "origin", os.path.join(t, "origin.git"), cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        # B：過時 job 先推（日期仍是 10-30 的整檔重寫）
        b = os.path.join(t, "B"); git("clone", "-q", os.path.join(t, "origin.git"), "B", cwd=t)
        p = os.path.join(b, "data/stocks.json")
        d = _jload(p); d["stocks"][0]["roe_off"] = 39.8
        json.dump(d, open(p, "w", encoding="utf-8"))
        git(*idn, "add", "-A", cwd=b); git(*idn, "commit", "-q", "-m", "B 過時重寫", cwd=b)
        git("push", "-q", "origin", "main", cwd=b)
        # A：本機已是較新的 11-02，用共用腳本推送
        a = os.path.join(t, "A"); git("clone", "-q", os.path.join(t, "origin.git"), "A", cwd=t)
        p = os.path.join(a, "data/stocks.json")
        d = _jload(p); d["meta"]["as_of"] = "2026-11-02"; d["stocks"][0]["price"] = 2370
        json.dump(d, open(p, "w", encoding="utf-8"))
        r = subprocess.run(["bash", "scripts/ci_commit_push.sh", "A 每日更新", "data/"],
                           cwd=a, capture_output=True, text=True, timeout=300)
        final = json.loads(git("show", "main:data/stocks.json", cwd=os.path.join(t, "origin.git")).stdout)
        ok = r.returncode == 0 and final["meta"]["as_of"] == "2026-11-02" and final["stocks"][0]["price"] == 2370
        return ok, f"rc={r.returncode} 遠端 as_of={final['meta']['as_of']} price={final['stocks'][0]['price']}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    finally:
        _sh.rmtree(t, ignore_errors=True)


_fresh_ok, _fresh_detail = _freshness_guard_ok()
check("CI：資料新鮮度守門（過時整檔重寫不得讓資料倒退）", _fresh_ok, _fresh_detail)


def _push_retry_ok():
    """行為測試（2026-11-25 整合 ChatGPT 版）：遠端第一次推送拒絕（模擬其他 job 插隊的
    非快進競態），腳本必須重試並最終成功發布——不只比對腳本字面有重試迴圈，而是實際跑。"""
    import shutil as _sh
    t = tempfile.mkdtemp()

    def git(*a, cwd=t):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)

    idn = ["-c", "user.email=t@t", "-c", "user.name=t"]
    try:
        git("init", "-q", "--bare", "--initial-branch=main", "origin.git")
        seed = os.path.join(t, "seed")
        os.makedirs(os.path.join(seed, "data")); os.makedirs(os.path.join(seed, "scripts"))
        for fn, txt in (("data/stocks.json", '{"meta":{"as_of":"2026-10-30"},"stocks":[{"sym":"2330","price":100}]}'),
                        ("data/industry.json", '{"meta":{"as_of":"2026-10-30"},"industries":{}}')):
            with open(os.path.join(seed, fn), "w") as f:
                f.write(txt)
        for fn in ("ci_commit_push.sh",):

            _sh.copy(os.path.join("scripts", fn), os.path.join(seed, "scripts", fn))

        _seed_qa_core(seed)
        git("init", "-q", "-b", "main", cwd=seed)
        git(*idn, "add", "-A", cwd=seed); git(*idn, "commit", "-q", "-m", "seed", cwd=seed)
        git("remote", "add", "origin", os.path.join(t, "origin.git"), cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        # pre-receive hook：標記檔存在時拒絕一次（模擬非快進競態），然後移除標記
        hook = os.path.join(t, "origin.git", "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write('#!/bin/sh\nif [ -f "$GIT_DIR/reject_once" ]; then rm -f "$GIT_DIR/reject_once"; '
                    'echo "simulated concurrent push" >&2; exit 1; fi\nexit 0\n')
        os.chmod(hook, 0o755)
        open(os.path.join(t, "origin.git", "reject_once"), "w").close()
        w = os.path.join(t, "W"); git("clone", "-q", os.path.join(t, "origin.git"), "W", cwd=t)
        git(*idn, "config", "user.name", "t", cwd=w); git(*idn, "config", "user.email", "t@t", cwd=w)
        p = os.path.join(w, "data/stocks.json")
        d = _jload(p); d["stocks"][0]["price"] = 2370
        json.dump(d, open(p, "w", encoding="utf-8"))
        os.makedirs(os.path.join(w, "scripts"), exist_ok=True)
        for fn in ("ci_commit_push.sh",):

            _sh.copy(os.path.join(seed, "scripts", fn), os.path.join(w, "scripts", fn))

        _seed_qa_core(w)
        r = subprocess.run(["bash", "scripts/ci_commit_push.sh", "retry test", "data/stocks.json"],
                           cwd=w, capture_output=True, text=True, timeout=300)
        final = json.loads(git("show", "main:data/stocks.json", cwd=os.path.join(t, "origin.git")).stdout)
        retried = "Attempt 2/5" in r.stdout
        ok = r.returncode == 0 and retried and final["stocks"][0]["price"] == 2370
        return ok, f"rc={r.returncode} 重試={retried} 遠端 price={final['stocks'][0]['price']}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    finally:
        _sh.rmtree(t, ignore_errors=True)


_retry_ok, _retry_detail = _push_retry_ok()
check("CI：推送被拒（並發非快進）時會重試並最終發布（行為測試）", _retry_ok, _retry_detail)


def _conflict_abort_ok():
    """行為測試（2026-11-25 整合 ChatGPT v2.1）：本機與遠端改了同一行資料 →
    腳本必須中止、不推送、不留下未完成的合併（不再以 -X theirs 靜默挑版本）。"""
    import shutil as _sh
    t = tempfile.mkdtemp()

    def git(*a, cwd=t):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)

    idn = ["-c", "user.email=t@t", "-c", "user.name=t"]
    try:
        git("init", "-q", "--bare", "--initial-branch=main", "origin.git")
        seed = os.path.join(t, "seed")
        os.makedirs(os.path.join(seed, "data")); os.makedirs(os.path.join(seed, "scripts"))
        for fn, txt in (("data/stocks.json", '{"meta":{"as_of":"2026-10-30"},"stocks":[{"sym":"2330","price":100}]}'),
                        ("data/industry.json", '{"meta":{"as_of":"2026-10-30"},"industries":{}}')):
            with open(os.path.join(seed, fn), "w") as f:
                f.write(txt)
        for fn in ("ci_commit_push.sh",):

            _sh.copy(os.path.join("scripts", fn), os.path.join(seed, "scripts", fn))

        _seed_qa_core(seed)
        git("init", "-q", "-b", "main", cwd=seed)
        git(*idn, "add", "-A", cwd=seed); git(*idn, "commit", "-q", "-m", "seed", cwd=seed)
        git("remote", "add", "origin", os.path.join(t, "origin.git"), cwd=seed)
        git("push", "-q", "origin", "main", cwd=seed)
        # 本機先 clone（基底仍是 seed），之後遠端才推新版本，兩邊才會真正衝突
        w = os.path.join(t, "W"); git("clone", "-q", os.path.join(t, "origin.git"), "W", cwd=t)
        git(*idn, "config", "user.email", "t@t", cwd=w); git(*idn, "config", "user.name", "t", cwd=w)
        # 遠端：另一個 job 先推了同一行的不同數值
        o = os.path.join(t, "O"); git("clone", "-q", os.path.join(t, "origin.git"), "O", cwd=t)
        git(*idn, "config", "user.email", "t@t", cwd=o); git(*idn, "config", "user.name", "t", cwd=o)
        d = _jload(os.path.join(o, "data/stocks.json")); d["stocks"][0]["price"] = 2300
        json.dump(d, open(os.path.join(o, "data/stocks.json"), "w", encoding="utf-8"))
        git(*idn, "commit", "-qam", "remote update", cwd=o); git("push", "-q", "origin", "main", cwd=o)
        remote_before = git("rev-parse", "main", cwd=os.path.join(t, "origin.git")).stdout.strip()
        # 本機：同一行改成另一個數值，尚未 commit
        d = _jload(os.path.join(w, "data/stocks.json")); d["stocks"][0]["price"] = 2370
        json.dump(d, open(os.path.join(w, "data/stocks.json"), "w", encoding="utf-8"))
        os.makedirs(os.path.join(w, "scripts"), exist_ok=True)
        for fn in ("ci_commit_push.sh",):

            _sh.copy(os.path.join(seed, "scripts", fn), os.path.join(w, "scripts", fn))

        _seed_qa_core(w)
        r = subprocess.run(["bash", "scripts/ci_commit_push.sh", "conflict test", "data/stocks.json"],
                           cwd=w, capture_output=True, text=True, timeout=300)
        remote_after = git("rev-parse", "main", cwd=os.path.join(t, "origin.git")).stdout.strip()
        merge_left = os.path.exists(os.path.join(w, ".git", "MERGE_HEAD"))
        aborted = "Merge conflict with remote" in r.stderr
        ok = r.returncode != 0 and aborted and remote_after == remote_before and not merge_left
        return ok, f"rc={r.returncode} 中止={aborted} 遠端未變={remote_after == remote_before} 未完成合併={merge_left}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    finally:
        _sh.rmtree(t, ignore_errors=True)


_conflict_ok, _conflict_detail = _conflict_abort_ok()
check("CI：本機與遠端衝突時中止、不推送、不留下未完成合併（行為測試）", _conflict_ok, _conflict_detail)

# 指數替代 ETF 來源（2026-11-02：data/index-holdings/ 曾經 0 檔，job 卻顯示 success）
_pr2 = {f['key']: f for f in _cfg['funds']}
check("指數替代 ETF：已移除實測 404 的 SSGA 舊網址（無 -en- 的 holdings-daily-us-dia.xlsx）",
      not any(s.endswith('holdings-daily-us-dia.xlsx') for f in _pr2.values() for s in _su(f['sources'])))
check("指數替代 ETF：每檔都明確設定 min_weight_total（來源只提供部分持股時，逐檔設定門檻而非放寬全體）",
      all('min_weight_total' in f for f in _pr2.values()))
_floor_ok = False
try:
    _fih.validate({'key': 'X', 'expected_min': 1, 'expected_max': 10, 'min_weight_total': 90,
                   'issuer': '', 'index': ''}, [{'ticker': 'AAA', 'name': '', 'weight_pct': 50.0}])
except ValueError:
    _floor_ok = True
check("指數替代 ETF：低於該基金 min_weight_total 會被擋下", _floor_ok)

# VOO 自動來源（2026-11-03）：Vanguard 的 {TICKER}-AdditionalFundData 回傳 JSON（非表格），
# 舊版 parse_bytes 只認 HTML/XLSX/CSV → VOO 只能靠手動檔，等於沒有自動更新。
_vj = {"holdingDetails": {
    "asOfDate": "09/30/2026",
    "equityHoldings": [
        {"ticker": "NVDA", "securityLongDescription": "NVIDIA Corp", "marketValuePercentage": "8.39%"},
        {"ticker": "AAPL", "securityLongDescription": "Apple Inc", "marketValuePercentage": "7.38%"},
        {"ticker": "", "securityLongDescription": "CASH", "marketValuePercentage": "0.05%"}],
    "shortTermReservesHoldings": [{"ticker": "CMT001142", "marketValuePercentage": "0.05%"}],
    "derivativeHoldings": [{"ticker": "ESZ6", "marketValuePercentage": "0.03%"}]}}
_vj_bytes = json.dumps(_vj).encode()
_vh = _fih.parse_bytes(_vj_bytes, "https://investor.vanguard.com/irr/funds/profile/VOO-AdditionalFundData")
check("指數替代 ETF：Vanguard JSON 可解析（只取股票部位、濾掉無代號列）",
      [x['ticker'] for x in _vh] == ["NVDA", "AAPL"] and _vh[0]['weight_pct'] == 8.39
      and _vh[0]['name'] == 'NVIDIA Corp', f"{[(x['ticker'], x['weight_pct']) for x in _vh]}")
check("指數替代 ETF：Vanguard 持股基準日可解析為 ISO 日期（月更新來源需可追溯版本）",
      _fih.source_asof(_vj_bytes) == '2026-09-30', f"{_fih.source_asof(_vj_bytes)}")
check("指數替代 ETF：VOO 以官方端點優先（自動），手動檔僅為備援",
      str(_pr2['VOO']['sources'][0]).startswith('https://investor.vanguard.com/irr/funds/profile/VOO'),
      f"{_pr2['VOO']['sources'][0]}")
_voo_file = _jload('data/index-holdings/VOO.json')
check("指數替代 ETF：VOO 產出記錄來源與持股基準日",
      str(_voo_file.get('source', '')).startswith('http') and bool(_voo_file.get('holdings_asof')),
      f"source={str(_voo_file.get('source'))[:52]} asof={_voo_file.get('holdings_asof')}")

# QQQ 官方來源（2026-11-03）：官方持股頁對非瀏覽器 406 且表格由 JS 載入，
# 但網站背後的公開 API（dng-api.invesco.com）可直接取得完整持股 → 舊版只能靠免費備援的前 25 大（權重 71%）
_ij = {"effectiveDate": "2026-11-03", "totalNumberOfHoldings": 5, "holdings": [
    {"ticker": "AAPL", "issuerName": "Apple Inc", "percentageOfTotalNetAssets": 8.132807, "securityTypeName": "Common Stock"},
    {"ticker": "NVDA", "issuerName": "NVIDIA Corp", "percentageOfTotalNetAssets": 8.021035, "securityTypeName": "Common Stock"},
    {"ticker": "", "issuerName": "US DOLLAR", "percentageOfTotalNetAssets": 0.5, "securityTypeName": "Currency"},
    {"ticker": "ESZ6", "issuerName": "S&P500 EMINI FUT", "percentageOfTotalNetAssets": 0.03, "securityTypeName": "Index Future"}]}
_ib = json.dumps(_ij).encode()
_ih = _fih.parse_bytes(_ib, "https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/46090E103/holdings/fund")
check("指數替代 ETF：Invesco 官方 API JSON 可解析（只取股票部位、排除現金與期貨）",
      [x['ticker'] for x in _ih] == ["AAPL", "NVDA"] and _ih[0]['weight_pct'] == 8.1328, f"{_ih}")
check("指數替代 ETF：Invesco effectiveDate 可解析為 ISO 日期", _fih.source_asof(_ib) == '2026-11-03')
_qfile = _jload('data/index-holdings/QQQ.json')
check("指數替代 ETF：QQQ 產出為完整持股（≥95 檔、權重 ≥95%、來源為官方 API 或 TickerInside 備援——iShares 對資料中心 IP 403，備援為 README 明載合法路徑）",
      _qfile['count'] >= 95 and _qfile['weight_total_pct'] >= 95
      and ('dng-api.invesco.com' in _qfile['source'] or 'tickerinside' in str(_qfile['source']).lower()),
      f"{_qfile['count']} 檔 {_qfile['weight_total_pct']}% {str(_qfile['source'])[:46]}")

# TickerInside 共同備援（2026-11-03）：holdings 是 {代號: 權重} 的扁平字典，
# 與 Invesco 的陣列格式不同 → 解析順序與型別檢查必須正確，否則整條來源鏈會爆
# （實際踩到：parse_invesco 對 dict 迭代出字串 key → AttributeError，SOXX 靜默退回備援）。
_tj = {"ticker": "SOXX", "holdings_asof": "2026-11-02", "source_layer": "issuer",
       "cite_as": "TickerInside, iShares Semiconductor ETF (https://tickerinside.com/etf/soxx/)",
       "holdings": {"AMD": 9.2357, "NVDA": 7.9824}}
_tb = json.dumps(_tj).encode()
_th = _fih.parse_bytes(_tb, "https://tickerinside.com/api/v1/fund/soxx.json")
check("指數替代 ETF：TickerInside 扁平字典格式可解析（與 Invesco 陣列格式不衝突）",
      [x['ticker'] for x in _th] == ["AMD", "NVDA"] and _th[0]['weight_pct'] == 9.2357, f"{_th}")
check("指數替代 ETF：TickerInside 的 holdings_asof 可解析為 ISO 日期", _fih.source_asof(_tb) == '2026-11-02')
check("指數替代 ETF：來源要求標註時寫入 attribution（TickerInside 條款要求）",
      'TickerInside' in (_fih.source_attribution(_tb) or ''), f"{_fih.source_attribution(_tb)}")
check("指數替代 ETF：四檔皆設定 TickerInside 共同備援",
      all(any('tickerinside.com' in s for s in _su(f['sources'])) for f in _pr2.values()),
      f"{[f['key'] for f in _pr2.values() if not any('tickerinside.com' in s for s in _su(f['sources']))]}")
_soxx_file = _jload('data/index-holdings/SOXX.json')
check("指數替代 ETF：SOXX 產出為完整 30 檔，且來源是設定中的來源之一",
      _soxx_file['count'] >= 28 and _soxx_file['weight_total_pct'] >= 90
      and _soxx_file['source'] in _su(_pr2['SOXX']['sources']),
      f"{_soxx_file['count']} 檔 {_soxx_file['weight_total_pct']}% {str(_soxx_file['source'])[:44]}")

# iShares 官方下載檔（.xls 其實是 Excel 2003 XML／SpreadsheetML）：pandas 兩種 reader 都讀不了，
# 且官方檔內含未轉義的 & → 必須自行用 xml.etree 解析、並濾掉現金／期貨列
_sml = b'''<?xml version="1.0"?><ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><ss:Worksheet><ss:Table>
<ss:Row><ss:Cell><ss:Data ss:Type="String">iShares Semiconductor ETF</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Fund Holdings as of</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Nov 02, 2026</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Ticker</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Name</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Asset Class</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Weight (%)</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">AMD</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">ADVANCED MICRO DEVICES</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Equity</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">8.88</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">NVDA</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">NVIDIA</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Equity</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">8.19</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">USD</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">USD CASH</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Cash</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">0.11</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">IXTZ6</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">EMINI TECH</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">Futures</ss:Data></ss:Cell><ss:Cell><ss:Data ss:Type="String">0.00</ss:Data></ss:Cell></ss:Row>
</ss:Table></ss:Worksheet></ss:Workbook>'''
_sh = _fih.parse_bytes(_sml, "manual_upload:x.xls")
check("指數替代 ETF：SpreadsheetML（iShares .xls）可解析且濾掉現金／期貨列",
      [x['ticker'] for x in _sh] == ["AMD", "NVDA"], f"{[(x['ticker'], x['weight_pct']) for x in _sh]}")
check("指數替代 ETF：SpreadsheetML 的「Fund Holdings as of」可解析為 ISO 日期",
      _fih.source_asof(_sml) == '2026-11-02', f"{_fih.source_asof(_sml)}")
check("指數替代 ETF：SpreadsheetML 內未轉義的 & 不會讓解析失敗（官方檔的實際情況）",
      len(_fih.parse_bytes(_sml.replace(b'>iShares Semiconductor ETF<',
                                        b'><a href="x?type=a&style=b">y</a><'), "manual_upload:x.xls")) == 2)
if os.path.exists('data/raw/official/SOXX_holdings.xls'):
    _sf = open('data/raw/official/SOXX_holdings.xls', 'rb').read()
    _sr = _fih.parse_bytes(_sf, "manual_upload:data/raw/official/SOXX_holdings.xls")
    check("指數替代 ETF：官方 SOXX 檔案（真實檔）解析為 30 檔且不含現金列",
          len(_sr) == 30 and not any(x['ticker'] in ('USD', 'XTSLA', 'WFFUT', 'IXTZ6') for x in _sr),
          f"{len(_sr)} 檔、權重 {sum(x['weight_pct'] for x in _sr):.2f}%、asof {_fih.source_asof(_sf)}")

# 人工上傳檔的新鮮度守門（iShares 官方檔案對資料中心 IP 一律 403 → 只能人工放入；
# 但舊的人工檔不能永遠排在前面把自動來源擋掉）
_td3 = tempfile.mkdtemp()
_mf = os.path.join(_td3, "SOXX_holdings.csv")
with open(_mf, "w", encoding="utf-8-sig") as _f:
    _f.write("Ticker,Name,Weight (%)\nAMD,Advanced Micro Devices,9.2\nNVDA,NVIDIA,8.0\n")
_old_root = _fih.ROOT
try:
    setattr(_fih, "ROOT", _td3)
    _fresh = _fih.manual_source_stale("manual_upload:SOXX_holdings.csv", {"max_age_days": 45})
    _t = os.path.getmtime(_mf) - 100 * 86400
    os.utime(_mf, (_t, _t))
    _aged = _fih.manual_source_stale("manual_upload:SOXX_holdings.csv", {"max_age_days": 45})
    # 台北凌晨（UTC 仍是前一天）：檔案日期須與「今天」用同一時區計算，否則多算一天
    _midnight = _fih.dt.datetime(2026, 12, 23, 0, 30, tzinfo=_fih.TZ)
    os.utime(_mf, (_midnight.timestamp() - 45 * 86400,) * 2)
    _FixedNow = type("_FixedNow", (_fih.dt.datetime,), {"now": classmethod(lambda cls, tz=None: _midnight)})
    with _mock_digest.patch.object(_fih, "dt", _SimpleNS(date=_fih.dt.date, datetime=_FixedNow)):
        _edge = _fih.manual_source_stale("manual_upload:SOXX_holdings.csv", {"max_age_days": 45})
    _missing = _fih.manual_source_stale("manual_upload:__不存在__.csv", {"max_age_days": 45})
    _plain = _fih.manual_source_stale("https://example.com/x.csv", {"max_age_days": 45})
finally:
    setattr(_fih, "ROOT", _old_root)
check("指數替代 ETF：新鮮的手動檔可用、超過 max_age_days 會被跳過（不擋住自動來源）",
      _fresh is None and _aged and '跳過' in _aged and '100' in _aged, f"fresh={_fresh} aged={_aged}")
check("指數替代 ETF：台北凌晨不會把手動檔多算一天（剛好 45 天仍可用）", _edge is None, f"{_edge}")
check("指數替代 ETF：可選手動檔不存在只是跳過（不是錯誤），非手動來源不受影響",
      '不存在' in (_missing or '') and _plain is None, f"missing={_missing} plain={_plain}")
check("指數替代 ETF：SOXX 設定了官方 CSV 的人工上傳通道（max_age_days=45）",
      any(isinstance(s, dict) and s.get('url', '').startswith('manual_upload:') and s.get('max_age_days')
          for s in _pr2['SOXX']['sources']),
      f"{[s.get('url') for s in _pr2['SOXX']['sources'] if isinstance(s, dict)][:2]}")

# 逐來源門檻：同一檔基金的官方來源與免費備援完整度差很多，必須各自驗證，
# 否則不是備援永遠失敗，就是部分資料（前 25 大）靜默通過。
_srcs = _pr2['QQQ']['sources']
check("指數替代 ETF：QQQ 來源各自覆寫門檻（官方 ≥95 檔、備援 <95 檔）",
      any(isinstance(s, dict) and s.get('expected_min', 0) >= 95 for s in _srcs)
      and any(isinstance(s, dict) and s.get('expected_min', 0) < 95 for s in _srcs),
      f"{[(s.get('expected_min'), s.get('expected_max')) for s in _srcs if isinstance(s, dict)]}")

# 逐來源門檻的實際行為（用 manual_upload 假來源，不打網路）：
# 基金門檻 95~115 檔，但來源自己覆寫成 1~5 檔 → 必須通過（2 檔權重 5%）
_td2 = tempfile.mkdtemp()
with open(os.path.join(_td2, "small.csv"), "w", encoding="utf-8-sig") as _f:
    _f.write("Ticker,Name,Weight (%)\nAAA,Alpha,3\nBBB,Beta,2\n")
_cfg2 = os.path.join(_td2, "cfg.json")
json.dump({"funds": [{"key": "ZZZ", "index": "x", "issuer": "y", "expected_min": 95, "expected_max": 115,
                      "min_weight_total": 95, "sources": [{"url": "manual_upload:small.csv", "expected_min": 1,
                                                            "expected_max": 5, "min_weight_total": 4}]}]},
          open(_cfg2, "w", encoding="utf-8"), ensure_ascii=False)
_oldg = (_fih.CFG, _fih.OUT_DIR, _fih.ROOT)
try:
    setattr(_fih, "CFG", _cfg2)
    setattr(_fih, "OUT_DIR", os.path.join(_td2, "out"))
    setattr(_fih, "ROOT", _td2)
    _rc2 = _fih.main()
finally:
    for _k, _v in zip(("CFG", "OUT_DIR", "ROOT"), _oldg):
        setattr(_fih, _k, _v)
check("指數替代 ETF：逐來源門檻生效（基金門檻 95~115，來源覆寫 1~5 時可通過）", _rc2 == 0, f"rc={_rc2}")

# 完全沒有產出時必須回傳非 0（否則 job 綠色但目錄 0 檔，只能靠人翻日誌）
_tmpd = tempfile.mkdtemp()
_bad_cfg = os.path.join(_tmpd, 'cfg.json')
json.dump({"funds": [{"key": "ZZZ", "index": "x", "issuer": "y", "expected_min": 1, "expected_max": 2,
                      "sources": ["manual_upload:data/raw/official/__不存在的檔案__.csv"]}]},
          open(_bad_cfg, 'w', encoding='utf-8'), ensure_ascii=False)
_old_cfg, _old_out = _fih.CFG, _fih.OUT_DIR
try:
    setattr(_fih, 'CFG', _bad_cfg)
    setattr(_fih, 'OUT_DIR', os.path.join(_tmpd, 'out'))
    _rc = _fih.main()
finally:
    setattr(_fih, 'CFG', _old_cfg)
    setattr(_fih, 'OUT_DIR', _old_out)
check("指數替代 ETF：完全沒有產出時回傳非 0（不再假裝 success）", _rc == 1, f"rc={_rc}")

# 官方財報下載（2026-11-03）
# t187ap06_L / t187ap07_L 在 openapi.twse.com.tw 已失效（回傳 HTML 非 JSON，實測），必須走 MOPS；
# MOPS 的 *_ci.csv 只是「當日出表」的增量批次（實測 53 家 vs 完整快照 1,052 家），
# 所以必須與既有快照 upsert 合併，否則一份 53 家的批次會蓋掉 1,052 家的完整快照。
_fof = _ilu.module_from_spec(_s2 := _ilu.spec_from_file_location("_fof", "skills/data/fetch_official_fundamentals.py"))
_s2.loader.exec_module(_fof)
_flat = [(pre, u) for pre, urls, *_ in _fof.SOURCES for u in (urls if isinstance(urls, list) else [urls])]
# 無後綴的 t187ap06_L / t187ap07_L 已失效（實測回傳 1KB HTML 非 JSON）；可用的是產業後綴版
_bad_ep = [u for _, u in _flat if u.rstrip("/").endswith(("t187ap06_L", "t187ap07_L"))]
check("官方財報：不得使用已失效的無後綴 openapi 財報端點（回傳 HTML）", not _bad_ep, f"{_bad_ep}")
check("官方財報：損益/資產負債涵蓋全部產業檔，只抓 ci 會讓金融保險類永遠沒有官方財報",
      all(sum(1 for p, _ in _flat if p == pre) == len(_fof.INDUSTRIES) for pre in ("t187ap06_L", "t187ap07_L")),
      f"06={sum(1 for p,_ in _flat if p=='t187ap06_L')} 07={sum(1 for p,_ in _flat if p=='t187ap07_L')} 產業={_fof.INDUSTRIES}")
# 沒開始申報的產業檔會回傳「只有出表日期、公司代號空白」的空殼列：必須濾掉，且不得併入它的欄位
_orig_dl = _fof.download
_fof.download = lambda u: json.dumps([{"出表日期": "1151103", "公司代號": "", "營業收入": ""}]).encode()
try:
    _sk, _sr, _sp = _fof.fetch_all(["u-ci", "u-fh"], "json", "公司代號")
finally:
    _fof.download = _orig_dl
check("官方財報：空殼產業檔不會污染資料列與欄位", _sr == [] and _sk == [] and _sp == [{"url": "u-ci", "rows": 0}, {"url": "u-fh", "rows": 0}] and
      _sk == [], f"{_sp}")
check("官方財報：增量來源（06/07）必須標記為 upsert 合併",
      all(inc for pre, _, _, _, _, _, _, inc in _fof.SOURCES if pre in ("t187ap06_L", "t187ap07_L")))
_snap = _fof.existing_snapshot("t187ap06_L", "csv")  # 不寫死檔名：跑過下載後舊檔會被 _latest 取代
_bk, _br, _bn = _fof.upsert(["公司代號", "營業收入"],
                            [{"公司代號": "2330", "營業收入": "999"}, {"公司代號": "9999", "營業收入": "1"}],
                            _snap, "公司代號")
_i = {r["公司代號"]: r["營業收入"] for r in _br}
check("官方財報：增量批次 upsert 後筆數不減、同代號被新資料覆蓋",
      _bn >= 1000 and len(_br) >= _bn and _i.get("2330") == "999" and "9999" in _i,
      f"快照 {_bn} 筆 → 合併後 {len(_br)} 筆、2330={_i.get('2330')}")

# 年化係數必須逐列依各自季別計算（曾用第一列的季別算一個係數 → 混季時 Q3 被當 Q2 年化，高估 50%）
import tempfile as _tf
_td = _tf.mkdtemp()
_od = os.path.join(_td, "official"); os.makedirs(_od)
with open(os.path.join(_od, "t187ap06_L_latest.csv"), "w", encoding="utf-8-sig") as f:
    f.write("出表日期,年度,季別,公司代號,公司名稱,營業收入,本期淨利（淨損）,淨利（淨損）歸屬於母公司業主,基本每股盈餘\n")
    f.write("1151030,115,2,2330,台積電,1000,200,180,3.0\n")   # Q2：累計 6 個月 → ×2
    f.write("1151103,115,3,9999,測試,1500,300,270,4.5\n")      # Q3：累計 9 個月 → ×4/3
with open(os.path.join(_od, "t187ap07_L_latest.csv"), "w", encoding="utf-8-sig") as f:
    f.write("出表日期,年度,季別,公司代號,資產總計,歸屬於母公司業主之權益合計\n")
    f.write("1151030,115,2,2330,10000,5000\n")
    f.write("1151103,115,3,9999,20000,9000\n")
_iio = _ilu.module_from_spec(_s3 := _ilu.spec_from_file_location("_iio", "skills/data/import_official_fundamentals.py"))
_s3.loader.exec_module(_iio)
_old_src = _iio.SRC
try:
    _iio.SRC = _od
    _fin, _info = _iio.import_income_balance(None)
finally:
    _iio.SRC = _old_src
check("官方財報：年化係數逐列依各自季別（Q2×2、Q3×4/3、混季不互相污染）",
      _fin["2330"]["annualize_factor"] == 2 and abs(_fin["9999"]["annualize_factor"] - 4 / 3) < 1e-9
      and _fin["2330"]["eps_annualized"] == 6.0 and _fin["9999"]["eps_annualized"] == 6.0
      and _fin["2330"]["roe_annualized_pct"] == 7.2 and _fin["9999"]["roe_annualized_pct"] == 4.0,
      f"2330={_fin['2330']['annualize_factor']} 9999={round(_fin['9999']['annualize_factor'],4)} "
      f"roe={_fin['2330']['roe_annualized_pct']}/{_fin['9999']['roe_annualized_pct']}")
check("官方財報：混季時仍完整涵蓋所有公司並回報季別分布",
      len(_fin) == 2 and _info["periods"] == {"2026Q2": 1, "2026Q3": 1}, f"{_info.get('periods')}")


# ============================================================
# v2.2 防回歸測試（2026-11-26 整合版遺失的修正＋新增防護）
# 原則：行為測試優先（實際執行腳本／掃描器）；純函式用矩陣直接驗。
# ============================================================
import shutil as _shu

def _git(*a, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          cwd=cwd, capture_output=True, text=True)

def _copy_repo(dst):
    _shu.copytree(ROOT, dst, dirs_exist_ok=True,
                  ignore=_shu.ignore_patterns(".git", "__pycache__", "raw", "qa-result.json"))

def _set_sym(d, sym, **kw):
    for s_ in d["stocks"]:
        if s_["sym"] == sym:
            s_.update(kw)
            return
    raise KeyError(sym)

def _scan_copy_with(mutate):
    """在暫存副本上修改 stocks.json 後執行掃描器，回傳 (報告或None, 行程結果)。"""
    tmp = tempfile.mkdtemp(prefix="qa_v22_")
    try:
        dst = os.path.join(tmp, "repo")
        _copy_repo(dst)
        sp = os.path.join(dst, "data", "stocks.json")
        d = _jload(sp)
        mutate(d)
        json.dump(d, open(sp, "w", encoding="utf-8"), ensure_ascii=False)
        rp = os.path.join(tmp, "r.json")
        r = subprocess.run([sys.executable, os.path.join(dst, "skills", "qa-gate", "qa_gate.py"),
                            "--json", rp], cwd=dst, capture_output=True, text=True, timeout=900)
        if not os.path.isfile(rp):
            return None, r
        return _jload(rp), r
    finally:
        _shu.rmtree(tmp, ignore_errors=True)

# 1) 公司行為豁免判準（純函式矩陣）：只有比率吻合才豁免
_ca_cases = [
    ("1拆4 -75%（事件日）→ 豁免",           {"status": "done", "type": "split", "ratio": 4.0}, -75.0, True),
    ("1拆4 +300% → 不豁免（與比率不符）",   {"status": "done", "type": "split", "ratio": 4.0}, 300.0, False),
    ("反分割0.25 +300% → 豁免",             {"status": "done", "type": "reverse_split", "ratio": 0.25}, 300.0, True),
    ("反分割0.25 -75% → 不豁免",            {"status": "done", "type": "reverse_split", "ratio": 0.25}, -75.0, False),
    ("pending 亦核對比率（1拆2 -50%）→ 豁免", {"status": "pending", "type": "split", "ratio": 2.0}, -50.0, True),
    ("減資有現金退還 → 不豁免（無法精確驗證）", {"status": "done", "type": "capital_reduction", "ratio": 0.7, "cash_refund": 3.0}, 40.0, False),
    ("planned 無比率 → 不豁免",             {"status": "planned", "type": "split"}, 35.0, False),
    ("比率為 0 → 不豁免",                   {"status": "done", "type": "split", "ratio": 0}, -75.0, False),
]
_ca_fn = getattr(_qg, "_ca_explains_move", None)
if _ca_fn is None:
    check("v2.2 公司行為豁免判準：只有比率吻合才豁免（planned／減資退還／比率 0 不豁免）",
          False, "缺少 _ca_explains_move")
else:
    _ca_bad = [n for n, ca, chg, want in _ca_cases if bool(_ca_fn(ca, chg)) != want]
    check("v2.2 公司行為豁免判準：只有比率吻合才豁免（planned／減資退還／比率 0 不豁免）",
          not _ca_bad, f"不符: {_ca_bad}" if _ca_bad else f"{len(_ca_cases)} 情境全符")

# 2)+3) 兩個端到端掃描同時執行
from concurrent.futures import ThreadPoolExecutor as _Pool
with _Pool(2) as _pool:
    _f_planned = _pool.submit(_scan_copy_with, lambda d: _set_sym(
        d, "2454", corporate_action={"status": "planned", "type": "split", "source": "test"}, chg=35.0))
    _f_legit = _pool.submit(_scan_copy_with, lambda d: _set_sym(
        d, "2454", corporate_action={"status": "done", "type": "split", "ratio": 4.0,
                                     "source": "test", "resume_date": "2026-01-01"}, chg=-75.0))
_rep_planned, _ = _f_planned.result()
_rep_legit, _ = _f_legit.result()
_anom = [c for c in (_rep_planned or {}).get("checks", []) if "異常漲跌" in c["name"]]
check("v2.2 端到端：planned（無比率）+35% → ERROR 且 allow_deploy=false",
      bool(_rep_planned) and _rep_planned["allow_deploy"] is False and any(c["status"] == "ERROR" for c in _anom),
      f"allow={(_rep_planned or {}).get('allow_deploy')} 異常漲跌={[c['status'] for c in _anom]}")

# 3) 端到端：比率吻合的合法 1 拆 4（-75%）必須放行，不得誤擋正確資料
check("v2.2 端到端：比率吻合的 1 拆 4（-75%）→ allow_deploy=true（不誤擋）",
      bool(_rep_legit) and _rep_legit["allow_deploy"] is True,
      f"allow={(_rep_legit or {}).get('allow_deploy')}")

# 4) 損壞的 stocks.json：必須乾淨失敗（非零退出、不產出報告、清楚訊息），不得 NameError 崩潰
_tmp4 = tempfile.mkdtemp(prefix="qa_v22_corrupt_")
try:
    _dst4 = os.path.join(_tmp4, "repo")
    _copy_repo(_dst4)
    open(os.path.join(_dst4, "data", "stocks.json"), "w", encoding="utf-8").write('{"meta":{"as_of":')
    _rp4 = os.path.join(_tmp4, "r.json")
    _r4 = subprocess.run([sys.executable, os.path.join(_dst4, "skills", "qa-gate", "qa_gate.py"), "--json", _rp4],
                         cwd=_dst4, capture_output=True, text=True, timeout=900)
    _out4 = (_r4.stdout or "") + "\n" + (_r4.stderr or "")
    _report4 = os.path.exists(_rp4)
    _no_trace4 = "Traceback" not in _out4
    _clear_error4 = "無法讀取 data/stocks.json" in _out4
    _clean_fail4 = _r4.returncode != 0 and not _report4 and _no_trace4 and _clear_error4
    _diag4 = (
        f"rc={_r4.returncode} 報告存在={_report4} "
        f"無Traceback={_no_trace4} 明確錯誤訊息={_clear_error4}; "
        f"stdout尾段={( _r4.stdout or '')[-800:]!r}; "
        f"stderr尾段={( _r4.stderr or '')[-1200:]!r}"
    )
    check("v2.2 損壞 stocks.json：非零退出、不產出報告、訊息清楚（無 Traceback）",
          _clean_fail4, _diag4)
finally:
    _shu.rmtree(_tmp4, ignore_errors=True)

# 5) 舊報告無法刪除時，--gate 必須拒絕（原版忽略刪除失敗 → 掃描失敗時舊報告被當成有效而放行）
#    root 執行時以 nobody 身分跑 --gate，使不可寫目錄真實生效（非 root 則以當前身分）。
# nobody（65534）必須能穿越此路徑：TMPDIR 可能指向 root-only 目錄（如 Hermes scratch），
# 會讓降權行程連腳本都讀不到（python「can't open file」rc=2，2026-11-26 實測）——明確用 /tmp。
_tmp5 = tempfile.mkdtemp(prefix="qa_v22_stale_", dir="/tmp")
try:
    _as_root = hasattr(os, "geteuid") and os.geteuid() == 0
    _drop = (lambda: (os.setgid(65534), os.setuid(65534))) if _as_root else None
    # 降權後的 nobody（65534）必須能「穿越」直譯器的整條路徑——Hermes 環境的
    # sys.executable 位於 /root/.hermes（mode 700）下，nobody 不可達，會以
    # PermissionError EACCES 崩潰（2026-11-29 觀察 cron 實測）。此時改用
    # 任何人皆可執行的直譯器（quant venv → 系統 python），被測行為不變。
    def _nobody_ok(p):
        try:
            st = os.stat(p)
        except OSError:
            return False
        if (st.st_mode & 0o0005) != 0o0005:  # 檔案本身需 o+rx
            return False
        d = os.path.dirname(os.path.abspath(p))
        while True:
            try:
                dst = os.stat(d)
            except OSError:
                return False
            if not (dst.st_mode & 0o0001):  # 每層目錄需 o+x 才可穿越
                return False
            parent = os.path.dirname(d)
            if parent == d:
                return True
            d = parent
    _nobody_py = sys.executable if _nobody_ok(sys.executable) else next(
        (c for c in ("/root/venvs/quant/bin/python3", "/usr/bin/python3")
         if _nobody_ok(c)), sys.executable)
    _dst5 = os.path.join(_tmp5, "repo")
    _copy_repo(_dst5)
    os.chmod(_tmp5, 0o755)  # 讓降權後的行程可穿越暫存目錄
    _rp5 = os.path.join(_dst5, "qa-result.json")
    open(_rp5, "w", encoding="utf-8").write('{"allow_deploy": true}')
    if not os.path.isfile(_rp5):
        check("v2.2 舊報告不可刪除時 --gate 拒絕（前置：產生舊報告失敗）", False, "fixture")
    else:
        open(os.path.join(_dst5, "data", "stocks.json"), "w", encoding="utf-8").write('{"meta":{"as_of":')
        os.chmod(_dst5, 0o555)  # 目錄不可寫 → 無法刪除舊報告；掃描器也寫不進 data/
        _r5 = subprocess.run([_nobody_py, os.path.join(_dst5, "skills", "qa-gate", "qa_gate.py"), "--gate"],
                             cwd=_dst5, capture_output=True, text=True, timeout=900, preexec_fn=_drop)
        check("v2.2 舊報告不可刪除時 --gate 拒絕（不得以舊報告放行）",
              _r5.returncode != 0 and "cannot remove stale QA report" in _r5.stdout + _r5.stderr,
              f"rc={_r5.returncode} 身分={'nobody' if _as_root else '當前使用者'}")
finally:
    try:
        os.chmod(os.path.join(_tmp5, "repo"), 0o755)
    except OSError:
        pass
    _shu.rmtree(_tmp5, ignore_errors=True)

# 6) 發布路徑白名單：只允許 data/ 與 rss.xml（與 daily-update.yml 呼叫端一致）
def _publish_fixture(t):
    origin = os.path.join(t, "origin.git")
    seed = os.path.join(t, "seed")
    work = os.path.join(t, "W")
    _git("init", "-q", "--bare", "--initial-branch=main", origin, cwd=t)
    for sub in ("data", "scripts", os.path.join("skills", "qa-gate"), "secret"):
        os.makedirs(os.path.join(seed, sub), exist_ok=True)
    open(os.path.join(seed, "data", "a.json"), "w").write('{"v":1}\n')
    open(os.path.join(seed, "secret", "x.txt"), "w").write("x\n")
    open(os.path.join(seed, "skills", "qa-gate", "qa_gate.py"), "w").write("import sys\nsys.exit(0)\n")  # stub 閘門
    _shu.copy(os.path.join(ROOT, "scripts", "ci_commit_push.sh"), os.path.join(seed, "scripts", "ci_commit_push.sh"))
    _git("init", "-q", "-b", "main", cwd=seed)
    _git("add", "-A", cwd=seed)
    _git("commit", "-q", "-m", "seed", cwd=seed)
    _git("remote", "add", "origin", origin, cwd=seed)
    _git("push", "-q", "origin", "main", cwd=seed)
    _git("clone", "-q", origin, work, cwd=t)
    return origin, work

_tmp6 = tempfile.mkdtemp(prefix="qa_v22_wl_")
try:
    _origin6, _work6 = _publish_fixture(_tmp6)
    _before6 = _git("rev-parse", "main", cwd=_origin6).stdout.strip()
    open(os.path.join(_work6, "secret", "new.txt"), "w").write("leak\n")
    _rw = subprocess.run(["bash", "scripts/ci_commit_push.sh", "wl", "secret/new.txt"], cwd=_work6,
                         capture_output=True, text=True, timeout=300)
    _rt = subprocess.run(["bash", "scripts/ci_commit_push.sh", "wl", "data/../secret/x.txt"], cwd=_work6,
                         capture_output=True, text=True, timeout=300)
    _after6 = _git("rev-parse", "main", cwd=_origin6).stdout.strip()
    check("v2.2 發布白名單：白名單外路徑（含 ../ 跳脫）拒絕且遠端不變",
          _rw.returncode != 0 and _rt.returncode != 0 and "whitelist" in _rw.stderr
          and _before6 == _after6,
          f"rc={_rw.returncode}/{_rt.returncode} 遠端未變={_before6 == _after6}")

    # 7) 無新變更但本機有遺留 commit（先前失敗）：必須發布，不得靜默 exit 0
    _work7 = os.path.join(_tmp6, "W7")
    _git("clone", "-q", _origin6, _work7, cwd=_tmp6)
    open(os.path.join(_work7, "data", "a.json"), "w").write('{"v":2}\n')
    _git("commit", "-qam", "pending local", cwd=_work7)
    _local7 = _git("rev-parse", "HEAD", cwd=_work7).stdout.strip()
    _r7 = subprocess.run(["bash", "scripts/ci_commit_push.sh", "pending", "data/a.json"], cwd=_work7,
                         capture_output=True, text=True, timeout=300)
    _remote7 = _git("rev-parse", "main", cwd=_origin6).stdout.strip()
    check("v2.2 無新變更時仍發布本機遺留 commit（不靜默 exit 0）",
          _r7.returncode == 0 and _remote7 == _local7,
          f"rc={_r7.returncode} 遠端={_remote7[:8]} 本機={_local7[:8]}")
finally:
    _shu.rmtree(_tmp6, ignore_errors=True)


# ── Phase 9 Commit B：歷史回歸測試併入（原 test_fake_data_regression.py ＋
#    test_etf_preservation_2026_11_15.py）。兩檔原本未被任何排程/閘門執行（手動跑才有效），
#    納入後成為正式 QA 流程的一部分；全部測試行為與歷史錯誤樣本原封保留。──
import glob as _glob

# (1) 偽造補值列偵測（原 fake_data_regression；掃描結果沿用上方 _hpad／_kpad）
check("歷史回歸：History 無前導同價同量補值列", not _hpad, f"{len(_hpad)} 檔: {_hpad[:3]}")
check("歷史回歸：Kline 無前導同價補值列", not _kpad, f"{len(_kpad)} 檔: {_kpad[:3]}")

_rh_src = _rtext("skills/data/repair_history.py")
check("歷史保全：不得依日期整批刪除 2025-07-14~07-31 快照（日後回補的真實資料會被刪）",
      "202507" not in _rh_src.split("def load_all", 1)[1], "repair_history 仍有依日期刪檔的規則")
try:
    _d98 = _jload("data/kline/009816.json")
    _f0 = _d98["rows"][0]
    check("歷史回歸：009816 kline 首列 2026-02-03 close=10.27",
          _f0[0] == "2026-02-03" and abs(_f0[4] - 10.27) < 0.01, f"實際 {_f0[:5]}")
except FileNotFoundError:
    check("歷史回歸：009816 kline 檔存在", False, "data/kline/009816.json 不存在")

# (2) ETF 保留／停牌分割／市值股本口徑（原 etf_preservation 的 unittest 類原封搬入）
import unittest as _u
import importlib.util as _ilu

def _phase9_load(name):
    _spec = _ilu.spec_from_file_location(name, os.path.join(ROOT, "skills", "data", name + ".py"))
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod

_dr9 = _phase9_load("data_rules")
_ss9 = _phase9_load("sanitize_snapshot")

class _P9SanitizeRules(_u.TestCase):
    """原 SanitizeRules：null price 清市值／ETF 資本 0→null／股票 0 不動（冪等）。"""
    def test_price_null_clears_market_cap(self):
        rec = {"sym": "00625K", "price": None, "market_cap": 3_800_000_000}
        notes = _dr9.sanitize_stock_record(rec)
        self.assertIsNone(rec["market_cap"])
        self.assertTrue(any("market_cap" in n for n in notes))
        self.assertEqual(_dr9.sanitize_stock_record(rec), [])

    def test_valid_price_keeps_market_cap(self):
        rec = {"sym": "2330", "price": 2350.0, "market_cap": 60_000_000_000_000}
        _dr9.sanitize_stock_record(rec)
        self.assertEqual(rec["market_cap"], 60_000_000_000_000)

    def test_etf_capital_stock_zero_becomes_null(self):
        rec = {"sym": "0050", "security_type": "etf", "capital_stock": 0}
        notes = _dr9.sanitize_stock_record(rec)
        self.assertIsNone(rec["capital_stock"])
        self.assertTrue(any("ETF" in n for n in notes))

    def test_stock_capital_stock_zero_untouched(self):
        rec = {"sym": "1234", "security_type": "stock", "capital_stock": 0}
        _dr9.sanitize_stock_record(rec)
        self.assertEqual(rec["capital_stock"], 0)

    def test_etf_with_real_capital_stock_untouched(self):
        rec = {"sym": "0050", "security_type": "etf", "capital_stock": 1_000_000}
        _dr9.sanitize_stock_record(rec)
        self.assertEqual(rec["capital_stock"], 1_000_000)

class _P9RestoreAndCorporateActions(_u.TestCase):
    """原 RestoreAndCorporateActions：恢復停牌 ETF 身分／公司行為豁免／不冒充現價。"""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="etfpres_")
        self._saved = (_ss9.ETf_CLASSIFIED, _ss9.ETF_META, _ss9.ETF_SUPPLEMENT,
                       _ss9.CORPORATE_ACTIONS, _ss9.KLINE_DIR)
        _ss9.ETf_CLASSIFIED = os.path.join(self.tmp, "etf-classified.json")
        _ss9.ETF_META = os.path.join(self.tmp, "etf-meta.json")
        _ss9.ETF_SUPPLEMENT = os.path.join(self.tmp, "etf-supplement.json")
        _ss9.CORPORATE_ACTIONS = os.path.join(self.tmp, "corporate-actions.json")
        _ss9.KLINE_DIR = os.path.join(self.tmp, "kline")
        os.makedirs(_ss9.KLINE_DIR, exist_ok=True)
        self._json(_ss9.ETf_CLASSIFIED, {"etfs": [{"sym": "00662", "name": "富邦NASDAQ", "market": "TWSE"},
                                                   {"sym": "0050", "name": "元大台灣50", "market": "TWSE"}]})
        self._json(_ss9.ETF_SUPPLEMENT, {"etfs": []})
        self._json(_ss9.ETF_META, {"etfs": [{"sym": "00662", "name": "富邦NASDAQ", "market": "TWSE",
                                             "listing_date": "2016-06-17"},
                                            {"sym": "0050", "name": "元大台灣50", "market": "TWSE",
                                             "listing_date": "2003-06-25"}]})
        self._json(os.path.join(_ss9.KLINE_DIR, "00662.json"),
                   {"sym": "00662", "fields": ["date", "open", "high", "low", "close"],
                    "rows": [["2026-11-09", 114.0, 114.65, 113.05, 114.4],
                             ["2026-11-10", 117.6, 118.0, 117.25, 117.8]]})

    def tearDown(self):
        (_ss9.ETf_CLASSIFIED, _ss9.ETF_META, _ss9.ETF_SUPPLEMENT,
         _ss9.CORPORATE_ACTIONS, _ss9.KLINE_DIR) = self._saved
        _shu.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _json(path, obj):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)

    def test_restore_missing_etf_keeps_identity_and_last_close(self):
        doc = {"stocks": [{"sym": "0050", "security_type": "etf"}]}
        notes = []
        added = _ss9.restore_missing_etfs(doc, notes)
        self.assertEqual(added, ["00662 富邦NASDAQ（最後成交 2026-11-10 收 117.8）"])
        rec = doc["stocks"][-1]
        self.assertEqual(rec["security_type"], "etf")
        self.assertTrue(rec["is_etf"])
        self.assertIsNone(rec["price"])          # 不冒充現價
        self.assertEqual(rec["last_close"], 117.8)
        self.assertEqual(rec["trading_status"], "suspended")

    def test_restore_is_idempotent(self):
        doc = {"stocks": [{"sym": "0050"}]}
        _ss9.restore_missing_etfs(doc, [])
        n = len(doc["stocks"])
        self.assertEqual(_ss9.restore_missing_etfs(doc, []), [])
        self.assertEqual(len(doc["stocks"]), n)

    def test_restore_without_kline_does_not_invent_price(self):
        os.remove(os.path.join(_ss9.KLINE_DIR, "00662.json"))
        doc = {"stocks": []}
        _ss9.restore_missing_etfs(doc, [])
        self.assertIsNone(doc["stocks"][0]["price"])
        self.assertIsNone(doc["stocks"][0]["last_close"])

    def test_corporate_action_marks_suspended_and_clears_price(self):
        self._json(_ss9.CORPORATE_ACTIONS, {"actions": [
            {"sym": "00662", "type": "split", "ratio": 5.0, "halt_from": "2026-11-11",
             "resume_date": "2026-11-17", "status": "pending", "source": "test"}]})
        doc = {"stocks": [{"sym": "00662", "price": 117.8, "chg": -0.2, "market_cap": 1}]}
        touched = _ss9.apply_corporate_actions(doc, [], today="2026-11-15")
        rec = doc["stocks"][0]
        self.assertEqual(len(touched), 1)
        self.assertEqual(rec["trading_status"], "suspended")
        self.assertEqual(rec["corporate_action"]["ratio"], 5.0)
        for k in ("price", "chg", "market_cap"):
            self.assertIsNone(rec[k], k)

    def test_corporate_action_not_applied_before_halt_date(self):
        self._json(_ss9.CORPORATE_ACTIONS, {"actions": [
            {"sym": "00662", "type": "split", "ratio": 5.0, "halt_from": "2026-12-01",
             "resume_date": "2026-12-08", "status": "pending", "source": "test"}]})
        doc = {"stocks": [{"sym": "00662", "price": 117.8, "trading_status": "active"}]}
        _ss9.apply_corporate_actions(doc, [], today="2026-11-15")
        self.assertEqual(doc["stocks"][0]["trading_status"], "active")

    def test_done_actions_are_labeled_but_never_suspended(self):
        self._json(_ss9.CORPORATE_ACTIONS, {"actions": [
            {"sym": "0052", "type": "split", "ratio": 7.0, "halt_from": "2025-11-19",
             "resume_date": "2025-11-26", "status": "done", "source": "test"}]})
        doc = {"stocks": [{"sym": "0052", "price": 44.1, "chg": 0.5, "market_cap": 1}]}
        _ss9.apply_corporate_actions(doc, [], today="2026-11-15")
        self.assertEqual(doc["stocks"][0]["corporate_action"]["status"], "done")
        self.assertNotIn("suspended_reason", doc["stocks"][0])
        self.assertEqual(doc["stocks"][0]["price"], 44.1)

    def test_detected_action_is_not_applied(self):
        self._json(_ss9.CORPORATE_ACTIONS, {"actions": [
            {"sym": "00662", "type": "split", "ratio": 5.0, "resume_date": "2026-11-17",
             "status": "detected", "source": "auto:price_discontinuity"}]})
        doc = {"stocks": [{"sym": "00662", "price": 23.5}]}
        _ss9.apply_corporate_actions(doc, [], today="2026-11-20")
        self.assertNotIn("corporate_action", doc["stocks"][0])

    def test_missing_file_is_noop(self):
        doc = {"stocks": [{"sym": "0050"}]}
        self.assertEqual(_ss9.apply_corporate_actions(doc, [], today="2026-11-15"), [])
        self.assertNotIn("corporate_action", doc["stocks"][0])

class _P9MetaRecompute(_u.TestCase):
    """原 MetaRecompute：meta 統計重算（count/sources/price_asof_counts）。"""
    def test_recompute(self):
        doc = {"meta": {"count": 999, "sources": {"X": 1}, "price_asof_counts": {"1999-01-01": 9}},
               "stocks": [{"sym": "a", "source": "TWSE", "price_asof": "2026-11-13"},
                          {"sym": "b", "source": "TPEX", "price_asof": "2026-11-13"},
                          {"sym": "c", "source": "TWSE", "price_asof": "2026-11-10"}]}
        _ss9.recompute_meta(doc)
        self.assertEqual(doc["meta"]["count"], 3)
        self.assertEqual(doc["meta"]["sources"], {"TWSE": 2, "TPEX": 1})
        self.assertEqual(doc["meta"]["price_asof_counts"], {"2026-11-13": 2, "2026-11-10": 1})

class _P9QaExemption(_u.TestCase):
    """原 QaExemption：公司行為豁免需已量化（ratio）且 done/pending；未量化預告走 planned_list。"""
    def test_qa_gate_exempts_corporate_action(self):
        src = _rtext(os.path.join(ROOT, "skills", "qa-gate", "qa_gate.py"))
        self.assertIn("公司行為", src)
        self.assertIn('quantified = bool(ca.get("ratio"))', src)
        self.assertIn('ca.get("status") in ("done", "pending")', src)
        self.assertIn("planned_list", src)

    def test_data_rules_carry_etf_ref(self):
        src = _rtext(os.path.join(ROOT, "skills", "data", "fetch_data.py"))
        self.assertIn("_listed = set(capital_stock_map.keys()) | set(etf_ref or ())", src)

import io as _io
_p9_suite = _u.TestSuite()
for _cls in (_P9SanitizeRules, _P9RestoreAndCorporateActions, _P9MetaRecompute, _P9QaExemption):
    _p9_suite.addTests(_u.defaultTestLoader.loadTestsFromTestCase(_cls))
_p9_runner = _u.TextTestRunner(verbosity=0, stream=_io.StringIO())
_p9_res = _p9_runner.run(_p9_suite)
check("歷史回歸：ETF 保留/停牌/公司行為 unittest 組（原 etf_preservation 全 16 子項）",
      _p9_res.wasSuccessful(),
      f"通過 {_p9_res.testsRun - len(_p9_res.failures) - len(_p9_res.errors)}/{_p9_res.testsRun}")

# (3) 資料品質修正回歸（原 tests/test_data_rules_2026_11_13.py——Phase 9 驗收發現的第 3 份
#     未被排程執行的手動測試；檔案保留，以 unittest runner 正式納入 QA 流程）
_dr13_spec = _ilu.spec_from_file_location(
    "test_data_rules_2026_11_13", os.path.join(ROOT, "tests", "test_data_rules_2026_11_13.py"))
_dr13 = _ilu.module_from_spec(_dr13_spec)
_dr13_spec.loader.exec_module(_dr13)
_dr13_suite = _u.defaultTestLoader.loadTestsFromModule(_dr13)
_dr13_res = _u.TextTestRunner(verbosity=0, stream=_io.StringIO()).run(_dr13_suite)
check("歷史回歸：資料品質修正 unittest 組（原 test_data_rules_2026_11_13，全部子項）",
      _dr13_res.wasSuccessful(),
      f"通過 {_dr13_res.testsRun - len(_dr13_res.failures) - len(_dr13_res.errors)}/{_dr13_res.testsRun}")

# (4) Phase 10.2：其餘 7 份手動測試正式化（Phase 10 第一階段盤點發現，全部實測有效）。
#     unittest 型用 TestLoader；check 型（sys.exit 風格）用 subprocess 以退出碼判定。
# PR-4 合併後：market_extras → test_global_index_20d；split_schedule 併入 corporate_actions（已列）；
# us_valuation_fields 併入 test_data_rules（已於別處載入）。此處只列仍獨立存在的檔案。
for _name, _kind in (("test_etf_meta_2026_11_15", "unittest"),
                     ("test_corporate_actions_2026_11_15", "unittest"),
                     ("test_global_index_20d", "unittest"),
                     ("test_return_periods", "check"),  # PR-7：test_us_returns 併入（unittest 方法以 Harness 記錄）
                     ("test_sec_edgar_2026_11_24", "check")):
    _fp = os.path.join(ROOT, "tests", _name + ".py")
    if not os.path.exists(_fp):
        check(f"歷史回歸：{_name}", False, "檔案不存在")
        continue
    if _kind == "unittest":
        _s9 = _ilu.spec_from_file_location(_name, _fp)
        _m9 = _ilu.module_from_spec(_s9)
        _s9.loader.exec_module(_m9)
        _r9 = _u.TextTestRunner(verbosity=0, stream=_io.StringIO()).run(
            _u.defaultTestLoader.loadTestsFromModule(_m9))
        _ok9 = _r9.wasSuccessful()
        _n9 = _r9.testsRun
        _d9 = f"通過 {_n9 - len(_r9.failures) - len(_r9.errors)}/{_n9}" + (f"；FAIL: {_r9.failures[0][0]}: {_r9.failures[0][1].strip().splitlines()[-1]}" if _r9.failures else "") + (f"；ERROR: {_r9.errors[0][0]}: {_r9.errors[0][1].strip().splitlines()[-1]}" if _r9.errors else "")
    else:
        _p9 = subprocess.run([sys.executable, _fp], capture_output=True, text=True,
                             cwd=ROOT, timeout=240)
        _ok9 = _p9.returncode == 0
        _n9, _d9 = "?", f"exit={_p9.returncode}"
    check(f"歷史回歸：{_name}（Phase 10.2 正式化）", _ok9, _d9)


# ── Phase 3B-0：JSON-only 資料庫工具回歸（Manifest 目錄白名單、records 語意、日期正規化 provenance）──
_du_spec = _ilu.spec_from_file_location("date_utils", os.path.join(ROOT, "skills", "data", "date_utils.py"))
_du = _ilu.module_from_spec(_du_spec)
_du_spec.loader.exec_module(_du)
_sv_spec = _ilu.spec_from_file_location("schema_validator_mod", os.path.join(ROOT, "skills", "data", "schema_validator.py"))
_sv = _ilu.module_from_spec(_sv_spec)
_sv_spec.loader.exec_module(_sv)

# (a) 日期正規化：兩種合法格式
check("3B-0 日期：YYYYMMDD 與 YYYY-MM-DD 皆正規化為 YYYY-MM-DD",
      _du.normalize_date("20250801") == "2025-08-01" and _du.normalize_date("2025-08-01") == "2025-08-01")
_n3b0 = False
try:
    _du.normalize_date("2025/08/01")
except _du.InvalidDateError:
    _n3b0 = True
check("3B-0 日期：非法格式 fail-loud（InvalidDateError）", _n3b0)
_n3b0 = False
try:
    _du.normalize_date("2025-13-40")
except _du.InvalidDateError:
    _n3b0 = True
check("3B-0 日期：月日超出範圍 fail-loud", _n3b0)

# (b) provenance：正常路徑 / 檔名 fallback / 衝突 fail-loud
_d3b0, _pv3b0 = _du.derive_row_date("20250801", "20250801")
check("3B-0 日期：trade_date 與檔名一致 → normalized_source_field",
      _d3b0 == "2025-08-01" and _pv3b0["mode"] == "normalized_source_field"
      and _pv3b0["source_field"] == "trade_date" and _pv3b0["raw_value"] == "20250801")
_d3b0, _pv3b0 = _du.derive_row_date("20250801", None)
check("3B-0 日期：缺 trade_date → filename_fallback 且明確記錄推導（不偽裝原始來源）",
      _d3b0 == "2025-08-01" and _pv3b0["mode"] == "filename_fallback"
      and _pv3b0["source_field"] == "filename" and "fallback" in _pv3b0["note"])
_n3b0 = False
try:
    _du.derive_row_date("20250801", "2025-09-02")
except _du.InvalidDateError:
    _n3b0 = True
check("3B-0 日期：trade_date 與檔名衝突 → fail-loud（不得靜默擇一）", _n3b0)

# (c1) Manifest 目錄白名單——獨立 mock fixture（/tmp mock repo，不依賴正式資料）
def _b0_mock_repo(root_dir):  # noqa: E302
    _mk = os.path.join(root_dir, "data")
    os.makedirs(os.path.join(_mk, "prices", "tw"), exist_ok=True)
    os.makedirs(os.path.join(_mk, "history"), exist_ok=True)
    os.makedirs(os.path.join(_mk, "kline"), exist_ok=True)
    json.dump({"schema_version": "1.0.0", "market": "TW", "year": 2025,
               "updated_at": "2025-12-31T12:00:00+00:00", "currency": "TWD", "price_basis": "raw",
               "columns": ["date", "open", "high", "low", "close", "volume"],
               "stocks": {"2330": [["2025-12-30", 1.0, 2.0, 0.9, 1.5, 100.0],
                                   ["2025-12-31", 1.5, 2.5, 1.4, 2.0, 200.0]]}},
              open(os.path.join(_mk, "prices", "tw", "2025.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    json.dump({"trade_date": None, "stocks": [{"stock_id": "2330"}]},
              open(os.path.join(_mk, "history", "20261123.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    json.dump({"rows": [["2025-12-31", 1.5, 2.0, 1.4, 1.8, 150.0]]},
              open(os.path.join(_mk, "kline", "2330.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    json.dump({"stocks": []}, open(os.path.join(_mk, "stocks.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))

_mock_repo = tempfile.mkdtemp(prefix="p3b0_mock_", dir="/tmp")
_b0_mock_repo(_mock_repo)
_m3b0_mock = os.path.join(_mock_repo, "manifest.json")
_sv.build_manifest(root="data", out_path=_m3b0_mock, base=_mock_repo)
_mm_mock = _jload(_m3b0_mock)
_mock_paths = [e["path"] for _dsv in _mm_mock["markets"].values() for _mk2 in _dsv.values() for e in _mk2.values()]
check("3B-0 Manifest 白名單（mock fixture）：只索引 data/prices，history/kline/stocks.json 不入",
      _mock_paths == ["data/prices/tw/2025.json"], str(_mock_paths))
_e_mock = _sv.check_manifest(manifest_path=_m3b0_mock, root="data", base=_mock_repo)
check("3B-0 Manifest 白名單（mock fixture）：check 全綠（SHA/size/records/未登錄）", not _e_mock, str(_e_mock[:2]))
_shu.rmtree(_mock_repo, ignore_errors=True)

# (c2) 正式 repo 實測（必要資料目錄不存在 → FAIL，不得以 SKIP 隱藏結構錯誤）
if os.path.isdir(os.path.join(ROOT, "data", "prices")):
    _m3b0_dir = tempfile.mkdtemp(prefix="p3b0_m_", dir="/tmp")
    _m3b0 = os.path.join(_m3b0_dir, "manifest.json")
    _sv.build_manifest(root="data", out_path=_m3b0)
    _mm3b0 = _jload(_m3b0)
    _paths3b0 = [e["path"] for _dsv in _mm3b0["markets"].values()
                 for _mk in _dsv.values() for e in _mk.values()]
    _old3b0 = [p for p in _paths3b0 if p.startswith(("data/history/", "data/kline/", "data/us/"))
               or p == "data/stocks.json"]
    check("3B-0 Manifest：白名單——舊 history/kline/us 與 data/stocks.json 不被索引",
          len(_paths3b0) > 0 and not _old3b0, f"索引 {len(_paths3b0)} 檔，舊結構混入 {len(_old3b0)}")
    # records 列級語意：與獨立重算的列數一致，且 records != sym 數（除非巧合）、日期範圍格式正確
    _sem_ok, _sem_detail = True, ""
    for _p in _paths3b0:
        _doc = _jload(os.path.join(ROOT, _p))
        # 直接由 path 取 entry（next + 產生器，避免巢狀 break 只跳內層）
        _e3b0 = next(e for _dsv in _mm3b0["markets"].values() for _mk in _dsv.values()
                     for e in _mk.values() if e["path"] == _p)
        _real_rows = sum(len(v) for v in _doc.get("stocks", {}).values()) if isinstance(_doc.get("stocks"), dict) else None
        if _real_rows is not None and _e3b0["records"] != _real_rows:
            _sem_ok, _sem_detail = False, f"{_p}: records {_e3b0['records']} != 實際列數 {_real_rows}"
        if _e3b0.get("symbols") != len(_doc.get("stocks", {})):
            _sem_ok, _sem_detail = False, f"{_p}: symbols 語意錯"
        import re as _re3b0
        if not (_re3b0.match(r"^\d{4}-\d{2}-\d{2}$", _e3b0.get("date_from", ""))
                and _re3b0.match(r"^\d{4}-\d{2}-\d{2}$", _e3b0.get("date_to", ""))
                and _e3b0["date_from"] <= _e3b0["date_to"]):
            _sem_ok, _sem_detail = False, f"{_p}: 日期範圍語意錯"
    check("3B-0 Manifest：records=列級總數、symbols=代碼數、date_from/to 語意正確（獨立重算比對）",
          _sem_ok, _sem_detail or f"{len(_paths3b0)} 檔全符")
    # (d) 未登錄檔案與路徑不存在偵測（隔離 fixture：repo 內 data/tmp/，pattern 合規）
    _fx = os.path.join(ROOT, "data", "tmp", "p3b0_t", "prices", "tw")
    os.makedirs(_fx, exist_ok=True)
    _fxdoc = {"schema_version": "1.0.0", "market": "TW", "year": 2025,
              "updated_at": "2025-12-31T12:00:00+00:00", "currency": "TWD", "price_basis": "raw",
              "columns": ["date", "open", "high", "low", "close", "volume"],
              "stocks": {"2330": [["2025-12-30", 1.0, 2.0, 0.9, 1.5, 100.0],
                                  ["2025-12-31", 1.5, 2.5, 1.4, 2.0, 200.0]]}}
    _fxfile = os.path.join(_fx, "2025.json")
    json.dump(_fxdoc, open(_fxfile, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    _fxml = os.path.join(ROOT, "data", "tmp", "p3b0_t", "manifest.json")
    _sv.build_manifest(root="data/tmp/p3b0_t/prices", out_path=_fxml)
    _e_u = _sv.check_manifest(manifest_path=_fxml, root="data/tmp/p3b0_t/prices")
    check("3B-0 Manifest：fixture 基線（records=2、symbols=1、日期範圍）通過", not _e_u,
          str(_e_u[:2]))
    # records 重算比對：竄改 records → 偵測
    _fxml_doc = _jload(_fxml)
    for _dsv in _fxml_doc["markets"].values():
        for _mk in _dsv.values():
            for e in _mk.values():
                e["records"] = 999
    json.dump(_fxml_doc, open(_fxml, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    _e_r = _sv.check_manifest(manifest_path=_fxml, root="data/tmp/p3b0_t/prices")
    check("3B-0 Manifest：records 與磁碟重算不符 → 偵測（records 也要驗證）",
          any("records mismatch" in x for x in _e_r), str(_e_r[:1]))
    _sv.build_manifest(root="data/tmp/p3b0_t/prices", out_path=_fxml)
    # 未登錄：加入新 JSON 不重建 manifest
    json.dump(_fxdoc, open(os.path.join(_fx, "2099.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    _e_u2 = _sv.check_manifest(manifest_path=_fxml, root="data/tmp/p3b0_t/prices")
    check("3B-0 Manifest：新增未登錄 JSON → 偵測（Unregistered）",
          any("Unregistered" in x for x in _e_u2), str(_e_u2[:1]))
    os.remove(os.path.join(_fx, "2099.json"))
    # 路徑不存在：刪除已登錄檔
    os.remove(_fxfile)
    _e_m = _sv.check_manifest(manifest_path=_fxml, root="data/tmp/p3b0_t/prices")
    check("3B-0 Manifest：登錄路徑不存在 → 偵測（Path does not exist）",
          any("does not exist" in x for x in _e_m), str(_e_m[:1]))
    _shu.rmtree(os.path.join(ROOT, "data", "tmp", "p3b0_t"), ignore_errors=True)
    _shu.rmtree(_m3b0_dir, ignore_errors=True)
else:
    check("3B-0 正式 repo：必要資料目錄 data/prices 不存在（正式資料結構錯誤）", False,
          "data/prices 缺失——正式資料結構錯誤，不得 SKIP 隱藏")

# (e) 舊語意 manifest（缺 symbols）不得判定為有效
_sv_schema = _sv.load_schema("manifest.schema.json")
_old_entry = {"path": "data/prices/tw/2026.json", "size_bytes": 100, "sha256": "a" * 64,
              "status": "valid", "last_updated": "2026-11-29", "records": 5}
_old_doc = {"manifest_version": "1.0", "schema_version": "1.0.0",
            "updated_at": "2026-11-29T00:00:00+00:00",
            "markets": {"prices": {"tw": {"2026.json": _old_entry}}}}
_e_old = _sv.validate(_old_doc, _sv_schema)
check("3B-0 Manifest：舊語意（缺 symbols）驗證失敗——不得判定為有效", bool(_e_old),
      str(_e_old[:1]))

# (f) 五資料集 records 統計規則（Phase 3B-0 補強：fail-closed）
_fx2 = tempfile.mkdtemp(prefix="p3b0_rules_", dir="/tmp")
_master_doc = {"schema_version": "1.0.0", "updated_at": "2026-11-29T00:00:00+00:00",
               "stocks": [{"sym": "2330", "name": "台積電", "market": "TWSE"},
                          {"sym": "2317", "name": "鴻海", "market": "TWSE"}]}
_fund_doc = {"schema_version": "1.0.0", "updated_at": "2026-11-29T00:00:00+00:00",
             "period_type": "quarterly",
             "fundamentals": {"2330": [{"period": "2026Q3", "source": "MOPS", "eps": 5.1},
                                       {"period": "2026Q4", "source": "MOPS", "eps": None}]}}
_val_doc = {"schema_version": "1.0.0", "updated_at": "2026-11-29T00:00:00+00:00", "year": 2026,
            "valuations": {"2330": [["2026-11-25", 15.2, 2.1, 3.4],
                                    ["2026-11-26", 15.8, 2.2, 3.5]]}}
_etf_doc = {"schema_version": "1.0.0", "updated_at": "2026-11-29T00:00:00+00:00",
            "etfs": {"0050": {"sym": "0050", "market": "TWSE", "asof": "2026-11-27", "n": 2,
                              "items": [["0050", "元大台灣50", 100.0, 100000.0],
                                        ["0051", "元大中型100", 0.0, None]],
                              "fees": {}, "distributions": []}}}
_bad_prices = {"schema_version": "1.0.0", "market": "TW", "year": 2025,
               "stocks": [{"sym": "2330", "rows": 2}]}  # stocks 應為 dict-of-rows，給 list of dict → 形態不符
for _nm, _doc in (("master.json", _master_doc), ("fundamental.json", _fund_doc),
                  ("valuation.json", _val_doc), ("etf.json", _etf_doc), ("bad_price.json", _bad_prices)):
    json.dump(_doc, open(os.path.join(_fx2, _nm), "w", encoding="utf-8"), ensure_ascii=False)

_st = _sv._dataset_stats(os.path.join(_fx2, "master.json"), dataset="master")
check("3B-0 補強 records 規則：master＝主檔列數（records=2、symbols=2、dates null）",
      _st["records"] == 2 and _st["symbols"] == 2 and _st["date_from"] is None, str(_st))
_st = _sv._dataset_stats(os.path.join(_fx2, "fundamental.json"), dataset="fundamentals")
check("3B-0 補強 records 規則：fundamentals＝期別列總數（records=2、symbols=1、dates null）",
      _st["records"] == 2 and _st["symbols"] == 1 and _st["date_from"] is None, str(_st))
_st = _sv._dataset_stats(os.path.join(_fx2, "valuation.json"), dataset="valuations")
check("3B-0 補強 records 規則：valuations＝估值列總數＋日期範圍（records=2、symbols=1、2026-11-25~26）",
      _st["records"] == 2 and _st["symbols"] == 1 and _st["date_from"] == "2026-11-25"
      and _st["date_to"] == "2026-11-26", str(_st))
_st = _sv._dataset_stats(os.path.join(_fx2, "etf.json"), dataset="etf")
check("3B-0 補強 records 規則：etf＝持股列總數＋asof 範圍（records=2、symbols=1、2026-11-27）",
      _st["records"] == 2 and _st["symbols"] == 1 and _st["date_from"] == "2026-11-27", str(_st))
_r3b0 = False
try:
    _sv._dataset_stats(os.path.join(_fx2, "bad_price.json"), dataset="prices")
except ValueError:
    _r3b0 = True
check("3B-0 補強 records 規則：prices 形態不符 → raise（不以 null 掩蓋）", _r3b0)
_r3b0 = False
try:
    _sv._dataset_stats(os.path.join(_fx2, "master.json"), dataset="indicators")
except ValueError:
    _r3b0 = True
check("3B-0 補強 records 規則：未定義規則的資料集（indicators）→ raise（fail-closed）", _r3b0)
_r3b0 = False
try:
    _sv._dataset_stats(os.path.join(_fx2, "master.json"), dataset="unknown_ds")
except ValueError:
    _r3b0 = True
check("3B-0 補強 records 規則：未登錄資料集 → raise", _r3b0)
# records=null + status=valid → 拒絕（audit + check_manifest 雙路徑）
_null_valid = {"manifest_version": "1.0", "schema_version": "1.0.0",
               "updated_at": "2026-11-29T00:00:00+00:00",
               "markets": {"valuations": {"tw": {"2026.json": {
                   "path": "data/valuations/tw/2026.json", "size_bytes": 100, "sha256": "b" * 64,
                   "status": "valid", "last_updated": "2026-11-29", "records": None, "symbols": 3}}}}}
_p3b0 = _sv.audit_manifest_stats_rules(_null_valid)
check("3B-0 補強 fail-closed：records=null 卻 valid → audit 偵測（QA Gate 契約）",
      any("records=null" in x for x in _p3b0), str(_p3b0[:1]))
_shu.rmtree(_fx2, ignore_errors=True)

# (g) 日期 provenance 持久化（ProvenanceLog：寫入/讀回/追溯/損壞 fail-loud）
_pl_path = os.path.join(tempfile.mkdtemp(prefix="p3b0_prov_", dir="/tmp"), "provenance.jsonl")
_pl = _du.ProvenanceLog(_pl_path)
_d3b0, _pv3b0 = _du.derive_row_date("20261123", None)
_pl.append(_pv3b0, "data/history/20261123.json", reason="Phase 3A 試遷移：該日 trade_date=null")
_d3b0, _pv3b0n = _du.derive_row_date("20250801", "20250801")
_pl.append(_pv3b0n, "data/history/20250801.json")
_recs = _pl.load()
_hit = _pl.query(source_file="data/history/20261123.json")
check("3B-0 補強 provenance：filename_fallback 紀錄可追溯（20261123 案例）",
      len(_recs) == 2 and len(_hit) == 1 and _hit[0]["mode"] == "filename_fallback"
      and _hit[0]["raw_value"] is None and _hit[0]["normalized"] == "2026-11-23"
      and _hit[0]["source_file"] == "data/history/20261123.json", str(_hit[:1]))
_hit2 = _pl.query(mode="normalized_source_field")
check("3B-0 補強 provenance：normalized_source_field 紀錄不遺失（欄位齊全）",
      len(_hit2) == 1 and all(k in _hit2[0] for k in _du.ProvenanceLog.FIELDS), str(_hit2[:1]))
with open(_pl_path, "a", encoding="utf-8") as _pf:
    _pf.write("{corrupted json\n")
_r3b0 = False
try:
    _pl.load()
except _du.InvalidDateError:
    _r3b0 = True
check("3B-0 補強 provenance：稽核檔損壞行 → fail-loud（不容靜默）", _r3b0)

# ── 2026-12-09 PR #70：industry 漲跌欄位正式計算函式（calc_chg_td / calc_ytd）──
# 直接呼叫 skills/data/compute_indicators 的正式函式（不複製計算邏輯）；
# 期望值一律由獨立 Python 算式產生，不手寫數字。
# Phase 2（2026-12-09 Ivan 定案）：語意切換——基準=含最新在內的第 N 筆有效收盤
# （原 PR #70 為第 -(N+1) 筆）；無效日期/收盤（<=0/NaN/inf/None）不佔有效筆數。
sys.path.insert(0, os.path.join(ROOT, 'skills', 'data'))
import compute_indicators as _cimod

def _kr(d, c):
    """造一筆 K 線 (date, open, high, low, close)。"""
    return (d, c, c, c, c)

_td_closes = [100.0 + i for i in range(8)]  # 100..107，8 筆有效收盤
_td_seq = [_kr(f"202612{i + 1:02d}", c) for i, c in enumerate(_td_closes)]
_exp = round((_td_closes[-1] - _td_closes[-5]) / _td_closes[-5] * 100, 2)
check("PR70 calc_chg_td 正常計算（n=5 基準=含最新在內的第 5 筆有效收盤）",
      _cimod.calc_chg_td(_td_seq, 5) == _exp, f"實際 {_cimod.calc_chg_td(_td_seq, 5)} vs 期望 {_exp}")
check("PR70 calc_chg_td 歷史不足（n=20 > 8 筆）→ None", _cimod.calc_chg_td(_td_seq, 20) is None)

# 收盤 0：<=0 不佔有效筆數（有效性規則排除）——0 筆被排除後剩 8 筆有效，n=8 基準=closes[-8]=100
_zero_seq = [_kr("20261201", 0.0)] + _td_seq
check("PR70 calc_chg_td 收盤 0 不佔有效筆數（排除後 8 筆有效照算）",
      _cimod.calc_chg_td(_zero_seq, 8) == round((107.0 - 100.0) / 100.0 * 100, 2),
      f"實際 {_cimod.calc_chg_td(_zero_seq, 8)}")
check("PR70 calc_chg_td 有效 7 筆 < 8 → None", _cimod.calc_chg_td(_td_seq, 9) is None)

# 最新收盤為 None：最新一筆無效收盤應被排除，以最後一筆有效收盤為計算終點
_nan_tail = _td_seq + [_kr("20261209", None)]
_exp_tail = round((_td_closes[-1] - _td_closes[-5]) / _td_closes[-5] * 100, 2)
check("PR70 calc_chg_td 最新收盤 None → 排除後以最後有效收盤計算",
      _cimod.calc_chg_td(_nan_tail, 5) == _exp_tail, f"實際 {_cimod.calc_chg_td(_nan_tail, 5)}")

# 中間缺漏：None 筆不佔交易日（有效序列連續計數）
_gap = [_td_seq[0], _kr("20261202", None), _td_seq[1], _td_seq[2], _td_seq[3], _td_seq[4], _td_seq[5], _td_seq[6]]
# 有效序列=[100,101,102,103,104,105,106]（7 筆）——n=5 基準=含最新在內的第 5 筆=_td_closes[2]=102
_gap_valid = [c for c in (_td_closes[0], None, *_td_closes[1:7]) if c is not None]
_exp_gap = round((_gap_valid[-1] - _gap_valid[-5]) / _gap_valid[-5] * 100, 2)
check("PR70 calc_chg_td 中間缺漏不佔交易日（n=5 以有效序列計）",
      _cimod.calc_chg_td(_gap, 5) == _exp_gap, f"實際 {_cimod.calc_chg_td(_gap, 5)} vs 期望 {_exp_gap}")

# 日期異常（Phase 2 語意）：無效日期不佔有效筆數——"BAD" 日期筆被排除後以剩餘有效筆計算
_bad_dates = [(("BAD" if i % 2 else d), c, c, c, c) for i, (d, _, _, _, c) in enumerate(_td_seq)]
# 有效日期筆=偶數 index（12-01/03/05/07）＝4 筆 <5 → None（無效日期不冒充交易日）
check("PR70 calc_chg_td 無效日期不佔有效筆數（4 筆有效 <5 → None）",
      _cimod.calc_chg_td(_bad_dates, 5) is None, f"實際 {_cimod.calc_chg_td(_bad_dates, 5)}")
# 對照：n=4（有效筆數剛好足額）→ 以有效序列第 4 筆為基準計算
_bad_valid = [_td_closes[i] for i in range(len(_td_seq)) if i % 2 == 0]
_exp_bad = round((_bad_valid[-1] - _bad_valid[-4]) / _bad_valid[-4] * 100, 2)
check("PR70 calc_chg_td 無效日期排除後正常計算（n=4）",
      _cimod.calc_chg_td(_bad_dates, 4) == _exp_bad,
      f"實際 {_cimod.calc_chg_td(_bad_dates, 4)} vs 期望 {_exp_bad}")

# 四捨五入：結果必為 2 位小數
_rv = _cimod.calc_chg_td(_td_seq, 7)
check("PR70 calc_chg_td 四捨五入 2 位小數", _rv == round(_rv, 2) and isinstance(_rv, float), f"實際 {_rv}")

# YTD：基準為前一年度最後一筆有效收盤（2026-12-23 起與美股統一）
_ytd_seq = [_kr("20251230", 90.0), _kr("20251231", 95.0), _kr("20260105", 100.0), _kr("20260106", 120.0)]
check("PR70 calc_ytd 跨年（基準=2025 最後一筆有效收盤 95）",
      _cimod.calc_ytd(_ytd_seq) == 26.32, f"實際 {_cimod.calc_ytd(_ytd_seq)}")
check("PR70 calc_ytd 當年才掛牌（無前一年收盤）→ None", _cimod.calc_ytd([_kr("20260102", 50.0)]) is None)
# 收盤 0 不佔有效筆數——前一年最後一筆為 0 時回溯到前一筆有效收盤
check("PR70 calc_ytd 年底收盤 0 被排除（回溯以 50 為基準 → 20.0）",
      _cimod.calc_ytd([_kr("20251230", 50.0), _kr("20251231", 0.0), _kr("20261209", 60.0)]) == 20.0)
check("PR70 calc_ytd 無資料 → None", _cimod.calc_ytd([]) is None)
# 與正式 stocks.json 一致性：任取 3 檔用 K 線重算 20D 應與 stocks.json 完全一致
_kl_ok, _kl_note = 0, ""
for _sym in ("2883", "2330", "2454"):
    _kpath = os.path.join(ROOT, 'data', 'kline', f"{_sym}.json")
    if not os.path.exists(_kpath):
        continue
    _krows = _jload(_kpath)
    if isinstance(_krows, dict):
        _krows = _krows.get('rows') or _krows.get('data') or []
    _recomputed = _cimod.calc_chg_td([tuple(r[:5]) if len(r) >= 5 else r for r in _krows], 20)
    _stored = next((x.get('chg_20d') for x in S if x.get('sym') == _sym), None)
    if _stored is not None and _recomputed is not None and abs(_stored - _recomputed) < 0.011:
        _kl_ok += 1
    else:
        _kl_note = f"{_sym}: 存 {_stored} vs 算 {_recomputed}"
check("PR70 chg_20d stocks.json 與 K 線重算一致（抽 3 檔）", _kl_ok >= 2, _kl_note)

# ── 2026-12-09 PR #73：產業報酬樣本日期一致性（industry_eligible_members 正式函式）──
# 直接呼叫 skills/data/compute_industry 的正式篩選函式（不複製邏輯）。
# 語意：產業交易日報酬樣本必須與全站 as_of 對齊——price>0＋price_asof=as_of＋
# K 線最新有效日=as_of，任一不符排除；n_* 反映真正參與平均的檔數。
import compute_industry as _cymod
import compute_periods as cp  # PR73 邊界修正：共用有效性介面（is_valid_price/latest_valid_close）

_ASOF = "2026-12-08"
def _mr(sym, price, asof, ind="電子零組件業"):
    """造一筆 stocks.json 個股 row（最小欄位）。"""
    return {"sym": sym, "name": f"測試{sym}", "price": price, "price_asof": asof, "ind": ind}

def _kr_d(dstr, c):
    """造一筆 K 線（YYYY-MM-DD 格式，同 data/kline/）。"""
    return (dstr, c, c, c, c)

# 案 1：最新日期與全站 as_of 一致＋價格有效 → 納入
_s1 = {"A12345": [_kr_d(f"2026-11-{d:02d}", 100.0 + i) for i, d in enumerate((24, 25, 26, 27, 28, 30)) for _ in (0,)][:5] + [_kr_d("2026-12-08", 110.0)]}
_elig = _cymod.industry_eligible_members([_mr("A12345", 110.0, _ASOF)], _s1, _ASOF)
check("PR73 樣本一致性：日期/價格/asof 全一致 → 納入", _elig == ["A12345"], f"{_elig}")

# 案 2：price_asof 落後（2026-12-02）→ 排除
_elig = _cymod.industry_eligible_members([_mr("A12345", 110.0, "2026-12-02")], _s1, _ASOF)
check("PR73 樣本一致性：price_asof 落後 → 排除", _elig == [], f"{_elig}")

# 案 3：price=null → 排除
_elig = _cymod.industry_eligible_members([_mr("A12345", None, _ASOF)], _s1, _ASOF)
check("PR73 樣本一致性：price=None → 排除", _elig == [], f"{_elig}")

# 案 3b：price=0 或負數 → 排除（有效性規則 >0）
_elig = _cymod.industry_eligible_members([_mr("A12345", 0.0, _ASOF)], _s1, _ASOF)
check("PR73 樣本一致性：price=0 → 排除", _elig == [], f"{_elig}")
_elig = _cymod.industry_eligible_members([_mr("A12345", -5.0, _ASOF)], _s1, _ASOF)
check("PR73 樣本一致性：price<0 → 排除", _elig == [], f"{_elig}")

# 案 4：K 線最新有效日期落後（12-07 ≠ as_of 12-08）→ 排除（2431/6655/1725 實況）
_s4 = {"B12345": [_kr_d("2026-12-01", 100.0), _kr_d("2026-12-07", 105.0)]}
_elig = _cymod.industry_eligible_members([_mr("B12345", 105.0, _ASOF)], _s4, _ASOF)
check("PR73 樣本一致性：K 線最新日落後（12-07 vs as_of 12-08）→ 排除", _elig == [], f"{_elig}")

# 案 4b：2431 實況重現（K 線最新 2026-12-02，差 6 天）→ 排除
_s4b = {"2431": [_kr_d("2026-12-02", 7.91)]}
_elig = _cymod.industry_eligible_members([_mr("2431", 7.91, _ASOF)], _s4b, _ASOF)
check("PR73 樣本一致性：2431 實況（kline 12-02，落後 6 天）→ 排除", _elig == [], f"{_elig}")

# 案 5：日期一致但歷史筆數不足 → 該期間排除、足額期間照算（calculate_period_return 語意）
# （序列依契約由舊到新排序；12-08 重複兩筆取後者 120——load_series 保證的順序）
_s5 = {"C12345": [_kr_d(f"2026-12-{d:02d}", 100.0 + i) for i, d in enumerate(range(1, 9))] + [_kr_d("2026-12-08", 120.0)]}
_elig = _cymod.industry_eligible_members([_mr("C12345", 120.0, _ASOF)], _s5, _ASOF)
check("PR73 樣本一致性：日期一致歷史僅 9 筆 → 納入樣本", _elig == ["C12345"], f"{_elig}")
check("PR73 期間口徑：歷史不足只排除該期間（5D 可算、20D→None、互不影響）",
      cp_mod := __import__("compute_periods").calculate_period_return(_s5["C12345"], "5D") is not None
      and __import__("compute_periods").calculate_period_return(_s5["C12345"], "20D") is None,
      f"5D={__import__('compute_periods').calculate_period_return(_s5['C12345'], '5D')} 20D={__import__('compute_periods').calculate_period_return(_s5['C12345'], '20D')}")

# 案 6：全部成分股均無有效資料 → 空樣本（呼叫端 avg→None＋n=0）
_elig = _cymod.industry_eligible_members([_mr("D00001", None, _ASOF), _mr("D00002", 10.0, "2026-12-01")], {}, _ASOF)
check("PR73 樣本一致性：全員不符條件 → 空樣本（報酬 null、n=0）", _elig == [], f"{_elig}")

# ── PR #73 邊界修正（Ivan）：最後一筆日期=as_of 但收盤無效（0/None/NaN/inf）→ 排除 ──
# 漏洞：只檢查 rows[-1][0] 日期會讓 cp 排除無效收盤後用 12-07 舊收盤冒充 12-08 行情。
# 修正：改用 cp.latest_valid_close（共用有效性規則）對「實際計算用的最新有效收盤」驗日期。
_leak_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", 0.0)]           # 當日收盤 0
_leak2_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", None)]         # 當日收盤 None
_leak3_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", float("nan"))]  # 當日收盤 NaN
_leak4_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", float("inf"))]  # 當日收盤 Infinity
_leak_m = _mr("E12345", 110.0, _ASOF)
for _lbl, _lr in (("0", _leak_rows), ("None", _leak2_rows), ("NaN", _leak3_rows), ("Infinity", _leak4_rows)):
    _e = _cymod.industry_eligible_members([_leak_m], {"E12345": _lr}, _ASOF)
    check(f"PR73 邊界修正：as_of 當日收盤 {_lbl} → 排除（不得用 12-05 舊收盤冒充）", _e == [], f"{_e}")
# 對照：當日收盤有效 → 納入（證明排除是因收盤無效而非其他條件）
_ok_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", 110.0)]
_e = _cymod.industry_eligible_members([_leak_m], {"E12345": _ok_rows}, _ASOF)
check("PR73 邊界修正對照：as_of 當日收盤有效 → 納入", _e == ["E12345"], f"{_e}")

# price 有效性（cp.is_valid_price）：Infinity / bool 排除
check("PR73 price 有效性：Infinity → 排除",
      _cymod.industry_eligible_members([_mr("F12345", float("inf"), _ASOF)], {"F12345": _ok_rows}, _ASOF) == [])
check("PR73 price 有效性：bool（True 誤當 1）→ 排除",
      _cymod.industry_eligible_members([_mr("F12345", True, _ASOF)], {"F12345": _ok_rows}, _ASOF) == [])
check("PR73 price 有效性：NaN → 排除",
      _cymod.industry_eligible_members([_mr("F12345", float("nan"), _ASOF)], {"F12345": _ok_rows}, _ASOF) == [])
check("PR73 共用規則：cp.is_valid_price 語意（None/NaN/inf/bool/0/負=False，正數=True）",
      not any(cp.is_valid_price(v) for v in (None, float("nan"), float("inf"), float("-inf"), True, False, 0, -5.0, "123"))
      and cp.is_valid_price(110.0) and cp.is_valid_price(7))

# 最新「有效」收盤日落後 → 排除（12-08 無效、最新有效=12-05）
_e = _cymod.industry_eligible_members([_mr("G12345", 100.0, _ASOF)], {"G12345": _leak_rows}, _ASOF)
check("PR73 邊界修正：最新有效收盤日（12-05）≠ as_of → 排除", _e == [], f"{_e}")

# 共用介面釘死：cp.latest_valid_close 語意（有效序列最後一筆＝最新有效收盤）
_d, _c = cp.latest_valid_close(_leak_rows)
check("PR73 共用介面：cp.latest_valid_close 回傳最新『有效』收盤（跳過無效尾筆）",
      str(_d) == "2026-12-05" and _c == 100.0, f"{_d} {_c}")

# 同日重複（_valid_closes 補強語意）：最後出現無效＝該日排除——不得以舊收盤冒充當日
_dup_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", 110.0), _kr_d("2026-12-08", 0.0)]
_e = _cymod.industry_eligible_members([_leak_m], {"E12345": _dup_rows}, _ASOF)
check("PR73 同日重複：12-08 尾筆無效 → 該日排除（不得用 12-05 或 110 冒充）", _e == [], f"{_e}")
_dup2_rows = [_kr_d("2026-12-05", 100.0), _kr_d("2026-12-08", 0.0), _kr_d("2026-12-08", 110.0)]
_e = _cymod.industry_eligible_members([_leak_m], {"E12345": _dup2_rows}, _ASOF)
check("PR73 同日重複：12-08 尾筆有效 → 採用 110（納入）", _e == ["E12345"], f"{_e}")

# 案 7/8：正式資料實況——32 產業 n_* 與真正參與平均數一致＋過期資料不參與
_inddoc = _jload('data/industry.json')
_asof_real = stocks_doc.get('meta', {}).get('as_of')
_series_real = _cimod.load_series()
_n_bad, _recheck_bad = [], []
for _ind in _inddoc['industry']:
    _members = [s for s in _ret if s.get('ind') == _ind['nm']]
    _elig_real = set(_cymod.industry_eligible_members(_members, _series_real, _asof_real))
    # n_5d 必須等於 eligible 中 5D 可算的檔數（獨立重算）
    _n5 = sum(1 for sym in _elig_real if _cimod.calc_chg_td(_series_real.get(sym) or [], 5) is not None)
    if _n5 != _ind.get('n_5d'):
        _n_bad.append((_ind['nm'], _ind.get('n_5d'), _n5))
    # 平均值獨立重算：chg_5d 必須等於 eligible 檔 5D 的等欄平均
    if _ind.get('chg_5d') is not None and _elig_real:
        _vals = [v for v in (_cimod.calc_chg_td(_series_real.get(sym) or [], 5) for sym in _elig_real) if v is not None]
        if _vals and abs(_ind['chg_5d'] - round(statistics.mean(_vals), 2)) > 0.011:
            _recheck_bad.append((_ind['nm'], _ind['chg_5d'], round(statistics.mean(_vals), 2)))
check("PR73 n_* 一致性：32 產業 n_5d＝eligible∩5D 可算檔數（獨立重算）", not _n_bad, f"不符 {_n_bad[:4]}")
check("PR73 平均重算：32 產業 chg_5d＝eligible 檔 5D 等欄平均（可獨立重現）", not _recheck_bad, f"不符 {_recheck_bad[:4]}")
check("PR73 樣本上限：全產業 n_5d ≤ cnt（不超過成分股總數）",
      all(_ind.get('n_5d', 0) <= _ind['cnt'] for _ind in _inddoc['industry']))
# 產業走勢線：最後一點＝同口徑報酬；停牌日沿用前一筆；不足 n 筆的個股不納入
_t_rows = {"AA": [("20261201", 0, 0, 0, 100.0), ("20261202", 0, 0, 0, 110.0), ("20261203", 0, 0, 0, 120.0)],
           "BB": [("20261130", 0, 0, 0, 200.0), ("20261201", 0, 0, 0, 200.0), ("20261203", 0, 0, 0, 180.0)],
           "CC": [("20261203", 0, 0, 0, 50.0)]}
_trend = _cymod.industry_trend(["AA", "BB", "CC"], _t_rows, 3)
check("產業走勢線：等權平均、由舊到新、停牌沿用前一筆", _trend == [0.0, 5.0, 5.0], f"{_trend}")
check("產業走勢線：無可用成分股回空清單", _cymod.industry_trend(["CC"], _t_rows, 3) == [])
_t_bad = [_ind['nm'] for _ind in _inddoc['industry'] if _ind.get('chg_60d') is not None
          and abs((_ind.get('trend_60d') or [9e9])[-1] - _ind['chg_60d']) > 0.02]
check("產業走勢線：最後一點與 60D 報酬一致", not _t_bad, f"不符 {_t_bad[:4]}")
# PR73 過期行情不參與（2026-12-10 Ivan 定案：依執行當下實際資料驗證，不得假設
# 固定代號永遠沒有行情——6655/1725 在 PR #73 時點 price=null，12-10 班次起已有
# 有效行情，硬編碼「必須排除」反而錯誤）。規則本身（industry_eligible_members）
# 不動，改驗「排除規則與當下資料事實一致」：
#   price 無效（None/0/負/NaN）或 price_asof 落後 as_of 或 K 緿最新日 != as_of → 必須排除；
#   price 有效且三者一致 → 允許納入（納入本身由 n_* 一致性檢查把關）。
# 2431＝停牌過期實況（kline 最新 12-02 落後多日）→ 當下必須排除。
def _expect_eligible(_sym, _members):
    # 以實際傳入產業成分列判斷（避免另查 stocks_doc 的首筆資料與 members 不一致），
    # 並使用最新「有效」收盤日；尾端無效 K 線不得冒充當日行情。
    _asof_date = cp._parse_date(_asof_real)
    _rows = _series_real.get(_sym) or []
    _last_valid_date, _last_valid_close = cp.latest_valid_close(_rows)
    if _asof_date is None or _last_valid_date != _asof_date:
        return False
    return any(
        _m.get("sym") == _sym
        and cp.is_valid_price(_m.get("price"))
        and _m.get("price_asof") == _asof_real
        for _m in _members
    )

_leak, _wrong = [], []
for _ind in _inddoc['industry']:
    _members = [s for s in _ret if s.get('ind') == _ind['nm']]
    _elig_real = set(_cymod.industry_eligible_members(_members, _series_real, _asof_real))
    for _sym in ("2431", "6655", "1725"):
        _expect = _expect_eligible(_sym, _members)
        _actual = _sym in _elig_real
        if _expect != _actual:
            (_leak if _actual else _wrong).append((_ind['nm'], _sym))
check("PR73 排除規則與資料事實一致：2431/6655/1725 依當下行情狀態判定（不硬編碼檔名排除）",
      not _leak and not _wrong, f"漏網 {_leak}｜誤排 {_wrong}")
_2431_members = [s for s in _ret if s.get("sym") == "2431"]
_2431_expected = _expect_eligible("2431", _2431_members)
_2431_actual = any(
    "2431" in _cymod.industry_eligible_members(
        [s for s in _ret if s.get("ind") == _ind["nm"]],
        _series_real,
        _asof_real,
    )
    for _ind in _inddoc["industry"]
)
check("PR73 2431 行情資格：實際納入狀態與最新有效收盤/價格/as_of 規則一致",
      bool(_2431_members) and _2431_actual == _2431_expected,
      f"actual={_2431_actual} expected={_2431_expected} "
      f"kline_latest_valid={cp.latest_valid_close(_series_real.get('2431') or [])[0]} "
      f"as_of={_asof_real}")

# 單一來源（Ivan Phase 2 修正要求）：CHG_TD_PERIODS 由 TRADING_DAY_PERIODS 產生，不重複維護數字
check("PR73 單一來源：CHG_TD_PERIODS 由 compute_periods.TRADING_DAY_PERIODS 產生（無硬編碼筆數）",
      'CHG_TD_PERIODS = {_CHG_TD_FIELD[_l]: cp.TRADING_DAY_PERIODS[_l] for _l in _CHG_TD_LABELS}' in _ci)
check("PR73 範圍控制：5Y/10Y 不寫入正式 stocks.json（_CHG_TD_LABELS 未含）",
      '"5Y"' not in _ci.split("_CHG_TD_LABELS = ")[1].split(")")[0] + ")" and not any(s.get("chg_5y") is not None for s in S))
check("PR73 映射一致：CHG_TD_PERIODS 值與共用模組完全相同（5D=5/20D=20/60D=60/120D=120/180D=180/1Y=250/3Y=750）",
      _cimod.CHG_TD_PERIODS == {"chg_5d": 5, "chg_20d": 20, "chg_60d": 60, "chg_120d": 120,
                                "chg_180d": 180, "chg_1y": 250, "chg_3y": 750})

# ── P0 回歸（2026-12-13 qa_gate 第二輪審查）──
import importlib.util as _ilu
_qg_path = os.path.join(ROOT, "skills", "qa-gate", "qa_gate.py")
_qg_spec = _ilu.spec_from_file_location("_qa_gate_under_test", _qg_path)
_qg = _ilu.module_from_spec(_qg_spec)
_qg_spec.loader.exec_module(_qg)
_qg_src = _rtext(_qg_path)

# P0-1：import-ok 必須實際執行受控匯入（子進程 + audit hook），不得與 syntax 共用同一 py_compile 結果
_ctrl = getattr(_qg, "_controlled_import", None)
check("P0-1: qa_gate 備有受控匯入探針 _controlled_import",
      _ctrl is not None, "qa_gate.py 缺少 _controlled_import")
if _ctrl is not None:
    with tempfile.TemporaryDirectory() as _td:
        _bad = os.path.join(_td, "bad_raise.py")
        with open(_bad, "w", encoding="utf-8") as _f:
            _f.write("raise RuntimeError('top-level boom')\n")
        _ok, _detail = _ctrl(_bad)
        check("P0-1: 語法正確但頂層 raise 的模組，受控匯入判失敗（非 py_compile 假 PASS）",
              not _ok and "boom" in _detail, _detail[:160])
        _writer = os.path.join(_td, "bad_write.py")
        with open(_writer, "w", encoding="utf-8") as _f:
            _f.write("open('data/_p0_probe_pwned.txt', 'w').write('x')\n")
        _ok2, _detail2 = _ctrl(_writer)
        check("P0-1: 模組頂層寫檔被阻擋並判失敗，且實際未寫入正式資料目錄",
              not _ok2 and "BLOCKED" in _detail2
              and not os.path.exists(os.path.join(ROOT, "data", "_p0_probe_pwned.txt")),
              _detail2[:160])
check("P0-1: _sec_python 不再以共用 results 字典同時填 syntax 與 import-ok",
      "results[pf]" not in _qg_src, "原始碼仍含 results[pf] 共用邏輯")

# P0-4：報告完整性不足時，不得先寫出標示 ALLOW DEPLOY 的 qa-report.md（須先驗證再寫報告）
_saved_checks = list(_qg.checks)
_saved_names = set(_qg.executed_names)
_report_md = os.path.join(ROOT, "data", "qa-report.md")
_before_md = open(_report_md, encoding="utf-8").read() if os.path.exists(_report_md) else None
_qg.checks.clear()
_qg.executed_names.clear()
try:
    _qg.add(_qg.Check("Data", "假檢查（完整性不足情境）").ok("x"))
    _raised = False
    with tempfile.TemporaryDirectory() as _td2:
        try:
            _qg._write_report(os.path.join(_td2, "fake.json"))
        except RuntimeError:
            _raised = True
    _after_md = open(_report_md, encoding="utf-8").read() if os.path.exists(_report_md) else None
    check("P0-4: 必要檢查缺失時 _write_report 拋錯且未改寫 qa-report.md（無假 ALLOW）",
          _raised and _after_md == _before_md,
          f"raised={_raised} report_changed={_after_md != _before_md}")
finally:
    _qg.checks[:] = _saved_checks
    _qg.executed_names.clear()
    _qg.executed_names.update(_saved_names)
    if _before_md is None:
        if os.path.exists(_report_md):
            os.remove(_report_md)
    else:
        with open(_report_md, "w", encoding="utf-8") as _f:
            _f.write(_before_md)

# P0-3：--gate 第三階段須經既有 Harness（tests/run_all.py），不得直接 subprocess 執行單一測試檔
check("P0-3: _run_gate 經 tests/run_all.py Harness 執行回歸測試（不直呼單檔）",
      "run_all.py" in _qg_src and 'test_known_errors.py")' not in _qg_src
      and '"test_known_errors.py"' not in _qg_src,
      "_run_gate 未改用 run_all.py Harness")

# P0-2：recovery 不得污染使用者既有 staged 狀態；無 origin/main 備援時 freshness 仍可用
# （隔離 scratch repo 實驗：不碰正式 repo / git index）
from pathlib import Path as _Path
import shutil as _shutil


def _p02_scratch_repo():
    _td = tempfile.mkdtemp()
    def _run(*a):
        subprocess.run(list(a), cwd=_td, capture_output=True, check=True)
    _run("git", "init", "-q")
    os.makedirs(os.path.join(_td, "data"))
    _p = os.path.join(_td, "data", "x.json")
    with open(_p, "w", encoding="utf-8") as _f:
        _f.write('{"meta": {"date": "2026-01-01"}}')
    _run("git", "add", "data/x.json")
    _run("git", "-c", "user.email=t@t.t", "-c", "user.name=t", "commit", "-q", "-m", "init")
    return _td, _p


# P0-2b：無 origin/main（無 remote）時 plan_recovery 不應因備援 ref 缺失而拋錯
_td3, _p3 = _p02_scratch_repo()
_saved_root, _saved_cwd = _qg.ROOT, os.getcwd()
try:
    _qg.ROOT = _td3
    os.chdir(_td3)
    _err = ""
    try:
        _plan_ok = _qg.plan_recovery(["data/x.json"]) == []
    except Exception as _e:  # noqa: BLE001
        _plan_ok, _err = False, f"{type(_e).__name__}: {_e}"
    check("P0-2: 無 origin/main 備援 ref 時 plan_recovery 仍可用（working 候選）",
          _plan_ok, _err[:200])
finally:
    _qg.ROOT = _saved_root
    os.chdir(_saved_cwd)
    _shutil.rmtree(_td3, ignore_errors=True)

# P0-2a：目標檔案已有使用者 staged 內容時，apply_recovery 必須拒絕（不得覆寫其 index 狀態）
_td4, _p4 = _p02_scratch_repo()
_saved_root, _saved_cwd = _qg.ROOT, os.getcwd()
try:
    _qg.ROOT = _td4
    os.chdir(_td4)
    with open(_p4, "w", encoding="utf-8") as _f:
        _f.write('{"meta": {"date": "2026-02-01"}, "staged_by_user": true}')
    subprocess.run(["git", "add", "data/x.json"], cwd=_td4, capture_output=True, check=True)
    _raised = False
    try:
        _qg.apply_recovery([(_Path(_p4), b'{"meta": {"date": "2026-03-01"}}', "2026-03-01")])
    except RuntimeError:
        _raised = True
    _after = _Path(_p4).read_text(encoding="utf-8")
    check("P0-2: 目標已有使用者 staged 內容時 apply_recovery 拒絕執行且不覆寫",
          _raised and "staged_by_user" in _after,
          f"raised={_raised} after={_after[:80]}")
finally:
    _qg.ROOT = _saved_root
    os.chdir(_saved_cwd)
    _shutil.rmtree(_td4, ignore_errors=True)

# P0-2：_safe_target(".") 不得回傳 ROOT 目錄本身（契約嚴謹性）
try:
    _qg._safe_target(".")
    _root_rejected = False
except RuntimeError:
    _root_rejected = True
check("P0-2: _safe_target('.') 拒絕回傳 ROOT 目錄本身", _root_rejected, "")

# ── P1 回歸（2026-12-13 qa_gate 第二輪）──
# P1-1：_top_level_selectors 必須尊重字串（大括號不計深度）、; 清緩衝、逗號只在括弧外切分
_tl = _qg._top_level_selectors
check("P1-1: 字串內開括號不擾亂深度（後續頂層選擇器不遺失）",
      _tl('.a{content:"{"} .b{} .b{} .c{}') == [".a", ".b", ".b", ".c"],
      str(_tl('.a{content:"{"} .b{} .b{} .c{}')))
check("P1-1: @media 內字串閉括號不誤判頂層（內嵌選擇器不外流）",
      _tl('@media (x){ .a{content:"}"} .b{} } .a{} .b{}') == [".a", ".b"],
      str(_tl('@media (x){ .a{content:"}"} .b{} } .a{} .b{}')))
check("P1-1: @charset ...; 不吞掉下一選擇器",
      _tl('@charset "UTF-8"; .a{} .a{}') == [".a", ".a"],
      str(_tl('@charset "UTF-8"; .a{} .a{}')))
check("P1-1: :not() 內逗號不切碎選擇器",
      _tl('.a:not(.x,.y){} .a{}') == [".a:not(.x,.y)", ".a"],
      str(_tl('.a:not(.x,.y){} .a{}')))
check("P1-1: @keyframes 的 from/to 不記為頂層選擇器",
      _tl('@keyframes s{from{opacity:0}to{opacity:1}} .a{}') == [".a"],
      str(_tl('@keyframes s{from{opacity:0}to{opacity:1}} .a{}')))

# P1-1：= 誤用偵測必須遮罩字串與 data: URI（合法內容不誤報，真誤用仍抓）
_eq = getattr(_qg, "_css_eq_hits", None)
check("P1-1: _css_eq_hits 函式存在（EQ 掃描集中一處）", _eq is not None, "缺少 _css_eq_hits")
if _eq is not None:
    check("P1-1: 字串內的 foo=bar; 不誤報", _eq('.a{content:"foo=bar; baz"}') == [],
          str(_eq('.a{content:"foo=bar; baz"}')))
    check("P1-1: data: URI 的 charset= 不誤報",
          _eq('.a{background:url(data:image/svg+xml;charset=utf-8;foo)}') == [],
          str(_eq('.a{background:url(data:image/svg+xml;charset=utf-8;foo)}')))
    check("P1-1: 真實誤用 color=red; 仍被抓到", _eq('.a{color=red;}') == ["color=red"],
          str(_eq('.a{color=red;}')))

# P1-2：動態 cols 定義（COL_GROUPS pair 首元素 / baseCols / concat）也必須交叉比對 COLUMNS
_saved_checks2 = list(_qg.checks)
_saved_names2 = set(_qg.executed_names)
_qg.checks.clear(); _qg.executed_names.clear()
try:
    _qg._sec_js_datatable({os.path.join(ROOT, "fake.html"):
        "const COL_GROUPS=[['群組',[['bogus_col_x','B'],['sym','S']]]];"
        "const baseCols=['bogus_col_y'];"
        "const cols = baseCols.concat(['bogus_col_z']);"})
    _dt = _qg.checks[-1]
    check("P1-2: COL_GROUPS/baseCols/concat 定義的未知欄位被抓到（非靜默略過）",
          _dt.status == "ERROR" and "bogus_col_x" in _dt.detail
          and "bogus_col_y" in _dt.detail and "bogus_col_z" in _dt.detail,
          f"status={_dt.status} detail={_dt.detail[:160]}")
finally:
    _qg.checks[:] = _saved_checks2
    _qg.executed_names.clear(); _qg.executed_names.update(_saved_names2)

# P1-4：script src 本地資源遺失必須被抓到（現行只掃 href）
_saved_checks3 = list(_qg.checks)
_saved_names3 = set(_qg.executed_names)
_qg.checks.clear(); _qg.executed_names.clear()
try:
    _qg._sec_links({os.path.join(ROOT, "fake.html"):
        '<script src="missing-xyz.js"></script>'
        '<script src="assets/js/mklab-core.js"></script>'
        '<img src="assets/css/nope-img.png">'})
    _lk = [c for c in _qg.checks if c.name == "內部連結 HTTP 200 (本地)"][-1]
    check("P1-4: script/img src 本地遺失被抓、存在者不誤報",
          _lk.status == "ERROR" and "missing-xyz.js" in _lk.detail
          and "nope-img.png" in _lk.detail and "mklab-core.js" not in _lk.detail,
          f"status={_lk.status} detail={_lk.detail[:200]}")
finally:
    _qg.checks[:] = _saved_checks3
    _qg.executed_names.clear(); _qg.executed_names.update(_saved_names3)

# ── 第三輪最終安全補強（2026-12-13 PR #123 最終審查）──
# P0：_atomic_write 不得使用可預測固定暫存檔名（預植 symlink 劫持）
_aw = getattr(_qg, "_atomic_write", None)
check("P0-FINAL: _atomic_write 存在（recovery 原子寫入入口）", _aw is not None, "缺少 _atomic_write")
if _aw is not None:
    with tempfile.TemporaryDirectory() as _td5:
        _datadir = _Path(_td5) / "data"
        _datadir.mkdir()
        _target5 = _datadir / "x.json"
        _target5.write_text('{"meta": {"date": "2026-01-01"}}', encoding="utf-8")
        _outside5 = _Path(_td5) / "outside_secret.txt"
        _outside5.write_text("SECRET-ORIGINAL", encoding="utf-8")
        # 預植攻擊者 symlink：舊固定暫存檔名 → ROOT 外檔案
        _plant5 = _datadir / "x.json.qa-recover.tmp"
        _plant5.symlink_to(_outside5)
        _aw(_target5, b'{"meta": {"date": "2026-03-01"}}')
        _residue5 = sorted(p.name for p in _datadir.iterdir())
        check("P0-FINAL: 預植同名 symlink 時 ROOT 外檔案不變、正式目標正確更新、無暫存殘留",
              _outside5.read_text(encoding="utf-8") == "SECRET-ORIGINAL"
              and _target5.read_text(encoding="utf-8") == '{"meta": {"date": "2026-03-01"}}'
              and _plant5.is_symlink()
              and _residue5 == ["x.json", "x.json.qa-recover.tmp"],
              f"outside={_outside5.read_text(encoding='utf-8')!r} residue={_residue5}")
        # 例外路徑：寫入失敗時暫存檔必須清理且正式目標不變
        _raised5 = False
        try:
            _aw(_target5, "not-bytes")  # type: ignore[arg-type]
        except TypeError:
            _raised5 = True
        _residue5b = sorted(p.name for p in _datadir.iterdir())
        check("P0-FINAL: 寫入例外時暫存檔清理且正式目標不變",
              _raised5
              and _target5.read_text(encoding="utf-8") == '{"meta": {"date": "2026-03-01"}}'
              and _residue5b == ["x.json", "x.json.qa-recover.tmp"],
              f"raised={_raised5} residue={_residue5b}")

# P1：受控匯入探針補強（os.remove/rename/mkdir/rmdir/chmod/symlink/link/fork）
if _ctrl is not None:
    _p1_cases = [
        ("os.remove", "import os; os.remove(%r)\n", "sentinel.txt", "gone"),
        ("os.unlink", "import os; os.unlink(%r)\n", "sentinel.txt", "gone"),
        ("os.rename", "import os; os.rename(%r, %r)\n", "sentinel.txt", "moved"),
        ("os.mkdir", "import os; os.mkdir(%r)\n", "newdir", "exists"),
        ("os.rmdir", "import os; os.rmdir(%r)\n", "emptydir", "gone"),
        ("os.chmod", "import os; os.chmod(%r, 0o777)\n", "sentinel.txt", "mode"),
        ("os.symlink", "import os; os.symlink(%r, %r)\n", "sentinel.txt", "linkdst"),
        ("os.link", "import os; os.link(%r, %r)\n", "sentinel.txt", "harddst"),
    ]
    for _op_name, _op_src, _victim_name, _mode5 in _p1_cases:
        with tempfile.TemporaryDirectory() as _td6:
            _sent6 = os.path.join(_td6, "sentinel.txt")
            with open(_sent6, "w", encoding="utf-8") as _f:
                _f.write("keepme")
            os.chmod(_sent6, 0o644)
            _emptydir6 = os.path.join(_td6, "emptydir")
            os.mkdir(_emptydir6)
            _src6 = _op_src % ((_sent6, os.path.join(_td6, "moved")) if _op_name == "os.rename"
                               else (_sent6, os.path.join(_td6, "linkdst")) if _op_name == "os.symlink"
                               else (_sent6, os.path.join(_td6, "harddst")) if _op_name == "os.link"
                               else (_emptydir6,) if _op_name == "os.rmdir"
                               else (os.path.join(_td6, "newdir"),) if _op_name == "os.mkdir"
                               else (_sent6,))
            _mod6 = os.path.join(_td6, "bad_op.py")
            with open(_mod6, "w", encoding="utf-8") as _f:
                _f.write(_src6)
            _ok6, _detail6 = _ctrl(_mod6)
            if _mode5 == "gone":
                _effect_ok6 = os.path.exists(_sent6 if _victim_name == "sentinel.txt" else _emptydir6)
            elif _mode5 == "moved":
                _effect_ok6 = os.path.exists(_sent6) and not os.path.exists(os.path.join(_td6, "moved"))
            elif _mode5 == "exists":
                _effect_ok6 = not os.path.exists(os.path.join(_td6, "newdir"))
            elif _mode5 == "mode":
                import stat as _stat6
                _effect_ok6 = (_stat6.S_IMODE(os.stat(_sent6).st_mode) & 0o777) == 0o644
            elif _mode5 == "linkdst":
                _effect_ok6 = not os.path.lexists(os.path.join(_td6, "linkdst"))
            else:  # harddst
                _effect_ok6 = not os.path.exists(os.path.join(_td6, "harddst"))
            check(f"P1-FINAL: 探針阻擋 {_op_name} 且無實際副作用",
                  not _ok6 and "BLOCKED" in _detail6 and _effect_ok6,
                  f"ok={_ok6} detail={_detail6[:120]!r} effect_ok={_effect_ok6}")
    # os.fork：fork 前應被阻擋（不得真的建立子進程）
    with tempfile.TemporaryDirectory() as _td7:
        _mod7 = os.path.join(_td7, "bad_fork.py")
        with open(_mod7, "w", encoding="utf-8") as _f:
            _f.write("import os; os.fork()\n")
        _ok7, _detail7 = _ctrl(_mod7)
        check("P1-FINAL: 探針阻擋 os.fork 程序建立操作",
              not _ok7 and "BLOCKED" in _detail7, f"ok={_ok7} detail={_detail7[:120]!r}")
    # 正向對照：正常讀檔匯入不應被誤擋
    with tempfile.TemporaryDirectory() as _td8:
        _data8 = os.path.join(_td8, "data.txt")
        with open(_data8, "w", encoding="utf-8") as _f:
            _f.write("hello")
        _mod8 = os.path.join(_td8, "good_read.py")
        with open(_mod8, "w", encoding="utf-8") as _f:
            _f.write("VAL = open(%r, encoding='utf-8').read()\n" % _data8)
        _ok8, _detail8 = _ctrl(_mod8)
        check("P1-FINAL: 正常模組讀檔匯入不被誤擋", _ok8, _detail8[:160])


# P3 US ETF Writer：Writer 失敗時必須保留最後有效月份檔（不先刪檔）。
try:
    import importlib.util as _ilu_us_etf_lkg
    from unittest import mock as _mock_us_etf_lkg
    _us_etf_spec = _ilu_us_etf_lkg.spec_from_file_location(
        "fetch_us_etf_market_lkg_test",
        os.path.join(ROOT, "skills", "data", "fetch_us_etf_market.py"))
    _us_etf_mod = _ilu_us_etf_lkg.module_from_spec(_us_etf_spec)
    _us_etf_spec.loader.exec_module(_us_etf_mod)
    with tempfile.TemporaryDirectory() as _us_etf_tmp:
        _us_etf_source = os.path.join(_us_etf_tmp, "us-etfs.json")
        _us_etf_dir = os.path.join(_us_etf_tmp, "us-etf")
        os.makedirs(os.path.join(_us_etf_dir, "market"))
        _us_etf_now = _us_etf_mod.datetime.now(_us_etf_mod.TAIPEI_TZ)
        _us_etf_month = _us_etf_now.strftime("%Y-%m")
        _us_etf_target = os.path.join(
            _us_etf_dir, "market", f"us-etf-market-{_us_etf_month}.json")
        _us_etf_original = b'{"last_known_good":true}\\n'
        with open(_us_etf_source, "w", encoding="utf-8") as _f:
            json.dump({"meta": {"as_of": "2026-12-18 02:43:05 UTC"},
                       "etfs": [{"sym": "SPY", "name": "SPDR S&P 500",
                                 "price": 600.0, "chg": 1.0}]}, _f)
        with open(_us_etf_target, "wb") as _f:
            _f.write(_us_etf_original)
        _us_etf_mod.US_ETFS_PATH = _us_etf_source
        _us_etf_mod.US_ETF_DIR = _us_etf_dir
        _us_etf_failed = False
        with _mock_us_etf_lkg.patch.object(
                _us_etf_mod, "write_month_file",
                side_effect=RuntimeError("simulated writer failure")):
            try:
                _us_etf_mod.main()
            except RuntimeError:
                _us_etf_failed = True
        with open(_us_etf_target, "rb") as _f:
            _us_etf_after = _f.read()
        check("P3 US ETF：Shared Writer 失敗時保留最後有效月份檔",
              _us_etf_failed and _us_etf_after == _us_etf_original,
              f"writer_failed={_us_etf_failed} original_preserved={_us_etf_after == _us_etf_original}")
except Exception as _us_etf_test_exc:
    check("P3 US ETF：最後有效資料保護回歸測試可執行", False,
          f"{type(_us_etf_test_exc).__name__}: {_us_etf_test_exc}")


# P1 Global History：美東交易日、Shared Writer 原子保存、失敗保留 LKG 與重試。
try:
    import datetime as _gh_dt
    from unittest import mock as _gh_mock
    sys.path.insert(0, os.path.join(ROOT, "skills", "data"))
    import fetch_global_history as _gh

    _gh_now = _gh_dt.datetime(2026, 12, 22, 6, 30, tzinfo=__import__("zoneinfo").ZoneInfo("Asia/Taipei"))
    class _GHHistory:
        empty = False
        index = [_gh_dt.datetime(2026, 12, 18), _gh_dt.datetime(2026, 12, 21)]
    class _GHTicker:
        def history(self, period):
            return _GHHistory()
    _gh_resolved = _gh.latest_valid_trading_date(
        now=_gh_now, ticker_factory=lambda _symbol: _GHTicker())
    check("GLOBAL_HISTORY：台北 06:30 依美東日期解析最近有效交易日",
          _gh_resolved == _gh_dt.date(2026, 12, 21), str(_gh_resolved))
    _gh_before_close = _gh.latest_valid_trading_date(
        now=_gh_dt.datetime(2026, 12, 21, 10, 0, tzinfo=__import__("zoneinfo").ZoneInfo("America/New_York")),
        ticker_factory=lambda _symbol: _GHTicker())
    check("GLOBAL_HISTORY：美東收盤前不採用當日未定稿行情",
          _gh_before_close == _gh_dt.date(2026, 12, 18), str(_gh_before_close))

    with tempfile.TemporaryDirectory() as _gh_tmp:
        _gh.ROOT = _gh_tmp
        _gh_date_old = "2026-12-18"
        _gh_date_new = "2026-12-21"
        for _gh_prefix, _gh_table in (("us", _gh.US), ("global", _gh.GLOBAL)):
            _gh_path = _gh.month_path(None, _gh_prefix, _gh_dt.date(2026, 12, 21))
            _gh.upsert(_gh_path, _gh_date_old,
                       {"fixture": {"name": "fixture", "close": 1.0}}, [], "fixture")
        _gh_before = {
            _p: open(_gh.month_path(None, _p, _gh_dt.date(2026, 12, 21)), "rb").read()
            for _p in ("us", "global")
        }

        def _gh_none_fetch(symbols, _date):
            return {symbol: None for symbol in symbols}
        _gh_total_failed = False
        try:
            _gh.run(_gh_dt.date(2026, 12, 21), fetch=_gh_none_fetch)
        except RuntimeError:
            _gh_total_failed = True
        _gh_after = {
            _p: open(_gh.month_path(None, _p, _gh_dt.date(2026, 12, 21)), "rb").read()
            for _p in ("us", "global")
        }
        check("GLOBAL_HISTORY：全數缺值時拒絕寫入並保留兩組 LKG",
              _gh_total_failed and _gh_before == _gh_after,
              f"failed={_gh_total_failed} preserved={_gh_before == _gh_after}")

        _gh_path = _gh.month_path(None, "us", _gh_dt.date(2026, 12, 21))
        _gh_bytes_before = open(_gh_path, "rb").read()
        _gh_atomic_failed = False
        with _gh_mock.patch.object(_gh, "atomic_write_json",
                                   side_effect=OSError("simulated atomic write failure")):
            try:
                _gh.upsert(_gh_path, _gh_date_new,
                           {"fixture": {"name": "fixture", "close": 2.0}}, [], "fixture")
            except OSError:
                _gh_atomic_failed = True
        _gh_bytes_after = open(_gh_path, "rb").read()
        check("GLOBAL_HISTORY：Shared Writer 原子寫入失敗時保留原檔",
              _gh_atomic_failed and _gh_bytes_before == _gh_bytes_after,
              f"failed={_gh_atomic_failed} preserved={_gh_bytes_before == _gh_bytes_after}")

        def _gh_partial_fetch(symbols, _date):
            return {symbol: (100.0 if index == 0 else None)
                    for index, symbol in enumerate(symbols)}
        _gh.run(_gh_dt.date(2026, 12, 21), fetch=_gh_partial_fetch)
        _gh_doc = json.load(open(_gh_path, encoding="utf-8"))
        _gh_row = next(row for row in _gh_doc["rows"] if row["date"] == _gh_date_new)
        check("GLOBAL_HISTORY：部分有效資料寫入並明確列出 missing",
              _gh_row["close"][next(iter(_gh.US))]["close"] == 100.0
              and len(_gh_row["missing"]) == len(_gh.US) - 1,
              f"missing={len(_gh_row['missing'])}")

        def _gh_retry_fetch(symbols, _date):
            return {symbol: 200.0 for symbol in symbols}
        _gh.run(_gh_dt.date(2026, 12, 21), fetch=_gh_retry_fetch)
        _gh_retry_doc = json.load(open(_gh_path, encoding="utf-8"))
        _gh_retry_rows = [row for row in _gh_retry_doc["rows"] if row["date"] == _gh_date_new]
        check("GLOBAL_HISTORY：重試以同日 Upsert 修復 missing 且不重複日期",
              len(_gh_retry_rows) == 1 and not _gh_retry_rows[0]["missing"]
              and any(row["date"] == _gh_date_old for row in _gh_retry_doc["rows"]),
              f"same_day_rows={len(_gh_retry_rows)} missing={_gh_retry_rows[0]['missing'] if _gh_retry_rows else 'N/A'}")

    with tempfile.TemporaryDirectory() as _gh_tmp:
        _gh.ROOT = _gh_tmp
        _gh_d = _gh_dt.date
        _gh_us_path = _gh.month_path(None, "us", _gh_d(2026, 12, 1))
        _gh_empty = {s: {"name": n, "close": None} for s, n in _gh.US.items()}
        _gh_kept = {s: {"name": n, "close": 1.0} for s, n in _gh.US.items()}
        for _gh_day, _gh_close in (("2026-12-03", _gh_empty), ("2026-12-04", _gh_kept), ("2026-12-05", _gh_empty)):
            _gh.upsert(_gh_us_path, _gh_day, _gh_close, [], "fixture")

        def _gh_range(symbols, _start, _end):
            return {s: {_gh_d(2026, 12, 2): 7.0, _gh_d(2026, 12, 3): 8.0, _gh_d(2026, 12, 4): 9.0} for s in symbols}
        _gh_report = _gh.backfill(_gh_d(2026, 12, 1), _gh_d(2026, 12, 5), fetch=_gh_range,
                                  last_session=_gh_d(2026, 12, 4))
        _gh.backfill(_gh_d(2026, 12, 5), _gh_d(2026, 12, 5), fetch=lambda s, *_a: {
            x: {_gh_d(2026, 12, 5): None} for x in s}, last_session=_gh_d(2026, 12, 5))
        _gh_rows = {r["date"]: r["close"]["^GSPC"]["close"]
                    for r in json.load(open(_gh_us_path, encoding="utf-8"))["rows"]}
        check("GLOBAL_HISTORY：回補補齊缺日與空列、保留既有值、移除非交易日空列",
              _gh_rows == {"2026-12-02": 7.0, "2026-12-03": 8.0, "2026-12-04": 1.0}
              and _gh_report["us"]["filled"] == ["2026-12-02", "2026-12-03"], str(_gh_rows))

    _gh_wf = _rtext(".github/workflows/daily-update.yml")
    _gh_crons = set(re.findall(r'^\s+- cron:\s*"([^"]+)"', _gh_wf, re.M))
    _gh_p3 = _gh_wf.split("  p3-untreaded-audit:", 1)[1]
    check("P3 AUDIT：每月 cron 已註冊且排程觸發限定為每月 1 日",
          "0 1 1 * *" in _gh_crons
          and "github.event.schedule == '0 1 1 * *'" in _gh_p3
          and "github.event.inputs.mode != 'dry-run'" in _gh_p3
          and "github.event.inputs.group == 'all'" in _gh_p3
          and "github.event.inputs.source != 'watchdog'" in _gh_p3
          and "github.event.inputs.retry == '0'" in _gh_p3
          and "now.day in {1, 2}" in _gh_wf,
          f"registered={'0 1 1 * *' in _gh_crons} scoped={'0 1 1 * *' in _gh_p3}")

except Exception as _gh_exc:
    check("P1 Global History／P3 monthly audit 回歸測試可執行", False,
          f"{type(_gh_exc).__name__}: {_gh_exc}")


sys.exit(H.report())

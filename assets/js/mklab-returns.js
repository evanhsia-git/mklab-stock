/*
 * mklab-returns.js — 多股區間報酬率比較（共用：compare / research 兩頁）
 * 資料來源：data/{領域}/history/{代號}.json，由 skills/data/price_history.py 建置網站時從行情月份檔產生。
 *   四類格式相同：rows = [日期, 開, 高, 低, 收, 成交量]（當天實際價格，缺值為 null），actions = 還原所需的事件
 * 計算方式：基準 = 區間起算日「前一個」交易日收盤（基準 = 0%），之後每日顯示相對基準的累積漲跌%。
 *   5日   ：以最近 5 個交易日為區間（基準為第 6 日前的收盤）
 *   1個月 / 3個月 / 6個月 / 1年：基準 = 目標日期（回推月數或年數）當日或之前最後一個交易日
 *   YTD   ：基準 = 上一年度 12/31 當日或之前最後一個交易日
 * 還原：報酬率一律以「還原價」計算（分割／反分割／減資，列在個股檔的 actions），
 *   還原公式與 skills/data/corporate_actions.py 的 adjust_rows() 同一口徑；不含現金股利。
 * 若個股歷史不足以涵蓋基準日，該檔標示「資料不足」，不畫線、不估算。
 * 用法：
 *   const st = MKLAB.returns.mount({ controls: el, chart: el2, summary: el3, getItems: () => [{sym, name}] });
 *   st.refresh();   // 清單變動後呼叫
 */
(function (global) {
  'use strict';
  const MK = global.MKLAB = global.MKLAB || {};

  const PERIODS = [
    { key: '5d',  label: '5日' },
    { key: '1m',  label: '1個月' },
    { key: '3m',  label: '3個月' },
    { key: '6m',  label: '6個月' },
    { key: 'ytd', label: 'YTD' },
    { key: '1y',  label: '1年' },
  ];
  const PERIOD_KEY = 'mklab-returns-period';
  const SINCE_LISTING_KEY = 'mklab-returns-since-listing';
  const COLORS = ['#3b82f6', '#f59e0b', '#10b981', '#ef4444', '#a855f7', '#14b8a6'];
  const _klCache = {};

  // 2026-11-17：「以各股上市日期為基準」開關（預設開）。
  //   開啓時每檔一律以自身首個交易日為基準（上市至今表現），忽略 period 設定；
  //   關閉時回歸 period 模式（5日/1個月/…/1年，以同一基準日比較）。
  function getSinceListing() {
    try { const v = localStorage.getItem(SINCE_LISTING_KEY); return v === null ? true : v === '1'; } catch (e) { return true; }
  }
  function setSinceListing(on) { try { localStorage.setItem(SINCE_LISTING_KEY, on ? '1' : '0'); } catch (e) {} }

  // ── 公司行為還原 ─────────────────────────────────────────────
  // 登記表的 ratio 語意＝新股／舊股；cash_refund＝每舊股退還股款。
  // 事件前價（還原）=（原始價 − cash_refund）÷ ratio。
  function eventDate(a) { return a.resume_date || a.halt_from || ''; }

  /** 取出可套用的事件（有來源、有倍數、有日期、狀態為 done／pending），依日期由舊到新 */
  function actionsFor(actions) {
    return actions.filter(function (a) {
      return (a.status === 'done' || a.status === 'pending') &&
        String(a.source || '').trim() && Number(a.ratio) > 0 && eventDate(a);
    }).sort(function (a, b) { return eventDate(a) < eventDate(b) ? -1 : 1; });
  }

  /** 回補來源的歷史可能已經還原過，不可再除一次。prev／next＝事件前最後一根、事件後第一根收盤 */
  function alreadyAdjusted(prev, next, a, ratio, refund) {
    const pre = Number(a.pre_close);
    // 有官方事件前收盤：直接比對（小幅配股的跳空小於日常波動，無法從跳空判斷）
    if (pre > 0) return Math.abs(prev - (pre - refund) / ratio) < Math.abs(prev - pre);
    // 沒有時：實際跳空比「理論跳空」更接近「無跳空」即視為已還原
    const expected = Math.log(prev * ratio / (prev - refund));
    const observed = Math.log(prev / next);
    return !(Math.abs(observed - expected) < Math.abs(observed));
  }

  /**
   * 把事件日之前的價格還原到事件後的基準。rows = [{d, c, o?, h?, l?, v?}]（由舊到新）。
   * 回傳 { rows: [{d, c／o／h／l: 還原價, raw: 原始收盤}], applied: [實際套用的事件] }，不改動輸入。
   */
  function adjustRows(rows, actions) {
    const out = rows.map(function (r) { return Object.assign({}, r, { raw: r.c }); });
    const applied = [];
    actions.forEach(function (a) {
      const cut = eventDate(a);
      const ratio = Number(a.ratio);
      const refund = Number(a.cash_refund) || 0;
      const first = out.findIndex(function (r) { return r.d >= cut; });
      if (first <= 0) return;  // 事件前或事件後沒有資料（例如尚未復牌）→ 沒有兩段要接
      // 成交量一律為官方當時的股數，換算成事件後的股數才能前後比較
      for (let i = 0; i < first; i++) if (out[i].v) out[i].v *= ratio;
      if (alreadyAdjusted(out[first - 1].c, out[first].c, a, ratio, refund)) return;
      for (let i = 0; i < first; i++) {
        ['o', 'h', 'l', 'c'].forEach(function (f) { if (f in out[i]) out[i][f] = (out[i][f] - refund) / ratio; });
      }
      applied.push(a);
    });
    return { rows: out, applied: applied };
  }

  /** 台股代號以數字開頭，美股以英文字母開頭 */
  function isUs(sym) { return /^[A-Z]/i.test(sym); }

  /** 個股檔的網址。台股 ETF 為 00 開頭；美股 ETF 依基本資料判斷，其餘為個股 */
  function historyUrl(sym) {
    const at = function (domain) { return 'data/' + domain + '/history/' + encodeURIComponent(sym) + '.json'; };
    if (!isUs(sym)) return Promise.resolve(at(/^00/.test(sym) ? 'tw-etf' : 'tw-stock-twse'));
    return MK.data.json('us-etf/us-etf-info').then(function (info) {
      return at(info.items.some(function (x) { return x.sym === sym; }) ? 'us-etf' : 'us-stock');
    });
  }

  /** 個股檔 → { rows: 還原後的日線, applied, actions, asof }；網頁與建置時的策略掃描共用 */
  function parseHistory(doc) {
    const rows = (doc.rows || [])
      .filter(function (x) { return x && x[0] && x[4] != null && isFinite(Number(x[4])); })
      .map(function (x) {
        const c = Number(x[4]), or = function (v) { return Number(v) > 0 ? Number(v) : c; };  // 開高低缺值時以收盤代替
        return { d: String(x[0]), o: or(x[1]), h: or(x[2]), l: or(x[3]), c: c, v: x[5] == null ? null : Number(x[5]) };
      });
    const actions = actionsFor(doc.actions);
    const adj = adjustRows(rows, actions);
    return { rows: adj.rows, applied: adj.applied, actions: actions, dividends: doc.dividends || [], asof: doc.asof || '' };
  }

  /**
   * 含息版本：除息日前的價格 × (1 − 配息／除息前一日實際收盤)，等於配息在除息日再投入。
   * 與 skills/data/compute_etf_score.py 的 dividend_adjust 同一口徑；不改動輸入。
   * 還沒除息（之後沒有價格）或配息不小於股價的紀錄不套用。
   */
  function withDividends(k) {
    const rows = k.rows.map(function (r) { return Object.assign({}, r); });
    (k.dividends || []).forEach(function (d) {
      const cut = d[0], cash = Number(d[1]);
      const first = rows.findIndex(function (r) { return r.d >= cut; });
      if (first <= 0) return;
      const prev = rows[first - 1].raw;
      if (!(cash > 0 && cash < prev)) return;
      for (let i = 0; i < first; i++) ['o', 'h', 'l', 'c'].forEach(function (f) { if (f in rows[i]) rows[i][f] *= 1 - cash / prev; });
    });
    return Object.assign({}, k, { rows: rows });
  }

  function loadKline(sym) {
    if (sym in _klCache) return Promise.resolve(_klCache[sym]);
    // 兩個效率要點（與 assets/js/data-client.js 同一個坑）：
    //   ① 進行中的請求要立刻放進 _klCache，否則「下載完成前」對同一代號的第二次呼叫
    //      會再抓一次（原本 _klCache 只在 .then 內才寫）。
    //   ② cache 用 'no-cache'：每次跟伺服器驗證、沒變就回 304 少傳。
    //      不可用 'no-store'（等於關掉瀏覽器快取，每次換頁都重下）。
    // 檔案沒有 actions 時整檔視為載入失敗：寧可不顯示，也不可拿未還原的價格算報酬。
    const p = historyUrl(sym).then(function (url) { return fetch(url, { cache: 'no-cache' }); })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (doc) {
        _klCache[sym] = parseHistory(doc);
        return _klCache[sym];
      })
      .catch(function () { delete _klCache[sym]; return null; });  // 不快取失敗，下次可重試
    if (!(sym in _klCache)) _klCache[sym] = p;  // 進行中先佔位（解析後會被上面的結果覆蓋）
    return p;
  }

  /** 大盤指數日線（建置網站時產生）：{ name, rows: [{ d, o, c }], tr: 含息版或 null }；讀取失敗回傳 null */
  let _benchCache = null;
  function loadBenchmark(us) {
    if (!_benchCache) {
      _benchCache = fetch('data/benchmark.json', { cache: 'no-cache' })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .catch(function () { _benchCache = null; return null; });
    }
    return _benchCache.then(function (doc) {
      const m = doc && doc[us ? 'us' : 'tw'];
      const series = function (s) {
        return s && s.rows && s.rows.length ? { name: s.name, rows: s.rows.map(function (x) { return { d: x[0], o: x[1], c: x[2] }; }) } : null;
      };
      const price = series(m);
      return price && Object.assign(price, { tr: series(m.tr) });
    });
  }

  /** 全市場收盤價（建置網站時產生），還原口徑與 loadKline 相同；讀取失敗回傳 null */
  const _marketCache = {};
  function loadMarket(market) {
    if (!_marketCache[market]) {
      _marketCache[market] = fetch('data/market-closes/' + market + '.json', { cache: 'no-cache' })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function (doc) {
          const etf = new Set(doc.etf);
          const stocks = Object.keys(doc.stocks).map(function (sym) {
            const closes = doc.stocks[sym];
            if (doc.actions[sym]) {
              const at = [], rows = [];
              closes.forEach(function (c, i) { if (c != null) { at.push(i); rows.push({ d: doc.dates[i], c: c }); } });
              adjustRows(rows, actionsFor(doc.actions[sym])).rows.forEach(function (r, j) { closes[at[j]] = r.c; });
            }
            return { sym: sym, name: doc.names[sym] || '', etf: etf.has(sym), closes: closes };
          });
          return { dates: doc.dates, stocks: stocks };
        })
        .catch(function () { delete _marketCache[market]; return null; });
    }
    return _marketCache[market];
  }

  // 日期字串 YYYY-MM-DD 往前推 months 個月 / years 年（UTC 計算，避免時區飄移）
  function shiftDate(s, months, years) {
    const p = s.split('-').map(Number);
    const dt = new Date(Date.UTC(p[0], p[1] - 1, p[2]));
    dt.setUTCMonth(dt.getUTCMonth() - months - years * 12);
    return dt.toISOString().slice(0, 10);
  }

  // 回傳基準交易日的索引；-1 表示資料不足（沒有任何交易日早於或等於目標日）
  function baseIndex(rows, period) {
    const n = rows.length;
    if (period === '5d') return n >= 6 ? n - 6 : -1;
    const last = rows[n - 1].d;
    let target;
    if (period === 'ytd') target = (Number(last.slice(0, 4)) - 1) + '-12-31';
    else if (period === '1m') target = shiftDate(last, 1, 0);
    else if (period === '3m') target = shiftDate(last, 3, 0);
    else if (period === '6m') target = shiftDate(last, 6, 0);
    else target = shiftDate(last, 0, 1);
    let idx = -1;
    for (let i = 0; i < n; i++) { if (rows[i].d <= target) idx = i; else break; }
    return idx;
  }

  function computeSeries(rows, period, commonStart) {
    const n = rows.length;
    if (n < 2) return null;
    let bi;
    let listedBase = false;
    if (commonStart) {
      // 「相同上市日期」模式：以所有選取標的共同可比較的起始日為基準
      bi = -1;
      for (let i = 0; i < n; i++) { if (rows[i].d >= commonStart) { bi = i; break; } }
      if (bi < 0) return null;
    } else {
      bi = baseIndex(rows, period);
      // 該標的在區間基準日之前尚無資料（例如新掛牌）→ 用首個真實交易日當基準並標記
      if (bi < 0) { bi = 0; listedBase = true; }
    }
    if (bi >= n - 1) return null;
    const base = rows[bi].c;
    if (!base) return null;
    const pts = [];
    for (let i = bi; i < n; i++) pts.push([rows[i].d, +((rows[i].c / base - 1) * 100).toFixed(2)]);
    return {
      baseDate: rows[bi].d,
      listedBase: listedBase,
      endDate: rows[n - 1].d,
      baseClose: base,
      endClose: rows[n - 1].c,
      baseRaw: rows[bi].raw,
      pts: pts,
      final: pts[pts.length - 1][1],
    };
  }

  /** 大盤的區間走勢；指數資料起點晚於比較基準日時回傳 null，避免用不同起點比較 */
  function benchmarkSeries(rows, period, commonStart) {
    if (commonStart && rows.length && rows[0].d > commonStart) return null;
    const s = computeSeries(rows, period, commonStart);
    return s && !s.listedBase ? s : null;
  }

  /** 標的相對同市場大盤的百分點；基準日不同時無法比較，回傳 null */
  function excessOf(row, results) {
    const b = results.find(function (x) { return x.bench && x.us === isUs(row.sym); });
    return row.s && b && b.s && b.s.baseDate === row.s.baseDate ? +(row.s.final - b.s.final).toFixed(2) : null;
  }

  function getPeriod() {
    try { const p = localStorage.getItem(PERIOD_KEY); if (PERIODS.some(x => x.key === p)) return p; } catch (e) {}
    return '3m';
  }
  function setPeriod(p) { try { localStorage.setItem(PERIOD_KEY, p); } catch (e) {} }

  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function pctText(v) { return (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%'; }

  function mount(opts) {
    const st = { opts: opts, period: getPeriod(), inst: null, token: 0 };
    opts.controls.innerHTML = PERIODS.map(function (p) {
      return '<button type="button" class="btn btn-secondary btn-sm" data-rp="' + p.key + '">' + p.label + '</button>';
    }).join('');
    // 2026-11-17：「相同上市日期」開關（預設開）
    //   開 → 以所有選取標的共同起始日（最晚上市日）為基準，公平比較
    //   關 → 回到 period 設定（例如選 1 年就強制 1 年）
    const sinceDiv = document.createElement('span');
    sinceDiv.style.marginLeft = '10px';
    sinceDiv.innerHTML = '<label style="cursor:pointer;user-select:none;">' +
      '<input type="checkbox" id="cbSinceListing" style="vertical-align:-2px;margin-right:4px;"' +
      (getSinceListing() ? ' checked' : '') + '> 相同上市日期</label>';
    opts.controls.appendChild(sinceDiv);
    const cb = document.getElementById('cbSinceListing');
    if (cb) cb.addEventListener('change', function () { setSinceListing(cb.checked); refresh(st); });
    opts.controls.addEventListener('click', function (e) {
      const b = e.target.closest && e.target.closest('[data-rp]');
      if (!b) return;
      st.period = b.dataset.rp;
      setPeriod(st.period);
      refresh(st);
    });
    global.addEventListener('resize', function () { if (st.inst) st.inst.resize(); });
    st.refresh = function () { return refresh(st); };
    return st;
  }

  async function refresh(st) {
    const o = st.opts;
    const token = ++st.token;
    o.controls.querySelectorAll('[data-rp]').forEach(function (b) {
      const on = b.dataset.rp === st.period;
      b.classList.toggle('btn-secondary', !on);
      b.classList.toggle('btn-primary', on);
    });
    const items = (o.getItems() || []).slice(0, 6);
    if (st.inst) { st.inst.dispose(); st.inst = null; }
    o.chart.innerHTML = '';
    if (!items.length) {
      o.chart.innerHTML = '<p class="text-muted text-center" style="padding-top:40px;">請先加入股票（最多 6 檔）</p>';
      o.summary.innerHTML = '';
      return;
    }
    o.summary.innerHTML = '<p class="muted-small-top">計算中…</p>';
    const loaded = await Promise.all(items.map(function (it) {
      return loadKline(it.sym).then(function (k) { return { it: it, k: k }; });
    }));
    if (token !== st.token) return; // 有較新的請求，丟棄這次結果

    // 2026-11-17：「相同上市日期」模式 → 以所有標的共同起始日（最晚上市日）為基準
    let commonStart = null;
    if (getSinceListing()) {
      const firstDates = loaded
        .filter(function (x) { return x.k && x.k.rows && x.k.rows.length; })
        .map(function (x) { return x.k.rows[0].d; });
      if (firstDates.length) commonStart = firstDates.reduce(function (a, b) { return a > b ? a : b; });
    }

    const results = loaded.map(function (x, idx) {
      const s = x.k ? computeSeries(x.k.rows, st.period, commonStart) : null;
      return { sym: x.it.sym, name: x.it.name || '', color: COLORS[idx % COLORS.length], s: s, failed: !x.k };
    });
    // 大盤基準：清單裡有台股就畫加權指數，有美股就畫 S&P 500
    const markets = Array.from(new Set(items.map(function (it) { return isUs(it.sym); }))).sort();
    const indexes = await Promise.all(markets.map(loadBenchmark));
    if (token !== st.token) return;
    markets.forEach(function (us, i) {
      const index = indexes[i];
      const s = index ? benchmarkSeries(index.rows, st.period, commonStart) : null;
      results.push({ sym: '大盤', name: index ? index.name : (us ? 'S&P 500' : '加權指數'), color: us ? '#a1887f' : '#9aa0a6', s: s, failed: !index, bench: true, us: us });
    });
    drawChart(st, results);
    drawSummary(st, results);
  }

  function drawChart(st, results) {
    const el = st.opts.chart;
    const ok = results.filter(function (r) { return r.s; });
    if (!ok.length || typeof global.echarts === 'undefined') {
      el.innerHTML = '<p class="text-muted text-center" style="padding-top:40px;">' +
        (typeof global.echarts === 'undefined' ? '圖表元件未載入（vendor/echarts.min.js）' : '所選股票在此區間的資料不足，無法繪製') + '</p>';
      return;
    }
    const ink = cssVar('--ink', '#e8eaed');
    const grid = cssVar('--border', '#2a2f3a');
    const series = ok.map(function (r, i) {
      const last = r.s.pts[r.s.pts.length - 1];
      return {
        name: r.sym + (r.name ? ' ' + r.name : ''),
        type: 'line', showSymbol: false, smooth: false,
        lineStyle: { width: 2, color: r.color, type: r.bench ? 'dashed' : 'solid' }, itemStyle: { color: r.color },
        data: r.s.pts,
        markPoint: {
          symbol: 'circle', symbolSize: 7,
          itemStyle: { color: r.color },
          data: [{ coord: last, value: last[1] }],
          label: { color: r.color, fontWeight: 700, position: 'right', formatter: function (p) { return pctText(p.value); } },
        },
      };
    });
    if (series.length) {
      series[0].markLine = { symbol: 'none', silent: true, lineStyle: { color: ink, opacity: 0.4 }, label: { show: false }, data: [{ yAxis: 0 }] };
    }
    el.innerHTML = '';
    const inst = global.echarts.init(el);
    inst.setOption({
      color: COLORS, animation: false,
      tooltip: { trigger: 'axis', valueFormatter: function (v) { return v == null ? '-' : pctText(v); } },
      legend: { top: 0, textStyle: { color: ink } },
      grid: { left: 58, right: 96, top: 44, bottom: 30 },
      xAxis: { type: 'time', axisLabel: { color: ink }, axisLine: { lineStyle: { color: grid } } },
      yAxis: { type: 'value', scale: true, axisLabel: { color: ink, formatter: '{value}%' }, splitLine: { lineStyle: { color: grid, type: 'dashed' } } },
      series: series,
    });
    st.inst = inst;
  }

  function drawSummary(st, results) {
    const rows = results.map(function (r) {
      if (!r.s) {
        return '<tr><td>' + r.sym + '</td><td>' + r.name + '</td><td colspan="4" class="text-muted">' +
          (r.failed ? '資料載入失敗，請稍後再試' : r.bench ? '指數資料不足，這個區間不比較大盤' : '資料不足（此區間無法取得基準日收盤）') + '</td></tr>';
      }
      const cls = global.MKLAB.chgClass(r.s.final);
      // 基準日早於該標的資料起點時，改用首個交易日並標註，避免被誤讀成當天就有價格
      const baseCell = r.s.baseDate + (r.s.listedBase ? ' <span class="text-muted">（上市首日）</span>' : '');
      // 基準日之後有分割／減資：主要顯示還原價，並附上當時的實際收盤
      const adjusted = r.s.baseRaw != null && r.s.baseRaw !== r.s.baseClose;
      const baseClose = adjusted
        ? +r.s.baseClose.toFixed(2) + ' <span class="text-muted">（還原價，原始 ' + r.s.baseRaw + '）</span>'
        : r.s.baseClose;
      const diff = r.bench ? null : excessOf(r, results);
      const diffCell = r.bench ? '基準' : diff === null ? '-' : '<b class="' + global.MKLAB.chgClass(diff) + '">' + (diff > 0 ? '+' : '') + diff.toFixed(2) + '</b>';
      return '<tr><td>' + r.sym + '</td><td>' + r.name + '</td><td>' + baseCell + '</td>' +
        '<td class="' + cls + '"><b>' + pctText(r.s.final) + '</b></td><td>' + diffCell + '</td>' +
        '<td>' + baseClose + ' → ' + r.s.endClose + '（' + r.s.endDate + '）</td></tr>';
    }).join('');
    st.opts.summary.innerHTML =
      '<div class="table-wrap"><table><thead><tr><th>代號</th><th>名稱</th><th>基準日</th><th>區間漲跌</th><th>比大盤（百分點）</th><th>收盤（基準 → 期末）</th></tr></thead><tbody>' +
      rows + '</tbody></table></div>' +
      '<p class="muted-small-top">區間漲跌以基準日收盤為 0% 計算，僅代表歷史表現，不代表未來報酬。收盤價來自 data/kline，資料為收盤後更新；已還原分割、反分割、減資與已登記的配股，未計入現金股利。大盤為價格指數（台股：加權指數；美股：S&P 500），同樣不含股息。標註「上市首日」者表示該標的在該區間基準日之前尚無資料，改以其首個交易日為基準。' +
      (getSinceListing() ? ' 目前以「相同上市日期」模式：所有標的共用同一基準日（最晚上市的首個交易日）。' : '') + '</p>';
  }

  MK.returns = { PERIODS: PERIODS, historyUrl: historyUrl, parseHistory: parseHistory, withDividends: withDividends, loadKline: loadKline, loadMarket: loadMarket, loadBenchmark: loadBenchmark, isUs: isUs, actionsFor: actionsFor, adjustRows: adjustRows, computeSeries: computeSeries, benchmarkSeries: benchmarkSeries, baseIndex: baseIndex, mount: mount };
  if (typeof module !== 'undefined' && module.exports) module.exports = MK.returns;
})(window);

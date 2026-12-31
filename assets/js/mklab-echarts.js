/*
 * mklab-echarts.js — 回測資產曲線與產業市值熱力圖（Apache ECharts）
 * 依賴：vendor/echarts.min.js。顏色讀 design token，切換深／淺色時重畫。
 * 熱力圖「方塊大小＝市值或成交值、顏色＝當日漲跌」的呈現方式參考 OpenBar（MIT）的 market map，程式為本站自行撰寫。
 */
(function (global) {
  'use strict';

  const token = (name, fallback) => (getComputedStyle(document.documentElement).getPropertyValue(name) || '').trim() || fallback;
  const narrow = el => el.clientWidth && el.clientWidth < 520;
  const escText = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const signedPct = v => (v > 0 ? '+' : '') + v.toFixed(2) + '%';

  // 同一個容器只建一個圖表實例；視窗縮放與主題切換時沿用最後一次的內容重畫
  const mounted = new Map();
  function mount(el, build) {
    if (typeof global.echarts === 'undefined') { el.textContent = '圖表元件未載入（vendor/echarts.min.js）'; return null; }
    let m = mounted.get(el);
    if (!m) { m = { chart: global.echarts.init(el) }; mounted.set(el, m); }
    m.build = build;
    m.chart.setOption(build(), true);
    m.chart.resize();
    return m.chart;
  }
  if (global.addEventListener) global.addEventListener('resize', () => mounted.forEach(m => m.chart.resize()));
  if (global.MutationObserver && global.document) {
    new MutationObserver(() => mounted.forEach(m => m.chart.setOption(m.build(), true)))
      .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  }

  /** 回測結果 → 上半資產曲線、下半回撤曲線。r = runStrategy／rebalance／rotate 的回傳值 */
  function equityCurve(el, r, holdName, benchName) {
    const names = ['此策略', holdName].concat(r.bench ? [benchName] : []), runs = [r.strategy, r.hold].concat(r.bench ? [r.bench] : []);
    const values = runs.map(x => x.equity.slice(1).map(v => Math.round(v)));
    const drops = runs.map(x => global.MKLAB.backtest.drawdownSeries(x.equity).slice(1).map(v => +v.toFixed(2)));
    mount(el, () => {
      const colors = [token('--accent', '#3b82f6'), token('--muted', '#9aa0a6'), '#f59e0b'];
      const text = token('--muted', '#9aa0a6'), line = token('--border', '#333');
      const left = narrow(el) ? 56 : 72;
      const series = [];
      [values, drops].forEach((set, grid) => set.forEach((data, i) => series.push({
        name: names[i], type: 'line', data: data, xAxisIndex: grid, yAxisIndex: grid,
        showSymbol: false, lineStyle: { width: i ? 1.2 : 1.8 }, color: colors[i],
        tooltip: { valueFormatter: v => grid ? v.toFixed(2) + '%' : v.toLocaleString() },
      })));
      return {
        animation: false,
        tooltip: { trigger: 'axis', confine: true },
        axisPointer: { link: [{ xAxisIndex: 'all' }] },
        legend: { top: 0, data: names, textStyle: { color: text } },
        title: [{ text: '回撤（%）', left: 0, top: '66%', textStyle: { color: text, fontSize: 12, fontWeight: 'normal' } }],
        grid: [{ left: left, right: 12, top: 28, height: '54%' }, { left: left, right: 12, top: '74%', bottom: 24 }],
        xAxis: [0, 1].map(i => ({ type: 'category', gridIndex: i, data: r.dates, boundaryGap: false, axisLine: { lineStyle: { color: line } }, axisLabel: { show: i === 1, color: text } })),
        yAxis: [0, 1].map(i => ({ type: 'value', gridIndex: i, scale: i === 0, max: i ? 0 : null, splitNumber: i ? 2 : 4, splitLine: { lineStyle: { color: line, opacity: 0.4 } }, axisLabel: { color: text } })),
        series: series,
      };
    });
  }

  // ── 產業市值熱力圖 ──
  const GREY = [107, 114, 128], RED = [220, 38, 38], GREEN = [22, 163, 74];  // 紅漲綠跌，與產業頁熱力表同色
  /** 漲跌幅（%）→ 色塊顏色；±5% 以上為最深，缺值為灰 */
  function moveColor(chg) {
    if (chg == null || isNaN(chg)) return 'rgb(' + GREY + ')';
    const to = chg >= 0 ? RED : GREEN, t = Math.min(1, Math.abs(chg) / 5);
    return 'rgb(' + GREY.map((c, i) => Math.round(c + (to[i] - c) * t)) + ')';
  }

  /**
   * 個股清單 → 依產業分組的樹狀資料。by = 'cap'（市值）或 'value'（收盤價 × 成交股數）。
   * 只收一般股票（排除 ETF）；沒有產業或大小為 0 的略過。產業的漲跌幅為依方塊大小加權的平均。
   */
  function industryTree(stocks, by) {
    const groups = new Map();
    stocks.forEach(s => {
      if ((s.security_type || 'stock') !== 'stock' || !s.ind) return;
      const size = by === 'value' ? (s.price || 0) * (s.volume || 0) : (s.market_cap || 0);
      if (!(size > 0)) return;
      if (!groups.has(s.ind)) groups.set(s.ind, []);
      groups.get(s.ind).push({ name: s.sym + ' ' + s.name, sym: s.sym, value: size, chg: s.chg == null ? null : s.chg });
    });
    return Array.from(groups, ([ind, list]) => {
      const known = list.filter(x => x.chg != null), weight = known.reduce((a, x) => a + x.value, 0);
      return {
        name: ind, ind: ind,
        value: list.reduce((a, x) => a + x.value, 0),
        chg: weight ? known.reduce((a, x) => a + x.chg * x.value, 0) / weight : null,
        children: list.sort((a, b) => b.value - a.value),
      };
    }).sort((a, b) => b.value - a.value);
  }

  /** o = { by, sector: 只看此產業或 '', onSector(name), onStock(sym) } */
  function industryMap(el, stocks, o) {
    let tree = industryTree(stocks, o.by);
    if (o.sector) tree = tree.filter(g => g.ind === o.sector);
    const sizeName = o.by === 'value' ? '成交值' : '市值';
    const label = n => n.name + (n.chg == null ? '' : ' ' + signedPct(n.chg));
    const paint = n => Object.assign({}, n, { itemStyle: { color: moveColor(n.chg) } });
    const data = tree.map(g => Object.assign(paint(g), { children: g.children.map(paint) }));
    const chart = mount(el, () => ({
      tooltip: {
        confine: true,
        formatter: p => p.data && p.data.value
          ? escText(p.data.name) + '<br>' + (p.data.chg == null ? '漲跌 -' : '漲跌 ' + signedPct(p.data.chg)) + '<br>' + sizeName + ' ' + Math.round(p.data.value / 1e8).toLocaleString() + ' 億'
          : '',
      },
      series: [{
        type: 'treemap', data: data, roam: false, nodeClick: false, breadcrumb: { show: false },
        left: 0, right: 0, top: 0, bottom: 0, visibleMin: 40,
        label: { show: true, color: '#fff', fontSize: 11, overflow: 'truncate', formatter: p => p.data.sym ? p.data.name + '\n' + (p.data.chg == null ? '-' : signedPct(p.data.chg)) : p.data.name },
        upperLabel: { show: true, height: 20, color: '#fff', fontSize: 11, formatter: p => p.data && p.data.ind ? label(p.data) : '' },
        itemStyle: { borderColor: token('--surface', '#111827'), borderWidth: 1, gapWidth: 1 },
        levels: [{ itemStyle: { gapWidth: 2 }, upperLabel: { show: false } }, { itemStyle: { borderWidth: 2, gapWidth: 1, borderColor: '#4b5563' } }],
      }],
    }));
    if (!chart) return;
    chart.off('click');
    chart.on('click', p => {
      if (!p.data) return;
      if (p.data.sym) o.onStock(p.data.sym); else if (p.data.ind) o.onSector(p.data.ind);
    });
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.backtestCurve = { draw: equityCurve };
  global.MKLAB.industryMap = { draw: industryMap, tree: industryTree, color: moveColor };
  if (typeof module !== 'undefined' && module.exports) module.exports = { tree: industryTree, color: moveColor };
})(typeof window !== 'undefined' ? window : globalThis);

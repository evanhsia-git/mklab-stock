/*
 * mklab-chart.js — K 線圖元件（Apache ECharts，Candlestick Brush 框選範例的做法）
 * 功能：K 線、MA5/MA20/MA60、KD(9,3,3)、MACD(12,26,9) 副圖切換、框選區間統計、縮放拖曳。
 * 依賴：vendor/echarts.min.js（ECharts 5.5.1，Apache-2.0）。
 * 資料格式：[{time:'YYYY-MM-DD', open, high, low, close}, ...]（與 twii_kdata.js 相同）。
 */
(function (global) {
  'use strict';

  function ema(values, n) {
    const k = 2 / (n + 1), out = [values[0]];
    for (let i = 1; i < values.length; i++) out.push(values[i] * k + out[i - 1] * (1 - k));
    return out;
  }
  // 以下三個為未四捨五入的指標序列，回測策略（mklab-backtest.js）與圖表共用；圖表顯示時才取兩位小數
  function smaRaw(values, n) {
    return values.map(function (_, i) {
      if (i + 1 < n) return null;
      let s = 0; for (let j = i - n + 1; j <= i; j++) s += values[j];
      return s / n;
    });
  }
  function kdRaw(d, n) {
    const K = [], D = []; let pk = 50, pd = 50;
    for (let i = 0; i < d.length; i++) {
      const win = d.slice(Math.max(0, i - n + 1), i + 1);
      const lo = Math.min(...win.map(x => x.low)), hi = Math.max(...win.map(x => x.high));
      const rsv = hi === lo ? 50 : (d[i].close - lo) / (hi - lo) * 100;
      pk = pk * 2 / 3 + rsv / 3; pd = pd * 2 / 3 + pk / 3;
      K.push(pk); D.push(pd);
    }
    return { K, D };
  }
  function macdRaw(closes, fast, slow, signal) {
    const ef = ema(closes, fast), es = ema(closes, slow);
    const dif = ef.map((v, i) => v - es[i]);
    return { DIF: dif, DEA: ema(dif, signal) };
  }
  const r2 = v => v === null ? null : +v.toFixed(2);
  function sma(values, n) { return smaRaw(values, n).map(r2); }
  function calcKD(d) {
    const kd = kdRaw(d, 9);
    return { K: kd.K.map(r2), D: kd.D.map(r2) };
  }
  function calcMACD(d) {
    const m = macdRaw(d.map(x => x.close), 12, 26, 9);
    return { DIF: m.DIF.map(r2), DEA: m.DEA.map(r2), HIST: m.DIF.map((v, i) => r2(v - m.DEA[i])) };
  }

  // 建立圖表。回傳 { setIndicator(name,on), dispose(), chart }
  function createKline(el, data, opts) {
    opts = opts || {};
    const mainName = opts.name || '大盤';
    const chart = echarts.init(el, null, { renderer: 'canvas' });
    const dates = data.map(d => d.time);
    const ohlc = data.map(d => [d.open, d.close, d.low, d.high]); // ECharts candlestick: [open, close, low, high]
    const closes = data.map(d => d.close);
    const ma = { MA5: sma(closes, 5), MA20: sma(closes, 20), MA60: sma(closes, 60) };
    const kd = calcKD(data), macd = calcMACD(data);
    const state = { KD: !!(opts.indicators && opts.indicators.KD), MACD: !!(opts.indicators && opts.indicators.MACD) };

    function build() {
      const panels = [];
      if (state.KD) panels.push('KD');
      if (state.MACD) panels.push('MACD');
      const n = 1 + panels.length;
      const narrow = el.clientWidth && el.clientWidth < 520;
      const legendTop = narrow ? 30 : 0;
      // 版面高度（百分比）：上方留給圖例與工具列，下方留給縮放滑桿與時間軸
      const topStart = narrow ? 20 : 8;
      const avail = narrow ? 70 : 80;
      const sub = panels.length;
      const priceH = sub === 0 ? avail : (sub === 1 ? avail * 0.6 : avail * 0.46);
      const gap = 4;
      const subH = sub === 0 ? 0 : (avail - priceH - gap * sub) / sub;
      const grids = [], xAxes = [], yAxes = [], series = [];
      // 圖表顏色讀 design token（assets/css/mklab-theme.css，隨深/淺色主題切換），避免硬寫 dark 值
      const cs = getComputedStyle(document.documentElement);
      const tok = (name, fallback) => (cs.getPropertyValue(name) || '').trim() || fallback;
      const txt = tok('--muted', '#9aa0a6');
      const split = tok('--border', '#2a2f3a');
      const up = tok('--up', '#f87171');      // 台股慣例：紅漲
      const down = tok('--down', '#4ade80');  // 綠跌
      let top = topStart;
      grids.push({ left: narrow ? 44 : 60, right: narrow ? 10 : 24, top: top + '%', height: priceH + '%' });
      top += priceH + gap;
      panels.forEach(() => { grids.push({ left: narrow ? 44 : 60, right: narrow ? 10 : 24, top: top + '%', height: subH + '%' }); top += subH + gap; });
      grids.forEach((g, gi) => {
        xAxes.push({ type: 'category', data: dates, gridIndex: gi, boundaryGap: true, axisLine: { lineStyle: { color: split } },
          axisLabel: { show: gi === n - 1, color: txt }, axisTick: { show: false }, splitLine: { show: false },
          axisPointer: { z: 100 }, min: 'dataMin', max: 'dataMax' });
        yAxes.push({ scale: true, gridIndex: gi, splitNumber: 3, axisLine: { show: false }, axisTick: { show: false },
          axisLabel: { color: txt }, splitLine: { lineStyle: { color: split } } });
      });
      series.push({ name: mainName, type: 'candlestick', xAxisIndex: 0, yAxisIndex: 0, data: ohlc,
        itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down } });
      [['MA5', tok('--warn', '#fbbf24')], ['MA20', tok('--series-ma20', '#60a5fa')], ['MA60', tok('--series-ma60', '#c084fc')]].forEach(([k, col]) => {
        series.push({ name: k, type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma[k], showSymbol: false, smooth: false, lineStyle: { width: 1, color: col }, itemStyle: { color: col } });
      });
      panels.forEach((p, i) => {
        const gi = i + 1;
        if (p === 'KD') {
          series.push({ name: 'K', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: kd.K, showSymbol: false, lineStyle: { width: 1, color: tok('--series-k', '#a855f7') }, itemStyle: { color: tok('--series-k', '#a855f7') } });
          series.push({ name: 'D', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: kd.D, showSymbol: false, lineStyle: { width: 1, color: tok('--series-d', '#14b8a6') }, itemStyle: { color: tok('--series-d', '#14b8a6') } });
          yAxes[gi].min = 0; yAxes[gi].max = 100;
        } else {
          series.push({ name: 'DIF', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: macd.DIF, showSymbol: false, lineStyle: { width: 1, color: tok('--accent', '#3b82f6') }, itemStyle: { color: tok('--accent', '#3b82f6') } });
          series.push({ name: 'DEA', type: 'line', xAxisIndex: gi, yAxisIndex: gi, data: macd.DEA, showSymbol: false, lineStyle: { width: 1, color: tok('--series-dea', '#f59e0b') }, itemStyle: { color: tok('--series-dea', '#f59e0b') } });
          series.push({ name: 'MACD柱', type: 'bar', xAxisIndex: gi, yAxisIndex: gi, data: macd.HIST.map(v => ({ value: v, itemStyle: { color: v >= 0 ? up : down } })) });
        }
      });
      const all = Array.from({ length: n }, (_, i) => i);
      return {
        animation: false,
        tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
        axisPointer: { link: [{ xAxisIndex: 'all' }] },
        toolbox: { right: 4, top: 0, itemSize: narrow ? 14 : 16, itemGap: narrow ? 6 : 10, feature: { brush: { type: ['lineX', 'clear'] }, restore: {} } },
        brush: { xAxisIndex: all, brushLink: 'all', outOfBrush: { colorAlpha: 0.35 } },
        legend: { top: legendTop, left: narrow ? 4 : 60, right: narrow ? 4 : undefined, itemWidth: narrow ? 14 : 25, itemHeight: narrow ? 8 : 14, itemGap: narrow ? 8 : 10, textStyle: { color: txt, fontSize: narrow ? 11 : 12 }, data: [mainName, 'MA5', 'MA20', 'MA60'].concat(panels.includes('KD') ? ['K', 'D'] : []).concat(panels.includes('MACD') ? ['DIF', 'DEA'] : []) },
        grid: grids, xAxis: xAxes, yAxis: yAxes,
        dataZoom: [
          { type: 'inside', xAxisIndex: all, start: 60, end: 100 },
          { type: 'slider', xAxisIndex: all, bottom: 4, height: 18, start: 60, end: 100, textStyle: { color: txt } },
        ],
        series: series,
      };
    }

    function render() { chart.setOption(build(), true); }

    // 框選區間統計（對應 Candlestick Brush 的 brushSelected 事件）
    chart.on('brushSelected', function (p) {
      const b = p.batch && p.batch[0];
      const idx = b && b.selected && b.selected[0] ? b.selected[0].dataIndex : [];
      if (!idx || !idx.length || !opts.onBrush) { if (opts.onBrush) opts.onBrush(null); return; }
      const rows = idx.map(i => data[i]);
      const first = rows[0].close, last = rows[rows.length - 1].close;
      opts.onBrush({
        from: rows[0].time, to: rows[rows.length - 1].time, days: rows.length,
        change: +((last / first - 1) * 100).toFixed(2),
        high: Math.max(...rows.map(r => r.high)), low: Math.min(...rows.map(r => r.low)),
      });
    });

    render();
    window.addEventListener('resize', () => chart.resize());
    return {
      chart: chart,
      setIndicator: function (name, on) { state[name] = !!on; render(); },
      clearIndicators: function () { state.KD = false; state.MACD = false; render(); },
      dispose: function () { chart.dispose(); },
    };
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.chart = { createKline: createKline, calcKD: calcKD, calcMACD: calcMACD, sma: smaRaw, kd: kdRaw, macd: macdRaw };
})(window);

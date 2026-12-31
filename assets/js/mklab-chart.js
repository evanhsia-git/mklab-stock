/*
 * mklab-chart.js — K 線圖元件（Apache ECharts，Candlestick Brush 框選範例的做法）
 * 功能：K 線、MA5/MA20/MA60、KD(9,3,3)、MACD(12,26,9) 副圖切換、框選區間統計、縮放拖曳。
 * 依賴：vendor/echarts.min.js（ECharts 5.5.1，Apache-2.0）。
 * 資料格式：[{time:'YYYY-MM-DD', open, high, low, close}, ...]（與 twii_kdata.js 相同）。
 * 卡片版面（研究頁）：createCard 畫 K 線＋5／20 日均線＋成交量，資料另需 volume（可為 null）；
 *   opts = { mini, range, ma, maLong, indicators, volumeText, onBrush, onHover, onReset }；
 *   maLong 加畫 50／200 日均線；資料不足 50／200 筆的部分留空，不補值。全部沒有成交量（例如大盤指數）時不畫成交量。mini 為小卡，只供瀏覽、沒有互動。
 *   indicators = { KD, MACD, RSI, BOLL }：前三個是副圖，BOLL（布林通道 20 日 ± 2 個母體標準差）疊在 K 線上。
 */
(function (global) {
  'use strict';

  function ema(values, n) {
    const k = 2 / (n + 1), out = [values[0]];
    for (let i = 1; i < values.length; i++) out.push(values[i] * k + out[i - 1] * (1 - k));
    return out;
  }
  // 以下為未四捨五入的指標序列，回測策略（mklab-backtest.js）與圖表共用；圖表顯示時才取兩位小數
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
  /** RSI：近 n 日漲跌的簡單平均，與 skills/data/compute_indicators.py 的 calc_rsi 同口徑 */
  function rsiRaw(closes, n) {
    return closes.map(function (_, i) {
      if (i < n) return null;
      let gain = 0, loss = 0;
      for (let j = i - n + 1; j <= i; j++) {
        const diff = closes[j] - closes[j - 1];
        if (diff > 0) gain += diff; else loss -= diff;
      }
      return loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
    });
  }
  /** 布林通道：n 日均線 ± k 個母體標準差 */
  function bollRaw(closes, n, k) {
    const mid = smaRaw(closes, n);
    const band = sign => mid.map(function (m, i) {
      if (m === null) return null;
      let s = 0; for (let j = i - n + 1; j <= i; j++) s += (closes[j] - m) * (closes[j] - m);
      return m + sign * k * Math.sqrt(s / n);
    });
    return { UP: band(1), MID: mid, LOW: band(-1) };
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

  const token = function (name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); };

  /** 框選區間統計（對應 Candlestick Brush 的 brushSelected 事件） */
  function bindBrush(chart, data, onBrush) {
    chart.on('brushSelected', function (p) {
      const b = p.batch && p.batch[0];
      const idx = b && b.selected && b.selected[0] ? b.selected[0].dataIndex : [];
      if (!idx || !idx.length) { onBrush(null); return; }
      const rows = idx.map(i => data[i]);
      const first = rows[0].close, last = rows[rows.length - 1].close;
      onBrush({
        from: rows[0].time, to: rows[rows.length - 1].time, days: rows.length,
        change: +((last / first - 1) * 100).toFixed(2),
        high: Math.max(...rows.map(r => r.high)), low: Math.min(...rows.map(r => r.low)),
      });
    });
  }

  /** 日期刻度：1 個月內標月/日，其餘只標每月第一個交易日 */
  function dateAxis(dates, range) {
    const daily = range <= 23;
    return {
      hideOverlap: true, alignMinLabel: 'left',
      interval: daily ? 4 : function (i, v) { return i > 0 && v.slice(0, 7) !== dates[i - 1].slice(0, 7); },
      formatter: v => (daily ? v.slice(5) : v.slice(0, 7)).replace('-', '/'),
    };
  }

  /** 收盤高於開盤為漲；開盤等於收盤（例如漲跌停鎖死）時與前一日收盤比較，與 ECharts 的 K 棒同規則 */
  function isUp(data, i) {
    const d = data[i];
    return d.close === d.open ? i === 0 || d.close >= data[i - 1].close : d.close > d.open;
  }

  /** 卡片版面：K 線在上、成交量在下，價格刻度在右。回傳 { setIndicator, setMA, setLongMA, setRange, dispose, chart } */
  function createCard(el, data, opts) {
    const chart = echarts.init(el, null, { renderer: 'canvas' });
    const mini = !!opts.mini, n = data.length, dates = data.map(d => d.time), closes = data.map(d => d.close);
    const volumeText = opts.volumeText || String, hasVolume = data.some(d => d.volume != null);
    const state = Object.assign({ KD: false, MACD: false, RSI: false, BOLL: false }, opts.indicators, { ma: opts.ma !== false, maLong: !!opts.maLong, range: opts.range || 65 });
    const ma = { 5: sma(closes, 5), 20: sma(closes, 20), 50: sma(closes, 50), 200: sma(closes, 200) };
    const sub = { KD: () => calcKD(data), MACD: () => calcMACD(data), RSI: () => rsiRaw(closes, 14).map(r2) };

    function build() {
      const up = token('--up'), down = token('--down'), txt = token('--muted'), split = token('--border');
      const range = Math.min(state.range, n), panels = (hasVolume ? ['成交量'] : []).concat(['KD', 'MACD', 'RSI'].filter(k => state[k]));
      const top = mini ? 6 : 26, gap = mini ? 8 : 24, usable = el.clientHeight - top - 22 - gap * panels.length;
      const subH = usable * [0, 0.24, 0.2, 0.17, 0.14][panels.length], right = mini ? 46 : 70;
      // 每根佔 68% 的寬度，天數少時最寬約 16px；K 棒與成交量同寬
      const barWidth = Math.min(68, 1600 * range / (el.clientWidth - right)).toFixed(1) + '%';
      const heights = [usable - subH * panels.length].concat(panels.map(() => subH));
      const grids = [], series = [], titles = [];
      let y = top;
      heights.forEach(function (h, i) {
        grids.push({ left: 2, right: right, top: y, height: h });
        if (i && !mini) titles.push({ text: panels[i - 1], left: 0, top: y - 19, padding: 0, textStyle: { color: txt, fontSize: 13, fontWeight: 'normal' } });
        y += h + gap;
      });
      const line = (name, values, color, at) => ({ name: name, type: 'line', xAxisIndex: at, yAxisIndex: at, data: values, showSymbol: false, silent: true, lineStyle: { width: 1.5, color: color }, itemStyle: { color: color } });
      const bar = (name, values, at) => ({ name: name, type: 'bar', xAxisIndex: at, yAxisIndex: at, barWidth: barWidth, data: values });
      series.push({ name: '日K', type: 'candlestick', data: data.map(d => [d.open, d.close, d.low, d.high]), barWidth: barWidth,
        itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down } });
      if (state.ma) series.push(line('MA5', ma[5], token('--warn'), 0), line('MA20', ma[20], token('--series-ma20'), 0));
      if (state.maLong) series.push(line('MA50', ma[50], token('--series-d'), 0), line('MA200', ma[200], token('--chart-8'), 0));
      if (state.BOLL) {
        const band = bollRaw(closes, 20, 2), color = token('--series-ma60');
        series.push(line('布林上軌', band.UP.map(r2), color, 0), line('布林下軌', band.LOW.map(r2), color, 0));
        if (!state.ma) series.push(line('布林中軌', band.MID.map(r2), token('--series-ma20'), 0));  // 中軌即 MA20，均線開著就不重複畫
      }
      if (hasVolume) series.push(bar('成交量', data.map((d, i) => ({ value: d.volume, itemStyle: { color: isUp(data, i) ? up : down, opacity: 0.6 } })), 1));
      panels.forEach(function (p, i) {
        if (!sub[p]) return;
        const v = sub[p](), at = i + 1;
        if (p === 'KD') series.push(line('K', v.K, token('--series-k'), at), line('D', v.D, token('--series-d'), at));
        else if (p === 'RSI') series.push(line('RSI(14)', v, token('--series-k'), at));
        else series.push(bar('MACD柱', v.HIST.map(x => ({ value: x, itemStyle: { color: x >= 0 ? up : down } })), at),
          line('DIF', v.DIF, token('--accent'), at), line('DEA', v.DEA, token('--series-dea'), at));
      });
      const all = grids.map((_, i) => i), last = all.length - 1;
      return {
        animation: false, textStyle: { fontFamily: getComputedStyle(el).fontFamily }, title: titles, grid: grids, series: series,
        tooltip: mini ? undefined : { trigger: 'axis', showContent: false, axisPointer: { type: 'cross', label: { precision: 2 } } },
        axisPointer: { link: [{ xAxisIndex: 'all' }] },
        toolbox: mini ? undefined : { right: right, top: 0, itemSize: 17, itemGap: 14, feature: { brush: { type: ['lineX', 'clear'], title: { lineX: '框選區間', clear: '清除框選' } }, restore: { title: '原始顯示' } } },
        brush: mini ? undefined : { xAxisIndex: all, brushLink: 'all', outOfBrush: { colorAlpha: 0.35 } },
        xAxis: all.map(i => ({ type: 'category', data: dates, gridIndex: i, axisTick: { show: false }, axisLine: { onZero: false, lineStyle: { color: split } },
          axisLabel: Object.assign({ show: i === last, color: txt, fontSize: 13 }, dateAxis(dates, range)), axisPointer: { label: { show: false } } })),
        yAxis: all.map(i => Object.assign({ scale: true, position: 'right', min: v => v.min - (v.max - v.min) * 0.04, max: v => v.max + (v.max - v.min) * 0.04, gridIndex: i, splitNumber: i ? 2 : (mini ? 3 : 5), axisLine: { show: false }, axisTick: { show: false },
          axisLabel: { color: txt, fontSize: 13, showMinLabel: false, showMaxLabel: false }, splitLine: { show: panels[i - 1] !== '成交量', lineStyle: { color: split, opacity: 0.6 } } },
          panels[i - 1] === '成交量' ? { scale: false, min: 0, max: 'dataMax', axisLabel: { show: !mini, color: txt, fontSize: 13, showMinLabel: false, formatter: v => volumeText(v) }, interval: Infinity, axisPointer: { label: { formatter: p => volumeText(p.value) } } } : {},
          panels[i - 1] === 'KD' || panels[i - 1] === 'RSI' ? { min: 0, max: 100, axisLabel: { color: txt, fontSize: 13 } } : {})),
        // 滑鼠滾輪保留給頁面捲動；按住 Ctrl 才縮放，拖曳可左右移動
        dataZoom: [{ type: 'inside', xAxisIndex: all, startValue: n - range, endValue: n - 1, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false, disabled: mini }],
      };
    }
    const render = function () { chart.setOption(build(), true); };
    const resize = function () { chart.resize(); render(); };
    // 圖表顏色取自網站主題，切換深色／淺色時重畫
    const theme = new MutationObserver(render);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    window.addEventListener('resize', resize);
    render();
    if (opts.onBrush) bindBrush(chart, data, opts.onBrush);
    if (opts.onReset) chart.on('restore', () => setTimeout(opts.onReset, 0));  // 等 ECharts 處理完事件再重畫
    if (opts.onHover) {
      chart.on('updateAxisPointer', function (e) { const a = e.axesInfo && e.axesInfo[0]; opts.onHover(a ? a.value : null); });
      chart.on('globalout', function () { opts.onHover(null); });
    }
    return {
      chart: chart,
      setIndicator: function (name, on) { state[name] = !!on; render(); },
      setMA: function (on) { state.ma = !!on; render(); },
      setLongMA: function (on) { state.maLong = !!on; render(); },
      setRange: function (days) { state.range = days; render(); },
      dispose: function () { theme.disconnect(); window.removeEventListener('resize', resize); chart.dispose(); },
    };
  }

  /** 簡易折線（SVG 文字）：最後一天高於第一天用漲色，否則用跌色 */
  function sparkline(closes) {
    const lo = Math.min(...closes), span = Math.max(...closes) - lo || 1, w = closes.length - 1 || 1;
    const points = closes.map((c, i) => (4 + i / w * 92).toFixed(1) + ',' + (54 - (c - lo) / span * 48).toFixed(1)).join(' ');
    return '<svg class="rk-spark" viewBox="0 0 100 60" preserveAspectRatio="none" aria-hidden="true"><polyline points="' + points +
      '" style="stroke:var(--' + (closes[closes.length - 1] >= closes[0] ? 'up' : 'down') + ')"/></svg>';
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
        legend: { top: legendTop, left: narrow ? 4 : 60, right: narrow ? 4 : undefined, itemWidth: narrow ? 14 : 25, itemHeight: narrow ? 8 : 14, itemGap: narrow ? 8 : 10, textStyle: { color: txt, fontSize: narrow ? 12 : 13 }, data: [mainName, 'MA5', 'MA20', 'MA60'].concat(panels.includes('KD') ? ['K', 'D'] : []).concat(panels.includes('MACD') ? ['DIF', 'DEA'] : []) },
        grid: grids, xAxis: xAxes, yAxis: yAxes,
        dataZoom: [
          { type: 'inside', xAxisIndex: all, start: 60, end: 100 },
          { type: 'slider', xAxisIndex: all, bottom: 4, height: 18, start: 60, end: 100, textStyle: { color: txt } },
        ],
        series: series,
      };
    }

    function render() { chart.setOption(build(), true); }

    if (opts.onBrush) bindBrush(chart, data, opts.onBrush);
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
  global.MKLAB.chart = { createKline: createKline, createCard: createCard, sparkline: sparkline, isUp: isUp, calcKD: calcKD, calcMACD: calcMACD, sma: smaRaw, kd: kdRaw, macd: macdRaw, rsi: rsiRaw, boll: bollRaw };
})(window);

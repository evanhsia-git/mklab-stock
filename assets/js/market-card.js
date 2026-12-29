/*
 * market-card.js — 首頁「台股加權指數」K 線卡片
 *
 * 用法：MKLAB.MarketCard.render(容器元素, [{ time, open, high, low, close }, …])，舊的在前（data/twii_kdata.js）。
 * 功能：5／10／20／60／180 日按鈕、5／20／60／180 日均線開關與線條顏色（存在瀏覽器）、底部拖曳軸。
 * 均線計算共用 mklab-chart.js；外框共用 component.css 的 .bs-card。依賴 vendor/echarts.min.js。
 */
(function (global) {
  'use strict';

  const RANGES = [5, 10, 20, 60, 180], DEFAULT_RANGE = 20, MIN_BARS = 5;
  // 60 日均線離短期價格較遠，預設關閉，K 棒才不會被壓扁
  const MA_DEFAULT = { 5: { on: true, color: '#fbbf24' }, 20: { on: true, color: '#60a5fa' }, 60: { on: false, color: '#c084fc' }, 180: { on: true, color: '#f472b6' } };
  const STORE = 'mk_twii_ma';
  const PERIODS = Object.keys(MA_DEFAULT);

  const isNumber = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const slashed = day => day.replace(/-/g, '/');
  const token = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  /** 讀取均線設定；缺少或格式不對的項目用預設值 */
  function loadMa() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { /* 無法讀取時用預設值 */ }
    return Object.fromEntries(PERIODS.map(k => {
      const s = saved[k] || {};
      return [k, { on: typeof s.on === 'boolean' ? s.on : MA_DEFAULT[k].on, color: /^#[0-9a-f]{6}$/i.test(s.color) ? s.color : MA_DEFAULT[k].color }];
    }));
  }

  function saveMa(ma) {
    try { localStorage.setItem(STORE, JSON.stringify(ma)); } catch (e) { /* 隱私模式等情況不保存 */ }
  }

  function changeOf(data) {
    const last = data[data.length - 1].close, before = data.length > 1 ? data[data.length - 2].close : null;
    if (!isNumber(before) || before <= 0) return { text: '', cls: '' };
    const diff = last - before, sign = diff > 0 ? '+' : diff < 0 ? '−' : '';
    return { text: `${sign}${money(Math.abs(diff))}（${sign}${Math.abs(diff / before * 100).toFixed(2)}%）`, cls: diff > 0 ? 'up' : diff < 0 ? 'down' : '' };
  }

  function html(data, ma) {
    const last = data[data.length - 1], change = changeOf(data);
    return `
      <section class="bs-card mc-card">
        <div class="mc-top">
          <div class="mc-title">
            <h2>台股加權指數 <small>${slashed(last.time)}</small></h2>
            <div class="mc-line"><b>${money(last.close)}</b><span class="${change.cls}">${change.text}</span></div>
          </div>
          <div class="mc-seg" role="group" aria-label="顯示日數">${RANGES.map(n => `<button type="button" data-days="${n}">${n}日</button>`).join('')}</div>
        </div>
        <div class="mc-ma" role="group" aria-label="均線">${PERIODS.map(k => `
          <span data-ma="${k}"><input type="color" value="${ma[k].color}" aria-label="${k}MA 線條顏色"><button type="button">${k}MA</button></span>`).join('')}
        </div>
        <div class="mc-chart" role="img" aria-label="台股加權指數 K 線"></div>
      </section>`;
  }

  function tooltip(day, lines) {
    return `${slashed(day.time)}<br>開 ${money(day.open)}　高 ${money(day.high)}<br>低 ${money(day.low)}　收 ${money(day.close)}`
      + lines.map(l => `<br><span style="color:${l.color}">●</span> ${l.name} ${money(l.value)}`).join('');
  }

  /** ECharts 設定；view 為 { from, to }（資料列索引） */
  function option(data, averages, ma, view, colors) {
    const shown = PERIODS.filter(k => ma[k].on);
    const zoom = { startValue: view.from, endValue: view.to, minValueSpan: MIN_BARS - 1 };
    const pad = (sign, edge) => v => v[edge] + sign * (v.max - v.min) * 0.05;
    return {
      animation: false,
      textStyle: { fontFamily: colors.font },
      grid: { left: 0, right: 54, top: 6, bottom: 56 },
      tooltip: {
        trigger: 'axis', confine: true, axisPointer: { type: 'line' }, backgroundColor: colors.surface, borderColor: colors.border,
        textStyle: { color: colors.ink, fontSize: 12 },
        formatter: points => {
          const i = points[0].dataIndex;
          return tooltip(data[i], shown.filter(k => averages[k][i] !== null).map(k => ({ name: k + 'MA', color: ma[k].color, value: averages[k][i] })));
        },
      },
      dataZoom: [
        { type: 'slider', ...zoom, left: 4, right: 58, bottom: 4, height: 24, brushSelect: false, showDetail: false, moveHandleSize: 0,
          borderColor: 'transparent', backgroundColor: colors.bg, fillerColor: 'rgba(79,142,247,.22)', handleSize: '130%',
          handleStyle: { color: '#fff', borderColor: colors.accent },
          dataBackground: { lineStyle: { color: colors.muted, opacity: 0.5 }, areaStyle: { color: colors.muted, opacity: 0.12 } },
          selectedDataBackground: { lineStyle: { color: colors.accent }, areaStyle: { color: colors.accent, opacity: 0.15 } } },
        // 滑鼠滾輪與手機上下滑保留給頁面捲動；按住 Ctrl 才縮放
        { type: 'inside', ...zoom, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false, preventDefaultMouseMove: false },
      ],
      xAxis: { type: 'category', data: data.map(d => d.time), axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { color: colors.muted, fontSize: 12, hideOverlap: true, alignMinLabel: 'left', formatter: v => v.slice(5).replace('-', '/') } },
      yAxis: { scale: true, position: 'right', splitNumber: 3, min: pad(-1, 'min'), max: pad(1, 'max'),
        axisLabel: { color: colors.muted, fontSize: 12, showMinLabel: false, showMaxLabel: false, formatter: v => v.toLocaleString('en-US') },
        splitLine: { lineStyle: { color: colors.border, opacity: 0.55 } } },
      series: [
        { type: 'candlestick', data: data.map(d => [d.open, d.close, d.low, d.high]), barMaxWidth: 18,
          itemStyle: { color: colors.up, color0: colors.down, borderColor: colors.up, borderColor0: colors.down } },
        ...shown.map(k => ({ type: 'line', data: averages[k], showSymbol: false, silent: true, lineStyle: { width: 1.5, color: ma[k].color } })),
      ],
    };
  }

  function render(el, raw) {
    if (!el) return;
    const data = (raw || []).filter(d => [d.open, d.high, d.low, d.close].every(isNumber));
    if (!data.length) { el.innerHTML = '<p class="muted-small-top">台股加權指數暫不提供</p>'; return; }
    const ma = loadMa(), closes = data.map(d => d.close), last = data.length - 1;
    const averages = Object.fromEntries(PERIODS.map(k => [k, global.MKLAB.chart.sma(closes, Number(k))]));
    const view = { from: Math.max(0, data.length - DEFAULT_RANGE), to: last };
    el.innerHTML = html(data, ma);
    const box = el.querySelector('.mc-chart'), chart = echarts.init(box, null, { renderer: 'canvas' });

    // 目前範圍剛好等於某個按鈕時才標示；拖曳到其他日期就都不標示
    const mark = () => el.querySelectorAll('.mc-seg button').forEach(b => {
      const on = view.to === last && view.from === Math.max(0, data.length - Number(b.dataset.days));
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', on);
    });
    const draw = () => {
      chart.setOption(option(data, averages, ma, view, {
        font: getComputedStyle(box).fontFamily, up: token('--up'), down: token('--down'), muted: token('--muted'), border: token('--border'),
        surface: token('--surface'), ink: token('--ink'), bg: token('--bg'), accent: token('--accent'),
      }), true);
      mark();
    };

    el.querySelectorAll('.mc-seg button').forEach(b => b.addEventListener('click', () => {
      view.from = Math.max(0, data.length - Number(b.dataset.days));
      view.to = last;
      draw();
    }));
    el.querySelectorAll('.mc-ma span').forEach(item => {
      const setting = ma[item.dataset.ma], button = item.querySelector('button');
      const sync = () => { item.classList.toggle('on', setting.on); button.setAttribute('aria-pressed', setting.on); };
      sync();
      button.addEventListener('click', () => { setting.on = !setting.on; sync(); saveMa(ma); draw(); });
      item.querySelector('input').addEventListener('input', e => { setting.color = e.target.value; saveMa(ma); draw(); });
    });
    chart.on('datazoom', () => {
      const zoom = chart.getOption().dataZoom[0];
      view.from = zoom.startValue;
      view.to = zoom.endValue;
      mark();
    });
    // 圖表顏色取自網站主題，切換深色／淺色時重畫
    new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    // 右側績效表載入後卡片會跟著變高，因此監看容器大小而不是視窗
    new ResizeObserver(() => chart.resize()).observe(box);
    draw();
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.MarketCard = { render };
  if (typeof module !== 'undefined' && module.exports) module.exports = { html, option, loadMa, changeOf, tooltip };
})(window);

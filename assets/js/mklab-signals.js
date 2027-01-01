/*
 * mklab-signals.js — 強勢股頁（mklab-stock-strength.html）的畫面
 *
 * 資料：data/tw-stock-twse/summary/tw-stock-twse-signals.json（skills/data/compute_signals.py 每日產生）。
 * 表格欄位設定在 table-views.js，欄位定義在 mklab-core.js。
 */
(function (global) {
  'use strict';

  const CONDITION_TEXT = {
    px_ma50: '股價未站上 50 日均線',
    ma50_ma150: '50 日均線未高於 150 日',
    ma150_ma200: '150 日均線未高於 200 日',
    ma200_up: '200 日均線上升不足 1%',
    off_low: '距一年低點漲幅不足 30%',
    near_high: '距一年高點超過 25%',
    rs: '相對強度未達 70',
  };

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /** columns + rows → 物件陣列 */
  function expand(table) {
    return (table.rows || []).map(row => Object.fromEntries(table.columns.map((c, i) => [c, row[i]])));
  }

  /** 差哪一條＋差多少（相對強度是分數，其他是百分比） */
  function missingText(r) {
    if (!r.failed || !r.failed.length) return '通過';
    if (r.failed.length > 1) return '未通過 ' + r.failed.length + ' 條';
    const id = r.failed[0];
    const gap = r.gap == null ? '' : (id === 'rs' ? `（差 ${r.gap} 分）` : `（差 ${r.gap}%）`);
    return CONDITION_TEXT[id] + gap;
  }

  function toRows(doc) {
    return expand(doc.stocks).map(r => Object.assign(r, { price: r.close, missing: missingText(r) }));
  }

  const passed = rows => rows.filter(r => !r.failed.length);
  const nearMiss = rows => rows.filter(r => r.failed.length === 1);

  function stockLink(sym, names) {
    const name = names[sym] || '';
    return `<a class="link" href="mklab-stock-research.html?sym=${encodeURIComponent(sym)}">${esc(sym)} ${esc(name)}</a>`;
  }

  function changesHTML(doc, names) {
    const list = (syms) => syms.length ? syms.map(s => stockLink(s, names)).join('') : '<span class="text-muted">無</span>';
    return expand(doc.changes).map((d, i) => `
      <details class="card sig-day"${i === 0 ? ' open' : ''}>
        <summary>${esc(d.date)}　進榜 ${d.entered.length}、出榜 ${d.exited.length}、名單共 ${d.count} 檔</summary>
        <div class="sig-row"><b class="up">進榜</b><div class="sig-syms">${list(d.entered)}</div></div>
        <div class="sig-row"><b class="down">出榜</b><div class="sig-syms">${list(d.exited)}</div></div>
      </details>`).join('');
  }

  function scoreboardHTML(board) {
    const pct = v => v == null ? '-' : v.toFixed(1) + '%';
    const signed = v => v == null ? '-' : (v > 0 ? '+' : '') + v.toFixed(2) + '%';
    const cls = v => v == null || v === 0 ? '' : (v > 0 ? 'up' : 'down');
    const rows = Object.keys(board).sort((a, b) => a - b).map(h => {
      const s = board[h];
      return `<tr><td>${esc(h)} 個交易日${s.thin && s.closed ? '<span class="sig-thin">樣本不足</span>' : ''}</td>` +
        `<td>${s.closed}</td><td>${pct(s.win_rate)}</td>` +
        `<td class="${cls(s.median)}">${signed(s.median)}</td>` +
        `<td>${pct(s.beat_index_rate)}</td><td class="${cls(s.median_index_excess)}">${signed(s.median_index_excess)}</td>` +
        `<td>${pct(s.beat_rate)}</td><td class="${cls(s.median_excess)}">${signed(s.median_excess)}</td>` +
        `<td>${s.pending}</td></tr>`;
    }).join('');
    return '<thead><tr><th>持有期間</th><th>已到期筆數</th><th>上漲比例</th><th>報酬中位數</th>' +
      '<th>勝過大盤比例</th><th>相對大盤中位數</th><th>勝過全體比例</th><th>相對全體中位數</th><th>未到期</th></tr></thead><tbody>' + rows + '</tbody>';
  }

  /** 成績單的白話結論：持有 20 個交易日勝過大盤的比例不到一半時提醒；樣本不足或沒有大盤資料時不下結論。 */
  function boardVerdict(board) {
    const s = board && board['20'];
    if (!s || s.thin || s.beat_index_rate == null || s.beat_index_rate >= 50) return '';
    return `目前回推結果：持有 20 個交易日只有 ${s.beat_index_rate.toFixed(1)}% 勝過大盤，不到一半。這份名單適合拿來觀察，不是買進訊號。`;
  }

  /**
   * 折線圖（SVG）。series：[{label, color, values:[number|null]}]，x 軸是 dates。
   * null 會斷線；全部沒有值時回傳提示文字。
   */
  function lineChart(dates, series) {
    const all = series.flatMap(s => s.values).filter(v => v != null);
    if (!all.length) return '<p class="muted-small-top">歷史資料不足，暫不提供</p>';
    const w = 600, h = 180, pad = 6;
    const max = Math.max(...all, 1), min = Math.min(...all, 0);
    const x = i => pad + (w - 2 * pad) * (dates.length > 1 ? i / (dates.length - 1) : 0);
    const y = v => h - pad - (h - 2 * pad) * ((v - min) / ((max - min) || 1));
    const lines = series.map(s => {
      let path = '', pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { pen = false; return; }
        path += (pen ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1);
        pen = true;
      });
      return `<path d="${path}" fill="none" stroke="${s.color}" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`;
    }).join('');
    const last = s => { const v = s.values[s.values.length - 1]; return v == null ? '-' : v; };
    const legend = series.map(s =>
      `<span><i style="background:${s.color}"></i>${esc(s.label)} <b>${last(s)}</b></span>`).join('');
    const first = dates[s0(series)] || dates[0];
    return `<div class="sig-legend">${legend}</div>` +
      `<svg class="sig-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${esc(series.map(s => s.label).join('、'))}">${lines}</svg>` +
      `<div class="sig-axis"><span>${esc(first)}</span><span>最高 ${max}</span><span>${esc(dates[dates.length - 1])}</span></div>`;
  }

  /** 圖上第一個有值的位置（用來標左側日期） */
  function s0(series) {
    const at = series.map(s => s.values.findIndex(v => v != null)).filter(i => i >= 0);
    return at.length ? Math.min(...at) : 0;
  }

  /** 只畫有值的區段：去掉所有線都還沒有值的前段 */
  function trimLeading(dates, series) {
    const from = s0(series);
    return { dates: dates.slice(from), series: series.map(s => Object.assign({}, s, { values: s.values.slice(from) })) };
  }

  function chart(doc, specs) {
    const rows = expand(doc.breadth);
    const t = trimLeading(rows.map(r => r.date),
      specs.map(([key, label, color]) => ({ label, color, values: rows.map(r => r[key]) })));
    return lineChart(t.dates, t.series);
  }

  function summaryHTML(doc) {
    const latest = expand(doc.changes)[0] || { entered: [], exited: [] };
    const b = expand(doc.breadth).pop() || {};
    const cards = [
      ['通過趨勢模板', doc.meta.passed + ' 檔'],
      ['今日進榜', latest.entered.length + ' 檔'],
      ['今日出榜', latest.exited.length + ' 檔'],
      ['200 日線上', b.above200 == null ? '-' : b.above200 + '%'],
    ];
    return cards.map(([label, value]) =>
      `<div class="card"><div class="card-title">${label}</div><div class="card-val">${value}</div></div>`).join('');
  }

  const api = { CONDITION_TEXT, expand, missingText, toRows, passed, nearMiss, changesHTML, scoreboardHTML, boardVerdict,
    lineChart, chart, summaryHTML };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.Signals = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

/*
 * margin-card.js — 首頁「融資融券餘額（上市）」卡片
 *
 * 用法：MKLAB.MarginCard.render(容器, rows)，rows 為 MKLAB.data.margin() 的結果（舊的在前）。
 * 外框共用 component.css 的 .bs-card。
 */
(function (global) {
  'use strict';

  const TREND_DAYS = 60, CHANGE_DAYS = 20;
  const URL = 'https://www.twse.com.tw/zh/trading/margin/mi-margn.html';

  const fmt = (v, digits) => v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const arrow = v => (v >= 0 ? '▲' : '▼');
  const pct = v => (v >= 0 ? '+' : '−') + Math.abs(v).toFixed(1) + '%';
  const yi = v => v / 1e5; // 仟元 → 億元

  function chart(values) {
    const lo = Math.min(...values), hi = Math.max(...values), W = 200, H = 96;
    const x = i => 2 + i * (W - 4) / (values.length - 1);
    const y = v => 16 + (H - 32) * (1 - (v - lo) / (hi - lo || 1));
    const points = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="融資餘額走勢">
      <polygon points="2,${H - 14} ${points} ${W - 2},${H - 14}" fill="#5b9bf0" opacity=".18"/>
      <polyline points="${points}" fill="none" stroke="#5b9bf0" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="${x(values.length - 1)}" cy="${y(values[values.length - 1])}" r="3.5" fill="#5b9bf0"/>
      <text x="2" y="11">高 ${fmt(hi, 0)} 億</text><text x="2" y="${H - 2}">近 ${values.length} 個交易日</text>
      <text x="${W - 2}" y="${H - 2}" text-anchor="end">低 ${fmt(lo, 0)} 億</text></svg>`;
  }

  function html(rows) {
    if (!rows || rows.length < 2) return '<p class="muted-small-top">融資融券餘額暫不提供</p>';
    const cls = global.MKLAB.chgClass;
    const last = rows[rows.length - 1];
    const change = yi(last.margin_amount - last.margin_amount_prev);
    const changePct = (last.margin_amount / last.margin_amount_prev - 1) * 100;
    const base = rows[rows.length - 1 - CHANGE_DAYS];
    const long = base ? (last.margin_amount / base.margin_amount - 1) * 100 : null;
    const diff = (v, digits, scale, unit) =>
      `<span class="mg-diff ${cls(v)}">${arrow(v)}${fmt(Math.abs(v) / scale, digits)}${unit}</span>`;
    return `<section class="bs-card">
      <div class="bs-head"><h2>融資融券餘額（上市）</h2><span>${last.date.replace(/-/g, '/')}｜<a class="link" href="${URL}" target="_blank" rel="noopener">資料來源</a></span></div>
      <div class="um-row">
        <div class="bs-text"><small>融資餘額</small><div class="ix-price">${fmt(yi(last.margin_amount), 0)} 億</div>
          <span class="${cls(change)}">${arrow(change)}${fmt(Math.abs(change), 1)} 億（${pct(changePct)}）</span>
          <strong class="ix-status">${CHANGE_DAYS} 日 ${long == null ? '—' : `<span class="${cls(long)}">${pct(long)}</span>`}</strong></div>
        <div class="mg-chart">${chart(rows.slice(-TREND_DAYS).map(r => yi(r.margin_amount)))}</div>
      </div>
      <div class="ix-values">
        <div><small>融資張數</small><b>${fmt(last.margin_lots / 1e4, 1)} 萬</b>${diff(last.margin_lots - last.margin_lots_prev, 1, 1e4, ' 萬')}</div>
        <div><small>融券張數</small><b>${fmt(last.short_lots / 1e4, 1)} 萬</b>${diff(last.short_lots - last.short_lots_prev, 0, 1, '')}</div>
        <div><small>券資比</small><b>${(last.short_lots / last.margin_lots * 100).toFixed(2)}%</b></div>
      </div>
    </section>`;
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.MarginCard = { html, render(el, rows) { if (el) el.innerHTML = html(rows); } };
  if (typeof module !== 'undefined' && module.exports) module.exports = global.MKLAB.MarginCard;
})(typeof window !== 'undefined' ? window : globalThis);

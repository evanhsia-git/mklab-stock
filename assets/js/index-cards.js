/*
 * index-cards.js — 首頁「加權指數／台指期／富台指」均線位置卡片
 *
 * 用法：MKLAB.IndexCards.render(容器, 'twii' | 'tx' | 'twn', [{ date, close, change }], tradingDays)
 *   rows 舊的在前。tradingDays（選填）是應有的交易日，均線區間缺任何一天就不顯示該均線。
 * 均線資料不足或中間有缺口時不計算、不估值。外框共用 component.css 的 .bs-card。
 */
(function (global) {
  'use strict';

  const LINES = [{ n: 20, name: '20日線' }, { n: 180, name: '180日線' }, { n: 240, name: '年線' }];
  const MAX_GAP_DAYS = 14; // 農曆年最長約 11 天；更長的空白代表缺資料
  const CARDS = {
    twii: { title: '加權指數', digits: 2, url: 'https://www.twse.com.tw/zh/indices/taiex/mi-5min-hist.html' },
    tx: { title: '台指期（TX 近月）', digits: 0, url: 'https://www.taifex.com.tw/cht/3/futDailyMarketReport' },
    twn: { title: '富台指（新加坡 SGX 近月）', digits: 2, url: 'https://www.sgx.com/derivatives/products/ftsetaiwan' },
  };

  const fmt = (v, digits) => v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const signed = v => (v >= 0 ? '+' : '−') + Math.abs(v).toFixed(1) + '%';

  /** 最近 n 天的平均；天數不足或區間有缺口時回傳 null */
  function average(rows, n, tradingDays) {
    if (rows.length < n) return null;
    const window = rows.slice(-n);
    const gap = window.some((r, i) => i && Date.parse(r.date) - Date.parse(window[i - 1].date) > MAX_GAP_DAYS * 864e5);
    const have = new Set(window.map(r => r.date));
    const last = window[window.length - 1].date;
    const missing = (tradingDays || []).some(d => d > window[0].date && d < last && !have.has(d));
    return gap || missing ? null : window.reduce((sum, r) => sum + r.close, 0) / n;
  }

  /** 每條均線一列燈號：站上或跌破、差距百分比；資料不足的線以灰色列出 */
  function lamps(price, lines) {
    return lines.map(l => {
      if (l.value == null) return `<div class="ix-lamp"><span>${l.name}</span><em>資料累積中</em></div>`;
      const diff = (price / l.value - 1) * 100, up = diff >= 0;
      return `<div class="ix-lamp ${up ? 'ix-above' : 'ix-below'}"><span>${l.name}</span><b>${up ? '▲ 站上' : '▼ 跌破'}</b><b>${Math.abs(diff).toFixed(1)}%</b></div>`;
    }).join('');
  }

  function status(price, lines) {
    const known = lines.filter(l => l.value != null);
    if (!known.length) return '均線累積中';
    const above = known.filter(l => price >= l.value);
    if (!above.length) return known.length === lines.length ? '各均線之下' : `${known.map(l => l.name).join('、')}之下`;
    if (above.length === lines.length) return '站上各均線';
    return '站上 ' + above.map(l => l.name).join('、');
  }

  function cardHtml(key, rows, tradingDays) {
    const card = CARDS[key];
    if (!rows || rows.length < 2) return `<p class="muted-small-top">${card.title}暫不提供</p>`;
    const last = rows[rows.length - 1], price = last.close;
    const change = last.change != null ? last.change : price - rows[rows.length - 2].close;
    const lines = LINES.map(l => ({ ...l, value: average(rows, l.n, tradingDays) }));
    const cls = global.MKLAB.chgClass;
    const values = lines.map(l => `<div><small>${l.name}</small><b>${l.value == null ? '—' : fmt(l.value, 0)}</b></div>`).join('');
    return `<section class="bs-card">
      <div class="bs-head"><h2>${card.title}</h2><span>${last.date.replace(/-/g, '/')}｜<a class="link" href="${card.url}" target="_blank" rel="noopener">資料來源</a></span></div>
      <div class="um-row">
        <div class="bs-text"><div class="ix-price">${fmt(price, card.digits)}</div>
          <span class="${cls(change)}">${change >= 0 ? '▲' : '▼'}${fmt(Math.abs(change), 0)}（${signed(change / (price - change) * 100)}）</span>
          <strong class="ix-status">${status(price, lines)}</strong></div>
        <div class="ix-lamps">${lamps(price, lines)}</div>
      </div>
      <div class="ix-values">${values}</div>
    </section>`;
  }

  const api = {
    average,
    render(el, key, rows, tradingDays) { if (el) el.innerHTML = cardHtml(key, rows, tradingDays); },
  };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.IndexCards = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

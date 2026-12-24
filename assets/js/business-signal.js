/*
 * business-signal.js — 首頁「景氣對策信號」卡片：1 個主燈（最新月份）＋2 個副燈（前兩個月）＋分數刻度
 *
 * 用法：MKLAB.BusinessSignal.render(容器元素, 資料列)
 *   資料列 [{ date, score, signal }] 由 MKLAB.data.businessSignal() 提供，舊的在前。
 * 燈號顏色在 component.css 的 .bs-*；燈號與分數區間同 skills/data/fetch_business_signal.py 的 BANDS。
 */
(function (global) {
  'use strict';

  const BANDS = [
    { signal: '藍', cls: 'blue', low: 9, high: 16, mood: '低迷' },
    { signal: '黃藍', cls: 'yellow-blue', low: 17, high: 22, mood: '轉向' },
    { signal: '綠', cls: 'green', low: 23, high: 31, mood: '穩定' },
    { signal: '黃紅', cls: 'yellow-red', low: 32, high: 37, mood: '轉向' },
    { signal: '紅', cls: 'red', low: 38, high: 45, mood: '熱絡' },
  ];
  const FIRST = BANDS[0].low, STEPS = BANDS[BANDS.length - 1].high - FIRST + 1;

  const bandOf = score => BANDS.find(b => score >= b.low && score <= b.high) || null;
  const monthOf = row => Number(row.date.slice(5, 7));

  /** 資料列可用：分數在區間內，且與官方燈號一致 */
  function isValid(row) {
    const band = row && Number.isInteger(row.score) ? bandOf(row.score) : null;
    return !!band && band.signal === row.signal && /^\d{4}-\d{2}-01$/.test(row.date);
  }

  function changeText(now, before) {
    const diff = now.score - before.score;
    return diff === 0 ? `與 ${monthOf(before)} 月相同` : `較 ${monthOf(before)} 月${diff > 0 ? '增加' : '減少'} ${Math.abs(diff)} 分`;
  }

  function html(rows) {
    const lamps = (rows || []).slice(-3);
    if (!lamps.length || !lamps.every(isValid)) return '<p class="muted-small-top">景氣對策信號暫不提供</p>';
    const now = lamps[lamps.length - 1], before = lamps[lamps.length - 2], band = bandOf(now.score);
    const lamp = row => `
      <div class="bs-lamp${row === now ? ' bs-main' : ''}" role="img" aria-label="${monthOf(row)} 月 ${row.signal}燈 ${row.score} 分">
        <div class="bs-light"><span class="bs-${bandOf(row.score).cls}">${row.score}</span></div>
        <div class="bs-month">${monthOf(row)} 月</div>
      </div>`;
    const position = ((now.score - FIRST + 0.5) / STEPS * 100).toFixed(1);
    return `
      <section class="bs-card">
        <div class="bs-head"><h2>景氣對策信號</h2><span>${now.date.slice(0, 4)} 年 ${monthOf(now)} 月</span></div>
        <div class="bs-body">
          <div class="bs-housing">${lamps.map(lamp).join('')}</div>
          <div class="bs-text">
            <strong>${band.signal}燈</strong>
            <span>景氣${band.mood}</span>
            <small>${now.score} 分${before ? '，' + changeText(now, before) : ''}</small>
          </div>
          <div class="bs-scale" aria-hidden="true">
            <div class="bs-bar">${BANDS.map(b => `<i class="bs-${b.cls}${b === band ? ' on' : ''}" style="flex-grow:${b.high - b.low + 1}"></i>`).join('')}<b class="bs-${band.cls}" style="left:${position}%"></b></div>
            <div class="bs-ticks">${BANDS.map(b => `<span${b === band ? ' class="on"' : ''} style="flex-grow:${b.high - b.low + 1}">${b.mood}<br>${b.low}–${b.high}</span>`).join('')}</div>
          </div>
        </div>
        <div class="bs-source">資料來源：<a class="link" href="https://index.ndc.gov.tw/n/zh_tw" target="_blank" rel="noopener">國家發展委員會</a>，每月更新</div>
      </section>`;
  }

  function render(el, rows) {
    if (el) el.innerHTML = html(rows);
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.BusinessSignal = { render, html };
  if (typeof module !== 'undefined' && module.exports) module.exports = { BANDS, html };
})(window);

/*
 * sentiment-cards.js — 首頁「美股（恐懼與貪婪/本站自算）」與「美股（VIX 恐慌指數）」卡片
 *
 * 用法：
 *   MKLAB.SentimentCards.renderGauge(容器元素, 資料列)
 *   MKLAB.SentimentCards.renderVix(容器元素, 最新指標, 資料列)
 *   資料列 [{ date, score, …, vix }] 由 MKLAB.data.usSentiment() 提供，舊的在前；
 *   最新指標 { value, chg_pct, chg_20d, as_of } 是 MKLAB.data.macro() 的 vix。
 * 分數由 skills/data/fetch_us_sentiment.py 計算，不是 CNN 的指數，卡片必須保留備註。
 * 卡片外框與景氣對策信號共用 component.css 的 .bs-card。
 */
(function (global) {
  'use strict';

  // 分數以整數判斷區間，max 為該區間的上限
  const MOODS = [
    { max: 24, name: '極度恐懼', cls: 'fear2' },
    { max: 44, name: '恐懼', cls: 'fear' },
    { max: 55, name: '中性', cls: 'neutral' },
    { max: 75, name: '貪婪', cls: 'greed' },
    { max: 100, name: '極度貪婪', cls: 'greed2' },
  ];
  // VIX 的 20、30 是市場常用的分界，不是官方定義
  const VIX_CALM = 20, VIX_PANIC = 30, VIX_POINTS = 21;

  const NOTE = '<details class="bs-note"><summary title="備註" aria-label="備註"><span class="info-ico"></span></summary>' +
    '<p>本站用標普 500 動能、VIX、股債強弱、高收益債、市場廣度 5 項自行計算，不是 CNN 的分數，兩者可能不同。' +
    '資料來源：Yahoo Finance。<a class="link" href="https://edition.cnn.com/markets/fear-and-greed" target="_blank" rel="noopener">查看 CNN 原版</a></p></details>';
  const VIX_SOURCE = '<a class="link" href="https://finance.yahoo.com/quote/%5EVIX/" target="_blank" rel="noopener">資料來源</a>';

  const isNumber = v => typeof v === 'number' && Number.isFinite(v);
  const isDay = v => /^\d{4}-\d{2}-\d{2}$/.test(v || '');
  const slashed = day => day.replace(/-/g, '/');
  const moodOf = score => MOODS.find(m => Math.round(score) <= m.max);
  const missing = name => `<p class="muted-small-top">${name}暫不提供</p>`;

  const card = (title, day, note, body) => `
    <section class="bs-card">
      <div class="bs-head"><h2>${title}</h2><span>${slashed(day)}｜${note}</span></div>
      ${body}
    </section>`;

  /** 半圓儀表上的座標；0 分在最左、100 分在最右 */
  function point(score, radius) {
    const angle = Math.PI * (1 - score / 100);
    return [110 + radius * Math.cos(angle), 108 - radius * Math.sin(angle)].map(v => v.toFixed(1));
  }

  /** 儀表兩端的說明分兩行放在圓弧外側，圖形才能佔滿欄寬又不增加高度 */
  const sideLabel = (x, mood) => `<text x="${x}" y="88" font-size="16">極度</text><text x="${x}" y="108" font-size="16">${mood}</text>`;

  function gaugeHtml(rows) {
    const list = rows || [], now = list[list.length - 1];
    if (!now || !isDay(now.date) || !isNumber(now.score) || now.score < 0 || now.score > 100) return missing('美股恐懼與貪婪');
    const mood = moodOf(now.score), score = Math.round(now.score);
    const edges = [0, ...MOODS.slice(0, -1).map(m => m.max + 0.5), 100];
    const arcs = MOODS.map((m, i) =>
      `<path class="sg-${m.cls}" d="M${point(edges[i] + 0.7, 88).join(' ')}A88 88 0 0 1 ${point(edges[i + 1] - 0.7, 88).join(' ')}"/>`).join('');
    const [x, y] = point(now.score, 88);
    const past = [['前一日', 1], ['一週前', 5], ['一個月前', 21]].map(([label, back]) => {
      const row = list[list.length - 1 - back];
      return `<div><small>${label}</small><b>${row ? Math.round(row.score) : '-'}</b>${row ? ' ' + moodOf(row.score).name : ''}</div>`;
    }).join('');
    return card('美股（恐懼與貪婪/本站自算）', now.date, NOTE, `
      <div class="sg-body">
        <div class="sg-past">${past}</div>
        <svg class="sg-gauge" viewBox="-42 6 304 118" role="img" aria-label="本站自算 ${score} 分，${mood.name}；0 是極度恐懼，100 是極度貪婪">
          <g class="sg-arcs">${arcs}</g><circle class="sg-knob sg-${mood.cls}" cx="${x}" cy="${y}" r="11"/>
          <g class="sg-label">${sideLabel(-16, '恐懼')}${sideLabel(236, '貪婪')}</g>
          <g class="sg-value"><text x="110" y="92" font-size="46">${score}</text><text x="110" y="116" font-size="20">${mood.name}</text></g>
        </svg>
      </div>`);
  }

  /** 最近 21 個交易日的收盤；最後一點用卡片上的最新值，兩個來源的日期不同時才不會對不上 */
  function vixSeries(latest, rows) {
    const past = (rows || []).filter(r => isDay(r.date) && r.date < latest.as_of && isNumber(r.vix)).map(r => r.vix);
    return [...past, latest.value].slice(-VIX_POINTS);
  }

  function vixChart(values) {
    const W = 240, H = 84, right = W - 30;
    const low = Math.min(10, ...values), high = Math.max(35, ...values);
    const y = v => Number((H - 6 - (v - low) / (high - low) * (H - 12)).toFixed(1));
    const x = i => (6 + i * (right - 12) / (values.length - 1)).toFixed(1);
    const calm = y(VIX_CALM), panic = y(VIX_PANIC), last = values.length - 1;
    const zone = (cls, top, bottom, name) =>
      `<rect class="sg-${cls}" x="0" y="${top}" width="${right}" height="${(bottom - top).toFixed(1)}"/><text x="${right + 6}" y="${((top + bottom) / 2 + 4).toFixed(1)}" font-size="12">${name}</text>`;
    return `
      <div class="sg-chart">
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="VIX 近 ${last} 個交易日由 ${values[0]} 到 ${values[last]}">
          <g class="sg-zones">${zone('greed2', 0, panic, '恐慌')}${zone('greed', panic, calm, '警戒')}${zone('fear2', calm, H, '平靜')}
            <text x="4" y="${panic - 3}" font-size="11">${VIX_PANIC}</text><text x="4" y="${calm - 3}" font-size="11">${VIX_CALM}</text></g>
          <polyline points="${values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}"/>
          <circle class="sg-knob" cx="${x(last)}" cy="${y(values[last])}" r="4"/>
        </svg>
      </div>`;
  }

  function vixHtml(latest, rows) {
    if (!latest || !isNumber(latest.value) || latest.value <= 0 || !isDay(latest.as_of)) return missing('VIX 恐慌指數');
    const mood = latest.value < VIX_CALM ? '平靜' : latest.value < VIX_PANIC ? '警戒' : '恐慌';
    const values = vixSeries(latest, rows);
    return card('美股（VIX 恐慌指數）', latest.as_of, VIX_SOURCE, `
      <div class="sg-vix">
        <div class="sg-number">${latest.value.toFixed(2)}</div>
        <div class="bs-text"><strong>${mood}</strong><small>${[['1D', latest.chg_pct], ['20D', latest.chg_20d]].map(item => global.MKLAB.chgLine([item])).join('<br>')}</small></div>
        ${values.length > 1 ? vixChart(values) : ''}
      </div>`);
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.SentimentCards = {
    renderGauge(el, rows) { if (el) el.innerHTML = gaugeHtml(rows); },
    renderVix(el, latest, rows) { if (el) el.innerHTML = vixHtml(latest, rows); },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = { gaugeHtml, vixHtml };
})(window);

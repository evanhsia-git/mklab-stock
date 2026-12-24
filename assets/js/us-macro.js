/*
 * us-macro.js — 首頁「美國總經」兩張卡片（Fed 利率＋FOMC、CPI）與歷史頁 mklab-stock-macro.html
 *
 * 用法：
 *   MKLAB.UsMacro.renderCards({ fed: 容器, cpi: 容器 })      首頁
 *   MKLAB.UsMacro.renderPage({ fed: 容器, cpi: 容器 })       歷史頁
 * 資料由 MKLAB.data 的 fomc()、usCpi()、usMacroCalendar() 提供（skills/data/fetch_us_macro.py 每日更新）。
 * 只顯示近 6 個月；官方沒有數據的月份顯示「無」，不補值。卡片外框與景氣信號共用 component.css 的 .bs-card。
 */
(function (global) {
  'use strict';

  const MONTHS = 6;
  const PAGE = 'mklab-stock-macro.html';
  const FED = 'https://www.federalreserve.gov';
  const LINKS = {
    fed: `${FED}/monetarypolicy/openmarket.htm`,
    meetings: `${FED}/monetarypolicy/fomccalendars.htm`,
    cpi: 'https://www.bls.gov/news.release/cpi.nr0.htm',
    schedule: 'https://www.bls.gov/schedule/news_release/cpi.htm',
  };
  const COMPONENTS = {
    us_cpi_energy: '能源', us_cpi_transport_services: '交通服務', us_cpi_apparel: '服飾', us_cpi_shelter: '居住',
    us_cpi_food: '食品', us_cpi_medical_services: '醫療服務', us_cpi_new_vehicles: '新車', us_cpi_used_vehicles: '二手車',
  };

  const isNumber = v => typeof v === 'number' && Number.isFinite(v);
  const link = (url, text) => `<a class="link" href="${url}" target="_blank" rel="noopener">${text}</a>`;
  const slashed = day => day.replace(/-/g, '/');
  const monthOf = day => Number(day.slice(5, 7));
  const range = r => `${r.lower.toFixed(2)}–${r.upper.toFixed(2)}`;
  const signed = v => isNumber(v) ? `${v < 0 ? '−' : ''}${Math.abs(v).toFixed(1)}%` : '無';
  const missing = name => `<p class="muted-small-top">${name}暫不提供</p>`;

  /** 現在的台灣時間 YYYY-MM-DDTHH:MM，與行事曆的 at 同格式，可直接比大小 */
  const taipeiNow = ms => new Date((ms == null ? Date.now() : ms) + 8 * 3600e3).toISOString().slice(0, 16);
  const upcoming = (items, now) => (items || []).filter(i => i.at.slice(0, 16) > now);

  /** 「下次決議 2027/01/28 03:00　距今 35 天」；時程還沒公布時說明清楚 */
  function nextText(label, items, now) {
    const next = upcoming(items, now)[0];
    if (!next) return `${label}時間尚未公布`;
    const days = Math.round((Date.parse(next.at.slice(0, 10)) - Date.parse(now.slice(0, 10))) / 864e5);
    return `${label} <b>${slashed(next.at.slice(0, 10))} ${next.at.slice(11, 16)}</b>　${days ? `距今 ${days} 天` : '今天'}`;
  }

  function action(r) {
    if (!r.change) return { text: '維持利率', cls: '' };
    return { text: `${r.change > 0 ? '升息' : '降息'} ${Math.abs(r.change) / 0.25} 碼`, cls: r.change > 0 ? 'up' : 'down' };
  }

  /** 最近 6 個月的 YYYY-MM，舊的在前 */
  function lastMonths(end) {
    const n = Number(end.slice(0, 4)) * 12 + Number(end.slice(5, 7)) - 1;
    return Array.from({ length: MONTHS }, (_, i) => n - MONTHS + 1 + i)
      .map(k => `${Math.floor(k / 12)}-${String(k % 12 + 1).padStart(2, '0')}`);
  }

  /** 各月底（本月為目前）的目標區間上限 [[YYYY-MM, 上限]] */
  function fedMonths(rows, now) {
    return lastMonths(now).map(m => {
      const last = rows.filter(r => r.date.slice(0, 7) <= m).pop();
      return [m, last ? last.upper : null];
    });
  }

  /** 最近 6 個月的年增率 [[YYYY-MM, 整體, 核心]] */
  function cpiMonths(cpi) {
    const core = new Map(cpi.us_cpi_core.map(r => [r.date, r]));
    return cpi.us_cpi.slice(-MONTHS).map(r => [r.date.slice(0, 7), r.yoy, (core.get(r.date) || {}).yoy]);
  }

  /**
   * 每月柱狀圖的 SVG 內容：rows 為 [[YYYY-MM, 值, 第二序列?]]，每根柱子標數值。
   * 單一序列時最新月份用強調色；兩個序列時各用一色。axis 為 true 時畫三條格線與刻度。
   */
  function barsSvg(rows, { width, height, digits, axis = false }) {
    const values = rows.flatMap(r => r.slice(1)).filter(isNumber);
    if (!values.length) return '';
    const max = axis ? Math.ceil(Math.max(...values) * 1.05 / 2) * 2 || 2 : Math.max(...values, 0.1) * 1.05;
    const series = rows[0].length - 1, left = axis ? 30 : 0, base = height - (axis ? 24 : 18), top = axis ? 22 : 16;
    const slot = (width - left) / rows.length, narrow = series > 1 ? slot < 80 : slot < 31;
    const bar = Math.min(48, slot * (series > 1 && narrow ? .88 : .69) / series);
    const size = narrow ? (series > 1 ? 11 : 10.5) : 12, unit = axis && !narrow ? '%' : '';
    const y = v => base - Math.max(0, v) / max * (base - top);
    const text = (x, at, body, extra = '') => `<text x="${x.toFixed(1)}" y="${at.toFixed(1)}" font-size="12"${extra}>${body}</text>`;
    const grid = (axis ? [0, max / 2, max] : [0]).map(v =>
      `<line x1="${left}" x2="${width}" y1="${y(v)}" y2="${y(v)}"/>${axis ? text(left - 6, y(v) + 4, `${v}%`, ' class="um-tick"') : ''}`).join('');
    return grid + rows.map(([month, ...points], i) => {
      const middle = left + slot * i + slot / 2, last = i === rows.length - 1;
      const marks = points.map((v, j) => {
        if (!isNumber(v)) return '';
        const x = middle + (j - series / 2) * (bar + (series > 1 ? 2 : 0)) + (series > 1 ? 1 : 0);
        const cls = series > 1 ? `um-s${j + 1}` : last ? 'um-now' : 'um-past';
        return `<rect class="${cls}" x="${x.toFixed(1)}" y="${y(v).toFixed(1)}" width="${bar.toFixed(1)}" height="${(base - y(v)).toFixed(1)}" rx="3"/>`
          + `<text class="um-value${last ? ' um-last' : ''}" x="${(x + bar / 2).toFixed(1)}" y="${(y(v) - 4).toFixed(1)}" font-size="${size}">${v.toFixed(digits)}${unit}</text>`;
      }).join('');
      return (points.some(isNumber) ? marks : text(middle, base - 6, '無')) + text(middle, height - 4, `${monthOf(month)}月`);
    }).join('');
  }

  /** 依容器寬度畫圖，視窗改變大小時重畫 */
  function draw(svg, rows, options) {
    if (!svg) return;
    const paint = () => {
      const width = svg.clientWidth, height = svg.clientHeight;
      if (!width) return;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      svg.innerHTML = barsSvg(rows, { ...options, width, height });
    };
    paint();
    global.addEventListener('resize', paint);
    return paint;
  }

  const fedReady = rows => !!(rows && rows.length) && rows.every(r => [r.lower, r.upper, r.change].every(isNumber));
  const cpiReady = cpi => !!(cpi && cpi.us_cpi && cpi.us_cpi.length && cpi.us_cpi_core && cpi.us_cpi_core.length
    && cpi.us_cpi.slice(-1)[0].date === cpi.us_cpi_core.slice(-1)[0].date);

  const card = ({ title, note, number, unit, side, label, next, hash }) => `
    <section class="bs-card">
      <div class="bs-head"><h2>${title}</h2><span>${note}</span></div>
      <div class="um-row">
        <div><div class="um-num">${number}<small>${unit}</small></div><div class="um-side">${side}</div></div>
        <svg class="um-bars" role="img" aria-label="${label}"></svg>
      </div>
      <div class="um-next"><span>${next}</span><a class="link" href="${PAGE}#${hash}">歷史 →</a></div>
    </section>`;

  const describe = (rows, digits) => rows.map(([m, v]) => `${monthOf(m)} 月 ${isNumber(v) ? v.toFixed(digits) + '%' : '無'}`).join('、');

  function fedHtml(rows, meetings, now) {
    if (!fedReady(rows)) return missing('Fed 利率');
    const last = rows[rows.length - 1], did = action(last);
    return card({
      title: 'Fed 利率＋FOMC', note: `${slashed(last.date)} 決議｜${link(LINKS.fed, '資料來源')}`,
      number: range(last), unit: '%',
      side: `<strong class="${did.cls}">${did.text}</strong>${last.votes_for} 比 ${last.votes_against} 通過`,
      label: `目標區間上限：${describe(fedMonths(rows, now), 2)}`, next: nextText('下次決議', meetings, now), hash: 'fed',
    });
  }

  function cpiHtml(cpi, releases, now) {
    if (!cpiReady(cpi)) return missing('美國 CPI');
    const last = cpi.us_cpi[cpi.us_cpi.length - 1], core = cpi.us_cpi_core[cpi.us_cpi_core.length - 1];
    return card({
      title: 'CPI（美國通膨）', note: `${last.date.slice(0, 4)} 年 ${monthOf(last.date)} 月｜${link(LINKS.cpi, '資料來源')}`,
      number: isNumber(last.yoy) ? last.yoy.toFixed(1).replace('-', '−') : '無', unit: isNumber(last.yoy) ? '% 年增' : ' 年增率',
      side: `<strong>核心 ${signed(core.yoy)}</strong>月增 ${signed(last.mom)}`,
      label: `CPI 年增率：${describe(cpiMonths(cpi), 1)}`, next: nextText('下次公布', releases, now), hash: 'cpi',
    });
  }

  // ---------- 歷史頁 ----------

  const chartCard = (title, legend, note) => `
    <div class="card"><h2>${title}</h2>${legend}<svg class="um-chart" role="img" aria-label="${title}，近 ${MONTHS} 個月"></svg><p class="muted-small-top">${note}</p></div>`;
  const table = (heads, rows) => `
    <div class="table-wrap"><table class="um-table"><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;

  function yearSummary(rows) {
    const year = rows[rows.length - 1].date.slice(0, 4), moves = rows.filter(r => r.date.startsWith(year) && r.change);
    if (!moves.length) return `${year} 年到目前為止沒有調整利率。`;
    return `${year} 年` + [['升息', moves.filter(r => r.change > 0)], ['降息', moves.filter(r => r.change < 0)]].filter(([, list]) => list.length)
      .map(([name, list]) => `${name} ${list.length} 次，共 ${list.reduce((sum, r) => sum + Math.abs(r.change), 0) / 0.25} 碼`).join('；') + '。';
  }

  function fedPageHtml(rows, meetings, now) {
    if (!fedReady(rows)) return missing('Fed 利率');
    const last = rows[rows.length - 1], did = action(last), since = lastMonths(now)[0];
    const days = m => `${Number(m.start.slice(5, 7))}/${Number(m.start.slice(8))}–${m.start.slice(5, 7) === m.end.slice(5, 7) ? '' : `${Number(m.end.slice(5, 7))}/`}${Number(m.end.slice(8))}`;
    return `
      <h1>聯準會 ${monthOf(last.date)} 月${last.change ? `${did.text}，利率來到` : '維持利率在'} ${range(last)}%</h1>
      <p class="muted-small">${yearSummary(rows)}${nextText('下次決議（台灣時間）', meetings, now)}</p>
      ${chartCard('聯邦資金利率目標區間上限', '', '每根柱子是當月底的上限，本月為目前的上限。目標區間寬度為 0.25 個百分點。')}
      <div class="section-title">近 ${MONTHS} 個月 FOMC 決議</div>
      ${table(['決議日', '結果', '目標區間', '投票', '反對者的主張'], rows.filter(r => r.date.slice(0, 7) >= since).reverse().map(r => [
        link(`${FED}/newsevents/pressreleases/monetary${r.date.replace(/-/g, '')}a.htm`, slashed(r.date)),
        `<span class="${action(r).cls}">${action(r).text}</span>`, `${range(r)}%`, `${r.votes_for} 比 ${r.votes_against}`,
        r.dissent || (r.votes_against ? '見聲明' : '無')]))}
      <div class="section-title">接下來的會議</div>
      ${table(['會議（美國日期）', '決議（台灣時間）'], upcoming(meetings, now).map(m => [
        `${m.start.slice(0, 4)} 年 ${days(m)}${m.projections ? '，經濟預測' : ''}`, `${slashed(m.at.slice(0, 10))} ${m.at.slice(11, 16)}`]))}
      <p class="muted-small-top">「經濟預測」表示同時公布利率點陣圖。會議日期為聯準會暫定，時間以慣例的美東下午 2 點換算。<br>資料來源：聯準會${link(LINKS.fed, '利率變動紀錄')}、${link(LINKS.meetings, '會議行事曆與聲明')}。</p>`;
  }

  function componentBars(cpi, date) {
    const items = Object.entries(COMPONENTS).map(([symbol, name]) => [name, ((cpi[symbol] || []).find(r => r.date === date) || {}).yoy])
      .filter(([, v]) => isNumber(v)).sort((a, b) => b[1] - a[1]);
    const low = Math.min(0, ...items.map(i => i[1])), high = Math.max(0, ...items.map(i => i[1])), span = high - low || 1;
    const zero = -low / span * 100;
    return items.map(([name, v]) => {
      const width = Math.abs(v) / span * 100;
      return `<div class="um-item"><span>${name}</span><div><i${v < 0 ? ' class="neg"' : ''} style="left:${(v < 0 ? zero - width : zero).toFixed(1)}%;width:${width.toFixed(1)}%"></i></div><b>${signed(v)}</b></div>`;
    }).join('');
  }

  function cpiPageHtml(cpi, releases, now) {
    if (!cpiReady(cpi)) return missing('美國 CPI');
    const list = cpi.us_cpi.slice(-MONTHS), last = list[list.length - 1], month = monthOf(last.date);
    const core = new Map(cpi.us_cpi_core.map(r => [r.date, r])), coreNow = core.get(last.date);
    const gaps = list.filter(r => !isNumber(r.yoy)).map(r => `${Number(r.date.slice(0, 4))} 年 ${monthOf(r.date)} 月`);
    const change = !isNumber(last.mom) ? '' : last.mom === 0 ? `${month} 月物價與前一個月相同。`
      : `${month} 月物價比前一個月${last.mom < 0 ? '下降' : '上升'} ${Math.abs(last.mom).toFixed(1)}%（季節調整後）。`;
    const parts = componentBars(cpi, last.date);
    return `
      <h1>美國 ${month} 月 CPI 年增 ${signed(last.yoy)}，核心年增 ${signed(coreNow.yoy)}</h1>
      <p class="muted-small">${change}${nextText('下次公布（台灣時間）', releases, now)}</p>
      ${chartCard('CPI 年增率', '<p class="um-legend"><span><i class="um-s1"></i>整體 CPI</span><span><i class="um-s2"></i>核心 CPI（扣除食品與能源）</span></p>',
        gaps.length ? `「無」表示勞工統計局沒有 ${gaps.join('、')}的年增率，本站不自行補值。` : '')}
      ${parts ? `<div class="section-title">各項目年增率，${last.date.slice(0, 4)} 年 ${month} 月</div><div class="card">${parts}</div>` : ''}
      <div class="section-title">近 ${MONTHS} 個月</div>
      ${table(['月份', '月增', '核心月增', '年增', '核心年增'], [...list].reverse().map(r => {
        const c = core.get(r.date) || {};
        return [`${r.date.slice(0, 4)}/${r.date.slice(5, 7)}`, signed(r.mom), signed(c.mom), signed(r.yoy), signed(c.yoy)];
      }))}
      <p class="muted-small-top">月增為季節調整後，年增為未調整，與官方新聞稿相同。聯準會的 2% 通膨目標看的是 PCE 物價指數，不是 CPI，所以圖上不畫 2% 目標線。<br>資料來源：美國勞工統計局 ${link(LINKS.cpi, 'CPI 新聞稿')}、${link(LINKS.schedule, '公布時程')}。</p>`;
  }

  // ---------- 載入與顯示 ----------

  /** 三份資料各自載入；任一份失敗只影響自己的區塊 */
  function load() {
    const data = global.MKLAB.data;
    return Promise.all([data.fomc().catch(() => []), data.usCpi().catch(() => ({})), data.usMacroCalendar().catch(() => ({}))]);
  }

  async function show(els, fed, cpiView, svgClass, axis) {
    const [rows, cpi, calendar] = await load(), now = taipeiNow(), painters = [];
    if (els.fed) {
      els.fed.innerHTML = fed(rows, calendar.fomc, now);
      if (fedReady(rows)) painters.push(draw(els.fed.querySelector(svgClass), fedMonths(rows, now), { digits: 2, axis }));
    }
    if (els.cpi) {
      els.cpi.innerHTML = cpiView(cpi, calendar.cpi, now);
      if (cpiReady(cpi)) painters.push(draw(els.cpi.querySelector(svgClass), cpiMonths(cpi).map(r => axis ? r : r.slice(0, 2)), { digits: 1, axis }));
    }
    return () => painters.forEach(paint => paint && paint());
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.UsMacro = {
    renderCards: els => show(els, fedHtml, cpiHtml, '.um-bars', false),
    /** 回傳重畫函式：分頁切換後，原本隱藏的圖才有寬度 */
    renderPage: els => show(els, fedPageHtml, cpiPageHtml, '.um-chart', true),
  };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { fedHtml, cpiHtml, fedPageHtml, cpiPageHtml, fedMonths, cpiMonths, barsSvg, nextText };
  }
})(window);

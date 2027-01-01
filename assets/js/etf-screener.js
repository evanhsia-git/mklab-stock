/*
 * etf-screener.js — Screener「ETF 篩選」分頁（類型、條件、策略模板、成份股）
 *
 * ETF 沒有 PE／PB／EPS／ROE／ROA，條件改用規模、費用、價格、配息、報酬、技術面與成份股。
 * 規則同個股分頁：條件留空＝不限；條件啟用時，缺值一律不通過。
 * 報酬欄為價格漲跌（不含配息），取自 data/stocks.json。
 * 評分、等級、排名取自 data/{tw,us}-etf/summary/*-etf-score.json（含息，由 compute_etf_score.py 產生），
 * 前端只顯示與篩選，不重算。
 */
(function (global) {
  'use strict';

  const CAT_OPTIONS = [
    ['market_cap','被動市值型'], ['active_cap','主動市值型'], ['dividend_high','高股息型'], ['theme','主題型'], ['tech','科技半導體'], ['global','全球型'],
    ['active','主動型'], ['bond','債券型'], ['leveraged','槓桿型'], ['inverse','反向型'], ['fx','外幣型'],
  ];
  const CAT_LABELS = Object.fromEntries(CAT_OPTIONS);

  // 條件欄位清單在 filter-fields.js（頁面欄位也由它產生）；值一律為字串，'' 或 'any' ＝不限
  const DEFS = global.MKLAB.filterFields.LISTS.etf;
  const FIELDS = DEFS.map(f => f.id);
  const SELECT_DEFAULTS = Object.fromEntries(DEFS.filter(f => f.options).map(f => [f.id, f.value || 'any']));

  // 模板內容在 strategy-templates.js
  const TEMPLATES = global.MKLAB.strategyTemplates.byId('etf');

  function defaultValues(){
    return Object.fromEntries(FIELDS.map(id => [id, SELECT_DEFAULTS[id] || '']));
  }

  // 沒有總分的原因（不以 0 分或最低級代替）
  const SCORE_NOTES = { insufficient:'資料不足', stale:'行情過期', price_gap:'價格待查', not_scored:'不評分' };
  const SCORE_PARTS = ['score_trend', 'score_momentum', 'score_liquidity', 'score_stability', 'ret_tr_1y', 'mdd_1y', 'vol_20d'];

  function scoreMap(doc){
    return Object.fromEntries(((doc && doc.etfs) || []).map(x => [x.sym, x]));
  }

  // 評分檔的一列 → 表格欄位；rank_key／grade_key 只供排序（大者佳）
  function scoreFields(s){
    if (!s) return { etf_score:null, etf_grade:null, etf_rank:null, group_size:null, grade_key:null, rank_key:null, score_note:null };
    return {
      etf_score: s.score, etf_grade: s.grade, etf_rank: s.rank, group_size: s.group_size,
      grade_key: s.grade ? 'EDCBA'.indexOf(s.grade) + 1 : null,
      rank_key: s.rank != null ? -s.rank : null,
      score_note: SCORE_NOTES[s.status] || null,
      score_trend: s.score_trend, score_momentum: s.score_momentum,
      score_liquidity: s.score_liquidity, score_stability: s.score_stability,
      ret_tr_1y: s.ret_250d, mdd_1y: s.mdd_1y, vol_20d: s.vol_20d,
    };
  }

  // 等級條件 'A'／'B'／'C' 表示「該級以上」
  function passScore(r, grade, min){
    if (grade && grade !== 'any' && !(r.etf_grade && r.etf_grade <= grade)) return false;
    const n = parseFloat(min);
    return !Number.isFinite(n) || (r.etf_score != null && r.etf_score >= n);
  }

  // 美股 ETF：info 為 MKLAB.data.usEtfs() 的結果（名稱、價格、費用、配息），分數與類別取自評分檔
  function buildUsRows(info, doc){
    const live = Object.fromEntries(((info && info.etfs) || []).map(x => [x.sym, x]));
    return ((doc && doc.etfs) || []).map(s => {
      const x = live[s.sym] || {};
      return Object.assign({ sym: s.sym, name: s.name, asset_class: s.asset_class,
        price: x.price, expense_ratio: x.expense_ratio, yield: x.yield,
        ma50: s.ma50, ma200: s.ma200, rsi14: s.rsi14 }, scoreFields(s));
    });
  }

  function passUs(r, values){
    const q = String(values.q || '').trim().toUpperCase();
    if (values.cls && values.cls !== 'any' && r.asset_class !== values.cls) return false;
    if (!passScore(r, values.grade, values.score)) return false;
    const rsi = parseFloat(values.rsi);
    if (Number.isFinite(rsi) && !(r.rsi14 != null && r.rsi14 >= rsi)) return false;
    // bull＝50MA 高於 200MA；其餘為現價站上該均線。啟用條件時缺值不通過
    if (values.ma === 'bull' && !(r.ma50 != null && r.ma200 != null && r.ma50 > r.ma200)) return false;
    if ((values.ma === 'ma50' || values.ma === 'ma200') && !(r.price != null && r[values.ma] != null && r.price >= r[values.ma])) return false;
    return !q || String(r.sym).toUpperCase().includes(q) || String(r.name || '').toUpperCase().includes(q);
  }

  // 官方配息頻率寫法不一（月配／月配息），統一成五類；其餘視為未分類
  function normFreq(v){
    const s = String(v || '');
    if (s.startsWith('不配息')) return '不配息';
    if (s.startsWith('半年')) return '半年配';
    if (s.startsWith('月')) return '月配';
    if (s.startsWith('季')) return '季配';
    if (s.startsWith('年')) return '年配';
    return null;
  }

  function shortIssuer(v){
    return String(v || '').replace(/(證券投資信託|投信)(股份有限公司)?$/, '') || null;
  }

  function top10Weight(items){
    const w = (items || []).map(x => x[2]).filter(x => typeof x === 'number').sort((a, b) => b - a).slice(0, 10);
    return w.length ? Number(w.reduce((a, b) => a + b, 0).toFixed(2)) : null;
  }

  // 成份股查詢：代號完全相同優先，否則以名稱包含比對；回傳符合者中最大的權重，查無回傳 null
  function holdingWeight(items, query){
    const q = String(query || '').trim().toUpperCase();
    if (!q || !items) return null;
    let hit = items.filter(x => String(x[0]).toUpperCase() === q);
    if (!hit.length) hit = items.filter(x => String(x[1] || '').toUpperCase().includes(q));
    const w = hit.map(x => x[2]).filter(x => typeof x === 'number');
    return w.length ? Math.max(...w) : null;
  }

  // 上市滿 n 年：上市日不晚於「今天往前 n 年」
  function listedYears(date, today, years){
    if (!date) return false;
    const limit = new Date(today.getTime());
    limit.setFullYear(limit.getFullYear() - Math.floor(years));
    limit.setMonth(limit.getMonth() - Math.round((years % 1) * 12));
    return new Date(date + 'T00:00:00') <= limit;
  }

  function pass(r, cats, values, today){
    const v = Object.assign(defaultValues(), values);
    const n = id => { const x = parseFloat(v[id]); return Number.isFinite(x) ? x : null; };
    const atLeast = (id, val, scale) => n(id) == null || (val != null && val >= n(id) * (scale || 1));
    if (cats && cats.length && !(r.categories || []).some(c => cats.includes(c))) return false;
    if (!passScore(r, v.e_grade, v.e_score)) return false;
    if (n('e_fee') != null){
      // 官方未寫明級距算法者只有範圍，取上限比較，避免低估費用
      const fee = r.total_fee != null ? r.total_fee : (r.total_fee_range ? r.total_fee_range[1] : null);
      if (fee == null || fee > n('e_fee')) return false;
    }
    if (!atLeast('e_aum', r.net_assets_100m)) return false;
    if (!atLeast('e_val', r.avg_value_1m, 100)) return false;       // 輸入億元，資料為百萬元
    if (!atLeast('e_ben', r.beneficiaries, 10000)) return false;    // 輸入萬人
    if (n('e_prem') != null && (r.premium_discount_pct == null || Math.abs(r.premium_discount_pct) > n('e_prem'))) return false;
    if (n('e_age') != null && !listedYears(r.listing_date, today || new Date(), n('e_age'))) return false;
    if (!atLeast('e_div', r.div)) return false;
    if (v.e_freq !== 'any' && r.freq !== v.e_freq) return false;
    if (!atLeast('e_perf', r[v.e_period])) return false;
    if (!atLeast('e_rsi', r.rsi14)) return false;
    if (v.e_ma !== 'any' && (r.price == null || r[v.e_ma] == null || r.price < r[v.e_ma])) return false;
    if (v.e_kd !== 'any'){
      if (r.k_value == null || r.d_value == null) return false;
      if (v.e_kd === 'above' && !(r.k_value > r.d_value)) return false;
      if (v.e_kd === 'low' && !(r.k_value <= 20)) return false;
      if (v.e_kd === 'high' && !(r.k_value >= 80)) return false;
    }
    if (v.e_pos !== 'any'){
      if (r.pos52w_level == null) return false;
      if (v.e_pos === 'low' ? r.pos52w_level > 2 : r.pos52w_level < 4) return false;
    }
    if (String(v.e_hold).trim()){
      const w = holdingWeight(r.items, v.e_hold);
      if (w == null || (n('e_holdw') != null && w < n('e_holdw'))) return false;
    }
    if (n('e_top10') != null && (r.top10_weight == null || r.top10_weight > n('e_top10'))) return false;
    if (v.e_issuer !== 'any' && r.issuer_short !== v.e_issuer) return false;
    return true;
  }

  // 啟用中的條件要加顯示哪些欄位（基本欄位以外），讓使用者看得到為何符合
  function extraCols(values){
    const v = Object.assign(defaultValues(), values);
    const on = id => String(v[id]).trim() !== '' && v[id] !== 'any';
    const cols = [];
    if (on('e_val')) cols.push('avg_value_1m');
    if (on('e_ben')) cols.push('beneficiaries');
    if (on('e_freq')) cols.push('dist_freq');
    if (on('e_perf')) cols.push(v.e_period === 'chg_1y' ? 'chg1y' : v.e_period);
    if (on('e_rsi')) cols.push('rsi14');
    if (on('e_ma')) cols.push(v.e_ma);
    if (on('e_kd')) cols.push('k_value', 'd_value');
    if (on('e_pos')) cols.push('pos52');
    if (on('e_hold')) cols.push('hold_weight');
    if (on('e_top10')) cols.push('top10_weight');
    if (on('e_issuer')) cols.push('issuer');
    return cols;
  }

  // ===== 以下為頁面互動 =====
  const HOLD_KEY = 'mklab.screener.etf.holdings';
  let all = [];               // 合併各資料檔後的 ETF 清單（已排除 U 尾）
  let cats = new Set();       // 勾選的分類（空集合＝不限）
  let table = null;
  let showHoldings = false;
  let load = null, ready = false;
  let market = 'tw', showParts = false, usAsOf = '', twAsOf = '';
  let usAll = [], usTable = null, usLoad = null, usReady = false;
  try { showHoldings = localStorage.getItem(HOLD_KEY) === '1'; } catch (e) {}

  const $ = id => document.getElementById(id);
  function readValues(){
    const out = defaultValues();
    FIELDS.forEach(id => { const el = $(id); if (el) out[id] = el.value; });
    return out;
  }

  function holdingsText(items){
    if (!items || !items.length) return '-';
    return items.slice(0, 10).map(([c, n, w]) => c + ' ' + n + ' ' + (w == null ? '-' : w + '%')).join(' · ');
  }
  function toggleHoldings(on){
    showHoldings = !!on;
    try { localStorage.setItem(HOLD_KEY, on ? '1' : '0'); } catch (e) {}
    apply();
  }

  function toggleParts(on){
    showParts = !!on;
    ['etfShowParts','usShowParts'].forEach(id => { if ($(id)) $(id).checked = showParts; });
    if (market === 'us') applyUs(); else apply();
  }

  function updateTable(current, cols, rows){
    // 欄位沒變就不重建表頭
    if (current.cols.map(c => c.id).join() !== cols.join()) current.setCols(cols);
    current.setRows(rows);
  }

  function usValues(){
    const val = id => ($(id) || { value:'' }).value;
    return { cls: val('us_cls'), grade: val('us_grade'), score: val('us_score'), rsi: val('us_rsi'), ma: val('us_ma'), q: val('usEtfSearch') };
  }

  function refreshChips(){
    if (global.MKLAB.filterBar) global.MKLAB.filterBar.refresh();
  }

  function applyUs(){
    refreshChips();
    if (!usReady) return;
    const values = usValues();
    const rows = usAll.filter(r => passUs(r, values));
    let cols = global.MKLAB.TABLE_VIEWS.usEtfScrTable.cols;
    if (String(values.rsi).trim()) cols = cols.concat('rsi14');
    if (showParts) cols = cols.concat(SCORE_PARTS.filter(c => !cols.includes(c)));
    if ($('usEtfScrCount')) $('usEtfScrCount').textContent = `符合：${rows.length} / ${usAll.length} 檔　${usAsOf}`;
    if (usTable) updateTable(usTable, cols, rows);
    else usTable = global.MKLAB.DataTable('usEtfScrTable', { cols, rows });
  }

  async function loadUs(){
    try {
      const [info, doc] = await Promise.all([
        global.MKLAB.data.usEtfs().catch(() => null),
        global.MKLAB.data.json('us-etf/summary/us-etf-score'),
      ]);
      usAll = buildUsRows(info, doc);
      usAsOf = asOfText(doc, 'US');
      usReady = true;
      applyUs();
    } catch (e) {
      console.warn('[screener] 美股 ETF 評分載入失敗:', e);
      usLoad = null;
      if ($('usEtfScrCount')) $('usEtfScrCount').textContent = '資料載入失敗，請再點一次美股 ETF';
    }
  }

  function asOfText(doc, key){
    const d = doc && doc.meta && doc.meta.as_of && doc.meta.as_of[key];
    return d ? `評分資料日 ${d}` : '';
  }

  function setMarket(next, btn){
    market = next === 'us' ? 'us' : 'tw';
    if (btn && btn.parentNode) btn.parentNode.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === btn));
    if ($('etfTwPane')) $('etfTwPane').style.display = market === 'tw' ? '' : 'none';
    if ($('etfUsPane')) $('etfUsPane').style.display = market === 'us' ? '' : 'none';
    activate();
  }

  function renderCats(){
    const el = $('etfCatChecks');
    if (!el) return;
    el.innerHTML = CAT_OPTIONS.map(([k, label]) =>
      `<label><input type="checkbox" value="${k}" ${cats.has(k) ? 'checked' : ''} onchange="MKLAB_ETF.toggleCat('${k}', this.checked)"> ${label}</label>`
    ).join('');
  }
  function toggleCat(k, on){
    if (on) cats.add(k); else cats.delete(k);
    apply();
  }

  function template(name){
    const t = TEMPLATES[name];
    if (!t) return;
    const values = Object.assign(defaultValues(), t.values);
    FIELDS.forEach(id => { const el = $(id); if (el) el.value = values[id]; });
    if (name === 'blank' && $('etfSearch')) $('etfSearch').value = '';
    cats = new Set(t.cats);
    renderCats();
    apply();
  }

  function apply(){
    refreshChips();
    if (!ready) return;
    const q = ($('etfSearch') || { value:'' }).value.trim().toUpperCase();
    const values = readValues(), picked = [...cats], today = new Date();
    let rows = all.filter(r => pass(r, picked, values, today));
    if (q){
      rows = rows.filter(r =>
        (r.sym || '').toUpperCase().includes(q) ||
        (r.name || '').toUpperCase().includes(q) ||
        (r.categories || []).some(c => (CAT_LABELS[c] || '').toUpperCase().includes(q) || c.toUpperCase().includes(q)));
    }
    let cols = global.MKLAB.TABLE_VIEWS.etfScrTable.cols.concat(extraCols(values));
    if (showParts) cols = cols.concat(SCORE_PARTS);
    if (showHoldings) cols = cols.concat(['holdings10']);
    rows = rows.map(r => Object.assign({}, r,
      { hold_weight: holdingWeight(r.items, values.e_hold) },
      showHoldings ? { holdings10: holdingsText(r.items) } : null));
    const countEl = $('etfScrCount');
    if (countEl) countEl.textContent = `符合：${rows.length} / ${all.length} 檔${twAsOf ? '　' + twAsOf : ''}`;
    if (table) updateTable(table, cols, rows);
    else table = global.MKLAB.DataTable('etfScrTable', { cols, rows });
  }

  // docs: { meta, cls, stocks, holdings, nav, yields, fees, score }（各資料檔原始內容，選用者可為 null）
  function buildRows(docs){
    const yieldMap = (docs.yields && docs.yields.yields) || {};
    const feeMap = (docs.fees && docs.fees.funds) || {};
    const holdMap = (docs.holdings && docs.holdings.holdings) || {};
    const navMap = (docs.nav && docs.nav.navs) || {};
    const scores = scoreMap(docs.score);
    const catMap = {};
    ((docs.cls && docs.cls.etfs) || []).forEach(c => { catMap[c.sym] = c.categories || []; });
    const priceMap = {};
    ((docs.stocks && docs.stocks.stocks) || []).forEach(s => { priceMap[s.sym] = s; });
    // 只保留權威分類清單內的 ETF（已排除 U 尾）
    return ((docs.meta && docs.meta.etfs) || []).filter(m => catMap[m.sym]).map(m => {
      const live = priceMap[m.sym] || {};
      const items = (holdMap[m.sym] && holdMap[m.sym].items) || null;
      const y = yieldMap[m.sym] || {};
      const freq = normFreq(m.distribution_frequency);
      return Object.assign({}, m, global.MKLAB.etfFee(feeMap[m.sym]), {  // 費率只讀 tw-etf-fees.json
        price: live.price, chg: live.chg,
        chg_1m: live.chg_1m, chg_3m: live.chg_3m, ytd: live.ytd, chg_1y: live.chg_1y,
        rsi14: live.rsi14, ma5: live.ma5, ma10: live.ma10, ma30: live.ma30,
        k_value: live.kd_k, d_value: live.kd_d, pos52w_level: live.pos52w_level,
        div: y.dividend_yield_pct != null ? y.dividend_yield_pct : null,
        premium_discount_pct: navMap[m.sym] ? navMap[m.sym].premium_discount_pct : null,
        freq, dist_freq: freq, issuer_short: shortIssuer(m.issuer),
        items, top10_weight: top10Weight(items),
        categories: catMap[m.sym],
      }, scoreFields(scores[m.sym]));
    });
  }

  function renderIssuers(){
    const el = $('e_issuer');
    if (!el) return;
    const keep = el.value;
    const names = [...new Set(all.map(r => r.issuer_short).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-Hant'));
    el.innerHTML = '<option value="any">不限</option>' + names.map(n => `<option value="${n}">${n}</option>`).join('');
    el.value = names.includes(keep) ? keep : 'any';
  }

  async function loadData(){
    try {
      const [meta, cls, stocks, holdings, nav, yields, fees, score] = await Promise.all([
        global.MKLAB.data.json('etf-meta'),
        global.MKLAB.data.json('etf-classified'),
        global.MKLAB.data.json('stocks').catch(() => null),
        global.MKLAB.data.json('etf-holdings').catch(() => null),
        global.MKLAB.data.json('etf-nav').catch(() => null),
        global.MKLAB.data.json('etf-yield').catch(() => null),
        global.MKLAB.data.json('tw-etf-fees').catch(() => null),
        global.MKLAB.data.json('tw-etf/summary/tw-etf-score').catch(() => null),
      ]);
      all = buildRows({ meta, cls, stocks, holdings, nav, yields, fees, score });
      twAsOf = score ? asOfText(score, 'TW') : '評分資料載入失敗';
      // 還原上次的成份股顯示設定（預設不顯示；未勾選時表格不會有該欄位）
      if ($('etfShowHoldings')) $('etfShowHoldings').checked = showHoldings;
      ready = true;
      renderCats();
      renderIssuers();
      apply();
    } catch (e) {
      console.warn('[screener] ETF 篩選載入失敗:', e);
      load = null; // 下次點分頁時重試
      if ($('etfScrCount')) $('etfScrCount').textContent = '資料載入失敗，請再點一次分頁';
    }
  }

  // ETF 資料（壓縮後約 420 KB）等使用者第一次點「ETF 篩選」分頁才下載
  function activate(){
    if (market === 'us'){
      if (usReady) { applyUs(); return; }
      if ($('usEtfScrCount')) $('usEtfScrCount').textContent = '資料載入中…';
      if (!usLoad) usLoad = loadUs();
      return;
    }
    if (ready) { apply(); return; }
    if ($('etfScrCount')) $('etfScrCount').textContent = '資料載入中…';
    if (!load) load = loadData();
  }

  global.MKLAB_ETF = { activate, apply, applyUs, setMarket, template, toggleCat, toggleHoldings, toggleParts };
  if (typeof module !== 'undefined' && module.exports){
    module.exports = { TEMPLATES, FIELDS, defaultValues, normFreq, shortIssuer, top10Weight, holdingWeight, pass, extraCols, buildRows, buildUsRows, passUs };
  }
})(window);

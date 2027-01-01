// JS 測試合併檔（PR-13）：fundamentals 前端函式與估值模組，各區段以 IIFE 隔離。
// 執行：node tests/test_js.js   （任一子測試 assert 失敗即非零退出）


// ═══ 原檔：test_breadth.js ═══
(function () {
// P0-5 市場寬度測試：node tests/test_breadth.js
// 直接從 assets/js/mklab-core.js（共用 BreadthPanel）抽出 BUCKETS 與 validStocks 執行，不改動頁面。
const fs = require('fs'), path = require('path'), assert = require('assert');
const { loadScript, makeDocument } = require('./_js');
const CORE = loadScript('assets/js/mklab-core.js').exports;   // PR-14：直接引入，不再以正規表示式抽取
const BUCKETS = CORE.BreadthPanel._test.BUCKETS;
const validStocks = CORE.BreadthPanel._test.validStocks;

const results = [];
function t(name, fn) { try { fn(); results.push(['PASS', name]); } catch (e) { results.push(['FAIL', name + ' :: ' + e.message]); } }

t('分布區間：每個漲跌幅（含邊界）恰好落在一個區間，不重疊、不遺漏', () => {
  const samples = [-100, -7.0001, -7, -6.99, -3, -2.99, -1, -0.5, 0, 0.5, 1, 2.99, 3, 6.99, 7, 9.9, 10.5];
  for (const v of samples) {
    const hits = BUCKETS.filter(b => b.test(v)).length;
    assert.strictEqual(hits, 1, `值 ${v} 落在 ${hits} 個區間`);
  }
});

t('分布區間加總 = 有效行情檔數（上漲+下跌+平盤）', () => {
  const stocks = [
    { security_type: 'stock', chg: 1.2 }, { security_type: 'stock', chg: -0.5 }, { security_type: 'stock', chg: 0 },
    { security_type: 'stock', chg: -8 }, { security_type: 'stock', chg: 7.5 },
    { security_type: 'stock', chg: null }, { security_type: 'etf', chg: 1 }, { security_type: 'other', chg: -2 },
  ];
  const valid = validStocks(stocks);
  const total = BUCKETS.reduce((s, b) => s + valid.filter(r => b.test(r.chg)).length, 0);
  const up = valid.filter(r => r.chg > 0).length, down = valid.filter(r => r.chg < 0).length, flat = valid.filter(r => r.chg === 0).length;
  assert.strictEqual(valid.length, 5);
  assert.strictEqual(total, valid.length);
  assert.strictEqual(up + down + flat, valid.length);
});

t('validStocks 排除 ETF、其他證券與 chg=null（不補 0、不當平盤）', () => {
  const stocks = [
    { security_type: 'stock', chg: null }, { security_type: 'etf', chg: 0.4 }, { security_type: 'other', chg: 0 },
    { security_type: 'stock', chg: 0 }, { security_type: 'unverified', chg: 3 },
  ];
  const v = validStocks(stocks);
  assert.deepStrictEqual(v.map(r => r.security_type + ':' + r.chg), ['stock:0']);
});

// 共用 BreadthPanel.render 煙霧測試（用假 DOM；確認 Industry / Breadth 兩頁共用的面板能完整渲染且數字自洽）
{
  const els = {};
  const BreadthPanel = loadScript('assets/js/mklab-core.js', { document: makeDocument(els) }).exports.BreadthPanel;
  t('BreadthPanel.render：摘要／分布／產業表／說明列都有輸出，且有效行情 = 上漲+下跌+平盤', () => {
    BreadthPanel.render([
      { security_type: 'stock', chg: 1.2, ind: 'A' }, { security_type: 'stock', chg: -2, ind: 'A' },
      { security_type: 'stock', chg: 0, ind: 'B' }, { security_type: 'stock', chg: null, ind: 'B' },
      { security_type: 'etf', chg: 3, ind: 'A' }, { security_type: 'other', chg: 9, ind: 'A' },
    ], '2026-11-03');
    assert(els.breadthSummary.innerHTML.includes('上漲家數') && els.histWrap.innerHTML.includes('breadth-bar-row'));
    assert(els.indBreadthTable.innerHTML.includes('<td>A</td><td>1</td><td>2</td><td>2</td>'), els.indBreadthTable.innerHTML);
    assert(els.breadthMeta.textContent.includes('有效行情 3 檔') && els.breadthMeta.textContent.includes('排除無行情 1 檔'), els.breadthMeta.textContent);
  });
}

const fail = results.filter(r => r[0] === 'FAIL');
results.forEach(r => console.log(r[0], r[1]));
t('均線卡片：天數不足或區間有缺口時不計算均線', () => {
  const { average, render } = require('../assets/js/index-cards.js');
  const day = i => new Date(Date.UTC(2026, 0, 1) + i * 864e5).toISOString().slice(0, 10);
  const rows = Array.from({ length: 30 }, (_, i) => ({ date: day(i), close: i + 1 }));
  assert.strictEqual(average(rows, 20), 20.5);
  assert.strictEqual(average(rows, 180), null, '天數不足');
  assert.strictEqual(average(rows.filter((r, i) => i !== 25), 20, rows.map(r => r.date)), null, '缺一個應有的交易日');
  const gap = rows.map((r, i) => (i < 25 ? r : { ...r, date: day(i + 60) }));
  assert.strictEqual(average(gap, 20), null, '中間空白兩個月');
  const el = {};
  render(el, 'tx', []);
  assert(el.innerHTML.includes('暫不提供'));
});

console.log(`\n合計 ${results.length} 項，PASS ${results.length - fail.length}，FAIL ${fail.length}`);
process.exitCode = Math.max(process.exitCode || 0, (fail.length ? 1 : 0) ? 1 : 0);
})();

// ═══ 原檔：test_portfolio_units.js ═══
(function () {
// P0-4 持股單位與估值測試：node tests/test_portfolio_units.js
// 以 vm 沙箱直接引入 mklab-core.js 的 Portfolio（PR-14），以 localStorage mock 驗證。
const assert = require('assert');
const { loadScript } = require('./_js');
// PR-14：直接引入 Portfolio 相關函式（不再以字串索引截取原始碼）
function load(storage) {
  const localStorage = {
    _d: storage || {},
    getItem(k) { return Object.prototype.hasOwnProperty.call(this._d, k) ? this._d[k] : null; },
    setItem(k, v) { this._d[k] = String(v); },
  };
  const m = loadScript('assets/js/mklab-core.js', { localStorage }).exports;
  return { Portfolio: m.Portfolio, PORTFOLIO_KEY: m.PORTFOLIO_KEY, _migrateV1: m._migrateV1, ls: localStorage };
}

const results = [];
function t(name, fn) {
  try { fn(); results.push(['PASS', name]); }
  catch (e) { results.push(['FAIL', name + ' :: ' + e.message]); }
}

t('1 張 → 1000 股', () => {
  const { Portfolio } = load({});
  assert.strictEqual(Portfolio.lotsToShares(1), 1000);
  assert.strictEqual(Portfolio.sharesToLots(1000), 1);
});
t('10 張 → 10000 股', () => {
  const { Portfolio } = load({});
  assert.strictEqual(Portfolio.lotsToShares(10), 10000);
});
t('0.5 張（零股）→ 500 股', () => {
  const { Portfolio } = load({});
  assert.strictEqual(Portfolio.lotsToShares(0.5), 500);
});
t('1 張 2330 @ 900、現價 1000 → 市值 1,000,000、成本 900,000、損益 100,000、報酬 11.11%', () => {
  const { Portfolio } = load({});
  const v = Portfolio.valuation({ shares: 1000, cost: 900 }, 1000);
  assert.strictEqual(v.mktVal, 1000000);
  assert.strictEqual(v.costTotal, 900000);
  assert.strictEqual(v.pnl, 100000);
  assert.ok(Math.abs(v.pnlPct - 11.111) < 0.01);
});
t('10 張 0050 @ 150、現價 140 → 市值 1,400,000、成本 1,500,000、損益 -100,000、報酬 -6.67%', () => {
  const { Portfolio } = load({});
  const v = Portfolio.valuation({ shares: 10000, cost: 150 }, 140);
  assert.strictEqual(v.mktVal, 1400000);
  assert.strictEqual(v.costTotal, 1500000);
  assert.strictEqual(v.pnl, -100000);
  assert.ok(Math.abs(v.pnlPct + 6.667) < 0.01);
});
t('無行情 → 市值/損益/報酬為 null（不補 0）', () => {
  const { Portfolio } = load({});
  const v = Portfolio.valuation({ shares: 1000, cost: 900 }, null);
  assert.strictEqual(v.mktVal, null); assert.strictEqual(v.pnl, null); assert.strictEqual(v.pnlPct, null);
  assert.strictEqual(v.costTotal, 900000);
});
t('同股加權平均：1 張 @100 + 2 張 @130 → 3000 股 @ 120', () => {
  const { Portfolio, ls } = load({});
  Portfolio.add('2330', 1000, 100);
  Portfolio.add('2330', 2000, 130);
  const list = Portfolio.getAll();
  assert.strictEqual(list.length, 1);
  assert.strictEqual(list[0].shares, 3000);
  assert.ok(Math.abs(list[0].cost - 120) < 1e-9);
});
t('舊版 v1（張數）遷移為股數：v1 shares=10 → v2 shares=10000，v1 原始資料保留', () => {
  const v1 = JSON.stringify([{ sym: '0050', shares: 10, cost: 150, note: '' }]);
  const { Portfolio, ls, PORTFOLIO_KEY } = load({ mk_portfolio_v1: v1 });
  const list = Portfolio.getAll();
  assert.strictEqual(list[0].shares, 10000);
  assert.strictEqual(list[0].cost, 150);
  assert.strictEqual(ls._d.mk_portfolio_v1, v1, 'v1 不得被刪除');
  assert.ok(ls._d[PORTFOLIO_KEY], '應寫入 v2');
});
t('遷移只做一次：v2 已存在時不再依 v1 覆寫（不重複 ×1000）', () => {
  const v1 = JSON.stringify([{ sym: '0050', shares: 10, cost: 150 }]);
  const v2 = JSON.stringify([{ sym: '0050', shares: 10000, cost: 150, note: '' }]);
  const { Portfolio } = load({ mk_portfolio_v1: v1, mk_portfolio_v2: v2 });
  assert.strictEqual(Portfolio.getAll()[0].shares, 10000);
  assert.strictEqual(Portfolio.getAll()[0].shares, 10000);
});
t('無效輸入（0 股、負數、成本 0）不寫入', () => {
  const { Portfolio } = load({});
  Portfolio.add('2330', 0, 100); Portfolio.add('2330', -1000, 100); Portfolio.add('2330', 1000, 0);
  assert.strictEqual(Portfolio.getAll().length, 0);
});
t('remove 只移除指定代號', () => {
  const { Portfolio } = load({});
  Portfolio.add('2330', 1000, 100); Portfolio.add('0050', 1000, 150);
  Portfolio.remove('2330');
  // vm 沙箱的陣列來自另一個 realm，先轉為本 realm 的純資料再比較（PR-14）
  assert.deepStrictEqual(JSON.parse(JSON.stringify(Portfolio.getAll().map(h => h.sym))), ['0050']);
});

const fail = results.filter(r => r[0] === 'FAIL');
results.forEach(r => console.log(r[0], r[1]));
console.log(`\n合計 ${results.length} 項，PASS ${results.length - fail.length}，FAIL ${fail.length}`);
process.exitCode = Math.max(process.exitCode || 0, (fail.length ? 1 : 0) ? 1 : 0);
})();

// ═══ 原檔：test_screener_cols.js ═══
(function () {
// Screener 欄位勾選器：從頁面抽出邏輯，用假 localStorage/document 驗證（不需要瀏覽器）
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-screener.html'), 'utf8');
const core = fs.readFileSync(path.join(__dirname, '..', 'assets', 'js', 'mklab-core.js'), 'utf8');
const index = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const s = html.indexOf('// ===== 顯示欄位勾選器 ====='), e = html.indexOf('  let resTable=null;');
assert(s > 0 && e > s, '找不到欄位勾選器區塊');
const { PERIOD_COLS, TABLE_VIEWS } = require('./_js').loadScript('assets/js/table-views.js').exports;
const results = [];
const t = (n, f) => { try { f(); results.push(['PASS', n]); } catch (x) { results.push(['FAIL', n + '：' + x.message]); } };
function load(stored) {
  const store = stored ? { 'mklab.screener.cols.v2': JSON.stringify(stored) } : {};
  const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  const api = new Function('localStorage', 'document', 'MKLAB', html.slice(s, e) +
    '\nreturn {visibleCols, colPickPreset: (k)=>{colSel = k===\'all\'?COL_ALL.slice():k===\'none\'?[]:COL_DEFAULT.slice();saveColSel();}, COL_ALL, COL_DEFAULT, setSel:(v)=>{colSel=v;saveColSel();}};')(localStorage, {}, { TABLE_VIEWS });
  return { api, store };
}
t('預設：代號、名稱固定在前，且含 5D/20D/60D/120D/180D/YTD/1Y 新規範', () => {
  const v = load().api.visibleCols();
  assert.deepStrictEqual(v.slice(0, 2), ['sym', 'name']);
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'ytd', 'chg1y'].forEach(c => assert(v.includes(c), c));
  ['chg_1m', 'chg_3m', 'chg_6m', 'chg_1y'].forEach(c => assert(!v.includes(c), c + ' 舊期間不應預設顯示'));
});
t('連續配息暫不開放：不在預設、不在可選清單，但欄位定義與資料欄位仍保留', () => {
  const { api } = load();
  assert(!api.visibleCols().includes('div_streak') && !api.COL_ALL.includes('div_streak'));
  assert(core.includes('div_streak: {') && html.includes('div_streak_years:s.div_streak_years'));
  assert(html.includes('const OPEN_DIV_STREAK = false;'));
});
t('2 年漲跌幅預寫但暫不開放：不在預設與可選清單，欄位定義、資料欄位與開關都在', () => {
  const { api } = load();
  assert(!api.visibleCols().includes('chg_2y') && !api.COL_ALL.includes('chg_2y'));
  assert(core.includes('chg_2y: {') && html.includes('chg_2y:s.chg_2y') && html.includes('const OPEN_CHG_2Y = false;'));
});
t('舊的 localStorage 即使含 div_streak 也會被濾掉（不會誤開）', () => {
  assert(!load(['price', 'div_streak']).api.visibleCols().includes('div_streak'));
});
t('勾選結果會存到 localStorage 並可還原；順序依固定欄序，不受勾選順序影響', () => {
  const { api, store } = load();
  api.setSel(['roe', 'price']);
  assert.deepStrictEqual(api.visibleCols(), ['sym', 'name', 'price', 'roe']);
  assert.deepStrictEqual(JSON.parse(store['mklab.screener.cols.v2']), ['roe', 'price']);
  assert.deepStrictEqual(load(JSON.parse(store['mklab.screener.cols.v2'])).api.visibleCols(), ['sym', 'name', 'price', 'roe']);
});
t('全不選只剩代號、名稱；全選涵蓋所有可選欄位', () => {
  const { api } = load();
  api.colPickPreset('none'); assert.deepStrictEqual(api.visibleCols(), ['sym', 'name']);
  api.colPickPreset('all'); assert.strictEqual(api.visibleCols().length, api.COL_ALL.length + 2);
});
t('所有可選欄位都在 COLUMNS 登錄（否則 DataTable 會拋錯）', () => {
  const api = load().api;
  api.COL_ALL.forEach(id => assert(new RegExp('\\n\\s+' + id + '\\s*:\\s*\\{').test(core), id + ' 未登錄'));
});
// ── Phase 4（Ivan）：前端欄位切換一致性（industry 交易日欄／美股 YTD／compare.html w1 保護）──
const industry = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-industry.html'), 'utf8');
const screener = html;
const views = fs.readFileSync(path.join(__dirname, '..', 'assets', 'js', 'table-views.js'), 'utf8');
const us = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-us.html'), 'utf8');
const compare = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-compare.html'), 'utf8');

// PR-14：直接讀取 COLUMNS 登錄表（取代正規表示式比對原始碼）
const { COLUMNS } = require('./_js').loadScript('assets/js/mklab-core.js').exports;

t('COLUMNS 登錄 chg_120d（120D 交易日欄，label 一致）', () => {
  assert(COLUMNS.chg_120d, 'COLUMNS 缺 chg_120d');
  assert.strictEqual(COLUMNS.chg_120d.label, '120D', 'chg_120d label 必須為 120D');
});

t('COLUMNS 不登錄重複欄位：同一欄的舊代號不得加回', () => {
  // 右邊是現行代號；美股 YTD 由 US 頁轉成 ytd
  const old = { chg_pct: 'chg', close: 'price', rsi: 'rsi14', rsi_14: 'rsi14', chg_ytd: 'ytd', w1: 'chg_5d', m1: 'chg_1m', m3: 'chg_3m', m6: 'chg_6m', y1: 'chg_1y' };
  Object.entries(old).forEach(([o, now]) => { assert(!COLUMNS[o], o + ' 應使用 ' + now); assert(COLUMNS[now], now + ' 未登錄'); });
  assert.strictEqual(COLUMNS.ytd.label, 'YTD');
});
t('industry 成分股表含 chg_120d（5D/20D/60D/120D/180D 完整交易日家族）', () => {
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d'].forEach(c => assert(TABLE_VIEWS.indDetailTable.cols.includes(c), c));
});

t('industry 產業主表與熱力圖切換交易日欄位（不再顯示 w1/m1/m3/m6/y1 舊欄）', () => {
  const perf = TABLE_VIEWS.indPerfTable.cols;
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d'].forEach(c => assert(perf.includes(c), c));
  assert(perf.includes('chg1y'), 'chg1y（顯示 1Y，key 映射 chg_1y）');
  ['w1', 'm1', 'm3', 'm6', 'y1'].forEach(c => assert(!perf.includes(c), '舊欄 ' + c + ' 仍在 perfTable'));
  const heat = industry.match(/const HEAT_COLS\s*=\s*\[[^\]]*\]/);
  assert(heat, '找不到 HEAT_COLS');
  assert(heat[0].includes("chg_120d") && heat[0].includes("chg_180d"), 'HEAT_COLS 未含交易日欄');
  assert(!heat[0].includes("key: 'w1'"), 'HEAT_COLS 仍有 w1');
});

t('industry 資料映射帶交易日欄位（data map 來源為 industry.json 同名欄）', () => {
  const map = industry.match(/data = d\.industry\.map\(\(x, i\) => \(\{[\s\S]*?\}\)\);/);
  assert(map, '找不到 data map');
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'chg_1y'].forEach(c => assert(map[0].includes(c + ': x.' + c), c));
  assert(!/\bw1: x\.w1\b/.test(map[0]), 'map 仍取 w1（應已切換）');
});

t('US 頁股票與 ETF 表：YTD、52 週位階由共用列轉換補上', () => {
  assert(us.includes('ytd: r.chg_ytd ?? null'), 'YTD 映射缺 chg_ytd');
  assert.strictEqual((us.match(/\.map\(toRow\)/g) || []).length, 2, '股票與 ETF 應共用 toRow');
  assert.strictEqual(COLUMNS.pos52.key, 'pos52w_level', '52 週位階需對應資料欄才能排序');
});

t('compare.html 前 N 大：合計權重正確，只排除現金與期貨，不誤刪個股', () => {
  const pick = re => { const m = compare.match(re); assert(m, '找不到 ' + re); return m[0]; };
  const fns = pick(/const NOISE = .*;/) + pick(/const FUT_MONTH = .*;/) + pick(/function holdKey\([\s\S]*?\n  }/) + pick(/function isNoise\([\s\S]*?\n  }|function isNoise\(.*}/) + pick(/function topNWeight\([\s\S]*?\n  }/);
  const [isNoise, topNWeight, holdKey] = new Function(fns + '; return [isNoise, topNWeight, holdKey];')();
  for (const [c, n] of [['TXN.US', 'TEXAS INSTRUMENTS INC'], ['VRTX', 'VERTEX'], ['STX US', '希捷'], ['LRE LN', 'Lancashire Holdings Ltd']]) {
    assert(!isNoise(c, n), c + ' 是個股');
  }
  for (const [c, n] of [['TX', '台股期貨'], ['202611FTX6', '台指'], ['C_NTD', 'CASH'], ['202611WTX', '115/11台股期貨'],
    ['SFCZ6F', '2026/12富時中國A50指數'], ['X', '小型那斯達克100指數 2027/03']]) {
    assert(isNoise(c, n), c + ' 不是個股');
  }
  assert(topNWeight({ items: [{ c: 'A', w: 10 }, { c: 'B', w: 5 }, { c: 'C', w: null }, { c: 'D', w: 1 }] }, 3) === 15, '合計權重');
  assert(!isNoise('912810UG1', 'US TREASURY N/B 4.625% 02/15/2055'), '債券到期日不是期貨月份');
  assert.deepStrictEqual(['AAPL', 'AAPL US', 'AAPL.US', 'AAPL UW', '6857 JT', '6857.JP', '9101', '9101 JP', '2330'].map(holdKey),
    ['AAPL', 'AAPL', 'AAPL', 'AAPL', '6857 JP', '6857 JP', '9101', '9101 JP', '2330'], '海外代號統一，且不與台股代號相撞');
});
t('管理中心持股卡：另列基準日在 10 天內的檔數', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-status.html'), 'utf8').match(/function datedHoldings\([\s\S]*?\n }/);
  assert(src, '找不到 datedHoldings');
  const datedHoldings = new Function('fmt', src[0] + '; return datedHoldings;')(String);
  const today = new Date().toISOString().slice(0, 10);
  assert.strictEqual(datedHoldings({ holdings: { a: { asof: today }, b: { asof: '2020-01-01' }, c: {} } }), ' · 已存 3 檔中 1 檔基準日在 10 天內');
  assert.strictEqual(datedHoldings(undefined), '');
});
t('compare.html 的 w1（ETF 持股變動欄）完全未受影響', () => {
  // compare.html 的 w1 是持股比較的「期初權重」（h1[c].w → w1），與漲跌幅無關
  assert(compare.includes('w1: h1[c].w, w2: h2[c].w'), 'compare.html w1 語意（期初持股權重）');
  assert(compare.includes('x.w1.toFixed(2)'), 'compare.html w1 顯示（權重對比）');
  // 本次前端欄位切換不得觸碰 compare.html
  assert(!compare.includes('chg_120d'), 'compare.html 不應被加入交易日漲跌欄');
});

t('漲跌家族口徑註解無「日曆天」過時說明殘留（1Y/3Y=250/750 交易日）', () => {
  // Phase 2 起 1Y/3Y 已切交易日口徑——頁面/COLUMNS 註解不得再寫「1Y/3Y 為日曆天」
  for (const [name, src] of [['industry.html', industry], ['mklab-core.js', core], ['table-views.js', views]]) {
    assert(!/1Y\/3Y[^\n]*日曆天/.test(src), name + ' 殘留「1Y/3Y 為日曆天」過時註解');
    assert(!/1Y\s*=\s*365/.test(src), name + ' 殘留「1Y=365」過時說明');
  }
  assert(/1Y=250、3Y=750/.test(core), 'COLUMNS 註解應含「1Y=250、3Y=750」交易日說明');
  assert(/1Y=250、3Y=750 筆有效收盤/.test(views), 'table-views 註解應含「1Y=250、3Y=750 筆有效收盤」');
});

t('Screener rows map all seven unified periods from stocks.json', () => {
  ['chg_5d','chg_20d','chg_60d','chg_120d','chg_180d','ytd','chg_1y'].forEach(c => assert(screener.includes(c + ':s.' + c), c));
  assert(screener.includes("const COL_KEY = 'mklab.screener.cols.v2';"), 'Screener 欄位偏好版本需升級，讓舊使用者套用新預設');
});

t('首頁三張表與 US 頁兩張表共用同一組期間欄位', () => {
  assert.strictEqual(PERIOD_COLS.join(), 'chg,chg_5d,chg_20d,chg_60d,chg_120d,chg_180d,ytd,chg1y,pos52');
  PERIOD_COLS.forEach(c => assert(COLUMNS[c], c + ' 未登錄'));
  ['dailyPicks', 'cap10', 'etf10', 'usStockTable', 'usEtfTable'].forEach(id => {
    // ETF 表在名稱後多一欄「自選」按鈕，期間欄位從漲跌% 起算
    const at = TABLE_VIEWS[id].cols.indexOf('chg');
    assert.strictEqual(TABLE_VIEWS[id].cols.slice(at, at + PERIOD_COLS.length).join(), PERIOD_COLS.join(), id + ' 未使用共用期間欄位');
  });
  assert(index.includes('ytd: live.ytd') && index.includes('chg_180d: live.chg_180d'), '首頁 ETF live row map 缺少期間欄位');
});

t('每張表格的顯示設定都有效：欄位已登錄且不重複、預設排序欄在表內可排序', () => {
  Object.entries(TABLE_VIEWS).forEach(([id, v]) => {
    v.cols.forEach(c => assert(COLUMNS[c], id + ' 使用未登錄欄位 ' + c));
    assert.strictEqual(new Set(v.cols).size, v.cols.length, id + ' 欄位重複');
    if (v.defaultSort) assert(v.cols.includes(v.defaultSort) && COLUMNS[v.defaultSort].sortable, id + ' 預設排序欄無效');
  });
});

t('頁面上每張 DataTable 都登錄在 table-views.js，且頁面不自行寫死欄位', () => {
  const root = path.join(__dirname, '..'), used = new Set();
  fs.readdirSync(root).filter(f => f.endsWith('.html')).concat('assets/js/screener-dcf.js', 'assets/js/etf-screener.js', 'assets/js/daily-picks.js').forEach(f => {
    const src = fs.readFileSync(path.join(root, f), 'utf8');
    for (const m of src.matchAll(/MKLAB\.DataTable\('(\w+)'/g)) used.add(m[1]);
    assert(!/\bcols\s*:\s*\[/.test(src), f + ' 仍寫死 cols');
  });
  assert.deepStrictEqual([...used].sort(), Object.keys(TABLE_VIEWS).sort());
});

const fail = results.filter(r => r[0] === 'FAIL');
results.forEach(r => console.log(r[0], r[1]));
console.log(`\n合計 ${results.length} 項，PASS ${results.length - fail.length}，FAIL ${fail.length}`);
process.exitCode = Math.max(process.exitCode || 0, (fail.length ? 1 : 0) ? 1 : 0);
})();

// ═══ 原檔：test_screener_dcf.js ═══
(function () {
// Screener「DCF 估值」分頁邏輯的煙霧測試（假 DOM＋假資料，不連網）：node tests/test_screener_dcf.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const root = path.join(__dirname, '..');

// ---- 假 DOM（只實作本頁用到的 API） ----
class El {
  constructor(tag, id) {
    this.tagName = tag; this.id = id || ''; this.value = ''; this._t = '';
    this.children = []; this.className = ''; this.title = ''; this.style = {
      setProperty(k, v) { this[k] = v; },
    };
    this.dataset = {};
    this.classList = {
      _s: new Set(),
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      toggle(c, on) { if (on) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); },
    };
  }
  set textContent(v) { this._t = String(v); if (v === '') this.children = []; }
  get textContent() { return this._t; }
  get childNodes() { return this.children; }
  appendChild(c) { this.children.push(c); return c; }
  addEventListener() {}
  setAttribute(k, v) { this[k] = v; }
  closest() { return null; }
  querySelector() { return null; }
}
const els = {};
const document = {
  getElementById(id) { return els[id] || (els[id] = new El('div', id)); },
  createElement(tag) { return new El(tag); },
  createElementNS(ns, tag) { return new El(tag); },
  createTextNode(t) { return { textContent: t }; },
  querySelectorAll() { return []; },
};

// ---- 假資料 ----
const fixtures = {
  'stocks': { stocks: [
    { sym: '2330', name: '台積電', security_type: 'stock', price: 2100, pe: 21.29, pb: 7.78, eps: 98.66, div: 0.67, ind: '半導體業', shares: 25932370067, source: 'TWSE' },
    { sym: '2454', name: '聯發科', security_type: 'stock', price: 1500, pe: 20, pb: 5, eps: 75, div: 2.7, ind: '半導體業', shares: 1588000000, source: 'TWSE' },
    { sym: '2317', name: '鴻海', security_type: 'stock', price: 200, pe: 15, pb: 2, eps: 13.3, div: 3, ind: '其他電子業', shares: 13000000000, source: 'TWSE' },
    { sym: '1101', name: '台泥', security_type: 'stock', price: 40, pe: null, pb: 1.2, eps: -0.5, div: 3.75, ind: '水泥工業', shares: 5000000000, source: 'TWSE' },
    { sym: '0050', name: '元大台灣50', security_type: 'etf', price: 60, pe: null, pb: null, eps: null, ind: null, source: 'TWSE' },
  ] },
  // 真實結構：美股資料只有市值(market_cap)與 EPS，沒有 shares/fcf/debt/cash
  'us/us-stocks': { stocks: [
    { sym: 'AAPL', name: 'Apple', price: 342.56, pe: 38.1, pb: 44.4, eps: 8.98, div: 0.32, industry: 'Consumer Electronics', sector: 'Technology', market_cap: 4978144444416 },
    { sym: 'MSFT', name: 'Microsoft', price: 523.88, pe: 27.3, pb: 8.3, eps: 19.16, div: 0.75, industry: 'Software', sector: 'Technology', market_cap: 3890000000000 },
    { sym: 'NVDA', name: 'NVIDIA', price: 166.19, pe: 21, pb: 17, eps: 7.91, div: 0.02, industry: 'Semiconductors', sector: 'Technology', market_cap: 4058000000000 },
  ] },
};

// ---- 假 MKLAB ----
const tables = {};
const exportCalls = [], registered = {};
const MKLAB = {
  data: { json: (name) => Promise.resolve(fixtures[name]), usStocks: () => Promise.resolve(fixtures['us/us-stocks']),
    usStockFilings: () => Promise.resolve(new Map([['AAPL', [
      { report_date: '2026-09-26', fiscal_period: 'FY', currency: 'USD', operating_cash_flow: 145097e6, capex: 9041e6 },
    ]]])) },
  DataTable(id, opts) { tables[id] = { id, cols: opts.cols, rows: opts.rows, page: 1, pageSize: 10, render() {}, setRows(r) { this.rows = r; this.page = 1; } }; return tables[id]; },
  TABLE_VIEWS: require('./_js').loadScript('assets/js/table-views.js').exports.TABLE_VIEWS,
  exportCSV(rows, cols, opts) { exportCalls.push({ rows, cols, opts }); },
  registerExport(label, fn) { registered[label] = fn; },
};

// ---- 載入被測模組 ----
const valSrc = fs.readFileSync(path.join(root, 'assets/js/valuation.js'), 'utf8');
const dcfSrc = fs.readFileSync(path.join(root, 'assets/js/screener-dcf.js'), 'utf8');
const store = {};
const win = { MKLAB, localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } } };
const V = (new Function('window', 'globalThis', valSrc + '\nreturn window.MKLAB_VAL;'))(win, {});
win.MKLAB_VAL = V;
new Function('window', 'document', 'MKLAB', dcfSrc)(win, document, MKLAB);
const DCF = win.MKLAB_DCF;
assert.ok(DCF, 'MKLAB_DCF 未載入');

const tick = () => new Promise(r => setTimeout(r, 0));
const el = id => document.getElementById(id);
let pass = 0, fail = 0;
async function t(name, fn) {
  try { await fn(); pass++; console.log('PASS  ' + name); }
  catch (e) { fail++; console.log('FAIL  ' + name + '\n      ' + e.message); }
}
const find = (node, cls) => node.children.find(c => c.className === cls);

(async () => {
  el('dvYield').value = '5';
  el('dvG').value = '8'; el('dvGT').value = '2'; el('dvWacc').value = '9';

  await t('啟動後估值表只含台股一般股（4 檔，ETF 排除），並計算出參考價', async () => {
    DCF.activate(); await tick(); await tick();
    assert.ok(tables.dvTable, '表格未建立');
    assert.strictEqual(tables.dvTable.rows.length, 4);
    const r = tables.dvTable.rows.find(x => x.sym === '2330');
    assert.ok(r.val_ref > 0 && isFinite(r.val_ref));
    assert.ok(/符合 4 \/ 4/.test(el('dvCount').textContent), el('dvCount').textContent);
  });

  await t('估值表：EPS 為負的 1101 不產生 Graham 與 PE 合理價', async () => {
    const r = tables.dvTable.rows.find(x => x.sym === '1101');
    assert.strictEqual(r.val_graham, null);
    assert.strictEqual(r.val_pe, null);
  });

  await t('選取台股：股數（百萬）與股價帶入；現金流留空並提示手動輸入', async () => {
    DCF.selectStock('2330'); await tick();
    assert.ok(Math.abs(parseFloat(el('dvShares').value) - 25932.370067) < 0.01);
    assert.strictEqual(el('dvPrice').value, '2100');
    assert.strictEqual(el('dvFcf').value, '');
    assert.ok(/依財報輸入/.test(el('dvFcfHint').textContent));
  });

  await t('個股細節：五種方法長條圖（4 種合理價 + 綜合參考價）', async () => {
    const bars = el('dvBars');
    assert.strictEqual(bars.children.length, 5);
    assert.ok(/綜合參考價/.test(bars.children[4].children[0].textContent));
  });

  await t('DCF 試算：輸入現金流後顯示每股價值、EV 組成、5 年長條圖、敏感度表', async () => {
    el('dvNetDebt').value = '0';
    el('dvFcf').value = '1500000';
    DCF.calc();
    const res = el('dvResult');
    const flat = (n) => [n].concat(...(n.children || []).map(flat));
    const all = flat(res).concat(flat(el('dvKpis')));
    assert.ok(all.some(c => c.className === 'dv-big'), '缺少每股價值');
    assert.ok(all.some(c => c.className === 'dv-stack'), '缺少企業價值組成條');
    const chart = el('dvChart');
    assert.ok(chart.children.some(c => c.tagName === 'svg'), '缺少長條圖');
    const svg = chart.children.find(c => c.tagName === 'svg');
    assert.strictEqual(svg.children.filter(c => c.tagName === 'text' && /第 \d 年/.test(c.textContent)).length, 5, '應有 5 個年度標籤');
    const table = el('dvSens').children.find(c => c.tagName === 'table');
    assert.strictEqual(table.children.length, 6, '表頭 + 5 列 WACC');
  });

  await t('DCF 試算：極端假設（折現率 30%、永續 29%）會顯示提醒', async () => {
    el('dvNetDebt').value = '0';
    el('dvWacc').value = '30'; el('dvGT').value = '29';
    DCF.calc();
    const warn = el('dvWarn');
    assert.ok(warn.children.length >= 1, '應有提醒');
    el('dvWacc').value = '9'; el('dvGT').value = '2';
    DCF.calc();
    assert.strictEqual(el('dvWarn').children.length, 0, '合理假設不應有提醒');
  });

  await t('折現率 ≤ 永續成長率：顯示原因而不輸出數字', async () => {
    el('dvWacc').value = '2'; el('dvGT').value = '3';
    DCF.calc();
    assert.ok(/無法計算/.test(el('dvResult').children.find(c => c.className === 'dv-hint is-error').textContent));
    el('dvWacc').value = '9'; el('dvGT').value = '2';
  });

  await t('參考價上漲篩選：≥ 0 只留正值；清空後恢復', async () => {
    el('dvMinUpside').value = '0';
    DCF.applyVal();
    const rows = tables.dvTable.rows;
    assert.ok(rows.every(r => r.val_upside != null && r.val_upside >= 0));
    assert.ok(/參考價上漲 ≥ 0%/.test(el('dvCount').textContent));
    el('dvMinUpside').value = '';
    DCF.applyVal();
    assert.strictEqual(tables.dvTable.rows.length, 4);
  });

  await t('參數記憶：只記假設參數，不記個股資料', async () => {
    el('dvG').value = '12';
    DCF.calc();
    const saved = JSON.parse(store['mklab.screener.dcf.params']);
    assert.strictEqual(saved.g, 12);
    assert.ok(!('fcf' in saved) && !('shares' in saved));
  });

  await t('切換市場不覆蓋使用者的假設參數', async () => {
    el('dvG').value = '12';
    DCF.setMarket('us', {}); await tick(); await tick();
    assert.strictEqual(el('dvG').value, '12');
    assert.strictEqual(JSON.parse(store['mklab.screener.dcf.params']).g, 12);
    DCF.setMarket('tw', {}); await tick(); await tick();
  });

  await t('恢復預設參數會回到預設值並寫入記憶', async () => {
    el('dvG').value = '20';
    DCF.resetCalc();
    assert.strictEqual(el('dvG').value, '8');
    assert.strictEqual(JSON.parse(store['mklab.screener.dcf.params']).g, 8);
  });

  await t('美股：一般股不可被當成 ETF 擋下；缺 SEC 財報時提示自行輸入', async () => {
    DCF.setMarket('us', {}); await tick(); await tick();
    assert.strictEqual(tables.dvTable.rows.length, 3);
    await DCF.selectStock('NVDA');
    assert.strictEqual(el('dvFcf').value, '');
    assert.ok(/缺少自由現金流/.test(el('dvFcfHint').textContent));
    assert.ok(el('dvAdv').open, '缺資料時應展開進階參數');
    assert.ok(!/模型不適用/.test(el('dvResult').children.map(c => c.textContent).join()));
  });

  await t('美股：股數由市值/股價回推；自由現金流由 SEC 財報帶入', async () => {
    await DCF.selectStock('AAPL');
    assert.ok(Math.abs(parseFloat(el('dvShares').value) - 14533.0) < 1, el('dvShares').value);
    assert.strictEqual(el('dvFcf').value, '136056');
    assert.ok(/SEC/.test(el('dvFcfHint').textContent));
    assert.strictEqual(el('dvNetDebt').value, '');
  });

  await t('近四季 FCF = 年報 + 本期累計 − 去年同期累計', async () => {
    const q = (report_date, fiscal_period, operating_cash_flow, capex) => ({ report_date, fiscal_period, currency: 'USD', operating_cash_flow, capex });
    const f = V.ttmFcf([q('2025-09-30', 'Q1', 45, 19), q('2026-06-30', 'FY', 182, 115), q('2026-09-30', 'Q1', 58, 39)]);
    assert.deepStrictEqual([f.fcf, f.basis], [60, 'TTM']);
  });

  await t('情境按鈕套用整組假設；反向 DCF 可還原成長率', async () => {
    DCF.setScenario('high');
    assert.deepStrictEqual(['dvG', 'dvGT', 'dvWacc'].map(i => el(i).value), ['12', '2.5', '8']);
    DCF.setScenario('base');
    const p = { fcf0: 100, g: 7, gT: 2, wacc: 9, shares: 10, netDebt: 0 };
    assert.ok(Math.abs(V.impliedGrowth(p, V.dcf(p).perShare) - 7) < 0.001);
  });

  await t('美股：選單(datalist)載入美股股票清單', async () => {
    const dl = el('dvList');
    const syms = dl.children.map(o => o.value);
    assert.deepStrictEqual(syms, ['AAPL', 'MSFT', 'NVDA'], JSON.stringify(syms));
  });

  await t('切換市場：單位與說明文字隨市場改變', async () => {
    DCF.setMarket('us', {}); await tick(); await tick();
    assert.strictEqual(el('dvFcfCur').textContent, 'US$');
    assert.strictEqual(el('dvNetDebtCur').textContent, 'US$');
    assert.ok(/美股/.test(el('dvIntro').textContent), el('dvIntro').textContent);
    DCF.setMarket('tw', {}); await tick(); await tick();
    assert.strictEqual(el('dvFcfCur').textContent, 'NT$');
    assert.ok(/台股/.test(el('dvIntro').textContent), el('dvIntro').textContent);
  });

  await t('匯出：估值表 CSV 註冊到設定抽屜，並輸出目前篩選結果', async () => {
    DCF.setMarket('us', {}); await tick(); await tick();
    assert.ok(registered['匯出 DCF 估值表 CSV（目前分頁）'], '未註冊匯出');
    DCF.applyVal();
    exportCalls.length = 0;
    registered['匯出 DCF 估值表 CSV（目前分頁）']();
    assert.strictEqual(exportCalls.length, 1);
    assert.strictEqual(exportCalls[0].rows.length, 3);
    assert.ok(exportCalls[0].cols.includes('val_ref') && exportCalls[0].cols.includes('val_note'));
    assert.ok(/^mklab-dcf-valuation-/.test(exportCalls[0].opts.filename));
  });

  await t('翻頁：精簡翻頁顯示「第 x / y 頁」，上一頁／下一頁依頁數停用', async () => {
    DCF.setMarket('tw', {}); await tick(); await tick();
    const pager = el('dvPager');
    assert.ok(/第 1 \/ 1 頁/.test(pager.children[1].textContent), pager.children[1].textContent);
    assert.ok(pager.children.length === 3, '應只有上一頁、頁次、下一頁三個元素');
    assert.strictEqual(pager.children[0].disabled, true);
  });

  await t('找不到代號時在標題顯示提示', async () => {
    DCF.selectStock('XXXX');
    assert.ok(/找不到/.test(el('dvName').textContent));
  });

  console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
  if (fail) process.exitCode = Math.max(process.exitCode || 0, (1) ? 1 : 0);
})();
})();

// ═══ 原檔：test_data_client_cache.js ═══
(function () {
// P0 效率修正迴歸測試：node tests/test_data_client_cache.js
//
// 鎖住 assets/js/data-client.js 的兩件事，避免下一次 ZIP 覆蓋時被改回去：
//   ① 進行中的請求要共用同一個 Promise（同一頁不可對同一個檔重複抓）
//   ② fetch 必須用 cache:'no-cache'（不可用 'no-store' 關掉瀏覽器快取）
//
// 做法：把 data-client.js 的原始碼用 new Function 載進沙箱，注入假的 window 與 fetch，
// 直接觀察 fetch 被呼叫幾次、帶了什麼參數。不改動任何頁面。
const fs = require('fs'), path = require('path'), assert = require('assert');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'assets', 'js', 'data-client.js'), 'utf8');

/** 建立沙箱：回傳 { win, calls, setFetch } — calls 記錄每次 fetch 的 url 與 options */
function makeEnv(handler, now) {
  const calls = [];
  const win = {};
  let current = handler;
  const fetchStub = function (url, opts) {
    calls.push({ url, opts });
    return current(url, opts);
  };
  // jsData 內部用 new Function(text) 執行動態載入的 .js，那個函式活在「真正的全域」裡，
  // 看不到這裡的參數 window → 測試時要把假 window 掛上全域，否則掛全域的斷言會失敗。
  globalThis.window = win;
  // now：固定目前時間，用來測試跨月
  const FakeDate = now ? class extends Date { constructor(...a) { super(...(a.length ? a : [now])); } static now() { return now; } } : Date;
  // 重試前的等待直接略過（排到下一輪事件迴圈），重試次數與順序不變
  new Function('window', 'fetch', 'console', 'Date', 'setTimeout', SRC)(
    win, fetchStub, { warn() {}, log() {}, error() {} }, FakeDate, fn => setImmediate(fn)
  );
  return {
    win, calls,
    setFetch(fn) { current = fn; },
  };
}

/** 標準的成功回應（body 可自訂） */
function ok(body) {
  return Promise.resolve({
    ok: true, status: 200,
    text: () => Promise.resolve(typeof body === 'string' ? body : JSON.stringify(body)),
  });
}

const results = [];
async function t(name, fn) {
  try { await fn(); results.push(['PASS', name]); }
  catch (e) { results.push(['FAIL', name + ' :: ' + (e && e.message ? e.message : e)]); }
}

(async () => {

  await t('併發呼叫同一個檔：只發出 1 次請求（原本會抓 3 次）', async () => {
    let release;
    const gate = new Promise(r => { release = r; });
    const env = makeEnv(() => gate.then(() => ok({ meta: {}, stocks: [] })));
    const p1 = env.win.MKLAB.data.json('etf-meta');
    const p2 = env.win.MKLAB.data.json('etf-meta');
    const p3 = env.win.MKLAB.data.json('etf-meta');
    assert.strictEqual(env.calls.length, 1, `在回應前就發了 ${env.calls.length} 次請求`);
    release();
    await Promise.all([p1, p2, p3]);
    assert.strictEqual(env.calls.length, 1, `總共發了 ${env.calls.length} 次請求`);
  });

  await t('併發呼叫拿到同一份資料（不是各拿到一份拷貝）', async () => {
    const env = makeEnv(() => ok({ meta: { as_of: '2026-11-06' }, stocks: [{ sym: '2330' }] }));
    const [a, b] = await Promise.all([env.win.MKLAB.data.json('stocks'), env.win.MKLAB.data.json('stocks')]);
    assert.strictEqual(a, b, '兩次呼叫不是同一個物件');
    assert.strictEqual(a.meta.as_of, '2026-11-06');
  });

  await t('fetch 必須用 cache:"no-cache"，不可用 "no-store"（關掉瀏覽器快取）', async () => {
    const env = makeEnv(() => ok({}));
    await env.win.MKLAB.data.json('indices');
    assert.strictEqual(env.calls.length, 1);
    const opts = env.calls[0].opts || {};
    assert.strictEqual(opts.cache, 'no-cache', `cache 目前是 ${JSON.stringify(opts.cache)}`);
    assert.notStrictEqual(opts.cache, 'no-store', 'no-store 會讓每次換頁都重下整個檔');
  });

  await t('路徑要用相對的 data/ 前綴（配合 <base href>，不可變絕對路徑）', async () => {
    const env = makeEnv(() => ok({}));
    await env.win.MKLAB.data.json('etf-meta');
    assert.strictEqual(env.calls[0].url, 'data/etf-meta.json', `實際 url=${env.calls[0].url}`);
    await env.win.MKLAB.data.json('digest/digest-2026-11');
    assert.strictEqual(env.calls[1].url, 'data/digest/digest-2026-11.json');
  });

  await t('已快取後再呼叫：不再發出請求', async () => {
    const env = makeEnv(() => ok({ meta: {}, stocks: [] }));
    await env.win.MKLAB.data.json('etf-meta');
    await env.win.MKLAB.data.json('etf-meta');
    await env.win.MKLAB.data.json('etf-meta');
    assert.strictEqual(env.calls.length, 1, `重複呼叫後累計 ${env.calls.length} 次請求`);
  });

  await t('失敗後 _inflight 要被清掉：隔一次呼叫要能重試成功（不可永久卡住）', async () => {
    let n = 0;
    const env = makeEnv(() => {
      n++;
      if (n === 1) return Promise.resolve({ ok: false, status: 500, text: () => Promise.resolve('') });
      return ok({ meta: {}, stocks: [{ sym: '2330' }] });
    });
    const d = await env.win.MKLAB.data.json('stocks');   // 內建重試會自己救回來
    assert.strictEqual(d.stocks.length, 1);
    assert.ok(env.calls.length >= 2, `重試沒有發生（只有 ${env.calls.length} 次請求）`);
    // 重試成功後應已進快取
    const before = env.calls.length;
    await env.win.MKLAB.data.json('stocks');
    assert.strictEqual(env.calls.length, before, '重試成功後沒有進快取');
  });

  await t('clearCache 之後會重新抓（除錯用行為不可壞掉）', async () => {
    const env = makeEnv(() => ok({ meta: {}, stocks: [{ sym: '2330' }] }));
    await env.win.MKLAB.data.json('etf-meta');
    env.win.MKLAB.data.clearCache();
    await env.win.MKLAB.data.json('etf-meta');
    assert.strictEqual(env.calls.length, 2, `clearCache 後只發了 ${env.calls.length} 次請求`);
  });

  await t('台股總表由兩份 summary 合併（市值大到小），不讀 stocks.json', async () => {
    const env = makeEnv(url => ok(url.includes('tw-etf')
      ? { meta: { as_of: '2026-12-29' }, items: [{ sym: '0050', market_cap: 5 }] }
      : { meta: { as_of: '2026-12-29' }, items: [{ sym: '1101', market_cap: 1 }, { sym: '2330', market_cap: 9 }] }));
    const [d, rows] = await Promise.all([env.win.MKLAB.data.json('stocks'), env.win.MKLAB.data.stocks()]);
    assert.deepStrictEqual(rows.map(r => r.sym), ['2330', '0050', '1101']);
    assert.deepStrictEqual([d.meta.as_of, d.meta.count, env.calls.length], ['2026-12-29', 3, 2]);
  });

  await t('summary 缺任一份或日期不同時改讀舊 stocks.json', async () => {
    for (const etf of [null, { meta: { as_of: '2026-12-28' }, items: [{ sym: '0050' }] }]) {
      const env = makeEnv(url => {
        if (url === 'data/stocks.json') return ok({ meta: { as_of: '2026-12-29' }, stocks: [{ sym: 'OLD' }] });
        if (url.includes('tw-etf')) return etf ? ok(etf) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
        return ok({ meta: { as_of: '2026-12-29' }, items: [{ sym: '2330' }] });
      });
      const d = await env.win.MKLAB.data.json('stocks');
      assert.strictEqual(d.stocks[0].sym, 'OLD');
    }
  });

  await t('stocks.json 必須「原樣通過」：前端不得改寫 roe / roa / eps', async () => {
    // 這條是防止有人把 data-client.js 裡那段已移除的死碼（曾寫 if (name === 'stocks')）
    // 「修好」成 if (name === 'stocks.json') 而重新啟用——那會改掉 66 檔的 roa。
    // 財報欄位的官方值優先規則由管線擁有（import_official_fundamentals.py），前端只負責呈現。
    const rows0 = [
      { sym: '2330', roe: 31.7, roa: 20.1, eps: 40.0, roe_off: 39.77, roa_off: 27.3, eps_off: 98.66 },
      { sym: '6789', roe: 12.0, roa: 5.5, eps: 3.2, roe_off: 12.0, roa_off: 7.1, eps_off: 3.2 },
      { sym: '2882', roe: 11.54, roa: 0.75, eps: null, roe_off: null, roa_off: null, eps_off: null },
    ];
    const env = makeEnv(() => ok({ meta: {}, stocks: JSON.parse(JSON.stringify(rows0)) }));
    const rows = await env.win.MKLAB.data.stocks();
    assert.strictEqual(rows[0].roe, 31.7, '前端不可把 roe 換成 roe_off（管線已決定要顯示哪個）');
    assert.strictEqual(rows[1].roa, 5.5, '前端不可把 roa 換成 roa_off（實測有 66 檔兩者不同）');
    assert.strictEqual(rows[0].eps, 40.0, '前端不可改寫 eps');
    assert.strictEqual(rows[2].roe, 11.54, '前端不可清掉 roe');
    assert.deepStrictEqual(rows, rows0, 'stocks 陣列被前端改寫了');
  });

  await t('jsData 讀 .js 檔要回原始文字、不當 JSON 解析', async () => {
    const env = makeEnv(() => ok('window.TWII_KDATA=[1,2,3];'));
    const s = await env.win.MKLAB.data.jsData('twii_kdata.js', 'TWII_KDATA');
    assert.strictEqual(env.calls[0].url, 'data/twii_kdata.js', `實際 url=${env.calls[0].url}`);
    assert.ok(env.win.TWII_KDATA !== undefined, 'jsData 應執行 .js 並掛上全域');
  });


  // ---------- data-client.js：indices() 新月份檔優先 + fallback ----------

  await t('indices()：三個新月份檔皆可用時，優先使用新資料', async () => {
    const gmBody = {
      meta: { data_domain: 'global-market', data_category: 'indices', month: '2026-12', record_count: 3 },
      indices: [
        { code: '^TWII', name: '加權', close: 100, chg_pct: 1 },
        { code: '^GSPC', name: 'S&P 500', close: 200, chg_pct: 2 },
      ],
      unavailable_indices: [{ code: '^HSTECH', name: '恆生科技', status: 'unavailable' }],
    };
    const intlIdxBody = {
      meta: { data_domain: 'international-market', data_category: 'indices', month: '2026-12', record_count: 2 },
      indices: [
        { code: '^HSTECH', name: '恆生科技', close: null, chg_pct: null },
        { code: '^N225', name: '日經', close: 300, chg_pct: 3 },
      ],
    };
    const intlEtfBody = {
      meta: { data_domain: 'international-market', data_category: 'etfs', month: '2026-12', record_count: 1 },
      etfs: [{ code: '510300.SS', name: '華夏300', close: 4 }],
    };
    const oldBody = {
      meta: { index_count: 5, etf_count: 3, macro_count: 2 },
      indices: [
        { code: '^TWII', name: '加權(舊)', close: 999 },
        { code: '000001.SS', name: '上證(舊)', close: 888 },
      ],
      etfs: [
        { code: '510300.SS', name: '華夏300(舊)', close: 3 },
        { code: '0050.TW', name: '元大50(舊)', close: 5 },
      ],
      macro: { vix: 20 },
    };

    const handler = (url, opts) => {
      if (url.includes('global-market-indices')) return ok(gmBody);
      if (url.includes('international-indices')) return ok(intlIdxBody);
      if (url.includes('international-etfs')) return ok(intlEtfBody);
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const env = makeEnv(handler);
    const data = await env.win.MKLAB.data.indices();

    const codes = data.indices.map(i => i.code || i.yf);
    assert.ok(codes.includes('^TWII'), '應包含 ^TWII（來自 global-market 新檔）');
    assert.ok(codes.includes('^N225'), '應包含 ^N225（來自 international-indices 新檔）');
    assert.ok(codes.includes('^HSTECH'), '應包含 ^HSTECH（來自 international-indices，不重複於 global-market）');
    assert.ok(!codes.includes('000001.SS'), '不應包含舊檔的 000001.SS');
    const twii = data.indices.find(i => (i.code || i.yf) === '^TWII');
    assert.strictEqual(twii.close, 100, '^TWII 應採新資料 close=100');
    const etfCodes = data.etfs.map(e => e.code || e.yf);
    assert.ok(etfCodes.includes('510300.SS'), '應包含 510300.SS（新國際 ETF）');
    assert.ok(etfCodes.includes('0050.TW'), '應包含 0050.TW（舊非國際 ETF 保留）');
    const hsia300 = data.etfs.find(e => (e.code || e.yf) === '510300.SS');
    assert.strictEqual(hsia300.close, 4, '510300.SS 應採新資料 close=4');
    assert.strictEqual(data.macro.vix, 20, 'macro 應來自舊 indices.json');
    assert.strictEqual(data._source, 'new-monthly', '應標記為新月份檔來源');
    assert.ok(Array.isArray(data.unavailable_indices), '應保留 unavailable_indices');
    assert.strictEqual(data.unavailable_indices[0].code, '^HSTECH', 'unavailable_indices 應含 ^HSTECH');
  });

  await t('indices()：任一新月份檔失敗時，全部 fallback 到舊 indices.json', async () => {
    const oldBody = {
      meta: { index_count: 2, etf_count: 1, macro_count: 1 },
      indices: [{ code: '^TWII', name: '加權', close: 100 }],
      etfs: [{ code: '0050.TW', name: '元大50', close: 5 }],
      macro: { vix: 20 },
    };
    let failAt = null;
    const handler = (url, opts) => {
      if (failAt && url.includes(failAt)) return Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    failAt = 'global-market-indices';
    const env = makeEnv(handler);
    const data = await env.win.MKLAB.data.indices();
    assert.strictEqual(data._source, 'fallback', 'fallback 時應標記為舊檔來源');
    assert.strictEqual(data.indices.length, 1, '應回傳舊檔的 indices');
    assert.strictEqual(data.indices[0].code, '^TWII', '應回傳舊檔的 ^TWII');
    assert.strictEqual(data.macro.vix, 20, '應回傳舊檔的 macro');

    failAt = 'international-indices';
    const env2 = makeEnv(handler);
    const data2 = await env2.win.MKLAB.data.indices();
    assert.strictEqual(data2.indices[0].code, '^TWII', '國際指數失敗時也應 fallback');

    failAt = 'international-etfs';
    const env3 = makeEnv(handler);
    const data3 = await env3.win.MKLAB.data.indices();
    assert.strictEqual(data3.indices[0].code, '^TWII', '國際 ETF 失敗時也應 fallback');
  });

  // ---------- data-client.js：P1／P2 月檔逐日累積 ----------

  await t('indices()／macro()：逐日累積取最新一天，alternatives 併入，缺檔時逐項備援', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const day = d => `${month}-${d}`;
    const meta = category => ({ data_domain: 'global-market', data_category: category, month });
    const files = {
      [`data/global-market/indices/global-market-indices-${month}.json`]: { meta: meta('indices'), indices: [{ yf: '^TWII', close: 2, as_of: day('02') }, { yf: '^TWII', close: 1, as_of: day('01') }] },
      [`data/international-market/indices/international-indices-${month}.json`]: { meta: {}, indices: [{ code: '^HSI', close: 3, as_of: day('01') }, { code: '^HSI', close: 4, as_of: day('02') }] },
      [`data/international-market/etfs/international-etfs-${month}.json`]: { meta: {}, etfs: [{ code: '2800.HK', close: 5, as_of: day('01') }, { code: '2800.HK', close: 6, as_of: day('02') }] },
      [`data/global-market/macro/global-market-macro-${month}.json`]: { meta: meta('macro'), macro: { usd_twd: { value: 33 }, gold: { value: 1 } } },
      [`data/global-market/alternatives/global-market-alternatives-${month}.json`]: { meta: meta('alternatives'), alternatives: { gold: { value: 2 } } },
      'data/indices.json': { indices: [], etfs: [], macro: { usd_twd: { value: 0 }, gold: { value: 0 }, vix: { value: 9 } } },
    };
    const env = without => makeEnv(url => {
      const hit = Object.keys(files).find(k => url.includes(k) && k !== without);
      return hit ? ok(files[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }).win.MKLAB.data;

    const data = await env().indices();
    assert.strictEqual(data._source, 'new-monthly');
    assert.deepStrictEqual(Array.from(data.indices, i => [i.yf, i.close]), [['^HSI', 4], ['^TWII', 2]], '每檔一列、取最新日期，並補上首頁比對用的 yf');
    assert.deepStrictEqual(Array.from(data.etfs, e => [e.yf, e.close]), [['2800.HK', 6]]);

    const macro = await env().macro();
    assert.strictEqual(macro.gold.value, 2, '已搬到 alternatives 的指標不可採 macro 的舊值');
    assert.strictEqual(macro._source, 'new-monthly');
    const partial = await env(`data/global-market/alternatives/global-market-alternatives-${month}.json`).macro();
    assert.strictEqual(partial.usd_twd.value, 33);
    assert.strictEqual(partial.vix.value, 9, 'alternatives 缺檔時由 indices.json 補上');
  });

  await t('businessSignal()：本月檔缺漏時讀上個月，都沒有時回傳空陣列', async () => {
    const now = new Date(Date.now() + 8 * 3600e3);
    const stamp = back => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - back, 1)).toISOString().slice(0, 7);
    const doc = score => ({ columns: ['symbol', 'date', 'score', 'signal'], economics: [['tw_business_signal', '2026-10-01', score, '紅']] });
    const read = files => makeEnv(url => {
      const hit = Object.keys(files).find(m => url.includes(`global-market-economics-${m}`));
      return hit ? ok(files[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }).win.MKLAB.data.businessSignal();
    assert.strictEqual((await read({ [stamp(0)]: doc(40), [stamp(1)]: doc(41) }))[0].score, 40);
    assert.strictEqual((await read({ [stamp(1)]: doc(41) }))[0].score, 41);
    assert.strictEqual((await read({ [stamp(0)]: { columns: ['a'], economics: [[1, 2]] } })).length, 0, '格式損壞不可顯示');
  });

  await t('景氣信號卡片：1 主燈 2 副燈、燈號與增減文字；資料有疑慮時不顯示分數', async () => {
    const { html } = require('./_js').loadScript('assets/js/business-signal.js').exports;
    const row = (month, score, signal) => ({ date: `2026-${month}-01`, score, signal });
    const good = html([row('07', 41, '紅'), row('08', 37, '黃紅'), row('09', 31, '綠'), row('10', 40, '紅')]);
    assert.strictEqual((good.match(/class="bs-lamp/g) || []).length, 3);
    assert.strictEqual((good.match(/bs-main/g) || []).length, 1);
    assert.ok(/<span class="bs-yellow-red">37<\/span>/.test(good) && /<span class="bs-red">40<\/span>/.test(good));
    assert.ok(good.includes('2026 年 10 月') && good.includes('較 9 月增加 9 分') && good.includes('left:85.1%'));
    assert.ok(html([row('09', 40, '紅'), row('10', 40, '紅')]).includes('與 9 月相同'));
    for (const bad of [[], null, [row('10', 40, '綠')], [row('10', 46, '紅')], [row('10', null, '紅')]]) {
      assert.ok(html(bad).includes('暫不提供'), JSON.stringify(bad));
    }
  });

  await t('恐懼與貪婪、VIX 卡片：區間、備註與走勢；資料有疑慮時不顯示分數', async () => {
    const { ctx, exports } = require('./_js').loadScript('assets/js/sentiment-cards.js', { globals: {
      MKLAB: { chgLine: items => items.map(i => i.join(' ')).join(' · ') },
    } });
    assert.ok(ctx.MKLAB.SentimentCards);
    const { gaugeHtml, vixHtml } = exports;
    const day = i => `2026-11-${String(i + 1).padStart(2, '0')}`;
    const rows = Array.from({ length: 30 }, (_, i) => ({ date: day(i), score: i, vix: 10 + i }));
    const mood = score => gaugeHtml([{ date: day(0), score, vix: 15 }]).match(/font-size="20">(.+?)</)[1];
    assert.deepStrictEqual([24.4, 24.5, 44.4, 44.5, 55.4, 55.5, 75.4, 75.5].map(mood),
      ['極度恐懼', '恐懼', '恐懼', '中性', '中性', '貪婪', '貪婪', '極度貪婪']);
    const gauge = gaugeHtml(rows);
    assert.ok(gauge.includes('本站自算') && gauge.includes('不是 CNN 的分數'), '必須標明不是 CNN 指數');
    assert.deepStrictEqual([...gauge.matchAll(/<b>(.+?)<\/b>/g)].map(m => m[1]), ['28', '24', '8']);
    assert.ok(gaugeHtml(rows.slice(-3)).includes('<b>-</b>'), '歷史不足顯示 -');
    for (const bad of [[], null, [{ date: day(0), score: null }], [{ date: day(0), score: 101 }]]) assert.ok(gaugeHtml(bad).includes('暫不提供'));

    const latest = { value: 30, chg_pct: 1, chg_20d: 2, as_of: day(29) };
    const vix = vixHtml(latest, rows);
    assert.ok(vix.includes('<strong>恐慌</strong>') && vix.includes('由 19 到 30') && vix.includes('近 20 個交易日'), '最後一點用最新值');
    assert.ok(vixHtml({ ...latest, value: 19.99 }, []).includes('平靜') && vixHtml({ ...latest, value: 20 }, []).includes('警戒'));
    assert.ok(!vixHtml(latest, []).includes('polyline'), '沒有歷史時只顯示數值');
    for (const bad of [undefined, { value: null, as_of: day(0) }, { value: 15 }]) assert.ok(vixHtml(bad, rows).includes('暫不提供'));
  });

  await t('美國總經：近 6 個月、沒有數據的月份顯示「無」、下次時間；資料缺漏時不顯示數值', async () => {
    const { fedHtml, cpiHtml, fedPageHtml, cpiPageHtml, fedMonths, cpiMonths, barsSvg, nextText } =
      require('./_js').loadScript('assets/js/us-macro.js').exports;
    const now = '2026-12-24T23:00';
    const meet = (date, upper, change, against, dissent) =>
      ({ date, lower: upper - 0.25, upper, change, votes_for: 12 - against, votes_against: against, dissent });
    const rows = [meet('2026-06-17', 3.75, 0, 0, null), meet('2026-07-29', 3.75, 0, 3, 'A、B、C 主張升息 1 碼'), meet('2026-09-16', 4, 0.25, 0, null),
      meet('2026-10-28', 4, 0, 2, null), meet('2026-12-09', 4.25, 0.25, 0, null)];
    const meetings = [{ start: '2026-12-08', end: '2026-12-09', at: '2026-12-10T03:00+08:00' },
      { start: '2027-01-26', end: '2027-01-27', projections: true, at: '2027-01-28T03:00+08:00' }];
    assert.deepStrictEqual(JSON.parse(JSON.stringify(fedMonths(rows, now))),
      [['2026-07', 3.75], ['2026-08', 3.75], ['2026-09', 4], ['2026-10', 4], ['2026-11', 4], ['2026-12', 4.25]]);
    const fed = fedHtml(rows, meetings, now);
    assert.ok(fed.includes('4.00–4.25<small>%') && fed.includes('class="up">升息 1 碼') && fed.includes('12 比 0 通過'));
    assert.ok(fed.includes('2027/01/28 03:00') && fed.includes('距今 35 天') && fed.includes('mklab-stock-macro.html#fed'));
    assert.ok(nextText('下次決議', meetings, '2027-01-28T02:59').includes('今天'));
    assert.strictEqual(nextText('下次決議', meetings, '2027-01-28T03:00'), '下次決議時間尚未公布');
    const page = fedPageHtml(rows, meetings, now);
    assert.ok(!page.includes('2026/06/17') && page.includes('2026/07/29') && page.includes('A、B、C 主張升息 1 碼') && page.includes('見聲明'));
    assert.ok(page.includes('2026 年升息 2 次，共 2 碼') && page.includes('1/26–27，經濟預測') && !page.includes('12/8–9'));
    assert.ok(fedHtml([meet('2026-12-09', 3.5, -0.5, 0, null)], [], now).includes('class="down">降息 2 碼'));

    const series = values => values.map(([m, yoy, mom]) => ({ date: `2026-${m}-01`, yoy, mom }));
    const cpi = { us_cpi: series([['05', 9, 9], ['06', 3.5, -0.4], ['07', 3.4, 0.1], ['08', 3.4, 0.4], ['09', 3.7, 0.6], ['10', null, 0.4], ['11', 3.7, -0.1]]),
      us_cpi_core: series([['05', 9, 9], ['06', 2.6, 0], ['07', 2.5, 0.2], ['08', 2.4, 0.3], ['09', 2.6, 0.3], ['10', null, 0.3], ['11', 2.9, 0.2]]),
      us_cpi_energy: series([['11', 13.9, null]]), us_cpi_used_vehicles: series([['11', -4.9, null]]) };
    const card = cpiHtml(cpi, [{ month: '2026-12', at: '2027-01-13T21:30+08:00' }], now);
    assert.ok(card.includes('2026 年 11 月') && card.includes('3.7<small>% 年增') && card.includes('核心 2.9%') && card.includes('月增 −0.1%'));
    assert.ok(card.includes('10 月 無') && card.includes('距今 20 天') && !card.includes('9.0%'));
    const bars = barsSvg(cpiMonths(cpi), { width: 340, height: 240, digits: 1, axis: true });
    assert.strictEqual((bars.match(/<rect/g) || []).length, 10);
    assert.strictEqual((bars.match(/>無</g) || []).length, 1);
    assert.ok(!/NaN|undefined|null/.test(bars + card + fed + page + cpiPageHtml(cpi, [], now)));
    assert.ok(cpiPageHtml(cpi, [], now).includes('2026 年 10 月的年增率') && cpiPageHtml(cpi, [], now).includes('−4.9%'));
    for (const bad of [[], null, [{ date: '2026-12-09', upper: null }]]) assert.ok(fedHtml(bad, [], now).includes('暫不提供'));
    for (const bad of [{}, null, { us_cpi: cpi.us_cpi }, { ...cpi, us_cpi_core: cpi.us_cpi_core.slice(0, -1) }]) assert.ok(cpiHtml(bad, [], now).includes('暫不提供'));
  });

  await t('大盤 K 線卡片：漲跌文字、均線設定讀取與圖表範圍', async () => {
    const { loadScript, makeLocalStorage } = require('./_js');
    const load = saved => loadScript('assets/js/market-card.js', { localStorage: makeLocalStorage(saved) }).exports;
    const plain = v => JSON.parse(JSON.stringify(v));
    const { html, option, loadMa, changeOf, tooltip } = load({});
    const days = Array.from({ length: 30 }, (_, i) => ({ time: `2026-11-${String(i + 1).padStart(2, '0')}`, open: 100, high: 112, low: 90, close: 100 + i % 2 * 10 }));
    assert.deepStrictEqual(plain(changeOf(days)), { text: '+10.00（+10.00%）', cls: 'up' });
    assert.deepStrictEqual(plain(changeOf(days.slice(0, 3))), { text: '−10.00（−9.09%）', cls: 'down' });
    assert.deepStrictEqual(plain(changeOf(days.slice(0, 1))), { text: '', cls: '' });
    const ma = loadMa();
    assert.deepStrictEqual(Object.values(plain(ma)).map(m => m.on), [true, true, false, true]);
    const kept = plain(load({ mk_twii_ma: '{"5":{"on":false,"color":"#123456"},"20":{"color":"red;x"}}' }).loadMa());
    assert.deepStrictEqual([kept[5], kept[20].color, kept[60].on], [{ on: false, color: '#123456' }, '#60a5fa', false], '不合格的顏色用預設值');
    assert.deepStrictEqual(plain(load({ mk_twii_ma: '壞掉' }).loadMa()), plain(ma));
    const card = html(days, ma);
    assert.deepStrictEqual([...card.matchAll(/data-days="(\d+)"/g)].map(m => m[1]), ['5', '10', '20', '60', '180']);
    assert.ok(card.includes('2026/11/30') && card.includes('110.00') && (card.match(/type="color"/g) || []).length === 4);
    const lines = { 5: days.map(() => 1), 20: days.map((_, i) => i < 19 ? null : 2), 60: days.map(() => null), 180: days.map(() => null) };
    const chart = option(days, lines, ma, { from: 10, to: 29 }, {});
    assert.strictEqual(chart.series.length, 4, 'K 線加上開啟的三條均線');
    assert.ok(chart.dataZoom.every(z => z.startValue === 10 && z.endValue === 29));
    assert.deepStrictEqual(plain(chart.series[0].data[1]), [100, 110, 90, 112], 'ECharts 順序為開、收、低、高');
    assert.ok(!chart.tooltip.formatter([{ dataIndex: 5 }]).includes('20MA') && chart.tooltip.formatter([{ dataIndex: 25 }]).includes('20MA 2.00'));
    assert.ok(tooltip(days[0], []).includes('收 100.00'));
  });

  await t('indices()／macro()：精簡格式展開為逐列與指標物件；檔案損壞時走備援', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const columns = ['symbol', 'date', 'close', 'prev_close', 'chg_pct', 'finalized', 'chg_20d'];
    const doc = (domain, category, symbols, rows) => ({ meta: { data_domain: domain, data_category: category, month }, symbols, columns, [category]: rows });
    const row = (symbol, day, close) => [symbol, `${month}-${day}`, close, 1, 0.5, true, null];
    const files = {
      [`global-market-indices-${month}`]: doc('global-market', 'indices', { '^GSPC': { name: 'S&P 500', market: 'US' } }, [row('^GSPC', '01', 1), row('^GSPC', '02', 2)]),
      [`international-indices-${month}`]: doc('international-market', 'indices', { '^HSI': { name: '恆生', market: 'HK' } }, [row('^HSI', '01', 3)]),
      [`international-etfs-${month}`]: doc('international-market', 'etfs', { '2800.HK': { name: '盈富', market: 'HK' } }, [row('2800.HK', '01', 5)]),
      [`global-market-macro-${month}`]: doc('global-market', 'macro', { usd_twd: { label: 'USD/TWD', unit: '', yf: 'USDTWD=X', desc: 'd' } }, [row('usd_twd', '02', 33.1089), row('usd_twd', '01', 32)]),
      [`global-market-alternatives-${month}`]: doc('global-market', 'alternatives', { gold: { label: '黃金' } }, [row('gold', '01', 7)]),
      'data/indices.json': { indices: [{ yf: 'OLD', close: 0 }], etfs: [], macro: { usd_twd: { value: 0 } } },
    };
    const env = change => makeEnv(url => {
      const all = { ...files, ...change };
      const hit = Object.keys(all).find(k => url.includes(k));
      return hit ? ok(all[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }).win.MKLAB.data;
    const data = await env().indices();
    assert.strictEqual(data._source, 'new-monthly');
    assert.deepStrictEqual(Array.from(data.indices, i => [i.yf, i.name, i.market, i.close, i.as_of]),
      [['^HSI', '恆生', 'HK', 3, `${month}-01`], ['^GSPC', 'S&P 500', 'US', 2, `${month}-02`]]);
    const macro = await env().macro();
    assert.deepStrictEqual({ ...macro.usd_twd }, { label: 'USD/TWD', unit: '', yf: 'USDTWD=X', desc: 'd', value: 33.11, prev_value: 1, chg_pct: 0.5, chg_20d: null, as_of: `${month}-02` });
    assert.strictEqual(macro.gold.value, 7);
    const key = `international-indices-${month}`;
    assert.strictEqual((await env({ [key]: { ...files[key], symbols: {} } }).indices())._source, 'fallback', '代號不在 symbols 時不可使用');
    assert.strictEqual((await env({ [key]: { ...files[key], indices: [['^HSI']] } }).indices())._source, 'fallback', '欄位數不符時不可使用');
  });

  await t('indices()／macro()：元旦本月檔只有部分標的時併讀上月；11 日起不再使用上月', async () => {
    const meta = (category, month) => ({ data_domain: 'global-market', data_category: category, month });
    const files = {
      'global-market-indices-2026-12': { meta: {}, indices: [{ yf: '^TWII', close: 1, as_of: '2026-12-31' }] },
      'international-indices-2026-12': { meta: {}, indices: [{ code: '^HSI', close: 2, as_of: '2026-12-31' }, { code: '^N225', close: 3, as_of: '2026-12-30' }] },
      'international-indices-2027-01': { meta: {}, indices: [{ code: '^HSI', close: 9, as_of: '2027-01-04' }] },
      'international-etfs-2026-12': { meta: {}, etfs: [{ code: '2800.HK', close: 4, as_of: '2026-12-31' }] },
      'global-market-macro-2026-12': { meta: meta('macro', '2026-12'), macro: { usd_twd: { value: 33 } } },
      'global-market-alternatives-2026-12': { meta: meta('alternatives', '2026-12'), alternatives: { btc: { value: 1 }, gold: { value: 7 } } },
      'global-market-alternatives-2027-01': { meta: meta('alternatives', '2027-01'), alternatives: { btc: { value: 2 } } },
      'data/indices.json': { indices: [{ yf: 'OLD', close: 0 }], etfs: [], macro: {} },
    };
    const at = iso => makeEnv(url => {
      const hit = Object.keys(files).find(k => url.includes(k));
      return hit ? ok(files[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }, Date.parse(iso)).win.MKLAB.data;
    const early = at('2027-01-04T20:00:00+08:00');
    const data = await early.indices();
    assert.deepStrictEqual(Array.from(data.indices, i => [i.yf, i.close]).sort(), [['^HSI', 9], ['^N225', 3], ['^TWII', 1]]);
    const macro = await early.macro();
    assert.deepStrictEqual([macro.btc.value, macro.gold.value, macro.usd_twd.value], [2, 7, 33]);
    assert.strictEqual((await at('2027-01-11T09:00:00+08:00').indices())._source, 'fallback');
  });

  // ---------- data-client.js：P3 US ETF 讀取 ----------

  await t('usEtfs()：基本資料合併最新交易日；當月檔未產生時讀上月；無效時退回舊檔', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const [y, m] = month.split('-').map(Number);
    const prev = m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, '0')}`;
    const info = { meta: { data_domain: 'us-etf' }, items: [{ sym: 'VTI', name: 'VTI', price: 1, net_assets: 9 }, { sym: 'VGSH', name: 'VGSH' }] };
    const monthDoc = (mm, rows) => ({ meta: { data_domain: 'us-etf', data_category: 'market', month: mm, as_of: `${mm}-02`, record_count: rows.length }, market_data: rows });
    const row = (mm, day, close) => ({ yf: 'VTI', symbol: 'VTI', date: `${mm}-${day}`, close, chg_pct: 3.17 });
    const load = files => makeEnv(url => {
      const hit = Object.keys(files).find(k => url.includes(k));
      return hit ? ok(files[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }).win.MKLAB.data.usEtfs();
    const old = { meta: {}, etfs: [{ sym: 'OLD' }] };

    const now = await load({ 'us-etf-info': info, [`us-etf-market-${month}`]: monthDoc(month, [row(month, '02', 20), row(month, '01', 10)]), 'us/us-etfs': old });
    assert.strictEqual(now._source, 'new-monthly');
    assert.strictEqual(now.etfs[0].price, 20, '應取最新交易日，不是最後一列');
    assert.strictEqual(now.etfs[0].chg, 3.17);
    assert.strictEqual(now.etfs[0].net_assets, 9);
    assert.strictEqual(now.etfs[1].price, null, '沒有行情的標的不可補假值');

    // 精簡格式：columns 寫一次、每列只放數值；列寬不符時不可猜測，退回舊檔
    const compact = rows => {
      const { market_data, meta: m2 } = monthDoc(month, rows);
      return { meta: { ...m2, market: 'US' }, columns: ['symbol', 'date', 'close', 'prev_close', 'chg_pct', 'finalized'], market_data };
    };
    const slim = await load({ 'us-etf-info': info, [`us-etf-market-${month}`]: compact([['VTI', `${month}-01`, 10, null, 1, true], ['VTI', `${month}-02`, 20, 10, 3.17, true]]), 'us/us-etfs': old });
    assert.deepStrictEqual([slim._source, slim.etfs[0].price, slim.etfs[0].chg, slim.etfs[0].trade_date], ['new-monthly', 20, 3.17, `${month}-02`]);
    const broken = await load({ 'us-etf-info': info, [`us-etf-market-${month}`]: compact([['VTI', `${month}-01`, 10]]), 'us/us-etfs': old });
    assert.strictEqual(broken._source, 'fallback');

    const rollover = await load({ 'us-etf-info': info, [`us-etf-market-${prev}`]: monthDoc(prev, [row(prev, '02', 30)]), 'us/us-etfs': old });
    assert.strictEqual(rollover.etfs[0].price, 30);

    const dup = monthDoc(month, [row(month, '01', 10), row(month, '01', 11)]);
    const fallback = await load({ 'us-etf-info': info, [`us-etf-market-${month}`]: dup, 'us/us-etfs': old });
    assert.strictEqual(fallback._source, 'fallback');
    assert.strictEqual(fallback.etfs[0].sym, 'OLD');
  });

  await t('usStocks()：基本資料合併月檔最新行情；月檔或基本資料無效時退回舊檔', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const info = { meta: { data_domain: 'us-stock', fetched_at: '2026-12-22 21:00:25 UTC' }, items: [{ sym: 'BRK-B', pe: 15 }, { sym: 'AES', pe: 9 }] };
    const file = (rows, count = rows.length) => ({
      meta: { data_domain: 'us-stock', data_category: 'market', month, record_count: count, market: 'US' },
      columns: ['symbol', 'date', 'close', 'prev_close', 'chg_pct', 'finalized', 'chg_20d'], market_data: rows,
    });
    const rows = [['BRK-B', `${month}-02`, 20, 10, 3.1, true, 5], ['BRK-B', `${month}-01`, 10, null, 1, true, 4]];
    const load = files => makeEnv(url => {
      const hit = Object.keys(files).find(k => url.includes(k));
      return hit ? ok(files[hit]) : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    }).win.MKLAB.data.usStocks();
    const old = { meta: {}, stocks: [{ sym: 'OLD' }] };
    const now = await load({ 'us-stock-info': info, [`us-stock-market-${month}`]: file(rows), 'us/us-stocks': old });
    assert.strictEqual(now._source, 'new-monthly');
    const [brk, aes] = now.stocks;
    assert.deepStrictEqual([brk.price, brk.chg, brk.prev_close, brk.trade_date, brk.chg_20d, brk.pe], [20, 3.1, 10, `${month}-02`, 5, 15]);
    assert.strictEqual(aes.price, null, '沒有行情的標的不可補假值');
    assert.deepStrictEqual([now.meta.as_of, now.meta.trade_date, now.meta.count], ['2026-12-22 21:00:25 UTC', `${month}-02`, 2]);
    for (const files of [{ 'us-stock-info': info }, { [`us-stock-market-${month}`]: file(rows) },
      { 'us-stock-info': info, [`us-stock-market-${month}`]: file(rows, 9) }]) {
      const back = await load({ ...files, 'us/us-stocks': old });
      assert.deepStrictEqual([back._source, back.stocks[0].sym], ['fallback', 'OLD']);
    }
  });

  await t('indices()：US ETF 月檔累積多個交易日、含 7 檔以外標的時仍使用新檔', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const rows = ['01', '02'].flatMap(d => ['SPY', 'VTI'].map(s => ({ yf: s, date: `${month}-${d}`, close: Number(d) })));
    const data = await makeEnv(url => {
      if (url.includes('global-market-indices') || url.includes('international-indices')) return ok({ meta: {}, indices: [] });
      if (url.includes('international-etfs')) return ok({ meta: {}, etfs: [] });
      if (url.includes('us-etf-market')) return ok({ meta: { data_domain: 'us-etf', data_category: 'market', month, record_count: 4 }, market_data: rows });
      if (url.includes('indices.json')) return ok({ indices: [], etfs: [{ yf: 'SPY', close: 99 }], macro: {} });
      return ok({});
    }).win.MKLAB.data.indices();
    assert.strictEqual(data._etf_source.us, 'new-monthly');
    assert.deepStrictEqual(data.etfs.map(e => [e.yf, e.close]), [['SPY', 2]]);
  });

  await t('indices()：TW ETF 精簡月檔取最新交易日並補上 Yahoo 代號；混入其他市場時退回舊檔', async () => {
    const month = new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 7);
    const load = rows => makeEnv(url => {
      if (url.includes('global-market-indices') || url.includes('international-indices')) return ok({ meta: {}, indices: [] });
      if (url.includes('international-etfs')) return ok({ meta: {}, etfs: [] });
      if (url.includes('tw-etf-market')) return ok({
        meta: { data_domain: 'tw-etf', data_category: 'market', month, record_count: rows.length, market: 'TW' },
        columns: ['symbol', 'date', 'close'], market_data: rows });
      if (url.includes('indices.json')) return ok({ indices: [], etfs: [{ yf: '0050.TW', close: 99 }], macro: {} });
      return ok({});
    }).win.MKLAB.data.indices();
    const good = await load([['0050', `${month}-01`, 1], ['0050', `${month}-02`, 2], ['00679B', `${month}-02`, 3]]);
    assert.strictEqual(good._etf_source.tw, 'new-monthly');
    assert.deepStrictEqual(good.etfs.map(e => [e.yf, e.name, e.close]), [['0050.TW', '元大台灣50', 2]]);
    const bad = await load([['0050', `${month}-01`, 1], ['SPY', `${month}-01`, 1]]);
    assert.deepStrictEqual([bad._etf_source.tw, bad.etfs[0].close], ['fallback', 99]);
  });

  // ---------- data-client.js：International Market 市場分類保留 ----------

  await t('indices()：14 個國際指數全部保留且市場分類正確（實際資料）', async () => {
    const gmIndices = [
      { yf: '^TWII', name: '加權股價指數 (TAIEX)', close: 38437.38, market: null },
      { yf: '^TWIIE', name: '電子指數', close: 2397.44, market: null },
      { yf: '^TWIIF', name: '金融指數', close: 2953.43, market: null },
      { yf: '^GSPC', name: 'S&P 500', close: 7196.6, market: null },
      { yf: '^IXIC', name: 'Nasdaq Composite', close: 24420.18, market: null },
      { yf: '^DJI', name: 'Dow Jones Industrial Average', close: 48973.79, market: null },
      { yf: '^RUT', name: 'Russell 2000', close: 2667.86, market: null },
      { yf: '000001.SS', name: '上海證券綜合指數(GM)', close: 3619.74, market: null },
      { yf: '000300.SS', name: '滬深300(GM)', close: 3990.7, market: null },
      { yf: '399001.SZ', name: '深證成指(GM)', close: 10722.55, market: null },
      { yf: '399006.SZ', name: '創業板指(GM)', close: 2338.39, market: null },
      { yf: '^HSI', name: '恆生指數(GM)', close: 21976.83, market: null },
      { yf: '^N225', name: 'Nikkei 225(GM)', close: 60482.35, market: null },
      { yf: '^KS11', name: 'KOSPI(GM)', close: 5150.48, market: null },
      { yf: '^STOXX50E', name: 'Euro STOXX 50(GM)', close: 6039.51, market: null },
      { yf: '^GDAXI', name: 'DAX (德國)(GM)', close: 25167.23, market: null },
      { yf: '^FCHI', name: 'CAC 40 (法國)(GM)', close: 8071.95, market: null },
      { yf: '^FTSE', name: 'FTSE 100 (英國)(GM)', close: 10610.82, market: null },
    ];
    const gmBody = {
      meta: { data_domain: 'global-market', data_category: 'indices', month: '2026-12', record_count: 18 },
      indices: gmIndices,
      unavailable_indices: [
        { yf: '^HSTECH', name: '恆生科技指數', status: 'unavailable', reason: 'close_null' },
        { yf: '^HSCEI', name: '恆生國企指數', status: 'unavailable', reason: 'close_null' },
        { yf: '^TPX', name: 'TOPIX', status: 'unavailable', reason: 'close_null' },
      ],
    };
    const intlIdxBody = {
      meta: { data_domain: 'international-market', data_category: 'indices', month: '2026-12', record_count: 14 },
      indices: [
        { code: '000001.SS', yf: '000001.SS', name: '上海證券綜合指數', close: 3619.74, market: 'CN', data_quality: 'valid' },
        { code: '000300.SS', yf: '000300.SS', name: '滬深300', close: 3990.7, market: 'CN', data_quality: 'valid' },
        { code: '399001.SZ', yf: '399001.SZ', name: '深證成指', close: 10722.55, market: 'CN', data_quality: 'valid' },
        { code: '399006.SZ', yf: '399006.SZ', name: '創業板指', close: 2338.39, market: 'CN', data_quality: 'valid' },
        { code: '^HSI', yf: '^HSI', name: '恆生指數', close: 21976.83, market: 'HK', data_quality: 'valid' },
        { code: '^HSTECH', yf: '^HSTECH', name: '恆生科技指數', close: null, market: 'HK', data_quality: 'missing' },
        { code: '^HSCEI', yf: '^HSCEI', name: '恆生國企指數', close: null, market: 'HK', data_quality: 'missing' },
        { code: '^N225', yf: '^N225', name: 'Nikkei 225', close: 60482.35, market: 'JP', data_quality: 'valid' },
        { code: '^TPX', yf: '^TPX', name: 'TOPIX', close: null, market: 'JP', data_quality: 'missing' },
        { code: '^KS11', yf: '^KS11', name: 'KOSPI', close: 5150.48, market: 'KR', data_quality: 'valid' },
        { code: '^STOXX50E', yf: '^STOXX50E', name: 'Euro STOXX 50', close: 6039.51, market: 'EU', data_quality: 'valid' },
        { code: '^GDAXI', yf: '^GDAXI', name: 'DAX (德國)', close: 25167.23, market: 'EU', data_quality: 'valid' },
        { code: '^FCHI', yf: '^FCHI', name: 'CAC 40 (法國)', close: 8071.95, market: 'EU', data_quality: 'valid' },
        { code: '^FTSE', yf: '^FTSE', name: 'FTSE 100 (英國)', close: 10610.82, market: 'EU', data_quality: 'valid' },
      ],
    };
    const intlEtfBody = {
      meta: { data_domain: 'international-market', data_category: 'etfs', month: '2026-12', record_count: 8 },
      etfs: [],
    };
    const oldBody = {
      meta: { index_count: 0, etf_count: 0, macro_count: 0 },
      indices: [],
      etfs: [],
      macro: {},
    };

    const handler = (url, opts) => {
      if (url.includes('global-market-indices')) return ok(gmBody);
      if (url.includes('international-indices')) return ok(intlIdxBody);
      if (url.includes('international-etfs')) return ok(intlEtfBody);
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const env = makeEnv(handler);
    const data = await env.win.MKLAB.data.indices();

    const codes = data.indices.map(i => i.code || i.yf);
    const expectedIntlCodes = [
      '000001.SS', '000300.SS', '399001.SZ', '399006.SZ',
      '^HSI', '^HSTECH', '^HSCEI',
      '^N225', '^TPX',
      '^KS11',
      '^STOXX50E', '^GDAXI', '^FCHI', '^FTSE',
    ];
    expectedIntlCodes.forEach(function(c) {
      assert.ok(codes.includes(c), '應包含國際指數 ' + c);
    });
    assert.strictEqual(codes.filter(function(c) { return expectedIntlCodes.includes(c); }).length, 14,
      '國際指數應正好 14 筆');

    const marketMap = {};
    data.indices.forEach(function(i) { marketMap[i.code || i.yf] = i.market; });
    assert.strictEqual(marketMap['000001.SS'], 'CN');
    assert.strictEqual(marketMap['000300.SS'], 'CN');
    assert.strictEqual(marketMap['399001.SZ'], 'CN');
    assert.strictEqual(marketMap['399006.SZ'], 'CN');
    assert.strictEqual(marketMap['^HSI'], 'HK');
    assert.strictEqual(marketMap['^HSTECH'], 'HK');
    assert.strictEqual(marketMap['^HSCEI'], 'HK');
    assert.strictEqual(marketMap['^N225'], 'JP');
    assert.strictEqual(marketMap['^TPX'], 'JP');
    assert.strictEqual(marketMap['^KS11'], 'KR');
    assert.strictEqual(marketMap['^STOXX50E'], 'EU');
    assert.strictEqual(marketMap['^GDAXI'], 'EU');
    assert.strictEqual(marketMap['^FCHI'], 'EU');
    assert.strictEqual(marketMap['^FTSE'], 'EU');

    expectedIntlCodes.forEach(function(c) {
      assert.notStrictEqual(marketMap[c], null, c + ' market 不應為 null');
    });

    const gmOnlyCodes = ['^TWII', '^TWIIE', '^TWIIF', '^GSPC', '^IXIC', '^DJI', '^RUT'];
    gmOnlyCodes.forEach(function(c) {
      assert.ok(codes.includes(c), '應保留 GM 獨有指數 ' + c);
    });

    const dupCodes = codes.filter(function(c, i) { return codes.indexOf(c) !== i; });
    assert.strictEqual(dupCodes.length, 0, '不應有重複代號');
    assert.strictEqual(data.indices.length, 21, 'indices 總筆數應為 21');
  });

  await t('indices()：ETF 合併規則 - 8 檔 International ETF 全部保留且市場分類正確', async () => {
    const gmBody = {
      meta: { data_domain: 'global-market', data_category: 'indices', month: '2026-12', record_count: 0 },
      indices: [],
      unavailable_indices: [],
    };
    const intlIdxBody = {
      meta: { data_domain: 'international-market', data_category: 'indices', month: '2026-12', record_count: 0 },
      indices: [],
    };
    const intlEtfBody = {
      meta: { data_domain: 'international-market', data_category: 'etfs', month: '2026-12', record_count: 8 },
      etfs: [
        { code: '510300.SS', yf: '510300.SS', name: '華夏滬深300 ETF', close: 4.08, market: 'CN', data_quality: 'valid' },
        { code: '159915.SZ', yf: '159915.SZ', name: '易方達創業板 ETF', close: 2.35, market: 'CN', data_quality: 'valid' },
        { code: '2800.HK', yf: '2800.HK', name: 'Tracker Fund (02800)', close: 22.18, market: 'HK', data_quality: 'valid' },
        { code: '3188.HK', yf: '3188.HK', name: 'CSOP 滬深300', close: 48.44, market: 'HK', data_quality: 'valid' },
        { code: '1321.T', yf: '1321.T', name: 'iShares Core Nikkei 225', close: 628.8, market: 'JP', data_quality: 'valid' },
        { code: '1348.T', yf: '1348.T', name: 'MAXIS TOPIX', close: 4029, market: 'JP', data_quality: 'valid' },
        { code: 'EUN2.DE', yf: 'EUN2.DE', name: 'iShares Core EURO STOXX 50', close: 60.64, market: 'EU', data_quality: 'valid' },
        { code: 'XDAX.DE', yf: 'XDAX.DE', name: 'Xtrackers DAX UCITS ETF', close: null, market: 'EU', data_quality: 'missing' },
      ],
    };
    const oldBody = {
      meta: { index_count: 0, etf_count: 5, macro_count: 0 },
      indices: [],
      etfs: [
        { code: '510300.SS', yf: '510300.SS', name: '華夏300(舊)', close: 999, market: null },
        { code: '0050.TW', yf: '0050.TW', name: '元大50', close: 150, market: null },
        { code: 'SPY', yf: 'SPY', name: 'SPDR S&P 500', close: 500, market: null },
        { code: 'QQQ', yf: 'QQQ', name: 'Invesco QQQ Trust', close: 450, market: null },
        { code: 'IVV', yf: 'IVV', name: 'iShares Core S&P 500', close: 480, market: null },
      ],
      macro: {},
    };

    const handler = (url, opts) => {
      if (url.includes('global-market-indices')) return ok(gmBody);
      if (url.includes('international-indices')) return ok(intlIdxBody);
      if (url.includes('international-etfs')) return ok(intlEtfBody);
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const env = makeEnv(handler);
    const data = await env.win.MKLAB.data.indices();

    const etfCodes = data.etfs.map(e => e.code || e.yf);
    const expectedIntlEtfCodes = [
      '510300.SS', '159915.SZ',
      '2800.HK', '3188.HK',
      '1321.T', '1348.T',
      'EUN2.DE', 'XDAX.DE',
    ];
    expectedIntlEtfCodes.forEach(function(c) {
      assert.ok(etfCodes.includes(c), '應包含國際 ETF ' + c);
    });
    assert.strictEqual(etfCodes.filter(function(c) { return expectedIntlEtfCodes.includes(c); }).length, 8,
      '國際 ETF 應正好 8 筆');

    const etfMarketMap = {};
    data.etfs.forEach(function(e) { etfMarketMap[e.code || e.yf] = e.market; });
    assert.strictEqual(etfMarketMap['510300.SS'], 'CN');
    assert.strictEqual(etfMarketMap['159915.SZ'], 'CN');
    assert.strictEqual(etfMarketMap['2800.HK'], 'HK');
    assert.strictEqual(etfMarketMap['3188.HK'], 'HK');
    assert.strictEqual(etfMarketMap['1321.T'], 'JP');
    assert.strictEqual(etfMarketMap['1348.T'], 'JP');
    assert.strictEqual(etfMarketMap['EUN2.DE'], 'EU');
    assert.strictEqual(etfMarketMap['XDAX.DE'], 'EU');

    const etf5103 = data.etfs.find(function(e) { return (e.code || e.yf) === '510300.SS'; });
    assert.strictEqual(etf5103.market, 'CN');
    assert.strictEqual(etf5103.close, 4.08);

    assert.ok(etfCodes.includes('0050.TW'), '應保留 0050.TW');
    assert.ok(etfCodes.includes('SPY'), '應保留 SPY');
    assert.ok(etfCodes.includes('QQQ'), '應保留 QQQ');
    assert.ok(etfCodes.includes('IVV'), '應保留 IVV');

    const dupCodes = etfCodes.filter(function(c, i) { return etfCodes.indexOf(c) !== i; });
    assert.strictEqual(dupCodes.length, 0, 'ETF 不應有重複代號');
    assert.strictEqual(data.etfs.length, 12, 'etfs 總筆數應為 12（8 國際 + 4 舊非國際）');
  });


  await t('indices()：指數去重使用一致的 code 優先識別碼（code/yf 不同仍正確去重）', async () => {
    const gmBody = {
      meta: { data_domain: 'global-market', data_category: 'indices' },
      indices: [{ code: '^HSI', yf: '^HSI.GM', name: 'GM 舊紀錄', market: null }],
      unavailable_indices: [],
    };
    const intlIdxBody = {
      meta: { data_domain: 'international-market', data_category: 'indices' },
      indices: [{ code: '^HSI', yf: '^HSI', name: '國際市場紀錄', market: 'HK' }],
    };
    const intlEtfBody = { meta: {}, etfs: [] };
    const oldBody = { indices: [], etfs: [], macro: {} };
    const handler = url => {
      if (url.includes('global-market-indices')) return ok(gmBody);
      if (url.includes('international-indices')) return ok(intlIdxBody);
      if (url.includes('international-etfs')) return ok(intlEtfBody);
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const data = await makeEnv(handler).win.MKLAB.data.indices();
    assert.strictEqual(data.indices.length, 1, '同一 code 不得因 yf 不同而重複');
    assert.strictEqual(data.indices[0].name, '國際市場紀錄', '重複時應保留 International Market');
    assert.strictEqual(data.indices[0].market, 'HK', '應保留 International Market 分類');
  });

  await t('indices()：新檔 JSON 可解析但必要陣列缺失時，必須 fallback 舊 indices.json', async () => {
    const oldBody = {
      meta: { legacy: true },
      indices: [{ code: '^TWII', name: '舊資料' }],
      etfs: [{ code: '0050.TW', name: '元大50' }],
      macro: { vix: 19 },
    };
    const handler = url => {
      if (url.includes('global-market-indices')) return ok({ meta: {} });
      if (url.includes('international-indices')) return ok({ meta: {}, indices: [] });
      if (url.includes('international-etfs')) return ok({ meta: {}, etfs: [] });
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const data = await makeEnv(handler).win.MKLAB.data.indices();
    assert.strictEqual(data._source, 'fallback', '結構錯誤不可誤標成新資料成功，應標記為 fallback');
    assert.strictEqual(data.indices[0].code, '^TWII', '應回傳舊檔 indices');
    assert.strictEqual(data.etfs[0].code, '0050.TW', '應回傳舊檔 ETFs');
    assert.strictEqual(data.macro.vix, 19, '應回傳舊檔 macro');
  });

  // ---------- data-client.js：前端整合測試（P0-2 去重鍵、舊資料保留）----------

  await t('前端整合：code || yf 去重優先順序，International 優先，不同標的不合併', async () => {
    const gmBody = {
      meta: { data_domain: 'global-market', data_category: 'indices', month: '2026-12', record_count: 3 },
      indices: [
        { yf: '000001.SS', name: '上譀(GM只有yf)', close: 999, market: null },   // GM 只有 yf，與 Intl code 相同
        { yf: '^TWII', name: '加權(GM)', close: 888, market: null },
        { yf: '^GSPC', name: 'S&P 500(GM)', close: 777, market: null },
      ],
      unavailable_indices: [],
    };
    const intlIdxBody = {
      meta: { data_domain: 'international-market', data_category: 'indices', month: '2026-12', record_count: 2 },
      indices: [
        { code: '000001.SS', yf: '^SS', name: '上海綜合(Intl)', close: 100, market: 'CN', data_quality: 'valid' },
        { code: '^HSI', yf: '^HSI', name: '恆生(Intl)', close: 200, market: 'HK', data_quality: 'valid' },
      ],
    };
    const intlEtfBody = {
      meta: { data_domain: 'international-market', data_category: 'etfs', month: '2026-12', record_count: 0 },
      etfs: [],
    };
    const oldBody = {
      meta: { index_count: 0, etf_count: 3, macro_count: 1 },
      indices: [],
      etfs: [
        { code: '0050.TW', yf: '0050.TW', name: '元大50', close: 150, market: null },
        { code: 'SPY', yf: 'SPY', name: 'SPDR S&P 500', close: 500, market: null },
        { code: 'QQQ', yf: 'QQQ', name: 'Invesco QQQ', close: 450, market: null },
      ],
      macro: { vix: 20 },
    };

    const handler = (url, opts) => {
      if (url.includes('global-market-indices')) return ok(gmBody);
      if (url.includes('international-indices')) return ok(intlIdxBody);
      if (url.includes('international-etfs')) return ok(intlEtfBody);
      if (url.includes('indices.json')) return ok(oldBody);
      return ok({});
    };
    const env = makeEnv(handler);
    const data = await env.win.MKLAB.data.indices();

    const codes = data.indices.map(i => i.code || i.yf);

    // 000001.SS：Intl 有 code，GM 只有 yf 相同 → 應以 Intl 紀錄為準（close=100，非 999）
    const idx000001 = data.indices.find(i => (i.code || i.yf) === '000001.SS');
    assert.ok(idx000001, '000001.SS 應存在');
    assert.strictEqual(idx000001.close, 100, '000001.SS 應採 International 紀錄 close=100');
    assert.strictEqual(idx000001.market, 'CN', '000001.SS 應保留 International market 分類 CN');

    // ^TWII：GM 獨有，應保留
    assert.ok(codes.includes('^TWII'), 'GM 獨有 ^TWII 應保留');

    // ^GSPC：GM 獨有，應保留
    assert.ok(codes.includes('^GSPC'), 'GM 獨有 ^GSPC 應保留');

    // 不應有重複代號
    const dupCodes = codes.filter(function(c, i) { return codes.indexOf(c) !== i; });
    assert.strictEqual(dupCodes.length, 0, '不應有重複代號');

    // macro、TW ETF、US ETF 舊資料仍保留
    assert.strictEqual(data.macro.vix, 20, 'macro 應來自舊 indices.json');
    assert.ok(data.etfs.some(e => (e.code || e.yf) === '0050.TW'), 'TW ETF 0050.TW 應保留');
    assert.ok(data.etfs.some(e => (e.code || e.yf) === 'SPY'), 'US ETF SPY 應保留');
    assert.ok(data.etfs.some(e => (e.code || e.yf) === 'QQQ'), 'US ETF QQQ 應保留');
  });


  const fail = results.filter(r => r[0] === 'FAIL');
  results.forEach(r => console.log(r[0], r[1]));
  console.log(`\n合計 ${results.length} 項，PASS ${results.length - fail.length}，FAIL ${fail.length}`);
  process.exitCode = Math.max(process.exitCode || 0, (fail.length ? 1 : 0) ? 1 : 0);

})();
})();

// ═══ 回測／報酬率還原、扣款日排程、macro 匯出 ═══
(function () {
const fs = require('fs'), path = require('path'), assert = require('assert');
const { loadScript, ROOT } = require('./_js');
const R = loadScript('assets/js/mklab-returns.js').exports;
const CHART = loadScript('assets/js/mklab-chart.js').window.MKLAB.chart;
const B = loadScript('assets/js/mklab-backtest.js', { window: { MKLAB: { chart: CHART } } }).exports;

let pass = 0, fail = 0;
async function t(name, fn) {
  try { await fn(); pass++; console.log('PASS ' + name); }
  catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); }
}
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} 應接近 ${b}`);
const list = v => JSON.parse(JSON.stringify(v));   // 去除 vm 沙箱的原型差異
const ev = o => Object.assign({ sym: '0000', type: 'split', status: 'done', source: '測試', cash_refund: 0 }, o);
const kl = (pairs, events) => {
  const actions = R.actionsFor(events || []);
  const adj = R.adjustRows(pairs.map(p => ({ d: p[0], c: p[1] })), actions);
  return { rows: adj.rows, applied: adj.applied, actions };
};
const SPLIT = ev({ ratio: 22, halt_from: '2026-03-25', resume_date: '2026-03-31' });
const SPLIT_ROWS = [['2025-08-15', 220], ['2026-03-24', 443.15], ['2026-03-31', 19.26], ['2026-04-01', 20]];

(async () => {
  await t('還原：1 拆 22 後單筆報酬為 +100%，不是 -91%', () => {
    const r = B.lump(kl(SPLIT_ROWS, [SPLIT]), '2025-08-15', 100000);
    near(r.pnlPct, 100, 1e-6);
    assert.strictEqual(r.buy.raw, 220);
    near(r.buy.c, 10);
  });
  await t('還原：反分割、彌補虧損減資、現金減資與後端 adjust_rows 同公式', () => {
    near(kl([['2026-01-02', 7.02], ['2026-01-12', 28.44]], [ev({ ratio: 0.25, resume_date: '2026-01-12' })]).rows[0].c, 28.08);
    near(kl([['2026-01-02', 7.62], ['2026-01-12', 14.75]], [ev({ ratio: 0.5466640815, resume_date: '2026-01-12' })]).rows[0].c, 7.62 / 0.5466640815);
    near(kl([['2026-01-02', 81.3], ['2026-01-12', 101.5]], [ev({ ratio: 0.75, cash_refund: 2.5, resume_date: '2026-01-12' })]).rows[0].c, (81.3 - 2.5) / 0.75);
  });
  await t('還原：多次事件依序累乘', () => {
    const k = kl([['2026-01-02', 80], ['2026-02-02', 40], ['2026-03-02', 10]],
      [ev({ ratio: 4, resume_date: '2026-03-02' }), ev({ ratio: 2, resume_date: '2026-02-02' })]);
    assert.deepStrictEqual(list(k.rows.map(r => r.c)), [10, 10, 10]);
  });
  await t('還原：已還原過的序列、尚未復牌、未確認事件都不調整', () => {
    assert.strictEqual(kl([['2026-03-24', 20.1], ['2026-03-31', 19.26]], [SPLIT]).rows[0].c, 20.1);
    assert.strictEqual(kl([['2026-03-23', 440], ['2026-03-24', 443.15]], [SPLIT]).rows[0].c, 440);
    for (const o of [{ status: 'planned' }, { status: 'cancelled' }, { source: '' }, { ratio: null }]) {
      assert.strictEqual(kl(SPLIT_ROWS, [Object.assign({}, SPLIT, o)]).applied.length, 0, JSON.stringify(o));
    }
  });
  await t('還原：小幅配股以官方 pre_close 判斷，波動蓋過跳空仍正確、不二次還原', () => {
    const e = ev({ type: 'stock_dividend', ratio: 1.02, pre_close: 102, resume_date: '2026-09-02' });
    near(kl([['2026-09-01', 102], ['2026-09-02', 102.5]], [e]).rows[0].c, 100);
    near(kl([['2026-09-01', 100], ['2026-09-02', 102.5]], [e]).rows[0].c, 100);
  });
  await t('報酬比較：computeSeries 吃還原後序列，保留原始基準價', () => {
    const s = R.computeSeries(kl(SPLIT_ROWS, [SPLIT]).rows, '1y', '2025-08-15');
    assert.strictEqual(s.final, 100);
    assert.strictEqual(s.baseRaw, 220);
  });
  const bar = ([d, c]) => [d, c, c, c, c, null];
  await t('loadKline：依檔案的 actions 還原；缺少 actions 時回傳 null，且之後可重試', async () => {
    const doc = { asof: 'x', rows: SPLIT_ROWS.map(bar) };
    const { exports: RR } = loadScript('assets/js/mklab-returns.js', { fetch: async () => ({ ok: true, json: async () => doc }), window: { MKLAB: { data: {} } } });
    assert.strictEqual(await RR.loadKline('0000'), null);
    doc.actions = [SPLIT];
    near((await RR.loadKline('0000')).rows[0].c, 10);
  });
  await t('策略掃描：signalsToday 與回測使用同一套訊號，天數不足時為 false', () => {
    const rows = Array.from({ length: 60 }, (_, i) => ({ d: `d${i}`, o: 100, h: 101, l: 99, c: 100, v: 1000 }));
    assert.deepStrictEqual(list(B.signalsToday(rows)), { ma: false, rsi: false, kd: false, macd: false, breakout: false, volume: false });
    const up = rows.concat({ d: 'd60', o: 100, h: 110, l: 100, c: 110, v: 1500 });
    assert.deepStrictEqual(list(B.signalsToday(up)), { ma: true, rsi: false, kd: false, macd: true, breakout: true, volume: true });
    up[60].v = 1400;
    assert.strictEqual(B.signalsToday(up).volume, false);
    up[60].v = null;
    assert.strictEqual(B.signalsToday(up).volume, false);
    assert.ok(Object.values(B.signalsToday(up.slice(-10))).every(x => x === false));
  });
  await t('卡片圖：開盤等於收盤（漲跌停鎖死）時依前一日收盤決定漲跌色', () => {
    const d = (open, close) => ({ open, close });
    assert.strictEqual(CHART.isUp([d(9, 10), d(11, 11)], 1), true);
    assert.strictEqual(CHART.isUp([d(9, 10), d(9, 9)], 1), false);
    assert.strictEqual(CHART.isUp([d(9, 10), d(12, 11)], 1), false);
    assert.ok(CHART.sparkline([1, 2, 3]).includes('--up') && CHART.sparkline([3, 2]).includes('--down'));
  });
  await t('loadKline：四類讀各自資料夾、格式相同；開高低一併還原，缺值以收盤代替', async () => {
    const urls = [];
    const { exports: RR } = loadScript('assets/js/mklab-returns.js', {
      fetch: async u => { urls.push(u); return { ok: true, json: async () => ({ asof: 'x', actions: [], rows: [['2026-12-21', null, 102, 98, 100, 500], ['2026-12-22', 108, 112, 106, 110, null]] }) }; },
      window: { MKLAB: { data: { json: async name => { assert.strictEqual(name, 'us-etf/us-etf-info'); return { items: [{ sym: 'VOO' }] }; } } } },
    });
    const k = await RR.loadKline('BRK-B');
    near(B.lump(k, '2026-12-21', 1000).pnl, 100);
    assert.deepStrictEqual(list(k.rows[0]), { d: '2026-12-21', o: 100, h: 102, l: 98, c: 100, v: 500, raw: 100 });
    assert.strictEqual(k.rows[1].v, null);
    const adj = R.adjustRows([{ d: '2026-03-24', o: 220, h: 440, l: 110, c: 440, v: 10 }, { d: '2026-03-31', o: 20, h: 20, l: 20, c: 20 }], [SPLIT]).rows[0];
    assert.deepStrictEqual(list(adj), { d: '2026-03-24', o: 10, h: 20, l: 5, c: 20, v: 220, raw: 440 });
    for (const sym of ['VOO', '00878', '2330']) await RR.loadKline(sym);
    assert.deepStrictEqual(urls, ['data/us-stock/history/BRK-B.json', 'data/us-etf/history/VOO.json', 'data/tw-etf/history/00878.json', 'data/tw-stock-twse/history/2330.json']);
  });
  await t('扣款日：各時區都不漂移（每週同星期、每月同日、月底取當月最後一天）', () => {
    const old = process.env.TZ;
    try {
      for (const tz of ['Asia/Taipei', 'UTC', 'America/New_York']) {
        process.env.TZ = tz;
        assert.deepStrictEqual(list(B.buildSchedule('2026-01-05', '2026-01-26', 'weekly')), ['2026-01-05', '2026-01-12', '2026-01-19', '2026-01-26'], tz);
        assert.deepStrictEqual(list(B.buildSchedule('2025-11-15', '2026-02-15', 'monthly')), ['2025-11-15', '2025-12-15', '2026-01-15', '2026-02-15'], tz);
        assert.deepStrictEqual(list(B.buildSchedule('2026-01-31', '2026-04-30', 'monthly')), ['2026-01-31', '2026-02-28', '2026-03-31', '2026-04-30'], tz);
      }
    } finally { if (old === undefined) delete process.env.TZ; else process.env.TZ = old; }
  });
  await t('定期定額：跨分割累計正確，停牌與超出 7 天的扣款日略過', () => {
    const k = kl(SPLIT_ROWS, [SPLIT]);
    const r = B.dca(k, ['2025-08-01', '2025-08-17', '2026-03-28', '2026-04-01'], 1000);
    assert.strictEqual(r.executed, 2);
    assert.strictEqual(r.skipped, 2);
    near(r.value, 1000 / 10 * 20 + 1000);
    assert.strictEqual(B.rowOnOrBefore(k, '2025-08-23', 7), null);
  });
  // 策略回測：開盤價刻意與收盤價不同，才驗得出成交在隔日開盤
  const bars = closes => ({ actions: [], applied: [], rows: closes.map((c, i) => ({ d: B.addDays('2026-01-01', i), o: c + 1, h: c + 2, l: c - 2, c, raw: c })) });
  const vols = v => { const k = bars([10, 10, 10, 10, 13, 13, 14, 15, 15]); k.rows.forEach((r, i) => { r.v = v[i]; }); return B.runStrategy(k, 'volume', { n: 3, mult: 2, stop: 10, take: 50 }, { start: '2026-01-01', end: '2026-12-31', amount: 1000, fee: 0, tax: 0 }); };
  const run = (key, closes, p, o) => B.runStrategy(bars(closes), key, p, Object.assign({ start: '2026-01-01', end: '2026-12-31', amount: 1000, fee: 0, tax: 0 }, o));
  await t('策略：均線交叉以收盤判斷、隔日開盤成交，並計入手續費與交易稅', () => {
    const closes = [10, 10, 10, 9, 12, 14, 15, 9, 8, 8];
    const r = run('ma', closes, { fast: 1, slow: 3 });
    assert.deepStrictEqual(list(r.trades.map(x => [x.buyDate, x.buyPrice, x.sellDate, x.sellPrice])), [['2026-01-06', 15, '2026-01-09', 9]]);
    near(r.strategy.value, 600); near(r.strategy.pnlPct, -40);
    assert.strictEqual(r.open, null); assert.strictEqual(r.winRate, 0);
    near(r.hold.value, 1000 / 13 * 8);
    const cost = run('ma', closes, { fast: 1, slow: 3 }, { fee: 1, tax: 2 });
    near(cost.strategy.value, 1000 / 1.01 / 15 * 9 * 0.97, 1e-9);
    near(cost.costs, 1000 - 1000 / 1.01 + 1000 / 1.01 / 15 * 9 * 0.03, 1e-9);
  });
  await t('策略：突破買進、停損與停利，期末持有以收盤計價', () => {
    const p = { n: 3, stop: 10, take: 20 };
    const win = run('breakout', [10, 10, 10, 10, 13, 13, 18, 18, 18], p);
    assert.deepStrictEqual(list(win.trades.map(x => [x.buyPrice, x.sellPrice])), [[14, 19]]);
    assert.strictEqual(win.winRate, 100);
    const lose = run('breakout', [10, 10, 10, 10, 13, 13, 12, 12, 12], p);
    assert.deepStrictEqual(list(lose.trades.map(x => [x.buyPrice, x.sellPrice])), [[14, 13]]);
    const open = run('breakout', [10, 10, 10, 10, 13, 13, 14, 15, 15], p);
    assert.strictEqual(open.trades.length, 0); assert.strictEqual(open.winRate, null);
    near(open.open.pnlPct, (15 / 14 - 1) * 100); near(open.strategy.value, 1000 / 14 * 15);
  });
  await t('策略：成交量突破需價量同時成立；缺成交量時不買進也不估算', () => {
    assert.strictEqual(vols([5, 5, 5, 5, 10, 5, 5, 5, 5]).open.buyDate, '2026-01-06');
    assert.strictEqual(vols([5, 5, 5, 5, 9, 5, 5, 5, 5]).open, null);
    const gap = vols([5, 5, null, 5, 10, 5, 5, 5, 5]);
    assert.strictEqual(gap.open, null);
    assert.strictEqual(vols([5, 5, 5, 5, null, 5, 5, 5, 5]).noVolume, 1);
  });
  await t('策略：未來的價格不影響過去的交易；最大回撤與買進後持有', () => {
    const base = Array.from({ length: 120 }, (_, i) => 100 + 20 * Math.sin(i / 7) + (i % 5));
    for (const key of Object.keys(B.STRATEGIES).filter(x => x !== 'dip' && x !== 'volume')) {
      const p = Object.fromEntries(B.STRATEGIES[key].params.map(x => [x.key, x.value]));
      const cut = run(key, base.slice(0, 90), p), full = run(key, base, p);
      assert.ok(full.trades.length > 0, key + ' 應有交易');
      assert.deepStrictEqual(list(full.trades.filter(x => x.sellDate <= cut.to)), list(cut.trades), key);
    }
    const h = run('ma', [10, 10, 10, 20, 10, 15], { fast: 1, slow: 2 }).hold;
    near(h.drawdown, (10 / 21 - 1) * 100); near(h.value, 1000 / 21 * 15);
  });
  await t('策略：參數不合理、天數不足時回傳錯誤；期間沒有訊號時保留現金', () => {
    const flat = Array(60).fill(10);
    for (const [key, p] of [['ma', { fast: 20, slow: 5 }], ['ma', { fast: 5.5, slow: 20 }], ['ma', { fast: NaN, slow: 20 }], ['ma', { fast: 5, slow: 100 }], ['rsi', { n: 14, low: 70, high: 30 }]]) {
      assert.ok(run(key, flat, p).error, JSON.stringify(p));
    }
    assert.ok(run('ma', flat, { fast: 5, slow: 20 }, { start: '2027-01-01' }).error);
    const r = run('ma', flat, { fast: 5, slow: 20 });
    assert.strictEqual(r.trades.length, 0); assert.strictEqual(r.strategy.value, 1000); assert.strictEqual(r.strategy.drawdown, 0);
  });
  await t('策略：逢跌加碼以上次買進價為準，有次數上限，未用完的保留現金', () => {
    const r = run('dip', [10, 10, 9, 8, 8, 7, 5, 5, 5], { drop: 20, times: 3 }, { fee: 1 });
    // 首日開盤 11；收盤 8 ≤ 8.8 → 隔日開盤 9；收盤 7 ≤ 7.2 → 隔日開盤 6；之後已達上限
    assert.deepStrictEqual(list(r.buys.map(x => [x.date, x.price])), [['2026-01-01', 11], ['2026-01-05', 9], ['2026-01-07', 6]]);
    near(r.strategy.value, 1000 / 3 / 1.01 * (5 / 11 + 5 / 9 + 5 / 6));
    near(r.avgCost, 1000 / r.buys.reduce((s, x) => s + x.shares, 0));
    const up = run('dip', [10, 11, 12, 13], { drop: 20, times: 2 });
    near(up.strategy.value, 500 + 500 / 11 * 13); near(up.hold.value, 1000 / 11 * 13);
  });
  await t('再平衡：每月調回比例、計入費用、停牌日順延、對照組不調整', () => {
    const k = rows => ({ rows: rows.map(([d, o, c]) => ({ d, o, h: c, l: c, c, raw: c })), applied: [], actions: [] });
    const a = k([['2026-01-05', 10, 10], ['2026-01-30', 20, 20], ['2026-02-02', 20, 20], ['2026-02-03', 20, 20], ['2026-02-27', 10, 10]]);
    const b = k([['2026-01-05', 10, 10], ['2026-01-30', 10, 10], ['2026-02-03', 10, 10], ['2026-02-27', 10, 10]]);
    const items = (fee, tax) => [{ sym: 'A', k: a, weight: 50, fee, tax }, { sym: 'B', k: b, weight: 50, fee, tax }];
    const o = { start: '2026-01-01', end: '2026-12-31', amount: 1000, freq: 'monthly' };
    const r = B.rebalance(items(0, 0), o);
    assert.deepStrictEqual(list(r.events.map(e => [e.date, e.value, e.moved])), [['2026-02-03', 1500, 250]]);
    near(r.strategy.value, 1125); near(r.hold.value, 1000);
    near(r.parts[0].now, 375 / 1125 * 100);
    const c = B.rebalance(items(1, 2), o), v0 = 1000 / 1.01, before = v0 * 1.5, e = c.events[0];
    near(e.value + (v0 - e.value / 2) * 0.03 + (e.value / 2 - v0 / 2) * 0.01, before, 1e-6);
    near(c.costs, 1000 - v0 + e.cost, 1e-6);
    assert.strictEqual(B.rebalance(items(0, 0), Object.assign({}, o, { freq: 'quarterly' })).events.length, 0);
    assert.ok(B.rebalance(items(0, 0), Object.assign({}, o, { start: '2027-01-01' })).error);
  });
  await t('輪動：依前一日排名、當月首日收盤換股；停止交易的持股保留', () => {
    const dates = ['2026-01-29', '2026-01-30', '2026-02-02', '2026-02-27', '2026-03-02', '2026-03-31'];
    const mk = o => ({ dates, stocks: Object.entries(o).map(([sym, closes]) => ({ sym, name: '', etf: false, closes })) });
    const o = { start: '2026-01-01', end: '2026-12-31', amount: 1000, n: 1, top: 1, rate: () => ({ fee: 0, tax: 0 }) };
    // 1/30 排名 A 最強（2/2 才變強的 B 不可提前選到）；2/27 排名 B 最強
    const r = B.rotate(mk({ A: [10, 12, 10, 10, 20, 20], B: [10, 10, 20, 30, 30, 60] }), o);
    assert.deepStrictEqual(list(r.events.map(e => [e.date, e.picks[0].sym])), [['2026-02-02', 'A'], ['2026-03-02', 'B']]);
    near(r.strategy.value, 1000 / 10 * 20 / 30 * 60);
    near(r.hold.value, 500 * 2 + 500 * 3);
    const fee = B.rotate(mk({ A: [10, 12, 10, 10, 20, 20], B: [10, 10, 20, 30, 30, 60] }), Object.assign({}, o, { rate: () => ({ fee: 1, tax: 2 }) }));
    near(fee.strategy.value, 1000 / 1.01 * 2 * 0.97 / 1.01 * 2, 1e-6);
    const halt = B.rotate(mk({ A: [10, 12, 10, 10, null, null], B: [10, 10, 20, 30, 30, 60] }), o);
    assert.strictEqual(halt.events.length, 1); near(halt.strategy.value, 1000);
    const halt2 = B.rotate(mk({ A: [10, 13, 10, 10, null, null], C: [10, 12, 10, 10, 10, 10], B: [10, 10, 20, 30, 30, 60] }), Object.assign({}, o, { top: 2 }));
    assert.deepStrictEqual(list(halt2.events[1].picks.map(x => x.sym)), ['B']); assert.strictEqual(halt2.events[1].locked, 1);
    near(halt2.strategy.value, 500 + 500 * 2);
    assert.ok(B.rotate(mk({ A: [1, 1, 1, 1, 1, 1] }), Object.assign({}, o, { n: 100 })).error);
  });
  await t('loadMarket：全市場收盤價套用分割還原，讀取失敗回傳 null 且可重試', async () => {
    let ok = false;
    const { exports: RR } = loadScript('assets/js/mklab-returns.js', {
      fetch: async () => ({ ok, status: 500, json: async () => ({ dates: ['2026-03-24', '2026-03-25', '2026-03-31'], etf: ['0000'], names: { '0000': '測' }, stocks: { '0000': [440, null, 20], A1: [1, 2, 3] }, actions: { '0000': [SPLIT] } }) }),
      window: { MKLAB: { data: {} } },
    });
    assert.strictEqual(await RR.loadMarket('tw'), null);
    ok = true;
    assert.deepStrictEqual(list((await RR.loadMarket('tw')).stocks), [{ sym: '0000', name: '測', etf: true, closes: [20, null, 20] }, { sym: 'A1', name: '', etf: false, closes: [1, 2, 3] }]);
  });
  await t('策略：預設費率依市場與商品類型', () => {
    const c = s => { const x = B.defaultCosts(s); return [x.fee, x.tax]; };
    assert.deepStrictEqual([c('2330'), c('0050'), c('00679B'), c('9105'), c('AAPL')], [[0.1425, 0.3], [0.1425, 0.1], [0.1425, 0], [0.1425, 0.1], [0, 0]]);
  });
  await t('頁面使用的 MKLAB.data.* 都必須由 data-client.js 匯出（曾漏掉 macro）', () => {
    const data = loadScript('assets/js/data-client.js').window.MKLAB.data;
    const files = fs.readdirSync(ROOT).filter(f => f.endsWith('.html')).map(f => path.join(ROOT, f))
      .concat(fs.readdirSync(path.join(ROOT, 'assets/js')).filter(f => f.endsWith('.js')).map(f => path.join(ROOT, 'assets/js', f)));
    const missing = new Set();
    for (const f of files) {
      for (const m of fs.readFileSync(f, 'utf8').matchAll(/\bMKLAB\.data\.(\w+)\s*\(/g)) {
        if (typeof data[m[1]] !== 'function') missing.add(path.basename(f) + ':' + m[1]);
      }
    }
    assert.deepStrictEqual([...missing], []);
  });
  console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
  process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();
})();

// ═══ 原檔：test_valuation.js（PR-13 併入）═══
(function () {
// 估值指標與 DCF 測試：node tests/test_valuation.js
const assert = require('assert');
const V = require('../assets/js/valuation.js');

let pass = 0, fail = 0;
function t(name, fn) {
  try { fn(); pass++; console.log('PASS  ' + name); }
  catch (e) { fail++; console.log('FAIL  ' + name + '\n      ' + e.message); }
}
const close = (a, b, eps) => assert.ok(Math.abs(a - b) <= (eps || 1e-6), `expected ${b}, got ${a}`);

// ---------- 基本統計與工具 ----------
t('median 奇數／偶數／空值', () => {
  assert.strictEqual(V.median([3, 1, 2]), 2);
  assert.strictEqual(V.median([4, 1, 2, 3]), 2.5);
  assert.strictEqual(V.median([null, undefined, 'x']), null);
});

t('grahamNumber：√(22.5 × EPS × 每股淨值)；EPS ≤ 0 或 PB ≤ 0 為 null', () => {
  close(V.grahamNumber(4, 100, 2), Math.sqrt(4500));
  assert.strictEqual(V.grahamNumber(0, 100, 2), null);
  assert.strictEqual(V.grahamNumber(4, 100, 0), null);
});

t('industryMedian：範圍外的值不計入；樣本不足時該產業為 null', () => {
  const rows = [
    { ind: 'A', pe: 10 }, { ind: 'A', pe: 20 }, { ind: 'A', pe: 30 },
    { ind: 'B', pe: 50 },
    { ind: 'C', pe: 999 },
  ];
  const m = V.industryMedian(rows, 'ind', 'pe', [0, 100], 3);
  assert.strictEqual(m.byGroup.A, 20);
  assert.strictEqual(m.byGroup.B, null);
  assert.strictEqual(m.overall, 25);
});

// ---------- 估值指標：防止誇大 ----------
const medians = {
  pe: { byGroup: { A: 15 }, overall: 14 },
  pb: { byGroup: { A: 2 }, overall: 1.5 },
};

t('valuationRow：EPS 由股價 ÷ 報告 PE 推算（與股價同時點），不採用獨立 EPS 欄位', () => {
  // 股價 100、PE 20 → EPS 5；PE 合理價 = 5 × 15 = 75
  const r = V.valuationRow({ price: 100, pe: 20, pb: 2.5, divPct: 4, group: 'A' }, medians, { targetYieldPct: 5 });
  close(r.pe, 75);
  // PB 2.5 → 每股淨值 40；PB 合理價 = 40 × 2 = 80
  close(r.pb, 80);
  // 殖利率 4% ÷ 目標 5% → 股價 × 0.8 = 80
  close(r.yield, 80);
  close(r.graham, Math.sqrt(22.5 * 5 * 40));
  assert.strictEqual(r.methods, 4);
  // 候選值 Graham 67.08、PE 75、PB 80、殖利率 80 → 中位數 (75+80)/2
  close(r.ref, 77.5);
});

t('valuationRow：PE 低於 5（疑似一次性獲利）不計入 PE 與 Graham', () => {
  const r = V.valuationRow({ price: 100, pe: 3, pb: 2.5, divPct: null, group: 'A' }, medians);
  assert.strictEqual(r.pe, null);
  assert.strictEqual(r.graham, null);
  assert.ok(r.methods <= 2);
});

t('valuationRow：PB 低於 0.3（資產減損或資料異常）不計入 PB 與 Graham', () => {
  const r = V.valuationRow({ price: 100, pe: 15, pb: 0.1, divPct: null, group: 'A' }, medians);
  assert.strictEqual(r.pb, null);
  assert.strictEqual(r.graham, null);
});

t('valuationRow：殖利率只用報告殖利率（百分比），不再以單次現金股利放大', () => {
  const r = V.valuationRow({ price: 50, pe: 15, pb: 2, divPct: 40, group: 'A' }, medians);
  assert.strictEqual(r.yield, null);   // 40% 超出 0.5–15% 範圍
});

t('valuationRow：可用方法少於 2 個時不給綜合參考價', () => {
  const r = V.valuationRow({ price: 100, pe: null, pb: null, divPct: null, group: 'A' }, medians);
  assert.strictEqual(r.ref, null);
  assert.strictEqual(r.upside, null);
});

t('valuationRow：離譜的合理價（超過股價 5 倍）不計入綜合參考價', () => {
  // PE 合理價 = (100÷5)×15 = 300 = 股價 3 倍（保留）；PB 合理價若超過 5 倍則排除
  const med = { pe: { byGroup: { A: 60 }, overall: 60 }, pb: { byGroup: { A: 10 }, overall: 10 } };
  const r = V.valuationRow({ price: 100, pe: 5, pb: 0.5, divPct: 3, group: 'A' }, med);
  assert.ok(r.ref === null || r.ref <= 500, 'ref must stay within 5x of price');
  if (r.pb !== null) assert.ok(r.pb > 500, 'PB 合理價應超過 5 倍而被排除（測試前提）');
});

t('referenceValue：只取股價 0.2–5 倍之間的候選值之中位數', () => {
  close(V.referenceValue(100, [50, 120, 900, 80]), 80);   // 900 被排除 → [50,80,120] 中位數 80
  assert.strictEqual(V.referenceValue(100, [900, 800]), null);
});

// ---------- DCF：5 年 ----------
t('dcf 封閉解：FCF 固定（g=0）、永續 0%、WACC 10%', () => {
  // 每年 100，共 5 年：PV = 100 × 年金係數(10%,5) = 379.0787
  // TV = 100 × 1 ÷ 10% = 1000，PV(TV) = 1000 ÷ 1.1^5 = 620.9213
  // EV = 1000；股數 100 → 每股 10
  const r = V.dcf({ fcf0: 100, g: 0, gT: 0, wacc: 10, shares: 100, netDebt: 0 });
  assert.ok(r.ok);
  close(r.pvFcf, 379.078676, 1e-3);
  close(r.pvTv, 620.921323, 1e-3);
  close(r.ev, 1000, 1e-3);
  close(r.perShare, 10, 1e-3);
  assert.strictEqual(r.fcfs.length, 5);
});

t('dcf：只有 5 年明確預測（不再有 10 年或第二階段成長率）', () => {
  const r = V.dcf({ fcf0: 100, g: 10, gT: 2, wacc: 9, shares: 100, netDebt: 0 });
  close(r.fcfs[0].fcf, 110);
  close(r.fcfs[4].fcf, 100 * Math.pow(1.1, 5), 1e-9);
  assert.strictEqual(r.fcfs.length, 5);
});

t('dcf：淨負債從 EV 扣除', () => {
  const base = { fcf0: 100, g: 0, gT: 0, wacc: 10, shares: 100 };
  close(V.dcf(Object.assign({}, base, { netDebt: 0 })).perShare - V.dcf(Object.assign({}, base, { netDebt: 500 })).perShare, 5, 1e-9);
});

t('dcf：WACC ≤ 永續成長率、FCF ≤ 0、股數 ≤ 0、缺參數皆不計算並說明原因', () => {
  // 提供必要參數以隔離要測試的錯誤原因
  const baseFull = { fcf0: 100, g: 5, gT: 2, wacc: 9, shares: 100, netDebt: 0 };
  // WACC ≤ 永續成長率
  assert.ok(V.dcf(Object.assign({}, baseFull, { gT: 3, wacc: 3 })).reason.indexOf('折現率') >= 0);
  // FCF ≤ 0
  assert.ok(V.dcf(Object.assign({}, baseFull, { fcf0: -10 })).reason.indexOf('自由現金流') >= 0);
  // 股數 ≤ 0
  assert.strictEqual(V.dcf(Object.assign({}, baseFull, { shares: 0 })).ok, false);
  // 缺少淨負債
  assert.ok(V.dcf(Object.assign({}, baseFull, { netDebt: null })).reason.indexOf('缺少淨負債') >= 0);
  // 缺少股數
  assert.ok(V.dcf(Object.assign({}, baseFull, { shares: null })).reason.indexOf('缺少參數：shares') >= 0);
});

t('inputWarnings：極端假設會給提醒（永續成長率、折現率、終值佔比）', () => {
  const w = V.inputWarnings({ g: 5, gT: 29, wacc: 30 }, { tvShare: 94 });
  assert.ok(w.some(x => x.indexOf('永續成長率') >= 0));
  assert.ok(w.some(x => x.indexOf('折現率超過 15%') >= 0));
  assert.ok(w.some(x => x.indexOf('終值佔') >= 0));
  assert.strictEqual(V.inputWarnings({ g: 5, gT: 2.5, wacc: 9 }, { tvShare: 60 }).length, 0);
});

// ---------- 驗證案例：Datafin 截圖（2026-11 公開畫面） ----------
// 截圖參數：Year1 138,707.04、Year2 148,943.62（百萬美元）；淨負債 16,204；股數約 14,768 百萬股
// 截圖結果：每股公允價值 $458.31，折現率 30%，終值隱含永續成長約 29%，終值佔 EV 約 94%
const DF = { fcf0: 138707.04 / 1.0738, g: 7.38, netDebt: 16204, shares: 14768 };

t('驗證：引擎可精確重現 Datafin 每股 $458.31（證明計算公式正確）', () => {
  const r = V.dcf(Object.assign({}, DF, { wacc: 30, gT: 29 }));
  close(r.perShare, 458.31, 0.05);
  close(r.tvShare, 94.4, 0.1);
  assert.ok(r.warnings.length >= 2, '極端假設應觸發提醒');
});

t('驗證：同一現金流、合理假設（WACC 9%、永續 2.5%）每股約 $169，遠低於 $458', () => {
  const r = V.dcf(Object.assign({}, DF, { wacc: 9, gT: 2.5 }));
  close(r.perShare, 168.71, 0.05);
  assert.ok(r.perShare < 458.31 * 0.5, 'Datafin 的 +80% 安全邊際完全來自假設');
});

t('驗證：永續成長率每提高 1 個百分點，每股價值明顯上升（敏感度存在）', () => {
  const a = V.dcf(Object.assign({}, DF, { wacc: 9, gT: 2.5 })).perShare;
  const b = V.dcf(Object.assign({}, DF, { wacc: 9, gT: 3.5 })).perShare;
  assert.ok(b > a * 1.05);
});

// ---------- 敏感度 ----------
t('sensitivity：維度正確、中心點與單次計算一致、WACC ≤ gT 為 null', () => {
  const base = { fcf0: 100, g: 8, gT: 2, wacc: 9, shares: 100, netDebt: 0 };
  const grid = V.sensitivity(base, [8, 9, 10], [1, 2, 3]);
  assert.strictEqual(grid.length, 3);
  assert.strictEqual(grid[0].length, 3);
  close(grid[1][1], V.dcf(base).perShare, 1e-9);
  const g2 = V.sensitivity(base, [1, 9], [2, 3]);
  assert.strictEqual(g2[0][0], null);
  assert.ok(g2[1][0] !== null);
});

// ---------- 現金流資料整理 ----------
t('toMillions / ttmSum / fcfFromCashFlow 基本行為', () => {
  assert.strictEqual(V.toMillions(259303804, 'thousand'), 259303.804);
  assert.strictEqual(V.toMillions(null, 'thousand'), null);
  assert.strictEqual(V.ttmSum([1, 2, 3, 4]), 10);
  assert.strictEqual(V.ttmSum([1, 2, 3]), null);
  assert.strictEqual(V.fcfFromCashFlow(100, -30), 70);
  assert.strictEqual(V.fcfFromCashFlow(100, null), null);
});

console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 漲跌顏色（全站共用 chgClass／chgLine，台灣慣例：漲紅 up、跌綠 down）═══
(function () {
const fs = require('fs'), path = require('path'), assert = require('assert');
const { loadScript, ROOT } = require('./_js');
const { chgClass, chgLine, COLUMNS } = loadScript('assets/js/mklab-core.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS', name); } catch (e) { fail++; console.log('FAIL', name, '::', e.message); } }

t('chgClass：漲 up、跌 down、持平 flat、缺值不上色', () => {
  assert.strictEqual(chgClass(9.39), 'up');
  assert.strictEqual(chgClass(-0.06), 'down');
  for (const v of [0, 0.001, -0.001]) assert.strictEqual(chgClass(v), 'flat');
  for (const v of [null, undefined, NaN, '']) assert.strictEqual(chgClass(v), '');
});

t('chgLine：1D 與 20D 各自依正負上色（KOSPI 1D 跌、20D 漲）', () => {
  assert.strictEqual(chgLine([['1D', -0.06], ['20D', 9.39]]),
    '<span class="down">1D -0.06%</span> · <span class="up">20D +9.39%</span>');
  assert.strictEqual(chgLine([['1D', 0.48], ['20D', null]]),
    '<span class="up">1D +0.48%</span> · <span class="">20D -</span>');
});

t('折溢價欄以實際資料欄取值，才能正確上色與排序', () => {
  assert.strictEqual(COLUMNS.premium_discount.key, 'premium_discount_pct');
});

t('ETF 費率：只採官方核實值，級距算法未寫明者顯示範圍', () => {
  const { etfFee } = loadScript('assets/js/mklab-core.js').exports;
  const part = method => ({ method, tiers: [], notes: '官方', source_url: 'https://www.twse.com.tw/' });
  const fund = (e, verified = true) => ({ fee_verified: verified, management_fee: part('tier_basis_unstated'),
    custody_fee: part('fixed'), effective_fee: e, legacy: { stocks_fee: { total_fee: 9 } } });
  const show = r => ['management_fee', 'custody_fee', 'total_fee'].map(k => COLUMNS[k].fmt(r));
  assert.deepStrictEqual(show(etfFee(fund({ management_fee_pct: 0.3, custody_fee_pct: 0.035, total_fee_pct: 0.335 }))),
    ['0.30%', '0.035%', '0.335%（官方）']);
  assert.deepStrictEqual(show(etfFee(fund({ management_fee_pct: null, management_fee_range_pct: [0.2, 0.21], custody_fee_pct: 0.05, total_fee_pct: null }))),
    ['0.200～0.210%', '0.05%', '0.250～0.260%（官方）']);
  assert.deepStrictEqual(show(etfFee(fund({ management_fee_pct: 0.3 }, false))), ['-', '-', '-']);
  assert.deepStrictEqual(show(etfFee(undefined)), ['-', '-', '-']);
});

t('已造訪連結的紫色不得蓋過導覽與按鈕的顏色（須以 :where 降低權重）', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/component.css'), 'utf8');
  assert.ok(css.includes('a:where(:visited)') && !/(^|\})\s*a:(visited|hover)\s*\{/m.test(css));
});

console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ ETF 篩選（assets/js/etf-screener.js）═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const core = loadScript('assets/js/mklab-core.js').exports;
const strategyTemplates = require('../assets/js/strategy-templates.js');
const filterFields = require('../assets/js/filter-fields.js');
const etf = loadScript('assets/js/etf-screener.js', { window: { MKLAB: { etfFee: core.etfFee, strategyTemplates, filterFields } } }).exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS', name); } catch (e) { fail++; console.log('FAIL', name + ' :: ' + e.message); } }
const today = new Date('2026-12-27T00:00:00');
const row = {
  sym: '0050', categories: ['market_cap'], total_fee: 0.1, net_assets_100m: 24191, avg_value_1m: 14070, beneficiaries: 4172130,
  premium_discount_pct: -0.4, listing_date: '2003-06-30', div: 2.1, freq: '半年配', chg_3m: -5, chg_1y: 40, rsi14: 38,
  price: 89, ma30: 92, k_value: 61, d_value: 56, pos52w_level: 3, issuer_short: '元大', top10_weight: 70,
  items: [['2330', '台積電', 50.5], ['2454', '聯發科', 5]],
};
const ok = (values, cats = [], r = row) => etf.pass(r, cats, values, today);

t('條件留空＝不限；類型任一符合即可', () => {
  assert(ok({}) && ok({}, ['bond', 'market_cap']) && !ok({}, ['bond']));
});
t('門檻條件：單位換算（億／日、萬人）與上下限', () => {
  assert(ok({ e_val: '140' }) && !ok({ e_val: '141' }));
  assert(ok({ e_ben: '417' }) && !ok({ e_ben: '418' }));
  assert(ok({ e_fee: '0.1' }) && !ok({ e_fee: '0.09' }));
  assert(ok({ e_prem: '0.4' }) && !ok({ e_prem: '0.3' }));
  assert(ok({ e_age: '23' }) && !ok({ e_age: '24' }));
  assert(ok({ e_perf: '-6' }) && !ok({ e_perf: '0' }) && ok({ e_period: 'chg_1y', e_perf: '0' }));
});
t('啟用條件時缺值不通過；費率只有範圍時用上限比較', () => {
  assert(!ok({ e_div: '0' }, [], { ...row, div: null }));
  const ranged = { ...row, total_fee: null, total_fee_range: [0.2, 0.3] };
  assert(ok({ e_fee: '0.3' }, [], ranged) && !ok({ e_fee: '0.25' }, [], ranged));
});
t('技術面、配息頻率、投信', () => {
  assert(!ok({ e_ma: 'ma30' }) && ok({ e_kd: 'above' }) && !ok({ e_kd: 'high' }) && !ok({ e_pos: 'low' }) && !ok({ e_pos: 'high' }));
  assert(ok({ e_freq: '半年配' }) && !ok({ e_freq: '月配' }) && ok({ e_issuer: '元大' }) && !ok({ e_issuer: '國泰' }));
  assert.deepStrictEqual(['月配息', '月配', '年配息', '半年配息', '不配息', '其他（官方未分類）', null].map(etf.normFreq),
    ['月配', '月配', '年配', '半年配', '不配息', null, null]);
});
t('成份股：代號或名稱查詢、權重門檻、前十大合計', () => {
  assert(ok({ e_hold: '2330', e_holdw: '50' }) && !ok({ e_hold: '2330', e_holdw: '51' }) && ok({ e_hold: '聯發' }) && !ok({ e_hold: '2317' }));
  assert.strictEqual(etf.top10Weight(row.items), 55.5);
  assert(ok({ e_top10: '70' }) && !ok({ e_top10: '69' }));
});
t('評分條件：等級為「該級以上」；沒有總分的不通過，並標出原因', () => {
  const graded = { ...row, etf_grade: 'B', etf_score: 70 };
  assert(ok({ e_grade: 'B' }, [], graded) && ok({ e_grade: 'C' }, [], graded) && !ok({ e_grade: 'A' }, [], graded));
  assert(ok({ e_score: '70' }, [], graded) && !ok({ e_score: '71' }, [], graded));
  assert(!ok({ e_grade: 'C' }) && !ok({ e_score: '0' }) && ok({}));
});
t('美股 ETF：分數併上行情，類型與搜尋篩選', () => {
  const rows = etf.buildUsRows({ etfs: [{ sym: 'VOO', price: 500, yield: 1.1 }] }, { etfs: [
    { sym: 'VOO', name: 'Vanguard S&P 500', asset_class: 'equity', status: 'ok', score: 80, grade: 'A', rank: 2, group_size: 88, ret_250d: 12 },
    { sym: 'GLD', name: 'Gold', asset_class: 'commodity', status: 'not_scored', score: null, grade: null, rank: null }] });
  assert.strictEqual(rows[0].price, 500);
  assert.strictEqual(core.COLUMNS.etf_grade.fmt(rows[1]), '不評分');
  assert.strictEqual(core.COLUMNS.etf_rank.fmt(rows[0]), '2/88');
  const pick = v => rows.filter(r => etf.passUs(r, v)).map(r => r.sym);
  assert.deepStrictEqual(pick({ cls: 'equity' }), ['VOO']);
  assert.deepStrictEqual(pick({ cls: 'any', grade: 'A' }), ['VOO']);
  assert.deepStrictEqual(pick({ cls: 'any', q: 'gol' }), ['GLD']);
});
t('美股 ETF：均線與 RSI 篩選，缺值不通過；均線欄位已登錄並顯示', () => {
  const rows = etf.buildUsRows({ etfs: [{ sym: 'A', price: 110 }, { sym: 'B', price: 90 }] }, { etfs: [
    { sym: 'A', ma50: 100, ma200: 95, rsi14: 60 }, { sym: 'B', ma50: 100, ma200: 105, rsi14: 40 }, { sym: 'C', ma50: null, ma200: null, rsi14: null }] });
  const pick = v => rows.filter(r => etf.passUs(r, v)).map(r => r.sym).join();
  assert.strictEqual(pick({ ma: 'any', rsi: '' }), 'A,B,C');
  assert.strictEqual(pick({ ma: 'ma50' }), 'A');
  assert.strictEqual(pick({ ma: 'ma200' }), 'A');
  assert.strictEqual(pick({ ma: 'bull' }), 'A');
  assert.strictEqual(pick({ rsi: '40' }), 'A,B');
  assert.strictEqual(pick({ rsi: '50' }), 'A');
  const src = require('fs').readFileSync(require('path').join(__dirname, '..', 'assets', 'js', 'table-views.js'), 'utf8');
  assert(/usEtfScrTable[\s\S]*?'price', 'ma50', 'ma200'/.test(src), '美股 ETF 表格沒有均線欄');
  ['ma50', 'ma200', 'rsi14'].forEach(c => assert(core.COLUMNS[c], '未登錄欄位 ' + c));
});
t('模板只用已知欄位；啟用條件對應的欄位都已登錄', () => {
  Object.values(etf.TEMPLATES).forEach(tp => Object.keys(tp.values).forEach(k => assert(etf.FIELDS.includes(k), k)));
  const every = Object.assign(...Object.values(etf.TEMPLATES).map(tp => ({ ...tp.values })),
    { e_val: '1', e_ben: '1', e_kd: 'above', e_pos: 'low', e_hold: '2330', e_top10: '50', e_issuer: '元大', e_period: 'chg_1y' });
  etf.extraCols(every).forEach(c => assert(core.COLUMNS[c], '未登錄欄位 ' + c));
  assert.strictEqual(etf.extraCols({}).length, 0);
});
t('實際資料：每個模板都篩得出結果', () => {
  const fs = require('fs'), path = require('path');
  const read = n => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'data', n + '.json'), 'utf8'));
  const rows = etf.buildRows({ meta: read('etf-meta'), cls: read('etf-classified'), stocks: read('stocks'),
    holdings: read('etf-holdings'), nav: read('etf-nav'), yields: read('etf-yield'), fees: read('tw-etf-fees'),
    score: read('tw-etf/summary/tw-etf-score') });
  assert(rows.length > 100);
  assert(rows.filter(r => r.etf_score != null).length > 100, '評分沒有併到列上');
  const counts = Object.entries(etf.TEMPLATES).map(([name, tp]) => [name, rows.filter(r => etf.pass(r, tp.cats, tp.values)).length]);
  console.log('  模板符合檔數', JSON.stringify(Object.fromEntries(counts)), '投信', new Set(rows.map(r => r.issuer_short)).size);
  assert.strictEqual(counts[0][1], rows.length);
});

console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();


// ═══ 篩選列（assets/js/filter-bar.js）與個股條件新舊格式 ═══
(function () {
const assert = require('assert');
const { chipText } = require('../assets/js/filter-bar.js');
const rules = require('../assets/js/screener-rules.js');
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
t('條件標籤：空白與「不限」不列；單位、下拉選項、報酬期間', () => {
  assert.strictEqual(chipText({ value: '', label: 'PE≤' }), '');
  assert.strictEqual(chipText({ value: 'any', label: 'KD ', optionText: '不限' }), '');
  assert.strictEqual(chipText({ value: '5', label: '報酬≥', unit: '%', withText: '近 3 月' }), '近 3 月 報酬≥5%');
  assert.strictEqual(chipText({ value: 'ma5', label: '', optionText: '站上5MA' }), '站上5MA');
});
t('新格式（v:2）空欄＝不限，超出舊滑桿範圍的數值照樣生效；舊示警的 60／20／0 仍是不限', () => {
  const s = { pe: 70, pb: 25, roe: -2, chg: -12, ma5: 1, price: 2 };
  const blank = { v: 2, pe: null, pb: null, div: null, roe: null, roa: null, rsi: null, chg: null, cap: null, ma: 'any', vr: null, ind: 'any' };
  assert(rules.passStock(s, blank) && rules.describe(blank) === '');
  assert(rules.passStock(s, { ...blank, pe: 80 }) && !rules.passStock(s, { ...blank, pe: 65 }));
  assert(!rules.passStock(s, { ...blank, roe: 0 }) && rules.passStock(s, { ...blank, chg: -15 }));
  assert.strictEqual(rules.describe({ ...blank, pe: 80, roe: 0 }), 'PE≤80、ROE≥0');
  const old = { pe: 60, pb: 20, div: 0, roe: 0, roa: 0, rsi: 0, chg: -10, cap: 0, ma: 'any', ind: 'any' };
  assert(rules.passStock(s, old) && rules.describe(old) === '');
});
t('條件欄位由清單產生：每個分組在頁面有佔位、id 不重複、個股條件名稱與 passStock 對得上', () => {
  const fields = require('../assets/js/filter-fields.js');
  const html = require('fs').readFileSync(require('path').join(__dirname, '..', 'mklab-stock-screener.html'), 'utf8');
  const all = Object.values(fields.LISTS).flat();
  assert.strictEqual(new Set(all.map(f => f.id)).size, all.length);
  Object.entries(fields.LISTS).forEach(([list, defs]) => new Set(defs.map(f => f.g)).forEach(g => {
    assert(html.includes(`data-fields="${list}:${g}"`), list + ':' + g + ' 沒有佔位');
    assert(defs.filter(f => f.g === g).every(f => fields.html(list + ':' + g).includes(`id="${f.id}"`)));
  }));
  const rulesSource = require('fs').readFileSync(require('path').join(__dirname, '..', 'assets', 'js', 'screener-rules.js'), 'utf8');
  fields.LISTS.stock.forEach(f => assert(rulesSource.includes('f.' + f.id.slice(2)), f.id + ' 沒有判斷式'));
});
t('篩選頁每個條件控制項都在某個展開面板內，且頁面有載入 filter-bar.js', () => {
  const html = require('fs').readFileSync(require('path').join(__dirname, '..', 'mklab-stock-screener.html'), 'utf8');
  assert(html.includes('assets/js/filter-bar.js'));
  ['stockBar', 'etfBar', 'usEtfBar'].forEach(id => {
    const bar = html.slice(html.indexOf(`id="${id}"`), html.indexOf('<div class="table-wrap"', html.indexOf(`data-g="col" hidden`, html.indexOf(`id="${id}"`))));
    const buttons = [...bar.matchAll(/<button type="button" data-g="(\w+)">/g)].map(m => m[1]);
    const panels = [...bar.matchAll(/class="fpanel" data-g="(\w+)" hidden/g)].map(m => m[1]);
    assert(buttons.length && buttons.join() === panels.join(), id + ' 按鈕與面板不一致');
  });
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();


// ═══ OpenBar 借鏡項目：回測績效指標、產業熱力圖資料 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const CHART = loadScript('assets/js/mklab-chart.js').window.MKLAB.chart;
const B = loadScript('assets/js/mklab-backtest.js', { window: { MKLAB: { chart: CHART } } }).exports;
const M = loadScript('assets/js/mklab-echarts.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const near = (a, b) => assert(Math.abs(a - b) < 1e-9, a + ' ≠ ' + b);
const k = closes => ({ actions: [], applied: [], rows: closes.map((c, i) => ({ d: B.addDays('2026-01-01', i), o: c, h: c, l: c, c, raw: c })) });
const o = { start: '2026-01-01', end: '2026-12-31', amount: 1000, fee: 0, tax: 0 };

t('資產序列比日期多一個投入金額，回撤序列最低點＝最大回撤', () => {
  const r = B.runStrategy(k([10, 11, 9, 12, 8, 13]), 'dip', { times: 2, drop: 50 }, o);
  assert.strictEqual(r.dates.length, r.strategy.equity.length - 1);
  assert.strictEqual(r.hold.equity.length, r.strategy.equity.length);
  near(Math.min(...B.drawdownSeries(r.strategy.equity)), r.strategy.drawdown);
});
t('夏普值：不足 20 個日報酬為 null，足夠時＝平均÷樣本標準差×√252', () => {
  assert.strictEqual(B.runStrategy(k([10, 11, 12, 13]), 'dip', { times: 2, drop: 50 }, o).strategy.sharpe, null);
  const r = B.runStrategy(k(Array.from({ length: 30 }, (_, i) => 100 + (i % 3))), 'dip', { times: 2, drop: 50 }, o);
  const e = r.strategy.equity, ret = e.slice(1).map((v, i) => v / e[i] - 1);
  const mean = ret.reduce((a, b) => a + b, 0) / ret.length;
  const sd = Math.sqrt(ret.reduce((s, x) => s + (x - mean) ** 2, 0) / (ret.length - 1));
  near(r.strategy.sharpe, mean / sd * Math.sqrt(252));
});
t('獲利因子：只算已完成交易；沒有虧損交易時為 null', () => {
  const p = { fast: 1, slow: 3 };
  const lose = B.runStrategy(k([10, 10, 10, 9, 12, 14, 15, 9, 8, 8]), 'ma', p, o);
  assert.strictEqual(lose.profitFactor, 0);
  const win = B.runStrategy(k([10, 10, 10, 9, 12, 14, 18, 25, 24, 23, 23]), 'ma', p, o);
  assert(win.trades.length && win.trades.every(x => x.pnl > 0) && win.profitFactor === null);
});
t('熱力圖：只收有市值的一般股票，依產業加總並以大小加權漲跌', () => {
  const s = (sym, ind, cap, chg, type) => ({ sym, name: sym, ind, market_cap: cap, chg, price: 10, volume: cap / 100, security_type: type || 'stock' });
  const tree = M.tree([s('1', 'A', 100, 1), s('2', 'A', 300, 5), s('3', 'B', 1000, null), s('0050', 'A', 9999, 1, 'etf'), s('4', null, 50, 1), s('5', 'B', 0, 1)], 'cap');
  assert.strictEqual(JSON.stringify(tree.map(g => [g.ind, g.value, g.children.map(c => c.sym)])), JSON.stringify([['B', 1000, ['3']], ['A', 400, ['2', '1']]]));
  assert.strictEqual(tree[0].chg, null);
  near(tree[1].chg, 4);
  assert.strictEqual(M.tree([s('1', 'A', 100, 1)], 'value')[0].value, 10);
  assert.strictEqual(M.color(null), 'rgb(107,114,128)');
  assert.strictEqual(M.color(9.9), 'rgb(220,38,38)');
  assert.strictEqual(M.color(-9.9), 'rgb(22,163,74)');
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();


// ═══ 研究頁 K 線：RSI 與布林通道 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const CHART = loadScript('assets/js/mklab-chart.js').window.MKLAB.chart;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
t('布林通道＝20 日均線 ± 2 個母體標準差，不足 20 筆為 null', () => {
  const closes = Array(19).fill(10).concat(11), band = CHART.boll(closes, 20, 2);
  const mean = 10.05, sd = Math.sqrt((19 * 0.05 ** 2 + 0.95 ** 2) / 20);
  assert(Math.abs(band.UP[19] - (mean + 2 * sd)) < 1e-9 && Math.abs(band.LOW[19] - (mean - 2 * sd)) < 1e-9);
  assert.strictEqual(band.UP[18], null);
});
t('RSI：全漲為 100，漲跌各半為 50', () => {
  assert.strictEqual(CHART.rsi([1, 2, 3, 4], 3)[3], 100);
  assert.strictEqual(CHART.rsi([1, 2, 1], 2)[2], 50);
});
t('K 線圖長均線：開啟才畫 MA50／MA200，筆數不足的部分留空不補值', () => {
  let option;
  const chart = { setOption: o => { option = o; }, on() {}, resize() {}, dispose() {} };
  const C = loadScript('assets/js/mklab-chart.js', { globals: {
    echarts: { init: () => chart }, getComputedStyle: () => ({ getPropertyValue: () => '#000' }),
    MutationObserver: function () { this.observe = () => {}; this.disconnect = () => {}; },
    addEventListener() {}, removeEventListener() {},
  } }).window.MKLAB.chart;
  const data = Array.from({ length: 120 }, (_, i) => ({ time: 'd' + i, open: i + 1, high: i + 2, low: i, close: i + 1, volume: 1 }));
  const card = C.createCard({ clientWidth: 800, clientHeight: 460 }, data, {});
  const find = name => option.series.find(x => x.name === name);
  assert.strictEqual(find('MA50'), undefined);
  card.setLongMA(true);
  assert.strictEqual(find('MA50').data[48], null);
  assert.strictEqual(find('MA50').data[49], 25.5);
  assert(find('MA200').data.every(v => v === null));
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 研究頁三價位（fair-price.js）═══
(function () {
const assert = require('assert');
const F = require('../assets/js/fair-price.js');
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const stock = { price: 50, pe: 10, pb: 2, div: 4 };  // EPS 5、每股淨值 25
const rows = [8, 10, 12, 14, 16].map((pe, i) => ({ ind: 'A', pe, pb: i + 1 }));
const hist = { months: 18, price: [40, 50, 60], pe: [8, 10, 12] };
t('三價位：六種算法', () => {
  const m = F.methods(stock, hist, F.peers(rows, 'A'));
  assert.deepStrictEqual(m.pe, [50, 60, 70]);
  assert.deepStrictEqual(m.pb, [50, 75, 100]);
  assert.deepStrictEqual(m.div, [60, 80, 120]);
  assert(Math.abs(m.graham[1] - Math.sqrt(22.5 * 5 * 25)) < 1e-9 && m.graham[0] < m.graham[1]);
  assert.deepStrictEqual(m.price, [40, 50, 60]);
  assert.deepStrictEqual(m.peHist, [40, 50, 60]);
});
t('三價位：虧損、沒配息、歷史不足一年時該算法留空，少於 2 種不給綜合價', () => {
  const m = F.methods({ price: 50, pe: null, pb: 2, div: 0 }, { months: 6, price: [1, 2, 3] }, F.peers([], 'A'));
  assert.deepStrictEqual(Object.values(m), [null, null, null, null, null, null]);
  assert.strictEqual(F.combine(m, { pe: true }, 1), null);
});
t('三價位：ETF 只用股利法與歷史股價，一種就給價位', () => {
  const m = F.etfMethods({ months: 24, price: [40, 50, 60], div: null }, 50);
  assert.deepStrictEqual(m, { div: null, price: [40, 50, 60] });
  assert.deepStrictEqual(F.combine(m, { div: true, price: true }, 1, 1), [40, 50, 60]);
  assert.deepStrictEqual(F.etfMethods({ months: 6, price: [1, 2, 3], div: 2 }, 50), { div: [30, 40, 60], price: null });
  // 殖利率 3%～8% 之外不用股利法
  assert.strictEqual(F.etfMethods({ months: 6, div: 1 }, 50).div, null);
  assert.strictEqual(F.etfMethods({ months: 6, div: 5 }, 50).div, null);
});
t('三價位：同業太少改用全部；只平均開啟的算法，再乘安全邊際', () => {
  assert.deepStrictEqual(F.peers(rows, '沒有的產業').pe, [10, 12, 14]);
  const v = F.combine(F.methods(stock, hist, F.peers(rows, 'A')), { div: true, price: true }, 0.9);
  assert.deepStrictEqual(v, [45, 58.5, 81]);
  assert.strictEqual(F.verdict(45, v).text, '低於便宜價');
  assert.strictEqual(F.verdict(90, v).text, '高於昂貴價');
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ ETF 成分股加權指標與含息價格 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const R = loadScript('assets/js/mklab-returns.js').exports;
const core = loadScript('assets/js/mklab-core.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const near = (a, b) => assert(Math.abs(a - b) < 1e-9, a + ' ≠ ' + b);
t('成分股指標：本益比用加權調和平均，虧損不計；可算權重不到一半回傳 null', () => {
  const s = (pe, pb, roe, div) => ({ pe, pb, roe, div, security_type: 'stock' });
  const stocks = new Map([['1', s(10, 1, 20, 4)], ['2', s(20, 2, 10, 0)], ['3', s(null, 5, -5, null)]]);
  const m = core.holdingsSummary([{ c: '1', w: 30 }, { c: '2', w: 30 }, { c: '3', w: 20 }, { c: 'AAPL', w: 20 }], stocks);
  near(m.matched, 80);
  near(m.pe, 60 / (30 / 10 + 30 / 20));
  near(m.roe, (30 * 20 + 30 * 10 - 20 * 5) / 80);
  near(m.div, (30 * 4) / 60);
  const few = core.holdingsSummary([{ c: '1', w: 40 }, { c: 'AAPL', w: 60 }], stocks);
  assert.strictEqual(few.pe, null);
  assert.strictEqual(few.div, null);
});
t('含息價格：除息日前的價格依配息比例下調，等於配息再投入', () => {
  const k = R.parseHistory({ actions: [], rows: [['2026-03-02', 100, 100, 100, 100, 1], ['2026-03-03', 90, 90, 90, 90, 1], ['2026-03-04', 99, 99, 99, 99, 1]],
    dividends: [['2026-03-03', 10], ['2026-03-20', 5]] });
  const d = R.withDividends(k);
  near(d.rows[0].c, 90);
  near(d.rows[0].o, 90);
  near(d.rows[2].c, 99);
  assert.strictEqual(d.rows[0].raw, 100);
  near(k.rows[0].c, 100);  // 不改動原序列
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 回測與比較的大盤基準 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const B = loadScript('assets/js/mklab-backtest.js').exports;
const R = loadScript('assets/js/mklab-returns.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const near = (a, b) => assert(Math.abs(a - b) < 1e-9, a + ' ≠ ' + b);
const index = [{ d: '2026-03-02', o: 100, c: 102 }, { d: '2026-03-03', o: 103, c: 110 }, { d: '2026-03-04', o: null, c: 121 }];
t('大盤基準：開盤買進用開盤價（沒有時用前一日收盤），收盤買進用收盤價', () => {
  near(B.benchmark(index, ['2026-03-03', '2026-03-04'], 1000, true).pnlPct, (121 / 103 - 1) * 100);
  near(B.benchmark(index, ['2026-03-04'], 1000, true).pnlPct, 10);
  near(B.benchmark(index, ['2026-03-03', '2026-03-04'], 1000, false).pnlPct, 10);
  assert.strictEqual(B.benchmark(index, ['2026-03-03', '2026-03-04'], 1000, false).equity.length, 3);
});
t('大盤基準：指數資料沒涵蓋到就不比較', () => {
  assert.strictEqual(B.benchmark(index, ['2026-02-27', '2026-03-04'], 1000, false), null);
  assert.strictEqual(B.benchmark(index, ['2026-03-04', '2026-03-30'], 1000, false), null);
  assert.strictEqual(B.benchmarkDca(index, ['2026-02-02', '2026-03-03'], '2026-03-04'), null);
  near(B.benchmarkDca(index, ['2026-03-02', '2026-03-03'], '2026-03-04'), ((121 / 102 + 121 / 110) / 2 - 1) * 100);
});
t('大盤走勢線：起點晚於比較基準日時不畫', () => {
  const rows = [{ d: '2026-03-02', c: 100 }, { d: '2026-03-03', c: 110 }];
  near(R.benchmarkSeries(rows, '1y', '2026-03-02').final, 10);
  assert.strictEqual(R.benchmarkSeries(rows, '1y', '2026-01-05'), null);
  assert.strictEqual(R.benchmarkSeries(rows, '1y', null), null);
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 單筆投入選到非交易日 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const B = loadScript('assets/js/mklab-backtest.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const k = { actions: [], rows: [{ d: '2026-02-11', c: 100 }, { d: '2026-02-23', c: 110 }] };
t('單筆投入：假日改用前一個交易日，農曆年長假也找得到', () => {
  assert.strictEqual(B.lump(k, '2026-02-22', 1000).buy.d, '2026-02-11');
  assert.strictEqual(B.lump(k, '2026-02-23', 1000).buy.d, '2026-02-23');
  assert.strictEqual(B.dca(k, ['2026-02-20'], 1000).executed, 1);
});
t('單筆投入：早於資料起點或停牌期間仍不試算', () => {
  assert.strictEqual(B.lump(k, '2026-02-10', 1000), null);
  assert.strictEqual(B.lump({ rows: k.rows, actions: [{ halt_from: '2026-02-12', resume_date: '2026-02-23' }] }, '2026-02-16', 1000), null);
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 含息時改比報酬指數 ═══
(function () {
const assert = require('assert');
const { loadScript } = require('./_js');
const B = loadScript('assets/js/mklab-backtest.js').exports;
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const rows = [{ d: '2026-03-02', o: null, c: 100 }, { d: '2026-03-03', o: null, c: 110 }];
const tr = [{ d: '2026-03-02', o: null, c: 200 }, { d: '2026-03-03', o: null, c: 230 }];
const index = { name: '加權指數', rows: rows, tr: { name: '加權報酬指數', rows: tr } };
const calc = r => B.benchmark(r, ['2026-03-02', '2026-03-03'], 1000, false);
t('含息用報酬指數，不含息用價格指數', () => {
  const a = B.pickBenchmark(index, true, calc), b = B.pickBenchmark(index, false, calc);
  assert.deepStrictEqual([a.tr, a.index.name, Math.round(a.value.pnlPct)], [true, '加權報酬指數', 15]);
  assert.deepStrictEqual([b.tr, b.index.name, Math.round(b.value.pnlPct)], [false, '加權指數', 10]);
});
t('報酬指數缺這段期間時退回價格指數', () => {
  const short = { name: '加權指數', rows: rows, tr: { name: '加權報酬指數', rows: tr.slice(1) } };
  assert.strictEqual(B.pickBenchmark(short, true, calc).tr, false);
  assert.strictEqual(B.pickBenchmark({ name: 'x', rows: rows, tr: null }, true, calc).tr, false);
  assert.strictEqual(B.pickBenchmark(null, true, calc).value, null);
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

// ═══ 成績單白話結論 ═══
(function () {
const assert = require('assert');
const { boardVerdict } = require('../assets/js/mklab-signals.js');
let pass = 0, fail = 0;
function t(name, fn) { try { fn(); pass++; console.log('PASS ' + name); } catch (e) { fail++; console.log('FAIL ' + name + ' :: ' + e.message); } }
const board = (rate, thin) => ({ '20': { beat_index_rate: rate, thin: !!thin } });
t('20 日勝過大盤不到一半才提醒', () => {
  assert.ok(boardVerdict(board(37.8)).includes('37.8%'));
  assert.strictEqual(boardVerdict(board(50)), '');
});
t('樣本不足或缺大盤資料時不下結論', () => {
  assert.strictEqual(boardVerdict(board(10, true)), '');
  assert.strictEqual(boardVerdict(board(null)), '');
  assert.strictEqual(boardVerdict({}), '');
});
console.log(`\n合計 ${pass + fail} 項，PASS ${pass}，FAIL ${fail}`);
process.exitCode = Math.max(process.exitCode || 0, fail ? 1 : 0);
})();

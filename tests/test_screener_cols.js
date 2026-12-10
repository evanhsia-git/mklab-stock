// Screener 欄位勾選器：從頁面抽出邏輯，用假 localStorage/document 驗證（不需要瀏覽器）
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-screener.html'), 'utf8');
const core = fs.readFileSync(path.join(__dirname, '..', 'assets', 'js', 'mklab-core.js'), 'utf8');
const index = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const s = html.indexOf('// ===== 顯示欄位勾選器 ====='), e = html.indexOf('  let resTable=null;');
assert(s > 0 && e > s, '找不到欄位勾選器區塊');
const results = [];
const t = (n, f) => { try { f(); results.push(['PASS', n]); } catch (x) { results.push(['FAIL', n + '：' + x.message]); } };
function load(stored) {
  const store = stored ? { 'mklab.screener.cols.v2': JSON.stringify(stored) } : {};
  const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  const api = new Function('localStorage', 'document', html.slice(s, e) +
    '\nreturn {visibleCols, colPickPreset: (k)=>{colSel = k===\'all\'?COL_ALL.slice():k===\'none\'?[]:COL_DEFAULT.slice();saveColSel();}, COL_ALL, COL_DEFAULT, setSel:(v)=>{colSel=v;saveColSel();}};')(localStorage, {});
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
const us = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-us.html'), 'utf8');
const compare = fs.readFileSync(path.join(__dirname, '..', 'mklab-stock-compare.html'), 'utf8');

t('COLUMNS 登錄 chg_120d（120D 交易日欄，label 一致）', () => {
  const m = core.match(/chg_120d:\s*\{[^}]*\}/);
  assert(m, 'COLUMNS 缺 chg_120d');
  assert(m[0].includes("label:'120D'"), 'chg_120d label 必須為 120D');
});

t('COLUMNS 登錄 chg_ytd（美股 YTD，label 與全站統一）', () => {
  const m = core.match(/chg_ytd:\s*\{[^}]*\}/);
  assert(m, 'COLUMNS 缺 chg_ytd');
  assert(m[0].includes("label:'YTD'"), 'chg_ytd label 必須為 YTD');
});

t('industry 成分股表含 chg_120d（5D/20D/60D/120D/180D 完整交易日家族）', () => {
  const m = industry.match(/cols:\s*\['sym',\s*'name',[^\]]*\]/);
  assert(m, '找不到成分股表 cols');
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d'].forEach(c => assert(m[0].includes("'" + c + "'"), c));
});

t('industry 產業主表與熱力圖切換交易日欄位（不再顯示 w1/m1/m3/m6/y1 舊欄）', () => {
  const perf = industry.match(/perfTable = MKLAB\.DataTable\('indPerfTable',\s*\{[^}]*cols:\s*\[[^\]]*\]/);
  assert(perf, '找不到 perfTable');
  ['chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d'].forEach(c => assert(perf[0].includes("'" + c + "'"), c));
  assert(perf[0].includes("'chg1y'"), 'chg1y（顯示 1Y，key 映射 chg_1y）');
  ['w1', 'm1', 'm3', 'm6', 'y1'].forEach(c => assert(!perf[0].includes("'" + c + "'"), '舊欄 ' + c + ' 仍在 perfTable'));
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

t('美股股票表含 YTD（chg_ytd）——顯示名與全站統一', () => {
  const m = us.match(/usStockTable',\s*\{[^}]*cols:\s*\[[^\]]*\]/);
  assert(m, '找不到 usStockTable');
  assert(m[0].includes("'chg_ytd'"), '美股表缺 chg_ytd');
  assert(us.includes('chg_ytd: r.chg_ytd ?? null'), 'row 映射缺 chg_ytd');
});

t('美股 ETF 表不加 chg_ytd（us-etfs.json 無此欄，顯示全空無意義）', () => {
  const m = us.match(/usEtfTable',\s*\{[^}]*cols:\s*\[[^\]]*\]/);
  assert(m, '找不到 usEtfTable');
  assert(!m[0].includes("'chg_ytd'"), 'ETF 表不應有 chg_ytd');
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
  for (const [name, src] of [['industry.html', industry], ['mklab-core.js', core]]) {
    assert(!/1Y\/3Y[^\n]*日曆天/.test(src), name + ' 殘留「1Y/3Y 為日曆天」過時註解');
    assert(!/1Y\s*=\s*365/.test(src), name + ' 殘留「1Y=365」過時說明');
  }
  assert(/1Y=250、3Y=750/.test(core), 'COLUMNS 註解應含「1Y=250、3Y=750」交易日說明');
  assert(/1Y=250、3Y=750 筆有效收盤/.test(industry), 'industry 註解應含「1Y=250、3Y=750 筆有效收盤」');
});

t('Screener rows map all seven unified periods from stocks.json', () => {
  ['chg_5d','chg_20d','chg_60d','chg_120d','chg_180d','ytd','chg_1y'].forEach(c => assert(screener.includes(c + ':s.' + c), c));
  assert(screener.includes("const COL_KEY = 'mklab.screener.cols.v2';"), 'Screener 欄位偏好版本需升級，讓舊使用者套用新預設');
});

t('首頁個股、ETF 三張表統一使用七個期間欄位', () => {
  const expected = ['chg_5d','chg_20d','chg_60d','chg_120d','chg_180d','ytd','chg1y'];
  const tables = ['dailyPicks','cap10','etf10'].map(id => {
    const start = index.indexOf("MKLAB.DataTable('" + id + "'");
    assert(start >= 0, '找不到首頁表格 ' + id);
    const colsStart = index.indexOf('cols: [', start);
    const colsEnd = index.indexOf(']', colsStart);
    assert(colsStart > start && colsEnd > colsStart, '找不到首頁表格欄位 ' + id);
    return index.slice(colsStart, colsEnd + 1);
  });
  tables.forEach((cols, i) => expected.forEach(c => assert(cols.includes("'" + c + "'"), '首頁表格 ' + i + ' 缺 ' + c)));
  assert(index.includes('ytd: live.ytd') && index.includes('chg_180d: live.chg_180d'), '首頁 ETF live row map 缺少期間欄位');
});

const fail = results.filter(r => r[0] === 'FAIL');
results.forEach(r => console.log(r[0], r[1]));
console.log(`\n合計 ${results.length} 項，PASS ${results.length - fail.length}，FAIL ${fail.length}`);
process.exit(fail.length ? 1 : 0);


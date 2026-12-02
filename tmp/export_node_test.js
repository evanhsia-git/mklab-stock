#!/usr/bin/env node
/* 匯出標準化 Node 測試：載入真實 mklab-core.js（mock 瀏覽器環境），
 * 用真實資料構建 4 組 rows → 產出 8 情境（4 CSV＋4 JSON）檔案，供 Python 驗證。
 * 只調用 build 函式（不觸發 fetch/DOM），資料構建與前端 twLoad/twEtfSection 同構。 */
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.resolve(__dirname, 'export_test_out');
fs.mkdirSync(OUT, { recursive: true });

// ---- 瀏覽器環境 mock（IIFE 頂層只定義，不觸碰 DOM；download 時捕獲內容）----
const downloads = [];
const window = { __downloads: downloads };
global.window = window;
// mklab-core.js 內部多處裸用 MKLAB（瀏覽器=window.MKLAB）——Node 端先掛到 global
global.MKLAB = window.MKLAB = {};
global.document = {
  createElement: () => ({ click() {}, set href(v) {}, set download(v) {} }),
  body: { appendChild() {}, removeChild() {} },
  addEventListener() {},
};
global.Blob = class { constructor(parts, opts) { this.text = parts.join(''); this.type = (opts && opts.type) || ''; } };
global.URL = { createObjectURL: () => 'blob:mock', revokeObjectURL() {} };
global.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
global.fetch = () => Promise.reject(new Error('fetch not used in build tests'));
global.requestAnimationFrame = (f) => f();

// ---- 載入真實模組（與瀏覽器同一份程式碼）----
const code = fs.readFileSync(path.join(ROOT, 'assets/js/mklab-core.js'), 'utf-8');
// eslint-disable-next-line no-new-func
new Function('window', 'document', 'Blob', 'URL', 'localStorage', 'fetch', 'requestAnimationFrame', code)(window, document, Blob, URL, localStorage, fetch, requestAnimationFrame);
const MKLAB = window.MKLAB;
if (!MKLAB || !MKLAB.buildCSVSection || !MKLAB.buildJSONSection) {
  console.error('FAIL: MKLAB.build* 未掛載（載入失敗）'); process.exit(3);
}

// ---- 讀真實資料（與前端 fetch 同源）----
const j = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), 'utf-8'));
const stocks = j('data/stocks.json');
const em = j('data/etf-meta.json');
const yd = j('data/etf-yield.json');
const yieldMap = yd.yields || {};
const hold = j('data/etf-holdings.json');
const us = j('data/us/us-stocks.json');
const ue = j('data/us/us-etfs.json');
const H = hold.holdings || {};

// ---- 與前端一致的欄集/構建（TW_IDS 等常數在 IIFE 內部，此處同值重現）----
const TW_IDS = ['sym','name','ind','price','chg','chg_1m','chg_1y','pos52w_level','pe','pb','roe','roa','div','market_cap','rsi14','ma5','ma20'];
const TW_ETF_IDS = TW_IDS.filter(id => !['pe','pb','roe','roa','ind'].includes(id));
const US_STOCK_IDS = ['sym','name','price','chg','pe','pb','roe','div','market_cap','sector','industry','currency'];
const US_ETF_IDS = ['sym','name','price','chg','expense_ratio','yield','net_assets','ytd_return','category','currency'];
const colsFrom = (ids) => ids.map(id => { const c = MKLAB.COLUMNS[id] || {}; return { id: id, label: c.label || id, fmt: c.fmt }; });
const feeMap = {};
(em.etfs || []).forEach(m => { feeMap[m.sym] = m; });
const TW_ETF_FEE_COLS = ['management_fee','custody_fee','total_fee'].map(k => ({ id: k, label: { management_fee:'經理費%', custody_fee:'保管費%', total_fee:'合計費率%' }[k] }));
const HOLD_N = 30;
const isBondEtf = s => /B$/.test(String(s));
const holdCols = [];
for (let i = 1; i <= HOLD_N; i++) {
  holdCols.push({ id: `h${i}_rank`, label: `成份股${i}_排名` }, { id: `h${i}_code`, label: `成份股${i}_代號` },
    { id: `h${i}_name`, label: `成份股${i}_名稱` }, { id: `h${i}_w`, label: `成份股${i}_權重(%)` });
}

const all = stocks.stocks || [];
const isEtf = r => r.security_type ? r.security_type === 'etf' : false;
const twStockRows = all.filter(r => !isEtf(r));
const twEtfRows = all.filter(isEtf).map(e => {
  const f = feeMap[e.sym] || {};
  const h = H[e.sym] || {};
  const items = h.items || [];
  const bond = isBondEtf(e.sym);
  const y = yieldMap[e.sym] || {};
  const row = Object.assign({}, e, {
    div: y.dividend_yield_pct != null ? y.dividend_yield_pct : e.div,
    // 費用權威階梯：stocks.json（MoneyDJ 實抓）優先，缺值退回 etf-meta 階梯推算
    management_fee: e.management_fee != null ? e.management_fee : (f.management_fee != null ? f.management_fee : null),
    custody_fee: e.custody_fee != null ? e.custody_fee : (f.custody_fee != null ? f.custody_fee : null),
    total_fee: e.total_fee != null ? e.total_fee : (f.total_fee != null ? f.total_fee : null),
    holdings_src: bond ? '' : (h.src || ''),
    hold_asof: bond ? '' : (h.asof || ''),
    hold_total: (h.n != null) ? h.n : '',
    official_url: h.official_url || '',
  });
  for (let i = 0; i < HOLD_N; i++) {
    const it = (!bond && items[i]) || null;
    row[`h${i+1}_rank`] = it ? (i + 1) : null;
    row[`h${i+1}_code`] = it ? it[0] : null;
    row[`h${i+1}_name`] = it ? it[1] : null;
    row[`h${i+1}_w`] = it ? (it[2] == null ? null : it[2]) : null;
  }
  return row;
});
const etfCols = colsFrom(TW_ETF_IDS).concat(TW_ETF_FEE_COLS)
  .concat([{ id: 'official_url', label: '官方網頁網址' }, { id: 'hold_total', label: '成份股總數' }])
  .concat(holdCols)
  .concat([{ id: 'holdings_src', label: '成份股資料來源' }, { id: 'hold_asof', label: '持股資料日' }]);

const twMeta = (kind, n) => ({ market: '台股 ' + kind, db_updated: (stocks.meta && stocks.meta.as_of) || '未知',
  source: 'TWSE OpenAPI（上市個股與 ETF）+ TPEx OpenAPI（僅上櫃 ETF）', method: kind + ' ' + n + ' 檔' });
const usMeta = (kind, doc) => ({ market: '美股 ' + kind, db_updated: (doc.meta && doc.meta.as_of) || '未知',
  source: 'Yahoo Finance（yfinance）', method: kind + ' ' + ((doc.stocks || doc.etfs || []).length) + ' 檔' });

// ---- 8 情境（同一 section 兩種格式：CSV/JSON 共用同一份 rows 與 cols）----
const SCENARIOS = [
  { name: 'TW-個股', section: { title: '個股', rows: twStockRows, ids: TW_IDS }, opts: { filename: 'TW-stock', meta: twMeta('個股', twStockRows.length) } },
  { name: 'TW-ETF', section: { title: 'ETF', rows: twEtfRows, cols: etfCols }, opts: { filename: 'TW-etf', meta: twMeta('ETF', twEtfRows.length) } },
  { name: 'US-個股', section: { title: '個股', rows: us.stocks || [], ids: US_STOCK_IDS }, opts: { filename: 'US-stock', meta: usMeta('個股', us) } },
  { name: 'US-ETF', section: { title: 'ETF', rows: ue.etfs || [], ids: US_ETF_IDS }, opts: { filename: 'US-etf', meta: usMeta('ETF', ue) } },
];

const manifest = [];
let fail = 0;
for (const s of SCENARIOS) {
  try {
    const csv = '\uFEFF' + MKLAB.buildCSVSection(s.section);
    fs.writeFileSync(path.join(OUT, s.opts.filename + '.csv'), csv, 'utf-8');
    const json = MKLAB.buildJSONSection(s.section, s.opts.meta);
    JSON.parse(json); // 自檢：必須可解析
    fs.writeFileSync(path.join(OUT, s.opts.filename + '.json'), json, 'utf-8');
    manifest.push({ scenario: s.name, csv: s.opts.filename + '.csv', json: s.opts.filename + '.json', rows: s.section.rows.length, cols: s.section.cols ? s.section.cols.length : s.section.ids.length });
    console.log(`OK ${s.name}: ${s.section.rows.length} rows`);
  } catch (e) {
    fail++;
    console.error(`FAIL ${s.name}: ${e.message}`);
  }
}
fs.writeFileSync(path.join(OUT, 'manifest.json'), JSON.stringify({ scenarios: manifest }, null, 2));
console.log(fail === 0 ? 'NODE_ALL_OK' : `NODE_FAIL(${fail})`);
process.exit(fail === 0 ? 0 : 3);

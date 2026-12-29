/*
 * build_strategy_signals.js — 建置網站時，用回測頁的策略掃描全市場，找出最新交易日出現買進訊號的標的。
 * 由 scripts/build_pages.py 在個股檔產生後呼叫：node scripts/build_strategy_signals.js <網站輸出資料夾>
 * 讀 data/{領域}/history/*.json，寫 data/strategy-signals.json（只在網站輸出，不進儲存庫）：
 *   { tw: { asof, scanned, noVolume, hits: { ma: [代號, ...], ... } }, us: {...} }
 * 策略、參數與還原價直接使用網頁的程式，與回測頁的訊號一致。
 */
'use strict';
const fs = require('fs'), path = require('path');
global.window = globalThis;
const JS = path.join(__dirname, '..', 'assets', 'js');
require(path.join(JS, 'mklab-chart.js'));
const { parseHistory } = require(path.join(JS, 'mklab-returns.js'));
const { signalsToday } = require(path.join(JS, 'mklab-backtest.js'));

const MARKETS = { tw: ['tw-stock-twse', 'tw-etf'], us: ['us-stock', 'us-etf'] };

function scan(data, domains) {
  const all = [];
  for (const domain of domains) {
    const dir = path.join(data, domain, 'history');
    for (const f of fs.readdirSync(dir).sort()) {
      const rows = parseHistory(JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))).rows;
      if (rows.length) all.push([f.slice(0, -5), rows]);
    }
  }
  const asof = all.reduce((max, [, rows]) => { const d = rows[rows.length - 1].d; return d > max ? d : max; }, '');
  const today = all.filter(([, rows]) => rows[rows.length - 1].d === asof);  // 停牌或尚未更新的標的不判斷
  const hits = {};
  for (const [sym, rows] of today) {
    for (const [key, hit] of Object.entries(signalsToday(rows))) (hits[key] = hits[key] || []).push(...(hit ? [sym] : []));
  }
  const noVolume = today.filter(([, rows]) => rows[rows.length - 1].v == null).length;  // 需要成交量的策略無法判斷這些標的
  return { asof, scanned: today.length, noVolume, hits };
}

const data = path.join(process.argv[2], 'data'), out = {};
for (const [market, domains] of Object.entries(MARKETS)) out[market] = scan(data, domains);
fs.writeFileSync(path.join(data, 'strategy-signals.json'), JSON.stringify(out));
console.log(Object.entries(out).map(([m, r]) => `${m} ${r.asof} ${r.scanned} 檔 ` + Object.entries(r.hits).map(([k, v]) => k + '=' + v.length).join(' ')).join('; '));

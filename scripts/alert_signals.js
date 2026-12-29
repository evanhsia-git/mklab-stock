/*
 * alert_signals.js — 示警用的策略訊號與選股名單（scripts/alerts.py 呼叫）
 * 直接載入網站的 JavaScript，通知與網頁用同一套指標、還原與篩選口徑。
 * 用法：node scripts/alert_signals.js <儲存庫根目錄> < 條件.json
 * 輸出：{ strategy: [{ label, bars: [{d, act, c}] 或 error }], screen: [{ date, members }] }（順序與輸入相同）
 */
'use strict';
const fs = require('fs');
const path = require('path');

const site = path.join(__dirname, '..', 'assets', 'js');
global.window = global;  // mklab-chart.js 只掛在 window 上
const returns = require(path.join(site, 'mklab-returns.js'));
require(path.join(site, 'mklab-chart.js'));
const backtest = require(path.join(site, 'mklab-backtest.js'));
const screenRules = require(path.join(site, 'screener-rules.js'));

const root = process.argv[2];
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
function read(rel) {
  try { return JSON.parse(fs.readFileSync(path.join(root, rel), 'utf8')); } catch (e) { return null; }
}
const registry = read('data/corporate-actions.json');

/** 與 MKLAB.returns.loadKline 相同：缺開高低以收盤代替，再套用分割／減資還原 */
function loadRows(sym) {
  const doc = read(`data/${returns.isUs(sym) ? 'us/kline' : 'kline'}/${sym}.json`);
  const rows = ((doc && doc.rows) || [])
    .filter(x => x && x[0] && x[4] != null && isFinite(Number(x[4])))
    .map(x => {
      const c = Number(x[4]), or = v => Number(v) > 0 ? Number(v) : c;
      return { d: String(x[0]), o: or(x[1]), h: or(x[2]), l: or(x[3]), c, v: x[5] == null ? null : Number(x[5]) };
    });
  return returns.adjustRows(rows, returns.actionsFor(((registry && registry.actions) || []).filter(a => String(a.sym) === String(sym)))).rows;
}

function strategy(rule) {
  const def = Object.prototype.hasOwnProperty.call(backtest.STRATEGIES, rule.key) ? backtest.STRATEGIES[rule.key] : null;
  if (!def || !def.signals) return { error: '這個策略不支援示警' };
  const p = rule.params;
  if (!def.params.every(x => typeof p[x.key] === 'number' && p[x.key] >= x.min && p[x.key] <= x.max) || def.check(p)) {
    return { error: '策略參數無效' };
  }
  const label = `${def.label}（${def.params.map(x => p[x.key]).join('／')}）`;
  const rows = loadRows(rule.sym);
  const volume = (input.volume || {})[rule.sym];
  if (def.needsVolume && volume) rows.forEach(r => { if (r.v == null && volume[r.d] != null) r.v = volume[r.d]; });
  const sig = rows.length ? def.signals(rows, p) : null;
  const bars = [];
  for (let i = Math.max(1, rows.length - 5); sig && i < rows.length; i++) {
    if (i >= sig.ready) bars.push({ d: rows[i].d, act: sig.at(i, null), c: rows[i].c });
  }
  return bars.length ? { label, bars } : { label, error: '資料天數不足' };
}

const stocks = input.screen.length
  ? ((read('data/stocks.json') || {}).stocks || []).filter(s => (s.security_type || 'stock') === 'stock') : [];
const date = stocks.reduce((max, s) => (s.price_asof > max ? s.price_asof : max), '');
const rows = stocks.map(screenRules.fromStock);

process.stdout.write(JSON.stringify({
  strategy: input.strategy.map(strategy),
  screen: input.screen.map(rule => ({ date, members: rows.filter(s => screenRules.passStock(s, rule.f)).map(s => s.sym).sort() })),
}));

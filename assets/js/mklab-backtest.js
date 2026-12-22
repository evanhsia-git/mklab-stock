/*
 * mklab-backtest.js — 回測試算的純計算（無 DOM、無網路；mklab-stock-backtest.html 使用）
 * 輸入的 k 為 MKLAB.returns.loadKline() 的結果：
 *   k.rows    = [{ d: 'YYYY-MM-DD', c: 還原價, raw: 原始收盤 }, ...]（由舊到新）
 *   k.actions = 該檔已登記的分割／反分割／減資事件（供判斷停牌期間）
 * 日期一律以 'YYYY-MM-DD' 字串 + UTC 運算，結果與瀏覽器時區無關。
 */
(function (global) {
  'use strict';
  const DAY = 86400000;

  function parse(s) { const p = s.split('-').map(Number); return Date.UTC(p[0], p[1] - 1, p[2]); }
  function format(ms) { return new Date(ms).toISOString().slice(0, 10); }

  function addDays(s, n) { return format(parse(s) + n * DAY); }

  /** 加 n 個月；當月沒有該日（如 31 日、2/30）時取月底 */
  function addMonths(s, n) {
    const p = s.split('-').map(Number);
    const lastDay = new Date(Date.UTC(p[0], p[1] - 1 + n + 1, 0)).getUTCDate();
    return format(Date.UTC(p[0], p[1] - 1 + n, Math.min(p[2], lastDay)));
  }

  /** 扣款日排程。每期都從起始日推算，避免 1/31 → 2/28 之後永遠停在 28 日。 */
  function buildSchedule(start, end, freq) {
    const out = [];
    for (let i = 0; i < 500; i++) {
      const d = freq === 'weekly' ? addDays(start, 7 * i) : addMonths(start, i);
      if (d > end) break;
      out.push(d);
    }
    return out;
  }

  function isHalted(actions, date) {
    return (actions || []).some(function (a) {
      return a.halt_from && a.halt_from <= date && (!a.resume_date || date < a.resume_date);
    });
  }

  /** 扣款日當天或往前 maxLookback 天內最近一個交易日；停牌期間無法成交，回傳 null */
  function rowOnOrBefore(k, date, maxLookback) {
    if (isHalted(k.actions, date)) return null;
    let hit = null;
    for (const r of k.rows) { if (r.d > date) break; hit = r; }
    return hit && hit.d >= addDays(date, -maxLookback) ? hit : null;
  }

  /** 單筆投入：date 必須是交易日，否則回傳 null */
  function lump(k, date, amount) {
    const buy = k.rows.find(function (r) { return r.d === date; });
    if (!buy) return null;
    const now = k.rows[k.rows.length - 1];
    const value = amount / buy.c * now.c;
    return { buy: buy, now: now, value: value, pnl: value - amount, pnlPct: (value / amount - 1) * 100 };
  }

  /** 定期定額：schedule 為扣款日陣列；一期都沒成交時回傳 null */
  function dca(k, schedule, amount) {
    let shares = 0, executed = 0;
    schedule.forEach(function (date) {
      const row = rowOnOrBefore(k, date, 7);
      if (!row) return;
      shares += amount / row.c;
      executed++;
    });
    if (!executed) return null;
    const now = k.rows[k.rows.length - 1];
    const invested = amount * executed;
    const value = shares * now.c;
    return {
      executed: executed, skipped: schedule.length - executed, invested: invested,
      avgCost: invested / shares, now: now, value: value,
      pnl: value - invested, pnlPct: (value / invested - 1) * 100,
    };
  }

  const api = { addDays: addDays, addMonths: addMonths, buildSchedule: buildSchedule, rowOnOrBefore: rowOnOrBefore, lump: lump, dca: dca };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.backtest = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

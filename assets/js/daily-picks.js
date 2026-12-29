/*
 * daily-picks.js — Screener 頁「每日精選股票 TOP 10」分頁（原在首頁）
 * 評分公式的唯一來源是 data/scoring-config.json：
 *   前端＝本檔、後端＝skills/data/build_digest.py（讀同一份）、文件＝mklab-stock-help.html
 * 三處一致性由 tests/test_known_errors.py 的「評分設定單一來源」檢查把關。
 */
(function (global) {
  'use strict';

  function computeScore(r, config) {
    if (!config || !Array.isArray(config.components)) return null; // 設定未載入時不計分（不用預設值硬算）
    let score = 0;
    for (const c of config.components) {
      const v = r[c.key];
      if (v == null) return null; // 任一欄位缺漏則不計分
      const x = c.direction === 'low' ? (c.base - v) : (v - c.base);
      score += Math.min(c.max, x * c.coef);
    }
    const d = Math.pow(10, config.round_decimals != null ? config.round_decimals : 1);
    return Math.round(Math.max(0, score) * d) / d;
  }

  const isETF = r => r.security_type ? r.security_type === 'etf' : r.is_etf === true;

  let loaded = false;
  /** 第一次切到分頁時才載入 */
  async function activate() {
    if (loaded) return;
    loaded = true;
    try {
      const [config, all] = await Promise.all([global.MKLAB.data.json('scoring-config'), global.MKLAB.data.stocks()]);
      const rows = (Array.isArray(all) ? all : [])
        .filter(r => !isETF(r))
        .map(r => ({ ...r, score: computeScore(r, config) }))
        .filter(r => r.score != null && r.score > 0)
        .sort((a, b) => b.score - a.score)
        .slice(0, 10);
      global.MKLAB.DataTable('dailyPicks', { rows });
    } catch (e) {
      loaded = false;
      console.warn('[Screener] daily picks failed:', e);
    }
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.DailyPicks = { activate, computeScore };
})(typeof window !== 'undefined' ? window : globalThis);

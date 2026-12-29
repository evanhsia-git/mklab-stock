/*
 * fair-price.js — 研究頁的便宜價／合理價／昂貴價（上市個股，十年資料）。計算是純函式，可用 node 測試。
 *
 * 資料：data/valuation-bands.json，每檔每年 [年, 股價[低,均,高], PE[低,均,高], PB[低,均,高], EPS, 現金股利]，
 * 股價、EPS、股利已換算成現在的股數口徑（skills/data/valuation_history.py）。
 * 算法（依艾蜜莉估價法）：
 *   股利法(當期)＝最近年度現金股利 × 15／20／30
 *   股利法(十年)＝十年平均現金股利 × 15／20／30
 *   歷年股價法  ＝各年最低／平均／最高股價的平均
 *   本益比法    ＝(目前 EPS＋十年平均 EPS)÷2 × 各年最低／平均／最高本益比的平均
 *   淨值比法    ＝目前每股淨值 × 各年最低／平均／最高股價淨值比的平均
 * 綜合價＝已開啟且算得出來的方法取平均，再乘安全邊際折數。
 */
(function (g) {
  'use strict';
  const DIV_X = [15, 20, 30];
  const MIN_YEARS = 3;  // 歷史算法至少要有幾年
  const METHODS = [
    { key: 'divNow', label: '股利法（當期）', on: true },
    { key: 'divAvg', label: '股利法（十年）', on: true },
    { key: 'price', label: '歷年股價法', on: true },
    { key: 'pe', label: '本益比法', on: true },
    { key: 'pb', label: '淨值比法', on: false },
  ];
  const mean = a => a.reduce((s, v) => s + v, 0) / a.length;

  /** stock: { price, pe, pb, div }；years: bands 的年度列。回傳 { 方法: {v:[便宜,合理,昂貴]|null, years} } */
  function methods(stock, years) {
    const band = col => {
      const rows = years.map(y => y[col]).filter(Boolean);
      return rows.length >= MIN_YEARS ? { n: rows.length, v: [0, 1, 2].map(i => mean(rows.map(r => r[i]))) } : null;
    };
    const times = (base, m) => ({ v: m && base > 0 ? m.v.map(x => base * x) : null, years: m ? m.n : 0 });
    const eps = years.map(y => y[4]).filter(v => v != null);
    const epsNow = stock.price > 0 && stock.pe > 0 ? stock.price / stock.pe : null;
    const epsBase = epsNow != null && eps.length >= MIN_YEARS ? (epsNow + mean(eps)) / 2 : null;
    const divs = years.map(y => y[5]);
    const divAvg = divs.length >= MIN_YEARS ? mean(divs) : 0;
    const price = band(1);
    return {
      divNow: { v: stock.div > 0 ? DIV_X.map(x => stock.div * x) : null, years: 1 },
      divAvg: { v: divAvg > 0 ? DIV_X.map(x => divAvg * x) : null, years: divs.length },
      price: { v: price ? price.v : null, years: price ? price.n : 0 },
      pe: times(epsBase, band(2)),
      pb: times(stock.price > 0 && stock.pb > 0 ? stock.price / stock.pb : null, band(3)),
    };
  }

  /** 開啟中且算得出來的方法取平均；少於 2 種不給綜合價 */
  function combine(all, enabled, discount) {
    const used = Object.keys(all).filter(k => enabled[k] && all[k].v);
    if (used.length < 2) return null;
    return [0, 1, 2].map(i => mean(used.map(k => all[k].v[i])) * (discount || 1));
  }

  function verdict(price, v) {
    if (price <= v[0]) return { text: '低於便宜價', cls: 'fp-cheap' };
    if (price <= v[1]) return { text: '便宜價與合理價之間', cls: 'fp-cheap' };
    if (price <= v[2]) return { text: '合理價與昂貴價之間', cls: 'fp-fair' };
    return { text: '高於昂貴價', cls: 'fp-dear' };
  }

  const api = { METHODS, DIV_X, MIN_YEARS, methods, combine, verdict };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else g.MKLAB_FAIR = api;
})(typeof window !== 'undefined' ? window : globalThis);

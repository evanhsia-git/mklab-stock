/*
 * fair-price.js — 研究頁的便宜價／合理價／昂貴價（上市個股）。計算是純函式，可用 node 測試。
 *
 * 六種算法（每種都給 便宜／合理／昂貴 三個價）：
 *   本益比（同業）＝目前 EPS × 同產業本益比的 25%／50%／75% 位置
 *   淨值比（同業）＝目前每股淨值 × 同產業股價淨值比的 25%／50%／75% 位置
 *   股利法        ＝最近年度現金股利 × 15／20／30（依艾蜜莉估價法）
 *   葛拉漢價值    ＝√(22.5 × EPS × 每股淨值) × 0.8／1／1.2（上下 20% 是本站設定）
 *   歷史股價      ＝自己各年最低／平均／最高股價的平均
 *   歷史本益比    ＝目前 EPS × 自己各年最低／平均／最高本益比的平均
 * ETF 沒有每股盈餘與淨值，只用股利法（近 12 個月配息合計）與歷史股價；有一種就給價位。
 * ETF 的股利法只在殖利率 3%～8% 時採用：太低或太高時，15／20／30 倍會嚴重偏離實際價位。
 * 歷史兩種讀 data/valuation-bands.json（skills/data/valuation_history.py，最多 5 年，建置網站時產生）。
 * 綜合價＝已開啟且算得出來的方法取平均，再乘安全邊際折數。EPS、每股淨值由股價 ÷ PE、股價 ÷ PB 推算。
 */
(function (g) {
  'use strict';
  const DIV_X = [15, 20, 30];
  const GRAHAM_K = 22.5, GRAHAM_X = [0.8, 1, 1.2];
  const BOUNDS = { pe: [5, 60], pb: [0.3, 10] };  // 與 valuation.js 相同
  const MIN_PEERS = 5;
  const MIN_MONTHS = 12;
  const METHODS = [
    { key: 'pe', label: '本益比（同業）' },
    { key: 'pb', label: '淨值比（同業）' },
    { key: 'div', label: '股利法' },
    { key: 'graham', label: '葛拉漢價值' },
    { key: 'price', label: '歷史股價' },
    { key: 'peHist', label: '歷史本益比' },
  ];
  const ETF_METHODS = [{ key: 'div', label: '股利法（近 12 個月）' }, { key: 'price', label: '歷史股價' }];
  const ETF_YIELD = [0.03, 0.08];
  const mean = a => a.reduce((s, v) => s + v, 0) / a.length;

  /** 25%／50%／75% 位置（線性內插）；樣本少於 MIN_PEERS 回傳 null */
  function quartiles(values, range) {
    const a = values.filter(v => v >= range[0] && v <= range[1]).sort((x, y) => x - y);
    if (a.length < MIN_PEERS) return null;
    return [0.25, 0.5, 0.75].map(q => {
      const at = (a.length - 1) * q, i = Math.floor(at);
      return a[i] + (at - i) * ((a[i + 1] === undefined ? a[i] : a[i + 1]) - a[i]);
    });
  }

  /** 同產業的 PE、PB 四分位；rows: [{ind, pe, pb}]。同業太少時用全部上市個股 */
  function peers(rows, ind) {
    const same = rows.filter(r => ind && r.ind === ind);
    const of = (key) => quartiles(same.map(r => r[key]), BOUNDS[key]) || quartiles(rows.map(r => r[key]), BOUNDS[key]);
    return { pe: of('pe'), pb: of('pb') };
  }

  /** stock: { price, pe, pb, div }；hist: bands 的一檔或 undefined；peer: peers() */
  function methods(stock, hist, peer) {
    const eps = stock.price > 0 && stock.pe > 0 ? stock.price / stock.pe : null;
    const bvps = stock.price > 0 && stock.pb > 0 ? stock.price / stock.pb : null;
    const times = (base, m) => (base && m ? m.map(x => base * x) : null);
    const h = hist && hist.months >= MIN_MONTHS ? hist : {};
    return {
      pe: times(eps, peer.pe),
      pb: times(bvps, peer.pb),
      div: stock.div > 0 ? DIV_X.map(x => stock.div * x) : null,
      graham: eps && bvps ? GRAHAM_X.map(x => x * Math.sqrt(GRAHAM_K * eps * bvps)) : null,
      price: h.price || null,
      peHist: times(eps, h.pe),
    };
  }

  /** hist: bands 的 etfs 一檔；price: 現價 */
  function etfMethods(hist, price) {
    const y = hist && hist.div > 0 && price > 0 ? hist.div / price : 0;
    return {
      div: y >= ETF_YIELD[0] && y <= ETF_YIELD[1] ? DIV_X.map(x => hist.div * x) : null,
      price: hist && hist.months >= MIN_MONTHS ? hist.price : null,
    };
  }

  /** 開啟中且算得出來的方法取平均；少於 min 種（預設 2）不給綜合價 */
  function combine(all, enabled, discount, min) {
    const used = Object.keys(all).filter(k => enabled[k] && all[k]);
    if (used.length < (min || 2)) return null;
    return [0, 1, 2].map(i => mean(used.map(k => all[k][i])) * (discount || 1));
  }

  function verdict(price, v) {
    if (price <= v[0]) return { text: '低於便宜價', cls: 'fp-cheap' };
    if (price <= v[1]) return { text: '便宜價與合理價之間', cls: 'fp-cheap' };
    if (price <= v[2]) return { text: '合理價與昂貴價之間', cls: 'fp-fair' };
    return { text: '高於昂貴價', cls: 'fp-dear' };
  }

  const api = { METHODS, ETF_METHODS, ETF_YIELD, etfMethods, DIV_X, MIN_MONTHS, quartiles, peers, methods, combine, verdict };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else g.MKLAB_FAIR = api;
})(typeof window !== 'undefined' ? window : globalThis);

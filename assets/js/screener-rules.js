/*
 * screener-rules.js — 個股篩選條件（篩選頁與示警 scripts/alert_signals.js 共用同一份判斷）
 * 策略模板的內容在 strategy-templates.js
 */
(function (global) {
  'use strict';
  // P0-2：篩選函式。條件未啟用（使用預設「不限」值）時不過濾；條件啟用時，缺值一律不通過，
  // 負 PE（虧損）不符合任何 PE 上限條件。ETF 不在個股篩選範圍內（由 loadScreener 排除）。
  function passStock(s, f){
    if (f.pe < 60){ if (s.pe == null || s.pe <= 0 || s.pe > f.pe) return false; }
    if (f.pb < 20){ if (s.pb == null || s.pb > f.pb) return false; }
    if (f.div > 0 && (s.div == null || s.div < f.div)) return false;
    if (f.roe > 0 && (s.roe == null || s.roe < f.roe)) return false;
    if (f.roa > 0 && (s.roa == null || s.roa < f.roa)) return false;
    if (f.rsi > 0 && (s.rsi == null || s.rsi < f.rsi)) return false;
    if (f.chg > -10 && (s.chg == null || s.chg < f.chg)) return false;
    if (f.cap > 0 && (s.cap == null || s.cap < f.cap)) return false;
    if (f.ma !== 'any'){ if (s.price == null || s[f.ma] == null || s.price < s[f.ma]) return false; }
    if (f.ind !== 'any' && s.ind !== f.ind) return false;
    return true;
  }

  /** data/stocks.json 的一列 → passStock 需要的欄位（與篩選頁載入資料時相同） */
  function fromStock(s){
    return { sym:s.sym, pe:s.pe, pb:s.pb, div:(s.div||0), roe:s.roe, roa:s.roa, rsi:s.rsi14, chg:s.chg,
      cap:(s.market_cap!=null?(s.market_cap/1e8):0), ma5:s.ma5, ma10:s.ma10, ma30:s.ma30, price:s.price, ind:s.ind };
  }

  /** 條件的中文摘要，例如「PE≤12、ROE≥15」；沒有任何條件時回傳空字串 */
  function describe(f){
    const out=[];
    if (f.pe < 60) out.push('PE≤'+f.pe);
    if (f.pb < 20) out.push('PB≤'+f.pb);
    if (f.div > 0) out.push('殖利率≥'+f.div+'%');
    if (f.roe > 0) out.push('ROE≥'+f.roe);
    if (f.roa > 0) out.push('ROA≥'+f.roa);
    if (f.rsi > 0) out.push('RSI≥'+f.rsi);
    if (f.chg > -10) out.push('漲幅≥'+f.chg+'%');
    if (f.cap > 0) out.push('市值≥'+f.cap+'億');
    if (f.ma !== 'any') out.push('站上'+f.ma.toUpperCase());
    if (f.ind !== 'any') out.push(f.ind);
    return out.join('、');
  }

  const api = { passStock: passStock, fromStock: fromStock, describe: describe };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.screenRules = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

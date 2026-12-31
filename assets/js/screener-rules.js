/*
 * screener-rules.js — 個股篩選條件（篩選頁與示警 scripts/alert_signals.js 共用同一份判斷）
 * 策略模板的內容在 strategy-templates.js
 */
(function (global) {
  'use strict';
  // P0-2：篩選函式。條件未啟用（使用預設「不限」值）時不過濾；條件啟用時，缺值一律不通過，
  // 負 PE（虧損）不符合任何 PE 上限條件。ETF 不在個股篩選範圍內（由 loadScreener 排除）。
  function passStock(s, f){
    // 條件是否啟用：新格式（v:2）空欄＝null；舊示警設定沿用「頂端／底端值＝不限」
    const max = (x, off) => x != null && (f.v === 2 || x < off);
    const min = (x, off) => x != null && (f.v === 2 || x > off);
    if (max(f.pe, 60)){ if (s.pe == null || s.pe <= 0 || s.pe > f.pe) return false; }
    if (max(f.pb, 20)){ if (s.pb == null || s.pb > f.pb) return false; }
    if (min(f.div, 0) && (s.div == null || s.div < f.div)) return false;
    if (min(f.roe, 0) && (s.roe == null || s.roe < f.roe)) return false;
    if (min(f.roa, 0) && (s.roa == null || s.roa < f.roa)) return false;
    if (min(f.rsi, 0) && (s.rsi == null || s.rsi < f.rsi)) return false;
    if (min(f.chg, -10) && (s.chg == null || s.chg < f.chg)) return false;
    if (min(f.cap, 0) && (s.cap == null || s.cap < f.cap)) return false;
    if (f.ma !== 'any'){ if (s.price == null || s[f.ma] == null || s.price < s[f.ma]) return false; }
    // 技術條件（舊的示警設定沒有這幾個鍵，視為不限）
    if (f.kd === 'above' && !(s.k_value != null && s.d_value != null && s.k_value > s.d_value)) return false;
    if (f.kd === 'gold' && s.kd_cross !== 1) return false;
    if (f.kd === 'low' && !(s.k_value != null && s.k_value <= 20)) return false;
    if (f.kd === 'high' && !(s.k_value != null && s.k_value >= 80)) return false;
    if (f.macd === 'above' && !(s.macd_dif != null && s.macd_dea != null && s.macd_dif > s.macd_dea)) return false;
    if (f.macd === 'gold' && s.macd_cross !== 1) return false;
    if (f.macd === 'zero' && !(s.macd_dif != null && s.macd_dif > 0)) return false;
    if (min(f.vr, 0) && !(s.vol_ratio != null && s.vol_ratio >= f.vr)) return false;
    if (f.bb && f.bb !== 'any'){
      const p = s.bb_pctb;
      if (p == null) return false;
      if (f.bb === 'over' && !(p > 1)) return false;
      if (f.bb === 'near_up' && !(p >= 0.8)) return false;
      if (f.bb === 'upper' && !(p > 0.5)) return false;
      if (f.bb === 'near_low' && !(p <= 0.2)) return false;
      if (f.bb === 'under' && !(p < 0)) return false;
    }
    if (f.ind !== 'any' && s.ind !== f.ind) return false;
    return true;
  }

  /** data/stocks.json 的一列 → passStock 需要的欄位（與篩選頁載入資料時相同） */
  function fromStock(s){
    return { sym:s.sym, pe:s.pe, pb:s.pb, div:(s.div||0), roe:s.roe, roa:s.roa, rsi:s.rsi14, chg:s.chg,
      cap:(s.market_cap!=null?(s.market_cap/1e8):0), ma5:s.ma5, ma10:s.ma10, ma30:s.ma30, price:s.price, ind:s.ind,
      k_value:s.kd_k, d_value:s.kd_d, kd_cross:s.kd_cross, macd_dif:s.macd_dif, macd_dea:s.macd_dea, macd_cross:s.macd_cross,
      vol_ratio:s.vol_ratio, bb_pctb:s.bb_pctb };
  }

  /** 條件的中文摘要，例如「PE≤12、ROE≥15」；沒有任何條件時回傳空字串 */
  function describe(f){
    const out=[];
    const max = (x, off) => x != null && (f.v === 2 || x < off);
    const min = (x, off) => x != null && (f.v === 2 || x > off);
    if (max(f.pe, 60)) out.push('PE≤'+f.pe);
    if (max(f.pb, 20)) out.push('PB≤'+f.pb);
    if (min(f.div, 0)) out.push('殖利率≥'+f.div+'%');
    if (min(f.roe, 0)) out.push('ROE≥'+f.roe);
    if (min(f.roa, 0)) out.push('ROA≥'+f.roa);
    if (min(f.rsi, 0)) out.push('RSI≥'+f.rsi);
    if (min(f.chg, -10)) out.push('漲幅≥'+f.chg+'%');
    if (min(f.cap, 0)) out.push('市值≥'+f.cap+'億');
    if (f.ma !== 'any') out.push('站上'+f.ma.toUpperCase());
    const KD={above:'K在D之上',gold:'KD黃金交叉',low:'K≤20',high:'K≥80'}, MACD={above:'DIF在DEA之上',gold:'MACD黃金交叉',zero:'DIF在零軸之上'};
    const BB={over:'突破布林上軌',near_up:'接近布林上軌',upper:'布林中軌之上',near_low:'接近布林下軌',under:'跌破布林下軌'};
    if (KD[f.kd]) out.push(KD[f.kd]);
    if (MACD[f.macd]) out.push(MACD[f.macd]);
    if (min(f.vr, 0)) out.push('量比≥'+f.vr);
    if (BB[f.bb]) out.push(BB[f.bb]);
    if (f.ind !== 'any') out.push(f.ind);
    return out.join('、');
  }

  const api = { passStock: passStock, fromStock: fromStock, describe: describe };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.screenRules = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

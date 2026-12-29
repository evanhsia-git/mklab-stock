/*
 * strategy-templates.js — 篩選頁的策略模板（個股與 ETF 共用，只在這裡維護）
 *
 * 新增或修改模板：改下面的清單即可，按鈕會自動產生。
 *   個股 values 的鍵是篩選頁條件的 id（f_…）；ETF 的鍵是 e_…，cats 是要勾選的類型。
 * NOTES 是「策略範本說明」表格：[流派, 進場邏輯, 出場／停損, 適用標的]。
 */
(function (global) {
  'use strict';

  const STOCK = [
    { id:'blank', label:'空白',
      values:{ f_pe:60, f_pb:20,  f_div:0,  f_roe:0,  f_roa:0, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'value', label:'價值',
      values:{ f_pe:12, f_pb:1.5, f_div:5,  f_roe:15, f_roa:0, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'quality', label:'品質',
      values:{ f_pe:60, f_pb:20,  f_div:0,  f_roe:15, f_roa:8, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'growth', label:'成長',
      values:{ f_pe:60, f_pb:20,  f_div:0,  f_roe:20, f_roa:8, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'momentum', label:'動能',
      values:{ f_pe:60, f_pb:20,  f_div:0,  f_roe:0,  f_roa:0, f_rsi:60, f_chg:1,   f_cap:0, f_ma:'ma5', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'dividend', label:'高股息≥5%',
      values:{ f_pe:60, f_pb:20,  f_div:5,  f_roe:0,  f_roa:0, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
    { id:'dividend10', label:'超高息≥10%',
      values:{ f_pe:60, f_pb:20, f_div:10, f_roe:0, f_roa:0, f_rsi:0,  f_chg:-10, f_cap:0, f_ma:'any', f_kd:'any', f_macd:'any', f_vr:0, f_bb:'any', f_ind:'any' } },
  ];

  const ETF = [
    { id:'blank', label:'空白',  cats:[], values:{} },
    { id:'lowfee', label:'低費市值型',  cats:['market_cap'],    values:{ e_fee:'0.5', e_aum:'100' } },
    { id:'highdiv', label:'高股息',  cats:['dividend_high'], values:{ e_div:'5', e_aum:'100' } },
    { id:'monthly', label:'月配收息',  cats:[],                values:{ e_freq:'月配', e_div:'5', e_aum:'100' } },
    { id:'bond', label:'債券收息',  cats:['bond'],          values:{ e_div:'4', e_prem:'1', e_aum:'100' } },
    { id:'momentum', label:'動能',  cats:[],                values:{ e_period:'chg_3m', e_perf:'0.01', e_ma:'ma30', e_rsi:'50' } },
  ];

  const NOTES = [
    ["動能", "RSI(14)≥60 + 單日漲幅≥1% + 站上5MA", "RSI跌破50或跌破5MA出場", "強勢產業龍頭"],
    ["價值", "PE≤12、PB≤1.5、殖利率≥5%、ROE≥15%", "本益比回歸均值或護城河破壞", "金融 / 傳產 / 收益型"],
    ["成長", "ROE≥20%、ROA≥8%", "獲利能力連兩季下滑即減碼", "半導體 / AI / 新興產業"],
    ["品質", "ROE≥15%、ROA≥8%、低負債", "獲利能力連兩季下滑即減碼", "穩健大型權值股"],
    ["高股息", "殖利率≥5%", "除息後填息失敗或配息驟降", "電信 / 金融 / 公用事業"],
    ["超高股息", "殖利率≥10%", "殖利率異常偏高常伴隨股價重挫，進場前請確認原因", "景氣循環股 / 部分高息ETF"],
  ];

  const LISTS = { stock: STOCK, etf: ETF };
  const byId = kind => Object.fromEntries(LISTS[kind].map(t => [t.id, t]));

  // 兩個分頁的模板按鈕同一種長相；按下時呼叫 onPick(模板 id)
  function renderButtons(el, kind, onPick){
    if (!el) return;
    el.innerHTML = '';
    LISTS[kind].forEach(t => {
      const b = el.ownerDocument.createElement('label');
      b.textContent = t.label;
      if (t.id === 'blank') b.style.opacity = '.75';
      b.addEventListener('click', () => onPick(t.id));
      el.appendChild(b);
    });
  }
  function renderNotes(tbody){
    if (tbody) tbody.innerHTML = NOTES.map(r => '<tr>' + r.map(c => '<td>' + c + '</td>').join('') + '</tr>').join('');
  }

  const api = { STOCK: STOCK, ETF: ETF, NOTES: NOTES, byId: byId, renderButtons: renderButtons, renderNotes: renderNotes };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.strategyTemplates = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : global);

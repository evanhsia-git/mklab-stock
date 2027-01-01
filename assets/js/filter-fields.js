/*
 * filter-fields.js — 篩選頁的條件欄位清單（個股、台股 ETF、美股 ETF），欄位只在這裡定義
 *
 * 頁面用 <div class="cond-grid" data-fields="清單:分組"></div> 佔位，render() 依清單產生欄位。
 * 新增條件：在下面加一行，再到判斷處寫比對（個股 screener-rules.js、ETF etf-screener.js）。
 *
 *   g        分組（對應篩選列按鈕的 data-g）   id      控制項 id
 *   label    欄位名稱                           chip    條件標籤前綴（預設同 label；下拉選單預設只顯示選項；null＝不列標籤）
 *   unit     單位（欄位後與標籤都顯示）         suffix  欄位後的單位與標籤單位不同時用
 *   options  下拉選項 [值, 文字]                value   預設值
 *   off      個股策略模板裡代表「不限」的值     min／max 數字欄位範圍
 *   with     標籤前面帶另一個下拉選單的文字     needs   另一欄沒填時本條件不生效
 *   type     'search'＝文字搜尋                 wide    佔整列
 */
(function (global) {
  'use strict';

  const ANY = ['any', '不限'];
  const MA = [ANY, ['ma5', '站上5MA'], ['ma10', '站上10MA'], ['ma30', '站上30MA']];
  // 美股 ETF 評分檔只有 20／50／200 日均線
  const US_MA = [ANY, ['ma50', '站上50MA'], ['ma200', '站上200MA'], ['bull', '50MA 高於 200MA']];
  const GRADE = [ANY, ['A', 'A 級'], ['B', 'B 級以上'], ['C', 'C 級以上']];

  const LISTS = {
    // 個股：id 去掉 f_ 就是 passStock 的條件名稱
    stock: [
      { g:'val',  id:'f_pe',   label:'PE≤', off:60, value:'20' },
      { g:'val',  id:'f_pb',   label:'PB≤', off:20 },
      { g:'val',  id:'f_div',  label:'殖利率≥', unit:'%', off:0 },
      { g:'prof', id:'f_roe',  label:'ROE≥', unit:'%', off:0, value:'15' },
      { g:'prof', id:'f_roa',  label:'ROA≥', unit:'%', off:0 },
      { g:'size', id:'f_cap',  label:'市值≥', unit:'億', off:0 },
      { g:'size', id:'f_chg',  label:'漲幅≥', unit:'%', off:-10 },
      { g:'size', id:'f_ind',  label:'產業別', chip:'產業：', options:[ANY] },   // 選項在資料載入後填入
      { g:'tech', id:'f_rsi',  label:'RSI(14)≥', chip:'RSI≥', off:0 },
      { g:'tech', id:'f_ma',   label:'均線', options:MA },
      { g:'tech', id:'f_kd',   label:'KD', chip:'KD ', options:[ANY, ['above', 'K &gt; D'], ['gold', '黃金交叉'], ['low', 'K≤20'], ['high', 'K≥80']] },
      { g:'tech', id:'f_macd', label:'MACD', chip:'MACD ', options:[ANY, ['above', 'DIF &gt; DEA'], ['gold', '黃金交叉'], ['zero', 'DIF &gt; 0']] },
      { g:'tech', id:'f_vr',   label:'量比≥', off:0 },
      { g:'tech', id:'f_bb',   label:'布林', chip:'布林 ', options:[ANY, ['over', '突破上軌'], ['near_up', '接近上軌'], ['upper', '中軌之上'], ['near_low', '接近下軌'], ['under', '跌破下軌']] },
    ],
    etf: [
      { g:'score', id:'e_grade',  label:'評分等級', chip:'評分 ', options:GRADE },
      { g:'score', id:'e_score',  label:'評分≥', unit:'分', min:0, max:100 },
      { g:'cost',  id:'e_fee',    label:'費用率≤', unit:'%', min:0 },
      { g:'cost',  id:'e_aum',    label:'規模≥', unit:'億', min:0 },
      { g:'cost',  id:'e_val',    label:'成交值≥', unit:'億', suffix:'億／日', min:0 },
      { g:'cost',  id:'e_ben',    label:'受益人≥', unit:'萬人', min:0 },
      { g:'cost',  id:'e_prem',   label:'折溢價±', unit:'%', min:0 },
      { g:'cost',  id:'e_age',    label:'上市≥', unit:'年', min:0 },
      { g:'div',   id:'e_div',    label:'殖利率≥', unit:'%', min:0 },
      { g:'div',   id:'e_freq',   label:'頻率', options:[ANY, ['月配', '月配'], ['季配', '季配'], ['半年配', '半年配'], ['年配', '年配'], ['不配息', '不配息']] },
      { g:'div',   id:'e_period', label:'報酬期間', chip:null, value:'chg_3m', options:[['chg_1m', '近 1 月'], ['chg_3m', '近 3 月'], ['ytd', '今年以來'], ['chg_1y', '近 1 年']] },
      { g:'div',   id:'e_perf',   label:'價格報酬≥', chip:'報酬≥', unit:'%', with:'e_period' },
      { g:'tech',  id:'e_rsi',    label:'RSI≥', min:0 },
      { g:'tech',  id:'e_ma',     label:'均線', options:MA },
      { g:'tech',  id:'e_kd',     label:'KD', chip:'KD ', options:[ANY, ['above', 'K &gt; D'], ['low', 'K≤20'], ['high', 'K≥80']] },
      { g:'tech',  id:'e_pos',    label:'52週位置', chip:'52週', options:[ANY, ['low', '低檔（下 40%）'], ['high', '高檔（上 40%）']] },
      { g:'hold',  id:'e_hold',   label:'持股', chip:'持股 ', type:'search', placeholder:'代號或名稱，如 2330', wide:true },
      { g:'hold',  id:'e_holdw',  label:'權重≥', unit:'%', min:0, needs:'e_hold' },
      { g:'hold',  id:'e_top10',  label:'前十大≤', unit:'%', min:0 },
      { g:'hold',  id:'e_issuer', label:'投信', options:[ANY] },   // 選項在資料載入後填入
    ],
    us: [
      { g:'cls',   id:'us_cls',   label:'類型', value:'equity', options:[['equity', '股票型'], ['bond', '債券型'], ['any', '全部']] },
      { g:'score', id:'us_grade', label:'評分等級', chip:'評分 ', options:GRADE },
      { g:'score', id:'us_score', label:'評分≥', unit:'分', min:0, max:100 },
      { g:'tech',  id:'us_rsi',   label:'RSI≥', min:0, max:100 },
      { g:'tech',  id:'us_ma',    label:'均線', options:US_MA },
    ],
  };

  // 欄位改變時各清單要重新篩選的函式
  const ON_CHANGE = { stock: 'apply()', etf: 'MKLAB_ETF.apply()', us: 'MKLAB_ETF.applyUs()' };

  const attr = (name, v) => (v == null ? '' : ` ${name}="${v}"`);

  function fieldHtml(f, onChange){
    const chip = f.chip !== undefined ? f.chip : (f.options ? '' : f.label);
    const data = attr('data-chip', chip) + attr('data-unit', f.unit) + attr('data-with', f.with) + attr('data-needs', f.needs);
    let control;
    if (f.options){
      const selected = f.value || f.options[0][0];
      control = `<select id="${f.id}"${data} onchange="${onChange}">` +
        f.options.map(([v, t]) => `<option value="${v}"${v === selected ? ' selected' : ''}>${t}</option>`).join('') + '</select>';
    } else {
      const kind = f.type === 'search' ? ' type="search"' : ` type="number" inputmode="decimal" step="any"${attr('min', f.min)}${attr('max', f.max)}`;
      const unit = f.suffix || f.unit;
      control = `<input${kind} id="${f.id}"${attr('value', f.value)} placeholder="${f.placeholder || '不限'}"${data} oninput="${onChange}">` +
        (unit ? `<span>${unit}</span>` : '');
    }
    return `<div class="cond${f.wide ? ' wide' : ''}"><div class="row"><label for="${f.id}">${f.label}</label>${control}</div></div>`;
  }

  // 'etf:cost' → 該分組所有欄位的 HTML
  function html(key){
    const [list, group] = String(key).split(':');
    return (LISTS[list] || []).filter(f => f.g === group).map(f => fieldHtml(f, ON_CHANGE[list])).join('');
  }

  function render(root){
    root.querySelectorAll('[data-fields]').forEach(el => { el.innerHTML = html(el.dataset.fields); });
  }

  const api = { LISTS: LISTS, html: html, render: render };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.filterFields = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

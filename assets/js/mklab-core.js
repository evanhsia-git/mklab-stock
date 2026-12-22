/*
 * mklab-core.js — 全站唯一表格模組（配置驅動）
 * 零依賴、plain <script>（可 file:// 直接開，無 ES module CORS 問題）
 *
 * 設計：22 欄一次定義於 COLUMNS，每頁只選「要哪幾欄」+ 資料陣列。
 *       排序 / 格式化 / 分頁 / 箭頭 全部集中在此，避免多份拷貝漂移。
 *
 * 用法：
 *   const t = new DataTable('tblId', {
 *     cols: ['sym','price','chg','score','pe',...],   // 欄位 id 順序
 *     rows: [...],                                    // 資料陣列（物件）
 *     pageSize: 10,                                   // 0 = 不分頁
 *     fieldMap: { ind:'nm' },                         // 選用：欄位 id → 實際資料鍵
 *     ctx: { del:(sym)=>... },                        // 選用：給 'act' 類欄位用
 *     defaultSort: 'score',                           // 選用
 *   });
 *   t.setRows(newRows);  // 更新資料後重渲染
 */
(function (global) {
  'use strict';

  // ---------- 欄位註冊表（全站唯一來源）----------
  // type: num | pct | str | html | act
  //   num  : 數值排序，(v==null?-Infinity:v) 比較；格式化交給 fmt
  //   pct  : 同 num（漲跌%）
  //   str  : 字串排序（localeCompare）
  //   html : 不排序（sortable:false），原樣輸出
  //   act  : 動作欄（移除/選取），不排序
  const COLUMNS = {
    sym:   { label:'股票代號', type:'str', sortable:true,  fmt:r=>r.sym!=null?String(r.sym):'-' },
    name:  { label:'名稱',    type:'str', sortable:true,  fmt:r=>(r.name||r.nm||'-') },
    price: { label:'價格',    type:'num', sortable:true,  fmt:r=>r.price!=null?Number(r.price).toLocaleString():'-' },
    chg:   { label:'漲跌%',   type:'pct', sortable:true,  fmt:r=>cellPct(r.chg) },
    close: { label:'收盤',    type:'num', sortable:true,  fmt:r=>r.close!=null?Number(r.close).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    chg_pct: { label:'漲跌%', type:'pct', sortable:true,  fmt:r=>cellPct(r.chg_pct) },
    score: { label:'綜合評分',type:'num', sortable:true, defDir:-1, fmt:r=>r.score!=null?r.score:'-' },
    pe:    { label:'PE',      type:'num', sortable:true,  fmt:r=>r.pe!=null?Number(r.pe).toFixed(2):'-' },
    pb:    { label:'PB',      type:'num', sortable:true,  fmt:r=>r.pb!=null?Number(r.pb).toFixed(2):'-' },
    eps:   { label:'EPS(年化)', type:'num', sortable:true,  fmt:r=>r.eps!=null?Number(r.eps).toFixed(2):'-' },
    roe:   { label:'ROE',     type:'num', sortable:true,  fmt:r=>(r.roe!=null?Number(r.roe).toFixed(2):'-') },
    roa:   { label:'ROA',     type:'num', sortable:true,  fmt:r=>(r.roa!=null?Number(r.roa).toFixed(2):'-') },
    div:   { label:'殖利率%', type:'num', sortable:true, defDir:-1, fmt:r=>r.div!=null?Number(r.div).toFixed(2)+'%':'-' },
    // 2026-11-17：DCF 估值指標（由 assets/js/valuation.js 計算，僅 DCF 分頁使用）
    val_graham: { label:'Graham',   type:'num', sortable:true, fmt:r=>r.val_graham!=null?Number(r.val_graham).toFixed(2):'-' },
    val_pe:     { label:'PE 合理價', type:'num', sortable:true, fmt:r=>r.val_pe!=null?Number(r.val_pe).toFixed(2):'-' },
    val_pb:     { label:'PB 合理價', type:'num', sortable:true, fmt:r=>r.val_pb!=null?Number(r.val_pb).toFixed(2):'-' },
    val_yield:  { label:'殖利率價',  type:'num', sortable:true, fmt:r=>r.val_yield!=null?Number(r.val_yield).toFixed(2):'-' },
    val_ref:    { label:'綜合參考價', type:'num', sortable:true, fmt:r=>r.val_ref!=null?Number(r.val_ref).toFixed(2):'-' },
    val_note:   { label:'註記', type:'text', sortable:false, fmt:r=>r.val_note||'' },
    val_upside: { label:'參考價上漲%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.val_upside!=null?cellPct(r.val_upside):'-' },
    shares:  { label:'張數',   type:'num', sortable:true, fmt:r=>r.lots!=null?Number(r.lots).toLocaleString(undefined,{maximumFractionDigits:3}):'-' },
    cost:    { label:'成本價', type:'num', sortable:true, fmt:r=>r.cost!=null?Number(r.cost).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    mktVal:  { label:'市值',   type:'num', sortable:true, defDir:-1, fmt:r=>r.mktVal!=null?Math.round(r.mktVal).toLocaleString():'-' },
    pnl:     { label:'損益',   type:'num', sortable:true, defDir:-1, fmt:r=>r.pnl!=null?(r.pnl>=0?'+':'')+Math.round(r.pnl).toLocaleString():'-' },
    pnlPct:  { label:'損益%',  type:'pct', sortable:true, defDir:-1, fmt:r=>r.pnlPct!=null?cellPct(r.pnlPct):'-' },
    weight:  { label:'佔比',   type:'num', sortable:true, defDir:-1, fmt:r=>r.weight!=null?Number(r.weight).toFixed(1)+'%':'-' },
    notesBadge: { label:'📝', type:'html', sortable:false, fmt:r=>{
      const c=(global.MKLAB && global.MKLAB.Notes ? global.MKLAB.Notes.get(r.sym) : []).length;
      return c ? '<span class="badge-notes" title="'+c+' 篇筆記" onclick="location.href=\'mklab-stock-research.html?sym='+r.sym+'\'">📝'+c+'</span>' : '<span class="text-muted">-</span>';
    } },
    trend: { label:'趨勢',    type:'str', sortable:true,  fmt:r=>(r.trend!=null?r.trend:(r.spct!=null?(r.spct>0?'+':'')+r.spct+'%':'-')) },
    spk:   { label:'趨勢',    type:'spark',sortable:false, fmt:r=>{ if(!r.spark||!r.spark.length) return '-'; const data=r.spark,min=Math.min(...data),max=Math.max(...data),rn=(max-min)||1; const p=data.map((d,i)=>`${(i/(data.length-1)*80).toFixed(1)},${(30-((d-min)/rn*30)).toFixed(1)}`).join(' '); const col=data[data.length-1]>=data[0]?'var(--up)':'var(--down)'; return `<div style="display:flex;justify-content:center"><svg viewBox="0 0 80 30" style="width:80px;height:30px;display:block"><polyline points="${p}" fill="none" stroke="${col}" stroke-width="1.5"/></svg></div>`; } },
    ind:   { label:'產業',    type:'str', sortable:true,  key:'ind', fmt:r=>(r.ind||r.nm||'-') },
    chg_1y: { label:'年漲跌%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_1y!=null?(r.chg_1y>0?'+':'')+Number(r.chg_1y).toFixed(2)+'%':'-' },
    rsi:   { label:'RSI',     type:'num', sortable:true,  fmt:r=>r.rsi!=null?r.rsi:'-' },
    cap:   { label:'市值(億)',type:'num', sortable:true,  fmt:r=>{ const v = r.market_cap!=null ? r.market_cap/1e8 : (r.cap!=null?r.cap:null); return v!=null ? Number(v).toFixed(2) : '-'; } },
    cap_fmt:    { label:'市值(USD)', type:'num', sortable:true, defDir:-1, fmt:r=>r.market_cap!=null?fmtUsdCap(r.market_cap):'-' },
    assets_fmt: { label:'規模(USD)', type:'num', sortable:true, defDir:-1, fmt:r=>r.net_assets!=null?fmtUsdCap(r.net_assets):'-' },
    expense_ratio: { label:'內扣費用率', type:'num', sortable:true, fmt:r=>r.expense_ratio!=null?Number(r.expense_ratio).toFixed(2)+'%':'-' },
    yield: { label:'配息率', type:'num', sortable:true, defDir:-1, fmt:r=>r.yield!=null?Number(r.yield).toFixed(2)+'%':'-' },
    listing_date: { label:'上市/上櫃日期', type:'str', sortable:true, fmt:r=>r.listing_date||'-' },
    // ETF 成份股（前 10 大）。僅 ETF 篩選頁在勾選「顯示前 10 大成份股」時才會加入表格欄位，
    // 其餘頁面與預設狀態都不顯示；資料來源 data/etf-holdings.json（官方投信為主、CMoney 備援）。
    holdings10: { label:'前10大成份股', type:'str', sortable:false, fmt:r=>r.holdings10||'-' },
    issuer: { label:'發行人', type:'str', sortable:true, fmt:r=>r.issuer||'-' },
    volume: { label:'成交量(張)', type:'num', sortable:true, defDir:-1, fmt:r=>r.volume!=null?Math.round(r.volume/1000).toLocaleString():'-' },
    chg_2y: { label:'2年漲跌%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_2y!=null?(r.chg_2y>0?'+':'')+Number(r.chg_2y).toFixed(2)+'%':'-' },
    chg_3m: { label:'3月漲跌%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_3m!=null?(r.chg_3m>0?'+':'')+Number(r.chg_3m).toFixed(2)+'%':'-' },
    chg_6m: { label:'6月漲跌%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_6m!=null?(r.chg_6m>0?'+':'')+Number(r.chg_6m).toFixed(2)+'%':'-' },
    chg_1m: { label:'月漲跌%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_1m!=null?(r.chg_1m>0?'+':'')+Number(r.chg_1m).toFixed(2)+'%':'-' },
    // 2026-12-09（Ivan：industry 成分股績效表）——漲跌欄位家族。口徑揭露（Phase 2 起）：
    //   1D/5D/20D/60D/120D/180D/1Y/3Y = 交易日口徑（stocks.json chg / chg_5d / chg_20d / chg_60d /
    //   chg_120d / chg_180d / chg_1y / chg_3y，由 compute_indicators.CHG_TD_PERIODS ←
    //   compute_periods.TRADING_DAY_PERIODS 單一來源計算——回看 N 筆有效收盤，基準=含最新在內的
    //   第 N 筆有效收盤；1Y=250、3Y=750 交易日，非日曆天，PR #71/#72）；YTD = 年初至今（calc_ytd）；
    //   chg_ytd = 美股年初至今（us-stocks.json chg_ytd）；chg_1m/3m/6m = 舊日曆天家族（保留相容）。
    //   資料不足一律 '-'（null），不補 0 不推測。
    chg1d:   { label:'1D',  type:'pct', sortable:true, key:'chg', fmt:r=>r.chg!=null?(r.chg>0?'+':'')+Number(r.chg).toFixed(2)+'%':'-' },  // key 指向實際資料欄——getVal 以 col.key||col.id 取值，缺 key 會排序靜默失效（2026-12-09 Ivan 實測發現）
    chg_5d:  { label:'5D',  type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_5d!=null?(r.chg_5d>0?'+':'')+Number(r.chg_5d).toFixed(2)+'%':'-' },
    chg_20d: { label:'20D', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_20d!=null?(r.chg_20d>0?'+':'')+Number(r.chg_20d).toFixed(2)+'%':'-' },
    chg_60d: { label:'60D', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_60d!=null?(r.chg_60d>0?'+':'')+Number(r.chg_60d).toFixed(2)+'%':'-' },
    chg_120d: { label:'120D',type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_120d!=null?(r.chg_120d>0?'+':'')+Number(r.chg_120d).toFixed(2)+'%':'-' },
    chg_180d:{ label:'180D',type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_180d!=null?(r.chg_180d>0?'+':'')+Number(r.chg_180d).toFixed(2)+'%':'-' },
    // chg_ytd：美股 us-stocks.json 的年初至今欄（TW 用 ytd key）——顯示名與全站統一為 YTD
    chg_ytd: { label:'YTD', type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_ytd!=null?(r.chg_ytd>0?'+':'')+Number(r.chg_ytd).toFixed(2)+'%':'-' },
    // YTD 沿用上方既有 ytd 欄位定義（label:'YTD'＋cellPct），此處不重複註冊（2026-12-09 第二輪修正）
    chg1y:   { label:'1Y',  type:'pct', sortable:true, key:'chg_1y', defDir:-1, fmt:r=>r.chg_1y!=null?(r.chg_1y>0?'+':'')+Number(r.chg_1y).toFixed(2)+'%':'-' },  // industry 表專用標籤（既有 chg_1y label='年漲跌%' 留給原頁面）；key 指向實際資料欄
    chg_3y:  { label:'3Y',  type:'pct', sortable:true, defDir:-1, fmt:r=>r.chg_3y!=null?(r.chg_3y>0?'+':'')+Number(r.chg_3y).toFixed(2)+'%':'-' },
    // 52 週位階：5 個等寬區間（0-20/20-40/40-60/60-80/80-100%），以 5 格小方塊顯示目前所在區間
    pos52: { label:'52週位階', type:'html', sortable:true, defDir:-1, fmt:r=>{
      if (r.pos52w_level==null) return '<span class="text-muted">-</span>';
      const lv = Number(r.pos52w_level);
      const cells = [1,2,3,4,5].map(i => `<i class="${i<=lv?'on':''}"></i>`).join('');
      return `<span class="pos52" title="52週位階 ${lv}/5（${(lv-1)*20}%~${lv*20}%）">${cells}</span>`;
    } },
    // 官方加值欄位（2026-11-14）：資料來自 data/market-extras.json，由頁面載入後併入每列。
    // 缺值一律顯示「-」（官方沒申報就沒有，不以 0 充數）。
    rev_yoy: { label:'月營收年增%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.rev_yoy!=null?(r.rev_yoy>0?'+':'')+Number(r.rev_yoy).toFixed(2)+'%':'-' },
    rev_ytd_yoy: { label:'累計營收年增%', type:'pct', sortable:true, defDir:-1, fmt:r=>r.rev_ytd_yoy!=null?(r.rev_ytd_yoy>0?'+':'')+Number(r.rev_ytd_yoy).toFixed(2)+'%':'-' },
    margin_fin: { label:'融資餘額(張)', type:'num', sortable:true, defDir:-1, fmt:r=>r.margin_fin!=null?Math.round(r.margin_fin).toLocaleString():'-' },
    margin_sec: { label:'融券餘額(張)', type:'num', sortable:true, defDir:-1, fmt:r=>r.margin_sec!=null?Math.round(r.margin_sec).toLocaleString():'-' },
    div_streak: { label:'連續配息(年)', type:'num', sortable:true, defDir:-1, fmt:r=>r.div_streak_years!=null?r.div_streak_years:'-' },
    div_cash: { label:'最近現金股利(元)', type:'num', sortable:true, defDir:-1, fmt:r=>r.div_cash_latest!=null?Number(r.div_cash_latest).toFixed(2):'-' },
    rsi14: { label:'RSI(14)', type:'num', sortable:true, fmt:r=>r.rsi14!=null?r.rsi14:'-' },
    pos52w_level: { label:'52週位階(1-5)', type:'num', sortable:true, fmt:r=>r.pos52w_level!=null?r.pos52w_level:'-' },
    // ETF 經理費／保管費：依個別基金規則或第三方參考資料；來源與驗證狀態由 fee_verified 標示。
    management_fee: { label:'經理費%', type:'num', sortable:true, fmt:r=>r.management_fee!=null?Number(r.management_fee).toFixed(2)+'%':'-' },
    custody_fee:    { label:'保管費%', type:'num', sortable:true, fmt:r=>r.custody_fee!=null?Number(r.custody_fee).toFixed(2)+'%':'-' },
    // 合計費率來源徽章：true/'official'=官方已驗證；false=未通過；pending=待核實。
    // 無 fee_verified 的其他表格仍不顯示來源標籤。
    total_fee:      { label:'合計費率%', type:'num', sortable:true, defDir:-1, fmt:r=>{
                        if (r.total_fee==null) return '-';
                        const tag = (r.fee_verified === true || r.fee_verified === 'official') ? '（官方）'
                                  : r.fee_verified === false ? '（未通過）'
                                  : (r.fee_verified === 'pending' || r.fee_verified) ? '（估算·待核實）' : '';
                        return Number(r.total_fee).toFixed(2)+'%'+tag;
                      }},
    market_cap: { label:'市值(元)', type:'num', sortable:true, fmt:r=>r.market_cap!=null?r.market_cap:'-' },
    beneficiaries: { label:'受益人數', type:'num', sortable:true, defDir:-1, fmt:r=>r.beneficiaries!=null?Number(r.beneficiaries).toLocaleString():'-' },
    net_assets_100m: { label:'資產規模(億元)', type:'num', sortable:true, defDir:-1, fmt:r=>r.net_assets_100m!=null?Number(r.net_assets_100m).toLocaleString():'-' },
    // 折溢價%＝(市價−淨值)/淨值（2026-11-22 新增，來源 data/etf-nav.json：TWSE MIS 每日淨值）
    premium_discount: { label:'折溢價%', key:'premium_discount_pct', type:'pct', sortable:true, fmt:r=>r.premium_discount_pct!=null?cellPct(r.premium_discount_pct):'-' },
    w1:    { label:'1週',     type:'pct', sortable:true,  fmt:r=>cellPct(r.w1) },
    m1:    { label:'1月',     type:'pct', sortable:true,  fmt:r=>cellPct(r.m1) },
    m3:    { label:'3月',     type:'pct', sortable:true,  fmt:r=>cellPct(r.m3) },
    m6:    { label:'6月',     type:'pct', sortable:true,  fmt:r=>cellPct(r.m6) },
    ytd:   { label:'YTD',     type:'pct', sortable:true,  fmt:r=>cellPct(r.ytd) },
    y1:    { label:'1年',     type:'pct', sortable:true,  fmt:r=>cellPct(r.y1) },
    cnt:   { label:'檔數',    type:'num', sortable:true,  fmt:r=>r.cnt!=null?r.cnt:'-' },
    alert: { label:'提醒',    type:'html',sortable:false, fmt:r=>r.alert?`<span class="alert">${r.alert}</span>`:'—' },
    del:   { label:'移除',    type:'act', sortable:false, fmt:(r,ctx)=>`<span class="del" onclick="${ctx.__cb}('${r.sym}')">✕</span>` },

    // ============================================================
    // 以下為預留欄位（2026-08）：資料管線尚未產出對應資料，
    // 目前沒有任何頁面的 cols:[...] 引用它們，不會顯示在畫面上。
    // 之後資料到位（GitHub fetch_data.py 補抓 / VPS 同步過來），
    // 只要在想顯示的頁面的 cols 陣列加上對應欄位名稱即可開放，
    // 不需要再回來改這裡的定義。
    // ============================================================

    // ── 財務體質（health_score 計算所需原料，MOPS 損益表/資產負債表）──
    debt_ratio:    { label:'負債比%',  type:'num', sortable:true, fmt:r=>r.debt_ratio!=null?Number(r.debt_ratio).toFixed(2)+'%':'-' },
    gross_margin:  { label:'毛利率%',  type:'num', sortable:true, defDir:-1, fmt:r=>r.gross_margin!=null?Number(r.gross_margin).toFixed(2)+'%':'-' },
    net_margin:    { label:'淨利率%',  type:'num', sortable:true, defDir:-1, fmt:r=>r.net_margin!=null?Number(r.net_margin).toFixed(2)+'%':'-' },

    // ── 股票健康度（VPS compute_health_score.py 同一套公式移植）──
    health_score:  { label:'健康度',   type:'num', sortable:true, defDir:-1, fmt:r=>r.health_score!=null?Number(r.health_score).toFixed(1):'-' },
    health_grade:  { label:'健康等級', type:'str', sortable:true, fmt:r=>r.health_grade||'-' },

    // ── KD ──
    k_value: { label:'K值', type:'num', sortable:true, fmt:r=>r.k_value!=null?Number(r.k_value).toFixed(1):'-' },
    d_value: { label:'D值', type:'num', sortable:true, fmt:r=>r.d_value!=null?Number(r.d_value).toFixed(1):'-' },

    // ── MACD ──
    macd_dif:  { label:'MACD DIF',  type:'num', sortable:true, fmt:r=>r.macd_dif!=null?Number(r.macd_dif).toFixed(3):'-' },
    macd_dea:  { label:'MACD DEA',  type:'num', sortable:true, fmt:r=>r.macd_dea!=null?Number(r.macd_dea).toFixed(3):'-' },
    macd_hist: { label:'MACD 柱狀', type:'num', sortable:true, fmt:r=>r.macd_hist!=null?Number(r.macd_hist).toFixed(3):'-' },

    // ── RSI（雙週期，跟既有的通用 rsi 欄位分開，避免混用）──
    rsi_6:  { label:'RSI(6)',  type:'num', sortable:true, fmt:r=>r.rsi_6!=null?Number(r.rsi_6).toFixed(1):'-' },
    rsi_14: { label:'RSI(14)', type:'num', sortable:true, fmt:r=>r.rsi_14!=null?Number(r.rsi_14).toFixed(1):'-' },

    // ── 均線 ──
    ma5:   { label:'MA5',   type:'num', sortable:true, fmt:r=>r.ma5!=null?Number(r.ma5).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma10:  { label:'MA10',  type:'num', sortable:true, fmt:r=>r.ma10!=null?Number(r.ma10).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma30:  { label:'MA30',  type:'num', sortable:true, fmt:r=>r.ma30!=null?Number(r.ma30).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma20:  { label:'MA20',  type:'num', sortable:true, fmt:r=>r.ma20!=null?Number(r.ma20).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma60:  { label:'MA60',  type:'num', sortable:true, fmt:r=>r.ma60!=null?Number(r.ma60).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma120: { label:'MA120', type:'num', sortable:true, fmt:r=>r.ma120!=null?Number(r.ma120).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    ma240: { label:'MA240(年線)', type:'num', sortable:true, fmt:r=>r.ma240!=null?Number(r.ma240).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },

    // ── 布林通道 ──
    boll_upper: { label:'布林上軌', type:'num', sortable:true, fmt:r=>r.boll_upper!=null?Number(r.boll_upper).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    boll_mid:   { label:'布林中軌', type:'num', sortable:true, fmt:r=>r.boll_mid!=null?Number(r.boll_mid).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    boll_lower: { label:'布林下軌', type:'num', sortable:true, fmt:r=>r.boll_lower!=null?Number(r.boll_lower).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },

    // ── 乖離率 ──
    bias_6:  { label:'乖離率(6)%',  type:'pct', sortable:true, fmt:r=>cellPct(r.bias_6) },
    bias_20: { label:'乖離率(20)%', type:'pct', sortable:true, fmt:r=>cellPct(r.bias_20) },

    // ── 均量 ──
    vol_ma5:  { label:'均量(5)',  type:'num', sortable:true, defDir:-1, fmt:r=>r.vol_ma5!=null?Math.round(r.vol_ma5).toLocaleString():'-' },
    vol_ma20: { label:'均量(20)', type:'num', sortable:true, defDir:-1, fmt:r=>r.vol_ma20!=null?Math.round(r.vol_ma20).toLocaleString():'-' },

    // ── 波動度／量能／其他技術指標 ──
    atr_14:     { label:'ATR(14)',   type:'num', sortable:true, defDir:-1, fmt:r=>r.atr_14!=null?Number(r.atr_14).toFixed(2):'-' },
    obv:        { label:'OBV',       type:'num', sortable:true, defDir:-1, fmt:r=>r.obv!=null?Math.round(r.obv).toLocaleString():'-' },
    williams_r: { label:'威廉指標',   type:'num', sortable:true, fmt:r=>r.williams_r!=null?Number(r.williams_r).toFixed(1):'-' },

    // ── 52 週高低 ──
    high_52w: { label:'52週高', type:'num', sortable:true, defDir:-1, fmt:r=>r.high_52w!=null?Number(r.high_52w).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
    low_52w:  { label:'52週低', type:'num', sortable:true, fmt:r=>r.low_52w!=null?Number(r.low_52w).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },

    // ── 當日極端標記 ──
    limit_up:   { label:'漲停', type:'html', sortable:false, fmt:r=>r.limit_up?'<span class="up">漲停</span>':'-' },
    limit_down: { label:'跌停', type:'html', sortable:false, fmt:r=>r.limit_down?'<span class="down">跌停</span>':'-' },

    // ── 除權息還原價 ──
    adj_close: { label:'還原收盤', type:'num', sortable:true, fmt:r=>r.adj_close!=null?Number(r.adj_close).toLocaleString(undefined,{maximumFractionDigits:2}):'-' },
  };

  // 漲跌顏色（全站唯一來源，台灣慣例）：漲＝up（紅）、跌＝down（綠）、持平＝flat（中性）、無資料＝''。
  // 以顯示的小數兩位判斷，避免畫面寫 0.00% 卻上色。
  function chgClass(v){
    if(v==null || v==='' || Number.isNaN(Number(v))) return '';
    const n = Number(Number(v).toFixed(2));
    return n>0 ? 'up' : (n<0 ? 'down' : 'flat');
  }
  // 多個期間並列的漲跌（例：1D -0.06% · 20D +9.39%），每一段各自依正負上色。items＝[[標籤, 數值], …]
  function chgLine(items){
    return items.map(([label, v]) => {
      const x = (v==null || v==='' || Number.isNaN(Number(v))) ? null : v;
      return `<span class="${chgClass(x)}">${label ? label + ' ' : ''}${cellPct(x)}</span>`;
    }).join(' · ');
  }
  function cellPct(v){
    if(v==null) return '-';
    const n=Number(v);
    return (n>0?'+':'')+n.toFixed(2)+'%';
  }
  // 美股市值/ETF規模用：把大數字格式化成易讀的 T(兆)/B(十億)/M(百萬)（美股慣例單位，跟台股「億」不同，不混用）
  function fmtUsdCap(n){
    if(n==null) return '-';
    n = Number(n);
    if(n >= 1e12) return '$' + (n/1e12).toFixed(2) + 'T';
    if(n >= 1e9)  return '$' + (n/1e9).toFixed(2) + 'B';
    if(n >= 1e6)  return '$' + (n/1e6).toFixed(1) + 'M';
    return '$' + n.toLocaleString();
  }

  const DAILY_CHG = ['chg', 'chg_pct', 'chg1d'];
  // 股票／ETF 排行表的漲跌與位階欄（首頁與 US 頁共用，順序即顯示順序）
  const PERIOD_COLS = ['chg', 'chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'ytd', 'chg1y', 'pos52'];
  function getVal(col, row, fieldMap){
    const key = (fieldMap && fieldMap[col.id]) || col.key || col.id;
    return row[key];
  }

  function compare(a, b, col, fieldMap){
    let va = getVal(col, a, fieldMap);
    let vb = getVal(col, b, fieldMap);
    if(col.type === 'str'){
      return String(va||'').localeCompare(String(vb||''));
    }
    // num / pct
    va = (va==null) ? -Infinity : Number(va);
    vb = (vb==null) ? -Infinity : Number(vb);
    return va - vb;
  }

  function DataTable(tableId, opts){
    this.tableId = tableId;
    this.table = document.getElementById(tableId);
    if(!this.table) throw new Error('DataTable: #'+tableId+' 不存在');
    this.opts = opts || {};
    this.cols = (opts.cols||[]).map(id=>{
      const def = COLUMNS[id];
      if(!def) throw new Error('DataTable: 未知欄位 "'+id+'"');
      return Object.assign({ id:id }, def);
    });
    this.rows = opts.rows || [];
    this.fieldMap = opts.fieldMap || {};
    this.dailyLimit = opts.dailyLimit !== false;
    this.pageSize = opts.pageSize || 0;
    this.page = 1;
    this.sortKey = opts.defaultSort || (this.cols.find(c=>c.sortable)||{}).id || null;
    this.sortDir = (this.sortKey && COLUMNS[this.sortKey] && COLUMNS[this.sortKey].defDir) ? COLUMNS[this.sortKey].defDir : -1;
    // act 欄的回呼名（避免直接把函式塞進 onclick 字串，改掛全域）
    this._ctx = opts.ctx || {};
    if(opts.onDel){
      const name = '__dt_del_'+tableId;
      global[name] = opts.onDel;
      this._ctx.__cb = name;
    }
    this._register();
    this._build();
    this.render();
  }

  DataTable.prototype._build = function(){
    let thead = this.table.querySelector('thead');
    if(!thead){ thead = document.createElement('thead'); this.table.appendChild(thead); }
    const tr = document.createElement('tr');
    this.cols.forEach(col=>{
      const th = document.createElement('th');
      th.textContent = col.label;
      th.setAttribute('data-k', col.id);
      if(col.sortable){ th.style.cursor = 'pointer'; }
      tr.appendChild(th);
    });
    thead.innerHTML = '';
    thead.appendChild(tr);
    if(!this.table.querySelector('tbody')){
      const tb = document.createElement('tbody');
      this.table.appendChild(tb);
    }
    // 注意：click 事件不再綁在 this.table 上（避免 DOM 引用漂移脫鉤）。
    // 改由 _register 註冊時建立「document 級事件委託」，按 tableId 找回實例（見下方 _register）。
  };

  DataTable.prototype.toggleSort = function(key){
    const col = this.cols.find(c=>c.id===key);
    if(!col || !col.sortable) return;
    if(this.sortKey === key){ this.sortDir *= -1; }
    else { this.sortKey = key; this.sortDir = (col.defDir!=null)?col.defDir:-1; }
    this.page = 1;
    try { console.log('[DT.toggleSort]', key, 'sortable=', col.sortable, 'dir=', this.sortDir, 'rows=', this.rows.length); } catch(e){}
    this.render();
  };

  // 換欄位（欄位勾選器用）：重建表頭；原排序欄若仍在則保留，否則退回第一個可排序欄
  DataTable.prototype.setCols = function(ids){
    this.cols = (ids||[]).map(id=>{
      const def = COLUMNS[id];
      if(!def) throw new Error('DataTable: 未知欄位 "'+id+'"');
      return Object.assign({ id:id }, def);
    });
    if(!this.cols.some(c=>c.id===this.sortKey)){
      const first = this.cols.find(c=>c.sortable);
      this.sortKey = first ? first.id : null;
      this.sortDir = (first && first.defDir) ? first.defDir : -1;
    }
    this.page = 1;
    this._build();
    this.render();
  };

  DataTable.prototype.setRows = function(rows){
    this.rows = rows || [];
    this.page = 1;
    this.render();
  };

  DataTable.prototype._sorted = function(){
    if(!this.sortKey) return this.rows.slice();
    const col = this.cols.find(c=>c.id===this.sortKey);
    if(!col) return this.rows.slice();
    const self = this;
    try {
      return this.rows.slice().sort((a,b)=> compare(a,b,col,self.fieldMap) * self.sortDir);
    } catch(e){
      console.error('[DataTable._sorted]', this.sortKey, e);
      return this.rows.slice();
    }
  };

  DataTable.prototype.render = function(){
    const col = this.cols.find(c=>c.id===this.sortKey);
    // 表頭箭頭
    this.table.querySelectorAll('thead th').forEach(th=>{
      const k = th.getAttribute('data-k');
      let txt = th.textContent.replace(/\s*[▲▼]$/,'');
      if(k === this.sortKey && col && col.sortable){
        txt += (this.sortDir===-1 ? ' ▼' : ' ▲');
      }
      th.textContent = txt;
    });
    // 分頁
    let view = this._sorted();
    let totalPages = 1;
    if(this.pageSize > 0){
      totalPages = Math.max(1, Math.ceil(view.length / this.pageSize));
      if(this.page > totalPages) this.page = totalPages;
      view = view.slice((this.page-1)*this.pageSize, this.page*this.pageSize);
    }
    // 內容
    const ctx = this._ctx;
    const rowsHtml = view.map(r=>{
      const tds = this.cols.map(c=>{
        const rawVal = getVal(c,r,this.fieldMap);
        const v = (typeof c.fmt === 'function') ? c.fmt(r, ctx) : (rawVal!=null?rawVal:'-');
        let cls = (c.type==='pct') ? chgClass(rawVal) : '';
        // 單日漲跌超過台股 ±10% 漲跌停限制時改用警示色。只適用單日欄位：
        // 20D／1Y 等多日報酬超過 10% 很正常，仍依漲紅跌綠；美股無漲跌停，以 dailyLimit:false 關閉。
        if(this.dailyLimit && DAILY_CHG.includes(c.id) && typeof rawVal==='number' && Math.abs(rawVal) > 10){
          cls = 'warn';
        }
        return `<td class="${cls}">${v}</td>`;
      }).join('');
      return `<tr>${tds}</tr>`;
    }).join('') || `<tr><td colspan="${this.cols.length}" style="text-align:center;color:var(--muted)">無資料</td></tr>`;
    this.table.querySelector('tbody').innerHTML = rowsHtml;
    // 分頁條
    const pagerId = this.opts.pagerId;
    if(pagerId && this.pageSize>0){
      const el = document.getElementById(pagerId);
      if(el){
        let b='';
        for(let i=1;i<=totalPages;i++) b+=`<button class="${i===this.page?'on':''}" onclick="__dt_goto('${this.opts._inst}',${i})">${i}</button>`;
        el.innerHTML=b;
      }
    }
  };

  // 分頁跳轉（掛全域）+ 按 tableId 查表（document 級 click 委託用）
  const _instances = {};   // keyed by opts._inst（分頁）
  const _byTable = {};     // keyed by tableId（click 委託）
  let _seq = 0;
  let _docBound = false;
  DataTable.prototype._register = function(){
    this.opts._inst = 'dt'+(_seq++);
    _instances[this.opts._inst] = this;
    _byTable[this.tableId] = this;
    global.__dt_goto = function(inst, p){ const t=_instances[inst]; if(t){ t.page=p; t.render(); } };
    // 全站只綁一次：document 層監聽 thead th 點擊 → 按 tableId 找回實例排序。
    // 優點：永遠不依賴「建構時捕獲的 DOM 引用」，徹底消除脫鉤類錯誤。
    if(!_docBound){
      document.addEventListener('click', function(e){
        const th = e.target.closest('thead th');
        if(!th) return;
        const tbl = th.closest('table');
        if(!tbl || !tbl.id) return;
        const inst = _byTable[tbl.id];
        if(inst){ console.log('[DT doc-click]', tbl.id, th.getAttribute('data-k')); inst.toggleSort(th.getAttribute('data-k')); }
      });
      _docBound = true;
      console.log('[DT] document-level click delegation bound');
    }
  };

  // 包裝建構：自動註冊實例供分頁用
  const _origNew = DataTable;
  function create(tableId, opts){
    return new _origNew(tableId, opts);
  }

  // ============================================================
  // 共用設定抽屜（全站唯一，所有頁一致）
  // ============================================================
  const DRAWER_CFG = {
    appearance: {
      dark: true,                                   // 顯示深色主題開關
      darkOn: true,                                 // 預設開
      lang: true,                                   // 顯示語言切換
    },
    help: {
      doc: 'mklab-stock-help.html',                  // 功能說明（使用/資料源/評分標準）
      log: 'mklab-stock-log.html',                    // 開發日誌
      sources: 'mklab-stock-sources.html',            // 台股官方資料來源與 API 整理
      readme: 'https://github.com/evanhsia-git/mklab-stock#readme', // GitHub README
    },
    system: {
      version: 'v3.0',                              // 版本字串（不含 dashboard 前綴）
      source:  'TWSE/TPEX/Yahoo',
      updated: null,
      status:  '● 正常運作',
    },
  };

  function drawerHTML(){
    const c = DRAWER_CFG;
    const darkOn = (localStorage.getItem('mk_dark')!=='0') && c.appearance.darkOn;
    const lang = localStorage.getItem('mk_lang') || 'zh';
    let h = '<h3>設定</h3>';
    h += '<h4>外觀</h4>';
    if(c.appearance.dark){
      h += `<div class="row"><span>深色主題</span><button class="switch ${darkOn?'on':''}" id="swDark" onclick="MKLAB.Drawer.toggleDark()"></button></div>`;
    }
    if(c.appearance.lang){
      h += `<div class="row"><span>語言</span><div class="seg"><button id="langZh" class="${lang==='zh'?'on':''}" onclick="MKLAB.setLang('zh')">中文</button><button id="langEn" class="${lang==='en'?'on':''}" onclick="MKLAB.setLang('en')">EN</button></div></div>`;
    }
    // 舊版設定抽屜資料匯出入口已移除；八種下載統一由資料庫管理中心提供。
    h += '<h4>資料來源</h4>';
    h += `<div class="row"><a href="${c.help.sources}">台股官方資料來源與 API 整理 ↗</a></div>`;
    h += '<h4>說明</h4>';
    h += `<div class="row"><a href="${c.help.doc}">功能說明（使用/資料源/評分標準）↗</a></div>`;
    h += `<div class="row"><a href="${c.help.log}">開發日誌 ↗</a></div>`;
    h += '<div class="row"><a href="mklab-stock-status.html">資料庫管理中心 ↗</a></div>'; // 使用原生導覽，與說明／日誌連結一致
    h += `<div class="row"><a href="${c.help.readme}" target="_blank" rel="noopener">GitHub README ↗</a></div>`;
    h += '<h4>System</h4>';
    const s = c.system;
    h += `<div class="sys-note">版本：${s.version}<br>資料源：${s.source}<br>最後更新：${s.updated}<br>狀態：<span class="up">${s.status}</span></div>`;
    return h;
  }

  const Drawer = {
    init(){
      const el = document.getElementById('drawer');
      if(!el) return;
      // 保留現有的 close-x 和 drawer-content，只注入 drawerHTML()
      const content = el.querySelector('.drawer-content');
      if(content){
        content.innerHTML = drawerHTML();
      }
      // bfcache／頁面狀態還原防殘留（2026-12-10 Ivan 回報：管理中心頁設定面板「卡在上面」）：
      // iOS Safari 等瀏覽器從歷史返回（pageshow persisted=true）會原樣還原 DOM——
      // 上次離開前開著的 drawer 會在未點擊的情況下蓋住頁面，且 DOMContentLoaded 不會重跑
      // （status.html 既有的 Drawer.close() 修補攔不到）。此處在 pageshow 一律收合，
      // 使用者要設定再點齒輪即可，屬展示狀態不影響資料。
      window.addEventListener('pageshow', (e) => {
        if (e.persisted) this.close();
      });
      // 套用初始深淺色
      const darkOn = (localStorage.getItem('mk_dark')!=='0') && DRAWER_CFG.appearance.darkOn;
      document.documentElement.setAttribute('data-theme', darkOn?'dark':'light');
      const sw = document.getElementById('swDark'); if(sw) sw.classList.toggle('on', darkOn);
      // 動態更新「最後更新」日期：讀 stocks.json 的 meta.as_of
      // 走 MKLAB.data（共用快取 ＋ 進行中請求去重）。原本直接用原生 fetch 會繞過快取，
      // 使同一個 stocks.json 在同一頁被多抓一次（實測 drawer 初始化與 open 各抓一次）。
      const _asofReq = (global.MKLAB && global.MKLAB.data)
        ? global.MKLAB.data.json('stocks')
        : fetch('data/stocks.json').then(r=>r.ok?r.json():null);
      _asofReq.then(d=>{
        const asof = d && d.meta && d.meta.as_of;
        if(asof){
          DRAWER_CFG.system.updated = asof;
          const note = el.querySelector('.sys-note');
          if(note) note.innerHTML = `版本：${DRAWER_CFG.system.version}<br>資料源：${DRAWER_CFG.system.source}<br>最後更新：${asof}<br>狀態：<span class="up">${DRAWER_CFG.system.status}</span>`;
        }
      }).catch(e=>{ console.warn('[Drawer] fetch stocks.json failed:', e); });
    },
    toggle(){
      const el = document.getElementById('drawer'); if(!el) return;
      if (el.classList.contains('open')) this.close(); else this.open();
    },
    open(){
      const el = document.getElementById('drawer'); if(!el) return;
      el.classList.add('open');
      const mask = document.querySelector('.drawer-mask'); if(mask) mask.classList.add('open');
      // index 首頁有自選，開抽屜時刷新
      if(typeof renderWatch === 'function') renderWatch();
      // 刷新 System 區塊的「最後更新」日期（同樣走 MKLAB.data，不再另抓一次）
      const _asofReq2 = (global.MKLAB && global.MKLAB.data)
        ? global.MKLAB.data.json('stocks')
        : fetch('data/stocks.json').then(r=>r.ok?r.json():null);
      _asofReq2.then(d=>{
        const asof = d && d.meta && d.meta.as_of;
        if(asof){
          DRAWER_CFG.system.updated = asof;
          const note = el.querySelector('.sys-note');
          if(note){
            const sys = DRAWER_CFG.system;
            note.innerHTML = `版本：${sys.version}<br>資料源：${sys.source}<br>最後更新：${asof}<br>狀態：<span class="up">${sys.status}</span>`;
          }
        }
      }).catch(e=>{ console.warn('[Drawer.open] fetch stocks.json failed:', e); });
      // 啟動系統時間定時器
      this.startSysTimer();
    },
    close(){
      const el = document.getElementById('drawer'); if(!el) return;
      el.classList.remove('open');
      const mask = document.querySelector('.drawer-mask'); if(mask) mask.classList.remove('open');
      // 停止系統時間定時器
      this.stopSysTimer();
    },
    toggleDark(){
      const on = document.documentElement.getAttribute('data-theme')==='dark';
      const next = !on;
      document.documentElement.setAttribute('data-theme', next?'dark':'light');
      localStorage.setItem('mk_dark', next?'1':'0');
      const sw = document.getElementById('swDark'); if(sw) sw.classList.toggle('on', next);
    },
    setLang(l){
      localStorage.setItem('mk_lang', l);
      const zh = document.getElementById('langZh'), en = document.getElementById('langEn');
      if(zh) zh.classList.toggle('on', l==='zh');
      if(en) en.classList.toggle('on', l==='en');
    },
    // 系統時間定時器：每分鐘更新一次 System 區塊的日期/時間/星期
    startSysTimer(){
          if (this._sysTimer) return;
          this._sysTimer = setInterval(() => {
            const el = document.getElementById('drawer');
            if (!el || !el.classList.contains('open')) return;
            const note = el.querySelector('.sys-note');
            if (!note) return;
            const now = new Date();
            const sys = DRAWER_CFG.system;
            const dateStr = now.toLocaleDateString('zh-TW', { year: 'numeric', month: '2-digit', day: '2-digit' });
            const timeStr = now.toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
            const weekStr = ['日','一','二','三','四','五','六'][now.getDay()];
            note.innerHTML = `版本：${sys.version}<br>資料源：${sys.source}<br>最後更新：${sys.updated || '更新中…'}<br>當前時間：${dateStr} (週${weekStr}) ${timeStr}<br>狀態：<span class="up">${sys.status}</span>`;
          }, 60000); // 每分鐘
          // 立即執行一次
          try {
            const el = document.getElementById('drawer');
            if (el && el.classList.contains('open')) {
              const note = el.querySelector('.sys-note');
              if (note) {
                const now = new Date();
                const sys = DRAWER_CFG.system;
                const dateStr = now.toLocaleDateString('zh-TW', { year: 'numeric', month: '2-digit', day: '2-digit' });
                const timeStr = now.toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
                const weekStr = ['日','一','二','三','四','五','六'][now.getDay()];
                note.innerHTML = `版本：${sys.version}<br>資料源：${sys.source}<br>最後更新：${sys.updated || '更新中…'}<br>當前時間：${dateStr} (週${weekStr}) ${timeStr}<br>狀態：<span class="up">${sys.status}</span>`;
              }
            }
          } catch(e) {
            console.warn('[Drawer.startSysTimer] initial update failed:', e);
          }
        },
    stopSysTimer(){
      if (this._sysTimer) {
        clearInterval(this._sysTimer);
        this._sysTimer = null;
      }
    },
  };

  // ============================================================
  // 共用自選清單（watchlist 與首頁「我的自選」共用同一份）
  //   localStorage 'mk_watch' = JSON 陣列 [{sym,name}]
  //   價格/漲跌優先從 stocks.json 取真實值（caller 傳入 map）
  // ============================================================
  const WATCH_KEY = 'mk_watch';
  const DEFAULT_WATCH = ['2330','2454','2308','2317','3711'];

  const Watch = {
    list(){
      try {
        const v = JSON.parse(localStorage.getItem(WATCH_KEY));
        if(Array.isArray(v) && v.length) return v;
      } catch(e){}
      return DEFAULT_WATCH.map(s=>({sym:s, name:''}));
    },
    save(arr){ localStorage.setItem(WATCH_KEY, JSON.stringify(arr)); },
    add(sym, name){
      const arr = this.list();
      if(arr.some(x=>x.sym===sym)) return arr;
      arr.push({sym, name:name||''});
      this.save(arr); return arr;
    },
    remove(sym){
      const arr = this.list().filter(x=>x.sym!==sym);
      this.save(arr); return arr;
    },
    // 用 stocks.json map（{sym:{price,chg,pe,roe,alert,name}}）補真實值
    decorate(priceMap){
      return this.list().map(x=>{
        const p = priceMap && priceMap[x.sym];
        return Object.assign({}, x, {
          name:  p&&p.name ? p.name : x.name,   // 優先用 stocks.json 真實名稱
          price: p&&p.price!=null?p.price:null,
          chg:   p&&p.chg!=null?p.chg:null,
          pe:    p&&p.pe!=null?p.pe:null,
          pb:    p&&p.pb!=null?p.pb:null,
          roe:   p&&p.roe!=null?p.roe:null,
          alert: p&&p.alert?p.alert:'',
        });
      });
    },
  };

  // ============================================================
  // 頂部工具列模組（搜尋鍵 / 深色按鈕 / GitHub 跳轉 / 設定鍵）
  //   5 頁共用同一份標記與行為，避免各頁重複寫導覽與工具列。
  //   呼叫：MKLAB.Shell.mount({ active:'market', onSearch:fn })
  // ============================================================
  const NAV = [
    { key:'market',    label:'Market',    href:'index.html' },
    { key:'screener',  label:'Screener',  href:'mklab-stock-screener.html' },
    { key:'research',  label:'Research',  href:'mklab-stock-research.html' },
    { key:'industry',  label:'Industry',  href:'mklab-stock-industry.html' },
    { key:'us',        label:'US',        href:'mklab-stock-us.html' },
    { key:'watchlist', label:'Watchlist', href:'mklab-stock-watchlist.html' },
    { key:'compare',   label:'Compare',   href:'mklab-stock-compare.html' },
    { key:'backtest',  label:'Backtest',  href:'mklab-stock-backtest.html' },
    { key:'portfolio', label:'Portfolio', href:'mklab-stock-portfolio.html' },
    { key:'digest',    label:'Digest',    href:'mklab-stock-digest.html' },
  ];
  const SHELL_CFG = {
    brand: 'mklab-stock',
    github: 'https://github.com/evanhsia-git/mklab-stock',
  };
  const ICON = {
    search:'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
    dark:'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
    github:'<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M9 19c-5 1.5-5-2.5-7-3m14 6v-3.9a3.4 3.4 0 0 0-1-2.6c3-.3 6-1.5 6-6.5a5 5 0 0 0-1.4-3.5a4.7 4.7 0 0 0-.1-3.5s-1.1-.3-3.5 1.3a12 12 0 0 0-6.3 0C6.5 1.3 5.4 1.6 5.4 1.6a4.7 4.7 0 0 0-.1 3.5A5 5 0 0 0 4 8.6c0 5 3 6.2 6 6.5a3.4 3.4 0 0 0-1 2.6V22"/></svg>',
    gear:'<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>',
  };

  // 頁尾版本字串：全站唯一來源＝DRAWER_CFG.system.version。
  // 各頁不再寫死版本（曾出現頁尾「Web Components v2.0」與抽屜「dashboard v3.0」不一致），
  // 由 Shell.mount() 統一填入 .footer-inner 的版本節點；沒有節點就建立、有舊字串就就地接管。
  function injectFooterVersion(){
    const inner = document.querySelector('.footer-inner');
    if(!inner) return;
    const text = 'mklab-stock · ' + DRAWER_CFG.system.version;
    let el = inner.querySelector('.footer-version');
    if(!el){
      const legacy = Array.from(inner.querySelectorAll('span'))
        .find(s => /mklab-stock\s*·/.test(s.textContent));
      el = legacy || document.createElement('span');
      el.className = 'footer-version';
      if(!legacy) inner.insertBefore(el, inner.firstChild);
    }
    el.textContent = text;
  }

  const Shell = {
    mount(opts){
      opts = opts || {};
      const bar = document.getElementById('utilbar');
      if(!bar) return;
      const active = opts.active || '';
      const navHtml = NAV.map(n=>`<a href="${n.href}" class="${n.key===active?'active':''}">${n.label}</a>`).join('');
      // 靜態殼由 HTML 提供（<div id="utilbar" class="utilbar"><nav id="mainNav" class="nav"></nav>...），
      // 此處只填充導覽連結與右側工具鈕，保留 <nav> 與 .utilbar 在靜態 DOM（QA 靜態掃描可見）。
      const nav = document.getElementById('mainNav');
      if(nav) nav.innerHTML = navHtml;
      // 品牌（靜態殼的 #brand，保持 SHELL_CFG.brand 單一來源）
      const brand = document.getElementById('brand');
      if(brand) brand.textContent = SHELL_CFG.brand;
      // 右側工具區：搜尋 / 深色 / GitHub / 設定
      bar.querySelectorAll('[data-shell-tools]').forEach(el=>el.remove()); // 避免重複掛載
      const tools = document.createElement('span');
      tools.setAttribute('data-shell-tools','');
      tools.className = 'shell-tools';
      tools.style.cssText = 'display:flex; align-items:center; gap:8px; margin-left:auto;';
      tools.innerHTML =
        `<div class="search collapsed" id="searchBox">` +
          `<input id="q" placeholder="搜尋代號，如 2330" onkeydown="if(event.key==='Enter')MKLAB.Shell.doSearch()">` +
          `<button class="fab-btn" style="width:32px;height:32px" onclick="MKLAB.Shell.toggleSearch()" title="搜尋">${ICON.search}</button>` +
        `</div>` +
        `<button class="fab-btn" onclick="MKLAB.Drawer.toggleDark()" title="主題">${ICON.dark}</button>` +
        `<a class="fab-btn" href="${SHELL_CFG.github}" target="_blank" rel="noopener" title="GitHub">${ICON.github}</a>` +
        `<button class="fab-btn" onclick="MKLAB.Drawer.toggle()" title="設定">${ICON.gear}</button>`;
      bar.appendChild(tools);
      // 深色按鈕同步初始狀態
      const darkOn = (localStorage.getItem('mk_dark')!=='0') && DRAWER_CFG.appearance.darkOn;
      document.documentElement.setAttribute('data-theme', darkOn?'dark':'light');
      // 頁尾版本（單一來源：DRAWER_CFG.system.version）
      injectFooterVersion();
    },
    toggleSearch(){
      const b = document.getElementById('searchBox');
      if(!b) return;
      const inp = b.querySelector('input');
      const exp = b.classList.toggle('expanded');
      b.classList.toggle('collapsed', !exp);
      if(exp){ inp.style.display='block'; inp.focus(); } else { inp.style.display='none'; }
    },
    doSearch(){
      const v = document.getElementById('q');
      const val = v ? v.value.trim() : '';
      if(!val) return;
      window.location.href = 'mklab-stock-research.html?sym=' + encodeURIComponent(val);
    },
  };

  // 統一格式化 as_of 日期：資料來源可能是 20260713 或 2026-07-13，一律正規化為 YYYY-MM-DD
  function formatAsOf(raw) {
    if (raw == null) return '';
    const s = String(raw).trim();
    const m8 = s.match(/^(\d{4})(\d{2})(\d{2})$/);
    if (m8) return `${m8[1]}-${m8[2]}-${m8[3]}`;
    return s;
  }

  // 各頁共用：更新 header 的 .freshness 黃標文字，格式統一
  function setFreshness(asof) {
    const f = document.querySelector('.freshness');
    if (!f) return;
    if (!asof) { f.textContent = '無法載入收盤資料'; return; }
    f.textContent = '資料以 ' + formatAsOf(asof) + ' 收盤為準（Build-Time 自動更新）';
  }

  // 頁面已經自己載入了 stocks.json（doc）時用：更新黃標並回傳資料日（沒有則 null）。取代各頁重複的 doc.meta.as_of 取值＋setFreshness
  function applyFreshness(doc) {
    const asof = (doc && doc.meta && doc.meta.as_of) || null;
    setFreshness(asof);
    return asof;
  }

  // 各頁共用：讀 stocks.json 的 meta.as_of 並更新黃標文字；失敗時顯示「無法載入」，不拋錯。回傳 meta（失敗為 null）
  async function loadFreshness() {
    try {
      const doc = await global.MKLAB.data.json('stocks');
      setFreshness(doc && doc.meta && doc.meta.as_of);
      return doc;
    } catch (e) {
      setFreshness(null);
      return null;
    }
  }

  // ============================================================
  //  市場寬度面板（Industry / Breadth 兩頁共用；原本各頁各寫一份，約 95% 重複）
  //  需要頁面上有 #breadthSummary、#histWrap、#indBreadthTable，（選用）#breadthMeta
  // ============================================================
  const BreadthPanel = (function () {
    const BUCKETS = [
      { label: '< -7%',    test: v => v < -7 },
      { label: '-7~-3%',   test: v => v >= -7 && v < -3 },
      { label: '-3~-1%',   test: v => v >= -3 && v < -1 },
      { label: '-1~0%',    test: v => v >= -1 && v < 0 },
      { label: '0~1%',     test: v => v >= 0 && v < 1 },
      { label: '1~3%',     test: v => v >= 1 && v < 3 },
      { label: '3~7%',     test: v => v >= 3 && v < 7 },
      { label: '> 7%',     test: v => v >= 7 },
    ];

    // P0-5：市場寬度只計「一般股票」且「有有效漲跌幅」的檔數。
    // 排除 ETF / 其他證券（security_type !== 'stock'）與 chg 為 null 的檔數（不補 0、不當作平盤）。
    function validStocks(stocks) {
      return stocks.filter(r => r.security_type === 'stock' && typeof r.chg === 'number' && !Number.isNaN(r.chg));
    }

    function renderSummary(stocks) {
      const up = stocks.filter(r => r.chg > 0).length;
      const down = stocks.filter(r => r.chg < 0).length;
      const flat = stocks.filter(r => r.chg === 0).length;
      const ratio = down > 0 ? (up / down).toFixed(2) : '∞';
      const cards = [
        { label: '上漲家數', val: up, cls: 'up' },
        { label: '下跌家數', val: down, cls: 'down' },
        { label: '平盤家數', val: flat, cls: '' },
        { label: '漲跌家數比', val: ratio, cls: '' },
      ];
      document.getElementById('breadthSummary').innerHTML = cards.map(c =>
        `<div class="card"><div class="card-title">${c.label}</div><div class="card-val ${c.cls}">${c.val}</div></div>`
      ).join('');
    }

    function renderHistogram(stocks) {
      const counts = BUCKETS.map(b => stocks.filter(r => b.test(r.chg)).length);
      const max = Math.max(...counts, 1);
      let html = '';
      BUCKETS.forEach((b, i) => {
        const pct = (counts[i] / max * 100).toFixed(1);
        const color = b.label.startsWith('-') || b.label.startsWith('<') ? 'var(--down)' : (b.label.startsWith('>') || (!b.label.startsWith('0') && !b.label.startsWith('-')) ? 'var(--up)' : 'var(--muted)');
        html += `<div class="breadth-bar-row">
          <span class="breadth-bar-label">${b.label}</span>
          <span class="breadth-bar-track"><span class="breadth-bar-fill" style="width:${pct}%;--bar-fill:${color};"></span></span>
          <span class="breadth-bar-count">${counts[i]} 檔</span>
        </div>`;
      });
      document.getElementById('histWrap').innerHTML = html;
    }

    // 產業上漲比例：分母只用「有效行情」檔數；成分股總數與有效行情數分開顯示
    function renderIndBreadth(stocks) {
      const byInd = {};
      stocks.forEach(r => {
        if (!r.ind) return;
        const d = byInd[r.ind] = byInd[r.ind] || { ind: r.ind, up: 0, valid: 0, members: 0 };
        d.members++;
        if (typeof r.chg === 'number' && !Number.isNaN(r.chg)) {
          d.valid++;
          if (r.chg > 0) d.up++;
        }
      });
      const rows = Object.values(byInd).map(d => ({ ...d, upRatio: d.valid ? (d.up / d.valid * 100) : null }));
      rows.sort((a, b) => (b.upRatio == null) - (a.upRatio == null) || (b.upRatio || 0) - (a.upRatio || 0));
      let html = '<thead><tr><th>產業</th><th>上漲家數</th><th>有效行情</th><th>成分股</th><th>上漲比例</th></tr></thead><tbody>';
      rows.forEach(r => {
        const ratio = r.upRatio == null ? '-' : r.upRatio.toFixed(1) + '%';
        const cls = r.upRatio == null ? '' : chgClass(r.upRatio - 50);
        html += `<tr><td>${r.ind}</td><td>${r.up}</td><td>${r.valid}</td><td>${r.members}</td><td class="${cls}">${ratio}</td></tr>`;
      });
      html += '</tbody>';
      document.getElementById('indBreadthTable').innerHTML = html;
    }

    // 由產業頁的啟動流程呼叫；stocks 由同一次 MKLAB.data.stocks() 取得，不重複請求
    function render(allStocks, asof) {
      try {
        const common = allStocks.filter(r => r.security_type === 'stock');
        const valid = validStocks(allStocks);
        renderSummary(valid);
        renderHistogram(valid);
        renderIndBreadth(common);
        const meta = document.getElementById('breadthMeta');
        if (meta) {
          const excludedNull = common.length - valid.length;
          const excludedOther = allStocks.length - common.length;
          meta.textContent = `基準日 ${asof || '-'}｜一般股票 ${common.length} 檔，有效行情 ${valid.length} 檔（上漲 + 下跌 + 平盤 = 有效行情）｜` +
            `排除無行情 ${excludedNull} 檔、ETF/其他證券 ${excludedOther} 檔`;
        }
      } catch (e) {
        console.warn('[breadth] render failed:', e);
        const el = document.getElementById('breadthSummary');
        if (el) el.innerHTML = '<p class="muted-small-top">市場寬度載入失敗：' + (e && e.message ? e.message : e) + '</p>';
      }
    }
    // _test：僅供 Node 單元測試使用（PR-14，取代測試端以正規表示式抽取原始碼）
    return { render, _test: { BUCKETS, validStocks } };
  })();

  // ============================================================
  //  Notes（個股筆記，localStorage 共用模組，Research/Watchlist 共用）
  // ============================================================
  const NOTES_KEY = 'mk_notes';
  function _loadNotes(){ try{ return JSON.parse(localStorage.getItem(NOTES_KEY)||'{}'); }catch(e){ return {}; } }
  function _saveNotes(obj){ try{ localStorage.setItem(NOTES_KEY, JSON.stringify(obj)); }catch(e){} }
  const Notes = {
    get(sym){ const all=_loadNotes(); return all[sym]||[]; },
    add(sym, text, tag, trade){
      if(!sym || !text || !text.trim()) return;
      const all=_loadNotes();
      all[sym]=all[sym]||[];
      const rec = { ts:new Date().toISOString(), text:text.trim(), tag:tag||'' };
      // 交易紀錄（買進/賣出）：額外保存交易日期、價格、股數，供持股與損益計算使用
      if (trade) rec.trade = { date: trade.date, price: Number(trade.price), shares: Number(trade.shares) };
      all[sym].unshift(rec);
      _saveNotes(all);
    },
    remove(sym, ts){
      const all=_loadNotes();
      if(!all[sym]) return;
      all[sym]=all[sym].filter(n=>n.ts!==ts);
      _saveNotes(all);
    },
  };

  // ============================================================
  //  Portfolio（投資組合，localStorage 共用模組）
  //  單位：holding.shares 一律為「股」。UI 以「張」輸入（1 張 = 1000 股），換算後存入。
  //  舊版 key mk_portfolio_v1 的 shares 實際是張數；首次讀取時乘以 1000 遷移到 v2。
  //  v1 原始資料不刪除（保留作為備份）。
  // ============================================================
  const PORTFOLIO_KEY = 'mk_portfolio_v2';
  const PORTFOLIO_KEY_V1 = 'mk_portfolio_v1';
  const SHARES_PER_LOT = 1000;
  function _readJSON(k){ try{ const raw=localStorage.getItem(k); return raw==null?null:JSON.parse(raw); }catch(e){ return null; } }
  function _migrateV1(){
    const v1 = _readJSON(PORTFOLIO_KEY_V1);
    if (!Array.isArray(v1)) return null;
    return v1.map(h => ({ sym: String(h.sym), shares: Math.round(Number(h.shares) * SHARES_PER_LOT), cost: Number(h.cost), note: h.note || '' }));
  }
  const Portfolio = {
    SHARES_PER_LOT,
    lotsToShares(lots){ return Math.round(Number(lots) * SHARES_PER_LOT); },
    sharesToLots(shares){ return Number(shares) / SHARES_PER_LOT; },
    // 純函式：單一持股的估值（price 為 null 時市值與損益回傳 null，不補 0）
    valuation(h, price){
      const costTotal = Number(h.cost) * Number(h.shares);
      if (price == null || !(Number(price) > 0)) return { costTotal, mktVal: null, pnl: null, pnlPct: null };
      const mktVal = Number(price) * Number(h.shares);
      const pnl = mktVal - costTotal;
      const pnlPct = costTotal > 0 ? (pnl / costTotal) * 100 : null;
      return { costTotal, mktVal, pnl, pnlPct };
    },
    getAll(){
      const v2 = _readJSON(PORTFOLIO_KEY);
      if (Array.isArray(v2)) return v2;
      const migrated = _migrateV1();
      if (!migrated) return [];
      try{ localStorage.setItem(PORTFOLIO_KEY, JSON.stringify(migrated)); }catch(e){}
      return migrated;
    },
    save(list){ try{ localStorage.setItem(PORTFOLIO_KEY, JSON.stringify(list)); }catch(e){} },
    // shares 單位為股
    add(sym, shares, cost, note){
      shares = Math.round(Number(shares)); cost = Number(cost);
      if(!sym || !(shares > 0) || !(cost > 0)) return;
      const list=Portfolio.getAll();
      const i=list.findIndex(h=>h.sym===sym);
      if(i>=0){
        // 同一檔股票：加權平均成本後合併
        const old=list[i];
        const totalShares=Number(old.shares)+shares;
        const totalCost=Number(old.shares)*Number(old.cost)+shares*cost;
        list[i]={ sym, shares:totalShares, cost:totalCost/totalShares, note:note||old.note||'' };
      } else {
        list.push({ sym, shares, cost, note:note||'' });
      }
      Portfolio.save(list);
    },
    remove(sym){ Portfolio.save(Portfolio.getAll().filter(h=>h.sym!==sym)); },
  };

  // 關鍵：在 Drawer/Shell/Watch 全部定義完成後，再統一掛載到 global.MKLAB
  // 避免暫時性死區 (TDZ) ReferenceError，導致導覽列/抽屜/頂部功能全部消失
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.COLUMNS = COLUMNS;
  global.MKLAB.DataTable = create;
  global.MKLAB.PERIOD_COLS = PERIOD_COLS;
  global.MKLAB.cellPct = cellPct;
  global.MKLAB.chgClass = chgClass;
  global.MKLAB.chgLine = chgLine;
  global.MKLAB.drawerHTML = drawerHTML;
  // 全站共用的 CSV 匯出（screener 篩選結果／DCF 分頁使用）：rows=資料陣列，colIds=欄位 id。
  // 2026-12-02 匯出標準化：移除前置 # 說明列（第一列直接是欄位標題），內部轉調共用
  // buildCSVSection/downloadText——與抽屜四組匯出同一套轉換邏輯，不得有第二套。
  function exportCSV(rows, colIds, opts){
    opts = opts || {};
    downloadText('\uFEFF' + buildCSVSection({ rows: rows, ids: colIds }),
      'text/csv;charset=utf-8;', (opts.filename || 'mklab-stock-export') + '.csv');
  }
  global.MKLAB.exportCSV = exportCSV;

  // ============ 匯出核心（2026-12-02 CSV/JSON 匯出標準化，Ivan 需求）============
  // 設計：CSV 與 JSON 共用同一份資料（同一 section：rows＋cols），不得有兩套資料轉換邏輯。
  // - CSV：標準格式——第一列直接是欄位標題，無任何說明行/區塊標題（原前置 # 說明列已移除，
  //   資料來源與更新時間改放 JSON meta 與抽屜「資料匯出」說明區）；UTF-8 with BOM（Excel 中文）。
  // - JSON：rows 鍵=欄位 id、值=原始值（數值保持 number、null 保留 null、代號保持字串），
  //   不經 fmt（fmt 是 CSV 顯示格式，如「待確認」/億單位——JSON 存原始資料），
  //   meta 帶 db_updated/exported_at/source 等 metadata；無 BOM（標準 JSON）。
  function exportCols(section){
    return section.cols ? section.cols : section.ids.map(id => Object.assign({id:id}, COLUMNS[id] || {label:id, fmt:r=>r[id]}));
  }
  const csvEscape = v => { v = (v==null) ? '' : String(v); return /[,"\n]/.test(v) ? '"' + v.replace(/"/g,'""') + '"' : v; };
  function buildCSVSection(section){
    const cols = exportCols(section);
    const lines = [cols.map(c => csvEscape(c.label)).join(',')];
    section.rows.forEach(r => lines.push(cols.map(c => csvEscape(c.fmt ? c.fmt(r) : r[c.id])).join(',')));
    return lines.join('\n') + '\n';
  }
  function buildJSONSection(section, meta){
    const cols = exportCols(section);
    const rows = section.rows.map(r => {
      const o = {};
      cols.forEach(c => {
        let v = r[c.id];
        if (v === undefined) v = null;                      // undefined → null（JSON 合法）
        else if (typeof v === 'number' && !isFinite(v)) v = null; // NaN/Infinity → null（禁非標準值）
        o[c.id] = v;
      });
      return o;
    });
    return JSON.stringify({
      meta: Object.assign({ row_count: section.rows.length, exported_at: new Date().toISOString(), disclaimer: '僅供研究與教育參考，不構成任何投資建議' }, meta),
      columns: cols.map(c => ({ id: c.id, label: c.label })),
      rows: rows,
    });
  }
  // 共用下載：MIME 正確、Blob URL 用畢即釋放、不保留資料副本
  function downloadText(text, mime, filename){
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }
  function exportOne(section, opts, kind){
    opts = opts || {};
    const base = opts.filename || 'mklab-stock';
    if (kind === 'json') {
      downloadText(buildJSONSection(section, opts.meta || {}),
        'application/json;charset=utf-8;', base + '.json');
    } else {
      downloadText('\uFEFF' + buildCSVSection(section), 'text/csv;charset=utf-8;', base + '.csv');
    }
  }
  // 舊 API 相容：多區塊依序輸出（現行四按鈕皆單區塊 → 輸出純表格，第一列=欄位標題）
  function exportSections(sections, opts){
    opts = opts || {};
    const base = opts.filename || 'mklab-stock';
    downloadText('\uFEFF' + sections.map(s => buildCSVSection(s)).join(''), 'text/csv;charset=utf-8;', base + '.csv');
  }
  global.MKLAB.exportSections = exportSections;
  global.MKLAB.exportOne = exportOne;
  global.MKLAB.buildCSVSection = buildCSVSection;
  global.MKLAB.buildJSONSection = buildJSONSection;


  // 頁面可以註冊「匯出動作」，會自動出現在設定抽屜的「資料匯出」區塊裡
  MKLAB._exportActions = [];
  MKLAB.registerExport = function(label, fn){
    MKLAB._exportActions.push({ label: label, fn: fn });
  };
  MKLAB._runExport = function(i){
    const a = MKLAB._exportActions[i];
    if (a && typeof a.fn === 'function') a.fn();
  };

  // 全站共用：資料匯出（四個獨立按鈕：台股個股／台股 ETF／美股個股／美股 ETF）
  // 2026-11-09：拆成四個按鈕；台股 ETF 檔內含「前10大成份股」欄位與完整成份股明細區塊
  const TW_IDS = ['sym','name','ind','price','chg','chg_1m','chg_1y','pos52w_level','pe','pb','roe','roa','div','market_cap','rsi14','ma5','ma20'];
  const TW_SRC = 'TWSE OpenAPI（上市個股與 ETF）+ TPEx OpenAPI（僅上櫃 ETF）；ROE/ROA/EPS 為 TWSE 官方財報累計年化（EPS 欄位為年化 EPS）；RSI/MA/月漲跌/年漲跌/52週位階由歷史收盤價計算';
  const TW_SRC_URL = 'https://openapi.twse.com.tw/ ， https://www.tpex.org.tw/openapi/';
  const TW_ETF_EXTRA = ['issuer','management_fee','custody_fee','total_fee','holdings10'];
  const US_STOCK_IDS = ['sym','name','price','chg','pe','pb','roe','div','market_cap','sector','industry','currency'];
  const US_ETF_IDS = ['sym','name','price','chg','expense_ratio','yield','net_assets','ytd_return','category','currency'];
  const TODAY = () => new Date().toISOString().slice(0,10);

  // 由 COLUMNS 取得欄位（有中文標籤與格式化函式者沿用）
  function colsFrom(ids){
    return ids.map(id => { const c = COLUMNS[id] || {}; return { id: id, label: c.label || id, fmt: c.fmt }; });
  }

  // 台股：ETF 判斷優先用 stocks.json 的 security_type（最可靠），沒有時才退回 etf-classified 名單
  async function twLoad(){
    const rows = await MKLAB.data.stocks();
    const cls = await MKLAB.data.json('etf-classified').catch(() => null);
    const etfSet = new Set(((cls && cls.etfs) || []).map(e => e.sym));
    const meta = await MKLAB.data.json('stocks').catch(() => null);
    const isEtf = r => r.security_type ? r.security_type === 'etf' : etfSet.has(String(r.sym));
    // ETF 費率由個別規則（etf-meta.json）或 stocks.json 第三方參考值提供；未知規則不套用通用級距。
    const em = await MKLAB.data.json('etf-meta').catch(() => null);
    const feeMap = {};
    ((em && em.etfs) || []).forEach(m => { feeMap[m.sym] = m; });
    // 2026-12-02：ETF 殖利率在 etf-yield.json（yfinance trailing 12m，與 mark/screener 表格同源）
    // ——stocks.json 的 div 欄對 ETF 一律 null（BWIBBU 不含 ETF），匯出與表格顯示保持一致。
    let yieldMap = {};
    try {
      const yd = await MKLAB.data.json('etf-yield');
      yieldMap = (yd && yd.yields) || {};
    } catch (e) { /* 殖利率檔不存在時保持 null，不誤補 */ }
    return {
      stock: rows.filter(r => !isEtf(r)),
      etf: rows.filter(isEtf).map(r => {
        const f = feeMap[r.sym] || {};
        const y = yieldMap[r.sym] || {};
        // 個別階梯規則優先於 MoneyDJ 值；其他 ETF 保留 MoneyDJ 值作交叉參考，並標示待核對。
        const useTieredRule = f.fee_type === 'tiered';
        return Object.assign({}, r, {
          div: y.dividend_yield_pct != null ? y.dividend_yield_pct : r.div,
          // 已登錄的個別階梯規則優先；其他 ETF 保留 MoneyDJ 原值供交叉參考，不再套用 0050 規則。
          management_fee: useTieredRule ? f.management_fee : (r.management_fee != null ? r.management_fee : (f.management_fee != null ? f.management_fee : null)),
          custody_fee: useTieredRule ? f.custody_fee : (r.custody_fee != null ? r.custody_fee : (f.custody_fee != null ? f.custody_fee : null)),
          total_fee: useTieredRule ? f.total_fee : (r.total_fee != null ? r.total_fee : (f.total_fee != null ? f.total_fee : null)),
          fee_type: f.fee_type || 'unknown',
          management_fee_method: f.management_fee_method || null,
          custody_fee_method: f.custody_fee_method || null,
          fee_tiers: f.fee_tiers || null,
          fee_calculation_basis_aum_100m: f.fee_calculation_basis_aum_100m != null ? f.fee_calculation_basis_aum_100m : null,
          fee_asof: f.fee_asof || null,
          fee_source: f.fee_source || r.management_fee_src || r.custody_fee_src || null,
          fee_source_url: f.fee_source_url || null,
          fee_verified: f.fee_verified || r.fee_verified || 'pending',
        });
      }),
      asof: (meta && meta.meta && meta.meta.as_of) || '未知',
      total: rows.length,
    };
  }
  // 匯出 meta（JSON 版 metadata；CSV 已無說明行——來源/更新時間改放 JSON meta 與抽屜說明區）
  function twOpts(kind, count, t, extra){
    return {
      filename: 'mklab-stock-TW-' + kind + '-' + TODAY(),
      meta: {
        market: '台股 ' + kind,
        db_updated: t.asof,
        db_total_count: t.total,
        db_stock_count: t.stock.length,
        db_etf_count: t.etf.length,
        source: TW_SRC,
        source_url: TW_SRC_URL,
        method: kind + ' ' + count + ' 檔；已排除 U 尾期貨型與認購權證' + (extra || ''),
      },
    };
  }
  function usOpts(kind, count, doc){
    return {
      filename: 'mklab-stock-US-' + kind + '-' + TODAY(),
      meta: {
        market: '美股 ' + kind,
        db_updated: (doc && doc.meta && doc.meta.as_of) || '未知',
        source: 'Yahoo Finance（yfinance）；非官方交易所資料；候選池取自 Wikipedia 四大指數成分股',
        source_url: 'https://finance.yahoo.com/',
        method: kind + ' ' + count + ' 檔（市值／規模排序取前 30）',
      },
    };
  }

  MKLAB.registerExport('下載台股 CSV（個股）', async function(){
    const t = await twLoad();
    exportOne({ title: '個股', rows: t.stock, ids: TW_IDS }, twOpts('個股', t.stock.length, t), 'csv');
  });

  // CSV 與 JSON 共用同一份 rows 建構（補充條件 1：不得各自 fetch 或建立第二套轉換邏輯）
  MKLAB.registerExport('下載台股 JSON（個股）', async function(){
    const t = await twLoad();
    exportOne({ title: '個股', rows: t.stock, ids: TW_IDS }, twOpts('個股', t.stock.length, t), 'json');
  });

  // 台股 ETF 匯出專屬欄集（Ivan 2026-11-28 需求 1/3：ETF 無 PB/ROE/ROA 數據、移除發行人欄）——
  // 從 TW_IDS 排除 pe/pb/roe/roa（ETF 列全為 '-'），不動個股匯出與表格欄位。
  // 2026-12-02（Ivan 指示）：ETF 匯出移除 ind（產業）——ETF 無產業分類
  const TW_ETF_IDS = TW_IDS.filter(id => !['pe', 'pb', 'roe', 'roa', 'ind'].includes(id));
  // 費率欄 CSV 專屬 fmt：有值填入（etf-meta 官方公告口徑），缺值顯示「待確認」（需求 2）
  const _feeFmt = key => r => {
    if (r.security_type === 'etf' || r.management_fee != null || r.custody_fee != null || r.total_fee != null)
      return r[key] != null ? Number(r[key]).toFixed(4).replace(/0+$/, '').replace(/\.$/, '') + '%' : '待確認';
    return '-';
  };
  const _feeMethodFmt = key => r => {
    const v = r[key];
    if (v === 'marginal_cumulative') return '依規模分段累進';
    if (v === 'fixed') return '固定費率';
    return v || '待確認';
  };
  const _feeTierFmt = (key, rawKey) => r => {
    const tiers = r.fee_tiers && r.fee_tiers[key];
    const raw = r[rawKey];
    return Array.isArray(tiers) && tiers.length ? JSON.stringify(tiers) :
      (raw ? JSON.stringify(raw) : '');
  };
  const TW_ETF_FEE_COLS = [
    { id: 'management_fee', label: '經理費%', fmt: _feeFmt('management_fee') },
    { id: 'custody_fee', label: '保管費%', fmt: _feeFmt('custody_fee') },
    { id: 'total_fee', label: '合計費率%', fmt: _feeFmt('total_fee') },
    { id: 'fee_type', label: '費率類型', fmt: r => r.fee_type === 'tiered' ? '階梯式' : r.fee_type === 'fixed' ? '固定式' : r.fee_type === 'range' ? '區間式' : r.fee_type === 'reported' ? '已取得費率(待核對)' : '待確認' },
    { id: 'management_fee_method', label: '經理費計算方式', fmt: _feeMethodFmt('management_fee_method') },
    { id: 'custody_fee_method', label: '保管費計算方式', fmt: _feeMethodFmt('custody_fee_method') },
    { id: 'management_fee_range', label: '經理費率範圍' },
    { id: 'management_fee_tiers', label: '經理費級距規則(JSON)', fmt: _feeTierFmt('management_fee', 'management_fee_tiers_raw') },
    { id: 'custody_fee_range', label: '保管費率範圍' },
    { id: 'custody_fee_tiers', label: '保管費級距規則(JSON)', fmt: _feeTierFmt('custody_fee', 'custody_fee_tiers_raw') },
    { id: 'fee_calculation_basis_aum_100m', label: '費率計算基準規模(億元)' },
    { id: 'fee_asof', label: '費率計算基準日' },
    { id: 'fee_source', label: '費率資料來源' },
    { id: 'fee_source_url', label: '費率來源網址' },
    { id: 'fee_verified', label: '費率驗證狀態', fmt: r => r.fee_verified === true ? '已驗證' : r.fee_verified === false ? '未通過' : '待確認' },
  ];

  // 台股 ETF 匯出——Ivan 2026-11-28 簡化版格式（以其手動簡化檔為原則）：
  // 1) 單一區塊寬表：每檔 ETF 一行，成份股 1~30 直列（排名/代號/名稱/權重），
  //    移除原本「ETF 成份股明細」第二區塊（長表）。
  // 2) B 尾債券型 ETF（代號以 B 結尾，數據使用不到）：保留基本資料與原始成份股總數，
  //    前 10 大摘要、成份股明細、資料來源與持股資料日一律留白。
  // 3) 其他 ETF 最多保留前 30 筆成份股；成份股總數保留 h.n 原值（null→空，不編「未提供」）。
  const TW_ETF_HOLD_N = 30;
  const isBondEtf = s => /B$/.test(String(s));
  const TW_ETF_HOLD_COLS = (() => {
    const c = [];
    for (let i = 1; i <= TW_ETF_HOLD_N; i++) c.push(
      { id: `h${i}_rank`, label: `成份股${i}_排名`, fmt: r => r[`h${i}_rank`] == null ? '' : r[`h${i}_rank`] },
      { id: `h${i}_code`, label: `成份股${i}_代號`, fmt: r => r[`h${i}_code`] || '' },
      { id: `h${i}_name`, label: `成份股${i}_名稱`, fmt: r => r[`h${i}_name`] || '' },
      { id: `h${i}_w`, label: `成份股${i}_權重(%)`, fmt: r => r[`h${i}_w`] == null ? '' : r[`h${i}_w`] },
    );
    return c;
  })();

  // 僅接受已保存官方來源網址的 metadata；第三方參考值不得混入「官方」CSV 欄位。
  const _isOfficialEtfSourceUrl = value => {
    const url = String(value || '').trim().toLowerCase();
    const host = (url.startsWith('https://') ? url.slice(8) :
      url.startsWith('http://') ? url.slice(7) : '').split('/')[0].split(':')[0];
    return [
      'twse.com.tw', 'tpex.org.tw', 'yuantafunds.com', 'yuantaetfs.com',
      'sinopac.com', 'jpmorgan.com', 'ctbcinvestments.com', 'cathaysite.com.tw',
      'capitalfund.com.tw', 'fsit.com.tw', 'tsit.com.tw', 'kgifund.com.tw',
      'fhtrust.com.tw', 'ezmoney.com.tw', 'uobam.com.tw', 'fsitc.com.tw',
      'ftft.com.tw', 'megafunds.com.tw', 'abfunds.com.tw', 'hnfunds.com.tw',
      'usitc.com.tw', 'blackrock.com', 'nomurafunds.com.tw', 'esunam.com', 'jkoam.com'
    ].some(domain => host === domain || host.endsWith('.' + domain));
  };

  // 台股 ETF 匯出列建構（CSV/JSON 按鈕共用同一份 rows——補充條件 1）
  async function twEtfSection(){
    const t = await twLoad();
    const hold = await MKLAB.data.json('etf-holdings').catch(() => null);
    const H = (hold && hold.holdings) || {};
    const etfRows = t.etf.map(e => {
      const h = H[e.sym];
      const items = (h && h.items) || [];
      const bond = isBondEtf(e.sym);
      const rawFeeMeta = (h && h.fees_official) || {};
      const feeMetaUrl = rawFeeMeta.source_url || rawFeeMeta.official_url || '';
      const feeMeta = _isOfficialEtfSourceUrl(feeMetaUrl) ? rawFeeMeta : {};
      const officialUrlCandidate = (h && h.official_url) || feeMeta.official_url || e.official_url || '';
      const officialUrl = _isOfficialEtfSourceUrl(officialUrlCandidate) ? officialUrlCandidate : '';
      const row = Object.assign({}, e, {
        holdings_src: bond ? '' : (h ? (h.src || '') : ''),
        hold_asof: bond ? '' : (h ? (h.asof || '') : ''),
        hold_total: (h && h.n != null) ? h.n : '',
        official_url: officialUrl,
        distribution_frequency: feeMeta.distribution_frequency || feeMeta.distribution || e.distribution_frequency || '',
        distribution_months: feeMeta.distribution_months || feeMeta.pay_months || e.distribution_months || '',
        custodian_bank: feeMeta.custodian || e.custodian_bank || '',
        fee_source: e.fee_source || feeMeta.fee_source || feeMeta.source || '',
        fee_source_url: e.fee_source_url || feeMeta.source_url || feeMeta.official_url || '',
        fee_type: e.fee_type && e.fee_type !== 'unknown' ? e.fee_type :
          (feeMeta.mgmt_fee_schedule || feeMeta.management_fee === 'TIERED' ? 'tiered' :
            (feeMeta.mgmt_range || feeMeta.cust_range ? 'range' :
              (typeof feeMeta.management_fee === 'number' || typeof feeMeta.custody_fee === 'number' ? 'reported' : 'unknown'))),
        fee_verified: e.fee_verified || feeMeta.fee_verified || 'pending',
        management_fee: typeof feeMeta.management_fee === 'number' ? feeMeta.management_fee :
          (feeMeta.mgmt_fee_schedule || feeMeta.management_fee === 'TIERED' || feeMeta.mgmt_range ? null : e.management_fee),
        custody_fee: typeof feeMeta.custody_fee === 'number' ? feeMeta.custody_fee :
          (feeMeta.cust_fee_schedule || feeMeta.cust_range ? null : e.custody_fee),
        total_fee: typeof feeMeta.management_fee === 'number' && typeof feeMeta.custody_fee === 'number' ?
          Number((feeMeta.management_fee + feeMeta.custody_fee).toFixed(6)) :
          (feeMeta.mgmt_fee_schedule || feeMeta.cust_fee_schedule || feeMeta.management_fee === 'TIERED' || feeMeta.mgmt_range || feeMeta.cust_range ? null : e.total_fee),
        fee_tiers: e.fee_tiers || null,
        management_fee_range: feeMeta.mgmt_range || '',
        custody_fee_range: feeMeta.cust_range || '',
        management_fee_tiers_raw: feeMeta.mgmt_fee_schedule || null,
        custody_fee_tiers_raw: feeMeta.cust_fee_schedule || null,
      });
      for (let i = 0; i < TW_ETF_HOLD_N; i++) {
        const it = (!bond && items[i]) || null;
        row[`h${i + 1}_rank`] = it ? (i + 1) : null;
        row[`h${i + 1}_code`] = it ? it[0] : null;
        row[`h${i + 1}_name`] = it ? it[1] : null;
        row[`h${i + 1}_w`] = it ? (it[2] == null ? null : it[2]) : null;
      }
      return row;
    });
    // 2026-12-02（Ivan 指示）：移除 holdings10（前10大成份股彙總欄）——已有 h1~h30 個別欄位
    const baseEtfCols = colsFrom(TW_ETF_IDS).map(col =>
      col.id === 'sym' ? Object.assign({}, col, { fmt: r => '="' + String(r.sym || '') + '"' }) : col
    );
    const cols = baseEtfCols.concat(TW_ETF_FEE_COLS)
      .concat([
        { id: 'official_url', label: '官方網頁網址' },
        { id: 'official_url_type', label: '官方網址類型', fmt: r => r.official_url_type === 'exchange_product' ? '證交所商品頁' : r.official_url_type === 'issuer_product' ? '投信個別商品頁' : r.official_url_type === 'issuer_site' ? '投信官網入口' : '' },
        { id: 'distribution_frequency', label: '配息頻率' },
        { id: 'distribution_months', label: '配息月份' },
        { id: 'distribution_policy_raw', label: '官方配息政策原文' },
        { id: 'distribution_frequency_source_url', label: '配息頻率來源網址' },
        { id: 'distribution_frequency_asof', label: '配息頻率資料基準日' },
        { id: 'custodian_bank', label: '保管銀行' },
        { id: 'hold_total', label: '成份股總數' },
      ])
      .concat(TW_ETF_HOLD_COLS)
      .concat([{ id: 'holdings_src', label: '成份股資料來源' }, { id: 'hold_asof', label: '持股資料日' }]);
    return {
      t: t,
      section: { title: `ETF（${etfRows.length} 檔）`, rows: etfRows, cols: cols },
      opts: twOpts('ETF', etfRows.length, t,
        `；B 尾債券 ETF 保留基本資料及原始成份股總數，成份股明細留白；其他 ETF 最多保留前${TW_ETF_HOLD_N}筆成份股`),
    };
  }

  MKLAB.registerExport('下載台股 CSV（ETF）', async function(){
    const s = await twEtfSection();
    exportOne(s.section, s.opts, 'csv');
  });
  MKLAB.registerExport('下載台股 JSON（ETF）', async function(){
    const s = await twEtfSection();
    exportOne(s.section, s.opts, 'json');
  });

  // 美股：個股與 ETF 各自獨立匯出（CSV/JSON 共用同一 rows 與欄集）
  MKLAB.registerExport('下載美股 CSV（個股）', async function(){
    const us = await MKLAB.data.json('us/us-stocks').catch(() => null);
    const rows = (us && us.stocks) || [];
    exportOne({ title: '個股（市值前30大）', rows: rows, ids: US_STOCK_IDS }, usOpts('個股', rows.length, us), 'csv');
  });
  MKLAB.registerExport('下載美股 JSON（個股）', async function(){
    const us = await MKLAB.data.json('us/us-stocks').catch(() => null);
    const rows = (us && us.stocks) || [];
    exportOne({ title: '個股（市值前30大）', rows: rows, ids: US_STOCK_IDS }, usOpts('個股', rows.length, us), 'json');
  });

  MKLAB.registerExport('下載美股 CSV（ETF）', async function(){
    const ue = await MKLAB.data.usEtfs().catch(() => null);
    const rows = (ue && ue.etfs) || [];
    exportOne({ title: 'ETF（規模前30大）', rows: rows, ids: US_ETF_IDS }, usOpts('ETF', rows.length, ue), 'csv');
  });
  MKLAB.registerExport('下載美股 JSON（ETF）', async function(){
    const ue = await MKLAB.data.usEtfs().catch(() => null);
    const rows = (ue && ue.etfs) || [];
    exportOne({ title: 'ETF（規模前30大）', rows: rows, ids: US_ETF_IDS }, usOpts('ETF', rows.length, ue), 'json');
  });

  global.MKLAB.Drawer = Drawer;
  global.MKLAB.Watch = Watch;
  global.MKLAB.Shell = Shell;
  global.MKLAB.DRAWER_CFG = DRAWER_CFG;
  global.MKLAB.initDrawer = function(){ Drawer.init(); };
  global.MKLAB.setLang = function(l){ Drawer.setLang(l); };
  global.MKLAB.formatAsOf = formatAsOf;
  global.MKLAB.setFreshness = setFreshness;
  global.MKLAB.loadFreshness = loadFreshness;
  global.MKLAB.applyFreshness = applyFreshness;
  global.MKLAB.BreadthPanel = BreadthPanel;
  global.MKLAB.Notes = Notes;
  global.MKLAB.Portfolio = Portfolio;

  // 測試用匯出（PR-14）：瀏覽器沒有 module 時完全不執行，不影響頁面。
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { COLUMNS, PERIOD_COLS, chgClass, chgLine, BreadthPanel, Notes, Portfolio, PORTFOLIO_KEY, _migrateV1 };
  }

})(window);
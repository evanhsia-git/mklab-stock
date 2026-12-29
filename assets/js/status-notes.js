/* 管理中心「ETF 與資料覆蓋率」「個股欄位完整率」各卡片的備註鍵。
 * 特殊原因、無法收錄的情況只寫在這個檔案；檔數與代號名單由資料即時算出，不寫死。
 */
window.MKLAB_STATUS_NOTES = (() => {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const p = s => '<p>' + s + '</p>';
  const list = (title, items) => '<p><b>' + esc(title) + '（' + items.length + ' 檔）</b></p>' +
    (items.length ? '<p class="card-note-list">' + items.map(esc).join('、') + '</p>' : p('目前沒有。'));
  const entry = (s, id) => (s.coverageDoc?.coverage || []).find(e => e.dataset === id) || {};
  const stocks = s => s.twStocksRawDoc?.stocks || [];
  const named = r => r.sym + ' ' + (r.name || '');
  const ordinary = s => stocks(s).filter(r => r.security_type === 'stock');
  const empty = v => v === null || v === undefined || v === '';
  const foreignEtf = r => r.security_type === 'etf' && /[KMSC]$/.test(r.sym);
  const holdings = s => Object.entries(s.etfHoldingsDoc?.holdings || {});
  const feeNames = (s, test) => Object.entries(s.etfFeesDoc?.funds || {}).filter(([, f]) => test(f)).map(([k, f]) => k + ' ' + (f.name || ''));

  const feeNote = (s, key, label) => p('只採證交所、櫃買中心商品頁與公開說明書；第三方網站的費率只當參考，不算核實。每週更新，每檔 30 天重新核對。') +
    p('費率分級距的基金，「整體適用」與「超過部分分段計算」要看公開說明書原文；查不到算法的只顯示範圍（2026-12 查核時：00710B、00711B、00712、00760B、00768B、00789B、00791B、00924、00929、00981B）。') +
    p('00733、00926、00408A 的官方商品頁有誤，以公開說明書為準。已下櫃的 00986B 查不到官方費率。') +
    list(label + '尚未核實', feeNames(s, f => f[key]?.verification_status !== 'verified'));

  const NOTES = {
    etfHistory: s => p('從 2025-08-01 起，逐日用「當天已上市的 ETF」當分母，再取平均。上市日以 etf-meta 官方清單為準。') +
      p('官方日行情證實當天停牌或沒有成交，不算缺漏。更早的歷史不在統計範圍。') +
      p('尾碼 U 的期貨 ETF 不在證交所投資篩選器清單，只收已用官方資料核實的少數幾檔。'),
    etfHoldings: s => {
      const e = entry(s, 'tw-etf-holdings');
      return p('更新順序：投信官網 → MoneyDJ 全部持股 → nStock；都失敗就保留舊資料。每半個月更新一次。') +
        p('國泰、兆豐官網拒絕 GitHub 自動讀取（403），改用 MoneyDJ。無法證實成分股總數的，前端顯示「—」（目前 ' + holdings(s).filter(([, h]) => h.n == null).length + ' 檔）。') +
        p('12-21～12-22 國泰部分 ETF 的歷史持股少列，無法回補。已下櫃的 00986B 沒有基準日。') +
        list('缺持股', e.missing_codes || []) + list('新掛牌、尚未到揭露時間', e.deferred_codes || []) + list('有資料但不在目前母體', e.extra_codes || []);
    },
    etfManagement: s => feeNote(s, 'management_fee', '經理費'),
    etfCustody: s => feeNote(s, 'custody_fee', '保管費'),
    etfFeeBoth: s => p('經理費與保管費都有官方核實才算。算法與例外見前兩張卡片的備註。') +
      list('任一項尚未核實', feeNames(s, f => f.management_fee?.verification_status !== 'verified' || f.custody_fee?.verification_status !== 'verified')),
    etfNav: s => {
      const e = entry(s, 'tw-etf-nav'), m = s.etfNavDoc?.meta || {};
      return p('主要來源是證交所基本市況網站（上市、上櫃都有）；多為投信預估淨值，不是結算淨值。') +
        p('官方來源缺漏時，只對兆豐 ETF 用 MoneyDJ 近 30 天資料備援，並保留原始公告日。') +
        list('目前用 MoneyDJ 備援', m.fallback_symbols || []) + list('缺淨值', e.missing_codes || []) + list('有資料但不在目前母體', e.extra_codes || []);
    },
    pe: s => p('官方累計每股盈餘 ≤ 0（虧損）時本益比沒有意義，列為不適用。') +
      p('本益比＝收盤價 ÷ 本站顯示的每股盈餘；沒有每股盈餘時才用交易所公告值。') +
      list('目前沒有本益比', ordinary(s).filter(r => empty(r.pe)).map(named)),
    pb: s => p('來源是證交所、櫃買中心的股價淨值比。ETF 與尚未分類的新掛牌代號不列入分母。') +
      list('目前沒有股價淨值比', ordinary(s).filter(r => empty(r.pb)).map(named)),
    roe: s => p('用官方財報累計數年化。金融保險等產業的報表欄名不同；沒有子公司的公司只有合計欄。') +
      list('目前沒有 ROE', ordinary(s).filter(r => empty(r.roe)).map(named)),
    div: s => p('證交所 OpenAPI 對未配息公司給空白，官方網頁報表明載 0.00，因此記為 0。停牌股不在當天報表內，取最後交易日。') +
      list('目前沒有殖利率', ordinary(s).filter(r => empty(r.div)).map(named)),
    price: s => p('停牌，或當天官方日行情沒有收盤價（例如整天沒有整股成交）時留空，不沿用舊價格冒充當天價格。') +
      list('目前停牌', stocks(s).filter(r => empty(r.price) && r.trading_status === 'suspended').map(named)) +
      list('當天沒有收盤價', stocks(s).filter(r => empty(r.price) && r.trading_status !== 'suspended').map(named)),
    market_cap: s => p('市值＝收盤價 × 發行股數（ETF 為發行單位數），沒有收盤價就沒有市值。') +
      p('外幣計價 ETF（代號尾碼 K、M、S、C）沒有台幣市值。') +
      list('外幣計價 ETF', stocks(s).filter(r => empty(r.market_cap) && foreignEtf(r)).map(named)) +
      list('沒有收盤價而無市值', stocks(s).filter(r => empty(r.market_cap) && !foreignEtf(r) && empty(r.price)).map(named)) +
      list('其他缺市值', stocks(s).filter(r => empty(r.market_cap) && !foreignEtf(r) && !empty(r.price)).map(named)),
  };

  const button = key => '<button type="button" class="card-note-btn" data-note="' + key + '" title="備註" aria-label="備註" aria-expanded="false"><span class="info-ico"></span></button>';

  /** 點擊備註鍵：在該卡片下方展開或收合；內容在展開當下依最新資料產生。 */
  function bind(getState) {
    document.addEventListener('click', async ev => {
      const btn = ev.target.closest('.card-note-btn');
      if (!btn) return;
      const card = btn.closest('.card');
      let box = card.querySelector('.card-note');
      if (box) { box.remove(); btn.setAttribute('aria-expanded', 'false'); return; }
      btn.setAttribute('aria-expanded', 'true');
      box = document.createElement('div');
      box.className = 'card-note';
      card.append(box);
      const state = getState();
      if (btn.dataset.note === 'etfNav' && !state.etfNavDoc) {
        try { state.etfNavDoc = await (await fetch('data/etf-nav.json', { cache: 'no-cache' })).json(); } catch { /* 名單留空 */ }
      }
      box.innerHTML = NOTES[btn.dataset.note](state);
    });
  }
  return { button, bind };
})();

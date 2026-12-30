/*
 * data-client.js — 統一資料層（零依賴、plain script IIFE）
 * 2026-07-18 重構：整合到新架構 assets/js/，支援 <base href="/mklab-stock/">
 * 2026-11-10 效率修正：① 進行中的請求共用 Promise（原本會被同一頁重複抓 3 次）
 *                     ② fetch 由 cache:'no-store' 改為 'no-cache'（改用 ETag 304 驗證）
 * 設計：集中讀取 data/*.json + 快取 + 新鮮度計算 + 錯誤處理
 * 用法：
 *   MKLAB.data.stocks().then(d => ...)
 *   MKLAB.data.indices().then(d => ...)
 *   MKLAB.data.twiiKline().then(d => ...)
 *   MKLAB.data.freshness('stocks.json')  // 回傳 {age, level, text}
 */
(function (global) {
  'use strict';

  // BASE 用相對路徑（配合 <base href="/mklab-stock/">），避免 GitHub Pages 子路徑下絕對路徑 /data/ 解析到根域而 404
  const BASE = 'data/';

  // 快取
  const _cache = {};     // name → 已解析完成的資料（避免重複 fetch）
  const _inflight = {};  // name → 進行中的 Promise（同一個檔被同時要多次時共用，不各抓一次）

  function _fetchOnce(name) {
    // cache: 'no-cache' 的語意是「每次都要跟伺服器確認，但內容沒變就不用重傳」。
    //
    // ⚠️ 不可改回 'no-store'：那等於完全關掉瀏覽器快取，每個頁面、每次換頁都把整個檔重下一次。
    //    實測 GitHub Pages 對 data/*.json 有給 ETag 與 Cache-Control: max-age=600，
    //    帶 If-None-Match 再抓會回 304（0 byte）；stocks.json 未壓縮 1.4 MB（傳輸約 248 KB），
    //    關掉快取等於每次換頁都白付這筆。
    // ⚠️ 也不可用預設的 'default'：max-age=600 會讓使用者在 10 分鐘內讀到舊檔，
    //    而本站很在意「資料以 X 收盤為準」的正確性 → 寧可多一次便宜的 304 驗證。
    return fetch(BASE + name, { cache: 'no-cache' })
      .then(r => {
        if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + name);
        return r.text().then(text => {
          // 判斷 JSON vs JS（TWII_KDATA 是 JS 變數），JS 檔直接回傳原始文字
          if (name.endsWith('.js')) return text;
          try {
            return JSON.parse(text);
          } catch (e) {
            // 常見成因：大檔案（如 stocks.json ~500KB+）在行動網路上傳輸到一半被截斷，
            // 收到的內容前段看起來完全正常、只是後面被切斷，所以只印前 120 字看不出問題；
            // 這裡改成把「收到的總長度」+「JSON.parse 實際錯誤訊息（含出錯位置）」都印出來，
            // 且在 Safari 上直接呼叫 r.json() 只會看到很難懂的
            // 「The string did not match the expected pattern」，看不出實際原因
            const err = new Error(
              name + ' 不是有效的 JSON（收到 ' + (text ? text.length : 0) + ' 字元）：' +
              (e && e.message ? e.message : e)
            );
            err.rawText = text;
            throw err;
          }
        });
      });
  }

  /** 單次載入 + 自動重試（重試不走 _inflight，避免自己等自己） */
  function _load(name, retries) {
    return _fetchOnce(name).catch(e => {
      // 自動重試：大檔案在行動網路上偶發性被截斷是常見狀況，通常重試就會自己好，
      // 不需要每次都要使用者手動重新整理頁面
      if (retries > 0) {
        console.warn('[data-client] ' + name + ' 讀取失敗，重試中…（剩餘 ' + retries + ' 次）', e && e.message);
        return new Promise(resolve => setTimeout(resolve, 400)).then(() => _load(name, retries - 1));
      }
      throw e;
    });
  }

  function _fetch(name) {
    if (_cache[name]) return Promise.resolve(_cache[name]);
    // 進行中的請求直接共用同一個 Promise。
    // 舊版只把「結果」放進快取（_cache[name] = d 寫在 .then 內），所以在檔案還沒下載完之前
    // 發出的第二、第三次呼叫，快取仍是空的 → 同一個檔被抓好幾次
    // （實測 screener.html 對 stocks.json 發了 3 次請求，每次 248 KB）。
    if (_inflight[name]) return _inflight[name];

    const load = name === 'stocks.json'
      ? _stocksFromSummaries().catch(() => _load(name, 2))
      : _load(name, 2);
    const p = load.then(d => {
      // stocks.json 原始結構含 {meta, stocks}，回傳原始物件供 caller 自行取用。
      // ⚠️ 不可在此拆解或改寫 stocks 陣列：meta 會遺失，而且會與後端不一致。
      //
      // roe / roa / eps 的「官方值優先」規則**由資料管線擁有**
      // （skills/data/import_official_fundamentals.py 第 327-333 行；只處理
      //  security_type==='stock'，並刻意保留 weekly-roe job 以 yfinance 補的值）。
      // 前端只負責原樣呈現。build_digest.py 的 effective_fundamentals() 亦是同一口徑。
      //
      // 歷史陷阱（2026-11-10 查證後移除）：此處原有 `if (name === 'stocks')` 的覆寫，
      // 但 json() 會先把 name 補成 'stocks.json'，所以那個條件**永遠不成立**（死碼、從未生效）。
      // 經實測**不可**直接改成 'stocks.json' 啟用它：roa 有 66 列與 roa_off 不同
      // （weekly-roe job 以 yfinance 覆寫部分列的 roe/roa），接上會改變那 66 檔的顯示值——
      // 那是行為變更，不是修 bug。要做的話必須先與管線端對齊口徑。
      // 回歸測試：tests/test_data_client_cache.js（鎖住「原樣通過、不改寫財報欄位」）。
      _cache[name] = d;
      return d;
    });

    // 成功或失敗都要清掉 _inflight：否則一次失敗會讓這個檔永久卡在「已拒絕的 Promise」上，
    // 之後再呼叫也不會重試。
    _inflight[name] = p;
    p.then(() => { delete _inflight[name]; }, () => { delete _inflight[name]; });
    return p;
  }

  /** 台股總表：由各類別 summary/（建置網站時產生）合併成原本的 {meta, stocks}；缺任一份就改讀舊 stocks.json */
  function _stocksFromSummaries() {
    return Promise.all(['tw-stock-twse', 'tw-etf'].map(d => _load(d + '/summary/' + d + '-summary.json', 0)))
      .then(docs => {
        if (!docs.every(d => d && d.meta && Array.isArray(d.items) && d.items.length) ||
            docs[0].meta.as_of !== docs[1].meta.as_of) throw new Error('summary 不完整');
        const stocks = docs[0].items.concat(docs[1].items)
          .sort((a, b) => (b.market_cap || 0) - (a.market_cap || 0));   // 與舊總表同為市值大到小
        return { meta: { ...docs[0].meta, count: stocks.length }, stocks };
      });
  }

  /** 讀 JSON 檔 */
  function json(name) {
    return _fetch(name.endsWith('.json') ? name : name + '.json');
  }

  /** 讀 JS 資料檔（如 twii_kdata.js → 解析出 TWII_KDATA 全域） */
  function jsData(name, globalKey) {
    return _fetch(name).then(text => {
      if (globalKey && !global[globalKey]) {
        try {
          // 執行 JS：twii_kdata.js 末尾有 window.TWII_KDATA=TWII_KDATA，故執行後 global 可取到
          new Function(text)();
        } catch (e) {
          console.warn('[data-client] jsData eval failed:', e);
        }
      }
      return global[globalKey] || null;
    });
  }

  /** 個股總表 stocks.json → 陣列（d.stocks） */
  function stocks() {
    return json('stocks').then(d => (d && Array.isArray(d.stocks)) ? d.stocks : []);
  }

  /** 目前月份（YYYY-MM，Asia/Taipei，供月份檔名稱解析；不可硬編碼單一固定月份） */
  function _currentMonth() {
    const now = new Date();
    // 以 UTC+8 計算，避免跨時區導致本月／上月錯誤
    const local = new Date(now.getTime() + 8 * 60 * 60 * 1000);
    return local.toISOString().slice(0, 7);
  }

  // 首頁總覽（indices()）只呈現這 7 檔美股 ETF；完整清單由 usEtfs() 提供
  const US_ETF_OVERVIEW = new Set(['SPY', 'IVV', 'VOO', 'QQQ', 'TLT', 'GLD', 'EEM']);
  // 台股 ETF 只呈現這 3 檔（都在證交所上市，與 market_months.py 一致）
  const TW_ETF_OVERVIEW = { '0050': '元大台灣50', '006208': '富邦台50', '0056': '元大高股息' };

  /**
   * 精簡格式（columns 寫一次、每列只放數值）→ 逐列物件；舊格式原樣回傳，格式損壞回傳 null。
   * 規則與 skills/data/market_months.py 的 expand_rows() 相同。
   */
  function _expandRows(doc) {
    if (!doc || typeof doc !== 'object' || !('columns' in doc)) return doc;
    const { columns, ...rest } = doc;
    const rows = _namedRows(columns, doc.market_data);
    if (!rows) return null;
    const market = doc.meta && doc.meta.market;
    return {
      ...rest,
      market_data: rows.map(row => ({ ...(row.symbol ? { yf: row.symbol } : {}), ...(market ? { market } : {}), ...row })),
    };
  }

  /** 每一列配上欄名；columns 或列寬不符時回傳 null */
  function _namedRows(columns, rows) {
    if (!Array.isArray(columns) || !columns.length || new Set(columns).size !== columns.length || !Array.isArray(rows)) return null;
    if (!rows.every(r => Array.isArray(r) && r.length === columns.length)) return null;
    return rows.map(values => Object.fromEntries(columns.map((c, i) => [c, values[i]])));
  }

  /** 美股個股 SEC 財報月檔（最多近 24 個月，最早 2025-07）→ Map<代號, 申報列[]> */
  async function usStockFilings() {
    const months = [];
    for (let m = _currentMonth(); m >= '2025-07' && months.length < 24; m = _previousMonth(m)) months.push(m);
    const docs = await Promise.all(months.map(m => json(`us-stock/financial/us-stock-financial-${m}`).catch(() => null)));
    const bySym = new Map();
    docs.forEach(d => {
      const rows = d && d.columns && _namedRows(d.columns, d.financials);
      (rows || []).forEach(r => {
        if (!bySym.has(r.symbol)) bySym.set(r.symbol, []);
        bySym.get(r.symbol).push(r);
      });
    });
    return bySym;
  }

  /**
   * P1／P2 月檔的精簡格式 → 逐列物件（指數、ETF）或指標物件（macro、alternatives，取最新一天）。
   * 名稱、市場等固定資料在頂層 symbols。舊格式原樣回傳，格式損壞回傳 null。
   * 規則與 skills/data/market_months.py 的 expand_month() 相同。
   */
  function _expandMonth(doc) {
    if (!doc || typeof doc !== 'object' || !('columns' in doc)) return doc;
    const { columns, symbols, ...rest } = doc;
    const category = doc.meta && doc.meta.data_category;
    const rows = _namedRows(columns, doc[category]);
    if (!rows || !symbols || typeof symbols !== 'object' || !rows.every(r => symbols[r.symbol])) return null;
    if (category !== 'macro' && category !== 'alternatives') {
      const id = doc.meta.data_domain === 'global-market' ? 'yf' : 'code';
      return { ...rest, [category]: rows.map(({ symbol, date, ...row }) => ({ [id]: symbol, ...symbols[symbol], as_of: date, ...row })) };
    }
    const round2 = v => (v == null ? null : Math.round(v * 100) / 100);
    const latest = new Map();
    rows.forEach(r => { if (!latest.has(r.symbol) || r.date > latest.get(r.symbol).date) latest.set(r.symbol, r); });
    return {
      ...rest,
      [category]: Object.fromEntries([...latest].map(([id, r]) => [id, {
        ...symbols[id], value: round2(r.close), prev_value: round2(r.prev_close),
        chg_pct: r.chg_pct, chg_20d: r.chg_20d, as_of: r.date,
      }])),
    };
  }

  /** 檢查台股 ETF、美股 ETF 與美股個股的行情月份檔：領域、類別、月份、筆數、重複識別碼、市場歸屬 */
  function _validEtfMonthFile(data, expectedDomain, expectedMonth) {
    if (!data || typeof data !== 'object' || Array.isArray(data)) return false;
    const meta = data.meta;
    if (!meta || typeof meta !== 'object') return false;
    if (meta.data_domain !== expectedDomain || meta.data_category !== 'market' || meta.month !== expectedMonth) return false;
    const md = data.market_data;
    if (!Array.isArray(md) || md.length < 1 || meta.record_count !== md.length) return false;
    const isUs = expectedDomain !== 'tw-etf';
    // 月檔按交易日累積，識別碼為代號＋日期
    const codes = md.filter(e => e.code || e.yf).map(e => (e.code || e.yf) + '|' + e.date);
    if (new Set(codes).size !== codes.length) return false;
    return md.every(e => {
      const yf = e.yf || '';
      return isUs ? (yf !== '' && !yf.includes('.')) : /^00\d{2,4}[A-Z]?$/.test(e.symbol || '');
    });
  }

  /** 月份檔內每檔取最新交易日一列 */
  function _latestBySymbol(rows) {
    const latest = new Map();
    rows.forEach(r => {
      const key = r.code || r.yf;
      const prev = latest.get(key);
      if (!prev || String(r.date || '') > String(prev.date || '')) latest.set(key, r);
    });
    return latest;
  }

  function _previousMonth(month) {
    const [y, m] = month.split('-').map(Number);
    return m === 1 ? (y - 1) + '-12' : y + '-' + String(m - 1).padStart(2, '0');
  }

  /**
   * 美股 ETF 清單：基本資料（us-etf-info）＋最新行情（us-etf-market 月檔）。
   * 回傳與舊 us/us-etfs.json 相同的 {meta, etfs}；新檔缺失或無效時才讀舊檔。
   * 月初第一個美股交易日收盤前，當月檔尚未產生，改讀上個月。
   */
  async function usEtfs() {
    const quiet = name => json(name).catch(() => null);
    const month = _currentMonth();
    const [info, current] = await Promise.all([
      quiet('us-etf/us-etf-info'), quiet(`us-etf/market/us-etf-market-${month}`).then(_expandRows),
    ]);
    let market = _validEtfMonthFile(current, 'us-etf', month) ? current : null;
    if (!market) {
      const prev = _previousMonth(month);
      const data = _expandRows(await quiet(`us-etf/market/us-etf-market-${prev}`));
      if (_validEtfMonthFile(data, 'us-etf', prev)) market = data;
    }
    const infoOk = info && info.meta && info.meta.data_domain === 'us-etf' && Array.isArray(info.items) && info.items.length > 0;
    if (!infoOk || !market) {
      const old = await json('us/us-etfs');
      return { ...old, _source: 'fallback' };
    }
    const latest = _latestBySymbol(market.market_data);
    return {
      meta: { ...market.meta, count: info.items.length },
      etfs: info.items.map(item => {
        const q = latest.get(item.sym);
        return { ...item, price: q ? q.close : null, chg: q ? q.chg_pct : null, trade_date: q ? q.date : null };
      }),
      _source: 'new-monthly',
    };
  }

  /**
   * 美股個股清單：基本資料（us-stock-info）＋各檔最新行情（us-stock-market 月檔）。
   * 回傳與舊 us/us-stocks.json 相同的 {meta, stocks}；新檔缺失或無效時才讀舊檔。
   * 規則與 skills/data/market_months.py 的 read_us_stocks() 相同。
   */
  async function usStocks() {
    const [info, docs] = await Promise.all([
      json('us-stock/us-stock-info').catch(() => null),
      _monthDocs('us-stock/market/us-stock-market', (d, m) => _validEtfMonthFile(d, 'us-stock', m), _expandRows),
    ]);
    const meta = info && info.meta;
    if (!docs.length || !meta || meta.data_domain !== 'us-stock' || !meta.fetched_at || !Array.isArray(info.items) || !info.items.length) {
      return { ...await json('us/us-stocks'), _source: 'fallback' };
    }
    const latest = _latestBySymbol(docs.flatMap(d => d.market_data));
    const day = [...latest.values()].reduce((max, r) => (r.date > max ? r.date : max), '');
    return {
      meta: { as_of: meta.fetched_at, trade_date: day, count: info.items.length, returns_as_of: meta.returns_as_of, source: meta.source },
      stocks: info.items.map(item => {
        const q = latest.get(item.sym) || {};
        return { ...item, price: q.close ?? null, chg: q.chg_pct ?? null, prev_close: q.prev_close ?? null, trade_date: q.date ?? null, chg_20d: q.chg_20d ?? null };
      }),
      _source: 'new-monthly',
    };
  }

  /**
   * P1／P2 月檔（一個月一檔、逐日累積）：回傳可用的 [本月, 上月] 文件，新的在前。
   * 每月 1～10 日各市場陸續開市，本月檔可能缺某些標的，因此一併讀上個月。
   * 規則與 skills/data/market_months.py 相同。
   */
  async function _monthDocs(stem, isValid, expand = _expandMonth) {
    const month = _currentMonth();
    const day = new Date(Date.now() + 8 * 3600e3).getUTCDate();
    const months = day <= 10 ? [month, _previousMonth(month)] : [month];
    const docs = await Promise.all(months.map(m => json(`${stem}-${m}`).then(expand).catch(() => null)));
    return docs.filter((d, i) => d && isValid(d, months[i]));
  }

  /** 每檔取最新一天；同一天時有收盤價的優先。補上 yf，首頁以 yf 對應卡片 */
  function _latestRows(docs, key) {
    const latest = new Map();
    docs.flatMap(d => d[key]).forEach(r => {
      const id = r.code || r.yf;
      const prev = latest.get(id);
      const day = String(r.as_of || ''), prevDay = prev ? String(prev.as_of || '') : '';
      if (!prev || day > prevDay || (day === prevDay && prev.close == null && r.close != null)) latest.set(id, { ...r, yf: r.yf || id });
    });
    return [...latest.values()];
  }

  /** 讀取 indices.json（大盤、ETF、巨集指標） */
  function indices() {
    const month = _currentMonth();
    const twEtfFile = `tw-etf/market/tw-etf-market-${month}.json`;
    const usEtfFile = `us-etf/market/us-etf-market-${month}.json`;

    // 從舊 indices.json 中提取特定市場的 ETF
    function extractMarketEtfs(oldEtfs, domain) {
      if (!Array.isArray(oldEtfs)) return [];
      if (domain === 'tw-etf') {
        return oldEtfs.filter(e => {
          const yf = e.yf || '';
          return yf.endsWith('.TW') || yf.endsWith('.TWO');
        });
      }
      if (domain === 'us-etf') {
        return oldEtfs.filter(e => US_ETF_OVERVIEW.has(e.yf || ''));
      }
      return [];
    }

    // 3 個核心新月份檔：任一失敗即全部 fallback 到舊 indices.json
    return Promise.all([
      _monthDocs('global-market/indices/global-market-indices', d => Array.isArray(d.indices)),
      _monthDocs('international-market/indices/international-indices', d => Array.isArray(d.indices)),
      _monthDocs('international-market/etfs/international-etfs', d => Array.isArray(d.etfs)),
    ])
      .then(([gmDocs, intlIdxDocs, intlEtfDocs]) => {

        // 獨立讀取 TW/US ETF 月份檔（失敗不影響核心邏輯）
        const twEtfPromise = json(twEtfFile).then(_expandRows).catch(() => null);
        const usEtfPromise = json(usEtfFile).then(_expandRows).catch(() => null);

        // 三個新月份檔皆可用時，優先使用新資料
        if (gmDocs.length && intlIdxDocs.length && intlEtfDocs.length) {
          return Promise.all([twEtfPromise, usEtfPromise, json('indices')])
            .then(([twEtfData, usEtfData, old]) => {
              const gmData = gmDocs[0];
              const gmIndices = _latestRows(gmDocs, 'indices');
              const intlIndices = _latestRows(intlIdxDocs, 'indices');
              const intlEtfs = _latestRows(intlEtfDocs, 'etfs');

              // === 指數合併規則：International Market 優先保留 market 分類 ===
              const intlCodes = new Set(intlIndices.map(i => i.code || i.yf));
              // 那斯達克100、費半只累積資料，首頁不顯示
              const monthOnly = new Set(['^NDX', '^SOX']);
              const gmOnly = gmIndices.filter(i => !intlCodes.has(i.code || i.yf) && !monthOnly.has(i.yf));
              const indices = [...intlIndices, ...gmOnly];

              // === ETF 合併規則：International / TW / US ETF 優先保留 market 分類 ===
              const intlEtfCodes = new Set(intlEtfs.map(e => e.code || e.yf));

              // TW ETF：新檔有效則使用，否則 fallback 到舊資料中的 TW ETF
              let twEtfs = [];
              if (twEtfData && _validEtfMonthFile(twEtfData, 'tw-etf', month)) {
                twEtfs = [..._latestBySymbol(twEtfData.market_data).values()].filter(e => TW_ETF_OVERVIEW[e.symbol])
                  .map(e => ({ ...e, yf: e.symbol + '.TW', name: TW_ETF_OVERVIEW[e.symbol], as_of: e.date }));
              } else {
                twEtfs = extractMarketEtfs(old.etfs || [], 'tw-etf');
              }
              const twEtfCodes = new Set(twEtfs.map(e => e.code || e.yf));

              // US ETF：新檔有效則使用，否則 fallback 到舊資料中的 US ETF
              let usEtfs = [];
              if (usEtfData && _validEtfMonthFile(usEtfData, 'us-etf', month)) {
                usEtfs = [..._latestBySymbol(usEtfData.market_data).values()].filter(e => US_ETF_OVERVIEW.has(e.yf));
              } else {
                usEtfs = extractMarketEtfs(old.etfs || [], 'us-etf');
              }
              const usEtfCodes = new Set(usEtfs.map(e => e.code || e.yf));

              const otherEtfs = (old.etfs || []).filter(e =>
                  !intlEtfCodes.has(e.code || e.yf) &&
                  !twEtfCodes.has(e.code || e.yf) &&
                  !usEtfCodes.has(e.code || e.yf)
              );

              const etfs = [
                ...intlEtfs,
                ...twEtfs,
                ...usEtfs,
                ...otherEtfs
              ];

              // 判定資料來源狀態：三個核心新月份檔可用即為 new-monthly，
              // TW/US ETF 狀態由 _etf_source 獨立追蹤
              let sourceStatus = 'new-monthly';
              const twValid = twEtfData && _validEtfMonthFile(twEtfData, 'tw-etf', month);
              const usValid = usEtfData && _validEtfMonthFile(usEtfData, 'us-etf', month);

              return {
                meta: {
                  ...gmData.meta,
                  source: '新月份檔優先（global-market / international-market / tw-etf / us-etf）+ indices.json fallback（未遷移類別）',
                  month,
                },
                indices,
                etfs,
                macro: old.macro || {},
                unavailable_indices: gmData.unavailable_indices || [],
                _source: sourceStatus,
                _etf_source: {
                  tw: twValid ? 'new-monthly' : 'fallback',
                  us: usValid ? 'new-monthly' : 'fallback',
                },
              };
            });
        }

        // 任一新資料失敗 → 全部 fallback 到舊 indices.json（行為與修改前相同）
        return json('indices').then(old => ({ ...old, _source: 'fallback' }));
      });
  }

  /**
   * 讀取巨集指標：macro（匯率、利率）＋ alternatives（黃金、原油、銅、VIX、比特幣）月檔。
   * 其中一個月檔讀不到時，缺少的指標由舊 indices.json 補上。
   */
  async function macro() {
    const isObject = v => !!v && typeof v === 'object' && !Array.isArray(v);
    const read = async category => {
      const docs = await _monthDocs(`global-market/${category}/global-market-${category}`, (d, m) =>
        isObject(d.meta) && d.meta.data_domain === 'global-market' && d.meta.data_category === category &&
        d.meta.month === m && isObject(d[category]) && Object.keys(d[category]).length > 0);
      return Object.assign({}, ...docs.reverse().map(d => d[category]));
    };
    const [main, alternatives] = await Promise.all([read('macro'), read('alternatives')]);
    const mainOk = Object.keys(main).length > 0;
    let old = {};
    if (!mainOk || !Object.keys(alternatives).length) {
      const legacy = await json('indices').catch(() => null);
      if (legacy && isObject(legacy.macro)) old = legacy.macro;
    }
    const values = { ...old, ...main, ...alternatives };
    const source = mainOk ? 'new-monthly' : Object.keys(values).length ? 'fallback' : 'missing';
    return { ...values, _source: source };
  }

  /**
   * 國發會景氣對策信號：最近 13 個月 [{ symbol, date, score, signal }]，舊的在前；沒有資料時回傳 []。
   * 每月才更新一次，且每個月份檔都有完整 13 個月，因此本月檔還沒產生時直接用上個月的。
   */
  const businessSignal = () => _rollingRows('economics', 'tw_business_signal');

  /** 美股恐懼與貪婪（本站自算）：最近至少 30 個交易日 [{ date, score, 各項百分位, vix }]，舊的在前；沒有資料時回傳 [] */
  const usSentiment = () => _rollingRows('sentiment', 'us_fear_greed');

  /** 美國 FOMC 決議：最近 10 次 [{ date, lower, upper, change, votes_for, votes_against, dissent }]，舊的在前 */
  const fomc = () => _rollingRows('fomc', 'us_fomc');

  /** 美國 CPI：{ 代號: [{ date, yoy, mom, … }] }，最近 13 個月、舊的在前；官方沒有數據的月份為 null */
  async function usCpi() {
    const bySymbol = {};
    for (const r of await _rollingRows('cpi')) (bySymbol[r.symbol] = bySymbol[r.symbol] || []).push(r);
    return bySymbol;
  }

  /** FOMC 會議與 CPI 公布時間 { fomc: [{ start, end, projections, at }], cpi: [{ month, at }] }，at 為台灣時間 */
  const usMacroCalendar = () => json('reference/us-macro-calendar');

  /** 「每個月份檔都帶最近一段期間」的類別：讀本月檔，還沒產生時讀上個月 */
  async function _rollingRows(category, symbol) {
    const month = _currentMonth();
    for (const m of [month, _previousMonth(month)]) {
      const doc = await json(`global-market/${category}/global-market-${category}-${m}`).catch(() => null);
      const rows = doc && _namedRows(doc.columns, doc[category]);
      if (rows && rows.length) return symbol ? rows.filter(r => r.symbol === symbol) : rows;
    }
    return [];
  }

  /** 台指期、富台指近月每日收盤（最近 14 個月，足夠算年線）：{ TX: [{ date, contract, close, change }], TWN: […] }，舊的在前 */
  async function futures() {
    const months = [_currentMonth()];
    while (months.length < 14) months.push(_previousMonth(months[months.length - 1]));
    const docs = await Promise.all(months.reverse().map(m =>
      json(`global-market/futures/global-market-futures-${m}`).catch(() => null)));
    const bySymbol = { TX: [], TWN: [] };
    docs.forEach(doc => ((doc && _namedRows(doc.columns, doc.futures)) || []).forEach(r => {
      if (bySymbol[r.symbol]) bySymbol[r.symbol].push(r);
    }));
    return bySymbol;
  }

  /** 上市融資融券市場合計：最近 4 個月（超過 60 個交易日），舊的在前；金額單位仟元、張數單位張 */
  async function margin() {
    const months = [_currentMonth()];
    while (months.length < 4) months.push(_previousMonth(months[months.length - 1]));
    const docs = await Promise.all(months.reverse().map(m =>
      json(`global-market/margin/global-market-margin-${m}`).catch(() => null)));
    return docs.flatMap(doc => (doc && _namedRows(doc.columns, doc.margin)) || []);
  }

  /** TWII K 線（260 天） */
  function twiiKline() {
    // twii_kdata.js 已掛 window.TWII_KDATA（fetch_data.py 產出保證）
    if (global.TWII_KDATA) return Promise.resolve(global.TWII_KDATA);
    return jsData('twii_kdata.js', 'TWII_KDATA');
  }

  /** 新鮮度計算：比對檔案 mtime 與現在 */
  function freshness(fileName) {
    // 靜態託管無 mtime API，改用「交易日歷」估算：
    // data/*.json 每日台灣收盤後由 Actions 更新 → 超過 2 日曆日視為過期
    // 這裡回傳提示文字，實際日期由呼叫方傳入 lastUpdate
    return {
      level: 'unknown',
      text: '資料每日收盤後更新',
    };
  }

  /** 清除快取（除錯用） */
  function clearCache() {
    for (const k in _cache) delete _cache[k];
    for (const k in _inflight) delete _inflight[k];
  }

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.data = {
    json,
    jsData,
    stocks,
    usEtfs,
    usStocks,
    usStockFilings,
    indices,
    macro,
    businessSignal,
    usSentiment,
    fomc,
    usCpi,
    usMacroCalendar,
    twiiKline,
    futures,
    margin,
    freshness,
    clearCache,
    BASE,
  };

})(typeof window !== 'undefined' ? window : globalThis);

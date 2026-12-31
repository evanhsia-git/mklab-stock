/*
 * mklab-backtest.js — 回測試算的純計算（無 DOM、無網路；mklab-stock-backtest.html 使用）
 * 輸入的 k 為 MKLAB.returns.loadKline() 的結果：
 *   k.rows    = [{ d: 'YYYY-MM-DD', c: 還原價, o, h, l: 還原開高低, v: 成交股數或 null, raw: 原始收盤 }, ...]（由舊到新）
 *   k.actions = 該檔已登記的分割／反分割／減資事件（供判斷停牌期間）
 * 策略回測的指標公式與 K 線圖共用（mklab-chart.js 的 sma／kd／macd）。
 * 日期一律以 'YYYY-MM-DD' 字串 + UTC 運算，結果與瀏覽器時區無關。
 */
(function (global) {
  'use strict';
  const DAY = 86400000;

  function parse(s) { const p = s.split('-').map(Number); return Date.UTC(p[0], p[1] - 1, p[2]); }
  function format(ms) { return new Date(ms).toISOString().slice(0, 10); }

  function addDays(s, n) { return format(parse(s) + n * DAY); }

  /** 加 n 個月；當月沒有該日（如 31 日、2/30）時取月底 */
  function addMonths(s, n) {
    const p = s.split('-').map(Number);
    const lastDay = new Date(Date.UTC(p[0], p[1] - 1 + n + 1, 0)).getUTCDate();
    return format(Date.UTC(p[0], p[1] - 1 + n, Math.min(p[2], lastDay)));
  }

  /** 扣款日排程。每期都從起始日推算，避免 1/31 → 2/28 之後永遠停在 28 日。 */
  function buildSchedule(start, end, freq) {
    const out = [];
    for (let i = 0; i < 500; i++) {
      const d = freq === 'weekly' ? addDays(start, 7 * i) : addMonths(start, i);
      if (d > end) break;
      out.push(d);
    }
    return out;
  }

  function isHalted(actions, date) {
    return (actions || []).some(function (a) {
      return a.halt_from && a.halt_from <= date && (!a.resume_date || date < a.resume_date);
    });
  }

  // 非交易日往前找的天數上限：台股農曆年最長休市約兩週
  const LOOKBACK_DAYS = 14;

  /** 扣款日當天或往前 maxLookback 天內最近一個交易日；停牌期間無法成交，回傳 null */
  function rowOnOrBefore(k, date, maxLookback) {
    if (isHalted(k.actions, date)) return null;
    let hit = null;
    for (const r of k.rows) { if (r.d > date) break; hit = r; }
    return hit && hit.d >= addDays(date, -maxLookback) ? hit : null;
  }

  /** 單筆投入：date 不是交易日時改用前一個交易日（buy.d 是實際買進日）；停牌或早於資料起點回傳 null */
  function lump(k, date, amount) {
    const buy = rowOnOrBefore(k, date, LOOKBACK_DAYS);
    if (!buy) return null;
    const now = k.rows[k.rows.length - 1];
    const value = amount / buy.c * now.c;
    return { buy: buy, now: now, value: value, pnl: value - amount, pnlPct: (value / amount - 1) * 100 };
  }

  /** 定期定額：schedule 為扣款日陣列；一期都沒成交時回傳 null */
  function dca(k, schedule, amount) {
    let shares = 0, executed = 0;
    const dates = [];
    schedule.forEach(function (date) {
      const row = rowOnOrBefore(k, date, LOOKBACK_DAYS);
      if (!row) return;
      shares += amount / row.c;
      dates.push(row.d);
      executed++;
    });
    if (!executed) return null;
    const now = k.rows[k.rows.length - 1];
    const invested = amount * executed;
    const value = shares * now.c;
    return {
      dates: dates, executed: executed, skipped: schedule.length - executed, invested: invested,
      avgCost: invested / shares, now: now, value: value,
      pnl: value - invested, pnlPct: (value / invested - 1) * 100,
    };
  }

  // ── 策略回測 ─────────────────────────────────────────────────
  // 訊號以當日收盤判斷，隔一個交易日開盤成交，不使用當下還不知道的價格。
  // signals(rows, p) 回傳 { ready: 指標足夠的第一個索引, at(i, 進場價或 null) → 'buy'｜'sell'｜null }。
  const EPS = 1e-9;  // 浮點誤差：兩值實際相等時不可判成穿越或未達門檻
  function side(a, b) { const d = a - b; return Math.abs(d) <= EPS * Math.max(1, Math.abs(a)) ? 0 : d > 0 ? 1 : -1; }
  function crossed(a, b, i) {
    const now = side(a[i], b[i]);
    return now !== 0 && side(a[i - 1], b[i - 1]) !== now ? now : 0;
  }
  function closesOf(rows) { return rows.map(function (r) { return r.c; }); }

  /** RSI 公式只在 mklab-chart.js 一份 */
  function rsi(closes, n) { return global.MKLAB.chart.rsi(closes, n); }

  function param(key, label, value, min, max) { return { key: key, label: label, value: value, min: min, max: max }; }

  /** 突破前 n 日最高價（並通過 confirm）買進，達停損或停利賣出 */
  function breakoutSignals(rows, p, confirm) {
    return {
      ready: p.n,
      at: function (i, entry) {
        if (entry !== null) {
          const chg = (rows[i].c / entry - 1) * 100;
          return chg <= -p.stop + EPS || chg >= p.take - EPS ? 'sell' : null;
        }
        let high = 0;
        for (let j = i - p.n; j < i; j++) high = Math.max(high, rows[j].h);
        return rows[i].c > high && confirm(i) ? 'buy' : null;
      },
    };
  }

  const STRATEGIES = {
    ma: {
      label: '均線交叉', rule: '短期均線由下往上穿越長期均線時買進，由上往下跌破時賣出。',
      params: [param('fast', '短期均線（日）', 5, 1, 120), param('slow', '長期均線（日）', 20, 2, 240)],
      check: function (p) { return p.fast < p.slow ? '' : '短期均線的天數必須小於長期均線'; },
      signals: function (rows, p) {
        const c = closesOf(rows), a = global.MKLAB.chart.sma(c, p.fast), b = global.MKLAB.chart.sma(c, p.slow);
        return { ready: p.slow, at: function (i) { const x = crossed(a, b, i); return x > 0 ? 'buy' : x < 0 ? 'sell' : null; } };
      },
    },
    rsi: {
      label: 'RSI 超買超賣', rule: 'RSI 低於買進門檻時買進，高於賣出門檻時賣出。',
      params: [param('n', 'RSI 天數', 14, 2, 60), param('low', '買進門檻（低於）', 30, 1, 99), param('high', '賣出門檻（高於）', 70, 1, 99)],
      check: function (p) { return p.low < p.high ? '' : '買進門檻必須小於賣出門檻'; },
      signals: function (rows, p) {
        const v = rsi(closesOf(rows), p.n);
        return { ready: p.n, at: function (i) { return v[i] < p.low - EPS ? 'buy' : v[i] > p.high + EPS ? 'sell' : null; } };
      },
    },
    kd: {
      label: 'KD 交叉', rule: 'K 值在低檔由下往上穿越 D 值時買進，在高檔由上往下跌破時賣出。低檔與高檔以 D 值判斷。',
      params: [param('n', 'KD 天數', 9, 2, 60), param('low', '低檔門檻（D 低於）', 30, 1, 100), param('high', '高檔門檻（D 高於）', 70, 0, 99)],
      check: function (p) { return p.low <= p.high ? '' : '低檔門檻不可大於高檔門檻'; },
      signals: function (rows, p) {
        const v = global.MKLAB.chart.kd(rows.map(function (r) { return { high: r.h, low: r.l, close: r.c }; }), p.n);
        return {
          ready: p.n + 10,  // K、D 由 50 起算，需數日收斂
          at: function (i) {
            const x = crossed(v.K, v.D, i);
            return x > 0 && v.D[i] < p.low ? 'buy' : x < 0 && v.D[i] > p.high ? 'sell' : null;
          },
        };
      },
    },
    macd: {
      label: 'MACD 交叉', rule: '快線（DIF）由下往上穿越訊號線時買進，由上往下跌破時賣出。',
      params: [param('fast', '短期 EMA（日）', 12, 2, 60), param('slow', '長期 EMA（日）', 26, 3, 120), param('signal', '訊號線（日）', 9, 2, 60)],
      check: function (p) { return p.fast < p.slow ? '' : '短期 EMA 的天數必須小於長期 EMA'; },
      signals: function (rows, p) {
        const v = global.MKLAB.chart.macd(closesOf(rows), p.fast, p.slow, p.signal);
        return { ready: p.slow + p.signal - 1, at: function (i) { const x = crossed(v.DIF, v.DEA, i); return x > 0 ? 'buy' : x < 0 ? 'sell' : null; } };
      },
    },
    breakout: {
      label: '突破與停損停利', rule: '收盤價高於前幾日的最高價時買進；收盤價相對買進價達到停損或停利幅度時賣出。',
      params: [param('n', '突破天數', 20, 2, 240), param('stop', '停損（%）', 8, 0.1, 99), param('take', '停利（%）', 20, 0.1, 1000)],
      check: function () { return ''; },
      signals: function (rows, p) { return breakoutSignals(rows, p, function () { return true; }); },
    },
    volume: {
      label: '成交量突破', rule: '收盤價高於前幾日的最高價，且當日成交量達到前幾日平均的設定倍數時買進；收盤價相對買進價達到停損或停利幅度時賣出。',
      params: [param('n', '突破與均量天數', 20, 2, 240), param('mult', '成交量倍數', 1.5, 0.1, 50), param('stop', '停損（%）', 8, 0.1, 99), param('take', '停利（%）', 20, 0.1, 1000)],
      check: function () { return ''; }, needsVolume: true,
      signals: function (rows, p) {
        return breakoutSignals(rows, p, function (i) {
          let sum = 0;
          for (let j = i - p.n; j < i; j++) { if (rows[j].v == null) return false; sum += rows[j].v; }  // 缺成交量就不判斷，不估算
          return rows[i].v > 0 && rows[i].v >= sum / p.n * p.mult * (1 - EPS);
        });
      },
    },
    dip: {
      label: '逢跌加碼', rule: '資金平均分成數份。起始日先買一份，之後收盤價比上次買進價再跌一定幅度就加買一份，直到用完；期間不賣出。',
      params: [param('drop', '每跌多少加買（%）', 10, 0.1, 90), param('times', '最多買進次數', 5, 2, 50)],
      check: function () { return ''; }, run: runDip,
    },
  };

  /**
   * 最後一個交易日收盤後，各策略以預設參數是否出現買進訊號：{ 策略鍵: true｜false }。
   * 逢跌加碼沒有買賣訊號，不列入。資料天數不足時為 false。
   */
  function signalsToday(rows) {
    const out = {}, i = rows.length - 1;
    Object.keys(STRATEGIES).forEach(function (key) {
      const def = STRATEGIES[key];
      if (!def.signals) return;
      const p = {};
      def.params.forEach(function (x) { p[x.key] = x.value; });
      const sig = def.signals(rows, p);
      out[key] = i >= sig.ready && sig.at(i, null) === 'buy';
    });
    return out;
  }

  /** 各市場的預設費率（%）：台股手續費 0.1425，賣出交易稅股票 0.3、ETF 等 0.1、債券 ETF（代號結尾 B）停徵 */
  function defaultCosts(sym) {
    if (/^[A-Z]/i.test(sym)) return { fee: 0, tax: 0 };
    return { fee: 0.1425, tax: /^00.*B$/i.test(sym) ? 0 : /^(0|91\d\d)/.test(sym) ? 0.1 : 0.3 };
  }

  function maxDrawdown(values) {
    let peak = -Infinity, worst = 0;
    values.forEach(function (v) { peak = Math.max(peak, v); worst = Math.min(worst, v / peak - 1); });
    return worst * 100;
  }

  /**
   * 策略回測：每次以全部資金進出，允許零股與小數股。
   * o = { start, end, amount, fee: 單邊手續費 %, tax: 賣出交易稅 % }
   * 逢跌加碼（dip）改回傳 buys、invested、avgCost，沒有 trades 與勝率。需要成交量的策略另回傳 noVolume：缺成交量的天數。
   * 回傳 { error } 或 { from, to, delayed: 是否因指標天數不足而晚於起始日, trades, open, wins, winRate, costs, strategy, hold }；strategy／hold = { value, pnlPct, drawdown, sharpe, equity }。
   * 另回傳 dates（資產序列的日期；equity 比 dates 多第一個投入金額）與 profitFactor（逢跌加碼沒有賣出交易，不提供）。
   * 期末仍持有時以收盤價計市值，未扣賣出費用；買進後持有的比較口徑相同。
   */
  function runStrategy(k, key, p, o) {
    const def = STRATEGIES[key], rows = k.rows;
    for (const x of def.params) {
      if (!(p[x.key] >= x.min && p[x.key] <= x.max)) return { error: x.label + '請輸入 ' + x.min + ' 到 ' + x.max };
      if (/天數|（日）|次數/.test(x.label) && p[x.key] % 1) return { error: x.label + '請輸入整數' };
    }
    const bad = def.check(p);
    if (bad) return { error: bad };
    const sig = def.run ? { ready: -1 } : def.signals(rows, p);
    const first = rows.findIndex(function (r) { return r.d >= o.start; });
    let last = rows.length - 1;
    while (last >= 0 && rows[last].d > o.end) last--;
    const from = Math.max(first, sig.ready + 1);  // 前一日收盤就要有可用的指標
    if (first < 0 || from >= last) return { error: '此區間的交易日不足以計算這個策略，請拉長區間或縮短天數' };

    const base = { from: rows[from].d, delayed: from > first, to: rows[last].d, dates: rows.slice(from, last + 1).map(function (r) { return r.d; }) };
    if (def.needsVolume) base.noVolume = rows.slice(from - 1, last).filter(function (r) { return r.v == null; }).length;
    if (def.run) return Object.assign(base, def.run(rows, p, o, from, last));
    const buyRate = 1 + o.fee / 100, sellRate = 1 - (o.fee + o.tax) / 100;
    let cash = o.amount, shares = 0, trade = null, costs = 0;
    const trades = [], equity = [o.amount];
    for (let i = from; i <= last; i++) {
      const act = sig.at(i - 1, trade ? trade.buyPrice : null);
      if (act === 'buy' && !trade) {
        shares = cash / (rows[i].o * buyRate);
        costs += cash - shares * rows[i].o;
        trade = { buyDate: rows[i].d, buyPrice: rows[i].o, cost: cash };
        cash = 0;
      } else if (act === 'sell' && trade) {
        cash = shares * rows[i].o * sellRate;
        costs += shares * rows[i].o - cash;
        trades.push(Object.assign(trade, { sellDate: rows[i].d, sellPrice: rows[i].o, pnl: cash - trade.cost, pnlPct: (cash / trade.cost - 1) * 100 }));
        shares = 0; trade = null;
      }
      equity.push(cash + shares * rows[i].c);
    }
    const value = equity[equity.length - 1];
    const open = trade && Object.assign(trade, { price: rows[last].c, pnl: value - trade.cost, pnlPct: (value / trade.cost - 1) * 100 });
    const wins = trades.filter(function (t) { return t.pnl > 0; }).length;
    return Object.assign(base, {
      trades: trades, open: open, wins: wins, winRate: trades.length ? wins / trades.length * 100 : null,
      costs: costs, profitFactor: profitFactor(trades), strategy: summary(equity), hold: holdSummary(rows, o, from, last),
    });
  }

  /** 資產序列（第一個值為投入金額）→ 期末市值、報酬率、最大回撤、夏普值與序列本身 */
  function summary(equity) {
    const v = equity[equity.length - 1];
    return { value: v, pnlPct: (v / equity[0] - 1) * 100, drawdown: maxDrawdown(equity), sharpe: sharpe(equity), equity: equity };
  }

  /** 年化夏普值：日報酬平均 ÷ 樣本標準差 × √252，無風險利率以 0 計。不足 20 個日報酬或沒有波動時為 null */
  function sharpe(equity) {
    const n = equity.length - 1;
    if (n < 20) return null;
    const ret = [];
    for (let i = 1; i <= n; i++) ret.push(equity[i] / equity[i - 1] - 1);
    const mean = ret.reduce(function (a, b) { return a + b; }, 0) / n;
    const sd = Math.sqrt(ret.reduce(function (s, x) { return s + (x - mean) * (x - mean); }, 0) / (n - 1));
    return sd > 1e-12 ? mean / sd * Math.sqrt(252) : null;
  }

  /** 由高點回落的百分比序列（0 或負值） */
  function drawdownSeries(equity) {
    let peak = -Infinity;
    return equity.map(function (v) { peak = Math.max(peak, v); return (v / peak - 1) * 100; });
  }

  /** 獲利因子：已完成交易的獲利總和 ÷ 虧損總和。沒有虧損交易（含沒有交易）時為 null */
  function profitFactor(trades) {
    let win = 0, loss = 0;
    trades.forEach(function (t) { if (t.pnl > 0) win += t.pnl; else loss -= t.pnl; });
    return loss > 0 ? win / loss : null;
  }

  /** 買進後持有：第一天開盤投入全部資金 */
  function holdSummary(rows, o, from, last) {
    const shares = o.amount / (rows[from].o * (1 + o.fee / 100));
    return summary([o.amount].concat(rows.slice(from, last + 1).map(function (r) { return shares * r.c; })));
  }

  /** 逢跌加碼：buys = 每次買進與期末損益；未用完的資金保留現金 */
  function runDip(rows, p, o, from, last) {
    const part = o.amount / p.times, buys = [], equity = [o.amount];
    let shares = 0, cash = o.amount;
    for (let i = from; i <= last; i++) {
      const prev = buys[buys.length - 1];
      if (!prev || (buys.length < p.times && (rows[i - 1].c / prev.price - 1) * 100 <= -p.drop + EPS)) {
        const got = part / (rows[i].o * (1 + o.fee / 100));
        buys.push({ date: rows[i].d, price: rows[i].o, shares: got });
        shares += got;
        cash = o.amount - part * buys.length;
      }
      equity.push(cash + shares * rows[i].c);
    }
    buys.forEach(function (b) { b.pnl = b.shares * rows[last].c - part; b.pnlPct = b.pnl / part * 100; });
    return {
      buys: buys, invested: part * buys.length, avgCost: part * buys.length / shares,
      costs: part * buys.length * (1 - 1 / (1 + o.fee / 100)), strategy: summary(equity), hold: holdSummary(rows, o, from, last),
    };
  }

  /**
   * 換股後的總值 = 換股前總值 − 費用，而費用又取決於調整量：反覆代入即收斂。
   * before = 各標的目前市值，ratios = 目標比例（合計 1），rates = [{ fee, tax }]
   */
  function settle(value, before, ratios, rates) {
    let after = value;
    for (let t = 0; t < 40; t++) {
      after = value - ratios.reduce(function (s, ratio, j) {
        const diff = after * ratio - before[j];
        return s + (diff > 0 ? diff * rates[j].fee : -diff * (rates[j].fee + rates[j].tax)) / 100;
      }, 0);
    }
    return after;
  }

  /**
   * 強勢股輪動。market = MKLAB.returns.loadMarket() 的結果（可先篩選 stocks）。
   * 每月第一個交易日，依前一日收盤計算的近 n 日漲幅，買進最強的 top 檔並平均分配；以當日收盤價成交。
   * 持股當日沒有成交時無法賣出，保留到下次換股，並占用一個名額。
   * o = { start, end, amount, n, top, rate: 代號 → { fee, tax } }
   */
  function rotate(market, o) {
    const dates = market.dates, all = market.stocks;
    if (!(o.n >= 1 && o.n <= 240) || o.n % 1) return { error: '漲幅天數請輸入 1 到 240 的整數' };
    if (!(o.top >= 1 && o.top <= 50) || o.top % 1) return { error: '持有檔數請輸入 1 到 50 的整數' };
    const first = dates.findIndex(function (d) { return d >= o.start; });
    let last = dates.length - 1;
    while (last >= 0 && dates[last] > o.end) last--;
    const from = Math.max(first, o.n + 1);
    if (first < 0 || from >= last) return { error: '此區間的交易日不足，請拉長區間或縮短漲幅天數' };

    const price = new Map();  // 持股最近一次成交價
    let held = new Map(), cash = o.amount, costs = 0, month = null;
    const equity = [o.amount], events = [];
    for (let i = from; i <= last; i++) {
      held.forEach(function (n, s) { if (s.closes[i] != null) price.set(s, s.closes[i]); });
      if (dates[i].slice(0, 7) !== month) {
        month = dates[i].slice(0, 7);
        const locked = new Map(Array.from(held).filter(function (h) { return h[0].closes[i] == null; }));
        const picks = all.filter(function (s) { return s.closes[i] != null && s.closes[i - 1] != null && s.closes[i - 1 - o.n] != null; })
          .map(function (s) { return { s: s, gain: (s.closes[i - 1] / s.closes[i - 1 - o.n] - 1) * 100 }; })
          .sort(function (a, b) { return b.gain - a.gain || (a.s.sym < b.s.sym ? -1 : 1); })
          .slice(0, Math.max(0, o.top - locked.size));
        if (picks.length) {
          const chosen = new Set(picks.map(function (x) { return x.s; }));
          const sold = Array.from(held.keys()).filter(function (s) { return !locked.has(s) && !chosen.has(s); });
          const list = picks.map(function (x) { return x.s; }).concat(sold);
          const before = list.map(function (s) { return (held.get(s) || 0) * s.closes[i]; });
          const value = cash + before.reduce(function (a, b) { return a + b; }, 0);
          const after = settle(value, before, list.map(function (s) { return chosen.has(s) ? 1 / picks.length : 0; }), list.map(function (s) { return o.rate(s.sym); }));
          const bought = picks.filter(function (x) { return !held.has(x.s); }).length;
          held = locked;
          picks.forEach(function (x) { held.set(x.s, after / picks.length / x.s.closes[i]); price.set(x.s, x.s.closes[i]); });
          cash = 0;
          costs += value - after;
          events.push({ date: dates[i], picks: picks.map(function (x) { return { sym: x.s.sym, name: x.s.name, gain: x.gain }; }), locked: held.size - picks.length, bought: bought, value: 0 });
        }
      }
      let worth = cash;
      held.forEach(function (n, s) { worth += n * price.get(s); });
      equity.push(worth);
      if (events.length) events[events.length - 1].value = worth;
    }
    // 對照：起始日平均買進範圍內全部標的後不動
    const pool = all.filter(function (s) { return s.closes[from] != null; }), latest = pool.map(function () { return 1; });
    const average = [o.amount];
    for (let i = from; i <= last; i++) {
      pool.forEach(function (s, j) { if (s.closes[i] != null) latest[j] = s.closes[i] / s.closes[from]; });
      average.push(o.amount * latest.reduce(function (a, b) { return a + b; }, 0) / pool.length);
    }
    return { from: dates[from], delayed: from > first, to: dates[last], dates: dates.slice(from, last + 1), events: events, costs: costs, pool: pool.length, strategy: summary(equity), hold: summary(average) };
  }

  /**
   * 固定比例再平衡。items = [{ sym, k, weight, fee, tax }]，權重為相對比例（不必剛好 100）。
   * 起始日開盤依比例買進，之後每月或每季第一個「全部標的都有成交」的交易日，以開盤價調回原比例。
   * o = { start, end, amount, freq: 'monthly'｜'quarterly' }；對照組為相同比例買進後不再調整。
   */
  function rebalance(items, o) {
    const total = items.reduce(function (s, x) { return s + x.weight; }, 0);
    const maps = items.map(function (x) { return new Map(x.k.rows.map(function (r) { return [r.d, r]; })); });
    const dates = Array.from(new Set([].concat.apply([], items.map(function (x) { return x.k.rows.map(function (r) { return r.d; }); }))))
      .filter(function (d) { return d >= o.start && d <= o.end; }).sort();
    const tradable = function (d) { return maps.every(function (m) { return m.has(d); }); };
    const from = dates.findIndex(tradable);
    if (from < 0 || from >= dates.length - 1) return { error: '所選標的在此區間沒有足夠的共同交易日' };
    const period = function (d) { return o.freq === 'quarterly' ? d.slice(0, 4) + Math.ceil(Number(d.slice(5, 7)) / 3) : d.slice(0, 7); };

    let shares = items.map(function () { return 0; }), held = null, done = null, costs = 0;
    const close = [], equity = [o.amount], holdEquity = [o.amount], events = [];
    for (let i = from; i < dates.length; i++) {
      const d = dates[i];
      if (tradable(d) && period(d) !== done) {
        const open = maps.map(function (m) { return m.get(d).o; });
        const before = held ? shares.map(function (n, j) { return n * open[j]; }) : items.map(function () { return 0; });
        const value = held ? before.reduce(function (a, b) { return a + b; }, 0) : o.amount;
        const after = settle(value, before, items.map(function (x) { return x.weight / total; }), items), cost = value - after;
        if (held) {
          const moved = items.reduce(function (s, x, j) { return s + Math.max(0, before[j] - after * x.weight / total); }, 0);
          events.push({ date: d, value: after, moved: moved, cost: cost, weights: before.map(function (v) { return v / value * 100; }) });
        }
        shares = items.map(function (x, j) { return after * x.weight / total / open[j]; });
        held = held || shares;
        costs += cost;
        done = period(d);
      }
      maps.forEach(function (m, j) { if (m.has(d)) close[j] = m.get(d).c; });
      const worth = function (list) { return list.reduce(function (s, n, j) { return s + n * close[j]; }, 0); };
      equity.push(worth(shares));
      holdEquity.push(worth(held));
    }
    const final = equity[equity.length - 1];
    return {
      from: dates[from], delayed: from > 0, to: dates[dates.length - 1], dates: dates.slice(from), events: events, costs: costs,
      strategy: summary(equity), hold: summary(holdEquity),
      parts: items.map(function (x, j) {
        return { sym: x.sym, target: x.weight / total * 100, now: shares[j] * close[j] / final * 100, pnlPct: (close[j] / maps[j].get(dates[from]).o - 1) * 100 };
      }),
    };
  }

  // ── 大盤基準 ─────────────────────────────────────────────────
  // index = 大盤日線 [{ d, o: 開盤或 null, c }]（由舊到新）。指數資料不夠時一律回傳 null，不推估。
  /** date 當天或往前 10 天內最近一筆指數；沒有時回傳 null */
  function indexOn(index, date) {
    let hit = -1;
    for (let lo = 0, hi = index.length - 1; lo <= hi;) {
      const mid = (lo + hi) >> 1;
      if (index[mid].d <= date) { hit = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return hit >= 0 && index[hit].d >= addDays(date, -10) ? hit : null;
  }

  /**
   * 同一段期間把資金全部放在大盤：回傳與 strategy／hold 同格式的摘要（equity 第一個值為投入金額），另附 asof。
   * atOpen = true 表示以第一天開盤買進（沒有開盤價時用前一日收盤），否則以第一天收盤買進。
   */
  function benchmark(index, dates, amount, atOpen) {
    if (!index || !index.length || !dates.length) return null;
    const at = dates.map(function (d) { return indexOn(index, d); });
    if (at.some(function (i) { return i === null; })) return null;
    const first = at[0];
    let base = index[first].c;
    if (atOpen && index[first].d === dates[0]) base = index[first].o || (first > 0 ? index[first - 1].c : null);
    if (!base) return null;
    return Object.assign(summary([amount].concat(at.map(function (i) { return amount * index[i].c / base; }))),
      { asof: index[at[at.length - 1]].d });
  }

  /** 扣款日相同的定期定額大盤：buys = 實際成交日（YYYY-MM-DD），end = 期末日。回傳報酬率（%）或 null */
  function benchmarkDca(index, buys, end) {
    if (!index || !index.length || !buys.length) return null;
    const last = indexOn(index, end);
    let units = 0;
    for (const d of buys) {
      const i = indexOn(index, d);
      if (i === null) return null;
      units += 1 / index[i].c;
    }
    return last === null ? null : (units * index[last].c / buys.length - 1) * 100;
  }

  /**
   * 含息（div）時改用報酬指數；它沒有涵蓋這段期間就退回價格指數。
   * calc(rows) 回傳比較結果或 null。回傳 { index, value, tr: 是否用了報酬指數 }。
   */
  function pickBenchmark(index, div, calc) {
    if (index && div && index.tr) {
      const value = calc(index.tr.rows);
      if (value !== null) return { index: index.tr, value: value, tr: true };
    }
    return { index: index, value: index ? calc(index.rows) : null, tr: false };
  }

  const api = {
    benchmark: benchmark, benchmarkDca: benchmarkDca, pickBenchmark: pickBenchmark,
    STRATEGIES: STRATEGIES, runStrategy: runStrategy, signalsToday: signalsToday, rebalance: rebalance, rotate: rotate, defaultCosts: defaultCosts, rsi: rsi,
    addDays: addDays, addMonths: addMonths, buildSchedule: buildSchedule, rowOnOrBefore: rowOnOrBefore, lump: lump, dca: dca,
    drawdownSeries: drawdownSeries };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.backtest = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

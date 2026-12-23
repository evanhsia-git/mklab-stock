/*
 * mklab-backtest.js — 回測試算的純計算（無 DOM、無網路；mklab-stock-backtest.html 使用）
 * 輸入的 k 為 MKLAB.returns.loadKline() 的結果：
 *   k.rows    = [{ d: 'YYYY-MM-DD', c: 還原價, o, h, l: 還原開高低, raw: 原始收盤 }, ...]（由舊到新）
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

  /** 扣款日當天或往前 maxLookback 天內最近一個交易日；停牌期間無法成交，回傳 null */
  function rowOnOrBefore(k, date, maxLookback) {
    if (isHalted(k.actions, date)) return null;
    let hit = null;
    for (const r of k.rows) { if (r.d > date) break; hit = r; }
    return hit && hit.d >= addDays(date, -maxLookback) ? hit : null;
  }

  /** 單筆投入：date 必須是交易日，否則回傳 null */
  function lump(k, date, amount) {
    const buy = k.rows.find(function (r) { return r.d === date; });
    if (!buy) return null;
    const now = k.rows[k.rows.length - 1];
    const value = amount / buy.c * now.c;
    return { buy: buy, now: now, value: value, pnl: value - amount, pnlPct: (value / amount - 1) * 100 };
  }

  /** 定期定額：schedule 為扣款日陣列；一期都沒成交時回傳 null */
  function dca(k, schedule, amount) {
    let shares = 0, executed = 0;
    schedule.forEach(function (date) {
      const row = rowOnOrBefore(k, date, 7);
      if (!row) return;
      shares += amount / row.c;
      executed++;
    });
    if (!executed) return null;
    const now = k.rows[k.rows.length - 1];
    const invested = amount * executed;
    const value = shares * now.c;
    return {
      executed: executed, skipped: schedule.length - executed, invested: invested,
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

  /** RSI：近 n 日漲跌的簡單平均，與 skills/data/compute_indicators.py 的 calc_rsi 同口徑 */
  function rsi(closes, n) {
    return closes.map(function (_, i) {
      if (i < n) return null;
      let gain = 0, loss = 0;
      for (let j = i - n + 1; j <= i; j++) {
        const diff = closes[j] - closes[j - 1];
        if (diff > 0) gain += diff; else loss -= diff;
      }
      return loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
    });
  }

  function param(key, label, value, min, max) { return { key: key, label: label, value: value, min: min, max: max }; }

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
      signals: function (rows, p) {
        return {
          ready: p.n,
          at: function (i, entry) {
            if (entry !== null) {
              const chg = (rows[i].c / entry - 1) * 100;
              return chg <= -p.stop + EPS || chg >= p.take - EPS ? 'sell' : null;
            }
            let high = 0;
            for (let j = i - p.n; j < i; j++) high = Math.max(high, rows[j].h);
            return rows[i].c > high ? 'buy' : null;
          },
        };
      },
    },
  };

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
   * 回傳 { error } 或 { from, to, delayed: 是否因指標天數不足而晚於起始日, trades, open, wins, winRate, costs, strategy, hold }；strategy／hold = { value, pnlPct, drawdown }。
   * 期末仍持有時以收盤價計市值，未扣賣出費用；買進後持有的比較口徑相同。
   */
  function runStrategy(k, key, p, o) {
    const def = STRATEGIES[key], rows = k.rows;
    for (const x of def.params) {
      if (!(p[x.key] >= x.min && p[x.key] <= x.max)) return { error: x.label + '請輸入 ' + x.min + ' 到 ' + x.max };
      if (x.key !== 'stop' && x.key !== 'take' && x.label.indexOf('門檻') < 0 && p[x.key] % 1) return { error: x.label + '請輸入整數' };
    }
    const bad = def.check(p);
    if (bad) return { error: bad };
    const sig = def.signals(rows, p);
    const first = rows.findIndex(function (r) { return r.d >= o.start; });
    let last = rows.length - 1;
    while (last >= 0 && rows[last].d > o.end) last--;
    const from = Math.max(first, sig.ready + 1);  // 前一日收盤就要有可用的指標
    if (first < 0 || from >= last) return { error: '此區間的交易日不足以計算這個策略，請拉長區間或縮短天數' };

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
    const holdShares = o.amount / (rows[from].o * buyRate);
    const hold = [o.amount].concat(rows.slice(from, last + 1).map(function (r) { return holdShares * r.c; }));
    const wins = trades.filter(function (t) { return t.pnl > 0; }).length;
    const sum = function (eq) {
      const v = eq[eq.length - 1];
      return { value: v, pnlPct: (v / o.amount - 1) * 100, drawdown: maxDrawdown(eq) };
    };
    return {
      from: rows[from].d, delayed: from > first, to: rows[last].d, trades: trades, open: open, wins: wins,
      winRate: trades.length ? wins / trades.length * 100 : null, costs: costs, strategy: sum(equity), hold: sum(hold),
    };
  }

  const api = {
    STRATEGIES: STRATEGIES, runStrategy: runStrategy, defaultCosts: defaultCosts, rsi: rsi,
    addDays: addDays, addMonths: addMonths, buildSchedule: buildSchedule, rowOnOrBefore: rowOnOrBefore, lump: lump, dca: dca };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.backtest = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

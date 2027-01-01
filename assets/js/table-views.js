/*
 * table-views.js — 全站股票表格的「顯示設定」（要改哪張表顯示哪些欄位，只改這個檔案）
 *
 * 三個分工：
 *   mklab-core.js 的 COLUMNS    ：所有可用欄位的名稱、格式與排序方式（全站唯一定義）
 *   table-views.js（本檔）       ：每張表格選用哪些欄位、順序、預設排序、每頁筆數
 *   各頁面                      ：只提供資料，例如 MKLAB.DataTable('cap10', { rows })
 *
 * 用法：
 *   - 增減欄位或換順序：修改該表格的 cols，欄位代號必須存在於 COLUMNS（QA 會檢查）。
 *   - 新增表格：在這裡加一筆，名稱＝頁面上 <table> 的 id。
 *   - 資料列沒有該欄位的值時顯示「-」；加欄位前先確認該頁的資料列有帶這個值。
 *
 * 設定項目：title 表格說明｜cols 欄位（依顯示順序）｜defaultSort 預設排序欄｜pageSize 每頁筆數（0＝不分頁）
 *          pagerId 頁碼容器｜fieldMap 欄位代號對應到不同名稱的資料｜dailyLimit false＝不套用台股 ±10% 警示色
 * 日後要讓訪客自行勾選欄位時，在表格設定加上可選欄位即可，cols 就是預設值；DataTable.setCols() 已可即時換欄位。
 */
(function (global) {
  'use strict';

  // 漲跌與 52 週位階：1D、5D、20D、60D、120D、180D、YTD、1Y、52 週位階（多張表共用，順序即顯示順序）
  const PERIOD_COLS = ['chg', 'chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'ytd', 'chg1y', 'pos52'];

  const TABLE_VIEWS = {
    // ── 首頁 ──
    cap10: {
      title: '台股市值前 10 大',
      cols: ['sym', 'name', 'price', ...PERIOD_COLS, 'pe', 'pb', 'roe', 'cap'],
      defaultSort: 'cap', pageSize: 10, pagerId: 'cap10Pager', fieldMap: { cap: 'market_cap' },
    },
    etf10: {
      // 2026-12-02（Ivan 指示）：殖利率% 欄隱藏——來源資料尚未完整且未驗證，準備好再開放
      title: '台股 ETF 市值前 10 大',
      cols: ['sym', 'name', 'watchAdd', 'price', ...PERIOD_COLS, 'net_assets_100m', 'listing_date'],
      defaultSort: 'net_assets_100m', pageSize: 10, pagerId: 'etf10Pager',
    },

    // ── Screener 頁 ──
    dailyPicks: {
      title: '每日精選股票 TOP 10',
      cols: ['sym', 'name', 'price', ...PERIOD_COLS, 'pe', 'pb', 'roe', 'score'],
      defaultSort: 'score', pageSize: 0,
    },

    // ── US 頁 ──
    usStockTable: {
      title: '美國個股',
      cols: ['sym', 'name', 'watchAdd', 'price', ...PERIOD_COLS, 'pe', 'pb', 'roe', 'div', 'cap_fmt'],
      defaultSort: 'cap_fmt', pageSize: 10, pagerId: 'usStockPager', dailyLimit: false,
    },
    usEtfTable: {
      title: '美股 ETF',
      cols: ['sym', 'name', 'watchAdd', 'price', ...PERIOD_COLS, 'yield', 'expense_ratio', 'assets_fmt'],
      defaultSort: 'assets_fmt', pageSize: 10, pagerId: 'usEtfPager', dailyLimit: false,
    },

    // ── 產業頁 ──
    indPerfTable: {
      title: '全產業績效',
      cols: ['ind', 'chg', 'chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'ytd', 'chg1y', 'cnt'],
      defaultSort: 'chg', pageSize: 10, pagerId: 'indPerfPager', fieldMap: { ind: 'nm' },
    },
    indDetailTable: {
      // 漲跌欄位為交易日口徑（1Y=250、3Y=750 筆有效收盤），YTD 以前一年最後收盤為基準（台股、美股相同）；資料不足顯示「-」
      title: '產業成分股績效',
      cols: ['sym', 'name', 'price', 'chg1d', 'chg_5d', 'chg_20d', 'chg_60d', 'chg_120d', 'chg_180d', 'ytd', 'chg1y', 'chg_3y', 'pe', 'pb', 'roe', 'cap'],
      defaultSort: 'chg1d', pageSize: 10, pagerId: 'indDetailPager', fieldMap: { cap: 'market_cap' },
    },

    // ── 強勢股頁 ──
    sigWatchTable: {
      title: '我的自選相對強度',
      cols: ['sym', 'name', 'price', 'chg', 'rs', 'missing'],
      defaultSort: 'rs', pageSize: 0,
    },
    sigPassTable: {
      title: '通過趨勢模板',
      cols: ['sym', 'name', 'price', 'chg', 'rs', 'rs_1m', 'rs_3m', 'from_high', 'since', 'ind'],
      defaultSort: 'rs', pageSize: 10, pagerId: 'sigPassPager',
    },
    sigNearTable: {
      title: '只差一條',
      cols: ['sym', 'name', 'price', 'chg', 'rs', 'missing', 'ind'],
      defaultSort: 'rs', pageSize: 10, pagerId: 'sigNearPager',
    },
    sigRsTable: {
      title: '全部相對強度評分',
      cols: ['sym', 'name', 'price', 'chg', 'rs', 'rs_1m', 'rs_3m', 'rs_12m', 'from_high', 'above_low', 'ind'],
      defaultSort: 'rs', pageSize: 10, pagerId: 'sigRsPager',
    },

    // ── 篩選頁 ──
    resTable: {
      // 訪客可在頁面上勾選欄位（COL_GROUPS 為可選清單），這裡是預設值；代號、名稱固定顯示
      title: '個股篩選結果',
      cols: ['sym', 'name', 'price', ...PERIOD_COLS, 'pe', 'pb', 'roe', 'div', 'div_cash', 'cap'],
      defaultSort: 'roe', pageSize: 10, pagerId: 'pager',
    },
    etfScrTable: {
      // 勾選「顯示前 10 大成份股」時，頁面會另外加上 holdings10 欄
      title: 'ETF 篩選結果',
      cols: ['sym', 'name', 'watchAdd', 'etf_score', 'etf_grade', 'etf_rank', 'price', 'chg', 'div', 'net_assets_100m', 'premium_discount', 'management_fee', 'custody_fee', 'total_fee', 'listing_date'],
      defaultSort: 'net_assets_100m', pageSize: 10, pagerId: 'etfScrPager',
    },
    usEtfScrTable: {
      title: '美股 ETF 評分',
      cols: ['sym', 'name', 'etf_score', 'etf_grade', 'etf_rank', 'price', 'ma50', 'ma200', 'ret_tr_1y', 'mdd_1y', 'vol_20d', 'expense_ratio', 'yield'],
      defaultSort: 'etf_score', pageSize: 10, pagerId: 'usEtfScrPager',
    },
    dvTable: {
      // 上千筆資料會產生過多頁碼按鈕，由頁面自行提供精簡翻頁，因此不設 pagerId
      title: '估值參考表',
      cols: ['sym', 'name', 'price', 'val_graham', 'val_pe', 'val_pb', 'val_yield', 'val_ref', 'val_upside', 'val_note'],
      defaultSort: 'val_upside', pageSize: 10,
    },

    // ── 個股研究、自選股、投資組合 ──
    finTable: {
      title: '個股基本面指標',
      cols: ['sym', 'name', 'price', 'chg', 'pe', 'pb', 'roe', 'roa', 'eps'],
      pageSize: 0,
    },
    wlTable: {
      title: '自選股',
      cols: ['sym', 'name', 'price', 'chg', 'pe', 'pb', 'roe', 'screens', 'alert', 'notesBadge', 'del'],
      pageSize: 10, pagerId: 'wlPager',
    },
    pfTable: {
      title: '投資組合持股',
      cols: ['sym', 'name', 'shares', 'cost', 'price', 'mktVal', 'pnl', 'pnlPct', 'weight', 'del'],
      pageSize: 0,
    },
  };

  global.MKLAB = global.MKLAB || {};
  global.MKLAB.PERIOD_COLS = PERIOD_COLS;
  global.MKLAB.TABLE_VIEWS = TABLE_VIEWS;
  if (typeof module !== 'undefined' && module.exports) module.exports = { PERIOD_COLS, TABLE_VIEWS };
})(window);

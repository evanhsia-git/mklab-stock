// 共用 JS 測試輔助（PR-14）：以 vm 沙箱載入瀏覽器腳本，並取得其 module.exports。
// 用途：取代測試端以正規表示式抽取原始碼的做法。被測檔需以 `module.exports = {...}` 守衛匯出函式。
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '..');

// 最小 DOM 假物件：getElementById 回傳可寫入 innerHTML／textContent 的元素。
function makeDocument(els = {}) {
  const get = id => (els[id] = els[id] || { id, innerHTML: '', textContent: '', style: {}, classList: { add() {}, remove() {}, toggle() {} } });
  return {
    getElementById: get,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ style: {}, classList: { add() {}, remove() {} }, addEventListener() {}, appendChild() {} }),
    addEventListener() {},
    readyState: 'complete',
    documentElement: { style: {}, setAttribute() {} },
    body: { appendChild() {}, classList: { add() {}, remove() {} } },
    _els: els,
  };
}

function makeLocalStorage(initial = {}) {
  const d = { ...initial };
  return {
    _d: d,
    getItem(k) { return Object.prototype.hasOwnProperty.call(d, k) ? d[k] : null; },
    setItem(k, v) { d[k] = String(v); },
    removeItem(k) { delete d[k]; },
  };
}

// 載入瀏覽器腳本（relPath 相對於 repo 根目錄）。回傳 { exports, ctx }。
function loadScript(relPath, env = {}) {
  const src = fs.readFileSync(path.join(ROOT, relPath), 'utf8');
  const document = env.document || makeDocument(env.els);
  // window 即沙箱的全域物件：瀏覽器中 window.MKLAB 可直接以 MKLAB 存取，沙箱需保持一致。
  const ctx = {
    document,
    localStorage: env.localStorage || makeLocalStorage(),
    console,
    setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {},
    fetch: env.fetch || (async () => ({ ok: false, json: async () => ({}) })),
    module: { exports: {} },
    ...env.globals,
  };
  ctx.window = ctx;
  ctx.globalThis = ctx;
  Object.assign(ctx, env.window || {});
  vm.createContext(ctx);
  vm.runInContext(src, ctx, { filename: relPath });
  return { exports: ctx.module.exports, ctx, window: ctx, document };
}

module.exports = { loadScript, makeDocument, makeLocalStorage, ROOT };

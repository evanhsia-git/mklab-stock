/*
 * page-shell.js — 全站共用的頁面外框（頁首、設定抽屜、頁尾）唯一來源
 *
 * 用法：放在 <body> 的第一行，不可加 defer／async：
 *   <body>
 *   <script src="assets/js/page-shell.js"></script>
 *
 * 同步執行，頁首與抽屜在內容出現前就位，畫面不會跳動；頁尾在 DOMContentLoaded 補上。
 * 導覽連結、工具列、抽屜內容與版本字串仍由 mklab-core.js 的 Shell.mount()／Drawer.init() 填入。
 *
 * 選用屬性（寫在同一個 <script> 標籤）：
 *   data-footer-note="文字"  取代頁尾預設的免責聲明；空字串＝不顯示
 */
(function () {
  'use strict';

  const DISCLAIMER = '免責聲明：本網站所有資料與評分僅供研究與教育參考，不構成任何投資建議。使用者應自行判斷並承擔投資風險。';

  const HEADER = `
<header class="sticky-header" role="banner">
  <div id="utilbar" class="utilbar">
    <a class="brand" id="brand" href="index.html" aria-label="回首頁"></a>
    <span class="spacer"></span>
    <button class="mobile-menu-btn" onclick="MKLAB.Drawer.toggle()" aria-label="開啟選單">
      <span class="hamburger">☰</span>
    </button>
  </div>
  <nav id="mainNav" class="nav" aria-label="主導覽"></nav>
  <div class="freshness" aria-live="polite">資料載入中…</div>
</header>`;

  const DRAWER = `
<aside class="drawer" id="drawer" role="dialog" aria-modal="true" aria-labelledby="drawerTitle">
  <button class="close-x" onclick="MKLAB.Drawer.close()" aria-label="關閉抽屜">×</button>
  <div class="drawer-content" id="drawerContent"></div>
</aside>
<div class="drawer-mask" onclick="MKLAB.Drawer.close()" aria-hidden="true"></div>`;

  const FOOTER = `
<footer class="footer" role="contentinfo">
  <div class="footer-inner">
    <span class="disclaimer-footer"></span>
    <a class="link" href="https://github.com/evanhsia-git/mklab-stock" target="_blank" rel="noopener">GitHub 倉庫 ↗</a>
  </div>
</footer>`;

  // 安裝事件可能早於 mklab-core.js 載入，所以在這裡先接住，按下安裝按鈕時才使用。
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    window.mkInstallPrompt = e;
  });
  window.addEventListener('appinstalled', function () {
    window.mkInstallPrompt = null;
    const b = document.getElementById('installBtn');
    if (b) b.remove();
  });

  const script = document.currentScript;
  const note = script.getAttribute('data-footer-note');
  script.insertAdjacentHTML('afterend', HEADER + DRAWER);

  document.addEventListener('DOMContentLoaded', function () {
    document.body.insertAdjacentHTML('beforeend', FOOTER);
    const el = document.querySelector('.disclaimer-footer');
    const text = note === null ? DISCLAIMER : note;
    if (text) el.textContent = text; else el.remove();
  });
})();

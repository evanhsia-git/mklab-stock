/*
 * filter-bar.js — 篩選頁的精簡篩選列（個股、台股 ETF、美股 ETF 共用）
 *
 * 上方一排分類按鈕，按下才在按鈕下方展開該組條件；啟用中的條件另列成標籤，點一下移除。
 * 本檔只管展開、標籤與計數，不判斷篩選結果；條件值仍由各頁讀原本的 input／select。
 *
 * 頁面寫法：
 *   <div class="fbar">
 *     <div class="fbar-btns"><button data-g="val">估值</button></div>
 *     <div class="fbar-chips"></div>
 *     <div class="fpanel" data-g="val" hidden> …控制項… <button data-close>收合</button></div>
 *   </div>
 * 控制項屬性（有 data-chip 才會列成標籤）：
 *   data-chip  標籤前綴，如 "PE≤"（下拉選單可留空，只顯示選項文字）
 *   data-unit  單位　data-with  另一個下拉選單的 id，其選項文字放在最前面
 *   data-needs 另一個控制項的 id，它沒填時本條件不生效、不列標籤
 *   data-chip-group（放在容器上）：裡面勾選的 checkbox 各列一個標籤
 */
(function (global) {
  'use strict';

  const isOff = v => v == null || String(v).trim() === '' || v === 'any';

  // 一個控制項目前的標籤文字；沒有啟用時回傳 ''
  function chipText(c) {
    if (isOff(c.value)) return '';
    const label = c.label || '';
    if (c.optionText != null) return label + c.optionText;
    return (c.withText ? c.withText + ' ' : '') + label + String(c.value).trim() + (c.unit || '');
  }

  const selectedText = el => (el && el.selectedIndex >= 0 ? el.options[el.selectedIndex].text : '');

  function fire(el) {
    ['input', 'change'].forEach(type => el.dispatchEvent(new el.ownerDocument.defaultView.Event(type, { bubbles: true })));
  }

  function activeItems(root) {
    const doc = root.ownerDocument, out = [];
    root.querySelectorAll('[data-chip], [data-chip-group] input[type="checkbox"]').forEach(el => {
      const panel = el.closest('.fpanel');
      const group = panel ? panel.dataset.g : '';
      if (el.type === 'checkbox') {
        if (el.checked) out.push({ group, text: el.parentNode.textContent.trim(), clear: () => { el.checked = false; fire(el); } });
        return;
      }
      const d = el.dataset;
      if (d.needs && isOff((doc.getElementById(d.needs) || {}).value)) return;
      const isSelect = el.tagName === 'SELECT';
      const text = chipText({
        value: el.value, label: d.chip, unit: d.unit,
        optionText: isSelect ? selectedText(el) : null,
        withText: d.with ? selectedText(doc.getElementById(d.with)) : '',
      });
      if (text) out.push({ group, text, clear: () => { el.value = isSelect ? 'any' : ''; fire(el); } });
    });
    return out;
  }

  const bars = [];

  function mount(root) {
    if (!root) return null;
    const doc = root.ownerDocument;
    const buttons = Array.from(root.querySelectorAll('.fbar-btns button[data-g]'));
    const panels = Array.from(root.querySelectorAll('.fpanel'));
    const chips = root.querySelector('.fbar-chips');

    function open(group) {
      panels.forEach(p => { p.hidden = p.dataset.g !== group; });
      buttons.forEach(b => b.setAttribute('aria-expanded', String(b.dataset.g === group)));
    }

    function button(text, className, onClick) {
      const b = doc.createElement('button');
      b.type = 'button';
      b.className = className;
      b.textContent = text;
      b.addEventListener('click', onClick);
      return b;
    }

    function refresh() {
      const items = activeItems(root);
      chips.textContent = '';
      items.forEach(it => {
        const b = button(it.text + ' ×', 'fchip', it.clear);
        b.setAttribute('aria-label', '移除條件 ' + it.text);
        chips.appendChild(b);
      });
      if (items.length) chips.appendChild(button('全部清除', 'fchip fchip-clear', () => items.forEach(it => it.clear())));
      buttons.forEach(b => {
        const n = items.filter(it => it.group === b.dataset.g).length;
        let badge = b.querySelector('.fbadge');
        if (!badge) { badge = doc.createElement('span'); badge.className = 'fbadge'; b.appendChild(badge); }
        badge.textContent = n || '';
        badge.hidden = !n;
      });
    }

    buttons.forEach(b => {
      b.setAttribute('aria-expanded', 'false');
      b.addEventListener('click', () => open(b.getAttribute('aria-expanded') === 'true' ? null : b.dataset.g));
    });
    root.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', () => open(null)));
    ['input', 'change', 'click'].forEach(type => root.addEventListener(type, refresh));
    refresh();
    const bar = { open, refresh };
    bars.push(bar);
    return bar;
  }

  const api = { chipText, mount, refresh: () => bars.forEach(b => b.refresh()) };
  global.MKLAB = global.MKLAB || {};
  global.MKLAB.filterBar = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);

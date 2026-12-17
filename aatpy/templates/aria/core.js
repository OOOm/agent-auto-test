// aatpy MIT —— ARIA 语义适配层核心（browser.aria 启用时由 recon / gen 注入）。
// 参考 runtime-aria-patch 2.0.0 的思想，未复制其源码；参考发行包没有上游 LICENSE。
// 只给原本没有 role 的可见控件补 role 与 data-aat-aria-patched="1"；
// 不写 aria-label，不改文字 / class / style / 事件 / 结构；name 取元素现有可访问名。
(function () {
  if (window.__aatAriaPatchVersion === 1) return;
  window.__aatAriaPatchVersion = 1;

  var MARKER = 'data-aat-aria-patched';
  var ROLES = { button: true, listbox: true, option: true };
  var NATIVE = 'a[href], area[href], button, input, select, textarea, option, optgroup, summary, iframe, object, embed, audio[controls], video[controls]';
  var INNER_GUARD = 'a[href],button,input,select,textarea,option,summary,[role],[contenteditable]';
  var ANCESTOR_GUARD = NATIVE + ',[role],[contenteditable]';
  var BTN_TOKEN = /(^|[-_])(btn|button)(?=$|[-_])/i;

  function normalizedName(el) {
    var aria = el.getAttribute('aria-label');
    if (aria && String(aria).replace(/\s+/g, ' ').trim() !== '') return true;
    var text = '';
    try { text = el.innerText || ''; } catch (e) { text = ''; }
    return String(text).replace(/\s+/g, ' ').trim() !== '';
  }

  function eligible(el) {
    try {
      if (!el || !el.isConnected) return false;
      if (!el.getClientRects || el.getClientRects().length === 0) return false;
      if (el.closest && el.closest('[aria-hidden="true"]')) return false;
      var existing = el.getAttribute('role');
      if (existing && existing.trim() !== '') return false;
      if (el.matches && el.matches(NATIVE)) return false;
      if (el.isContentEditable) return false;
      if (el.closest && el.closest('[contenteditable]')) return false;
      return true;
    } catch (e) { return false; }
  }

  function hasBtnClass(el) {
    try {
      var tokens = String(el.getAttribute('class') || '').split(/\s+/);
      for (var i = 0; i < tokens.length; i++) {
        if (tokens[i] && BTN_TOKEN.test(tokens[i])) return true;
      }
    } catch (e) {}
    return false;
  }

  function hasStrongSignal(el) {
    try { if (el.hasAttribute('onclick')) return true; } catch (e) {}
    if (typeof el.onclick === 'function') return true;
    return hasBtnClass(el);
  }

  function hasPointerSignal(el) {
    try { return window.getComputedStyle(el).cursor === 'pointer'; } catch (e) { return false; }
  }

  function mark(el, role) {
    el.setAttribute('role', role);
    el.setAttribute(MARKER, '1');
  }

  function applyExplicit() {
    var cfg = window.__aatAriaConfig;
    var rules = cfg && cfg.rules;
    if (!rules || !rules.length) return;
    for (var i = 0; i < rules.length; i++) {
      try {
        var rule = rules[i];
        if (!rule || typeof rule.selector !== 'string' || !rule.selector) continue;
        if (!ROLES[rule.role]) continue;
        var found = document.querySelectorAll(rule.selector);
        for (var j = 0; j < found.length; j++) {
          try {
            var el = found[j];
            if (!eligible(el)) continue;
            if (rule.role !== 'listbox') {
              if (!normalizedName(el)) continue;
              if (el.querySelector(INNER_GUARD)) continue;
            }
            mark(el, rule.role);
          } catch (e) {}
        }
      } catch (e) {}
    }
  }

  function applyGeneric() {
    var nodes;
    try { nodes = document.querySelectorAll('div, span, li'); } catch (e) { return; }
    for (var i = 0; i < nodes.length; i++) {
      try {
        var el = nodes[i];
        if (!eligible(el)) continue;
        var strong = hasStrongSignal(el);
        var pointer = hasPointerSignal(el);
        if (!strong && !pointer) continue;
        if (!normalizedName(el)) continue;
        if (el.querySelector(INNER_GUARD)) continue;
        var parent = el.parentElement;
        if (parent && parent.closest && parent.closest(ANCESTOR_GUARD)) continue;
        if (!strong && pointer && el.closest && el.closest('table')) continue;
        mark(el, 'button');
      } catch (e) {}
    }
  }

  function scan() {
    try { applyExplicit(); } catch (e) {}
    try { applyGeneric(); } catch (e) {}
  }

  function start() {
    try { scan(); } catch (e) {}
    try {
      if (typeof MutationObserver === 'function' && document.documentElement) {
        var scheduled = false;
        var observer = new MutationObserver(function () {
          if (scheduled) return;
          scheduled = true;
          setTimeout(function () {
            scheduled = false;
            try { scan(); } catch (e) {}
          }, 0);
        });
        observer.observe(document.documentElement, { childList: true, subtree: true });
      }
    } catch (e) {}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
})();

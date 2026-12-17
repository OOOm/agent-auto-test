// aatpy MIT —— GWT 风格 preset（browser.aria.presets 含 "gwt" 时拼在核心之前）。
// 参考 runtime-aria-patch 2.0.0 的思想，未复制其源码；参考发行包没有上游 LICENSE。
// 只写 window.__aatAriaConfig.rules（追加，可与其它 preset 叠加）；不碰 DOM。
(function () {
  var cfg = window.__aatAriaConfig || (window.__aatAriaConfig = {});
  var rules = Array.isArray(cfg.rules) ? cfg.rules : (cfg.rules = []);
  rules.push(
    { selector: ".gwt-FilterPopupPanel", role: "listbox" },
    { selector: ".gwt-FilterPopupPanel .gwt-Label", role: "option" },
    { selector: ".gwt-StackPanelItem", role: "button" }
  );
})();

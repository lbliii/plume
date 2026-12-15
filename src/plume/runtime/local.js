// State belongs to a mounted template. Swapping its children keeps the values,
// replacing its root starts fresh. Never interpret a value as markup or code.
(() => {
  "use strict";
  const scope = "[data-plume-local]";
  const mounted = new WeakMap();
  function paint(root, values, trigger) {
    for (const node of root.querySelectorAll("[data-plume-text],[data-plume-show],[data-plume-pressed],[data-plume-expanded]")) {
      if (node.closest(scope) !== root) continue;
      const {plumeText: text, plumeShow: show, plumePressed: pressed, plumeExpanded: expanded} = node.dataset;
      if (text && Object.hasOwn(values, text) && node.textContent !== String(values[text])) {
        node.textContent = String(values[text]);
      }
      if (show && Object.hasOwn(values, show)) {
        const motion = window.PlumeMotion;
        if (typeof motion?.show === "function" && node.hasAttribute("data-plume-motion") && (trigger || !node.hidden)) {
          motion.show(node, values[show], trigger);
        } else node.hidden = !values[show];
      }
      if (expanded && Object.hasOwn(values, expanded)) node.setAttribute("aria-expanded", String(values[expanded]));
      if (pressed && Object.hasOwn(values, pressed)) node.setAttribute("aria-pressed", String(values[pressed]));
    }
  }
  function mount(root) {
    if (!root || !root.isConnected) return;
    let state = mounted.get(root);
    if (!state) {
      try { state = JSON.parse(root.dataset.plumeLocal); } catch { return; }
      if (!Array.isArray(state) || !Array.isArray(state[1]) || !state[0]) return;
      mounted.set(root, state);
    }
    paint(root, state[0]);
  }
  function handle(event) {
    const root = event.target.closest?.(scope);
    if (!root) return;
    if (!mounted.has(root)) mount(root);
    if (!mounted.has(root)) return;
    const [values, actions] = mounted.get(root);
    for (let el = event.target; el && el !== root; el = el.parentElement) {
      const action = actions.find(a => a[0] === el.id && a[1] === event.type);
      if (!action) continue;
      const key = action[2];
      if (event.type === "submit" || event.type === "click") event.preventDefault();
      values[key] = action.length === 4 ? action[3] : !values[key];
      paint(root, values, el);
      el.dispatchEvent(new CustomEvent("plume:state", {bubbles:true, detail:{name:key, value:values[key]}}));
      return;
    }
  }
  for (const type of ["click","submit","input","change"]) document.addEventListener(type, handle);
  document.querySelectorAll(scope).forEach(mount);
  new MutationObserver(records => {
    const roots = new Set();
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (node.nodeType !== 1) continue;
        roots.add(node.closest(scope));
        node.querySelectorAll(scope).forEach(r => roots.add(r));
      }
    }
    roots.forEach(mount);
  }).observe(document.documentElement, {subtree:true, childList:true});
})();

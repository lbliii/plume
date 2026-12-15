/* FLIP for flat, keyed wrappers in a stable layout scope. CSS owns the final geometry. */
(() => {
  "use strict";
  const motion = window.PlumeMotion;
  if (!motion || motion.layout) return;
  const selector = "[data-plume-layout]";
  const keyed = "[data-plume-key]";
  const scopes = new Map();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const fields = ["x","y","width","height"];
  const same = (a,b) => fields.every(k => Math.abs(a[k]-b[k]) < .05);
  const ratio = (size,layout) => !layout || Math.round(size) === layout ? 1 : size/layout;

  function mount(root) {
    if (scopes.has(root)) return scopes.get(root);
    let rows = new Map();
    const active = new Map();
    const resize = window.ResizeObserver && new ResizeObserver(update);
    const changes = new MutationObserver(records => {
      if (records.some(r => r.type === "attributes" ||
          [...r.addedNodes,...r.removedNodes].some(n => n.nodeType === 1))) update();
    });
    function cancel(el) {
      const run = active.get(el);
      if (run) {
        active.delete(el);
        run.animation.onfinish = run.animation.oncancel = null;
        run.animation.cancel();
      }
    }
    function stop() {
      for (const el of active.keys()) cancel(el);
    }
    function measure() {
      const result = new Map(), seen = new Set();
      const host = root.getBoundingClientRect();
      const sx = ratio(host.width,root.offsetWidth), sy = ratio(host.height,root.offsetHeight);
      if (!sx || !sy) return result;
      const left = host.left/sx-root.scrollLeft, top = host.top/sy-root.scrollTop;
      for (const el of root.querySelectorAll(keyed)) {
        const key = el.dataset.plumeKey.trim();
        if (!key || key.length > 128 || !(el instanceof HTMLElement) ||
            el.parentElement.closest(selector+", "+keyed+", [data-plume-group]") !== root ||
            el.matches(selector+", [data-plume-track]")) continue;
        if (seen.has(key)) { result.delete(key); continue; }
        seen.add(key);
        const style = getComputedStyle(el);
        if (style.display === "inline" || style.scale !== "none" || style.rotate !== "none" ||
            style.translate !== "none" || el.closest('[data-plume-motion="none"]')) continue;
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        const box = {x:rect.x/sx-left, y:rect.y/sy-top, width:rect.width/sx, height:rect.height/sy};
        // Undo only our current delta. A ResizeObserver notification about an
        // already measured layout must not restart or lengthen a running move.
        if (style.transform !== "none") {
          if (!active.has(el)) continue;
          const matrix = new DOMMatrixReadOnly(style.transform);
          if (!(matrix.a > 0 && matrix.d > 0)) continue;
          box.x -= matrix.e;
          box.y -= matrix.f;
          box.width /= matrix.a;
          box.height /= matrix.d;
        }
        result.set(key, {el,box});
      }
      return result;
    }
    function update() {
      if (!root.isConnected || !root.matches(selector) || !scopes.has(root)) return;
      const next = measure();
      const moves = [];
      for (const [key,prev] of rows) {
        const curr = next.get(key);
        if (prev.el !== curr?.el) resize?.unobserve(prev.el);
        if (prev.el === curr?.el && same(prev.box,curr.box)) continue;
        const run = active.get(prev.el);
        // Read the previous visual box even when a swap detached the old node.
        const from = {...prev.box};
        if (run) {
          const t = run.animation.effect.getComputedTiming().progress ?? 1;
          for (const k of fields) from[k] += (run.from[k]-from[k])*(1-t);
        }
        if (curr && !same(from,curr.box)) moves.push({from,...curr});
      }
      for (const [key,prev] of rows) {
        const curr = next.get(key);
        if (prev.el !== curr?.el || !same(prev.box,curr.box)) cancel(prev.el);
      }
      for (const [key,{el}] of next) if (rows.get(key)?.el !== el) resize?.observe(el);
      rows = next;
      if (!motion.canMove(root)) { stop(); return; }
      for (const {el,from,box} of moves) {
        const translate = "translate("+(from.x-box.x)+"px,"+(from.y-box.y)+"px)";
        const scale = "scale("+from.width/box.width+","+from.height/box.height+")";
        const animation = el.animate([
          {transformOrigin:"0 0",transform:translate+" "+scale},
          {transformOrigin:"0 0",transform:"translate(0px,0px) scale(1,1)"}
        ], {duration:460,easing:"cubic-bezier(.22,.68,.22,1)",fill:"both"});
        active.set(el,{animation,from});
        animation.onfinish = animation.oncancel = () => {
          if (active.get(el)?.animation === animation) cancel(el);
        };
      }
    }
    const scope = {update,stop,destroy() {
      changes.disconnect();
      resize?.disconnect();
      stop();
      scopes.delete(root);
    }};
    scopes.set(root,scope);
    rows = measure();
    resize?.observe(root);
    for (const {el} of rows.values()) resize?.observe(el);
    changes.observe(root,{subtree:true,childList:true,attributes:true,
      attributeFilter:["class","style","hidden","open","aria-pressed","data-plume-key","data-plume-motion","data-plume-layout","data-plume-group"]});
    return scope;
  }

  motion.layout = (root, change) => {
    if (!root?.matches(selector) || !root.isConnected) return change();
    const scope = mount(root);
    scope.update();
    try { return change(); }
    finally { scope.update(); }
  };
  function scan(node) {
    if (!node.isConnected) return;
    if (node.matches?.(selector)) mount(node);
    for (const root of node.querySelectorAll(selector)) mount(root);
  }
  function quiet() {
    for (const scope of scopes.values()) scope.stop();
  }
  reduced.addEventListener("change", () => { if (reduced.matches) quiet(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) quiet(); });
  window.addEventListener("pagehide",quiet);
  new MutationObserver(records => {
    for (const [root,scope] of scopes) {
      if (!root.isConnected || !root.matches(selector)) scope.destroy();
    }
    for (const record of records) {
      const node = record.target;
      if (record.attributeName === "data-plume-layout") {
        if (node.isConnected && node.matches(selector)) mount(node);
      } else if (record.attributeName === "data-plume-motion") {
        // A parent outside the scope can opt its entire subtree in or out.
        for (const [root,scope] of scopes) {
          if (node !== root && node.contains(root)) scope.update();
        }
      } else {
        for (const child of record.addedNodes) if (child.nodeType === 1) scan(child);
      }
    }
  }).observe(document.documentElement,{childList:true,subtree:true,attributes:true,
    attributeFilter:["data-plume-layout","data-plume-motion"]});
  scan(document);
})();

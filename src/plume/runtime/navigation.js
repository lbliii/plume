/* Use the host's existing swap, never start a second View Transition. */
(() => {
  "use strict";
  if (!window.PlumeMotion || window.PlumeMotion.navigation) return;
  const d = document, {canMove} = window.PlumeMotion;
  window.PlumeMotion.navigation = true;
  const nav = '[data-plume-navigation="fade"]';
  function nameArt() {
    const keys = new Map();
    for (const el of d.querySelectorAll(nav+" [data-plume-share]")) {
      el.style.viewTransitionName = "none";
      if (!canMove(el) || !el.dataset.plumeKey?.trim() || Array.from(el.dataset.plumeKey.trim()).length > 128) continue;
      const key = JSON.stringify([el.dataset.plumeShare,el.dataset.plumeKey.trim()]);
      keys.set(key,keys.has(key) ? null : el);
    }
    for (const [key,el] of keys) if (el) {
      el.style.viewTransitionName = "plume-" + Array.from(key,c=>c.codePointAt(0).toString(16)).join("-");
      el.style.setProperty("view-transition-class","plume-art");
    }
  }
  function slot(target) {
    for (const el of d.querySelectorAll(".plume-slot")) {
      el.style.viewTransitionName = el === target ? "plume-content" : "none";
    }
  }
  function navigation(source, target) {
    const link = source?.closest("a[href]");
    if (!link?.closest(nav) || !canMove(link) || !target?.matches?.(".plume-slot") ||
        !canMove(target) || target.closest(nav) !== link.closest(nav) || !d.startViewTransition || link.origin !== location.origin ||
        link.matches("[hx-get],[hx-post],[hx-put],[hx-delete],[hx-patch]")) return false;
    slot(target);
    nameArt();
    return true;
  }
  d.addEventListener("htmx:before:swap", e => {
    if (e.detail.ctx?.request?.headers?.["HX-Boosted"] !== "true") return;
    for (const task of e.detail.tasks || []) {
      if (task.type === "main" && navigation(task.sourceElement,task.target)) task.swapSpec.transition = true;
    }
  });
  d.addEventListener("htmx:beforeSwap", e => {
    const {target, shouldSwap, requestConfig} = e.detail;
    if (shouldSwap && requestConfig?.boosted && navigation(requestConfig.elt,target)) {
      e.detail.swapOverride = "innerHTML transition:true show:window:top";
    }
  });
  function restore() {
    slot(d.querySelector(nav+" .plume-slot"));
    nameArt();
  }
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded",restore,{once:true});
  else restore();
  matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change",restore);
  window.addEventListener("pageshow",restore);
  d.addEventListener("htmx:historyRestore",restore);
  new MutationObserver(records => {
    if (records.some(r => r.target.matches?.("body,html"))) restore();
    else if (records.some(r => r.target.matches?.(".plume-slot"))) nameArt();
  }).observe(d.documentElement,{childList:true,subtree:true});
})();

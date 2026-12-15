/* Plume Motion. The DOM owner commits once. Only a mounted disclosure can
   postpone hidden, and it stops accepting input as soon as it closes. */
(() => {
  "use strict";
  if (window.PlumeMotion?.canMove) return;
  const d = document, reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const off = '[data-plume-motion="none"]';
  const marked = "[data-plume-motion]";
  const presence = new Set(["fade", "rise", "scale", "panel-start", "panel-end", "arrive"]);
  const runs = new Map(), lastLive = new WeakMap();
  const canMove = el => !reduced.matches && !d.hidden && el.isConnected && el.animate && !el.closest(off);
  const all = (root, selector) => [
    ...(root.matches?.(selector) ? [root] : []), ...root.querySelectorAll(selector)
  ];
  function duration(style, name, fallback) {
    const raw = style.getPropertyValue("--plume-duration-" + name).trim();
    if (!/^(?:\d*\.)?\d+m?s$/.test(raw)) return fallback;
    return Math.min(2000, parseFloat(raw) * (raw.endsWith("ms") ? 1 : 1000));
  }

  function end(el) {
    const run = runs.get(el);
    if (!run) return;
    runs.delete(el);
    run.animation.cancel();
    run.settle?.();
  }

  function play(el, frames, options, settle) {
    end(el);
    if (!canMove(el) || !options.duration) { settle?.(); return; }
    let animation;
    try {
      animation = el.animate(frames, {fill:"both", ...options});
    } catch (err) {
      console.warn("Plume motion skipped", err);
      settle?.();
      return;
    }
    const run = {animation, settle};
    runs.set(el, run);
    animation.oncancel = animation.onfinish = () => {
      if (runs.get(el) === run && ["finished","idle"].includes(animation.playState)) end(el);
    };
    return run;
  }

  // Copy values, not the live CSSStyleDeclaration. Canceling our old effect
  // changes computed style immediately, even within a single frame.
  function pose(el) {
    const animation = runs.get(el)?.animation;
    if (!animation || !["running","paused"].includes(animation.playState)) return;
    const style = getComputedStyle(el);
    return {opacity:style.opacity, translate:style.translate, scale:style.scale};
  }

  function appear(el, delay = 0, settle, closing = false) {
    const kind = el.dataset.plumeMotion;
    const style = getComputedStyle(el);
    const panel = kind.startsWith("panel-");
    const ms = panel ? duration(style, "panel", 260) : duration(style, "fade", 160);
    const easing = style.getPropertyValue("--plume-ease-enter").trim() || "cubic-bezier(.2,.75,.2,1)";
    // A replay can change recipes mid-flight. Start at the displayed pose,
    // then let the browser resolve the other endpoint from the underlying CSS.
    const start = {opacity:0};
    if (panel || ["rise","arrive","reveal"].includes(kind)) {
      start.translate = (style.getPropertyValue("--plume-x").trim() || "0px") + " " +
        (style.getPropertyValue("--plume-y").trim() || "0px");
    }
    if (kind === "scale") start.scale = ".94";
    return play(el, [pose(el) ?? start,{}], {duration:ms, delay, easing, direction:closing ? "reverse" : "normal"}, settle);
  }

  function enter(el, delay = 0) {
    // Only show() may interrupt a disclosure and take over its settle callback.
    if (runs.get(el)?.visible !== undefined || !canMove(el) || el.matches(":focus-within") ||
        el.closest('[hidden],[inert],[x-show]') || !el.getClientRects().length) return;
    const kind = el.dataset.plumeMotion;
    if (presence.has(kind)) {
      const run = appear(el, delay);
      // An initially open disclosure may be closed before its first paint
      // completes. Let show() reverse that same entrance.
      if (run && el.hasAttribute("data-plume-show")) {
        Object.assign(run, {visible:true, inert:el.inert});
      }
    } else if (kind === "reveal" && !revealed.has(el)) observer?.observe(el);
    else if (kind === "confirm") {
      play(el, [pose(el) ?? {}, {scale:".95",composite:"add"}, {scale:"1.04",composite:"add"}, {}],
        {duration:270,delay});
    } else if (["pulse","blink","pending"].includes(kind)) {
      const start = pose(el) ?? {};
      end(el);
      const base = {opacity:getComputedStyle(el).opacity};
      const dim = {opacity:Number(base.opacity) * (kind === "blink" ? .2 : .55)};
      // Only the first beat starts from the interrupted frame.
      play(el, [start,dim,base,dim,base,dim,{}], {duration:2700,delay});
    }
  }
  const revealed = new WeakSet();
  const observer = window.IntersectionObserver && new IntersectionObserver(entries => {
    for (const entry of entries) if (entry.isIntersecting) {
      observer.unobserve(entry.target);
      if (canMove(entry.target) && !entry.target.matches(":focus-within")) {
        revealed.add(entry.target);
        appear(entry.target);
      }
    }
  });

  function entrants(nodes) {
    const counts = new Map();
    for (const node of nodes) {
      if (node.nodeType !== 1) continue;
      for (const el of all(node, marked)) {
        const parent = el.parentElement;
        const cascade = parent?.dataset.plumeGroup === "cascade";
        const ancestor = parent?.closest(marked);
        if (el.dataset.plumeMotion !== "reveal" && !cascade && ancestor && node.contains(ancestor) && presence.has(ancestor.dataset.plumeMotion)) continue;
        const i = counts.get(parent) || 0;
        enter(el, cascade ? Math.min(i,4)*35 : 0);
        counts.set(parent,i+1);
      }
    }
  }

  function show(el, visible, trigger) {
    const active = runs.get(el);
    if (active && active.visible === visible) return;
    if (active?.visible === undefined && el.hidden === !visible) return;
    if (!visible && (el.contains(d.activeElement) || el.contains(trigger))) {
      const control = Array.from(el.closest("[data-plume-local]").querySelectorAll("[aria-controls]"))
        .find(c => c.getAttribute("aria-controls") === el.id && !el.contains(c));
      const destination = control || (el.contains(trigger) ? null : trigger);
      destination?.focus({preventScroll:true});
    }
    const original = active?.inert ?? el.inert;
    const settle = () => {
      el.hidden = !visible;
      el.inert = original;
      // Keep children moving until the parent is actually hidden. Ending a
      // delayed cascade when closing begins would flash every row at once.
      if (!visible) {
        for (const child of runs.keys()) if (child !== el && el.contains(child)) end(child);
      }
    };
    if (!presence.has(el.dataset.plumeMotion) || !canMove(el)) {
      end(el);
      settle();
      if (visible) enter(el);
      return;
    }
    if (active?.visible !== undefined) {
      active.visible = visible;
      active.settle = settle;
      el.inert = !visible || original;
      active.animation.reverse();
    } else {
      end(el);
      el.hidden = false;
      el.inert = !visible || original;
      const run = appear(el, 0, settle, !visible);
      if (run) Object.assign(run, {visible, inert:original});
      if (visible && run) entrants(Array.from(el.children));
    }
  }

  // Position changes are measured in two batches, with the real swap in between.
  function positions(root, old) {
    if (root.children.length > 24) return null;
    const map = new Map();
    for (const el of root.children) {
      const key = el.dataset.plumeKey?.trim();
      if (!key || map.has(key)) return null;
      const box = el.getBoundingClientRect();
      const row = {el, box};
      if (!old) row.pose = pose(el);
      else {
        // Compare the pivot, not the moving corner of a partially scaled row.
        const prev = old.get(key);
        if (prev?.pose && prev.pose.scale !== "none" && el.offsetWidth && el.offsetHeight) {
          const [ox,oy] = getComputedStyle(el).transformOrigin.split(" ").map(parseFloat);
          row.dx = (prev.box.width-box.width) * ox/el.offsetWidth;
          row.dy = (prev.box.height-box.height) * oy/el.offsetHeight;
        }
      }
      map.set(key, row);
    }
    return map;
  }
  function before(root, live = false) {
    if (!root || !canMove(root)) return;
    if (live) {
      const now = performance.now(), previous = lastLive.get(root);
      lastLive.set(root, now);
      if (now - previous < 80) {
        for (const [el, run] of runs) if (run.visible === undefined && root.contains(el)) end(el);
        return;
      }
    }
    if (root.dataset.plumeGroup !== "reorder") {
      const last = root.lastElementChild;
      return nodes => {
        if (nodes) { entrants(nodes); return; }
        const added = [];
        let child = last?.parentElement === root ? last.nextElementSibling : root.firstElementChild;
        for (; child; child = child.nextElementSibling) {
          if (added.length === 24) return;
          added.push(child);
        }
        entrants(added);
      };
    }
    const old = positions(root);
    if (!old) return;
    return () => {
      for (const child of root.children) if (runs.get(child)?.visible === undefined) end(child);
      const next = positions(root, old);
      if (!next) return;
      // Rects are viewport pixels. Translate is in local CSS pixels, and is
      // additive so a row keeps its existing offset throughout the move.
      const rect = root.getBoundingClientRect();
      const ratio = (size, layout) => !layout || Math.round(size) === layout ? 1 : size/layout;
      const sx = ratio(rect.width, root.offsetWidth), sy = ratio(rect.height, root.offsetHeight);
      if (!sx || !sy) return;
      for (const [key, {el, box, dx=0, dy=0}] of next) {
        const prev = old.get(key);
        if (!prev) { entrants([el]); continue; }
        const x = (prev.box.x-box.x+dx)/sx, y = (prev.box.y-box.y+dy)/sy;
        if (runs.has(el) || (!x && !y && !prev.pose)) continue;
        // A shuffle can interrupt a staggered entrance. Only the position
        // delta is additive. Carry opacity and scale across the swap.
        const frames = [{offset:0, translate:x+"px "+y+"px", composite:"add"}, {}];
        if (prev.pose) {
          const {opacity, scale} = prev.pose;
          frames.unshift({offset:0, opacity, scale});
        }
        play(el, frames, {duration:260,easing:"cubic-bezier(.2,.75,.2,1)"});
      }
    };
  }

  const scenes = new Map(), mounted = new Map();
  function mount(root) {
    for (const el of all(root, "[data-plume-scene]")) {
      const scene = scenes.get(el.dataset.plumeScene);
      if (!scene || mounted.has(el) || !canMove(el)) continue;
      const controller = new AbortController();
      mounted.set(el,controller);
      const signal = controller.signal;
      const animations = new Set();
      signal.addEventListener("abort", () => { for (const a of animations) a.cancel(); }, {once:true});
      const animate = (target,frames,options = {}) => {
        if (signal.aborted || !el.contains(target) || !canMove(target)) return;
        const a = target.animate(frames,options);
        animations.add(a);
        const release = () => animations.delete(a);
        a.addEventListener("cancel",release,{once:true});
        a.addEventListener("remove",release,{once:true});
        if (!["forwards","both"].includes(options.fill)) a.addEventListener("finish",release,{once:true});
        return a;
      };
      try {
        const cleanup = scene({root:el, signal, animate});
        if (typeof cleanup === "function") signal.addEventListener("abort",cleanup,{once:true});
      } catch (err) { controller.abort(); mounted.delete(el); console.error("Plume scene", err); }
    }
  }
  function register(name, scene) {
    if (scenes.has(name) || typeof scene !== "function") throw new TypeError("Invalid or duplicate Plume scene");
    scenes.set(name,scene);
    mount(d);
  }
  function cleanup(force) {
    for (const el of runs.keys()) if (force || !el.isConnected) end(el);
    for (const [el,ctl] of mounted) if (force || !el.isConnected) { ctl.abort(); mounted.delete(el); }
    if (force) observer?.disconnect();
  }

  function observeReveals(root) {
    for (const el of all(root, '[data-plume-motion="reveal"]')) enter(el);
  }
  function resume() {
    mount(d);
    observeReveals(d);
  }

  const refresh = new WeakMap();
  function prepare(request, target) {
    if (target.matches('[id^="plume-region-"]')) refresh.set(request,before(target));
    if (target.matches(".plume-slot")) refresh.set(request, () => {
      // Keep captured artwork still while a navigation snapshot is being taken.
      if (target.closest('[data-plume-navigation="fade"]') && d.startViewTransition) observeReveals(target);
      else entrants(Array.from(target.children));
    });
  }
  // A region refresh is a local update even when navigation transitions are disabled.
  d.addEventListener("htmx:before:swap", e => {
    for (const task of e.detail.tasks || []) {
      const target = task.target;
      if (task.type !== "main" || !target?.matches) continue;
      prepare(e.detail.ctx, target);
    }
  });
  d.addEventListener("htmx:after:swap", e => {
    refresh.get(e.detail.ctx)?.();
    refresh.delete(e.detail.ctx);
  });
  // Native htmx 2 supplies the request and one target.
  d.addEventListener("htmx:beforeSwap", e => {
    const {target, shouldSwap, xhr} = e.detail;
    if (!target || !shouldSwap || e.detail.ctx) return;
    if (xhr) prepare(xhr, target);
  });
  d.addEventListener("htmx:afterSwap", e => {
    refresh.get(e.detail.xhr)?.();
    refresh.delete(e.detail.xhr);
  });

  function start() {
    entrants([d.body]);
    mount(d);
    new MutationObserver(records => {
      let removed = false;
      for (const r of records) {
        for (const n of r.removedNodes) if (n.nodeType === 1 && !n.isConnected) {
          removed = true;
          for (const el of all(n,'[data-plume-motion="reveal"]')) observer?.unobserve(el);
        }
        for (const n of r.addedNodes) if (n.nodeType === 1 && scenes.size) mount(n);
      }
      if (removed) cleanup(false);
    }).observe(d.documentElement,{childList:true,subtree:true});
  }
  window.PlumeMotion = {show, beforeSwap:before, register, enter, canMove};
  reduced.addEventListener("change", () => { cleanup(true); resume(); });
  window.addEventListener("pagehide", () => cleanup(true));
  window.addEventListener("pageshow", e => { if (e.persisted) resume(); });
  d.addEventListener("visibilitychange", () => { if (d.hidden) cleanup(true); else resume(); });
  d.addEventListener("focusin", e => {
    for (const [el,run] of runs) if (run.visible !== false && el.contains(e.target)) end(el);
  });
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded", start, {once:true});
  else start();
})();

/* Plume client runtime. Base: regions, swap, request, events, init hooks, plugins.
   Modules call the base and never patch it. Spec: docs/design/form-submissions.md */
(() => {
  "use strict";
  if (window.Plume && window.Plume.version) return; /* keep.js may create window.Plume first; extend it */
  const d = document;
  const inits = [];
  const plugins = new Map();

  function emit(el, type, detail, cancelable = false) {
    const target = el && el.isConnected ? el : d;
    return target.dispatchEvent(new CustomEvent("plume:" + type, { bubbles: true, cancelable, detail }));
  }

  function region(name) {
    const walk = d.createTreeWalker(d.documentElement, NodeFilter.SHOW_COMMENT);
    let start = null;
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const v = n.nodeValue.trim();
      if (!start && v === "plume:" + name) start = n;
      else if (start && v === "/plume:" + name) return { start, end: n };
    }
    return null;
  }

  function runInits(root) {
    for (const fn of inits) {
      try { fn(root); } catch (err) { console.error("plume init", err); }
    }
  }

  function swap(name, html, mode = "outerHTML") {
    const r = region(name);
    if (!r) { emit(d, "error", { kind: "missing-region", region: name }); return false; }
    if (!emit(r.start.parentNode, "before-swap", { region: name, html, mode }, true)) return false;
    const tpl = d.createElement("template");
    tpl.innerHTML = html; // template content is inert: scripts in a fragment never run
    const nodes = [...tpl.content.childNodes];
    const after = mode !== "none" && window.PlumeMotion?.beforeSwap?.(r.start.parentElement);
    const clear = () => { while (r.start.nextSibling && r.start.nextSibling !== r.end) r.start.nextSibling.remove(); };
    switch (mode) {
      case "none": return true;
      case "delete": clear(); break;
      case "textContent": clear(); r.end.before(d.createTextNode(html)); break;
      case "beforebegin": r.start.before(tpl.content); break;
      case "afterbegin": r.start.after(tpl.content); break;
      case "beforeend": r.end.before(tpl.content); break;
      case "afterend": r.end.after(tpl.content); break;
      default: clear(); r.end.before(tpl.content); // outerHTML and innerHTML replace the block
    }
    for (const n of nodes) if (n.nodeType === 1) runInits(n);
    if (after) after(nodes);
    emit(r.start.parentNode, "after-swap", { region: name, nodes });
    return true;
  }

  function request(url, init = {}) {
    const headers = new Headers(init.headers || {});
    headers.set("X-Plume", "1");
    headers.set("X-Plume-Page", location.pathname);
    if (!headers.has("Accept")) headers.set("Accept", "text/html");
    const meta = d.querySelector('meta[name="csrf-token"]');
    if (meta && !headers.has("X-CSRF-Token")) headers.set("X-CSRF-Token", meta.content);
    return fetch(url, { method: "POST", credentials: "same-origin", ...init, headers });
  }

  function on(type, selector, handler) {
    const fn = (e) => {
      const el = e.target && e.target.closest ? e.target.closest(selector) : null;
      if (el) handler(e, el);
    };
    d.addEventListener(type, fn, true); // capture: runs before element listeners such as htmx boost
    return () => d.removeEventListener(type, fn, true);
  }

  function sameOrigin(url) {
    try { return new URL(url, location.href).origin === location.origin; } catch { return false; }
  }

  const Plume = {
    version: "0.2.0.dev0",
    region, swap, request, on, emit,
    init(fn) { inits.push(fn); if (d.readyState !== "loading") fn(d.body); },
    use(name, plugin) {
      if (!plugins.has(name)) plugins.set(name, plugin(Plume) ?? true);
      return plugins.get(name);
    },
    navigate(url) { if (sameOrigin(url)) location.assign(url); },
  };
  window.Plume = Object.assign(window.Plume || {}, Plume);

  const start = () => { runInits(d.body); emit(d, "init", { version: Plume.version }); };
  if (d.readyState === "loading") d.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
  d.addEventListener("htmx:afterSettle", (e) => {
    const root = e.detail && e.detail.target;
    if (root) runInits(root);
    emit(d, "navigated", { url: location.pathname });
  });

  /* ---- post module: forms and buttons that send, approve or archive ---- */
  Plume.use("post", (P) => {
    const MESSAGES = { error: "Something went wrong. Try again.", offline: "You're offline. Nothing was sent." };

    function setBusy(el, busy) {
      const buttons = el.tagName === "FORM" ? el.querySelectorAll("button, input[type=submit]") : [el];
      if (busy) {
        el.setAttribute("data-plume-busy", "");
        el.setAttribute("aria-busy", "true");
        for (const b of buttons) if (!b.disabled) { b.disabled = true; b.setAttribute("data-plume-disabled", ""); }
      } else {
        el.removeAttribute("data-plume-busy");
        el.removeAttribute("aria-busy");
        for (const b of buttons) if (b.hasAttribute("data-plume-disabled")) { b.disabled = false; b.removeAttribute("data-plume-disabled"); }
      }
    }

    function report(el, kind, status) {
      el.setAttribute("data-plume-state", kind);
      const slot = el.querySelector && el.querySelector("[data-plume-error]") || (el.form && el.form.querySelector("[data-plume-error]"));
      if (slot) slot.textContent = MESSAGES[kind] || "";
      P.emit(el, "error", { kind, status });
    }

    function clearReport(el) {
      const slot = el.querySelector && el.querySelector("[data-plume-error]");
      if (slot) slot.textContent = "";
    }

    /* HX-Trigger on a reply: "name", "a,b" or {"name": detail}. The events fire on the body, so a hidden
       htmx refresher with hx-trigger="name from:body" (partial-refresh regions) runs. */
    function fireTriggers(raw, el) {
      let events = {};
      try {
        const v = JSON.parse(raw);
        events = v && typeof v === "object" ? v : { [String(v)]: null };
      } catch {
        for (const n of raw.split(",")) if (n.trim()) events[n.trim()] = null;
      }
      const at = el && el.isConnected ? el : d.body;
      for (const [name, detail] of Object.entries(events)) at.dispatchEvent(new CustomEvent(name, { bubbles: true, detail }));
    }

    /* Typing triggers (input, change) are latest-wins: a new send aborts the one in flight and only the
       newest reply is swapped. Submits and clicks stay one at a time (a double submit is ignored). */
    const newest = new WeakMap();

    async function send(el, form, submitter, latest = false) {
      if (!latest && el.hasAttribute("data-plume-busy")) return; // double submit: ignore while in flight
      const url = el.getAttribute("data-plume-path");
      const target = el.getAttribute("data-plume-target");
      const mode = el.getAttribute("data-plume-swap") || "outerHTML";
      let data;
      try { data = form ? new FormData(form, submitter || undefined) : new FormData(); }
      catch { data = new FormData(form); }
      if (!form && el.name) data.append(el.name, el.value);
      const multipart = form && (form.enctype || "").toLowerCase() === "multipart/form-data";
      const body = multipart ? data : new URLSearchParams(data);
      if (!P.emit(el, "before-request", { url, body: data }, true)) return;
      let ctl = null;
      if (latest) {
        const prev = newest.get(el);
        if (prev) prev.abort();
        ctl = new AbortController();
        newest.set(el, ctl);
      }
      const superseded = () => !!ctl && newest.get(el) !== ctl;
      const commit = !latest && form && el === form && window.Plume.keep?.pending?.(form);
      setBusy(el, true);
      try {
        let res;
        try {
          res = await P.request(url, { body, headers: { "X-Plume-Target": target || "" }, ...(ctl ? { signal: ctl.signal } : {}) });
        } catch (err) {
          if (superseded() || (ctl && ctl.signal.aborted)) return;
          report(el, "offline");
          return;
        }
        if (superseded()) return;
        P.emit(el, "after-request", { url, status: res.status });
        const resetAllowed = !commit || !(res.ok || res.redirected) || commit();
        if (res.redirected) { P.navigate(res.url); return; }
        const go = res.headers.get("X-Plume-Redirect");
        if (go) { P.navigate(go); return; }
        if (res.ok || res.status === 422) {
          let html;
          try { html = await res.text(); } catch (err) { if (superseded() || (ctl && ctl.signal.aborted)) return; throw err; }
          if (superseded()) return;
          clearReport(el);
          P.swap(res.headers.get("X-Plume-Region") || target, html, mode);
          const trigger = res.headers.get("HX-Trigger");
          if (trigger) fireTriggers(trigger, el);
          el.setAttribute("data-plume-state", res.ok ? "ok" : "invalid");
          if (res.ok && resetAllowed && form && el === form && el.hasAttribute("data-plume-reset")) form.reset();
        } else {
          report(el, "error", res.status);
        }
      } finally {
        if (!superseded()) { if (ctl) newest.delete(el); setBusy(el, false); }
      }
    }

    P.on("submit", "form[data-plume-on=submit]", (e, form) => {
      if (e.target !== form) return;
      e.preventDefault();
      e.stopPropagation();
      send(form, form, e.submitter);
    });
    P.on("click", "[data-plume-on=click]", (e, el) => {
      e.preventDefault();
      e.stopPropagation();
      send(el, el.form || null, el.type === "submit" ? el : null);
    });
    for (const type of ["change", "input"]) {
      P.on(type, "[data-plume-on=" + type + "]", (e, el) => { send(el, el.tagName === "FORM" ? el : el.form || null, null, true); });
    }
    return { send };
  });
})();

/* Plume keep runtime: state that survives partial navigation.
   The server writes the full storage key on each kept element (data-plume-keep).
   Values live in sessionStorage: one tab, gone when the tab closes.
   Entry: {v: version, b: server default when the draft began, x: value, t: saved at ms}.
   Shared API for forms and islands: window.Plume.keep. */
(function () {
  "use strict";
  var P = (window.Plume = window.Plume || {});
  if (P.keep) return;
  var PREFIX = "plume:keep:1:", MAX_ENTRIES = 100, MAX_CHARS = 65536, SENT = "#sent";
  var NEVER = { password: 1, file: 1, hidden: 1, submit: 1, button: 1, reset: 1, image: 1 };
  var store;
  try { store = window.sessionStorage; store.getItem(PREFIX); } catch (e) { store = null; }

  function sensitive(c) {
    var ac = (c.getAttribute("autocomplete") || "").toLowerCase();
    return NEVER[(c.type || "").toLowerCase()] || ac.indexOf("cc-") === 0 || ac === "one-time-code" || ac.indexOf("password") >= 0;
  }
  function controls(el) {
    if (el.tagName !== "FORM") return sensitive(el) ? [] : [el];
    var out = [];
    for (var i = 0; i < el.elements.length; i++) {
      var c = el.elements[i];
      if (c.name && !sensitive(c) && /^(INPUT|TEXTAREA|SELECT)$/.test(c.tagName)) out.push(c);
    }
    return out;
  }
  function read(c, dflt) {
    var t = (c.type || "").toLowerCase();
    if (t === "checkbox" || t === "radio") return dflt ? c.defaultChecked : c.checked;
    if (c.tagName === "SELECT") {
      var v = [];
      for (var i = 0; i < c.options.length; i++) if (dflt ? c.options[i].defaultSelected : c.options[i].selected) v.push(c.options[i].value);
      return c.multiple ? v : (v[0] === undefined ? (dflt && c.options[0] ? c.options[0].value : null) : v[0]);
    }
    return dflt ? c.defaultValue : c.value;
  }
  function write(c, val) {
    var t = (c.type || "").toLowerCase();
    if (t === "checkbox" || t === "radio") { if (typeof val !== "boolean") return false; c.checked = val; return true; }
    if (c.tagName === "SELECT") {
      var want = c.multiple ? val : [val], ok = Array.isArray(want);
      if (!ok) return false;
      var have = {};
      for (var i = 0; i < c.options.length; i++) have[c.options[i].value] = 1;
      for (var j = 0; j < want.length; j++) if (!have[want[j]]) return false; /* option gone: schema changed */
      for (var k = 0; k < c.options.length; k++) c.options[k].selected = want.indexOf(c.options[k].value) >= 0;
      return true;
    }
    if (typeof val !== "string") return false;
    c.value = val; return true;
  }
  function snapshot(el, dflt) {
    var cs = controls(el);
    if (el.tagName !== "FORM") return cs.length ? read(cs[0], dflt) : null;
    var o = {};
    for (var i = 0; i < cs.length; i++) {
      var c = cs[i], key = c.name + ((c.type || "").toLowerCase() === "radio" ? "=" + c.value : "");
      o[key] = read(c, dflt);
    }
    return o;
  }
  function apply(el, val) {
    var cs = controls(el);
    if (el.tagName !== "FORM") return cs.length ? write(cs[0], val) : false;
    if (!val || typeof val !== "object") return false;
    var plan = [];
    for (var i = 0; i < cs.length; i++) {
      var c = cs[i], key = c.name + ((c.type || "").toLowerCase() === "radio" ? "=" + c.value : "");
      if (!(key in val)) return false; /* a field was added: schema changed */
      plan.push([c, val[key]]);
    }
    if (Object.keys(val).length !== plan.length) return false; /* a field was removed */
    for (var j = 0; j < plan.length; j++) if (!write(plan[j][0], plan[j][1])) return false;
    return true;
  }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

  function get(key) {
    if (!store) return null;
    try { return JSON.parse(store.getItem(key) || "null"); } catch (e) { return null; }
  }
  function prune() {
    var keys = [];
    for (var i = 0; i < store.length; i++) { var k = store.key(i); if (k && k.indexOf(PREFIX) === 0) keys.push(k); }
    if (keys.length <= MAX_ENTRIES) return;
    keys.sort(function (a, b) { return ((get(a) || {}).t || 0) - ((get(b) || {}).t || 0); });
    for (var j = 0; j < keys.length - MAX_ENTRIES; j++) store.removeItem(keys[j]);
  }
  function put(key, entry) {
    if (!store) return false;
    var text = JSON.stringify(entry);
    if (text.length > MAX_CHARS) { store.removeItem(key); return false; }
    try { store.setItem(key, text); } catch (e) {
      try { prune(); store.setItem(key, text); } catch (e2) { return false; }
    }
    prune();
    return true;
  }
  function remove(key) { if (store) store.removeItem(key); }

  function save(el) {
    var key = el.getAttribute("data-plume-keep");
    if (!key) return;
    var base = snapshot(el, true), val = snapshot(el, false);
    if (same(base, val)) { remove(key); return; }
    put(key, { v: +el.getAttribute("data-plume-keep-v") || 1, b: base, x: val, t: Date.now() });
  }
  function restore(el) {
    var key = el.getAttribute("data-plume-keep");
    if (!key || el._plumeKept) return;
    el._plumeKept = true;
    var e = get(key);
    if (!e) return;
    var age = +el.getAttribute("data-plume-keep-age") || 0;
    var v = +el.getAttribute("data-plume-keep-v") || 1;
    var stale = e.v !== v || (age && Date.now() - e.t > age * 1000) || !same(e.b, snapshot(el, true));
    if (stale || !apply(el, e.x)) { remove(key); el.dispatchEvent(new CustomEvent("plume:keep:dropped", { bubbles: true, detail: { key: key } })); return; }
    var cs = controls(el);
    for (var i = 0; i < cs.length; i++) cs[i].dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new CustomEvent("plume:keep:restored", { bubbles: true, detail: { key: key } }));
  }
  function scan(root) {
    if (!root || !root.querySelectorAll) return;
    if (root.hasAttribute && root.hasAttribute("data-plume-keep")) restore(root);
    var els = root.querySelectorAll("[data-plume-keep]");
    for (var i = 0; i < els.length; i++) restore(els[i]);
  }
  function owner(node) { return node && node.closest ? node.closest("[data-plume-keep]") : null; }
  function kept(form) {
    var out = [];
    if (form.hasAttribute("data-plume-keep")) out.push(form);
    var els = form.querySelectorAll("[data-plume-keep]");
    for (var i = 0; i < els.length; i++) out.push(els[i]);
    return out;
  }
  /* Submit: park the saved value under key#sent. A failed post puts it back (unsend). */
  function send(form) {
    kept(form).forEach(function (el) {
      if (el.getAttribute("data-plume-keep-clear") !== "submit") return;
      var key = el.getAttribute("data-plume-keep"), e = get(key);
      if (e) { put(key + SENT, e); remove(key); }
    });
  }
  /* Plume intercepts submit in capture, so the document submit listener never runs.
     Leave the draft durable until success. A later edit (even on another page) wins. */
  function pending(form) {
    var entries = kept(form).filter(function (el) {
      return el.getAttribute("data-plume-keep-clear") === "submit";
    }).map(function (el) {
      var key = el.getAttribute("data-plume-keep");
      return { el: el, key: key, saved: get(key), value: snapshot(el, false) };
    });
    return function commit() {
      var unchanged = true;
      entries.forEach(function (item) {
        if (same(get(item.key), item.saved) && same(snapshot(item.el, false), item.value)) {
          remove(item.key);
          remove(item.key + SENT);
        } else unchanged = false;
      });
      return unchanged;
    };
  }
  function unsend(form) {
    kept(form).forEach(function (el) {
      var key = el.getAttribute("data-plume-keep"), e = get(key + SENT);
      if (e) { put(key, e); remove(key + SENT); el._plumeKept = false; if (el.isConnected) restore(el); }
    });
  }

  document.addEventListener("input", function (ev) { var el = owner(ev.target); if (el) save(el); }, true);
  document.addEventListener("change", function (ev) { var el = owner(ev.target); if (el) save(el); }, true);
  document.addEventListener("submit", function (ev) { if (ev.target && ev.target.tagName === "FORM") send(ev.target); });
  ["htmx:responseError", "htmx:sendError", "htmx:response:error", "htmx:error"].forEach(function (name) {
    document.addEventListener(name, function (ev) {
      var t = ev.target, f = t && (t.tagName === "FORM" ? t : t.closest && t.closest("form"));
      if (f) unsend(f);
    });
  });
  function start() {
    scan(document);
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) for (var j = 0; j < records[i].addedNodes.length; j++) scan(records[i].addedNodes[j]);
    }).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();

  P.keep = { get: get, put: put, remove: remove, save: save, restore: restore, scan: scan, send: send, pending: pending, unsend: unsend, prefix: PREFIX };
})();

/* Plume live data runtime (v1).
 *
 * Standalone and isolated: it owns window.PlumeLive and nothing else. When the shared
 * Plume runtime exists (window.Plume.use, from the form-submissions work), it also
 * registers itself there as the "live" extension, so the two merge without edits.
 *
 * The server puts a manifest in the page:
 *   <script type="application/json" data-plume-live>{"v":1,"url":"/runs/42","since":7,
 *     "subs":{"status_feed":{"el":"run-status","mode":"replace","keep":null}}}</script>
 * This script reads and removes it, opens one EventSource on the same URL with
 * ?plume-live=1&since=N, and applies "plume" events:
 *   {"m":"replace"|"append","s":"<entry>","html":"..."}  or  {"m":"resync","s":"<entry>"}
 * A rows manifest negotiates ?plume-live=2 for position-based list edits.
 * One stream per page; a new manifest (after a partial swap) replaces the old stream.
 */
(function () {
  "use strict";
  if (window.PlumeLive) return;
  var MAX_BACKOFF = 30000;
  var cur = null;
  var last = null;
  var saved = new Map(); // page url -> { m: manifest, lastId } for streams stopped by navigation, kept so Back can resume them

  function here() { return location.pathname + location.search; }

  function stop() {
    if (!cur) return;
    saved.delete(cur.url);
    Object.values(cur.subs).forEach(function (sub) { delete sub.nodes; });
    saved.set(cur.url, { m: cur.m, lastId: cur.lastId });
    if (saved.size > 64) saved.delete(saved.keys().next().value);
    if (cur.es) cur.es.close();
    clearTimeout(cur.timer);
    cur = null;
  }

  function streamUrl(c) {
    var sep = c.url.indexOf("?") < 0 ? "?" : "&";
    return c.url + sep + (c.m.rows ? "plume-live=2" : "plume-live=1") + "&since=" + encodeURIComponent(c.lastId)
      + "&generation=" + encodeURIComponent(c.generation);
  }

  function trim(el, keep) {
    while (Number.isSafeInteger(keep) && keep > 0 && el.children.length > keep) el.removeChild(el.firstElementChild);
  }

  // A restarted worker has a different sequence space. Recover only the live
  // elements, keeping local drafts and the surrounding page intact.
  function restart(c) {
    fetch(c.url, { headers: { Accept: "text/html" }, credentials: "same-origin", cache: "no-store" })
      .then(function (r) {
        if (!r.ok || r.redirected) throw new Error("Live page unavailable");
        return r.text();
      })
      .then(function (text) {
        if (cur !== c) return;
        var doc = new DOMParser().parseFromString(text, "text/html");
        var node = doc.querySelector("script[data-plume-live]");
        var m = node && JSON.parse(node.textContent);
        if (!m || m.url !== c.url) throw new Error("Missing live page");
        Object.keys(m.subs).forEach(function (name) {
          var sub = m.subs[name];
          var fresh = doc.getElementById(sub.el);
          var el = document.getElementById(sub.el);
          if (fresh && el) { el.innerHTML = fresh.innerHTML; trim(el, sub.keep); }
        });
        start(m, null, c.backoff);
      })
      .catch(function () {
        if (cur === c) retry(c, restart);
      });
  }

  function retry(c, fn) {
    clearTimeout(c.timer);
    var wait = Math.min(MAX_BACKOFF, c.backoff) * (0.5 + Math.random());
    c.backoff = Math.min(MAX_BACKOFF, c.backoff * 2);
    c.timer = setTimeout(function () { if (cur === c) fn(c); }, wait);
  }

  function resync(c, sub) {
    var revision = sub.revision;
    fetch(c.url, { headers: { Accept: "text/html" }, credentials: "same-origin", cache: "no-store", redirect: "error" })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (text) {
        if (cur !== c || revision !== sub.revision) return;
        if (!text) throw new Error("No live snapshot");
        var doc = new DOMParser().parseFromString(text, "text/html");
        var fresh = doc.getElementById(sub.el);
        var el = document.getElementById(sub.el);
        if (!fresh || !el) throw new Error("Missing live element");
        el.innerHTML = fresh.innerHTML;
        trim(el, sub.keep);
      })
      .catch(function () {
        if (cur === c && revision === sub.revision && c.es) apply(c, {m:"restart"});
      });
  }

  // Positions are valid only for this subscription's last full snapshot.
  // External DOM changes invalidate the baseline and require a reconnect.
  function patchRows(el, sub, edits) {
    var nodes = sub.nodes;
    if (!nodes || !Array.isArray(edits) || nodes.length !== el.children.length) return false;
    var changes = [];
    for (var edit of edits) {
      if (!Array.isArray(edit) || typeof edit[1] !== "string") return false;
      if (!Number.isSafeInteger(edit[0]) || edit[0] < 0) return false;
      var old = nodes[edit[0]];
      if (!old || el.children[edit[0]] !== old) return false;
      var fragment = document.createElement("template");
      fragment.innerHTML = edit[1];
      var row = fragment.content.firstElementChild;
      if (fragment.content.children.length !== 1 || row.tagName !== "LI") return false;
      changes.push([edit[0], old, row]);
    }
    for (var [key, previous, next] of changes) {
      previous.replaceWith(next);
      nodes[key] = next;
    }
    return true;
  }

  function apply(c, msg) {
    if (msg.m === "revoked") {
      stop();
      saved.delete(c.url);
      last = null;
      return;
    }
    if (msg.m === "restart") {
      if (c.es) c.es.close();
      c.es = null;
      retry(c, restart);
      return;
    }
    if (!Object.prototype.hasOwnProperty.call(c.subs, msg.s)) return;
    var sub = c.subs[msg.s];
    if (msg.m !== "resync" && msg.m !== "rows" && (typeof msg.html !== "string" ||
        (msg.m !== "replace" && !(msg.m === "append" && sub.mode === "append")))) return;
    sub.revision = (sub.revision || 0) + 1;
    if (msg.m === "resync") { resync(c, sub); return; }
    var el = document.getElementById(sub.el);
    if (!el) return;
    var after = window.PlumeMotion?.beforeSwap?.(el, true);
    if (msg.m === "rows") {
      if (!patchRows(el, sub, msg.edits)) {
        // A local edit or a partial swap invalidated our baseline. The
        // new stream always starts with a private, authorized snapshot.
        if (after) after();
        if (c.es) c.es.close();
        c.es = null;
        retry(c, open);
        return;
      }
    } else if (msg.m === "append") el.insertAdjacentHTML("beforeend", msg.html);
    else {
      el.innerHTML = msg.html;
      sub.nodes = null;
      if (msg.count === el.children.length) {
        sub.nodes = Array.from(el.children);
      }
    }
    trim(el, sub.keep);
    if (after) after();
    el.dispatchEvent(new CustomEvent("plume:live", { bubbles: true, detail: { sub: msg.s, mode: msg.m } }));
  }

  function open(c) {
    clearTimeout(c.timer);
    var es = new EventSource(streamUrl(c), { withCredentials: true });
    c.es = es;
    es.addEventListener("plume", function (e) {
      if (cur !== c || c.es !== es) return;
      var msg;
      try { msg = JSON.parse(e.data); } catch (_) { apply(c, {m:"restart"}); return; }
      if (e.lastEventId && /^\d+$/.test(e.lastEventId)) c.lastId = e.lastEventId;
      if (msg && msg.m !== "restart") c.backoff = 1000;
      if (msg && msg.m !== "hello") apply(c, msg);
    });
    es.onerror = function () {
      // While CONNECTING the browser retries by itself (with Last-Event-ID). CLOSED means
      // it gave up (a 503 when the server is full, a 403): back off with jitter, then reopen.
      if (cur !== c || c.es !== es || es.readyState !== 2) return;
      retry(c, open);
    };
  }

  // since: where to resume from. A fresh page uses the manifest's value; a resume after Back uses the
  // last event this tab already applied, so append feeds neither repeat rows nor skip any.
  function start(m, since, backoff) {
    // A fresh same-URL render also replaces the starting cursor and generation.
    stop();
    if (!m || !m.url || !m.subs || !Object.keys(m.subs).length) { last = null; return; }
    if (m.v !== 1 || typeof m.url !== "string" || !/^\/(?![\/\\])/.test(m.url)) return;
    try {
      if (new URL(m.url, location.href).origin !== location.origin) return;
    } catch (_) { return; }
    last = m;
    cur = { generation: m.generation || "", url: m.url, m: m, subs: m.subs, es: null, lastId: String(since != null ? since : (m.since || 0)), backoff: backoff || 1000, timer: 0 };
    open(cur);
  }

  // Back or a bfcache restore put an old page on screen. A fresh manifest (a refetched page) has already
  // started its own stream by now; when none did, re-subscribe this URL from where it left off.
  function resume() {
    var s = saved.get(here());
    if (!s || (cur && cur.url === here())) return;
    start(s.m, s.lastId);
  }

  function consume(node) {
    var m;
    try { m = JSON.parse(node.textContent || "{}"); } catch (_) { m = {}; }
    if (node.parentNode) node.parentNode.removeChild(node);
    start(m);
  }

  function scan(root) {
    var base = root || document;
    if (!base.querySelectorAll) return;
    var list = base.querySelectorAll("script[data-plume-live]");
    for (var i = 0; i < list.length; i++) consume(list[i]);
  }

  var api = {
    version: 1,
    scan: scan,
    stop: stop,
    apply: function (msg) { if (cur) apply(cur, msg); },
    get connected() { return !!(cur && cur.es && cur.es.readyState === 1); }
  };
  window.PlumeLive = api;
  if (window.Plume && typeof window.Plume.use === "function") window.Plume.use("live", () => api);

  new MutationObserver(function (records) {
    for (var i = 0; i < records.length; i++) {
      var added = records[i].addedNodes;
      for (var j = 0; j < added.length; j++) {
        var n = added[j];
        if (n.nodeType !== 1) continue;
        if (n.matches && n.matches("script[data-plume-live]")) consume(n);
        else scan(n);
      }
    }
  }).observe(document.documentElement, { childList: true, subtree: true });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { scan(); });
  else scan();
  window.addEventListener("pagehide", function () { var keep = last; stop(); last = keep; });
  window.addEventListener("pageshow", function (e) { if (e.persisted) resume(); });
  document.addEventListener("htmx:historyRestore", function () { setTimeout(resume, 0); });
})();

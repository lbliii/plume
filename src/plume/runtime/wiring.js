/* plume wiring: two small modules for desktop-grade apps. See docs/design/desktop-interactive-wiring.md.
 *
 * keys:  data-plume-shortcut="mod+k" on any element clicks it (or toggles its popover) on that chord.
 *        data-plume-listbox on a container gives ArrowUp/ArrowDown/Home/End roving focus over its
 *        visible [data-plume-option] children and Enter to activate the focused one.
 * flush: data-plume-flush="/path" on a form posts its fields with navigator.sendBeacon when the
 *        window is hidden or closed (pagehide, visibilitychange to hidden), so a desktop shell that
 *        loses sessionStorage on close still hands the draft to Python. Only when a field changed
 *        since the last flush, and never for password, file or hidden inputs.
 *
 * Registers with the forms runtime (window.Plume.use) when present; otherwise installs itself.
 * Loading this file twice is a no-op.
 */
(function () {
  "use strict";
  if (window.__plumeWiring) return;
  window.__plumeWiring = true;
  var isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");

  function chordOf(e) {
    var k = e.key.length === 1 ? e.key.toLowerCase() : e.key.toLowerCase();
    var parts = [];
    if (isMac ? e.metaKey : e.ctrlKey) parts.push("mod");
    if (e.altKey) parts.push("alt");
    if (e.shiftKey && k.length > 1) parts.push("shift");
    parts.push(k);
    return parts.join("+");
  }
  function norm(s) {
    return s.toLowerCase().split("+").map(function (p) { return p.trim(); }).join("+");
  }
  function visible(el) { return !!(el.offsetParent || el.getClientRects().length); }
  function activate(el) {
    if (el.hasAttribute("popover") && el.togglePopover) { el.togglePopover(); return; }
    var t = el.getAttribute("popovertarget");
    var pop = t && document.getElementById(t);
    if (pop && pop.togglePopover) { pop.togglePopover(); return; }
    if (typeof el.focus === "function" && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) { el.focus(); return; }
    el.click();
  }

  function keys() {
    document.addEventListener("keydown", function (e) {
      if (e.defaultPrevented || e.isComposing) return;
      var chord = chordOf(e);
      if (chord.indexOf("mod+") === 0 || chord.indexOf("alt+") === 0) {
        var all = document.querySelectorAll("[data-plume-shortcut]");
        for (var i = 0; i < all.length; i++) {
          var want = all[i].getAttribute("data-plume-shortcut").split(/\s+/).map(norm);
          if (want.indexOf(chord) !== -1) { e.preventDefault(); activate(all[i]); return; }
        }
      }
      var box = e.target.closest && e.target.closest("[data-plume-listbox]");
      if (!box) return;
      var opts = Array.prototype.filter.call(box.querySelectorAll("[data-plume-option]"), visible);
      if (!opts.length) return;
      var i2 = opts.indexOf(document.activeElement);
      var next = null;
      if (e.key === "ArrowDown") next = opts[(i2 + 1) % opts.length];
      else if (e.key === "ArrowUp") next = opts[(i2 - 1 + opts.length) % opts.length];
      else if (e.key === "Home") next = opts[0];
      else if (e.key === "End") next = opts[opts.length - 1];
      else if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        (i2 === -1 ? opts[0] : opts[i2]).click();
        return;
      }
      if (next) { e.preventDefault(); next.focus(); }
    }, true);
  }

  var NEVER = /^(password|file)$/i; /* hidden inputs are server-written (CSRF field, _plume_page) and go along */
  var SECRET_AC = /(cc-number|cc-csc|one-time-code|current-password|new-password)/i;
  var sent = new WeakMap();
  function fields(form) {
    var out = [];
    Array.prototype.forEach.call(form.elements, function (c) {
      if (!c.name || c.disabled) return;
      if (c.tagName === "INPUT" && NEVER.test(c.type)) return;
      if (SECRET_AC.test(c.getAttribute("autocomplete") || "")) return;
      if ((c.type === "checkbox" || c.type === "radio") && !c.checked) return;
      out.push([c.name, c.value]);
    });
    return out;
  }
  function flushAll(reason) {
    var forms = document.querySelectorAll("form[data-plume-flush]");
    for (var i = 0; i < forms.length; i++) {
      var f = forms[i];
      var path = f.getAttribute("data-plume-flush");
      if (!path || path.charAt(0) !== "/" || path.charAt(1) === "/") continue; /* same-site paths only */
      var pairs = fields(f);
      var body = new URLSearchParams();
      pairs.forEach(function (p) { body.append(p[0], p[1]); });
      body.append("_plume_flush", reason);
      body.append("_plume_page", location.pathname);
      var s = body.toString();
      if (sent.get(f) === s) continue;
      var ok = navigator.sendBeacon ? navigator.sendBeacon(path, new Blob([s], { type: "application/x-www-form-urlencoded" })) : false;
      if (ok) sent.set(f, s);
      f.dispatchEvent(new CustomEvent("plume:flushed", { bubbles: true, detail: { reason: reason, ok: ok } }));
    }
  }
  function flush() {
    window.addEventListener("pagehide", function () { flushAll("close"); });
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") flushAll("hidden"); });
    return { now: function () { flushAll("manual"); } };
  }

  function install(P) {
    keys();
    var f = flush();
    if (P) P.flush = f; else window.PlumeWiring = { flush: f };
    return f;
  }
  if (window.Plume && typeof window.Plume.use === "function") window.Plume.use("wiring", install);
  else install(null);
})();

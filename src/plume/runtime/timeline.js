/* A scene has one playhead. The individual Web Animations never free-run. */
(() => {
  "use strict";
  const motion = window.PlumeMotion;
  if (!motion || motion.choreograph) return;
  const selector = "[data-plume-timeline]";
  const names = /^[a-z][a-z0-9-]{0,47}$/;
  const definitions = new Map(), mounted = new Map();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const clamp = p => Math.min(1, Math.max(0, p));

  function fraction(value) {
    if (!Number.isFinite(value) || value < 0 || value > 1) throw new RangeError("Expected progress from 0 to 1");
    return value;
  }

  function validate(name, {tracks, duration = 1000, setup}) {
    if (typeof name !== "string" || !names.test(name) || definitions.has(name)) throw new TypeError("Invalid or duplicate timeline name");
    if (!Array.isArray(tracks) || !tracks.length || !Number.isFinite(duration) || duration <= 0 ||
        (setup !== undefined && typeof setup !== "function")) throw new TypeError("Invalid timeline");
    const properties = new Set();
    for (const {target, at = 0, end = 1, frames, stagger = 0} of tracks) {
      fraction(stagger);
      if (typeof target !== "string" || !names.test(target) || fraction(at) >= fraction(end) ||
          !Array.isArray(frames) || frames.length < 2) throw new TypeError("Invalid timeline track");
      for (const key of new Set(frames.flatMap(frame => Object.keys(frame)))) {
        if (["offset","easing","composite"].includes(key)) continue;
        const id = target + "." + key;
        if (properties.has(id)) throw new TypeError("Duplicate timeline property " + id);
        properties.add(id);
      }
    }
  }

  function create(root, {tracks, duration = 1000, setup}) {
    const owner = new AbortController();
    const {signal} = owner;
    const parts = [], listeners = new Set();
    let progress = 0, destination = 0, direction = 1, rate = 1;
    let request = null, elapsed = 0, previous, start, spring, paused = false;
    const staticMode = () => !motion.canMove(root);

    function paint(p) {
      progress = clamp(p);
      for (const part of parts) {
        const t = clamp((progress-part.at)/part.span);
        if (part.animation) part.animation.currentTime = t*1000;
        else part.fallback(t);
      }
      for (const listener of listeners) listener(progress);
    }
    function stop() {
      paused = false;
      if (request !== null) cancelAnimationFrame(request);
      request = null;
    }
    function settle() {
      stop();
      paint(destination);
    }
    function tick(now) {
      if (signal.aborted || !root.isConnected) return;
      if (staticMode()) { settle(); return; }
      elapsed += Math.max(0, now-previous)*rate;
      previous = now;
      if (elapsed >= duration * (spring ? 1 : Math.abs(destination-start))) { settle(); return; }
      const t = elapsed/duration;
      // Analytic damped response, independent of display refresh rate.
      const p = spring
        ? destination + (start-destination)*Math.exp(-8*t)*(Math.cos(13*t)+8/13*Math.sin(13*t))
        : start + direction*t;
      request = requestAnimationFrame(tick);
      paint(p);
    }
    function to(goal, options = {}) {
      if (signal.aborted) return;
      destination = fraction(goal);
      stop();
      start = progress;
      if (destination !== start) direction = Math.sign(destination-start);
      if (start === destination) { settle(); return; }
      spring = !!options.spring;
      elapsed = 0;
      resume();
    }
    function resume() {
      if (staticMode()) { settle(); return; }
      paused = false;
      previous = performance.now();
      request = requestAnimationFrame(tick);
      paint(progress);
    }
    const clock = {
      get progress() { return progress; },
      get destination() { return destination; },
      get playing() { return request !== null; },
      get paused() { return paused; },
      get rate() { return rate; },
      set rate(value) {
        if (!Number.isFinite(value) || value <= 0) throw new RangeError("Expected a positive playback rate");
        rate = value;
      },
      to,
      play() { to(1); },
      resume() { if (paused && !signal.aborted) resume(); },
      reverse() {
        if (request === null && !paused && (progress === 0 || progress === 1)) to(1-progress);
        else to(direction > 0 ? 0 : 1);
      },
      pause() {
        if (signal.aborted || request === null) return;
        stop();
        paused = true;
        paint(progress);
      },
      seek(value) {
        if (signal.aborted) return;
        destination = fraction(value);
        stop();
        paint(destination);
      },
      subscribe(listener) {
        if (signal.aborted) return () => {};
        if (typeof listener !== "function") throw new TypeError("Expected a timeline listener");
        listeners.add(listener);
        listener(progress);
        return () => listeners.delete(listener);
      }
    };

    function destroy() {
      stop();
      owner.abort();
      for (const part of parts) {
        if (part.animation) part.animation.cancel();
        else part.restore();
      }
      listeners.clear();
      mounted.delete(root);
    }
    mounted.set(root, {clock, destroy, settle});
    try {
      for (const {target, frames, at = 0, end = 1, stagger = 0, easing = "linear"} of tracks) {
        const elements = [...root.querySelectorAll('[data-plume-track="'+target+'"]')]
          .filter(el => el.closest(selector) === root);
        if (!elements.length || end+(elements.length-1)*stagger > 1+1e-9) {
          throw new RangeError("Missing target or stagger outside timeline: " + target);
        }
        elements.forEach((el,i) => {
          const part = {at:at+i*stagger, span:end-at};
          if (el.animate) {
            part.animation = el.animate(frames, {duration:1000, fill:"both", easing});
            part.animation.pause();
          } else {
            const props = [...new Set(frames.flatMap(f => Object.keys(f)))]
              .filter(k => !["offset","easing","composite"].includes(k));
            const saved = props.map(k => el.style[k]);
            part.restore = () => props.forEach((k,j) => { el.style[k] = saved[j]; });
            part.fallback = t => {
              const frame = frames[Math.round(t*(frames.length-1))];
              props.forEach((k,j) => { el.style[k] = frame[k] ?? saved[j]; });
            };
          }
          parts.push(part);
        });
      }
      paint(0);
      const cleanup = setup?.({root, signal, clock});
      if (typeof cleanup === "function") signal.addEventListener("abort", cleanup, {once:true});
    } catch (error) {
      destroy();
      throw error;
    }
  }

  function mount(node, name) {
    if (!node.isConnected) return;
    const roots = [...node.querySelectorAll(selector)];
    if (node.matches?.(selector)) roots.unshift(node);
    for (const root of roots) {
      if (name && root.dataset.plumeTimeline !== name) continue;
      const spec = definitions.get(root.dataset.plumeTimeline);
      if (!spec || mounted.has(root)) continue;
      try {
        create(root, spec);
      } catch (error) {
        // Registration is atomic. A later swap can insert unrelated scenes
        // together, so report its broken root and continue mounting siblings.
        if (name) throw error;
        console.error("Plume timeline", root.dataset.plumeTimeline, error);
      }
    }
  }
  motion.choreograph = (name, spec) => {
    validate(name, spec);
    definitions.set(name, spec);
    try {
      mount(document, name);
    } catch (error) {
      definitions.delete(name);
      for (const [root, scene] of mounted) {
        if (root.dataset.plumeTimeline === name) scene.destroy();
      }
      throw error;
    }
  };
  motion.getTimeline = root => mounted.get(root)?.clock;
  function quiet() {
    for (const scene of mounted.values()) if (scene.clock.playing) scene.settle();
  }
  reduced.addEventListener("change", () => { if (reduced.matches) quiet(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) quiet(); });
  window.addEventListener("pagehide", quiet);
  new MutationObserver(records => {
    if (!definitions.size) return;
    for (const [root, scene] of mounted) if (!root.isConnected) scene.destroy();
    for (const record of records) {
      for (const node of record.addedNodes) if (node.nodeType === 1) mount(node);
    }
  }).observe(document.documentElement,{childList:true,subtree:true});
})();

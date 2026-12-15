/* A scene has one playhead. The individual Web Animations never free-run. */
(() => {
  "use strict";
  const motion = window.PlumeMotion;
  if (!motion || motion.choreograph) return;
  const selector = "[data-plume-timeline]";
  const names = /^[a-z][a-z0-9-]{0,47}$/;
  const definitions = new Map(), mounted = new Map(), disposed = new WeakSet();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const clamp = p => Math.min(1, Math.max(0, p));

  function fraction(value) {
    if (!Number.isFinite(value) || value < 0 || value > 1) throw new RangeError("Expected progress from 0 to 1");
    return value;
  }

  function compile(spec) {
    const tracks = [], stops = new Map(), path = new Set();
    function visit(node, base, span, prefix) {
      if (!node || typeof node !== "object" || path.has(node) || !(span > 0)) {
        throw new TypeError("Invalid or cyclic timeline clip");
      }
      path.add(node);
      const {tracks: own = [], clips = [], sequence = [], markers = {}} = node;
      if (![own,clips,sequence].every(Array.isArray) || !(own.length || clips.length || sequence.length) ||
          (prefix && ("duration" in node || "setup" in node))) throw new TypeError("Invalid clip contents");
      const used = new Set();
      function reserve(key) {
        if (typeof key !== "string" || !names.test(key) || used.has(key)) {
          throw new TypeError("Invalid or duplicate timeline marker or clip " + key);
        }
        used.add(key);
      }
      function mark(key, value) {
        reserve(key);
        stops.set(prefix+key, base+fraction(value)*span);
      }
      mark("start", 0);
      mark("end", 1);
      for (const [key,value] of Object.entries(markers)) mark(key,value);
      for (const track of own) {
        const {at=0,end=1,stagger=0} = track;
        tracks.push({...track, at:base+span*fraction(at), end:base+span*fraction(end),
          stagger:span*fraction(stagger), limit:base+span});
      }
      function child({name,clip}, at, end) {
        reserve(name);
        visit(clip,base+at*span,(end-at)*span,prefix+name+".");
      }
      for (const entry of clips) {
        if ("weight" in entry) throw new TypeError("Weights belong in a sequence");
        child(entry, fraction(entry.at ?? 0), fraction(entry.end ?? 1));
      }
      let total = 0;
      for (const {weight=1,at,end} of sequence) {
        if (!Number.isFinite(weight) || weight<=0 || at!==undefined || end!==undefined) {
          throw new TypeError("Expected positive sequence weight without explicit times");
        }
        total += weight;
      }
      let cursor = 0;
      for (const entry of sequence) {
        const next = cursor + (entry.weight ?? 1);
        child(entry,cursor/total,next/total);
        cursor = next;
      }
      path.delete(node);
    }
    visit(spec,0,1,"");
    return {tracks:tracks.sort((a,b)=>a.at-b.at), stops, setup:spec.setup, duration:spec.duration};
  }

  function validate(name, {tracks, duration = 1000, setup}) {
    if (typeof name !== "string" || !names.test(name) || definitions.has(name)) throw new TypeError("Invalid or duplicate timeline name");
    if (!Array.isArray(tracks) || !tracks.length || !Number.isFinite(duration) || duration <= 0 ||
        (setup !== undefined && typeof setup !== "function")) throw new TypeError("Invalid timeline");
    const properties = new Map();
    for (const track of tracks) {
      const {target, at, end, frames} = track;
      if (typeof target !== "string" || !names.test(target) || at >= end ||
          !Array.isArray(frames) || frames.length < 2) throw new TypeError("Invalid timeline track");
      track.props = [...new Set(frames.flatMap(f => Object.keys(f)))]
        .filter(k => !["offset","easing","composite"].includes(k));
      track.previous = [];
      for (const key of track.props) {
        const id = target + "." + key, prev = properties.get(id);
        if (prev && prev.end > at+1e-9) throw new TypeError("Overlapping timeline property " + id);
        if (prev) track.previous.push(prev);
        properties.set(id, track);
      }
      if (!track.props.length || (track.previous.length && track.previous.length !== track.props.length)) {
        throw new TypeError("Separate new properties from continued properties on " + target);
      }
    }
  }

  function create(root, {tracks, stops, duration = 1000, setup}) {
    const owner = new AbortController();
    const {signal} = owner;
    const parts = [], listeners = new Set();
    let progress = 0, destination = 0, direction = 1, rate = 1;
    let request = null, elapsed = 0, previous, start, spring, paused = false;
    const staticMode = () => !motion.canMove(root);

    function resolve(value) {
      if (typeof value !== "string") return fraction(value);
      if (!stops.has(value)) throw new RangeError("Unknown timeline marker " + value);
      return clamp(stops.get(value));
    }
    function render() {
      for (const part of parts) {
        // A continuation contributes nothing before its start, including
        // when seeking backwards. The prior clip holds through any gap.
        const t = part.continues && progress < part.at ? -1 : clamp((progress-part.at)/part.span);
        if (part.animation) {
          if (part.last === t) continue;
          part.last = t;
          part.animation.currentTime = t*1000;
        } else if (t >= 0) part.fallback(t);
      }
    }
    let revision = 0;
    function paint(p) {
      progress = clamp(p);
      render();
      // A subscriber can seek or pause synchronously. The newer notification wins.
      const current = ++revision;
      for (const listener of listeners) {
        if (revision !== current) break;
        listener(progress);
      }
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
      destination = resolve(goal);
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
      to, resolve,
      play() { to(1); },
      replay(from = 0) {
        if (signal.aborted) return;
        // Validate before interrupting. Avoid emitting a transient start state
        // to subscribers (including accessible controls) in static mode.
        progress = resolve(from);
        to(1);
      },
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
        destination = resolve(value);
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

    function release(keep) {
      // Unwind sequential fallback styles in reverse order.
      for (let i = parts.length - 1; i >= 0; i--) {
        const part = parts[i];
        if (keep?.has(part.track)) continue;
        if (part.animation) part.animation.cancel();
        else part.restore();
        parts.splice(i, 1);
      }
    }
    function destroy() {
      if (signal.aborted) return;
      stop();
      mounted.delete(root);
      owner.abort();
      release();
      bound.clear();
      listeners.clear();
    }

    // Track membership and order can change without changing timeline ownership.
    // A rebind must not rerun setup, reset playback or notify subscribers.
    let bound = new Map();
    function reconcile() {
      const next = new Map(tracks.map(({target}) => [target, []]));
      for (const el of root.querySelectorAll("[data-plume-track]")) {
        if (el.closest(selector) !== root) continue;
        const key = el.dataset.plumeTrack;
        next.get(key)?.push(el);
      }
      // A track's stagger is defined by DOM order. Preserve other groups,
      // including their animation identity and any pending fallback styles.
      const keep = new Set();
      for (const [key, nodes] of next) {
        const old = bound.get(key);
        if (nodes.length && old?.length === nodes.length && nodes.every((el,i) => old[i] === el)) keep.add(key);
      }
      if (tracks.every(track => keep.has(track.target))) return;
      release(keep);
      bound = new Map();
      try {
        bind(next, keep);
        render();
        bound = next;
      } catch (error) {
        // Drop invalid bindings. A later insertion can repair a staged swap.
        release();
        throw error;
      }
    }
    function bind(nodes, keep) {
      for (const {target, frames, props, previous, at, end, stagger, limit, easing = "linear"} of tracks) {
        if (keep.has(target)) continue;
        const elements = nodes.get(target) || [];
        if (!elements.length || end+(elements.length-1)*stagger > limit+1e-9) {
          throw new RangeError("Missing target or stagger outside timeline: " + target);
        }
        elements.forEach((el,i) => {
          const part = {track:target, at:at+i*stagger, span:end-at, continues:previous.length>0};
          if (previous.some(prev=>prev.end+i*prev.stagger > part.at+1e-9)) {
            throw new RangeError("Overlapping stagger on " + target);
          }
          if (el.animate) {
            part.animation = el.animate(frames, {duration:1000, fill:part.continues ? "forwards" : "both", easing});
            part.animation.pause();
          } else {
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
    }
    mounted.set(root, {clock, destroy, settle, reconcile, name:root.dataset.plumeTimeline});
    try {
      reconcile();
      const cleanup = setup?.({root, signal, clock});
      if (typeof cleanup === "function") {
        if (signal.aborted) cleanup();
        else signal.addEventListener("abort", cleanup, {once:true});
      }
    } catch (error) {
      destroy();
      throw error;
    }
  }

  function ensure(root, strict = false) {
    if (disposed.has(root)) return;
    const name = root.dataset.plumeTimeline;
    const scene = mounted.get(root);
    if (scene && (scene.name !== name || !root.isConnected)) scene.destroy();
    const spec = definitions.get(name);
    if (!spec || !root.isConnected) return;
    try {
      const current = mounted.get(root);
      if (current) current.reconcile();
      else create(root, spec);
      return mounted.get(root)?.clock;
    } catch (error) {
      if (strict) throw error;
      console.error("Plume timeline", name, error);
    }
  }
  function mount(node, name, strict = false) {
    if (!node.isConnected) return;
    const roots = [...node.querySelectorAll(selector)];
    if (node.matches?.(selector)) roots.unshift(node);
    for (const root of roots) {
      if (name && root.dataset.plumeTimeline !== name) continue;
      if (!mounted.has(root)) ensure(root, strict);
    }
  }
  motion.choreograph = (name, definition, {isolate = false} = {}) => {
    const spec = compile(definition);
    validate(name, spec);
    definitions.set(name, spec);
    try {
      mount(document, name, !isolate);
    } catch (error) {
      definitions.delete(name);
      for (const [root, scene] of mounted) {
        if (root.dataset.plumeTimeline === name) scene.destroy();
      }
      throw error;
    }
  };
  motion.getTimeline = root => mounted.get(root)?.clock;
  motion.refreshTimeline = root => {
    disposed.delete(root);
    return ensure(root, true);
  };
  motion.disposeTimeline = root => {
    disposed.add(root);
    mounted.get(root)?.destroy();
  };
  function quiet() {
    for (const scene of mounted.values()) if (scene.clock.playing) scene.settle();
  }
  reduced.addEventListener("change", () => { if (reduced.matches) quiet(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) quiet(); });
  window.addEventListener("pagehide", quiet);
  const track = "[data-plume-track]";
  new MutationObserver(records => {
    if (!definitions.size) return;
    const dirty = new Set(), added = new Set();
    function mark(node) {
      const root = node?.closest?.(selector);
      if (root) dirty.add(root);
    }
    for (const record of records) {
      if (record.type === "attributes") {
        if (record.attributeName === "data-plume-timeline") dirty.add(record.target);
        mark(record.target.parentElement);
        continue;
      }
      // Ignore text writes from playhead subscribers.
      for (const node of record.removedNodes) {
        if (node.nodeType !== 1) continue;
        if (node.matches(track) || node.querySelector(track)) mark(record.target);
      }
      for (const node of record.addedNodes) {
        if (node.nodeType !== 1) continue;
        if (node.matches(track) || node.querySelector(track)) mark(record.target);
        if (node.matches(selector) || node.querySelector(selector)) added.add(node);
      }
    }
    for (const [root, scene] of mounted) if (!root.isConnected) scene.destroy();
    for (const root of dirty) ensure(root);
    for (const node of added) mount(node);
  }).observe(document.documentElement, {childList:true, subtree:true,
    attributes:true, attributeFilter:["data-plume-track","data-plume-timeline"]});
})();

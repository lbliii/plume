/* Test-only probes of the rendered DOM. No access to the controller's run map. */
window.probe = (() => {
  const host = document.querySelector("main");
  function pose(el) {
    const box = el.getBoundingClientRect();
    return [box.left, box.top, box.right, box.bottom, 255 * Number(getComputedStyle(el).opacity)];
  }
  function seek(el, percent) {
    const animations = el.getAnimations();
    if (animations.length !== 1) throw Error("Expected one active animation, got "+animations.length);
    const a = animations[0];
    a.pause();
    a.currentTime = a.effect.getComputedTiming().activeDuration * percent / 100;
    return pose(el);
  }
  function tile(alpha, offset, rtl) {
    const el = document.createElement("div");
    el.id = "tile";
    el.dir = rtl ? "rtl" : "ltr";
    el.style.opacity = alpha/100;
    el.style.translate = offset+"px 6px";
    el.style.scale = ".87";
    host.replaceChildren(el);
    return el;
  }
  function enter(kind, percent) {
    const el = document.getElementById("tile");
    el.dataset.plumeMotion = kind;
    PlumeMotion.enter(el);
    return seek(el, percent);
  }
  function replay(steps, alpha, offset, rtl) {
    const el = tile(alpha, offset, rtl);
    const rest = pose(el), paths = [], cuts = [];
    for (const [kind, cut] of steps) {
      const start = enter(kind, 0);
      paths.push([start, ...[25, 50, 75, 99.99].map(t => seek(el, t))]);
      cuts.push(seek(el, cut));
    }
    el.getAnimations()[0].cancel();
    return {rest, paths, cuts, settled:pose(el)};
  }
  function feedback(kind) {
    const el = tile(40, 0, false);
    const rest = pose(el);
    return [rest, enter(kind, 0), seek(el, 50), seek(el, 99.99)];
  }
  function reorder(cuts, zoom, cascade) {
    const keys = ["a","b","c"];
    const markup = () => keys.map(k => '<div class="row" data-plume-motion="'+(cascade || 'rise')+'" data-plume-key="'+k+'"></div>').join("");
    host.innerHTML = '<div data-plume-group="reorder"><!--plume:items-->'+markup()+'<!--/plume:items--></div>';
    const group = host.firstElementChild;
    group.style.transform = "scale("+zoom+")";
    const sample = () => ["a","b","c"].flatMap(k => pose(group.querySelector('[data-plume-key="'+k+'"]')));
    const advance = t => {
      for (const el of group.children) if (el.getAnimations().length) seek(el,t);
      return sample();
    };
    if (cascade) {
      group.dataset.plumeGroup = "cascade";
      Plume.swap("items",markup());
      group.getAnimations({subtree:true}).forEach(a => a.currentTime = 46);
      group.dataset.plumeGroup = "reorder";
    }
    const swaps = [];
    for (const cut of cuts) {
      const old = sample();
      keys.push(keys.shift());
      if (!Plume.swap("items", markup())) throw Error("Swap failed");
      swaps.push([old, advance(0)]);
      advance(cut);
    }
    const last = advance(99.99);
    group.getAnimations({subtree:true}).forEach(a => a.cancel());
    return {swaps, last, rest:sample()};
  }

  async function compare(images) {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", {willReadFrequently:true});
    const frames = [];
    for (const png of images) {
      const image = new Image();
      image.src = "data:image/png;base64,"+png;
      await image.decode();
      canvas.width = image.width;
      canvas.height = image.height;
      ctx.drawImage(image,0,0);
      frames.push(ctx.getImageData(0,0,image.width,image.height).data);
    }
    function changed(a,b) {
      let count = 0;
      for (let i=0; i<a.length; i+=4) {
        if (Math.abs(a[i]-b[i]) > 4 || Math.abs(a[i+1]-b[i+1]) > 4 ||
            Math.abs(a[i+2]-b[i+2]) > 4) count++;
      }
      return count;
    }
    const [rest, cut, start, last] = frames;
    return {movement:changed(rest,cut), handoff:changed(cut,start), landing:changed(last,rest)};
  }
  // Replace the frame scheduler for one synchronous traversal. The browser
  // still computes actual animation effects, SVG transforms and layout.
  function travel(duration, steps, cut) {
    const clock = PlumeMotion.getTimeline(host);
    const parts = Array.from(host.querySelectorAll("[data-plume-track]"));
    const sample = () => parts.flatMap(pose);
    const raf = window.requestAnimationFrame, cancel = window.cancelAnimationFrame;
    const queue = new Map();
    let now = 0, serial = 0;
    clock.seek(0);
    clock.rate = 1;
    clock.play();
    clock.pause(); // Reset direction between generated examples.
    window.requestAnimationFrame = fn => { queue.set(++serial, fn); return serial; };
    window.cancelAnimationFrame = id => queue.delete(id);
    performance.now = () => now;
    function step(ms) {
      now += ms;
      const callbacks = [...queue.values()];
      queue.clear();
      if (callbacks.length > 1) throw Error("Competing scene clocks");
      callbacks.forEach(fn => fn(now));
    }
    const cuts = [];
    try {
      for (const [op, value] of steps) {
        const previous = sample(), p = clock.progress;
        if (op === "seek") clock.seek(value/100);
        if (op === "rate") clock.rate = .5 + value/50;
        if (op === "play") clock.play();
        if (op === "pause") clock.pause();
        if (op === "resume") clock.resume();
        if (op === "reverse") clock.reverse();
        if (op === "spring") clock.to(value/100, {spring:true});
        if (op !== "seek") cuts.push([previous,sample()]);
        const goal = clock.destination;
        step(duration*value/100/clock.rate);
        if (op === "play" || op === "reverse") {
          const sign = Math.sign(goal-p);
          const expected = p + sign*Math.min(Math.abs(goal-p),value/100);
          if (Math.abs(clock.progress-expected) > 1e-6) throw Error("Unexpected playback speed");
        }
        if (op === "pause" && clock.progress !== p) throw Error("Pause drift");
        if (op === "seek" && clock.progress !== value/100) throw Error("Seek drift");
        if (clock.playing !== Boolean(queue.size)) throw Error("Stale request");
      }
      clock.pause();
      const p = clock.progress, interrupted = sample();
      clock.seek(p > .5 ? 0 : 1);
      clock.seek(p);
      cuts.push([interrupted,sample()]);
      clock.to(.5,{spring:true});
      step(duration/clock.rate+1);
      if (clock.playing || clock.progress !== .5 || queue.size) throw Error("Spring missed stop");
      if (cut !== undefined) {
        clock.rate = 1;
        clock.play();
        step(duration);
        clock.reverse();
        step(duration*(100-cut)/100);
        if (Math.abs(clock.progress-cut/100) > 1e-6) throw Error("Wrong reverse frame");
      }
      return cuts;
    } finally {
      clock.pause();
      clock.rate = 1;
      window.requestAnimationFrame = raf;
      window.cancelAnimationFrame = cancel;
      delete performance.now;
    }
  }

  return {tile, enter, seek, replay, reorder, feedback, compare, travel};
})();

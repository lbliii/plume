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
  return {tile, enter, seek, replay, reorder, feedback, compare};
})();

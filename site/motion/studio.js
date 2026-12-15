/* The studio changes inputs. Plume owns presence, swaps and scene lifetime. */
(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const studio = byId("studio");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const tabs = [...studio.querySelectorAll('.studies a:not(.scene-jump)')];
  const value = id => byId(id).value.toLowerCase();
  const poster = byId("poster"), panel = byId("blade"), list = byId("prints");
  const sample = byId("sample"), strip = byId("strip");
  const art = byId("flower");
  const turn = Math.PI * 2, period = 6800;
  const palettes = {
    Iris: ["#10145c","#2324be","#4055fa","#8ca8ff","#c9bdff","#f4d7ff"],
    Citrus: ["#620d25","#bf1534","#ff5321","#ff963c","#ffdf69","#fff6ba"],
    Lagoon: ["#012847","#05589c","#0998ac","#46dcbd","#adfaad","#f4ffd0"],
    Rose: ["#3c063e","#8d1870","#dc3077","#ff7998","#ffc6a3","#fff2d3"],
    Graphite: ["#101021","#23273d","#475269","#94a1ac","#cbd1d5","#fbfaf3"]
  };
  let current, palette = "Iris", clock, phase = 0;
  const play = byId("play");

  // Divide the disc along curved folds. Every petal shares its two seams
  // with its neighbours, even while the aperture and the petal count change.
  function draw(open = Number(value("spread"))) {
    foldPaper(art,open,Number(value("petals")),palettes[palette],phase);
  }
  function foldPaper(art,open,n,colors,phase) {
    const ctx = art.getContext("2d"), turn = Math.PI*2;
    const w = art.width, h = art.height;
    if (!w || !h) return;
    const step = turn/n, t = open/100;
    const radius = Math.min(w*.445,h*.403) * (.71 + t*.29);
    ctx.clearRect(0,0,w,h);
    ctx.save();
    ctx.translate(w/2,h*.48);
    ctx.scale(radius,radius);
    const shade = ctx.createRadialGradient(0,.08,.18,0,.08,1.08);
    shade.addColorStop(0,"#17237100");
    shade.addColorStop(.68,"#16258255");
    shade.addColorStop(1,"#14248a00");
    ctx.fillStyle = shade;
    ctx.fillRect(-1.2,-1.2,2.4,2.4);
    const angle = phase*turn - t*1.55;
    ctx.rotate(angle);
    const base = .035 + t*.218;
    const bend = .45 + (1-t)*1.34;
    const polar = (r,a) => [r*Math.cos(a),r*Math.sin(a)];
    const points = f => {
      const a = step*f;
      return [polar(base,a-bend*1.35), polar(.39,a-bend*1.18),
              polar(.74,a-bend*.62), polar(.91,a)];
    };
    const [a,b,c,d] = points(0), [e,f,g,j] = points(1);
    const blade = new Path2D();
    blade.moveTo(...a);
    blade.bezierCurveTo(...b,...c,...d);
    blade.bezierCurveTo(...polar(1.07,step*.57),...polar(1.00,step*1.18),...j);
    blade.bezierCurveTo(...g,...f,...e);
    blade.closePath();
    const fold = new Path2D();
    fold.moveTo(...a);
    fold.bezierCurveTo(...b,...c,...d);
    fold.quadraticCurveTo(...polar(.99,step*.33),...polar(.985,step*.65));
    fold.bezierCurveTo(...polar(.8,-bend*.49+step*.62),...polar(.39,-bend*1.18+step*.55),...a);
    fold.closePath();
    const ramp = ctx.createRadialGradient(0,0,base,0,0,1.01);
    for (const [x,j] of [[0,0],[.24,1],[.5,2],[.76,3],[.91,4],[1,5]]) {
      ramp.addColorStop(x,colors[j]);
    }
    for (let i=0;i<n;i++) {
      ctx.save();
      ctx.rotate(step*i);
      const light = (1+Math.cos(i*step + angle + 2.15))/2;
      ctx.fillStyle = ctx.strokeStyle = ramp;
      ctx.lineWidth = .006;
      ctx.stroke(blade);
      ctx.fill(blade);
      ctx.fillStyle = "rgba(12,10,60,"+(.29*(1-light))+")";
      ctx.fill(blade);
      const edge = ctx.createLinearGradient(.27,-.5,.99,.05);
      edge.addColorStop(0,colors[0]);
      edge.addColorStop(.67,"rgba(12,9,87,"+(.68-light*.21)+")");
      edge.addColorStop(1,"#34079512");
      ctx.fillStyle = edge;
      ctx.fill(fold);
      ctx.strokeStyle = "#ffffff69";
      ctx.lineWidth = .002;
      ctx.stroke(blade);
      ctx.restore();
    }
    ctx.restore();
  }
  function resize() {
    const box = {width:art.clientWidth,height:art.clientHeight};
    if (!box.width) return;
    const density = Math.min(devicePixelRatio,2);
    art.width = Math.round(box.width*density);
    art.height = Math.round(box.height*density);
    draw();
  }
  new ResizeObserver(resize).observe(art);
  function selectPalette(name) {
    palette = name;
    byId("color-name").textContent = name;
    for (const el of studio.querySelectorAll("[data-palette]")) {
      el.setAttribute("aria-pressed",el.dataset.palette === name);
    }
    draw();
  }
  for (const el of studio.querySelectorAll("[data-palette]")) {
    const name = el.dataset.palette;
    el.style.background = "linear-gradient(45deg," + palettes[name].slice(0,5).join(",") + ")";
    el.onclick = () => selectPalette(name);
  }
  function paused() {
    play.querySelector("span").textContent = reduced.matches ? "Motion reduced" : "Play";
    play.querySelector("path").setAttribute("d","M6 4v16l13-8z");
    play.disabled = reduced.matches || !clock;
  }
  function stop() {
    if (clock) clock.pause();
    cancelAnimationFrame(frame);
    paused();
  }
  let frame, first = !reduced.matches;
  function tick() {
    if (!clock || clock.playState !== "running") return;
    phase = Number(clock.currentTime)/period;
    const amount = 50+50*Math.sin(turn*phase+offset);
    range("spread",Math.round(amount));
    draw(amount);
    frame = requestAnimationFrame(tick);
  }
  // Preserve direction when resuming a paused cycle.
  let offset = 0, manual = true;
  function start() {
    if (!clock) return;
    if (clock.playState === "running") { stop(); return; }
    if (manual) offset = Math.asin((Number(value("spread"))-50)/50) - turn*phase;
    manual = false;
    clock.play();
    play.querySelector("span").textContent = "Pause";
    play.querySelector("path").setAttribute("d","M6 5h4v14H6zM14 5h4v14h-4z");
    tick();
  }
  play.onclick = start;
  byId("reset").onclick = () => {
    stop();
    if (clock) clock.currentTime = 0;
    phase = 0;
    manual = true;
    range("spread",64);
    range("petals",36);
    selectPalette("Iris");
  };
  let drag;
  art.addEventListener("pointerdown", e => {
    if (!e.isPrimary || e.button !== 0) return;
    stop();
    art.setPointerCapture(e.pointerId);
    drag = {x:e.clientX,open:Number(value("spread"))};
  });
  art.addEventListener("pointermove", e => {
    if (!art.hasPointerCapture(e.pointerId)) return;
    manual = true;
    range("spread",drag.open + (e.clientX-drag.x)*165/art.clientWidth);
    draw();
  });

  const units = {spread:"%",duration:" ms",distance:" px","slide-time":" ms"};
  function range(id,v) {
    const input = byId(id);
    if (v !== undefined) input.value = v;
    const percent = (input.value-input.min)/(input.max-input.min)*100;
    input.style.setProperty("--value",percent+"%");
    studio.querySelector('output[for="'+id+'"]').value = input.value+(units[id] || "");
  }
  for (const input of studio.querySelectorAll("input")) {
    range(input.id);
    input.oninput = () => {
      range(input.id);
      if (input.id === "spread") manual = true;
      if (current === "bloom") {stop(); draw();}
      if (current === "lists") populate();
      if (current === "panels") slide();
    };
  }
  function entrance() {
    const kind = value("entry");
    poster.dataset.plumeMotion = kind;
    poster.style.setProperty("--plume-duration-fade",value("duration")+"ms");
    poster.style.setProperty("--plume-distance-rise",value("distance")+"px");
    byId("distance").disabled = !["rise","arrive"].includes(kind);
    PlumeMotion.enter(poster);
  }
  for (const id of ["duration","distance","entry"]) byId(id).onchange = entrance;
  byId("replay").onclick = entrance;
  function slide() {
    panel.dataset.plumeMotion = "panel-"+value("edge");
    panel.style.setProperty("--plume-duration-panel",value("slide-time")+"ms");
  }
  byId("edge").onchange = () => {
    for (const animation of panel.getAnimations()) animation.finish();
    slide();
  };

  const names = ["Solstice","Meridian","Equinox","Dawn","Vesper","Nocturne"];
  const inks = ["#ec6636","#3148c8","#559575","#ffac11","#9856b8","#342959"];
  let order;
  function renderList(cascade) {
    list.dataset.plumeGroup = cascade ? "cascade" : "reorder";
    const html = order.map(i => '<li data-plume-key="'+i+'" data-plume-motion="rise" style="--hue:'+inks[i]+'">'+
      names[i]+'<span>0'+(i+1)+'</span></li>').join("");
    Plume.swap("prints",html);
  }
  function populate() {
    order = names.slice(0,Number(value("quantity"))).map((_,i)=>i);
    renderList(true);
  }
  byId("shuffle").onclick = () => {
    for (let i=order.length-1;i>0;i--) {
      const j = Math.floor(Math.random()*i);
      [order[i],order[j]] = [order[j],order[i]];
    }
    renderList(false);
  };
  byId("cascade").onclick = () => renderList(true);

  const hints = {
    press:"Press and hold the button. It compresses under your pointer.",
    lift:"Hover over the button to raise it. A tap still saves the print.",
    confirm:"Save the print to give the button a short bounce.",
    pulse:"A soft pulse draws attention to the new status.",
    blink:"Three brief blinks flag a status change.",
    pending:"A quiet pulse marks a pending save. The label carries the status."
  };
  let pending;
  function feedback(save) {
    clearTimeout(pending);
    const kind = value("effect");
    const direct = ["press","lift"].includes(kind);
    if (direct && sample.dataset.plumeMotion !== kind) {
      for (const a of sample.getAnimations()) a.cancel();
    }
    sample.dataset.plumeMotion = kind;
    byId("feedback-hint").textContent = hints[kind];
    byId("try-effect").hidden = direct;
    const label = sample.querySelector("span");
    label.textContent = save && kind === "pending" ? "Saving…" : save ? "Saved" : "Save print";
    byId("saved").textContent = save ? label.textContent : "";
    if (save && kind === "pending") pending = setTimeout(() => {
      label.textContent = byId("saved").textContent = "Saved";
    },2700);
    if (!direct) PlumeMotion.enter(sample);
  }
  byId("effect").onchange = () => feedback(false);
  byId("try-effect").onclick = sample.onclick = () => feedback(true);

  function prints() {
    const kind = value("scroll-kind");
    strip.replaceChildren();
    strip.scrollTop = 0;
    for (const [i,name] of names.entries()) {
      const print = poster.cloneNode(true);
      print.removeAttribute("id");
      print.removeAttribute("style");
      print.querySelector("b").textContent = name;
      print.querySelector("span").textContent = "0"+(i+1);
      print.dataset.plumeMotion = kind;
      strip.append(print);
      PlumeMotion.enter(print);
    }
    byId("scroll-note").textContent = kind === "scroll" && !CSS.supports("animation-timeline: view()")
      ? "Your browser displays scroll-linked prints without animation." : "";
    byId("next-print").textContent = "Next print";
  }
  byId("scroll-kind").onchange = prints;
  strip.onscroll = () => {
    byId("next-print").textContent = strip.scrollTop+strip.clientHeight >= strip.scrollHeight-2 ? "Back to top" : "Next print";
  };
  byId("next-print").onclick = () => {
    const gap = strip.children[1].offsetTop-strip.children[0].offsetTop;
    const last = strip.scrollTop+strip.clientHeight >= strip.scrollHeight-2;
    strip.scrollTo({top:last ? 0 : strip.scrollTop+gap,behavior:reduced.matches ? "instant" : "smooth"});
  };
  function gallery() {
    const iframe = studio.querySelector("iframe");
    if (!iframe.hasAttribute("src")) iframe.src = "preview/motion/index.html";
  }
  function activate() {
    if (location.hash === "#scenes" && current) return;
    const tab = tabs.find(a=>a.hash === location.hash) || tabs[0];
    if (studio.querySelector(".enlarged")) enlarge(false);
    current = tab.hash.slice(1);
    stop();
    for (const a of tabs) {
      if (a === tab) a.setAttribute("aria-current","page");
      else a.removeAttribute("aria-current");
    }
    for (const el of studio.querySelectorAll("[data-demo],[data-controls]")) {
      el.hidden = (el.dataset.demo || el.dataset.controls) !== current;
    }
    studio.querySelector(".figure").textContent = "Fig. 0"+(tabs.indexOf(tab)+1);
    const show = {bloom:resize,entrances:entrance,panels:slide,lists:populate,
      feedback:()=>feedback(false),scroll:prints,navigation:gallery};
    show[current]();
  }
  window.addEventListener("hashchange",activate);

  const expand = byId("expand");
  function enlarge(open) {
    const stage = studio.querySelector(".canvas");
    stage.classList.toggle("enlarged",open);
    expand.setAttribute("aria-pressed",open);
    expand.setAttribute("aria-label",open ? "Exit expanded preview" : "Expand preview");
    for (const el of document.querySelectorAll(".mast,footer,.studio-head,.studies,.controls,.after,.scenes")) el.inert = open;
    if (open) expand.focus();
  }
  expand.onclick = () => enlarge(expand.getAttribute("aria-pressed") !== "true");
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && expand.getAttribute("aria-pressed") === "true") {
      enlarge(false);
      expand.focus();
    }
  });

  function example() {
    const lines = {
      bloom: ['@plume 1','title = "Bloom"','','@layout',
        '<div data-plume-scene="bloom">',
        '  <canvas width="900" height="900" style="width:min(100%,480px)" aria-label="Paper bloom"></canvas>',
        '</div>','<script>', 'const petals = '+value("petals"), 'const openness = '+value("spread"),
        'const colors = '+JSON.stringify(palettes[palette]),
        'const paper = document.querySelector("canvas")',
        'foldPaper(paper, openness, petals, colors, 0)',
        'document.addEventListener("DOMContentLoaded", () => {',
        '  PlumeMotion.register("bloom", ({animate}) => {',
        '    animate(paper, [{rotate:"-90deg"}, {rotate:"0deg"}],',
        '      {duration:1500, easing:"ease-out"})',
        '  })', '})', '',foldPaper.toString(),'</script>'],
      entrances:['<div data-plume-motion="'+value("entry")+'"',
        '     style="--plume-duration-fade: '+value("duration")+'ms; --plume-distance-rise: '+value("distance")+'px">','  Solstice','</div>'],
      panels:['@plume 1','title = "Panel"','','@data','[opened]','type = "bool"','state = true',
        'value = false','','@layout','<button id="inspect" aria-controls="details"','        data-plume-expanded="opened">Inspect</button>',
        '<aside id="details" hidden data-plume-show="opened"','       data-plume-motion="panel-'+value("edge")+'"',
        '       style="--plume-duration-panel: '+value("slide-time")+'ms">','  <div data-plume-group="cascade">',
        '    <p data-plume-motion="rise">Edition</p>','    <p data-plume-motion="rise">Paper</p>','  </div>','</aside>',
        '','@interactions','[toggle]','on = "click"','element = "inspect"','do = "toggle"','state = "opened"'],
      lists:['<ol data-plume-group="'+list.dataset.plumeGroup+'">',...(order || []).map(i=>
        '  <li data-plume-key="'+i+'" data-plume-motion="rise">'+names[i]+'</li>'),'</ol>'],
      feedback:['<button data-plume-motion="'+value("effect")+'">Save print</button>'],
      scroll:['<article data-plume-motion="'+value("scroll-kind")+'">Solstice</article>'],
      navigation:['<!-- Keep the same share and key on both pages. -->','<main data-plume-navigation="fade">',
        '  <svg data-plume-share="print" data-plume-key="tidal">…</svg>','</main>']
    };
    return lines[current].join("\n");
  }
  const dialog = byId("snippet");
  byId("code-open").onclick = () => {
    stop();
    byId("snippet-name").textContent = studio.querySelector("[data-controls]:not([hidden]) h2").textContent;
    dialog.querySelector("code").textContent = example();
    byId("copy").textContent = "Copy code";
    dialog.showModal();
  };
  byId("code-close").onclick = () => dialog.close();
  byId("copy").onclick = async () => {
    const code = dialog.querySelector("code");
    try {
      await navigator.clipboard.writeText(code.textContent);
      byId("copy").textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(code);
      byId("copy").textContent = "Text selected";
    }
  };

  function preference() {
    byId("quiet").hidden = !reduced.matches;
    if (reduced.matches) { first = false; stop(); }
  }
  preference();
  reduced.addEventListener("change",preference);
  selectPalette(palette);
  activate();
  PlumeMotion.register("bloom",({animate,signal}) => {
    clock = animate(art,[],{duration:period,iterations:Infinity});
    clock.pause();
    clock.currentTime = phase*period;
    paused();
    if (first && current === "bloom") {
      animate(art,[{scale:".64",rotate:"-32deg"},{scale:"1",rotate:"0deg"}],
        {duration:1100,easing:"cubic-bezier(.18,.79,.21,1)"});
    }
    first = false;
    signal.addEventListener("abort",() => {
      clock = null;
      stop();
    },{once:true});
  });
})();

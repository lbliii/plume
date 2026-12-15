/* Test-only. Observe real browser callbacks while layout and timeline work overlap. */
async ({steps, hold}) => {
  const root = document.querySelector("main");
  const clock = PlumeMotion.getTimeline(root);
  const frame = () => new Promise(requestAnimationFrame);
  const click = sel => root.querySelector(sel).click();
  const notes = root.querySelector(".sheet");
  const buttons = notes && [...notes.querySelectorAll(".studies button")];
  const scope = root.querySelector("[data-plume-layout]");
  const wrappers = [...scope.querySelectorAll("[data-plume-key]")];
  const moves = () => wrappers.flatMap(el=>el.getAnimations());
  const effects = () => root.getAnimations({subtree:true}).length;
  const count = () => root.querySelectorAll("*").length;
  const baseline = effects(), nodes = count();
  if (notes) click(".notes");
  await frame();
  await frame();
  const gaps = [], commands = [], idle = [];
  let last = await frame();
  for (let n=0; n<6; n++) {
    const now = await frame();
    if (now>last) idle.push(now-last);
    last = now;
  }
  let peak=baseline, reads=0, transitions=0;
  const original = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function() {
    if (this===scope || this.hasAttribute("data-plume-key")) reads++;
    return original.call(this);
  };
  try {
    for (const [op,value] of steps) {
      const start = performance.now();
      if (notes) buttons[value%buttons.length].click();
      else if (root.matches(".atelier")) click("#proof");
      else click(".bench-toggle");
      if (op==="spring") clock.to(value/100,{spring:true});
      else if (op==="seek") clock.seek(value/100);
      else if (op==="play") clock.play();
      else if (op==="rate") { clock.rate=.5+value/50; clock.play(); }
      else if (op==="reverse") clock.reverse();
      else if (op==="resume") clock.resume();
      else clock.pause();
      await Promise.resolve();
      commands.push(performance.now()-start);
      peak=Math.max(peak,effects());
      if (moves().length) transitions++;
      for (let n=0; n<hold; n++) {
        const now = await frame();
        gaps.push(now-last);
        last = now;
      }
    }
  } finally {
    Element.prototype.getBoundingClientRect = original;
  }
  clock.seek(0);
  clock.rate=1;
  if (notes) {
    // Each generated workload starts with the same contact sheet.
    notes.close();
    notes.querySelector('[aria-pressed="true"]')?.click();
  }
  for (const selector of ["#proof",".bench-toggle"]) {
    if (root.querySelector(selector)?.getAttribute("aria-pressed")==="true") click(selector);
  }
  await frame();
  await frame();
  await Promise.allSettled(moves().map(a=>a.finished));
  await frame();
  const percentile = (values,q) => [...values].sort((a,b)=>a-b)[Math.ceil(values.length*q)-1];
  const interval = percentile(idle,.5);
  return {
    frames:gaps.length, median_ms:percentile(gaps,.5), p95_ms:percentile(gaps,.95),
    max_ms:Math.max(...gaps), idle_ms:interval, command_p95_ms:percentile(commands,.95),
    estimated_misses:gaps.reduce((n,gap)=>n+Math.max(0,Math.round(gap/interval)-1),0),
    reads, transitions, wrappers:wrappers.length, baseline, peak, remaining:effects()-baseline,
    node_delta:count()-nodes, running:clock.playing || moves().length>0
  };
}

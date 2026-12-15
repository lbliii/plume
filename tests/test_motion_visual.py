"""Visual motion contracts. Seek real browser animations instead of sleeping."""

import base64
import json
import os
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from plume import motion
from plume.enhance import runtime_source
from plume.routes import RouteTree

api = pytest.importorskip("playwright.sync_api")
GALLERY = Path(__file__).resolve().parents[1] / "examples/motion"
PRESENCE = st.sampled_from(sorted(motion.PRESENCE))
CUT = st.integers(1, 95)
# Bounding box edges are in CSS pixels, opacity is on a 0–255 scale.
EPSILON = 0.6


@pytest.fixture(scope="module")
def browser():
    with api.sync_playwright() as pw:
        engine = getattr(pw, os.environ.get("PLUME_MOTION_BROWSER", "chromium"))
        try:
            instance = engine.launch()
        except api.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip(f"Playwright {engine.name} is not installed")
            raise
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    errors = []
    p = browser.new_page(viewport={"width": 480, "height": 360}, reduced_motion="no-preference")
    p.set_default_timeout(4000)
    p.on("pageerror", lambda error: errors.append(str(error)))
    p.set_content("""<style>
      body {margin:0}
      #tile {position:absolute; left:180px; top:125px; width:100px; height:70px;
             background:linear-gradient(45deg,navy,coral); --plume-distance-rise:65px;
             --plume-duration-fade:600ms; --plume-ease-enter:linear}
      .row {width:80px; height:36px; translate:7px 3px; transform-origin:25% 60%; background:teal}
      </style><main></main>""" + motion.inline())
    p.add_script_tag(content=runtime_source())
    p.add_script_tag(content=Path(__file__).with_name("motion_probe.js").read_text())
    yield p
    p.close()
    assert not errors


def continuous(a, b, context):
    assert len(a) == len(b)
    assert max(abs(x - y) for x, y in zip(a, b, strict=True)) <= EPSILON, (context, a, b)


@given(steps=st.lists(st.tuples(PRESENCE, CUT), min_size=2, max_size=7),
       alpha=st.integers(25, 100), offset=st.integers(-20, 20), rtl=st.booleans())
@example(steps=[("rise", 10), ("rise", 50)], alpha=100, offset=0, rtl=False)
@example(steps=[("scale", 20), ("panel-end", 50), ("fade", 90)], alpha=65, offset=12, rtl=True)
def test_replay_trajectory(page, steps, alpha, offset, rtl):
    trace = page.evaluate("args => probe.replay(...args)", [steps, alpha, offset, rtl])
    rest = trace["rest"]
    for i, frames in enumerate(trace["paths"]):
        if i:
            continuous(trace["cuts"][i-1], frames[0], ("handoff", i))
        else:
            assert frames[0][-1] == 0 and frames[0] != rest
            assert 0 < frames[1][-1] < rest[-1]
        continuous(frames[-1], rest, ("landing", i))
        # Linear timing gives an independent oracle for every intermediate
        # edge and alpha. A frozen frame or a midpoint flash must also fail.
        for j, frame in enumerate(frames[1:-1], 1):
            expected = [a + (b-a)*j/4 for a, b in zip(frames[0], rest, strict=True)]
            continuous(frame, expected, ("trajectory", i, j))
    continuous(trace["settled"], rest, "after cancellation")


@given(cuts=st.lists(CUT, min_size=1, max_size=6), zoom=st.sampled_from([1, .75, 1.5]),
       cascade=st.sampled_from([None, "scale", "rise", "fade"]))
@example(cuts=[30, 50], zoom=1, cascade=None)
@example(cuts=[20, 45], zoom=.75, cascade="rise")
@example(cuts=[37, 21], zoom=1.5, cascade="scale")
def test_reorder_trajectory(page, cuts, zoom, cascade):
    result = page.evaluate("args => probe.reorder(...args)", [cuts, zoom, cascade])
    for i, (old, start) in enumerate(result["swaps"]):
        continuous(old, start, ("keyed replacement", i))
    continuous(result["last"], result["rest"], "reorder landing")


@pytest.mark.parametrize("kind", ["confirm", "pending", "pulse", "blink"])
def test_feedback_respects_authored_opacity_and_scale(page, kind):
    rest, start, middle, last = page.evaluate("kind => probe.feedback(kind)", kind)
    continuous(rest, start, kind)
    assert middle != rest
    assert middle[-1] <= rest[-1]
    continuous(rest, last, kind)


@given(steps=st.lists(st.tuples(st.sampled_from(["pulse", "pending", "blink", "confirm", "rise"]), CUT),
                      min_size=2, max_size=6))
@example(steps=[("blink", 50), ("pending", 20), ("confirm", 50)])
def test_feedback_interruptions(page, steps):
    trace = page.evaluate("steps => probe.replay(steps, 40, 8, false)", steps)
    for i, frames in enumerate(trace["paths"]):
        if i:
            continuous(trace["cuts"][i-1], frames[0], ("feedback handoff", i))
        continuous(frames[-1], trace["rest"], ("feedback landing", i))


def test_panel_reversal_does_not_flash_or_replay_children(page):
    page.goto("about:blank")
    page.set_content(RouteTree.load(GALLERY).render("/prints/fold"))
    samples = page.evaluate("""() => {
        const trigger = document.querySelector('#inspect');
        const rows = [...document.querySelectorAll('.spec')];
        const sample = () => rows.map(el => Number(getComputedStyle(el).opacity)*255);
        trigger.click();
        for (const a of document.getAnimations()) a.currentTime = 52;
        const before = sample();
        trigger.click();
        const closing = sample();
        trigger.click();
        return [before, closing, sample()];
    }""")
    assert samples[0][0] > 0 and samples[0][-1] == 0
    continuous(samples[0], samples[1], "close during cascade")
    continuous(samples[0], samples[2], "reopen during cascade")


def pixels(page):
    return base64.b64encode(page.screenshot()).decode("ascii")


# Keep the more expensive raster comparisons separate from the full profile.
# Compare against the same engine's own resting image, never a golden file.
@settings(max_examples=8)
@given(kind=PRESENCE, cut=CUT, replacement=PRESENCE)
@example(kind="rise", cut=10, replacement="rise")
def test_painted_replay(page, tmp_path, kind, cut, replacement):
    # Keep both images on a composited layer. Promoting only the moving
    # tile changes subpixel edge antialiasing even at identical coordinates.
    page.evaluate("""() => {
        probe.tile(80, 8, false).style.willChange = 'opacity, scale, translate';
    }""")
    rest = pixels(page)
    page.evaluate("args => probe.enter(...args)", [kind, cut])
    interrupted = pixels(page)
    page.evaluate("kind => probe.enter(kind, 0)", replacement)
    start = pixels(page)
    page.evaluate("() => probe.seek(document.getElementById('tile'), 99.99)")
    last = pixels(page)
    distances = page.evaluate("images => probe.compare(images)", [rest, interrupted, start, last])
    if distances["movement"] <= 100 or distances["handoff"] >= 100 or distances["landing"] >= 100:
        # Preserve the minimized failing sequence without storing passing images.
        for name, png in (("rest", rest), ("interrupted", interrupted), ("restart", start), ("last", last)):
            (tmp_path / f"{name}.png").write_bytes(base64.b64decode(png))
        pytest.fail(f"Changed pixels {distances}. Compare frames in {tmp_path}")


def test_frame_pacing(page):
    """Catch snapbacks in real playback. Hardware budgets are opt-in."""
    samples = page.evaluate("""async () => {
        const el = probe.tile(100, 0, false);
        const frames = [];
        el.dataset.plumeMotion = "rise";
        PlumeMotion.enter(el);
        let replayed = false;
        for (let i = 0; i < 600; i++) {
            const stamp = await new Promise(requestAnimationFrame);
            const opacity = Number(getComputedStyle(el).opacity);
            frames.push([stamp, opacity, el.getBoundingClientRect().top]);
            if (!replayed && opacity > .12 && opacity < 1) {
                PlumeMotion.enter(el);
                replayed = true;
            }
            if (!el.getAnimations().length) break;
        }
        return frames;
    }""")
    assert any(0 < alpha < 1 for _, alpha, _ in samples), samples
    assert samples[-1][1] == 1
    gaps = []
    for (t0, a0, y0), (t1, a1, y1) in zip(samples, samples[1:]):
        gaps.append(t1-t0)
        # A delayed frame may advance proportionally, never reverse direction.
        assert -0.003 <= a1-a0 <= (t1-t0)/600 + .01, (t0, a0, t1, a1)
        assert y1 <= y0 + .1, (y0, y1)
    typical = sorted(gaps)[len(gaps)//2]
    print(f"Frame gaps in ms: median {typical:.1f}, max {max(gaps):.1f}, "
          f"above twice the median {sum(g > typical*2 for g in gaps)}")
    if budget := os.getenv("PLUME_MOTION_MAX_FRAME_MS"):
        assert max(gaps) <= float(budget), gaps


def test_initially_open_panel_can_reverse_its_page_entrance(page):
    samples = page.evaluate("""() => {
        const el = probe.tile(80, 0, false);
        el.dataset.plumeShow = 'opened';
        const start = probe.enter('panel-end', 38);
        PlumeMotion.show(el, false);
        const closing = [el.getBoundingClientRect().x, 255 * getComputedStyle(el).opacity];
        PlumeMotion.show(el, true);
        const reopening = [el.getBoundingClientRect().x, 255 * getComputedStyle(el).opacity];
        return [[start[0], start[4]], closing, reopening];
    }""")
    continuous(samples[0], samples[1], "interrupt page entrance")
    continuous(samples[0], samples[2], "reverse page entrance")


SCENES = [("/", 1450), ("/workspace", 1200), ("/product", 2400)]
ACTIONS = st.sampled_from(["play", "pause", "resume", "seek", "spring", "reverse", "rate"])


@pytest.fixture(scope="module")
def scenes():
    return RouteTree.load(GALLERY.parent / "choreography")


@pytest.fixture
def scene(browser, scenes, route):
    errors = []
    p = browser.new_page(viewport={"width": 1030, "height": 760}, reduced_motion="no-preference")
    p.set_default_timeout(5000)
    p.on("pageerror", lambda error: errors.append(str(error)))
    p.set_content(scenes.render(route))
    p.add_script_tag(content=Path(__file__).with_name("motion_probe.js").read_text())
    p.evaluate("window.clock = PlumeMotion.getTimeline(document.querySelector('main'))")
    yield p
    p.close()
    assert not errors


@pytest.mark.parametrize("route,duration", SCENES)
@given(steps=st.lists(st.tuples(ACTIONS, st.integers(0, 100)), min_size=2, max_size=9))
@example(steps=[("play", 63), ("reverse", 23), ("spring", 85), ("rate", 50), ("pause", 100)])
def test_scene_trajectory(scene, duration, steps):
    cuts = scene.evaluate("args => probe.travel(...args)", [duration, steps])
    for i, (before, after) in enumerate(cuts):
        assert before
        continuous(before, after, (i, steps))


def settle_layout(scene):
    # Wait for ResizeObserver and the resulting layout effects only. Timeline
    # tracks are paused deliberately and never resolve their finished promise.
    scene.evaluate("""async () => {
        const frame = () => new Promise(requestAnimationFrame);
        await frame();
        await frame();
        const moves = document.getAnimations().filter(a=>a.effect.target.hasAttribute('data-plume-key'));
        await Promise.allSettled(moves.map(a=>a.finished));
        await frame();
    }""")


@pytest.mark.parametrize("route,duration", SCENES)
@settings(max_examples=3)
@given(cut=st.integers(21, 79), width=st.sampled_from([375, 768, 1030]))
@example(cut=65, width=375)
@example(cut=42, width=1030)
def test_painted_scene(scene, tmp_path, duration, cut, width):
    scene.set_viewport_size({"width": width, "height": 760})
    scene.evaluate("clock.seek(0)")
    settle_layout(scene)
    rest = pixels(scene)
    scene.evaluate("v => clock.seek(v)", cut / 100)
    direct = pixels(scene)
    # Interrupt real forward travel, reverse, cross both boundaries and
    # return from the other direction. Include controls and untracked art.
    scene.evaluate(
        "([d,v]) => probe.travel(d, [['play', 78], ['reverse', 48], ['spring', 61]], v)",
        [duration, cut],
    )
    returned = pixels(scene)
    scene.evaluate("clock.seek(0)")
    images = [rest, direct, returned, pixels(scene)]
    distances = scene.evaluate("images => probe.compare(images)", images)
    if distances["movement"] < 1000 or max(distances["handoff"], distances["landing"]) > 100:
        for name, png in zip(("rest", "direct", "returned", "last"), images, strict=True):
            (tmp_path / f"{name}.png").write_bytes(base64.b64decode(png))
        pytest.fail(f"Changed scene pixels {distances}. Compare frames in {tmp_path}")


@pytest.mark.parametrize("route", [item[0] for item in SCENES])
def test_scene_controls_and_remount(scene):
    scene.select_option(".player select", "0.5")
    scene.click(".player .play")
    scene.wait_for_function("clock.progress > .06")
    assert scene.evaluate("clock.rate === .5 && clock.playing")
    scene.evaluate("""() => {
        const button = document.querySelector('.play');
        document.querySelector('.back').click();
        button.click();
        if (!clock.paused || clock.destination !== 0) throw Error('Lost direction');
        button.click();
    }""")
    scene.wait_for_function("!clock.playing && clock.progress === 0")
    scene.click(".player .play")
    scene.emulate_media(reduced_motion="reduce")
    scene.wait_for_function("!clock.playing && clock.progress === 1")
    scene.focus(".player input")
    scene.keyboard.press("Home")
    assert scene.evaluate("clock.progress === 0")
    scene.evaluate("""() => {
        window.owner = document.querySelector('main');
        owner.remove();
    }""")
    assert scene.evaluate("!PlumeMotion.getTimeline(owner) && !owner.getAnimations({subtree:true}).length")
    scene.evaluate("document.body.append(owner)")
    scene.click(".player .play")
    assert scene.evaluate("PlumeMotion.getTimeline(owner).progress === 1 && clock.progress === 0")


@pytest.mark.parametrize("route", ["/workspace"])
def test_scene_workspace_edits_survive_tools_and_updates(scene):
    scene.emulate_media(reduced_motion="reduce")
    scene.focus("#resize")
    scene.keyboard.press("ArrowRight")
    assert scene.get_attribute("#resize", "aria-valuenow") == "260"
    handle = scene.locator(".handle").first
    handle.drag_to(scene.locator(".handle").nth(2))
    assert scene.locator(".layers li").nth(2).get_attribute("data-plume-key") == "Sun"
    scene.focus('[data-plume-key="Sun"] .handle')
    scene.keyboard.press("ArrowUp")
    assert scene.locator(".layers li").nth(1).get_attribute("data-plume-key") == "Sun"
    assert scene.locator("#art-layers g").nth(3).get_attribute("data-art") == "Sun"
    scene.click("#inspect")
    scene.click(".deck")
    scene.click('[data-ink="#288176"]')
    scene.focus("#inks .close")
    scene.keyboard.press("Escape")
    assert scene.evaluate("document.activeElement.matches('.deck')")
    scene.fill("#opacity", "63")
    scene.evaluate("clock.seek(.39)")
    scene.click("#stream")
    scene.wait_for_selector(".updates [data-plume-motion]")
    assert scene.evaluate("clock.progress === .39")
    scene.click("#stream")
    scene.click("#inspect")
    assert scene.evaluate("clock.progress === 0")
    assert scene.locator('[data-art="Sun"]').evaluate("el => el.style.opacity === '0.63' && el.dataset.ink === '#288176'")
    scene.set_viewport_size({"width": 375, "height": 740})
    scene.click("#inspect")
    assert scene.input_value("#opacity") == "63"
    assert scene.evaluate("document.querySelector('.rail').inert")
    scene.click("#inspect")
    scene.click("#restore")
    assert scene.locator(".layers li").first.get_attribute("data-plume-key") == "Sun"
    assert scene.locator('[data-art="Sun"]').evaluate("el=>!el.hasAttribute('data-ink') && !el.style.opacity")


@pytest.mark.parametrize("route", ["/product"])
def test_scene_scroll_drag_and_spring(scene):
    scene.evaluate("document.querySelector('.stage').scrollTop = 260")
    scene.wait_for_function("clock.progress > .2 && clock.progress < .25")
    scene.select_option(".player select", "2")
    box = scene.locator(".optics").bounding_box()
    x, y = box["x"] + box["width"]*.35, box["y"] + box["height"]*.5
    scene.mouse.move(x, y)
    before = scene.evaluate("clock.progress")
    scene.mouse.click(x, y)
    assert scene.evaluate("!clock.playing && clock.progress") == before
    scene.mouse.down()
    scene.mouse.move(x + box["width"]*.24, y, steps=6)
    assert scene.evaluate("clock.progress > .54 && clock.progress < .62")
    scene.mouse.up()
    scene.wait_for_function("!clock.playing && clock.progress === .5")
    assert scene.get_attribute(".marks button:nth-child(2)", "aria-pressed") == "true"
    scene.set_viewport_size({"width": 375, "height": 845})
    scene.wait_for_function("""() => {
        const el = document.querySelector('.stage');
        return Math.abs(el.scrollTop - (el.scrollHeight - el.clientHeight)/2) <= 1;
    }""")
    assert scene.evaluate("clock.progress === .5")


@pytest.mark.parametrize("route", ["/"])
def test_scene_article_focus_and_stagger(scene):
    scene.evaluate("clock.seek(.62)")
    alpha = scene.locator("article p").evaluate_all("ps=>ps.map(p=>Number(getComputedStyle(p).opacity))")
    assert 0 < alpha[0] < 1 and alpha[1] == 0
    scene.focus("article")
    scene.evaluate("clock.seek(.2)")
    assert scene.evaluate("document.activeElement.matches('.read') && document.querySelector('article').inert")
    for width, fold in [(375, .32), (1280, .46)]:
        scene.set_viewport_size({"width": width, "height": 800})
        scene.evaluate("clock.seek(1)")
        assert scene.locator(".view").bounding_box()["width"] == pytest.approx(width*fold, abs=1)


def test_timeline_failed_swap_does_not_strand_siblings(page):
    errors = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""async () => {
        PlumeMotion.choreograph("book", {tracks:[
            {target:"page",frames:[{opacity:0},{opacity:1}]},
            {target:"title",frames:[{scale:0},{scale:1}]}
        ]});
        const group = document.createElement("div");
        group.innerHTML = '<section data-plume-timeline="book"><p data-plume-track="page"></p></section>' +
            '<section data-plume-timeline="book"><p data-plume-track="page"></p><b data-plume-track="title"></b></section>';
        document.body.append(group);
        await Promise.resolve();
        const [bad, good] = group.children;
        if (PlumeMotion.getTimeline(bad) || bad.getAnimations({subtree:true}).length) throw Error('Leaked effect');
        PlumeMotion.getTimeline(good).seek(.5);
        if (getComputedStyle(good.firstChild).opacity !== '0.5') throw Error('Uninitialized sibling');
    }""")
    assert len(errors) == 1 and "Plume timeline book" in errors[0]


@pytest.mark.parametrize("route,trigger,subject", [
    ("/", ".studies button:nth-child(2)", ".studies button:nth-child(2)"),
    ("/workspace", "#proof", ".paper"),
    ("/product", ".bench-toggle", ".lens-frame"),
])
def test_scene_shared_layout(scene, route, trigger, subject):
    if route == "/":
        scene.click(".notes")
        settle_layout(scene)
    before = scene.locator(subject).bounding_box()
    scene.click(trigger)
    scene.wait_for_function("s=>document.querySelector(s).getAnimations().length > 0", arg=subject)
    settle_layout(scene)
    assert scene.locator(subject).bounding_box() != before
    scene.emulate_media(reduced_motion="reduce")
    scene.click(trigger)
    assert scene.locator(subject).bounding_box() == pytest.approx(before, abs=.5)
    assert scene.locator(subject).evaluate("el=>!el.getAnimations().length")


@pytest.fixture
def layout_page(browser):
    p = browser.new_page(reduced_motion="no-preference")
    p.set_content("""<style>
        section {width:400px;height:300px;transform:scale(.8);position:relative}
        div {position:absolute;inset:0}
        b {display:block;position:absolute;left:10%;top:5%;width:110px;height:100px}
        .wide b {left:43%;top:55%;width:200px;height:72px}
        </style><section data-plume-layout="gallery"><div><b data-plume-key="photo"></b></div><div></div></section>
    """ + motion.inline(layout=True))
    yield p
    p.close()


@settings(max_examples=30)
@given(steps=st.lists(st.tuples(st.sampled_from(["toggle","replace","reparent"]), CUT), min_size=2, max_size=7))
@example(steps=[("replace", 30), ("toggle", 58), ("reparent", 81)])
def test_shared_layout_interruptions(layout_page, steps):
    cuts = layout_page.evaluate("""async steps => {
      const root = document.querySelector('section');
      const pose = () => {
        const {x,y,width,height} = root.querySelector('b').getBoundingClientRect();
        return [x,y,width,height];
      };
      root.className = '';
      await Promise.resolve();
      root.querySelector('b').getAnimations().forEach(a=>a.finish());
      await Promise.resolve();
      const cuts = [];
      for (const [action,percent] of steps) {
        const before = pose(), old = root.querySelector('b');
        const change = () => {
          root.classList.toggle('wide');
          if (action==='replace') old.replaceWith(old.cloneNode());
          if (action==='reparent') {
            const [a,b] = root.children;
            (a.contains(old) ? b : a).append(old);
          }
        };
        if (action==='toggle') PlumeMotion.layout(root,change);
        else change();
        await Promise.resolve();
        const effects = root.querySelector('b').getAnimations();
        if (effects.length !== 1) throw Error('Missing or competing layout effects');
        const [move] = effects;
        move.pause();
        move.currentTime = 0;
        cuts.push([before,pose()]);
        move.currentTime = move.effect.getTiming().duration*percent/100;
      }
      const el = root.querySelector('b'), [last] = el.getAnimations();
      last.finish();
      const landing = pose();
      last.cancel();
      cuts.push([landing,pose()]);
      return cuts;
    }""", steps)
    for index, (old, new) in enumerate(cuts):
        continuous(old, new, (index, steps))


@pytest.mark.parametrize("route,selector,position,goal", [
    ("/", ".read", .52, 1),
    ("/workspace", "#inspect", .12, .5),
])
def test_scene_partial_seek_opens_visible_control(scene, selector, position, goal):
    scene.emulate_media(reduced_motion="reduce")
    scene.evaluate("p=>clock.seek(p)", position)
    assert scene.get_attribute(selector, "aria-expanded") == "false"
    scene.click(selector)
    assert scene.get_attribute(selector, "aria-expanded") == "true"
    assert scene.evaluate("clock.progress") == goal
    scene.click(selector)
    assert scene.evaluate("clock.progress") == 0


def test_layout_scope_follows_attribute_and_parent_opt_out(layout_page):
    layout_page.evaluate("""async () => {
        const root=document.querySelector("section"), photo=root.querySelector("b");
        async function check(n) {
            await Promise.resolve();
            if (photo.getAnimations().length!==n) throw Error("Expected "+n+" layout effects");
        }
        root.className="wide";
        await check(1);
        root.removeAttribute("data-plume-layout");
        await check(0);
        root.className="";
        await check(0);
        root.dataset.plumeLayout="again";
        await check(0);
        root.className="wide";
        await check(1);
        document.body.dataset.plumeMotion="none";
        await check(0);
        root.className="";
        await check(0);
        delete document.body.dataset.plumeMotion;
        await check(0);
        root.className="wide";
        await check(1);
    }""")


def test_layout_duplicate_opt_out_and_teardown(layout_page):
    layout_page.evaluate("""async () => {
      const root = document.querySelector('section'), el = root.querySelector('b');
      const duplicate = el.cloneNode();
      root.append(duplicate);
      root.className='wide';
      await Promise.resolve();
      if (el.getAnimations().length) throw Error('Duplicate keys matched');
      duplicate.remove();
      await Promise.resolve();
      root.className='';
      await Promise.resolve();
      if (!el.getAnimations().length) throw Error('Missing transition');
      root.dataset.plumeMotion='none';
      await Promise.resolve();
      if (el.getAnimations().length) throw Error('Unexpected opted-out animation');
      delete root.dataset.plumeMotion;
      await Promise.resolve();
      root.className='wide';
      await Promise.resolve();
      root.remove();
      await Promise.resolve();
      if (el.getAnimations().length) throw Error('Leaked detached effect');
    }""")


@pytest.mark.parametrize("fallback", [False, True])
def test_sequential_tracks_release_property_on_reverse(page, fallback):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    actual = page.evaluate("""fallback => {
        const root = document.querySelector('main');
        root.dataset.plumeTimeline = 'light';
        root.innerHTML = '<b data-plume-track="lamp"></b>';
        const lamp = root.firstChild;
        if (fallback) lamp.animate=undefined;
        const fade = (a,b) => ({tracks:[{target:'lamp',frames:[{opacity:a},{opacity:b}]}]});
        PlumeMotion.choreograph('light',{clips:[
          {name:'down',at:.6,clip:fade(1,0)},
          {name:'up',end:.4,clip:fade(0,1)}
        ]});
        const c=PlumeMotion.getTimeline(root);
        return [0,.1,.5,.7,1,.7,.5,.1,0].map(p=>{
          c.seek(p);
          return Number(getComputedStyle(lamp).opacity);
        });
    }""", fallback)
    expected = [0,0,1,1,0,1,1,0,0] if fallback else [0,.25,1,.75,0,.75,1,.25,0]
    assert actual == pytest.approx(expected, abs=.001)


def test_composed_timeline_markers_and_validation(page):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""() => {
      const {choreograph,getTimeline} = PlumeMotion;
      const root = document.querySelector('main');
      root.dataset.plumeTimeline = 'story';
      root.innerHTML = '<b data-plume-track="title"></b><b data-plume-track="line"></b><b data-plume-track="line"></b>';
      const fade = target => ({tracks:[{target,frames:[{opacity:0},{opacity:1}]}]});
      const chapter = {sequence:[
        {name:'heading',clip:fade('title')},
        {name:'copy',weight:3,clip:{...fade('line'),markers:{middle:.5}}}
      ]};
      const nested = {clips:[{name:'main',at:.2,clip:chapter}]};
      const cycle = {clips:[]};
      cycle.clips.push({name:'loop',clip:cycle});
      const bad = fade('line');
      bad.tracks[0].stagger=.1;
      for (const spec of [cycle,{...nested,tracks:fade('title').tracks},
           {...nested,markers:{main:.3}}, {sequence:[{name:'bad',weight:0,clip:chapter}]},
           {clips:[{name:'bad',end:.5,clip:bad}]}]) {
        let failed=false;
        try {choreograph('story',spec)} catch(e) {failed=e instanceof TypeError || e instanceof RangeError}
        if (!failed || getTimeline(root)) throw Error('Invalid clip accepted');
      }
      choreograph('story',nested);
      const c=getTimeline(root);
      c.seek('main.copy.middle');
      if (Math.abs(c.progress-.7)>1e-9 || getComputedStyle(root.firstChild).opacity!=='1' ||
          Math.abs(Number(getComputedStyle(root.lastChild).opacity)-.5)>.001) throw Error('Bad local time');
      c.to('main.heading.start');
      if (c.destination!==.2) throw Error('Bad target');
      try {c.seek('typo');throw Error('Missing marker accepted')} catch(e) {if (!(e instanceof RangeError)) throw e}
      if (!c.playing || c.destination!==.2) throw Error('Failed seek changed playback');
    }""")


def test_timeline_without_web_animations(page):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""async () => {
        const el = document.createElement("section");
        el.dataset.plumeTimeline = "quiet";
        el.innerHTML = '<i data-plume-track="art" style="opacity:.6"></i>';
        const art = el.firstChild;
        el.animate = art.animate = undefined;
        document.body.append(el);
        PlumeMotion.choreograph("quiet", {
            tracks:[{target:"art",frames:[{opacity:.3},{opacity:1}]}]
        });
        const c = PlumeMotion.getTimeline(el);
        if (art.style.opacity !== '0.3') throw Error("Missing initial frame");
        c.play();
        if (c.playing || art.style.opacity !== '1') throw Error("Missing fallback frame");
        el.remove();
        await Promise.resolve();
        if (art.style.opacity !== '0.6') throw Error("Leaked inline styles");
    }""")


def test_timeline_validation_nested_scope_and_cleanup(page):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""() => {
        const root = document.querySelector('main');
        root.dataset.plumeTimeline = 'book';
        root.innerHTML = '<b data-plume-track="line"></b><b data-plume-track="line"></b>' +
          '<div data-plume-timeline="nested"><b data-plume-track="line"></b></div>';
    }""")
    page.evaluate("""() => {
        const {choreograph,getTimeline} = PlumeMotion;
        const root = document.querySelector('main');
        const line = {target:'line',frames:[{opacity:0},{opacity:1}]};
        function reject(fn) {
          try { fn(); } catch(e) {
            if (e instanceof TypeError || e instanceof RangeError) return;
            throw e;
          }
          throw Error('Expected a rejected definition or command');
        }
        reject(()=>choreograph(undefined, {tracks:[line]}));
        for (const tracks of [[line,line], [{...line,end:0}], [{...line,stagger:.1}],
                              [{...line,target:'missing'}], [{...line,at:NaN}], [{...line,target:null}]]) {
          reject(()=>choreograph('book',{tracks}));
          if (getTimeline(root)) throw Error('Failed mount leaked a controller');
        }
        choreograph('book', {tracks:[{...line,end:.75,stagger:.25}]});
        const c = getTimeline(root);
        reject(()=>choreograph('book',{tracks:[line]}));
        reject(()=>c.seek(-1));
        reject(()=>{c.rate=0});
        reject(()=>c.to(Infinity));
        c.seek(.375);
        const lines = [...root.querySelectorAll('b')];
        if (lines[2].getAnimations().length || getComputedStyle(lines[0]).opacity !== '0.5' ||
            Math.abs(Number(getComputedStyle(lines[1]).opacity)-1/6) > .001) throw Error('Stagger or scope');
        c.play();
        c.reverse();
        if (c.destination !== 0) throw Error('Wrong direction');
        window.dispatchEvent(new Event('pagehide'));
        if (c.playing || c.progress !== 0) throw Error('Background playback');
    }""")


@pytest.fixture
def metrics(scene):
    # CDP is optional. The same workload and structural checks run on WebKit.
    if scene.context.browser.browser_type.name != "chromium":
        yield lambda: {}
        return
    session = scene.context.new_cdp_session(scene)
    session.send("Performance.enable")

    def sample():
        session.send("HeapProfiler.collectGarbage")
        wanted = {"LayoutCount", "RecalcStyleCount", "JSHeapUsedSize", "Nodes", "JSEventListeners"}
        return {m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]
                if m["name"] in wanted}

    yield sample
    session.detach()


@pytest.mark.parametrize("route", [item[0] for item in SCENES])
@settings(max_examples=int(os.environ.get("PLUME_PERF_EXAMPLES", "3")))
@given(steps=st.lists(st.tuples(ACTIONS, st.integers(0, 100)), min_size=5, max_size=10))
@example(steps=[("play", 0)] * 8)
@example(steps=[("play", 1), ("reverse", 2), ("spring", 81), ("pause", 2), ("resume", 15), ("rate", 90)])
def test_scene_performance(scene, route, metrics, steps):
    hold = int(os.environ.get("PLUME_PERF_HOLD_FRAMES", "3"))
    assert hold > 0
    before = metrics()
    probe = Path(__file__).with_name("scene_performance.js").read_text()
    stats = scene.evaluate(probe, {"steps": steps, "hold": hold})
    after = metrics()
    stats.update({key: after[key] - start for key, start in before.items()})
    record = {"route": route, "engine": scene.context.browser.browser_type.name, "steps": steps, **stats}
    print(json.dumps(record))
    if path := os.getenv("PLUME_PERF_REPORT"):
        with Path(path).open("a", encoding="utf-8") as report:
            report.write(json.dumps(record) + "\n")
    # Changing inputs and resize notifications may measure. Free-running
    # frames must not trigger a fresh FLIP for every animated property.
    assert stats["transitions"] > 0
    assert stats["frames"] == len(steps)*hold
    assert stats["reads"] <= (stats["wrappers"]+1)*(len(steps)*4+2), stats
    assert stats["peak"] <= stats["baseline"]+stats["wrappers"]
    assert stats["remaining"] == 0 and stats["node_delta"] == 0 and not stats["running"]
    if budget := os.getenv("PLUME_MOTION_MAX_FRAME_MS"):
        assert stats["max_ms"] <= float(budget)
    if budget := os.getenv("PLUME_PERF_P95_MS"):
        assert stats["p95_ms"] <= float(budget)
    if budget := os.getenv("PLUME_PERF_LISTENER_DELTA"):
        assert "JSEventListeners" in stats, "Listener measurements require Chromium"
        assert stats["JSEventListeners"] <= int(budget)
    if budget := os.getenv("PLUME_PERF_HEAP_BYTES"):
        assert "JSHeapUsedSize" in stats, "Heap measurements require Chromium"
        assert stats["JSHeapUsedSize"] <= int(budget)

@pytest.mark.parametrize("fallback", [False, True])
def test_timeline_track_lifecycle(page, fallback):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""async fallback => {
        const root = document.querySelector('main');
        root.dataset.plumeTimeline = 'stack';
        root.innerHTML = '<b data-plume-track="tile" style="opacity:.8"></b>';
        if (fallback) Element.prototype.animate = undefined;
        let setups = 0, cleanups = 0, notifications = 0;
        const {choreograph, refreshTimeline, disposeTimeline, getTimeline} = PlumeMotion;
        choreograph("stack", {tracks:[{target:"tile", frames:[{opacity:0},{opacity:1}]}],
          setup({clock}) {
            setups++;
            clock.subscribe(() => notifications++);
            return () => cleanups++;
          }});
        const clock = getTimeline(root);
        clock.rate = .5;
        clock.seek(.75);
        if (!fallback) { clock.reverse(); clock.pause(); }
        const before = notifications;
        const old = root.firstChild, fresh = document.createElement("b");
        fresh.style.opacity = ".8";
        fresh.dataset.plumeTrack = "tile";
        old.replaceWith(fresh);
        await Promise.resolve();
        if (old.getAnimations().length || old.style.opacity !== "0.8") throw Error("Orphaned track");
        if (getComputedStyle(fresh).opacity !== (fallback ? "1" : "0.75")) throw Error("Stale frame");
        if (clock !== getTimeline(root) || setups !== 1 || notifications !== before ||
            clock.rate !== .5 || (!fallback && (!clock.paused || clock.destination !== 0))) {
          throw Error("Rebinding disturbed playback");
        }
        const effect = fresh.getAnimations()[0];
        fresh.textContent = "Edit";
        await Promise.resolve();
        if (fresh.getAnimations()[0] !== effect) throw Error("Rebound a text edit");
        fresh.remove();
        await Promise.resolve();
        if (fresh.getAnimations().length || fresh.style.opacity !== "0.8") throw Error("Detached effect");
        root.append(fresh);
        await Promise.resolve();
        if (getComputedStyle(fresh).opacity !== (fallback ? "1" : "0.75")) throw Error("Recovery");
        disposeTimeline(root);
        disposeTimeline(root);
        fresh.replaceWith(fresh.cloneNode(true));
        await Promise.resolve();
        if (getTimeline(root) || cleanups !== 1) throw Error("Disposal was not durable");
        const next = refreshTimeline(root);
        if (!next || next === clock || setups !== 2) throw Error("Failed explicit remount");
        root.removeAttribute('data-plume-timeline');
        await Promise.resolve();
        if (getTimeline(root) || cleanups !== 2) throw Error("Changed ownership");
    }""", fallback)


def test_atomic_replay_and_isolated_registration(page):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""() => {
        document.body.innerHTML = '<div data-plume-timeline="story"></div>' +
          '<main data-plume-timeline="story"><i data-plume-track="ink"></i></main>';
        const root = document.querySelector('main');
        PlumeMotion.choreograph('story', {
          markers:{chapter:.4}, tracks:[{target:'ink',frames:[{opacity:0},{opacity:1}]}]
        }, {isolate:true});
        window.timeline = PlumeMotion.getTimeline(root);
        window.seen = [];
        timeline.subscribe(p => seen.push(p));
        seen.length = 0;
        timeline.replay('chapter');
        if (!timeline.playing || String(seen) !== '0.4') throw Error('Non-atomic start');
        const ink = root.firstChild;
        ink.replaceWith(ink.cloneNode(true));
        if (PlumeMotion.refreshTimeline(root) !== timeline || !timeline.playing ||
            ink.getAnimations().length) throw Error('Interrupted playback');
    }""")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function("!timeline.playing")
    assert page.evaluate("""() => {
        seen.length = 0;
        timeline.replay('chapter');
        return [seen, timeline.destination, timeline.playing];
    }""") == [[1], 1, False]



@given(swaps=st.lists(st.tuples(st.integers(1, 99), st.booleans()), min_size=2, max_size=8))
@settings(max_examples=16, deadline=None)
def test_timeline_partial_swaps_preserve_owned_effects(page, swaps):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    page.evaluate("""async swaps => {
        const {getTimeline, choreograph} = PlumeMotion;
        const root = document.querySelector("main");
        if (!getTimeline(root)) {
          root.dataset.plumeTimeline = "pairs";
          root.innerHTML = '<u data-plume-track="title"></u><i data-plume-track="line"></i>' +
            '<i data-plume-track="line"></i>';
          const frames = [{opacity:0},{opacity:1}];
          choreograph("pairs", {tracks:[
            {target:"title",frames}, {target:"line",frames,end:.75,stagger:.25}
          ]});
        }
        const clock = getTimeline(root);
        const title = root.firstElementChild.getAnimations()[0];
        for (const [percent, replace] of swaps) {
          const p = percent / 100;
          clock.seek(p);
          const old = root.lastElementChild;
          if (replace) old.replaceWith(old.cloneNode());
          else root.insertBefore(old, root.querySelector("i"));
          await Promise.resolve();
          if (replace && old.getAnimations().length) throw Error("Detached animation");
          if (getTimeline(root) !== clock || clock.progress !== p ||
              root.firstElementChild.getAnimations()[0] !== title) throw Error("Unrelated reset");
          root.querySelectorAll("i").forEach((el,i) => {
            const opacity = Math.min(1,Math.max(0,(p-i*.25)/.75));
            if (el.getAnimations().length !== 1 ||
                Math.abs(Number(getComputedStyle(el).opacity)-opacity) > .001) {
              throw Error("Incorrect stagger after a partial swap");
            }
          });
        }
    }""", swaps)


def test_timeline_setup_can_dispose_and_subscribers_can_redirect(page):
    page.add_script_tag(content=list(motion.assets(timeline=True).values())[1][0])
    assert page.evaluate("""() => {
        const root = document.querySelector('main');
        root.dataset.plumeTimeline = 'chapter';
        root.innerHTML = '<b data-plume-track="ink"></b>';
        let cleanups = 0, first = true;
        PlumeMotion.choreograph('chapter', {
          tracks:[{target:'ink',frames:[{opacity:0},{opacity:1}]}],
          setup({root}) {
            if (first) PlumeMotion.disposeTimeline(root);
            first = false;
            return () => cleanups++;
          }
        });
        const c = PlumeMotion.refreshTimeline(root);
        const seen = [];
        c.subscribe(p => { if (p === .4) c.seek(.7); });
        c.subscribe(p => seen.push(p));
        c.seek(.4);
        PlumeMotion.disposeTimeline(root);
        return [cleanups, seen, root.getAnimations({subtree:true}).length];
    }""") == [2, [0, .7], 0]

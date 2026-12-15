"""Visual motion contracts. Seek real browser animations instead of sleeping."""

import base64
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

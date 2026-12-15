"""Browser contracts for motion. Hosted cases use a temporary loopback server with bundled assets."""

import json
from importlib.resources import files
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from plume import motion
from plume.enhance import runtime_source
from plume.routes import RouteTree

api = pytest.importorskip("playwright.sync_api")
GALLERY = Path(__file__).resolve().parents[1] / "examples/motion"


@pytest.fixture(scope="module")
def browser():
    with api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except api.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Playwright Chromium is not installed")
            raise
        yield b
        b.close()


@pytest.fixture
def page(browser):
    errors = []
    p = browser.new_page(reduced_motion="no-preference")
    p.set_default_timeout(4000)
    p.on("pageerror", lambda error: errors.append(str(error)))
    yield p
    p.close()
    assert not errors


def test_blade_cascade_reverse_focus_and_preference_change(page):
    page.set_content(RouteTree.load(GALLERY).render("/prints/fold"))
    delays = page.evaluate("""() => {
        document.querySelector('#inspect').click();
        return Array.from(document.querySelectorAll('.spec'), el=>[
            el.getAnimations()[0].effect.getTiming().delay,
            getComputedStyle(el).getPropertyValue("--plume-x").trim()
        ]);
    }""")
    assert delays == [[0, "0px"], [35, "0px"], [70, "0px"]]
    assert page.evaluate("""() => {
        const el=document.querySelector('#tools'), button=document.querySelector('#inspect');
        const a=el.getAnimations()[0];
        a.currentTime=100;
        button.click();
        const inert=el.inert;
        button.click();
        return inert && !el.inert && !el.hidden && el.getAnimations()[0]===a;
    }""")
    page.wait_for_function("!document.getAnimations().length")
    page.locator("#close").focus()
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "inspect"
    assert page.get_attribute("#inspect", "aria-expanded") == "false"
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function("document.querySelector('#tools').hidden")
    page.click("#inspect")
    assert page.is_visible("#tools")
    assert page.evaluate("document.getAnimations().length") == 0


def test_swap_is_synchronous_cancelable_and_moves_only_keyed_rows(page):
    rows = '<li data-plume-key="a">a</li><li data-plume-key="b">b</li>'
    page.set_content(f'<ol data-plume-group="reorder"><!--plume:rows-->{rows}<!--/plume:rows--></ol>')
    page.add_script_tag(content=runtime_source())
    page.evaluate("document.addEventListener('plume:before-swap',e=>e.preventDefault(),{once:true})")
    assert page.evaluate("Plume.swap('rows','')") is False
    page.add_script_tag(content=(files("plume") / "runtime/motion.js").read_text())
    assert page.evaluate("""() => {
        const nodes=Array.from(document.querySelectorAll('li')).reverse();
        return Plume.swap('rows',nodes.map(el=>el.outerHTML).join('')) &&
          document.querySelector('li').textContent==='b' && document.getAnimations().length===2;
    }""")
    assert page.evaluate("""() => {
        Plume.swap('rows','<li data-plume-key="a">a</li>'.repeat(2));
        return document.getAnimations().length;
    }""") == 0


def test_live_append_trim_and_burst_do_not_replay_survivors(page):
    config = {"v": 1, "url": "/", "subs": {"feed": {"el": "feed", "mode": "append", "keep": 2}}}
    markup = '<div id="feed"><i>0</i></div><script type="application/json" data-plume-live>' + json.dumps(config) + '</script>'
    page.route("http://plume.test/**", lambda r: r.fulfill(content_type="text/html", body=markup + motion.inline()))
    page.goto("http://plume.test/")
    page.evaluate("() => {window.EventSource = class extends EventTarget { close(){} }}")
    page.add_script_tag(content=(files("plume") / "static/plume-live.js").read_text())
    assert page.evaluate("""() => {
        const append=i=>PlumeLive.apply({m:'append',s:'feed',html:'<i data-plume-motion="fade">'+i+'</i>'});
        append(1);
        const n=document.getAnimations().length;
        append(2); append(3);
        return [n,document.getAnimations().length,document.querySelector('#feed').textContent];
    }""") == [1, 0, "23"]


def test_scene_teardown_and_subtree_opt_out(page):
    page.set_content('<main><b data-plume-scene="art"></b><div data-plume-motion="none"><i data-plume-motion="pulse"></i></div></main>' + motion.inline())
    assert page.evaluate("""() => {
        window.stops=0;
        PlumeMotion.register("art", ({root,animate})=>{
          animate(root,[{opacity:.6},{opacity:1}],{duration:2000});
          return ()=>stops++;
        });
        return document.getAnimations().length;
    }""") == 1
    page.evaluate("document.querySelector('main').remove()")
    page.wait_for_function("window.stops===1")


@pytest.mark.parametrize("version", ["2.0.10", "4.0.2"])
def test_hosted_gallery_uses_one_transition_then_respects_reduced_motion(page, version):
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app
    from pounce.testing import TestServer

    with TestServer(route_app(GALLERY, managed_assets="bundle", htmx_version=version)) as server:
        page.goto(server.url + "/")
        page.evaluate("""() => {
            window.shell = document.querySelector('header');
            window.snapshots = 0;
            const start = document.startViewTransition.bind(document);
            document.startViewTransition = (...args) => {
                snapshots++;
                const transition = start(...args);
                transition.ready.then(() => window.ready = true);
                return transition;
            };
        }""")
        old = page.locator('[data-plume-key="fold"]').evaluate("el=>el.style.viewTransitionName")
        page.click('[href="/prints/fold"]')
        page.wait_for_function("window.ready")
        assert page.evaluate("snapshots") == 1
        assert old.startswith("plume-")
        assert page.locator(".art").evaluate("el=>el.style.viewTransitionName") == old
        assert page.evaluate("window.shell === document.querySelector('header')")
        page.emulate_media(reduced_motion="reduce")
        page.click(".return")
        page.wait_for_selector(".collection")
        assert page.evaluate("window.snapshots") == 1


@pytest.mark.parametrize("version", ["2.0.10", "4.0.2"])
def test_arrival_on_a_boosted_slot_with_a_quiet_start(page, tmp_path, version):
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app
    from pounce.testing import TestServer

    head = '@plume 1\ntitle = "Test"\n@layout\n'
    (tmp_path / "_layout.plume").write_text(head + '<main>{% block content %}{% end %}</main>')
    (tmp_path / "page.plume").write_text(head + '<a href="/more">More</a>')
    (tmp_path / "more").mkdir()
    (tmp_path / "more/page.plume").write_text(head + '<p data-plume-motion="rise">Hello</p>')
    with TestServer(route_app(tmp_path, managed_assets="bundle", htmx_version=version)) as server:
        page.goto(server.url + "/")
        page.evaluate("""() => {
            window.arrivals = 0;
            const animate = Element.prototype.animate;
            Element.prototype.animate = function(...args) {
                if (this.dataset.plumeMotion === "rise") arrivals++;
                return animate.apply(this, args);
            };
        }""")
        page.click("a")
        page.wait_for_function("window.arrivals > 0")
        assert page.evaluate("window.arrivals") == 1


@pytest.mark.parametrize("version", ["2.0.10", "4.0.2"])
def test_choreography_mounts_across_boosted_layouts(page, version):
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app
    from pounce.testing import TestServer

    app = route_app(GALLERY.parent / "choreography", managed_assets="bundle", htmx_version=version)
    with TestServer(app) as server:
        page.goto(server.url + "/")
        page.evaluate("window.shell = document.querySelector('.menu')")
        page.click(".read")
        page.wait_for_function("PlumeMotion.getTimeline(document.querySelector('main')).playing")
        for target in ("atelier", "orbit", "strata"):
            page.evaluate("window.old = document.querySelector('main')")
            page.click(f'[data-link="{target}"]')
            page.wait_for_selector(f'[data-plume-timeline="{target}"]')
            page.wait_for_function("!!PlumeMotion.getTimeline(document.querySelector('main'))")
            assert page.evaluate("window.shell === document.querySelector('.menu')")
            assert page.evaluate("!PlumeMotion.getTimeline(old) && !old.getAnimations({subtree:true}).length")
            page.focus(".player input")
            page.keyboard.press("End")
            assert page.inner_text(".player output") == "100%"


def test_choreography_guide_standalone(page):
    from plume import Page

    guide = (GALLERY.parents[1] / "docs/motion.md").read_text()
    snippet = guide.split("## Choreograph a scene", 1)[1].split("@plume 1", 1)[1].split("```")[0]
    page.emulate_media(reduced_motion="reduce")
    page.set_content(Page.from_string("@plume 1" + snippet).render_document())
    for alpha in (1, .4):
        page.click("button")
        assert page.locator("p").evaluate_all(
            "lines => lines.map(el => Number(getComputedStyle(el).opacity))"
        ) == [alpha, alpha]


def test_alpine_owns_its_visibility(page, tmp_path):
    pytest.importorskip("chirp.ext.alpine_islands")
    from plume.chirp_plugin import route_app
    from pounce.testing import TestServer

    (tmp_path / "page.plume").write_text('''@plume 1
title = "Island"
@layout
<div id="pad" plume-island="panel">
  <button id="flip">Toggle</button>
  <section plume-show="open" data-plume-motion="panel-end">Contents</section>
</div>
@islands
[panel]
root = "pad"
state = { open = "bool" }
[[panel.on]]
event = "click"
element = "flip"
do = "toggle"
field = "open"
''')
    with TestServer(route_app(tmp_path, managed_assets="bundle")) as server:
        page.goto(server.url + "/")
        page.wait_for_function("window.Alpine && window.PlumeMotion")
        page.click("#flip")
        page.wait_for_selector("section")
        page.wait_for_function("document.querySelector('section').getAnimations().length > 0")
        page.click("#flip")
        page.wait_for_selector("section", state="hidden")
        assert not page.locator("section").evaluate("el=>el.hidden")


def test_standalone_study_keyboard_and_cleanup(page):
    from plume import Page
    page.set_content(Page.load(GALLERY.parent / "motion-study/page.plume").render_document())
    page.focus("#spread")
    page.keyboard.press("End")
    assert page.inner_text("output") == "100%"
    page.click("#release")
    page.wait_for_function("document.querySelector('output').value === '50%'")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_selector("#controls", state="hidden")
    page.click("#inspect")
    assert page.is_visible("#notes")
    assert page.evaluate("document.getAnimations().length") == 0


# Use the project's Hypothesis profiles. Shrinking leaves a replayable list of
# actions. Seek animations to controlled fractions instead of racing a timer.
@given(actions=st.lists(st.sampled_from([
    "toggle", "close", "reverse", "midpoint", "cancel", "finish", "reduce",
    "restore", "rotate", "prepend", "delete", "cancel-swap",
]), min_size=2, max_size=28))
@example(actions=["toggle", "midpoint", "close", "toggle", "rotate", "reduce", "restore"])
@example(actions=["toggle", "reverse", "reverse", "cancel", "close", "prepend", "cancel-swap"])
def test_motion_fuzz(page, actions):
    # New document and JS realm on every example, also during shrinking.
    page.emulate_media(reduced_motion="no-preference")
    page.goto("about:blank")
    page.set_content(RouteTree.load(GALLERY).render("/prints/fold"))
    page.add_script_tag(content=runtime_source())
    page.evaluate("""() => {
        const ol = document.createElement('ol');
        ol.dataset.plumeGroup = 'reorder';
        ol.innerHTML = '<!--plume:items--><!--/plume:items-->';
        document.body.append(ol);
        window.swapItems = keys => Plume.swap('items', keys.map(key =>
            '<li data-plume-key="'+key+'" data-plume-motion="rise">'+key+'</li>').join(''));
        window.state = () => {
            const tools = document.querySelector('#tools');
            return [
                document.querySelector('#inspect').getAttribute('aria-expanded') === 'true',
                Array.from(ol.children, el => Number(el.dataset.plumeKey)),
                !tools.hidden && !tools.inert,
                !tools.contains(document.activeElement)
            ];
        };
    }""")
    opened = False
    keys = [1, 2, 3]
    page.evaluate("keys => swapItems(keys)", keys)
    for i, action in enumerate(actions):
        if action in ("toggle", "reverse"):
            page.evaluate("""reverse => {
                const trigger = document.querySelector('#inspect');
                trigger.focus();
                trigger.click();
                if (reverse) trigger.click();
            }""", action == "reverse")
            if action == "toggle":
                opened = not opened
        elif action == "close" and opened:
            page.evaluate("""() => {
                const close = document.querySelector('#close');
                close.focus();
                close.click();
            }""")
            assert page.evaluate("document.activeElement.id") == "inspect"
            opened = False
        elif action in ("reduce", "restore"):
            reduce = action == "reduce"
            page.emulate_media(reduced_motion="reduce" if reduce else "no-preference")
            if reduce:
                page.wait_for_function("!document.getAnimations().length")
        elif action in ("midpoint", "cancel", "finish"):
            page.evaluate("""op => {
                for (const a of document.getAnimations()) {
                    if (op === 'midpoint') a.currentTime = a.effect.getTiming().duration / 2;
                    else a[op]();
                }
            }""", action)
        elif action == "cancel-swap":
            assert not page.evaluate("""() => {
                document.addEventListener('plume:before-swap', e => e.preventDefault(), {once:true});
                return swapItems([999]);
            }""")
        elif action in ("rotate", "prepend", "delete"):
            if action == "rotate":
                keys = keys[1:] + keys[:1]
            elif action == "prepend":
                keys.insert(0, i + 4)
            else:
                keys = keys[:-1]
            assert page.evaluate("keys => swapItems(keys)", keys)
        assert page.evaluate("state()") == [opened, keys, opened, True]
    page.evaluate("document.getAnimations().forEach(a => a.finish())")
    page.wait_for_function("""opened => {
        const el = document.querySelector('#tools');
        return !document.getAnimations().length && !el.inert && el.hidden !== opened;
    }""", arg=opened)
    assert page.evaluate("state()") == [opened, keys, opened, True]

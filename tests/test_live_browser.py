"""Live runtime after Back: a bfcache restore or an htmx history restore re-subscribes from the last event applied.

A fake EventSource records the URLs the runtime opens, so no server is needed. Skipped without Playwright.
"""

from importlib.resources import files

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

JS = (files("plume") / "static" / "plume-live.js").read_text(encoding="utf-8")

FAKE_ES = """
window.__es = [];
window.EventSource = class {
  constructor(url) { this.url = url; this.readyState = 1; this.l = {}; window.__es.push(this); }
  addEventListener(t, f) { this.l[t] = f; }
  close() { this.readyState = 2; this.closed = true; }
};
window.__emit = (i, id, msg) => window.__es[i].l.plume({ lastEventId: String(id), data: JSON.stringify(msg) });
"""

def manifest(url, since):
    body = '{"v":1,"url":"%s","since":%d,"subs":{"feed":{"el":"feed","mode":"append","keep":null}}}' % (url, since)
    return '<script type="application/json" data-plume-live>' + body + '</' + 'script>'


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.add_init_script(FAKE_ES)
    pg.route("http://plume.test/**", lambda r: r.fulfill(content_type="text/html", body='<div id="feed"></div>' + manifest("/runs/1", 3)))
    pg.goto("http://plume.test/runs/1")
    pg.add_script_tag(content=JS)
    pg.wait_for_function("window.__es.length === 1")
    yield pg
    ctx.close()


def urls(page):
    return page.evaluate("window.__es.map(e => e.url)")


def test_bfcache_restore_resumes_from_the_last_event_not_the_page_load(page):
    assert "since=3" in urls(page)[0]
    page.evaluate("window.__emit(0, 9, { m: 'append', s: 'feed', html: '<i>row</i>' })")
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))")
    assert page.evaluate("window.__es[0].closed") is True
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    assert len(urls(page)) == 2
    assert "since=9" in urls(page)[1]


def test_history_restore_resubscribes_a_stream_that_navigation_stopped(page):
    page.evaluate("window.__emit(0, 7, { m: 'append', s: 'feed', html: '<i>row</i>' })")
    # navigate to another live page: its manifest arrives and replaces this stream
    page.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)", manifest("/runs/2", 0))
    page.wait_for_function("window.__es.length === 2")
    assert page.evaluate("window.__es[0].closed") is True
    # Back: the old page comes back from a snapshot with no manifest in it
    page.evaluate("history.replaceState(null, '', '/runs/1')")
    page.evaluate("document.dispatchEvent(new CustomEvent('htmx:historyRestore'))")
    page.wait_for_function("window.__es.length === 3")
    assert "/runs/1" in urls(page)[2] and "since=7" in urls(page)[2]


def test_a_refetched_page_with_its_own_manifest_is_not_subscribed_twice(page):
    page.evaluate("window.__emit(0, 5, { m: 'append', s: 'feed', html: '<i>row</i>' })")
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))")
    page.evaluate("h => document.body.insertAdjacentHTML('beforeend', h)", manifest("/runs/1", 11))
    page.wait_for_function("window.__es.length === 2")
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    page.evaluate("document.dispatchEvent(new CustomEvent('htmx:historyRestore'))")
    page.wait_for_timeout(100)
    assert len(urls(page)) == 2 and "since=11" in urls(page)[1]


def test_local_state_text_is_inert_and_remounts_cleanly(browser, tmp_path):
    from plume import Page
    from plume.routes import RouteTree
    from test_candidate import STATE

    (tmp_path/"page.plume").write_text(STATE)
    (tmp_path/"_layout.plume").write_text('@plume 1\ntitle="Layout"\n@layout\n{% block content %}{% end %}')
    tree=RouteTree.load(tmp_path)
    pg=browser.new_page()
    pg.set_default_timeout(3000)
    for html in [Page.from_string(STATE).render_document(), tree.render("/")]:
        pg.goto("about:blank")
        pg.set_content(html)
        assert pg.locator("output").inner_text()=="Ready"
        pg.click("#expand span")
        assert pg.get_attribute("#expand","aria-pressed")=="true" and pg.locator("p").is_visible()
        pg.click("#select")
        assert pg.inner_text("output")=="</script><b>{{ unsafe }}</b>"
        assert pg.locator("output b").count()==0
    pg.evaluate("s=>document.querySelector('.plume-slot').innerHTML=s",tree.render("/",from_slot=0))
    assert pg.locator("output").inner_text()=="Ready"
    pg.click("#expand")
    assert pg.locator("p").is_visible()
    pg.close()


def test_cross_origin_stream_is_rejected(page):
    page.evaluate("s=>document.body.insertAdjacentHTML('beforeend',s)", manifest("//other.test/feed", 2))
    page.wait_for_function("window.__es[0].closed")
    assert len(urls(page)) == 1


def test_invalid_frames_and_retired_streams_cannot_overwrite_a_new_view(page):
    page.evaluate("window.__emit(0, 5, {m:'typo', s:'feed', html:'ignored'})")
    assert page.inner_text("#feed") == ""
    page.evaluate("s=>document.body.insertAdjacentHTML('beforeend',s)", manifest("/runs/2", 7))
    page.wait_for_function("window.__es.length===2")
    page.evaluate("window.__emit(1, 8, {m:'append',s:'feed',html:'current'})")
    page.evaluate("window.__emit(0, 9, {m:'replace',s:'feed',html:'late'})")
    assert page.inner_text("#feed") == "current"


def test_resync_failure_recovers_snapshot_and_keeps_sibling_draft(page):
    page.evaluate("""html=>{
        document.body.insertAdjacentHTML('afterbegin','<input id="draft" value="unsent">');
        let attempts = 0;
        window.fetch=async()=>++attempts===1 ? new Response('', {status:503}) : new Response(html);
        window.__emit(0, 4, {m:'resync', s:'feed'});
    }""", '<div id="feed">restored</div>'+manifest("/runs/1", 11))
    page.wait_for_function("window.__es.length===2",timeout=5000)
    assert "since=11" in urls(page)[1]
    assert page.inner_text("#feed")=="restored"
    assert page.input_value("#draft")=="unsent"

"""Desktop wiring glue (docs/design/desktop-interactive-wiring.md)."""

import asyncio

import pytest

from plume import wiring


def test_same_origin_gate():
    assert wiring.same_origin({"sec-fetch-site": "same-origin", "host": "a.test"})
    assert wiring.same_origin({})  # old browsers fall through
    assert not wiring.same_origin({"sec-fetch-site": "cross-site"})
    assert not wiring.same_origin({"sec-fetch-site": "same-site"})
    assert not wiring.same_origin({"origin": "http://evil.test", "host": "a.test"})
    assert wiring.same_origin({"origin": "http://a.test", "host": "a.test"})


def test_parse_flush_keeps_fields_and_refuses_bad_bodies():
    form, page, reason = wiring.parse_flush(b"text=half+typed&_plume_page=%2Fchats%2Fa&_plume_flush=close")
    assert form == {"text": "half typed"} and page == "/chats/a" and reason == "close"
    assert wiring.parse_flush(b"text=x&_plume_page=//evil&_plume_flush=close") is None
    assert wiring.parse_flush(b"text=x&_plume_page=/a&_plume_flush=boom") is None
    assert wiring.parse_flush(b"\xff\xfe") is None
    assert wiring.parse_flush(b"t=" + b"x" * wiring.MAX_FLUSH_BYTES) is None


def test_script_tag_is_versioned_and_prefixed():
    tag = wiring.script_tag("/app/", nonce="n1")
    assert 'src="/app/_plume/wiring.js?v=' in tag and 'nonce="n1"' in tag and "defer" in tag
    assert "sendBeacon" in wiring.runtime_source()


def test_flush_route_rejects_unsafe_paths():
    with pytest.raises(ValueError):
        wiring.flush_route(object(), "//evil", lambda f, p: None)


chirp = pytest.importorskip("chirp")


def _app(save):
    from chirp import App, AppConfig

    app = App(AppConfig())
    wiring.register(app)
    wiring.flush_route(app, "/_flush/draft", save)
    return app


def test_runtime_served_and_flush_answers():
    from chirp.testing import TestClient

    got = []

    def save(form, page):
        if form.get("text") == "boom":
            raise RuntimeError("disk full")
        got.append((form, page))

    app = _app(save)
    body = "text=hello&_plume_page=/chats/a&_plume_flush=close"
    hdr = {"content-type": "application/x-www-form-urlencoded"}

    async def run():
        async with TestClient(app) as c:
            js = await c.get(wiring.WIRING_PATH)
            ok = await c.post("/_flush/draft", body=body.encode(), headers=hdr | {"sec-fetch-site": "same-origin"})
            xs = await c.post("/_flush/draft", body=body.encode(), headers=hdr | {"sec-fetch-site": "cross-site"})
            bad = await c.post("/_flush/draft", body=b"text=x", headers=hdr)
            err = await c.post("/_flush/draft", body=b"text=boom&_plume_page=/a&_plume_flush=hidden", headers=hdr)
        return js, ok, xs, bad, err

    js, ok, xs, bad, err = asyncio.run(run())
    assert js.status == 200 and "immutable" in dict((k.lower(), v) for k, v in js.headers)["cache-control"]
    assert ok.status == 204 and got == [({"text": "hello"}, "/chats/a")]
    assert xs.status == 403 and bad.status == 400 and err.status == 500
    assert "traceback" not in err.text.lower() and "disk full" not in err.text


PAGE = """<!doctype html><html><body>
<button id="open" data-plume-shortcut="mod+k" popovertarget="pal">o</button>
<div id="pal" popover><input id="q"><div data-plume-listbox id="lb">
<a href="#a" data-plume-option id="o1">a</a><a href="#b" data-plume-option id="o2" style="display:none">b</a>
<a href="#c" data-plume-option id="o3">c</a></div></div>
<form id="f" data-plume-flush="/_flush/draft"><textarea name="text" id="t"></textarea>
<input type="password" name="pw" value="secret"><input type="hidden" name="csrf" value="tok"></form>
<form id="evil" data-plume-flush="//evil.test/x"><input name="x" value="1"></form>
<script>__WIRING__</script></body></html>"""


def test_browser_keys_and_flush_on_close():
    pw = pytest.importorskip("playwright.sync_api")
    beacons = []
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as e:  # browsers not installed
            pytest.skip(str(e))
        pg = br.new_page()

        def handle(route):
            if route.request.method == "POST":
                beacons.append((route.request.url, route.request.post_data))
                route.fulfill(status=204)
            else:
                route.fulfill(status=200, content_type="text/html", body=PAGE.replace("__WIRING__", wiring.runtime_source()))

        pg.route("http://plume.test/**", handle)
        pg.goto("http://plume.test/chats/a")
        mod = "Meta" if pg.evaluate("/Mac/.test(navigator.platform)") else "Control"
        pg.keyboard.press(mod + "+k")
        assert pg.evaluate("document.getElementById('pal').matches(':popover-open')")
        pg.focus("#o1")
        pg.keyboard.press("ArrowDown")
        assert pg.evaluate("document.activeElement.id") == "o3"  # hidden option skipped
        pg.keyboard.press("ArrowDown")
        assert pg.evaluate("document.activeElement.id") == "o1"  # wraps
        pg.keyboard.press("End")
        pg.keyboard.press("Enter")
        assert pg.url.endswith("#c")
        pg.fill("#t", "half typed")
        pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
        pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")  # unchanged: no second beacon
        pg.wait_for_timeout(300)
        br.close()
    assert len(beacons) == 1
    url, data = beacons[0]
    assert url == "http://plume.test/_flush/draft"
    assert "text=half+typed" in data and "csrf=tok" in data and "secret" not in data and "_plume_flush=close" in data

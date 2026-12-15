"""Form submissions (docs/design/form-submissions.md): compile output, validation, and the server through Chirp."""

import asyncio
import re
import shutil
from pathlib import Path

import pytest

from plume.actions import Actions, Invalid, Redirect, Render, match_path, cross_origin
from plume.enhance import RUNTIME_PATH, runtime_version
from plume.page import Page, analyze
from plume.routes import RouteTree

APP = Path(__file__).resolve().parent / "form_app"


def codes(text):
    return [d.code for d in analyze(text).report.diagnostics]


# -- compile ---------------------------------------------------------------


def test_post_element_gets_runtime_attributes_and_hidden_page_field():
    tree = RouteTree.load(APP)
    assert tree.ok, [i.format() for i in tree.issues]
    html = tree.render("/", head="<!--HEAD-->", csrf_field='<input name="_csrf_token" value="t">')
    form = re.search(r'<form id="send-form"[^>]*>', html).group(0)
    for attr in ('data-plume-on="submit"', 'data-plume-path="/send"', 'data-plume-target="messages"', 'data-plume-swap="outerHTML"', "data-plume-reset", 'hx-boost="false"'):
        assert attr in form
    assert '<input type="hidden" name="_plume_page" value="/"><input name="_csrf_token" value="t">' in html
    assert html.index("<head>") < html.index("<!--HEAD-->") < html.index('data-plume-runtime="keep"') < html.index("</head>")


def test_click_button_gets_attributes_but_no_hidden_fields():
    html = RouteTree.load(APP).render("/")
    button = re.search(r'<button id="archive-btn"[^>]*>', html).group(0)
    assert 'data-plume-on="click"' in button and 'data-plume-path="/archive"' in button
    assert html.count('name="_plume_page"') == 1


def test_replaced_blocks_are_regions_and_other_blocks_are_not():
    html = RouteTree.load(APP).render("/")
    assert html.count("<!--plume:messages-->") == 1 and html.count("<!--/plume:messages-->") == 1
    assert "<!--plume:nav-->" not in html


def test_path_placeholders_render_the_real_parameter():
    html = RouteTree.load(APP).render("/c/ana")
    assert 'data-plume-path="/c/ana/send"' in html
    assert 'value="/c/ana"' in html


def test_csrf_marker_never_leaks():
    assert "plume-csrf" not in RouteTree.load(APP).render("/")


def test_build_writes_the_runtime(tmp_path):
    RouteTree.load(APP).build(tmp_path)
    assert (tmp_path / "_plume" / "plume.js").read_text().startswith("/* Plume client runtime")
    assert f"/_plume/plume.js?v={runtime_version()}" in (tmp_path / "index.html").read_text()


def test_pages_without_posts_render_exactly_as_before(examples):
    page = Page.load(examples / "tasks.plume")
    assert page.render_template is page._template
    assert "plume" not in page.render()


# -- validation ------------------------------------------------------------

BASE = """@plume 1
title = "t"

@layout
<form id="f" method="post" action="/c/{{ x }}/go"><button id="b">Go</button></form>
<a id="l" href="/">x</a>
{% block out %}{% end %}

@interactions
"""


def test_action_with_kida_expression_matches_a_placeholder_path():
    text = BASE.replace("@layout", '@data\n[x]\ntype = "str"\ninput = true\n\n@layout') + '[go]\non = "submit"\nelement = "f"\ndo = "post"\npath = "/c/{x}/go"\nreplace = "out"\n'
    assert "BNG-421" not in codes(text)


def test_reset_only_goes_with_submit():
    text = BASE + '[go]\non = "click"\nelement = "b"\ndo = "post"\npath = "/go"\nreplace = "out"\nreset = true\n'
    assert "BNG-423" in codes(text)


def test_reset_must_be_a_bool():
    text = BASE + '[go]\non = "submit"\nelement = "f"\ndo = "post"\npath = "/go"\nreplace = "out"\nreset = "yes"\n'
    assert "BNG-407" in codes(text)


def test_click_post_on_a_link_warns():
    text = BASE + '[go]\non = "click"\nelement = "l"\ndo = "post"\npath = "/go"\nreplace = "out"\n'
    assert "BNG-424" in codes(text)


def test_placeholder_that_is_not_a_route_parameter_is_an_error(tmp_path):
    shutil.copytree(APP, tmp_path / "app")
    page = tmp_path / "app" / "page.plume"
    page.write_text(page.read_text().replace('path = "/send"', 'path = "/send/{nope}"'))
    tree = RouteTree.load(tmp_path / "app")
    assert "BNG-524" in [i.code for i in tree.issues]


# -- actions core ------------------------------------------------------------


def test_match_path_and_redirect_safety():
    assert match_path("/c/{thread}/send", "/c/ana/send") == {"thread": "ana"}
    assert match_path("/c/{thread}/send", "/c/ana/b/send") is None
    with pytest.raises(ValueError):
        Redirect("https://evil.example/")
    with pytest.raises(ValueError):
        Redirect("//evil.example/")


def test_cross_origin_detection():
    assert cross_origin({"sec-fetch-site": "cross-site"})
    assert cross_origin({"origin": "https://evil.example", "host": "app.local"})
    assert not cross_origin({"origin": "http://app.local", "host": "app.local", "sec-fetch-site": "same-origin"})
    assert not cross_origin({})


# -- through Chirp -----------------------------------------------------------

chirp = pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")
from chirp.testing import TestClient  # noqa: E402

from plume.chirp_plugin import route_app  # noqa: E402

JS = {"X-Plume": "1", "X-Plume-Page": "/", "X-Plume-Target": "messages"}


def make_actions(store):
    actions = Actions()

    @actions.post("/send")
    def send(form, ctx):
        text = form.get("text", "").strip()
        if not text:
            return Invalid(messages=store, error="Write something first")
        if text == "boom":
            raise RuntimeError("secret traceback detail")
        if text == "go":
            return Redirect("/c/ana")
        store.append(text)
        return Render(messages=store)

    @actions.post("/c/{thread}/send")
    async def reply(form, ctx):
        return Render(sent=f"{ctx.params['thread']}:{form['text']}")

    return actions


def run(coro_fn, **kw):
    app = route_app(APP, actions=make_actions([]), **kw)

    async def go():
        async with TestClient(app) as client:
            return await coro_fn(client)

    return asyncio.run(go())


def header(res, name):
    if name.lower() == "content-type":
        return res.content_type
    h = res.headers
    if isinstance(h, dict):
        return {k.lower(): v for k, v in h.items()}.get(name.lower())
    for k, v in h:
        k = k.decode() if isinstance(k, bytes) else k
        if k.lower() == name.lower():
            return v.decode() if isinstance(v, bytes) else v
    return None


def test_runtime_post_gets_the_block_only():
    async def go(c):
        return await c.post("/send", data={"text": "hi", "_plume_page": "/"}, headers=JS)

    res = run(go)
    assert res.status == 200
    assert "<li>hi</li>" in res.text and "<form" not in res.text and "<html" not in res.text
    assert header(res, "X-Plume-Region") == "messages"
    assert header(res, "Cache-Control") == "no-store"


def test_no_js_post_gets_the_whole_page():
    async def go(c):
        return await c.post("/send", data={"text": "hi", "_plume_page": "/"})

    res = run(go)
    assert res.status == 200
    assert "<!doctype html>" in res.text and "<li>hi</li>" in res.text and "/_plume/plume.js" in res.text


def test_invalid_is_422_both_ways():
    async def go(c):
        return (await c.post("/send", data={"text": ""}, headers=JS), await c.post("/send", data={"text": "", "_plume_page": "/"}))

    a, b = run(go)
    assert a.status == 422 and "Write something first" in a.text and "<html" not in a.text
    assert b.status == 422 and "Write something first" in b.text and "<!doctype html>" in b.text


def test_redirect_is_a_header_for_the_runtime_and_303_without_js():
    async def go(c):
        return (await c.post("/send", data={"text": "go"}, headers=JS), await c.post("/send", data={"text": "go"}))

    a, b = run(go)
    assert a.status == 200 and header(a, "X-Plume-Redirect") == "/c/ana"
    assert b.status == 303 and header(b, "Location") == "/c/ana"


def test_handler_error_is_500_without_traceback():
    async def go(c):
        return await c.post("/send", data={"text": "boom"}, headers=JS)

    res = run(go)
    assert res.status == 500 and "secret" not in res.text and "Traceback" not in res.text


def test_parameters_reach_the_handler_and_the_block():
    async def go(c):
        return await c.post("/c/ana/send", data={"text": "yo"}, headers={**JS, "X-Plume-Page": "/c/ana"})

    res = run(go)
    assert res.status == 200 and "ana: ana:yo" in res.text


def test_cross_origin_posts_are_rejected():
    async def go(c):
        return (
            await c.post("/send", data={"text": "x"}, headers={**JS, "Sec-Fetch-Site": "cross-site"}),
            await c.post("/send", data={"text": "x"}, headers={**JS, "Origin": "https://evil.example", "Host": "app.local"}),
        )

    a, b = run(go)
    assert a.status == 403 and b.status == 403


def test_path_without_a_handler_gets_no_route():
    async def go(c):
        return await c.post("/archive", data={}, headers=JS)

    assert run(go).status in (404, 405)


def test_runtime_is_served_with_an_immutable_cache():
    async def go(c):
        return await c.get(RUNTIME_PATH + "?v=" + runtime_version())

    res = run(go)
    assert res.status == 200 and "window.Plume" in res.text
    assert "immutable" in header(res, "Cache-Control")
    assert "javascript" in header(res, "Content-Type")


def test_csrf_rejects_missing_token_and_accepts_the_page_token():
    async def go(c):
        page = await c.get("/")
        token = re.search(r'name="csrf-token" content="([^"]+)"', page.text).group(1)
        field = re.search(r'name="_csrf_token" value="([^"]+)"', page.text)
        cookie = "; ".join(_cookie_pairs(page))
        bad = await c.post("/send", data={"text": "x"}, headers={**JS, "Cookie": cookie})
        good = await c.post("/send", data={"text": "x"}, headers={**JS, "Cookie": cookie, "X-CSRF-Token": token})
        return field, bad, good

    field, bad, good = run(go, csrf=True, secret_key="test-key-not-secret-0123456789abcdef")
    assert field is not None
    assert bad.status == 403
    assert good.status == 200


def _cookie_pairs(res):
    out = []
    for c in getattr(res, "cookies", ()) or ():
        name = getattr(c, "name", None)
        if name:
            out.append(f"{name}={c.value}")
    for k, v in res.headers:
        if (k.decode() if isinstance(k, bytes) else k).lower() == "set-cookie":
            out.append((v.decode() if isinstance(v, bytes) else v).split(";", 1)[0])
    return out


def test_native_form_keeps_request_scope_and_live_updates(tmp_path):
    from chirp.middleware.csp_nonce import CSPNonceMiddleware
    from plume.live import LiveHub

    root = tmp_path / "inbox"
    shutil.copytree(APP, root)
    page = root / "page.plume"
    source, keep = page.read_text().split("@keep", 1)
    page.write_text(source + """
@live
[inbox]
topic = "inbox"
block = "messages"
element = "messages"
data = "messages"

@keep""" + keep)
    hub = LiveHub()
    app = route_app(root, live=hub, actions=make_actions([]), state_namespace=lambda req: req.headers["x-account"])
    app.add_middleware(CSPNonceMiddleware())

    async def check():
        async with TestClient(app) as client:
            get = await client.get("/", headers={"x-account": "one"})
            post = await client.post("/send", data={"text": "hi", "_plume_page": "/"}, headers={"x-account": "two"})
            for response, account in [(get, "one"), (post, "two")]:
                assert response.status == 200
                assert f"plume:keep:1:{account}:draft:" in response.text
                assert hub.generation in response.text
                nonce = re.search(r"'nonce-([^']+)'", header(response, "content-security-policy")).group(1)
                assert f'src="/_plume/live.js" defer nonce="{nonce}"' in response.text
            assert "<li>hi</li>" in post.text
            assert "plume:keep:1:one:" not in post.text

    asyncio.run(check())

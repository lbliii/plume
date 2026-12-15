"""@islands: declaration, checks, limits, the Alpine rewrite, and serving through Chirp."""

import json

import pytest

from plume.page import Page, analyze

HEAD = '@plume 1\ntitle = "Notes"\n\n@data\n[note]\ntype = "Note"\nvalue = { body = "hello" }\n[types.Note]\nbody = "str"\n\n'

GOOD_LAYOUT = """@layout
<p>{{ note.body }}</p>
<div id="pad" plume-island="sketch">
  <textarea id="text" plume-value="text"></textarea>
  <button id="undo" aria-label="Undo" plume-disabled="!can_undo"></button>
  <button id="plus" aria-label="More"></button>
  <output plume-text="count"></output>
  <section plume-show="open" plume-class-on="open"></section>
  <button id="flip" aria-label="Flip"></button>
</div>
"""

GOOD_ISLANDS = """
@islands
[sketch]
root = "pad"
state = { text = "str(200)", count = "int(0..5)", open = "bool" }
seed = { text = "note.body" }
history = { of = "text", depth = 10 }
keep = "tab"

[[sketch.on]]
event = "input"
element = "text"
do = "set"
field = "text"
from = "value"

[[sketch.on]]
event = "click"
element = "undo"
do = "undo"

[[sketch.on]]
event = "click"
element = "plus"
do = "increment"
field = "count"

[[sketch.on]]
event = "click"
element = "flip"
do = "toggle"
field = "open"
"""


def src(layout=GOOD_LAYOUT, islands=GOOD_ISLANDS, head=HEAD):
    return head + layout + islands


def codes(text):
    return [d.code for d in analyze(text, check_files=False).report.errors]


def test_good_island_compiles_to_alpine_without_expressions():
    page = Page.from_string(src())
    html = page.render()
    assert 'x-data="plume_sketch"' in html
    assert 'data-plume-seed-text="hello"' in html
    assert 'x-on:input="h0"' in html and 'x-on:click="h1"' in html
    assert 'x-bind:value="text"' in html
    assert 'x-bind:disabled="g0"' in html
    assert 'x-text="count"' in html
    assert "plume-" not in html.replace("data-plume-", "")
    # every Alpine attribute value is a bare generated name: no expressions
    import re

    for value in re.findall(r'x-[\w:.-]+="([^"]*)"', html):
        assert re.fullmatch(r"[a-z_][a-z0-9_]*", value), value


def test_compiled_config_is_inside_the_closed_vocabulary():
    page = Page.from_string(src())
    conf = page.islands["sketch"]
    assert conf["fields"] == {"text": ["str", 200], "count": ["int", 0, 5], "open": ["bool"]}
    assert conf["keep"] == "tab" and conf["seeded"] == ["text"]
    assert conf["history"] == {"of": "text", "depth": 10}
    assert conf["getters"]["g0"] == ["not", "can_undo"]
    chirp = pytest.importorskip("chirp.ext.alpine_islands")
    assert chirp.validate_spec(chirp.IslandSpec("sketch", conf)) == []


def test_line_numbers_survive_the_rewrite():
    bad = src().replace("{{ note.body }}", "{{ note.bdy }}")
    errs = analyze(bad, check_files=False).report.errors
    assert errs and errs[0].code == "BNG-312"


def test_initially_hidden_show_is_hidden_server_side():
    text = src().replace('keep = "tab"', 'keep = "none"')
    html = Page.from_string(text).render()
    import re

    section = re.search(r"<section[^>]*>", html).group(0)
    assert 'x-show="open"' in section and 'style="display: none"' in section


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (('plume-text="count"', 'plume-text="cuont"'), "BNG-735"),  # undeclared state access
        (('plume-text="count"', 'plume-text="window.location"'), "BNG-735"),
        (('<p>{{ note.body }}</p>', '<p plume-text="count"></p>'), "BNG-733"),  # binding outside an island
        (('plume-show="open"', 'plume-html="open"'), "BNG-734"),
        (('id="pad" plume-island="sketch"', 'id="pad"'), "BNG-713"),
        (('root = "pad"', 'root = "nope"'), "BNG-712"),
        (('state = { text = "str(200)"', 'state = { text = "str"'), "BNG-704"),
        (('do = "increment"', 'do = "fetch"'), "BNG-729"),
        (('event = "input"', 'event = "submit"'), "BNG-726"),
        (('element = "plus"', 'element = "elsewhere"'), "BNG-727"),
        (('history = { of = "text", depth = 10 }', 'history = { of = "text", depth = 500 }'), "BNG-724"),
        (('seed = { text = "note.body" }', 'seed = { text = "note.nope" }'), "BNG-723"),
        (('<output plume-text="count"></output>', '<output x-text="count"></output>'), "BNG-731"),
        (('<output plume-text="count"></output>', '<button @click="count++"></button>'), "BNG-731"),
        (('<output plume-text="count"></output>', '<script>alert(1)</script>'), "BNG-732"),
    ],
)
def test_failure_modes(change, code):
    text = src().replace(*change)
    assert text != src()
    assert code in codes(text)


def test_undo_without_history():
    text = src().replace('history = { of = "text", depth = 10 }\n', "")
    assert "BNG-729" in codes(text)


def test_raw_alpine_only_conflicts_with_declared_islands():
    text = HEAD + '@layout\n<div x-data="{ open: false }">{{ note.body }}</div>\n'
    assert "BNG-731" not in codes(text)
    assert "BNG-731" in codes(src().replace("<p>", '<p x-data="{}">'))


def test_over_limit_island_is_rejected():
    many = "\n".join(f'  <i id="e{i}"></i>' for i in range(81))
    text = src().replace('<button id="flip"', many + '\n  <button id="flip"')
    assert "BNG-740" in codes(text)


def test_too_many_state_fields():
    fields = ", ".join(f'f{i} = "bool"' for i in range(9))
    text = src().replace('state = { text = "str(200)", count = "int(0..5)", open = "bool" }', "state = { text = \"str(200)\", count = \"int(0..5)\", open = \"bool\", " + fields + " }")
    assert "BNG-720" in codes(text)


def test_too_many_handlers():
    extra = "".join(f'\n[[sketch.on]]\nevent = "click"\nelement = "plus"\ndo = "reset"\n' for _ in range(8))
    assert "BNG-725" in codes(src() + extra)


def test_loop_inside_island_is_rejected():
    text = src().replace('<output plume-text="count"></output>', "{% for i in [1, 2] %}<i></i>{% end %}")
    assert "BNG-742" in codes(text)


def test_nested_islands_are_rejected():
    layout = GOOD_LAYOUT.replace('<button id="flip" aria-label="Flip"></button>', '<button id="flip" aria-label="Flip"></button><div id="inner" plume-island="inner"><b plume-text="on"></b></div>')
    islands = GOOD_ISLANDS + '\n[inner]\nroot = "inner"\nstate = { on = "bool" }\n'
    assert "BNG-741" in codes(src(layout, islands))


def test_island_inside_a_replaced_block_needs_reseed():
    layout = GOOD_LAYOUT.replace('<div id="pad"', '<form id="f" method="post" action="/save">{% block body %}<div id="pad"').replace("</div>\n", "</div>{% end %}</form>\n")
    text = src(layout, '\n@interactions\n[save]\non = "submit"\nelement = "f"\ndo = "post"\npath = "/save"\nreplace = "body"\n' + GOOD_ISLANDS)
    assert "BNG-743" in codes(text)
    assert "BNG-743" not in codes(text.replace('keep = "tab"', 'keep = "tab"\nreseed = true'))


def test_too_many_islands_in_one_file():
    divs = "".join(f'<div id="r{i}" plume-island="i{i}"><b plume-text="on"></b></div>\n' for i in range(5))
    isl = "\n@islands\n" + "".join(f'[i{i}]\nroot = "r{i}"\nstate = {{ on = "bool" }}\n' for i in range(5))
    assert "BNG-744" in codes(HEAD + "@layout\n<p>{{ note.body }}</p>\n" + divs + isl)


# --- route trees and Chirp ------------------------------------------------


def write_app(tmp_path, *, dup=False):
    (tmp_path / "_layout.plume").write_text(
        '@plume 1\ntitle = "App"\n\n@layout\n<div id="menu" plume-island="menu"><button id="t" aria-label="Menu"></button><nav plume-show="open">{% block nav %}{% end %}</nav></div>\n<main>{% block content %}{% end %}</main>\n\n@islands\n[menu]\nroot = "menu"\nstate = { open = "bool" }\nkeep = "tab"\n[[menu.on]]\nevent = "click"\nelement = "t"\ndo = "toggle"\nfield = "open"\n'
    )
    name = "menu" if dup else "counter"
    (tmp_path / "page.plume").write_text(
        f'@plume 1\ntitle = "Home"\n\n@layout\n<div id="c" plume-island="{name}"><button id="p" aria-label="Add"></button><output plume-text="n"></output></div>\n\n@islands\n[{name}]\nroot = "c"\nstate = {{ n = "int(0..3)" }}\nkeep = "tab"\n[[{name}.on]]\nevent = "click"\nelement = "p"\ndo = "increment"\nfield = "n"\n'
    )
    return tmp_path


def test_route_tree_collects_islands_with_lifetimes(tmp_path):
    from plume.routes import RouteTree

    tree = RouteTree.load(write_app(tmp_path))
    assert tree.ok, [i.format() for i in tree.issues]
    found = {name: (conf["key_by"], rel) for name, conf, rel in tree.islands()}
    assert found == {"menu": ("app", "_layout.plume"), "counter": ("path", "page.plume")}
    html = tree.render("/")
    assert 'x-data="plume_menu"' in html and 'x-data="plume_counter"' in html


def test_island_names_are_unique_across_the_app(tmp_path):
    from plume.routes import RouteTree

    tree = RouteTree.load(write_app(tmp_path, dup=True))
    assert any(i.code == "BNG-745" for i in tree.issues)


def test_route_app_serves_islands_and_turns_alpine_on(tmp_path):
    import asyncio

    asyncio.run(_serve_islands(tmp_path))


async def _serve_islands(tmp_path):
    pytest.importorskip("chirp.ext.alpine_islands")
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    app = route_app(write_app(tmp_path))
    assert app.config.alpine is True
    async with TestClient(app) as client:
        page = await client.get("/")
        assert page.status == 200
        assert 'data-chirp="alpine-islands"' in page.text
        assert 'data-chirp="alpine"' in page.text
        js = await client.get("/_chirp/alpine-islands.js")
        assert js.status == 200
        payload = js.text.rsplit("window.ChirpIslands.define(", 1)[1].rsplit(");", 1)[0]
        assert set(json.loads(payload)) == {"menu", "counter"}


def test_islands_and_saved_fields_share_a_page():
    layout = GOOD_LAYOUT + '<input id="draft" name="draft">\n'
    page = Page.from_string(HEAD + layout + GOOD_ISLANDS + '\n@keep\n[message]\nfield = "draft"\n')
    assert page.document.keeps[0].target == "draft"
    assert page.document.islands[0].name == "sketch"
    assert "x-data" in page.render()


def test_island_runtime_with_request_loader_and_saved_field(tmp_path):
    pytest.importorskip("chirp.ext.alpine_islands")
    playwright = pytest.importorskip("playwright.sync_api")
    from pounce.testing import TestServer
    from plume.chirp_plugin import route_app
    from plume.loaders import Loaders

    registry = Loaders()

    @registry.get("note")
    def note():
        return {"body": "from host"}

    source = src(layout=GOOD_LAYOUT + '<input id="draft" name="draft">\n')
    source = source.replace('value = { body = "hello" }', 'load = "note"')
    source += '\n@keep\n[message]\nfield = "draft"\n'
    (tmp_path / "page.plume").write_text(source)
    app = route_app(tmp_path, loaders=registry, managed_assets="bundle")
    with TestServer(app) as server, playwright.sync_playwright() as runtime:
        with runtime.chromium.launch() as browser:
            page = browser.new_page()
            page.set_default_timeout(4000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(server.url + "/")
            page.wait_for_function("document.querySelector('#text').value === 'from host'")
            page.fill("#text", "Edited")
            page.click("#undo")
            assert page.input_value("#text") == "from host"
            for _ in range(6):
                page.click("#plus")
            assert page.inner_text("output") == "5"
            page.reload()
            page.wait_for_function("document.querySelector('output').textContent === '5'")
            assert not errors


@pytest.mark.parametrize("change", ['field = ["text"]', 'field = { name = "text" }'])
def test_malformed_handler_reports_a_diagnostic(change):
    assert "BNG-706" in codes(src().replace('field = "text"', change))


def test_invalid_toml_initial_value_cannot_break_spec_serialization():
    assert "BNG-722" in codes(src().replace("seed =", "init = { count = 2026-01-01 }\nseed ="))

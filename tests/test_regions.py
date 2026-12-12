"""Named regions: blocks that refresh on their own (docs/design/partial-refresh-regions.md)."""

import asyncio
import textwrap
from pathlib import Path

import pytest

from plume.page import analyze
from plume.regions import EVENT_PREFIX, REGION_PREFIX, RegionNotOnRoute, UnknownRegion, block_ancestry, refresh_trigger
from plume.routes import RouteTree

LAYOUT = """\
@plume 1
title = "Chat"
regions = ["header_status"]

@layout
<header>{% block header_status %}<span class="status">at {{ page.path }}</span>{% end %}</header>
{% block nav %}<nav><a href="/">Home</a> <a href="/chats/a">A</a> <a href="/about">About</a></nav>{% end %}
<main>{% block content %}{% end %}</main>
"""

CHAT = """\
@plume 1
title = "A chat"
regions = ["chat_status"]

@data
[chat]
type = "str"
input = true

@layout
<h1>{{ chat }}</h1>
{% block chat_status %}<p class="pill">{{ chat }} running</p>{% end %}
<p>body</p>
"""

PLAIN = """\
@plume 1
title = "{name}"

@layout
<p>{name}</p>
"""


def _app(tmp_path: Path) -> Path:
    files = {
        "_layout.plume": LAYOUT,
        "page.plume": PLAIN.format(name="Home"),
        "about/page.plume": PLAIN.format(name="About"),
        "chats/{chat}/page.plume": CHAT,
    }
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return tmp_path


@pytest.fixture
def tree(tmp_path):
    t = RouteTree.load(_app(tmp_path))
    assert t.ok, [i.format() for i in t.issues]
    return t


# -- compile output ------------------------------------------------------------


def test_full_load_wraps_each_region_with_a_refresher(tree):
    html = tree.render("/chats/a")
    assert f'id="{REGION_PREFIX}header_status"' in html
    assert f'id="{REGION_PREFIX}chat_status"' in html
    assert 'id="plume-refresh-chat_status"' in html
    assert 'hx-get="/chats/a"' in html
    assert f'hx-trigger="{EVENT_PREFIX}chat_status from:body"' in html
    assert 'hx-target="#plume-region-chat_status" hx-swap="innerHTML"' in html
    assert "<span class=\"status\">at /chats/a</span>" in html
    assert html.count('id="plume-region-header_status"') == 1


def test_refresher_sits_outside_the_region_so_links_keep_the_slot_target(tree):
    html = tree.render("/chats/a")
    region_end = html.index("</div>", html.index('id="plume-region-header_status"'))
    assert html.index('id="plume-refresh-header_status"') > region_end


def test_files_without_regions_render_as_before(tree):
    html = tree.render("/about")
    assert "plume-region-chat_status" not in html
    assert "<p>About</p>" in html


def test_slot_swap_refreshes_kept_layout_regions_out_of_band(tree):
    out = tree.render("/chats/a", from_slot=0)
    assert '<div id="plume-region-header_status" class="plume-region" data-plume-region="header_status" hx-swap-oob="true"' in out
    assert '<span id="plume-refresh-header_status" hidden hx-swap-oob="true" hx-get="/chats/a"' in out
    assert "at /chats/a" in out
    # the page's own region travels inside the slot, not out of band
    assert 'id="plume-region-chat_status" class="plume-region" data-plume-region="chat_status" style' in out


def test_slot_swap_without_layout_regions_sends_no_extra_oob(tmp_path):
    root = _app(tmp_path)
    (root / "_layout.plume").write_text(LAYOUT.replace('regions = ["header_status"]\n', ""), encoding="utf-8")
    t = RouteTree.load(root)
    assert t.ok
    assert "plume-region-header_status" not in t.render("/about", from_slot=0)


# -- region requests ---------------------------------------------------------------


def test_render_region_returns_only_the_inside(tree):
    assert tree.render_region_at("/chats/b", "chat_status") == '<p class="pill">b running</p>'
    assert tree.render_region_at("/about", "header_status") == '<span class="status">at /about</span>'


def test_unknown_region_and_region_missing_from_route(tree):
    with pytest.raises(UnknownRegion):
        tree.render_region_at("/about", "nope")
    with pytest.raises(RegionNotOnRoute):
        tree.render_region_at("/about", "chat_status")


def test_render_regions_is_out_of_band_markup_for_handlers(tree):
    out = tree.render_regions("/chats/a", ["chat_status", "header_status"])
    assert out.count('hx-swap-oob="true"') == 4
    assert refresh_trigger(["chat_status", "header_status"]) == "plume:refresh-chat_status, plume:refresh-header_status"


# -- checks ------------------------------------------------------------------------


def _codes(text: str) -> list[str]:
    return [d.code for d in analyze(textwrap.dedent(text), check_files=False).report.diagnostics if d.severity == "error"]


@pytest.mark.parametrize(
    ("header", "layout", "code"),
    [
        ('regions = "status"', "{% block status %}x{% end %}", "BNG-360"),
        ('regions = ["missing"]', "{% block status %}x{% end %}", "BNG-361"),
        ('regions = ["nav"]', "{% block nav %}x{% end %}", "BNG-362"),
        ('regions = ["content"]', "{% block content %}x{% end %}", "BNG-362"),
        ('regions = ["status", "status"]', "{% block status %}x{% end %}", "BNG-363"),
        ('regions = ["a", "b"]', "{% block a %}{% block b %}x{% end %}{% end %}", "BNG-364"),
        ('regions = ["a"]', "{% block content %}{% block a %}x{% end %}{% end %}", "BNG-364"),
        ('regions = ["a"]', "{% block a %}{% block nav %}x{% end %}{% end %}", "BNG-364"),
        ('regions = ["a"]', "{% for i in [1, 2] %}{% block a %}{{ i }}{% end %}{% end %}", "BNG-365"),
    ],
)
def test_region_rules(header, layout, code):
    text = f'@plume 1\ntitle = "T"\n{header}\n\n@layout\n{layout}\n'
    assert code in _codes(text)


def test_region_inside_if_or_plain_block_is_fine():
    text = '@plume 1\ntitle = "T"\nregions = ["a"]\n\n@layout\n{% block main %}{% if true %}{% block a %}x{% end %}{% end %}{% end %}\n'
    assert _codes(text) == []


def test_block_ancestry_sees_through_if_and_marks_loops():
    from plume.layout import make_environment

    t = make_environment().from_string("{% if true %}{% block a %}{% for i in [1] %}{% block b %}{% end %}{% end %}{% end %}{% end %}", name="t")
    anc = block_ancestry(t)
    assert anc["a"] == ()
    assert anc["b"] == (("block", "a"), ("repeat", "for"))


def test_region_names_must_be_unique_along_a_route(tmp_path):
    root = _app(tmp_path)
    page = root / "chats" / "{chat}" / "page.plume"
    page.write_text(CHAT.replace("chat_status", "header_status"), encoding="utf-8")
    codes = [i.code for i in RouteTree.load(root).issues]
    assert "BNG-560" in codes


def test_check_passes_with_regions(tree):
    assert [i for i in tree.check() if i.severity == "error"] == []


# -- serving through Chirp ------------------------------------------------------------

chirp = pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")


def _h(resp, name: str) -> str:
    return ", ".join(v for k, v in resp.headers if k.lower() == name.lower())


def _vary(resp) -> set[str]:
    raw = _h(resp, "vary")
    return {v.strip().lower() for v in raw.split(",") if v.strip()}


def _run(app, calls):
    from chirp.testing import TestClient

    async def go():
        async with TestClient(app) as client:
            return [await client.get(path, headers=h) for path, h in calls]

    return asyncio.run(go())


def _hx(target: str, current: str | None = None) -> dict[str, str]:
    h = {"HX-Request": "true", "HX-Target": target}
    if current:
        h["HX-Current-URL"] = "http://localhost" + current
    return h


WANT_VARY = {"hx-request", "hx-target", "hx-current-url"}


def test_region_request_through_chirp(tmp_path):
    from plume.chirp_plugin import route_app

    app = route_app(_app(tmp_path))
    full, region, layout_region, unknown, missing, swap, gone = _run(
        app,
        [
            ("/chats/a", {}),
            ("/chats/a", _hx("plume-region-chat_status")),
            ("/chats/a", _hx("plume-region-header_status")),
            ("/chats/a", _hx("plume-region-nope")),
            ("/about", _hx("plume-region-chat_status")),
            ("/chats/a", {**_hx("plume-slot-0", "/about"), "HX-Boosted": "true"}),
            ("/no-such", _hx("plume-region-chat_status")),
        ],
    )
    assert full.status == 200 and "<!doctype html>" in full.text.lower()
    assert region.status == 200 and region.text == '<p class="pill">a running</p>'
    assert layout_region.status == 200 and "at /chats/a" in layout_region.text
    assert unknown.status == 400 and _h(unknown, "hx-reswap") == "none"
    assert missing.status == 404 and _h(missing, "hx-reswap") == "none"
    assert swap.status == 200 and 'hx-swap-oob="true"' in swap.text and "<!doctype" not in swap.text.lower()
    assert gone.status == 404
    # gone never reaches Plume: Chirp answers unknown paths itself
    for resp in (full, region, layout_region, unknown, missing, swap):
        assert WANT_VARY <= _vary(resp), resp.headers

"""The checked surface, packaging and document/fragment boundary."""

import asyncio
import re
from pathlib import Path

import pytest

from plume import Page, analyze, motion
from plume.routes import RouteTree

ROOT = Path(__file__).resolve().parents[1]
HEAD = '@plume 1\ntitle = "Study"\n@layout\n'


@pytest.mark.parametrize("markup", [
    '<i data-plume-motion="flie"></i>',
    '<div data-plume-group="mix"></div>',
    '<b data-plume-motion="{{ page.title }}"></b>',
    '<b data-plume-share="cover"></b>',
    f'<b data-plume-share="cover" data-plume-key="{"x" * 129}"></b>',
    '<b data-plume-scene="run()"></b>',
    '<b data-plume-layout="NotValid"></b>',
    '<b data-plume-timeline="BadName"></b>',
    '<b data-plume-track="{{ page.title }}"></b>',
    '<b data-plume-scene="test" data-plume-timeline="also"></b>',
    '<p data-plume-show="yes" plume-show="yes"></p>',
    '<ol data-plume-group="reorder"><li>Missing key</li></ol>',
])
def test_literal_vocabulary_and_line_numbers(markup):
    assert ("BNG-901", 4) in [(e.code, e.line) for e in analyze(HEAD + markup).report.errors]


def test_author_guide_compiles_and_fragments_are_plain():
    example = (ROOT / "docs/motion.md").read_text().split("@plume 1", 1)[1].split("```")[0]
    page = Page.from_string("@plume 1" + example)
    assert motion.inline() in page.render_document()
    assert "PlumeMotion" not in page.render()
    assert "PlumeMotion" not in Page.from_string(HEAD + "<p>Quiet</p>").render_document()


def test_motion_in_examples_does_not_opt_the_site_in(tmp_path):
    (tmp_path / "page.plume").write_text(HEAD + """
<!-- <main data-plume-navigation="fade"> -->
<script>const example = '<span data-plume-motion="fade"></span>'</script>
<code>data-plume-navigation</code>""")
    tree = RouteTree.load(tmp_path)
    assert tree.ok and not tree.has_motion and not tree.motion_navigation
    assert "data-plume-motion-js" not in tree.render("/")


def test_component_only_and_repeated_rendered_keys(tmp_path):
    folder = tmp_path / "_components"
    folder.mkdir()
    (folder / "cover.plume").write_text(HEAD + '''{% def cover(k: str) %}
    <i data-plume-share="work" data-plume-key="{{ k }}"></i>{% end %}''')
    (folder / "print_card.plume").write_text(HEAD + '''{% def print_card() %}{{ cover(k="a") }}{% end %}''')
    (tmp_path / "page.plume").write_text(HEAD + "{{ print_card() }}{{ print_card() }}")
    tree = RouteTree.load(tmp_path)
    assert tree.ok
    assert motion.inline() in tree.render("/")
    assert any("duplicate shared key" in issue.message for issue in tree.check())


def test_routes_export_but_never_resend_the_controller_in_swaps(tmp_path):
    tree = RouteTree.load(ROOT / "examples/motion")
    assert not tree.check()
    assert "data-plume-motion-js" not in tree.render("/prints/fold", from_slot=0)
    tree.build(tmp_path)
    for rel in ("index.html", "prints/fold/index.html"):
        html = (tmp_path / rel).read_text()
        assert html.count("<script data-plume-motion-js") == 1
        assert "transition:false" in html and "navigation:auto" in html
        assert "window.PlumeMotion" in html


def test_island_visibility_stays_with_alpine():
    page = Page.from_string(HEAD + """
<div id="pad" plume-island="sketch">
<button id="flip">Toggle</button>
<section plume-show="open" data-plume-motion="rise"></section>
</div>
@islands
[sketch]
root = "pad"
state = { open = "bool" }
[[sketch.on]]
event = "click"
element = "flip"
do = "toggle"
field = "open"
""")
    html = page.render()
    assert 'x-show="open"' in html and 'x-transition:leave-end="plume-away"' in html
    assert "data-plume-local" not in html


def test_layout_is_an_independent_document_extension(tmp_path):
    html = HEAD + '<section data-plume-layout="prints"><div data-plume-key="sun"></div></section>'
    (tmp_path / "page.plume").write_text(html)
    tree = RouteTree.load(tmp_path)
    assert tree.motion_layout and not tree.motion_timeline
    assert motion.inline(layout=True) in tree.render("/")
    assert motion.inline(layout=True) in Page.from_string(html).render_document()
    assert "motion.layout =" not in motion.inline(timeline=True)
    assert "choreograph" not in motion.inline(layout=True)
    assert "motion.layout =" not in Page.from_string(html).render()


def test_timeline_is_an_opt_in_document_extension():
    html = HEAD + '<div data-plume-timeline="open"><b data-plume-track="cover"></b></div>'
    page = Page.from_string(html)
    assert motion.inline(timeline=True) in page.render_document()
    assert "choreograph" not in page.render()
    assert "choreograph" not in motion.inline(True)
    tree = RouteTree.load(ROOT / "examples/choreography")
    assert not tree.check()
    assert tree.motion_timeline and tree.motion_navigation
    assert motion.inline(True, timeline=True, layout=True) in tree.render("/")
    assert "data-plume-motion-js" not in tree.render("/product", from_slot=0)


@pytest.mark.parametrize("name,timeline", [("motion", False), ("choreography", True)])
def test_chirp_serves_versioned_assets_at_mount_prefix(name, timeline):
    pytest.importorskip("chirp")
    from chirp import App
    from chirp.testing import TestClient
    from plume.chirp_plugin import PlumeRoutes

    async def verify():
        app = App()
        app.mount("/gallery", PlumeRoutes(ROOT / "examples" / name))
        async with TestClient(app) as client:
            html = (await client.get("/gallery/")).text
            urls = re.findall(r'"/gallery(/_plume/motion-[a-f0-9]+\.(?:css|js))"', html)
            assert set(urls) == set(motion.assets(True, timeline=timeline, layout=timeline))
            assert motion.inline(True) not in html
            for url in urls:
                response = await client.get("/gallery" + url)
                assert response.status == 200
                assert response.text == motion.assets(True, timeline=timeline, layout=timeline)[url][0]

    asyncio.run(verify())

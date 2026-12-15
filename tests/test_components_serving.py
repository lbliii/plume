"""The gallery sample: shared components through the route tree, the CLI and Chirp."""

import asyncio
from pathlib import Path

import pytest

from plume.cli import main
from plume.routes import RouteTree

GALLERY = Path(__file__).resolve().parent.parent / "examples" / "routes" / "gallery"


def test_gallery_checks_clean():
    tree = RouteTree.load(GALLERY)
    assert [i.format() for i in tree.check() if i.severity == "error"] == []
    assert sorted(c for c in tree.catalog.components) == ["card", "panel", "stat"]
    assert sorted(r.pattern for r in tree.routes) == ["/", "/stats"]


def test_gallery_renders_components_in_layout_page_and_nested():
    tree = RouteTree.load(GALLERY)
    home = tree.render("/")
    assert "<h3" in home and "Components come from _components/" in home  # a layout call
    assert "<li>prism</li>" in home and 'class="card warm"' in home  # panel -> card
    assert '<a href="/stats">Stats</a></h3>' in home  # optional href
    assert "<strong>1204</strong>" in tree.render("/stats") and "<strong>87%</strong>" in tree.render("/stats")


def test_gallery_builds_static_pages(tmp_path):
    assert main(["build", str(GALLERY), str(tmp_path)]) == 0
    assert "<li>opal</li>" in (tmp_path / "index.html").read_text()


def test_gallery_serves_through_chirp_with_partial_swaps():
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    async def run():
        async with TestClient(route_app(GALLERY)) as client:
            full = await client.get("/stats")
            headers = {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0"}
            unknown = await client.get("/stats", headers=headers)
            part = await client.get("/stats", headers={**headers, "HX-Current-URL": "http://test/"})
            return full, unknown, part

    full, unknown, part = asyncio.run(run())
    assert dict(unknown.headers).get("hx-redirect") == "/stats"
    assert "hx-redirect" not in dict(part.headers)
    assert full.status == 200 and "Components come from _components/" in full.text
    assert part.status == 200 and "<strong>1204</strong>" in part.text and "Components come from" not in part.text



def test_a_page_with_a_post_interaction_keeps_its_shared_components(tmp_path):
    """Post interactions compile a rewritten layout; it must keep the shared-component imports."""
    import shutil

    form_app = Path(__file__).resolve().parent / "form_app"
    root = tmp_path / "app"
    shutil.copytree(form_app, root)
    shutil.copytree(GALLERY / "_components", root / "_components")
    page = root / "page.plume"
    page.write_text(page.read_text().replace('<form id="send-form"', '{{ stat(label="Unread", value=3) }}\n<form id="send-form"', 1))
    tree = RouteTree.load(root)
    assert [i.format() for i in tree.check() if i.severity == "error"] == []
    assert "<strong>3</strong>" in tree.render("/")

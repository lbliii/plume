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
            part = await client.get("/stats", headers={"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0"})
            return full, part

    full, part = asyncio.run(run())
    assert full.status == 200 and "Components come from _components/" in full.text
    assert part.status == 200 and "<strong>1204</strong>" in part.text and "Components come from" not in part.text


"""Route trees through Chirp (draft). Runs only where Chirp is installed."""

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")

from chirp import App, AppConfig  # noqa: E402
from chirp.testing import TestClient  # noqa: E402

from plume.chirp_plugin import PlumeRoutes  # noqa: E402

APPS = Path(__file__).resolve().parent.parent / "examples" / "routes"


def test_route_tree_serves_full_pages_and_partial_swaps(tmp_path):
    app = App(AppConfig(template_dir=str(tmp_path), htmx=True))
    app.mount("/", PlumeRoutes(APPS / "dashboard"))

    async def run():
        async with TestClient(app) as client:
            full = await client.get("/reports/revenue")
            swap = await client.get("/settings/team", headers={"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0", "HX-Current-URL": "http://t/"})
            inner = await client.get("/settings", headers={"HX-Request": "true", "HX-Target": "plume-slot-1", "HX-Current-URL": "http://t/settings/team"})
            away = await client.get("/", headers={"HX-Request": "true", "HX-Target": "plume-slot-1", "HX-Current-URL": "http://t/settings/team"})
            missing = await client.get("/reports/nope")
        return full, swap, inner, away, missing

    full, swap, inner, away, missing = asyncio.run(run())
    assert full.status == 200 and "<!doctype html>" in full.text.lower() and ">Prism</a>" in full.text
    assert swap.status == 200 and ">Prism</a>" not in swap.text and "Frederick" in swap.text and 'id="plume-nav-0"' in swap.text
    assert inner.status == 200 and "<h1>Settings</h1>" not in inner.text and "Weekly email digest" in inner.text
    # leaving settings from its sub-nav swaps the shell's slot instead of a full load
    away_headers = {k.lower(): v for k, v in away.headers}
    assert away.status == 200 and away_headers.get("hx-retarget") == "#plume-slot-0" and "hx-redirect" not in away_headers
    assert missing.status == 404

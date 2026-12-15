"""Serve the five route-tree samples through Chirp the way the web and the desktop host do.

Every listed URL loads in full, every internal link answers, a swap between any two
routes under the root layout returns only the slot, and the desktop host's one-time
launch cookie gates the same app. Runs only where Chirp is installed.
"""

import asyncio
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")  # Chirp 0.13 imports it at start-up even without sessions

from chirp.testing import TestClient  # noqa: E402

from plume.chirp_plugin import route_app  # noqa: E402
from plume.routes import RouteTree  # noqa: E402

APPS_DIR = Path(__file__).resolve().parent.parent / "examples" / "routes"
APPS = ["store", "blog", "dashboard", "chat", "docs"]
HREF = re.compile(r'href="(/[^"#?]*)')
SWAP = {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0"}


def _urls(name: str) -> list[str]:
    urls, _ = RouteTree.load(APPS_DIR / name).urls()
    return urls


@pytest.mark.parametrize("name", APPS)
def test_every_route_loads_and_every_link_answers(name):
    app = route_app(APPS_DIR / name)
    urls = _urls(name)

    async def run():
        failures = []
        async with TestClient(app) as client:
            root = await client.get("/")
            assert root.status == 200
            assert "<!doctype html>" in root.text.lower()
            assert 'data-chirp="htmx"' in root.text
            assert 'name="view-transition"' in root.text
            links = set()
            for url in urls:
                page = await client.get(url)
                if page.status != 200:
                    failures.append((url, page.status))
                links.update(HREF.findall(page.text))
            for href in sorted(links):
                answer = await client.get(href)
                if answer.status != 200:
                    failures.append(("link " + href, answer.status))
            missing = await client.get("/no-such-route")
            failures += [] if missing.status == 404 else [("/no-such-route", missing.status)]
        return failures

    assert asyncio.run(run()) == []


@pytest.mark.parametrize("name", APPS)
def test_swaps_between_routes_return_only_the_slot(name):
    app = route_app(APPS_DIR / name)
    urls = _urls(name)

    async def run():
        failures = []
        async with TestClient(app) as client:
            for start in urls:
                for dest in urls:
                    headers = {**SWAP, "HX-Current-URL": "http://127.0.0.1" + start}
                    swap = await client.get(dest, headers=headers)
                    if swap.status != 200:
                        failures.append((start, dest, swap.status))
                    elif "<html" in swap.text or 'id="plume-slot-0"' in swap.text or "<title>" not in swap.text:
                        failures.append((start, dest, "not a slot fragment"))
        return failures

    assert asyncio.run(run()) == []


def _desktop_session():
    desktop = Path(__import__("chirp").__file__).resolve().parents[2] / "desktop"
    if desktop.is_dir() and str(desktop) not in sys.path:
        sys.path.insert(0, str(desktop))
    return pytest.importorskip("chirp_desktop.session")


@pytest.mark.parametrize("name", APPS)
def test_desktop_launch_cookie_gates_the_same_app(name):
    session = _desktop_session()
    httpx = pytest.importorskip("httpx")
    app = route_app(APPS_DIR / name)
    app.freeze()
    window = session.WindowSession(app)
    window.authority = "127.0.0.1:5555"
    urls = _urls(name)

    async def run():
        transport = httpx.ASGITransport(app=window)
        base = "http://127.0.0.1:5555"
        async with httpx.AsyncClient(transport=transport, base_url=base) as client, httpx.AsyncClient(transport=transport, base_url=base) as stranger:
            assert (await client.get("/")).status_code == 403
            launch = await client.get(window.launch_path)
            assert launch.status_code == 303 and launch.headers["location"] == "/"
            assert (await stranger.get(window.launch_path)).status_code == 403
            assert (await stranger.get("/")).status_code == 403
            assert [(await client.get(u)).status_code for u in urls] == [200] * len(urls)
            swap = await client.get(urls[-1], headers={**SWAP, "HX-Current-URL": base + "/"})
            assert swap.status_code == 200 and "<html" not in swap.text

    asyncio.run(run())


def test_query_inputs_over_http(tmp_path):
    (tmp_path / "_data").mkdir()
    (tmp_path / "_data" / "site.json").write_text('{"name": "Opal"}')
    (tmp_path / "page.plume").write_text(
        '@plume 1\ntitle = "Q"\n\n@data\n[site]\ntype = "any"\nshared = "site"\n\n'
        '[n]\ntype = "int"\ninput = true\nquery = true\ndefault = 1\n\n@layout\n{{ site.name }} n={{ n }}\n'
    )
    app = route_app(tmp_path)

    async def run():
        async with TestClient(app) as client:
            ok = await client.get("/?n=7")
            assert ok.status == 200 and "Opal n=7" in ok.text
            bad = await client.get("/?n=seven")
            assert bad.status == 400 and "not a valid int" in bad.text

    asyncio.run(run())


def test_route_app_names_its_folder_for_desktop_bundles():
    packaging = pytest.importorskip("chirp.packaging")
    app = route_app(APPS_DIR / "store", managed_assets="bundle")
    bundle = packaging.collect_bundle(app)
    if not hasattr(bundle, "resource_dirs"):
        pytest.skip("this Chirp does not collect loader folders yet")
    assert (APPS_DIR / "store").resolve() in bundle.resource_dirs

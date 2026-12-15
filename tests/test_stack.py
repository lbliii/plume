"""Run the installed stack over HTTP. The stack workflow requires all dependencies."""

import json
import shutil
from pathlib import Path
from urllib.request import urlopen

import kida
import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")
pytest.importorskip("patitas")
pytest.importorskip("rosettes")
from patitas import Markdown
from pounce.testing import TestServer

from plume.chirp_plugin import route_app
from plume.live import LiveHub

APP = Path(__file__).resolve().parents[1] / "examples" / "live" / "runs"


def get(url):
    with urlopen(url, timeout=5) as response:
        return response.read().decode()


@pytest.mark.parametrize("filtered_let", [False, True], ids=["plain", "filtered-let"])
def test_markdown_and_live_blocks_through_pounce(tmp_path, filtered_let):
    # Only this fixed, trusted fixture contributes layout source.
    root = tmp_path / "runs"
    shutil.copytree(APP, root)
    page = root / "runs" / "{run_id}" / "page.plume"
    snippet = Markdown(highlight=True)("~~~python\nprint(123)\n~~~")
    if filtered_let:
        snippet += "{% let count = lines | length %}"
    page.write_text(page.read_text().replace("<main>", "<main>" + snippet))
    hub = LiveHub()
    app = route_app(root, live=hub, managed_assets="bundle")
    hub.publish("runs/r1/log", [{"n": 1, "text": "<ready>"}])
    hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
    with TestServer(app) as server:
        url = server.url + "/runs/r1"
        html = get(url)
        assert 'class="rosettes"' in html and 'class="syntax-number">123<' in html
        assert hub.generation in html
        with urlopen(url + "?plume-live=1&since=0", timeout=5) as stream:
            assert stream.headers.get_content_type() == "text/event-stream"
            messages = []
            for line in stream:
                if line.startswith(b"data: "):
                    messages.append(json.loads(line[6:]))
                    if len(messages) == 3:
                        break
            if filtered_let and kida.__version__ == "0.14.0":
                # Kida 0.14 cannot render a block with a filtered top-level
                # let. Both failed blocks must request a full-page resync.
                assert [m["m"] for m in messages] == ["hello", "resync", "resync"]
                assert all("html" not in m for m in messages[1:])
            else:
                assert [m["m"] for m in messages] == ["hello", "append", "replace"]
                assert "&lt;ready&gt;" in messages[1]["html"]
                assert "running" in messages[2]["html"]
    assert hub.connection_count == 0


def make_app(root):
    from chirp import Response

    hub = LiveHub(retry_ms=200)
    app = route_app(root, live=hub, managed_assets="bundle")

    @app.route("/publish")
    async def publish():
        hub.publish("tenants/beta/feed", [{"text": "private"}])
        hub.publish("tenants/acme/feed", [{"text": "new row"}])
        return Response("sent")

    @app.route("/burst")
    async def burst():
        hub.publish("tenants/acme/feed", [{"text": f"row {i}"} for i in range(55)])
        return Response("sent")

    @app.route("/count")
    async def count():
        return Response(str(hub.connection_count))

    return app


def test_browser_reconnect_and_navigation(tmp_path):
    root = tmp_path / "runs"
    shutil.copytree(APP, root)
    template = root / "t" / "{tenant}" / "page.plume"
    source = template.read_text().replace("<main>", '<main><textarea id="draft"></textarea>')
    template.write_text(source)
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime, runtime.chromium.launch() as browser:
        page = browser.new_page()
        page.set_default_timeout(8000)
        with TestServer(make_app(root), shutdown_timeout=1.0) as server:
            port = server.port
            page.goto(server.url + "/t/acme")
            page.wait_for_function("window.PlumeLive?.connected")
            page.fill("#draft", "unsent")
            page.evaluate("window.marker = 'same document'")
            get(server.url + "/publish")
            page.wait_for_selector("#feed li")
            assert page.locator("#feed").inner_text() == "new row"
            get(server.url + "/burst")
            page.wait_for_selector("#feed li:text-is('row 54')")
            assert page.locator("#feed li").all_text_contents() == [f"row {i}" for i in range(5, 55)]
        # Restart with fresh first-paint data on the same URL. The worker
        # cannot recover the previous in-memory hub.
        template.write_text(source.replace("value = []", 'value = [{text = "restored"}]'))
        with TestServer(make_app(root), port=port, shutdown_timeout=1.0) as server:
            page.wait_for_function("window.PlumeLive.connected && document.querySelector('#feed li')?.textContent === 'restored'")
            assert page.input_value("#draft") == "unsent"
            get(server.url + "/publish")
            page.wait_for_selector("#feed li:text-is('new row')")
            assert page.locator("#feed li").all_text_contents() == ["restored", "new row"]
            page.click('main a[href="/"]')
            page.wait_for_function("location.pathname === '/' && !window.PlumeLive.connected")
            assert page.evaluate("window.marker") == "same document"
            page.wait_for_function("async () => (await (await fetch('/count')).text()) === '0'")


def test_desktop_live_append_keeps_only_the_last_rows():
    from test_routes_serving import _desktop_session

    session = _desktop_session()
    playwright = pytest.importorskip("playwright.sync_api")
    app = make_app(APP)
    app.freeze()
    with session.serve_window(app, max_request_size=1024 * 1024) as launch:
        with playwright.sync_playwright() as runtime, runtime.chromium.launch() as browser:
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.goto(launch)
            page.goto(page.url.rstrip("/") + "/t/acme")
            page.wait_for_function("window.PlumeLive?.connected")
            assert page.evaluate("async () => (await fetch('/burst')).ok")
            page.wait_for_selector("#feed li:text-is('row 54')")
            assert page.locator("#feed li").all_text_contents() == [f"row {i}" for i in range(5, 55)]

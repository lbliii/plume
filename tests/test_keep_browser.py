"""@keep in a real browser: drafts survive swaps, kept elements stay live, stale values drop.

Serves a small route tree through Chirp (bundled htmx, no network) and drives it with
Playwright. Skips when Chirp, Playwright or its Chromium is missing.
"""

import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")
sync_api = pytest.importorskip("playwright.sync_api")

from test_keep import _app  # noqa: E402

SERVER = textwrap.dedent(
    """
    import sys
    from plume.chirp_plugin import route_app
    route_app(sys.argv[1], managed_assets="bundle").run(host="127.0.0.1", port=int(sys.argv[2]))
    """
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def served(tmp_path):
    tree = _app(tmp_path / "app")
    assert tree.ok
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-c", SERVER, str(tmp_path / "app"), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if proc.poll() is not None:
                    pytest.fail("server exited: " + proc.stderr.read().decode()[-2000:])
                time.sleep(0.2)
        else:
            pytest.fail("server did not start")
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_drafts_survive_navigation_in_a_browser(served):
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright: {e}")
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            heading = page.locator("h1")
            box = page.locator("#composer")

            page.goto(served + "/c/one")
            box.fill("hello one")
            page.evaluate("document.getElementById('player').dataset.mark = 'live'; document.getElementById('player')._node = 1")

            page.click('a[href="/c/two"]')
            sync_api.expect(heading).to_have_text("two")
            assert page.evaluate("location.pathname") == "/c/two"
            assert page.evaluate("!!window.htmx"), "htmx did not load, so this was not a partial swap"
            sync_api.expect(box).to_have_value("")  # a different conversation has its own draft
            assert page.evaluate("document.getElementById('player')._node") == 1  # the live element was carried

            box.fill("hello two")
            page.click('a[href="/c/one"]')
            sync_api.expect(heading).to_have_text("one")
            sync_api.expect(box).to_have_value("hello one")

            page.click('a[href="/c/one/info"]')  # a sibling page that declares the same keep name
            sync_api.expect(page).to_have_url(served + "/c/one/info")
            sync_api.expect(box).to_have_value("hello one")

            page.reload()  # a full load in the same tab
            sync_api.expect(box).to_have_value("hello one")

            # a version bump (schema change) drops the old value instead of restoring it
            page.evaluate(
                """() => { const k = 'plume:keep:1::draft:c=two'; const e = JSON.parse(sessionStorage.getItem(k)); e.v = 99;
                   sessionStorage.setItem(k, JSON.stringify(e)); }"""
            )
            page.click('a[href="/c/two"]')
            sync_api.expect(heading).to_have_text("two")
            sync_api.expect(box).to_have_value("")
            assert page.evaluate("sessionStorage.getItem('plume:keep:1::draft:c=two')") is None

            # submit parks the draft; a failed post puts it back
            box.fill("to send")
            page.evaluate("Plume.keep.send(document.body)")
            assert page.evaluate("sessionStorage.getItem('plume:keep:1::draft:c=two')") is None
            assert page.evaluate("sessionStorage.getItem('plume:keep:1::draft:c=two#sent')") is not None
            page.evaluate("Plume.keep.unsend(document.body)")
            assert "to send" in page.evaluate("sessionStorage.getItem('plume:keep:1::draft:c=two')")

            # clearing the field back to its default forgets the draft
            box.fill("")
            assert page.evaluate("sessionStorage.getItem('plume:keep:1::draft:c=two')") is None
            assert errors == []
        finally:
            browser.close()

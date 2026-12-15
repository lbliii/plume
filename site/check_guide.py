"""Exercise the combined Pages artifact at the real project prefix in Chromium."""

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


class SiteHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        # Map the project prefix to the staged root without exposing sibling folders.
        return super().translate_path(path.removeprefix("/plume"))


def check(root):
    handler = partial(SiteHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as runtime, runtime.chromium.launch() as browser:
                page = browser.new_page()
                page.set_default_timeout(8000)
                base = f"http://127.0.0.1:{server.server_port}/plume/docs/"
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(base)
                page.click("button.nav-search-trigger")
                page.fill("#search-modal input", "masthead")
                page.click('#search-modal-results a[href*="/docs/review/"]')
                page.wait_for_url(base + "review/**")
                page.wait_for_selector('main h1:has-text("Review two edits")')
                page.click('main a[href$="/docs/delivery/"]')
                page.wait_for_url(base + "delivery/**")
                page.wait_for_selector('main h1:has-text("Delivery and builds")')
                page.go_back()
                page.wait_for_selector('main h1:has-text("Review two edits")')
                assert urlsplit(page.url).path == "/plume/docs/review/"
                for index in sorted((root / "docs").rglob("index.html")):
                    route = index.parent.relative_to(root / "docs")
                    page.goto(base if not route.parts else base + route.as_posix() + "/")
                    for width in (1440, 375):
                        page.set_viewport_size({"width": width, "height": 850})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (route, width)
                assert not errors, errors
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())

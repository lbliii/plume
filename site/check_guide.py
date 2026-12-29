"""Exercise the combined Pages artifact at the real project prefix in Chromium."""

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


class PreviewServer(ThreadingHTTPServer):
    # Chromium fetches the guide and scene scripts in parallel. The default
    # five pending connections can drop a vendor script during navigation.
    request_queue_size = 64


class SiteHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        # Map the project prefix to the staged root without exposing sibling folders.
        return super().translate_path(path.removeprefix("/plume"))


def check_home_navigation(page, base):
    # A broken partial swap still changes the URL and title. Exercise the
    # standalone page as well, including after a docs-to-docs navigation.
    for width, selector in ((1280, ".fura-breadcrumbs__link"), (375, ".fura-navbar__brand")):
        page.set_viewport_size({"width": width, "height": 850})
        page.goto(base)
        page.locator(".docs-content").get_by_role("link", name="Make a page", exact=True).click()
        page.wait_for_url(base + "get-started/**")
        page.locator("main #write-a-field-log").wait_for()
        home = page.locator(f'a{selector}[href="/plume/"]').first
        home.click()
        page.wait_for_url(base.removesuffix("docs/"))
        page.locator("main #study").wait_for()
        page.get_by_role("button", name="Site header", exact=True).click()
        assert page.inner_text("#count") == "2 of 2"
        page.go_back()
        page.locator("main #write-a-field-log").wait_for()


def check(root):
    handler = partial(SiteHandler, directory=str(root))
    with PreviewServer(("127.0.0.1", 0), handler) as server:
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
                page.locator("main h2#use-cases").wait_for()
                review_title = "See which pages change after a template edit with Plume"
                product_topics = {
                    "Pages": ("pages", "Pages"),
                    "Sites and routes": ("sites", "Sites and routes"),
                    "Reviewing changes": ("review", review_title),
                    "Running pages": ("running", "Running pages"),
                    "Publishing and delivery": ("publishing", "Publishing and delivery"),
                }
                topics = page.locator('nav[aria-label="Plume product topics"]')
                assert [label.strip() for label in topics.get_by_role("link").all_text_contents()] == [
                    "Documentation home", "Make a page", "Review two edits", "Pages",
                    "Sites and routes", "Running pages", "Publishing and delivery", "Commands and errors", "Research"
                ]
                content = page.locator(".docs-content")
                for label, route in [("Try an edit", "review"), ("Make a page", "get-started")]:
                    content.get_by_role("link", name=label, exact=True).click()
                    page.wait_for_url(base + route + "/**")
                    if route == "review":
                        assert content.locator('a[href$="/try-plume.zip"]').count() == 1
                    page.goto(base)
                for label, (route, title) in product_topics.items():
                    page.locator(".docs-content").get_by_role("link", name=label, exact=True).click()
                    page.wait_for_url(base + route + "/**")
                    page.wait_for_selector(f'main h1:has-text("{title}")')
                    page.goto(base)
                page.locator(".docs-content").get_by_role("link", name="Pages", exact=True).click()
                page.get_by_role("link", name="Write and render a Field log", exact=True).click()
                page.wait_for_url(base + "get-started/**")
                page.get_by_role("link", name="review two edits in Field notes", exact=True).click()
                page.wait_for_url(base + "review/**")
                page.locator("main #approve-the-affected-routes").wait_for()
                page.goto(base)
                page.locator(".docs-content").get_by_role("link", name="Publishing and delivery", exact=True).click()
                page.get_by_role("link", name="publish the reviewed journal to a local folder").click()
                page.wait_for_url(base + "routes/#build-and-open-the-site")
                page.locator("main #build-and-open-the-site").wait_for()
                page.get_by_role("link", name="Follow the chart stylesheet through a build", exact=True).click()
                page.wait_for_url(base + "delivery/**")
                page.goto(base)
                page.locator(".docs-content").get_by_role("link", name="Running pages", exact=True).click()
                page.locator(".docs-content").get_by_role("link", name="Motion Studio", exact=True).click()
                page.wait_for_url(base + "motion/**")
                page.wait_for_selector('main h1:has-text("Motion Studio")')
                page.goto(base + "preview/#give-a-disclosure-motion")
                page.locator("#give-a-disclosure-motion").wait_for()
                page.goto(base)
                page.get_by_role("link", name="Browse Plume research", exact=True).click()
                page.wait_for_url(base + "research/**")
                page.wait_for_selector('main h1:has-text("Research")')
                page.get_by_role("link", name="Read the Pressroom study", exact=True).click()
                page.wait_for_url(base + "pressroom/**")
                page.wait_for_selector('main h1:has-text("What survives an app rewrite?")')
                page.goto(base)
                page.click("button.nav-search-trigger")
                page.fill("#search-modal input", "masthead")
                # The empty search panel also has a shortcut to Review.
                # Use the result a reader sees and verify its heading link.
                page.locator("#search-modal-results").get_by_role(
                    "option", name=review_title
                ).click()
                page.wait_for_url(base + "review/#change-the-masthead")
                page.wait_for_selector(f'main h1:has-text("{review_title}")')
                expect(page.locator("main #change-the-masthead")).to_be_in_viewport()
                page.get_by_role("link", name="trace the chart stylesheet", exact=True).click()
                page.wait_for_url(base + "delivery/**")
                page.wait_for_selector('main h1:has-text("Delivery and builds")')
                page.go_back()
                page.wait_for_selector(f'main h1:has-text("{review_title}")')
                assert urlsplit(page.url).path == "/plume/docs/review/"
                check_home_navigation(page, base)
                page.set_viewport_size({"width": 375, "height": 850})
                page.goto(base)
                page.get_by_role("button", name="Toggle navigation sidebar").click()
                page.locator('nav[aria-label="Plume product topics"]').get_by_role(
                    "link", name="Running pages", exact=True
                ).click()
                page.wait_for_url(base + "running/**")
                page.wait_for_selector('main h1:has-text("Running pages")')
                for index in sorted((root / "docs").rglob("index.html")):
                    route = index.parent.relative_to(root / "docs")
                    page.goto(base if not route.parts else base + route.as_posix() + "/")
                    intercepted = page.locator(
                        'a[href="/plume/"]:not([hx-boost="false"]), a[href="/plume/"][hx-preload]'
                    )
                    assert intercepted.count() == 0, route
                    for width in (1440, 375):
                        page.set_viewport_size({"width": width, "height": 850})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (route, width)
                page.goto(base + "../motion.html#scenes")
                page.click('.scene-links a[href*="/product/"]')
                page.emulate_media(reduced_motion="reduce")
                page.click(".marks button:nth-child(2)")
                assert page.inner_text(".player output") == "50%"
                assert not errors, errors
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())

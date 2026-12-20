"""Check a trusted, generated Plume gallery with local Playwright Chromium."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from plume import __version__
from plume.browser import check_wide_layout
from plume.edit import review


def check_download(out):
    """Repeat the reader's first two reviews using only the published ZIP."""
    with TemporaryDirectory() as tmp, ZipFile(out / "try-plume.zip") as archive:
        archive.extractall(tmp)
        kit = Path(tmp) / "try-plume"
        instructions = (kit / "README.txt").read_text()
        for draft, owner, views in (
            ("entry", "field/page.plume", ["/field"]),
            ("header", "_components/masthead.plume", ["/", "/field"]),
        ):
            assert f"plume review fieldnotes {draft}.plume-edit" in instructions
            report = review(kit / "fieldnotes", kit / f"{draft}.plume-edit")
            assert report["owners"] == [owner] and report["views"] == views
            assert not report["staged"]


def check_studio(page):
    page.click('a[href="motion.html"]')
    page.wait_for_selector("#flower")
    page.wait_for_function("document.getElementById('quiet').hidden === false")
    assert page.is_disabled("#play") and page.is_visible("#quiet")
    page.focus("#spread")
    page.keyboard.press("End")
    assert page.inner_text('output[for="spread"]') == "100%"
    page.click('[data-palette="Citrus"]')
    page.click("#code-open")
    assert "#ff5321" in page.inner_text("#snippet code")
    page.keyboard.press("Escape")
    page.click("#reset")
    assert page.input_value("#spread") == "64"
    page.emulate_media(reduced_motion="no-preference")
    page.click("#play")
    page.wait_for_function("document.getElementById('spread').value !== '64'")
    page.click("#play")
    page.click("#expand")
    page.keyboard.press("Escape")
    assert page.get_attribute("#expand", "aria-pressed") == "false"

    def choose(name):
        page.click(f'.studies a[href="#{name}"]')
        page.wait_for_selector(f'[data-demo="{name}"]')

    choose("entrances")
    page.select_option("#entry", label="Scale")
    assert page.is_disabled("#distance")
    page.click("#replay")
    assert page.get_attribute("#poster", "data-plume-motion") == "scale"
    choose("panels")
    page.select_option("#edge", "start")
    page.click("#toggle-blade")
    page.wait_for_selector("#blade")
    page.click("#close-blade")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_selector("#blade", state="hidden")
    assert page.evaluate("document.activeElement.id") == "toggle-blade"
    choose("lists")
    before = page.locator("#prints li").all_text_contents()
    page.click("#shuffle")
    after = page.locator("#prints li").all_text_contents()
    assert before != after and sorted(before) == sorted(after)
    page.click("#cascade")
    assert page.get_attribute("#prints", "data-plume-group") == "cascade"
    choose("feedback")
    for name in ("Lift", "Press", "Pending", "Confirm", "Pulse", "Blink"):
        page.select_option("#effect", label=name)
        page.click("#sample")
        assert page.get_attribute("#sample", "data-plume-motion") == name.lower()
        assert page.inner_text("#saved") == ("Saving…" if name == "Pending" else "Saved")
    choose("scroll")
    page.select_option("#scroll-kind", label="Scroll")
    page.click("#next-print")
    page.wait_for_function("document.getElementById('strip').scrollTop > 0")
    assert not page.evaluate("document.getAnimations().some(a=>a.playState==='running')")
    choose("navigation")
    gallery = page.frame_locator("[data-demo=navigation] iframe")
    gallery.locator('a[href*="prints/fold"]').click()
    gallery.locator("#inspect").wait_for()
    gallery.locator(".return").click()
    gallery.locator(".collection").wait_for()
    choose("bloom")
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 850})
        for name in ("bloom", "entrances", "panels", "lists", "feedback", "scroll", "navigation"):
            choose(name)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (name, width)
            assert page.locator(".controls").evaluate("el=>el.scrollWidth <= el.clientWidth + 1"), (name, width)

    page.click('.studio-actions a[href="#scenes"]')
    assert page.locator(".scene-links span").evaluate_all(
        "cards => new Set(cards.map(card=>card.clientWidth)).size === 1"
    )
    page.click(".scene-links a:first-child")
    page.click(".notes")
    page.click(".studies button:nth-child(2)")
    assert page.get_attribute(".studies button:nth-child(2)", "aria-pressed") == "true"
    page.keyboard.press("Escape")
    page.click(".read")
    assert page.get_attribute(".read", "aria-expanded") == "true"
    page.click('[data-link="atelier"]')
    page.click("#proof")
    assert page.is_visible(".proof-copy")
    page.click("#inspect")
    page.click(".deck")
    assert page.inner_text(".player output") == "100%"
    page.click('[data-link="orbit"]')
    page.click(".bench-toggle")
    assert page.is_visible(".readout")
    page.click(".marks button:nth-child(2)")
    assert page.inner_text(".player output") == "50%"
    page.click(".home")
    page.wait_for_selector("#flower")


def check(browser, out):
    page = browser.new_page(reduced_motion="reduce")
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda error: errors.append(f"{page.url}: {error}"))
    page.route(
        "**/*",
        lambda route: (
            route.continue_() if route.request.url.startswith(("file:", "data:")) else route.abort()
        ),
    )

    def visit(name):
        page.goto((out / name).as_uri(), wait_until="load")

    page.set_viewport_size({"width": 375, "height": 865})
    visit("index.html")
    page.set_viewport_size({"width": 320, "height": 800})
    assert page.locator(".mast").evaluate(
        """mast => {
          const box = s => mast.querySelector(s).getBoundingClientRect();
          return box('.brand').bottom > box('.btn').top && box('.btn').bottom <= box('nav').top;
        }"""
    )
    page.set_viewport_size({"width": 375, "height": 865})
    assert __version__ in page.inner_text(".intro .kicker")
    assert page.inner_text("footer span") == __version__
    page.evaluate("localStorage.setItem('fura-theme','oled')")
    page.reload()
    assert page.locator("html").get_attribute("data-theme") == "dark"
    page.click("#theme")
    assert page.evaluate("localStorage.getItem('fura-theme')") == "light"
    assert page.locator("#study a[download]").get_attribute("href") == "try-plume.zip"
    assert page.inner_text("#count") == "1 of 2"
    assert page.inner_text("#owner") == "field/page.plume"
    assert page.locator("#marks span").all_text_contents() == ["Unchanged", "Changed"]
    page.get_by_role("button", name="Site header", exact=True).click()
    assert page.inner_text("#count") == "2 of 2"
    assert page.inner_text("#owner") == "_components/masthead.plume"
    # Loading the example apps during first playback can stall WebKit.
    assert page.locator("#picks iframe[src]").count() == 0
    page.locator("#picks .thumb").first.scroll_into_view_if_needed()
    page.wait_for_selector("#picks iframe[src]")
    page.set_viewport_size({"width": 1280, "height": 720})
    check_wide_layout(page)
    assert page.locator("#marks span").all_text_contents() == ["Changed", "Changed"]
    assert page.inner_text("#new").endswith("Trail journal")
    page.get_by_role("button", name="Entry heading", exact=True).click()
    assert page.inner_text("#new").endswith("Daybreak.")
    assert page.locator("#marks .changed strong").all_text_contents() == ["Entry"]
    # Each page link must open the selected draft, even after switching back.
    for choice, header, title in (
        ("Entry heading", "Ridge journal", "Daybreak."),
        ("Site header", "Trail journal", "First light."),
    ):
        page.get_by_role("button", name=choice, exact=True).click()
        page.locator("#marks a").last.click()
        assert page.inner_text("main h1") == title
        assert page.locator("header a").first.inner_text() == header
        page.locator("header a").first.click()
        assert page.inner_text("main h1") == "Above the clouds."
        assert page.locator("header a").first.inner_text() == header
        visit("index.html")
        page.get_by_role("button", name=choice, exact=True).click()
        page.locator("#marks a").first.click()
        assert page.locator("header a").first.inner_text() == header
        visit("index.html")
    page.get_by_role("link", name="Try it with Python", exact=False).click()
    page.wait_for_url("**/index.html#try")
    assert page.locator("#try a[download]").get_attribute("href") == "try-plume.zip"
    page.click("#theme")
    rows = page.evaluate("window.examples")
    page.get_by_role("link", name="Run these reviews offline", exact=False).click()
    page.wait_for_url("**/docs.html#start")
    assert page.get_by_role("heading", name="Make your first edit.").is_visible()
    visit("gallery.html")
    assert page.get_by_role("heading", name="Build a site with shared layouts").is_visible()
    assert page.get_by_text("Live collaboration · Local event adapter", exact=True).is_visible()
    page.get_by_role("link", name="View source for Field notes", exact=True).click()
    page.wait_for_url("**/gallery.html#fieldnotes/source")
    page.wait_for_function("document.querySelector('#code').textContent.includes('@plume')")
    visit("gallery.html")
    assert page.get_by_role("link", name="Follow guide for Field notes").get_attribute(
        "href"
    ) == "https://lbliii.github.io/plume/docs/review/"
    check_studio(page)
    pages = ["index.html", "gallery.html", "how.html", "docs.html", "motion.html"]
    for row in rows:
        pages.extend("preview/" + row["id"] + "/" + file for file in row["files"].values())
        for report in row["links"].values():
            assert (out / report).is_file(), report
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        for file in pages:
            visit(file)
            if page.locator('form[action^="/"]').count():
                errors.append(f"{file} points at a host-only form endpoint")
            if page.locator("form").count() and not page.locator(
                """meta[http-equiv="Content-Security-Policy"][content="form-action 'none'"]"""
            ).count():
                errors.append(f"{file} allows native form submission in an offline example")
            if page.evaluate("document.documentElement.scrollWidth > innerWidth + 1"):
                errors.append(f"{file} overflows at {width}px")
            if page.evaluate("Array.from(document.images).some(img=>!img.naturalWidth)"):
                errors.append(f"{file} has missing images")
            if width == 390:
                for url in page.evaluate(
                    "Array.from(document.querySelectorAll('a[href],script[src],link[href]'),el=>el.href||el.src)"
                ):
                    dest = urlsplit(url)
                    if dest.scheme == "file" and not Path(unquote(dest.path)).exists():
                        errors.append(f"{file} links to missing {dest.path}")
        print(f"Checked all previews at {width}px", flush=True)
    page.goto((out / "gallery.html").as_uri() + "#choreography")
    page.frame_locator("#frame").locator(".source").click()
    page.wait_for_url("**/gallery.html#choreography/source")
    page.wait_for_function("document.querySelector('#code').textContent.includes('data-plume-timeline')")
    page.goto((out / "gallery.html").as_uri() + "#fieldnotes")
    page.click('[data-width="390"]')
    assert (
        page.frame_locator("#frame").locator("body").evaluate("el=>el.ownerDocument.defaultView.innerWidth")
        == 390
    )
    profile = page.frame_locator("#frame").locator("#profile")
    profile.click()
    assert profile.get_attribute("aria-pressed") == "false"
    assert not page.frame_locator("#frame").locator(".elevation").is_visible()
    page.frame_locator("#frame").locator("header a").first.click()
    page.wait_for_function("document.querySelector('#route').value==='/'")
    page.click('[data-tab="source"]')
    page.wait_for_function("document.querySelector('#code').textContent.includes('@plume')")
    page.click('[data-tab="owners"]')
    assert "elevation.css" in page.inner_text("#owners")
    page.click('[data-tab="delivery"]')
    assert "Optimized" in page.inner_text("#delivery")
    page.goto((out / "gallery.html").as_uri() + "#routes-docs")
    page.select_option("#route", "/routing/layouts/nesting")
    page.frame_locator("#frame").get_by_text("This nested subpage", exact=False).first.wait_for()
    page.goto((out / "gallery.html").as_uri() + "#stress-feed")
    page.frame_locator("#frame").locator("#like-pinned").wait_for()
    visit("preview/stress-dashboard/index.html")
    for period in ("7d", "30d", "90d"):
        page.click("#period-" + period)
        for segment in ("web", "ios", "all"):
            page.click("#segment-" + segment)
            assert page.evaluate(
                "(id)=>document.querySelector('#report').innerHTML===document.getElementById(id).innerHTML",
                "view-" + period + "-" + segment,
            )
    visit("preview/desktop-chat/index.html")
    page.fill("#message", "local only")
    page.click(".send")
    assert page.get_by_text("local only", exact=True).is_visible()
    visit("preview/stress-feed/index.html")
    page.click("#like-pinned")
    assert page.get_attribute("#like-pinned", "aria-pressed") == "false"
    page.fill(".composer input", "Example post")
    page.click(".composer button")
    assert page.get_by_text("You · Example post").is_visible()
    visit("preview/live-runs/runs/r1/index.html")
    page.fill('[aria-label="Private draft"]', "Draft")
    page.fill('[aria-label="Update"]', "Shared")
    page.click("form button")
    assert page.get_by_text("Shared", exact=True).count() == 2
    assert page.input_value('[aria-label="Private draft"]') == "Draft"
    if (out / "preview/gilded").exists():
        visit("preview/gilded/index.html")
        page.locator('a[href$="product/publishing/index.html"]').first.evaluate("a=>a.click()")
        page.wait_for_url("**/product/publishing/index.html")
        assert page.locator("[data-page=publishing]").count() == 1
    page.close()
    if errors:
        raise AssertionError("\n".join(errors))


if __name__ == "__main__":
    check_download(Path(sys.argv[1]))
    with sync_playwright() as runner:
        b = runner.chromium.launch()
        try:
            check(b, Path(sys.argv[1]).resolve())
        finally:
            b.close()

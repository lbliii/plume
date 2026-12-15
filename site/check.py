"""Check a trusted, generated Plume gallery with local Playwright Chromium."""

import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright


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

    visit("index.html")
    page.click('[data-edit="1"]')
    assert page.locator("#marks a:not(.changed)").count() == 0
    page.click("#theme")
    rows = page.evaluate("window.examples")
    pages = ["index.html", "gallery.html", "how.html", "docs.html"]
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
    with sync_playwright() as runner:
        b = runner.chromium.launch()
        try:
            check(b, Path(sys.argv[1]).resolve())
        finally:
            b.close()

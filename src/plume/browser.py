"""Browser assertions for rendered pages, using the optional sync Playwright API.

Callers choose what matters on each page and verify the outcome of an activation.
These checks never inject styles, scroll a first-screen assertion, or take a baseline.
"""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


class BrowserCheckError(AssertionError):
    """A rendered page failed a check, or the browser could not verify it."""


def check_viewport(page: Page) -> None:
    """Reject horizontal document overflow. Local scrollable regions are allowed."""
    overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
    if overflow > 1:
        raise BrowserCheckError(f"{page.url} overflows the viewport by {overflow}px")


def check_wide_layout(
    page: Page,
    widths: tuple[int, ...] = (1440, 1920, 2048, 2560, 3440, 3840, 4096, 5120),
) -> None:
    """Compare headline breaks and column space across increasing desktop widths."""
    original = page.viewport_size
    if original is None:
        raise ValueError("Use a page with an explicit viewport")
    if len(widths) < 2 or widths[0] <= 0 or any(a >= b for a, b in zip(widths, widths[1:])):
        raise ValueError("Choose at least two increasing positive widths")
    probe = files("plume").joinpath("static/wide-layout.js").read_text(encoding="utf-8")
    peaks = {}
    try:
        for width in widths:
            page.set_viewport_size({"width": width, "height": original["height"]})
            result = page.evaluate(probe, peaks)
            peaks = result["peaks"]
            if result["issues"]:
                raise BrowserCheckError(
                    f"{page.url} at {width}px: " + "; ".join(result["issues"])
                )
    finally:
        page.set_viewport_size(original)


def _bounds(target: Locator) -> dict[str, float]:
    if not target.is_visible():
        raise BrowserCheckError(f"{target} is not visible")
    return target.evaluate("""el => {
        const {left, right, top, bottom} = el.getBoundingClientRect();
        return {left, right, top, bottom};
    }""")


def check_in_view(target: Locator) -> None:
    """Require the full target box in the viewport, including ancestor clipping."""
    _bounds(target)
    ratio = target.evaluate("""el => new Promise(resolve => {
        const observer = new IntersectionObserver(([entry]) => {
            observer.disconnect();
            resolve(entry.intersectionRatio);
        });
        observer.observe(el);
    })""")
    if ratio < 0.999:
        raise BrowserCheckError(
            f"{target} is clipped or outside the viewport ({ratio:.1%} visible)"
        )


def check_stacked(*targets: Locator) -> None:
    """Require separate, ordered rows, even for labels that wrap."""
    if len(targets) < 2:
        raise ValueError("Choose at least two elements to compare")
    previous = _bounds(targets[0])
    for above, below in zip(targets, targets[1:]):
        current = _bounds(below)
        if previous["bottom"] > current["top"] + 0.5:
            raise BrowserCheckError(f"{below} overlaps or shares a row with {above}")
        previous = current


def click_stable(target: Locator) -> None:
    """Click at a fixed point and fail if focus changes move the target out from under it.

    Intended for top-level document controls. Always release the pointer. The caller
    must independently check navigation or the expected application state.
    """
    target.click(trial=True)
    mouse = target.page.mouse
    box = _bounds(target)
    x = (box["left"] + box["right"]) / 2
    y = (box["top"] + box["bottom"]) / 2
    mouse.move(x, y)
    hit = "(el, [x,y]) => el.contains(document.elementFromPoint(x,y))"
    if not target.evaluate(hit, [x, y]):
        raise BrowserCheckError(f"{target} is obscured at ({x}, {y})")
    mouse.down()
    try:
        target.page.evaluate(
            "new Promise(resolve => requestAnimationFrame(() => resolve()))"
        )
        if not target.evaluate(hit, [x, y]):
            raise BrowserCheckError(f"{target} moved during activation at ({x}, {y})")
    finally:
        mouse.up()


def check_contrast(target: Locator) -> float:
    """Check a text element against its solid background. Return the contrast ratio.

    Call on the element that paints the text. Reject uncertain backgrounds instead
    of treating gradients, compositing or missing text as a passing measurement.
    """
    _bounds(target)
    result = target.evaluate("""el => {
        const style = getComputedStyle(el);
        const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
        function rgba(color) {
            ctx.clearRect(0, 0, 1, 1);
            ctx.fillStyle = color;
            ctx.fillRect(0, 0, 1, 1);
            return ctx.getImageData(0, 0, 1, 1).data;
        }
        function luminance(rgb) {
            const channel = n => (n /= 255) <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4;
            return .2126*channel(rgb[0]) + .7152*channel(rgb[1]) + .0722*channel(rgb[2]);
        }
        if (!(el.innerText || el.value || '').trim()) return {reason:'no text'};
        const fg = rgba(style.color);
        if (fg[3] !== 255) return {reason:'translucent text'};
        let bg;
        for (let node = el; node; node = node.parentElement) {
            const s = getComputedStyle(node);
            if (s.opacity !== '1' || s.filter !== 'none' || s.mixBlendMode !== 'normal')
                return {reason:'composited text'};
            if (bg) continue;
            if (s.backgroundImage !== 'none') return {reason:'image or gradient'};
            const color = rgba(s.backgroundColor);
            if (!color[3]) continue;
            if (color[3] !== 255) return {reason:'translucent background'};
            bg = color;
        }
        if (!bg) return {reason:'no solid background'};
        const a = luminance(fg), b = luminance(bg);
        const large = parseFloat(style.fontSize) >= (parseFloat(style.fontWeight) >= 700 ? 18.67 : 24);
        return {ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05), minimum:large ? 3 : 4.5};
    }""")
    if "reason" in result:
        raise BrowserCheckError(f"{target} contrast unverified ({result['reason']})")
    if result["ratio"] < result["minimum"]:
        raise BrowserCheckError(
            f"{target} contrast {result['ratio']:.2f} is below {result['minimum']}"
        )
    return result["ratio"]


def review_design(page: Page) -> list[dict]:
    """Compare rendered peers and heading levels in the current viewport and state.

    Returns advisory evidence. Never changes focus, activates controls or edits styles.
    """
    probe = files("plume").joinpath("static/design-review.js").read_text(encoding="utf-8")
    return page.evaluate(probe)

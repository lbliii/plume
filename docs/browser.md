# Check a rendered page

A link can exist in the markup and still be hidden behind a toolbar.
Check its position, then click it and check where you land.

In a trusted checkout, install the browser tools.

```sh
python -m pip install '.[browser]'
python -m playwright install chromium
```

Pass the helper a Playwright page with the styles loaded and a visible link named **Guide**.

```python
from plume.browser import check_contrast, check_in_view, check_viewport, click_stable
from playwright.sync_api import expect

def open_guide(page):
    check_viewport(page)
    link = page.get_by_role("link", name="Guide")
    check_in_view(link)
    check_contrast(link)
    click_stable(link)
    expect(page.get_by_role("heading", name="Guide")).to_be_visible()
```

The position check looks at the element before scrolling. The click check verifies that the same control receives the pointer after focus changes. The final assertion checks that you actually reached the guide.

Use `check_stacked(path, title, section)` for labels that need separate rows. Call `check_contrast` on the element that paints the text. It measures solid colors and raises `BrowserCheckError` when it can’t verify the result, for example over a gradient.

## Check a homepage on wide screens

A wider window can squeeze a column when its padding grows faster than its container.
Run this on a loaded page with reduced motion and a fixed viewport.

```python
from plume.browser import check_wide_layout

check_wide_layout(page)
```

The check resizes the page from 1440 through 5120 CSS pixels, waits for fonts and
layout, and restores the original viewport even on failure. It checks horizontal
overflow, clipped heading text, split words, punctuation alone on a line and
extra lines in visible text `h1` headings. It also flags a heading or adjacent
grid or flex column that loses more than both 16 pixels and 10% of its widest
content area. Decorative SVG lettering and hidden text are excluded.

Use `check_wide_layout(page, widths=(1440, 1920, 2560))` to compare a particular
desktop layout. Keep deliberate changes of layout in separate ranges. Use a
fresh page if resize handlers change application state.

"""Regression cases for the optional rendered-page assertions."""

import pytest

from plume.browser import (
    BrowserCheckError,
    check_contrast,
    check_in_view,
    check_stacked,
    check_viewport,
    check_wide_layout,
    click_stable,
)

api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with api.sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={"width": 320, "height": 740})
    yield page
    page.close()


def test_viewport_and_clipping_are_independent(page):
    page.set_content(
        '<div style="height:12px;overflow:hidden"><p style="margin:0;height:30px">Hi</p></div>'
    )
    check_viewport(page)
    with pytest.raises(BrowserCheckError, match="clipped"):
        check_in_view(page.locator("p"))
    page.set_content('<div style="width:400px;height:800px"></div><p>Below</p>')
    with pytest.raises(BrowserCheckError, match="overflows"):
        check_viewport(page)
    with pytest.raises(BrowserCheckError, match="viewport"):
        check_in_view(page.locator("p"))
    assert page.evaluate("scrollY") == 0


def test_separate_rows(page):
    page.set_content("<small>category</small><a>article</a><span>section</span>")
    rows = [page.locator(tag) for tag in ("small", "a", "span")]
    with pytest.raises(BrowserCheckError, match="shares a row"):
        check_stacked(*rows)
    page.add_style_tag(content="small, span { display:block }")
    check_stacked(*rows)
    check_in_view(rows[0])
    with pytest.raises(BrowserCheckError, match="not visible"):
        check_in_view(page.locator("missing"))


@pytest.mark.parametrize(
    ("heading", "width", "problem"),
    [
        ("Markdown,<br><em>unfolded.</em>", "8.5ch", "stranded punctuation"),
        ("Render HTML<br>with Python.", "4ch", "splits word"),
        ("Which pages will<br>this edit change?", "13ch", "grew from 2 lines"),
    ],
)
def test_wide_layout_detects_breaks_without_document_overflow(page, heading, width, problem):
    page.set_content(f"""
        <style>
          h1 {{ font: 32px/1 monospace; overflow-wrap: anywhere; width: 25ch }}
          @media (min-width: 2048px) {{ h1 {{ width: {width} }} }}
        </style><h1>{heading}</h1>
    """)
    original = page.viewport_size
    with pytest.raises(BrowserCheckError, match=r"2048px.*" + problem):
        check_wide_layout(page)
    assert page.viewport_size == original


def test_wide_layout_measures_grid_content_inside_padding(page):
    page.set_content("""
        <style>
          main {display:grid; grid-template-columns:1fr 1fr}
          aside {min-width:0; padding-inline:max(40px, (100vw - 1280px)/2)}
        </style>
        <main><div><h1>Title</h1></div><aside>Demo</aside></main>
    """)
    with pytest.raises(BrowserCheckError, match=r"1920px.*aside narrowed.*1440px"):
        check_wide_layout(page)


def test_wide_layout_ignores_hidden_text_and_allows_deliberate_lines(page):
    page.set_content("""
        <h1 style="max-width:600px">Markdown,<br><em>unfolded.</em></h1>
        <h1 hidden>Hidden<br>,</h1>
        <h1><span class="sr">Hidden<br>,</span><svg aria-hidden="true"></svg></h1>
        <div style="overflow:auto"><div style="width:6000px">Scrollable</div></div>
    """)
    original = page.viewport_size
    check_wide_layout(page)
    assert page.viewport_size == original
    with pytest.raises(ValueError, match="increasing"):
        check_wide_layout(page, (2048, 1440))


def test_wide_layout_catches_clipped_headline(page):
    page.set_content('<div style="overflow:clip;width:32px"><h1>Markdown,</h1></div>')
    with pytest.raises(BrowserCheckError, match="h1 text is clipped"):
        check_wide_layout(page)


def test_contrast_is_measured_or_explicitly_unverified(page):
    page.set_content(
        '<body style="background:black;color:white"><span>Title</span></body>'
    )
    target = page.locator("span")
    assert check_contrast(target) == pytest.approx(21)
    page.add_style_tag(content="span {color:black}")
    with pytest.raises(BrowserCheckError, match="below"):
        check_contrast(target)
    page.add_style_tag(content="span {background:linear-gradient(white,black)}")
    with pytest.raises(BrowserCheckError, match="unverified.*gradient"):
        check_contrast(target)


def test_click_checks_the_same_point_after_focus_moves(page):
    page.set_content("""<input onblur="this.style.display='none'" style="display:block;height:80px">
        <button onclick="this.title='activated'"><span>Open</span></button>""")
    page.locator("input").focus()
    target = page.locator("button")
    with pytest.raises(BrowserCheckError, match="moved during activation"):
        click_stable(target)
    assert not target.get_attribute("title")
    click_stable(target)
    assert target.get_attribute("title") == "activated"


def test_design_review_uses_visible_peers_without_activating_them(page):
    from plume.browser import review_design

    page.set_content("""
        <style>
            h1 { font-size: 1rem }
            h2 { font-size: 2rem }
            .card { padding: 8px }
            #odd { padding: 12px }
            button { color: black; background: white; border: none }
        </style>
        <main>
            <h1 id="title">Title</h1><h2 hidden>Hidden</h2><h2 id="section">Section</h2>
            <div class="card">A</div><div class="card">B</div><div class="card" id="odd">C</div>
            <button class="btn" data-variant="quiet">Back</button>
            <button class="btn" id="primary" data-variant="primary">OK</button>
            <button class="btn" id="disabled" data-variant="primary" disabled>Save</button>
        </main>
    """)
    page.locator("#primary").focus()
    rows = review_design(page)
    assert sorted((row["code"], row["selector"]) for row in rows) == [
        ("competing-variant", "#primary"),
        ("inconsistent-spacing", "#odd"),
        ("inverted-hierarchy", "#section"),
        ("missing-state", "#disabled"),
    ]
    assert rows[0]["related"]["selector"] == "#title"
    assert rows[0]["values"]["fontSize"] == "32px"
    assert page.evaluate("document.activeElement.id") == "primary"
    page.add_style_tag(content="""
        h1 { font-size: 3rem }
        #odd { padding: 8px }
        [data-variant=primary] { background: blue }
        button:disabled { opacity: 0.5 }
    """)
    assert review_design(page) == []


def test_design_review_compares_a_modifier_with_default_only_in_its_group(page):
    from plume.browser import review_design

    page.set_content("""
        <div>
            <button class="btn btn-accent" disabled>Check signature</button>
            <button class="btn" disabled>Clear</button>
        </div>
        <aside><button class="btn">Other</button></aside>
    """)
    (issue,) = review_design(page)
    assert issue["code"] == "competing-variant"
    assert "btn-accent" in issue["reason"]
    page.add_style_tag(content=".btn-accent { color: navy }")
    assert not review_design(page)

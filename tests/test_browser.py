"""Regression cases for the optional rendered-page assertions."""

import pytest

from plume.browser import (
    BrowserCheckError,
    check_contrast,
    check_in_view,
    check_stacked,
    check_viewport,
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

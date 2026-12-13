"""The stress pages push styling and layout: each must check with no errors and render to a full document."""

import pytest

from plume import Page, analyze

NAMES = {
    "store": ("Cart", 'action="/cart/add"'),
    "feed": ("like-pinned", "prefers-color-scheme"),
    "blog": ("One file, one page", "@font-face"),
    "news": ("The Harbor Ledger", "column-count"),
    "dashboard": ("<polyline", "stroke-dasharray"),
}


@pytest.fixture
def stress(examples):
    return examples / "stress"


@pytest.mark.parametrize("name", sorted(NAMES))
def test_stress_page_checks_with_no_errors(stress, name):
    path = stress / f"{name}.plume"
    result = analyze(path.read_text(), path)
    errors = [d for d in result.report.diagnostics if d.severity == "error"]
    assert errors == [], result.report.format(path.name)


@pytest.mark.parametrize("name", sorted(NAMES))
def test_stress_page_renders_as_a_document(stress, name):
    html = Page.load(stress / f"{name}.plume").render_document()
    assert html.lstrip().lower().startswith("<!doctype html>")
    for needle in NAMES[name]:
        assert needle in html


def test_dashboard_charts_are_server_drawn(stress):
    html = Page.load(stress / "dashboard.plume").render_document()
    initial, *views = html.split("<template")
    assert "<script" not in initial
    assert initial.count("<polyline") == 5  # four sparklines and the main chart
    assert len(views) == 9
    assert all(view.count("<polyline") == 5 for view in views)


def test_blog_maps_literal_template_examples(stress):
    from plume.roundtrip import inspect_page

    inspect_page(stress / "blog.plume")

from pathlib import Path

import pytest

from plume.page import Page
from plume.themes_api import THEMES, apply_theme, theme_css

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_opal_theme_is_packaged_with_fallbacks() -> None:
    css = theme_css("opal")
    assert "prefers-reduced-transparency" in css
    assert "forced-colors" in css
    assert THEMES == ("opal",)


def test_render_document_with_theme_puts_theme_before_page_styles() -> None:
    page = Page.load(EXAMPLES / "hello.plume")
    plain = page.render_document()
    themed = page.render_document(theme="opal")
    assert 'data-plume-theme="opal"' in themed
    assert 'data-plume-theme' not in plain
    if "<style>" in plain:
        assert themed.index('data-plume-theme="opal"') < themed.index("<style>")


def test_unknown_theme_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown theme"):
        apply_theme("<html></html>", "nope")

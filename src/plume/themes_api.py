"""Document themes for render_document: packaged, classless stylesheets."""

from __future__ import annotations

from functools import cache
from importlib.resources import files

__all__ = ["THEMES", "apply_theme", "theme_css"]

THEMES: tuple[str, ...] = ("opal",)


@cache
def theme_css(name: str) -> str:
    """Return a packaged theme's CSS. Raises ValueError for an unknown theme."""
    if name not in THEMES:
        raise ValueError(f"unknown theme {name!r}; choose from {', '.join(THEMES)}")
    return files("plume").joinpath("themes", f"{name}.css").read_text(encoding="utf-8")


def apply_theme(document: str, name: str) -> str:
    """Insert the theme as the first stylesheet in the document head.

    It goes first so a page's own <style> still wins over the theme.
    """
    tag = f'<style data-plume-theme="{name}">\n{theme_css(name)}</style>\n'
    marker = "</title>"
    at = document.find(marker)
    if at < 0:
        at = document.find("</head>")
        return document[:at] + tag + document[at:] if at >= 0 else tag + document
    at += len(marker)
    return document[:at] + "\n" + tag + document[at:]

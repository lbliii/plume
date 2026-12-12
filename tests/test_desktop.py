"""Desktop-style pages: each must check with no errors, render to a document, and take host input."""

import pytest

from bangle import Page, analyze

NEEDLES = {
    "files": ("backdrop-filter", "@keyframes sheen", 'type="file"', "perspective"),
    "editor": ('contenteditable="true"', 'id="term-form"', "resize: vertical"),
    "chat": ('form="composer"', "@keyframes hop", "backdrop-filter"),
    "settings": ('class="sw"', 'type="range"', 'type="checkbox"'),
    "player": ("@property --h", "animation-timeline", "perspective", "backdrop-filter"),
}


@pytest.fixture
def desktop(examples):
    return examples / "desktop"


@pytest.mark.parametrize("name", sorted(NEEDLES))
def test_desktop_page_checks_with_no_errors(desktop, name):
    path = desktop / f"{name}.bangle"
    result = analyze(path.read_text(), path)
    errors = [d for d in result.report.diagnostics if d.severity == "error"]
    assert errors == [], result.report.format(path.name)


@pytest.mark.parametrize("name", sorted(NEEDLES))
def test_desktop_page_renders_as_a_document(desktop, name):
    html = Page.load(desktop / f"{name}.bangle").render_document()
    assert html.lstrip().lower().startswith("<!doctype html>")
    assert "<script" not in html
    for needle in NEEDLES[name]:
        assert needle in html


def test_chat_shows_the_message_the_host_accepted(desktop):
    page = Page.load(desktop / "chat.bangle")
    assert "Sent from the test" not in page.render()
    assert "Sent from the test" in page.render({"echo": "Sent from the test"})


def test_settings_toggle_follows_saved_host_state(desktop):
    page = Page.load(desktop / "settings.bangle")
    on = page.render()
    off = page.render({"overrides": {"network.wifi": False}})
    assert on.count("checked") == off.count("checked") + 1


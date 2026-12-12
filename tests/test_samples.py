"""The three samples are the spec's worked examples: each must check clean and render."""

from plume import Page, analyze


def test_every_sample_checks_with_no_errors_or_warnings(examples):
    files = sorted(examples.glob("*.plume"))
    assert [f.name for f in files] == ["hello.plume", "signup.plume", "tasks.plume"]
    for f in files:
        result = analyze(f.read_text(), f)
        assert result.report.diagnostics == [], result.report.format(f.name)


def test_static_page_renders(examples):
    html = Page.load(examples / "hello.plume").render()
    assert "<h1>Studio notes</h1>" in html
    assert "Why one file?" in html and "What is missing?" in html
    assert "@media (prefers-color-scheme: dark)" in html  # CSS at-rule survives inside @layout


def test_static_page_renders_as_a_document(examples):
    html = Page.load(examples / "hello.plume").render_document()
    assert html.startswith("<!doctype html>\n<html lang=\"en\">")
    assert "<title>Studio notes</title>" in html
    assert html.rstrip().endswith("</html>")


def test_data_driven_list_renders_the_file(examples):
    page = Page.load(examples / "tasks.plume")
    html = page.render()
    assert "<h1>Today</h1>" in html
    assert "3 open of 4" in html
    assert html.count("<li") == 4
    assert "due 2026-12-14" in html
    assert "Try it in Chirp" in html  # a task whose optional field is absent still renders


def test_data_driven_list_block_renders_alone(examples):
    page = Page.load(examples / "tasks.plume")
    assert page.blocks == ["task_list"]
    block = page.render_block("task_list")
    assert block.lstrip().startswith("<ul id=\"tasks\">")
    assert "<h1>" not in block


def test_form_page_renders_and_exposes_its_interaction(examples):
    page = Page.load(examples / "signup.plume")
    html = page.render()
    assert '<form id="signup-form" method="post" action="/subscribe" data-plume-on="submit"' in html
    assert '<!--plume:status-->\n<p id="status" role="status"></p>\n<!--/plume:status-->' in html
    (it,) = page.interactions
    assert (it.name, it.on, it.element) == ("subscribe", "submit", "signup-form")
    assert (it.effect.path, it.effect.replace, it.effect.swap) == ("/subscribe", "status", "outerHTML")


def test_form_page_status_block_takes_an_input(examples):
    page = Page.load(examples / "signup.plume")
    assert page.render_block("status", {"message": "Thanks!"}) == '\n<p id="status" role="status">Thanks!</p>\n'


def test_post_interactions_only_add_attributes_hidden_fields_and_markers(examples):
    # form submissions (docs/design/form-submissions.md): stripping what the compile step adds gives the plain page
    import re

    text = (examples / "signup.plume").read_text()
    without = text.split("@interactions")[0]
    a = Page.from_string(text, examples / "signup.plume").render()
    b = Page.from_string(without, examples / "signup.plume").render()
    a = re.sub(r' (data-plume-[a-z]+="[^"]*"|hx-boost="false")', "", a)
    a = re.sub(r'<input type="hidden" name="_plume_page" value="[^"]*">|<!--/?plume:[a-z_]+-->', "", a)
    assert a == b

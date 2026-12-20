"""Ordinary snapshots carry review prompts without importing the app."""

import json
import pytest
from plume.graph import build


def app(root, markup, body, method="POST"):
    templates = root / "templates"
    templates.mkdir(exist_ok=True)
    (templates / "index.html").write_text(markup)
    (root / "app.py").write_text(f"""
from chirp import App, AppConfig, Template
from chirp.contracts import contract, FormContract
from dataclasses import dataclass
app=App(config=AppConfig(template_dir="templates"))
@dataclass
class Edit:
    title: str
@app.route("/")
def index(): return Template("index.html")
@app.route("/submit",methods=["{method}"])
@contract(form=FormContract(Edit,"index.html"))
async def submit(request):
    fields=await request.form()
    {body}
raise RuntimeError('DO_NOT_EXPORT')
""")
    s = build(root).snapshot()
    assert "DO_NOT_EXPORT" not in json.dumps(s)
    return s


def test_payload_dispatch_and_length(tmp_path):
    html = """<form method="post" action="/submit">
      <input name="title" maxlength="8" value="DO_NOT_EXPORT">
      <input name="revision" type="hidden" value="DO_NOT_EXPORT">
      <button name="mode" type="submit" value="DO_NOT_EXPORT">Save</button></form>"""
    body = """title = str(fields.get('title') or '').strip()
    if not title or len(title)>8:
        raise ValueError("DO_NOT_EXPORT")
    return fields.get("revision"),fields.get("mode")"""
    s = app(tmp_path, html, body)
    counts = s["consistency"]["coverage"]
    assert (
        counts["forms_compared"]
        == counts["model_fields"]
        == counts["length_pairs"]
        == 1
    )
    assert {(f["reason"], f["field"]) for f in s["review"]} == {
        ("length-units", "title"),
        ("undeclared-form-read", "revision"),
    }
    assert all(f["sites"][0]["file"] == "templates/index.html" for f in s["review"])
    assert (
        s["behavior"]["requests"]["route:POST /submit"]["form_model"]["model"] == "Edit"
    )
    assert (
        app(tmp_path, html.replace('maxlength="8"', 'maxlength="9"'), body)[
            "consistency"
        ]["by_reason"]["different-max"]
        == 1
    )
    clean = app(
        tmp_path,
        html.replace('maxlength="8"', ""),
        body.replace('fields.get("revision")', "None"),
    )
    assert not clean["review"]


def test_direct_required_read_and_dynamic_form(tmp_path):
    html = '<form action="/submit" method="POST"><input name="title"></form>'
    body = 'return fields["quantity"], fields.get("optional")'
    s = app(tmp_path, html, body)
    assert [f["reason"] for f in s["review"]] == ["missing-form-field"]
    assert not app(tmp_path, html, body.replace("quantity", "title"))["review"]
    assert not app(tmp_path, html.replace("title", "{{ dynamic }}"), body)["review"]
    assert not app(
        tmp_path, html.replace("/submit", "https://elsewhere.invalid/"), body
    )["review"]
    assert [f["reason"] for f in app(tmp_path, html, body, "GET")["review"]] == [
        "form-method"
    ]


def test_synthetic_browser_units():
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            for tag, limit in (("input", 500), ("textarea", 16000)):
                page.set_content(f'<{tag} maxlength="{limit}"></{tag}>')
                field = page.locator(tag)
                field.focus()
                text = "a" * (limit - 1) + "🌿"
                assert len(text) == limit
                page.keyboard.insert_text(text)
                assert field.input_value() == text[:-1]
        finally:
            browser.close()

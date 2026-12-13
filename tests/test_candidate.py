"""Release checks using maintained examples independent of Gilded."""

import json
import shutil
from pathlib import Path

import pytest

from plume import Page, analyze
from plume.edit import assemble, review
from plume.ownership import infer
from plume.roundtrip import snapshot
from plume.routes import RouteTree

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
APPS = sorted(
    p.parent.relative_to(EXAMPLES).as_posix()
    for p in EXAMPLES.rglob("_layout.plume")
    if not any((a / "_layout.plume").exists() for a in p.parent.parents if a.is_relative_to(EXAMPLES))
)


@pytest.mark.parametrize("key", APPS)
def test_app_preserves_editable_sources(key, tmp_path):
    src = EXAMPLES / key
    edit = tmp_path / "app.plume-edit"
    out = tmp_path / "checked"
    assemble(src, edit)
    result = review(src, edit, out)
    assert not result["owners"] and not result["views"]
    assert snapshot(out) == snapshot(src)


def test_docs_shared_navigation_and_local_article(tmp_path):
    app = EXAMPLES / "routes/docs"
    edit = tmp_path / "docs.plume-edit"
    routes, _ = RouteTree.load(app).urls()
    assemble(app, edit)
    original = edit.read_text()
    edit.write_text(original.replace(">Plume Docs</a>", ">Reference</a>"))
    assert review(app, edit)["views"] == sorted(routes)
    edit.write_text(original.replace("A page is one file", "Each page is a file"))
    result = review(app, edit)
    assert result["owners"] == ["{section}/{article}/articles.json"]
    assert result["views"] == ["/getting-started/first-page"]


def test_gallery_private_and_shared_assets(tmp_path):
    app = tmp_path / "gallery"
    shutil.copytree(EXAMPLES / "routes/gallery", app)
    for file, key in [("page.plume", "home"), ("stats/page.plume", "stats")]:
        p = app / file
        p.write_text(p.read_text().replace("<main>", f'<main data-page="{key}">'))
    public = app / ".public"
    public.mkdir()
    styles = {"metric.css": ".stat strong {color:green}", "base.css": ".card {color:blue}"}
    scripts = {
        "metric.js": 'document.querySelector(".stat").focus()',
        "global.js": 'document.querySelector(".card").focus()',
    }
    for name, content in (styles | scripts).items():
        (public / name).write_text(content)
    (app / ".plume-site.json").write_text(
        json.dumps(
            {
                "version": 1,
                "routes": {"home": "/", "stats": "/stats"},
                "files": list(styles | scripts),
                "styles": list(styles),
                "scripts": list(scripts),
            }
        )
    )
    assert infer(app)["owners"] == {"metric.css": ["_components/stat.plume"]}
    assert infer(app, include_scripts=True)["owners"] == {
        "metric.css": ["_components/stat.plume"],
        "metric.js": ["_components/stat.plume"],
    }


STATE = """@plume 1
title = "Actions"

@data
[details]
type = "bool"
value = false
state = true

[caption]
type = "str"
value = "Ready"
state = true

@layout
<button id="expand" data-plume-pressed="details"><span>Show</span></button>
<p data-plume-show="details" hidden>Details</p>
<button id="select">Change</button>
<output data-plume-text="caption"></output>

@interactions
[flip]
on = "click"
element = "expand"
do = "toggle"
state = "details"

[select_caption]
on = "click"
element = "select"
do = "set"
state = "caption"
to = "</script><b>{{ unsafe }}</b>"
"""


def test_bindings_require_boolean_controls():
    assert not analyze(STATE).report.diagnostics
    result = analyze(STATE.replace("data-plume-text", "data-plume-show"))
    assert "BNG-425" in [d.code for d in result.report.errors]
    assert "data-plume-local" not in Page.load(EXAMPLES / "hello.plume").render_document()

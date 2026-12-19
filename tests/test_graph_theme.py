"""Layered hosted layouts need no import, runtime registration or site checkout."""

import json

import pytest

from plume.graph import build


def site(root):
    folder = "app/site_templates/"
    pack = "src/example/themes/docs/"
    default = '{% extends "layouts/site.html" %}\n\nDefault\n'
    pages = """@plume 1
title = "Project"

@layout
{% block host_preamble %}{% end %}
{% block content %}
{{ chip("Hello") }}
{% block host_nav %}{% end %}
{% end %}
"""
    files = {
        "app/docs.yaml": """views:
  home: views/home.html
overrides:
  welcome: views/home.html
presentation:
  layout: docs
  overrides: [brand]
theme:
  templates: theme/templates
""",
        "app/presentation/brand/presentation-pack.json": json.dumps(
            {"type": "override", "templates": {}}
        ),
        pack + "presentation-pack.json": json.dumps(
            {
                "type": "layout",
                "id": "docs",
                "templates": {"home": "views/default.html"},
            }
        ),
        folder + "host.toml": """[aliases]
"views/welcome" = "views/home.html"
[parents]
"project/views/home" = "layouts/site.html"
"views/home" = "layouts/site.html"
[slots]
nav = "partials/nav.html"
[imports."project/views/home"]
"components/ui.html" = "chip"
""",
        folder
        + "build.py": 'from plume import Page\nraise RuntimeError("must not run the builder")',
        folder + "pages/project/views/home.plume": pages,
        folder
        + "pages/views/home.plume": '@plume 1\ntitle = "Default"\n\n@layout\nDefault\n',
        "app/templates/views/home.html": """{% extends "layouts/site.html" %}
{% from "components/ui.html" import chip %}
{% block content %}
{{ chip("Hello") }}
{% include "partials/nav.html" %}
{% end %}
""",
        "app/theme/views/home.html": default,
        pack + "views/home.html": default,
        "app/theme/views/welcome.html": '{% extends "views/home.html" %}\n',
        pack + "views/welcome.html": '{% extends "views/home.html" %}\n',
        "app/theme/templates/components/ui.html": "{% def chip(label) %}{{ label }}{% end %}",
        "app/theme/components/ui.html": "Shadowed",
        "app/theme/layouts/site.html": "{% block page_root %}{% block page_content %}{% block content %}{% end %}{% end %}{% end %}",
        "src/example/catalog/_templates/partials/nav.html": "Nav",
        "app/app.py": """from chirp import Page
def register(app):
    view = config.views.get("home") or "views/default.html"
    @app.route("/", template=view)
    def home():
        return Page.mounted("views/home.html")
raise RuntimeError("never import the site")
""",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def test_active_sources_and_component_edges(tmp_path):
    site(tmp_path)
    graph = build(tmp_path)
    report = graph.report()
    assert report["ok"] and not report["gaps"]
    assert report == build(tmp_path).report()
    assert report["template_choices"]["views/home.html"] == {
        "selected": "app/templates/views/home.html",
        "shadowed": [
            "app/theme/views/home.html",
            "src/example/themes/docs/views/home.html",
        ],
    }
    assert graph.report("app/site_templates/pages/views/home.plume")["routes"] == []
    assert graph.report("app/site_templates/pages/project/views/home.plume")[
        "routes"
    ] == ["GET /"]
    assert graph.report("chip")["routes"] == ["GET /"]
    assert graph.report("view:home")["routes"] == ["GET /"]
    assert graph.report("override:welcome")["routes"] == []
    brief = graph.report("GET /", brief=True)
    assert (
        "app/site_templates/pages/project/views/home.plume" in brief["authoring_files"]
    )
    assert "app/templates/views/home.html" not in brief["authoring_files"]
    assert "app/theme/templates/components/ui.html" in brief["authoring_files"]
    assert "app/theme/components/ui.html" not in brief["files"]
    assert "src/example/catalog/_templates/partials/nav.html" in brief["files"]
    assert "block:app/theme/layouts/site.html#page_root" in brief["fragments"]
    assert "block:app/theme/layouts/site.html#page_content" in brief["fragments"]


def test_stale_output_and_missing_component_are_visible(tmp_path):
    site(tmp_path)
    (tmp_path / "app/templates/views/home.html").write_text("different")
    (tmp_path / "app/theme/templates/components/ui.html").write_text(
        "No definition here"
    )
    graph = build(tmp_path)
    result = graph.report("app/site_templates/pages/project/views/home.plume")
    assert not result["routes"]
    assert any("missing or changed" in g["reason"] for g in result["gaps"])
    assert any("unresolved host import" in g["reason"] for g in result["gaps"])
    assert "app/templates/views/home.html" in graph.report("GET /")["authoring_files"]


def test_presentation_override_and_symlink_fallback(tmp_path):
    site(tmp_path)
    pack = tmp_path / "app/presentation/brand"
    (pack / "presentation-pack.json").write_text(
        json.dumps({"type": "override", "templates": {"nav": "partials/nav.html"}})
    )
    override = pack / "templates/partials/nav.html"
    override.parent.mkdir(parents=True)
    override.write_text("override")
    assert (
        build(tmp_path).report()["template_choices"]["partials/nav.html"]["selected"]
        == "app/presentation/brand/templates/partials/nav.html"
    )
    override.rename(pack / "saved")
    override.symlink_to(pack / "saved")
    assert (
        build(tmp_path).report()["template_choices"]["partials/nav.html"]["selected"]
        == "src/example/catalog/_templates/partials/nav.html"
    )


@pytest.mark.parametrize(
    "manifest", ["[", '[slots]\nnav="../secret.html"\n[aliases]\n[parents]\n[imports]']
)
def test_invalid_manifest_cannot_hide_standalone_errors(tmp_path, manifest):
    site(tmp_path)
    (tmp_path / "app/site_templates/host.toml").write_text(manifest)
    result = build(tmp_path).report()
    assert any("manifest" in g["reason"] for g in result["gaps"])
    assert any(d["code"] == "BNG-542" for d in result["diagnostics"])
    assert "theme_roots" not in result

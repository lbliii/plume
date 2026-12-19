"""File routing from existing source. Tests never need a downstream checkout."""

import json
import subprocess
from pathlib import Path

import pytest
from graph_downstream import APPS, compare, measure, page_records, regressions

from plume.graph import build


def write(root, **files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def test_mounted_pages_are_static_and_method_specific(tmp_path):
    write(
        tmp_path,
        **{
            "web/app.py": """from pathlib import Path
BASE = Path(__file__).resolve().parent
def create_app():
    pages = BASE / "pages"
    app.add_middleware(Login())
    app.add_middleware(dynamic)
    other.add_middleware(Unrelated())
    app.mount_pages(pages_dir=str(pages))
raise RuntimeError("never import")
""",
            "web/pages/_layout.html": "{{ title }}",
            "web/pages/_context.py": "def context(): return {}",
            "web/pages/_meta.py": "META = {'auth': 'private'}",
            "web/pages/_viewmodel.py": "def viewmodel(): return {}",
            "web/pages/page.py": "def handler(): pass",
            "web/pages/_private.py": "def get(): pass",
            "web/pages/_shared/page.py": "def get(): pass",
            "web/pages/bare.html": "No route here",
            "web/pages/notes/{slug}/page.py": """from chirp import Fragment
name = "note.detail"
TEMPLATE = "notes/{slug}/page.html"
async def get(slug): return show()
def show(): return Fragment(TEMPLATE, "body")
def post(slug): pass
def handler(): pass
raise RuntimeError("never import pages")
""",
            "web/pages/notes/_layout.html": "{{ section }}",
            "web/pages/notes/{slug}/page.html": '{% block body %}{% include "_shared/note.html" %}{% end %}',
            "web/pages/_shared/note.html": "{{ note.title }}",
            "web/pages/notes/{slug}/_actions.py": """from chirp import action as submit
@submit("save_note")
def save(): pass
@submit(dynamic())
def unknown(): pass
""",
            "web/pages/notes/{slug}/_meta.py": "def meta(): return {}",
            "web/pages/notes/{slug}/_viewmodel.py": "def viewmodel(): return {}",
            "web/pages/notes/{slug}/_context.py": "def context(): return {}",
            "web/pages/notes/{slug}/sub/page.py": "def post(): pass",
            "tests/test_edit.py": "def test_edit(client): client.post('/notes/hello')",
        },
    )
    graph = build(tmp_path)
    assert graph.report() == build(tmp_path).report()
    rows = page_records(graph, "web/pages/")
    assert set(rows) == {
        "GET /",
        "GET /notes/{slug}",
        "POST /notes/{slug}",
        "POST /notes/{slug}/sub",
    }
    assert rows["GET /"]["handler"] == ["page.py", "handler"]
    assert rows["GET /"]["name"] == "index"
    detail = rows["GET /notes/{slug}"]
    assert detail["name"] == "note.detail"
    assert detail["kind"] == "detail"
    assert detail["layouts"] == ["_layout.html", "notes/_layout.html"]
    assert detail["actions"] == []
    post = rows["POST /notes/{slug}"]
    assert post["actions"] == [["save_note", "notes/{slug}/_actions.py", "save"]]
    assert post["providers"] == [
        ["context", "_context.py"],
        ["context", "notes/{slug}/_context.py"],
        ["meta", "notes/{slug}/_meta.py"],
        ["viewmodel", "notes/{slug}/_viewmodel.py"],
    ]
    child = rows["POST /notes/{slug}/sub"]
    assert child["actions"] == []
    assert child["providers"] == post["providers"][:2]
    assert child["kind"] == "action"
    brief = graph.report("save_note", brief=True)
    assert brief["routes"] == ["POST /notes/{slug}"]
    assert brief["test_candidates"] == ["tests/test_edit.py::test_edit"]
    assert brief["page_routes"][0]["route_name"] == "note.detail"
    get = graph.report("GET /notes/{slug}", brief=True)
    assert [n["name"] for n in get["bindings"] if n["kind"] == "middleware"] == [
        "Login"
    ]
    assert any("dynamic middleware" in g["reason"] for g in get["gaps"])
    assert "web/pages/_shared/note.html" in get["files"]
    assert "web/pages/notes/{slug}/_actions.py" not in get["files"]
    assert "web/pages/_meta.py" not in get["files"]
    assert any(n["kind"] == "helper" and n["name"] == "show" for n in get["bindings"])
    assert not any("response template" in g["reason"] for g in get["gaps"])
    assert any("permission" in g["reason"] for g in get["gaps"])
    assert any("authorization" in g["reason"] for g in graph.report("GET /")["gaps"])
    assert any("dynamic form" in g["reason"] for g in graph.report()["gaps"])


def test_default_mount_and_methods_match_chirp(tmp_path):
    write(
        tmp_path,
        **{
            "app.py": "app.mount_pages()",
            "pages/{id:int}/feed.py": "def put(): pass\ndef delete(): pass\ndef patch(): pass\ndef head(): pass\ndef options(): pass",
            "pages/{id:int}/feed.html": "{{ item }}",
            "pages/page.py": "def get(): pass",
        },
    )
    graph = build(tmp_path / "app.py")
    rows = page_records(graph, "pages/")
    assert rows["HEAD /{id:int}/feed"]["name"] == "id.feed"
    assert len(rows) == 6
    discovery = pytest.importorskip("chirp.pages.discovery")
    routes = discovery.discover_pages(tmp_path / "pages")
    assert {
        f"{m} {r.url_path}": (r.name, r.kind, r.template_name)
        for r in routes
        for m in r.methods
    } == {
        label: (row["name"], row["kind"], next(iter(row["sibling"]), None))
        for label, row in rows.items()
    }


@pytest.mark.parametrize(
    "expr", ["settings.pages", "'../outside'", "'/tmp'", "get_pages()", "**settings"]
)
def test_dynamic_mounts_and_symlinks_do_not_invent_routes(tmp_path, expr):
    write(
        tmp_path,
        **{"app.py": f"app.mount_pages({expr})", "pages/page.py": "def get(): pass"},
    )
    (tmp_path / "pages" / "also.py").symlink_to(tmp_path / "pages" / "page.py")
    result = build(tmp_path).report()
    assert not result["routes"]
    assert any("page directory" in g["reason"] for g in result["gaps"])


def test_permanent_downstream_gates():
    floors = json.loads(Path(__file__).with_name("graph_downstream.json").read_text())
    assert set(floors) == set(APPS) == {"furatena", "elbysodic", "sunwell"}
    result = {
        name: {
            "counts": spec["minimum"].copy(),
            "diagnostics": spec["diagnostics"].copy(),
        }
        for name, spec in floors.items()
    }
    assert not list(regressions(result, floors))
    result["elbysodic"]["counts"]["file_routes"] -= 1
    result["sunwell"]["diagnostics"]["new"] = 1
    assert len(list(regressions(result, floors))) == 2
    diff = compare(
        {"GET /": {"handler": "wrong"}, "POST /": {}},
        {"GET /": {"handler": "right"}, "PUT /": {}},
    )
    assert diff == {
        "native_routes": 2,
        "missing": 1,
        "extra": 1,
        "different": {"handler": 1},
    }


def test_mounted_fragment_context_and_local_imports(tmp_path):
    write(
        tmp_path,
        **{
            "app.py": "app.mount_pages()",
            "pages/books/page.py": """from chirp import Page
TEMPLATE = "books/page.html"
def get(): return Page.mounted(TEMPLATE)
def post(): pass""",
            "pages/books/_actions.py": """from chirp import action, ValidationError
from pages.books.page import TEMPLATE
BLOCK = "edit"
@action("save")
def save_book(): return ValidationError(TEMPLATE, BLOCK)""",
            "pages/books/page.html": """{% block page_root %}{% block page_content %}
{% include "./title.html" %}{% end %}{% end %}
{% block edit %}Edit{% end %}""",
            "pages/books/title.html": '{% include "../_shared.html" %}',
            "pages/_shared.html": '{% include "../outside.html" %}',
            "outside.html": "Should not be included",
        },
    )
    graph = build(tmp_path)
    get = graph.report("GET /books", brief=True)
    assert set(get["fragments"]) == {
        "block:pages/books/page.html#page_content",
        "block:pages/books/page.html#page_root",
    }
    assert "pages/_shared.html" in get["files"]
    assert "outside.html" not in get["files"]
    assert any("unresolved template" in g["reason"] for g in get["gaps"])
    assert graph.report("save", brief=True)["fragments"] == [
        "block:pages/books/page.html#edit"
    ]


def test_benchmark_uses_only_selected_tracked_sources(tmp_path, monkeypatch):
    app = tmp_path.resolve()
    base = "src/elbysodic/web/"
    write(
        app,
        **{
            base + "app.py": 'app.mount_pages("src/elbysodic/web/pages")',
            base + "pages/page.py": 'def get(): pass\nraise RuntimeError("no imports")',
            base + "pages/untracked.py": "def get(): pass",
            "examples/app.py": "@app.route('/extra')\ndef extra(): pass",
        },
    )
    (app / base / "pages/link.py").symlink_to(app / base / "pages/untracked.py")
    tracked = [
        base + "app.py",
        base + "pages/page.py",
        base + "pages/link.py",
        "examples/app.py",
    ]

    def git(command):
        assert command[:4] == ["git", "--no-optional-locks", "-C", app]
        return {
            "ls-files": "\0".join(tracked).encode(),
            "rev-parse": b"revision",
            "status": b"",
        }[command[4]]

    monkeypatch.setattr(subprocess, "check_output", git)
    result = measure("elbysodic", app)
    assert result["source"]["files"] == 2
    assert result["counts"]["routes"] == 1
    assert result["file_route_methods"] == {"GET": 1}
    assert "verification" not in result
    assert str(app) not in json.dumps(result)

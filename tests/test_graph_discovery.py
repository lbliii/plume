"""No annotation, no host import, no template render or live subscription required."""

import json
from pathlib import Path

import pytest
from kida import Environment

from plume import Page
from plume.cli import main
from plume.describe import describe
from plume.graph import build
from plume.routes import RouteTree

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_graph_attaches_lazily_to_existing_objects(monkeypatch):
    tree = RouteTree.load(EXAMPLES / "routes/store")
    page = Page.load(EXAMPLES / "desktop/settings.plume")
    assert tree._graph is None
    assert "graph" not in vars(page)
    monkeypatch.setattr(
        Path, "read_text", lambda *_a, **_k: pytest.fail("re-read source")
    )
    monkeypatch.setattr(Page, "render", lambda *_a, **_k: pytest.fail("rendered"))
    assert tree.graph is tree.graph and page.graph is page.graph
    assert tree.graph.report("Product.price")["routes"] == [
        "GET /",
        "GET /products/{id}",
    ]
    assert page.graph.report("Row.label")["routes"] == ["GET /desktop/settings"]


def test_ordinary_describe_and_desktop_folder():
    assert describe(EXAMPLES / "routes/store")["graph"]["kinds"]["route"] == 4
    assert describe(EXAMPLES / "desktop/settings.plume")["graph"]["kinds"]["action"]
    desktop = build(EXAMPLES / "desktop").report("settings.plume")
    assert desktop["routes"] == ["GET /desktop/settings"]


def test_navigation_is_not_a_transitive_dependency():
    g = build(EXAMPLES / "routes/store")
    refs = g.report("page.plume")["references"]
    assert any(
        r["target"] == "route:GET /products/{id}" and r["line"] == 25 for r in refs
    )
    assert g.report("page.plume")["routes"] == ["GET /"]
    assert "cart/page.plume" not in g.report("Product.price")["files"]


def test_chirp_project_infers_templates_queries_and_tests_without_execution(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    Path("app.py").write_text("""
from chirp import App, Page as View, Fragment, EventStream
from chirp.data import Query
open("IMPORTED", "w").close()
app = App()
ALL = Query(Note, "notes").order_by("id")
async def recent():
    return await ALL.fetch(app.db)
@app.route("/", name="home")
async def index():
    return View("index.html", "feed", notes=await recent())
@app.route("/edit/{item}", methods=["POST"], name="edit")
@login_required
async def edit(item):
    await app.db.execute("UPDATE notes SET body = ? WHERE id = ?", "PRIVATE", item)
    return Fragment("index.html", "feed", notes=await recent())
@app.route("/events")
async def events():
    async def stream():
        yield Fragment("index.html", "feed", notes=await recent())
    return EventStream(stream())
@app.route("/other")
async def other():
    return "PRIVATE"
""")
    Path("templates").mkdir()
    Path("templates/index.html").write_text(
        """{% extends "base.html" %}
{% block feed %}
{% for n in notes %}{{ n.body }}{% end %}
<form action="{{ url_for('edit', item=1) }}"></form>
{% include "partial.html" %}
{% end %}"""
    )
    Path("templates/base.html").write_text(
        '<link rel="stylesheet" href="/static/base.css">'
    )
    Path("static").mkdir()
    Path("static/base.css").write_text("PRIVATE")
    Path("templates/partial.html").write_text("PRIVATE")
    Path("tests").mkdir()
    Path("tests/test_app.py").write_text("""
raise AssertionError("imported tests")
class TestNotes:
    async def test_submit(self, client):
        await client.post("/edit/12?secret=PRIVATE")
    async def test_unrelated(self, client):
        await client.get("/other")
""")
    assert main(["graph", "--focus", "notes[].body", "--brief"]) == 0
    brief = json.loads(capsys.readouterr().out)
    assert brief["routes"] == ["GET /", "GET /events", "POST /edit/{item}"]
    assert brief["test_candidates"] == ["tests/test_app.py::TestNotes::test_submit"]
    assert brief["reads"][0].endswith("#feed:3")
    assert brief["fragments"] == ["block:templates/index.html#feed"]
    assert any(n.get("delivery") == "sse" for n in brief["bindings"])
    assert any(n["kind"] == "policy" for n in brief["bindings"])
    assert any(n["name"] == "ALL" for n in brief["bindings"])
    assert any(n["name"] == "recent" for n in brief["bindings"])
    g = build()
    assert g.report("static/base.css")["routes"] == brief["routes"]
    assert g.report("templates/partial.html")["routes"] == brief["routes"]
    post = g.report("POST /edit/{item}")
    assert {r["relation"] for r in post["references"]} == {"links_to", "writes_table"}
    assert g.report("table:notes")["routes"] == brief["routes"]
    assert not Path("IMPORTED").exists()
    output = json.dumps(g.report())
    for secret in ("PRIVATE", "UPDATE notes", str(tmp_path), "edit/12"):
        assert secret not in output
    assert g.report() == build().report()


def test_unresolved_python_and_template_expressions_are_gaps(tmp_path):
    (tmp_path / "app.py").write_text("""
from chirp import App, Template
app = App()
@app.route(path_for("SECRET"))
def dynamic():
    return Template(select_page("SECRET"))
@app.route("/other")
def other():
    db.execute(f"UPDATE {table} SET x=1")
""")
    (tmp_path / "other.kida").write_text("{% include filename %}{{ rows[index] }}")
    graph = build(tmp_path).report()
    assert graph["routes"] == ["GET /other"]
    assert len(graph["gaps"]) >= 5
    assert "SECRET" not in json.dumps(graph)
    assert not any(n["kind"] == "table" for n in graph["nodes"].values())


def test_kida_compiled_template_and_no_python_needed():
    t = Environment().from_string("{% block card %}{{ user.name }}{% end %}")
    assert build(t).report("user.name", brief=True)["reads"][0].endswith("#card:1")


def test_same_path_can_belong_to_different_apps(tmp_path):
    (tmp_path / "app.py").write_text("""
from chirp import App
app = App()
other = App()
@app.route("/")
def index(): pass
@other.route("/")
def preview(): pass
""")
    g = build(tmp_path)
    assert len(g.report("/")["focus"]) == 2
    assert "preview" not in json.dumps(g.report("route:app#GET /"))


def test_mixed_plume_and_chirp_registrations_from_disk(tmp_path):
    root = tmp_path / "pages"
    root.mkdir()
    source = (Path(__file__).parent / "form_app/page.plume").read_text()
    (root / "page.plume").write_text(
        source.replace("input = true\ndefault = []", 'load = "inbox"')
    )
    (tmp_path / "app.py").write_text("""
from plume.actions import Actions
from plume.loaders import Loaders
loaders = Loaders()
actions = Actions()
@loaders.get("inbox")
def load_inbox():
    return db.fetch_raw("SELECT text FROM messages")
@actions.post("/send")
def send(form, ctx):
    db.execute("INSERT INTO messages (text) VALUES (?)", form["text"])
from plume.chirp_plugin import route_app
app = route_app("pages", actions=actions, loaders=loaders, prefix="/desk")
""")
    g = build(tmp_path)
    assert g.report("load_inbox")["routes"] == ["GET /desk"]
    assert g.report("send")["routes"] == ["GET /desk"]
    assert "post:/desk/send" in g.report()["nodes"]
    assert "pages/page.plume" in g.report("table:messages")["files"]
    assert any(e["relation"] == "candidate_for" for e in g.report()["edges"])


def test_host_only_chirp_before_and_after_freeze(tmp_path):
    chirp = pytest.importorskip("chirp")
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "detail.html").write_text("{{ note.body }}")
    app = chirp.App(config=chirp.AppConfig(template_dir=templates))

    @app.route("/detail", template="detail.html")
    def detail():
        pytest.fail("handler ran")

    for frozen in (False, True):
        if frozen:
            app.freeze()
        report = build(app).report("note.body")
        assert report["routes"] == ["GET /detail"]
        assert report["nodes"]["route:GET /detail"]["registered"]
        if getattr(app._runtime_state, "hypermedia_program", None) is not None:
            assert any(edge["evidence"] == "chirp" for edge in report["edges"])


def test_avoid_unrelated_code_and_symlinks(tmp_path):
    (tmp_path / "page.kida").write_text("{{ note.title }}")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv/private.kida").write_text("{{ PRIVATE }}")
    (tmp_path / "linked.kida").symlink_to(tmp_path / ".venv/private.kida")
    (tmp_path / "broken.py").write_text("from chirp import ???PRIVATE")
    g = build(tmp_path).report()
    assert not g["ok"] and "PRIVATE" not in json.dumps(g)
    assert build(tmp_path / "page.kida").report()["ok"]


def test_docs_plugin_and_launcher_are_inferred_without_rendering_markdown(tmp_path):
    (tmp_path / "content").mkdir()
    (tmp_path / "content/guide.md").write_text("PRIVATE")
    (tmp_path / "app.py").write_text("""
from chirp import App
from chirp.docs import DocsPlugin
from pathlib import Path
app = App()
CONTENT = Path(__file__).parent / "content"
app.mount("/help", DocsPlugin(content_dir=CONTENT))
app.add_middleware(AuthMiddleware())
@app.route("/")
def index():
    return "hello"
app.run()
""")
    g = build(tmp_path)
    result = g.report("content/guide.md")
    assert result["routes"] == [
        "GET /help/",
        "GET /help/search",
        "GET /help/{slug:path}",
    ]
    assert "renderer:patitas" in result["context"]
    assert "renderer:rosettes" in result["context"]
    assert "PRIVATE" not in json.dumps(g.report())
    assert g.report("AuthMiddleware")["routes"] == ["GET /"]
    assert g.report("pounce")["routes"] == ["GET /"]


def test_single_kida_file_reads_reachable_templates_only(tmp_path):
    (tmp_path / "main.html").write_text('{% include "part.html" %}')
    (tmp_path / "part.html").write_text('{% include "main.html" %}{{ item.title }}')
    (tmp_path / "unrelated.html").write_text("{% for broken %}")
    result = build(tmp_path / "main.html").report()
    assert result["ok"] and set(result["files"]) == {"main.html", "part.html"}

"""Explicit app roots must work without importing anything under inspection."""

from plume.graph import build


def put(root, name, source):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)


HOST = """from chirp import App, AppConfig, Template, Response
from pathlib import Path
views=Path(__file__).resolve().parent / "views"
app=App(config=AppConfig(template_dir=views))
raise RuntimeError("never execute this")
"""


def test_multiple_hosts_and_imported_registrar(tmp_path):
    put(
        tmp_path,
        "shop/app.py",
        HOST
        + """
from shop.routes import register as install
app.add_middleware(Guard())
app.template_filter("money")(format_money)
install(app, directory=views)
""",
    )
    put(
        tmp_path,
        "shop/routes.py",
        """from chirp import Response, Template
from .shared import BASE, recovery
def register(site,*,directory):
    def render():
        return Template("page.html")
    @site.route("/", name="home")
    def index():
        return render()
    @site.route(BASE + "/{id}",methods=["POST"])
    async def update(id):
        return recovery()
    @site.route("/app.js")
    def script():
        return Response(body=(directory / "shop.js").read_bytes())
""",
    )
    put(
        tmp_path,
        "shop/shared.py",
        """from chirp import Template
BASE="/items"
def recovery():
    return Template("error.html")
""",
    )
    put(tmp_path, "shop/views/error.html", "retry")
    put(tmp_path, "shop/views/shop.js", "")
    put(
        tmp_path,
        "shop/views/page.html",
        """{% include "part.html" %}
<a href="/">home</a><script src="/app.js?v=2"></script>{{ price | money }}""",
    )
    put(tmp_path, "shop/views/part.html", "part")
    put(
        tmp_path,
        "demo/app.py",
        HOST
        + """
@app.route("/",name="home")
def index():
    return Template("page.html")
@app.route("/app.js")
def script():
    return Response(body=(views/"demo.js").read_bytes())
""",
    )
    put(
        tmp_path,
        "demo/views/page.html",
        """<script src="/app.js"></script><a href="{{ url_for('home') }}">home</a>{{ total | money }}""",
    )
    put(tmp_path, "demo/views/demo.js", "")
    graph = build(tmp_path)
    shop = graph.report("route:shop/app.py#GET /")
    demo = graph.report("route:demo/app.py#GET /")
    assert {n["kind"] for n in shop["nodes"].values()} >= {
        "registrar",
        "application",
        "middleware",
        "helper",
        "asset",
    }
    assert "shop/views/part.html" in shop["files"]
    assert "shop/views/shop.js" in shop["files"]
    assert "demo/views/demo.js" in demo["files"]
    assert not any(path.startswith("shop/") for path in demo["files"])
    assert not any(path.startswith("demo/") for path in shop["files"])
    assert graph.report("filter:shop/app.py#money")["routes"] == ["GET /"]
    assert graph.report("shop/views/error.html")["routes"] == ["POST /items/{id}"]
    assert graph.report("shop/views/shop.js")["routes"] == ["GET /", "GET /app.js"]
    assert not graph.gaps


def test_callbacks_offload_choices_and_dynamic_values(tmp_path):
    put(
        tmp_path,
        "pkg/app.py",
        HOST
        + """
import asyncio
from chirp import Fragment
def card():
    return Fragment("card.html","body")
def run():
    return Template("one.html" if flag else "two.html")
@app.route("/")
async def page():
    def never():
        return Template("absent.html")
    invoke(renderer=card)
    return await asyncio.to_thread(run)
@app.route("/unknown")
def other():
    return Template(lookup())
@app.route(prefix()+"/unknown")
def unknown(): pass
""",
    )
    put(tmp_path, "pkg/views/card.html", "{% block body %}card{% end %}")
    for name in ("one", "two"):
        put(tmp_path, f"pkg/views/{name}.html", name)
    graph = build(tmp_path)
    assert graph.report("GET /", brief=True)["fragments"] == [
        "block:pkg/views/card.html#body"
    ]
    for name in ("one", "two"):
        assert graph.report(f"pkg/views/{name}.html")["routes"] == ["GET /"]
    assert sorted(reason.split(" at line")[0] for _, reason in graph.gaps) == [
        "conditional template selection",
        "dynamic or unresolved response template",
        "dynamic route or methods",
    ]
    assert graph.report("GET /unknown")["gaps"]


def test_no_guess_for_unsafe_template_directory_or_asset(tmp_path):
    put(
        tmp_path,
        "pkg/app.py",
        HOST.replace("template_dir=views", "template_dir=views/'../outside'")
        + """
@app.route("/")
def index():
    return Template("secret.html")
@app.route("/app.js")
def script():
    return Response(body=(views/"../outside/app.js").read_bytes())
""",
    )
    put(tmp_path, "pkg/outside/app.js", "")
    put(tmp_path, "templates/secret.html", "unrelated")
    graph = build(tmp_path)
    assert not graph.summary()["kinds"].get("asset")
    assert "templates/secret.html" not in graph.report("GET /")["files"]
    assert graph.report("GET /")["gaps"]


def test_path_candidates_require_unambiguous_app_and_whole_segments(tmp_path):
    for package in ("alpha", "beta"):
        put(
            tmp_path,
            package + "/app.py",
            HOST
            + """
@app.route("/")
def home(): pass
@app.route("/items/{id}")
def item(): pass
""",
        )
        put(tmp_path, package + "/views/home.html", "home")
    put(
        tmp_path,
        "tests/test_client.py",
        """import alpha.app as main
def test_alpha():
    client.get("/")
    client.get(f"/items/{row['id']}?size={size}")
def test_partial():
    client.get(f"/items/pre-{row}")
""",
    )
    put(tmp_path, "tests/test_unknown.py", 'def test_root(): client.get("/")')
    graph = build(tmp_path)
    for path in ("/", "/items/{id}"):
        assert graph.test_candidates["route:alpha/app.py#GET " + path] == {
            "tests/test_client.py::test_alpha"
        }
        assert not graph.test_candidates["route:beta/app.py#GET " + path]


def test_multiple_sql_calls_report_first_site(tmp_path):
    source = (
        HOST
        + """
from shop.store import fetch
@app.route("/")
def page():
    first = fetch()
    return first,fetch()
"""
    )
    put(tmp_path, "shop/app.py", source)
    put(
        tmp_path,
        "shop/store.py",
        "def fetch():\n    return db.execute('SELECT id FROM products')\n",
    )
    graph = build(tmp_path)
    lines = [
        e["line"]
        for e in graph.report()["edges"]
        if e["relation"] == "called_by" and "fetch" in e["source"]
    ]
    assert lines == [source.splitlines().index("    first = fetch()") + 1]

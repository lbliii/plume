"""Automatic review and proposed edits share the existing source graph."""

import json

import pytest

from plume.cli import main
from plume.graph import build, draft


def project(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "list.html").write_text(
        '<form method="post" action="/about"></form>'
    )
    (tmp_path / "app.py").write_text("""
from chirp import App, AppConfig, Template
app=App(config=AppConfig(template_dir="templates"))
raise RuntimeError("never run")
schema="CREATE TABLE notes(id TEXT PRIMARY KEY, title TEXT);"
class Catalog:
    def __init__(self):
        db.execute("BEGIN IMMEDIATE")

@app.route("/notes")
def listing():
    catalog=Catalog()
    data=db.execute("SELECT title FROM notes WHERE id=?", ("private input",))
    return Template("list.html",items=data)

@app.route("/notes",methods=["POST"])
def save():
    return db.execute("UPDATE notes SET title=? WHERE id=?",("secret",1))

@app.route("/about")
def about():
    return {"private-key": 2, "private-key": 3}

@app.route("/other")
def other(Catalog):
    Catalog()
    return [line.strip() for line in text if line.strip()]

@app.route("/counter",methods=["POST"])
def increment():
    return db.execute("UPDATE notes SET title=title||? WHERE id=?",("a",1))
""")
    (tmp_path / "test_views.py").write_text('def test_list(): client.get("/notes")')
    return build(tmp_path)


def test_automatic_and_focused_review(tmp_path):
    g = project(tmp_path)
    report = g.report()
    assert report["ok"] and not report["diagnostics"]
    assert report["findings"] == build(tmp_path).report()["findings"]
    assert "private" not in json.dumps(report)
    found = {f["rule"]: f for f in report["findings"]}
    assert set(found) == {
        "repeat-write",
        "duplicate-key",
        "read-lock",
        "form-method",
        "repeat-normalization",
    }
    assert found["read-lock"]["routes"] == ["route:GET /notes"]
    assert found["repeat-write"]["routes"] == ["route:POST /notes"]
    assert found["duplicate-key"]["category"] == "bug"
    assert found["form-method"]["tests"]
    assert all(s["line"] and s["file"] for f in found.values() for s in f["sites"])
    assert {f["rule"] for f in g.report("GET /about", brief=True)["findings"]} == {
        "duplicate-key",
        "form-method",
    }
    assert g.report("POST /counter")["findings"] == []
    tasks = [f["id"] for f in found.values()]
    plan = g.plan(tasks)
    # Four Python fixes share app.py. The form is a template edit, and
    # cannot overlap with work on either of its two affected routes.
    assert len(plan["waves"]) == 4
    form = found["form-method"]["id"]
    conflict = next(group for group in plan["waves"] if form in group)
    assert found["duplicate-key"]["id"] not in conflict
    assert found["read-lock"]["id"] not in conflict


def test_shared_helpers_across_files(tmp_path):
    for name in ("left", "right"):
        (tmp_path / f"{name}.py").write_text(f"""
from chirp import App
app=App()
@app.route("/{name}")
def {name}(request):
    items=request.items
    if items is None:
        return []
    return [item.name for item in items if item.visible]
""")
    g = build(tmp_path)
    (finding,) = g.findings
    assert finding["rule"] == "duplicate-body" and len(finding["routes"]) == 2
    plan = g.plan(["GET /left", "GET /right", finding["id"]])
    assert len(plan["conflicts"]) == 2
    assert ["GET /left", "GET /right"] in plan["waves"]


def spec():
    return dict(
        version=1,
        routes=[
            dict(
                route="GET /notes",
                file="app.py",
                template="templates/list.html",
                reads=["notes.title"],
            ),
            dict(route="POST /notes", file="save.py", writes=["notes.title"]),
            dict(route="GET /about", file="about.py", reads=["notes.title"]),
            dict(route="GET /new", file="new.py", owner="editor"),
            dict(route="GET /next", file="next.py", owner="editor"),
        ],
    )


def test_draft_and_comparison(tmp_path, capsys):
    proposed = draft(spec())
    tasks = [r["route"] for r in spec()["routes"]]
    plan = proposed.plan(tasks)
    assert len(plan["conflicts"]) == 3
    assert plan == proposed.plan(tasks[::-1])
    assert plan["tasks"]["GET /notes"]["files"] == ["app.py", "templates/list.html"]
    assert any(pair.get("owners") == ["editor"] for pair in plan["conflicts"])
    assert all(e["evidence"] == "proposed" for e in proposed.report()["edges"])
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(spec()))
    assert (
        main(
            [
                "graph",
                "--draft",
                str(path),
                "--task",
                "GET /notes",
                "--task",
                "POST /notes",
                "--brief",
            ]
        )
        == 0
    )
    assert len(json.loads(capsys.readouterr().out)["plan"]["waves"]) == 2
    g = project(tmp_path)
    diff = g.compare(proposed)
    assert diff["matched"] == ["GET /notes"]
    assert diff["unverified"]["POST /notes"] == {"files": ["save.py"]}
    assert diff["unverified"]["GET /new"] == {"route": "missing"}
    assert diff["extra_routes"] == ["GET /other", "POST /counter"]
    assert main(["graph", str(tmp_path), "--compare", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["comparison"] == diff


@pytest.mark.parametrize(
    "bad",
    [
        {"file": "../secret"},
        {"file": "/abc"},
        {"reads": "notes"},
        {"route": "no"},
        {"owner": []},
        {"writes": ["select 1"]},
        {"route": "GET /new"},
    ],
)
def test_invalid_draft(bad):
    data = spec()
    data["routes"][0].update(bad)
    with pytest.raises(ValueError):
        draft(data)


def test_plan_cli_and_no_global_state(tmp_path, capsys):
    g = project(tmp_path)
    assert main(["graph", str(tmp_path), "--brief", "--plan-findings"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["plan"] == g.plan([f["id"] for f in g.findings])
    assert main(["graph", str(tmp_path), "--brief", "--focus", "POST /counter"]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []
    assert main(["graph", str(tmp_path), "--brief", "--task", "not a route"]) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]


def test_draft_shared_template_and_file_conflicts():
    s = spec()
    s["routes"][2]["template"] = "templates/list.html"
    plan = draft(s).plan(["GET /notes", "GET /about"])
    assert plan["conflicts"][0]["files"] == ["templates/list.html"]
    assert len(plan["waves"]) == 2


def test_no_static_claim_for_unresolved_paths_or_branches(tmp_path):
    (tmp_path / "app.py").write_text("""
from chirp import App, Template
app=App()
@app.route("/")
def home():
    return Template("index.html")
@app.route("/save", methods=["POST"])
def save():
    if request.form:
        return request.form.strip()
    return request.form.strip()
""")
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "index.html").write_text(
        '<form action="/unknown"></form><form action="/save" method="post"></form>'
        '<a href="/save">other</a><form action="//outside.test/x"></form>'
    )
    assert build(tmp_path).findings == []

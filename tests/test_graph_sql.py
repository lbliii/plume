"""Table direction, SQL privacy and reachability through injected stores."""

import json

import pytest

from plume._graph_sql import analyze
from plume.graph import build


@pytest.mark.parametrize(
    ("statement", "reads", "writes"),
    [
        (
            "SELECT count(*) FROM main.notes n JOIN labels l ON n.id=l.note WHERE EXISTS (SELECT 1 FROM pins)",
            ("labels", "notes", "pins"),
            (),
        ),
        (
            "WITH RECURSIVE path AS (SELECT * FROM roots UNION SELECT t.* FROM tree t JOIN path p ON t.parent=p.id) SELECT * FROM path",
            ("roots", "tree"),
            (),
        ),
        (
            "WITH a AS (SELECT * FROM first), b(v) AS (SELECT id FROM a) INSERT OR IGNORE INTO archive SELECT v FROM b",
            ("first",),
            ("archive",),
        ),
        (
            "UPDATE logs SET x=(SELECT max(x) FROM newer) WHERE id IN (SELECT id FROM json_each(?))",
            ("newer",),
            ("logs",),
        ),
        (
            "DELETE FROM sessions WHERE id IN (SELECT id FROM expired)",
            ("expired",),
            ("sessions",),
        ),
        (
            "INSERT INTO settings VALUES (?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name",
            (),
            ("settings",),
        ),
        (
            "SELECT 'FROM hidden; JOIN token' FROM \"real\" /* JOIN fake */ -- FROM other",
            ("real",),
            (),
        ),
        ("SELECT a.id FROM alpha a, beta b WHERE b.id=a.id", ("alpha", "beta"), ()),
    ],
)
def test_statement_tables(statement, reads, writes):
    op = analyze(statement, 1)
    assert (op.reads, op.writes, op.status) == (reads, writes, "resolved")


@pytest.mark.parametrize(
    ("sql", "status"),
    [
        ("BEGIN IMMEDIATE", "control"),
        ("PRAGMA foreign_keys=ON", "control"),
        ("CREATE TABLE foo(id INT)", "schema"),
        ("SELECT * FROM x; DROP TABLE y", "unresolved"),
        ("WITH missing", "unresolved"),
        ("UPDATE", "unresolved"),
        ("SELECT * FROM x WHERE (", "unresolved"),
    ],
)
def test_non_data_or_unknown_statements(sql, status):
    op = analyze(sql, 1)
    assert op.status == status
    assert not (op.reads or op.writes)


def test_registered_store_and_direction(tmp_path):
    pkg = tmp_path / "journal"
    pkg.mkdir()
    (pkg / "views").mkdir()
    (pkg / "views/home.html").write_text("home")
    (pkg / "app.py").write_text("""
from chirp import App, AppConfig
from journal.routes import mount
from journal.store import Journal
from pathlib import Path
app=App(config=AppConfig(template_dir=Path(__file__).parent / 'views'))
def store() -> Journal:
    return Journal()
mount(app, factory=store)
@app.route("/other")
def other():
    fake = {}
    return fake.get("SECRET")
raise RuntimeError("do not import this application")
""")
    (pkg / "routes.py").write_text("""
from chirp import Response
import asyncio
from .store import archive as persist
def mount(app,*,factory):
    @app.route("/")
    def home():
        data=factory()
        return data.get()
    @app.route("/archive", methods=["POST"])
    async def archive():
        await asyncio.to_thread(persist)
        factory().save()
    @app.route("/unknown")
    def dynamic(table):
        db.execute(f"UPDATE {table} SET name=?", ("SECRET",))
        db.execute(f"SELECT * FROM visible WHERE {condition}")
""")
    (pkg / "store.py").write_text("""
QUERY="SELECT * FROM notes"
class Journal:
    def get(self):
        return self._read()
    def _read(self):
        db.execute("BEGIN IMMEDIATE")
        db.execute(QUERY+" JOIN owners ON owners.id=notes.owner")
    def save(self):
        db.executemany("INSERT OR REPLACE INTO notes VALUES (?)", [("PRIVATE",)])
    def unreachable(self):
        db.execute("SELECT * FROM hidden")
def archive():
    db.execute("INSERT INTO archive SELECT * FROM drafts WHERE body='SECRET'")
""")
    graph = build(tmp_path)
    home = graph.report("GET /", brief=True)
    assert home["database"] == {"reads": ["notes", "owners"], "writes": [], "gaps": 0}
    assert "journal/store.py" in home["files"]
    post = graph.report("POST /archive")
    assert post["database"]["reads"] == ["drafts"]
    assert post["database"]["writes"] == ["archive", "notes"]
    assert all(
        s["file"] == "journal/store.py" and s["line"] for s in post["database"]["sites"]
    )
    assert graph.report("table:notes")["database"] == {
        "reader_routes": ["route:GET /"],
        "writer_routes": ["route:POST /archive"],
    }
    assert graph.report("table:notes")["routes"] == ["GET /"]
    assert "database" not in graph.report("GET /other")
    assert graph.report("GET /unknown", brief=True)["database"] == {
        "reads": ["visible"],
        "writes": [],
        "gaps": 2,
    }
    report = json.dumps(graph.report())
    assert all(
        token not in report
        for token in (
            "PRIVATE",
            "SECRET",
            "hidden",
            "SELECT *",
            "UPDATE ",
            "INSERT INTO",
        )
    )


def test_static_expressions_and_dynamic_branches(tmp_path):
    (tmp_path / "app.py").write_text("""
from chirp import App,AppConfig
app=App(config=AppConfig(template_dir="templates"))
@app.route("/")
def view(flag):
    base="FROM messages"
    query=f"SELECT count(*) {base}"
    query+=" ORDER BY id" if flag else " LIMIT 1"
    db.execute(query)
    updates={"a":"UPDATE events SET value=1","b":"UPDATE events SET value=2"}
    db.execute(updates[flag])
    db.execute("DELETE FROM a" if flag else "DELETE FROM b")
    db.execute(f"INSERT INTO prefix_{flag} VALUES (?)")
""")
    assert build(tmp_path).report("GET /", brief=True)["database"] == {
        "reads": ["messages"],
        "writes": ["events"],
        "gaps": 2,
    }

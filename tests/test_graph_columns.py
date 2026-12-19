"""SQL column evidence, dynamic alternatives and isolation from runtime data."""

import json

from plume.graph import build


def project(tmp_path, body):
    (tmp_path / "app.py").write_text(
        '''
from chirp import App, AppConfig
app=App(config=AppConfig(template_dir="views"))
raise RuntimeError("the scanner must never execute this")
SCHEMA="""CREATE TABLE tasks(id INTEGER PRIMARY KEY, owner TEXT, title TEXT);
CREATE TABLE archive(id INTEGER, title TEXT);
CREATE TABLE accounts(id INTEGER, name TEXT);
ALTER TABLE tasks ADD COLUMN done INTEGER;
"""
'''
        + body
    )
    return build(tmp_path)


def test_sql_read_write_and_deletion_are_distinct(tmp_path):
    graph = project(
        tmp_path,
        """
@app.route("/")
def listing():
    return db.execute("SELECT t.title,a.name FROM tasks t JOIN accounts a ON a.id=t.owner WHERE t.done=?")
@app.route("/finish",methods=["POST"])
def finish():
    db.execute("UPDATE tasks SET done=1 WHERE id=? RETURNING title")
@app.route("/remove",methods=["POST"])
def remove():
    db.execute("DELETE FROM tasks WHERE owner=?")
@app.route("/copy",methods=["POST"])
def copy():
    db.execute("INSERT INTO archive SELECT id,title FROM tasks")
""",
    )
    listing = graph.report("GET /", brief=True)["sql_columns"]
    assert listing["reads"] == [
        "accounts.id",
        "accounts.name",
        "tasks.done",
        "tasks.owner",
        "tasks.title",
    ]
    assert listing["writes"] == []
    finish = graph.report("POST /finish", brief=True)["sql_columns"]
    assert finish["reads"] == ["tasks.id", "tasks.title"]
    assert finish["writes"] == ["tasks.done"]
    assert graph.report("sql_column:tasks.done", brief=True)["database"] == {
        "reader_routes": ["route:GET /"],
        "writer_routes": ["route:POST /finish"],
    }
    remove = graph.report("POST /remove")["sql_columns"]
    assert remove["row_deletes"] == ["tasks"]
    assert remove["writes"] == []
    assert graph.report("POST /copy")["sql_columns"]["writes"] == [
        "archive.id",
        "archive.title",
    ]


def test_paired_identifiers_keep_alternatives_and_unknowns_open(tmp_path):
    graph = project(
        tmp_path,
        """
@app.route("/pin")
def pin(flag):
    if flag:
        table,column="tasks","done"
    else:
        table,column="accounts","name"
    db.execute(f"UPDATE {table} SET {column}=? WHERE id=?",("private input",1))
@app.route("/other")
def other(table, field):
    db.execute(f"UPDATE {table} SET done=1")
    db.execute(f"SELECT * FROM tasks WHERE {field} = ?")
""",
    )
    report = graph.report("GET /pin")
    site = report["database"]["sites"][0]
    assert site["alternatives"] == 2
    assert {tuple(c["write_columns"]) for c in site["choices"]} == {
        ("tasks.done",),
        ("accounts.name",),
    }
    assert report["sql_columns"]["writes"] == ["accounts.name", "tasks.done"]
    other = graph.report("GET /other")
    assert other["database"]["gaps"] == 2
    assert not other["sql_columns"]["writes"]
    assert other["sql_columns"]["incomplete_sites"] == 2
    assert "private input" not in json.dumps(graph.report())
    assert "UPDATE " not in json.dumps(graph.report())


def test_allowlist_cannot_be_extended_from_request(tmp_path):
    graph = project(
        tmp_path,
        """
def allowed(form):
    result={}
    for key in ("title","done"):
        if key in form:
            result[key]=form[key]
    return result
@app.route("/bounded")
def edit(form):
    values=allowed(form)
    slots=", ".join(key+" = ?" for key in values)
    db.execute(f"UPDATE tasks SET {slots} WHERE id=?")
@app.route("/runtime")
def arbitrary(form):
    values=allowed(form)
    values.update(form)
    slots=", ".join(key+" = ?" for key in values)
    db.execute(f"UPDATE tasks SET {slots} WHERE id=?")
""",
    )
    known = graph.report("GET /bounded")
    assert known["database"]["sites"][0]["alternatives"] == 3
    assert known["sql_columns"]["writes"] == ["tasks.done", "tasks.title"]
    dynamic = graph.report("GET /runtime")
    assert dynamic["database"]["gaps"] == 1
    assert dynamic["sql_columns"]["writes"] == []


def test_upsert_and_recursive_source_columns(tmp_path):
    graph = project(
        tmp_path,
        """
@app.route("/")
def home():
    db.execute("INSERT INTO tasks(id,title) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title")
    db.execute("WITH RECURSIVE ids(id) AS (VALUES(?) UNION SELECT id FROM tasks WHERE owner IN ids) SELECT * FROM archive WHERE id IN ids")
""",
    )
    first, second = graph.report("GET /")["database"]["sites"]
    assert first["read_columns"] == ("tasks.id",)
    assert first["write_columns"] == ("tasks.id", "tasks.title")
    assert second["read_columns"] == (
        "archive.id",
        "archive.title",
        "tasks.id",
        "tasks.owner",
    )

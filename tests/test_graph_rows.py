"""Row targeting stays conservative, request-local and independent of app imports."""

import json
import sqlite3
from contextlib import closing

import pytest

from plume.graph import build
from plume.graph_rows import RequestRows, Row


def scan(tmp_path, *queries):
    body = "\n".join(f"    db.execute({sql!r})" for sql in queries)
    (tmp_path / "app.py").write_text(
        """
from chirp import App, AppConfig
app=App(config=AppConfig(template_dir="views"))
raise AssertionError("no app execution")
schema="""
        + repr("""
CREATE TABLE a(id TEXT PRIMARY KEY, owner TEXT, title TEXT);
CREATE TABLE b(id TEXT, owner TEXT, PRIMARY KEY(owner,id));
CREATE TABLE c(id TEXT);
CREATE TABLE c(id TEXT PRIMARY KEY);
""")
        + """
@app.route("/")
def home():
"""
        + body
    )
    return build(tmp_path).report("GET /")


def test_catalog_cte_using_and_real_ambiguity(tmp_path):
    report = scan(
        tmp_path,
        "SELECT 1 FROM sqlite_schema WHERE name='a'",
        "SELECT name FROM sqlite_master WHERE type='table'",
        "SELECT id FROM a JOIN b USING(id)",
        "WITH RECURSIVE ids(id) AS (VALUES(?)) SELECT a.title FROM a JOIN b ON a.id=b.id WHERE a.id IN ids",
        "SELECT owner FROM a JOIN b ON a.id=b.id",
    )
    catalog, master, using, cte, ambiguous = report["database"]["sites"]
    assert catalog["read_columns"] == ("sqlite_schema.name",)
    assert master["read_columns"] == ("sqlite_master.name", "sqlite_master.type")
    assert using["read_columns"] == ("a.id", "b.id")
    assert set(cte["read_columns"]) == {"a.title", "a.id", "b.id"}
    assert ambiguous["incomplete"]
    assert report["sql_columns"]["incomplete_sites"] == 1


def test_key_evidence_is_value_free(tmp_path):
    report = scan(
        tmp_path,
        "UPDATE a SET title=? WHERE id=? AND owner=?",
        "DELETE FROM b WHERE id=:private_param AND owner=?",
        "DELETE FROM b WHERE id=:private_param AND owner=:other",
        "INSERT INTO b(id,owner) VALUES ('private literal',?)",
        "SELECT title FROM a WHERE id=? OR owner=?",
        "UPDATE a SET id=? WHERE id=?",
        "DELETE FROM b WHERE id=?",
        "UPDATE c SET id=id WHERE id=?",
        "INSERT INTO a(id) VALUES (?), (?)",
        "INSERT INTO a(id) VALUES (?) ON CONFLICT(owner) DO UPDATE SET title=?",
        "UPDATE a SET title=(SELECT title FROM a WHERE id=? AND owner=?)",
        "SELECT * FROM a WHERE id=?2",
        "SELECT * FROM a WHERE id IN (?,?)",
    )
    assert [i for i, s in enumerate(report["database"]["sites"]) if s["row_keys"]] == [
        0,
        2,
        3,
    ]
    assert {
        "action": "insert",
        "table": "b",
        "primary_key": ("owner", "id"),
        "sources": ("positional", "literal"),
    } in report["sql_columns"]["row_candidates"]
    assert "private" not in json.dumps(report)


def test_request_keys_and_net_changes(tmp_path):
    path = tmp_path / "fixture.db"
    with closing(sqlite3.connect(path)) as reader:
        reader.executescript(
            "CREATE TABLE b(id TEXT, owner TEXT, title TEXT, PRIMARY KEY(owner,id));"
        )
        probe = RequestRows(reader)
        with closing(sqlite3.connect(path, factory=probe.factory)) as writer, writer:
            writer.executemany(
                "INSERT INTO b VALUES(?,?,?)",
                [("secret", "a", "one"), ("secret", "b", "two")],
            )
            writer.execute(
                "DELETE FROM b WHERE owner='b' AND id=:key", {"key": "secret"}
            )
            writer.execute("SELECT * FROM b WHERE id=? AND owner=?", ("secret", "a"))
            writer.cursor().execute(
                "UPDATE b SET title='x' WHERE id=? AND owner=? AND title='?'",
                ("secret", "a"),
            )
            writer.execute("DELETE FROM b WHERE owner='absent'")
        row = Row("b", ("a", "secret"))
        assert probe.unresolved == 1
        assert probe.read_candidates == {row}
        assert len(probe.write_candidates) == 2
        assert "secret" not in repr(probe.write_candidates)
        assert probe.finish() == {row}
        assert not probe.write_candidates and not probe.read_candidates
        with pytest.raises(RuntimeError):
            probe.finish()


def test_rollback_repetition_and_isolation(tmp_path):
    path = tmp_path / "fixture.db"
    with closing(sqlite3.connect(path)) as reader:
        reader.executescript(
            "CREATE TABLE a(id INTEGER PRIMARY KEY, name TEXT); INSERT INTO a VALUES(1,'x');"
        )
        first = RequestRows(reader)
        with closing(sqlite3.connect(path, factory=first.factory)) as writer:
            writer.execute("DELETE FROM a WHERE id=?", (1,))
            writer.rollback()
            writer.execute("SAVEPOINT sp")
            writer.execute("UPDATE a SET name=? WHERE id=?", ("new", 1))
            writer.execute("ROLLBACK TO sp")
            writer.execute("RELEASE sp")
            writer.execute("UPDATE a SET name=? WHERE id=?", ("x", 1))
            writer.commit()
        assert first.write_candidates == {Row("a", (1,))}
        assert not first.finish()
        second = RequestRows(reader)
        assert not second.write_candidates
        with pytest.raises(ValueError):
            sqlite3.connect(tmp_path / "another.db", factory=second.factory)
        with closing(sqlite3.connect(path, factory=second.factory)) as writer, writer:
            writer.execute("UPDATE a SET name=? WHERE id=?", ("new", "1"))
        assert second.finish() == {Row("a", (1,))}

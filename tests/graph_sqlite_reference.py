"""Opt-in SQLite reference. Only run against a trusted Sunwell checkout."""

import ast
import asyncio
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class Access:
    def __init__(self):
        self.reads = set()
        self.writes = set()
        self.read_columns = set()
        self.write_columns = set()
        self.inserts = set()

    def authorize(self, code, table, column, database, trigger):
        if (
            database == "main"
            and table == "sqlite_master"
            and code == sqlite3.SQLITE_READ
            and column
        ):
            self.read_columns.add("sqlite_master." + column.lower())
        if (
            database == "main"
            and table
            and table
            not in {"sqlite_master", "sqlite_sequence", "json_each", "json_tree"}
        ):
            if code == sqlite3.SQLITE_READ:
                self.reads.add(table)
                if column:
                    self.read_columns.add(f"{table}.{column.lower()}")
            elif code in (
                sqlite3.SQLITE_INSERT,
                sqlite3.SQLITE_UPDATE,
                sqlite3.SQLITE_DELETE,
            ):
                self.writes.add(table)
                if code == sqlite3.SQLITE_UPDATE:
                    self.write_columns.add(f"{table}.{column}")
                elif code == sqlite3.SQLITE_INSERT:
                    self.inserts.add(table)
        return sqlite3.SQLITE_OK

    def compare(self, expected):
        # WHERE, RETURNING and conflict checks may inspect a write target.
        # Compare distinct source tables separately from direct DML targets.
        writes = set(expected["writes"])
        reads = set(expected["reads"]) - {"sqlite_master", "sqlite_schema"}
        if writes != self.writes or reads - writes != self.reads - self.writes:
            return dict(
                expected=expected, reads=sorted(self.reads), writes=sorted(self.writes)
            )
        return None


def compare_columns(access, expected):
    written = access.write_columns
    reads = {
        col.replace("sqlite_schema.", "sqlite_master.")
        for col in expected["read_columns"]
    }
    writes = set(expected["write_columns"])
    return dict(
        missing_reads=sorted(access.read_columns - reads),
        extra_reads=sorted(reads - access.read_columns),
        missing_writes=sorted(written - writes),
        extra_writes=sorted(writes - written),
    )


def statements(db, sites, schema):
    from graph_sql_cases import statements as examples

    counts = {
        "literal": 0,
        "constructed": 0,
        "prepared": 0,
        "read_columns": 0,
        "write_columns": 0,
    }
    different = {}
    conflicts = {}
    unchecked = {
        name
        for name, site in sites.items()
        if site["status"] not in {"control", "schema"}
    }
    skipped = []
    by_file = {}
    for name in sites:
        rel, line = name.rsplit(":", 1)
        by_file.setdefault(rel, {})[int(line)] = name
    for rel, lines in by_file.items():
        tree = ast.parse(Path(rel).read_text(encoding="utf-8"))
        for call in ast.walk(tree):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr in {"execute", "executemany"}
                and call.lineno in lines
                and call.args
            ):
                continue
            name = lines[call.lineno]
            expected = sites[name]
            if expected.get("status") in {"control", "schema"}:
                continue
            expr = call.args[0]
            if isinstance(expr, ast.Constant):
                counts["literal"] += 1
                queries = [expr.value]
            else:
                counts["constructed"] += 1
                queries = examples(rel, tree, expr)
            if not queries:
                continue
            unchecked.discard(name)
            access = Access()
            # Compare the union over independent examples, including alternate branches.
            for statement in queries:
                if not re.match(
                    r"(?i)^(?:select|insert|update|delete|replace|with)\b",
                    statement.strip(),
                ):
                    raise ValueError("Unexpected statement at " + name)
                db.set_authorizer(access.authorize)
                try:
                    params = (
                        (None,) * statement.count("?")
                        if "?" in statement
                        else dict.fromkeys(re.findall(r":([a-zA-Z_]\w*)", statement))
                    )
                    db.execute("EXPLAIN " + statement, params)
                    # SQLite omits implicit USING reads from its authorizer.
                    # Independently prepare the equivalent explicit equality.
                    explicit = statement.replace(
                        "USING(resource_id)", "ON r.resource_id = l.resource_id"
                    )
                    if explicit != statement:
                        db.execute("EXPLAIN " + explicit, params)
                except sqlite3.Error as exc:
                    skipped.append([name, exc.__class__.__name__])
                    continue
                finally:
                    db.set_authorizer(None)
                counts["prepared"] += 1
                # The authorizer has no INSERT column callback. Check the target
                # list separately or use the real schema for positional inserts.
                for table in access.inserts:
                    match = re.search(
                        r"\bINTO\s+" + re.escape(table) + r"\s*\(([^)]+)\)",
                        statement,
                        re.I,
                    )
                    targets = (
                        [v.strip() for v in match[1].split(",")]
                        if match
                        else schema[table]
                    )
                    access.write_columns.update(table + "." + v for v in targets)
                access.inserts.clear()
            counts["read_columns"] += len(access.read_columns)
            counts["write_columns"] += len(access.write_columns)
            if delta := access.compare(expected):
                different[name] = delta
            delta = compare_columns(access, expected)
            if any(delta.values()):
                conflicts[name] = {k: v for k, v in delta.items() if v}
    return dict(
        checked=counts["literal"] + counts["constructed"],
        skipped=skipped,
        different=different,
        column_differences=conflicts,
        unchecked=sorted(unchecked),
        totals=counts,
    )


class Form:
    def __init__(self, **fields):
        self.fields = fields

    async def form(self):
        return self.fields


def handlers(main, demo, expected, root):
    checks = [
        ("POST /settings/appearance", main.save_appearance, (Form(theme="light"),)),
        ("POST /settings/language", main.save_language, (Form(language="en"),)),
        (
            "POST /settings/microphone",
            main.save_microphone,
            (Form(device_id="local", label="local"),),
        ),
        ("GET /workbench.css", main.stylesheet, ()),
        ("POST /run", demo.run_sample, ()),
        ("GET /", demo.index, ()),
    ]
    original = sqlite3.connect
    different = {}
    for label, fn, args in checks:
        access = Access()

        def connect(file, *args, access=access, **kwargs):
            if not Path(file).resolve().is_relative_to(root):
                raise ValueError("Refusing database outside temporary state")
            db = original(file, *args, **kwargs)
            db.set_authorizer(access.authorize)
            return db

        with patch.object(sqlite3, "connect", connect):
            response = fn(*args)
            if asyncio.iscoroutine(response):
                response = asyncio.run(response)
            if getattr(response, "status", 200) >= 400:
                raise ValueError("Unexpected handler response")
        host = (
            "sunwell/demo_fixture/app.py"
            if fn.__module__ == demo.__name__
            else "sunwell/app.py"
        )
        key = "route:" + host + "#" + label
        if delta := access.compare(expected[key]):
            different[key] = delta
    return dict(checked=len(checks), different=different)


def reference(facts, root):
    import sunwell.app as main
    import sunwell.demo_fixture.app as demo

    log = main.store()
    if not (
        log.path.resolve().is_relative_to(root)
        and demo.STATE.resolve().is_relative_to(root)
    ):
        raise ValueError("Sunwell did not select temporary state")
    from sunwell import delivery, github_delivery, gitlab_delivery, mr_status
    from sunwell.side_chat_fix_routes import initialize_side_chat_fixes
    from sunwell.side_chat_routes import initialize_side_chats

    log.initialize()
    initialize_side_chats(log)
    initialize_side_chat_fixes(log)
    requests = handlers(main, demo, facts["routes"], root)
    from graph_row_reference import verify_rows

    rows = verify_rows(main, log.path, facts["routes"], Form)
    with closing(sqlite3.connect(log.path, cached_statements=0)) as db:
        # Combine the disjoint schemas only for statement preparation.
        for ddl in (
            delivery.DELIVERY_SCHEMA,
            github_delivery._SCHEMA,
            gitlab_delivery._SCHEMA,
            mr_status._SCHEMA,
        ):
            db.execute(ddl)
        for name in ("casefold", "transcript_fold", "repo_name"):
            db.create_function(name, 1, str.casefold, deterministic=True)
        with closing(main.plugin_registry()._connect()) as approvals:
            db.execute(
                approvals.execute(
                    "SELECT sql FROM sqlite_master WHERE name='approvals'"
                ).fetchone()[0]
            )
        with closing(sqlite3.connect(demo.STATE)) as sample:
            db.execute(
                sample.execute(
                    "SELECT sql FROM sqlite_master WHERE name='tool_event'"
                ).fetchone()[0]
            )
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        schema = {
            name: [
                r[1] for r in db.execute("SELECT * FROM pragma_table_info(?)", (name,))
            ]
            for name in tables
        }
        comparison = statements(db, facts["sites"], schema)
        primary = {
            table: [
                r[0]
                for r in db.execute(
                    "SELECT name FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk",
                    (table,),
                )
            ]
            for table in tables
        }
        keys = [
            name
            for name, op in facts["sites"].items()
            for table, key, _ in op["row_keys"]
            if primary.get(table) != key
        ]
    return dict(
        statements=comparison,
        handlers=requests,
        rows=rows,
        primary_differences=keys,
        unknown_tables=sorted(
            set(facts["tables"]) - tables - {"sqlite_master", "sqlite_schema"}
        ),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        os.environ.update(
            HOME=tmp, SUNWELL_DATA_DIR=tmp, SUNWELL_DEMO_STATE=tmp + "/demo.db"
        )
        print(json.dumps(reference(json.load(sys.stdin), Path(tmp).resolve())))

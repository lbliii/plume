"""Trusted Sunwell subprocess only. Compare keyed probes with whole-database diffs."""

import asyncio
import inspect
import sqlite3
import statistics
import sys
from collections import Counter
from contextlib import closing, nullcontext
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch


def verify_rows(main, path, routes, form):
    # Keep the host's pinned framework imports. Load only Plume's stdlib module.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/plume"))
    try:
        from graph_rows import RequestRows, Row
    finally:
        sys.path.pop(0)

    path = path.resolve()
    original = sqlite3.connect
    with closing(original(path)) as db, db:
        db.executemany(
            "INSERT INTO runs(id,prompt,status,archived_at) VALUES(?,?,?,?)",
            [
                (f"fixture-{n}", "draft", "done", "2025-01-01" if n == 2 else None)
                for n in range(100)
            ],
        )
        tables = {}
        for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ):
            info = list(
                db.execute(
                    "SELECT cid,pk FROM pragma_table_info(?) WHERE pk>0 ORDER BY pk",
                    (name,),
                )
            )
            tables[name] = [cid for cid, _ in info]

    def snapshot():
        # Independent oracle, never consult static predictions or observed calls.
        data = {}
        with closing(original(path)) as db:
            for table, key in tables.items():
                projection = "*" if key else "rowid,*"
                for row in db.execute(f'SELECT {projection} FROM "{table}"'):
                    data[Row(table, tuple(row[i] for i in key or [0]))] = row
        return data

    class Pin:
        def __init__(self, value):
            self.value = value

        async def form(self):
            return self

        def get_list(self, key):
            return [self.value] if key == "pinned" else []

    handlers = {
        entry.path: inspect.unwrap(entry.handler)
        for entry in main.app._pending_routes
        if "POST" in (entry.methods or ())
    }
    rename = "/runs/{run_id}/rename"
    pin = "/runs/{run_id}/pin"
    restore = "/runs/{run_id}/restore"
    runs = [f"fixture-{n}" for n in range(3)]
    cases = [
        (rename, (runs[0], form(title="One")), 200),
        (rename, (runs[0], form(title=" One ")), 200),
        (rename, (runs[1], form(title="Two")), 200),
        (rename, ("missing", form(title="Title")), 404),
        (rename, (runs[1], form(title=" ")), 400),
        (rename, (runs[2], form(title="Archived")), (200, 409)),
        (pin, (runs[2], Pin("yes")), 409),
        (pin, ("missing", Pin("yes")), 404),
        (pin, (runs[0], Pin("yes")), 200),
        (pin, (runs[0], Pin("yes")), 200),
        (pin, (runs[1], Pin("yes")), 200),
        (pin, (runs[0], Pin("no")), 200),
        (pin, (runs[0], Pin("no")), 200),
        (restore, (runs[2],), 303),
        (restore, (runs[2],), 303),
        (restore, ("missing",), 404),
        ("/settings/appearance", (form(theme="dark"),), 303),
        ("/settings/appearance", (form(theme="dark"),), 303),
        ("/settings/language", (form(language="es"),), 303),
        ("/settings/language", (form(language="bad"),), 422),
        ("/settings/microphone", (form(device_id="", label=""),), 303),
    ]

    totals = Counter()
    differences = []
    outcomes = []
    no_op_routes = Counter()

    def invoke(route, args, enabled):
        with (
            closing(original(path, check_same_thread=False))
            if enabled
            else nullcontext() as reader
        ):
            probe = RequestRows(reader) if enabled else None

            def connect(file, *args, **kwargs):
                if Path(file).resolve() != path:
                    raise ValueError("Unexpected database in row fixture")
                if enabled:
                    kwargs["factory"] = probe.factory
                return original(file, *args, **kwargs)

            with patch.object(sqlite3, "connect", connect):
                response = handlers[route](*args)
                if inspect.isawaitable(response):
                    response = asyncio.run(response)
            if probe is None:
                return
            candidates = probe.write_candidates
            read_count = len(probe.read_candidates)
            changes = probe.finish()
            return (
                getattr(response, "status", 200),
                candidates,
                changes,
                read_count,
                probe.unresolved,
                probe.matched,
            )

    for i, (route, args, expected) in enumerate(cases):
        static = routes["route:sunwell/app.py#POST " + route]
        before = snapshot()
        status, targets, found, reads, unknown, matched = invoke(route, args, True)
        after = snapshot()
        actual = {
            row
            for row in before.keys() | after.keys()
            if before.get(row) != after.get(row)
        }
        if (
            status not in (expected if isinstance(expected, tuple) else (expected,))
            or actual != found
            or not actual <= targets
            or any(row.table not in static["keyed_targets"] for row in targets)
        ):
            differences.append(i)
        totals.update(
            candidates=len(targets),
            changes=len(actual),
            read_candidates=reads,
            unresolved=unknown,
            unchanged=int(not actual),
            matched_unchanged=int(bool(matched) and not actual),
            baseline_rows=sum(
                row.table in static["writes"] for row in before.keys() | after.keys()
            ),
        )
        if matched and not actual:
            no_op_routes[route] += 1
        outcomes.append(
            dict(
                route=route,
                status=status,
                candidates=len(targets),
                matched=matched,
                changes=len(found),
            )
        )
    timings = {"baseline": [], "probe": []}
    for i in range(13):
        for mode in list(timings)[:: 1 if i % 2 == 0 else -1]:
            start = perf_counter_ns()
            invoke(rename, (runs[0], form(title=f"Timing {mode} {i}")), mode == "probe")
            if i:
                timings[mode].append(round((perf_counter_ns() - start) / 1000))
    return dict(
        totals,
        requests=len(cases),
        routes=len({r for r, _, _ in cases}),
        differences=differences,
        follow_ups=dict(
            matched_without_change=no_op_routes,
            archived_rename=outcomes[5],
            archived_pin=outcomes[6],
            observation_read=observation_check(main, path, original),
        ),
        outcomes=outcomes,
        median_rename_us={k: statistics.median(v) for k, v in timings.items()},
        gil=sys._is_gil_enabled(),
        python=sys.version.split()[0],
    )


def observation_check(main, path, original):
    """Compare the GET handler with a plain read under an existing SQLite writer.

    Zero busy timeout makes contention observable without a five second sleep.
    Record the outcome for follow-up. A downstream fix must not break the gate.
    """
    handler = next(
        inspect.unwrap(e.handler)
        for e in main.app._pending_routes
        if e.path == "/observations/{resource_id}" and "GET" in (e.methods or ("GET",))
    )

    def connect(file, *args, **kwargs):
        if Path(file).resolve() != path:
            raise ValueError("Unexpected observation database")
        return original(file, *args, **dict(kwargs, timeout=0))

    def get():
        with patch.object(sqlite3, "connect", connect):
            try:
                return asyncio.run(handler("missing")).status
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                return "SQLITE_BUSY"

    idle = get()
    with (
        closing(original(path)) as writer,
        closing(original(path, timeout=0)) as reader,
    ):
        writer.execute("BEGIN IMMEDIATE")
        try:
            plain = reader.execute(
                "SELECT 1 FROM observed_resources WHERE resource_id=?", ("missing",)
            ).fetchone()
            busy = get()
        finally:
            writer.rollback()
    return dict(
        idle=idle,
        with_writer=busy,
        plain_read_missing=plain is None,
        after_release=get(),
        timeout_ms=0,
    )

"""Advisory work groups and proposed application contracts, without app execution."""

import re
from itertools import combinations
from pathlib import PurePosixPath

from plume.graph import ApplicationGraph, _finish, _reach

_ROUTE = re.compile(r"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) /[^\s?#]*")
_DATA = re.compile(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)?")


def _path(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\\" in value
        or ":" in value
        or "\x00" in value
        or PurePosixPath(value).is_absolute()
        or any(p in {"", ".", ".."} for p in value.split("/"))
    ):
        raise ValueError("Draft files must be project-relative paths")
    return value


def draft(spec):
    """Build a proposed graph from JSON-compatible metadata. Never open proposed paths."""
    if (
        not isinstance(spec, dict)
        or set(spec) - {"version", "routes", "behaviors"}
        or not {"version", "routes"} <= set(spec)
        or type(spec["version"]) is not int
        or spec["version"] != 1
        or not isinstance(spec["routes"], list)
        or not spec["routes"]
    ):
        raise ValueError("Expected a version 1 draft with a nonempty routes list")
    g = ApplicationGraph(None, "draft")
    for row in spec["routes"]:
        if not isinstance(row, dict) or set(row) - {
            "route",
            "file",
            "owner",
            "template",
            "reads",
            "writes",
        }:
            raise ValueError("Unknown draft route fields")
        label = row.get("route")
        if not isinstance(label, str) or not _ROUTE.fullmatch(label):
            raise ValueError("Draft routes require METHOD /path")
        if "route:" + label in g.nodes:
            raise ValueError("Duplicate draft route")
        owner = row.get("owner")
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            raise ValueError("Draft owners require a name")
        route = g.endpoint(*label.split(" ", 1))
        handler = g.node(
            "handler", label, scope="draft", file=_path(row.get("file")), owner=owner
        )
        g.edge(handler, "handles", route, evidence="proposed")
        if "template" in row:
            path = _path(row["template"])
            g.edge(
                g.node("template", path, file=path),
                "renders",
                handler,
                evidence="proposed",
            )
        for field, writing in (("reads", False), ("writes", True)):
            names = row.get(field, [])
            if not isinstance(names, list):
                raise ValueError("Draft reads and writes require lists")
            for name in names:
                if not isinstance(name, str) or not _DATA.fullmatch(name):
                    raise ValueError(
                        "Use table or table.column for draft data dependencies"
                    )
                table = g.node("table", name.split(".")[0])
                if writing:
                    g.edge(
                        handler,
                        "writes_table",
                        table,
                        evidence="proposed",
                        reference=True,
                    )
                else:
                    g.edge(table, "queries", handler, evidence="proposed")
                if "." in name:
                    column = g.node("sql_column", name)
                    if writing:
                        g.edge(
                            handler,
                            "writes_column",
                            column,
                            evidence="proposed",
                            reference=True,
                        )
                    else:
                        g.edge(column, "reads_column", handler, evidence="proposed")
    if "behaviors" in spec:
        from plume._graph_behavior import behaviors

        g.behaviors = behaviors(g, spec["behaviors"])
    return _finish(g)


def _files(g, nodes):
    return {
        n.get("generated_from") or n["file"]
        for k in nodes
        if "file" in (n := g.nodes[k])
    }


def _contract(g, roots):
    deps = _reach(roots, g.reverse)
    direct = set(roots)
    for k in roots:
        if g.nodes[k]["kind"] == "route":
            direct.update(
                n
                for n in g.reverse.get(k, ())
                if g.nodes[n]["kind"] in {"handler", "page", "post", "document"}
            )
    templates = {k for k in deps if g.nodes[k]["kind"] == "template"}
    read = {
        g.nodes[k]["name"]
        for k in deps
        if g.nodes[k]["kind"] in {"table", "sql_column"}
    }
    read |= {n.split(".")[0] for n in read}
    written = {
        g.nodes[b]["name"]
        for k in deps
        for a, relation, b, *_ in g.references.get(k, ())
        if a == k and relation in {"writes_table", "writes_column"}
    }
    return dict(
        files=_files(g, direct),
        templates=_files(g, templates),
        reads=read,
        writes=written,
        owners={g.nodes[k]["owner"] for k in direct if g.nodes[k].get("owner")},
    ), deps


def compare(g, proposed):
    """Check proposed requirements against observed evidence. More dependencies are allowed."""
    if proposed.mode != "draft" or g.mode == "draft":
        raise ValueError("Compare a source graph with a draft")
    actual = {}
    for k, n in g.nodes.items():
        if n["kind"] == "route":
            actual.setdefault(n["name"], []).append(k)
    planned = {n["name"]: k for k, n in proposed.nodes.items() if n["kind"] == "route"}
    changes = {}
    matched = []
    for name, k in sorted(planned.items()):
        keys = actual.get(name, [])
        if len(keys) != 1:
            changes[name] = {"route": "ambiguous" if keys else "missing"}
            continue
        contract, _ = _contract(proposed, [k])
        observed, _ = _contract(g, keys)
        if sum(g.nodes[n]["kind"] == "handler" for n in g.reverse.get(keys[0], ())) > 1:
            changes[name] = {"route": "ambiguous"}
            continue
        missing = {
            field: sorted(values - observed[field])
            for field, values in contract.items()
            if field != "owners" and values - observed[field]
        }
        if missing:
            changes[name] = missing
        else:
            matched.append(name)
    return dict(
        matched=matched,
        unverified=changes,
        extra_routes=sorted(actual.keys() - planned.keys()),
    )


def plan(g, tasks):
    """Group proposed edits. Shared read-only dependencies alone do not serialize work."""
    if (
        not isinstance(tasks, (list, tuple))
        or not tasks
        or not all(isinstance(t, str) and t for t in tasks)
        or len(tasks) != len(set(tasks))
    ):
        raise ValueError("Provide distinct work items as focus names or finding IDs")
    findings = {f["id"]: f for f in g.findings}
    items = {}
    evidence = {}
    gaps = {n for n, _ in g.gaps}
    for task in sorted(tasks):
        if task in findings:
            roots = {s["node"] for s in findings[task]["sites"]}
        else:
            roots = set(g._focus(task)[0])
        contract, deps = _contract(g, roots)
        if g.mode == "draft":
            contract["files"].update(contract["templates"])
        affected = _reach(roots, g.forward)
        routes = {k for k in affected if g.nodes[k]["kind"] == "route"}
        if task in findings:
            routes.update(findings[task]["routes"])
        if not contract["files"]:
            raise ValueError(
                "Select a source-backed node, route or finding for each task"
            )
        items[task] = {name: sorted(values) for name, values in contract.items()}
        items[task].update(
            routes=sorted(routes),
            gaps=sorted((affected | deps) & gaps),
            tests=sorted({t for k in routes for t in g.test_candidates.get(k, ())}),
        )
        if g.behaviors:
            items[task]["acceptance_tests"] = [
                "test_" + case.name for case in g._cases(routes)
            ]
        reads = {n.partition(".")[0] for n in contract["reads"]}
        writes = {n.partition(".")[0] for n in contract["writes"]}
        evidence[task] = (
            contract["files"],
            _files(g, deps),
            reads,
            writes,
            contract["owners"],
            routes,
        )
    conflicts = []
    blocked = {task: set() for task in items}
    for left, right in combinations(items, 2):
        a, da, ra, wa, oa, pa = evidence[left]
        b, db, rb, wb, ob, pb = evidence[right]
        reasons = dict(
            files=(a & db) | (b & da) | (a & b),
            tables=(wa & (wb | rb)) | (wb & ra),
            owners=oa & ob,
            routes=pa & pb,
        )
        if any(reasons.values()):
            conflicts.append(
                dict(
                    tasks=[left, right],
                    **{k: sorted(v) for k, v in reasons.items() if v},
                )
            )
            blocked[left].add(right)
            blocked[right].add(left)
    waves = []
    for task in sorted(items, key=lambda t: (-len(blocked[t]), t)):
        for wave in waves:
            if blocked[task].isdisjoint(wave):
                wave.append(task)
                break
        else:
            waves.append([task])
    return dict(
        tasks=items,
        conflicts=conflicts,
        waves=waves,
        advisory="Review proposed files and unresolved dependencies before assigning work. Groups are not a safety guarantee.",
    )

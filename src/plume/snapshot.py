"""Versioned application evidence. Export selected facts, never application code."""

from collections import Counter
from copy import deepcopy

from plume.graph import _reach

_VIEWS = {
    "page",
    "layout",
    "template",
    "component",
    "block",
    "region",
    "asset",
    "external_component",
    "def",
}
_DATA = {"table", "sql_column", "field", "record", "column", "shape", "data"}
_ACTIONS = {"server_action", "post", "action", "mutation"}


def _identity(graph):
    # Preserve short semantic names across file moves when they are unique.
    counts = Counter((v["kind"], v["name"]) for v in graph.nodes.values())
    return {
        k: (n["kind"] + ":" + n["name"] if counts[n["kind"], n["name"]] == 1 else k)
        for k, n in graph.nodes.items()
    }


def _effects(graph, key):
    ops = [
        op
        for node in _reach([key], graph.reverse)
        for op in graph.database_operations.get(node, ())
    ]
    if not ops:
        return None
    return {
        "reads": sorted({c for op in ops for c in op.read_columns}),
        "writes": sorted({c for op in ops for c in op.write_columns}),
        "read_tables": sorted({t for op in ops for t in op.reads}),
        "write_tables": sorted({t for op in ops for t in op.writes}),
        "deletes": sorted(
            {t for op in ops if op.action == "delete" for t in op.writes}
        ),
        "partial": any(op.incomplete or op.status != "resolved" for op in ops),
    }


def _review(fields, controls):
    by_name = {field["name"]: field for field in fields}
    for control in controls:
        field = by_name.get(control["name"])
        if not field:
            continue
        if (
            field["type"] == "number"
            and control["tag"] == "input"
            and control.get("type") != "file"
        ):
            yield dict(
                field=field["name"], reason="form-text-to-number", line=control["line"]
            )
        for html, rule in (("minLength", "min"), ("maxLength", "max")):
            if html in control and rule in field and control[html] != field[rule]:
                yield dict(
                    field=field["name"],
                    reason="different-" + rule,
                    line=control["line"],
                    form=control[html],
                    validator=field[rule],
                )


def snapshot(graph):
    """Three independently readable projections joined by logical identifiers."""
    ids = _identity(graph)
    routes = {}
    requests = {}
    data = {}
    actions = {}
    views = {}
    forms = []
    checks = []
    evidence = {}
    for key, node in sorted(graph.nodes.items()):
        kind = node["kind"]
        identity = ids[key]
        if kind not in _VIEWS | _DATA | _ACTIONS | {"route"}:
            continue
        evidence[identity] = {k: node[k] for k in ("file", "line") if k in node}
        if kind in _DATA:
            data[identity] = dict(kind=kind, name=node["name"])
        if kind in _VIEWS:
            views[identity] = dict(
                kind=kind,
                name=node["name"],
                uses=sorted(
                    ids[x]
                    for x in graph.reverse.get(key, ())
                    if graph.nodes[x]["kind"] in _VIEWS
                ),
            )
        if kind == "route":
            routes[identity] = dict(
                route=node["name"],
                views=sorted(
                    ids[x]
                    for x in _reach([key], graph.reverse)
                    if graph.nodes[x]["kind"] in _VIEWS
                ),
                actions=sorted(
                    {
                        ids[target]
                        for src, rel, target, *_ in graph.references.get(key, ())
                        if src == key and rel == "invokes_action"
                    }
                ),
            )
            requests[identity] = dict(effects=_effects(graph, key))
        if kind in _ACTIONS:
            validation = graph.validation.get(key)
            actions[identity] = dict(
                name=node["name"], effects=_effects(graph, key), validation=None
            )
            if key in graph.policies:
                actions[identity]["policy"], evidence[identity]["policy"] = graph.policies[key]
            if validation:
                actions[identity]["validation"] = dict(
                    transport="form-data",
                    partial=validation["partial"],
                    fields=[
                        {k: v for k, v in f.items() if k != "line"}
                        for f in validation["fields"]
                    ],
                )
                if validation["comparisons"]:
                    actions[identity]["comparisons"] = [
                        {k: v for k, v in rule.items() if k != "line"}
                        for rule in validation["comparisons"]
                    ]
                evidence[identity]["validation"] = {
                    k: v
                    for k, v in validation.items()
                    if k not in {"fields", "comparisons"}
                }
                evidence[identity]["validation"]["comparison_lines"] = [
                    r["line"] for r in validation["comparisons"]
                ]
                evidence[identity]["validation"]["lines"] = {
                    f["name"]: f["line"] for f in validation["fields"]
                }
    for owner, rel, target, line, _ in sorted(
        {r for rows in graph.references.values() for r in rows}
    ):
        if rel == "submits_to" and ids[owner] in views and ids[target] in routes:
            forms.append(
                dict(view=ids[owner], route=ids[target], line=line, controls=[])
            )
    for (owner, line, target), controls in sorted(graph.form_controls.items()):
        form = dict(view=ids[owner], action=ids[target], line=line, controls=controls)
        forms.append(form)
        validation = graph.validation.get(target)
        if validation:
            for issue in _review(validation["fields"], controls):
                checks.append(dict(view=ids[owner], action=ids[target], **issue))
    return deepcopy(
        {
            "format": "plume.application",
            "version": 1,
            "mode": graph.mode,
            "structure": {"routes": routes, "data": data},
            "behavior": {"actions": actions, "requests": requests},
            "presentation": {"views": views, "forms": forms},
            "evidence": evidence,
            "review": checks,
            "gaps": [
                dict(node=ids.get(k, k), reason=msg) for k, msg in sorted(graph.gaps)
            ],
            "diagnostics": graph.diagnostics,
        }
    )

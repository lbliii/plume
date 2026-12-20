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
_INCLUDED = _VIEWS | _DATA | _ACTIONS | {"route"}


def _identity(graph):
    # Preserve short semantic names across file moves when they are unique.
    counts = Counter((v["kind"], v["name"]) for v in graph.nodes.values())
    return {
        k: (n["kind"] + ":" + n["name"] if counts[n["kind"], n["name"]] == 1 else k)
        for k, n in graph.nodes.items()
    }


def _effects(graph, key, reachable=None):
    if not graph.database_operations:
        return None
    if reachable is None:
        reachable = _reach([key], graph.reverse)
    ops = [op for node in reachable for op in graph.database_operations.get(node, ())]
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
    memo = {}
    for key, node in sorted(graph.nodes.items()):
        kind = node["kind"]
        identity = ids[key]
        if kind not in _INCLUDED:
            continue
        evidence[identity] = {
            k: deepcopy(node[k], memo) for k in ("file", "line") if k in node
        }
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
            reachable = _reach([key], graph.reverse)
            routes[identity] = dict(
                route=node["name"],
                views=sorted(
                    ids[x]
                    for x in reachable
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
            requests[identity] = dict(effects=_effects(graph, key, reachable))
        if kind in _ACTIONS:
            validation = graph.validation.get(key)
            actions[identity] = dict(
                name=node["name"], effects=_effects(graph, key), validation=None
            )
            if key in graph.policies:
                actions[identity]["policy"], evidence[identity]["policy"] = (
                    graph.policies[key]
                )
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
    for (owner, line, target), controls in sorted(graph.form_controls.items()):
        form = dict(view=ids[owner], action=ids[target], line=line, controls=controls)
        forms.append(form)
        validation = graph.validation.get(target)
        if validation:
            for issue in _review(validation["fields"], controls):
                checks.append(dict(view=ids[owner], action=ids[target], **issue))
    from plume._graph_consistency import assess

    consistency = assess(graph, ids, forms, requests, actions, checks, evidence)
    # Structure, views and effects are fresh projections of scalar facts. Detach
    # borrowed payloads after assess adds native forms, inputs and review sites.
    # Share one memo so the same evidence stays linked within this snapshot.
    for key, action in actions.items():
        if action["validation"] or "policy" in action:
            actions[key] = deepcopy(action, memo)
            evidence[key] = deepcopy(evidence[key], memo)
    for request in requests.values():
        for name in request:
            if name != "effects":
                request[name] = deepcopy(request[name], memo)

    return {
        "format": "plume.application",
        "version": 1,
        "mode": deepcopy(graph.mode, memo),
        "structure": {"routes": routes, "data": data},
        "behavior": {"actions": actions, "requests": requests},
        "presentation": {"views": views, "forms": deepcopy(forms, memo)},
        "evidence": evidence,
        "review": deepcopy(checks, memo),
        "consistency": consistency,
        "gaps": [
            dict(node=ids.get(k, k), reason=msg) for k, msg in sorted(graph.gaps)
        ],
        "diagnostics": deepcopy(graph.diagnostics, memo),
    }

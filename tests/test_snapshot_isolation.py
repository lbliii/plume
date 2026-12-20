from pathlib import Path

from plume.graph import ApplicationGraph
from plume._graph_sql import Operation


def _mutable_ids(value):
    if isinstance(value, (dict, list, set)):
        yield id(value)
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, (tuple, list, set)):
        return
    for child in value:
        yield from _mutable_ids(child)


def test_snapshot_is_detached_and_retains_shared_facts():
    graph = ApplicationGraph(Path("."), "static")
    page = graph.node("page", "edit", file="index.html", line=1)
    action = graph.node("server_action", "save", file="actions.ts", line=5)
    handler = graph.node("handler", "submit", file="app.py", line=8)
    route = graph.endpoint("POST", "/edit")
    graph.edge(page, "renders", route)
    graph.edge(handler, "handles", route)
    graph.edge(route, "invokes_action", action, reference=True)
    graph.edge(page, "submits_to", route, 4, reference=True)
    graph.database_operations[handler].add(
        Operation(5, "update", ("users",), ("users",), "resolved")
    )
    controls = [dict(tag="input", name="role", line=4, options=["member"])]
    graph.form_controls[page, 3, action] = controls
    graph.route_forms[page, 4, route] = [
        dict(controls=controls, closed=True, partial=False, dispatch=[])
    ]
    graph.request_fields[handler] = dict(role=dict(source="form", line=5, extra=[]))
    graph.form_models[handler] = dict(model="Edit", fields=["role"], line=4)
    graph.validation[action] = dict(
        file="actions.ts",
        fields=[dict(name="role", type="enum", choices=["member"], line=2)],
        partial=False,
        comparisons=[dict(line=6, values=["a", "b"])],
        locations=[7],
    )
    graph.policies[action] = (dict(order=["viewer"]), dict(gate=dict(line=9)))
    graph.diagnostics.append(dict(code="demo", sites=[dict(line=1)]))

    first = graph.snapshot()
    second = graph.snapshot()
    assert first == second
    touched = set(_mutable_ids(first))
    assert touched.isdisjoint(_mutable_ids(vars(graph)))
    assert touched.isdisjoint(_mutable_ids(second))
    forms = first["presentation"]["forms"]
    assert forms[0]["controls"] is forms[1]["controls"]
    assert first["behavior"]["requests"][route]["effects"]["write_tables"] == ["users"]
    graph.validation[action]["fields"][0]["choices"].append("other")
    assert graph.snapshot() != first

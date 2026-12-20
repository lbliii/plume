"""Optional Next.js handoff. Public JSX labels and static flow hints require review."""

from plume._graph_ecma import _resolve, parser_session
from plume._graph_next import candidate


def collect(rows):
    pending = [
        f
        for f in rows
        if candidate(f)
        or f
        in {"middleware.ts", "middleware.js", "src/middleware.ts", "src/middleware.js"}
    ]
    seen = set()
    views, flows, tables = {}, {}, {}
    while pending:
        f = pending.pop()
        if f in seen:
            continue
        seen.add(f)
        row = rows[f]
        for _, spec, _ in row.get("imports", ()):
            dest = _resolve(rows, f, spec)
            if dest:
                pending.append(dest)
        data = row.get("portable", {})
        for key, out in (("views", views), ("flows", flows), ("tables", tables)):
            if data.get(key):
                out[f] = data[key]
    return dict(tables=tables, flows=flows, views=views)


def export(root):
    from plume.graph import build

    with parser_session(portable=True):
        graph = build(root)
    extension = getattr(graph, "portable", None)
    if not extension or not any(extension.values()):
        raise ValueError("No supported Next.js evidence for portable export")
    result = graph.snapshot()
    result["structure"]["models"] = extension["tables"]
    result["behavior"]["flow_hints"] = extension["flows"]
    result["presentation"]["view_hints"] = extension["views"]
    result["portable"] = dict(
        version=1,
        confidence="partial static observations",
        limits=[
            "Events describe source locations, not execution traces. Early exits, nested callbacks, aliases, effects and branch coverage may be incomplete.",
            "Review headings and labels before distribution. No styling, runtime state, data, sessions or external service credentials are included.",
            "Never infer permissions or atomicity from a missing check.",
        ],
    )
    return result

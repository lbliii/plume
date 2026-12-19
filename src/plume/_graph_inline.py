"""Plain-text assignments for workers that consume their brief in the first message."""

import json
from itertools import groupby


def _value(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _text(value):
    # Keep arbitrary filenames and example strings on a single line.
    return (
        value
        if all(c.isalnum() or c in "/._-{}" for c in value) and value
        else _value(value)
    )


def _columns(names):
    tables = {}
    for name in names:
        table, _, column = name.partition(".")
        columns = tables.setdefault(table, [])
        if column:
            columns.append(column)
    return " ".join(
        t + ("(" + ",".join(cols) + ")" if cols else "") for t, cols in tables.items()
    )


def _step(row):
    text = row["route"]
    if "path" in row:
        text += " path=" + row["path"]
    if "from_form" in row:
        text += " via " + row["from_form"]
    if "form" in row:
        text += " " + _value(row["form"])
    text += " -> " + str(row["status"])
    if "location" in row:
        text += " " + row["location"]
    return text


def _scenario(case):
    steps = ["setup " + _step(s) for s in case.get("setup", ())]
    if "action" in case:
        steps.append(_step(case["action"]))
    for view in case.get("observe", ()):
        checks = [
            key + "=" + _value(view[key])
            for key in ("before", "after", "always", "never")
            if key in view
        ]
        if "post_form" in view:
            checks.append("form=" + view["post_form"])
        steps.append(view["route"] + " " + " ".join(checks))
    if "repeat" in case:
        steps.append("repeat=" + str(case["repeat"]))
    return case["test"] + ": " + "; ".join(steps)


def inline(packet):
    """Preserve supplied notes, owned routes, column direction and scenario projections."""
    lines = ["Own " + " ".join(_text(f) for f in packet["files"]), *packet["notes"]]
    if any("{" in r["route"] for r in packet["routes"]):
        lines.append(
            "Copy route paths verbatim. Put parameter types in handler annotations only."
        )
    for filename, routes in groupby(packet["routes"], key=lambda r: r["file"]):
        lines.append(_text(filename))
        for route in routes:
            method, path = route["route"].split(" ", 1)
            parts = [method, _value(path) if "{" in path else _text(path)]
            if "template" in route:
                parts.append("-> " + _text(route["template"]))
            for key in ("reads", "writes"):
                if key in route:
                    parts.extend([key, _columns(route[key])])
            lines.append(" ".join(parts))
    lines.extend(_scenario(case) for case in packet["behaviors"])
    return "\n".join(lines) + "\n"

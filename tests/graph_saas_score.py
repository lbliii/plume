"""Score source evidence against independent labels and the shipped migration snapshot."""

import json
from graph_saas_reference import calls, forms, ops, routes, route_calls, files


def labels(root):
    migration = json.loads(
        (root / "lib/db/migrations/meta/0000_snapshot.json").read_text()
    )["tables"]
    schema = {
        (t["name"], c["name"])
        for t in migration.values()
        for c in t["columns"].values()
    }
    return {
        "routes": set(routes),
        "server_actions": set(forms),
        "forms": {("app/" + f + ".tsx", line) for f, line, _ in forms.values()},
        "form_actions": {
            ("app/" + f + ".tsx", line, a) for a, (f, line, _) in forms.items()
        },
        "page_actions": {
            ("GET " + p, a) for a, (_, _, pages) in forms.items() for p in pages
        },
        "tables": {t for t, c in schema},
        "columns": schema,
        "operation_sites": {
            (files[k[0]], int(k[1:]), value.split()[0]) for k, value in ops.items()
        },
        "select_tables": {
            (k, t)
            for k, value in ops.items()
            if value.startswith("select ")
            for t in value.split()[1:]
        },
        "write_tables": {
            (k, value.split()[1])
            for k, value in ops.items()
            if not value.startswith("select ")
        },
        "write_columns": {
            (k, value.split()[1] + "." + col)
            for k, value in ops.items()
            if not value.startswith("select ")
            for col in value.split()[2:]
        },
        "action_operations": {
            (k, site) for k, value in calls.items() for site in value.split()
        },
        "route_operations": {
            (k, site) for k, value in route_calls.items() for site in value.split()
        },
    }


def actual(g):
    found = {
        k: set()
        for k in [
            "routes",
            "server_actions",
            "forms",
            "form_actions",
            "page_actions",
            "tables",
            "columns",
            "operation_sites",
            "select_tables",
            "write_tables",
            "write_columns",
            "action_operations",
            "route_operations",
        ]
    }
    byfile = {v: k for k, v in files.items()}

    def site(file, line):
        return byfile.get(file, file + ":") + str(line)

    for key, node in g.nodes.items():
        kind = node["kind"]
        name = node["name"]
        if kind == "table":
            found["tables"].add(name)
        if kind == "sql_column":
            found["columns"].add(tuple(name.split(".", 1)))
        if kind in ("route", "server_action"):
            found[kind + "s"].add(name)
            dim = "route_operations" if kind == "route" else "action_operations"
            for record in g.report(key).get("database", {}).get("sites", ()):
                found[dim].add((name, site(record["file"], record["line"])))
        if kind == "server_action":
            for origin, relation, target, line, _ in g.references[key]:
                if target != key:
                    continue
                src = g.nodes[origin]
                if relation == "invokes_action":
                    found["page_actions"].add((src["name"], name))
                if relation == "submits_to":
                    found["form_actions"].add((src["file"], line, name))
                    found["forms"].add((src["file"], line))
        for op in g.database_operations.get(key, ()):
            file = node["file"]
            k = site(file, op.line)
            found["operation_sites"].add((file, op.line, op.action))
            if op.action == "select":
                found["select_tables"].update((k, t) for t in op.reads)
            found["write_tables"].update((k, t) for t in op.writes)
            found["write_columns"].update((k, c) for c in op.write_columns)
    return found


def score(g, expected):
    values = actual(g)
    return {
        k: {
            "matched": len(v & values[k]),
            "expected": len(v),
            "missed": sorted(v - values[k]),
            "extra": sorted(values[k] - v),
        }
        for k, v in expected.items()
    }

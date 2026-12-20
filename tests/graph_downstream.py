"""Downstream application graph benchmarks. Only explicit verification runs app code."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from plume._graph_kida import SUFFIXES
from plume.graph import build

APPS = {
    "furatena": (
        "app/docs.yaml",
        "app/mounts.yaml",
        "app/content/",
        "content/furatena/",
        "app/presentation/",
        "app/site_templates/",
        "app/theme/",
        "app/templates/",
        "src/furatena/",
        "tests/",
    ),
    "elbysodic": ("src/elbysodic/", "tests/"),
    "sunwell": ("sunwell/", "tests/"),
}
PAGES = "src/elbysodic/web/pages/"


def snapshot(root, prefixes, dest):
    """Copy only tracked working-tree sources. No app imports. Emit only aggregate results."""

    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", root, *args]
        )

    commit = git("rev-parse", "HEAD").decode().strip()
    tracked = git("ls-files", "-z", "--", *prefixes).decode().split("\0")
    digest = hashlib.sha256()
    count = 0
    for rel in sorted(set(tracked)):
        if (
            not rel.startswith(prefixes)
            or Path(rel).name
            not in {"host.toml", "docs.yaml", "mounts.yaml", "presentation-pack.json"}
            and not rel.endswith((*SUFFIXES, ".py", ".plume"))
            and not (
                rel.startswith("sunwell/templates/")
                and rel.endswith((".css", ".js", ".png", ".svg", ".webp"))
            )
        ):
            continue
        source = root / rel
        if source.resolve() != source or not source.is_file():
            continue
        data = source.read_bytes()
        digest.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
        (dest / rel).parent.mkdir(exist_ok=True, parents=True)
        (dest / rel).write_bytes(data)
        count += 1
    return {
        "revision": commit,
        "tracked_changes": bool(git("status", "--porcelain", "-uno", "--", *prefixes)),
        "source_sha256": digest.hexdigest(),
        "files": count,
    }


def page_records(graph, prefix):
    """Compare by route and binding, never just by counts."""

    def inputs(target, relation):
        return [
            key
            for key in graph.reverse[target]
            if any(r == relation and b == target for _, r, b, *_ in graph.outgoing[key])
        ]

    def local(node):
        return node["file"].removeprefix(prefix)

    rows = {}
    for route, node in graph.nodes.items():
        if node.get("discovery") != "mount_pages":
            continue
        (target,) = inputs(route, "handles")
        handler = graph.nodes[target]

        def bindings(relation, target=target):
            return [graph.nodes[k] for k in inputs(target, relation)]

        providers = bindings("provides")
        rows[node["name"]] = {
            "handler": [local(handler), handler["name"]],
            "name": node["route_name"],
            "kind": node["route_kind"],
            "sibling": [local(t) for t in bindings("sibling")],
            "layouts": sorted(
                (local(t) for t in bindings("wraps")), key=lambda s: s.count("/")
            ),
            "providers": sorted([p["name"], local(p)] for p in providers),
            "actions": sorted(
                [a["name"], local(a), a["function"]]
                for a in bindings("dispatches_on_post")
            ),
        }
    return rows


# Run only in the explicitly trusted app interpreter, outside Plume's import path.
_NATIVE = """
import inspect, json, sys
from pathlib import Path
from chirp.pages.discovery import discover_pages
pages = Path(sys.argv[1]).resolve()
def file(fn):
    return Path(inspect.getfile(inspect.unwrap(fn))).resolve().relative_to(pages).as_posix()
rows = {}
for route in discover_pages(pages):
    providers = [["context",file(c.func)] for c in route.context_providers]
    if route.meta is not None or route.meta_provider:
        providers.append(["meta",str(Path(file(route.handler)).with_name("_meta.py"))])
    if route.viewmodel_provider:
        providers.append(["viewmodel",file(route.viewmodel_provider)])
    for method in route.methods:
        key = method + " " + route.url_path
        if key in rows:
            raise ValueError("duplicate discovery record")
        rows[key] = {
            "handler":[file(route.handler),route.handler.__name__],
            "name":route.name, "kind":route.kind,
            "sibling":[route.template_name] if route.template_name else [],
            "layouts":[l.template_name for l in route.layout_chain.layouts],
            "providers":sorted(providers),
            "actions":sorted([a.name,file(a.func),a.func.__name__] for a in route.actions)
                      if method == "POST" else [],
        }
print(json.dumps(rows))
"""


def compare(rows, native):
    mismatches = Counter()
    for key in rows.keys() & native.keys():
        mismatches.update(k for k in native[key] if native[key][k] != rows[key].get(k))
    return {
        "native_routes": len(native),
        "missing": len(native.keys() - rows.keys()),
        "extra": len(rows.keys() - native.keys()),
        "different": dict(mismatches),
    }


def catalog_facts(graph):
    documents = {}
    for doc, node in graph.nodes.items():
        if node["kind"] != "document":
            continue
        facts = graph.nodes.get(f"catalog_policy:{node['mount']}#{node['name']}", {})
        subjects = {}
        for source in graph.reverse[doc]:
            gate = graph.nodes[source]
            if gate["kind"] == "request_gate":
                subjects.update(
                    dict.fromkeys(gate["representations"], gate["author_subject"])
                )
        if node["name"] in documents:
            raise ValueError("ambiguous catalog URL")
        documents[node["name"]] = {
            "file": node["file"],
            "mount": node["mount"],
            "template": node.get("template"),
            "pattern": node.get("pattern", "").removeprefix("GET "),
            "public_source": facts.get("public_source"),
            "minimum_roles": facts.get("minimum_roles", {}),
            "team_conditions": facts.get("team_conditions"),
            "subjects": subjects,
        }
    return {
        "documents": documents,
        "patterns": sorted(
            n["name"].removeprefix("GET ")
            for n in graph.nodes.values()
            if n.get("discovery") == "catalog_mount"
        ),
    }


def verify_catalog(facts, root, python):
    probe = Path(__file__).with_name("graph_catalog_reference.py").absolute()
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    return json.loads(
        subprocess.check_output(
            [python, "-B", probe], cwd=root, env=env, input=json.dumps(facts).encode()
        )
    )


def theme_metrics(graph):
    edges = Counter(r for items in graph.outgoing.values() for _, r, *_ in items)
    routes = [key for key, node in graph.nodes.items() if node["kind"] == "route"]
    # Navigation references are context, never evidence that a handler renders HTML.
    dependencies = [
        {graph.nodes[k]["kind"] for k in graph._focus(route)[2]} for route in routes
    ]
    return {
        "logical_templates": len(graph.theme_candidates),
        "shadowed_names": sum(
            len(paths) > 1 for paths in graph.theme_candidates.values()
        ),
        "hosted_pages": edges["configures"],
        "generated_templates": edges["generates"],
        "layout_parents": edges["parent"],
        "slot_bindings": edges["fills"] + edges["inlines"],
        "component_imports": edges["imports_component"],
        "components": edges["defines"],
        "configured_views": sum(n["kind"] == "view" for n in graph.nodes.values()),
        "slug_overrides": sum(n["kind"] == "override" for n in graph.nodes.values()),
        "routes_with_template": sum("template" in kinds for kinds in dependencies),
        "routes_with_plume": sum("page" in kinds for kinds in dependencies),
    }


def verify_theme(graph, root, python):
    probe = Path(__file__).with_name("graph_theme_reference.py").absolute()
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    native = json.loads(
        subprocess.check_output([python, "-B", probe, "loader"], cwd=root, env=env)
    )
    env["PYTHONPATH"] = str(probe.parents[1] / "src")
    native.update(
        json.loads(
            subprocess.check_output(
                [sys.executable, "-B", probe, "compiler"], cwd=root, env=env
            )
        )
    )
    actual = {
        "roots": graph.theme_roots,
        "choices": graph.theme_candidates,
        "views": {},
        "overrides": {},
        "parents": {},
        "imports": [],
        "slots": [],
        "outputs": {},
    }
    for node in graph.nodes.values():
        if node["kind"] in ("view", "override"):
            actual[node["kind"] + "s"][node["name"]] = node["template"]
        if "generated_from" in node:
            actual["outputs"][node["file"]] = node["generated_from"]
    for group in graph.outgoing.values():
        for src, rel, dest, *_ in group:
            if rel not in {"parent", "imports_component", "fills", "inlines"}:
                continue
            page = (
                graph.nodes[dest]["file"]
                .removeprefix("app/site_templates/pages/")
                .removesuffix(".plume")
            )
            if rel in {"fills", "inlines"}:
                actual["slots"].append([page, graph.nodes[src]["file"]])
            elif rel == "parent":
                actual["parents"][page] = graph.nodes[src]["file"]
            else:
                actual["imports"].append(
                    [page, graph.nodes[src]["module"], graph.nodes[src]["name"]]
                )
    actual["imports"].sort()
    actual["slots"].sort()
    return {
        "checked": {key: len(values) for key, values in native.items()},
        "different": sorted(
            key for key, values in native.items() if actual[key] != values
        ),
    }


def sunwell_facts(graph):
    nodes = graph.nodes
    result = dict(hosts=[], routes=[], filters=[], templates=[])
    for key, n in nodes.items():
        if n["kind"] == "application":
            result["hosts"].append((n["file"], n["template_dir"]))
        if n["kind"] == "filter" and "provider" in n:
            result["filters"].append((n["file"], n["name"]))
        if n["kind"] == "template" and n["file"].endswith(".html"):
            result["templates"].append(n["file"])
        if n["kind"] == "route":
            for handler in graph.reverse[key]:
                h = nodes[handler]
                owners = [
                    nodes[o]["name"]
                    for o in graph.reverse[handler]
                    if nodes[o]["kind"] == "registrar"
                ]
                name = ".".join(
                    [*(owner + ".<locals>" for owner in sorted(owners)), h["name"]]
                )
                result["routes"].append((n.get("app", ""), n["name"], h["file"], name))
    edges = [e for items in graph.outgoing.values() for e in items]
    result["includes"] = sorted(
        {
            (nodes[b]["file"], nodes[a]["file"])
            for a, r, b, *_ in edges
            if r == "includes"
        }
    )
    result["include_sites"] = [
        (nodes[b]["file"], nodes[a]["file"], line)
        for a, r, b, line, _ in edges
        if r == "includes"
    ]
    result["renders"] = [
        (nodes[b]["file"], line, nodes[a]["file"])
        for a, r, b, line, _ in edges
        if r == "renders"
    ]
    result["fragments"] = [
        (nodes[b]["file"], line, nodes[a]["file"], nodes[a]["name"])
        for a, r, b, line, _ in edges
        if r == "fragment"
    ]
    result["response_sites"] = sorted(
        {(nodes[b]["file"], line) for _, r, b, line, _ in edges if r == "renders"}
    )
    return result


def verify_sunwell(facts, root, python):
    script = Path(__file__).with_name("graph_sunwell_reference.py").absolute()
    env = {k: v for k, v in os.environ.items() if not k.startswith("SUNWELL_")}
    env["PYTHONPATH"] = str(root)
    native = json.loads(
        subprocess.check_output([python, "-B", script], cwd=root, env=env)
    )
    differences = {}
    missing = set(map(tuple, native["compiled_includes"])) - set(facts["includes"])
    if missing:
        differences["compiled_includes"] = sorted(missing)
    for kind, actual in facts.items():
        if kind == "includes":
            continue
        # Preserve duplicate registrations. An identical total can hide a swapped handler.
        expected = Counter(map(json.dumps, native[kind]))
        inferred = Counter(map(json.dumps, actual))
        if expected != inferred:
            differences[kind] = {
                "missing": list((expected - inferred).elements())[:5],
                "extra": list((inferred - expected).elements())[:5],
            }
    return {
        "compared": {k: len(v) for k, v in native.items()},
        "different": differences,
    }


def database_facts(graph):
    sites = {}
    for key, ops in graph.database_operations.items():
        for op in ops:
            name = graph.nodes[key]["file"] + ":" + str(op.line)
            if name in sites:
                raise ValueError(f"Ambiguous SQL site at {name}")
            sites[name] = dict(
                reads=list(op.reads),
                writes=list(op.writes),
                status=op.status,
                read_columns=op.read_columns,
                write_columns=op.write_columns,
                incomplete=op.incomplete,
                row_keys=op.row_keys,
                action=op.action,
            )
    routes = {}
    for key, node in graph.nodes.items():
        if node["kind"] != "route":
            continue
        context = graph._focus(key)[2]
        ops = [op for k in context for op in graph.database_operations.get(k, ())]
        routes[key] = dict(
            keyed_targets=sorted(
                {t for op in ops if op.writes for t, _, _ in op.row_keys}
            ),
            fully_keyed=any(op.writes for op in ops)
            and all(op.row_keys for op in ops if op.writes),
            keyed_reads=any(op.row_keys and op.action == "select" for op in ops),
            keyed_writes=any(op.row_keys and op.writes for op in ops),
            read_columns=sorted({c for op in ops for c in op.read_columns}),
            write_columns=sorted({c for op in ops for c in op.write_columns}),
            reads=sorted(
                graph.nodes[t]["name"]
                for t in context
                if graph.nodes[t]["kind"] == "table"
            ),
            writes=sorted(
                {
                    graph.nodes[t]["name"]
                    for k in context
                    for a, r, t, *_ in graph.references.get(k, ())
                    if a == k and r == "writes_table"
                }
            ),
        )
    return dict(
        routes=routes,
        sites=sites,
        tables=sorted(n["name"] for n in graph.nodes.values() if n["kind"] == "table"),
    )


def verify_sqlite(facts, root, python):
    script = Path(__file__).with_name("graph_sqlite_reference.py").absolute()
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("SUNWELL_", "PERCH_"))
    }
    env["PYTHONPATH"] = str(root)
    return json.loads(
        subprocess.check_output(
            [python, "-B", script], cwd=root, env=env, input=json.dumps(facts).encode()
        )
    )


def measure(app, root, python=None, sqlite_python=None):
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        source = snapshot(root, APPS[app], dest)
        start = perf_counter()
        graph = build(dest)
        elapsed = perf_counter() - start
        kinds = graph.summary()["kinds"]
        routes = {k: n["name"] for k, n in graph.nodes.items() if n["kind"] == "route"}
        rows = page_records(graph, PAGES)
        counts = {
            "routes": len(routes),
            "paths": len({label.split(" ", 1)[1] for label in routes.values()}),
            "routes_with_test_candidates": sum(
                bool(graph.test_candidates.get(k)) for k in routes
            ),
            "plume_pages": kinds.get("page", 0),
            "templates": kinds.get("template", 0),
            "file_routes": len(rows),
            "with_sibling": sum(bool(r["sibling"]) for r in rows.values()),
            "distinct_siblings": len({s for r in rows.values() for s in r["sibling"]}),
            "with_layout": sum(bool(r["layouts"]) for r in rows.values()),
            "with_meta": sum(
                any(n == "meta" for n, _ in r["providers"]) for r in rows.values()
            ),
            "middleware": kinds.get("middleware", 0),
            "form_actions": kinds.get("form_action", 0),
        }
        result = {
            "source": source,
            "graph_ms": round(1000 * elapsed, 1),
            "consistency": graph.snapshot()["consistency"],
            "counts": counts,
            "gaps": len(graph.gaps),
            "diagnostics": dict(Counter(d["code"] for d in graph.diagnostics)),
        }
        findings = graph.findings
        plan = (
            graph.plan([f["id"] for f in findings])
            if findings
            else {"waves": [], "conflicts": []}
        )
        groups = {task: i for i, wave in enumerate(plan["waves"]) for task in wave}
        if len(groups) != len(findings) or any(
            groups[a] == groups[b]
            for a, b in (pair["tasks"] for pair in plan["conflicts"])
        ):
            raise ValueError("Review tasks missing or overlapping in a proposed group")
        result["review"] = dict(
            rules=dict(Counter(f["rule"] for f in findings)),
            findings=findings,
            groups=plan["waves"],
            conflicting_pairs=len(plan["conflicts"]),
            overlap=dict(
                Counter(
                    reason
                    for conflict in plan["conflicts"]
                    for reason in conflict
                    if reason != "tasks"
                )
            ),
        )
        if app == "furatena":
            counts.update(theme_metrics(graph))
            facts = catalog_facts(graph)
            docs = facts["documents"].values()
            counts.update(
                catalog_routes=len(facts["patterns"]),
                catalog_documents=len(docs),
                selected_documents=sum(bool(d["template"]) for d in docs),
                catalog_policies=sum(bool(d["minimum_roles"]) for d in docs),
                gated_documents=sum(len(d["subjects"]) == 4 for d in docs),
            )
            result["catalog"] = {
                "public_sources": sum(d["public_source"] is True for d in docs),
                "selection": dict(
                    Counter(
                        n["selection"]
                        for n in graph.nodes.values()
                        if n["kind"] == "document"
                    )
                ),
            }
        if rows:
            sizes = []
            counts["file_routes_with_fragments"] = 0
            for label in sorted(rows):
                brief = graph.report(label, brief=True)
                sizes.append(len(brief["files"]))
                counts["file_routes_with_fragments"] += bool(brief.get("fragments"))
            result["median_files_per_file_route"] = median(sizes)
            result["file_route_methods"] = dict(
                Counter(k.split(" ", 1)[0] for k in rows)
            )
        if app == "sunwell":
            facts = sunwell_facts(graph)
            counts.update(
                applications=len(facts["hosts"]),
                registrars=kinds.get("registrar", 0),
                custom_filters=len(facts["filters"]),
                include_pairs=len(facts["includes"]),
                response_sites=len(facts["response_sites"]),
                asset_files=len(
                    {n["file"] for n in graph.nodes.values() if n["kind"] == "asset"}
                ),
            )
            edges = Counter(
                r for items in graph.outgoing.values() for _, r, *_ in items
            )
            counts.update(
                include_sites=edges["includes"],
                fragment_links=edges["fragment"],
                asset_uses=edges["used_by"],
            )
            contexts = Counter(
                kind
                for key in routes
                for kind in {graph.nodes[k]["kind"] for k in graph._focus(key)[2]}
            )
            for kind in ("template", "middleware", "registrar", "table"):
                counts["routes_with_" + kind] = contexts[kind]
            db = database_facts(graph)
            access = list(db["routes"].values())
            counts.update(
                routes_with_sql=sum(bool(a["reads"] or a["writes"]) for a in access),
                routes_with_writes=sum(bool(a["writes"]) for a in access),
                read_pairs=sum(len(a["reads"]) for a in access),
                write_pairs=sum(len(a["writes"]) for a in access),
                table_names=len(db["tables"]),
                routes_reading_columns=sum(bool(a["read_columns"]) for a in access),
                routes_writing_columns=sum(bool(a["write_columns"]) for a in access),
                column_reads=sum(len(a["read_columns"]) for a in db["sites"].values()),
                column_writes=sum(
                    len(a["write_columns"]) for a in db["sites"].values()
                ),
                sites_with_columns=sum(
                    bool(a["read_columns"] or a["write_columns"])
                    for a in db["sites"].values()
                ),
                route_column_reads=sum(len(a["read_columns"]) for a in access),
                route_column_writes=sum(len(a["write_columns"]) for a in access),
                keyed_select_sites=sum(
                    bool(a["row_keys"]) and a["action"] == "select"
                    for a in db["sites"].values()
                ),
                keyed_write_sites=sum(
                    bool(a["row_keys"] and a["writes"]) for a in db["sites"].values()
                ),
                routes_with_all_writes_keyed=sum(a["fully_keyed"] for a in access),
                routes_with_keyed_reads=sum(a["keyed_reads"] for a in access),
                routes_with_keyed_writes=sum(a["keyed_writes"] for a in access),
                distinct_columns=kinds.get("sql_column", 0),
            )
            result["database"] = dict(
                Counter(
                    op.status
                    for group in graph.database_operations.values()
                    for op in group
                )
            )
            counts["resolved_sql_sites"] = result["database"].get("resolved", 0)
            result["incomplete_column_sites"] = sum(
                site["incomplete"] for site in db["sites"].values()
            )
            if sqlite_python:
                result["sqlite_verification"] = verify_sqlite(db, root, sqlite_python)
            if python is not None:
                result["verification"] = verify_sunwell(facts, root, python)
        elif python is not None and app == "furatena":
            result["verification"] = verify_theme(graph, root, python)
            result["catalog_verification"] = verify_catalog(facts, root, python)
        elif python is not None:
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            native = subprocess.check_output(
                [python, "-B", "-c", _NATIVE, PAGES], cwd=root, env=env
            )
            result["verification"] = compare(rows, json.loads(native))
        return result


def regressions(result, floors):
    for app, report in result.items():
        if app == "sunwell" and report.get("incomplete_column_sites"):
            yield "Sunwell has incomplete column evidence"
        for metric, minimum in floors[app]["minimum"].items():
            if (actual := report["counts"][metric]) < minimum:
                yield f"{app} {metric} fell to {actual} below {minimum}"
        for code, count in report["diagnostics"].items():
            if count > floors[app]["diagnostics"].get(code, 0):
                yield f"{app} {code} increased to {count}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=APPS, help="Run one application in isolation")
    for app in APPS:
        parser.add_argument("--" + app, type=Path, default=Path.cwd().parent / app)
    parser.add_argument(
        "--verify-elbysodic",
        type=Path,
        metavar="PYTHON",
        help="Trust Elbysodic and execute its page modules with this interpreter",
    )
    parser.add_argument(
        "--check", action="store_true", help="Enforce checked-in discovery floors"
    )
    parser.add_argument(
        "--verify-furatena",
        type=Path,
        metavar="PYTHON",
        help="Trust Furatena's config, catalog, request handlers and build.py",
    )
    parser.add_argument(
        "--verify-sunwell",
        type=Path,
        metavar="PYTHON",
        help="Trust Sunwell's app imports and compile HTML with its installed Kida",
    )
    parser.add_argument(
        "--verify-sunwell-sqlite",
        type=Path,
        metavar="PYTHON",
        help="Trust Sunwell's database setup and selected handlers in temporary state",
    )
    args = parser.parse_args()
    if args.verify_sunwell_sqlite and args.only not in (None, "sunwell"):
        parser.error("--verify-sunwell-sqlite requires the Sunwell benchmark")
    if args.verify_sunwell and args.only not in (None, "sunwell"):
        parser.error("--verify-sunwell requires the Sunwell benchmark")
    if args.verify_furatena and args.only not in (None, "furatena"):
        parser.error("--verify-furatena requires the Furatena benchmark")
    if args.verify_elbysodic and args.only not in (None, "elbysodic"):
        parser.error("--verify-elbysodic requires the Elbysodic benchmark")
    result = {}
    for app in (args.only,) if args.only else APPS:
        python = getattr(args, "verify_" + app, None)
        result[app] = measure(
            app,
            getattr(args, app).resolve(),
            python.absolute() if python else None,
            args.verify_sunwell_sqlite.absolute()
            if args.verify_sunwell_sqlite
            else None,
        )
    print(
        json.dumps(
            {
                "python": sys.version.split()[0],
                "gil": sys._is_gil_enabled(),
                "apps": result,
            },
            indent=2,
            sort_keys=True,
        )
    )
    errors = []
    if args.check:
        floors = json.loads(Path(__file__).with_suffix(".json").read_text())
        errors.extend(regressions(result, floors))
    if result.get("sunwell", {}).get("verification", {}).get("different"):
        errors.append(
            "Sunwell differs from native registration, template dependencies or response sites"
        )
    verification = result.get("sunwell", {}).get("sqlite_verification")
    if verification and (
        result["sunwell"]["incomplete_column_sites"]
        or verification["primary_differences"]
        or verification["rows"]["differences"]
        or verification["rows"]["unresolved"]
        or verification["rows"]["requests"] < 21
        or verification["rows"]["changes"] < 9
        or verification["rows"]["routes"] < 6
        or verification["unknown_tables"]
        or verification["handlers"]["different"]
        or verification["statements"]["different"]
        or verification["statements"]["column_differences"]
        or verification["statements"]["unchecked"]
        or verification["statements"]["skipped"]
        or not verification["statements"]["checked"]
    ):
        errors.append("Sunwell database dependencies differ from the SQLite reference")
    check = result.get("elbysodic", {}).get("verification")
    if check and (check["missing"] or check["extra"] or check["different"]):
        errors.append("Elbysodic differs from Chirp page discovery")
    if result.get("furatena", {}).get("verification", {}).get("different"):
        errors.append("Furatena differs from native theme resolution or compilation")
    if result.get("furatena", {}).get("catalog_verification", {}).get("mismatches"):
        errors.append("Furatena differs from native catalog or access decisions")
    if errors:
        raise SystemExit("\n".join(errors))


if __name__ == "__main__":
    main()

"""Source-backed review candidates. Never import a project or persist expression text."""

import ast
import re
from collections import defaultdict
from hashlib import sha256

from plume._graph_python import _FUNCTION
from plume.graph import _reach

_RULES = {
    "duplicate-key": (
        "bug",
        "A literal dictionary key occurs twice. Check which value the caller intended to keep.",
    ),
    "form-method": (
        "risk",
        "A form targets a local path registered under a different method. Check the mount and HTTP method.",
    ),
    "read-lock": (
        "risk",
        "A GET path can reserve a SQLite writer in a constructor. Test with a concurrent writer and consider moving initialization to startup.",
    ),
    "repeat-normalization": (
        "redundant-work",
        "The same string operation appears in the filter and result. Compute it once if the input is a plain string.",
    ),
    "repeat-write": (
        "redundant-work",
        "This keyed assignment can match an unchanged value. Measure repeat requests and preserve missing-row and rowcount semantics.",
    ),
    "duplicate-body": (
        "refactor",
        "Function bodies match. Check bindings, access rules and tests before extracting a shared helper.",
    ),
}


def _routes(graph, nodes):
    return sorted(
        k for k in _reach(nodes, graph.forward) if graph.nodes[k]["kind"] == "route"
    )


def _add(graph, rule, evidence, routes=None):
    sites = sorted(set(evidence))
    nodes = {k for k, _, _ in sites}
    if routes is None:
        routes = _routes(graph, nodes)
    kind, message = _RULES[rule]
    digest = sha256(repr((rule, sites)).encode()).hexdigest()[:16]
    graph.findings.append(
        dict(
            id=f"{rule}-{digest}",
            rule=rule,
            category=kind,
            basis="static",
            message=message,
            routes=routes,
            sites=[dict(node=k, file=file, line=line) for k, file, line in sites],
            symbols=sorted({graph.nodes[k]["name"] for k in nodes}),
        )
    )


def _walk(body):
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (*_FUNCTION, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _definitions(tree):
    # Skip expressions. Only visit declarations and the blocks containing them.
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, _FUNCTION):
            yield node
        for attr in ("body", "orelse", "handlers", "finalbody", "cases"):
            block = getattr(node, attr, None)
            if isinstance(block, list):
                stack.extend(block)


def _strip(expr):
    if (
        isinstance(expr, ast.Call)
        and not expr.args
        and not expr.keywords
        and isinstance(expr.func, ast.Attribute)
        and isinstance(expr.func.value, ast.Name)
        and expr.func.attr in {"strip", "casefold", "lower", "upper"}
    ):
        return expr.func.value.id, expr.func.attr
    return None


def _repeated(node):
    if isinstance(node, ast.IfExp):
        return _strip(node.test) and _strip(node.test) == _strip(node.body)
    if (
        isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp))
        and len(node.generators) == 1
    ):
        filters = node.generators[0].ifs
        return (
            len(filters) == 1
            and _strip(node.elt)
            and _strip(node.elt) == _strip(filters[0])
        )
    return False


def _assignment(call, op):
    # Require a literal direct assignment. Arithmetic, conditional SETs and
    # broad updates aren't evidence of redundant work.
    if not op.row_keys or not op.writes or not call.args:
        return False
    expr = call.args[0]
    if not isinstance(expr, ast.Constant) or not isinstance(expr.value, str):
        return False
    text = " ".join(expr.value.lower().split()).rstrip(";")
    if op.action == "update":
        return bool(
            re.fullmatch(r"update \w+ set \w+\s*=\s*\? where \w+\s*=\s*\?", text)
        )
    if op.action == "insert" and " do update set " in text:
        clause = text.partition(" do update set ")[2]
        return all(
            re.fullmatch(r"(\w+)\s*=\s*excluded\.\1", term.strip())
            for term in clause.split(",")
        )
    return False


def _lock_sites(trees):
    locks = {}
    for rel, tree in trees.items():
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if isinstance(fn, _FUNCTION) and fn.name == "__init__":
                    for call in _walk(fn.body):
                        if (
                            isinstance(call, ast.Call)
                            and isinstance(call.func, ast.Attribute)
                            and call.func.attr == "execute"
                            and call.args
                            and isinstance(call.args[0], ast.Constant)
                            and isinstance(call.args[0].value, str)
                            and call.args[0].value.strip().upper().rstrip(";")
                            in {"BEGIN IMMEDIATE", "BEGIN EXCLUSIVE"}
                        ):
                            locks[rel, cls.name] = call.lineno
    return locks


def python(graph, trees):
    from plume._graph_store import _aliases

    selected = defaultdict(lambda: defaultdict(list))
    for key, node in graph.nodes.items():
        if node["kind"] in {
            "handler",
            "helper",
            "form_action",
            "provider",
            "middleware",
            "filter",
        } and node.get("line"):
            selected[node.get("file")][node["line"]].append(key)
    groups = defaultdict(list)
    locks = _lock_sites(trees)
    calls = defaultdict(list)
    for rel, locations in selected.items():
        if rel not in trees:
            continue
        tree = trees[rel]
        aliases = _aliases(rel, tree, trees) if locks else {}
        for fn in _definitions(tree):
            if fn.lineno not in locations:
                continue
            keys = sorted(locations[fn.lineno])
            key = keys[0]
            ops = {
                op.line: op for k in keys for op in graph.database_operations.get(k, ())
            }
            shadowed = {
                p.arg
                for p in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
            }
            body = (
                fn.body[1:]
                if ast.get_docstring(fn, clean=False) is not None
                else fn.body
            )
            size = 0
            local_calls = []
            for node in _walk(body):
                size += 1
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    shadowed.add(node.id)
                if isinstance(node, ast.Dict):
                    seen = {}
                    for entry in node.keys:
                        if not isinstance(entry, ast.Constant):
                            continue
                        if entry.value in seen:
                            _add(
                                graph,
                                "duplicate-key",
                                [
                                    (key, rel, seen[entry.value]),
                                    (key, rel, entry.lineno),
                                ],
                            )
                        seen[entry.value] = entry.lineno
                elif isinstance(node, ast.Call):
                    if (op := ops.get(node.lineno)) and _assignment(node, op):
                        _add(graph, "repeat-write", [(key, rel, node.lineno)])
                    if isinstance(node.func, ast.Name) and node.func.id not in shadowed:
                        target = aliases.get(node.func.id, (rel, node.func.id))
                        if target in locks:
                            local_calls.append((node.func.id, target, node.lineno))
                elif _repeated(node):
                    _add(graph, "repeat-normalization", [(key, rel, node.lineno)])
            for name, target, line in local_calls:
                if name not in shadowed:
                    calls[target].append((key, rel, line))
            if 20 <= size <= 600:
                groups[size, type(fn), tuple(map(type, body))].append(
                    (key, rel, fn, body)
                )
    for group in groups.values():
        if len(group) < 2:
            continue
        matches = defaultdict(list)
        for k, rel, fn, body in group:
            fingerprint = sha256(
                ast.dump(ast.Module(body=body, type_ignores=[])).encode()
            ).digest()
            matches[fingerprint].append((k, rel, fn.lineno))
        for sites in matches.values():
            if len(sites) > 1:
                _add(graph, "duplicate-body", sites)
    for target, sites in calls.items():
        reachable = []
        routes = set()
        for site in sites:
            gets = {
                r
                for r in _routes(graph, [site[0]])
                if graph.nodes[r]["name"].startswith("GET ")
            }
            if gets:
                reachable.append(site)
                routes.update(gets)
        if routes:
            # Keep the constructor location separate from its calling helpers.
            rel, cls = target
            source = graph.node(
                "constructor", cls, scope=rel, file=rel, line=locks[target]
            )
            for caller, _, line in reachable:
                graph.edge(source, "constructed_by", caller, line, "inferred")
            _add(
                graph,
                "read-lock",
                [(source, rel, locks[target]), *reachable],
                sorted(routes),
            )


def finish(graph):
    # Check after all mounted routes are registered. Ignore navigation links
    # and dynamic or external URLs for which a local method cannot be proven.
    for owner, line in sorted(graph._method_mismatches):
        routes = set(_routes(graph, [owner])) | graph._method_mismatches[owner, line]
        _add(
            graph,
            "form-method",
            [(owner, graph.nodes[owner].get("file", ""), line)],
            sorted(routes),
        )
    graph._method_mismatches.clear()
    # A single line may contain multiple instances of the same pattern.
    unique = {f["id"]: f for f in graph.findings}
    graph.findings = sorted(
        unique.values(), key=lambda f: (f["category"], f["rule"], f["id"])
    )
    for finding in graph.findings:
        finding["tests"] = sorted(
            {
                t
                for route in finding["routes"]
                for t in graph.test_candidates.get(route, ())
            }
        )

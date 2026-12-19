"""Selective observation batches. Only the source adapter is Python-specific."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from hashlib import sha256
import json


@dataclass(frozen=True)
class Inputs:
    """Opaque versions from a trusted dependency adapter, independent of language."""

    shared: str
    routes: dict[str, str]
    complete: bool = True


@dataclass(frozen=True)
class Observed:
    """Immutable saved payloads keep failed or mutated observations out of prior results."""

    records: tuple[tuple[str, tuple, str], ...]
    ran: tuple[str, ...]
    reason: str
    complete: bool

    def facts(self):
        result = {}
        for name, _, encoded in self.records:
            for route, fields in json.loads(encoded).items():
                target = result.setdefault(route, {})
                if target.keys() & fields.keys():
                    raise ValueError(f"Overlapping evidence from {name} for {route}")
                target.update(fields)
        return result


def observe(inputs, groups, run, *, version, previous=None):
    """Call run once with just the stale groups. Each result replaces a whole group.

    groups maps probe names to every route their scenario exercises or depends on.
    Bump version for a new fixture, probe, runtime, environment or external input.
    Empty dependencies are only for probes governed entirely by shared inputs.
    """
    if not isinstance(version, str) or not version.strip():
        raise ValueError("Supply a probe and environment version")
    if (
        not isinstance(inputs.shared, str)
        or not inputs.shared
        or any(
            not isinstance(s, str) or not s
            for pair in inputs.routes.items()
            for s in pair
        )
    ):
        raise ValueError("Dependency versions and route names must be nonempty strings")
    if not groups or not all(isinstance(k, str) and k for k in groups):
        raise ValueError("Supply named observation groups")
    keys = {}
    scope = (version, inputs.shared, tuple(sorted(inputs.routes)))
    for name, deps in groups.items():
        if (
            isinstance(deps, str)
            or not isinstance(deps, (set, tuple, list, frozenset))
            or not all(isinstance(d, str) for d in deps)
        ):
            raise ValueError(f"Expected route dependencies for {name}")
        if set(deps) - inputs.routes.keys():
            raise ValueError(f"Unknown route dependency in {name}")
        keys[name] = (scope, tuple((r, inputs.routes[r]) for r in sorted(set(deps))))
    old = {}
    reason = "changed inputs"
    if not inputs.complete or (previous is not None and not previous.complete):
        reason = "incomplete coverage"
    elif previous is None:
        reason = "cold"
    else:
        old = {name: (key, payload) for name, key, payload in previous.records}
    selected = tuple(sorted(k for k in keys if k not in old or old[k][0] != keys[k]))
    fresh = run(selected) if selected else {}
    if not isinstance(fresh, dict) or set(fresh) != set(selected):
        raise ValueError("Incomplete or extra observation groups")
    records = []
    for name, key in sorted(keys.items()):
        if name in fresh:
            batch = fresh[name]
            if not isinstance(batch, dict) or not batch:
                raise ValueError(f"Empty observation batch for {name}")
            for route, values in batch.items():
                if (
                    route not in inputs.routes
                    or not isinstance(values, dict)
                    or not values
                    or not all(isinstance(k, str) for k in values)
                ):
                    raise ValueError(f"Invalid route observations in {name}")
            payload = json.dumps(batch, sort_keys=True, allow_nan=False)
        else:
            payload = old[name][1]
        records.append((name, key, payload))
    result = Observed(
        tuple(records), selected, reason if selected else "unchanged", inputs.complete
    )
    result.facts()
    return result


def _partition(raw, handlers):
    """Split direct route bodies from module declarations. Ambiguity stays global."""
    lines = raw.splitlines(keepends=True)
    local = {}
    try:
        tree = ast.parse(raw)
    except ValueError, SyntaxError, RecursionError:
        return raw, local
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        route = handlers.get((node.lineno, node.name))
        if not route:
            continue
        start = node.body[0].lineno - 1
        stop = node.end_lineno
        if start < node.lineno or any(
            isinstance(n, (ast.Global, ast.Nonlocal)) for n in ast.walk(node)
        ):
            return raw, {}
        if any(a < stop and b > start for a, b, _ in spans) or route in local:
            return raw, {}
        spans.append((start, stop, route))
        local[route] = b"".join(lines[start:stop])
    for a, b, r in sorted(spans, reverse=True):
        lines[a:b] = [b"\x00" + r.encode() + b"\x00"]
    return b"".join(lines), local


def _script_partition(graph, raw, nodes):
    # TypeScript offsets count UTF-16 code units, including for UTF-8 input.
    from plume.graph import _reach

    spans = []
    checksum = sha256(raw).hexdigest()
    for node in nodes:
        if node not in graph._script_spans:
            continue
        start, stop, expected = graph._script_spans[node]
        if checksum != expected:
            return raw, {}
        meta = graph.nodes[node]
        view = meta.get("framework") == "next" and meta["kind"] in {
            "layout",
            "component",
        }
        destinations = _reach([node], graph.forward) if view else graph.forward[node]
        routes = sorted(
            graph.nodes[k]["name"]
            for k in destinations
            if graph.nodes[k]["kind"] == "route"
        )
        if not routes or (len(routes) != 1 and not view):
            return raw, {}
        spans.append((start * 2, stop * 2, routes))
    if not spans:
        return raw, {}
    encoded = raw.decode("utf-8").encode("utf-16-le")
    parts = {}
    shared = bytearray()
    cursor = 0
    for start, stop, routes in sorted(spans):
        if (
            start < cursor
            or not start < stop <= len(encoded)
            or any(route in parts for route in routes)
        ):
            return raw, {}
        shared.extend(encoded[cursor:start])
        shared.extend(b"\xff\xff" + json.dumps(routes).encode() + b"\xff\xff")
        for route in routes:
            parts[route] = encoded[start:stop]
        cursor = stop
    shared.extend(encoded[cursor:])
    return bytes(shared), parts


def graph_inputs(graph, sources, *, isolated_handlers=False):
    """Adapt a complete relative-path -> bytes inventory captured with this graph.

    Unowned source and module state affect every probe. Only opt into handler
    isolation when handlers cannot call each other or affect app initialization.
    """
    from plume.graph import _reach

    by_route = {n["name"]: {} for n in graph.nodes.values() if n["kind"] == "route"}
    complete = not graph.gaps and not graph.diagnostics and bool(sources)
    shared = {}
    by_file = {}
    for key, node in graph.nodes.items():
        if file := node.get("file"):
            by_file.setdefault(file, []).append(key)
            if file not in sources and node["kind"] in {
                "template",
                "handler",
                "page",
                "asset",
                "application",
                "module",
                "component",
                "layout",
            }:
                complete = False

    def digest(raw):
        return sha256(raw).hexdigest()

    for path, raw in sources.items():
        if not isinstance(path, str) or not isinstance(raw, bytes):
            raise ValueError("Expected a relative-path to bytes snapshot")
        nodes = by_file.get(path, [])
        if isolated_handlers and any(k in graph._script_spans for k in nodes):
            raw, parts = _script_partition(graph, raw, nodes)
            for route, body in parts.items():
                by_route[route][path] = digest(body)
        elif path.endswith(".py") and isolated_handlers:
            handlers = {}
            for key in nodes:
                node = graph.nodes[key]
                if node["kind"] == "handler":
                    downstream = graph.forward.get(key, ())
                    endpoints = [
                        graph.nodes[x]["name"]
                        for x in downstream
                        if graph.nodes[x]["kind"] == "route"
                    ]
                    if len(endpoints) == 1:
                        handlers[node.get("line"), node["name"]] = endpoints[0]
            if handlers:
                raw, parts = _partition(raw, handlers)
                for route, body in parts.items():
                    by_route[route][path] = digest(body)
        elif (
            any(
                graph.nodes[k]["kind"] in {"template", "page", "asset", "layout"}
                for k in nodes
            )
            and not path.endswith(".py")
            and not any(graph.nodes[k].get("framework") == "next" for k in nodes)
        ):
            affected = [
                graph.nodes[k]["name"]
                for k in _reach(nodes, graph.forward)
                if graph.nodes[k]["kind"] == "route"
            ]
            if affected:
                for route in affected:
                    by_route[route][path] = digest(raw)
                continue
        shared[path] = digest(raw)

    def fingerprint(parts):
        return digest(json.dumps(parts, sort_keys=True).encode())

    return Inputs(
        fingerprint(shared), {r: fingerprint(v) for r, v in by_route.items()}, complete
    )

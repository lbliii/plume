"""Next App Router conventions and JSX evidence from the syntax front end."""

from pathlib import PurePosixPath
import re

_ENTRY = re.compile(r"^(?:src/)?app/(?:.*/)?(page|layout|route)\.[jt]sx?$")
_METHODS = {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}


def candidate(name):
    return _ENTRY.fullmatch(name)


def _url(parts):
    segments = []
    for part in parts:
        if re.fullmatch(r"\([^()]+\)", part):
            continue
        if match := re.fullmatch(r"\[([\w-]+)\]", part):
            segments.append("{" + match[1] + "}")
        elif re.fullmatch(r"[\w.-]+", part):
            segments.append(part)
        else:
            return None
    return "/" + "/".join(segments)


def discover(
    graph, rows, defs, exports, binding, trace, hashes, problem, assets, actions
):
    """Register endpoints first, so JSX references resolve independently of file order."""
    entries = [(PurePosixPath(name), m[1]) for name in rows if (m := candidate(name))]
    if not entries:
        return
    roots = {
        PurePosixPath("src/app" if p.parts[0] == "src" else "app") for p, _ in entries
    }
    if len(roots) > 1:
        problem("src/app", "both app and src/app detected, using app")
    root = min(roots, key=lambda p: len(p.parts))
    layouts = {}
    endpoints = []
    for path, kind in entries:
        if root not in path.parents:
            continue
        rel = path.as_posix()
        parts = path.parent.relative_to(root).parts
        if any(part.startswith("_") for part in parts):
            continue
        url = _url(parts)
        if url is None:
            problem(rel, "unsupported Next route segment")
            continue
        if kind == "layout":
            if path.parent in layouts:
                problem(rel, "duplicate Next layout")
            layouts[path.parent] = rel
            continue
        methods = (
            sorted(_METHODS.intersection(k for k, _ in rows[rel].get("exports", ())))
            if kind == "route"
            else ["GET"]
        )
        if not methods:
            problem(rel, "no supported HTTP method export")
        for method in methods:
            if "route:" + method + " " + url in graph.nodes:
                problem(rel, "duplicate Next route")
            route = graph.endpoint(method, url)
            export = method if kind == "route" else "default"
            name = exports.get((rel, export))
            if not name or binding(rel, name) not in defs:
                graph.gap(route, "unresolved Next export in " + rel)
                continue
            site = binding(rel, name)
            file, fn = site
            body = defs[site]
            handler = graph.node(
                "handler",
                fn,
                scope=file,
                file=file,
                line=body["line"],
                framework="next",
                entry=rel,
            )
            graph.edge(handler, "handles", route, body["line"], "inferred")
            graph.edge(
                graph.node("module", rel, file=rel),
                "declares",
                handler,
                evidence="inferred",
            )
            graph._script_spans[handler] = (body["start"], body["end"], hashes[file])
            endpoints.append((path, kind, site, handler))

    visited = set()

    def link(owner, tag, method, target, line, spread):
        if not method or not target or spread:
            graph.gap(owner, f"dynamic JSX {tag} at line {line}")
            return
        path = target.split("?", 1)[0].split("#", 1)[0]
        if not path or path.startswith("//") or re.match(r"^[a-zA-Z][\w+.-]*:", path):
            return
        if not path.startswith("/") or any(
            "{" in part and part != "{}" for part in path.split("/")
        ):
            graph.gap(owner, f"unsupported JSX path at line {line}")
            return
        path = path.rstrip("/") or "/"
        candidates = graph.targets(method.upper(), path)
        # A substitution might also name a literal sibling (e.g. /posts/new).
        # A single matching parameter pattern cannot establish the destination.
        if "{}" in path:
            parts = path.split("/")
            for pattern, route in graph.paths.get((method.upper(), len(parts)), ()):
                if all(
                    value == "{}" or expected == value or expected.startswith("{")
                    for value, expected in zip(parts, pattern.split("/"), strict=True)
                ):
                    if route not in candidates:
                        graph.gap(owner, f"ambiguous JSX substitution at line {line}")
                        return
        if len(candidates) != 1:
            graph.gap(owner, f"unresolved or ambiguous JSX target at line {line}")
            return
        graph.edge(
            owner,
            "submits_to" if tag == "form" else "links_to",
            next(iter(candidates)),
            line,
            "inferred",
            reference=True,
        )

    def view(site, kind):
        file, fn = site
        body = defs[site]
        node = graph.node(
            kind,
            fn,
            scope=file,
            file=file,
            line=body["line"],
            framework="next",
            client_boundary=rows[file]["client"],
        )
        if node in visited:
            return node
        visited.add(node)
        graph.edge(
            graph.node("module", file, file=file), "declares", node, evidence="inferred"
        )
        if kind != "page":
            graph._script_spans[node] = (body["start"], body["end"], hashes[file])
            trace(site, node, set())
        links = {
            alias
            for alias, spec, key in rows[file]["imports"]
            if spec == "next/link" and key == "default"
        }
        external = {
            alias: spec
            for alias, spec, _ in rows[file]["imports"]
            if spec and not spec.startswith((".", "@/", "~/"))
        }
        for tag, method, target, line, spread, action, props, controls in body["jsx"]:
            if tag == "form" and action and not spread:
                actions.forms.append((file, node, action, line, controls))
                continue
            if tag in {"a", "form"} or tag in links:
                link(node, tag, method, target, line, spread)
            elif tag in {"link", "img"}:
                asset = "public" + (target or "").split("?", 1)[0]
                if asset in assets:
                    graph.edge(
                        graph.node("asset", asset[6:], file=asset),
                        "used_by",
                        node,
                        line,
                        "inferred",
                    )
            elif (child := binding(file, tag)) in defs:
                part = view(child, "component")
                graph.edge(part, "renders", node, line, "inferred")
                actions.callers[part].append((node, dict(props)))
            elif package := external.get(tag.split(".")[0]):
                graph.edge(
                    graph.node(
                        "external_component", tag, scope=package, package=package
                    ),
                    "renders",
                    node,
                    line,
                    "inferred",
                )
            else:
                graph.gap(node, f"unresolved JSX component at line {line}")
        return node

    for path, kind, site, handler in endpoints:
        trace(site, handler, set())
        if kind == "page":
            page = view(site, "page")
            graph.edge(page, "renders", handler, defs[site]["line"], "inferred")
            for parent in path.parents:
                if layout := layouts.get(parent):
                    name = exports.get((layout, "default"))
                    if not name or (wrapper := binding(layout, name)) not in defs:
                        graph.gap(page, "unresolved Next layout in " + layout)
                    else:
                        graph.edge(
                            view(wrapper, "layout"),
                            "wraps",
                            page,
                            defs[wrapper]["line"],
                            "inferred",
                        )
    actions.finish(trace)

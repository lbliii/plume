"""Source-only counterpart of Chirp's mount_pages discovery. Never load page modules."""

import ast
import re
from collections import defaultdict
from pathlib import PurePosixPath

from plume._graph_python import _FUNCTION, _arg, _literal, _name, _relative_path

_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_PARAM = re.compile(r"\{(\w+)(?::\w+)?\}")


def _assignments(body):
    for stmt in body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target = stmt.targets[0]
        elif isinstance(stmt, ast.AnnAssign):
            target = stmt.target
        else:
            continue
        if isinstance(target, ast.Name):
            yield target.id, stmt.value


def sibling_constants(rel, source, sources):
    """An action can reuse literal template and block names from its sibling page."""
    page = PurePosixPath(rel).with_name("page.py")
    if str(page) not in sources or str(page) == rel:
        return {}
    values = dict(_assignments(sources[str(page)].body))
    constants = {}
    for stmt in source.body:
        if not isinstance(stmt, ast.ImportFrom) or not stmt.module:
            continue
        if stmt.level:
            if stmt.level != 1 or stmt.module != "page":
                continue
        elif not ("/" + str(page)).endswith(
            "/" + stmt.module.replace(".", "/") + ".py"
        ):
            continue
        for alias in stmt.names:
            if alias.name.isupper() and (value := _literal(values.get(alias.name))):
                constants[alias.asname or alias.name] = value
    return constants


def _middleware(graph, owner, rel, receiver, calls):
    """Expose registrations as review context, never as proof of access."""
    if not isinstance(receiver, ast.Name):
        return
    for call in calls:
        target = call.func.value
        if (
            call.func.attr != "add_middleware"
            or not isinstance(target, ast.Name)
            or target.id != receiver.id
        ):
            continue
        arg = _arg(call, 0, "middleware")
        if not isinstance(arg, ast.Call) or not (name := _name(arg.func)):
            graph.gap(owner, f"dynamic middleware at line {call.lineno}")
            continue
        node = graph.node(
            "middleware", name, scope=f"{rel}:{call.lineno}", file=rel, line=call.lineno
        )
        graph.edge(node, "wraps", owner, evidence="inferred")


def mounts(graph, sources, names):
    """Resolve mount arguments from literals or local Path expressions, never the filesystem."""
    roots = {}
    for rel, source in sources.items():
        parents = {
            node: parent
            for parent in ast.walk(source)
            for node in ast.iter_child_nodes(parent)
        }
        scopes = defaultdict(list)
        for call in parents:
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr in {"mount_pages", "add_middleware"}
            ):
                continue
            scope = parents[call]
            while not isinstance(scope, (*_FUNCTION, ast.Module)):
                scope = parents[scope]
            scopes[scope].append(call)
        for scope, calls in scopes.items():
            for call in calls:
                if call.func.attr != "mount_pages":
                    continue
                owner = graph.node(
                    "mount",
                    "mount_pages",
                    scope=f"{rel}:{call.lineno}",
                    file=rel,
                    line=call.lineno,
                )
                _middleware(graph, owner, rel, call.func.value, calls)
                root = _mount_root(source, scope, call, PurePosixPath(rel).parent)
                if (
                    not root
                    or root.is_absolute()
                    or ".." in root.parts
                    or not root.parts
                    or not any(n.startswith(str(root) + "/") for n in names)
                ):
                    graph.gap(
                        owner,
                        "page directory is dynamic or outside the project inventory",
                    )
                    continue
                if root in roots:
                    graph.gap(owner, "repeated page mount needs host review")
                    continue
                roots[root] = owner
    return roots


def _mount_root(source, scope, call, folder):
    paths = {}
    for block in (source, scope) if scope is not source else (source,):
        for name, value in _assignments(block.body):
            if value and (block is not scope or value.lineno < call.lineno):
                paths[name] = _relative_path(value, paths, folder)
    arg = _arg(call, 0, "pages_dir")
    if (arg is None and not call.keywords) or (
        isinstance(arg, ast.Constant) and arg.value is None
    ):
        return PurePosixPath("pages")
    return _relative_path(arg, paths, folder)


def _functions(source):
    return {fn.name: fn for fn in source.body if isinstance(fn, _FUNCTION)}


def _url(parts):
    path = "/" + "/".join(parts)
    name = ".".join(m[1] if (m := _PARAM.fullmatch(p)) else p for p in parts) or "index"
    return path, name


def _actions(graph, file, source, pending):
    aliases = {"action"}
    for stmt in source.body:
        if isinstance(stmt, ast.ImportFrom):
            aliases.update(
                a.asname for a in stmt.names if a.name == "action" and a.asname
            )
    for name, fn in _functions(source).items():
        if name.startswith("_"):
            continue
        for deco in fn.decorator_list:
            if not isinstance(deco, ast.Call) or _name(deco.func) not in aliases:
                continue
            label = _literal(_arg(deco, 0, "name"))
            if not label or not re.fullmatch(r"[\w.:-]+", label):
                graph.gap(graph.node("file", file, file=file), "dynamic form action")
                continue
            key = graph.node(
                "form_action",
                label,
                scope=file,
                file=file,
                line=fn.lineno,
                function=name,
            )
            pending[file].append((key, fn))
            yield key


def _providers(graph, root, directory, sources, files, pending):
    """Only layout and context cascade. All other providers belong to this directory."""
    for level in (*reversed(directory.parents), directory):
        if not level.is_relative_to(root):
            continue
        layout = str(level / "_layout.html")
        if layout in files:
            yield graph.node("template", layout, file=layout), "wraps"
        sidecars = ["context"]
        if level == directory:
            sidecars.extend(("meta", "viewmodel"))
        for kind in sidecars:
            file = str(level / f"_{kind}.py")
            if file not in sources:
                continue
            source = sources[file]
            fn = _functions(source).get(kind)
            constant = (
                dict(_assignments(source.body)).get("META") if kind == "meta" else None
            )
            if constant is None and fn is None:
                graph.gap(graph.node("file", file, file=file), "provider unresolved")
                continue
            node = graph.node(
                "provider", kind, scope=file, file=file, line=(constant or fn).lineno
            )
            if constant is None:
                pending[file].append((node, fn))
            if kind == "meta":
                if constant is None:
                    graph.gap(
                        node, "request-time metadata and permission require review"
                    )
                elif (
                    isinstance(constant, ast.Call)
                    and any(kw.arg == "auth" for kw in constant.keywords)
                    or isinstance(constant, ast.Dict)
                    and any(_literal(k) == "auth" for k in constant.keys)
                ):
                    policy = graph.node(
                        "policy", "auth", scope=file, file=file, line=constant.lineno
                    )
                    graph.edge(policy, "declared_on", node, evidence="inferred")
                    graph.gap(policy, "authorization depends on the request")
            yield node, "provides"


def discover(graph, root, mount, sources, files):
    """Return Python entry points for the ordinary call and response tracer."""
    pending = defaultdict(list)
    providers = {}
    actions = {}
    for file, source in sorted(sources.items()):
        path = PurePosixPath(file)
        if not path.is_relative_to(root):
            continue
        local = path.relative_to(root)
        if any(part.startswith(("_", ".")) for part in local.parts):
            continue
        parts = local.parent.parts
        url, name = _url(parts if path.stem == "page" else (*parts, path.stem))
        override = _literal(dict(_assignments(source.body)).get("name"))
        if override and re.fullmatch(r"[\w.:-]+", override):
            name = override
        functions = _functions(source)
        handlers = {n: fn for n, fn in functions.items() if n in _METHODS}
        if not handlers and "handler" in functions:
            handlers["get"] = functions["handler"]
        if not handlers:
            graph.gap(graph.node("file", file, file=file), "no static HTTP handler")
            continue
        directory = path.parent
        sibling = str(path.with_suffix(".html"))
        kind = (
            "action"
            if sibling not in files
            else (
                "detail" if any(re.fullmatch(r"\{\w+\}", p) for p in parts) else "page"
            )
        )
        if directory not in providers:
            providers[directory] = list(
                _providers(graph, root, directory, sources, files, pending)
            )
        for method, fn in handlers.items():
            endpoint = graph.endpoint(method.upper(), url, name)
            graph.symbols[name].add(endpoint)
            if graph.reverse[endpoint]:
                graph.gap(endpoint, "multiple possible declarations for route")
            graph.nodes[endpoint].update(
                route_name=name, route_kind=kind, discovery="mount_pages"
            )
            handler = graph.node(
                "handler", fn.name, scope=file, file=file, line=fn.lineno
            )
            pending[file].append((handler, fn))
            graph.edge(handler, "handles", endpoint, evidence="inferred")
            graph.edge(mount, "mounts", handler, evidence="inferred")
            if sibling in files:
                graph.edge(
                    graph.node("template", sibling, file=sibling),
                    "sibling",
                    handler,
                    evidence="inferred",
                )
            for provider, relation in providers[directory]:
                graph.edge(provider, relation, handler, evidence="inferred")
            action_file = str(directory / "_actions.py")
            if method == "post" and action_file in sources:
                if action_file not in actions:
                    actions[action_file] = list(
                        _actions(graph, action_file, sources[action_file], pending)
                    )
                for action in actions[action_file]:
                    graph.edge(
                        action, "dispatches_on_post", handler, evidence="inferred"
                    )
    return pending

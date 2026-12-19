"""Bind explicit Chirp application roots and direct registrar calls from source."""

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from plume._graph_python import (
    _FUNCTION,
    _RESPONSES,
    _arg,
    _calls,
    _kw,
    _literal,
    _name,
    _relative_path,
)


def _imports(rel, source, sources):
    """Only follow unambiguous local from-imports, never Python's import path."""
    for stmt in source.body:
        if not isinstance(stmt, ast.ImportFrom) or not stmt.module:
            continue
        suffix = stmt.module.replace(".", "/") + ".py"
        if stmt.level:
            parents = PurePosixPath(rel).parents
            if stmt.level > len(parents):
                continue
            target = str(parents[stmt.level - 1] / suffix)
        else:
            candidates = [p for p in (suffix, "src/" + suffix) if p in sources]
            if len(candidates) != 1:
                continue
            target = candidates[0]
        if target in sources:
            for item in stmt.names:
                yield item.asname or item.name, (target, item.name)


def _paths(body, folder, initial=None):
    paths = dict(initial or {})
    for stmt in body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            paths[stmt.targets[0].id] = _relative_path(stmt.value, paths, folder)
    return paths


@dataclass
class Binding:
    application: str
    scope: str
    owner: str
    resolve: object
    paths: dict
    outer: object = None
    injected: dict = field(default_factory=dict)


@dataclass
class Module:
    bound: dict = field(default_factory=dict)
    handlers: dict = field(default_factory=dict)
    constants: dict = field(default_factory=dict)
    render_helpers: dict = field(default_factory=dict)
    hosts: dict = field(default_factory=dict)


def _hosts(sources):
    for rel, source in sources.items():
        if not any(
            isinstance(stmt, ast.ImportFrom) and stmt.module == "chirp"
            for stmt in source.body
        ):
            continue
        for stmt in source.body:
            if not (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and isinstance(stmt.value, ast.Call)
                and _name(stmt.value.func) == "App"
            ):
                continue
            config = _arg(stmt.value, 0, "config")
            if not isinstance(config, ast.Call) or _name(config.func) != "AppConfig":
                continue
            expr = _kw(config, "template_dir")
            if expr is None:
                continue
            folder = PurePosixPath(rel).parent
            paths = _paths(source.body, folder)
            directory = _relative_path(expr, paths, folder)
            if (
                directory
                and not directory.is_absolute()
                and ".." not in directory.parts
                and directory.parts
            ):
                yield rel, stmt.targets[0].id, stmt.lineno, paths, directory
            else:
                yield rel, stmt.targets[0].id, stmt.lineno, paths, None


def _filter(graph, call, receiver, scope, rel):
    inner = call.func
    if (
        isinstance(inner, ast.Call)
        and isinstance(inner.func, ast.Attribute)
        and inner.func.attr == "template_filter"
        and _name(inner.func.value) == receiver
        and (name := _literal(_arg(inner, 0)))
        and (provider := _name(_arg(call, 0)))
    ):
        graph.node(
            "filter", name, scope=scope, file=rel, line=call.lineno, provider=provider
        )


def discover(graph, sources, names, mounted, templates):
    hosts = list(_hosts(sources))
    modules = defaultdict(Module)
    if not hosts:
        return modules
    roots = {None: lambda name: None}
    for rel, receiver, line, paths, directory in hosts:
        label = (
            rel if sum(file == rel for file, *_ in hosts) == 1 else f"{rel}:{receiver}"
        )
        scope = label if len(hosts) > 1 else ""
        base = str(directory) + "/"
        members = [n for n in names if directory and n.startswith(base)]
        app = graph.node(
            "application",
            label,
            file=rel,
            line=line,
            template_dir=str(directory) if directory else None,
        )
        for path in members:
            graph.template_scopes[path].add(scope)
        if directory not in roots:
            roots[directory] = templates(
                graph,
                graph.root / directory,
                (n[len(base) :] for n in members),
                base,
                exact=True,
            )
            mounted.update(members)
        resolve = roots[directory]
        if not members:
            graph.gap(app, "template directory outside inventory")
        host = Binding(app, scope, app, resolve, paths)
        modules[rel].hosts[receiver] = host
        source = sources[rel]
        imports = dict(_imports(rel, source, sources))
        for stmt in source.body:
            if isinstance(stmt, _FUNCTION):
                modules[rel].handlers[stmt, receiver] = host
            if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
                continue
            call = stmt.value
            _filter(graph, call, receiver, scope, rel)
            arg = _arg(call, 0)
            if not (
                isinstance(arg, ast.Name)
                and arg.id == receiver
                and isinstance(call.func, ast.Name)
            ):
                continue
            target, name = imports.get(call.func.id, (rel, call.func.id))
            tree = sources[target]
            defs = [n for n in tree.body if isinstance(n, _FUNCTION) and n.name == name]
            if len(defs) != 1 or not defs[0].args.args:
                continue
            fn = defs[0]
            param = fn.args.args[0].arg
            handlers = [
                n
                for n in fn.body
                if isinstance(n, _FUNCTION)
                and any(
                    isinstance(d, ast.Call)
                    and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "route"
                    and _name(d.func.value) == param
                    for d in n.decorator_list
                )
            ]
            if not handlers:
                continue
            site = graph.node(
                "registrar",
                name,
                scope=f"{label}:{call.lineno}",
                file=rel,
                line=call.lineno,
                module=target,
                definition_line=fn.lineno,
            )
            graph.edge(app, "registers", site, evidence="inferred")
            folder = PurePosixPath(target).parent
            inherited = _paths(tree.body, folder)
            inherited.update(
                {
                    kw.arg: _relative_path(kw.value, paths, PurePosixPath(rel).parent)
                    for kw in call.keywords
                    if kw.arg
                }
            )
            binding = Binding(
                app, scope, site, resolve, _paths(fn.body, folder, inherited), fn
            )
            for parameter, argument in zip(
                fn.args.args[1:], call.args[1:], strict=False
            ):
                if isinstance(argument, ast.Name):
                    binding.injected[parameter.arg] = (rel, argument.id)
            for keyword in call.keywords:
                if keyword.arg and isinstance(keyword.value, ast.Name):
                    binding.injected[keyword.arg] = (rel, keyword.value.id)
            for handler in handlers:
                key = handler, param
                if key in modules[target].handlers:
                    graph.gap(site, "ambiguous registrar binding")
                    modules[target].handlers[key] = None
                else:
                    modules[target].handlers[key] = binding
    for rel, info in modules.items():
        for local, (target, name) in _imports(rel, sources[rel], sources):
            for fn in sources[target].body:
                if (
                    isinstance(fn, _FUNCTION)
                    and fn.name == name
                    and any(_name(call.func) in _RESPONSES for call in _calls(fn))
                ):
                    info.render_helpers[local] = (target, fn)
            if local.isupper():
                values = [
                    _literal(s.value)
                    for s in sources[target].body
                    if isinstance(s, ast.Assign)
                    and len(s.targets) == 1
                    and _name(s.targets[0]) == name
                ]
                if len(values) == 1 and values[0]:
                    info.constants[local] = values[0]
    return modules


def _reads(expr, paths, folder, assigned):
    if isinstance(expr, ast.Name) and expr.id in assigned:
        yield from _reads(assigned[expr.id], paths, folder, {})
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        yield from _reads(expr.left, paths, folder, assigned)
        yield from _reads(expr.right, paths, folder, assigned)
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "read_bytes"
    ):
        yield _relative_path(expr.func.value, paths, folder)


def assets(graph, handler, fn, binding, definitions, inventory):
    """Trace a returned Response body, including one local literal forwarding call."""
    rel = graph.nodes[handler]["file"]
    folder = PurePosixPath(rel).parent
    for stmt in fn.body:
        if not isinstance(stmt, ast.Return) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        paths = _paths(fn.body, folder, binding.paths)
        for param in (*fn.args.args, *fn.args.kwonlyargs):
            paths.pop(param.arg, None)
        if isinstance(call.func, ast.Name) and call.func.id in definitions:
            helper = definitions[call.func.id]
            if len(helper.body) != 1 or not isinstance(helper.body[0], ast.Return):
                continue
            for param, arg in zip(helper.args.args, call.args, strict=False):
                paths.pop(param.arg, None)
                if literal := _literal(arg):
                    paths[param.arg] = PurePosixPath(literal)
            call = helper.body[0].value
        if not isinstance(call, ast.Call) or _name(call.func) != "Response":
            continue
        assigned = {
            s.targets[0].id: s.value
            for s in fn.body
            if isinstance(s, ast.Assign)
            and len(s.targets) == 1
            and isinstance(s.targets[0], ast.Name)
            and s.lineno < stmt.lineno
        }
        for path in _reads(_arg(call, 0, "body"), paths, folder, assigned):
            if (
                not path
                or path.suffix not in {".js", ".css", ".png", ".webp", ".svg"}
                or str(path) not in inventory
            ):
                continue
            for key in graph.forward[handler]:
                route = graph.nodes[key]
                if (
                    route["kind"] != "route"
                    or not route["name"].startswith("GET ")
                    or "{" in route["name"]
                ):
                    continue
                url = route["name"][4:]
                asset = graph.node(
                    "asset", url, scope=f"{binding.scope}:{path}", file=str(path)
                )
                graph.edge(asset, "served_by", handler, stmt.lineno, "inferred")
                graph.served_assets[binding.scope, url].add(asset)

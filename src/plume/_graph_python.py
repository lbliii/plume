"""Conservative Python syntax adapter. Do not import the inspected application."""

import ast
import inspect
import re
import textwrap
from pathlib import PurePosixPath

from plume import _graph_sql

_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_RESPONSES = {
    "Page",
    "Template",
    "Fragment",
    "Stream",
    "TemplateStream",
    "Suspense",
    "ValidationError",
}
_PATH = re.compile(r"/[A-Za-z0-9_./{}:-]*")
_IDENT = r"[a-zA-Z_][a-zA-Z_0-9]*"


def _name(expr):
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return None


def _literal(expr):
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    return None


def _arg(call, i, keyword=None):
    if i < len(call.args):
        return call.args[i]
    return next(
        (kw.value for kw in call.keywords if keyword and kw.arg == keyword), None
    )


def _kw(call, name):
    return _arg(call, len(call.args), name)


def _methods(expr):
    if expr is None:
        return ("GET",)
    if isinstance(expr, (ast.Tuple, ast.Set, ast.List)):
        methods = [_literal(m) for m in expr.elts]
        if all(m and m.isalpha() for m in methods):
            return tuple(m.upper() for m in methods)
    return ()


def _calls(fn):
    """Follow inline calls and keyword callbacks, skipping unused definitions."""
    local = {n.name: n for n in fn.body if isinstance(n, _FUNCTION)}
    stack = list(reversed(fn.body))
    while stack:
        node = stack.pop()
        if isinstance(node, (*_FUNCTION, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            for target in [node.func, *(k.value for k in node.keywords)]:
                if isinstance(target, ast.Name) and target.id in local:
                    stack.extend(reversed(local.pop(target.id).body))
            yield node
        stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _table(graph, owner, sql, line):
    _graph_sql.record(graph, owner, _graph_sql.analyze(sql, line))


def _block(graph, rel, name):
    """Use the nearest definition in an unambiguous literal extends chain."""
    seen = set()
    while rel not in seen:
        seen.add(rel)
        if (block := f"block:{rel}#{name}") in graph.nodes:
            return block
        child = f"template:{rel}"
        parents = [
            graph.nodes[k]["file"]
            for k in graph.reverse.get(child, ())
            if any(r == "extends" and b == child for _, r, b, *_ in graph.outgoing[k])
        ]
        if len(parents) != 1:
            break
        rel = parents[0]
    return None


def _response(graph, owner, call, kind, resolve, constants):
    def literal(expr):
        return constants.get(expr.id) if isinstance(expr, ast.Name) else _literal(expr)

    expr = _arg(call, 0, "template_name")
    if kind == "ValidationError" and expr is None:
        return
    if isinstance(expr, ast.IfExp) and literal(expr.body) and literal(expr.orelse):
        for branch in (expr.body, expr.orelse):
            _render(graph, owner, call, kind, resolve, literal, branch)
        graph.gap(owner, f"conditional template selection at line {call.lineno}")
        return
    _render(graph, owner, call, kind, resolve, literal, expr)


def _render(graph, owner, call, kind, resolve, literal, expr):
    rel = resolve(literal(expr))
    if not rel:
        graph.gap(
            owner, f"dynamic or unresolved response template at line {call.lineno}"
        )
        return
    target = graph.node("template", rel, file=rel)
    blocks = []
    if kind == "Page.mounted":
        for keyword, default in (
            ("block_name", "page_content"),
            ("page_block_name", "page_root"),
        ):
            arg = _kw(call, keyword)
            blocks.append(default if arg is None else literal(arg))
    elif kind in ("Page", "Fragment", "ValidationError"):
        blocks.append(literal(_arg(call, 1, "block_name")))
    for block in blocks:
        if block and re.fullmatch(_IDENT, block):
            if key := _block(graph, rel, block):
                graph.edge(key, "fragment", owner, call.lineno, "inferred")
            else:
                graph.gap(owner, f"unresolved response block at line {call.lineno}")
        elif kind in ("Fragment", "Page.mounted"):
            graph.gap(owner, f"dynamic response block at line {call.lineno}")
    graph.edge(target, "renders", owner, call.lineno, "inferred")
    for kw in call.keywords:
        if kw.arg is None:
            graph.gap(owner, f"expanded template context at line {call.lineno}")
        elif (key := f"context:{rel}#{kw.arg}") in graph.nodes:
            graph.edge(key, "supplied_by", owner, call.lineno, "inferred")


def _body(
    graph, owner, fn, resolve, queries, aliases, constants, calls, *, defer_sql=False
):
    if graph.nodes[owner]["kind"] in {"handler", "form_action"}:
        from plume._graph_inputs import inputs

        if fields := inputs(fn, graph.nodes[owner]["kind"]):
            graph.request_fields[owner] = fields
    database = []
    for call in calls:
        name = _name(call.func)
        name = aliases.get(name, name)
        if name == "EventStream":
            graph.nodes[owner]["delivery"] = "sse"
        elif name in _RESPONSES:
            _response(graph, owner, call, name, resolve, constants)
        elif isinstance(call.func, ast.Attribute):
            receiver = _name(call.func.value)
            if name == "mounted" and aliases.get(receiver, receiver) == "Page":
                _response(graph, owner, call, "Page.mounted", resolve, constants)
            elif receiver in queries and name in {
                "fetch",
                "fetch_one",
                "count",
                "first",
            }:
                graph.edge(queries[receiver], "queries", owner, call.lineno, "inferred")
            elif receiver == "Shape" and name in {"fetch", "fetch_one", "load"}:
                model = _name(_arg(call, 0))
                if model in queries:
                    graph.edge(
                        queries[model], "queries", owner, call.lineno, "inferred"
                    )
                else:
                    graph.gap(owner, f"unresolved shape at line {call.lineno}")
            elif name in _graph_sql.METHODS:
                if defer_sql:
                    database.append(call)
                else:
                    _graph_sql.record(
                        graph, owner, _graph_sql.operation(call, constants)
                    )
            elif name in {"publish", "publish_async"}:
                topic = _literal(_arg(call, 0))
                if topic and f"topic:{topic}" in graph.nodes:
                    graph.edge(
                        owner, "publishes", f"topic:{topic}", call.lineno, "inferred"
                    )
                else:
                    graph.gap(
                        owner, f"dynamic or unresolved topic at line {call.lineno}"
                    )
    for decorator in fn.decorator_list:
        name = _name(decorator.func if isinstance(decorator, ast.Call) else decorator)
        if name in {
            "login_required",
            "requires",
            "require_auth",
            "permission_required",
            "requires_permission",
        }:
            policy = graph.node("policy", name, scope=owner)
            graph.edge(policy, "gates", owner, decorator.lineno, "inferred")
            graph.gap(policy, "authorization outcome depends on the request")
    return database


def _route(graph, fn, deco, scope, resolve, configured=False, constants=None):
    expr = _arg(deco, 0, "path")
    path = _literal(expr)
    if isinstance(expr, ast.Name):
        path = (constants or {}).get(expr.id)
    elif (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Add)
        and isinstance(expr.left, ast.Name)
    ):
        base = (constants or {}).get(expr.left.id)
        suffix = _literal(expr.right)
        if base and suffix:
            path = base + suffix
    methods = _methods(_kw(deco, "methods"))
    if not path or not _PATH.fullmatch(path) or not methods:
        graph.gap(fn, f"dynamic route or methods at line {deco.lineno}")
        return
    if not configured and (explicit := _kw(deco, "template")) is not None:
        rel = resolve(_literal(explicit))
        if rel:
            graph.edge(
                graph.node("template", rel, file=rel),
                "renders",
                fn,
                deco.lineno,
                "inferred",
            )
        else:
            graph.gap(fn, f"unresolved route template at line {deco.lineno}")
    name = _literal(_kw(deco, "name"))
    for method in methods:
        key = graph.endpoint(method, path, name=name, scope=scope)
        if graph.reverse[key]:
            graph.gap(key, "multiple possible declarations for route")
        graph.edge(fn, "handles", key, deco.lineno, "inferred")


def _relative_path(expr, paths, folder):
    """Match only local path syntax. Resolution never performs filesystem I/O."""
    if isinstance(expr, ast.Name):
        return paths.get(expr.id)
    if (
        isinstance(expr, ast.Call)
        and _name(expr.func) in {"str", "Path"}
        and len(expr.args) == 1
    ):
        return _relative_path(expr.args[0], paths, folder)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        base = _relative_path(expr.left, paths, folder)
        part = _literal(expr.right)
        if isinstance(expr.right, ast.Name):
            part = paths.get(expr.right.id)
        if base is not None and part:
            return base / part
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "with_name"
    ):
        base = expr.func.value
        part = _literal(_arg(expr, 0))
        if part and "/" not in part and part not in {".", ".."}:
            if (
                isinstance(base, ast.Call)
                and _name(base.func) == "Path"
                and _name(_arg(base, 0)) == "__file__"
            ):
                return folder / part
            if (path := _relative_path(base, paths, folder)) and path.name:
                return path.with_name(part)
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "with_suffix"
    ):
        suffix = _literal(_arg(expr, 0))
        if (
            suffix in {".js", ".css"}
            and (path := _relative_path(expr.func.value, paths, folder))
            and path.name
        ):
            return path.with_suffix(suffix)
    if isinstance(expr, ast.Attribute) and expr.attr == "parent":
        call = expr.value
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "resolve"
        ):
            call = call.func.value
        if (
            isinstance(call, ast.Call)
            and _name(call.func) == "Path"
            and _name(_arg(call, 0)) == "__file__"
        ):
            return folder
    if value := _literal(expr):
        return PurePosixPath(value)
    return None


def _mounts(graph, source, rel, aliases, apps, inventory):
    """Infer conventional, directly declared Chirp mounts and launch sites."""
    by_app = {}
    paths = {}
    folder = PurePosixPath(rel).parent
    for stmt in source.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
            paths[stmt.targets[0].id] = _relative_path(stmt.value, paths, folder)
    for call in ast.walk(source):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        receiver = _name(call.func.value)
        if receiver not in apps:
            continue
        facts = by_app.setdefault(receiver, [])
        if call.func.attr == "run":
            facts.append(
                (
                    graph.node(
                        "launcher",
                        "pounce",
                        scope=f"{rel}#{receiver}",
                        file=rel,
                        line=call.lineno,
                    ),
                    "can_serve",
                )
            )
        if call.func.attr == "add_middleware":
            arg = _arg(call, 0)
            if isinstance(arg, ast.Call) and (name := _name(arg.func)):
                facts.append(
                    (
                        graph.node(
                            "middleware",
                            name,
                            scope=f"{rel}#{receiver}",
                            file=rel,
                            line=call.lineno,
                        ),
                        "wraps",
                    )
                )
        if call.func.attr != "mount":
            continue
        plugin = _arg(call, 1, "plugin")
        prefix = _literal(_arg(call, 0, "prefix"))
        if not isinstance(plugin, ast.Call):
            continue
        name = _name(plugin.func)
        if aliases.get(name) != "DocsPlugin":
            continue
        site = graph.node(
            "plugin",
            "DocsPlugin",
            scope=f"{rel}:{call.lineno}",
            file=rel,
            line=call.lineno,
        )
        if not prefix or not _PATH.fullmatch(prefix):
            graph.gap(site, "dynamic documentation mount")
            continue
        for suffix in ("/", "/search", "/{slug:path}"):
            target = graph.endpoint(
                "GET",
                prefix.rstrip("/") + suffix,
                scope=receiver if len(apps) > 1 else "",
            )
            graph.edge(site, "mounts", target, evidence="inferred")
        graph.edge(
            graph.node("renderer", "patitas"),
            "renders_markdown",
            site,
            evidence="inferred",
        )
        graph.edge(
            graph.node("renderer", "rosettes"),
            "may_highlight",
            site,
            evidence="inferred",
        )
        content = _relative_path(_arg(plugin, 0, "content_dir"), paths, folder)
        if content is None or content.is_absolute() or ".." in content.parts:
            graph.gap(site, "content directory unresolved")
            continue
        for path in inventory:
            if path.endswith(".md") and PurePosixPath(path).is_relative_to(content):
                graph.edge(
                    graph.node("content", path, file=path),
                    "may_supply",
                    site,
                    evidence="inferred",
                )
        graph.gap(
            site, "draft visibility, generated docs and overrides require host review"
        )
    return by_app


def parse_module(graph, rel, text):
    try:
        return ast.parse(text, filename=rel)
    except (SyntaxError, ValueError, RecursionError) as exc:
        graph.diagnostics.append(
            dict(
                file=rel,
                code="python",
                severity="error",
                line=getattr(exc, "lineno", None),
            )
        )
        return None


def mount_prefix(sources):
    """Find an unambiguous literal Plume mount without interpreting its host."""
    prefixes = set()
    for source in sources:
        for node in ast.walk(source):
            if not isinstance(node, ast.Call):
                continue
            if _name(node.func) == "route_app":
                prefix = _kw(node, "prefix")
                if prefix is None:
                    prefixes.add("")
                    continue
            elif (
                _name(node.func) == "mount"
                and isinstance(plugin := _arg(node, 1, "plugin"), ast.Call)
                and _name(plugin.func) == "PlumeRoutes"
            ):
                prefix = _arg(node, 0, "prefix")
            else:
                continue
            value = _literal(prefix)
            if not value or not _PATH.fullmatch(value):
                return None
            prefixes.add(value.rstrip("/"))
    if len(prefixes) > 1:
        return None
    return next(iter(prefixes), "")


def module(
    graph,
    rel,
    source,
    resolve,
    inventory,
    prefix,
    entries=(),
    imported=None,
    theme=None,
    application=None,
):
    aliases = {
        alias.asname or alias.name: alias.name
        for stmt in source.body
        if isinstance(stmt, ast.ImportFrom)
        and (stmt.module or "").split(".")[0] in {"chirp", "plume"}
        for alias in stmt.names
    }
    queries = {}
    constants = dict(imported or {})
    if application:
        constants.update(application.constants)
    bindings = {}
    for stmt in source.body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            name = stmt.targets[0].id
            value = stmt.value
            if name.isupper() and _literal(value):
                constants[name] = _literal(value)
            if isinstance(value, ast.Call):
                bindings[name] = aliases.get(_name(value.func), _name(value.func))
            while (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Attribute)
                and isinstance(value.func.value, ast.Call)
            ):
                value = value.func.value
            if isinstance(value, ast.Call) and _name(value.func) == "Query":
                table = _literal(_arg(value, 1, "table"))
                if table and re.fullmatch(_IDENT, table):
                    queries[name] = graph.node(
                        "query", name, scope=rel, file=rel, line=stmt.lineno
                    )
                    graph.edge(
                        graph.node("table", table),
                        "selects",
                        queries[name],
                        evidence="inferred",
                    )
        if isinstance(stmt, ast.ClassDef):
            for deco in stmt.decorator_list:
                if isinstance(deco, ast.Call) and _name(deco.func) == "shape":
                    model = graph.node(
                        "shape", stmt.name, scope=rel, file=rel, line=stmt.lineno
                    )
                    queries[stmt.name] = model
                    _table(graph, model, _literal(_arg(deco, 0, "sql")), deco.lineno)

    # Keep top-level helpers only if they are reachable from a registered entry point.
    definitions = {
        stmt.name: stmt for stmt in source.body if isinstance(stmt, _FUNCTION)
    }
    pending = list(entries)
    apps = {name for name, kind in bindings.items() if kind in {"App", "route_app"}}
    facts = _mounts(graph, source, rel, aliases, apps, inventory)
    bound = {}
    if application:
        for receiver, host in application.hosts.items():
            for fact, relation in facts.get(receiver, ()):
                graph.edge(fact, relation, host.application, evidence="inferred")
    for fn in ast.walk(source):
        if not isinstance(fn, _FUNCTION):
            continue
        for deco in fn.decorator_list:
            if not isinstance(deco, ast.Call) or not isinstance(
                deco.func, ast.Attribute
            ):
                continue
            receiver = _name(deco.func.value)
            action = deco.func.attr
            if action == "route" and bindings.get(receiver) not in {
                "Loaders",
                "Actions",
            }:
                handler = graph.node(
                    "handler",
                    fn.name,
                    scope=f"{rel}:{fn.lineno}",
                    file=rel,
                    line=fn.lineno,
                )
                binding = (
                    application.handlers.get((fn, receiver)) if application else None
                )
                if binding:
                    bound[handler] = binding
                    graph.edge(binding.owner, "installs", handler, evidence="inferred")
                else:
                    for fact, relation in facts.get(receiver, ()):
                        graph.edge(fact, relation, handler, evidence="inferred")
                _route(
                    graph,
                    handler,
                    deco,
                    binding.scope
                    if binding
                    else receiver
                    if len(apps) > 1 and receiver in apps
                    else "",
                    binding.resolve if binding else resolve,
                    theme.bind_handler(source, fn, deco, handler) if theme else False,
                    constants,
                )
                pending.append((handler, fn))
            elif action in ("get", "post"):
                binding = bindings.get(receiver)
                name = _literal(_arg(deco, 0))
                if binding == "Loaders" and action == "get":
                    key = f"loader:{name}"
                elif binding == "Actions" and action == "post":
                    key = f"post:{prefix}{name}"
                else:
                    continue
                if key in graph.nodes:
                    handler = graph.node(
                        "handler",
                        fn.name,
                        scope=f"{rel}:{fn.lineno}",
                        file=rel,
                        line=fn.lineno,
                    )
                    graph.edge(handler, "candidate_for", key, deco.lineno, "inferred")
                    pending.append((handler, fn))
    seen = set()
    while pending:
        owner, fn = pending.pop()
        if owner in seen:
            continue
        seen.add(owner)
        binding = bound.get(owner)
        local = definitions
        if binding and binding.outer and fn not in definitions.values():
            local = {
                **definitions,
                **{n.name: n for n in binding.outer.body if isinstance(n, _FUNCTION)},
            }
        if binding and graph.nodes[owner]["kind"] == "handler":
            from plume._graph_apps import assets

            assets(graph, owner, fn, binding, local, inventory)
        lookup = binding.resolve if binding else resolve
        shadowed = {n.name for n in fn.body if isinstance(n, _FUNCTION)}
        shadowed.update(
            a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
        )
        if "FormContract" in aliases.values() and fn.decorator_list:
            from plume._graph_inputs import declaration

            if model := declaration(fn, source, aliases):
                graph.form_models[owner] = model
        calls = list(_calls(fn))
        for call in calls:
            targets = [(call.func, "called_by")]
            if binding:
                if (
                    isinstance(call.func, ast.Attribute)
                    and call.func.attr == "to_thread"
                    and _name(call.func.value) == "asyncio"
                ):
                    targets.append((_arg(call, 0), "offloaded_by"))
                targets.extend((k.value, "callback_for") for k in call.keywords)
            for expr, relation in targets:
                if not isinstance(expr, ast.Name):
                    continue
                name = expr.id
                if name in shadowed:
                    continue
                if name in local:
                    helper = local[name]
                    scope = rel
                    if binding:
                        scope = f"{binding.scope}:{rel}:{helper.lineno}"
                    key = graph.node(
                        "helper", name, scope=scope, file=rel, line=helper.lineno
                    )
                    if key not in seen:
                        if binding:
                            bound[key] = binding
                        pending.append((key, helper))
                elif binding and name in application.render_helpers:
                    file, helper = application.render_helpers[name]
                    key = graph.node(
                        "helper",
                        helper.name,
                        scope=f"{binding.scope}:{file}:{helper.lineno}",
                        file=file,
                        line=helper.lineno,
                    )
                    if key not in seen:
                        seen.add(key)
                        for response in _calls(helper):
                            if _name(response.func) in _RESPONSES:
                                _response(
                                    graph,
                                    key,
                                    response,
                                    _name(response.func),
                                    lookup,
                                    {},
                                )
                else:
                    continue
                graph.edge(key, relation, owner, call.lineno, "inferred")
        database = _body(
            graph,
            owner,
            fn,
            lookup,
            queries,
            aliases,
            constants,
            calls,
            defer_sql=bool(binding),
        )
        if binding:
            application.bound[owner] = (fn, binding, calls, database)


def registered(graph, entries, resolve, location):
    """Read actual route registrations, including apps with no Plume mount."""
    for entry in entries:
        fn = getattr(entry, "page_source_handler", None) or entry.handler
        where = location(fn, graph.root)
        scope = (
            str(where.get("file", where.get("external", entry.path)))
            + ":"
            + str(where.get("line", ""))
        )
        owner = graph.node(
            "handler", getattr(fn, "__name__", "handler"), scope=scope, **where
        )
        for method in entry.methods or ("GET",):
            graph.edge(
                owner, "handles", graph.endpoint(method, entry.path, entry.name, True)
            )
        explicit = getattr(entry, "template", None)
        if explicit:
            rel = resolve(explicit)
            if rel:
                graph.edge(graph.node("template", rel, file=rel), "renders", owner)
            else:
                graph.gap(owner, "registered template unresolved")
        if not inspect.isfunction(fn):
            graph.gap(owner, "handler source unavailable")
            continue
        try:
            lines, start = inspect.getsourcelines(fn)
            parsed = ast.parse(textwrap.dedent("".join(lines)))
        except OSError, TypeError, SyntaxError, ValueError:
            graph.gap(owner, "handler source unavailable")
            continue
        if parsed.body and isinstance(parsed.body[0], _FUNCTION):
            node = ast.increment_lineno(parsed.body[0], start - 1)
            _body(graph, owner, node, resolve, {}, {}, {}, _calls(node))


def _test_path(expr):
    """Allow interpolations only as whole path segments, never as a URL prefix."""
    if not isinstance(expr, ast.JoinedStr):
        return _literal(expr)
    parts = []
    for part in expr.values:
        if isinstance(part, ast.Constant):
            parts.append(part.value)
            if "?" in part.value:
                break
        elif (
            isinstance(part, ast.FormattedValue)
            and isinstance(part.value, (ast.Name, ast.Attribute, ast.Subscript))
            and not part.format_spec
            and part.conversion == -1
        ):
            parts.append("{}")
        else:
            return None
    path = "".join(parts).split("?", 1)[0]
    if any("{}" in segment and segment != "{}" for segment in path.split("/")):
        return None
    return path


def _test_hosts(source):
    """Import hints only disambiguate candidates, never establish coverage."""
    names = set()
    for stmt in source.body:
        if isinstance(stmt, ast.Import):
            names.update(item.name for item in stmt.names)
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            names.add(stmt.module)
            names.update(stmt.module + "." + item.name for item in stmt.names)
    return {name.replace(".", "/") + ".py" for name in names}


def test_calls(graph, rel, text):
    """Return review candidates only. Never collect, import or run a test."""
    if not any(
        word in text for word in ("client", "http", "browser", "page", "request")
    ):
        return
    try:
        source = ast.parse(text)
    except ValueError, SyntaxError, RecursionError:
        graph.gap(graph.node("file", rel, file=rel), "test source unavailable")
        return

    hosts = _test_hosts(source)

    def scan(body, prefix):
        for fn in body:
            if isinstance(fn, ast.ClassDef) and fn.name.startswith("Test"):
                scan(fn.body, prefix + fn.name + "::")
            if not isinstance(fn, _FUNCTION) or not fn.name.startswith("test_"):
                continue
            for call in _calls(fn):
                if not isinstance(call.func, ast.Attribute):
                    continue
                client = _name(call.func.value) or ""
                if "client" not in client and client not in {
                    "http",
                    "browser",
                    "page",
                    "request",
                }:
                    continue
                method = call.func.attr.upper()
                if method in {"FRAGMENT", "SSE"}:
                    method = "GET"
                path = _test_path(_arg(call, 0))
                if not path or not path.startswith("/") or path.startswith("//"):
                    continue
                targets = graph.targets(method, path.split("?", 1)[0])
                if len(targets) > 1 and any(graph.nodes[t].get("app") for t in targets):
                    targets = {
                        t
                        for t in targets
                        if (graph.nodes[t].get("app") or "").removeprefix("src/")
                        in hosts
                    }
                if len(targets) == 1:
                    graph.test_candidates[next(iter(targets))].add(prefix + fn.name)

    scan(source.body, rel + "::")

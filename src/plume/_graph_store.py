"""Follow source-proven store factories, method dispatch and local SQL helpers."""

import ast
from collections import defaultdict
from pathlib import PurePosixPath

from plume import _graph_columns, _graph_dynamic
from plume import _graph_sql as sql
from plume._graph_apps import _imports
from plume._graph_python import _FUNCTION, _calls, _name, parse_module


def _aliases(rel, tree, trees):
    names = dict(_imports(rel, tree, trees))
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom) and stmt.level == 1 and not stmt.module:
            for item in stmt.names:
                path = str(PurePosixPath(rel).parent / (item.name + ".py"))
                if path in trees:
                    names[item.asname or item.name] = (path, None)
        elif isinstance(stmt, ast.ImportFrom) and not stmt.level and stmt.module:
            for item in stmt.names:
                path = stmt.module.replace(".", "/") + "/" + item.name + ".py"
                if path in trees:
                    names[item.asname or item.name] = (path, None)
        elif isinstance(stmt, ast.Import):
            for item in stmt.names:
                if item.asname:
                    path = item.name.replace(".", "/") + ".py"
                    if path in trees:
                        names[item.asname] = (path, None)
    return names


def _constants(body, initial):
    constants = dict(initial)
    for stmt in body:
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            name = stmt.targets[0].id
            value = sql.expression(stmt.value, constants)
            if (
                isinstance(stmt.value, ast.Dict)
                and all(isinstance(v, ast.Constant) for v in stmt.value.values)
                and None not in stmt.value.keys
            ):
                value = stmt.value
            if value is None:
                constants.pop(name, None)
            else:
                constants[name] = value
    return constants


def records(tree):
    """Literal named tuples, keyed by module-local constant name."""
    classes = {
        n.name: [
            s.target.id
            for s in n.body
            if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
        ]
        for n in tree.body
        if isinstance(n, ast.ClassDef)
        and any(_name(b) == "NamedTuple" for b in n.bases)
    }
    values = {}
    for n in tree.body:
        if (
            isinstance(n, ast.Assign)
            and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Name)
            and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Name)
        ):
            fields = classes.get(n.value.func.id)
            if (
                fields
                and len(fields) == len(n.value.args)
                and all(
                    isinstance(v, ast.Constant) and isinstance(v.value, str)
                    for v in n.value.args
                )
            ):
                values[n.targets[0].id] = dict(
                    zip(fields, (v.value for v in n.value.args), strict=True)
                )
    return values


class Index:
    def __init__(self, trees):
        self.local = {
            rel: {n.name: n for n in tree.body if isinstance(n, _FUNCTION)}
            for rel, tree in trees.items()
        }
        self.records = {rel: records(tree) for rel, tree in trees.items()}
        self.schema = _graph_columns.schema(trees, self.records, sql._TOKEN)
        self.aliases = {}
        self.functions = {}
        self.methods = {}
        self.classes = {}
        self.factories = {}
        self.constants = {}
        for rel, tree in trees.items():
            self.aliases[rel] = _aliases(rel, tree, trees)
            self.constants[rel] = _constants(tree.body, {})
            for stmt in tree.body:
                if isinstance(stmt, _FUNCTION):
                    self.functions[rel, stmt.name] = stmt
                elif isinstance(stmt, ast.ClassDef):
                    methods = {n.name: n for n in stmt.body if isinstance(n, _FUNCTION)}
                    self.classes[rel, stmt.name] = methods
                    for method in methods.values():
                        self.methods[method] = (rel, stmt.name)
        for rel, aliases in self.aliases.items():
            for local, (target, name) in aliases.items():
                if name is None:
                    self.constants[rel].update(
                        {
                            local + "." + k: v
                            for k, v in self.constants[target].items()
                            if "." not in k
                        }
                    )
                elif name in self.constants[target]:
                    self.constants[rel][local] = self.constants[target][name]
        for (rel, name), fn in self.functions.items():
            cls = self.symbol(rel, _name(fn.returns))
            if len(fn.body) == 1 and isinstance(fn.body[0], ast.Return):
                expr = fn.body[0].value
                if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
                    cls = self.symbol(rel, expr.func.id)
            if cls in self.classes:
                self.factories[rel, name] = cls

    def symbol(self, rel, name):
        return self.aliases[rel].get(name, (rel, name))

    def calls(self, rel, fn, binding, calls):
        aliases = self.aliases[rel].copy()
        local = {}
        if binding and binding.outer and fn in binding.outer.body:
            aliases.update(
                {
                    name: self.symbol(file, value)
                    for name, (file, value) in binding.injected.items()
                }
            )
            local = {n.name: n for n in binding.outer.body if isinstance(n, _FUNCTION)}
        params = (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
        shadowed = {p.arg for p in params} | {
            n.name for n in fn.body if isinstance(n, _FUNCTION)
        }
        types = {
            p.arg: self.symbol(rel, p.annotation.id)
            for p in params
            if isinstance(p.annotation, ast.Name)
        }
        if fn in self.methods and params:
            types[params[0].arg] = self.methods[fn]

        def instance(expr):
            if isinstance(expr, ast.Name):
                return types.get(expr.id)
            if (
                isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Name)
                and expr.func.id not in shadowed
            ):
                name = aliases.get(expr.func.id, (rel, expr.func.id))
                return name if name in self.classes else self.factories.get(name)
            return None

        assignments = iter(
            stmt
            for stmt in fn.body
            if isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        )
        stmt = next(assignments, None)
        for call in calls:
            while stmt and stmt.lineno < call.lineno:
                name = stmt.targets[0].id
                types[name] = instance(stmt.value)
                shadowed.add(name)
                stmt = next(assignments, None)
            expr = call.func
            if (
                isinstance(expr, ast.Attribute)
                and expr.attr == "to_thread"
                and _name(expr.value) == "asyncio"
                and call.args
            ):
                expr = call.args[0]
            if isinstance(expr, ast.Name) and expr.id not in shadowed:
                if expr.id in local:
                    yield (rel, local[expr.id]), call.lineno
                else:
                    target = aliases.get(expr.id, (rel, expr.id))
                    if target in self.functions:
                        yield (target[0], self.functions[target]), call.lineno
            elif isinstance(expr, ast.Attribute):
                cls = instance(expr.value)
                method = self.classes.get(cls, {}).get(expr.attr)
                if method:
                    yield (cls[0], method), call.lineno
                elif isinstance(expr.value, ast.Name) and expr.value.id not in shadowed:
                    module, symbol = aliases.get(expr.value.id, (None, None))
                    if symbol is None and (module, expr.attr) in self.functions:
                        yield (module, self.functions[module, expr.attr]), call.lineno


def _operations(fn, calls, initial, index, rel):
    """Resolve local constants only in enclosing blocks before a statement."""
    values = initial.copy()
    for arg in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs):
        values.pop(arg.arg, None)

    def scope(body, line, values):
        for stmt in body:
            if stmt.lineno > line:
                break
            if stmt.end_lineno < line:
                if isinstance(stmt, ast.Assign):
                    values = _constants([stmt], values)
                elif not isinstance(stmt, (ast.Expr, ast.Return)):
                    for child in ast.walk(stmt):
                        if isinstance(child, ast.Name) and isinstance(
                            child.ctx, ast.Store
                        ):
                            values.pop(child.id, None)
                continue
            for attr in ("body", "orelse", "finalbody"):
                block = getattr(stmt, attr, None)
                if (
                    isinstance(block, list)
                    and block
                    and block[0].lineno <= line <= block[-1].end_lineno
                ):
                    return scope(block, line, values)
        return values

    results = []
    for call in calls:
        literal = call.args and isinstance(call.args[0], ast.Constant)
        env = {} if literal else scope(fn.body, call.lineno, values.copy())
        op = sql.operation(call, env, index.schema)
        if not literal and op.status in {"partial", "unresolved"}:
            op = _graph_dynamic.resolve(fn, call, values, index, rel, op)
        results.append(op)
    return results


def _trace(graph, index, scope, roots):
    # First find reachable functions. Only materialize new helpers on a path to SQL.
    pending = list(roots)
    consumers = defaultdict(dict)
    seen = set()
    operations = {}
    while pending:
        site = pending.pop()
        if site in seen:
            continue
        seen.add(site)
        rel, fn = site
        if site in roots:
            _, binding, calls, database = roots[site]
        else:
            binding = None
            calls = list(_calls(fn))
            database = [
                c
                for c in calls
                if isinstance(c.func, ast.Attribute) and c.func.attr in sql.METHODS
            ]
        for target, line in index.calls(rel, fn, binding, calls):
            # One edge per caller. Select the first source site, not an
            # arbitrary line from a set whose elements include AST objects.
            edges = consumers[target]
            edges[site] = min(edges.get(site, line), line)
            if target not in seen:
                pending.append(target)
        if database:
            operations[site] = _operations(
                fn, database, index.constants[rel], index, rel
            )

    def node(site):
        if site in roots:
            return roots[site][0]
        rel, fn = site
        cls = index.methods.get(fn)
        name = f"{cls[1]}.{fn.name}" if cls else fn.name
        return graph.node(
            "helper", name, scope=f"{scope}:{rel}:{fn.lineno}", file=rel, line=fn.lineno
        )

    pending = list(operations)
    seen.clear()
    while pending:
        site = pending.pop()
        if site in seen:
            continue
        seen.add(site)
        key = node(site)
        for operation in operations.get(site, ()):
            sql.record(graph, key, operation)
        for caller, line in consumers[site].items():
            owner = node(caller)
            if owner not in graph.forward[key]:
                graph.edge(key, "called_by", owner, line, "inferred")
            pending.append(caller)


def discover(graph, applications, sources, storage):
    groups = defaultdict(dict)
    for rel, info in applications.items():
        for key, (fn, binding, calls, database) in info.bound.items():
            groups[binding.scope][rel, fn] = (key, binding, calls, database)
    if not groups:
        return sources
    trees = sources.copy()
    for rel, text in storage.items():
        if rel not in trees and (tree := parse_module(graph, rel, text)):
            trees[rel] = tree
    index = Index(trees)
    for scope, roots in groups.items():
        _trace(graph, index, scope, roots)
    return trees

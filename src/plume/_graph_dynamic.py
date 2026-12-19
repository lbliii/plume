"""Bounded, source-only alternatives for constructed SQL. Never call app functions."""

import ast
from itertools import combinations, product

from plume import _graph_sql as sql
from plume._graph_columns import _loop_names
from plume._graph_python import _name

_LIMIT = 32


class _TooManyChoices(Exception):
    """Discard the entire analysis if any branch exceeds the budget."""


def _join(parts):
    count = 1
    for options in parts:
        count *= len(options)
        if count > _LIMIT:
            return []
    return ["".join(p) for p in product(*parts) if sum(map(len, p)) <= 65536]


def _allowed_fields(fn):
    """A local empty dict populated only by a literal tuple loop."""
    if not isinstance(fn.body[-1], ast.Return) or not isinstance(
        fn.body[-1].value, ast.Name
    ):
        return ()
    name = fn.body[-1].value.id
    init = fn.body[0]
    if not (
        isinstance(init, ast.Assign)
        and len(init.targets) == 1
        and _name(init.targets[0]) == name
        and isinstance(init.value, ast.Dict)
        and not init.value.keys
    ):
        return ()
    loops = [n for n in fn.body if isinstance(n, ast.For)]
    if len(loops) != 1 or not isinstance(loops[0].iter, ast.Tuple):
        return ()
    loop = loops[0]
    fields = tuple(field for _, field in _loop_names(loop, {}))
    if not fields or len(fields) != len(loop.iter.elts) or len(fields) > 5:
        return ()
    target = loop.target.elts[0] if isinstance(loop.target, ast.Tuple) else loop.target
    uses = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == name]
    if len(uses) != 3 or not isinstance(target, ast.Name):
        return ()
    if any(
        isinstance(n, ast.Name)
        and n.id == target.id
        and isinstance(n.ctx, ast.Store)
        and n is not target
        for n in ast.walk(loop)
    ):
        return ()
    if not any(
        isinstance(n, ast.Subscript)
        and isinstance(n.ctx, ast.Store)
        and _name(n.value) == name
        and isinstance(n.slice, ast.Name)
        and n.slice.id == target.id
        for n in ast.walk(loop)
    ):
        return ()
    return fields


def _assignments(expr, env):
    if not (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "join"
        and isinstance(expr.func.value, ast.Constant)
        and expr.func.value.value in {", ", ","}
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.GeneratorExp)
    ):
        return []
    gen = expr.args[0]
    if len(gen.generators) != 1:
        return []
    loop = gen.generators[0]
    fields = env.get(_name(loop.iter))
    if not (
        isinstance(fields, tuple)
        and isinstance(loop.iter, ast.Name)
        and not loop.ifs
        and isinstance(loop.target, ast.Name)
        and isinstance(gen.elt, ast.BinOp)
        and isinstance(gen.elt.op, ast.Add)
        and isinstance(gen.elt.left, ast.Name)
        and gen.elt.left.id == loop.target.id
        and isinstance(gen.elt.right, ast.Constant)
        and gen.elt.right.value in {" = ?", "=?"}
    ):
        return []
    return [
        ", ".join(field + " = ?" for field in group)
        for size in range(1, len(fields) + 1)
        for group in combinations(fields, size)
    ]


def _predicates(expr, fn):
    """Repeated predicates may vary in parameter count but not identifiers."""
    if not (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "join"
        and isinstance(expr.func.value, ast.Constant)
        and expr.func.value.value in {" AND ", " OR "}
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.Name)
    ):
        return None
    name = expr.args[0].id
    if sum(isinstance(n, ast.Name) and n.id == name for n in ast.walk(fn)) != 3:
        return None
    start = next(
        (
            n.value
            for n in fn.body
            if isinstance(n, ast.Assign) and _name(n.targets[0]) == name
        ),
        None,
    )
    if not isinstance(start, ast.List) or not all(
        isinstance(n, ast.Constant) and isinstance(n.value, str) for n in start.elts
    ):
        return None
    for loop in fn.body:
        if not (
            isinstance(loop, ast.For)
            and isinstance(loop.iter, ast.Call)
            and _name(loop.iter.func) == "enumerate"
            and isinstance(loop.target, ast.Tuple)
        ):
            continue
        index = _name(loop.target.elts[0])
        if (
            len(loop.body) < 2
            or not isinstance(loop.body[0], ast.Assign)
            or not isinstance(loop.body[1], ast.Expr)
        ):
            continue
        key = loop.body[0]
        call = loop.body[1].value
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and _name(call.func.value) == name
            and call.func.attr == "append"
            and len(call.args) == 1
        ):
            continue
        label = sql.expression(key.value, {index: "0"})
        if not label or not label.isidentifier():
            continue
        predicate = sql.expression(call.args[0], {_name(key.targets[0]): label})
        if (
            predicate
            and "\0" not in predicate
            and ":" + label in predicate
            and sql.expression(call.args[0], {_name(key.targets[0]): "other"})
            == predicate.replace(":" + label, ":other")
        ):
            return expr.func.value.value.join(
                [*(n.value for n in start.elts), predicate]
            )
    return None


def _options(expr, env, functions):
    if isinstance(expr, ast.Call):
        if expr in env:
            return [env[expr]]
        if values := _assignments(expr, env):
            return values
    if isinstance(expr, ast.IfExp):
        left = _options(expr.body, env, functions)
        right = _options(expr.orelse, env, functions)
        return (
            left + right if left and right and len(left) + len(right) <= _LIMIT else []
        )
    if isinstance(expr, ast.Name) and isinstance(env.get(expr.id), dict):
        return [env[expr.id]]
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        row = env.get(expr.value.id)
        if isinstance(row, dict) and expr.attr in row:
            return [row[expr.attr]]
    if isinstance(expr, ast.JoinedStr):
        parts = []
        for v in expr.values:
            if isinstance(v, ast.FormattedValue):
                if v.conversion != -1 or v.format_spec is not None:
                    return []
                v = v.value
            choices = _options(v, env, functions)
            if not choices or not all(isinstance(c, str) for c in choices):
                return []
            parts.append(choices)
        return _join(parts)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        parts = [_options(v, env, functions) for v in (expr.left, expr.right)]
        if all(isinstance(c, str) for p in parts for c in p):
            return _join(parts)
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in functions
    ):
        fn = functions[expr.func.id]
        if fields := _allowed_fields(fn):
            return [fields]
        if (
            len(fn.body) == 1
            and isinstance(fn.body[0], ast.Return)
            and len(expr.args) == len(fn.args.args) == 1
        ):
            rows = _options(expr.args[0], env, {})
            if len(rows) == 1 and isinstance(rows[0], dict):
                return _options(fn.body[0].value, {fn.args.args[0].arg: rows[0]}, {})
    value = sql.expression(expr, env)
    return [value] if value is not None and "\0" not in value else []


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _bindings(fn, expr, line, seed, functions):
    """Follow local assignments in source order. Keep sibling fields correlated."""
    relevant = _names(expr)
    statements = sorted(
        (
            n
            for n in ast.walk(fn)
            if isinstance(n, (ast.Assign, ast.AugAssign)) and n.lineno < line
        ),
        key=lambda n: -n.lineno,
    )
    for s in statements:
        if relevant & _names(s):
            relevant.update(_names(s.value))

    def paths(body, envs):
        for stmt in body:
            if stmt.lineno >= line:
                break
            if isinstance(stmt, ast.If) and stmt.end_lineno < line:
                if any(
                    isinstance(n, ast.Name)
                    and isinstance(n.ctx, ast.Store)
                    and n.id in relevant
                    for n in ast.walk(stmt)
                ):
                    envs = paths(stmt.body, envs) + paths(stmt.orelse, envs)
            elif isinstance(stmt, (ast.Assign, ast.AugAssign)):
                target = (
                    stmt.target if isinstance(stmt, ast.AugAssign) else stmt.targets[0]
                )
                if not (_names(target) & relevant):
                    continue
                pairs = [(target, stmt.value)]
                if isinstance(target, ast.Tuple) and isinstance(stmt.value, ast.Tuple):
                    pairs = list(zip(target.elts, stmt.value.elts, strict=False))
                for dest, value in pairs:
                    if not isinstance(dest, ast.Name) or dest.id not in relevant:
                        continue
                    key = dest.id
                    updated = []
                    for env in envs:
                        choices = _options(value, env, functions)
                        if isinstance(stmt, ast.AugAssign):
                            choices = [
                                env[key] + v
                                for v in choices
                                if isinstance(stmt.op, ast.Add)
                                and isinstance(env.get(key), str)
                                and isinstance(v, str)
                                and len(env[key]) + len(v) <= 65536
                            ]
                        updated.extend({**env, key: v} for v in choices or [None])
                    if len(updated) > _LIMIT:
                        raise _TooManyChoices
                    envs = updated
            elif stmt.end_lineno >= line:
                for attr in ("body", "orelse", "finalbody"):
                    block = getattr(stmt, attr, None)
                    if (
                        isinstance(block, list)
                        and block
                        and block[0].lineno <= line <= block[-1].end_lineno
                    ):
                        return paths(block, envs)
            else:
                for n in ast.walk(stmt):
                    if (
                        isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute)
                        and isinstance(n.func.value, ast.Name)
                        and n.func.value.id in relevant
                    ):
                        name = n.func.value.id
                        envs = [
                            {**e, name: None} if isinstance(e.get(name), tuple) else e
                            for e in envs
                        ]
                    if (
                        isinstance(n, ast.Name)
                        and isinstance(n.ctx, ast.Store)
                        and n.id in relevant
                    ):
                        envs = [{**e, n.id: None} for e in envs]
            if len(envs) > _LIMIT:
                raise _TooManyChoices
        return envs

    return paths(fn.body, [seed])


def _record_inputs(fn, functions, records, expr):
    """Only specialize a record argument when every visible local call binds it."""
    for i, arg in enumerate(fn.args.args):
        if arg.arg not in _names(expr) or not isinstance(arg.annotation, ast.Name):
            continue
        rows = []
        for caller in functions.values():
            for call in ast.walk(caller):
                if not (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Name)
                    and call.func.id == fn.name
                ):
                    continue
                if i >= len(call.args):
                    return []
                envs = _bindings(caller, call.args[i], call.lineno, records, {})
                values = (
                    [e.get(call.args[i].id) for e in envs]
                    if isinstance(call.args[i], ast.Name)
                    else []
                )
                if not values or any(not isinstance(row, dict) for row in values):
                    return []
                rows.extend({arg.arg: row} for row in values)
        if rows:
            return rows
    return []


def resolve(fn, call, initial, index, rel, fallback):
    try:
        return _resolve(fn, call, initial, index, rel, fallback)
    except _TooManyChoices:
        return fallback


def _resolve(fn, call, initial, index, rel, fallback):
    if not call.args:
        return fallback
    expr = call.args[0]
    functions = index.local[rel]
    records = index.records[rel]
    seeds = [{}]
    if records and any(isinstance(n, ast.Attribute) for n in ast.walk(expr)):
        seeds = _record_inputs(fn, functions, records, expr) or seeds
    initial = initial.copy()
    for item in ast.walk(expr):
        if isinstance(item, ast.Call) and (predicate := _predicates(item, fn)):
            initial[item] = predicate
    choices = set()
    for seed in seeds:
        envs = _bindings(
            fn, expr, call.lineno, {**initial, **records, **seed}, functions
        )
        if not envs:
            return fallback
        for env in envs:
            options = _options(expr, env, functions)
            if not options or not all(isinstance(o, str) for o in options):
                return fallback
            choices.update(options)
            if len(choices) > _LIMIT:
                return fallback
    variants = [
        sql.analyze(text, call.lineno, index.schema) for text in sorted(choices)
    ]
    if (
        not variants
        or len({op.action for op in variants}) != 1
        or any(o.status != "resolved" for o in variants)
    ):
        return fallback
    if len({(op.reads, op.writes) for op in variants}) > 1 and any(
        name not in index.schema for op in variants for name in (*op.reads, *op.writes)
    ):
        return fallback
    return sql.combine(variants)

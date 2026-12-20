"""Small, value-free request contracts for Chirp handlers and Kida forms."""

import ast
import re

_FIELD = re.compile(r"[a-zA-Z_][a-zA-Z0-9_.-]{0,99}")


def control(tag, attrs, line):
    name = attrs.get("name")
    if not _FIELD.fullmatch(name or ""):
        return None
    item = dict(tag=tag, name=name, line=line)
    typ = (attrs.get("type") or "").lower()
    if typ in {
        "number",
        "email",
        "password",
        "file",
        "text",
        "hidden",
        "checkbox",
        "radio",
        "submit",
    }:
        item["type"] = typ
    for key in ("minLength", "maxLength"):
        value = attrs.get(key.lower())
        if value and re.fullmatch(r"[0-9]{1,8}", value):
            item[key] = int(value)
    if "required" in attrs:
        item["required"] = True
    return item


def _body(fn):
    stack = list(reversed(fn.body))
    while stack:
        node = stack.pop()
        if isinstance(
            node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        yield node
        stack.extend(reversed(list(ast.iter_child_nodes(node))))


def inputs(fn, kind):
    """Follow direct form/query reads. Never treat an optional get as required."""
    fields = {}
    if kind == "form_action":
        args = [*fn.args.posonlyargs, *fn.args.args]
        for arg in args[: len(args) - len(fn.args.defaults)]:
            if isinstance(arg.annotation, ast.Name) and arg.annotation.id in {
                "str",
                "int",
                "float",
            }:
                fields[arg.arg] = dict(
                    line=arg.lineno, required=True, source="parameter"
                )
    # A lookup inside a conditional, try block or short-circuit may be optional.
    unconditional = set()
    for stmt in fn.body:
        if (
            isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr))
            and stmt.value
        ):
            expression = stmt.value
            if isinstance(expression, ast.Tuple):
                unconditional.update(expression.elts)
            else:
                unconditional.add(expression)
    aliases, values = {}, {}
    args = {a.arg for a in (*fn.args.args, *fn.args.posonlyargs, *fn.args.kwonlyargs)}

    def source(expr):
        if isinstance(expr, ast.Name):
            return aliases.get(expr.id)
        if isinstance(expr, ast.Await):
            expr = expr.value
        call = isinstance(expr, ast.Call)
        obj = expr.func if call else expr
        if (
            isinstance(obj, ast.Attribute)
            and isinstance(obj.value, ast.Name)
            and obj.value.id in args
        ):
            if call and obj.attr == "form":
                return "form"
            if not call and obj.attr == "query":
                return "query"
        return None

    def read(expr):
        if isinstance(expr, ast.Subscript) and isinstance(expr.ctx, ast.Load):
            origin = source(expr.value)
            arg = expr.slice
        elif (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Attribute)
            and expr.func.attr in {"get", "getlist", "get_all", "get_list"}
            and expr.args
        ):
            origin = source(expr.func.value)
            arg = expr.args[0]
        else:
            return None
        if (
            not origin
            or not isinstance(arg, ast.Constant)
            or not isinstance(arg.value, str)
            or not _FIELD.fullmatch(arg.value)
        ):
            return None
        fact = fields.setdefault(arg.value, dict(line=expr.lineno, source=origin))
        if isinstance(expr, ast.Subscript) and expr in unconditional:
            fact["required"] = True
        return fact

    def value(expr):
        # Track common text normalizations without retaining defaults or literals.
        for _ in range(8):
            if isinstance(expr, ast.Name):
                return values.get(expr.id)
            if (
                isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Name)
                and expr.func.id == "str"
                and expr.args
            ):
                expr = expr.args[0]
            elif isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
                expr = expr.values[0]
            elif (
                isinstance(expr, ast.Call)
                and isinstance(expr.func, ast.Attribute)
                and expr.func.attr in {"strip", "replace", "lower", "upper"}
            ):
                expr = expr.func.value
            else:
                return read(expr)

    for node in _body(fn):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if isinstance(target, ast.Name):
                aliases[target.id] = source(node.value)
                values[target.id] = value(node.value)
        elif isinstance(node, (ast.Call, ast.Subscript)):
            read(node)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
        ):
            if (
                (origin := source(node.comparators[0]))
                and isinstance(node.left, ast.Constant)
                and isinstance(node.left.value, str)
                and _FIELD.fullmatch(node.left.value)
            ):
                fields.setdefault(
                    node.left.value, dict(line=node.lineno, source=origin)
                )
        elif isinstance(node, ast.If) and isinstance(
            node.body[-1], (ast.Return, ast.Raise)
        ):
            conditions = (
                node.test.values
                if isinstance(node.test, ast.BoolOp)
                and isinstance(node.test.op, ast.Or)
                else [node.test]
            )
            for cond in conditions:
                if isinstance(cond, ast.Compare):
                    _length(cond, values)
    return fields


def _length(cond, values):
    left = cond.left
    if (
        isinstance(left, ast.Call)
        and isinstance(left.func, ast.Name)
        and left.func.id == "len"
        and len(left.args) == len(cond.ops) == 1
        and isinstance(left.args[0], ast.Name)
        and isinstance(cond.comparators[0], ast.Constant)
        and type(cond.comparators[0].value) is int
        and 0 <= cond.comparators[0].value <= 10000000
    ):
        fact = values.get(left.args[0].id)
        bound = {ast.Gt: "max", ast.Lt: "min"}.get(type(cond.ops[0]))
        if fact and bound:
            fact[bound] = cond.comparators[0].value
            fact[bound + "_line"] = cond.lineno


def declaration(fn, module, aliases):
    """Match local dataclass-backed Chirp declarations without importing the app."""

    def matches(expr, name):
        return isinstance(expr, ast.Name) and aliases.get(expr.id) == name

    for decorator in fn.decorator_list:
        if not isinstance(decorator, ast.Call) or not matches(
            decorator.func, "contract"
        ):
            continue
        for kw in decorator.keywords:
            f = kw.value
            if (
                kw.arg != "form"
                or not isinstance(f, ast.Call)
                or not matches(f.func, "FormContract")
                or not f.args
                or not isinstance(f.args[0], ast.Name)
            ):
                continue
            for cls in module.body:
                if (
                    not isinstance(cls, ast.ClassDef)
                    or cls.name != f.args[0].id
                    or cls.bases
                ):
                    continue
                if not any(
                    isinstance(x, ast.Name) and x.id == "dataclass"
                    for x in (
                        d.func if isinstance(d, ast.Call) else d
                        for d in cls.decorator_list
                    )
                ):
                    continue
                fields = {
                    v.target.id: v.lineno
                    for v in cls.body
                    if isinstance(v, ast.AnnAssign) and isinstance(v.target, ast.Name)
                }
                return dict(model=cls.name, fields=fields, line=f.lineno)
    return None

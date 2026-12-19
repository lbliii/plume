"""Static SQL table evidence. Never connect to a database or retain query text."""

import ast
import re
from typing import NamedTuple

from plume._graph_columns import columns
from plume.graph_rows import _TOKEN, _selector

_IDENT = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_CONFLICT = {"ROLLBACK", "ABORT", "FAIL", "IGNORE", "REPLACE"}
_END = {
    "WHERE",
    "GROUP",
    "HAVING",
    "WINDOW",
    "ORDER",
    "LIMIT",
    "UNION",
    "EXCEPT",
    "INTERSECT",
    "RETURNING",
    "SET",
}
_CONTROL = re.compile(
    r"(?:BEGIN(?: (?:IMMEDIATE|DEFERRED|EXCLUSIVE))?|COMMIT|END|ROLLBACK)(?: TRANSACTION)?",
    re.I,
)


class Operation(NamedTuple):
    line: int
    action: str
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    status: str
    read_columns: tuple[str, ...] = ()
    write_columns: tuple[str, ...] = ()
    incomplete: bool = False
    alternatives: int = 1
    choices: tuple = ()
    row_keys: tuple = ()


def expression(expr, constants):
    """Fold only constant text. A hole can never provide an identifier."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        value = constants.get(expr.id)
        return value if isinstance(value, str) else None
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        value = constants.get(expr.value.id + "." + expr.attr)
        return value if isinstance(value, str) else None
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left = expression(expr.left, constants)
        right = expression(expr.right, constants)
        if left is not None and right is not None:
            return left + right if len(left) + len(right) <= 65536 else None
    if isinstance(expr, ast.JoinedStr):
        parts = []
        size = 0
        for item in expr.values:
            part = item.value if isinstance(item, ast.Constant) else None
            if (
                isinstance(item, ast.FormattedValue)
                and item.conversion == -1
                and item.format_spec is None
            ):
                part = expression(item.value, constants)
            size += len(part or "\0")
            if size > 65536:
                return None
            parts.append(part if part is not None else "\0")
        return "".join(parts)
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "join"
        and isinstance(expr.func.value, ast.Constant)
        and expr.func.value.value in {",", ", "}
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.GeneratorExp)
        and isinstance(expr.args[0].elt, ast.Constant)
        and expr.args[0].elt.value == "?"
    ):
        return "?"
    return None


def _identifier(token):
    if token.startswith(('"', "\x60", "[")):
        token = token[1:-1]
    return token if _IDENT.fullmatch(token) else None


def _cte(tokens):
    # Skip CTE names but scan each definition for its physical sources.
    i = 1 + int(tokens[1] == "RECURSIVE")
    names = set()
    declarations = set()
    while i < len(tokens):
        if not (name := _identifier(tokens[i])):
            break
        declarations.add(i)
        names.add(name.upper())
        i += 1
        if tokens[i] == "(":
            end = tokens.index(")", i)
            declarations.update(range(i, end))
            i = end + 1
        if tokens[i] != "AS":
            break
        i += 1
        if tokens[i] == "NOT":
            i += 1
        if tokens[i] == "MATERIALIZED":
            i += 1
        if tokens[i] != "(":
            break
        depth = 1
        i += 1
        while depth:
            depth += (tokens[i] == "(") - (tokens[i] == ")")
            i += 1
        if tokens[i] != ",":
            return names, i, declarations
        i += 1
    raise ValueError("unknown CTE")


def analyze(sql, line, schema=None):
    unknown = Operation(line, "unknown", (), (), "unresolved")
    if not sql or len(sql) > 65536:
        return unknown
    text = sql.strip().removesuffix(";").strip()
    if _CONTROL.fullmatch(" ".join(text.split())):
        return Operation(line, "transaction", (), (), "control")
    if re.fullmatch(r"PRAGMA\s+foreign_keys\s*=\s*(?:ON|OFF|1|0)", text, re.I):
        return Operation(line, "pragma", (), (), "control")
    raw = [m[0] for m in _TOKEN.finditer(text) if not m[0].startswith(("--", "/*"))]
    if not raw or ";" in raw or any(t in {"'", '"', "\x60", "["} for t in raw):
        return unknown
    words = [token.upper() for token in raw]
    if words[0] in {"CREATE", "ALTER", "DROP"} and words[1:2] in (
        ["TABLE"],
        ["INDEX"],
        ["UNIQUE"],
        ["VIEW"],
    ):
        return Operation(line, "schema", (), (), "schema")
    ctes = set()
    declarations = ()
    start = 0
    if words[0] == "WITH":
        try:
            ctes, start, declarations = _cte(words)
        except IndexError, ValueError:
            return unknown
    if start >= len(words):
        return unknown
    action = words[start]
    if action not in {"SELECT", "INSERT", "UPDATE", "DELETE", "REPLACE"}:
        return unknown
    raw += ["", ""]
    words += ["", ""]
    write = None
    if action != "SELECT":
        i = start + 1
        if words[i] == "OR" and words[i + 1] in _CONFLICT:
            i += 2
        if action in {"INSERT", "REPLACE", "DELETE"}:
            if words[i] != ("FROM" if action == "DELETE" else "INTO"):
                return unknown
            i += 1
        write = i
    reads = set()
    writes = set()
    partial = "\0" in text
    depth = 0
    sources = set()
    for i, word in enumerate(words[:-2]):
        if word == "(":
            depth += 1
        elif word == ")":
            sources.discard(depth)
            depth -= 1
        elif word in _END:
            sources.discard(depth)
        elif word == "FROM":
            sources.add(depth)
        if i == write:
            dest = writes
        elif word in {"FROM", "JOIN"} or (word == "," and depth in sources):
            if i + 1 == write or words[i + 1] == "(":
                continue
            i += 1
            dest = reads
        else:
            continue
        if words[i + 1] == ".":
            if not _identifier(raw[i]):
                partial = True
                continue
            i += 2
        if (
            dest is reads
            and words[i] in {"JSON_EACH", "JSON_TREE"}
            and words[i + 1] == "("
        ):
            continue
        name = _identifier(raw[i])
        if (
            not name
            or words[i + 1] in {".", "\0"}
            or (dest is reads and words[i + 1] == "(")
        ):
            partial = True
        elif name.upper() not in ctes or words[i - 1] == ".":
            dest.add(name)
    if depth:
        return unknown
    if not reads and not writes and (partial or action != "SELECT"):
        return unknown
    op = Operation(
        line,
        action.lower(),
        tuple(sorted(reads)),
        tuple(sorted(writes)),
        "partial" if partial else "resolved",
    )
    if schema is None:
        return op
    op = columns(op, raw, schema, write, start, declarations)
    if not partial and (
        plan := _selector(raw[:-2], schema, getattr(schema, "primary", {}).get)
    ):
        table, key, bindings = plan
        if table in (op.writes or op.reads):
            # Never retain literal values, SQL or request parameters in the graph.
            return op._replace(
                row_keys=((table, key, tuple(kind for kind, _ in bindings)),)
            )
    return op


def record(graph, owner, operation):
    line, _, reads, writes, status = operation[:5]
    graph.database_operations[owner].add(operation)
    for table in reads:
        graph.edge(graph.node("table", table), "queries", owner, line, "inferred")
    for table in writes:
        graph.edge(
            owner,
            "writes_table",
            graph.node("table", table),
            line,
            "inferred",
            reference=True,
        )
    for name in operation.read_columns:
        graph.edge(
            graph.node("sql_column", name), "reads_column", owner, line, "inferred"
        )
    for name in operation.write_columns:
        graph.edge(
            owner,
            "writes_column",
            graph.node("sql_column", name),
            line,
            "inferred",
            reference=True,
        )
    if status == "partial":
        graph.gap(owner, f"partial database dependencies at line {line}")
    if status == "unresolved":
        graph.gap(owner, f"unresolved database operation at line {line}")


METHODS = {
    "execute",
    "executemany",
    "execute_many",
    "fetch",
    "fetch_one",
    "fetch_raw",
    "fetch_val",
}


def operation(call, constants, schema=None):
    expr = (
        call.args[0]
        if call.args
        else next(
            (kw.value for kw in call.keywords if kw.arg in ("sql", "query")), None
        )
    )
    if isinstance(expr, ast.IfExp):
        choices = (expr.body, expr.orelse)
    elif (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.value, ast.Name)
        and isinstance(constants.get(expr.value.id), ast.Dict)
    ):
        choices = constants[expr.value.id].values
    else:
        return analyze(expression(expr, constants), call.lineno, schema)
    variants = {
        analyze(expression(choice, constants), call.lineno, schema)
        for choice in choices
    }
    if variants and len({op[:5] for op in variants}) == 1:
        return combine(variants)
    return analyze(None, call.lineno)


def combine(variants):
    def union(attr):
        return tuple(sorted({name for op in variants for name in getattr(op, attr)}))

    return next(iter(variants))._replace(
        reads=union("reads"),
        row_keys=union("row_keys") if all(op.row_keys for op in variants) else (),
        writes=union("writes"),
        read_columns=union("read_columns"),
        write_columns=union("write_columns"),
        incomplete=any(op.incomplete for op in variants),
        alternatives=len(variants),
        choices=tuple(
            sorted(
                {(v.reads, v.writes, v.read_columns, v.write_columns) for v in variants}
            )
        )
        if len(variants) > 1
        else (),
    )

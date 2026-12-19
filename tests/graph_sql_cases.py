"""Fixture inputs for Sunwell's trusted SQL construction checks.

Read literal SQL fragments from the original modules. Use actual named tuples,
filter results and helper output, never the graph's candidates as inputs.
"""

import ast
from importlib import import_module
from itertools import combinations
from pathlib import Path


def _format(expr, env):
    if isinstance(expr, ast.Constant):
        return expr.value
    if isinstance(expr, ast.Name):
        return env[expr.id]
    if isinstance(expr, ast.JoinedStr):
        return "".join(_format(n, env) for n in expr.values)
    if isinstance(expr, ast.FormattedValue):
        return _format(expr.value, env)
    if isinstance(expr, ast.Attribute):
        return getattr(_format(expr.value, env), expr.attr)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _format(expr.left, env) + _format(expr.right, env)
    if isinstance(expr, ast.IfExp):
        return _format(expr.body if _format(expr.test, env) else expr.orelse, env)
    if isinstance(expr, ast.Call):
        if isinstance(expr.func, ast.Name) and expr.func.id == "_receipts":
            return env["_receipts"](env["tables"])
        if isinstance(expr.func, ast.Attribute) and expr.func.attr == "join":
            return _format(expr.func.value, env).join(env["matches"])
    raise ValueError(f"unhandled SQL fixture at line {expr.lineno}")


def _assignments(tree, name):
    return [
        s.value
        for s in ast.walk(tree)
        if isinstance(s, (ast.Assign, ast.AugAssign))
        and getattr(
            s.target if isinstance(s, ast.AugAssign) else s.targets[0], "id", None
        )
        == name
    ]


def statements(rel, tree, expr):
    module = import_module(".".join(Path(rel).with_suffix("").parts))
    values = vars(module)
    stem = Path(rel).stem
    text = ast.unparse(expr)
    if isinstance(expr, ast.Subscript):
        return list(ast.literal_eval(_assignments(tree, "statements")[0]).values())
    if stem == "document_procedures":
        return [
            _format(expr, dict(values, tables=t))
            for t in (module._PROJECT, module._CHAT)
        ]
    if stem == "sidebar_pins":
        return [
            _format(expr, dict(table=t, column=c))
            for t, c in (
                ("sidebar_project_pins", "project_id"),
                ("sidebar_run_pins", "run_id"),
            )
        ]
    if stem == "channels":
        if "{assignments}" in text:
            fields = module._details(
                dict(
                    topic="example", mission="example", playbook_url="", runbook_url=""
                )
            )
            return [
                _format(
                    expr, dict(assignments=", ".join(key + " = ?" for key in group))
                )
                for size in range(1, len(fields) + 1)
                for group in combinations(fields, size)
            ]
        if text == "query":
            query = next(
                n for n in _assignments(tree, "query") if "ROW_NUMBER" in ast.unparse(n)
            )
            return [
                _format(query, dict(markers="?,?", context=b)) for b in (False, True)
            ]
        return [
            _format(
                expr,
                dict(
                    condition="m.channel_id = ? AND m.thread_id IS ?" + extra,
                    order=order,
                ),
            )
            for extra in ("", " AND m.id = ?")
            for order in ("ASC", "DESC LIMIT ?")
        ]
    if stem in ("inbox", "attention"):
        clauses = ["", "WHERE project_runs.saved_project_id = ?"]
        if stem == "inbox":
            clauses.append(
                "WHERE project_runs.saved_project_id IS NULL AND project_runs.repo_path = ?"
            )
        return [_format(expr, dict(where=c)) for c in clauses]
    if stem == "run_log":
        if "{condition}" in text:
            filed = next(
                n
                for n in _assignments(tree, "filed_chats")
                if isinstance(n, ast.JoinedStr)
            )
            return [
                _format(
                    expr,
                    dict(
                        condition=c,
                        filed_chats=_format(filed, dict(membership_condition=m))
                        if m is not None
                        else "",
                    ),
                )
                for c, m in [
                    ("", None),
                    (
                        "AND project_runs.saved_project_id IS NULL AND project_runs.repo_path = ?",
                        None,
                    ),
                    ("AND project_runs.saved_project_id IS NOT NULL", ""),
                    (
                        "AND project_runs.saved_project_id = ?",
                        "AND membership.project_id = ?",
                    ),
                ]
            ]
        if "{revision_fields}" in text:
            return [
                _format(expr, dict(revision_fields=fields))
                for fields in (
                    "revisions.*",
                    "revisions.turn_id, revisions.digest",
                    "revisions.turn_id, revisions.digest, revisions.tree_oid, revisions.event_cursor",
                )
            ]
        if "join(matches)" in text:
            return [
                _format(
                    expr,
                    dict(
                        matches=["(:status = '' OR status = :status)"]
                        + [f"instr(searchable, :term{i}) > 0" for i in range(count)]
                    ),
                )
                for count in (0, 1, 3)
            ]
        if text == "sql":
            return [
                "SELECT id, settings, status FROM turns WHERE run_id = ? ORDER BY rowid"
                + suffix
                for suffix in ("", " DESC LIMIT 1")
            ]
        return [
            _format(
                expr,
                dict(
                    columns="id, kind, text, turn_id, payload",
                    selection="FROM events WHERE run_id = ? AND kind != 'shell_output'",
                ),
            )
        ]
    if stem == "event_routines" and text in {"attempt_query", "query"}:
        parts = _assignments(tree, text)
        base = next(_format(n, values) for n in parts if isinstance(n, ast.BinOp))
        return [
            base + ast.literal_eval(suffix)
            for suffix in parts
            if isinstance(suffix, ast.Constant)
        ] or [base]
    if text == "scoped_pins":
        expr = _assignments(tree, "scoped_pins")[0]
    return [_format(expr, dict(values, marks="?,?"))]

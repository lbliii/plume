"""Follow statically known record fields in Kida expressions, including loop bodies."""

from typing import Any

from kida import Template

from plume.diagnostics import Report, did_you_mean
from plume.model import PlumeDocument
from plume.types import DictOf, ListOf, OptionalOf, RecordRef, TypeRef


def check_fields(doc: PlumeDocument, template: Template, report: Report) -> None:
    records = doc.record_map()
    offset = doc.layout.first_line - 1
    root = {d.name: d.type for d in doc.data}
    private: set[str] = set()
    outer: set[str] = set()
    reads: dict[str, int] = {}

    def visit(node: Any, scope: dict[str, TypeRef], in_def: bool = False) -> TypeRef | None:
        kind = type(node).__name__
        if kind == "Name":
            if not in_def and node.name not in scope:
                reads.setdefault(node.name, node.lineno + offset)
            return scope.get(node.name)
        if kind == "Def":
            # A parameter can shadow data of a completely different type.
            inner = scope.copy()
            for param in node.params:
                inner.pop(param.name, None)
            for child in node.body:
                visit(child, inner, True)
            return None
        if kind == "For":
            seq = visit(node.iter, scope, in_def)
            if isinstance(seq, OptionalOf):
                seq = seq.inner
            inner = scope.copy()
            for target in getattr(node.target, "items", (node.target,)):
                if type(target).__name__ == "Name":
                    inner.pop(target.name, None)
                    if not in_def:
                        outer.add(target.name)
            if type(node.target).__name__ == "Name" and isinstance(seq, ListOf):
                inner[node.target.name] = seq.item
            if node.test is not None:
                visit(node.test, inner, in_def)
            for child in node.body:
                visit(child, inner, in_def)
            for child in node.empty:
                visit(child, scope.copy(), in_def)
            return None
        if kind in {"Set", "Let"}:
            target = node.target if kind == "Set" else node.name
            if type(target).__name__ != "Name":
                visit(node.value, scope, in_def)
                return None
            name = target.name
            value = visit(node.value, scope, in_def)
            (private if in_def else outer).add(name)
            if value is not None:
                scope[name] = value
            else:
                scope.pop(name, None)
            return None
        if kind in {"Getitem", "Getattr"}:
            obj = visit(node.obj, scope, in_def)
            if isinstance(obj, OptionalOf):
                obj = obj.inner
            if kind == "Getitem":
                visit(node.key, scope, in_def)
                if isinstance(obj, ListOf):
                    return obj.item
                if isinstance(obj, DictOf):
                    return obj.value
                key = getattr(node.key, "value", None)
            else:
                key = node.attr
            if isinstance(obj, RecordRef) and obj.name in records and isinstance(key, str):
                fields = records[obj.name]
                if key not in fields:
                    report.error(
                        "BNG-312",
                        f"{obj.name} has no field {key!r}",
                        node.lineno + offset,
                        did_you_mean(key, list(fields)) or "available fields: " + ", ".join(fields),
                    )
                return fields.get(key)
            return None
        for child in node.iter_child_nodes():
            visit(child, scope, in_def)
        return None

    visit(template.optimized_ast, root.copy())
    for name in sorted(private.intersection(reads) - outer - root.keys() - set(template.environment.globals)):
        report.error(
            "BNG-311",
            f"{name!r} is local to a def",
            reads[name],
            "declare the value in the layout or pass it as page data",
        )

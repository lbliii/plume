"""Follow statically known record fields in Kida expressions, including loop bodies."""

from collections import deque
from collections.abc import Callable
from typing import Any

from kida import Template

from plume.diagnostics import Report, did_you_mean
from plume.model import PlumeDocument
from plume.types import DictOf, ListOf, OptionalOf, RecordRef, TypeRef


type Observer = Callable[[tuple[str, str] | None, str, str, int], None]


def check_fields(doc: PlumeDocument, template: Template, report: Report, *, observe: Observer | None = None) -> None:
    """Optionally report typed reads to the graph using the checker's own scope rules."""
    records = doc.record_map()
    offset = doc.layout.first_line - 1
    root = {d.name: d.type for d in doc.data}
    private: set[str] = set()
    outer: set[str] = set()
    reads: dict[str, int] = {}

    owner = None
    definitions = {}
    pending = deque()
    traced = set()
    if observe:
        definitions = {n.name: n for n in template.optimized_ast.body if type(n).__name__ == "Def"}

    def trace(node, scope, in_def=False):
        nonlocal owner
        assert observe is not None
        kind = type(node).__name__
        if kind in {"Block", "Def"}:
            parent = owner
            owner = (kind.lower(), node.name)
            observe(parent, *owner, node.lineno + offset)
            result = walk(node, scope, in_def)
            owner = parent
            return result
        if kind == "FuncCall" and type(node.func).__name__ == "Name":
            observe(owner, "call", node.func.name, node.lineno + offset)
            definition = definitions.get(node.func.name)
            if definition and node.dyn_args is None and node.dyn_kwargs is None:
                # A local def's parameters shadow page data. Propagate types
                # only from actual arguments, once per distinct signature.
                args = [trace(arg, scope, in_def) for arg in node.args]
                kwargs = {k: trace(v, scope, in_def) for k, v in node.kwargs.items()}
                params = tuple(p.name for p in definition.params)
                bindings = dict(zip(params, args, strict=False)) | kwargs
                signature = (definition.name, tuple(bindings.get(p) for p in params))
                if signature not in traced and len(traced) < 256:
                    traced.add(signature)
                    inner = {k: t for k, t in root.items() if k not in params}
                    inner.update({p: bindings[p] for p in params if bindings.get(p) is not None})
                    pending.append((definition, inner))
                elif signature not in traced:
                    observe(owner, "unresolved", definition.name, node.lineno + offset)
                return None
            if definition:
                observe(owner, "unresolved", definition.name, node.lineno + offset)
        if kind == "Name" and node.name in root and node.name in scope:
            observe(owner, "data", node.name, node.lineno + offset)
        return walk(node, scope, in_def)

    def walk(node: Any, scope: dict[str, TypeRef], in_def: bool = False) -> TypeRef | None:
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
            if observe and isinstance(obj, RecordRef) and obj.name in records:
                if isinstance(key, str) and key in records[obj.name]:
                    observe(owner, "field", f"{obj.name}.{key}", node.lineno + offset)
                elif not isinstance(key, str):
                    observe(owner, "dynamic", obj.name, node.lineno + offset)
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

    visit = trace if observe is not None else walk
    visit(template.optimized_ast, root.copy())
    # Process call chains iteratively. Never execute a def or recurse through
    # an unbounded call graph when inspecting an untrusted page.
    while pending:
        definition, inner = pending.popleft()
        owner = ("def", definition.name)
        for child in definition.body:
            visit(child, inner, True)
    for name in sorted(private.intersection(reads) - outer - root.keys() - set(template.environment.globals)):
        report.error(
            "BNG-311",
            f"{name!r} is local to a def",
            reads[name],
            "declare the value in the layout or pass it as page data",
        )

"""Shared components: .plume files in <app>/_components/, pulled into pages and layouts when Kida compiles them.

    store/
      _components/
        card.plume          defines {% def card(title: str, tone: str = "calm") %}
        panel.plume         may call card
      _layout.plume         calls card(...) with no import
      page.plume            calls panel(...) with no import

A component file is an ordinary Plume file (@plume 1, a title, an @layout) whose layout is only
{% def %} blocks. The file stem is the component name: card.plume must define card. Every def in the
file is a component, so a name may be defined in one file only. Component files take parameters, not
data: no @data, no @interactions, no route.

Pages and layouts just call a component. Plume finds the names they use, and when it hands the layout
to Kida it puts one {% from "components/<file>" import <names> %} in front of the source, on the same
line as the first layout line, so no line number moves. Kida resolves the import through a loader that
holds the component sources, and its own call checking compares each call with the def signature. Plume
turns that into diagnostics (BNG-540 missing prop, BNG-541 unknown prop) and adds an optional check of
the values passed (BNG-543, BNG-544).

Codes (BNG-53x structure, BNG-54x calls):

* 530 _components folder somewhere other than the app root
* 531 component file has data, interactions or a route
* 532 component file does not define a def named like the file
* 533 file name is not lower_snake_case
* 534 two component files define the same name
* 535 a page or layout defines a name that is also a component
* 536 components call each other in a circle
* 537 component name is reserved or a Kida global
* 538 the folder holds a sub-folder
* 539 reserved
* 540 call is missing a required prop
* 541 call passes a prop the component does not declare
* 542 call to a component that does not exist
* 543 a value passed has the wrong type (needs an annotation on the param)
* 544 a value passed may be none
"""

import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Literal

from kida import DictLoader, SandboxedEnvironment
from kida.lexer import LexerError, tokenize
from kida.tokens import TokenType

from plume import layout as layout_mod
from plume import validate
from plume import motion
from plume.diagnostics import Report, did_you_mean
from plume.parser import parse
from plume.types import DictOf, ListOf, OptionalOf, RecordRef, Scalar

COMPONENTS_DIR = "_components"
LOADER_PREFIX = "components/"
_SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")

type TypeMode = Literal["off", "warn", "error"]


@dataclass(frozen=True, slots=True)
class ComponentIssue:
    severity: str
    code: str
    file: str
    message: str
    hint: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    required: bool
    annotation: str | None


@dataclass(frozen=True, slots=True)
class Component:
    name: str
    file: str  # "_components/card.plume"
    module: str  # loader name, "components/card"
    params: tuple[Param, ...]
    line: int


@dataclass(slots=True)
class ComponentCatalog:
    root: Path
    components: dict[str, Component] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)  # loader name -> Kida source (imports included)
    issues: list[ComponentIssue] = field(default_factory=list)
    env: SandboxedEnvironment | None = None
    motion_attrs: dict[str, frozenset[str]] = field(default_factory=dict, init=False)

    # -- loading -----------------------------------------------------------

    @classmethod
    def load(cls, root: str | Path) -> "ComponentCatalog":
        cat = cls(Path(root))
        cat._load()
        return cat

    def _issue(self, severity: str, code: str, file: str, message: str, hint: str | None = None, line: int | None = None) -> None:
        self.issues.append(ComponentIssue(severity, code, file, message, hint, line))

    def _load(self) -> None:
        folder = self.root / COMPONENTS_DIR
        base_env = layout_mod.make_environment()
        reserved = layout_mod.reserved_names(base_env)
        parsed: dict[str, tuple[Path, Any, layout_mod.TagScan]] = {}  # stem -> path, document, scan
        features: dict[str, frozenset[str]] = {}
        if folder.is_dir():
            for path in sorted(folder.iterdir()):
                rel = f"{COMPONENTS_DIR}/{path.name}"
                if path.name.startswith(".") or path.name == "__pycache__":
                    continue
                if path.is_dir():
                    self._issue("error", "BNG-538", rel, "the components folder is flat; it cannot hold a folder", "move the .plume files up into _components/")
                    continue
                if path.suffix != ".plume":
                    continue
                stem = path.stem
                if not _SNAKE.match(stem):
                    fix = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_") or "component"
                    self._issue("error", "BNG-533", rel, f"component file name {stem!r} must be lower_snake_case", f"rename it to {fix}.plume")
                    continue
                report = Report()
                doc = parse(path.read_text(encoding="utf-8"), report, path)
                if doc is not None:
                    features[stem] = motion.check(doc.layout.source, report, doc.layout.first_line)
                self._report(rel, report)
                if doc is None:
                    continue
                if doc.data or doc.types or doc.interactions or doc.meta.route is not None:
                    what = "data" if doc.data or doc.types else "interactions" if doc.interactions else "a route"
                    self._issue("error", "BNG-531", rel, f"a component file cannot have {what}", "components take parameters; remove @data, @interactions and route from the file")
                scan = layout_mod.scan_tags(doc.layout.source)
                if scan.banned:
                    tmp = Report()
                    validate.check_tags(doc, scan, tmp)
                    self._report(rel, tmp)
                    continue
                if stem not in {n for n, _ in scan.defs}:
                    self._issue("error", "BNG-532", rel, f"{rel} does not define a component named {stem!r}", f"add {{% def {stem}(...) %}}...{{% end %}}, or rename the file to match the def", doc.layout.first_line)
                    continue
                parsed[stem] = (path, doc, scan)
        # who defines what
        owner: dict[str, str] = {}
        for stem, (path, doc, scan) in parsed.items():
            for name, lineno in scan.defs:
                rel = f"{COMPONENTS_DIR}/{path.name}"
                line = doc.layout.first_line + lineno - 1
                if name in reserved:
                    self._issue("error", "BNG-537", rel, f"component name {name!r} is reserved", "page, loop and Kida's own globals are taken; pick another name", line)
                elif name in owner:
                    self._issue("error", "BNG-534", rel, f"component {name!r} is already defined in {COMPONENTS_DIR}/{owner[name]}.plume", "a component name can live in one file only; rename one of them", line)
                else:
                    owner[name] = stem
        # who calls whom
        deps: dict[str, set[str]] = {}
        imports: dict[str, str] = {}
        for stem, (path, doc, scan) in parsed.items():
            own = {n for n, _ in scan.defs}
            used = {n for n in references(doc.layout.source, set(owner)) if n not in own}
            deps[stem] = {owner[n] for n in used}
            imports[stem] = import_prefix({n: owner[n] for n in used})
        # Propagate through the same imports that Kida uses, including nested calls.
        parents: dict[str, set[str]] = {}
        for stem, used in deps.items():
            for child in used:
                parents.setdefault(child, set()).add(stem)
        pending_motion = [stem for stem in parsed if features[stem]]
        while pending_motion:
            child = pending_motion.pop()
            for parent in parents.get(child, ()):
                if not features[child] <= features[parent]:
                    features[parent] |= features[child]
                    pending_motion.append(parent)
        self.motion_attrs = {name: features[stem] for name, stem in owner.items() if features[stem]}
        cyclic = _cycles(deps)
        for stem in sorted(cyclic):
            path, doc, _ = parsed[stem]
            self._issue("error", "BNG-536", f"{COMPONENTS_DIR}/{path.name}", f"{stem} is part of a circle of components that call each other: {' -> '.join(cyclic[stem])}", "break the circle; a component may call itself, but not through another component", doc.layout.first_line)
        for stem, (path, doc, scan) in parsed.items():
            self.sources[LOADER_PREFIX + stem] = imports[stem] + doc.layout.source
        self.env = layout_mod.make_environment(loader=DictLoader(self.sources))
        pending = []
        # compile each file on its own; Kida checks calls to the components it imports
        for stem, (path, doc, scan) in parsed.items():
            rel = f"{COMPONENTS_DIR}/{path.name}"
            if stem in cyclic:
                continue
            report = Report()
            template = layout_mod.compile_source(self.env, self.sources[LOADER_PREFIX + stem], LOADER_PREFIX + stem, doc.layout.first_line, report, frozenset(owner))
            if template is not None:
                meta = template.def_metadata()
                called = called_names(template)
                offset = doc.layout.first_line - 1
                known = set(owner) | set(self.env.globals) | {"page"}
                for name, m in meta.items():
                    params = tuple(Param(p.name, p.is_required, p.annotation) for p in m.params)
                    self.components[name] = Component(name, rel, LOADER_PREFIX + stem, params, m.lineno + offset)
                    free = {r.split(".")[0] for r in m.depends_on} - {p.name for p in m.params} - known - set(meta) - scan.assigned
                    for r in sorted(free):
                        if r in called:
                            report.error("BNG-542", f"{r!r} is called like a component, but no component or def has that name", m.lineno + offset, did_you_mean(r, sorted(owner)) or f"add _components/{r}.plume with {{% def {r}(...) %}}")
                            continue
                        hint = did_you_mean(r, [p.name for p in m.params]) or "a component can only read its own parameters"
                        report.error("BNG-311", f"component {name!r} reads {r!r}, which is not one of its parameters", m.lineno + offset, hint)
                pending.append((template, rel, doc.layout.first_line, report))
            else:
                self._report(rel, report)
        # Resolve signatures only once the entire catalog is available.
        for template, rel, first_line, report in pending:
            check_calls(template, self, None, report, first_line, "error", exclude=set())
            self._report(rel, report)
        self.components = {n: c for n, c in self.components.items() if owner.get(n) is not None}

    def _report(self, rel: str, report: Report) -> None:
        for dg in report.diagnostics:
            self._issue(dg.severity, dg.code, rel, dg.message, dg.hint, dg.line)

    # -- using the catalog from a page or layout ---------------------------

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self.components)

    def new_environment(self) -> SandboxedEnvironment:
        """A fresh sandboxed environment that can import the components. One per file: Kida caches by template name."""
        return layout_mod.make_environment(loader=DictLoader(self.sources))

    def referenced(self, source: str) -> set[str]:
        return references(source, set(self.components))

    def prefix_for(self, names: set[str]) -> str:
        return import_prefix({n: self.components[n].module for n in names if n in self.components})


# --- reading the source --------------------------------------------------


def references(source: str, names: set[str]) -> set[str]:
    """Names from names that source uses as a plain name: not an attribute (x.card), not a keyword (card=1), not a def name."""
    if not names:
        return set()
    try:
        tokens = tokenize(source)
    except LexerError:
        return set()
    found: set[str] = set()
    for i, tok in enumerate(tokens):
        if tok.type is not TokenType.NAME or tok.value not in names:
            continue
        prev = tokens[i - 1] if i else None
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if prev is not None and prev.type is TokenType.DOT:
            continue
        if prev is not None and prev.type is TokenType.NAME and prev.value == "def":
            continue
        if nxt is not None and nxt.type is TokenType.ASSIGN and prev is not None and prev.type in (TokenType.LPAREN, TokenType.COMMA):
            continue
        found.add(tok.value)
    return found


def import_prefix(modules: dict[str, str]) -> str:
    """One {% from %} per file, no newline, so line numbers of the layout stay put. modules: name -> loader name or stem."""
    by_module: dict[str, list[str]] = {}
    for name, mod in sorted(modules.items()):
        mod = mod if mod.startswith(LOADER_PREFIX) else LOADER_PREFIX + mod
        by_module.setdefault(mod, []).append(name)
    return "".join(f'{{% from "{mod}" import {", ".join(ns)} %}}' for mod, ns in by_module.items())


def _cycles(deps: dict[str, set[str]]) -> dict[str, list[str]]:
    """Files that sit on a circle of calls between files (a file calling only itself is not a circle)."""
    out: dict[str, list[str]] = {}
    for start in deps:
        stack = [(start, [start])]
        seen: set[str] = set()
        while stack:
            node, path = stack.pop()
            for nxt in sorted(deps.get(node, ())):
                if nxt == start:
                    out.setdefault(start, path + [start])
                elif nxt not in seen:
                    seen.add(nxt)
                    stack.append((nxt, path + [nxt]))
    return out


# --- checking calls --------------------------------------------------------


def _children(v: Any) -> Iterator[Any]:
    if isinstance(v, (list, tuple)):
        for x in v:
            yield from _children(x)
    elif isinstance(v, dict):
        for x in v.values():
            yield from _children(x)
    elif hasattr(v, "lineno"):
        yield v


def _nodes(node: Any) -> Iterator[Any]:
    """The node and every node under it (Kida's AST nodes are dataclasses or slot classes)."""
    yield node
    if dataclasses.is_dataclass(node) and not isinstance(node, type):
        values = [getattr(node, f.name, None) for f in dataclasses.fields(node)]
    else:
        values = [getattr(node, s, None) for s in getattr(node, "__slots__", ())]
    for v in values:
        for child in _children(v):
            yield from _nodes(child)


def called_names(template: Any) -> set[str]:
    """Every name the template calls as a function: card(...) and {% call card(...) %}."""
    out: set[str] = set()
    for n in _nodes(template.optimized_ast):
        if type(n).__name__ == "FuncCall" and type(n.func).__name__ == "Name":
            out.add(n.func.name)
    return out


_SCALARS = {"str", "int", "float", "bool"}


def _annotation(text: str | None) -> tuple[str, bool] | None:
    """(kind, nullable) for an annotation Plume knows how to check, else None."""
    if not text:
        return None
    t = text.strip()
    nullable = False
    if t.endswith("?"):
        t, nullable = t[:-1].strip(), True
    parts = [p.strip() for p in t.split("|")]
    if len(parts) > 1 and any(p.lower() in ("none", "null") for p in parts):
        nullable = True
        parts = [p for p in parts if p.lower() not in ("none", "null")]
    if len(parts) != 1:
        return None
    base = parts[0].split("[", 1)[0].strip().lower()
    if base in _SCALARS | {"list", "dict", "any"}:
        return base, nullable
    return None


def _value_kind(node: Any, data: dict[str, Any] | None) -> tuple[str, bool] | None:
    """(kind, nullable) of an argument whose type Plume can see, else None."""
    name = type(node).__name__
    if name == "Const":
        v = node.value
        if v is None:
            return "none", True
        if isinstance(v, bool):
            return "bool", False
        if isinstance(v, int):
            return "int", False
        if isinstance(v, float):
            return "float", False
        if isinstance(v, str):
            return "str", False
        return None
    if name == "List":
        return "list", False
    if name == "Dict":
        return "dict", False
    if name == "Name" and data is not None and node.name in data:
        t = data[node.name].type
        nullable = False
        if isinstance(t, OptionalOf):
            t, nullable = t.inner, True
        if isinstance(t, Scalar) and t.name in _SCALARS:
            return t.name, nullable
        if isinstance(t, ListOf):
            return "list", nullable
        if isinstance(t, (DictOf, RecordRef)):
            return "dict", nullable
    return None


def _fits(kind: str, want: str) -> bool:
    return want == "any" or kind == want or (kind == "int" and want == "float")


def check_calls(
    template: Any,
    catalog: "ComponentCatalog | None",
    data: dict[str, Any] | None,
    report: Report,
    first_line: int,
    mode: TypeMode,
    *,
    exclude: set[str],
) -> None:
    """Compare each call to a local or shared component with the def: types of the values passed (BNG-543/544).

    Missing and unknown props come from Kida's own call check (see layout.compile_source). Only values
    Plume can see are checked: literals, and names declared in @data. A param with no annotation is not
    checked. exclude lists names the file defines itself, which are not the shared ones.
    """
    if mode == "off":
        return
    emit = report.error if mode == "error" else report.warn
    signatures = dict(catalog.components) if catalog is not None else {}
    for name, meta in template.def_metadata().items():
        params = tuple(Param(p.name, p.is_required, p.annotation) for p in meta.params)
        line = meta.lineno + first_line - 1
        signatures[name] = Component(name, f"this file at line {line}", "", params, line)
    for n in _nodes(template.optimized_ast):
        if type(n).__name__ != "FuncCall" or type(n.func).__name__ != "Name":
            continue
        comp = signatures.get(n.func.name)
        if comp is None or comp.name in exclude:
            continue
        bound: list[tuple[Param, Any]] = []
        for p, arg in zip(comp.params, n.args):
            bound.append((p, arg))
        by_name = {p.name: p for p in comp.params}
        for key, arg in n.kwargs.items():
            if key in by_name:
                bound.append((by_name[key], arg))
        for p, arg in bound:
            want = _annotation(p.annotation)
            got = _value_kind(arg, data)
            if want is None or got is None:
                continue
            line = first_line + (getattr(arg, "lineno", None) or n.lineno) - 1
            kind, nullable_ok = want
            gkind, gnull = got
            if gkind == "none":
                if not nullable_ok and kind != "any":
                    emit("BNG-543", f"{comp.name}({p.name}=...) gets none, but {p.name} is {p.annotation}", line, f"declared in {comp.file}; make the parameter {kind}? or pass a value")
            elif not _fits(gkind, kind):
                emit("BNG-543", f"{comp.name}({p.name}=...) gets a {gkind}, but {p.name} is {p.annotation}", line, f"declared in {comp.file}")
            elif gnull and not nullable_ok and kind != "any":
                report.warn("BNG-544", f"{comp.name}({p.name}=...) may get none, but {p.name} is {p.annotation}", line, f"declared in {comp.file}; make the parameter {kind}? or give the data a default")


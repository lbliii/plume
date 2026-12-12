"""Analyze, load and render a .plume file."""

import copy
from dataclasses import dataclass
from pathlib import Path

from kida import SandboxedEnvironment, Template

from plume import layout as layout_mod
from plume import validate
from plume.diagnostics import PlumeError, PlumeInputError, PlumeNotFound, PlumeQueryError, Report
from plume.model import PlumeDocument, FileSource, InputSource, LiteralSource, SharedSource
from plume.shared import SharedData
from plume.parser import parse
from plume.types import OptionalOf, check_value, fill_optional, render_type


@dataclass(slots=True)
class Analysis:
    """Everything learned from one pass over a file. document is None if it could not be parsed."""

    report: Report
    document: PlumeDocument | None
    template: Template | None  # the layout alone, compiled; None if it did not compile


def analyze(
    text: str,
    path: Path | None = None,
    *,
    base_dir: Path | None = None,
    check_files: bool = True,
    env: SandboxedEnvironment | None = None,
    shared: SharedData | None = None,
) -> Analysis:
    """Parse and validate without raising. The same checks the Chirp plugin runs."""
    env = env or layout_mod.make_environment()
    report = Report()
    doc = parse(text, report, path)
    if doc is None:
        return Analysis(report, None, None)
    base = base_dir or (path.parent if path else None)
    validate.validate_data(doc, env, base, check_files, report, shared)
    name = (path.name if path else "page") + ".html"
    scan = layout_mod.scan_tags(doc.layout.source)
    template = layout_mod.compile_source(env, doc.layout.source, name, doc.layout.first_line, report)
    if template is not None and validate.check_tags(doc, scan, report):
        validate.validate_layout(doc, template, scan, env, report)
        validate.validate_interactions(doc, template, report)
    return Analysis(report, doc, template)


class Page:
    """A checked .plume file, ready to render.

    >>> page = Page.load("tasks.plume")
    >>> html = page.render()                   # the layout only
    >>> html = page.render_document()          # wrapped in a minimal HTML document
    >>> html = page.render_block("task_list")  # one named block, for fragments
    """

    def __init__(self, document: PlumeDocument, template: Template, env: SandboxedEnvironment, report: Report, base_dir: Path | None, shared: SharedData | None = None) -> None:
        self.document = document
        self._shared = shared
        self.report = report
        self._template = template
        self._env = env
        self._base_dir = base_dir
        self._doc_template: Template | None = None

    @classmethod
    def load(cls, path: str | Path, *, env: SandboxedEnvironment | None = None, shared: SharedData | None = None) -> "Page":
        p = Path(path)
        return cls.from_string(p.read_text(encoding="utf-8"), p, env=env, shared=shared)

    @classmethod
    def from_string(cls, text: str, path: Path | None = None, *, base_dir: Path | None = None, env: SandboxedEnvironment | None = None, shared: SharedData | None = None) -> "Page":
        env = env or layout_mod.make_environment()
        result = analyze(text, path, base_dir=base_dir, env=env, shared=shared)
        if not result.report.ok or result.document is None or result.template is None:
            raise PlumeError(result.report, str(path) if path else None)
        return cls(result.document, result.template, env, result.report, base_dir or (path.parent if path else None), shared)

    # -- facts -----------------------------------------------------------

    @property
    def title(self) -> str:
        return self.document.meta.title

    @property
    def blocks(self) -> list[str]:
        return self._template.list_blocks()

    @property
    def interactions(self):
        return self.document.interactions

    # -- data ------------------------------------------------------------

    def query_inputs(self, query: dict[str, str] | None) -> dict[str, object]:
        """Typed values for this file's query inputs, from ?name=value pairs. Unknown names are ignored."""
        out: dict[str, object] = {}
        for d in self.document.data:
            if isinstance(d.source, InputSource) and d.source.query and query and d.name in query:
                out[d.name] = _from_query(d, query[d.name])
        return out

    def context(self, inputs: dict[str, object] | None = None, *, path: str | None = None, query: dict[str, str] | None = None) -> dict[str, object]:
        """The values the layout renders with: every @data entry plus page.

        query holds the address's ?name=value pairs; query inputs read them, typed.
        Pass the same dict to Chirp's Template(...) or Page(...) to render through Chirp.
        """
        inputs = {**self.query_inputs(query), **(inputs or {})}
        records = self.document.record_map()
        declared = {d.name for d in self.document.data}
        for extra in sorted(set(inputs) - declared):
            raise PlumeInputError(f"unknown input {extra!r}; declared data: {', '.join(sorted(declared)) or 'none'}")
        ctx: dict[str, object] = {}
        given = {d.name: inputs.get(d.name, getattr(d.source, 'default', None)) for d in self.document.data if isinstance(d.source, InputSource)}
        for d in self.document.data:
            src = d.source
            if isinstance(src, LiteralSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} is written in the file and cannot be passed in")
                value = copy.deepcopy(src.value)
            elif isinstance(src, FileSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} comes from {src.path} and cannot be passed in")
                if self._base_dir is None:
                    raise PlumeInputError(f"{d.name!r} reads {src.path}, but this page has no folder")
                value = validate.read_json(self._base_dir, src.path)
                for pname in src.pick or ():
                    key = given.get(pname)
                    if not isinstance(value, dict) or key not in value:
                        raise PlumeNotFound(f"{src.path} has no entry {key!r} for {d.name}")
                    value = value[key]
            elif isinstance(src, SharedSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} comes from shared {src.name!r} and cannot be passed in")
                if self._shared is None or not self._shared.has(src.name):
                    raise PlumeInputError(f"{d.name!r} reads shared {src.name!r}, but no app _data/ folder supplies it")
                value = self._shared.get(src.name)  # a copy: renders never change the snapshot
                for pname in src.pick or ():
                    key = given.get(pname)
                    if not isinstance(value, dict) or key not in value:
                        raise PlumeNotFound(f"_data/{src.name} has no entry {key!r} for {d.name}")
                    value = value[key]
            else:
                assert isinstance(src, InputSource)
                if d.name in inputs:
                    value = inputs[d.name]
                elif src.has_default:
                    value = copy.deepcopy(src.default)
                elif isinstance(d.type, OptionalOf):
                    value = None
                else:
                    raise PlumeInputError(f"input {d.name!r} ({render_type(d.type)}) is required")
            problems = check_value(value, d.type, records, d.name)
            if problems:
                raise PlumeInputError("; ".join(problems[:3]))
            ctx[d.name] = fill_optional(value, d.type, records)
        meta = self.document.meta
        ctx["page"] = {"title": meta.title, "lang": meta.lang, "description": meta.description, "route": meta.route, "path": path}
        return ctx

    # -- rendering -------------------------------------------------------

    def render(self, inputs: dict[str, object] | None = None, *, path: str | None = None, query: dict[str, str] | None = None) -> str:
        return self._template.render(**self.context(inputs, path=path, query=query))

    def render_block(self, name: str, inputs: dict[str, object] | None = None) -> str:
        if name not in self.blocks:
            raise KeyError(f"no block {name!r}; blocks: {', '.join(self.blocks) or 'none'}")
        return self._template.render_block(name, **self.context(inputs))

    def render_document(self, inputs: dict[str, object] | None = None) -> str:
        return self.document_template().render(**self.context(inputs))

    def template_source(self) -> str:
        """The standalone page as plain Kida source, for hosts that own a Kida environment."""
        return layout_mod.wrap_document(self.document.layout.source)

    def document_template(self) -> Template:
        if self._doc_template is None:
            offset_first_line = self.document.layout.first_line - layout_mod.WRAP_HEAD_LINES
            self._doc_template = layout_mod.compile_source(
                self._env, self.template_source(), self._template.name or "page.html", offset_first_line, None
            )
            assert self._doc_template is not None
        return self._doc_template


_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off")


def _from_query(d, raw: str) -> object:
    t = d.type.inner if isinstance(d.type, OptionalOf) else d.type
    kind = getattr(t, "name", "str")
    try:
        if kind == "int":
            return int(raw)
        if kind == "float":
            value = float(raw)
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(raw)
            return value
        if kind == "bool":
            low = raw.strip().lower()
            if low in _TRUE:
                return True
            if low in _FALSE:
                return False
            raise ValueError(raw)
    except ValueError:
        raise PlumeQueryError(f"?{d.name}={raw[:40]!r} is not a valid {kind}") from None
    return raw

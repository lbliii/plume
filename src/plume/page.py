"""Analyze, load and render a .plume file."""

import copy
from dataclasses import dataclass
from pathlib import Path

from kida import SandboxedEnvironment, Template

from plume import enhance
from plume import layout as layout_mod
from plume import validate
from plume.diagnostics import PlumeError, PlumeInputError, PlumeNotFound, Report
from plume.model import PlumeDocument, FileSource, InputSource, LiteralSource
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
) -> Analysis:
    """Parse and validate without raising. The same checks the Chirp plugin runs."""
    env = env or layout_mod.make_environment()
    report = Report()
    doc = parse(text, report, path)
    if doc is None:
        return Analysis(report, None, None)
    base = base_dir or (path.parent if path else None)
    validate.validate_data(doc, env, base, check_files, report)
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

    def __init__(self, document: PlumeDocument, template: Template, env: SandboxedEnvironment, report: Report, base_dir: Path | None) -> None:
        self.document = document
        self.report = report
        self._template = template
        self._env = env
        self._base_dir = base_dir
        self._doc_template: Template | None = None
        self._live: Template | None = None

    @classmethod
    def load(cls, path: str | Path, *, env: SandboxedEnvironment | None = None) -> "Page":
        p = Path(path)
        return cls.from_string(p.read_text(encoding="utf-8"), p, env=env)

    @classmethod
    def from_string(cls, text: str, path: Path | None = None, *, base_dir: Path | None = None, env: SandboxedEnvironment | None = None) -> "Page":
        env = env or layout_mod.make_environment()
        result = analyze(text, path, base_dir=base_dir, env=env)
        if not result.report.ok or result.document is None or result.template is None:
            raise PlumeError(result.report, str(path) if path else None)
        return cls(result.document, result.template, env, result.report, base_dir or (path.parent if path else None))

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

    def context(self, inputs: dict[str, object] | None = None, *, path: str | None = None) -> dict[str, object]:
        """The values the layout renders with: every @data entry plus page.

        Pass the same dict to Chirp's Template(...) or Page(...) to render through Chirp.
        """
        inputs = dict(inputs or {})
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

    @property
    def render_template(self) -> Template:
        """The template pages render with: the layout with post interactions compiled in."""
        if self._live is None:
            src = enhance.enhance_source(self.document)
            if src == self.document.layout.source:
                self._live = self._template
            else:
                live = layout_mod.compile_source(self._env, src, (self._template.name or "page.html") + ".live", self.document.layout.first_line, None)
                assert live is not None, "compiled post interactions did not compile"
                self._live = live
        return self._live

    def render_with(self, blocks: dict[str, str], ctx: dict[str, object]) -> str:
        """Render with pre-rendered blocks; every block a post replaces is wrapped in region markers."""
        tpl = self.render_template
        merged = {n: enhance.mark(n, tpl.render_block(n, **ctx)) for n in enhance.targets(self.document) if n not in blocks}
        merged.update(blocks)
        return tpl.render_with_blocks(merged, **ctx) if merged else tpl.render(**ctx)

    def render(self, inputs: dict[str, object] | None = None, *, path: str | None = None, csrf_field: str | None = "") -> str:
        """csrf_field=None keeps the CSRF placeholder for a host that fills it later."""
        out = self.render_with({}, self.context(inputs, path=path))
        return out if csrf_field is None else enhance.fill_csrf(out, csrf_field)

    def render_block(self, name: str, inputs: dict[str, object] | None = None, *, path: str | None = None, csrf_field: str = "") -> str:
        if name not in self.blocks:
            raise KeyError(f"no block {name!r}; blocks: {', '.join(self.blocks) or 'none'}")
        return enhance.fill_csrf(self.render_template.render_block(name, **self.context(inputs, path=path)), csrf_field)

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

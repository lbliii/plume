"""Analyze, load and render a .bangle file."""

import copy
from dataclasses import dataclass
from pathlib import Path

from kida import SandboxedEnvironment, Template

from bangle import layout as layout_mod
from bangle import validate
from bangle.diagnostics import BangleError, BangleInputError, Report
from bangle.model import BangleDocument, FileSource, InputSource, LiteralSource
from bangle.parser import parse
from bangle.types import OptionalOf, check_value, fill_optional, render_type


@dataclass(slots=True)
class Analysis:
    """Everything learned from one pass over a file. document is None if it could not be parsed."""

    report: Report
    document: BangleDocument | None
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
    """A checked .bangle file, ready to render.

    >>> page = Page.load("tasks.bangle")
    >>> html = page.render()                   # the layout only
    >>> html = page.render_document()          # wrapped in a minimal HTML document
    >>> html = page.render_block("task_list")  # one named block, for fragments
    """

    def __init__(self, document: BangleDocument, template: Template, env: SandboxedEnvironment, report: Report, base_dir: Path | None) -> None:
        self.document = document
        self.report = report
        self._template = template
        self._env = env
        self._base_dir = base_dir
        self._doc_template: Template | None = None

    @classmethod
    def load(cls, path: str | Path, *, env: SandboxedEnvironment | None = None) -> "Page":
        p = Path(path)
        return cls.from_string(p.read_text(encoding="utf-8"), p, env=env)

    @classmethod
    def from_string(cls, text: str, path: Path | None = None, *, base_dir: Path | None = None, env: SandboxedEnvironment | None = None) -> "Page":
        env = env or layout_mod.make_environment()
        result = analyze(text, path, base_dir=base_dir, env=env)
        if not result.report.ok or result.document is None or result.template is None:
            raise BangleError(result.report, str(path) if path else None)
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

    def context(self, inputs: dict[str, object] | None = None) -> dict[str, object]:
        """The values the layout renders with: every @data entry plus page.

        Pass the same dict to Chirp's Template(...) or Page(...) to render through Chirp.
        """
        inputs = dict(inputs or {})
        records = self.document.record_map()
        declared = {d.name for d in self.document.data}
        for extra in sorted(set(inputs) - declared):
            raise BangleInputError(f"unknown input {extra!r}; declared data: {', '.join(sorted(declared)) or 'none'}")
        ctx: dict[str, object] = {}
        for d in self.document.data:
            src = d.source
            if isinstance(src, LiteralSource):
                if d.name in inputs:
                    raise BangleInputError(f"{d.name!r} is written in the file and cannot be passed in")
                value = copy.deepcopy(src.value)
            elif isinstance(src, FileSource):
                if d.name in inputs:
                    raise BangleInputError(f"{d.name!r} comes from {src.path} and cannot be passed in")
                if self._base_dir is None:
                    raise BangleInputError(f"{d.name!r} reads {src.path}, but this page has no folder")
                value = validate.read_json(self._base_dir, src.path)
            else:
                assert isinstance(src, InputSource)
                if d.name in inputs:
                    value = inputs[d.name]
                elif src.has_default:
                    value = copy.deepcopy(src.default)
                elif isinstance(d.type, OptionalOf):
                    value = None
                else:
                    raise BangleInputError(f"input {d.name!r} ({render_type(d.type)}) is required")
            problems = check_value(value, d.type, records, d.name)
            if problems:
                raise BangleInputError("; ".join(problems[:3]))
            ctx[d.name] = fill_optional(value, d.type, records)
        meta = self.document.meta
        ctx["page"] = {"title": meta.title, "lang": meta.lang, "description": meta.description, "route": meta.route}
        return ctx

    # -- rendering -------------------------------------------------------

    def render(self, inputs: dict[str, object] | None = None) -> str:
        return self._template.render(**self.context(inputs))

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

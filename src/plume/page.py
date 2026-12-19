"""Analyze, load and render a .plume file."""

import copy
import json
import re
from contextlib import contextmanager
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from kida import SandboxedEnvironment, Template, TemplateError

from plume import enhance, local, motion
from plume import components as components_mod
from plume import layout as layout_mod
from plume import regions as regions_mod
from plume import validate
from plume import islands as islands_mod
from plume.diagnostics import PlumeError, PlumeInputError, PlumeNotFound, PlumeQueryError, Report
from plume.model import PlumeDocument, FileSource, InputSource, LiteralSource, LoaderSource, SharedSource
from plume.shared import SharedData
from plume.output import check_contexts, check_links
from plume.parser import parse
from plume.types import OptionalOf, check_value, fill_optional, render_type


@dataclass(slots=True)
class Analysis:
    """Everything learned from one pass over a file. document is None if it could not be parsed."""

    report: Report
    document: PlumeDocument | None
    template: Template | None  # the layout alone, compiled; None if it did not compile
    layout_source: str | None = None  # what Kida compiled: the layout, with component imports in front
    islands: dict[str, dict] | None = None  # island name -> config for chirp.ext.alpine_islands
    motion_attrs: frozenset[str] = frozenset()


def analyze(
    text: str,
    path: Path | None = None,
    *,
    base_dir: Path | None = None,
    check_files: bool = True,
    env: SandboxedEnvironment | None = None,
    island_key_by: str = "path",
    components: "components_mod.ComponentCatalog | None" = None,
    component_types: "components_mod.TypeMode" = "error",
    shared: SharedData | None = None,
) -> Analysis:
    """Parse and validate without raising. The same checks the Chirp plugin runs.

    components is the shared catalog of a route tree; its components can be called with no import.
    component_types is how hard to check the values passed to them: "error", "warn" or "off".
    """
    if components is not None and components.components and env is None:
        env = components.new_environment()
    env = env or layout_mod.make_environment()
    report = Report()
    doc = parse(text, report, path)
    if doc is None:
        return Analysis(report, None, None)
    base = base_dir or (path.parent if path else None)
    validate.validate_data(doc, env, base, check_files, report, shared)
    name = (path.name if path else "page") + ".html"
    scan = layout_mod.scan_tags(doc.layout.source)
    source = doc.layout.source
    motion_attrs = motion.check(source, report, doc.layout.first_line)
    names: frozenset[str] = frozenset()
    if components is not None and components.components:
        names = components.names
        clash = names & ({n for n, _ in scan.defs} | scan.assigned | {d.name for d in doc.data})
        for n in sorted(clash):
            report.error(
                "BNG-535",
                f"{n!r} is also a shared component ({components.components[n].file}), so this file cannot define it",
                doc.layout.first_line,
                "rename it here, or delete the shared one; components and page names share one namespace",
            )
        used = components.referenced(source) - clash
        for component in used:
            motion_attrs |= components.motion_attrs.get(component, frozenset())
        source = components.prefix_for(used) + source
    template = layout_mod.compile_source(env, source, name, doc.layout.first_line, report, names)
    if template is not None and validate.check_tags(doc, scan, report):
        called = frozenset(components_mod.called_names(template))
        validate.validate_layout(doc, template, scan, env, report, names, called)
        check_contexts(doc, report)
        validate.validate_interactions(doc, template, report)
        first = doc.layout.first_line - 1
        regions_mod.check_regions(doc, template, report, {n: ln + first for n, ln in scan.blocks})
        validate.validate_keeps(doc, report)
        validate.validate_live(doc, template, report)
        if names or scan.defs:
            components_mod.check_calls(template, components, doc.data_by_name(), report, doc.layout.first_line, component_types, exclude=set())
        plan = islands_mod.validate_islands(doc, set(template.list_blocks()), report, key_by=island_key_by)
        if plan is not None:
            # compile the rewritten layout: plume-* became Alpine attributes naming generated properties
            prefix = source[:len(source) - len(doc.layout.source)]
            doc = islands_mod.apply_plan(doc, plan)
            source = prefix + doc.layout.source
            template = layout_mod.compile_source(env, source, name, doc.layout.first_line, report, names)
            return Analysis(report, doc, template, layout_source=source, islands=plan.configs, motion_attrs=motion_attrs)
    return Analysis(report, doc, template, layout_source=source, motion_attrs=motion_attrs)


class Page:
    """A checked .plume file, ready to render.

    >>> page = Page.load("tasks.plume")
    >>> html = page.render()                   # the layout only
    >>> html = page.render_document()          # wrapped in a minimal HTML document
    >>> html = page.render_block("task_list")  # one named block, for fragments
    """

    def __init__(
        self,
        document: PlumeDocument,
        template: Template,
        env: SandboxedEnvironment,
        report: Report,
        base_dir: Path | None,
        layout_source: str | None = None,
        shared: SharedData | None = None,
        motion_attrs: frozenset[str] | None = None,
    ) -> None:
        self.document = document
        self.local_config = local.manifest(document)
        self._layout_source = layout_source if layout_source is not None else document.layout.source
        self.motion_attrs = motion_attrs if motion_attrs is not None else motion.check(self._layout_source, report)
        self._shared = shared
        self.report = report
        self._template = template
        self._env = env
        self._base_dir = base_dir
        self._doc_template: Template | None = None
        self._islands: dict[str, dict] = {}
        self._live: Template | None = None

    @cached_property
    def graph(self):
        """Inspect this checked page on demand, using its existing Kida tree."""
        from plume.graph import build

        return build(self)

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
        page = cls(result.document, result.template, env, result.report, base_dir or (path.parent if path else None), shared=shared, motion_attrs=result.motion_attrs)
        page._islands = result.islands or {}
        return page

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

    @property
    def islands(self) -> dict[str, dict]:
        """Compiled islands: name -> the JSON config chirp.ext.alpine_islands registers."""
        return dict(self._islands)

    # -- data ------------------------------------------------------------

    @property
    def loads(self) -> list[tuple[str, LoaderSource]]:
        """(data name, source) for every entry that a Python loader fills."""
        return [(d.name, d.source) for d in self.document.data if isinstance(d.source, LoaderSource)]

    def input_values(self, inputs: dict[str, object] | None = None) -> dict[str, object]:
        """Every input of this file with its default or None filled in (what loader args read)."""
        inputs = inputs or {}
        out: dict[str, object] = {}
        for d in self.document.data:
            if isinstance(d.source, InputSource):
                if d.name in inputs:
                    out[d.name] = inputs[d.name]
                elif d.source.has_default:
                    out[d.name] = copy.deepcopy(d.source.default)
                else:
                    out[d.name] = None
        return out

    def query_inputs(self, query: dict[str, str] | None) -> dict[str, object]:
        """Typed values for this file's query inputs, from ?name=value pairs. Unknown names are ignored."""
        out: dict[str, object] = {}
        for d in self.document.data:
            if isinstance(d.source, InputSource) and d.source.query and query and d.name in query:
                out[d.name] = _from_query(d, query[d.name])
        return out

    def context(self, inputs: dict[str, object] | None = None, *, path: str | None = None, query: dict[str, str] | None = None, loaded: Mapping[str, object] | None = None, overrides: dict[str, object] | None = None) -> dict[str, object]:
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
        overrides = overrides or {}
        for d in self.document.data:
            src = d.source
            if d.name in overrides:
                value = overrides[d.name]
            elif isinstance(src, LiteralSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} is written in the file and cannot be passed in")
                value = copy.deepcopy(src.value)
            elif isinstance(src, FileSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} comes from {src.path} and cannot be passed in")
                if self._base_dir is None:
                    raise PlumeInputError(f"{d.name!r} reads {src.path}, but this page has no folder")
                try:
                    value = validate.read_json(self._base_dir, src.path)
                except json.JSONDecodeError as exc:
                    raise PlumeInputError(
                        f"{d.name}: invalid JSON in {src.path} at line {exc.lineno}, column {exc.colno}: {exc.msg}"
                    ) from exc
                except (OSError, ValueError) as exc:
                    raise PlumeInputError(f"{d.name}: cannot read {src.path} ({type(exc).__name__})") from exc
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
            elif isinstance(src, LoaderSource):
                if d.name in inputs:
                    raise PlumeInputError(f"{d.name!r} comes from loader {src.name!r} and cannot be passed in")
                if loaded is None or d.name not in loaded:
                    raise PlumeInputError(f"{d.name!r} comes from loader {src.name!r}; render through a route tree with loaders, or pass loaded=")
                value = loaded[d.name]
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
                origin = f"{src.path}: " if isinstance(src, FileSource) and d.name not in overrides else ""
                raise PlumeInputError(origin + "; ".join(problems[:3]))
            ctx[d.name] = fill_optional(value, d.type, records)
        meta = self.document.meta
        ctx["page"] = {"title": meta.title, "lang": meta.lang, "description": meta.description, "route": meta.route, "path": path}
        return ctx

    # -- live data -------------------------------------------------------

    @property
    def live(self):
        return self.document.live

    def live_sub(self, name: str):
        for sub in self.document.live:
            if sub.name == name:
                return sub
        raise KeyError(f"no live entry {name!r}; live entries: {', '.join(s.name for s in self.document.live) or 'none'}")

    def live_topics(self, inputs: dict[str, object] | None = None) -> dict[str, str]:
        """Live entry name -> concrete topic, with placeholders filled from inputs."""
        from plume.live import resolve_topic

        values = self.input_values(inputs)  # topic placeholders must be inputs
        return {sub.name: resolve_topic(sub.topic, values) for sub in self.document.live}

    def live_check(self, name: str):
        """A payload check for one live entry: returns a list of problems, empty when the payload fits."""
        sub = self.live_sub(name)
        decl = self.document.data_by_name()[sub.data]
        records = self.document.record_map()
        return lambda payload: check_value(payload, decl.type, records, f"{sub.name} payload")

    def render_live(self, name: str, payload: object, inputs: dict[str, object] | None = None, *, path: str | None = None, loaded: Mapping[str, object] | None = None) -> str:
        """Render the block of one live entry with payload as its data entry."""
        sub = self.live_sub(name)
        ctx = self.context(inputs, path=path, loaded=loaded, overrides={sub.data: payload})
        with self._render_errors():
            return check_links(self._template.render_block(sub.block, **ctx))

    # -- rendering -------------------------------------------------------

    @property
    def render_template(self) -> Template:
        """The template pages render with: the layout with post interactions compiled in."""
        if self._live is None:
            src = enhance.enhance_source(self.document)
            if src == self.document.layout.source:
                self._live = self._template
            else:
                # keep the shared-component imports that analyze() put in front of the layout
                own = self.document.layout.source
                full = self._layout_source
                prefix = full[: len(full) - len(own)] if full.endswith(own) else ""
                live = layout_mod.compile_source(self._env, prefix + src, (self._template.name or "page.html") + ".live", self.document.layout.first_line, None)
                assert live is not None, "compiled post interactions did not compile"
                self._live = live
        return self._live

    @contextmanager
    def _render_errors(self, wrapper_lines: int = 0):
        """Translate Kida's layout locations to the file the author edits."""
        try:
            yield
        except TemplateError as exc:
            line = getattr(exc, "lineno", None)
            source = self.document.path or Path("page.plume")
            name = getattr(exc, "template_name", None)
            if name and name.startswith("components/"):
                # Shared components have a separate source, not this page's offset.
                source = Path("_components") / (name.removeprefix("components/") + ".plume")
                line = None
            elif line is not None:
                line += self.document.layout.first_line - 1 - wrapper_lines
                if line < self.document.layout.first_line:
                    line = None
            message = getattr(exc, "message", None) or str(exc).splitlines()[0]
            hint = getattr(exc, "suggestion", None)
            report = Report()
            report.error("BNG-315", re.sub(r"\x1b\[[0-9;]*m", "", message), line, hint)
            raise PlumeError(report, str(source)) from exc

    def render_with(self, blocks: dict[str, str], ctx: dict[str, object]) -> str:
        """Render with pre-rendered blocks; every block a post replaces is wrapped in region markers."""
        with self._render_errors():
            tpl = self.render_template
            merged = {n: enhance.mark(n, tpl.render_block(n, **ctx)) for n in enhance.targets(self.document) if n not in blocks}
            merged.update(blocks)
            return check_links(tpl.render_with_blocks(merged, **ctx) if merged else tpl.render(**ctx))

    def render(self, inputs: dict[str, object] | None = None, *, path: str | None = None, query: dict[str, str] | None = None, loaded: Mapping[str, object] | None = None, csrf_field: str | None = "") -> str:
        """csrf_field=None keeps the CSRF placeholder for a host that fills it later."""
        out = self.render_with({}, self.context(inputs, path=path, query=query, loaded=loaded))
        return out if csrf_field is None else enhance.fill_csrf(out, csrf_field)

    def render_block(self, name: str, inputs: dict[str, object] | None = None, *, path: str | None = None, query: dict[str, str] | None = None, loaded: Mapping[str, object] | None = None, csrf_field: str = "") -> str:
        if name not in self.blocks:
            raise KeyError(f"no block {name!r}; blocks: {', '.join(self.blocks) or 'none'}")
        with self._render_errors():
            return check_links(enhance.fill_csrf(self.render_template.render_block(name, **self.context(inputs, path=path, query=query, loaded=loaded)), csrf_field))

    def render_document(self, inputs: dict[str, object] | None = None) -> str:
        with self._render_errors(layout_mod.WRAP_HEAD_LINES):
            return check_links(self.document_template().render(**self.context(inputs)))

    def template_source(self) -> str:
        """The standalone page as plain Kida source, for hosts that own a Kida environment."""
        body = local.wrap(self._layout_source, self.local_config)
        if self.motion_attrs:
            body += motion.inline(
                motion.NAVIGATION in self.motion_attrs,
                timeline=motion.TIMELINE in self.motion_attrs,
                layout=motion.LAYOUT in self.motion_attrs,
            )
        return layout_mod.wrap_document(body + (local.runtime_tag() if self.local_config else ""))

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

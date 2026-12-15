"""Meaning checks. Each function adds diagnostics to a Report and returns nothing."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from kida import Template, SandboxedEnvironment

from plume.local import bindings
from plume.diagnostics import Report, did_you_mean
from plume.shared import SharedData, ref_problem
from plume.layout import TagScan, reserved_names
from plume.model import (
    PlumeDocument,
    FileSource,
    SharedSource,
    InputSource,
    LiteralSource,
    LoaderSource,
    PostEffect,
    SetEffect,
    ToggleEffect,
)
from plume.types import (
    ListOf,
    OptionalOf,
    RecordRef,
    Scalar,
    check_value,
    referenced_records,
    render_type,
)

_SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")
_RECORD = re.compile(r"^[A-Z][A-Za-z0-9]*$")
EVENTS = ("submit", "click", "change", "input")
SWAPS = ("innerHTML", "outerHTML", "textContent", "beforebegin", "afterbegin", "beforeend", "afterend", "delete", "none")
PAGE_FIELDS = ("title", "lang", "description", "route", "path")
_START_TAG = re.compile(r"<([A-Za-z][\w-]*)\b([^<>]*?)>", re.S)
_ID_ATTR = re.compile(r"""\bid\s*=\s*["']([^"'{}]+)["']""")


# --- @data --------------------------------------------------------------


def validate_data(doc: PlumeDocument, env: SandboxedEnvironment, base_dir: Path | None, check_files: bool, report: Report, shared: SharedData | None = None) -> None:
    records = doc.record_map()
    for rec in doc.types:
        if not _RECORD.match(rec.name):
            report.error("BNG-220", f"record name {rec.name!r} must start with a capital letter", rec.line, "for example: Task")
        for fname, ftype in rec.fields:
            if not _SNAKE.match(fname):
                report.error("BNG-221", f"field {rec.name}.{fname} must be lower_snake_case", rec.line)
            _check_refs(ftype, records, f"{rec.name}.{fname}", rec.line, report)

    reserved = reserved_names(env)
    for d in doc.data:
        if not _SNAKE.match(d.name):
            report.error("BNG-222", f"data name {d.name!r} must be lower_snake_case", d.line)
        if d.name in reserved:
            report.error("BNG-223", f"data name {d.name!r} is reserved", d.line, "pick another name; page, loop and Kida's own globals are taken")
        _check_refs(d.type, records, d.name, d.line, report)
        if d.state:
            inner = d.type.inner if isinstance(d.type, OptionalOf) else d.type
            if not isinstance(d.source, LiteralSource):
                report.error("BNG-224", f"{d.name}: state = true needs a value written in the file", d.line, "state starts from a literal value")
            if not (isinstance(inner, Scalar) and inner.name != "any"):
                report.error("BNG-225", f"{d.name}: state must be str, int, float or bool", d.line)
        _check_source(d, records, base_dir, check_files, report, shared)
        if isinstance(d.source, LoaderSource):
            for aname in d.source.args:
                target = doc.data_by_name().get(aname)
                if target is None or not isinstance(target.source, InputSource):
                    report.error("BNG-252", f"{d.name}: args names {aname!r}, which must be an input of this file", d.line, f"declare [{aname}] with input = true (a route parameter, a query input or a host value)")
        if isinstance(d.source, (FileSource, SharedSource)) and d.source.pick is not None:
            for pname in d.source.pick:
                target = doc.data_by_name().get(pname)
                if target is None or not isinstance(target.source, InputSource) or render_type(target.type) not in ("str", "str?"):
                    report.error("BNG-232", f"{d.name}: pick names {pname!r}, which must be a str input of this file", d.line, f'declare [{pname}] with type = "str" and input = true')
                elif target.source.query:
                    report.error("BNG-243", f"{d.name}: pick names {pname!r}, which is a query input", d.line, "pick by a route parameter folder, so every entry has its own address that plume check can list")
        if isinstance(d.source, InputSource) and d.source.query:
            _check_query_input(d, report)


QUERY_TYPES = ("str", "int", "float", "bool")


def _check_query_input(d, report: Report) -> None:
    inner = d.type.inner if isinstance(d.type, OptionalOf) else d.type
    if not (isinstance(inner, Scalar) and inner.name in QUERY_TYPES):
        report.error("BNG-244", f"{d.name}: a query input must be str, int, float or bool (optional allowed), not {render_type(d.type)}", d.line, "the address carries text; keep structured data in _data/ and pick it by a key")
    elif not d.source.has_default and not isinstance(d.type, OptionalOf):
        report.error("BNG-245", f"{d.name}: a query input needs a default or an optional type", d.line, f"a link without ?{d.name}= must still render; add default = ... or write type = \"{render_type(d.type)}?\"")


def _check_refs(t, records, where, line, report) -> None:
    for name in referenced_records(t):
        if name not in records:
            report.error("BNG-226", f"{where}: unknown record {name}", line, did_you_mean(name, list(records)) or f"declare it with [types.{name}]")


def _check_source(d, records, base_dir: Path | None, check_files: bool, report: Report, shared: SharedData | None = None) -> None:
    src = d.source
    if isinstance(src, SharedSource):
        _check_shared(d, records, check_files, report, shared)
        return
    if isinstance(src, LiteralSource):
        for p in check_value(src.value, d.type, records, d.name):
            report.error("BNG-227", p, d.line)
    elif isinstance(src, InputSource):
        if src.has_default:
            for p in check_value(src.default, d.type, records, f"{d.name} default"):
                report.error("BNG-227", p, d.line)
    elif isinstance(src, FileSource):
        problem = file_problem(src.path)
        if problem:
            report.error("BNG-228", f"{d.name}: {problem}", d.line, "files must be .json, written as a relative path inside the page's folder; for data many folders read, put it in _data/ and write shared = \"name\"")
            return
        if not check_files:
            return
        if base_dir is None:
            report.error("BNG-229", f"{d.name}: file sources need to know the page's folder", d.line, "load the page from a path, or pass base_dir")
            return
        try:
            value = read_json(base_dir, src.path)
        except FileNotFoundError:
            report.error("BNG-230", f"{d.name}: file {src.path!r} not found next to the page", d.line)
            return
        except (ValueError, OSError) as e:
            report.error("BNG-231", f"{d.name}: cannot read {src.path!r}: {e}", d.line)
            return
        if src.pick is not None:
            leaves = [(".".join(path), v) for path, v in _leaves(value, len(src.pick))]
            if not isinstance(value, dict):
                report.error("BNG-233", f"{d.name}: pick needs {src.path} to hold a JSON object keyed by {', '.join(src.pick)}", d.line)
                return
            problems = [p for k, v in leaves for p in check_value(v, d.type, records, f"{d.name}[{k}]")]
        else:
            problems = check_value(value, d.type, records, d.name)
        for p in problems[:5]:
            report.error("BNG-227", p, d.line, f"the file {src.path} does not match type {render_type(d.type)}")


def _check_shared(d, records, check_files: bool, report: Report, shared: SharedData | None) -> None:
    src = d.source
    problem = ref_problem(src.name)
    if problem:
        report.error("BNG-246", f"{d.name}: {problem}", d.line)
        return
    if not check_files:
        return
    if shared is None:
        report.error("BNG-247", f"{d.name}: shared = {src.name!r} only works inside an app folder", d.line, "check or serve the app folder (plume check DIR), so Plume can find its _data/ folder")
        return
    shared.used.add(src.name)
    if src.name in shared.broken:
        return  # the folder scan already reported why the file did not load
    if not shared.has(src.name):
        report.error("BNG-248", f"{d.name}: no shared file {src.name!r} in _data/", d.line, shared.missing_hint(src.name))
        return
    value = shared.peek(src.name)
    where = f"_data/{src.name}"
    if src.pick is not None:
        if not isinstance(value, dict):
            report.error("BNG-233", f"{d.name}: pick needs {where} to hold an object keyed by {', '.join(src.pick)}", d.line)
            return
        leaves = [(".".join(path), v) for path, v in _leaves(value, len(src.pick))]
        problems = [p for k, v in leaves for p in check_value(v, d.type, records, f"{d.name}[{k}]")]
    else:
        problems = check_value(value, d.type, records, d.name)
    for p in problems[:5]:
        report.error("BNG-227", p, d.line, f"the shared file {where} does not match type {render_type(d.type)}")


def file_problem(path: str) -> str | None:
    p = Path(path)
    if p.is_absolute() or ".." in p.parts:
        return f"file path {path!r} must stay inside the page's folder"
    if p.suffix != ".json":
        return f"file {path!r} must be a .json file"
    return None


_snapshot: ContextVar[dict[tuple[Path, str], object] | None] = ContextVar(
    "plume_json_snapshot", default=None
)


@contextmanager
def json_snapshot():
    """Read each file once per synchronous batch. Never cache across host requests."""
    token = _snapshot.set({})
    try:
        yield
    finally:
        _snapshot.reset(token)


def read_json(base_dir: Path, path: str) -> object:
    snapshot = _snapshot.get()
    key = (base_dir, path)
    if snapshot is not None and key in snapshot:
        return snapshot[key]
    base = base_dir.resolve()
    full = (base / path).resolve()
    full.relative_to(base)  # raises ValueError when a symlink escapes the folder
    value = json.loads(full.read_text(encoding="utf-8"))
    if snapshot is not None:
        snapshot[key] = value
    return value


# --- @layout ------------------------------------------------------------


def check_tags(doc: PlumeDocument, scan: TagScan, report: Report) -> bool:
    """Tag-level rules that need no Kida analysis. False means the layout cannot be analysed further."""
    first = doc.layout.first_line
    for tag, lineno in scan.banned:
        report.error(
            "BNG-303",
            f"{{% {tag} %}} is not allowed in a Plume layout",
            first + lineno - 1,
            "a Plume file is one self-contained page; write the markup inline or use {% def %} for reuse",
        )
    seen: set[str] = set()
    for name, lineno in scan.blocks:
        if not _SNAKE.match(name):
            report.error("BNG-304", f"block name {name!r} must be lower_snake_case", first + lineno - 1)
        if name in seen:
            report.error("BNG-305", f"block {name!r} is defined twice", first + lineno - 1)
        seen.add(name)
    return not scan.banned


def validate_layout(
    doc: PlumeDocument,
    template: Template,
    scan: TagScan,
    env: SandboxedEnvironment,
    report: Report,
    components: frozenset[str] = frozenset(),
    called: frozenset[str] = frozenset(),
) -> None:
    first = doc.layout.first_line
    lines = doc.layout.source.split("\n")

    def line_of(word: str) -> int | None:
        rx = re.compile(rf"\b{re.escape(word)}\b")
        for i, text in enumerate(lines):
            if rx.search(text):
                return first + i
        return None

    data = doc.data_by_name()
    records = doc.record_map()
    local = set(template.list_defs()) | set(template.list_blocks()) | scan.assigned | set(env.globals.keys()) | set(components)
    used_roots: set[str] = set()
    for path in sorted(template.depends_on()):
        root, *rest = path.split(".")
        if root in local and root not in data:
            continue
        used_roots.add(root)
        if root == "page":
            if rest and rest[0] not in PAGE_FIELDS:
                report.error("BNG-314", f"page.{rest[0]} does not exist", line_of("page"), did_you_mean(rest[0], PAGE_FIELDS) or "page has title, lang, description, route, path")
            continue
        decl = data.get(root)
        if decl is None and root in called:
            hint = did_you_mean(root, sorted(components)) or f"add _components/{root}.plume with {{% def {root}(...) %}}, or define {root} in this file"
            report.error("BNG-542", f"{root!r} is called like a component, but no component or def has that name", line_of(root), hint)
            continue
        if decl is None:
            hint = did_you_mean(root, list(data) + list(local)) or f"declare {root} under @data, or define it with {{% let {root} = ... %}}"
            report.error("BNG-311", f"layout reads {root!r} but @data does not declare it", line_of(root), hint)
            continue
    from plume.fields import check_fields

    check_fields(doc, template, report)
    referenced_by_interactions = {e.state for i in doc.interactions for e in [i.effect] if isinstance(e, SetEffect | ToggleEffect)}
    referenced_by_interactions.update(
        name for d in doc.data if isinstance(d.source, FileSource) for name in d.source.pick or ()
    )
    referenced_by_loaders = {a for d in doc.data if isinstance(d.source, LoaderSource) for a in d.source.args}
    from plume.live import placeholders as _placeholders

    referenced_by_interactions |= {s.data for s in doc.live} | {ph for s in doc.live for ph in _placeholders(s.topic)}
    for d in doc.data:
        if d.name not in used_roots and d.name not in referenced_by_interactions and d.name not in referenced_by_loaders and d.name not in reserved_names(env):
            report.warn("BNG-313", f"{d.name!r} is declared but the layout never reads it", d.line, "remove it, or use it in the layout")


# --- @interactions ------------------------------------------------------


def find_elements(layout_source: str, first_line: int) -> dict[str, tuple[str, str, int]]:
    """Static id -> (tag, attribute text, file line). Best-effort: ids inside {{ }} are invisible."""
    out: dict[str, tuple[str, str, int]] = {}
    for m in _START_TAG.finditer(layout_source):
        id_m = _ID_ATTR.search(m.group(2))
        if id_m:
            line = first_line + layout_source.count("\n", 0, m.start())
            out.setdefault(id_m.group(1), (m.group(1).lower(), m.group(2), line))
    return out


def validate_interactions(doc: PlumeDocument, template: Template, report: Report) -> None:
    bound = bindings(doc.layout.source)
    elements = find_elements(doc.layout.source, doc.layout.first_line)
    blocks = set(template.list_blocks())
    data = doc.data_by_name()
    records = doc.record_map()
    seen: dict[tuple[str, str], str] = {}
    for it in doc.interactions:
        line = it.line
        if not _SNAKE.match(it.name):
            report.error("BNG-410", f"interaction name {it.name!r} must be lower_snake_case", line)
        if it.on not in EVENTS:
            report.error("BNG-411", f"{it.name}: unknown event {it.on!r}", line, did_you_mean(it.on, EVENTS) or "events: " + ", ".join(EVENTS))
        el = elements.get(it.element)
        if el is None:
            report.error(
                "BNG-412",
                f"{it.name}: no element with id {it.element!r} in the layout",
                line,
                did_you_mean(it.element, list(elements)) or 'add id="..." to the element; ids must be written out, not computed',
            )
        else:
            tag, attrs, _ = el
            if it.on == "submit" and tag != "form":
                report.error("BNG-413", f"{it.name}: submit needs a <form>, but #{it.element} is a <{tag}>", line)
            if it.on in ("change", "input") and tag not in ("input", "select", "textarea", "form"):
                report.error("BNG-413", f"{it.name}: {it.on} needs an input, select, textarea or form, but #{it.element} is a <{tag}>", line)
        key = (it.element, it.on)
        if key in seen:
            report.error("BNG-420", f"{it.name}: #{it.element} already handles {it.on} in {seen[key]!r}", line, "one interaction per element and event")
        seen[key] = it.name

        eff = it.effect
        if isinstance(eff, PostEffect):
            if not eff.path.startswith("/") or eff.path.startswith("//") or re.search(r"\s", eff.path):
                report.error("BNG-414", f"{it.name}: path {eff.path!r} must be a site path that starts with a single /", line)
            if eff.replace not in blocks:
                report.error(
                    "BNG-415",
                    f"{it.name}: replace names block {eff.replace!r}, which the layout does not define",
                    line,
                    did_you_mean(eff.replace, list(blocks)) or "wrap the part that changes in {% block name %}...{% end %}",
                )
            if eff.swap is not None and eff.swap not in SWAPS:
                report.error("BNG-416", f"{it.name}: unknown swap {eff.swap!r}", line, "swaps: " + ", ".join(SWAPS))
            if eff.reset and it.on != "submit":
                report.error("BNG-423", f"{it.name}: reset only goes with on = \"submit\"", line, "reset clears a form after it sends")
            if el is not None and it.on == "click" and el[0] != "button":
                report.warn(
                    "BNG-424",
                    f"{it.name}: click post on a <{el[0]}>; use a <button>",
                    el[2],
                    "put the button in a plain method=\"post\" form, or give it formaction, so it works with no JavaScript",
                )
            if el is not None and el[0] == "form":
                attrs = el[1]
                has_method = re.search(r"""method\s*=\s*["']post["']""", attrs, re.I)
                action_m = re.search(r"""action\s*=\s*["']([^"']*)["']""", attrs)
                written = re.sub(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}", r"{\1}", action_m.group(1)) if action_m else None
                has_action = written == eff.path
                if not (has_method and has_action):
                    report.warn(
                        "BNG-421",
                        f"{it.name}: <form id={it.element!r}> has no plain method=\"post\" action=\"{eff.path}\"",
                        el[2],
                        "add them so the form still works with no JavaScript; the interaction only upgrades it",
                    )
        else:
            decl = data.get(eff.state)
            if decl is None or not decl.state:
                hint = did_you_mean(eff.state, [d.name for d in doc.data if d.state]) or "mark the data entry with state = true"
                report.error("BNG-417", f"{it.name}: {eff.state!r} is not a state entry in @data", line, hint)
            elif isinstance(eff, SetEffect):
                for p in check_value(eff.to, decl.type, records, f"{it.name}.to"):
                    report.error("BNG-418", p, line)
            elif isinstance(eff, ToggleEffect):
                inner = decl.type.inner if isinstance(decl.type, OptionalOf) else decl.type
                if inner != Scalar("bool"):
                    report.error("BNG-419", f"{it.name}: toggle needs a bool state, but {decl.name} is {render_type(decl.type)}", line)
            if eff.state not in bound:
                report.warn("BNG-422", f"{it.name}: no browser binding for {eff.state!r}", line,
                            "add data-plume-text, data-plume-show, data-plume-expanded or data-plume-pressed, or use a registered post action")
            elif decl and bound[eff.state] - {"text"} and decl.type != Scalar("bool"):
                report.error("BNG-425", f"{it.name}: visibility and button bindings require bool state", line)


def _leaves(value: object, depth: int) -> list[tuple[list[str], object]]:
    """Entries depth levels down a nested JSON object. Non-objects on the way are skipped by the caller's type check."""
    if depth == 0 or not isinstance(value, dict):
        return [([], value)]
    return [([str(k), *rest], leaf) for k, v in value.items() for rest, leaf in _leaves(v, depth - 1)]


# --- @keep --------------------------------------------------------------

KEEP_FIELD_TAGS = ("input", "textarea", "select", "form")
_TYPE_ATTR = re.compile(r"""\btype\s*=\s*["']([^"']+)["']""", re.I)
NEVER_KEPT_TYPES = ("password", "file", "hidden")


def validate_keeps(doc: PlumeDocument, report: Report) -> None:
    elements = find_elements(doc.layout.source, doc.layout.first_line)
    seen: dict[str, str] = {}
    for k in doc.keeps:
        if not _SNAKE.match(k.name):
            report.error("BNG-810", f"keep name {k.name!r} must be lower_snake_case", k.line)
        if k.target in seen:
            report.error("BNG-811", f"{k.name}: #{k.target} is already kept by {seen[k.target]!r}", k.line, "keep each element once")
        seen[k.target] = k.name
        el = elements.get(k.target)
        if el is None:
            report.error("BNG-812", f"{k.name}: no element with id {k.target!r} in the layout", k.line,
                         did_you_mean(k.target, list(elements)) or 'add id="..." to the element; ids must be written out, not computed')
            continue
        tag, attrs, _ = el
        if k.kind == "field":
            if tag not in KEEP_FIELD_TAGS:
                report.error("BNG-813", f"{k.name}: field needs an input, textarea, select or form, but #{k.target} is a <{tag}>", k.line,
                             "use element = ... to carry a region live instead")
            t = _TYPE_ATTR.search(attrs)
            if tag == "input" and t and t.group(1).lower() in NEVER_KEPT_TYPES:
                report.error("BNG-814", f"{k.name}: a {t.group(1).lower()} input is never saved", k.line, "secrets, files and hidden tokens stay out of browser storage")


# --- @live ----------------------------------------------------------------

LIVE_PLACEHOLDER_TYPES = ("str", "int", "str?", "int?")


def validate_live(doc: PlumeDocument, template: Template, report: Report) -> None:
    from plume.live import placeholders, topic_problem

    if not doc.live:
        return
    elements = find_elements(doc.layout.source, doc.layout.first_line)
    blocks = set(template.list_blocks())
    data = doc.data_by_name()
    seen_el: dict[str, str] = {}
    for sub in doc.live:
        line = sub.line
        if not _SNAKE.match(sub.name):
            report.error("BNG-606", f"live entry name {sub.name!r} must be lower_snake_case", line)
        problem = topic_problem(sub.topic)
        if problem:
            report.error("BNG-607", f"{sub.name}: topic {sub.topic!r} is malformed: {problem}", line, 'for example: topic = "runs/{run_id}/status"')
        else:
            for ph in placeholders(sub.topic):
                d = data.get(ph)
                if d is None or not isinstance(d.source, InputSource):
                    report.error(
                        "BNG-608",
                        f"{sub.name}: topic placeholder {{{ph}}} is not an input",
                        line,
                        f"placeholders are filled from inputs (route parameters); declare [{ph}] with input = true",
                    )
                elif render_type(d.type) not in LIVE_PLACEHOLDER_TYPES:
                    report.error("BNG-608", f"{sub.name}: topic placeholder {{{ph}}} must be a str or int input, not {render_type(d.type)}", line)
        if sub.block not in blocks:
            report.error(
                "BNG-609",
                f"{sub.name}: block {sub.block!r} is not defined in the layout",
                line,
                did_you_mean(sub.block, list(blocks)) or "wrap the live part in {% block name %}...{% end %}",
            )
        if sub.element not in elements:
            report.error(
                "BNG-610",
                f"{sub.name}: no element with id {sub.element!r} in the layout",
                line,
                did_you_mean(sub.element, list(elements)) or 'put the block inside an element with a written-out id="..."',
            )
        elif sub.element in seen_el:
            report.error("BNG-613", f"{sub.name}: #{sub.element} is already updated by {seen_el[sub.element]!r}", line, "one live entry per element")
        seen_el.setdefault(sub.element, sub.name)
        decl = data.get(sub.data)
        if decl is None:
            report.error("BNG-611", f"{sub.name}: data {sub.data!r} is not declared in @data", line, did_you_mean(sub.data, list(data)) or "declare the entry the payload fills")
        elif sub.mode == "append":
            inner = decl.type.inner if isinstance(decl.type, OptionalOf) else decl.type
            if not isinstance(inner, ListOf):
                report.error("BNG-612", f"{sub.name}: append needs list data, but {decl.name} is {render_type(decl.type)}", line, "each publish sends a list of new rows")

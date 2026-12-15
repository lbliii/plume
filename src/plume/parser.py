"""Turn .plume text into a PlumeDocument.

Parsing checks shape only: sections, TOML syntax, known keys, type syntax.
Meaning (do the types exist, does the layout read declared names) is checked
in plume.validate.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from plume.diagnostics import Report, did_you_mean
from plume.model import (
    PlumeDocument,
    DataDecl,
    FileSource,
    SharedSource,
    Interaction,
    LiveSub,
    InputSource,
    Keep,
    Layout,
    LiteralSource,
    LoaderSource,
    PageMeta,
    PostEffect,
    RecordType,
    SetEffect,
    ToggleEffect,
    ValueSource,
)
from plume.types import TypeSyntaxError, parse_type

SECTION_ORDER = ("plume", "data", "layout", "interactions", "islands", "live", "keep")
RESERVED_SECTIONS = ("style", "head")
# CSS at-rules that may start a line inside @layout (<style> blocks) without being a section.
CSS_AT_RULES = frozenset(
    "media supports keyframes font-face import layer container property page charset namespace scope starting-style "
    "counter-style view-transition font-palette-values position-try font-feature-values".split()
)
_HEADER = re.compile(r"^@([A-Za-z][A-Za-z0-9_-]*)(?:[ \t]+(\S.*?))?[ \t]*$")
_TOML_LINE = re.compile(r"\(at line (\d+)")
_LOADER_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")

META_KEYS = ("title", "lang", "description", "route", "regions")
DATA_KEYS = ("type", "value", "file", "shared", "input", "default", "state", "doc", "pick", "query", "load", "args")
INTERACTION_KEYS = ("on", "element", "do", "path", "replace", "swap", "reset", "state", "to")
LIVE_KEYS = ("topic", "block", "element", "data", "mode", "keep", "doc")
LIVE_MODES = ("replace", "append")
DEFAULT_KEEP = 500
MAX_KEEP = 5000
KEEP_KEYS = ("field", "element", "by", "clear", "version", "max_age")
_AGE = re.compile(r"^([1-9][0-9]*)([smhd])$")
_AGE_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


@dataclass(slots=True)
class _Raw:
    name: str
    arg: str | None
    header_line: int
    lines: list[str] = field(default_factory=list)

    @property
    def first_line(self) -> int:
        return self.header_line + 1

    @property
    def body(self) -> str:
        return "\n".join(self.lines)


def parse(text: str, report: Report, path: Path | None = None) -> PlumeDocument | None:
    """Parse text. Problems go into report; returns None if the file cannot be built."""
    start_errors = len(report.errors)
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    sections = _split(text, report)
    by_name = _check_sections(sections, report)
    if len(report.errors) > start_errors and "plume" not in by_name:
        return None

    version = 1
    meta: PageMeta | None = None
    types: tuple[RecordType, ...] = ()
    data: tuple[DataDecl, ...] = ()
    interactions: tuple[Interaction, ...] = ()
    keeps: tuple[Keep, ...] = ()
    layout: Layout | None = None

    if (head := by_name.get("plume")) is not None:
        if head.arg != "1":
            report.error(
                "BNG-107",
                f"unsupported Plume version {head.arg!r}",
                head.header_line,
                "the first line must be exactly: @plume 1",
            )
        meta = _parse_meta(head, report)
    if (raw := by_name.get("data")) is not None:
        types, data = _parse_data(raw, report)
    if (raw := by_name.get("layout")) is not None:
        layout = _parse_layout(raw)
    if (raw := by_name.get("interactions")) is not None:
        interactions = _parse_interactions(raw, report)
    islands: tuple = ()
    if (raw := by_name.get("islands")) is not None:
        from plume.islands import parse_islands

        table = _toml(raw, report)
        if table is not None:
            islands = parse_islands(table, lambda pattern, raw=raw: _find_line(raw, pattern), report)

    if (raw := by_name.get("keep")) is not None:
        keeps = _parse_keep(raw, report)

    live: tuple[LiveSub, ...] = ()
    if (raw := by_name.get("live")) is not None:
        live = _parse_live(raw, report)

    if len(report.errors) > start_errors or meta is None or layout is None:
        return None
    return PlumeDocument(version, meta, types, data, layout, interactions, path, islands=islands, live=live, keeps=keeps)


# --- sections -----------------------------------------------------------


def _split(text: str, report: Report) -> list[_Raw]:
    sections: list[_Raw] = []
    cur: _Raw | None = None
    stray_reported = False
    known = ", ".join(f"@{n}" for n in SECTION_ORDER)
    for lineno, line in enumerate(text.split("\n"), 1):
        m = _HEADER.match(line)
        if m:
            name = m.group(1)
            if name in SECTION_ORDER:
                cur = _Raw(name, m.group(2), lineno)
                sections.append(cur)
                continue
            if cur is not None and cur.name == "layout" and name in CSS_AT_RULES:
                cur.lines.append(line)
                continue
            if name in RESERVED_SECTIONS:
                report.error("BNG-103", f"@{name} is reserved for a later Plume version", lineno, "remove it for now; milestone one has no @" + name)
            else:
                nearby = [s for s in SECTION_ORDER if abs(len(s) - len(name)) <= 2]
                hint = did_you_mean(name, nearby) or f"sections are {known}"
                if cur is not None and cur.name == "layout":
                    hint += "; if this line is literal text in the layout, indent it"
                report.error("BNG-102", f"unknown section @{name}", lineno, hint)
            continue
        if cur is None:
            if line.strip() and not stray_reported:
                report.error("BNG-101", "text before the first section", lineno, "a Plume file starts with the line: @plume 1")
                stray_reported = True
            continue
        cur.lines.append(line)
    return sections


def _check_sections(sections: list[_Raw], report: Report) -> dict[str, _Raw]:
    by_name: dict[str, _Raw] = {}
    for s in sections:
        if s.name in by_name:
            report.error("BNG-104", f"@{s.name} appears twice", s.header_line, f"first one is on line {by_name[s.name].header_line}")
        else:
            by_name[s.name] = s
    if sections and sections[0].name != "plume":
        report.error("BNG-105", "the file must start with @plume 1", sections[0].header_line, "put '@plume 1' and the page title first")
    if not sections:
        report.error("BNG-105", "empty file", 1, "a Plume file needs @plume 1 and @layout")
    positions = [SECTION_ORDER.index(s.name) for s in sections]
    if positions != sorted(positions):
        report.error("BNG-108", "sections are out of order", sections[0].header_line, "the order is @plume, @data, @layout, @interactions, @islands, @live, @keep")
    if "layout" not in by_name:
        report.error("BNG-106", "missing @layout", None, "add an @layout section with the page's Kida markup")
    elif not "".join(by_name["layout"].lines).strip():
        report.error("BNG-106", "@layout is empty", by_name["layout"].header_line)
    return by_name


def _toml(raw: _Raw, report: Report) -> dict[str, object] | None:
    try:
        return tomllib.loads(raw.body)
    except tomllib.TOMLDecodeError as e:
        m = _TOML_LINE.search(str(e))
        line = raw.first_line + int(m.group(1)) - 1 if m else raw.header_line
        hint = f"the @{raw.name} section is TOML; check quotes, brackets and commas"
        fraction = re.match(r"([+-]?)(\.\d+)", raw.body[e.pos:])
        if fraction:
            hint = f"use a leading zero, for example {fraction[1]}0{fraction[2]}"
        report.error("BNG-110", f"@{raw.name}: {e}", line, hint)
        return None


def _find_line(raw: _Raw, pattern: str) -> int | None:
    rx = re.compile(pattern)
    for i, line in enumerate(raw.lines):
        if rx.match(line):
            return raw.first_line + i
    return None


def _unknown_keys(table: dict[str, object], allowed: tuple[str, ...], what: str, line: int | None, report: Report, code: str) -> None:
    for key in table:
        if key not in allowed:
            hint = did_you_mean(key, allowed) or "allowed keys: " + ", ".join(allowed)
            report.error(code, f"unknown key {key!r} in {what}", line, hint)


# --- @plume ------------------------------------------------------------


def _parse_meta(raw: _Raw, report: Report) -> PageMeta | None:
    table = _toml(raw, report)
    if table is None:
        return None
    _unknown_keys(table, META_KEYS, "@plume", raw.header_line, report, "BNG-111")
    title = table.get("title")
    if not isinstance(title, str) or not title.strip():
        report.error("BNG-112", "@plume needs a non-empty title", raw.header_line, 'add: title = "My page"')
        return None
    strs: dict[str, str | None] = {}
    for key in ("lang", "description", "route"):
        v = table.get(key)
        if v is not None and not isinstance(v, str):
            report.error("BNG-113", f"{key} must be a string", raw.header_line)
            v = None
        strs[key] = v
    route = strs["route"]
    if route is not None and not route.startswith("/"):
        report.error("BNG-114", "route must start with /", raw.header_line, f'use route = "/{route}"')
    raw_regions = table.get("regions", [])
    if not isinstance(raw_regions, list) or not all(isinstance(r, str) and r for r in raw_regions):
        report.error("BNG-360", "regions must be a list of block names", raw.header_line, 'use: regions = ["chat_status"]')
        raw_regions = []
    return PageMeta(title=title, lang=strs["lang"] or "en", description=strs["description"], route=route, regions=tuple(raw_regions))


# --- @data --------------------------------------------------------------


def _parse_data(raw: _Raw, report: Report) -> tuple[tuple[RecordType, ...], tuple[DataDecl, ...]]:
    table = _toml(raw, report)
    if table is None:
        return (), ()
    records: list[RecordType] = []
    decls: list[DataDecl] = []
    for key, entry in table.items():
        if key == "types":
            if not isinstance(entry, dict):
                report.error("BNG-201", "types must be a table of records", _find_line(raw, r"^\s*types\b"), "write [types.Task] then one field per line")
                continue
            for rname, fields in entry.items():
                line = _find_line(raw, rf"^\s*\[\s*types\s*\.\s*{re.escape(rname)}\s*\]")
                records.append(_parse_record(rname, fields, line, report))
            continue
        line = _find_line(raw, rf"^\s*\[\s*{re.escape(key)}\s*\]")
        if not isinstance(entry, dict):
            report.error("BNG-202", f"{key!r} must be a table", _find_line(raw, rf"^\s*{re.escape(key)}\s*="), f'write [{key}] and then type = "..." and a value, file or input')
            continue
        decl = _parse_decl(key, entry, line, report)
        if decl is not None:
            decls.append(decl)
    return tuple(records), tuple(decls)


def _parse_record(name: str, fields: object, line: int | None, report: Report) -> RecordType:
    out: list[tuple[str, object]] = []
    if not isinstance(fields, dict):
        report.error("BNG-203", f"record {name} must be a table of field = \"type\" lines", line)
        return RecordType(name, (), line)
    for fname, ftext in fields.items():
        if not isinstance(ftext, str):
            report.error("BNG-204", f"field {name}.{fname} must be a type written as a string", line, f'write {fname} = "str"')
            continue
        try:
            out.append((fname, parse_type(ftext)))
        except TypeSyntaxError as e:
            report.error("BNG-205", f"{name}.{fname}: {e}", line)
    return RecordType(name, tuple(out), line)  # type: ignore[arg-type]


def _parse_decl(name: str, entry: dict[str, object], line: int | None, report: Report) -> DataDecl | None:
    _unknown_keys(entry, DATA_KEYS, f"data entry {name!r}", line, report, "BNG-206")
    ttext = entry.get("type")
    if not isinstance(ttext, str):
        report.error("BNG-207", f"data entry {name!r} needs type = \"...\"", line, 'for example: type = "list[Task]"')
        return None
    try:
        t = parse_type(ttext)
    except TypeSyntaxError as e:
        report.error("BNG-205", f"{name}: {e}", line)
        return None
    sources = [k for k in ("value", "file", "shared", "input", "load") if k in entry]
    if len(sources) != 1:
        report.error(
            "BNG-208",
            f"data entry {name!r} needs exactly one of value, file, shared, input or load" + (f" (found {', '.join(sources)})" if sources else ""),
            line,
            'value = ... writes it here; file = "x.json" loads it from this folder; shared = "x" loads _data/x.json; input = true lets the host supply it; load calls a Python loader',
        )
        return None
    source: ValueSource
    if sources[0] == "value":
        source = LiteralSource(entry["value"])
    elif sources[0] in ("file", "shared"):
        kind = sources[0]
        if not isinstance(entry[kind], str):
            report.error("BNG-209" if kind == "file" else "BNG-240", f"{name}: {kind} must be a string" + (" path" if kind == "file" else ' naming a file in _data/, such as "products"'), line)
            return None
        pick = entry.get("pick")
        if isinstance(pick, str):
            pick = [pick]
        if pick is not None and (not isinstance(pick, list) or not pick or not all(isinstance(p, str) for p in pick)):
            report.error("BNG-214", f"{name}: pick must name an input, or list inputs for nested objects", line, 'pick = "slug" or pick = ["section", "article"]')
            return None
        source = FileSource(entry["file"], tuple(pick) if pick else None) if kind == "file" else SharedSource(entry["shared"], tuple(pick) if pick else None)
    elif sources[0] == "load":
        lname = entry["load"]
        if not isinstance(lname, str) or not _LOADER_NAME.match(lname):
            report.error("BNG-250", f"{name}: load must name a loader, such as \"runs\" or \"chat.messages\"", line, "lower_snake_case words joined by dots; the app registers it with @loaders.get(...)")
            return None
        args = entry.get("args", [])
        if isinstance(args, str):
            args = [args]
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args) or len(set(args)) != len(args):
            report.error("BNG-251", f"{name}: args must list inputs of this file, each once", line, 'args = ["thread"] or args = ["project", "page_no"]')
            return None
        source = LoaderSource(lname, tuple(args))
    else:
        if entry["input"] is not True:
            report.error("BNG-210", f"{name}: input must be true", line, "write input = true, or remove it")
            return None
        query = entry.get("query", False)
        if not isinstance(query, bool):
            report.error("BNG-241", f"{name}: query must be true or false", line)
            query = False
        source = InputSource(has_default="default" in entry, default=entry.get("default"), query=query)
    if "pick" in entry and sources[0] not in ("file", "shared"):
        report.error("BNG-215", f"{name}: pick only goes with file = ... or shared = ...", line, "pick chooses one entry from a JSON object file")
    if "query" in entry and sources[0] != "input":
        report.error("BNG-242", f"{name}: query only goes with input = true", line, "write input = true and query = true to read ?" + name + "= from the address")
    if "args" in entry and sources[0] != "load":
        report.error("BNG-253", f"{name}: args only goes with load = ...", line, "args passes inputs to a Python loader")
    if "default" in entry and sources[0] != "input":
        report.error("BNG-211", f"{name}: default only goes with input = true", line, "use value = ... for a fixed value")
    state = entry.get("state", False)
    if not isinstance(state, bool):
        report.error("BNG-212", f"{name}: state must be true or false", line)
        state = False
    doc = entry.get("doc")
    if doc is not None and not isinstance(doc, str):
        report.error("BNG-213", f"{name}: doc must be a string", line)
        doc = None
    return DataDecl(name, t, source, state, doc, line)


# --- @layout ------------------------------------------------------------


def _parse_layout(raw: _Raw) -> Layout:
    lines = list(raw.lines)
    first = raw.first_line
    while lines and not lines[0].strip():
        lines.pop(0)
        first += 1
    while lines and not lines[-1].strip():
        lines.pop()
    return Layout("\n".join(lines) + "\n", first)


# --- @interactions ------------------------------------------------------


def _parse_interactions(raw: _Raw, report: Report) -> tuple[Interaction, ...]:
    table = _toml(raw, report)
    if table is None:
        return ()
    out: list[Interaction] = []
    for name, entry in table.items():
        line = _find_line(raw, rf"^\s*\[\s*{re.escape(name)}\s*\]")
        if not isinstance(entry, dict):
            report.error("BNG-401", f"interaction {name!r} must be a table", line, f"write [{name}] and then on, element and do")
            continue
        _unknown_keys(entry, INTERACTION_KEYS, f"interaction {name!r}", line, report, "BNG-402")
        missing = [k for k in ("on", "element", "do") if not isinstance(entry.get(k), str)]
        if missing:
            report.error("BNG-403", f"interaction {name!r} is missing {', '.join(missing)}", line, 'for example: on = "submit", element = "signup-form", do = "post"')
            continue
        effect = _parse_effect(name, entry, line, report)
        if effect is not None:
            out.append(Interaction(name, entry["on"], entry["element"], effect, line))  # type: ignore[arg-type]
    return tuple(out)


def _parse_effect(name: str, entry: dict[str, object], line: int | None, report: Report):
    do = entry["do"]
    spec = {
        "post": (("path", "replace"), ("swap", "reset")),
        "set": (("state", "to"), ()),
        "toggle": (("state",), ()),
    }
    if do not in spec:
        report.error("BNG-404", f"interaction {name!r}: unknown action {do!r}", line, did_you_mean(str(do), tuple(spec)) or "actions are post, set, toggle")
        return None
    required, optional = spec[do]  # type: ignore[index]
    ok = True
    for key in required:
        if key not in entry:
            report.error("BNG-405", f"interaction {name!r}: do = {do!r} needs {key}", line)
            ok = False
    allowed = {"on", "element", "do", *required, *optional}
    for key in entry:
        if key not in allowed and key in INTERACTION_KEYS:
            report.error("BNG-406", f"interaction {name!r}: {key} does not go with do = {do!r}", line)
            ok = False
    if not ok:
        return None
    if do == "post":
        for key in ("path", "replace"):
            if not isinstance(entry[key], str):
                report.error("BNG-407", f"interaction {name!r}: {key} must be a string", line)
                return None
        swap = entry.get("swap")
        if swap is not None and not isinstance(swap, str):
            report.error("BNG-407", f"interaction {name!r}: swap must be a string", line)
            return None
        reset = entry.get("reset", False)
        if not isinstance(reset, bool):
            report.error("BNG-407", f"interaction {name!r}: reset must be true or false", line)
            return None
        return PostEffect(entry["path"], entry["replace"], swap, reset)  # type: ignore[arg-type]
    if not isinstance(entry["state"], str):
        report.error("BNG-407", f"interaction {name!r}: state must be a string", line)
        return None
    if do == "set":
        return SetEffect(entry["state"], entry["to"])
    return ToggleEffect(entry["state"])


# --- @keep --------------------------------------------------------------


def _parse_keep(raw: _Raw, report: Report) -> tuple[Keep, ...]:
    table = _toml(raw, report)
    if table is None:
        return ()
    out: list[Keep] = []
    for name, entry in table.items():
        line = _find_line(raw, rf"^\s*\[\s*{re.escape(name)}\s*\]")
        if not isinstance(entry, dict):
            report.error("BNG-801", f"keep {name!r} must be a table", line, f'write [{name}] and then field = "id" or element = "id"')
            continue
        _unknown_keys(entry, KEEP_KEYS, f"keep {name!r}", line, report, "BNG-802")
        kinds = [k for k in ("field", "element") if k in entry]
        if len(kinds) != 1:
            report.error("BNG-803", f"keep {name!r} needs exactly one of field or element" + (" (found both)" if len(kinds) == 2 else ""), line,
                         'field = "id" saves what the user typed; element = "id" carries the live element across swaps')
            continue
        kind = kinds[0]
        target = entry[kind]
        if not isinstance(target, str) or not target:
            report.error("BNG-804", f"keep {name!r}: {kind} must be an element id", line)
            continue
        by = entry.get("by")
        if isinstance(by, str):
            by = [by]
        if by is not None and (not isinstance(by, list) or not all(isinstance(b, str) for b in by)):
            report.error("BNG-805", f"keep {name!r}: by must list route parameters", line, 'by = ["thread"], or by = [] to share one value')
            continue
        clear = entry.get("clear", "submit")
        if clear not in ("submit", "never"):
            report.error("BNG-806", f"keep {name!r}: clear must be \"submit\" or \"never\"", line)
            continue
        if kind == "element" and ("clear" in entry or "max_age" in entry or "by" in entry or "version" in entry):
            report.error("BNG-807", f"keep {name!r}: by, clear, version and max_age only go with field", line, "an element is carried live; nothing is saved")
            continue
        version = entry.get("version", 1)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            report.error("BNG-808", f"keep {name!r}: version must be a whole number from 1", line, "bump it when the field's shape changes, so old saved values are dropped")
            continue
        age = entry.get("max_age")
        max_age: int | None = None
        if age is not None:
            mm = _AGE.match(age) if isinstance(age, str) else None
            if mm is None:
                report.error("BNG-809", f"keep {name!r}: max_age must look like \"30m\", \"12h\" or \"7d\"", line)
                continue
            max_age = int(mm.group(1)) * _AGE_UNITS[mm.group(2)]
        out.append(Keep(name, kind, target, tuple(by) if by is not None else None, clear, version, max_age, line))

    return tuple(out)


# --- @live ----------------------------------------------------------------


def _parse_live(raw: _Raw, report: Report) -> tuple[LiveSub, ...]:
    table = _toml(raw, report)
    if table is None:
        return ()
    out: list[LiveSub] = []
    for name, entry in table.items():
        line = _find_line(raw, rf"^\s*\[\s*{re.escape(name)}\s*\]")
        if not isinstance(entry, dict):
            report.error("BNG-601", f"live entry {name!r} must be a table", line, f"write [{name}] and then topic, block, element and data")
            continue
        _unknown_keys(entry, LIVE_KEYS, f"live entry {name!r}", line, report, "BNG-602")
        missing = [k for k in ("topic", "block", "element", "data") if not isinstance(entry.get(k), str)]
        if missing:
            report.error(
                "BNG-603",
                f"live entry {name!r} is missing {', '.join(missing)}",
                line,
                'for example: topic = "runs/{run_id}/status", block = "status", element = "status", data = "run"',
            )
            continue
        mode = entry.get("mode", "replace")
        if mode not in LIVE_MODES:
            report.error("BNG-604", f"live entry {name!r}: mode must be \"replace\" or \"append\"", line, did_you_mean(str(mode), LIVE_MODES))
            continue
        keep = entry.get("keep")
        if keep is not None and mode != "append":
            report.error("BNG-605", f"live entry {name!r}: keep only goes with mode = \"append\"", line, "replace mode always shows one rendering of the block")
            continue
        if keep is not None and (isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= MAX_KEEP):
            report.error("BNG-605", f"live entry {name!r}: keep must be a whole number from 1 to {MAX_KEEP}", line, "the browser drops the oldest rows past keep, so memory stays bounded")
            continue
        if mode == "append" and keep is None:
            keep = DEFAULT_KEEP
        doc = entry.get("doc")
        if doc is not None and not isinstance(doc, str):
            report.error("BNG-602", f"live entry {name!r}: doc must be a string", line)
        out.append(LiveSub(name, entry["topic"], entry["block"], entry["element"], entry["data"], mode, keep, line))  # type: ignore[arg-type]
    return tuple(out)

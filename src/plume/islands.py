"""@islands: small declared interactive sections, compiled to Alpine. See docs/design/alpine-islands.md.

The author writes no JavaScript and no Alpine. An island declares typed state,
handlers from a closed list, and binds to its state in the layout only through
plume-* attributes. Plume checks all of it, rewrites the plume-* attributes to
Alpine attributes that name generated properties only (no expressions, so the
CSP build of Alpine works), and hands each island to Chirp as plain JSON
(chirp.ext.alpine_islands), which serves one runtime for the whole app.
"""

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from plume.motion import PRESENCE
from plume.diagnostics import Report, did_you_mean
from plume.model import Layout, PlumeDocument, PostEffect
from plume.types import OptionalOf, RecordRef, Scalar

_SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")
_KIDA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
_TYPE_STR = re.compile(r"^str\(\s*([0-9]+)\s*\)$")
_TYPE_NUM = re.compile(r"^(int|float)(?:\(\s*(-?[0-9.]+)?\s*\.\.\s*(-?[0-9.]+)?\s*\))?$")
_KIDA_TAG = re.compile(r"\{%-?\s*(\w+)\s*([^%]*?)-?%\}", re.S)
_BLOCK_OPENERS = frozenset("block if for def call with match capture cache spaceless filter raw region unless while".split())

ISLAND_KEYS = ("root", "state", "init", "seed", "history", "keep", "reseed", "on")
HANDLER_KEYS = ("event", "element", "key", "do", "field", "fields", "to", "from", "by")
EVENTS = ("click", "input", "change", "keydown", "pointermove", "pointerenter", "pointerleave")
ACTIONS = ("set", "toggle", "increment", "undo", "redo", "reset")
FROM = ("value", "checked", "offsetX", "offsetY")
KEYS = {"Enter": "enter", "Escape": "escape", "Tab": "tab", "Space": "space", "ArrowUp": "up", "ArrowDown": "down",
        "ArrowLeft": "left", "ArrowRight": "right", "Backspace": "backspace", "Delete": "delete"}
BINDINGS = ("text", "show", "hide", "value", "checked", "disabled")
BUILTINS = ("can_undo", "can_redo")
KEEP = ("none", "tab")
FORM_CONTROLS = ("input", "select", "textarea")

LIMITS = {
    "islands_per_file": 4,
    "islands_per_app": 16,
    "fields": 8,
    "handlers": 8,
    "elements": 80,
    "str_max": 2000,
    "history_depth": 50,
}


@dataclass(frozen=True, slots=True)
class Handler:
    event: str
    element: str
    do: str
    key: str | None = None
    field: str | None = None
    fields: tuple[tuple[str, str], ...] = ()
    to: object = None
    has_to: bool = False
    source: str | None = None  # from
    by: object = None


@dataclass(frozen=True, slots=True)
class Island:
    name: str
    root: str
    state: tuple[tuple[str, tuple], ...]  # field -> ("str", max) | ("int"|"float", lo, hi) | ("bool",)
    init: tuple[tuple[str, object], ...] = ()
    seed: tuple[tuple[str, str], ...] = ()  # field -> data path
    history: tuple[str, int] | None = None
    keep: str = "none"
    reseed: bool = False
    handlers: tuple[Handler, ...] = ()
    line: int | None = None

    def state_map(self) -> dict[str, tuple]:
        return dict(self.state)


def parse_state_type(text: object) -> tuple | None:
    if not isinstance(text, str):
        return None
    t = text.strip()
    if t == "bool":
        return ("bool",)
    if m := _TYPE_STR.match(t):
        return ("str", int(m.group(1))) if len(m.group(1)) <= 6 else None
    if m := _TYPE_NUM.match(t):
        conv = int if m.group(1) == "int" else float
        try:
            lo = conv(m.group(2)) if m.group(2) else None
            hi = conv(m.group(3)) if m.group(3) else None
        except ValueError:
            return None
        if any(isinstance(n, float) and not math.isfinite(n) for n in (lo, hi)):
            return None
        return (m.group(1), lo, hi)
    return None


def _zero(t: tuple) -> object:
    if t[0] == "bool":
        return False
    if t[0] == "str":
        return ""
    lo = t[1] if t[1] is not None else 0
    return lo if t[2] is None or lo <= t[2] else t[2]


def fits(t: tuple, v: object) -> bool:
    if t[0] == "bool":
        return isinstance(v, bool)
    if t[0] == "str":
        return isinstance(v, str) and len(v) <= t[1]
    if isinstance(v, bool) or not isinstance(v, int | float) or (t[0] == "int" and not isinstance(v, int)):
        return False
    if isinstance(v, float) and not math.isfinite(v):
        return False
    return (t[1] is None or v >= t[1]) and (t[2] is None or v <= t[2])


# --- parsing (called from plume.parser) ----------------------------------


def parse_islands(table: dict[str, object], find_line, report: Report) -> tuple[Island, ...]:
    out: list[Island] = []
    for name, entry in table.items():
        line = find_line(rf"^\s*\[\s*{re.escape(name)}\s*\]")
        if not isinstance(entry, dict):
            report.error("BNG-701", f"island {name!r} must be a table", line, f'write [{name}] and then root = "id" and state = {{ ... }}')
            continue
        for key in entry:
            if key not in ISLAND_KEYS:
                report.error("BNG-702", f"unknown key {key!r} in island {name!r}", line, did_you_mean(key, ISLAND_KEYS) or "allowed keys: " + ", ".join(ISLAND_KEYS))
        root = entry.get("root")
        state_raw = entry.get("state")
        if not isinstance(root, str) or not isinstance(state_raw, dict) or not state_raw:
            report.error("BNG-703", f"island {name!r} needs root = \"<element id>\" and a non-empty state table", line, 'state = { count = "int(0..10)", open = "bool" }')
            continue
        state: list[tuple[str, tuple]] = []
        for f, ttext in state_raw.items():
            t = parse_state_type(ttext)
            if t is None:
                hint = 'strings need a length: "str(200)"' if ttext == "str" else 'types: "str(N)", "int(lo..hi)", "float(lo..hi)", "bool"'
                report.error("BNG-704", f"island {name!r}: state {f!r} has type {ttext!r}", line, hint)
                continue
            state.append((f, t))
        def table_of(key: str) -> dict:
            v = entry.get(key, {})
            if not isinstance(v, dict):
                report.error("BNG-705", f"island {name!r}: {key} must be a table", line)
                return {}
            return v
        init = table_of("init")
        seed = table_of("seed")
        history = None
        if "history" in entry:
            h = entry["history"]
            if not isinstance(h, dict) or not isinstance(h.get("of"), str) or not isinstance(h.get("depth", 20), int) or isinstance(h.get("depth", 20), bool):
                report.error("BNG-705", f"island {name!r}: history must be {{ of = \"field\", depth = N }}", line)
            else:
                history = (h["of"], int(h.get("depth", 20)))
        keep = entry.get("keep", "none")
        if keep not in KEEP:
            report.error("BNG-705", f"island {name!r}: keep must be \"none\" or \"tab\"", line, 'keep = "tab" survives a full reload, Back and re-entry in this tab')
            keep = "none"
        reseed = entry.get("reseed", False)
        if not isinstance(reseed, bool):
            report.error("BNG-705", f"island {name!r}: reseed must be true or false", line)
            reseed = False
        handlers: list[Handler] = []
        on = entry.get("on", [])
        if not isinstance(on, list):
            report.error("BNG-705", f"island {name!r}: write each handler as [[{name}.on]]", line)
            on = []
        for h in on:
            hl = find_line(rf"^\s*\[\[\s*{re.escape(name)}\s*\.\s*on\s*\]\]") or line
            if not isinstance(h, dict):
                report.error("BNG-706", f"island {name!r}: each handler must be a table", hl)
                continue
            if any(k in h and not isinstance(h[k], str) for k in ("key", "field", "from")):
                report.error("BNG-706", f"island {name!r}: key, field and from must be strings", hl)
                continue
            for key in h:
                if key not in HANDLER_KEYS:
                    report.error("BNG-706", f"island {name!r}: unknown handler key {key!r}", hl, did_you_mean(key, HANDLER_KEYS) or "keys: " + ", ".join(HANDLER_KEYS))
            if not all(isinstance(h.get(k), str) for k in ("event", "element", "do")):
                report.error("BNG-706", f"island {name!r}: every handler needs event, element and do", hl, 'event = "click", element = "plus", do = "increment", field = "count"')
                continue
            fields = h.get("fields", {})
            handlers.append(Handler(
                event=h["event"], element=h["element"], do=h["do"], key=h.get("key"), field=h.get("field"),
                fields=tuple(fields.items()) if isinstance(fields, dict) else (("?", "?"),),
                to=h.get("to"), has_to="to" in h, source=h.get("from"), by=h.get("by"),
            ))
        out.append(Island(name, root, tuple(state), tuple(init.items()), tuple(seed.items()), history, keep, reseed, tuple(handlers), line))
    return tuple(out)


# --- the layout's element tree -------------------------------------------


@dataclass(slots=True)
class Element:
    tag: str
    attrs: dict[str, str | None]
    start: int  # offset of "<" in the layout source
    end: int  # offset just after the start tag's ">"
    line: int
    parents: list[int] = field(default_factory=list)
    close: int | None = None  # offset after the matching end tag


_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class _Tree(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self.offsets.append(i + 1)
        self.elements: list[Element] = []
        self.stack: list[int] = []

    def _pos(self) -> int:
        line, col = self.getpos()
        return self.offsets[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self._pos()
        raw = self.get_starttag_text() or ""
        el = Element(tag, dict(attrs), start, start + len(raw), self.getpos()[0], list(self.stack))
        self.elements.append(el)
        if tag not in _VOID:
            self.stack.append(len(self.elements) - 1)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self.stack:
            self.stack.pop()

    def handle_endtag(self, tag):
        pos = self._pos()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.elements[self.stack[i]].tag == tag:
                for j in self.stack[i:]:
                    self.elements[j].close = pos
                del self.stack[i:]
                return


def mask_kida(source: str) -> str:
    """Kida tags blanked to x's of the same length (newlines kept), so offsets and lines still line up."""
    return _KIDA.sub(lambda m: re.sub(r"[^\n]", "x", m.group(0)), source)


def element_tree(source: str) -> list[Element]:
    t = _Tree(mask_kida(source))
    t.feed(t.text)
    t.close()
    end = len(source)
    for el in t.elements:
        if el.close is None:
            el.close = el.end if el.tag in _VOID else end
    return t.elements


def _block_spans(source: str) -> dict[str, tuple[int, int]]:
    spans: dict[str, tuple[int, int]] = {}
    stack: list[tuple[str, str, int]] = []
    for m in _KIDA_TAG.finditer(source):
        word = m.group(1)
        if word in _BLOCK_OPENERS:
            stack.append((word, m.group(2).strip().split(" ")[0], m.start()))
        elif word.startswith("end") and stack:
            kind, arg, start = stack.pop()
            if kind == "block":
                spans[arg] = (start, m.end())
    return spans


# --- checking -------------------------------------------------------------


@dataclass(slots=True)
class Plan:
    """What compiling the islands of one file produced."""

    source: str  # the layout with plume-* rewritten to Alpine
    configs: dict[str, dict] = field(default_factory=dict)


def check_raw_alpine(doc: PlumeDocument, report: Report) -> None:
    """Raw Alpine and inline scripts are never author-written: Plume writes them from @islands."""
    first = doc.layout.first_line
    for el in element_tree(doc.layout.source):
        for name in el.attrs:
            if name.startswith(("x-", "@", ":")):
                report.error("BNG-731", f"raw Alpine attribute {name!r} on <{el.tag}>", first + el.line - 1,
                             "declare an island under @islands and bind with plume-* attributes; Plume writes the Alpine")
        if doc.islands and el.tag == "script" and (el.attrs.get("type") or "").lower() not in ("application/json", "application/ld+json"):
            report.error("BNG-732", "inline <script> in a file that declares islands", first + el.line - 1,
                         "islands run from Plume's generated, same-origin script; move behaviour into @islands")


def _data_path_type(doc: PlumeDocument, path: str):
    parts = path.split(".")
    decl = doc.data_by_name().get(parts[0])
    if decl is None:
        return None, f"no data entry {parts[0]!r}"
    t = decl.type
    records = doc.record_map()
    for seg in parts[1:]:
        if isinstance(t, OptionalOf):
            t = t.inner
        if not isinstance(t, RecordRef) or seg not in records.get(t.name, {}):
            return None, f"{path!r} does not name a field"
        t = records[t.name][seg]
    if isinstance(t, OptionalOf):
        t = t.inner
    return t, None


def validate_islands(doc: PlumeDocument, block_names: set[str], report: Report, *, key_by: str = "path") -> Plan | None:
    """Check every island against the layout; return the compiled plan, or None on errors or no islands."""
    if not doc.islands:
        return None
    check_raw_alpine(doc, report)
    start_errors = len(report.errors)
    first = doc.layout.first_line
    source = doc.layout.source
    els = element_tree(source)
    by_id: dict[str, int] = {}
    for i, el in enumerate(els):
        if (eid := el.attrs.get("id")) and "x" * len(eid) != eid:
            by_id.setdefault(eid, i)
    roots: dict[str, int] = {}
    for i, el in enumerate(els):
        if "plume-island" in el.attrs:
            roots.setdefault(el.attrs["plume-island"] or "", i)
    declared = {isl.name for isl in doc.islands}
    for name, i in roots.items():
        if name not in declared:
            report.error("BNG-714", f"plume-island={name!r} is not declared under @islands", first + els[i].line - 1, did_you_mean(name, declared))
    if len(doc.islands) > LIMITS["islands_per_file"]:
        report.error("BNG-744", f"{len(doc.islands)} islands in one file, the limit is {LIMITS['islands_per_file']}", doc.islands[0].line, "merge small islands or move some to the layout")

    def island_of(i: int) -> str | None:
        for j in [i, *reversed(els[i].parents)]:
            if "plume-island" in els[j].attrs:
                return els[j].attrs["plume-island"]
        return None

    blocks = _block_spans(source)
    replaced = {it.effect.replace for it in doc.interactions if isinstance(it.effect, PostEffect)}
    configs: dict[str, dict] = {}
    getters: dict[str, dict[tuple, str]] = {}
    for isl in doc.islands:
        line = isl.line
        state = isl.state_map()
        if not _SNAKE.match(isl.name):
            report.error("BNG-710", f"island name {isl.name!r} must be lower_snake_case", line)
        if len(state) > LIMITS["fields"]:
            report.error("BNG-720", f"island {isl.name!r} holds {len(state)} state fields, the limit is {LIMITS['fields']}", line, "split it, or keep the rest on the server")
        for f, t in state.items():
            if not _SNAKE.match(f) or f in BUILTINS or f in ("init", "destroy", "reset") or re.match(r"^[hg][0-9]+$", f):
                report.error("BNG-721", f"island {isl.name!r}: state name {f!r} is not allowed", line)
            if t[0] == "str" and not 1 <= t[1] <= LIMITS["str_max"]:
                report.error("BNG-721", f"island {isl.name!r}: {f} may hold 1..{LIMITS['str_max']} characters", line)
            if t[0] in ("int", "float") and t[1] is not None and t[2] is not None and t[1] > t[2]:
                report.error("BNG-721", f"island {isl.name!r}: {f} has an empty range", line)
        init = dict(isl.init)
        for f, v in init.items():
            if f not in state:
                report.error("BNG-722", f"island {isl.name!r}: init names undeclared state {f!r}", line, did_you_mean(f, list(state)))
            elif not fits(state[f], v):
                report.error("BNG-722", f"island {isl.name!r}: init {f} = {v!r} does not fit its type", line)
        seeded: list[str] = []
        for f, path in isl.seed:
            if f not in state:
                report.error("BNG-723", f"island {isl.name!r}: seed names undeclared state {f!r}", line, did_you_mean(f, list(state)))
                continue
            t, problem = _data_path_type(doc, str(path))
            if problem or not isinstance(t, Scalar) or t.name == "any":
                report.error("BNG-723", f"island {isl.name!r}: seed {f} = {path!r}: " + (problem or "must be a str, int, float or bool data value"), line, "seed from a declared @data value")
                continue
            seeded.append(f)
        if isl.history and (isl.history[0] not in state or not 1 <= isl.history[1] <= LIMITS["history_depth"]):
            report.error("BNG-724", f"island {isl.name!r}: history needs a declared field and a depth of 1..{LIMITS['history_depth']}", line)
        if len(isl.handlers) > LIMITS["handlers"]:
            report.error("BNG-725", f"island {isl.name!r} has {len(isl.handlers)} handlers, the limit is {LIMITS['handlers']}", line)
        # root, size, nesting, loops, replaced blocks
        ri = by_id.get(isl.root)
        if ri is None:
            report.error("BNG-712", f"island {isl.name!r}: no element with id {isl.root!r}", line, did_you_mean(isl.root, list(by_id)) or "ids must be written out, not computed")
            continue
        root = els[ri]
        if root.attrs.get("plume-island") != isl.name:
            report.error("BNG-713", f"island {isl.name!r}: #{isl.root} must carry plume-island=\"{isl.name}\"", first + root.line - 1)
            continue
        inside = [j for j, el in enumerate(els) if ri in el.parents]
        if len(inside) > LIMITS["elements"]:
            report.error("BNG-740", f"island {isl.name!r} holds {len(inside)} elements, the limit is {LIMITS['elements']}", first + root.line - 1, "an island is a small control; keep large markup on the server")
        if any("plume-island" in els[j].attrs for j in root.parents):
            report.error("BNG-741", f"island {isl.name!r} sits inside another island", first + root.line - 1, "islands do not nest")
        span = source[root.start:root.close or root.end]
        if re.search(r"\{%-?\s*for\b", span):
            report.error("BNG-742", f"island {isl.name!r} contains a {{% for %}} loop", first + root.line - 1, "a loop makes the island's size unbounded; render lists outside the island")
        for b in replaced & block_names:
            s, e = blocks.get(b, (-1, -1))
            if s <= root.start < e and not isl.reseed:
                report.error("BNG-743", f"island {isl.name!r} sits in block {b!r}, which a post interaction replaces", first + root.line - 1, "move the island out of the block, or set reseed = true to accept a fresh start after each reply")
        members = {ri, *inside}
        # handlers
        hconf: dict[str, dict] = {}
        for k, h in enumerate(isl.handlers):
            hid = f"h{k}"
            if h.event not in EVENTS:
                report.error("BNG-726", f"island {isl.name!r}: unknown event {h.event!r}", line, did_you_mean(h.event, EVENTS) or "events: " + ", ".join(EVENTS))
            if (h.event == "keydown") != (h.key is not None) or (h.key is not None and h.key not in KEYS):
                report.error("BNG-726", f"island {isl.name!r}: keydown needs key = one of {', '.join(KEYS)} (and only keydown takes a key)", line)
            ei = by_id.get(h.element)
            if ei is None or ei not in members:
                report.error("BNG-727", f"island {isl.name!r}: handler element {h.element!r} is not inside #{isl.root}", line, did_you_mean(h.element, [els[j].attrs.get('id') for j in members if els[j].attrs.get('id')]) or "handlers act on elements inside their island")
            elif h.event in ("input", "change") and els[ei].tag not in FORM_CONTROLS:
                report.error("BNG-728", f"island {isl.name!r}: {h.event} needs an input, select or textarea, but #{h.element} is a <{els[ei].tag}>", line)
            problem = _check_action(isl, h, state)
            if problem:
                report.error("BNG-729", f"island {isl.name!r}: {problem}", line)
            conf: dict = {"do": h.do}
            if h.field is not None:
                conf["field"] = h.field
            if h.fields:
                conf["fields"] = dict(h.fields)
            if h.source is not None:
                conf["from"] = h.source
            if h.has_to:
                conf["to"] = h.to
            if h.by is not None:
                conf["by"] = h.by
            hconf[hid] = conf
        # bindings
        gmap = getters.setdefault(isl.name, {})
        for j in members:
            for attr, val in els[j].attrs.items():
                if not attr.startswith("plume-") or attr == "plume-island":
                    continue
                kind = attr[len("plume-"):]
                if not (kind in BINDINGS or kind.startswith("class-")):
                    report.error("BNG-734", f"unknown binding {attr!r}", first + els[j].line - 1, did_you_mean(kind, BINDINGS) or "bindings: plume-" + ", plume-".join(BINDINGS) + ", plume-class-<name>")
                    continue
                ref = (val or "").strip()
                neg = ref.startswith("!")
                fname = ref[1:].strip() if neg else ref
                if fname not in state and fname not in BUILTINS:
                    report.error("BNG-735", f"{attr}={ref!r} reads {fname!r}, which island {isl.name!r} does not declare", first + els[j].line - 1,
                                 did_you_mean(fname, [*state, *BUILTINS]) or "bindings read only their own island's state: a name, or !name")
                    continue
                if kind.startswith("class-"):
                    key = ("class", kind[len("class-"):], fname, neg)
                elif neg or kind == "hide":
                    key = ("not", fname) if not (neg and kind == "hide") else None
                else:
                    key = None
                if key is not None and key not in gmap:
                    gmap[key] = f"g{len(gmap)}"
        if len(report.errors) > start_errors:
            continue
        conf_island: dict = {
            "fields": {f: list(t) for f, t in state.items()},
            "init": {f: init.get(f, _zero(t)) for f, t in state.items()},
            "handlers": hconf,
            "getters": {g: list(k) for k, g in gmap.items()},
            "keep": isl.keep,
            "key_by": key_by,
            "seeded": seeded,
        }
        if isl.history:
            conf_island["history"] = {"of": isl.history[0], "depth": isl.history[1]}
        try:
            encoded = json.dumps(conf_island, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError):
            report.error("BNG-729", f"island {isl.name!r}: use finite JSON values for actions", line)
            continue
        conf_island["version"] = hashlib.sha256(encoded.encode()).hexdigest()[:12]
        configs[isl.name] = conf_island
    # bindings outside any island
    for j, el in enumerate(els):
        if any(a.startswith("plume-") and a != "plume-island" for a in el.attrs) and island_of(j) is None:
            report.error("BNG-733", f"<{el.tag}> uses plume-* bindings outside any island", first + el.line - 1, "put it inside an element with plume-island=\"name\"")
    if len(report.errors) > start_errors:
        return None
    return Plan(_rewrite(doc, els, by_id, getters, configs), configs)


def _check_action(isl: Island, h: Handler, state: dict[str, tuple]) -> str | None:
    if h.do not in ACTIONS:
        return f"unknown action {h.do!r}; actions: {', '.join(ACTIONS)}"
    if h.do in ("undo", "redo") and not isl.history:
        return f"{h.do} needs history = {{ of = \"field\", depth = N }}"
    if h.do == "set":
        if h.fields:
            bad = [f"{f} from {s}" for f, s in h.fields if f not in state or s not in FROM]
            return f"set fields {', '.join(bad)} not allowed (sources: {', '.join(FROM)})" if bad else None
        if h.field not in state:
            return f"set names undeclared state {h.field!r}"
        if h.source is not None:
            if h.source not in FROM:
                return f"set from {h.source!r}; sources: {', '.join(FROM)}"
            return None
        if not h.has_to or not fits(state[h.field], h.to):
            return f"set {h.field} needs to = a value that fits {state[h.field]}"
        return None
    if h.do == "toggle" and (h.field not in state or state[h.field][0] != "bool"):
        return "toggle needs a bool state field"
    if h.do == "increment":
        t = state.get(h.field or "")
        if t is None or t[0] not in ("int", "float") or t[1] is None or t[2] is None:
            return "increment needs a number field with both bounds, such as \"int(0..10)\""
        if h.by is not None and (isinstance(h.by, bool) or not isinstance(h.by, int | float)):
            return "increment by must be a number"
    return None


def _ref(gmap: dict[tuple, str], fname: str, neg: bool) -> str:
    return gmap[("not", fname)] if neg else fname


def _rewrite(doc: PlumeDocument, els: list[Element], by_id: dict[str, int], getters: dict, configs: dict) -> str:
    source = doc.layout.source
    edits: dict[int, list[str]] = {}
    strip: set[int] = set()
    for isl in doc.islands:
        ri = by_id[isl.root]
        conf = configs[isl.name]
        gmap = getters[isl.name]
        root_attrs = [f'x-data="plume_{isl.name}"', f'data-plume-island="{isl.name}"']
        for f, path in isl.seed:
            if f in conf["seeded"]:
                root_attrs.append(f'data-plume-seed-{f.replace("_", "-")}="{{{{ {path} }}}}"')
        edits.setdefault(ri, []).extend(root_attrs)
        members = [ri, *[j for j, el in enumerate(els) if ri in el.parents]]
        for k, h in enumerate(isl.handlers):
            mod = f".{KEYS[h.key]}" if h.key else ""
            edits.setdefault(by_id[h.element], []).append(f'x-on:{h.event}{mod}="h{k}"')
        static = {f for f, _ in conf["fields"].items() if f not in conf["seeded"] and conf["keep"] == "none"}
        for j in members:
            for attr, val in els[j].attrs.items():
                if not attr.startswith("plume-") or attr == "plume-island":
                    continue
                strip.add(j)
                kind = attr[len("plume-"):]
                ref = (val or "").strip()
                neg = ref.startswith("!")
                fname = ref[1:].strip() if neg else ref
                if kind.startswith("class-"):
                    edits.setdefault(j, []).append(f'x-bind:class="{gmap[("class", kind[6:], fname, neg)]}"')
                    continue
                if kind == "hide":
                    neg = not neg
                    kind = "show"
                target = _ref(gmap, fname, neg)
                if kind == "text":
                    edits.setdefault(j, []).append(f'x-text="{target}"')
                elif kind == "show":
                    edits.setdefault(j, []).append(f'x-show="{target}"')
                    if els[j].attrs.get("data-plume-motion") in PRESENCE:
                        edits[j].extend([
                            'x-transition:enter="plume-moving"', 'x-transition:enter-start="plume-away"',
                            'x-transition:leave="plume-moving"', 'x-transition:leave-end="plume-away"',
                        ])
                    start = conf["init"].get(fname, False) if fname in static else None
                    if start is not None and bool(start) == neg and "style" not in els[j].attrs:
                        edits[j].append('style="display: none"')
                else:
                    edits.setdefault(j, []).append(f'x-bind:{kind}="{target}"')
        strip.add(ri)
    out = source
    for j in sorted(set(edits) | strip, key=lambda i: els[i].start, reverse=True):
        el = els[j]
        tag = out[el.start:el.end]
        tag = re.sub(r"""\s+plume-[\w-]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?""", "", tag)
        close = "/>" if tag.endswith("/>") else ">"
        body = tag[: -len(close)].rstrip()
        extra = " ".join(edits.get(j, []))
        tag = body + (" " + extra if extra else "") + close
        out = out[: el.start] + tag + out[el.end:]
    return out


def apply_plan(doc: PlumeDocument, plan: Plan) -> PlumeDocument:
    from dataclasses import replace

    return replace(doc, layout=Layout(plan.source, doc.layout.first_line))


__all__ = ["Handler", "Island", "LIMITS", "Plan", "apply_plan", "check_raw_alpine", "element_tree", "parse_islands", "validate_islands"]

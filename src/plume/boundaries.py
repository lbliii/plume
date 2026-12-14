"""Find lossless component boundaries in a standalone page, without evaluating host code."""

import itertools
import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser

from kida.lexer import tokenize

from plume.diagnostics import Diagnostic
from plume.model import PlumeDocument


def _lines(text: str) -> list[int]:
    return [0, *(m.end() for m in re.finditer(r"\r\n?|\n", text))]


@dataclass(frozen=True)
class Element:
    start: int
    end: int
    tag: str
    key: str | None
    label: str
    explicit: bool


class Elements(HTMLParser):
    """Use HTML tokenization for tags. Track named landmarks, including nested navigation."""

    def __init__(self, source: str, masked: str | None = None):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = _lines(source)
        self.items: list[Element] = []
        self.stack = []
        self.repeated = defaultdict(list)
        self.ids = set()
        self.links = set()
        self.feed(masked if masked is not None else source)
        self.close()
        if self.stack:
            raise ValueError("Unclosed mapped element")

    def position(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_startendtag(self, tag, attrs):
        if "data-page" in dict(attrs):
            raise ValueError("View needs an explicit closing tag")

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if attr.get("id"):
            self.ids.add(attr["id"])
        href = attr.get("href") or ""
        if tag == "a" and href.startswith("#") and len(href) > 1:
            self.links.add(href[1:])
        classes = (attr.get("class") or "").split()
        if classes and all(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", name) for name in classes):
            self.repeated[tag + "." + ".".join(sorted(classes))].append(self.position())
        selected = (
            "data-page" in attr or "data-component" in attr or tag in ("header", "footer", "dialog", "nav")
        )
        if not selected:
            if self.stack and tag == self.stack[-1][0]:
                self.stack.append((tag, None, None, None, False))
            return
        if "data-page" in attr and any(k is not None for _, _, k, _, _ in self.stack):
            raise ValueError("Overlapping view boundaries")
        start = self.position()
        key = None
        if "data-page" in attr:
            # The mask keeps quotes in Kida expressions out of HTML's attribute parser.
            matches = list(
                re.finditer(
                    r"""\sdata-page\s*=\s*(["'])(.*?)\1""",
                    self.get_starttag_text(),
                    re.IGNORECASE | re.DOTALL,
                )
            )
            if len(matches) != 1 or sum(k == "data-page" for k, _ in attrs) != 1:
                raise ValueError("Expected one quoted data-page value")
            a, b = matches[0].span(2)
            key = self.source[start + a : start + b]
        label = attr.get("data-component") or attr.get("id") or tag
        self.stack.append((tag, start, key, label, "data-component" in attr))

    def handle_endtag(self, tag):
        if self.stack and tag == self.stack[-1][0]:
            _, start, key, label, explicit = self.stack.pop()
            if start is not None:
                self.items.append(
                    Element(start, self.source.index(">", self.position()) + 1, tag, key, label, explicit)
                )


@dataclass(frozen=True)
class Block:
    start: int
    body: int
    close: int
    end: int
    words: tuple[str, ...]


def _scan(text: str):
    lines = _lines(text)
    mask = list(text)
    tokens = tokenize(text)
    stack, blocks, names = [], [], []
    begin = None
    raw_start = None
    for i, t in enumerate(tokens):
        if raw_start is not None:
            if (
                t.type.name == "BLOCK_END"
                and i >= 2
                and tokens[i - 2].type.name == "BLOCK_BEGIN"
                and tokens[i - 1].value == "endraw"
            ):
                end = lines[t.lineno - 1] + t.col_offset + len(t.value)
                mask[raw_start:end] = re.sub(r"[^\n]", "~", text[raw_start:end])
                raw_start = None
            continue
        kind = t.type.name
        if kind in ("BLOCK_BEGIN", "VARIABLE_BEGIN", "COMMENT_BEGIN"):
            begin = i
        elif kind == "NAME" and begin is not None:
            names.append((lines[t.lineno - 1] + t.col_offset, t.value))
        elif kind in ("BLOCK_END", "VARIABLE_END", "COMMENT_END") and begin is not None:
            first = tokens[begin]
            a = lines[first.lineno - 1] + first.col_offset
            b = lines[t.lineno - 1] + t.col_offset + len(t.value)
            mask[a:b] = re.sub(r"[^\n]", "~", text[a:b])
            words = tuple(x.value for x in tokens[begin + 1 : i])
            begin = None
            if kind != "BLOCK_END" or not words:
                continue
            if words == ("raw",):
                raw_start = a
            elif words[0] in (
                "def",
                "for",
                "if",
                "block",
                "match",
                "with",
                "while",
                "call",
                "filter",
                "capture",
            ):
                stack.append((a, b, words))
            elif words[0].startswith("end"):
                if not stack:
                    raise ValueError("Unrecognized Kida boundary")
                start, body, opening = stack.pop()
                blocks.append(Block(start, body, a, b, opening))
    if stack or begin is not None or raw_start is not None:
        raise ValueError("Unbalanced template boundaries")
    return "".join(mask), blocks, names


def views(rendered: str) -> dict[str, str]:
    """A change outside view roots affects every view."""
    elements = Elements(rendered)
    items = [e for e in elements.items if e.key is not None]
    if not items:
        return {"/": rendered}
    parts = []
    bodies = {}
    pos = 0
    for e in items:
        if not e.key or e.key in bodies:
            raise ValueError(f"Duplicate or empty view key {e.key!r}")
        parts.append(rendered[pos : e.start])
        bodies[e.key] = rendered[e.start : e.end]
        pos = e.end
    for link in sorted(elements.links):
        if link not in elements.ids and link.partition("/")[0] not in bodies:
            raise ValueError("Unknown view or fragment #" + link)
    # Frame each gap independently so moving markup across a view is observable.
    parts.append(rendered[pos:])
    shell = sha256(repr(parts).encode()).hexdigest()
    return {key: shell + body for key, body in bodies.items()}


def boundaries(
    raw: bytes, doc: PlumeDocument, context: dict, rendered: str
) -> tuple[list[dict], list[dict], list[Diagnostic]]:
    """Offsets are half-open byte ranges in the original UTF-8 file, including any BOM."""
    source = raw.decode()
    layout = doc.layout.source
    masked, blocks, names = _scan(layout)
    data = doc.data_by_name()
    cuts = []
    skipped = []
    normalized = _lines(layout)
    fragments = [block for block in blocks if block.words[0] == "block"]

    def protected(a, b, label, *, explicit=False):
        # Importing a def does not export its blocks to the calling page.
        # Check every ancestor before assigning owners, including partial overlaps.
        affected = sorted(f.words[1] for f in fragments if a < f.end and f.start < b)
        if not affected:
            return False
        line = doc.layout.first_line + bisect_right(normalized, a) - 1
        noun = "block" if len(affected) == 1 else "blocks"
        names = ", ".join(map(repr, affected))
        if explicit:
            raise ValueError(f"Line {line}: cannot extract {label} overlapping named {noun} {names}")
        message = f"Skipped {label} extraction to keep named {noun} {names} in page scope"
        skipped.append(Diagnostic("BNG-525", "warning", message, line))
        return True

    for block in blocks:
        if block.words[0] == "def" and not protected(block.start, block.end, block.words[1]):
            cuts.append((block.start, block.end, block.words[1], "definition", []))
    elements = Elements(layout, masked)
    for e in elements.items:
        a, b = e.start, e.end
        label = "data-page" if e.key is not None else "data-component" if e.explicit else e.tag
        if protected(a, b, label, explicit=e.explicit or e.key is not None):
            continue
        outer = [block for block in blocks if block.start < a < block.end]
        if any(block.words[0] == "def" for block in outer):
            continue
        if e.key is None:
            if outer:
                continue
            name, kind, keys = "shell_" + e.label, "landmark", []
        elif outer:
            loop = outer[0]
            expr = re.fullmatch(r"\{\{\s*(\w+)\.(\w+)\s*\}\}", e.key)
            if (
                len(outer) != 1
                or len(loop.words) != 4
                or loop.words[0] != "for"
                or not expr
                or expr[1] != loop.words[1]
                or loop.words[2] != "in"
                or layout[loop.body : a].strip()
                or layout[b : loop.close].strip()
            ):
                raise ValueError("View needs one direct keyed loop with no sibling content")
            collection = loop.words[3]
            rows = context.get(collection)
            if (
                not isinstance(rows, list)
                or not rows
                or any(not isinstance(row, dict) or not isinstance(row.get(expr[2]), str) for row in rows)
            ):
                raise ValueError("Expected records with a stable string key")
            keys = [row[expr[2]] for row in rows]
            a, b = loop.start, loop.end
            name, kind = "views_" + collection, "collection"
        else:
            name, kind, keys = "view_" + e.key, "view", [e.key]
        cuts.append((a, b, name.replace("-", "_"), kind, keys))

    original = _lines(source)
    byte_lines = [0]
    for a, b in itertools.pairwise(original):
        byte_lines.append(byte_lines[-1] + len(source[a:b].encode()))

    def line_index(offset):
        return bisect_right(normalized, offset) - 1

    def byte(offset):
        line = line_index(offset)
        row = doc.layout.first_line - 1 + line
        start = original[row]
        return byte_lines[row] + len(source[start : start + offset - normalized[line]].encode())

    result = []
    parents = []
    used = set(data)
    for a, b, name, kind, keys in sorted(cuts):
        while parents and a >= parents[-1][0]:
            parents.pop()
        if (parents and b > parents[-1][0]) or name in used or not re.fullmatch("[a-z][a-z0-9_]*", name):
            raise ValueError(f"Overlapping or ambiguous component {name!r}")
        parent = parents[-1][1] if parents else None
        parents.append((b, name))
        used.add(name)
        props = [] if kind == "definition" else sorted({n for i, n in names if a <= i < b and n in data})
        result.append(
            {
                "name": name,
                "parent": parent,
                "kind": kind,
                "start": byte(a),
                "end": byte(b),
                "line": doc.layout.first_line + line_index(a),
                "props": props,
                "views": keys,
            }
        )
    expected = [k for item in result for k in item["views"]]
    if (expected or ["/"]) != list(views(rendered)):
        raise ValueError("Source view identities differ from the rendered page")
    # Matching class lists are evidence for review, never enough to merge owners.
    suggestions = []
    for selector, offsets in sorted(elements.repeated.items()):
        if len(offsets) < 2:
            continue
        locations = []
        for offset in offsets:
            owner = next((name for a, b, name, _, _ in reversed(cuts) if a <= offset < b), None)
            locations.append({"line": doc.layout.first_line + line_index(offset), "owner": owner})
        suggestions.append({"selector": selector, "locations": locations})
    return result, suggestions, skipped

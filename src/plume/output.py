"""Targeted authoring checks for HTML contexts. These do not sanitize arbitrary markup."""

import re
from html.parser import HTMLParser

from plume.diagnostics import PlumeInputError, Report
from plume.model import PlumeDocument
from plume.types import DictOf, ListOf, OptionalOf, RecordRef

_EXPR = re.compile(r"{{(.*?)}}", re.S)
_JSON = re.compile(r"\|\s*tojson(?:\(\s*\))?\s*$")
_LINKS = frozenset({"href", "action", "formaction", "xlink:href"})
_SCHEME = re.compile(r"^(?:javascript|vbscript|data):", re.I)


class _Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in _LINKS and value:
                # HTMLParser has already decoded character references.
                url = value.translate({9: None, 10: None, 13: None}).lstrip(_LEADING)
                if _SCHEME.match(url):
                    raise PlumeInputError(
                        f"unsupported URL scheme in {name} on <{tag}>. Use a relative path or HTTPS URL."
                    )


_LEADING = "".join(map(chr, range(33)))


_LINK_VALUE = re.compile(
    r"""(?:\b(?:href|action|formaction)|xlink:href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>\x60]+))""",
    re.I,
)
_SAFE_PREFIX = re.compile(r"^(?:/|#|\?|https?://|mailto:|tel:)", re.I)


def check_links(markup: str) -> str:
    """Check complete destination attributes, including values composed from multiple inputs."""
    if not _LINK_ATTR.search(markup):
        return markup
    # Any destination attribute the value regex can't read falls back to the parser.
    needs_parser = len(_LINK_ATTR.findall(markup)) != len(_LINK_VALUE.findall(markup))
    for m in () if needs_parser else _LINK_VALUE.finditer(markup):
        val = m.group(1)
        if val is None:
            val = m.group(2)
            if val is None:
                val = m.group(3)
        if not val or _SAFE_PREFIX.match(val):
            continue
        if ":" in val or "&" in val:
            needs_parser = True
            break
    if needs_parser:
        parser = _Links()
        parser.feed(markup)
        parser.close()
    return markup


_LINK_ATTR = re.compile(r"(?:\b(?:href|action|formaction)|xlink:href)\s*=", re.I)


class _Contexts(HTMLParser):
    def __init__(self, doc: PlumeDocument, report: Report):
        super().__init__()
        self.report = report
        self.data = doc.data_by_name()
        self.file_offset = doc.layout.first_line - 1
        self.script = False

    def handle_starttag(self, tag, attrs):
        self.script = tag == "script"
        for name, value in attrs:
            if not value:
                continue
            match = _EXPR.fullmatch(value)
            if not match:
                continue
            decl = self.data.get(match[1].strip())
            if decl is None:
                continue
            t = decl.type.inner if isinstance(decl.type, OptionalOf) else decl.type
            if isinstance(t, (DictOf, ListOf, RecordRef)):
                self.report.error(
                    "BNG-317",
                    f"{decl.name!r} is a collection in attribute {name!r}",
                    self.file_offset + self.getpos()[0],
                    "select a scalar field or join the list into text",
                )

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = False

    def handle_data(self, data):
        if not self.script:
            return
        for match in _EXPR.finditer(data):
            if not _JSON.search(match[1]) or data[: match.start()].rstrip().endswith(("'", '"', "`")):
                line = self.file_offset + self.getpos()[0] + data.count("\n", 0, match.start())
                self.report.error(
                    "BNG-316",
                    "interpolation in a script needs a JSON expression",
                    line,
                    "write {{ value | tojson }} without surrounding quotes",
                )


def check_contexts(doc: PlumeDocument, report: Report) -> None:
    source = doc.layout.source
    if "{{" in source and (
        "<script" in source.lower()
        or any(isinstance(d.type, (DictOf, ListOf, RecordRef, OptionalOf)) for d in doc.data)
    ):
        parser = _Contexts(doc, report)
        parser.feed(source)
        parser.close()

"""Checked motion attributes and self-contained browser assets. No host dependency."""

import hashlib
import html
import re
from functools import cache
from html.parser import HTMLParser
from importlib.resources import files

from plume.diagnostics import Report, did_you_mean

PRESENCE = frozenset("fade rise scale panel-start panel-end arrive".split())
RECIPES = PRESENCE | frozenset("lift press confirm pulse blink pending reveal scroll none".split())
ATTRIBUTES = {
    "data-plume-motion": RECIPES,
    "data-plume-group": {"cascade", "reorder"},
    "data-plume-navigation": {"fade"},
}
NAVIGATION = "data-plume-navigation"
TIMELINE = "data-plume-timeline"
TRACK = "data-plume-track"
LAYOUT = "data-plume-layout"
MOTION_ATTRS = frozenset(ATTRIBUTES) | {"data-plume-share", "data-plume-scene", TIMELINE, TRACK, LAYOUT}
_MARKER = re.compile(r"\sdata-plume-(?:motion|group|share|navigation|scene|timeline|track|layout)\b", re.I)
NAME = re.compile(r"[a-z][a-z0-9-]{0,47}")
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class _Check(HTMLParser):
    def __init__(self, report: Report, first: int, rendered: bool):
        super().__init__()
        self.report = report
        self.file_offset = first - 1
        self.rendered = rendered
        self.features: set[str] = set()
        self.stack: list[tuple[str, set[str] | None]] = []
        self.shared: set[tuple[str, str]] = set()

    def error_at_tag(self, message: str, hint: str) -> None:
        self.report.error("BNG-901", message, self.file_offset + self.getpos()[0], hint)

    def handle_starttag(self, tag, attrs):
        values = {name: value or "" for name, value in attrs}
        self.features.update(MOTION_ATTRS.intersection(values))
        for attr, options in ATTRIBUTES.items():
            if attr in values and values[attr] not in options:
                value = values[attr]
                hint = did_you_mean(value, list(options)) or "choose " + ", ".join(sorted(options))
                self.error_at_tag(f"unknown {attr} value {value!r}", hint)
        if TIMELINE in values and "data-plume-scene" in values:
            self.error_at_tag("two scene owners", "put a custom scene and a timeline on separate roots")
        for attr in ("data-plume-share", "data-plume-scene", TIMELINE, TRACK, LAYOUT):
            if attr in values and not NAME.fullmatch(values[attr]):
                self.error_at_tag(f"invalid {attr}", "use a literal lowercase name up to 48 characters")
        if "data-plume-show" in values and values.keys() & {"plume-show", "plume-hide", "x-show"}:
            self.error_at_tag("two visibility bindings", "choose local state or an island to control visibility")
        key = values.get("data-plume-key", "").strip()
        share = values.get("data-plume-share")
        if share is not None:
            if not key:
                self.error_at_tag("shared artwork needs data-plume-key", "give the item a stable public key")
            elif len(key) > 128 and (self.rendered or "{{" not in key):
                self.error_at_tag("shared key is too long", "use a public key up to 128 characters")
            elif self.rendered and (share, key) in self.shared:
                self.error_at_tag(f"duplicate shared key in {share!r}", "use each share name and key once per page")
            self.shared.add((share, key))
        siblings = self.stack[-1][1] if self.stack else None
        if siblings is not None:
            if not key:
                self.error_at_tag("reorder child needs data-plume-key", "use a stable key on every direct child")
            elif self.rendered and key in siblings:
                self.error_at_tag("duplicate reorder key", "use unique stable keys inside each group")
            siblings.add(key)
        if tag not in VOID:
            self.stack.append((tag, set() if values.get("data-plume-group") == "reorder" else None))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)


def check(source: str, report: Report, first: int = 1, *, rendered: bool = False) -> frozenset[str]:
    """Return actual HTML attributes. Text, comments and scripts cannot opt a site in."""
    if not _MARKER.search(source) and "data-plume-show" not in source:
        return frozenset()
    parser = _Check(report, first, rendered)
    parser.feed(source)
    parser.close()
    return frozenset(parser.features)


@cache
def assets(navigation: bool = False, *, timeline: bool = False, layout: bool = False) -> dict[str, tuple[str, str]]:
    result = {}
    for ext, mime in (("css", "text/css"), ("js", "text/javascript")):
        source = (files("plume") / "runtime" / f"motion.{ext}").read_text(encoding="utf-8")
        if layout and ext == "js":
            source += (files("plume") / "runtime" / "layout.js").read_text(encoding="utf-8")
        if timeline and ext == "js":
            source += (files("plume") / "runtime" / "timeline.js").read_text(encoding="utf-8")
        if navigation and ext == "js":
            source += (files("plume") / "runtime" / "navigation.js").read_text(encoding="utf-8")
        digest = hashlib.sha256(source.encode()).hexdigest()[:12]
        result[f"/_plume/motion-{digest}.{ext}"] = (source, mime)
    return result


@cache
def inline(navigation: bool = False, *, timeline: bool = False, layout: bool = False) -> str:
    (css, _), (js, _) = assets(navigation, timeline=timeline, layout=layout).values()
    return f'<style data-plume-motion-css>{css}</style><script data-plume-motion-js>{js}</script>'


def tags(base: str, nonce: str | None = None, *, navigation: bool = False, timeline: bool = False, layout: bool = False) -> str:
    css, js = (html.escape(base + path) for path in assets(navigation, timeline=timeline, layout=layout))
    n = f' nonce="{html.escape(nonce)}"' if nonce else ""
    return f'<link rel="stylesheet" href="{css}"><script data-plume-motion-js src="{js}" defer{n}></script>'

"""Compile post interactions into the page: element attributes, hidden fields, region markers, the runtime.

See docs/design/form-submissions.md. The checked template is never changed; the
render template is compiled from a rewritten copy of the layout source.
"""

import hashlib
import html
import re
from functools import cache
from importlib.resources import files

from plume.model import Interaction, PlumeDocument, PostEffect

RUNTIME_PATH = "/_plume/plume.js"
CSRF_MARK = "\ue000plume-csrf\ue000"  # Kida drops source comments, so a private-use sentinel
PAGE_FIELD = "_plume_page"

_START_TAG = re.compile(r"<([A-Za-z][\w-]*)\b([^<>]*?)>", re.S)
_ID_ATTR = re.compile(r"""\bid\s*=\s*["']([^"'{}]+)["']""")
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")


@cache
def runtime_source() -> str:
    return (files("plume") / "runtime" / "plume.js").read_text(encoding="utf-8")


@cache
def runtime_version() -> str:
    return hashlib.sha256(runtime_source().encode()).hexdigest()[:12]


def runtime_url(prefix: str = "/") -> str:
    return f"{prefix.rstrip('/')}{RUNTIME_PATH}?v={runtime_version()}"


def script_tag(prefix: str = "/", nonce: str | None = None) -> str:
    n = f' nonce="{html.escape(nonce)}"' if nonce else ""
    return f'<script src="{html.escape(runtime_url(prefix))}" defer{n}></script>'


def posts(doc: PlumeDocument) -> list[Interaction]:
    return [it for it in doc.interactions if isinstance(it.effect, PostEffect)]


def targets(doc: PlumeDocument) -> list[str]:
    seen: list[str] = []
    for it in posts(doc):
        assert isinstance(it.effect, PostEffect)
        if it.effect.replace not in seen:
            seen.append(it.effect.replace)
    return seen


def placeholders(path: str) -> list[str]:
    return PLACEHOLDER.findall(path)


def kida_path(path: str) -> str:
    """/chat/c/{thread}/send -> /chat/c/{{ thread }}/send, static parts escaped."""
    out, pos = [], 0
    for m in PLACEHOLDER.finditer(path):
        out.append(html.escape(path[pos:m.start()]))
        out.append("{{ " + m.group(1) + " }}")
        pos = m.end()
    out.append(html.escape(path[pos:]))
    return "".join(out)


def _attrs(it: Interaction) -> str:
    eff = it.effect
    assert isinstance(eff, PostEffect)
    parts = [
        f'data-plume-on="{it.on}"',
        f'data-plume-path="{kida_path(eff.path)}"',
        f'data-plume-target="{eff.replace}"',
        f'data-plume-swap="{eff.swap or "outerHTML"}"',
    ]
    if eff.reset:
        parts.append("data-plume-reset")
    parts.append('hx-boost="false"')
    return " " + " ".join(parts)


def enhance_source(doc: PlumeDocument) -> str:
    """The layout source with every post interaction compiled onto its element."""
    src = doc.layout.source
    by_el: dict[str, Interaction] = {}
    for it in posts(doc):
        by_el.setdefault(it.element, it)
    if not by_el:
        return src
    out: list[str] = []
    pos = 0
    for m in _START_TAG.finditer(src):
        idm = _ID_ATTR.search(m.group(2))
        if not idm or idm.group(1) not in by_el:
            continue
        it = by_el.pop(idm.group(1))
        close = m.end() - 1
        if src[close - 1] == "/":
            close -= 1
        out += [src[pos:close], _attrs(it), src[close:m.end()]]
        if m.group(1).lower() == "form":
            out.append(f'<input type="hidden" name="{PAGE_FIELD}" value="{{{{ page.path or \'\' }}}}">{CSRF_MARK}')
        pos = m.end()
    out.append(src[pos:])
    return "".join(out)


def mark(name: str, inner: str) -> str:
    """A region: the comment markers the runtime finds and swaps between."""
    return f"<!--plume:{name}-->{inner}<!--/plume:{name}-->"


def fill_csrf(text: str, field: str = "") -> str:
    return text.replace(CSRF_MARK, field) if CSRF_MARK in text else text


__all__ = ["CSRF_MARK", "PAGE_FIELD", "RUNTIME_PATH", "enhance_source", "fill_csrf", "kida_path", "mark", "placeholders", "posts", "runtime_source", "runtime_url", "runtime_version", "script_tag", "targets"]

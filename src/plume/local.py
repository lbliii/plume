"""Compile explicitly bound scalar state, independently of post handlers."""

import html
import json
import re
from functools import cache
from importlib.resources import files

from plume.model import LiteralSource, PlumeDocument, SetEffect, ToggleEffect

_BIND = re.compile(r"""\sdata-plume-(text|show|pressed|expanded)\s*=\s*(["'])([a-z][a-z0-9_]*)\2""")


def bindings(source: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for match in _BIND.finditer(source):
        found.setdefault(match[3], set()).add(match[1])
    return found


def _value(value):
    # Preserve exact scalar display, including integers beyond Number.MAX_SAFE_INTEGER.
    return value if isinstance(value, bool) else str(value)


def manifest(doc: PlumeDocument) -> str:
    if not doc.interactions:
        return ""
    bound = bindings(doc.layout.source)
    initial = {}
    actions = []
    data = doc.data_by_name()
    for item in doc.interactions:
        effect = item.effect
        if not isinstance(effect, (SetEffect, ToggleEffect)) or effect.state not in bound:
            continue
        source = data[effect.state].source
        assert isinstance(source, LiteralSource)
        initial[effect.state] = _value(source.value)
        action = [item.element, item.on, effect.state]
        if isinstance(effect, SetEffect):
            action.append(_value(effect.to))
        actions.append(action)
    if not actions:
        return ""
    encoded = json.dumps([initial, actions], ensure_ascii=True, separators=(",", ":"))
    # Also safe when passed through Kida as part of a standalone document.
    return html.escape(encoded).replace("{", "&#123;").replace("}", "&#125;")


def wrap(source: str, config: str) -> str:
    if not config:
        return source
    return f'<div data-plume-local="{config}" style="display:contents">{source}</div>'


@cache
def runtime_tag() -> str:
    js = (files("plume") / "runtime" / "local.js").read_text(encoding="utf-8")
    return f"<script>{js}</script>"

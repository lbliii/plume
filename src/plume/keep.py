"""Compile @keep: state that survives partial navigation. See docs/design/state-across-navigation.md.

The server does all the naming. Each kept element gets its full storage key written
into the HTML, so the browser runtime (keep.js) never has to know about routes,
parameters or tenants. Islands reuse storage_key() and keep_attributes() for their
own declared state instead of inventing a second storage scheme.
"""

import html
import re
from functools import cache
from importlib import resources
from urllib.parse import quote

from plume.model import Keep

KEY_PREFIX = "plume:keep:1"


def storage_key(namespace: str, name: str, values: dict[str, str]) -> str:
    """plume:keep:1:<namespace>:<keep name>:<param=value&...>

    Keep names are app-wide: two files that declare the same name share one saved
    value (a chat page and its inspector sub-page share the composer draft).
    """
    parts = "&".join(f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in sorted(values.items()))
    return ":".join((KEY_PREFIX, quote(namespace, safe=""), name, parts))


def split_values(keep: Keep, folder_params: tuple[str, ...], params: dict[str, str]) -> dict[str, str]:
    """The parameter values that split this keep's saved value."""
    names = folder_params if keep.by is None else keep.by
    return {n: params[n] for n in names if n in params}


def keep_attributes(keep: Keep, key: str) -> str:
    if keep.kind == "element":
        return f' hx-preserve="true" data-plume-keep-element="{html.escape(keep.name)}"'
    out = f' data-plume-keep="{html.escape(key)}" data-plume-keep-v="{keep.version}" data-plume-keep-clear="{keep.clear}"'
    if keep.max_age is not None:
        out += f' data-plume-keep-age="{keep.max_age}"'
    return out


def inject(text: str, element_id: str, attrs: str) -> tuple[str, bool]:
    """Add attrs to the first start tag whose id is element_id. Returns (html, found)."""
    rx = re.compile(r"<([A-Za-z][\w-]*)(\s[^<>]*?\bid\s*=\s*([\"'])" + re.escape(element_id) + r"\3[^<>]*?)(\s*/?)>", re.S)
    m = rx.search(text)
    if m is None:
        return text, False
    tag_attrs = m.group(2)
    if "data-plume-keep" in tag_attrs or "hx-preserve" in tag_attrs:
        return text, True
    new = f"<{m.group(1)}{tag_attrs}{attrs}{m.group(4)}>"
    return text[: m.start()] + new + text[m.end():], True


@cache
def runtime_source() -> str:
    return resources.files("plume").joinpath("keep.js").read_text(encoding="utf-8")


def runtime_tag() -> str:
    return '<script data-plume-runtime="keep">' + runtime_source() + "</" + "script>\n"


__all__ = ["KEY_PREFIX", "inject", "keep_attributes", "runtime_source", "runtime_tag", "split_values", "storage_key"]

"""Named regions: blocks that refresh on their own, without a page swap.

Design: docs/design/partial-refresh-regions.md. A file lists region names in its
@plume header (regions = ["chat_status"]); each must be a block of that file. In a
route tree the host wraps each region in a stable element and adds a hidden
refresher that re-fetches just that region when the plume:refresh-<name> event
reaches the body (from a script, or an HX-Trigger response header).
"""

import html
from collections.abc import Iterable, Sequence

from kida import Template

from plume.diagnostics import Report
from plume.model import PlumeDocument

REGION_PREFIX = "plume-region-"
REFRESH_PREFIX = "plume-refresh-"
EVENT_PREFIX = "plume:refresh-"
RESERVED = frozenset({"content", "nav"})
VARY = ("HX-Request", "HX-Target", "HX-Current-URL")

# tags whose body does not render once, in place, with the page's own context
_REPEATING = frozenset({"For", "AsyncFor", "While", "Def", "CallBlock", "Region", "Embed", "Slot"})


class UnknownRegion(LookupError):
    """No file in the app declares this region."""


class RegionNotOnRoute(LookupError):
    """The region exists in the app, but no file of this route declares it."""


def _walk(nodes: Sequence[object] | None, stack: tuple[tuple[str, str], ...], out: dict[str, tuple[tuple[str, str], ...]]) -> None:
    for node in nodes or ():
        kind = type(node).__name__
        here = stack
        if kind == "Block":
            name = getattr(node, "name", None)
            if isinstance(name, str):
                out.setdefault(name, stack)
                here = (*stack, ("block", name))
        elif kind in _REPEATING:
            here = (*stack, ("repeat", kind.lower()))
        for attr in ("body", "else_", "empty"):
            _walk(getattr(node, attr, None), here, out)
        for item in getattr(node, "elif_", None) or ():
            if isinstance(item, tuple) and len(item) == 2:
                _walk(item[1], here, out)


def block_ancestry(template: Template) -> dict[str, tuple[tuple[str, str], ...]]:
    """Each block name, with what encloses it: ("block", name) or ("repeat", tag) pairs, outermost first."""
    ast = getattr(template, "optimized_ast", None) or getattr(template, "_optimized_ast", None)
    out: dict[str, tuple[tuple[str, str], ...]] = {}
    if ast is not None:
        _walk(getattr(ast, "body", None), (), out)
    return out


def check_regions(doc: PlumeDocument, template: Template, report: Report, block_lines: dict[str, int] | None = None) -> None:
    """File-level rules, BNG-361 to 365."""
    names = doc.meta.regions
    if not names:
        return
    blocks = set(template.list_blocks())
    ancestry = block_ancestry(template)
    seen: set[str] = set()
    lines = block_lines or {}
    for name in names:
        line = lines.get(name)
        if name in seen:
            report.error("BNG-363", f"region {name!r} is listed twice", None, "list each region once")
            continue
        seen.add(name)
        if name in RESERVED:
            report.error("BNG-362", f"{name!r} cannot be a region", None, "content is the slot and nav already refreshes on every navigation; wrap the part you want in its own block")
            continue
        if name not in blocks:
            report.error("BNG-361", f"region {name!r} is not a block in this layout", None, "add {% block " + name + " %}...{% end %} around the part that refreshes")
            continue
        enclosing = ancestry.get(name, ())
        if any(k == "repeat" for k, _ in enclosing):
            tag = next(v for k, v in enclosing if k == "repeat")
            report.error("BNG-365", f"region {name!r} sits inside a {tag}", line, "a region renders once per page; move the block outside the loop or def")
            continue
        outer = [v for k, v in enclosing if k == "block" and (v in RESERVED or v in names)]
        if outer:
            report.error("BNG-364", f"region {name!r} is nested inside {outer[-1]!r}", line, "regions cannot nest inside each other, the content slot or nav; make them siblings")
            continue
        inner = [b for b, anc in ancestry.items() if ("block", name) in anc and (b in RESERVED or b in names)]
        if inner:
            report.error("BNG-364", f"region {name!r} contains {inner[0]!r}", line, "regions cannot contain another region, the content slot or nav; make them siblings")


def wrap(name: str, url: str, inner: str, *, oob: bool = False) -> str:
    """The region's element plus its hidden refresher. oob=True marks both for an out-of-band swap."""
    o = ' hx-swap-oob="true"' if oob else ""
    u = html.escape(url, quote=True)
    return (
        f'<div id="{REGION_PREFIX}{name}" class="plume-region" data-plume-region="{name}"{o} style="display:contents">{inner}</div>'
        f'<span id="{REFRESH_PREFIX}{name}" hidden{o} hx-get="{u}" hx-trigger="{EVENT_PREFIX}{name} from:body" '
        f'hx-target="#{REGION_PREFIX}{name}" hx-swap="innerHTML"></span>'
    )


def refresh_trigger(names: Iterable[str]) -> str:
    """The HX-Trigger header value that makes the browser refresh these regions."""
    return ", ".join(EVENT_PREFIX + n for n in names)


def region_from_target(target: str | None) -> str | None:
    if target and target.startswith(REGION_PREFIX) and len(target) > len(REGION_PREFIX):
        return target[len(REGION_PREFIX):]
    return None


__all__ = ["EVENT_PREFIX", "REGION_PREFIX", "REFRESH_PREFIX", "RegionNotOnRoute", "UnknownRegion", "VARY", "block_ancestry", "check_regions", "refresh_trigger", "wrap"]

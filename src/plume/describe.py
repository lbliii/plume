"""Machine-readable page contracts for editors. Never import host code."""

from dataclasses import asdict
from pathlib import Path

from plume import islands, parser
from plume.model import InputSource, LoaderSource, PostEffect
from plume.page import Analysis, analyze
from plume.routes import RouteTree
from plume.types import OptionalOf, SCALARS, render_type
from plume.validate import EVENTS, SWAPS


def _file(analysis: Analysis) -> dict:
    doc, template = analysis.document, analysis.template
    if not doc:
        return {"parsed": False}
    entries = {}
    for d in doc.data:
        src = d.source
        entries[d.name] = {
            "type": render_type(d.type),
            "source": type(src).__name__.removesuffix("Source").lower(),
            **({"loader": src.name, "args": list(src.args)} if isinstance(src, LoaderSource) else {}),
            "required_input": isinstance(src, InputSource)
            and not src.has_default
            and not isinstance(d.type, OptionalOf),
            "query": getattr(src, "query", False),
            "line": d.line,
        }
    actions = []
    for it in doc.interactions:
        effect = it.effect
        target = {"path": effect.path, "replace": effect.replace} if isinstance(effect, PostEffect) else {}
        actions.append(
            {
                "name": it.name,
                "element": it.element,
                "on": it.on,
                "line": it.line,
                "effect": type(effect).__name__.removesuffix("Effect").lower(),
                **target,
            }
        )
    return {
        "parsed": True,
        "version": doc.version,
        "route": doc.meta.route,
        "data": entries,
        "records": {
            name: {k: render_type(t) for k, t in fields.items()}
            for name, fields in doc.record_map().items()
        },
        "blocks": sorted(template.list_blocks()) if template else [],
        "defs": {
            name: [{"name": p.name, "type": p.annotation, "required": p.is_required} for p in meta.params]
            for name, meta in sorted(template.def_metadata().items())
        }
        if template
        else {},
        "regions": list(doc.meta.regions),
        "actions": actions,
        "islands": sorted(analysis.islands or {}),
        "live": [asdict(s) for s in doc.live],
        "keep": [asdict(k) for k in doc.keeps],
    }


def describe(path: Path | None = None) -> dict:
    """Stable structure. Omit data values, rendered markup and executable Python."""
    info = {
        "version": 1,
        "ok": True,
        "format": 1,
        "sections": list(parser.SECTION_ORDER),
        "keys": {
            "plume": parser.META_KEYS,
            "data": parser.DATA_KEYS,
            "interactions": parser.INTERACTION_KEYS,
            "islands": islands.ISLAND_KEYS,
            "live": parser.LIVE_KEYS,
            "keep": parser.KEEP_KEYS,
        },
        "scalars": SCALARS,
        "events": EVENTS,
        "swaps": SWAPS,
        "effects": {
            "post": "requires a route tree and a host handler",
            "set": "local scalar state with explicit data-plume bindings",
            "toggle": "local scalar state with explicit data-plume bindings",
        },
        "scope": "declarations only",
        "diagnostics": [],
    }
    if path is None:
        return info
    if path.is_dir():
        tree = RouteTree.load(path)
        info.update(
            ok=tree.ok,
            graph=tree.graph.summary(),
            diagnostics=[asdict(i) for i in tree.issues],
            routes=[{"pattern": r.pattern, "page": r.page, "layouts": r.layouts} for r in tree.routes],
            files={name: _file(a) for name, a in sorted(tree._analyses.items())},
            components={n: asdict(c) for n, c in sorted(tree.catalog.components.items())}
            if tree.catalog
            else {},
        )
    else:
        page = analyze(path.read_text(encoding="utf-8"), path)
        from plume.graph import from_analysis

        info.update(
            graph=from_analysis(path, page).summary(),
            ok=page.report.ok,
            diagnostics=[asdict(i) for i in page.report.diagnostics],
            files={path.name: _file(page)},
        )
    return info

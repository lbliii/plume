"""A folder of .plume files as an app: the folder tree is the route tree. Draft.

    store/
      _layout.plume            chrome with {% block content %}{% end %} as the slot
      page.plume               /
      cart/page.plume          /cart
      products/{id}/page.plume /products/{id}

Rules (SPEC section 16):

* page.plume is a route; _layout.plume wraps every route at or below its folder.
* A {name} folder is a parameter. Its page declares name as a str input.
* A layout has exactly one slot: a block named content.
* Each file declares its own data. Route parameters fill inputs of the same name in
  every file of the chain. file + pick = "name" picks one entry, by parameter value,
  out of a JSON object; no entry means the route does not exist (404).
* Links are checked by rendering every route that can be enumerated and matching
  each internal href against the tree.
"""

import html
import os
import re
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path

from typing import Any

from plume.diagnostics import PlumeNotFound, did_you_mean
from plume.loaders import LOADERS_FILE, LoadContext, Loaders, PlumeLoaderError, key_combos
from plume.model import FileSource, InputSource, LoaderSource
from plume.page import Analysis, Page, analyze
from plume.types import check_value, render_type
from plume import validate

PAGE_FILE = "page.plume"
LAYOUT_FILE = "_layout.plume"
SLOT = "content"
SLOT_PREFIX = "plume-slot-"
NAV = "nav"  # optional layout block, re-rendered on every navigation
NAV_PREFIX = "plume-nav-"

_PARAM = re.compile(r"^\{([a-z][a-z0-9_]*)\}$")
_STATIC = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_HREF = re.compile(r"""\bhref\s*=\s*["']([^"']*)["']""")


RouteNotFound = PlumeNotFound  # no route answers the path, or picked data has no entry


class PlumeRenderError(RuntimeError):
    """A route rendered, but its composition is wrong (a layout swallowed its slot)."""


@dataclass(frozen=True, slots=True)
class RouteIssue:
    severity: str  # "error" | "warning"
    code: str
    file: str  # relative to the app folder; "" for the app itself
    message: str
    hint: str | None = None
    line: int | None = None

    def format(self) -> str:
        where = (self.file or ".") + (f":{self.line}" if self.line else "")
        text = f"{where}: {self.severity} {self.code}: {self.message}"
        return text + (f"\n    hint: {self.hint}" if self.hint else "")


@dataclass(frozen=True, slots=True)
class Route:
    pattern: str  # "/products/{id}"
    segments: tuple[str, ...]  # ("products", "{id}")
    page: str  # relative file
    layouts: tuple[str, ...]  # outermost first

    @property
    def params(self) -> tuple[str, ...]:
        return tuple(m.group(1) for s in self.segments if (m := _PARAM.match(s)))

    def match(self, parts: list[str]) -> dict[str, str] | None:
        if len(parts) != len(self.segments):
            return None
        out: dict[str, str] = {}
        for seg, part in zip(self.segments, parts):
            if m := _PARAM.match(seg):
                if not part:
                    return None
                out[m.group(1)] = part
            elif seg != part:
                return None
        return out

    def url(self, params: dict[str, str]) -> str:
        return "/" + "/".join(params[m.group(1)] if (m := _PARAM.match(s)) else s for s in self.segments)


@dataclass(slots=True)
class RouteTree:
    root: Path
    routes: list[Route] = field(default_factory=list)
    issues: list[RouteIssue] = field(default_factory=list)
    _analyses: dict[str, Analysis] = field(default_factory=dict)
    _pages: dict[str, Page] = field(default_factory=dict)
    loaders: Loaders | None = None  # Python loaders for load = ... entries; the host passes them
    services: Any = None  # handed to loaders as ctx.services (a DB handle, app state)

    # -- loading ---------------------------------------------------------

    @classmethod
    def load(cls, root: str | Path, *, loaders: Loaders | None = None, services: Any = None) -> "RouteTree":
        tree = cls(Path(root), loaders=loaders, services=services)
        tree._discover()
        return tree

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    def _err(self, code: str, file: str, message: str, hint: str | None = None, line: int | None = None) -> None:
        self.issues.append(RouteIssue("error", code, file, message, hint, line))

    def _warn(self, code: str, file: str, message: str, hint: str | None = None, line: int | None = None) -> None:
        self.issues.append(RouteIssue("warning", code, file, message, hint, line))

    def _discover(self) -> None:
        if not self.root.is_dir():
            self._err("BNG-501", "", f"{self.root} is not a folder")
            return
        layouts_at: dict[tuple[str, ...], str] = {}
        has_route_below: dict[tuple[str, ...], bool] = {}
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            here = Path(dirpath)
            rel_parts = here.relative_to(self.root).parts
            rel_dir = "/".join(rel_parts)
            # prune and check sub-folders before descending
            keep: list[str] = []
            params: list[str] = []
            for d in sorted(dirnames):
                full = here / d
                rel = f"{rel_dir}/{d}".lstrip("/")
                if d.startswith(".") or d == "__pycache__":
                    continue
                if full.is_symlink():
                    self._warn("BNG-502", rel, "symlinked folder is not followed", "copy the folder in; links could make a cycle or escape the app")
                    continue
                if _PARAM.match(d):
                    params.append(d)
                    continue
                if not _STATIC.match(d):
                    m = re.match(r"^\{(.*)\}$", d)
                    if m:
                        self._err("BNG-503", rel, f"parameter folder {d!r} is not a valid name", "use {name} with a lower_snake_case name, such as {slug}")
                    else:
                        fix = re.sub(r"[^a-z0-9]+", "-", d.lower()).strip("-") or "name"
                        self._err("BNG-504", rel, f"folder {d!r} is not a valid URL segment", f"use lowercase letters, digits and hyphens, such as {fix!r}")
                    continue
                keep.append(d)
            if len(params) > 1:
                self._err("BNG-505", rel_dir, f"more than one parameter folder here: {', '.join(params)}", "a URL segment can only be one parameter; merge them into one folder")
            keep.extend(params[:1])
            # case-insensitive filesystems: two folders that differ only by case would be one route
            dirnames[:] = sorted(keep)

            names = set(filenames)
            if LAYOUT_FILE in names:
                layouts_at[rel_parts] = f"{rel_dir}/{LAYOUT_FILE}".lstrip("/")
            for f in sorted(filenames):
                rel = f"{rel_dir}/{f}".lstrip("/")
                if f == LOADERS_FILE and rel_parts:
                    self._warn("BNG-574", rel, f"{LOADERS_FILE} below the app root is never run", f"move the loaders into the app root's {LOADERS_FILE}; Plume runs no Python from route folders")
                if f.endswith(".plume") and f not in (PAGE_FILE, LAYOUT_FILE):
                    stem = f.removesuffix(".plume")
                    self._err("BNG-506", rel, f"{f} is not a route file", f"name routes page.plume inside a folder: {stem}/page.plume")
            if PAGE_FILE in names:
                chain = tuple(layouts_at[rel_parts[:i]] for i in range(len(rel_parts) + 1) if rel_parts[:i] in layouts_at)
                self.routes.append(Route("/" + "/".join(rel_parts), rel_parts, f"{rel_dir}/{PAGE_FILE}".lstrip("/"), chain))
                for i in range(len(rel_parts) + 1):
                    has_route_below[rel_parts[:i]] = True
            elif not dirnames and not rel_parts == ():
                self._warn("BNG-507", rel_dir, "folder has no page.plume and nothing below it", "add page.plume or remove the folder")
        for parts, layout in layouts_at.items():
            if not has_route_below.get(parts):
                self._warn("BNG-508", layout, "layout wraps no route", "add a page.plume at or below this folder")
        if not self.routes and self.ok:
            self._err("BNG-509", "", "no routes: the app folder has no page.plume")
        self.routes.sort(key=_route_order)
        seen: dict[str, str] = {}
        for r in self.routes:
            if r.pattern in seen:
                self._err("BNG-518", r.page, f"route {r.pattern} is defined twice", f"also defined by {seen[r.pattern]}")
            seen.setdefault(r.pattern, r.page)
        self._load_files()

    def _load_files(self) -> None:
        files = sorted({r.page for r in self.routes} | {l for r in self.routes for l in r.layouts})
        for rel in files:
            path = self.root / rel
            result = analyze(path.read_text(encoding="utf-8"), path)
            self._analyses[rel] = result
            for d in result.report.diagnostics:
                self.issues.append(RouteIssue(d.severity, d.code, rel, d.message, d.hint, d.line))
            if result.report.ok and result.document is not None and result.template is not None:
                self._pages[rel] = Page(result.document, result.template, result.template.environment, result.report, path.parent)
        for rel, page in self._pages.items():
            if rel.endswith(LAYOUT_FILE):
                self._check_layout(rel, page)
        for route in self.routes:
            self._check_route(route)
        self._check_loaders()

    def _check_loaders(self) -> None:
        used: set[str] = set()
        for rel, page in sorted(self._pages.items()):
            for name, src in page.loads:
                line = page.document.data_by_name()[name].line
                used.add(src.name)
                if self.loaders is None:
                    self._err("BNG-570", rel, f"{name} loads {src.name!r}, but the app has no loaders", f"define loaders = Loaders() in the app root's {LOADERS_FILE}, or pass loaders= to route_app", line)
                elif src.name not in self.loaders:
                    known = self.loaders.names
                    self._err("BNG-571", rel, f"{name} loads {src.name!r}, which no loader is registered as", did_you_mean(src.name, known) or ("registered: " + ", ".join(known) if known else "register it with @loaders.get(...)"), line)
                else:
                    problem = self.loaders[src.name].arg_problem(src.args)
                    if problem:
                        self._err("BNG-572", rel, f"{name}: loader {src.name!r} does not match args {list(src.args)}: {problem}", "the page's args and the function's parameters must name the same inputs", line)
        if self.loaders is not None and self.ok:
            for lname in self.loaders.names:
                if lname not in used:
                    self._warn("BNG-573", "", f"loader {lname!r} is registered but no page loads it")

    # -- loaders ------------------------------------------------------------

    def _load_calls(self, route: Route, params: dict[str, str]):
        """Every (file, page, data name, loader name, args) the route's chain needs, outermost first."""
        for rel in (*route.layouts, route.page):
            page = self.page(rel)
            if not page.loads:
                continue
            given = page.input_values(_inputs(page, params))
            for name, src in page.loads:
                yield rel, page, name, src.name, {a: given.get(a) for a in src.args}

    def _ctx(self, path: str, params: dict[str, str], request: Any) -> LoadContext:
        return LoadContext(path=path, params=dict(params), services=self.services, request=request)

    def resolve(self, path: str, *, request: Any = None) -> dict[str, dict[str, object]]:
        """Call every loader the route at path needs. Returns {file: {data name: value}}.

        One loader with the same args is called once per render, even when the page and a
        layout both load it. Live data (gap 6) re-runs this to refresh a region.
        """
        route, params = self.match(path)
        return self._resolve(route, params, request)

    def _resolve(self, route: Route, params: dict[str, str], request: Any) -> dict[str, dict[str, object]]:
        calls = list(self._load_calls(route, params))
        if not calls:
            return {}
        loaders = self._need_loaders()
        ctx = self._ctx(route.url(params), params, request)
        memo: dict[tuple[str, str], object] = {}
        for _, _, _, lname, args in calls:
            key = (lname, repr(sorted(args.items())))
            if key not in memo:
                memo[key] = loaders.call(lname, args, ctx)
        return self._fill(calls, memo)

    async def aresolve(self, path: str, *, request: Any = None) -> dict[str, dict[str, object]]:
        route, params = self.match(path)
        return await self._aresolve(route, params, request)

    async def _aresolve(self, route: Route, params: dict[str, str], request: Any) -> dict[str, dict[str, object]]:
        import asyncio

        calls = list(self._load_calls(route, params))
        if not calls:
            return {}
        loaders = self._need_loaders()
        ctx = self._ctx(route.url(params), params, request)
        keys: dict[tuple[str, str], tuple[str, dict[str, object]]] = {}
        for _, _, _, lname, args in calls:
            keys.setdefault((lname, repr(sorted(args.items()))), (lname, args))
        results = await asyncio.gather(*(loaders.acall(n, a, ctx) for n, a in keys.values()))
        return self._fill(calls, dict(zip(keys, results)))

    def _need_loaders(self) -> Loaders:
        if self.loaders is None:
            raise PlumeLoaderError("?", "this tree has load = ... entries but no loaders; pass loaders=")
        return self.loaders

    def _fill(self, calls, memo) -> dict[str, dict[str, object]]:
        out: dict[str, dict[str, object]] = {}
        for rel, page, name, lname, args in calls:
            value = memo[(lname, repr(sorted(args.items())))]
            decl = page.document.data_by_name()[name]
            problems = check_value(value, decl.type, page.document.record_map(), name)
            if problems:
                raise PlumeLoaderError(lname, f"returned a value that does not fit {name}: {render_type(decl.type)} ({problems[0]})")
            out.setdefault(rel, {})[name] = value
        return out

    def _check_layout(self, rel: str, page: Page) -> None:
        if SLOT not in page.blocks:
            self._err("BNG-519", rel, "layout has no content slot", "put {% block content %}{% end %} where the route's page goes")
        if page.document.meta.route is not None:
            self._err("BNG-511", rel, "a layout cannot set route", "routes come from folders; remove route from the header")
        folder = tuple(Path(rel).parent.parts)
        params = {m.group(1) for s in folder if (m := _PARAM.match(s))}
        for d in page.document.data:
            if isinstance(d.source, InputSource) and not d.source.has_default and validate.render_type(d.type)[-1:] != "?":
                if d.name not in params:
                    self._err("BNG-512", rel, f"layout input {d.name!r} is required but no parameter above it fills it", "give it a default, make its type optional, or rename it to a parameter of this folder", d.line)

    def _check_route(self, route: Route) -> None:
        page = self._pages.get(route.page)
        if page is None:
            return
        meta_route = page.document.meta.route
        if meta_route is not None and meta_route.rstrip("/") != route.pattern.rstrip("/"):
            self._err("BNG-513", route.page, f"route {meta_route!r} disagrees with the folder, which gives {route.pattern!r}", "remove the route line; the folder decides")
        declared = page.document.data_by_name()
        for p in route.params:
            d = declared.get(p)
            if d is None or not isinstance(d.source, InputSource):
                self._err("BNG-514", route.page, f"parameter {{{p}}} is not declared as an input", f'add [{p}] with type = "str" and input = true')
            elif validate.render_type(d.type) not in ("str", "str?"):
                self._err("BNG-515", route.page, f"parameter {{{p}}} must be declared as str", None, d.line)
        for d in page.document.data:
            if isinstance(d.source, InputSource) and d.name not in route.params and not d.source.has_default and validate.render_type(d.type)[-1:] != "?":
                self._err("BNG-516", route.page, f"input {d.name!r} is required but the route has no such parameter", "give it a default, or make it a parameter folder", d.line)
        for rel in (*route.layouts, route.page):
            p = self._pages.get(rel)
            if p is None:
                continue
            for d in p.document.data:
                if isinstance(d.source, FileSource) and d.source.pick and not set(d.source.pick) <= set(route.params):
                    bad = [p for p in d.source.pick if p not in route.params]
                    self._err("BNG-517", rel, f"{d.name} picks by {bad[0]!r}, which is not a parameter of {route.pattern}", None, d.line)

    # -- matching and rendering -----------------------------------------

    def match(self, path: str) -> tuple[Route, dict[str, str]]:
        path = path.split("?", 1)[0].split("#", 1)[0]
        parts = [p for p in path.strip("/").split("/")] if path.strip("/") else []
        for route in self.routes:
            params = route.match(parts)
            if params is not None:
                return route, params
        raise RouteNotFound(path)

    def page(self, rel: str) -> Page:
        try:
            return self._pages[rel]
        except KeyError:
            raise RouteNotFound(f"{rel} did not load; run plume check") from None

    def render(self, path: str, *, document: bool = True, from_slot: int | None = None, request: Any = None) -> str:
        """Render a URL with its layouts composed. Loaders run here, synchronously.

        from_slot=d renders only what goes inside layout d's slot (for a partial swap).
        """
        route, params = self.match(path)
        return self._compose(route, params, self._resolve(route, params, request), document, from_slot)

    async def arender(self, path: str, *, document: bool = True, from_slot: int | None = None, request: Any = None) -> str:
        """render() for async hosts: async loaders are awaited, sync loaders run in a worker thread."""
        route, params = self.match(path)
        return self._compose(route, params, await self._aresolve(route, params, request), document, from_slot)

    def _compose(self, route: Route, params: dict[str, str], values: dict[str, dict[str, object]], document: bool, from_slot: int | None) -> str:
        url = route.url(params)
        page = self.page(route.page)
        body = page.render(_inputs(page, params), path=url, loaded=values.get(route.page))
        start = 0 if from_slot is None else from_slot + 1
        oob = ""
        if from_slot is not None:
            # layouts that stay on screen: refresh their nav block out of band so the active item follows
            for depth in range(0, min(from_slot + 1, len(route.layouts))):
                layout = self.page(route.layouts[depth])
                if NAV in layout.blocks:
                    nav = layout._template.render_block(NAV, **layout.context(_inputs(layout, params), path=url, loaded=values.get(route.layouts[depth])))
                    oob += f'<div id="{NAV_PREFIX}{depth}" hx-swap-oob="true" style="display:contents">{nav}</div>'
        for depth in range(len(route.layouts) - 1, start - 1, -1):
            layout = self.page(route.layouts[depth])
            ctx = layout.context(_inputs(layout, params), path=url, loaded=values.get(route.layouts[depth]))
            slot = f'<div id="{SLOT_PREFIX}{depth}" class="plume-slot">{body}</div>'
            blocks = {SLOT: slot}
            if NAV in layout.blocks:
                nav = layout._template.render_block(NAV, **ctx)
                blocks[NAV] = f'<div id="{NAV_PREFIX}{depth}" style="display:contents">{nav}</div>'
            inner = layout._template.render_with_blocks(blocks, **ctx)
            if f'id="{SLOT_PREFIX}{depth}"' not in inner:
                raise PlumeRenderError(f"{route.layouts[depth]} did not render its content slot for {url}; is the block inside an if?")
            body = (
                f'<div class="plume-layout" hx-boost="true" hx-target="#{SLOT_PREFIX}{depth}" '
                f'hx-swap="innerHTML transition:true show:window:top" style="display:contents">{inner}</div>'
            )
        title = html.escape(page.title)
        if from_slot is not None:
            return f"<title>{title}</title>{body}{oob}"
        if not document:
            return body
        meta = page.document.meta
        desc = f'<meta name="description" content="{html.escape(meta.description)}">\n' if meta.description else ""
        return (
            f'<!doctype html>\n<html lang="{html.escape(meta.lang)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n{desc}"
            "<style>@view-transition{navigation:auto}.plume-slot{view-transition-name:plume-slot}</style>\n"
            f"</head>\n<body>\n{body}\n</body>\n</html>\n"
        )

    def dynamic(self, path: str) -> bool:
        """True when the route at path calls a loader, so its HTML must not be cached."""
        route, _ = self.match(path)
        return any(self.page(rel).loads for rel in (*route.layouts, route.page) if rel in self._pages)

    def shared_depth(self, path: str, slot: int, previous: str | None) -> bool:
        """True when the route at path sits inside the same layout at slot depth."""
        route, _ = self.match(path)
        if slot >= len(route.layouts):
            return False
        if previous is None:
            return True
        try:
            prev, _ = self.match(previous)
        except RouteNotFound:
            return False
        return slot < len(prev.layouts) and prev.layouts[slot] == route.layouts[slot]

    # -- enumeration, checking, building -----------------------------------

    def urls(self) -> tuple[list[str], list[RouteIssue]]:
        """Every concrete URL: static routes, and parameter routes whose values come from picked data."""
        out: list[str] = []
        issues: list[RouteIssue] = []
        for route in self.routes:
            if not route.params:
                out.append(route.pattern)
                continue
            combos = self._param_combos(route)
            missing = list(route.params) if combos is None else []
            if missing:
                issues.append(RouteIssue("warning", "BNG-520", route.page, f"cannot list values for {', '.join('{' + m + '}' for m in missing)}; links into this route are only checked for shape", "pick an entry from a JSON object with pick = \"" + missing[0] + "\""))
                continue
            for combo in sorted(combos or [], key=lambda c: tuple(c[p] for p in route.params)):
                bad = [v for v in combo.values() if not _STATIC.match(v)]
                if bad:
                    issues.append(RouteIssue("error", "BNG-521", route.page, f"key {bad[0]!r} is not a valid URL segment", "use lowercase letters, digits and hyphens in keys"))
                    continue
                out.append(route.url(combo))
        return out, issues

    def _param_values(self, route: Route) -> dict[str, set[str]]:
        combos = self._param_combos(route)
        if combos is None:
            return {}
        return {p: {c[p] for c in combos} for p in (combos[0] if combos else route.params)}

    def _param_combos(self, route: Route) -> list[dict[str, str]] | None:
        """Parameter values that really exist, joined across every picked file in the chain."""
        joined: list[dict[str, str]] | None = None
        for rel in (*route.layouts, route.page):
            page = self._pages.get(rel)
            if page is None:
                continue
            for d in page.document.data:
                src = d.source
                if not (isinstance(src, FileSource) and src.pick and set(src.pick) <= set(route.params)):
                    continue
                try:
                    data = validate.read_json(page._base_dir, src.path)  # type: ignore[arg-type]
                except (OSError, ValueError):
                    continue
                found = _walk(data, src.pick)
                if joined is None:
                    joined = found
                else:
                    joined = [{**a, **b} for a in joined for b in found if all(a[k] == b[k] for k in a.keys() & b.keys())]
        covered = set(route.params) if joined == [] else set(joined[0]) if joined else set()
        missing = [p for p in route.params if p not in covered]
        if missing and self.loaders is not None and all(self.loaders.has_keys(p) for p in missing):
            try:
                listed = key_combos(missing, self.loaders, self._ctx(route.pattern, {}, None))
            except Exception:  # noqa: BLE001 - a key lister that fails leaves the route unlisted
                return None
            joined = [{**a, **b} for a in (joined or [{}]) for b in listed]
            missing = []
        if joined is None or missing:
            return None
        return joined

    def check(self) -> list[RouteIssue]:
        """Structure issues, plus render every listed URL and check its links."""
        issues = list(self.issues)
        if not self.ok:
            return issues
        urls, enum_issues = self.urls()
        issues.extend(enum_issues)
        known = set(urls)
        enumerable = {r.pattern for r in self.routes if not r.params or self._param_combos(r) is not None}
        for url in urls:
            route, _ = self.match(url)
            try:
                text = self.render(url)
            except Exception as e:  # noqa: BLE001 - every render failure is a check failure, including PlumeNotFound
                issues.append(RouteIssue("error", "BNG-522", route.page, f"{url} does not render: {type(e).__name__}: {e}"))
                continue
            for href in sorted(set(_HREF.findall(text))):
                problem = self._link_problem(url, href, known, enumerable, urls)
                if problem:
                    issues.append(RouteIssue("error", "BNG-523", route.page, f"{url} links to {href}: {problem[0]}", problem[1]))
        return issues

    def _link_problem(self, url: str, href: str, known: set[str], enumerable: set[str], urls: list[str]) -> tuple[str, str | None] | None:
        href = html.unescape(href).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")) or re.match(r"^[a-z][a-z0-9+.-]*://", href) or href.startswith("//"):
            return None
        target = href.split("#", 1)[0].split("?", 1)[0]
        if not target.startswith("/"):
            return ("relative link", "write links as absolute paths, such as /cart")
        if target != "/" and target.endswith("/"):
            target = target.rstrip("/")
        try:
            route, _ = self.match(target)
        except RouteNotFound:
            hint = get_close_matches(target, urls, n=1, cutoff=0.5)
            return ("no route matches", f"did you mean {hint[0]!r}?" if hint else "add a folder with page.plume, or fix the link")
        if route.pattern in enumerable and target not in known:
            return (f"matches {route.pattern} but its data has no entry for it", "add the entry to the picked JSON file, or fix the link")
        return None

    def build(self, out_dir: str | Path) -> list[str]:
        """Write every listed URL as out_dir/<url>/index.html. Returns the URLs written."""
        out = Path(out_dir)
        urls, _ = self.urls()
        for url in urls:
            target = out / url.strip("/") / "index.html" if url != "/" else out / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.render(url), encoding="utf-8")
        return urls


def _inputs(page: Page, params: dict[str, str]) -> dict[str, object]:
    return {d.name: params[d.name] for d in page.document.data if isinstance(d.source, InputSource) and d.name in params}


def _route_order(route: Route) -> tuple:
    # static segments before parameters, so /blog/new wins over /blog/{slug}
    return tuple((1 if _PARAM.match(s) else 0, s) for s in route.segments) + ((2, ""),)


def _walk(data: object, names: tuple[str, ...]) -> list[dict[str, str]]:
    if not names:
        return [{}]
    if not isinstance(data, dict):
        return []
    return [{names[0]: str(k), **rest} for k, v in data.items() for rest in _walk(v, names[1:])]


__all__ = ["PlumeRenderError", "Route", "RouteIssue", "RouteNotFound", "RouteTree"]

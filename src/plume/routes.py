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
from urllib.parse import parse_qsl, urlencode, urlsplit

from plume import enhance, local, motion
from plume.components import COMPONENTS_DIR, ComponentCatalog, TypeMode
from plume.diagnostics import Report, PlumeError, PlumeNotFound, PlumeQueryError, did_you_mean
from plume.model import FileSource, InputSource, Interaction, PostEffect, SharedSource
from plume.shared import DATA_DIR, SharedData
from plume.site import Site
from plume.loaders import LOADERS_FILE, LoadContext, Loaders, PlumeLoaderError, key_combos
from plume.page import Analysis, Page, analyze
from plume.types import check_value, render_type
from plume import validate
from plume.regions import RegionNotOnRoute, UnknownRegion, wrap as wrap_region
from plume import keep as keep_mod

PAGE_FILE = "page.plume"
LAYOUT_FILE = "_layout.plume"
SLOT = "content"
SLOT_PREFIX = "plume-slot-"
NAV = "nav"  # optional layout block, re-rendered on every navigation
NAV_PREFIX = "plume-nav-"
RESERVED_ID_PREFIXES = (SLOT_PREFIX, NAV_PREFIX)
MAX_LAYOUT_DEPTH = 8  # layouts in one chain; deeper trees are an error (BNG-540)
LOCAL_SWAP = "innerHTML transition:false show:window:top"
SWAP = "innerHTML transition:true show:window:top"  # how a slot is swapped on a boosted click

_PARAM = re.compile(r"^\{([a-z][a-z0-9_]*)\}$")
_STATIC = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_HREF = re.compile(r"""\bhref\s*=\s*["']([^"']*)["']""")
_ID = re.compile(r"""\bid\s*=\s*["']([^"'{}]+)["']""")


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


@dataclass(frozen=True, slots=True)
class LivePlan:
    file: str  # relative file that declares the live entry
    sub: object  # plume.model.LiveSub
    topic: str  # concrete topic for this URL
    url: str


@dataclass(slots=True)
class RouteTree:
    root: Path
    routes: list[Route] = field(default_factory=list)
    issues: list[RouteIssue] = field(default_factory=list)
    _exact: dict[tuple[str, ...], Route] = field(default_factory=dict, init=False, repr=False)
    _dynamic: dict[int, list[Route]] = field(default_factory=dict, init=False, repr=False)
    _analyses: dict[str, Analysis] = field(default_factory=dict)
    _pages: dict[str, Page] = field(default_factory=dict)
    loaders: Loaders | None = None  # Python loaders for load = ... entries; the host passes them
    services: Any = None  # handed to loaders as ctx.services (a DB handle, app state)
    component_types: TypeMode = "error"  # how hard to check the values passed to shared components
    catalog: ComponentCatalog | None = None
    shared: SharedData = field(default_factory=SharedData.empty)

    site: Site = field(default_factory=Site)
    has_motion: bool = field(default=False, init=False)
    motion_navigation: bool = field(default=False, init=False)
    motion_layout: bool = field(default=False, init=False)
    motion_timeline: bool = field(default=False, init=False)
    _motion_layouts: set[str] = field(default_factory=set, init=False)

    _graph: Any = field(default=None, init=False, repr=False, compare=False)

    @property
    def graph(self):
        """One lazy application index per loaded route tree."""
        if self._graph is None:
            from plume.graph import build

            self._graph = build(self)
        return self._graph

    # -- loading ---------------------------------------------------------

    @classmethod
    def load(cls, root: str | Path, *, component_types: TypeMode = "error", loaders: Loaders | None = None, services: Any = None) -> "RouteTree":
        tree = cls(Path(root), component_types=component_types, loaders=loaders, services=services)
        try:
            tree.site = Site.load(tree.root)
        except (OSError, ValueError) as exc:
            tree._err("BNG-570", ".plume-site.json", str(exc))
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
                if d == COMPONENTS_DIR:  # shared components: not a route folder; read by the catalog
                    if rel_parts:
                        self._err("BNG-530", rel, "_components must sit at the app root", f"move it to {COMPONENTS_DIR}/ beside the top-level page.plume")
                    continue
                if d == DATA_DIR:
                    if rel_parts:
                        self._err("BNG-550", rel, "_data/ only works at the app root", "move it to the app folder; every page reads the same _data/")
                    continue  # the root _data/ is the shared data folder, never a route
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
                    self._warn("BNG-764", rel, f"{LOADERS_FILE} below the app root is never run", f"move the loaders into the app root's {LOADERS_FILE}; Plume runs no Python from route folders")
                if f.endswith(".plume") and f not in (PAGE_FILE, LAYOUT_FILE):
                    stem = f.removesuffix(".plume")
                    self._err("BNG-506", rel, f"{f} is not a route file", f"name routes page.plume inside a folder: {stem}/page.plume")
            if PAGE_FILE in names:
                chain = tuple(layouts_at[rel_parts[:i]] for i in range(len(rel_parts) + 1) if rel_parts[:i] in layouts_at)
                if len(chain) > MAX_LAYOUT_DEPTH and not any(i.code == "BNG-540" and i.file == chain[MAX_LAYOUT_DEPTH] for i in self.issues):
                    self._err("BNG-540", chain[MAX_LAYOUT_DEPTH], f"layouts nest {len(chain)} deep here; the limit is {MAX_LAYOUT_DEPTH}", "fold a section's layout into its parent; each level costs a slot on every swap")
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
        self._index_routes()
        self._load_files()

    def __post_init__(self) -> None:
        if self.routes:
            self._index_routes()

    def _index_routes(self) -> None:
        self._dynamic.clear()
        self._exact.clear()
        for r in self.routes:
            if r.params:
                self._dynamic.setdefault(len(r.segments), []).append(r)
            else:
                self._exact.setdefault(r.segments, r)

    def _load_files(self) -> None:
        self.shared = SharedData.load(self.root)
        for i in self.shared.issues:
            self.issues.append(RouteIssue(i.severity, i.code, i.file, i.message, i.hint))
        self.catalog = ComponentCatalog.load(self.root)
        for ci in self.catalog.issues:
            self.issues.append(RouteIssue(ci.severity, ci.code, ci.file, ci.message, ci.hint, ci.line))
        files = sorted({r.page for r in self.routes} | {l for r in self.routes for l in r.layouts})
        for rel in files:
            path = self.root / rel
            # a layout island lives for the visit (one key per app); a page island for one URL
            result = analyze(path.read_text(encoding="utf-8"), path, shared=self.shared, components=self.catalog, component_types=self.component_types, island_key_by="app" if rel.endswith(LAYOUT_FILE) else "path")
            self._analyses[rel] = result
            for d in result.report.diagnostics:
                self.issues.append(RouteIssue(d.severity, d.code, rel, d.message, d.hint, d.line))
            if result.report.ok and result.document is not None and result.template is not None:
                self._pages[rel] = Page(result.document, result.template, result.template.environment, result.report, path.parent, result.layout_source, shared=self.shared, motion_attrs=result.motion_attrs)
                self._pages[rel]._islands = result.islands or {}
        self.has_motion = any(p.motion_attrs for p in self._pages.values())
        for route in self.routes:
            if route.layouts and any(self.page(rel).motion_attrs for rel in (*route.layouts, route.page) if rel in self._pages):
                self._motion_layouts.add(route.layouts[0])
        self.motion_layout = any(motion.LAYOUT in p.motion_attrs for p in self._pages.values())
        self.motion_timeline = any(motion.TIMELINE in p.motion_attrs for p in self._pages.values())
        self.motion_navigation = any(motion.NAVIGATION in p.motion_attrs for p in self._pages.values())
        self._check_islands()
        if len(self._analyses) == len(files) and all(a.document is not None for a in self._analyses.values()):
            for i in self.shared.unused_issues():  # only when every file parsed, or the count is wrong
                self.issues.append(RouteIssue(i.severity, i.code, i.file, i.message, i.hint))
        for rel, page in self._pages.items():
            for name in sorted(set(_ids(page))):
                if name.startswith(RESERVED_ID_PREFIXES):
                    self._err("BNG-541", rel, f"id {name!r} is reserved for the layouts Plume composes", "rename it; ids starting plume-slot- and plume-nav- mark where swaps land")
        for rel, page in self._pages.items():
            if rel.endswith(LAYOUT_FILE):
                self._check_layout(rel, page)
        for route in self.routes:
            self._check_route(route)
        self._check_loaders()
        self._check_keep_names()
        for rel, page in self._pages.items():
            folder = {m.group(1) for s in Path(rel).parent.parts if (m := _PARAM.match(s))}
            for it in enhance.posts(page.document):
                assert isinstance(it.effect, PostEffect)
                for name in enhance.placeholders(it.effect.path):
                    if name not in folder:
                        self._err("BNG-524", rel, f"{it.name}: path names {{{name}}}, which is not a parameter of this folder", "use a parameter folder above this file, or write the path out", it.line)


    def _check_keep_names(self) -> None:
        """Keep names are app-wide; every file that uses a name must mean the same thing by it."""
        first: dict[str, tuple[str, tuple]] = {}
        for rel, page in sorted(self._pages.items()):
            folder = _folder_params(rel)
            for k in page.document.keeps:
                shape = (k.kind, k.version, k.clear, k.max_age, k.by if k.by is not None else folder)
                if k.name not in first:
                    first[k.name] = (rel, shape)
                elif first[k.name][1] != shape:
                    self._err("BNG-582", rel, f"keep {k.name} is declared differently in {first[k.name][0]}", "a keep name is shared by the whole app; use the same kind, by, clear, version and max_age, or pick another name", k.line)

    # -- post interactions -----------------------------------------------

    def posts(self) -> list[tuple[str, str, Interaction]]:
        """(post path, declaring file, interaction) for every post interaction in the tree."""
        out = []
        for rel, page in sorted(self._pages.items()):
            for it in enhance.posts(page.document):
                assert isinstance(it.effect, PostEffect)
                out.append((it.effect.path, rel, it))
        return out

    @property
    def has_posts(self) -> bool:
        return bool(self.posts())

    def chain(self, path: str) -> tuple[str, ...]:
        route, _ = self.match(path)
        return (*route.layouts, route.page)

    def render_region(self, rel: str, block: str, params: dict[str, str], inputs: dict[str, object] | None = None, *, url: str | None = None, csrf_field: str = "", loaded=None) -> str:
        """One block of one file, for a post reply."""
        page = self.page(rel)
        return page.render_block(block, _inputs(page, params) | dict(inputs or {}), path=url, query=_query(url or ""), csrf_field=csrf_field, loaded=loaded)


    def _check_loaders(self) -> None:
        used: set[str] = set()
        for rel, page in sorted(self._pages.items()):
            for name, src in page.loads:
                line = page.document.data_by_name()[name].line
                used.add(src.name)
                if self.loaders is None:
                    self._err("BNG-760", rel, f"{name} loads {src.name!r}, but the app has no loaders", "pass loaders= to route_app, or use --trust-loaders for a trusted app with loaders.py", line)
                elif src.name not in self.loaders:
                    known = self.loaders.names
                    self._err("BNG-761", rel, f"{name} loads {src.name!r}, which no loader is registered as", did_you_mean(src.name, known) or ("registered: " + ", ".join(known) if known else "register it with @loaders.get(...)"), line)
                else:
                    problem = self.loaders[src.name].arg_problem(src.args)
                    if problem:
                        self._err("BNG-762", rel, f"{name}: loader {src.name!r} does not match args {list(src.args)}: {problem}", "the page's args and the function's parameters must name the same inputs", line)
        if self.loaders is not None and self.ok:
            for lname in self.loaders.names:
                if lname not in used:
                    self._warn("BNG-763", "", f"loader {lname!r} is registered but no page loads it")

    # -- loaders ------------------------------------------------------------

    def _load_calls(self, route: Route, params: dict[str, str], query: dict[str, str], inputs: dict[str, dict[str, object]] | None = None):
        """Every (file, page, data name, loader name, args) the route's chain needs, outermost first."""
        for rel in (*route.layouts, route.page):
            page = self.page(rel)
            typed = page.query_inputs(query)
            if not page.loads:
                continue
            given = page.input_values(typed | _inputs(page, params) | (inputs or {}).get(rel, {}))
            for name, src in page.loads:
                yield rel, page, name, src.name, {a: given.get(a) for a in src.args}

    def _ctx(self, path: str, params: dict[str, str], request: Any) -> LoadContext:
        return LoadContext(path=path, params=dict(params), services=self.services, request=request)

    def resolve(self, path: str, *, request: Any = None, inputs: dict[str, dict[str, object]] | None = None) -> dict[str, dict[str, object]]:
        """Call every loader the route at path needs. Returns {file: {data name: value}}.

        One loader with the same args is called once per render, even when the page and a
        layout both load it. Live data re-runs this to refresh a region.
        """
        route, params = self.match(path)
        return self._resolve(route, params, request, _query(path), inputs)

    def _resolve(self, route: Route, params: dict[str, str], request: Any, query: dict[str, str], inputs: dict[str, dict[str, object]] | None = None) -> dict[str, dict[str, object]]:
        calls = list(self._load_calls(route, params, query, inputs))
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

    async def aresolve(self, path: str, *, request: Any = None, inputs: dict[str, dict[str, object]] | None = None) -> dict[str, dict[str, object]]:
        route, params = self.match(path)
        return await self._aresolve(route, params, request, _query(path), inputs)

    async def _aresolve(self, route: Route, params: dict[str, str], request: Any, query: dict[str, str], inputs: dict[str, dict[str, object]] | None = None) -> dict[str, dict[str, object]]:
        import asyncio

        calls = list(self._load_calls(route, params, query, inputs))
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

    def _check_islands(self) -> None:
        from plume.islands import LIMITS

        seen: dict[str, str] = {}
        for rel, page in sorted(self._pages.items()):
            for isl in page.document.islands:
                if isl.name in seen:
                    self._err("BNG-745", rel, f"island {isl.name!r} is also declared in {seen[isl.name]}", "island names are unique across the app, because one registry serves them all", isl.line)
                seen.setdefault(isl.name, rel)
        if len(seen) > LIMITS["islands_per_app"]:
            self._err("BNG-746", "", f"{len(seen)} islands in the app, the limit is {LIMITS['islands_per_app']}")

    def islands(self) -> list[tuple[str, dict, str]]:
        """Every compiled island: (name, config for chirp.ext.alpine_islands, file)."""
        out: list[tuple[str, dict, str]] = []
        names: set[str] = set()
        for rel, page in sorted(self._pages.items()):
            for name, conf in page.islands.items():
                if name not in names:
                    names.add(name)
                    out.append((name, conf, rel))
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
        owner: dict[str, str] = {}
        owners: dict[str, str] = {}
        for rel in (*route.layouts, route.page):
            p = self._pages.get(rel)
            if p is None:
                continue
            for name in sorted(set(_ids(p))):
                if name in owner and owner[name] != rel and not any(i.code == "BNG-542" and i.file == rel and name in i.message for i in self.issues):
                    self._warn("BNG-542", rel, f"id {name!r} is also written by {owner[name]}, which wraps this file", "nested layouts share one document; give each level its own ids")
                owner.setdefault(name, rel)
            for name in p.document.meta.regions:
                if name in owners and owners[name] != rel:
                    self._err("BNG-560", rel, f"region {name!r} is also declared by {owners[name]}, which wraps {route.pattern}", "region names must be unique along a route; rename one")
                owners.setdefault(name, rel)
        for rel in (*route.layouts, route.page):
            p = self._pages.get(rel)
            if p is None:
                continue
            for s in p.document.live:
                from plume.live import placeholders

                for ph in placeholders(s.topic):
                    if ph not in route.params:
                        self._err(
                            "BNG-614",
                            rel,
                            f"live entry {s.name!r}: topic placeholder {{{ph}}} is not a parameter of {route.pattern}",
                            "in a route tree, topics may only use route parameters, so one visitor never shares another's topic by default",
                            s.line,
                        )
            for d in p.document.data:
                if isinstance(d.source, InputSource) and d.source.query and d.name in route.params:
                    self._err("BNG-590", rel, f"query input {d.name!r} has the same name as the route parameter {{{d.name}}}", "the folder already fills it from the path; remove query = true or rename one", d.line)
                if isinstance(d.source, (FileSource, SharedSource)) and d.source.pick and not set(d.source.pick) <= set(route.params):
                    bad = [p for p in d.source.pick if p not in route.params]
                    self._err("BNG-517", rel, f"{d.name} picks by {bad[0]!r}, which is not a parameter of {route.pattern}", None, d.line)
        targets: dict[str, str] = {}
        for rel in (*route.layouts, route.page):
            p = self._pages.get(rel)
            if p is None:
                continue
            folder = _folder_params(rel)
            for k in p.document.keeps:
                for b in k.by or ():
                    if b not in folder:
                        self._err("BNG-580", rel, f"keep {k.name} splits by {b!r}, which is not a parameter of this folder", "by may only name {param} folders at or above the file" if folder else "this folder has no parameters; remove by", k.line)
                if k.target in targets and targets[k.target] != rel:
                    self._err("BNG-581", rel, f"keep {k.name}: #{k.target} is also kept by {targets[k.target]} on {route.pattern}", "keep an element in one file of the chain", k.line)
                targets.setdefault(k.target, rel)

    # -- matching and rendering -----------------------------------------

    def match(self, path: str) -> tuple[Route, dict[str, str]]:
        path = path.split("?", 1)[0].split("#", 1)[0]
        parts = [p for p in path.strip("/").split("/")] if path.strip("/") else []
        exact = self._exact.get(tuple(parts))
        if exact is not None:
            return exact, {}
        # Dynamic candidates retain static-before-parameter precedence.
        for route in self._dynamic.get(len(parts), ()):
            params = route.match(parts)
            if params is not None:
                return route, params
        raise RouteNotFound(path)

    def page(self, rel: str) -> Page:
        try:
            return self._pages[rel]
        except KeyError:
            raise RouteNotFound(f"{rel} did not load; run plume check") from None

    @property
    def keeps_fields(self) -> bool:
        """True when any file in the tree keeps a field, so full documents carry the keep runtime."""
        return any(k.kind == "field" for p in self._pages.values() for k in p.document.keeps)

    def _apply_keeps(self, text: str, route: Route, params: dict[str, str], namespace: str) -> str:
        for rel in (*route.layouts, route.page):
            page = self._pages.get(rel)
            if page is None:
                continue
            folder = _folder_params(rel)
            for k in page.document.keeps:
                key = keep_mod.storage_key(namespace, k.name, keep_mod.split_values(k, folder, params))
                text, _ = keep_mod.inject(text, k.target, keep_mod.keep_attributes(k, key))
        return text

    def _address(self, route: Route, url: str, query: dict[str, str]) -> str:
        """Carry only declared page inputs on refresh URLs, never unrelated query parameters."""
        if not query:
            return url
        accepted = self.query_inputs(route)
        suffix = urlencode({k: v for k, v in query.items() if k in accepted})
        return f"{url}?{suffix}" if suffix else url

    def uses_motion(self, route: Route) -> bool:
        # A boosted layout may acquire its first moving component on a later swap.
        if not self.site.document and route.layouts:
            return route.layouts[0] in self._motion_layouts
        return any(self.page(rel).motion_attrs for rel in (*route.layouts, route.page))

    def render(
        self,
        path: str,
        *,
        document: bool = True,
        from_slot: int | None = None,
        inputs: dict[str, dict[str, object]] | None = None,
        head: str = "",
        csrf_field: str = "",
        namespace: str = "",
        request: Any = None,
    ) -> str:
        """Render a URL with its layouts composed.

        from_slot=d renders only what goes inside layout d's slot (for a partial swap).
        namespace splits kept state (@keep) by tenant or user; see state-across-navigation.md.
        """
        route, params = self.match(path)
        return self._compose(path, route, params, self._resolve(route, params, request, _query(path), inputs), document, from_slot, inputs, head, csrf_field, namespace)

    async def arender(self, path: str, *, document: bool = True, from_slot: int | None = None, request: Any = None, inputs=None, head: str = "", csrf_field: str = "", namespace: str = "") -> str:
        """render() for async hosts: async loaders are awaited, sync loaders run in a worker thread."""
        route, params = self.match(path)
        return self._compose(path, route, params, await self._aresolve(route, params, request, _query(path), inputs), document, from_slot, inputs, head, csrf_field, namespace)

    def _compose(self, path: str, route: Route, params: dict[str, str], values: dict[str, dict[str, object]], document: bool, from_slot: int | None, inputs, head: str, csrf_field: str, namespace: str) -> str:
        url = route.url(params)
        query = _query(path)
        address = self._address(route, url, query)
        page = self.page(route.page)
        extra = inputs or {}
        body = _render_with_regions(page, page.context(_inputs(page, params) | extra.get(route.page, {}), path=url, query=query, loaded=values.get(route.page)), address)
        body = local.wrap(body, page.local_config)
        start = 0 if from_slot is None else from_slot + 1
        oob = ""
        if from_slot is not None:
            # layouts that stay on screen: refresh their nav block out of band so the active item follows
            for depth in range(0, min(from_slot + 1, len(route.layouts))):
                layout = self.page(route.layouts[depth])
                if NAV in layout.blocks:
                    nav = layout.render_template.render_block(NAV, **layout.context(_inputs(layout, params) | extra.get(route.layouts[depth], {}), path=url, query=query, loaded=values.get(route.layouts[depth])))
                    oob += f'<div id="{NAV_PREFIX}{depth}" hx-swap-oob="true" style="display:contents">{nav}</div>'
                if layout.document.meta.regions:
                    ctx = layout.context(_inputs(layout, params) | extra.get(route.layouts[depth], {}), path=url, query=query, loaded=values.get(route.layouts[depth]))
                    for name in layout.document.meta.regions:
                        oob += wrap_region(name, address, _region_inner(layout, name, ctx), oob=True)
        swap = LOCAL_SWAP if self.motion_navigation else SWAP
        boost = "false" if self.site.document else "true"
        for depth in range(len(route.layouts) - 1, start - 1, -1):
            layout = self.page(route.layouts[depth])
            ctx = layout.context(_inputs(layout, params) | extra.get(route.layouts[depth], {}), path=url, query=query, loaded=values.get(route.layouts[depth]))
            slot = f'<div id="{SLOT_PREFIX}{depth}" class="plume-slot" data-plume-depth="{depth}">{body}</div>'
            blocks = {SLOT: slot}
            if NAV in layout.blocks:
                nav = layout.render_template.render_block(NAV, **ctx)
                blocks[NAV] = f'<div id="{NAV_PREFIX}{depth}" style="display:contents">{nav}</div>'
            for name in layout.document.meta.regions:
                blocks[name] = _region_block(layout, name, ctx, address)
            inner = layout.render_with(blocks, ctx)  # keeps the CSRF placeholder; filled once below
            inner = local.wrap(inner, layout.local_config)
            if f'id="{SLOT_PREFIX}{depth}"' not in inner:
                raise PlumeRenderError(f"{route.layouts[depth]} did not render its content slot for {url}; is the block inside an if?")
            body = (
                f'<div class="plume-layout" hx-boost="{boost}" hx-target="#{SLOT_PREFIX}{depth}" '
                f'hx-swap="{swap}" style="display:contents">{inner}</div>'
            )
        body = self._apply_keeps(body, route, params, namespace)
        if oob:
            oob = self._apply_keeps(oob, route, params, namespace)
        title = html.escape(page.title)
        if from_slot is not None:
            return enhance.fill_csrf(f"<title>{title}</title>{body}{oob}", csrf_field)
        if not document:
            return enhance.fill_csrf(body, csrf_field)
        meta = page.document.meta
        site_head, body = self.site.document_parts(url, body)
        if self.motion_navigation:
            transitions = ("@media(prefers-reduced-motion:no-preference){@view-transition{navigation:auto}}"
                           if motion.NAVIGATION in motion.check(body, Report(), rendered=True) else "")
        else:
            transitions = ("" if self.site.document else "@view-transition{navigation:auto}") + _TRANSITION_CSS
        if self.uses_motion(route) and "data-plume-motion-js" not in head:
            head += motion.inline(self.motion_navigation, timeline=self.motion_timeline, layout=self.motion_layout)
        if any(p.local_config for p in self._pages.values()):
            # Ordinary route trees can navigate into a stateful page via partial swaps.
            if not self.site.document or any(self.page(rel).local_config for rel in (*route.layouts, route.page)):
                head += local.runtime_tag()
        desc = f'<meta name="description" content="{html.escape(meta.description)}">\n' if meta.description else ""
        return enhance.fill_csrf(
            f'<!doctype html>\n<html lang="{html.escape(meta.lang)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n{desc}"
            f"<style>{transitions}</style>\n"
            f"{site_head}{head}{keep_mod.runtime_tag() if self.keeps_fields else ''}</head>\n<body>\n{body}\n</body>\n</html>\n",
            csrf_field,
        )

    def dynamic(self, path: str) -> bool:
        """True when the route at path calls a loader, so its HTML must not be cached."""
        route, _ = self.match(path)
        return any(self.page(rel).loads for rel in (*route.layouts, route.page) if rel in self._pages)
    # -- live data -------------------------------------------------------

    @property
    def has_live(self) -> bool:
        return any(p.document.live for p in self._pages.values())

    def live_entries(self):
        """Every (file, live entry) in the tree, for declaring topic patterns to a hub."""
        return [(rel, sub) for rel, p in sorted(self._pages.items()) for sub in p.document.live]

    def live_plan(self, path: str) -> list["LivePlan"]:
        """The live entries on screen at path, layouts first, with concrete topics."""
        route, params = self.match(path)
        query = _query(path)
        url = self._address(route, route.url(params), query)
        out: list[LivePlan] = []
        for rel in (*route.layouts, route.page):
            page = self.page(rel)
            if not page.document.live:
                continue
            for name, topic in page.live_topics(_inputs(page, params) | page.query_inputs(query)).items():
                out.append(LivePlan(rel, page.live_sub(name), topic, url))
        return out

    async def validate_subscription(self, path: str, plans: list["LivePlan"], *, request: Any) -> None:
        """Confirm selected files and records exist after authorization and before streaming."""
        route, params = self.match(path)
        values = await self._aresolve(route, params, request, _query(path))
        for rel in dict.fromkeys(plan.file for plan in plans):
            page = self.page(rel)
            page.context(_inputs(page, params), path=route.url(params), query=_query(path), loaded=values.get(rel))

    def render_live(self, plan: "LivePlan", payload: object, *, loaded=None) -> str:
        page = self.page(plan.file)
        _, params = self.match(plan.url)
        return page.render_live(plan.sub.name, payload, _inputs(page, params) | page.query_inputs(_query(plan.url)), loaded=loaded, path=plan.url.split("?", 1)[0])

    # -- regions ----------------------------------------------------------

    def region_owner(self, route: Route, name: str) -> str:
        """The file of this route's chain that declares region name."""
        for rel in (*route.layouts, route.page):
            page = self._pages.get(rel)
            if page is not None and name in page.document.meta.regions:
                return rel
        if any(name in p.document.meta.regions for p in self._pages.values()):
            raise RegionNotOnRoute(f"region {name!r} is not on {route.pattern}")
        raise UnknownRegion(f"no file declares region {name!r}")

    def render_region_at(self, path: str, name: str, *, values=None) -> str:
        """Just the inside of one region, for an innerHTML swap into its element."""
        route, params = self.match(path)
        url = route.url(params)
        rel = self.region_owner(route, name)
        page = self.page(rel)
        if values is None:
            values = self.resolve(path)
        return _region_inner(page, name, page.context(_inputs(page, params), path=url, query=_query(path), loaded=values.get(rel)))

    def render_regions(self, path: str, names: list[str] | tuple[str, ...]) -> str:
        """Out-of-band markup for several regions, for a POST or stream reply to carry."""
        route, params = self.match(path)
        url = self._address(route, route.url(params), _query(path))
        values = self.resolve(path)
        return "".join(wrap_region(n, url, self.render_region_at(url, n, values=values), oob=True) for n in names)

    def swap_depth(self, path: str, previous: str | None) -> int | None:
        """The deepest layout that stays on screen going from previous to path, or None.

        A layout stays when it is the same file at the same depth and renders with the
        same inputs, so /f/a/t/1 to /f/b/t/1 under f/{forum}/_layout.plume swaps the
        forum layout too. Every layout above the one that stays must stay as well.
        None means nothing is shared, or the screen is unknown: send a full load.
        """
        route, params = self.match(path)
        if previous is None:
            return None
        try:
            prev, prev_params = self.match(previous)
        except RouteNotFound:
            return None
        depth: int | None = None
        for d in range(min(len(route.layouts), len(prev.layouts))):
            if route.layouts[d] != prev.layouts[d]:
                break
            layout = self.page(route.layouts[d])
            if _inputs(layout, params) != _inputs(layout, prev_params):
                break
            depth = d
        return depth

    def shared_depth(self, path: str, slot: int, previous: str | None) -> bool:
        """True when the layout at slot depth, and every layout above it, stays on screen."""
        depth = self.swap_depth(path, previous)
        return depth is not None and slot <= depth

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
                if not (isinstance(src, (FileSource, SharedSource)) and src.pick and set(src.pick) <= set(route.params)):
                    continue
                if isinstance(src, SharedSource):
                    if not self.shared.has(src.name):
                        continue
                    data = self.shared.peek(src.name)
                else:
                    try:
                        data = validate.read_json(page._base_dir, src.path)  # type: ignore[arg-type]
                    except (OSError, ValueError):
                        continue
                found = _walk(data, src.pick)
                if joined is None:
                    joined = found
                else:
                    joined = _join_params(joined, found)
        covered = set(route.params) if joined == [] else set(joined[0]) if joined else set()
        missing = [p for p in route.params if p not in covered]
        if missing and self.loaders is not None and all(self.loaders.has_keys(p) for p in missing):
            try:
                listed = key_combos(missing, self.loaders, self._ctx(route.pattern, {}, None))
            except Exception as exc:
                raise PlumeLoaderError(route.pattern, f'cannot list route keys: {exc}') from exc
            joined = _join_params(joined or [{}], listed)
            missing = []
        if joined is None or missing:
            return None
        return joined

    @validate.json_snapshot()
    def check(self) -> list[RouteIssue]:
        """Structure issues, plus render every listed URL and check its links."""
        issues = list(self.issues)
        if not self.ok:
            return issues
        try:
            urls, enum_issues = self.urls()
        except PlumeLoaderError as exc:
            return issues + [RouteIssue("error", "BNG-767", LOADERS_FILE, str(exc), "check the registered key functions")]
        issues.extend(enum_issues)
        known = set(urls)
        documents: dict[str, str] = {}
        unlisted = {i.file for i in enum_issues if i.code == "BNG-520"}
        enumerable = {r.pattern for r in self.routes if r.page not in unlisted}
        for url in urls:
            route, _ = self.match(url)
            try:
                text = self.render(url)
            except PlumeError as e:
                source = Path(e.path) if e.path else Path(route.page)
                rel = source.relative_to(self.root) if source.is_relative_to(self.root) else source
                for error in e.report.errors:
                    issues.append(RouteIssue("error", "BNG-522", rel.as_posix(),
                                             f"{url} does not render: {error.message}", error.hint, error.line))
                continue
            except Exception as e:  # noqa: BLE001 - every render failure is a check failure, including PlumeNotFound
                # Diagnostics are also consumed by editors and automated checks.
                message = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
                issues.append(RouteIssue("error", "BNG-522", route.page, f"{url} does not render: {type(e).__name__}: {message}"))
                continue
            if self.has_motion:
                report = Report()
                motion.check(text, report, rendered=True)
                for error in report.errors:
                    issues.append(RouteIssue("error", error.code, route.page, f"{url}: {error.message}", error.hint))
            if self.site.document:
                documents[url] = text
            for href in sorted(set(_HREF.findall(text))):
                problem = self._link_problem(url, href, known, enumerable, urls)
                if problem:
                    issues.append(RouteIssue("error", "BNG-523", route.page, f"{url} links to {href}: {problem[0]}", problem[1]))
        if self.site.document and not issues:
            from plume.migrate import check_documents

            try:
                check_documents(self.site.routes, documents)
            except ValueError as exc:
                issues.append(RouteIssue("error", "BNG-571", ".plume-site.json", str(exc)))
        return issues

    def _link_problem(self, url: str, href: str, known: set[str], enumerable: set[str], urls: list[str]) -> tuple[str, str | None] | None:
        href = html.unescape(href).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")) or re.match(r"^[a-z][a-z0-9+.-]*://", href) or href.startswith("//"):
            return None
        target = href.split("#", 1)[0].split("?", 1)[0]
        if target in self.site.assets:
            return None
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
        query = _query(href.split("#", 1)[0])
        if query:
            accepted = self.query_inputs(route)
            for name in query:
                if name not in accepted:
                    return (f"sets ?{name}=, which no page or layout of {route.pattern} reads", "declare it with input = true and query = true, or drop it from the link" + (f"; accepted: {', '.join(sorted(accepted))}" if accepted else ""))
            for rel in (*route.layouts, route.page):
                p = self._pages.get(rel)
                if p is None:
                    continue
                try:
                    p.query_inputs(query)
                except PlumeQueryError as e:
                    return (str(e), "fix the value in the link")
        return None

    def query_inputs(self, route: Route) -> set[str]:
        """Query names any file in the route's chain reads."""
        names: set[str] = set()
        for rel in (*route.layouts, route.page):
            p = self._pages.get(rel)
            if p is not None:
                names |= {d.name for d in p.document.data if isinstance(d.source, InputSource) and d.source.query}
        return names

    @validate.json_snapshot()
    def build(self, out_dir: str | Path) -> list[str]:
        """Write every listed URL as out_dir/<url>/index.html. Returns the URLs written."""
        out = Path(out_dir)
        self.site.build(out)
        urls, _ = self.urls()
        head = ""
        if self.has_posts:
            runtime = out / enhance.RUNTIME_PATH.lstrip("/")
            runtime.parent.mkdir(parents=True, exist_ok=True)
            runtime.write_text(enhance.runtime_source(), encoding="utf-8")
            head = enhance.script_tag() + "\n"
        for url in urls:
            target = out / url.strip("/") / "index.html" if url != "/" else out / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self.render(url, head=head), encoding="utf-8")
        return urls


_TRANSITION_CSS = "".join(f"#{SLOT_PREFIX}{d}{{view-transition-name:{SLOT_PREFIX}{d}}}" for d in range(MAX_LAYOUT_DEPTH))


def _ids(page: Page) -> list[str]:
    """Ids written out in the file's layout (not computed in {{ }})."""
    return _ID.findall(page.document.layout.source)


def _region_inner(page: Page, name: str, ctx: dict[str, object]) -> str:
    """A region's inside; a block a post interaction replaces keeps its post marker inside the region."""
    inner = page.render_template.render_block(name, **ctx)
    return enhance.mark(name, inner) if name in enhance.targets(page.document) else inner


def _region_block(page: Page, name: str, ctx: dict[str, object], url: str) -> str:
    return wrap_region(name, url, _region_inner(page, name, ctx))


def _render_with_regions(page: Page, ctx: dict[str, object], url: str) -> str:
    """The page with each region wrapped; keeps the CSRF placeholder for the host to fill."""
    blocks = {n: _region_block(page, n, ctx, url) for n in page.document.meta.regions}
    return page.render_with(blocks, ctx)


def _folder_params(rel: str) -> tuple[str, ...]:
    return tuple(m.group(1) for s in Path(rel).parent.parts if (m := _PARAM.match(s)))


def _inputs(page: Page, params: dict[str, str]) -> dict[str, object]:
    return {d.name: params[d.name] for d in page.document.data if isinstance(d.source, InputSource) and d.name in params}


def _query(path: str) -> dict[str, str]:
    """?name=value pairs from an address. The first value wins when a name repeats."""
    out: dict[str, str] = {}
    for k, v in parse_qsl(urlsplit(path).query, keep_blank_values=True):
        out.setdefault(k, v)
    return out


def _route_order(route: Route) -> tuple:
    # static segments before parameters, so /blog/new wins over /blog/{slug}
    return tuple((1 if _PARAM.match(s) else 0, s) for s in route.segments) + ((2, ""),)


def _join_params(left: list[dict[str, str]], right: list[dict[str, str]]) -> list[dict[str, str]]:
    """Natural join of picks. Rows from a pick all have the same key set."""
    if not left or not right:
        return []
    keys = sorted(left[0].keys() & right[0].keys())
    index: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for row in right:
        index.setdefault(tuple(row[k] for k in keys), []).append(row)
    return [
        {**row, **match}
        for row in left
        for match in index.get(tuple(row[k] for k in keys), ())
    ]


def _walk(data: object, names: tuple[str, ...]) -> list[dict[str, str]]:
    if not names:
        return [{}]
    if not isinstance(data, dict):
        return []
    return [{names[0]: str(k), **rest} for k, v in data.items() for rest in _walk(v, names[1:])]


__all__ = ["PlumeRenderError", "Route", "RouteIssue", "RouteNotFound", "RouteTree"]

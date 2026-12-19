"""Host Plume pages in a Chirp app without any new Chirp return type.

A hosted Plume page is an ordinary Kida template. The plugin:

* adds a Kida loader (App.add_loader) that serves each page's layout, wrapped in a
  minimal HTML document, under the template name "<relative path>.html"
  (tasks.plume becomes "tasks.plume.html");
* registers a GET route for every page that sets route in its @plume header;
  the handler returns an ordinary chirp Template(name, **page.context());
* registers a contract check (App.register_contract_check) so "chirp check" runs
  the same rules as "plume check" and also confirms that every post interaction
  has a matching POST route.

Pages you want to wire up yourself (inputs, Page(...) fragments) skip route:
use plugin.page("tasks.plume") to get the Page and return Template or Page as usual.

Nothing here imports chirp at module load, so the package works without it.
"""

import html
import logging
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from kida.exceptions import TemplateNotFoundError

from plume import motion
from plume.enhance import RUNTIME_PATH, runtime_source, script_tag
from plume.model import PostEffect
from plume.page import Analysis, Page, analyze


_log = logging.getLogger("plume")


class PlumeLoader:
    """A Kida loader over loaded pages."""

    def __init__(self, sources: Mapping[str, str], directory: Path | None = None) -> None:
        self._sources = sources
        self._directory = directory

    def bundle_dirs(self) -> tuple[Path, ...]:
        """Folders a frozen desktop app must carry: the pages folder with its .plume and JSON files.

        Perch reads this when it plans a PyInstaller bundle. Data files cannot leave the
        page's folder (validate.read_json refuses), so the pages folder is enough.
        """
        return () if self._directory is None else (self._directory.resolve(),)

    def get_source(self, name: str) -> tuple[str, str]:
        try:
            return self._sources[name], f"plume://{name}"
        except KeyError:
            raise TemplateNotFoundError(f"Template '{name}' not found in Plume pages") from None

    def list_templates(self) -> list[str]:
        return sorted(self._sources)


class PlumePlugin:
    """Mount a folder of .plume files: app.mount("/", PlumePlugin("pages"))."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self._analyses: dict[str, Analysis] = {}
        self._pages: dict[str, Page] = {}
        for path in sorted(self.directory.rglob("*.plume")):
            rel = path.relative_to(self.directory).as_posix()
            result = analyze(path.read_text(encoding="utf-8"), path)
            self._analyses[rel] = result
            if result.report.ok and result.document is not None and result.template is not None:
                self._pages[rel] = Page(result.document, result.template, _env_of(result), result.report, path.parent, motion_attrs=result.motion_attrs)

    @staticmethod
    def template_name(relative_path: str) -> str:
        return relative_path + ".html"

    def page(self, relative_path: str) -> Page:
        return self._pages[relative_path]

    def loader(self) -> PlumeLoader:
        return PlumeLoader(
            {self.template_name(rel): page.template_source() for rel, page in self._pages.items()},
            self.directory,
        )

    # -- Chirp plugin protocol -------------------------------------------

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Template  # imported here so plume works without chirp installed

        app.add_loader(self.loader())
        app.register_contract_check(self.check)
        for rel, page in self._pages.items():
            route = page.document.meta.route
            if route is None:
                continue
            tname = self.template_name(rel)
            app.route(prefix.rstrip("/") + route, name="plume." + rel.removesuffix(".plume").replace("/", "."), template=tname)(
                _handler(Template, tname, page)
            )

    # -- chirp check -----------------------------------------------------

    def check(self, snapshot: Any, result: Any) -> None:
        from chirp.contracts.types import ContractIssue, Severity

        post_paths = {r.path for r in snapshot.router.routes if "POST" in r.methods}
        for rel, analysis in self._analyses.items():
            name = self.template_name(rel)
            for d in analysis.report.diagnostics:
                where = f"line {d.line}: " if d.line else ""
                result.issues.append(
                    ContractIssue(
                        severity=Severity.ERROR if d.severity == "error" else Severity.WARNING,
                        category="plume",
                        message=f"{d.code}: {where}{d.message}",
                        template=name,
                        details=d.hint,
                    )
                )
            if analysis.document is None:
                continue
            for it in analysis.document.interactions:
                if isinstance(it.effect, PostEffect) and it.effect.path not in post_paths:
                    result.issues.append(
                        ContractIssue(
                            severity=Severity.WARNING,
                            category="plume",
                            message=f"{it.name}: no POST route at {it.effect.path}",
                            template=name,
                            details="register the handler the interaction posts to",
                        )
                    )


def _env_of(analysis: Analysis):
    assert analysis.template is not None
    return analysis.template.environment


def _handler(template_cls: Any, template_name: str, page: Page):
    async def handler() -> Any:
        return template_cls(template_name, **page.context())

    return handler


class PlumeRoutes:
    """Mount a route tree (draft): app.mount("/", PlumeRoutes("store")) with AppConfig(htmx=True).

    A full load gets the whole document. A boosted click arrives with HX-Target set to
    the slot of the layout the link sat in. That slot is swapped when its layout, and
    every layout above it, stays on screen (same file, same inputs). Otherwise the
    reply retargets to the deepest layout that does stay, so a settings sub-nav stays
    on screen between settings pages and a sub-nav link out of settings swaps the app
    shell's slot. Nav blocks of the layouts that stay refresh out of band. Nothing
    shared, no current URL, or a history restore: a full load.
    """

    def __init__(self, directory: str | Path, *, loaders: Any = None, services: Any = None, actions: Any = None, live: Any = None, live_authorize: Any = None, burrow: Mapping[str, Any] | None = None, state_namespace: Any = None, optimize: bool = False) -> None:
        """actions: plume.actions.Actions for post interactions.

        live: a plume.live.LiveHub; turns on @live subscriptions (SSE on each page's own URL).
        live_authorize(request, topics) -> bool (or awaitable): an extra gate on each stream.
        burrow: topic pattern -> BurrowSource. Requires current per-viewer live_authorize.

        state_namespace(request) -> str splits kept state (@keep) by tenant or user.
        """
        from plume.routes import RouteTree

        self.tree = RouteTree.load(directory, loaders=loaders, services=services)
        self.optimizing = optimize
        self.generated: set[str] = set()
        if optimize:
            from plume.delivery import optimized

            original = self.tree.site.assets
            self.tree = optimized(self.tree)
            self.generated = self.tree.site.assets.keys() - original.keys()
        self.actions = actions  # plume.actions.Actions: handlers for post interactions
        self.state_namespace = state_namespace
        self.burrow = None
        if burrow:
            from plume.burrow import Bindings
            from plume.live import LiveHub

            self.burrow = Bindings(self.tree, burrow, live_authorize)
            if live is None:
                if any(sub.topic not in burrow for _, sub in self.tree.live_entries()):
                    raise ValueError("Provide a live hub for topics without a Burrow source.")
                live = LiveHub()
        self.live = live
        self.live_authorize = live_authorize
        if live is not None:
            for rel, sub in self.tree.live_entries():
                if self.burrow is not None and (rel, sub.name) in self.burrow.views:
                    continue
                live.declare(sub.topic, self.tree.page(rel).live_check(sub.name))

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Request, Response
        from plume.diagnostics import PlumeQueryError
        from plume.regions import VARY, RegionNotOnRoute, UnknownRegion, region_from_target
        from plume.loaders import PlumeLoaderError
        from plume.routes import LOCAL_SWAP, SLOT_PREFIX, SWAP, RouteNotFound

        log = logging.getLogger("plume.loaders")

        base = prefix.rstrip("/")
        if base and self.optimizing:
            raise ValueError("Optimized document apps require the site root")
        tree = self.tree
        app.register_contract_check(self.check)
        # Serves no templates. It tells Perch to bundle the route tree's folder, where
        # every .plume file and its JSON data live, into a desktop app.
        app.add_loader(PlumeLoader({}, tree.root))
        if tree.islands():
            try:
                from chirp.ext.alpine_islands import AlpineIslands, IslandSpec
            except ImportError as e:
                raise ValueError("To serve @islands, install Chirp with chirp.ext.alpine_islands") from e

            class PlumeIslands(AlpineIslands):
                # Chirp injects this script after Alpine in the body. Register
                # declarations before Alpine's deferred first scan of the DOM.
                def script_tag(self, nonce: str = "", prefix: str = "") -> str:
                    return super().script_tag(nonce, prefix).replace("<script defer ", "<script ", 1)

            app.mount(prefix, PlumeIslands(IslandSpec(name, conf, source=rel) for name, conf, rel in tree.islands()))
        has_posts = tree.has_posts

        if tree.site.assets:
            from plume.site import MIME

            def public_file(url: str):
                async def asset() -> Any:
                    mime = "font/woff2" if url.endswith(".woff2") else MIME[Path(url).suffix]
                    response = Response(tree.site.assets[url], content_type=mime)
                    if url in self.generated:
                        response = response.with_header("Cache-Control", "public, max-age=31536000, immutable")
                        if url.endswith(".svg"):
                            response = response.with_header("Content-Security-Policy", "default-src 'none'; sandbox")
                    return response.with_header("X-Content-Type-Options", "nosniff")
                return asset

            for index, url in enumerate(tree.site.assets):
                app.route(base + url, name=f"plume.asset.{index}")(public_file(url))

        if tree.has_motion:
            def motion_file(source: str, mime: str):
                async def asset() -> Any:
                    return Response(source, content_type=mime + "; charset=utf-8").with_header(
                        "Cache-Control", "public, max-age=31536000, immutable"
                    )
                return asset

            assets = motion.assets(
                tree.motion_navigation, timeline=tree.motion_timeline, layout=tree.motion_layout
            )
            for url, (source, mime) in assets.items():
                app.route(base + url, name="plume.motion." + Path(url).suffix[1:])(motion_file(source, mime))

        if has_posts:
            source = runtime_source()

            async def runtime() -> Any:
                return (
                    Response(source, content_type="text/javascript; charset=utf-8")
                    .with_header("Cache-Control", "public, max-age=31536000, immutable")
                )

            app.route(base + RUNTIME_PATH, name="plume.runtime")(runtime)
        if self.actions is not None:
            self._register_posts(app, base, Response)

        live = self.live if self.tree.has_live else None

        async def handler(request: Request) -> Any:
            # one URL answers with a document, a slot or a region depending on these headers
            out = await answer(request)
            # a live stream (EventStream) has no headers API, and streams are never cached anyway
            return out.with_vary(*VARY) if hasattr(out, "with_vary") else out

        def rendered(body: str, path: str) -> Any:
            response = Response(body)
            return response.with_header("Cache-Control", "no-store") if tree.dynamic(path) else response

        async def answer(request: Request) -> Any:
            path = request.path[len(base):] or "/"
            if "?" in request.url:
                path += "?" + request.url.split("?", 1)[1]  # query inputs read the address
            try:
                if live is not None and request.query.get("plume-live") is not None:
                    return await _live_stream(self, request, path, base)
                target = request.htmx_target_id if request.is_htmx else None
                region = region_from_target(target)
                if region is not None:
                    try:
                        tree.region_owner(tree.match(path)[0], region)
                        values = await tree.aresolve(path, request=request)
                        return rendered(tree.render_region_at(path, region, values=values), path)
                    except UnknownRegion:
                        return Response(f"unknown region {region}", status=400).with_header("HX-Reswap", "none")
                    except RegionNotOnRoute:
                        return Response(f"region {region} is not on this page", status=404).with_header("HX-Reswap", "none")
                restore = request.headers.get("hx-history-restore-request") == "true"
                if target and not restore and target.startswith(SLOT_PREFIX) and target[len(SLOT_PREFIX):].isdigit():
                    asked = int(target[len(SLOT_PREFIX):])
                    current = request.headers.get("hx-current-url")
                    previous = urlsplit(current).path[len(base):] or "/" if current else None
                    shared = tree.swap_depth(path, previous)
                    if shared is None:
                        return Response("").with_header("HX-Redirect", request.path)
                    # never deeper than the slot the link sat in; shallower when that layout leaves
                    depth = min(asked, shared)
                    since = await live.current_seq() if live is not None else 0
                    body = await tree.arender(path, request=request, from_slot=depth, csrf_field=_csrf_field(), namespace=self._namespace(request))
                    if live is not None:
                        body += _manifest(tree, path, base, since, live.generation, self.burrow)
                    response = rendered(body, path)
                    if depth != asked:
                        swap = LOCAL_SWAP if tree.motion_navigation else SWAP
                        response = response.with_header("HX-Retarget", f"#{SLOT_PREFIX}{depth}").with_header("HX-Reswap", swap)
                    return response
                return rendered(await self._document(request, path, base), path)
            except RouteNotFound:
                return Response("<h1>Not found</h1>", status=404).with_header("Cache-Control", "no-store")
            except PlumeQueryError as e:
                return Response(f"<h1>Bad address</h1><p>{html.escape(str(e))}</p>", status=400)
            except PlumeLoaderError:
                log.exception("plume loader failed for %s", request.path)
                return Response("<h1>Something went wrong</h1>", status=500).with_header("Cache-Control", "no-store")

        if live is not None:
            async def live_script() -> Any:
                return Response(_runtime_js()).with_content_type("text/javascript; charset=utf-8").with_header("Cache-Control", "no-cache")

            app.route(base + LIVE_SCRIPT_PATH, name="plume.live_script")(live_script)

        # Attach provenance to the registered handler, without a global app registry.
        handler.__plume_mount__ = (self, base)
        for route in tree.routes:
            app.route((base + route.pattern) if route.pattern != "/" else (base or "/"), name=_route_name(route.pattern))(handler)

    def _namespace(self, request: Any) -> str:
        return str(self.state_namespace(request)) if self.state_namespace is not None else ""

    async def _document(self, request: Any, path: str, base: str, *, inputs: dict[str, dict[str, object]] | None = None) -> str:
        """GET and native form responses share the same request-scoped page setup."""
        live = self.live if self.tree.has_live else None
        since = await live.current_seq() if live is not None else 0
        nonce = _csp_nonce()
        head = ""
        if self.tree.has_posts:
            token = _csrf_token()
            meta = f'<meta name="csrf-token" content="{html.escape(token)}">\n' if token else ""
            head = meta + script_tag(base or "/", nonce) + "\n"
        if self.tree.has_motion and self.tree.uses_motion(self.tree.match(path)[0]):
            head += motion.tags(
                base, nonce, navigation=self.tree.motion_navigation,
                timeline=self.tree.motion_timeline, layout=self.tree.motion_layout,
            )
        body = await self.tree.arender(
            path, request=request, inputs=inputs, head=head, csrf_field=_csrf_field(), namespace=self._namespace(request)
        )
        if live is not None:
            attr = f' nonce="{html.escape(nonce)}"' if nonce else ""
            tail = _manifest(self.tree, path, base, since, live.generation, self.burrow)
            tail += f'<script src="{html.escape(base + LIVE_SCRIPT_PATH)}" defer{attr}></script>\n'
            body = body.replace("</body>", tail + "</body>", 1)
        return body

    def _register_posts(self, app: Any, base: str, Response: Any) -> None:
        from plume.loaders import PlumeLoaderError
        from plume.actions import ActionContext, Redirect, call, cross_origin, match_path
        from plume.diagnostics import PlumeInputError, PlumeNotFound
        from plume.enhance import PAGE_FIELD
        from plume.routes import RouteNotFound

        tree = self.tree
        by_path: dict[str, list[tuple[str, Any]]] = {}
        for path, rel, it in tree.posts():
            by_path.setdefault(path, []).append((rel, it))
        for pattern, entries in by_path.items():
            handler_fn = self.actions.get(pattern)
            if handler_fn is None:
                continue  # no handler: leave the path to a hand-written Chirp route

            def make(pattern: str = pattern, entries: list = entries, fn: Any = handler_fn):
                async def post(request: Any) -> Any:
                    headers = {k.lower(): v for k, v in request.headers.items()}
                    if not headers.get("host") and getattr(request, "host", None):
                        headers["host"] = str(request.host)
                    if cross_origin(headers):
                        return Response("Forbidden: cross-origin post", status=403)
                    path = request.path[len(base):] or "/"
                    params = match_path(pattern, path) or {}
                    raw = await request.form()
                    csrf_name = _csrf_field_name()
                    form_all = {k: list(raw.getlist(k)) if hasattr(raw, "getlist") else [raw[k]] for k in raw if k not in (PAGE_FIELD, csrf_name)}
                    form = {k: v[-1] for k, v in form_all.items() if v}
                    js = headers.get("x-plume") == "1"
                    page = _origin_page(headers.get("x-plume-page") or raw.get(PAGE_FIELD) or _referer_path(headers.get("referer")), base)
                    rel, it = entries[0]
                    page_params: dict[str, str] = {}
                    if page is not None:
                        for cand_rel, cand_it in entries:
                            try:
                                if cand_rel in tree.chain(page):
                                    rel, it = cand_rel, cand_it
                                    page_params = tree.match(page)[1]
                                    break
                            except RouteNotFound:
                                pass
                        else:
                            page = None
                    ctx = ActionContext(pattern if not params else path, params, page, it.name, js, form_all, request)
                    try:
                        result = await call(fn, form, ctx)
                    except Exception:  # noqa: BLE001 - never echo a traceback to the browser
                        _log.exception("plume action %s failed", pattern)
                        return Response("Something went wrong.", status=500)
                    if isinstance(result, Redirect):
                        if js:
                            return Response("").with_header("X-Plume-Redirect", base + result.url if base else result.url)
                        return Response("", status=303).with_header("Location", base + result.url if base else result.url)
                    try:
                        if js or page is None:
                            if not js:
                                return Response("", status=303).with_header("Location", base or "/")
                            values = await tree.aresolve(page, request=request, inputs={rel: result.inputs}) if page and tree.page(rel).loads else {}
                            body = tree.render_region(rel, it.effect.replace, page_params | params, result.inputs, url=page, csrf_field=_csrf_field(), loaded=values.get(rel))
                            return (
                                Response(body, status=result.status)
                                .with_header("X-Plume-Region", it.effect.replace)
                                .with_header("Cache-Control", "no-store")
                                .with_header("Vary", "X-Plume")
                            )
                        body = await self._document(request, page, base, inputs={rel: result.inputs})
                        return Response(body, status=result.status).with_header("Cache-Control", "no-store")
                    except (PlumeNotFound, RouteNotFound):
                        return Response("Not found", status=404).with_header("Cache-Control", "no-store")
                    except PlumeLoaderError:
                        _log.exception("loader failed after action %s", pattern)
                        return Response("Something went wrong.", status=500).with_header("Cache-Control", "no-store")
                    except PlumeInputError:
                        _log.exception("plume action %s returned inputs the page does not declare", pattern)
                        return Response("Something went wrong.", status=500)

                return post

            app.route(base + pattern, methods=["POST"], name="plume.post" + pattern.replace("/", ".").replace("{", "").replace("}", ""))(make())

    def check(self, snapshot: Any, result: Any) -> None:
        from chirp.contracts.types import ContractIssue, Severity

        for i in self.tree.check():
            result.issues.append(
                ContractIssue(
                    severity=Severity.ERROR if i.severity == "error" else Severity.WARNING,
                    category="plume",
                    message=f"{i.code}: {i.file}: {i.message}",
                    template=i.file,
                    details=i.hint,
                )
            )


def _route_name(pattern: str) -> str:
    """Handler name for a route pattern, unique per pattern.

    A parameter folder keeps a leading underscore ({slug} -> _slug). Static folders
    cannot start with one, so /slug and /{slug} no longer share the name plume.route.slug.
    """
    return "plume.route" + pattern.replace("/", ".").replace("{", "_").replace("}", "")


LIVE_SCRIPT_PATH = "/_plume/live.js"


def _runtime_js() -> str:
    from importlib.resources import files

    return files("plume").joinpath("static/plume-live.js").read_text(encoding="utf-8")


def _manifest(tree: Any, path: str, base: str, since: int, generation: str, burrow=None) -> str:
    """The live manifest for one render. An empty subs object tells the runtime to close its stream."""
    import json

    plans = tree.live_plan(path)
    subs = {p.sub.name: {"el": p.sub.element, "mode": p.sub.mode, "keep": p.sub.keep} for p in plans}
    url = (base + plans[0].url) if plans else (base + path)
    manifest = {"v": 1, "url": url, "since": since, "generation": generation, "subs": subs}
    if burrow is not None and any(burrow.bound(p) for p in plans):
        manifest["rows"] = True
    data = json.dumps(manifest, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/json" data-plume-live>{data}</script>'


def _flatten_reset(payloads: list[object], keep: int | None) -> list[object]:
    rows: list[object] = []
    for p in payloads:
        if isinstance(p, list):
            rows.extend(p)
    return rows[-keep:] if keep else rows


async def _live_stream(routes: "PlumeRoutes", request: Any, path: str, base: str) -> Any:
    """One SSE stream for the live entries on screen at path. Bounded and always cleaned up."""
    import asyncio
    import inspect
    import json
    import logging

    from chirp import Response
    from chirp.realtime.events import EventStream, SSEEvent

    log = logging.getLogger("plume.live")
    hub = routes.live
    tree = routes.tree
    plans = tree.live_plan(path)
    if not plans:
        return Response("no live regions on this page", status=404)
    topics = tuple(dict.fromkeys(p.topic for p in plans))
    watched = [p for p in plans if routes.burrow is not None and routes.burrow.bound(p)]

    async def authorize():
        if routes.live_authorize is None:
            return not watched
        ok = routes.live_authorize(request, topics)
        if inspect.isawaitable(ok):
            ok = await ok
        return ok is True if watched else bool(ok)

    if not await authorize():
        return Response("forbidden", status=403)
    await tree.validate_subscription(path, plans, request=request)
    capacity = routes.burrow.can_connect(hub, topics) if routes.burrow else hub.can_connect(topics)
    if not capacity:
        return Response("live updates are busy; retry soon", status=503).with_header("Retry-After", "5")
    generation = request.query.get("generation")
    raw = request.headers.get("last-event-id") or request.query.get("since")
    try:
        since = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        since = None
    if since is None:
        since = await hub.current_seq()
    by_topic: dict[str, list[Any]] = {}
    for p in plans:
        if routes.burrow is None or not routes.burrow.bound(p):
            by_topic.setdefault(p.topic, []).append(p)

    def frame(msg: dict[str, object], seq: int | None) -> SSEEvent:
        return SSEEvent(data=json.dumps(msg, separators=(",", ":")), event="plume", id=str(seq) if seq is not None else None)

    async def published(conn):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + hub.stream_lifetime
        while True:
            left = deadline - loop.time()
            if left <= 0:
                break  # bounded lifetime: the browser reconnects with Last-Event-ID
            event = await conn.get(timeout=left)
            if event is None:
                break
            targets = by_topic[event.topic]
            for plan in targets:
                cursor = event.seq if event.checkpoint and plan is targets[-1] else None
                sub = plan.sub
                try:
                    values = await tree.aresolve(plan.url, request=request) if tree.page(plan.file).loads else {}
                    if event.kind == "reset":
                        ring = event.payload if isinstance(event.payload, list) else []
                        if not ring:
                            yield frame({"m": "resync", "s": sub.name}, cursor)
                            continue
                        payload = _flatten_reset(ring, sub.keep) if sub.mode == "append" else ring[-1]
                        html = tree.render_live(plan, payload, loaded=values.get(plan.file))
                        yield frame({"m": "replace", "s": sub.name, "html": html}, cursor)
                    else:
                        html = tree.render_live(plan, event.payload, loaded=values.get(plan.file))
                        yield frame({"m": sub.mode, "s": sub.name, "html": html}, cursor)
                except Exception:  # one bad render never kills the stream
                    log.exception("live entry %s on %s failed to render", sub.name, plan.url)
                    yield frame({"m": "resync", "s": sub.name}, cursor)

    async def generate():
        from plume.live import TooManyConnections

        if by_topic and generation and generation != hub.generation:
            # IDs from another process can overlap this hub's sequence.
            yield frame({"m": "restart"}, None)
            return
        try:
            if routes.burrow:
                conn = routes.burrow.connect(hub, watched, by_topic, since)
            else:
                conn = hub.connect(topics, since)
        except TooManyConnections:
            return
        try:
            yield SSEEvent(data='{"m":"hello"}', event="plume", retry=hub.retry_ms)
            if not watched:
                async for event in published(conn):
                    yield event
                return

            from contextlib import aclosing
            from plume.burrow import Revoked, multiplex

            patches = request.query.get("plume-live") == "2"
            gate = asyncio.Lock()
            revoked = False

            async def current_access():
                nonlocal revoked
                async with gate:
                    if conn.closed or revoked:
                        return False
                    try:
                        revoked = not await authorize()
                    except Exception:
                        log.exception("live authorization failed for %s", path)
                        revoked = True
                    return not revoked and not conn.closed

            streams = [routes.burrow.events(p, request, current_access, frame, patches) for p in watched]
            if by_topic:
                streams.append(published(conn))
            try:
                async with aclosing(multiplex(streams, hub.stream_lifetime)) as updates:
                    async for event in updates:
                        # A delayed loader or another ready source may have
                        # crossed a policy change since the watch last checked.
                        if conn.closed:
                            return
                        if not await current_access():
                            raise Revoked
                        yield event
            except Revoked:
                if conn.closed:
                    return
                for plan in plans:
                    yield frame({"m": "replace", "s": plan.sub.name, "html": ""}, None)
                if patches:
                    yield frame({"m": "revoked"}, None)
        finally:
            if routes.burrow:
                routes.burrow.disconnect(conn, watched)
            else:
                conn.close()

    return EventStream(generate(), heartbeat_interval=15.0)


def route_app(
    directory: str | Path,
    *,
    prefix: str = "/",
    loaders: Any = None,
    services: Any = None,
    actions: Any = None,
    state_namespace: Any = None,
    live: Any = None,
    live_authorize: Any = None,
    burrow: Mapping[str, Any] | None = None,
    optimize: bool = False,
    csrf: bool = False,
    secret_key: str | None = None,
    **config: Any,
) -> Any:
    """One Chirp app serving one route tree, the same for the web and the desktop host.

    Turns on what partial swaps need: managed htmx and view transitions (same-document
    for swaps, cross-document for full loads). Pass any other AppConfig field as a
    keyword, for example managed_assets="bundle" so a desktop build loads htmx from
    the app instead of a CDN.

        app = route_app("examples/routes/store")
        app.run()                                   # web
        route_app("myapp", loaders=loaders, services=db)  # pages with load = ... entries
        chirp_desktop.serve_window(app, ...)        # desktop host, unchanged
    """
    from chirp import App, AppConfig

    routes = PlumeRoutes(directory, loaders=loaders, services=services, actions=actions, optimize=optimize, live=live, live_authorize=live_authorize, burrow=burrow, state_namespace=state_namespace)
    from plume.site import SITE
    document = (Path(directory) / SITE).exists()
    settings: dict[str, Any] = {"htmx": not document, "view_transitions": False if document or routes.tree.motion_navigation else "full"}
    if routes.tree.islands():
        settings["alpine"] = True  # islands compile to Alpine; Chirp injects it
    settings.update(config)
    app = App(config=AppConfig(**settings))
    if csrf:
        import secrets

        from chirp.middleware.csrf import CSRFMiddleware
        from chirp.middleware.sessions import SessionConfig, SessionMiddleware

        # a per-process key when none is given: fine for the desktop host, sessions reset on restart
        app.add_middleware(SessionMiddleware(SessionConfig(secret_key=secret_key or secrets.token_hex(32))))
        app.add_middleware(CSRFMiddleware())
    app.mount(prefix, routes)
    return app


# -- helpers for post interactions (docs/design/form-submissions.md) ------------


def _csrf_token() -> str:
    try:
        from chirp.middleware.csrf import get_csrf_token

        return get_csrf_token()
    except LookupError:  # no CSRF middleware on this app
        return ""


def _csrf_field() -> str:
    try:
        from chirp.middleware.csrf import csrf_field

        return str(csrf_field())
    except LookupError:
        return ""


def _csrf_field_name() -> str:
    try:
        from chirp.middleware.csrf import _csrf_field_name_var

        return _csrf_field_name_var.get()
    except Exception:  # noqa: BLE001
        return "_csrf_token"


def _csp_nonce() -> str | None:
    try:
        from chirp.middleware.csp_nonce import get_csp_nonce

        return get_csp_nonce()
    except LookupError:
        return None


def _referer_path(referer: str | None) -> str | None:
    return urlsplit(referer).path if referer else None


def _origin_page(url: str | None, base: str) -> str | None:
    if not url or not url.startswith("/") or url.startswith("//"):
        return None
    url = urlsplit(url).path
    if base and url.startswith(base):
        url = url[len(base):] or "/"
    return url

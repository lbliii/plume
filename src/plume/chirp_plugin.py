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

from plume.enhance import RUNTIME_PATH, runtime_source, script_tag
from plume.model import PostEffect
from plume.page import Analysis, Page, analyze


_log = logging.getLogger("plume")


class PlumeLoader:
    """A Kida loader over loaded pages."""

    def __init__(self, sources: Mapping[str, str]) -> None:
        self._sources = sources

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
                self._pages[rel] = Page(result.document, result.template, _env_of(result), result.report, path.parent)

    @staticmethod
    def template_name(relative_path: str) -> str:
        return relative_path + ".html"

    def page(self, relative_path: str) -> Page:
        return self._pages[relative_path]

    def loader(self) -> PlumeLoader:
        return PlumeLoader({self.template_name(rel): page.template_source() for rel, page in self._pages.items()})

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

    A full load gets the whole document. A boosted click inside a layout arrives with
    HX-Target set to that layout's slot; when the new URL sits under the same layout,
    only the slot's content is sent back (plus out-of-band nav blocks), so the layout
    stays on screen. Otherwise the client is sent to the URL with a full load.
    """

    def __init__(self, directory: str | Path, *, loaders: Any = None, services: Any = None, actions: Any = None, live: Any = None, live_authorize: Any = None, state_namespace: Any = None) -> None:
        """actions: plume.actions.Actions for post interactions.

        live: a plume.live.LiveHub; turns on @live subscriptions (SSE on each page's own URL).
        live_authorize(request, topics) -> bool (or awaitable): an extra gate on each stream.

        state_namespace(request) -> str splits kept state (@keep) by tenant or user.
        """
        from plume.routes import RouteTree

        self.tree = RouteTree.load(directory, loaders=loaders, services=services)
        self.actions = actions  # plume.actions.Actions: handlers for post interactions
        self.state_namespace = state_namespace
        self.live = live
        self.live_authorize = live_authorize
        if live is not None:
            for rel, sub in self.tree.live_entries():
                live.declare(sub.topic, self.tree.page(rel).live_check(sub.name))

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Request, Response
        from plume.regions import VARY, RegionNotOnRoute, UnknownRegion, region_from_target
        from plume.loaders import PlumeLoaderError
        from plume.routes import SLOT_PREFIX, RouteNotFound

        log = logging.getLogger("plume.loaders")

        base = prefix.rstrip("/")
        tree = self.tree
        app.register_contract_check(self.check)
        has_posts = tree.has_posts

        def head() -> str:
            if not has_posts:
                return ""
            token = _csrf_token()
            meta = f'<meta name="csrf-token" content="{html.escape(token)}">\n' if token else ""
            return meta + script_tag(base or "/", _csp_nonce()) + "\n"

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
        script_url = base + LIVE_SCRIPT_PATH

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
            ns = str(self.state_namespace(request)) if self.state_namespace is not None else ""
            try:
                if live is not None and request.query.get("plume-live") is not None:
                    return await _live_stream(self, request, path, base)
                since = live.seq if live is not None else 0  # before rendering: nothing published meanwhile is lost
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
                if target and target.startswith(SLOT_PREFIX) and target[len(SLOT_PREFIX):].isdigit():
                    depth = int(target[len(SLOT_PREFIX):])
                    current = request.headers.get("hx-current-url")
                    previous = urlsplit(current).path[len(base):] if current else None
                    if tree.shared_depth(path, depth, previous):
                        body = await tree.arender(path, request=request, from_slot=depth, csrf_field=_csrf_field(), namespace=ns)
                        if live is not None:
                            body += _manifest(tree, path, base, since)
                        return rendered(body, path)
                    return Response("").with_header("HX-Redirect", request.path)
                body = await tree.arender(path, request=request, head=head(), csrf_field=_csrf_field(), namespace=ns)
                if live is not None:
                    tail = _manifest(tree, path, base, since) + f'<script src="{html_escape(script_url)}" defer></script>\n'
                    body = body.replace("</body>", tail + "</body>", 1)
                return rendered(body, path)
            except RouteNotFound:
                return Response("<h1>Not found</h1>", status=404)
            except PlumeLoaderError as e:
                log.exception("plume loader failed for %s", path)
                return Response(f"<h1>Something went wrong</h1><!-- {e.loader} -->", status=500)

        if live is not None:
            async def live_script() -> Any:
                return Response(_runtime_js()).with_content_type("text/javascript; charset=utf-8").with_header("Cache-Control", "no-cache")

            app.route(script_url, name="plume.live_script")(live_script)

        for route in tree.routes:
            app.route((base + route.pattern) if route.pattern != "/" else (base or "/"), name="plume.route" + route.pattern.replace("/", ".").replace("{", "").replace("}", ""))(handler)

    def _register_posts(self, app: Any, base: str, Response: Any) -> None:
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
                            values = await tree.aresolve(page, request=request) if page and tree.page(rel).loads else {}
                            body = tree.render_region(rel, it.effect.replace, page_params | params, result.inputs, url=page, csrf_field=_csrf_field(), loaded=values.get(rel))
                            return (
                                Response(body, status=result.status)
                                .with_header("X-Plume-Region", it.effect.replace)
                                .with_header("Cache-Control", "no-store")
                                .with_header("Vary", "X-Plume")
                            )
                        token = _csrf_token()
                        head = (f'<meta name="csrf-token" content="{html.escape(token)}">\n' if token else "") + script_tag(base or "/", _csp_nonce()) + "\n"
                        body = await tree.arender(page, request=request, inputs={rel: result.inputs}, head=head, csrf_field=_csrf_field())
                        return Response(body, status=result.status).with_header("Cache-Control", "no-store")
                    except (PlumeNotFound, RouteNotFound):
                        return Response("Not found", status=404)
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


LIVE_SCRIPT_PATH = "/_plume/live.js"


def _runtime_js() -> str:
    from importlib.resources import files

    return files("plume").joinpath("static/plume-live.js").read_text(encoding="utf-8")


def html_escape(s: str) -> str:
    import html

    return html.escape(s, quote=True)


def _manifest(tree: Any, path: str, base: str, since: int) -> str:
    """The live manifest for one render. An empty subs object tells the runtime to close its stream."""
    import json

    plans = tree.live_plan(path)
    subs = {p.sub.name: {"el": p.sub.element, "mode": p.sub.mode, "keep": p.sub.keep} for p in plans}
    url = (base + plans[0].url) if plans else (base + path)
    data = json.dumps({"v": 1, "url": url, "since": since, "subs": subs}, separators=(",", ":"))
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
    if routes.live_authorize is not None:
        ok = routes.live_authorize(request, topics)
        if inspect.isawaitable(ok):
            ok = await ok
        if not ok:
            return Response("forbidden", status=403)
    # Confirm picked files and loader-backed records exist before opening the stream.
    # Keep the lookup behind the same authorization hook as the subscription.
    values = await tree.aresolve(path, request=request)
    _, params = tree.match(path)
    for rel in dict.fromkeys(plan.file for plan in plans):
        page = tree.page(rel)
        page.context({name: value for name, value in params.items() if name in page.document.data_by_name()}, loaded=values.get(rel))
    if hub.connection_count >= hub.max_connections:
        return Response("live updates are busy; retry soon", status=503).with_header("Retry-After", "5")
    raw = request.headers.get("last-event-id") or request.query.get("since")
    try:
        since = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        since = None
    by_topic: dict[str, list[Any]] = {}
    for p in plans:
        by_topic.setdefault(p.topic, []).append(p)

    def frame(msg: dict[str, object], seq: int | None) -> SSEEvent:
        return SSEEvent(data=json.dumps(msg, separators=(",", ":")), event="plume", id=str(seq) if seq is not None else None)

    async def generate():
        from plume.live import TooManyConnections

        try:
            conn = hub.connect(topics, since)
        except TooManyConnections:
            return
        try:
            yield SSEEvent(data='{"m":"hello"}', event="plume", retry=hub.retry_ms)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + hub.stream_lifetime
            while True:
                left = deadline - loop.time()
                if left <= 0:
                    break  # bounded lifetime: the browser reconnects with Last-Event-ID
                event = await conn.get(timeout=left)
                if event is None:
                    break
                for plan in by_topic.get(event.topic, ()):
                    sub = plan.sub
                    try:
                        values = await tree.aresolve(plan.url, request=request) if tree.page(plan.file).loads else {}
                        if event.kind == "reset":
                            ring = event.payload if isinstance(event.payload, list) else []
                            if not ring:
                                yield frame({"m": "resync", "s": sub.name}, event.seq)
                                continue
                            payload = _flatten_reset(ring, sub.keep) if sub.mode == "append" else ring[-1]
                            html = tree.render_live(plan, payload, loaded=values.get(plan.file))
                            yield frame({"m": "replace", "s": sub.name, "html": html}, event.seq)
                        else:
                            html = tree.render_live(plan, event.payload, loaded=values.get(plan.file))
                            yield frame({"m": sub.mode, "s": sub.name, "html": html}, event.seq)
                    except Exception:  # one bad render never kills the stream
                        log.exception("live entry %s on %s failed to render", sub.name, plan.url)
        finally:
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

    settings: dict[str, Any] = {"htmx": True, "view_transitions": "full"}
    settings.update(config)
    app = App(config=AppConfig(**settings))
    if csrf:
        import secrets

        from chirp.middleware.csrf import CSRFMiddleware
        from chirp.middleware.sessions import SessionConfig, SessionMiddleware

        # a per-process key when none is given: fine for the desktop host, sessions reset on restart
        app.add_middleware(SessionMiddleware(SessionConfig(secret_key=secret_key or secrets.token_hex(32))))
        app.add_middleware(CSRFMiddleware())
    app.mount(prefix, PlumeRoutes(directory, loaders=loaders, services=services, actions=actions, live=live, live_authorize=live_authorize, state_namespace=state_namespace))
    return app


# -- helpers for post interactions (docs/design/form-submissions.md) ------------


def _csrf_token() -> str:
    try:
        from chirp.middleware.csrf import get_csrf_token

        return get_csrf_token()
    except Exception:  # noqa: BLE001 - no CSRF middleware on this app
        return ""


def _csrf_field() -> str:
    try:
        from chirp.middleware.csrf import csrf_field

        return str(csrf_field())
    except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001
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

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

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from kida.exceptions import TemplateNotFoundError

from plume.model import PostEffect
from plume.page import Analysis, Page, analyze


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

    def __init__(self, directory: str | Path, *, live: Any = None, live_authorize: Any = None) -> None:
        """live: a plume.live.LiveHub; turns on @live subscriptions (SSE on each page's own URL).

        live_authorize(request, topics) -> bool (or awaitable): an extra gate on each stream.
        Streams share the page's URL, so middleware that guards the page guards its stream too.
        """
        from plume.routes import RouteTree

        self.tree = RouteTree.load(directory)
        self.live = live
        self.live_authorize = live_authorize
        if live is not None:
            for rel, sub in self.tree.live_entries():
                live.declare(sub.topic, self.tree.page(rel).live_check(sub.name))

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Request, Response
        from plume.routes import SLOT_PREFIX, RouteNotFound

        base = prefix.rstrip("/")
        tree = self.tree
        app.register_contract_check(self.check)

        live = self.live if self.tree.has_live else None
        script_url = base + LIVE_SCRIPT_PATH

        async def handler(request: Request) -> Any:
            path = request.path[len(base):] or "/"
            try:
                if live is not None and request.query.get("plume-live") is not None:
                    return await _live_stream(self, request, path, base)
                since = live.seq if live is not None else 0  # before rendering: nothing published meanwhile is lost
                target = request.htmx_target_id if request.is_htmx else None
                if target and target.startswith(SLOT_PREFIX) and target[len(SLOT_PREFIX):].isdigit():
                    depth = int(target[len(SLOT_PREFIX):])
                    current = request.headers.get("hx-current-url")
                    previous = urlsplit(current).path[len(base):] if current else None
                    if tree.shared_depth(path, depth, previous):
                        body = tree.render(path, from_slot=depth)
                        if live is not None:
                            body += _manifest(tree, path, base, since)
                        return Response(body)
                    return Response("").with_header("HX-Redirect", request.path)
                body = tree.render(path)
                if live is not None:
                    tail = _manifest(tree, path, base, since) + f'<script src="{html_escape(script_url)}" defer></script>\n'
                    body = body.replace("</body>", tail + "</body>", 1)
                return Response(body)
            except RouteNotFound:
                return Response("<h1>Not found</h1>", status=404)

        if live is not None:
            async def live_script() -> Any:
                return Response(_runtime_js()).with_content_type("text/javascript; charset=utf-8").with_header("Cache-Control", "no-cache")

            app.route(script_url, name="plume.live_script")(live_script)

        for route in tree.routes:
            app.route((base + route.pattern) if route.pattern != "/" else (base or "/"), name="plume.route" + route.pattern.replace("/", ".").replace("{", "").replace("}", ""))(handler)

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
                        if event.kind == "reset":
                            ring = event.payload if isinstance(event.payload, list) else []
                            if not ring:
                                yield frame({"m": "resync", "s": sub.name}, event.seq)
                                continue
                            payload = _flatten_reset(ring, sub.keep) if sub.mode == "append" else ring[-1]
                            html = tree.render_live(plan, payload)
                            yield frame({"m": "replace", "s": sub.name, "html": html}, event.seq)
                        else:
                            html = tree.render_live(plan, event.payload)
                            yield frame({"m": sub.mode, "s": sub.name, "html": html}, event.seq)
                    except Exception:  # one bad render never kills the stream
                        log.exception("live entry %s on %s failed to render", sub.name, plan.url)
        finally:
            conn.close()

    return EventStream(generate(), heartbeat_interval=15.0)


def route_app(directory: str | Path, *, prefix: str = "/", live: Any = None, live_authorize: Any = None, **config: Any) -> Any:
    """One Chirp app serving one route tree, the same for the web and the desktop host.

    Turns on what partial swaps need: managed htmx and view transitions (same-document
    for swaps, cross-document for full loads). Pass any other AppConfig field as a
    keyword, for example managed_assets="bundle" so a desktop build loads htmx from
    the app instead of a CDN.

        app = route_app("examples/routes/store")
        app.run()                                   # web
        chirp_desktop.serve_window(app, ...)        # desktop host, unchanged
    """
    from chirp import App, AppConfig

    settings: dict[str, Any] = {"htmx": True, "view_transitions": "full"}
    settings.update(config)
    app = App(config=AppConfig(**settings))
    app.mount(prefix, PlumeRoutes(directory, live=live, live_authorize=live_authorize))
    return app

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

    def __init__(self, directory: str | Path, *, loaders: Any = None, services: Any = None) -> None:
        from plume.routes import RouteTree

        self.tree = RouteTree.load(directory, loaders=loaders, services=services)

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Request, Response
        import logging

        from plume.loaders import PlumeLoaderError
        from plume.routes import SLOT_PREFIX, RouteNotFound

        log = logging.getLogger("plume.loaders")

        base = prefix.rstrip("/")
        tree = self.tree
        app.register_contract_check(self.check)

        async def handler(request: Request) -> Any:
            path = request.path[len(base):] or "/"
            try:
                target = request.htmx_target_id if request.is_htmx else None
                if target and target.startswith(SLOT_PREFIX) and target[len(SLOT_PREFIX):].isdigit():
                    depth = int(target[len(SLOT_PREFIX):])
                    current = request.headers.get("hx-current-url")
                    previous = urlsplit(current).path[len(base):] if current else None
                    if tree.shared_depth(path, depth, previous):
                        part = Response(await tree.arender(path, from_slot=depth, request=request))
                        return part.with_header("Cache-Control", "no-store") if tree.dynamic(path) else part
                    return Response("").with_header("HX-Redirect", request.path)
                body = await tree.arender(path, request=request)
                return Response(body).with_header("Cache-Control", "no-store") if tree.dynamic(path) else Response(body)
            except RouteNotFound:
                return Response("<h1>Not found</h1>", status=404)
            except PlumeLoaderError as e:
                log.exception("plume loader failed for %s", path)
                return Response(f"<h1>Something went wrong</h1><!-- {e.loader} -->", status=500)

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


def route_app(directory: str | Path, *, prefix: str = "/", loaders: Any = None, services: Any = None, **config: Any) -> Any:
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
    app.mount(prefix, PlumeRoutes(directory, loaders=loaders, services=services))
    return app

"""Host Bangle pages in a Chirp app without any new Chirp return type.

A hosted Bangle page is an ordinary Kida template. The plugin:

* adds a Kida loader (App.add_loader) that serves each page's layout, wrapped in a
  minimal HTML document, under the template name "<relative path>.html"
  (tasks.bangle becomes "tasks.bangle.html");
* registers a GET route for every page that sets route in its @bangle header;
  the handler returns an ordinary chirp Template(name, **page.context());
* registers a contract check (App.register_contract_check) so "chirp check" runs
  the same rules as "bangle check" and also confirms that every post interaction
  has a matching POST route.

Pages you want to wire up yourself (inputs, Page(...) fragments) skip route:
use plugin.page("tasks.bangle") to get the Page and return Template or Page as usual.

Nothing here imports chirp at module load, so the package works without it.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from kida.exceptions import TemplateNotFoundError

from bangle.model import PostEffect
from bangle.page import Analysis, Page, analyze


class BangleLoader:
    """A Kida loader over loaded pages."""

    def __init__(self, sources: Mapping[str, str]) -> None:
        self._sources = sources

    def get_source(self, name: str) -> tuple[str, str]:
        try:
            return self._sources[name], f"bangle://{name}"
        except KeyError:
            raise TemplateNotFoundError(f"Template '{name}' not found in Bangle pages") from None

    def list_templates(self) -> list[str]:
        return sorted(self._sources)


class BanglePlugin:
    """Mount a folder of .bangle files: app.mount("/", BanglePlugin("pages"))."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self._analyses: dict[str, Analysis] = {}
        self._pages: dict[str, Page] = {}
        for path in sorted(self.directory.rglob("*.bangle")):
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

    def loader(self) -> BangleLoader:
        return BangleLoader({self.template_name(rel): page.template_source() for rel, page in self._pages.items()})

    # -- Chirp plugin protocol -------------------------------------------

    def register(self, app: Any, prefix: str) -> None:
        from chirp import Template  # imported here so bangle works without chirp installed

        app.add_loader(self.loader())
        app.register_contract_check(self.check)
        for rel, page in self._pages.items():
            route = page.document.meta.route
            if route is None:
                continue
            tname = self.template_name(rel)
            app.route(prefix.rstrip("/") + route, name="bangle." + rel.removesuffix(".bangle").replace("/", "."), template=tname)(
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
                        category="bangle",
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
                            category="bangle",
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

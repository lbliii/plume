"""The Chirp plugin, tested against a fake app so no Chirp install is needed.

The real thing is covered in test_chirp_integration.py when chirp is installed.
"""

import enum
import importlib.util
import sys
import types
from dataclasses import dataclass, field

import pytest
from kida import Environment
from kida.exceptions import TemplateNotFoundError

from plume.chirp_plugin import PlumeLoader, PlumePlugin


@pytest.fixture(autouse=True)
def chirp_stubs(monkeypatch):
    if importlib.util.find_spec("chirp") is not None:
        return

    class Severity(enum.Enum):
        ERROR = "error"
        WARNING = "warning"

    @dataclass(frozen=True)
    class ContractIssue:
        severity: Severity
        category: str
        message: str
        template: str | None = None
        route: str | None = None
        details: str | None = None

    @dataclass(frozen=True)
    class Template:
        template_name: str
        context: dict

        def __init__(self, template_name, /, **context):
            object.__setattr__(self, "template_name", template_name)
            object.__setattr__(self, "context", context)

    chirp = types.ModuleType("chirp")
    chirp.Template = Template
    contracts = types.ModuleType("chirp.contracts")
    ctypes = types.ModuleType("chirp.contracts.types")
    ctypes.ContractIssue, ctypes.Severity = ContractIssue, Severity
    monkeypatch.setitem(sys.modules, "chirp", chirp)
    monkeypatch.setitem(sys.modules, "chirp.contracts", contracts)
    monkeypatch.setitem(sys.modules, "chirp.contracts.types", ctypes)


@dataclass
class FakeRoute:
    path: str
    methods: frozenset = frozenset({"GET"})


@dataclass
class FakeApp:
    loaders: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    routes: list = field(default_factory=list)

    def add_loader(self, loader):
        self.loaders.append(loader)

    def register_contract_check(self, check):
        self.checks.append(check)

    def route(self, path, *, name=None, template=None, **_):
        def deco(fn):
            self.routes.append((path, name, template, fn))
            return fn

        return deco


def test_loader_serves_wrapped_layouts_to_a_plain_kida_environment(samples):
    plugin = PlumePlugin(samples)
    loader = plugin.loader()
    assert loader.list_templates() == ["hello.plume.html", "signup.plume.html", "tasks.plume.html"]
    env = Environment(loader=loader)
    html = env.get_template("hello.plume.html").render(page=plugin.page("hello.plume").context()["page"])
    assert html.startswith("<!doctype html>") and "Studio notes" in html
    with pytest.raises(TemplateNotFoundError):
        loader.get_source("missing.plume.html")


def test_register_adds_one_loader_one_check_and_a_route_per_page(samples):
    app = FakeApp()
    PlumePlugin(samples).register(app, "/site")
    assert len(app.loaders) == 1 and len(app.checks) == 1
    assert sorted((p, n, t) for p, n, t, _ in app.routes) == [
        ("/site/", "plume.hello", "hello.plume.html"),
        ("/site/signup", "plume.signup", "signup.plume.html"),
        ("/site/tasks", "plume.tasks", "tasks.plume.html"),
    ]


def test_route_handlers_return_an_ordinary_template(examples):
    import asyncio

    app = FakeApp()
    PlumePlugin(examples).register(app, "")
    handler = {p: fn for p, _, _, fn in app.routes}["/tasks"]
    result = asyncio.run(handler())
    assert result.template_name == "tasks.plume.html"
    assert result.context["heading"] == "Today" and len(result.context["tasks"]) == 4


def test_check_reports_a_missing_post_route_and_file_problems(examples, tmp_path):
    (tmp_path / "bad.plume").write_text('@plume 1\ntitle = "x"\n\n@layout\n{{ nope }}\n')
    (tmp_path / "signup.plume").write_text((examples / "signup.plume").read_text())
    plugin = PlumePlugin(tmp_path)

    class Result:
        issues: list = []

    for routes, expect_post_warning in (([], True), ([FakeRoute("/subscribe", frozenset({"POST"}))], False)):
        result = Result()
        result.issues = []
        plugin.check(types.SimpleNamespace(router=types.SimpleNamespace(routes=routes)), result)
        messages = [i.message for i in result.issues]
        assert any("BNG-311" in m for m in messages)
        assert any("no POST route at /subscribe" in m for m in messages) is expect_post_warning
        assert {i.category for i in result.issues} == {"plume"}
        assert next(i for i in result.issues if "BNG-311" in i.message).template == "bad.plume.html"


def test_invalid_pages_are_left_out_of_the_loader_but_kept_for_the_check(tmp_path):
    (tmp_path / "bad.plume").write_text("nonsense")
    plugin = PlumePlugin(tmp_path)
    assert plugin.loader().list_templates() == []
    assert plugin._analyses["bad.plume"].report.errors


def test_loader_names_the_pages_folder_for_desktop_bundles(examples):
    from plume.chirp_plugin import PlumePlugin

    loader = PlumePlugin(examples / "desktop").loader()
    (folder,) = loader.bundle_dirs()
    assert folder == (examples / "desktop").resolve()
    assert (folder / "player.plume").is_file()
    assert (folder / "albums.json").is_file()

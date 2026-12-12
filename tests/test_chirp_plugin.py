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

from bangle.chirp_plugin import BangleLoader, BanglePlugin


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


def test_loader_serves_wrapped_layouts_to_a_plain_kida_environment(examples):
    plugin = BanglePlugin(examples)
    loader = plugin.loader()
    assert loader.list_templates() == ["hello.bangle.html", "signup.bangle.html", "tasks.bangle.html"]
    env = Environment(loader=loader)
    html = env.get_template("hello.bangle.html").render(page=plugin.page("hello.bangle").context()["page"])
    assert html.startswith("<!doctype html>") and "Studio notes" in html
    with pytest.raises(TemplateNotFoundError):
        loader.get_source("missing.bangle.html")


def test_register_adds_one_loader_one_check_and_a_route_per_page(examples):
    app = FakeApp()
    BanglePlugin(examples).register(app, "/site")
    assert len(app.loaders) == 1 and len(app.checks) == 1
    assert sorted((p, n, t) for p, n, t, _ in app.routes) == [
        ("/site/", "bangle.hello", "hello.bangle.html"),
        ("/site/signup", "bangle.signup", "signup.bangle.html"),
        ("/site/tasks", "bangle.tasks", "tasks.bangle.html"),
    ]


def test_route_handlers_return_an_ordinary_template(examples):
    import asyncio

    app = FakeApp()
    BanglePlugin(examples).register(app, "")
    handler = {p: fn for p, _, _, fn in app.routes}["/tasks"]
    result = asyncio.run(handler())
    assert result.template_name == "tasks.bangle.html"
    assert result.context["heading"] == "Today" and len(result.context["tasks"]) == 4


def test_check_reports_a_missing_post_route_and_file_problems(examples, tmp_path):
    (tmp_path / "bad.bangle").write_text('@bangle 1\ntitle = "x"\n\n@layout\n{{ nope }}\n')
    (tmp_path / "signup.bangle").write_text((examples / "signup.bangle").read_text())
    plugin = BanglePlugin(tmp_path)

    class Result:
        issues: list = []

    for routes, expect_post_warning in (([], True), ([FakeRoute("/subscribe", frozenset({"POST"}))], False)):
        result = Result()
        result.issues = []
        plugin.check(types.SimpleNamespace(router=types.SimpleNamespace(routes=routes)), result)
        messages = [i.message for i in result.issues]
        assert any("BNG-311" in m for m in messages)
        assert any("no POST route at /subscribe" in m for m in messages) is expect_post_warning
        assert {i.category for i in result.issues} == {"bangle"}
        assert next(i for i in result.issues if "BNG-311" in i.message).template == "bad.bangle.html"


def test_invalid_pages_are_left_out_of_the_loader_but_kept_for_the_check(tmp_path):
    (tmp_path / "bad.bangle").write_text("nonsense")
    plugin = BanglePlugin(tmp_path)
    assert plugin.loader().list_templates() == []
    assert plugin._analyses["bad.bangle"].report.errors

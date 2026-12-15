"""Python data loaders : pages read values from Python at request time."""

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path

import pytest

from plume.cli import main
from plume.diagnostics import PlumeInputError, PlumeNotFound, Report
from plume.loaders import LoadContext, Loaders, PlumeLoaderError, load_app_module
from plume.page import Page, analyze
from plume.routes import RouteTree

MONITOR = Path(__file__).resolve().parent.parent / "demos" / "monitor"

LAYOUT = """@plume 1
title = "App"

@data
[count]
type = "int"
load = "count"

@layout
<header>{% block nav %}<b id="count">{{ count }}</b>{% end %}</header>
{% block content %}{% end %}
"""

LIST = """@plume 1
title = "Items"

@data
[items]
type = "list[str]"
load = "items"

[count]
type = "int"
load = "count"

@layout
<ul>{% for i in items %}<li><a href="/item/{{ i }}">{{ i }}</a></li>{% end %}</ul><i>{{ count }}</i>
"""

DETAIL = """@plume 1
title = "Item"

@data
[name]
type = "str"
input = true

[item]
type = "str"
load = "item"
args = ["name"]

@layout
<p id="item">{{ item }}</p>
"""


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def app_files() -> dict[str, str]:
    return {"_layout.plume": LAYOUT, "page.plume": LIST, "item/{name}/page.plume": DETAIL}


class Store:
    def __init__(self) -> None:
        self.items = ["a", "b"]
        self.calls: dict[str, int] = {}

    def hit(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1


def registry() -> Loaders:
    loaders = Loaders()

    @loaders.get("items")
    def items(ctx):
        ctx.services.hit("items")
        return list(ctx.services.items)

    @loaders.get("count")
    def count(ctx):
        ctx.services.hit("count")
        return len(ctx.services.items)

    @loaders.get("item")
    def item(name, ctx):
        if name not in ctx.services.items:
            raise PlumeNotFound(name)
        return name.upper()

    @loaders.keys("name")
    def names(ctx):
        return ctx.services.items

    return loaders


@pytest.fixture
def tree(tmp_path):
    store = Store()
    return RouteTree.load(write(tmp_path, app_files()), loaders=registry(), services=store), store


def codes(tree: RouteTree) -> list[str]:
    return [i.code for i in tree.issues]


# -- the @data entry ---------------------------------------------------------


def data_report(data: str) -> Report:
    text = '@plume 1\ntitle = "T"\n\n@data\n' + data + "\n@layout\n<p>{{ x }}</p>\n"
    return analyze(text).report


def test_load_entry_parses_and_needs_no_file():
    r = data_report('[name]\ntype = "str"\ninput = true\n\n[x]\ntype = "str"\nload = "chat.messages"\nargs = ["name"]\n')
    assert r.ok, r.format()
    assert "BNG-313" not in [d.code for d in r.diagnostics]  # an input used only as a loader arg is used


@pytest.mark.parametrize(
    ("data", "code"),
    [
        ('[x]\ntype = "str"\nload = "Bad-Name"\n', "BNG-250"),
        ('[x]\ntype = "str"\nload = 3\n', "BNG-250"),
        ('[x]\ntype = "str"\nload = "a"\nargs = [1]\n', "BNG-251"),
        ('[x]\ntype = "str"\nload = "a"\nargs = ["n", "n"]\n', "BNG-251"),
        ('[x]\ntype = "str"\nload = "a"\nargs = ["nope"]\n', "BNG-252"),
        ('[x]\ntype = "str"\nvalue = "v"\nargs = ["nope"]\n', "BNG-253"),
        ('[x]\ntype = "str"\nvalue = "v"\nload = "a"\n', "BNG-208"),
        ('[x]\ntype = "str"\nload = "a"\nstate = true\n', "BNG-224"),
    ],
)
def test_load_entry_mistakes_have_codes(data, code):
    assert code in [d.code for d in data_report(data).errors]


def test_standalone_page_cannot_render_a_load_entry_without_values():
    page = Page.from_string('@plume 1\ntitle = "T"\n\n@data\n[x]\ntype = "str"\nload = "a"\n\n@layout\n<p>{{ x }}</p>\n')
    with pytest.raises(PlumeInputError, match="comes from loader"):
        page.render()
    with pytest.raises(PlumeInputError, match="cannot be passed in"):
        page.render({"x": "v"})
    assert page.render(loaded={"x": "hi"}).strip() == "<p>hi</p>"


# -- registry ----------------------------------------------------------------


def test_registry_rejects_bad_names_duplicates_and_positional_only():
    loaders = Loaders()
    loaders.add("ok", lambda: 1)
    with pytest.raises(ValueError, match="twice"):
        loaders.add("ok", lambda: 2)
    with pytest.raises(ValueError, match="lower_snake_case"):
        loaders.add("Bad", lambda: 1)

    def positional(a, /):
        return a

    with pytest.raises(ValueError, match="by name"):
        loaders.add("pos", positional)


# -- tree checks -------------------------------------------------------------


def test_tree_without_loaders_is_an_error(tmp_path):
    t = RouteTree.load(write(tmp_path, app_files()))
    assert "BNG-760" in codes(t) and not t.ok


def test_unknown_loader_suggests_a_name(tmp_path):
    loaders = registry()
    files = app_files()
    files["page.plume"] = LIST.replace('load = "items"', 'load = "itemz"')
    t = RouteTree.load(write(tmp_path, files), loaders=loaders, services=Store())
    issue = next(i for i in t.issues if i.code == "BNG-761")
    assert "did you mean" in (issue.hint or "")


def test_signature_must_match_args(tmp_path):
    loaders = Loaders()
    loaders.add("count", lambda ctx: 1)
    loaders.add("items", lambda limit, ctx: [])  # needs limit, which no page passes
    loaders.add("item", lambda ctx: "x")  # page passes name, which it does not take
    t = RouteTree.load(write(tmp_path, app_files()), loaders=loaders)
    msgs = [i.message for i in t.issues if i.code == "BNG-762"]
    assert len(msgs) == 2 and any("limit" in m for m in msgs) and any("'name'" in m for m in msgs)


def test_unused_loader_and_nested_loaders_file_warn(tmp_path):
    loaders = registry()
    loaders.add("spare", lambda: 1)
    files = {**app_files(), "item/loaders.py": "raise SystemExit('never imported')\n"}
    t = RouteTree.load(write(tmp_path, files), loaders=loaders, services=Store())
    assert t.ok
    assert {"BNG-763", "BNG-764"} <= set(codes(t))


# -- rendering ---------------------------------------------------------------


def test_values_are_read_at_request_time(tree):
    t, store = tree
    assert '<li><a href="/item/b">b</a></li>' in t.render("/")
    store.items.append("c")
    html = t.render("/")
    assert ">c</a>" in html and '<b id="count">3</b>' in html  # no reload needed


def test_one_call_per_render_when_layout_and_page_share_a_loader(tree):
    t, store = tree
    t.render("/")
    assert store.calls == {"items": 1, "count": 1}


def test_args_come_from_route_parameters_and_missing_records_are_404(tree):
    t, _ = tree
    assert '<p id="item">B</p>' in t.render("/item/b")
    with pytest.raises(PlumeNotFound):
        t.render("/item/zzz")


def test_partial_swap_refreshes_nav_with_loader_values(tree):
    t, store = tree
    store.items.append("c")
    part = t.render("/item/a", from_slot=0)
    assert 'hx-swap-oob="true"' in part and '<b id="count">3</b>' in part


def test_loader_failures_are_loader_errors(tmp_path):
    loaders = registry()
    files = app_files()
    files["page.plume"] = LIST.replace('load = "items"', 'load = "boom"')
    loaders.add("boom", lambda: 1 / 0)
    t = RouteTree.load(write(tmp_path / "a", files), loaders=loaders, services=Store())
    with pytest.raises(PlumeLoaderError, match="ZeroDivisionError"):
        t.render("/")
    wrong = registry()
    wrong.add("bad", lambda: [1, 2])
    files["page.plume"] = LIST.replace('load = "items"', 'load = "bad"')
    t2 = RouteTree.load(write(tmp_path / "b", files), loaders=wrong, services=Store())
    with pytest.raises(PlumeLoaderError, match="does not fit items"):
        t2.render("/")


def test_dataclasses_and_tuples_become_plain_values(tmp_path):
    @dataclass
    class Run:
        id: str
        tags: tuple[str, ...]

    page = '@plume 1\ntitle = "T"\n\n@data\n[types.Run]\nid = "str"\ntags = "list[str]"\n\n[r]\ntype = "Run"\nload = "r"\n\n@layout\n<p>{{ r.id }} {{ r.tags | join(",") }}</p>\n'
    loaders = Loaders()
    loaders.add("r", lambda: Run("x", ("a", "b")))
    t = RouteTree.load(write(tmp_path, {"page.plume": page}), loaders=loaders)
    assert "<p>x a,b</p>" in t.render("/")


def test_async_loaders_sync_and_async_render(tmp_path):
    seen: list[bool] = []
    loaders = Loaders()

    @loaders.get("count")
    async def count(ctx):
        await asyncio.sleep(0)
        return 7

    @loaders.get("items")
    def items():
        seen.append(threading.current_thread() is threading.main_thread())
        return ["a"]

    @loaders.get("item")
    async def item(name):
        return name

    t = RouteTree.load(write(tmp_path, app_files()), loaders=loaders)
    assert '<b id="count">7</b>' in t.render("/")  # sync render runs the async loader
    assert '<b id="count">7</b>' in asyncio.run(t.arender("/"))
    assert seen == [True, False]  # under arender the sync loader ran off the event loop thread

    async def inside_loop():
        return t.render("/")

    with pytest.raises(PlumeLoaderError, match="arender"):
        asyncio.run(inside_loop())


def test_ctx_carries_path_params_services_and_request(tmp_path):
    got: list[LoadContext] = []
    loaders = registry()
    loaders._loaders.pop("item")

    @loaders.get("item")
    def item(name, ctx):
        got.append(ctx)
        return name

    t = RouteTree.load(write(tmp_path, app_files()), loaders=loaders, services=Store())
    t.render("/item/a", request="REQ")
    assert got[0].path == "/item/a" and got[0].params == {"name": "a"} and got[0].request == "REQ"
    assert isinstance(got[0].services, Store)


def test_resolve_returns_values_per_file_for_live_refresh(tree):
    t, _ = tree
    values = t.resolve("/")
    assert values == {"_layout.plume": {"count": 2}, "page.plume": {"items": ["a", "b"], "count": 2}}
    assert asyncio.run(t.aresolve("/")) == values


# -- enumeration and checking ------------------------------------------------


def test_key_listers_make_loader_routes_listable_and_link_checked(tree):
    t, store = tree
    urls, issues = t.urls()
    assert sorted(urls) == ["/", "/item/a", "/item/b"] and issues == []
    assert [i for i in t.check() if i.severity == "error"] == []
    store.items.append("Bad Key")
    assert "BNG-521" in [i.code for i in t.urls()[1]]


# -- the app root's loaders.py and the CLI ------------------------------------


def test_app_module_errors(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "loaders.py").write_text("import nope_not_a_module\n")
    assert load_app_module(tmp_path / "a").error[0] == "BNG-765"
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "loaders.py").write_text("x = 1\n")
    assert load_app_module(tmp_path / "b").error[0] == "BNG-766"
    assert load_app_module(tmp_path).loaders is None


def test_monitor_sample_checks_builds_and_renders_python_values(tmp_path, capsys):
    assert main(["check", "--trust-loaders", str(MONITOR)]) == 0
    assert main(["build", "--trust-loaders", str(MONITOR), str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "runs" / "ship-build" / "index.html").exists()
    mod = load_app_module(MONITOR)
    t = RouteTree.load(MONITOR, loaders=mod.loaders, services=mod.services)
    assert "Index the docs" in t.render("/") and "1 running" in t.render("/")
    mod.services.runs["index-docs"].status = "done"
    assert "0 running" in t.render("/runs/index-docs")


# -- serving through Chirp --------------------------------------------------


def test_served_pages_run_loaders_per_request(tmp_path):
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    store = Store()
    loaders = registry()
    loaders.add("boom", lambda: 1 / 0)
    files = {**app_files(), "broken/page.plume": LIST.replace('load = "items"', 'load = "boom"')}
    app = route_app(write(tmp_path, files), loaders=loaders, services=store)

    async def run():
        async with TestClient(app) as client:
            first = await client.get("/")
            store.items.append("c")
            second = await client.get("/")
            missing = await client.get("/item/zzz")
            broken = await client.get("/broken")
            return first, second, missing, broken

    first, second, missing, broken = asyncio.run(run())
    assert first.status == 200 and ">c</a>" not in first.text and ">c</a>" in second.text
    assert "no-store" in str(first.headers).lower()
    assert missing.status == 404
    assert "no-store" in str(missing.headers).lower()
    assert broken.status == 500 and "Traceback" not in broken.text and "ZeroDivision" not in broken.text

def test_read_only_commands_do_not_import_python_by_default(tmp_path):
    marker = tmp_path / "loader-ran"
    (tmp_path / "loaders.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    (tmp_path / "page.plume").write_text('@plume 1\ntitle = "ok"\n\n@layout\n<p>ok</p>\n')
    for args in (["check", str(tmp_path)], ["routes", str(tmp_path)], ["build", str(tmp_path), str(tmp_path / "out")]):
        assert main(args) == 0
        assert not marker.exists()


def test_async_region_refresh_uses_current_request_data(tmp_path):
    pytest.importorskip("chirp")
    from chirp.testing import TestClient
    from plume.chirp_plugin import route_app

    page = LIST.replace("@data", 'regions = ["total"]\n\n@data').replace(
        "<i>{{ count }}</i>", "{% block total %}<i>{{ count }}</i>{% end %}"
    )
    store = Store()
    app = route_app(write(tmp_path, {"page.plume": page}), loaders=registry(), services=store)

    async def run():
        async with TestClient(app) as client:
            assert "<i>2</i>" in (await client.get("/")).text
            store.items.append("c")
            reply = await client.get("/", headers={"HX-Request": "true", "HX-Target": "plume-region-total"})
            assert reply.status == 200 and reply.text.strip() == "<i>3</i>"
            assert "no-store" in str(reply.headers).lower()
            assert store.calls["count"] == 2

    asyncio.run(run())


def test_shared_data_and_query_inputs_reach_loader_before_render(tmp_path):
    app = write(tmp_path, {"page.plume": """@plume 1
title = "Lookup"

@data
[label]
type = "str"
shared = "label"

[n]
type = "int"
input = true
query = true
default = 3

[answer]
type = "int"
load = "double"
args = ["n"]

@layout
<p>{{ label }} {{ answer }}</p>
"""})
    (app / "_data").mkdir()
    (app / "_data/label.json").write_text('"Total"')
    calls = []
    registry = Loaders()

    @registry.get("double")
    def double(n):
        calls.append(n)
        return 2 * n

    tree = RouteTree.load(app, loaders=registry)
    inputs = {"page.plume": {"n": 4}}
    assert "Total 8" in tree.render("/?n=8", inputs=inputs)
    assert "Total 8" in asyncio.run(tree.arender("/?n=8", inputs=inputs))
    assert asyncio.run(tree.aresolve("/?n=8", inputs=inputs))["page.plume"]["answer"] == 8
    assert calls == [4, 4, 4]
    calls.clear()

    pytest.importorskip("chirp")
    from chirp.testing import TestClient
    from plume.chirp_plugin import route_app

    async def run():
        async with TestClient(route_app(app, loaders=registry)) as client:
            assert "Total 6" in (await client.get("/")).text
            assert "Total 16" in (await client.get("/?n=8")).text
            assert (await client.get("/?n=bad")).status == 400
            assert calls == [3, 8]

    asyncio.run(run())


def test_trusted_check_preserves_json_on_loader_import_error(tmp_path, capsys):
    import json

    (tmp_path / "loaders.py").write_text("raise ValueError('missing settings')")
    assert main(["check", "--json", "--trust-loaders", str(tmp_path)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["results"][0]["diagnostics"][0]["code"] == "BNG-765"

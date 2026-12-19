"""Probe reuse, graph extraction and failure boundaries."""

from dataclasses import replace
import pytest
from plume.observations import Inputs, graph_inputs, observe
from plume.graph import build

state = Inputs("environment", {"GET /": "a", "GET /work": "b", "POST /work": "c"})
groups = {"server": (), "summary": ["GET /", "POST /work"], "form": ["GET /work"]}


def run(names):
    return {name: {"GET /": {name: True}} for name in names}


def test_foreign_route_versions_and_context():
    old = observe(state, groups, run, version="one")
    same = observe(
        state,
        groups,
        lambda _: pytest.fail("runner called"),
        previous=old,
        version="one",
    )
    assert not same.ran
    facts = same.facts()
    facts["GET /"].clear()
    assert old.facts() == same.facts() and old.facts()["GET /"]
    changed = replace(state, routes={**state.routes, "POST /work": "d"})
    new = observe(changed, groups, run, version="one", previous=old)
    assert new.ran == ("summary",)
    for inputs in [
        replace(state, shared="other"),
        replace(state, complete=False),
        replace(state, routes={**state.routes, "GET /new": "e"}),
    ]:
        assert set(
            observe(inputs, groups, run, previous=old, version="one").ran
        ) == set(groups)
    assert set(observe(state, groups, run, version="two", previous=old).ran) == set(
        groups
    )


def test_new_missing_and_replaced_batches():
    old = observe(state, groups, run, version="one")
    smaller = {"form": ("GET /work", "GET /")}
    new = observe(
        state,
        smaller,
        lambda names: {"form": {"GET /": {"title": "new"}}},
        version="one",
        previous=old,
    )
    assert new.facts() == {"GET /": {"title": "new"}}
    for runner in [
        lambda names: {},
        lambda names: {"form": {}},
        lambda names: {"form": {"GET /no": dict(status=500)}},
    ]:
        with pytest.raises(ValueError):
            observe(state, smaller, runner, previous=old, version="one")
    with pytest.raises(ValueError):
        observe(
            state,
            groups,
            lambda names: {k: {"GET /": dict(title=0)} for k in names},
            version="one",
        )
    with pytest.raises(ValueError):
        observe(state, {"form": ["GET /missing"]}, run, version="one")
    with pytest.raises(RuntimeError):
        observe(
            state,
            groups,
            lambda names: (_ for _ in ()).throw(RuntimeError()),
            version="changed",
            previous=old,
        )
    assert old.facts() == {"GET /": dict(server=True, summary=True, form=True)}


APP = b"""from chirp import App,AppConfig,Template
app=App(config=AppConfig(template_dir="views"))
@app.route("/")
def home():
    return Template("home.html")
@app.route("/work")
def work():
    return Template("work.html",value=1)
"""


def test_transitive_sources_and_body_opt_in(tmp_path):
    (tmp_path / "views").mkdir()
    files = {
        "app.py": APP,
        "views/base.html": b"{% block main %}{% end %}",
        "views/home.html": b'{% extends "base.html" %}{% block main %}Home{% end %}',
        "views/work.html": b'{% extends "base.html" %}{% block main %}Work{% end %}',
        "helper.py": b"def shared(): return 0",
    }

    def inputs(patch=None, opt=True):
        src = files | (patch or {})
        for file, content in src.items():
            (tmp_path / file).write_bytes(content)
        return build(tmp_path).observation_inputs(src, isolated_handlers=opt)

    first = inputs()
    assert first.complete
    assert set(first.routes) == {"GET /", "GET /work"}
    work = inputs(
        {"views/work.html": files["views/work.html"].replace(b"Work", b"New")}
    )
    assert work.shared == first.shared and work.routes["GET /"] == first.routes["GET /"]
    assert work.routes["GET /work"] != first.routes["GET /work"]
    layout = inputs({"views/base.html": files["views/base.html"] + b"!"})
    assert all(layout.routes[k] != v for k, v in first.routes.items())
    edit = {"app.py": APP.replace(b"value=1", b"value=2")}
    new = inputs(edit)
    assert new.shared == first.shared and new.routes["GET /"] == first.routes["GET /"]
    assert new.routes["GET /work"] != first.routes["GET /work"]
    assert inputs(edit, False).shared != inputs(opt=False).shared
    assert inputs({"helper.py": b"def shared(): return 2"}).shared != first.shared
    assert not graph_inputs(build(tmp_path), {}).complete

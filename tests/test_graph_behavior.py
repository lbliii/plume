"""Draft-only acceptance generation, graph linkage and execution checks."""

import asyncio
import importlib.util
import json
from types import SimpleNamespace

import pytest

from plume.cli import main
from plume.graph import build, draft


def contract():
    return dict(
        version=1,
        routes=[
            dict(route="GET /", file="home.py"),
            dict(route="GET /list", file="view.py"),
            dict(route="POST /items", file="create.py"),
            dict(route="POST /items/{id}/toggle", file="toggle.py"),
            dict(route="POST /other", file="other.py"),
        ],
        behaviors=[
            dict(
                name="complete",
                setup=[
                    dict(
                        route="POST /items",
                        status=303,
                        location="/list",
                        form={"name": 'avery\'s "sample"\n\\line'},
                    )
                ],
                action=dict(
                    route="POST /items/{id}/toggle",
                    status=303,
                    location="/list",
                    from_form="GET /list",
                ),
                observe=[
                    dict(
                        route="GET /list",
                        before=["Finish"],
                        after=["Reopen"],
                        always=["task"],
                        never=["error"],
                    ),
                    dict(route="GET /", before=["remaining"]),
                ],
                repeat="restore",
            )
        ],
    )


def load_suite(path):
    spec = importlib.util.spec_from_file_location("generated", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Client:
    def __init__(self, broken=False):
        self.state = False
        self.broken = broken
        self.requests = []

    async def post(self, path, data=None):
        self.requests.append(path)
        if path == "/items":
            assert data == contract()["behaviors"][0]["setup"][0]["form"]
        else:
            assert path == "/items/998/toggle"
            if not self.broken:
                self.state = not self.state
        return SimpleNamespace(status=303, header=lambda name: "/list")

    async def get(self, path):
        self.requests.append(path)
        if path == "/":
            return SimpleNamespace(status=200, text="" if self.state else "remaining")
        form = '<form method="post" action="/items/998/toggle"></form>'
        return SimpleNamespace(
            status=200, text="task" + form + ("Reopen" if self.state else "Finish")
        )


def test_emit_without_source(tmp_path, capsys):
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(contract()))
    out = tmp_path / "test_acceptance.py"
    args = ["graph", "--draft", str(path), "--emit-tests", str(out), "--brief"]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["behaviors"][0]["test"] == "test_complete"
    assert "avery" not in json.dumps(report)
    assert out.read_text() == draft(contract()).acceptance_tests()
    assert main(args) == 0
    suite = load_suite(out)
    ok = Client()
    asyncio.run(suite.test_complete(ok))
    assert not ok.state and ok.requests.count("/items/998/toggle") == 2
    with pytest.raises(AssertionError):
        asyncio.run(suite.test_complete(Client(broken=True)))
    out.write_text("# hand edited")
    assert main(args) == 1
    assert out.read_text() == "# hand edited"


def test_planning_focus_and_comparison(tmp_path, capsys):
    spec = contract()
    spec["behaviors"].append(
        dict(
            name="rejected",
            action=dict(route="POST /other", status=422),
            observe=[dict(route="GET /", never=["added"])],
        )
    )
    graph = draft(spec)
    plan = graph.plan(["GET /", "toggle.py", "POST /other"])
    assert plan["tasks"]["GET /"]["acceptance_tests"] == [
        "test_complete",
        "test_rejected",
    ]
    assert plan["tasks"]["toggle.py"]["acceptance_tests"] == ["test_complete"]
    assert "test_rejected" not in graph.acceptance_tests("toggle.py")
    assert "test_complete" not in graph.acceptance_tests("POST /other")
    assert len(graph.report("GET /list")["behaviors"]) == 1
    file = tmp_path / "spec.json"
    file.write_text(json.dumps(spec))
    (tmp_path / "home.py").write_text(
        'from chirp import App\napp=App()\n@app.route("/")\ndef home(): return "ok"\n'
    )
    assert main(["graph", str(tmp_path), "--compare", str(file), "--brief"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["pending_acceptance"]) == 2
    assert data["comparison"]["matched"] == ["GET /"]
    with pytest.raises(ValueError):
        build(tmp_path).acceptance_tests()


def test_form_action_must_be_unique_and_local(tmp_path):
    path = tmp_path / "generated.py"
    path.write_text(draft(contract()).acceptance_tests())
    action = load_suite(path)._action
    pattern = "/items/[A-Za-z0-9_~.-]+/toggle"
    valid = '<form method="POST" action="/items/a-2/toggle">'
    assert action(valid, pattern) == "/items/a-2/toggle"
    for page in (
        "",
        valid + valid,
        valid.replace("POST", "GET"),
        valid.replace("a-2", ".."),
        valid.replace("/items", "//external/items"),
    ):
        with pytest.raises(AssertionError):
            action(page, pattern)


@pytest.mark.parametrize(
    "change",
    [
        {"name": "x(): pass"},
        {"observe": []},
        {"observe": [{"route": "GET /", "always": ["a"], "never": ["a"]}]},
        {"observe": [{"route": "GET /", "always": [""]}]},
        {"repeat": True},
        {"action": {"route": "POST /missing", "status": 303}},
        {"action": {"route": "GET /", "status": 200}},
        {"action": {"route": "POST /other", "status": 200, "location": "/"}},
        {"action": {"route": "POST /items/{id}/toggle", "status": 303}},
        {
            "action": {
                "route": "POST /items/{id}/toggle",
                "status": 303,
                "params": {"id": "../other"},
            }
        },
        {"setup": [{"route": "POST /items", "status": 303, "form": {"name": 42}}]},
        {
            "action": {
                "route": "POST /items/{id}/toggle",
                "from_form": "GET /missing",
                "status": 303,
            }
        },
        {"arbitrary": "code"},
    ],
)
def test_reject_invalid_cases(change):
    spec = contract()
    spec["behaviors"][0].update(change)
    with pytest.raises(ValueError):
        draft(spec)


def test_deterministic_static_binding_and_legacy(tmp_path):
    spec = contract()
    case = spec["behaviors"][0]
    case["action"].pop("from_form")
    case["action"]["params"] = {"id": "example"}
    case["repeat"] = 404
    source = draft(spec).acceptance_tests()
    assert "client.post('/items/example/toggle')" in source and "== 404" in source
    assert "HTMLParser" not in source
    spec["behaviors"].append(case)
    with pytest.raises(ValueError):
        draft(spec)
    del spec["behaviors"]
    graph = draft(spec)
    assert "behaviors" not in graph.report()
    with pytest.raises(ValueError):
        graph.acceptance_tests()

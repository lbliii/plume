"""Journey reports are potential paths, not simulated user sessions."""

import json
from pathlib import Path

from conftest import doc
from plume.cli import main

FORM = Path(__file__).parent / "form_app"


def run(capsys, *args, status=0):
    assert main([str(arg) for arg in args] + ["--json"]) == status
    return json.loads(capsys.readouterr().out)


def test_nested_inherited_navigation_and_shortest_path(examples, capsys):
    app = examples / "routes" / "dashboard"
    report = run(capsys, "journeys", app, "--to", "/settings/team")
    assert [report["actions"][i]["label"] for i in report["steps"]] == ["Settings", "Team"]
    assert report["pages"]["/settings/team"]["distance"] == 2
    assert report["pages"]["/settings/team"]["layouts"] == ["_layout.plume", "settings/_layout.plume"]
    assert run(capsys, "journeys", app, "--from", "/settings/team", "--to", "/")["steps"]
    assert run(capsys, "journeys", app, "--to", "/")["steps"] == []


def test_posts_are_actions_not_clickable_page_links(capsys):
    report = run(capsys, "journeys", FORM, "--sample", "/c/fern")
    posts = [a for a in report["actions"] if a["method"] == "POST" and a["source"] == "/"]
    assert [a["label"] for a in posts] == ["Send", "Archive"]
    assert all(a["status"] == "runtime" and a["declaration"] for a in posts)
    (reply,) = [a for a in report["actions"] if a["target"] == "/c/fern/send"]
    assert reply["replace"] == "log" and reply["declaration"]["name"] == "reply_send"
    assert "/c/fern" in report["unreached"]
    assert run(capsys, "journeys", FORM, "--sample", "/unknown", status=1)["error"]


def test_duplicates_external_exits_and_unreachable_cycles(capsys, tmp_path):
    for path, layout in {
        "": """<a href="/a">One</a><a href="/a">Two</a><a href="/z?q=1">Filter</a>
               <a href="https://example.org">Exit</a><button disabled>Hidden</button>
               <div hidden><a href="/z">Invisible</a></div><button aria-label="Client"></button>""",
        "a": '<a href="/">Back</a><a href="#here">Local</a>',
        "z": "<p>Orphan</p>",
    }.items():
        page = tmp_path / path / "page.plume"
        page.parent.mkdir(exist_ok=True)
        page.write_text(doc(layout=layout))
    (tmp_path / "actions.py").write_text('raise AssertionError("never import")')
    report = run(capsys, "journeys", tmp_path, "--to", "/z", status=1)
    assert report["steps"] is None and report["unreached"] == ["/z"]
    assert report["no_controls"] == ["/z"] and len(report["pages"]["/a"]["in"]) == 2
    assert [report["actions"][i]["label"] for i in report["external_exits"]] == ["Exit"]
    assert all(a["label"] not in {"Invisible", "Hidden"} for a in report["actions"])
    assert {report["actions"][i]["status"] for i in report["unresolved"]} == {"runtime", "query"}
    limited = run(capsys, "journeys", tmp_path, "--limit", "1")
    assert limited["omitted"] == 2 and limited["pages"]["/"]["distance"] == 0
    assert run(capsys, "journeys", tmp_path, "--limit", "0", status=1)["error"]


def test_describe_contracts_are_deterministic_and_omit_literal_data(capsys, tmp_path, examples):
    assert "keep" in run(capsys, "describe")["sections"]
    app = examples / "routes" / "gallery"
    contract = run(capsys, "describe", app)
    assert "stat" in contract["components"]
    assert contract == run(capsys, "describe", app)
    page = tmp_path / "page.plume"
    page.write_text(doc(data='[n]\ntype="str"\nvalue="private-value"', layout="{{ n }}"))
    report = run(capsys, "describe", page)
    assert "private-value" not in json.dumps(report)
    assert report["files"]["page.plume"]["data"]["n"]["type"] == "str"
    assert not run(capsys, "describe", tmp_path / "missing", status=1)["ok"]

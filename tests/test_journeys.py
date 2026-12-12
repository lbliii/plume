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


def test_batch_observes_one_snapshot_and_refreshes_on_next_call(tmp_path, monkeypatch):
    from plume.journeys import journeys
    from plume.routes import RouteTree

    root = tmp_path / "app"
    detail = root / "{slug}"
    detail.mkdir(parents=True)
    (root / "page.plume").write_text(doc(layout='<a href="/a">A</a>'))
    (detail / "page.plume").write_text(
        doc(
            data='[slug]\ntype="str"\ninput=true\n[item]\ntype="str"\nfile="all.json"\npick="slug"',
            layout='<a href="/">{{ item }}</a>',
        )
    )
    data = detail / "all.json"
    data.write_text('{"a":"One","b":"Two"}')
    tree = RouteTree.load(root)
    original = Path.read_text
    reads = []

    def count(path, *args, **kwargs):
        if path == data.resolve():
            reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", count)
    assert tree.check() == []
    assert len(reads) == 1
    assert len(journeys(tree)["pages"]) == 3
    assert len(reads) == 2
    data.write_text('{"a":"Edited"}')
    assert len(journeys(tree)["pages"]) == 2
    assert len(reads) == 3
    tree.build(tmp_path / "out")
    assert len(reads) == 4
    data.write_text('{"a":"Latest"}')
    assert "Latest" in tree.render("/a")


def test_join_preserves_multiplicity_and_partial_keys():
    from plume.routes import _join_params

    left = [{"site": "a"}, {"site": "b"}, {"site": "a"}]
    right = [{"site": "a", "slug": "one"}, {"site": "a", "slug": "two"}]
    assert _join_params(left, right) == right + right
    assert _join_params(left, [{"slug": "one"}]) == [dict(a, slug="one") for a in left]
    assert _join_params([], right) == []


def test_html_report_keeps_markup_inert(tmp_path, capsys):
    label = "&lt;/script&gt;&lt;b&gt;Label&lt;/b&gt;"
    (tmp_path / "page.plume").write_text(doc(layout=f'<a href="/">{label}</a>'))
    assert main(["journeys", str(tmp_path), "--html"]) == 0
    text = capsys.readouterr().out
    assert "</script><b>Label" not in text
    assert r"\u003c/script\u003e" in text
    assert "__PLUME_REPORT__" not in text


def test_click_budget_is_a_repeatable_contract(examples, capsys):
    args = ("journeys", examples / "routes" / "dashboard", "--to", "/settings/team", "--max-clicks")
    assert run(capsys, *args, 2)["clicks"] == 2
    over = run(capsys, *args, 1, status=1)
    assert over["exceeds_limit"] and over["clicks"] == 2 and not over["ok"]
    assert run(capsys, "journeys", args[1], "--to", "/", "--max-clicks", 0)["ok"]
    assert "error" in run(capsys, "journeys", args[1], "--max-clicks", 1, status=1)


def test_standalone_snapshot_and_runtime_routes(tmp_path, capsys):
    page = tmp_path / "profile.plume"
    page.write_text(doc(
        data='[items]\ntype="list[str]"\ninput=true',
        layout="""{% for item in items %}<a href="#/{{ item }}">{{ item }}</a>{% end %}
                  <a href="#details">More</a><form hx-get="/search"><input name="q"></form>""",
    ))
    fixture = tmp_path / "inputs.json"
    fixture.write_text('{"items":["feed", "messages"]}')
    report = run(capsys, "journeys", page, "--inputs", fixture)
    assert report["pages"]["/"]["page"] == page.name
    assert [(a["target"], a["status"]) for a in report["actions"]] == [
        ("#/feed", "runtime"), ("#/messages", "runtime"), ("#details", "anchor"),
        ("/search", "runtime"),
    ]
    assert run(capsys, "journeys", page, status=1)["render_failures"]
    assert "standalone" in run(capsys, "journeys", tmp_path, "--inputs", fixture, status=1)["error"]
    fixture.write_text("null")
    assert "JSON object" in run(capsys, "journeys", page, "--inputs", fixture, status=1)["error"]

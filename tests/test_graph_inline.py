"""Compact text preserves projected contract data and leaves full handoffs unchanged."""

import json
import pytest

from plume.cli import main
from plume.graph import draft
from plume._graph_inline import inline


def example():
    return dict(
        version=1,
        routes=[
            dict(
                route="GET /",
                file="home.py",
                template="a b.html",
                reads=["a.y", "b", "a.x"],
            ),
            dict(route="POST /jobs", file="jobs.py", writes=["a.y"]),
            dict(
                route="POST /jobs/{id}", file="jobs.py", reads=["a.x"], writes=["a.z"]
            ),
        ],
        behaviors=[
            dict(
                name="move",
                setup=[
                    dict(
                        route="POST /jobs",
                        status=303,
                        location="/",
                        form={"title": "Zoë\nok"},
                    )
                ],
                action=dict(
                    route="POST /jobs/{id}", status=303, from_form="GET /", location="/"
                ),
                observe=[
                    dict(
                        route="GET /",
                        before=["Open"],
                        after=["Done"],
                        always=["Title"],
                        never=["Other"],
                    )
                ],
                repeat="restore",
            )
        ],
    )


def test_scoped_contract():
    g = draft(example())
    plan = g.balance(
        2, frozen_tables=["a"], notes={"home.py": "layout", "jobs.py": "private note"}
    )
    home = next(p for p in plan["packets"] if "home.py" in p["files"])
    jobs = next(p for p in plan["packets"] if "jobs.py" in p["files"])
    text = inline(home)
    assert 'GET / -> "a b.html" reads a(x,y) b' in text
    assert (
        'before=["Open"] after=["Done"] always=["Title"] never=["Other"] form=POST /jobs/{id}'
        in text
    )
    assert "private note" not in text and "Zoë" not in text
    other = inline(jobs)
    assert 'setup POST /jobs {"title":"Zoë\\nok"} -> 303 /' in other
    assert "POST /jobs/{id} via GET / -> 303 /" in other
    assert 'POST "/jobs/{id}" reads a(x) writes a(z)' in other
    assert "Copy route paths verbatim" in other
    assert "Copy route paths verbatim" not in text
    assert "layout" not in other and "Other" not in other
    assert inline(home) == text


def test_cli(tmp_path, capsys):
    spec = example()
    case = spec["behaviors"][0]
    del case["action"]["from_form"]
    case["action"]["params"] = {"id": "7"}
    case["repeat"] = 409
    p = tmp_path / "draft.json"
    p.write_text(json.dumps(spec))
    base = ["graph", "--draft", str(p), "--agents", "2"]
    assert main([*base, "--inline"]) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]
    args = [*base, "--packet", "1"]
    assert main(args) == 0
    packet = json.loads(capsys.readouterr().out)["packet"]
    assert main([*args, "--inline"]) == 0
    text = capsys.readouterr().out
    assert inline(packet) == text
    assert "path=/jobs/7" in text and "repeat=409" in text
    assert main([*args, "--handoff"]) == 0
    assert "Your exclusive files:" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*args, "--handoff", "--inline"])

"""Whole-draft work assignment and scoped acceptance expectations."""

import json

import pytest

from plume.cli import main
from plume.graph import build, draft


def desk():
    return dict(
        version=1,
        routes=[
            dict(route="GET /", file="home.py", reads=["paper.left", "jobs.title"]),
            dict(
                route="GET /paper",
                file="paper.py",
                template="paper.html",
                reads=["paper.id"],
            ),
            dict(route="POST /paper/{id}", file="paper.py", writes=["paper.left"]),
            dict(route="POST /jobs", file="jobs.py", writes=["jobs.title"]),
        ],
        behaviors=[
            dict(
                name="use",
                action=dict(
                    route="POST /paper/{id}",
                    status=303,
                    from_form="GET /paper",
                    form={"fixture": "paper-only"},
                    location="/paper",
                ),
                observe=[
                    dict(route="GET /paper", after=["Used"]),
                    dict(route="GET /", before=["Visible"]),
                ],
                repeat=409,
            ),
            dict(
                name="invalid",
                action=dict(route="POST /jobs", form={"title": "job-only"}, status=422),
                observe=[dict(route="GET /", never=["Hidden"])],
            ),
        ],
    )


def test_balance_keeps_conflicts_unless_frozen_and_scopes_payloads():
    graph = draft(desk())
    original = graph.acceptance_tests()
    assert len(graph.balance(2)["packets"]) == 1
    profile = dict(
        costs={"home.py": 108, "paper.py": 34, "jobs.py": 35},
        frozen_tables=["paper", "jobs"],
        support={"home.py": ["db.py", "static/main.css"]},
        notes={"home.py": "home only"},
    )
    result = graph.balance(2, **profile)
    assert result["method"] == "exact"
    home, features = result["packets"]
    assert [home["cost"], features["cost"]] == [108, 69]
    assert home["files"] == ["db.py", "home.py", "static/main.css"]
    assert features["files"] == ["jobs.py", "paper.html", "paper.py"]
    assert len(home["routes"]) == 1 and len(features["routes"]) == 3
    assert "paper-only" not in json.dumps(home) and "job-only" not in json.dumps(home)
    assert "Visible" not in json.dumps(features) and "home only" not in json.dumps(
        features
    )
    case = next(c for c in features["behaviors"] if c["test"] == "test_use")
    assert case["observe"][0]["post_form"] == "POST /paper/{id}"
    assert case["repeat"] == 409 and case["action"]["form"] == {"fixture": "paper-only"}
    assert graph.acceptance_tests() == original
    spec = desk()
    spec["routes"].reverse()
    assert draft(spec).balance(2, **profile) == result


def test_transitive_shared_writer_file_owner_and_template_are_indivisible():
    graph = draft(
        dict(
            version=1,
            routes=[
                dict(route="POST /a", file="a", writes=["t.a"]),
                dict(route="POST /b", file="b", writes=["t.b"], owner="one"),
                dict(route="GET /c", file="c", owner="one", template="shared"),
                dict(route="GET /d", file="d", template="shared"),
                dict(route="GET /e", file="e"),
                dict(route="GET /f", file="f", reads=["t.a"]),
            ],
        )
    )
    result = graph.balance(6, frozen_tables=["t"], support={"e": ["a"]})
    assert result["groups"] == [list("abcde"), ["f"]]
    assert len(result["packets"]) == 2


def test_exact_split_beats_largest_first_and_fallback_covers_all():
    def make(n):
        return draft(
            dict(
                version=1,
                routes=[dict(route=f"GET /{i}", file=str(i)) for i in range(n)],
            )
        )

    weights = {str(i): v for i, v in enumerate((8, 7, 6, 5, 4))}
    assert [p["cost"] for p in make(5).balance(2, costs=weights)["packets"]] == [15, 15]
    result = make(17).balance(2)
    assert result["method"] == "largest_first"
    assert sorted(f for p in result["packets"] for f in p["files"]) == sorted(
        map(str, range(17))
    )


@pytest.mark.parametrize(
    "invalid",
    [
        {"costs": {}},
        {"costs": {"home.py": True, "jobs.py": 1, "paper.py": 2}},
        {"notes": {"oops": "x"}},
        {"notes": {"home.py": 3}},
        {"support": {"home.py": ["../unsafe"]}},
        {"frozen_tables": ["undeclared"]},
    ],
)
def test_invalid(invalid):
    with pytest.raises(ValueError):
        draft(desk()).balance(2, **invalid)


def test_cli(tmp_path, capsys):
    path = tmp_path / "draft.json"
    path.write_text(json.dumps(desk()))
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"frozen_tables": ["jobs", "paper"]}))
    base = ["graph", "--draft", str(path)]
    args = [*base, "--agents", "3", "--work-profile", str(profile)]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result["packets"]) == 3
    assert main([*args, "--packet", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["packet"] == result["packets"][0]
    for argv in (
        [*args, "--packet", "0"],
        [*args, "--packet", "4"],
        [*base, "--agents", "0"],
        [*base, "--packet", "1"],
        [*args, "--focus", "home.py"],
        ["graph", "--agents", "2"],
    ):
        assert main(argv) == 1
        assert not json.loads(capsys.readouterr().out)["ok"]
    with pytest.raises(ValueError):
        build(tmp_path).balance(2)

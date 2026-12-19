"""Feedback from verified, disjoint draft assignments."""

import json

import pytest

from plume.cli import main
from plume.graph import draft

SPEC = dict(
    version=1,
    routes=[
        dict(route="GET /", file="a.py", template="a.html", reads=["stock.count"]),
        dict(route="POST /stock", file="b.py", writes=["stock.count"]),
    ],
)
PROFILE = dict(
    frozen_tables=["stock"],
    support={"a.py": ["db.py", "fixture.py"]},
    independent={"db.py": "Own connect()", "fixture.py": "Use temporary DB"},
)


def observation():
    return dict(
        id="run1",
        verified=True,
        workers=[
            dict(
                elapsed_ms=100,
                bytes={"a.py": 50, "a.html": 30, "db.py": 15, "fixture.py": 5},
            ),
            dict(elapsed_ms=60, bytes={"b.py": 60}),
        ],
    )


def test_learn_and_feed_back():
    g = draft(SPEC)
    cold = g.balance(2, **PROFILE)
    assert cold["packets"][0]["notes"] == ["Own connect()", "Use temporary DB"]
    history = g.record_build(2, observation(), **PROFILE)
    assert "Own connect()" not in json.dumps(history)
    plan = g.balance(2, history=history, **PROFILE)
    a, b = plan["packets"]
    assert a["files"] == ["a.html", "a.py"] and not a["notes"]
    assert b["files"] == ["b.py", "db.py", "fixture.py"] and len(b["notes"]) == 2
    assert a["cost"] == b["cost"] == 80
    assert plan["cost_basis"] == "history_ms"
    new = dict(
        id="run2",
        verified=True,
        workers=[
            dict(elapsed_ms=140, bytes={"b.py": 120, "db.py": 15, "fixture.py": 5}),
            dict(elapsed_ms=80, bytes={"a.py": 50, "a.html": 30}),
        ],
    )
    updated = g.record_build(2, new, history=history, **PROFILE)
    assert len(history["samples"]) == 1
    next_plan = g.balance(2, history=updated, **PROFILE)
    assert next_plan["costs"]["b.py"] == 90
    assert max(p["cost"] for p in next_plan["packets"]) == 95
    assert g.balance(2, **PROFILE) == cold
    # Without an explicit move policy, all support files stay attached.
    assert g.balance(2, history=history, support=PROFILE["support"])["groups"] == [
        ["a.py", "b.py"]
    ]


def test_reject_partial_or_mismatched_feedback():
    g = draft(SPEC)

    def record(data):
        return g.record_build(2, data, **PROFILE)

    valid = observation()
    history = record(valid)
    for key, value in (
        ("verified", False),
        ("workers", []),
        ("workers", valid["workers"] * 2),
        ("id", ""),
    ):
        with pytest.raises(ValueError):
            record({**valid, key: value})
    for bad in (True, 0, -1, 2.5):
        data = observation()
        data["workers"][0]["elapsed_ms"] = bad
        with pytest.raises(ValueError):
            record(data)
    for path in ("a.py", "a.html", "missing"):
        with pytest.raises(ValueError):
            g.balance(2, support=PROFILE["support"], independent={path: "unsafe"})
    with pytest.raises(ValueError):
        g.balance(
            2,
            support={"a.py": ["shared"], "b.py": ["shared"]},
            independent={"shared": "x"},
        )
    with pytest.raises(ValueError):
        g.record_build(2, valid, history=history, **PROFILE)
    with pytest.raises(ValueError):
        g.balance(2, history=history)
    different = draft(
        dict(
            version=1,
            routes=[{**SPEC["routes"][0], "route": "GET /other"}, SPEC["routes"][1]],
        )
    )
    with pytest.raises(ValueError):
        different.balance(2, history=history, **PROFILE)


def test_history_window_and_zero_byte_files():
    g = draft(SPEC)
    history = None
    for i in range(12):
        build = observation()
        build["id"] = str(i)
        build["workers"][0]["bytes"]["db.py"] = 0
        history = g.record_build(
            2,
            build,
            history=history,
            support=PROFILE["support"],
            frozen_tables=["stock"],
        )
    assert [row["id"] for row in history["samples"]] == list(map(str, range(4, 12)))
    assert history["samples"][0]["weights"]["db.py"] >= 1


def test_cli(tmp_path, capsys):
    for name, data in (("draft", SPEC), ("profile", PROFILE), ("build", observation())):
        (tmp_path / name).write_text(json.dumps(data))
    base = [
        "graph",
        "--draft",
        str(tmp_path / "draft"),
        "--agents",
        "2",
        "--work-profile",
        str(tmp_path / "profile"),
    ]
    assert main([*base, "--record-build", str(tmp_path / "build")]) == 0
    path = tmp_path / "history"
    path.write_text(capsys.readouterr().out)
    assert main([*base, "--build-history", str(path), "--packet", "2"]) == 0
    packet = json.loads(capsys.readouterr().out)["packet"]
    assert packet["files"] == ["b.py", "db.py", "fixture.py"]
    assert (
        main([*base, "--build-history", str(path), "--packet", "2", "--handoff"]) == 0
    )
    brief = capsys.readouterr().out
    assert "Own connect()" in brief and "POST /stock" in brief and "a.py" not in brief
    assert main([*base, "--handoff"]) == 1
    path.write_text("null")
    assert main([*base, "--build-history", str(path)]) == 1


def test_moved_support_preserves_calling_convention_on_both_sides():
    graph = draft(SPEC)
    interface = "Use with connect() as db. The provider closes it."
    profile = {
        **PROFILE,
        "independent": {
            **PROFILE["independent"],
            "db.py": {"note": "Build storage", "interface": interface},
        },
    }
    cold = graph.balance(2, **profile)
    assert cold["packets"][0]["notes"].count(interface) == 1
    assert interface not in cold["packets"][1]["notes"]
    history = graph.record_build(2, observation(), **profile)
    a, b = graph.balance(2, history=history, **profile)["packets"]
    assert "Build storage" not in a["notes"] and "Build storage" in b["notes"]
    assert a["notes"].count(interface) == b["notes"].count(interface) == 1
    with pytest.raises(ValueError):
        graph.balance(
            2,
            support=PROFILE["support"],
            independent={"db.py": {"note": "x", "interface": ""}},
        )

"""Exercise decisions independently of timers, agent services and the network."""

import json
import pytest

import graph_evolve as loop
from graph_evolve_probe import detached


def samples(a, b, export=5):
    return {
        "one": {"build": a, "snapshot": export},
        "two": {"build": b, "snapshot": export},
    }


def test_both_speed_and_repeatability_required():
    before = samples(50, 50)
    good = samples(40, 50)
    gains = [(before, good)] * 6
    assert not loop.compare(gains, "build")[1]
    assert loop.compare(gains, "snapshot")[1]
    assert loop.compare([(before, samples(48, 49))] * 6, "build")[1]
    assert loop.compare(gains[:4] + [(before, before)] * 2, "build")[1]
    # A large win elsewhere cannot conceal a repeatable per-app or second-metric loss.
    assert (
        "build/two slowed down"
        in loop.compare([(before, samples(10, 65))] * 6, "build")[1]
    )
    assert (
        "snapshot/corpus slowed down"
        in loop.compare([(before, samples(30, 50, 6))] * 6, "build")[1]
    )


def test_scope_excludes_tests_and_links(tmp_path):
    (tmp_path / "snapshot.py").write_text("value=1\n")
    assert list(loop.proposal(tmp_path, "snapshot")) == ["snapshot.py"]
    with pytest.raises(loop.Reject):
        loop.proposal(tmp_path, "build")
    (tmp_path / "test_snapshot.py").write_text("assert True\n")
    with pytest.raises(loop.Reject):
        loop.proposal(tmp_path, "snapshot")
    sub = tmp_path / "other"
    sub.mkdir()
    (sub / "snapshot.py").symlink_to(tmp_path / "snapshot.py")
    with pytest.raises(loop.Reject):
        loop.proposal(sub, "snapshot")


def test_detachment_rejects_nested_alias():
    class Broken:
        nested = []

        def snapshot(self):
            return {"nested": self.nested}

    bad = Broken()
    assert not detached(bad, bad.snapshot())


def test_changed_evidence_rejected_before_timing(monkeypatch):
    monkeypatch.setattr(loop, "probe", lambda *a: {"app": {"signature": "changed"}})
    with pytest.raises(loop.Reject, match="changed"):
        loop.race(None, None, None, "snapshot", {}, {"app": "old"})


def test_empty_or_skipped_suite_cannot_qualify(tmp_path, monkeypatch):
    def fake(*args, **kw):
        return json.dumps({"median_build_ms": 2, "median_query_us": 1})

    monkeypatch.setattr(loop, "run", fake)
    path = tmp_path / "suite.xml"
    for text in (
        "<testsuite/>",
        "<testsuite><testcase><skipped/></testcase></testsuite>",
    ):
        path.write_text(text)
        with pytest.raises(loop.Reject):
            loop.fixed_checks(tmp_path, path)


def test_retention_is_cumulative_and_failed_run_publishes_nothing(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    def extract(repo, revision, dest):
        source = dest / "src/plume"
        source.mkdir(parents=True)
        for paths in loop.SCOPES.values():
            for path in paths:
                (source / path).write_text("base = True\n")

    def validation(tree, xml):
        return {
            "tests": ["stable"],
            "examples": {"totals": {} if tree.name != "proposal-0" else {"changed": 1}},
        }

    monkeypatch.setattr(loop, "extract", extract)
    monkeypatch.setattr(loop, "prepare", lambda *_: {})
    monkeypatch.setattr(
        loop,
        "probe",
        lambda *args: {"snapshot": {"hotspots": []}} if "profile" in args else {},
    )
    monkeypatch.setattr(loop, "fixed_checks", validation)
    monkeypatch.setattr(loop, "race", lambda *args: None)
    candidates = []
    for n, (metric, filename) in enumerate(
        [
            ("snapshot", "snapshot.py"),
            ("build", "_graph_python.py"),
            ("snapshot", "snapshot.py"),
        ]
    ):
        path = tmp_path / str(n)
        path.mkdir()
        (path / filename).write_text(f"proposal = {n}\n")
        candidates.append((metric, path))
    for count in (1, 3):
        output = tmp_path / f"run-{count}"
        output.mkdir()
        args = SimpleNamespace(
            profile=False, candidate=candidates[:count], output=output
        )
        report = {"base": "baseline", "candidates": []}
        loop.evaluate(args, output / "work", report)
        assert report["candidates"][0]["decision"] == "reject"
        result = output / "accepted.patch"
        if count == 1:
            assert not result.exists()
        else:
            text = result.read_text()
            assert "proposal = 0" not in text
            assert "proposal = 1" in text and "proposal = 2" in text
            assert report["complete"]
            assert [b["target"] for b in report["candidates"][-1]["next_briefs"]] == [
                "build",
                "snapshot",
            ]


def test_published_timing_decisions_replay():
    path = loop.ROOT / "docs/experiments/self-improvement.json"
    results = json.loads(path.read_text())
    timed = [row for row in results["trials"] if "pairs" in row]
    assert timed
    for trial in timed:
        assert len(trial["pairs"]) == loop.ROUNDS
        _, reasons = loop.compare(trial["pairs"], trial["target"])
        assert reasons == trial["reasons"]
        assert trial["decision"] == ("reject" if reasons else "retain")

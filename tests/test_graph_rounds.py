"""Offline tests of feedback, proposal scope, approval, and stopping decisions."""

import subprocess
import sys
from threading import Barrier

import pytest

import graph_evolve as gate
import graph_rounds as rounds


def campaign(tmp_path, limit=5):
    return rounds.Campaign(tmp_path, gate.SCOPES, ("fake", "fake"), limit, True)


def setup_tree(tmp_path):
    root = tmp_path / "tree"
    source = root / "src/plume"
    source.mkdir(parents=True)
    for names in gate.SCOPES.values():
        for name in names:
            (source / name).write_text("x = 0\n")
    return root


def answer(task):
    name = next(iter(task["source"]))
    return dict(
        hypothesis="use a smaller index",
        edits=[dict(file=name, old=task["source"][name], new=f"x = {task['round']}\n")],
    )


def test_agent_executable_reads_json_from_an_independent_directory(tmp_path):
    task = {"target": "snapshot"}
    script = tmp_path / "worker"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "print(json.dumps(dict(hypothesis=json.load(sys.stdin)['target'], edits=[])))\n"
    )
    script.chmod(0o700)
    result, usage = rounds.dispatch(("external", str(script)), tmp_path / "job", task)
    assert result == {"hypothesis": "snapshot", "edits": []}
    assert usage == {}


def test_parallel_dispatch_follows_winner_and_loser_then_stops(tmp_path, monkeypatch):
    root = setup_tree(tmp_path)
    profile = dict(build="start", snapshot="start")
    report = dict(profile=profile, candidates=[])
    sync = Barrier(2)

    def dispatch(cmd, folder, task):
        sync.wait(timeout=5)  # serial dispatch must fail
        n = task["round"]
        t = task["target"]
        assert len(task["history"]) == n - 1
        assert set(task["source"]) == set(gate.SCOPES[t])
        if n == 2:
            assert task["profile"] == "new"
            last = task["history"][-1]
            assert last["build"] == {"gain_pct": 7, "wins": 6}
            if t == "build":
                assert last["decision"] == "retain"
                assert "x = 1" in task["source"]["_graph_project.py"]
                assert "winner" in task["strategy"]
            else:
                assert last["decision"] == "reject"
                assert "x = 0" in task["source"]["snapshot.py"]
                assert "Change approach" in task["strategy"]
        return answer(task), {}

    def compete(target, folder, record):
        report["candidates"].append(record)
        record["metrics"] = {"build/corpus": dict(gain_pct=7, wins=6)}
        if target == "build" and record["round"] == 1:
            record.update(
                decision="retain",
                timing_passed=True,
                profile=dict(build="new", snapshot="new"),
            )
            for path in folder.iterdir():
                (root / "src/plume" / path.name).write_text(path.read_text())

    monkeypatch.setattr(rounds, "dispatch", dispatch)
    campaign(tmp_path).run(report, lambda: root, compete)
    assert report["campaign"]["stop"] == "plateau"
    assert [r["flat"] for r in report["campaign"]["rounds"]] == [0, 1, 2]


def test_incomplete_evidence_does_not_count_as_plateau(tmp_path, monkeypatch):
    root = setup_tree(tmp_path)
    report = dict(profile=dict.fromkeys(gate.SCOPES, {}), candidates=[])

    def dispatch(cmd, folder, task):
        if task["target"] == "build":
            raise subprocess.TimeoutExpired("agent", 1)
        return answer(task), {}

    def compete(target, folder, record):
        record.update(metrics={}, timing_passed=True, reason="Failed suite")
        report["candidates"].append(record)

    monkeypatch.setattr(rounds, "dispatch", dispatch)
    campaign(tmp_path, 2).run(report, lambda: root, compete)
    assert report["campaign"]["stop"] == "budget"
    assert all(r["flat"] == 0 for r in report["campaign"]["rounds"])
    assert "private" not in str(rounds.feedback(dict(reason="Worker failed: /private")))


def test_no_agents_is_an_error(tmp_path, monkeypatch):
    root = setup_tree(tmp_path)
    report = dict(profile=dict.fromkeys(gate.SCOPES, {}), candidates=[])

    def broken(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(rounds, "dispatch", broken)
    with pytest.raises(RuntimeError, match="No agents"):
        campaign(tmp_path).run(report, lambda: root, None)


@pytest.mark.parametrize(
    "name,old", [("../bad", "x"), ("a", "x"), ("a", "z"), ("a", "")]
)
def test_edits_cannot_escape_or_match_ambiguously(tmp_path, name, old):
    with pytest.raises(ValueError):
        rounds.materialize(
            tmp_path / "out", {"a": "x x"}, [dict(file=name, old=old, new="y")]
        )
    assert not (tmp_path / "bad").exists()


def test_review_requires_the_exact_digest(tmp_path, monkeypatch):
    runner = campaign(tmp_path)
    runner.trust = False
    decision = tmp_path / "change.review"
    record = dict(name="change", sha256="correct")
    decision.write_text("stale")
    monkeypatch.setattr(rounds, "sleep", lambda _: decision.write_text("reject"))
    with pytest.raises(ValueError, match="declined"):
        runner.review(record, "diff")
    decision.write_text("correct")
    runner.review(record, "diff")
    assert (tmp_path / "change.diff").read_text() == "diff"


@pytest.mark.parametrize("confirm", [True, False])
def test_later_winner_and_initial_baseline_confirmation(tmp_path, monkeypatch, confirm):
    from types import SimpleNamespace

    def extract(repo, revision, dest):
        import shutil

        shutil.copytree(setup_tree(tmp_path), dest)

    profile = dict(build={"hotspots": []}, snapshot={"hotspots": []})

    def probe(tree, inputs, mode="sample"):
        return profile if mode == "profile" else {}

    def fixed_checks(tree, xml):
        return dict(examples={"totals": {}}, tests=["stable"])

    comparisons = []

    def race(base, challenger, inputs, target, row, expected):
        comparisons.append(
            tuple(
                (t / "src/plume/_graph_project.py").read_text().strip()
                for t in (base, challenger)
            )
        )
        row["metrics"] = {}
        if len(comparisons) == 3 and not confirm:
            raise gate.Reject("compound regression")

    def only_build(cmd, folder, task):
        return answer(task), {}

    for name, fn in (
        ("extract", extract),
        ("probe", probe),
        ("fixed_checks", fixed_checks),
        ("race", race),
        ("prepare", lambda *_: {}),
    ):
        monkeypatch.setattr(gate, name, fn)
    monkeypatch.setattr(rounds, "dispatch", only_build)

    output = tmp_path / "out"
    output.mkdir()
    runner = rounds.Campaign(
        output, {"build": gate.SCOPES["build"]}, ("stub", "stub"), 2, True
    )
    report = dict(base="ref", candidates=[], complete=False)
    args = SimpleNamespace(profile=False, output=output)
    patch = output / "accepted.patch"
    if confirm:
        gate.evaluate(args, tmp_path / "work", report, runner)
        assert report["complete"]
        assert "+x = 2" in patch.read_text()
        assert "x = 1" not in patch.read_text()
    else:
        gate.evaluate(args, tmp_path / "work", report, runner)
        assert report["complete"] and not patch.exists()
        assert report["confirmation"]["decision"] == "reject"
        assert report["confirmation"]["reason"] == "compound regression"
    assert comparisons == [("x = 0", "x = 1"), ("x = 1", "x = 2"), ("x = 0", "x = 2")]


def test_matched_pairs_veto_and_feedback(tmp_path, monkeypatch):
    import json

    old = tmp_path / "old"
    new = tmp_path / "new"
    scores = {"self": [[100, 99]] * 24}
    monkeypatch.setattr(gate, "run", lambda *args: json.dumps(scores))
    row = dict(metrics={}, timing_passed=True)
    with pytest.raises(gate.Reject, match="identical graphs"):
        gate.confirm_snapshot(old, new, tmp_path, row, {"self": {}})
    assert not row["timing_passed"]
    assert rounds.feedback(row)["matched_snapshot"] == dict(gain_pct=1, wins=24)
    with pytest.raises(gate.Reject, match="Incomplete"):
        gate.matched_stats({"one": [[1, 0.5]]})
    assert gate.matched_stats({"one": [[10, 8]] * 19 + [[10, 10]] * 5})[1]
    assert not gate.matched_stats({"one": [[10, 8]] * 20 + [[10, 10]] * 4})[1]
    assert gate.matched_stats({"one": [[100, 20]] * 24, "two": [[10, 12]] * 24})[1]


def test_matched_probe_alternates_and_checks_each_export(monkeypatch):
    import graph_snapshot_pair as matched

    monkeypatch.setattr(matched, "PAIRS", 2)
    monkeypatch.setattr(matched.gc, "collect", lambda: None)
    calls = []

    def op(name):
        def run(graph):
            calls.append(name)
            return {}

        return run

    expected = matched.fingerprint({})
    matched.measure(None, op("a"), op("b"), expected)
    assert "".join(calls) == "ababba"
    with pytest.raises(ValueError, match="changed"):
        matched.measure(None, op("a"), lambda _: {"bad": 1}, expected)


def test_replay_campaign_and_snapshot_controls():
    import json

    data = json.loads((gate.ROOT / "docs/experiments/rounds.json").read_text())
    for trial in [*data["attempts"], data["confirmation"], data["control"]]:
        if trial["decision"] == "abstain":
            assert "pairs" not in trial
            continue
        assert len(trial["pairs"]) == gate.ROUNDS
        _, errors = gate.compare(trial["pairs"], trial["target"])
        assert trial["decision"] == ("reject" if errors else "retain")
    assert data["confirmation"]["decision"] == "reject"
    _, reasons = gate.compare(data["control"]["pairs"], "snapshot")
    assert reasons == ["build/corpus slowed down"]
    assert not gate.matched_stats(data["control"]["matched"])[1]
    for sample in [data["first_diagnostic"], *(r["samples"] for r in data["matched"])]:
        assert gate.matched_stats(sample)[1]


def test_codex_dispatch_uses_read_only_session_and_exact_usage(tmp_path, monkeypatch):
    import json

    def execute(argv, cwd, input, **kwargs):
        assert argv[argv.index("--sandbox") + 1] == "read-only"
        assert "--ephemeral" in argv and "--ignore-user-config" in argv
        assert json.loads(input) == {"target": "build"}
        (cwd / "answer.json").write_text('{"hypothesis":"idea","edits":[]}')
        event = dict(type="turn.completed", usage={"input_tokens": 19})
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(event))

    monkeypatch.setattr(subprocess, "run", execute)
    result, usage = rounds.dispatch(
        ("codex", "codex"), tmp_path / "codex", {"target": "build"}
    )
    assert usage["input_tokens"] == 19
    assert result["hypothesis"] == "idea"

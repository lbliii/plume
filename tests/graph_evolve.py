"""Bounded improvement of Plume's graph. Run only with reviewed, trusted local code.

Run from a Plume checkout. Races execute Python in disposable copies of the pinned
commit, not a sandbox. Proposals are directories containing replacement files.
No agent credentials, network operations or edits to the checkout are required.
"""

import argparse
from difflib import unified_diff
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).with_name("graph_evolve_probe.py")
SCOPES = {
    "build": ("_graph_project.py", "_graph_python.py"),
    "snapshot": ("snapshot.py",),
}
ROUNDS = 6


class Reject(Exception):
    """A failed gate can never promote a proposal."""


def compare(pairs, target):
    """Paired percentage changes, using the sum across one fixed corpus."""
    stats = {}
    reasons = []
    for metric in ("build", "snapshot"):
        for case in ("corpus", *pairs[0][0]):

            def value(dataset):
                if case == "corpus":
                    return sum(r[metric] for r in dataset.values())
                return dataset[case][metric]

            observations = [(value(a), value(b)) for a, b in pairs]
            gains = [100 * (1 - y / x) for x, y in observations]
            change = median(gains)
            wins = sum(g > 0 for g in gains)
            stats[f"{metric}/{case}"] = dict(
                before_ms=round(median(x for x, _ in observations), 3),
                after_ms=round(median(y for _, y in observations), 3),
                gain_pct=round(change, 2),
                wins=wins,
            )
            if case == "corpus" and metric == target and (change < 5 or wins < 5):
                reasons.append(f"{metric} lacks a repeatable 5% gain")
            # Per-input noise is larger than aggregate noise. Reject material
            # slowdowns even when a faster app masks them in the sum.
            tolerance = 5 if case == "corpus" else 10
            if change < -tolerance and sum(g < 0 for g in gains) >= 5:
                reasons.append(f"{metric}/{case} slowed down")
    return stats, reasons


def proposal(folder, target):
    if folder.is_symlink() or not folder.is_dir():
        raise Reject("Expected a regular directory")
    files = {}
    for file in sorted(folder.iterdir()):
        if (
            file.name not in SCOPES[target]
            or file.is_symlink()
            or not file.is_file()
            or file.stat().st_size > 256_000
        ):
            raise Reject("Out-of-scope proposal file")
        source = file.read_text(encoding="utf-8")
        if not source.endswith("\n"):
            raise Reject("Source must end in a newline")
        compile(source, file.name, "exec")
        files[file.name] = source
    if not files:
        raise Reject("Empty proposal")
    return files


def patch(base, tree):
    parts = []
    for scope in SCOPES.values():
        for name in scope:
            rel = "src/plume/" + name
            before = (base / rel).read_text().splitlines(keepends=True)
            after = (tree / rel).read_text().splitlines(keepends=True)
            parts.extend(
                unified_diff(before, after, fromfile="a/" + rel, tofile="b/" + rel)
            )
    return "".join(parts)


def git(folder, *args):
    return subprocess.check_output(["git", "-C", folder, *args])


def extract(repo, commit, dest):
    with tarfile.open(
        fileobj=io.BytesIO(git(repo, "archive", "--format=tar", commit))
    ) as tar:
        tar.extractall(dest, filter="data")


def prepare(args, inputs):
    from graph_downstream import APPS, snapshot
    from graph_saas_reference import pin

    if git(args.starter, "rev-parse", "HEAD").decode().strip() != pin:
        raise Reject("Wrong starter revision")
    extract(args.starter, pin, inputs / "starter")
    return {
        name: snapshot(getattr(args, name).resolve(), prefixes, inputs / name)
        for name, prefixes in APPS.items()
    }


def run(tree, *args, timeout=180):
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "TMPDIR",
            "LANG",
            "PLUME_TYPESCRIPT",
            "PLAYWRIGHT_BROWSERS_PATH",
            "SystemRoot",
        )
        if k in os.environ
    }
    paths = [str(tree / "src")]
    if desktop := os.environ.get("PLUME_TEST_DESKTOP"):
        paths.append(str(Path(desktop).resolve(strict=True)))
    env.update(
        PYTHONPATH=os.pathsep.join(paths),
        PYTHON_GIL="0",
        PYTHONHASHSEED="0",
        PYTHONDONTWRITEBYTECODE="1",
    )
    job = subprocess.run(
        [sys.executable, *args],
        cwd=tree,
        env=env,
        timeout=timeout,
        capture_output=True,
        text=True,
    )
    if job.returncode:
        print((job.stdout + job.stderr)[-1500:], file=sys.stderr)
        detail = Path(args[0]).name
        if args[0] == PROBE and job.stderr.strip():
            detail = job.stderr.strip().splitlines()[-1][:240]
        raise Reject("Worker failed: " + detail)
    return job.stdout


def probe(tree, inputs, mode="sample"):
    return json.loads(run(tree, PROBE, inputs, mode))


def fixed_checks(tree, xml):
    examples = json.loads(run(tree, "tests/graph_benchmark.py"))
    # Keep focus, change coverage, context sizes and render probes. Timings
    # from these single examples do not vote in the paired comparison.
    for key in ("median_build_ms", "median_query_us"):
        examples.pop(key)
    run(tree, "-m", "pytest", "-q", "-x", "--tb=short", "--junitxml", xml, timeout=900)
    cases = []
    for case in ElementTree.parse(xml).iter("testcase"):
        if any(case.find(k) is not None for k in ("skipped", "failure", "error")):
            raise Reject(
                f"Incomplete test suite at {case.get('classname')}.{case.get('name')}"
            )
        cases.append((case.get("classname"), case.get("name")))
    if not cases:
        raise Reject("Empty test suite")
    return dict(examples=examples, tests=sorted(cases))


def signature(samples):
    return {k: v["signature"] for k, v in samples.items()}


def race(tree, challenger, inputs, target, record, expected):
    # Warm both paths before starting the paired comparisons.
    if signature(probe(challenger, inputs)) != expected:
        raise Reject("Graph report or snapshot changed")
    pairs = []
    for i in range(ROUNDS):
        pair = [tree, challenger]
        if i % 2:
            pair.reverse()
        results = [probe(t, inputs) for t in pair]
        if any(signature(r) != expected for r in results):
            raise Reject("Graph report or snapshot changed")
        if i % 2:
            results.reverse()
        pairs.append(results)
        print(f"  paired sample {i + 1}/{ROUNDS}", flush=True)
    record["samples"] = [
        [{k: {m: v[m] for m in SCOPES} for k, v in data.items()} for data in pair]
        for pair in pairs
    ]
    record["metrics"], reasons = compare(pairs, target)
    if reasons:
        raise Reject(", ".join(reasons))


def matched_stats(samples):
    """Apply the same thresholds over 24 interleaved calls per side."""
    errors = []
    scores = {}
    for key in ("corpus", *samples):
        values = (
            [
                (sum(row[0] for row in group), sum(row[1] for row in group))
                for group in zip(*samples.values(), strict=True)
            ]
            if key == "corpus"
            else samples[key]
        )
        if len(values) != 24:
            raise Reject("Incomplete matched pairs")
        gains = [100 * (1 - after / before) for before, after in values]
        gain = median(gains)
        wins = sum(x > 0 for x in gains)
        scores[key] = dict(gain_pct=round(gain, 2), wins=wins)
        if key == "corpus" and (gain < 5 or wins < 20):
            errors.append("Snapshot gain not confirmed on identical graphs")
        if gain < -10 and sum(x < 0 for x in gains) >= 20:
            errors.append(f"Matched snapshot/{key} slowed down")
    return scores, errors


def confirm_snapshot(tree, challenger, inputs, record, expected):
    reference = challenger.parent / "reference.json"
    reference.write_text(json.dumps(expected, sort_keys=True))
    data = json.loads(
        run(
            challenger,
            PROBE.with_name("graph_snapshot_pair.py"),
            inputs,
            tree / "src/plume/snapshot.py",
            reference,
        )
    )
    if not data or data.keys() != expected.keys():
        raise Reject("Incomplete matched applications")
    record["matched_samples"] = data
    record["matched_metrics"], errors = matched_stats(data)
    if errors:
        record["timing_passed"] = False
        raise Reject(", ".join(errors))


def briefs(profile):
    for target, files in SCOPES.items():
        sites = (
            profile.get("walks", [])
            if target == "build"
            else profile[target]["hotspots"]
        )
        yield dict(
            target=target,
            files=list(files),
            evidence=sites[:5],
            objective="Reduce repeated work without changing graph reports, snapshot contents or isolation. Return only reviewed replacements for the listed files.",
        )


def evaluate(args, folder, report, agent=None):
    inputs = folder / "inputs"
    base = folder / "base"
    extract(ROOT, report["base"], base)
    inputs.mkdir()
    shutil.copytree(base, inputs / "self")
    profile = probe(base, inputs, "profile")
    report.update(profile=profile, briefs=list(briefs(profile)))
    if args.profile:
        print(json.dumps(report["briefs"], indent=2))
        report["complete"] = True
        return
    report["sources"] = prepare(args, inputs)
    expected = signature(probe(base, inputs))
    report["reference"] = expected
    print("Checking frozen baseline", flush=True)
    save(args.output, report)
    checks = fixed_checks(base, folder / "base.xml")
    report["example_totals"] = checks["examples"]["totals"]
    report["suite"] = sha256(json.dumps(checks["tests"]).encode()).hexdigest()
    selected = base
    accepted = set()
    tried = set()

    def compete(target, path, record):
        nonlocal selected
        i = len(report["candidates"])
        print("Evaluating", record["name"], target, flush=True)
        report["candidates"].append(record)
        try:
            if target in accepted and not agent:
                raise Reject("Scope already improved in this round")
            changes = proposal(Path(path), target)
            challenger = folder / f"proposal-{i}"
            shutil.copytree(inputs / "self", challenger)
            # Reapply only accepted sources; don't inherit caches from other trials.
            for scope in accepted:
                for name in SCOPES[scope]:
                    shutil.copyfile(
                        selected / "src/plume" / name, challenger / "src/plume" / name
                    )
            for name, source in changes.items():
                (challenger / "src/plume" / name).write_text(source)
            change = patch(selected, challenger)
            if not change:
                raise Reject("No change")
            record["sha256"] = sha256(change.encode()).hexdigest()
            if record["sha256"] in tried:
                raise Reject("Repeated change")
            tried.add(record["sha256"])
            if agent:
                agent.review(record, change)
            race(selected, challenger, inputs, target, record, expected)
            record["timing_passed"] = True
            if agent and target == "snapshot":
                confirm_snapshot(selected, challenger, inputs, record, expected)
            print("  checking rendered examples and test suite", flush=True)
            if fixed_checks(challenger, folder / f"{i}.xml") != checks:
                raise Reject("Changed example measurements or test inventory")
            if patch(selected, challenger) != change:
                raise Reject("Proposal changed during checks")
            record["profile"] = probe(challenger, inputs, "profile")
            record["next_briefs"] = list(briefs(record["profile"]))
            selected = challenger
            accepted.add(target)
            record["decision"] = "retain"
        except (Reject, subprocess.TimeoutExpired, SyntaxError, ValueError) as error:
            record["reason"] = str(error)
        print(record["decision"], record.get("reason", ""), flush=True)
        save(args.output, report)

    if agent:
        agent.run(report, lambda: selected, compete)
    else:
        for target, path in args.candidate:
            record = dict(name=Path(path).name, target=target, decision="reject")
            compete(target, path, record)
    if selected != base:
        if agent:
            # Small collateral slowdowns can compound across rounds.
            print(
                "Confirming cumulative gains against the original baseline", flush=True
            )
            final = report["confirmation"] = {}
            targets = sorted(accepted)
            try:
                race(base, selected, inputs, targets[0], final, expected)
                for target in targets[1:]:
                    _, reasons = compare(final["samples"], target)
                    if reasons:
                        raise Reject(", ".join(reasons))
            except Reject as error:
                if "metrics" not in final:
                    raise
                final.update(decision="reject", reason=str(error))
                print("Withholding patch:", error, flush=True)
                report["complete"] = True
                return
            final["decision"] = "retain"
        bundle = patch(base, selected)
        report["patch_sha256"] = sha256(bundle.encode()).hexdigest()
        (args.output / "accepted.patch").write_text(bundle)
    report["complete"] = True


def save(out, report):
    temp = out / "report.tmp"
    temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    temp.replace(out / "report.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New directory outside the source tree",
    )
    parser.add_argument(
        "--profile",
        action="store_true",
        help="Only analyze Plume and generate agent briefs",
    )
    for app in ("sunwell", "elbysodic", "furatena", "starter"):
        parser.add_argument("--" + app, type=Path)
    parser.add_argument(
        "--candidate", nargs=2, action="append", metavar=("METRIC", "DIRECTORY")
    )
    from graph_rounds import Campaign

    Campaign.options(parser)
    args = parser.parse_args()
    agent = Campaign.create(args, parser, SCOPES)
    if sys.flags.optimize or sys.version_info[:2] != (3, 14) or sys._is_gil_enabled():
        parser.error("Use unoptimized free-threaded Python 3.14 with the GIL disabled")
    if not args.profile and (
        not (args.candidate or agent)
        or not all((args.sunwell, args.elbysodic, args.furatena, args.starter))
    ):
        parser.error("Provide the four corpus paths and reviewed candidates or --agent")
    if any(metric not in SCOPES for metric, _ in args.candidate or ()):
        parser.error("Metrics are build or snapshot")
    if args.output.resolve().is_relative_to(ROOT):
        parser.error("Choose an output path outside the checkout")
    args.output.mkdir(parents=True)
    report = dict(
        base=git(ROOT, "rev-parse", "HEAD").decode().strip(),
        python=sys.version.split()[0],
        gil=sys._is_gil_enabled(),
        candidates=[],
        complete=False,
    )
    try:
        with TemporaryDirectory() as tmp:
            evaluate(args, Path(tmp).resolve(), report, agent)
    except (Reject, subprocess.TimeoutExpired, RuntimeError, OSError) as error:
        report["error"] = str(error)
        raise
    finally:
        save(args.output, report)


if __name__ == "__main__":
    main()

"""Small, local planning history. No source files, prompts or model calls."""

import hashlib
import json
from dataclasses import asdict

from plume._graph_balance import _tasks

_WINDOW = 8


def _identity(graph):
    tasks = _tasks(graph)
    data = [
        [(p, t["routes"], sorted(t["owners"])) for p, t in sorted(tasks.items())],
        [asdict(c) for c in graph.behaviors],
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _positive(n):
    return type(n) is int and 0 < n <= 2**53


def _samples(graph, history, files):
    if (
        type(history) is not dict
        or history.keys() != {"version", "draft", "samples"}
        or type(history["version"]) is not int
        or history["version"] != 1
        or history["draft"] != _identity(graph)
    ):
        raise ValueError("Use a matching version 1 build history for this draft")
    rows = history["samples"]
    if type(rows) is not list or not 1 <= len(rows) <= _WINDOW:
        raise ValueError("Invalid build history window")
    samples = {}
    for row in rows:
        if type(row) is not dict or row.keys() != {"id", "weights"}:
            raise ValueError("Invalid history entry")
        name, weights = row["id"], row["weights"]
        if (
            type(name) is not str
            or not name.strip()
            or name in samples
            or type(weights) is not dict
            or weights.keys() != files
            or not all(map(_positive, weights.values()))
        ):
            raise ValueError("History must cover the same files with positive weights")
        samples[name] = weights
    return samples


def record(graph, plan, build, history):
    """Append one verified, complete observation. Return new JSON, never modify the input."""
    if (
        type(build) is not dict
        or build.keys() != {"id", "verified", "workers"}
        or build["verified"] is not True
        or type(build["id"]) is not str
        or not build["id"].strip()
        or type(build["workers"]) is not list
    ):
        raise ValueError("Supply a build id, verified=true and worker measurements")
    expected = {frozenset(p["files"]) for p in plan["packets"]}
    all_files = set().union(*expected)
    samples = {} if history is None else _samples(graph, history, all_files)
    if build["id"] in samples:
        raise ValueError("Already recorded this build")
    weights = {}
    for item in build["workers"]:
        if (
            type(item) is not dict
            or item.keys() != {"elapsed_ms", "bytes"}
            or not _positive(item["elapsed_ms"])
            or type(item["bytes"]) is not dict
            or frozenset(item["bytes"]) not in expected
        ):
            raise ValueError("Each measurement must match one complete assignment")
        sizes = item["bytes"]
        expected.remove(frozenset(sizes))
        if not all(type(n) is int and 0 <= n <= 2**53 for n in sizes.values()):
            raise ValueError("Use nonnegative integer byte counts")
        total = sum(max(n, 1) for n in sizes.values())
        for path, n in sizes.items():
            weights[path] = max(1, round(item["elapsed_ms"] * max(n, 1) / total))
    if expected:
        raise ValueError("Missing worker measurements")
    # Retain order even when callers serialize with sorted keys.
    recent = [*samples.items(), (build["id"], weights)][-_WINDOW:]
    return dict(
        version=1,
        draft=_identity(graph),
        samples=[dict(id=k, weights=v) for k, v in recent],
    )


def predict(graph, tasks, history):
    """Discount older builds by half on each update, including reassigned files."""
    files = set().union(*(t["files"] for t in tasks.values()))
    samples = _samples(graph, history, files)
    weights = {}
    for sample in samples.values():
        for path, v in sample.items():
            weights[path] = (weights.get(path, v) + v + 1) // 2
    # A shared file consumes effort once within its indivisible group.
    costs = {}
    for path, task in sorted(tasks.items()):
        costs[path] = max(1, sum(weights.pop(f, 0) for f in task["files"]))
    return costs

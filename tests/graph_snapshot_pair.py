"""Validate snapshot timing on identical in-memory graphs, alternating call order."""

import gc
import json
from pathlib import Path
import runpy
import sys
from time import perf_counter_ns

from graph_evolve_probe import fingerprint
from plume.graph import build
from plume.snapshot import snapshot

PAIRS = 24


def measure(graph, before, after, expected):
    if fingerprint(before(graph)) != expected or fingerprint(after(graph)) != expected:
        raise ValueError("In-memory snapshot changed")
    samples = []
    for i in range(PAIRS):
        order = (after, before) if i % 2 else (before, after)
        times = []
        for fn in order:
            gc.collect()
            start = perf_counter_ns()
            value = fn(graph)
            times.append((perf_counter_ns() - start) / 1e6)
            if fingerprint(value) != expected:
                raise ValueError("In-memory snapshot changed")
            del value
        samples.append(times[::-1] if i % 2 else times)
    return samples


def main():
    inputs, baseline, reference = map(Path, sys.argv[1:])
    if sys._is_gil_enabled() or not Path(
        sys.modules["plume"].__file__
    ).resolve().is_relative_to(Path.cwd() / "src"):
        raise RuntimeError("Incorrect interpreter or checkout")
    before = runpy.run_path(str(baseline))["snapshot"]
    result = {}
    for app, facts in json.loads(reference.read_text()).items():
        result[app] = measure(build(inputs / app), before, snapshot, facts["snapshot"])
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()

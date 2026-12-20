"""Fresh process for each side of a comparison. Never import a target app."""

import cProfile
import gc
from hashlib import sha256
import json
from pathlib import Path
import pstats
from statistics import median
import sys
from time import perf_counter_ns

from plume.graph import build


def fingerprint(data):
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def detached(graph, snapshot):
    """Mutate nested collections, including empty ones, and verify a fresh export."""
    expected = fingerprint(snapshot)
    pending = [snapshot]
    seen = set()
    while pending:
        item = pending.pop()
        if not isinstance(item, (dict, list)) or id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, dict):
            pending.extend(item.values())
            item["__probe__"] = True
        else:
            pending.extend(item)
            item.append("__probe__")
    return fingerprint(graph.snapshot()) == expected


def profile(root):
    result = {}
    graph = build(root)
    for metric, operation in (
        ("build", lambda: build(root)),
        ("snapshot", graph.snapshot),
    ):
        stats = pstats.Stats(cProfile.Profile().runctx("run()", {}, {"run": operation}))
        sites = []
        for (path, line, name), (
            _,
            calls,
            own,
            cumulative,
            callers,
        ) in stats.stats.items():
            if name == "walk" and Path(path).name == "ast.py":
                result["walks"] = sorted(
                    [
                        dict(
                            file=Path(file).name, line=at, function=fn, visits=count[0]
                        )
                        for (file, at, fn), count in callers.items()
                        if Path(file).name.startswith("_graph_")
                    ],
                    key=lambda x: -x["visits"],
                )
            if Path(path).parent.name == "plume" or (
                name == "deepcopy" and Path(path).name == "copy.py"
            ):
                sites.append(
                    dict(
                        file=Path(path).name,
                        function=name,
                        line=line,
                        calls=calls,
                        own_ms=round(own * 1000, 3),
                        inclusive_ms=round(cumulative * 1000, 3),
                    )
                )
        result[metric] = dict(
            calls=stats.total_calls,
            hotspots=sorted(sites, key=lambda x: -x["inclusive_ms"])[:12],
        )
    result["graph"] = graph.summary()
    return result


def measure(root):
    gc.collect()
    start = perf_counter_ns()
    graph = build(root)
    built = perf_counter_ns() - start
    first = graph.snapshot()
    samples = []
    for _ in range(5):
        start = perf_counter_ns()
        other = graph.snapshot()
        samples.append(perf_counter_ns() - start)
        if first != other:
            raise ValueError("Non-repeatable snapshot")
        del other
    report = graph.report()
    signature = {
        "report": fingerprint(report),
        "snapshot": fingerprint(first),
        "routes": len(report["routes"]),
        "asset_uses": sum(
            r == "used_by" for items in graph.outgoing.values() for _, r, *_ in items
        ),
        "diagnostics": len(report["diagnostics"]),
        "gaps": len(report["gaps"]),
        "review": first["consistency"]["by_reason"].copy(),
    }
    if not detached(graph, first) or fingerprint(graph.report()) != signature["report"]:
        raise ValueError(f"Detached snapshot violated for {root.name}")
    return dict(signature=signature, build=built / 1e6, snapshot=median(samples) / 1e6)


def main():
    root = Path(sys.argv[1])
    import plume

    if not Path(plume.__file__).resolve().is_relative_to(Path.cwd() / "src"):
        raise RuntimeError("Evaluator loaded the wrong checkout")
    if sys._is_gil_enabled():
        raise RuntimeError("Use free-threaded Python with PYTHON_GIL=0")
    if sys.argv[2] == "profile":
        data = profile(root / "self")
    else:
        data = {
            name: measure(root / name)
            for name in ("self", "starter", "sunwell", "furatena", "elbysodic")
        }
    print(json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    main()

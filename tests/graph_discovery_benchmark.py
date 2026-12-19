"""Survey sibling source trees, optionally checking known example host registrations."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

from plume.graph import build


def measure(chirp, kida, trust):
    counts = Counter()
    timings = []
    errors = []
    checked = {}
    for path in sorted((chirp / "examples/standalone").glob("*/app.py")):
        start = perf_counter()
        graph = build(path.parent)
        timings.append((perf_counter() - start) * 1000)
        result = graph.report()
        assert result["ok"], (path, result["diagnostics"])
        counts["apps"] += 1
        counts["gaps"] += len(result["gaps"])
        counts["kida_reads"] += sum(e["relation"] == "reads" for e in result["edges"])
        counts["navigation"] += sum(
            e["relation"] in {"links_to", "submits_to"}
            for e in result.get("references", ())
        )
        for key, node in result["nodes"].items():
            if node["kind"] != "route":
                continue
            counts["routes"] += 1
            brief = graph.report(key, brief=True)
            bindings = {n["kind"] for n in brief["bindings"]}
            counts["decorated"] += int("handler" in bindings)
            counts["docs"] += int("plugin" in bindings)
            counts["with_template"] += int("template" in bindings)
            counts["with_test_candidate"] += int(bool(brief.get("test_candidates")))
            counts["with_table"] += int("table" in bindings)
            counts["with_middleware"] += int("middleware" in bindings)
        if trust and path.parent.name in {
            "hello",
            "api",
            "form_get",
            "returns_gallery",
            "search",
            "signup",
            "todo",
            "sse",
            "docs_site",
            "freeze_site",
        }:
            from plume._graph_host import load_host

            app = load_host(f"{path}:app")
            expected = sorted(
                f"{m} {e.path}"
                for e in app._pending_routes
                for m in e.methods or ("GET",)
            )
            actual = build(app).report()["routes"]
            assert expected == result["routes"] == actual, (
                path,
                expected,
                result["routes"],
                actual,
            )
            checked[path.parent.name] = len(expected)

    standalone = Counter()
    for path in sorted((kida / "examples").rglob("templates")):
        if not path.is_dir() or path.is_symlink():
            continue
        report = build(path).report()
        standalone["folders"] += 1
        standalone["templates"] += sum(
            n["kind"] == "template" for n in report["nodes"].values()
        )
        standalone["reads"] += sum(e["relation"] == "reads" for e in report["edges"])
        errors.extend(
            str((path / d["file"]).relative_to(kida)) for d in report["diagnostics"]
        )
    desktop = build(Path(__file__).resolve().parents[1] / "examples/desktop").report()
    return dict(
        python=sys.version.split()[0],
        gil=sys._is_gil_enabled(),
        chirp=counts,
        checked_registrations=checked,
        kida=standalone,
        syntax_diagnostics=errors,
        plume_desktop_routes=len(desktop["routes"]),
        median_chirp_ms=median(timings),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("chirp", type=Path)
    parser.add_argument("kida", type=Path)
    parser.add_argument(
        "--trust-examples",
        action="store_true",
        help="execute ten specific Chirp example modules to compare registrations",
    )
    args = parser.parse_args()
    print(json.dumps(measure(args.chirp, args.kida, args.trust_examples), indent=2))

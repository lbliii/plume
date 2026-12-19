"""Measure focused context and check impact against real rendered changes.

Run PYTHON_GIL=0 python tests/graph_benchmark.py from the repository root.
Uses only in-memory changes to the bundled, static examples.
"""

from collections import defaultdict
import json
from pathlib import Path
import re
from statistics import median
from time import perf_counter
from unittest.mock import patch

from plume.describe import describe
from plume.graph import build
from plume.page import Page
from plume.routes import RouteTree
from plume.types import DictOf, ListOf, OptionalOf, RecordRef


def size(report):
    return len(json.dumps(report, separators=(",", ":"), sort_keys=True).encode())


def mutate(value, kind, records, field):
    if value is None:
        return
    if isinstance(kind, OptionalOf):
        mutate(value, kind.inner, records, field)
    elif isinstance(kind, (ListOf, DictOf)):
        for item in value if isinstance(kind, ListOf) else value.values():
            mutate(item, kind.item if isinstance(kind, ListOf) else kind.value, records, field)
    elif isinstance(kind, RecordRef):
        for name, child in records[kind.name].items():
            item = value.get(name)
            if f"{kind.name}.{name}" == field and type(item) is str:
                value[name] = item + "probe"
            else:
                mutate(item, child, records, field)


def observe(tree, fields):
    # Compare output independently of the graph. Use one concrete URL
    # per enumerable route pattern, including unaffected routes.
    samples = {}
    for url in tree.urls()[0]:
        samples.setdefault(tree.match(url)[0].pattern, url)
    before = {url: tree.render(url, document=False) for url in samples.values()}
    original = Page.context
    changes = defaultdict(set)

    def modified(page, *args, **kwargs):
        ctx = original(page, *args, **kwargs)
        doc = page.document
        for d in doc.data:
            mutate(ctx[d.name], d.type, doc.record_map(), field)
        return ctx

    with patch.object(Page, "context", modified):
        for field in fields:
            for pattern, url in samples.items():
                if tree.render(url, document=False) != before[url]:
                    changes[field].add("GET " + pattern)
    return changes, {"GET " + p for p in samples}


def measure():
    examples = Path("examples")
    roots = sorted({p.parent for p in examples.rglob("page.plume")
                    if not any((a / "page.plume").exists() for a in p.parents[1:] if a.is_relative_to(examples))})
    elapsed = []
    cold = []
    totals = defaultdict(int)
    per_change = []
    detailed = []
    for root in roots:
        start = perf_counter()
        tree = RouteTree.load(root)
        assert tree.ok, root
        graph = build(tree)
        cold.append((perf_counter() - start) * 1e3)
        declared = size(describe(root))
        fields = sorted({v["name"] for v in graph.nodes.values() if v["kind"] == "field"})
        strings = sorted({v["name"] for v in graph.nodes.values()
                          if v["kind"] == "field" and v["type"].rstrip("?") == "str"})
        observed, sampled = observe(tree, strings)
        route_count = len(graph.report()["routes"])
        files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.plume")}
        all_bytes = sum(map(len, files.values()))
        for field in fields:
            start = perf_counter()
            report = graph.report(field, brief=True)
            elapsed.append((perf_counter() - start) * 1e6)
            assert observed[field] <= set(report["routes"]), (root, field, observed[field], report)
            word = rb"\b" + re.escape(field.split(".")[1].encode()) + rb"\b"
            grep = sum(len(raw) for raw in files.values() if re.search(word, raw))
            focused = sum(len(files[p]) for p in report["files"] if p in files)
            brief = size(report)
            data = dict(fields=1, source=all_bytes, word_search=grep, selected=focused,
                        describe=declared, brief=brief, selected_plus_brief=focused + brief,
                        reduced=int(focused + brief < all_bytes), beats_search=int(focused + brief < grep),
                        traced=int(bool(report["reads"])), routes=route_count,
                        affected=len(report["routes"]), observed=len(observed[field]),
                        predicted_sampled=len(sampled.intersection(report["routes"])) if field in strings else 0,
                        string_probes=int(field in strings))
            for k, v in data.items():
                totals[k] += v
            per_change.append(1 - (focused + brief) / all_bytes)
            if (root.name, field) in {("runs", "Run.status"), ("store", "Product.price"),
                                      ("workspace", "Project.name"), ("wiki", "Fact.v")}:
                detailed.append((str(root), field, data))
    print(json.dumps(dict(apps=len(roots), totals=totals, median_cut=median(per_change),
                          median_query_us=median(elapsed), median_build_ms=median(cold), samples=detailed), indent=2))


if __name__ == "__main__":
    measure()

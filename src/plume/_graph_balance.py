"""Draft-only scheduling and per-worker projections. No app files are opened."""

import json
from collections import defaultdict
from itertools import combinations

from plume._graph_work import _contract, _path


def _behavior(case, routes):
    # Omit a peer's payload and assertions even when both own parts of a test.
    def post(step):
        data = dict(route=step.route, status=step.status)
        if step.form:
            data["form"] = dict(step.form)
        if step.location:
            data["location"] = step.location
        if step.from_form:
            data["from_form"] = step.from_form
        if step.path != step.route.split(" ", 1)[1]:
            data["path"] = step.path
        return data

    result = dict(test="test_" + case.name)
    setup = [post(step) for step in case.setup if step.route in routes]
    if setup:
        result["setup"] = setup
    if case.action.route in routes:
        result["action"] = post(case.action)
    views = []
    for view in case.views:
        if view.route in routes:
            check = dict(route=view.route)
            for field in ("before", "after", "always", "never"):
                if values := getattr(view, field):
                    check[field] = list(values)
            if case.action.from_form == view.route:
                check["post_form"] = case.action.route
            views.append(check)
    if views:
        result["observe"] = views
    if case.repeat is not None and (views or "action" in result):
        result["repeat"] = case.repeat
    return result


def _tasks(graph):
    tasks = {}
    for key, node in sorted(graph.nodes.items()):
        if node["kind"] != "route":
            continue
        contract, _ = _contract(graph, [key])
        (path,) = contract["files"]
        task = tasks.setdefault(
            path, dict(files={path}, owners=set(), routes=[], reads=set(), writes=set())
        )
        task["files"].update(contract["templates"])
        task["owners"].update(contract["owners"])
        route = dict(route=node["name"], file=path)
        if contract["templates"]:
            (route["template"],) = contract["templates"]
        for name in ("reads", "writes"):
            fields = contract[name]
            task[name].update(x.split(".")[0] for x in fields)
            if fields:
                route[name] = sorted(fields)
        task["routes"].append(route)
    return tasks


def _groups(tasks, frozen):
    # Connected components keep indirect file and ownership conflicts together.
    parents = {p: p for p in tasks}

    def root(p):
        while p != parents[p]:
            parents[p] = parents[parents[p]]
            p = parents[p]
        return p

    holders = {}
    writers = {}

    def join(a, b):
        parents[root(b)] = root(a)

    for path, t in tasks.items():
        for kind in ("files", "owners"):
            for value in t[kind]:
                join(path, holders.setdefault((kind, value), path))
        for table in t["writes"]:
            join(path, writers.setdefault(table, path))
    for path, t in tasks.items():
        for table in t["reads"] - frozen:
            if table in writers:
                join(path, writers[table])
    groups = defaultdict(list)
    for path in sorted(tasks):
        groups[root(path)].append(path)
    return list(groups.values())


def _schedule(groups, costs, count):
    def load(group):
        return sum(costs[p] for p in group)

    groups.sort(key=lambda group: (-load(group), group))
    # Solve small two-way splits exactly. Fix the largest group on the first
    # worker to remove symmetric choices. Bound search for large drafts.
    if count == 2 and 2 <= len(groups) <= 16:
        target = sum(costs.values())
        weights = [load(g) for g in groups]
        candidates = (
            subset
            for size in range(1, len(groups))
            for subset in combinations(range(1, len(groups)), size)
        )
        second = min(
            candidates,
            key=lambda subset: abs(target - 2 * sum(weights[i] for i in subset)),
        )
        return [
            [path for i, g in enumerate(groups) if (i in second) == side for path in g]
            for side in (False, True)
        ], "exact"
    buckets = [[] for _ in range(min(count, len(groups)))]
    loads = [0] * len(buckets)
    for group in groups:
        i = min(range(len(loads)), key=loads.__getitem__)
        buckets[i].extend(group)
        loads[i] += load(group)
    return buckets, "largest_first"


def balance(
    graph,
    agents,
    *,
    costs=None,
    frozen_tables=(),
    support=None,
    notes=None,
    history=None,
    independent=None,
):
    """Assign all draft files once. Named frozen tables allow separate readers."""
    if graph.mode != "draft" or type(agents) is not int or agents < 1:
        raise ValueError("Balance a draft with a positive number of agents")
    tasks = _tasks(graph)
    tables = {n["name"] for n in graph.nodes.values() if n["kind"] == "table"}
    if not isinstance(frozen_tables, (list, tuple)) or not all(
        isinstance(t, str) and t in tables for t in frozen_tables
    ):
        raise ValueError("Freeze only declared tables")
    frozen = set(frozen_tables)
    for mapping in (support, notes, costs):
        if mapping is not None and (
            type(mapping) is not dict or mapping.keys() - tasks.keys()
        ):
            raise ValueError("Use draft handler filenames as profile keys")
    fixed = set().union(*(t["files"] for t in tasks.values()))
    for path, files in (support or {}).items():
        if type(files) is not list:
            raise ValueError("Support files require a list of paths")
        tasks[path]["files"].update(_path(f) for f in files)
    if not all(type(note) is str for note in (notes or {}).values()):
        raise ValueError("Task notes require strings")
    measured = costs is not None
    if measured:
        if costs.keys() != tasks.keys() or not all(
            type(v) is int and v > 0 for v in costs.values()
        ):
            raise ValueError("Supply one positive integer cost for every handler file")
    else:
        costs = {
            path: len(t["files"])
            + len(t["routes"])
            + sum(bool(r.get("writes")) for r in t["routes"])
            for path, t in tasks.items()
        }
    if independent is None:
        independent = {}
    if type(independent) is not dict:
        raise ValueError("Map independent support files to handoff notes")
    notes = dict(notes or {})
    interfaces = {}
    for path, instruction in independent.items():
        owners = [p for p, t in tasks.items() if path in t["files"]]
        interface = ""
        if type(instruction) is dict:
            if (
                instruction.keys() != {"note", "interface"}
                or type(instruction["interface"]) is not str
                or not instruction["interface"].strip()
            ):
                raise ValueError(
                    "Declare both a support note and a nonempty shared interface"
                )
            interface = instruction["interface"]
            instruction = instruction["note"]
        if (
            path in fixed
            or len(owners) != 1
            or type(instruction) is not str
            or not instruction.strip()
        ):
            raise ValueError("Only exclusive support files with handoff notes may move")
        if history is not None:
            tasks[owners[0]]["files"].remove(path)
            tasks[path] = dict(
                files={path}, owners=set(), routes=[], reads=set(), writes=set()
            )
        notes[path] = instruction
        if interface:
            interfaces[path] = (owners[0], interface)
    basis = "profile" if measured else "estimated"
    if history is not None:
        basis = "history_ms"
        from plume._graph_history import predict

        costs = predict(graph, tasks, history)
    groups = _groups(tasks, frozen)
    buckets, method = _schedule(groups, costs, agents)
    packets = []
    for paths in buckets:
        owned = [tasks[p] for p in sorted(paths)]
        routes = [r for t in owned for r in t["routes"]]
        labels = {r["route"] for r in routes}
        cases = [
            _behavior(c, labels)
            for c in graph.behaviors
            if labels.intersection(c.routes)
        ]
        files = sorted(set.union(*(t["files"] for t in owned)))
        # The caller and implementer must agree even after a file moves.
        shared = [
            text
            for f, (caller, text) in sorted(interfaces.items())
            if caller in paths or f in files
        ]
        packets.append(
            dict(
                cost=sum(costs[p] for p in paths),
                files=files,
                owners=sorted(set.union(*(t["owners"] for t in owned))),
                routes=routes,
                behaviors=cases,
                notes=[notes[p] for p in files if p in notes] + shared,
            )
        )
    return dict(
        requested=agents,
        method=method,
        cost_basis=basis,
        costs=costs,
        groups=groups,
        frozen_tables=sorted(frozen),
        packets=packets,
    )


def handoff(packet):
    """Render one scoped assignment for direct delivery or a local brief."""
    lines = [*packet["notes"], "Your exclusive files: " + ", ".join(packet["files"])]
    for key, heading in (
        (
            "routes",
            "Exact route requirements (table names are implied by their columns):",
        ),
        ("behaviors", "Acceptance expectations for your portion of each scenario:"),
    ):
        if packet[key]:
            lines.append(heading)
            lines.extend(
                json.dumps(row, sort_keys=True, separators=(",", ":"))
                for row in packet[key]
            )
    return "\n".join(lines) + "\n"

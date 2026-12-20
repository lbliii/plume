"""Server exports and JSX invocation edges. An action is not a GET dependency."""

from collections import defaultdict

from plume._graph_policy import infer


class Actions:
    def __init__(self, graph, rows, defs, binding, orm):
        self.graph = graph
        self.defs = defs
        self.binding = binding
        self.nodes = {}
        self.forms = []
        self.callers = defaultdict(list)
        for file, row in rows.items():
            names = (
                {local for _, local in row.get("exports", ())}
                if row.get("server")
                else set()
            )
            names.update(d["name"] for d in row.get("defs", ()) if d["localServer"])
            for name in sorted(names):
                site = file, name
                body = defs.get(site)
                if not body or not body["async"]:
                    graph.gap(
                        graph.node("module", file, file=file),
                        "unresolved server export",
                    )
                    continue
                node = graph.node(
                    "server_action",
                    name,
                    scope=file,
                    file=file,
                    line=body["line"],
                    wrapper=body["wrapper"],
                )
                self.nodes[site] = node
                if body["schema"] and body["wrapper"]:
                    wrapper = binding(file, body["wrapper"])
                    guard = defs.get(wrapper, {}).get("guard")
                    if guard:
                        graph.validation[node] = dict(
                            body["schema"],
                            file=file,
                            guard_file=wrapper[0],
                            guard_line=guard,
                            comparisons=body["comparisons"],
                        )
                        if not body["schema"]["partial"]:
                            policy = infer(file, body, wrapper, defs, orm)
                            if policy:
                                graph.policies[node] = policy
                        if body["schema"]["partial"]:
                            graph.gap(node, "unsupported schema field or refinement")
                    else:
                        graph.gap(node, "unverified validation wrapper")
                if body["wrapper"] and binding(file, body["wrapper"]) not in defs:
                    graph.gap(node, "unresolved server action wrapper")

    def _target(self, file, name):
        site = self.binding(file, name)
        if site in self.nodes:
            return self.nodes[site]
        # A local event handler may delegate to a single imported action.
        if site in self.defs:
            actions = {
                self.nodes[dest]
                for fn, _ in self.defs[site]["calls"]
                if (dest := self.binding(site[0], fn)) in self.nodes
            }
            if len(actions) == 1:
                return actions.pop()
        return None

    def finish(self, trace):
        from plume.graph import _reach

        for site, owner in self.nodes.items():
            trace(site, owner, set())
        for file, owner, expr, line, controls in self.forms:
            names = expr["names"]
            sources = self.callers.get(owner) or [(owner, {})]
            for caller, props in sources:
                prop = expr.get("prop")
                if len(names) == 1:
                    name = names[0]
                elif prop and prop in props:
                    name = names[int(props[prop] != expr["equals"])]
                else:
                    self.graph.gap(owner, f"conditional server action at line {line}")
                    continue
                target = self._target(file, name)
                if not target:
                    self.graph.gap(
                        owner,
                        f"dynamic JSX form with unresolved server action at line {line}",
                    )
                    continue
                self.graph.edge(
                    owner, "submits_to", target, line, "inferred", reference=True
                )
                self.graph.form_controls[owner, line, target] = controls
                for key in _reach([caller], self.graph.forward):
                    if self.graph.nodes[key]["kind"] == "route":
                        self.graph.edge(
                            key,
                            "invokes_action",
                            target,
                            line,
                            "inferred",
                            reference=True,
                        )

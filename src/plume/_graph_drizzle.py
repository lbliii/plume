"""Translate statically bound Drizzle operations into the ordinary SQL graph."""

from collections import defaultdict
from plume import _graph_sql as sql


class Drizzle:
    def __init__(self, graph, rows, binding):
        self.graph = graph
        self.binding = binding
        self.tables = {}
        self.relations = {}
        self.connections = set()
        self.calls = defaultdict(list)
        self.models = defaultdict(set)
        for file, row in rows.items():
            for body in row.get("defs", ()):
                for name, arguments in body["argumentsByCall"]:
                    self.calls[binding(file, name)].append(arguments)
            for name in row.get("databases", ()):
                self.connections.add((file, name))
            for name, table, columns, line, partial in row.get("tables", ()):
                site = file, name
                self.tables[site] = (table, dict(columns))
                self.models[name].add(site)
                node = graph.node("table", table, file=file, line=line)
                if partial or not all(value for _, value in columns):
                    graph.gap(node, "incomplete Drizzle schema")
                for _, column in columns:
                    if column:
                        graph.node(
                            "sql_column", table + "." + column, file=file, line=line
                        )
            for name, key, target in row.get("relations", ()):
                self.relations[binding(file, name), key] = binding(file, target)

    def record(self, site, owner, operations):
        file = site[0]
        for op in operations:
            if self.binding(file, op["receiver"]) not in self.connections:
                continue
            if op["shadow"]:
                self.graph.gap(
                    owner, f"ambiguous Drizzle receiver at line {op['line']}"
                )
                continue
            # A literal argument can reveal the keys of a spread parameter.
            # Retain partial status even if every visible caller agrees.
            for index in op["params"]:
                calls = self.calls[site]
                if (
                    index < 0
                    or not calls
                    or any(index >= len(args) or args[index] is None for args in calls)
                ):
                    continue
                choices = {tuple(sorted(args[index])) for args in calls}
                if len(choices) == 1:
                    op = dict(op, keys=[*op["keys"], *next(iter(choices))])
            sql.record(self.graph, owner, self.analyze(file, op))

    def analyze(self, file, op):
        def bind(name):
            return self.binding(file, name)

        method = op["method"]
        reads, writes, rc, wc = set(), set(), set(), set()
        partial = op.get("dynamic", False)

        def fields(site, keys=None):
            nonlocal partial
            if site not in self.tables:
                partial = True
                return
            table, columns = self.tables[site]
            reads.add(table)
            if keys is not None:
                include = {k for k, v in keys if v}
                exclude = {k for k, v in keys if not v}
                if (include | exclude) - columns.keys():
                    partial = True
                names = (include or (columns.keys() - exclude)) if keys else set()
            else:
                names = columns
            for name in names:
                if column := columns.get(name):
                    rc.add(table + "." + column)
                else:
                    partial = True

        def relation(site, node):
            nonlocal partial
            if not node or node["dynamic"] or site not in self.tables:
                partial = True
                return
            fields(site, node["keys"])
            for key, child in node["out"]:
                relation(self.relations.get((site, key)), child)

        if model := op.get("relation"):
            sites = self.models[model]
            relation(next(iter(sites)) if len(sites) == 1 else None, op["tree"])
        else:
            for name in op["tables"]:
                site = bind(name)
                if site not in self.tables:
                    partial = True
                    continue
                table, columns = self.tables[site]
                if method == "select":
                    reads.add(table)
                else:
                    writes.add(table)
                    for key in op["keys"]:
                        if column := columns.get(key):
                            wc.add(table + "." + column)
                        else:
                            partial = True
            for name in op["whole"]:
                fields(bind(name))
        for ref in op["refs"]:
            if not ref:
                partial = True
                continue
            name, key = ref
            if bind(name) in self.tables:
                table, columns = self.tables[bind(name)]
                if column := columns.get(key):
                    reads.add(table)
                    rc.add(table + "." + column)
                else:
                    partial = True
        if not (reads if method == "select" else writes):
            status = "unresolved"
            partial = True
        else:
            status = "partial" if partial else "resolved"
        return sql.Operation(
            op["line"],
            method,
            tuple(sorted(reads)),
            tuple(sorted(writes)),
            status,
            tuple(sorted(rc)),
            tuple(sorted(wc)),
            partial,
        )

"""A read-only, source-addressed dependency graph for Plume applications.

Edges point from dependency to consumer. A change follows those edges
forward. Supporting context is added separately and never fans back out.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from plume._graph_host import add_live, load_host, location, mount_info
from plume.diagnostics import Report
from plume.fields import check_fields
from plume.model import FileSource, LoaderSource, PostEffect, SharedSource
from plume.page import Analysis, Page, analyze
from plume.routes import RouteTree
from plume.types import DictOf, ListOf, OptionalOf, RecordRef, render_type


def key(kind, name, scope=""):
    return f"{kind}:{scope}#{name}" if scope else f"{kind}:{name}"


def _reach(seeds, links):
    seen = set(seeds)
    stack = list(seen)
    while stack:
        for item in links.get(stack.pop(), ()):
            if item not in seen:
                seen.add(item)
                stack.append(item)
    return seen


class ApplicationGraph:
    """Build once, query many times. Contains metadata only, no host objects."""

    def __init__(self, root, mode):
        self.root = root
        self.mode = mode
        self.nodes = {}
        self.outgoing = defaultdict(set)
        self.symbols = defaultdict(set)
        self.gaps = set()
        self.database_operations = defaultdict(set)
        self.diagnostics = []
        self.findings = []
        self.behaviors = ()
        self._method_mismatches = defaultdict(set)
        self.forward = defaultdict(set)
        self.reverse = defaultdict(set)
        self.references = defaultdict(set)
        self.paths = defaultdict(set)
        self.test_candidates = defaultdict(set)
        self.named_routes = defaultdict(set)
        self.assets = {}
        self.served_assets = defaultdict(set)
        self.template_scopes = defaultdict(set)
        self._script_spans = {}
        self.validation = {}
        self.policies = {}
        self.form_controls = {}
        self.route_forms = {}
        self.request_fields = {}
        self.form_models = {}
        self.portable = {}
        self._links = []
        self._named_links = []
        self.theme_roots = []
        self.theme_candidates = {}

    def endpoint(self, method, path, name=None, registered=None, scope=""):
        label = f"{method} {path}"
        route = self.node("route", label, scope=scope, registered=registered, app=scope or None)
        if name:
            self.named_routes[name].add(route)
        return route

    def scopes(self, owner):
        return self.template_scopes.get(self.nodes[owner].get("file"))

    def targets(self, method, path, scopes=None):
        """Prefer a literal route over possible parameter matches."""
        candidates = self.paths.get((method, len(path.split("/"))), ())
        if scopes:
            candidates = [(p, k) for p, k in candidates if (self.nodes[k].get("app") or "") in scopes]
        exact = {key for p, key in candidates if p == path}
        return exact or {key for p, key in candidates
                         if all(a == b or (a.startswith("{") and a.endswith("}") and b)
                                for a, b in zip(p.split("/"), path.split("/"), strict=True))}

    def node(self, kind, name, scope="", **meta):
        identity = key(kind, name, scope)
        node = self.nodes.setdefault(identity, dict(kind=kind, name=name))
        node.update({k: v for k, v in meta.items() if v is not None})
        self.symbols[name].add(identity)
        if kind in {"route", "post"}:
            method, path = name.split(" ", 1) if kind == "route" else ("POST", name)
            self.paths[method, len(path.split("/"))].add((path, identity))
        if "file" in node:
            self.symbols[node["file"]].add(identity)
        return identity

    def edge(self, source, relation, target, line=0, evidence="declared", *, reference=False):
        edge = (source, relation, target, line, evidence)
        if reference:
            # Navigation and possible writes are review context. Neither
            # implies that changing a caller changes its destination.
            self.references[source].add(edge)
            self.references[target].add(edge)
            return
        self.outgoing[source].add(edge)
        self.forward[source].add(target)
        self.reverse[target].add(source)

    def gap(self, node, message):
        self.gaps.add((node, message))

    def summary(self):
        """Available queries in an ordinary description without the full topology."""
        from collections import Counter

        return {
            "version": 1,
            "kinds": dict(sorted(Counter(n["kind"] for n in self.nodes.values()).items())),
            "dependencies": sum(map(len, self.outgoing.values())),
            "references": len({edge for edges in self.references.values() for edge in edges}),
            "gaps": len(self.gaps),
            "findings": dict(sorted(Counter(f["category"] for f in self.findings).items())),
        }

    def _cases(self, affected):
        return [
            case for case in self.behaviors
            if any("route:" + r in affected for r in case.routes)
        ]

    def snapshot(self):
        """Return portable structure, behavior and presentation evidence."""
        from plume.snapshot import snapshot

        return snapshot(self)

    def acceptance_tests(self, focus=None):
        """Emit standalone client tests from the proposed transitions in a draft."""
        from plume._graph_behavior import generate

        if self.mode != "draft":
            raise ValueError("Generate acceptance tests from a draft")
        return generate(self._cases(self._focus(focus)[1]))

    def plan(self, tasks):
        """Propose independent work groups for focus names or finding IDs."""
        from plume._graph_work import plan

        return plan(self, tasks)

    def balance(self, agents, *, costs=None, frozen_tables=(), support=None, notes=None,
                history=None, independent=None):
        """Partition a whole draft and project only each worker's assigned context."""
        from plume._graph_balance import balance

        return balance(self, agents, costs=costs, frozen_tables=frozen_tables,
                       support=support, notes=notes, history=history, independent=independent)

    def record_build(self, agents, build, *, history=None, **profile):
        """Update the planner from a verified run of the given assignment profile."""
        from plume._graph_history import record

        plan = self.balance(agents, history=history, **profile)
        return record(self, plan, build, history)

    @staticmethod
    def script_session():
        """Reuse a trusted TypeScript compiler for a batch of source scans."""
        from plume._graph_ecma import parser_session

        return parser_session()

    def observation_inputs(self, sources, *, isolated_handlers=False):
        """Version route and shared dependencies from the same source snapshot."""
        from plume.observations import graph_inputs

        return graph_inputs(self, sources, isolated_handlers=isolated_handlers)

    def documentation(self, sources, *, observations=None, previous=None):
        """Link Markdown to source evidence and optional observations, reusing prior pages."""
        from plume.knowledge import build_documentation

        return build_documentation(self, sources, observations=observations, previous=previous)

    def compare_visual(self, contract, observations=None, *, design=None):
        """Validate a visual contract and optionally score a complete set of measurements."""
        from plume._graph_visual import compare_visual

        return compare_visual(self, contract, observations, design=design)

    def compare(self, proposed):
        """Report which requirements of a proposed graph are visible in source."""
        from plume._graph_work import compare

        return compare(self, proposed)

    def _focus(self, focus):
        if focus is None:
            return [], set(self.nodes), set()
        if focus in self.nodes:
            roots = [focus]
        else:
            matches = set(self.symbols.get(focus, ()))
            matches.update(self.symbols.get("GET " + focus, ()))
            roots = sorted(matches)
        if not roots:
            raise ValueError("Unknown focus. Use an exact symbol, file, route pattern or node ID.")
        affected = _reach(roots, self.forward)
        # An affected page does not make every sibling block relevant. A
        # request for a page/route itself does include its full dependencies.
        # A watch projects sibling columns too. For a precise field query,
        # keep their writers out of the brief unless they write this field.
        focused_columns = set()
        if all(self.nodes[k]["kind"] in {"field", "column"} for k in roots):
            for k in roots:
                if self.nodes[k]["kind"] == "column":
                    focused_columns.add(k)
                focused_columns.update(n for n in self.reverse.get(k, ())
                                       if self.nodes[n]["kind"] == "column")
        context = set()
        stack = list(affected)
        expanded = set()
        while stack:
            k = stack.pop()
            if k in expanded:
                continue
            expanded.add(k)
            kind = self.nodes[k]["kind"]
            boundary = k in affected and k not in roots
            if boundary and kind in {"route", "record"}:
                continue
            for other in self.reverse.get(k, ()):
                if (kind == "column" and focused_columns and k not in focused_columns
                        and self.nodes[other]["kind"] == "mutation"):
                    continue
                if boundary and kind in {"page", "layout"} and self.nodes[k].get("framework") != "next":
                    # A call outside a named block may consume a whole
                    # record. Include its definition as context only.
                    if self.nodes[other]["kind"] not in {"component", "def"}:
                        continue
                if other not in affected:
                    context.add(other)
                stack.append(other)
        return roots, affected, context

    def _database(self, roots, selected, brief):
        """Summarize before navigation references and writer neighbors enter the brief."""
        if roots and all(self.nodes[k]["kind"] in {"table", "sql_column"} for k in roots):
            writers = {a for k in roots for a, relation, *_ in self.references.get(k, ())
                       if relation in {"writes_table", "writes_column"}}
            def routes(seeds):
                return sorted(k for k in _reach(seeds, self.forward) if self.nodes[k]["kind"] == "route")
            return {"reader_routes": routes(roots), "writer_routes": routes(writers)}, None
        sites = [(k, op) for k in selected for op in self.database_operations.get(k, ())]
        if not sites:
            return None, None
        summary = {
            "reads": sorted({t for _, op in sites for t in op.reads}),
            "writes": sorted({t for _, op in sites for t in op.writes}),
            "gaps": sum(op.status in {"partial", "unresolved"} for _, op in sites),
        }
        if not brief:
            summary["sites"] = [dict(owner=k, file=self.nodes[k].get("file"), **op._asdict())
                                for k, op in sorted(sites)]
            for site in summary["sites"]:
                site["row_keys"] = [dict(table=t, primary_key=k, sources=s)
                                    for t, k, s in site["row_keys"]]
                site["choices"] = [
                    dict(reads=r, writes=w, read_columns=rc, write_columns=wc)
                    for r, w, rc, wc in site["choices"]
                ]
        columns = {
            "reads": sorted({c for _, op in sites for c in op.read_columns}),
            "writes": sorted({c for _, op in sites for c in op.write_columns}),
            "row_deletes": sorted({t for _, op in sites if op.action == "delete" for t in op.writes}),
            "incomplete_sites": sum(op.incomplete or op.status == "unresolved" for _, op in sites),
            "branch_sites": sum(op.alternatives > 1 for _, op in sites),
        }
        keys = sorted({(op.action, *key) for _, op in sites for key in op.row_keys})
        if keys:
            columns["row_candidates"] = [
                dict(action=a, table=t, primary_key=k, sources=s) for a, t, k, s in keys
            ]
        return summary, columns

    def report(self, focus=None, *, brief=False):
        roots, affected, context = self._focus(focus)
        selected = affected | context
        findings = [
            f for f in self.findings if not roots
            or any(s["node"] in selected for s in f["sites"])
            or any(route in affected for route in f["routes"])
        ]
        database, sql_columns = self._database(roots, selected, brief)
        # A field reaching a page does not require opening every inbound link.
        references = {ref for k in (roots or selected) for ref in self.references.get(k, ())}
        if roots:
            references.update(ref for k in selected if self.nodes[k]["kind"] in {"handler", "helper"}
                              for ref in self.references.get(k, ()) if ref[1] == "writes_table")
        catalog = selected.copy() if self.theme_roots else ()
        if roots:
            # Include direct callers without traversing another page or table.
            neighbors = {end for ref in references for end in (ref[0], ref[2])} - selected
            context.update(neighbors)
            selected.update(neighbors)
        nodes = {k: self.nodes[k].copy() for k in sorted(selected)}
        result = {
            "version": 1,
            "mode": self.mode,
            "ok": not any(d["severity"] == "error" for d in self.diagnostics),
            "focus": roots,
            "findings": findings,
            "routes": sorted(nodes[k]["name"] for k in affected if nodes[k]["kind"] == "route"),
            "gaps": [dict(node=k, reason=msg) for k, msg in sorted(self.gaps) if k in selected],
            "diagnostics": [d.copy() for d in self.diagnostics],
        }
        action_targets = {target for source, relation, target, *_ in references if relation=="invokes_action" and source in affected}
        if action_targets:
            result["server_actions"] = sorted(action_targets)
        if self.behaviors:
            result["behaviors"] = [case.summary() for case in self._cases(affected)]
        if database:
            result["database"] = database
        if sql_columns:
            result["sql_columns"] = sql_columns
        scoped = [k for k in sorted(affected) if nodes[k]["kind"] == "route" and nodes[k].get("app")]
        if scoped:
            result["scoped_routes"] = scoped
        if self.theme_roots:
            result["theme_roots"] = list(self.theme_roots)
            result["template_choices"] = {
                name: {"selected": paths[0], "shadowed": paths[1:]}
                for name, paths in sorted(self.theme_candidates.items())
                if not roots or any(key("template", path) in selected for path in paths)
            }
            result["views"] = [nodes[k] for k in sorted(selected) if nodes[k]["kind"] in {"view", "override"}]
        documents = [nodes[k] for k in sorted(catalog) if nodes[k]["kind"] == "document"]
        if documents:
            result["documents"] = documents
        checks = [nodes[k] for k in sorted(catalog)
                  if nodes[k]["kind"] in {"catalog_policy", "request_gate", "access_check"}]
        if checks:
            result["catalog_access"] = checks
        tests = {test for k in affected for test in self.test_candidates.get(k, ())}
        if tests:
            result["test_candidates"] = sorted(tests)
        locations = defaultdict(set)
        for n in nodes.values():
            if "file" in n:
                lines = locations[n["file"]]
                if n.get("line"):
                    lines.add(n["line"])
        edges = []
        fragments = set()
        reads = set()
        columns = set()
        trace_writes = any(nodes[k]["kind"] in {"post", "mutation", "column", "template"} for k in roots)
        relevant = (edge for k in selected for edge in self.outgoing.get(k, ()) if edge[2] in selected)
        if references:
            result["references"] = [
                dict(source=a, relation=rel, target=b, line=line, evidence=evidence)
                for a, rel, b, line, evidence in sorted(references)
            ]
            for a, _, _, line, _ in references:
                if line and "file" in nodes[a]:
                    locations[nodes[a]["file"]].add(line)
        for a, rel, b, line, evidence in sorted(relevant):
            if rel == "fragment":
                fragments.add(a)
            if rel == "maps_to" and (b in roots or a in roots):
                columns.add(nodes[a]["name"])
            if rel == "writes" and a in affected:
                columns.add(nodes[b]["name"])
            if rel == "reads" and (a in roots or (trace_writes and a in affected)):
                reads.add(f"{a} → {b}:{line}")
            if line and "file" in nodes[b]:
                locations[nodes[b]["file"]].add(line)
            if not brief:
                edge = dict(source=a, relation=rel, target=b, evidence=evidence)
                if line:
                    edge["line"] = line
                edges.append(edge)
        result["files"] = {k: sorted(v) for k, v in sorted(locations.items())}
        if self.theme_roots:
            originals = {n["file"]: n["generated_from"] for n in nodes.values() if "generated_from" in n}
            result["authoring_files"] = sorted({originals.get(f, f) for f in locations})
        if brief:
            result["live"] = [n for n in nodes.values() if n["kind"] == "live"]
            result["bindings"] = [n for n in nodes.values()
                                  if n["kind"] in {"loader", "post", "policy", "watch", "component", "mutation", "handler",
                                                    "helper", "query", "shape", "table", "template", "asset", "launcher", "middleware", "plugin", "renderer",
                                                    "mount", "provider", "form_action", "application", "registrar", "filter"}]
            pages = [nodes[k] for k in sorted(affected) if nodes[k].get("discovery") == "mount_pages"]
            if pages:
                result["page_routes"] = pages
            if fragments:
                result["fragments"] = sorted(fragments)
            if columns:
                result["columns"] = sorted(columns)
            result["reads"] = sorted(reads)
        else:
            result.update(nodes=nodes, edges=edges, context=sorted(context))
        return result


def _record(kind):
    while isinstance(kind, (DictOf, ListOf, OptionalOf)):
        if isinstance(kind, OptionalOf):
            kind = kind.inner
        elif isinstance(kind, ListOf):
            kind = kind.item
        else:
            kind = kind.value
    return kind.name if isinstance(kind, RecordRef) else None


def _file(graph, tree, routes, base, rel, analysis):
    doc, template = analysis.document, analysis.template
    layout = tree is not None and Path(rel).name == "_layout.plume"
    page = graph.node("layout" if layout else "page", rel, file=rel)
    if doc is None:
        graph.gap(page, "page did not parse")
        return page

    def local(kind, name, line=None, **meta):
        return graph.node(kind, name, rel, file=rel, line=line, **meta)

    def typed(node, kind):
        record = _record(kind)
        if record and record in records:
            graph.edge(local("record", record), "types", node)

    records = doc.record_map()
    for rec in doc.types:
        record = local("record", rec.name, rec.line)
        graph.edge(record, "declared_in", page)
        for name, kind in rec.fields:
            field = local("field", f"{rec.name}.{name}", rec.line, type=render_type(kind))
            graph.edge(field, "member_of", record)
            typed(field, kind)
    for d in doc.data:
        src = d.source
        data = local("data", d.name, d.line, type=render_type(d.type),
                     source=type(src).__name__.removesuffix("Source").lower())
        typed(data, d.type)
        graph.edge(data, "declared_in", page)
        if isinstance(src, LoaderSource):
            loader = graph.node("loader", src.name)
            graph.edge(loader, "loads", data)
            if tree and tree.loaders and src.name in tree.loaders:
                graph.node("loader", src.name, **location(tree.loaders[src.name].fn, graph.root))
                graph.gap(loader, "Python reads unknown")
            else:
                graph.gap(loader, "loader registration unknown")
            for arg in src.args:
                graph.edge(local("data", arg), "argument", data)
        if isinstance(src, (FileSource, SharedSource)):
            if isinstance(src, FileSource):
                path = (Path(rel).parent / src.path).as_posix()
            else:
                path = tree.shared.files.get(src.name) if tree else None
            if path and not Path(path).is_absolute() and ".." not in Path(path).parts:
                graph.edge(graph.node("file", path, file=path), "loads", data)
            else:
                graph.gap(data, "source file unresolved")
            for arg in src.pick or ():
                graph.edge(local("data", arg), "selects", data)

    if template and template.optimized_ast is not None:
        defs = set(template.list_defs())
        components = tree.catalog.components if tree and tree.catalog else {}

        def observe(owner, kind, name, line):
            target = local(*owner) if owner else page
            if kind in ("block", "def"):
                graph.edge(local(kind, name, line), "declared_in", target)
            elif kind == "call":
                if name in components:
                    graph.gap(key("component", name), "shared parameter field use not traced")
                    graph.edge(key("component", name), "called_by", target, line, "kida")
                elif name in defs:
                    graph.edge(local("def", name), "called_by", target, line, "kida")
            elif kind == "unresolved":
                graph.gap(target, f"unresolved arguments to {name} at line {line}")
            elif kind == "dynamic":
                graph.edge(local("record", name), "dynamic_read", target, line, "kida")
                graph.gap(target, f"dynamic {name} field at line {line}")
            else:
                graph.edge(local(kind, name), "reads", target, line, "kida")

        check_fields(doc, template, Report(), observe=observe)
    else:
        graph.gap(page, "template unavailable")

    graph._links.append((page, doc.layout.source, doc.layout.first_line - 1, base))
    for it in doc.interactions:
        action = local("action", it.name, it.line, element=it.element, event=it.on)
        graph.edge(action, "declared_in", page)
        if isinstance(it.effect, PostEffect):
            path = it.effect.path
            post = graph.node("post", base + path)
            graph.edge(post, "handles", action)
            graph.edge(action, "replaces", local("block", it.effect.replace))
            fn = routes.actions.get(path) if routes and routes.actions else None
            if fn:
                graph.node("post", base + path, **location(fn, graph.root))
            graph.gap(post, "Python writes unknown" if fn else "POST handler effects unknown")
        else:
            graph.edge(action, "changes", local("data", it.effect.state))

    for sub in doc.live:
        live = local("live", sub.name, sub.line, topic=sub.topic, mode=sub.mode,
                     block=sub.block, element=sub.element)
        graph.edge(graph.node("topic", sub.topic), "feeds", live)
        graph.edge(local("data", sub.data), "payload", live)
        graph.edge(live, "updates", local("block", sub.block))
        graph.edge(live, "declared_in", page)
        for d in doc.data:
            if "{" + d.name + "}" in sub.topic:
                graph.edge(local("data", d.name), "scopes", live)
        add_live(graph, routes, rel, sub, live)
    return page


def _standalone(graph, rel, analysis):
    page = _file(graph, None, None, "", rel, analysis)
    graph.diagnostics.extend(dict(file=rel, code=d.code, severity=d.severity, line=d.line)
                             for d in analysis.report.diagnostics)
    if analysis.document and analysis.document.meta.route:
        route = graph.endpoint("GET", analysis.document.meta.route)
        graph.edge(page, "renders", route)


def _tree(tree, routes=None, base="", entries=()):
    graph = ApplicationGraph(tree.root, "host" if routes else "static")
    graph.diagnostics = [dict(file=i.file, line=i.line, code=i.code, severity=i.severity)
                         for i in tree.issues if routes or i.code != "BNG-760"]
    if tree.catalog:
        for name, comp in sorted(tree.catalog.components.items()):
            component = graph.node("component", name, file=comp.file, line=comp.line)
            for ref in tree.catalog.referenced(tree.catalog.sources.get(comp.module, "")):
                if ref != name:
                    graph.edge(graph.node("component", ref), "may_call", component, evidence="inferred")
    pages = {rel: _file(graph, tree, routes, base, rel, analysis)
             for rel, analysis in sorted(tree._analyses.items())}
    for url in sorted(tree.site.assets):
        graph.assets[url] = graph.node("asset", url, file=".public/" + url.removeprefix("/_site/"))
    for r in tree.routes:
        path = base + r.pattern if r.pattern != "/" else base or "/"
        route = graph.endpoint("GET", path)
        for rel in (*r.layouts, r.page):
            graph.edge(pages[rel], "renders", route)
        head = tree.site.route_heads.get(r.pattern, tree.site.head)
        if head:
            graph._links.append((route, head, 0, base))
    for entry in entries:
        if base and entry.path != base and not entry.path.startswith(base + "/"):
            continue
        for method in entry.methods or ("GET",):
            label = f"{method} {entry.path}"
            if key("route", label) in graph.nodes:
                graph.nodes[key("route", label)]["registered"] = True
            elif method == "POST" and key("post", entry.path) in graph.nodes:
                post = graph.nodes[key("post", entry.path)]
                post["registered"] = True
                if not post.get("line") and not (entry.name or '').startswith("plume.post"):
                    graph.node("post", entry.path, **location(entry.handler, graph.root))
    return graph


def _finish(graph):
    from plume._graph_kida import markup

    for owner, source, offset, prefix in graph._links:
        markup(graph, owner, source, offset, prefix)
    for owner, name, line in graph._named_links:
        scopes = graph.scopes(owner)
        targets = [k for k in graph.named_routes.get(name, ()) if not scopes or (graph.nodes[k].get("app") or "") in scopes]
        if not targets:
            graph.gap(owner, f"unresolved named route at line {line}")
        for target in targets:
            graph.edge(owner, "links_to", target, line, "kida", reference=True)
    from plume._graph_review import finish
    finish(graph)
    graph._links.clear()
    graph._named_links.clear()
    return graph


def from_analysis(path, analysis):
    """Reuse the validation pass for a standalone document."""
    graph = ApplicationGraph(path.parent, "static")
    _standalone(graph, path.name, analysis)
    return _finish(graph)


def build(source=".", *, mount=None) -> ApplicationGraph:
    """Inspect existing source or compiled objects. Only the explicit CLI trust flag imports a host."""
    from kida import Template

    if isinstance(source, (str, Path)):
        path = Path(source)
        if path.is_symlink():
            raise ValueError("Select a regular source path")
        if path.is_file() and path.suffix == ".plume":
            return from_analysis(path, analyze(path.read_text(encoding="utf-8"), path))
        else:
            from plume._graph_project import project

            graph = project(path)
    elif isinstance(source, Template):
        from plume._graph_kida import syntax

        graph = ApplicationGraph(Path("."), "compiled")
        rel = Path(source.name).name if source.name else "<template>"
        if source.optimized_ast is None:
            graph.gap(graph.node("template", rel), "Kida tree unavailable")
        else:
            syntax(graph, rel, source.optimized_ast, lambda _: None)
    elif isinstance(source, Page):
        path = source.document.path or Path("page.plume")
        graph = ApplicationGraph(path.parent, "compiled")
        _standalone(graph, path.name, Analysis(source.report, source.document, source._template))
    elif isinstance(source, RouteTree):
        graph = _tree(source)
    else:
        from plume._graph_project import host

        routes, base, entries = mount_info(source, mount)
        graph = host(source, routes, base, entries, mount)
    return _finish(graph)


def draft(spec):
    """Build a proposed graph before the project exists."""
    from plume._graph_work import draft as create

    return create(spec)


def _read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("Select a regular draft or profile JSON file under 1 MB")
    return json.loads(path.read_text(encoding="utf-8"))


def _read_draft(path):
    return draft(_read_json(path))


def run(args):
    try:
        if args.inline and args.packet is None:
            raise ValueError("--inline requires --packet")
        if args.handoff and args.packet is None:
            raise ValueError("--handoff requires --packet")
        planning = args.work_profile or args.packet is not None or args.build_history or args.record_build
        if planning and args.agents is None:
            raise ValueError("Work profiles, packets and build history require --agents")
        if args.claim_evidence and not args.claims:
            raise ValueError("--claim-evidence requires --claims")
        if args.claims:
            incompatible = (args.trust_host, args.mount, args.focus, args.emit_tests, args.compare,
                            args.task, args.plan_findings, args.visual, args.design, args.observations)
            if args.draft or args.agents is not None or any(incompatible):
                raise ValueError("--claims requires a static application graph without other operations")
            sources = {}
            for path in args.claims:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                    raise ValueError("Use regular Markdown files up to 1 MB")
                sources[str(path)] = path.read_text(encoding="utf-8")
            facts = _read_json(args.claim_evidence) if args.claim_evidence else {}
            if not isinstance(facts, dict):
                raise ValueError("Expected route facts for --claim-evidence")
            docs = build(args.path or Path(".")).documentation(sources, observations=facts)
            claims = docs.report()
            counts = {"supported": 0, "contradicted": 0, "review": 0}
            for rows in claims.values():
                for row in rows:
                    counts[row["status"]] += 1
            clean = not counts["contradicted"] and not counts["review"] and bool(counts["supported"])
            print(json.dumps(dict(version=1, ok=clean, counts=counts, claims=claims), sort_keys=True))
            return 0 if clean else 1
        if (args.observations or args.design) and not args.visual:
            raise ValueError("--observations and --design require --visual")
        if args.visual:
            incompatible = (args.focus, args.emit_tests, args.compare, args.mount, args.task, args.plan_findings)
            if not args.draft or args.agents is not None or any(incompatible):
                raise ValueError("--visual requires a whole draft without other operations")
            options = {}
            for name in ("design", "observations"):
                if path := getattr(args, name):
                    data = _read_json(path)
                    if not isinstance(data, dict):
                        raise ValueError(f"Expected an object for {name}")
                    options[name] = data
            result = _read_draft(args.draft).compare_visual(_read_json(args.visual), **options)
            print(json.dumps(result, sort_keys=True, separators=(",", ":")))
            return 0 if result["ok"] else 1
        if args.agents is not None:
            if not args.draft or args.focus or args.emit_tests or args.compare or args.mount:
                raise ValueError("--agents requires a whole draft without other operations")
            profile = _read_json(args.work_profile) if args.work_profile else {}
            if not isinstance(profile, dict) or profile.keys() - {"costs", "support", "notes", "frozen_tables", "independent"}:
                raise ValueError("Unknown work profile fields")
            graph = _read_draft(args.draft)
            if args.build_history:
                profile["history"] = _read_json(args.build_history)
                if not isinstance(profile["history"], dict):
                    raise ValueError("Expected a build history object")
            if args.record_build:
                if args.packet is not None:
                    raise ValueError("Record a complete build without --packet")
                updated = graph.record_build(args.agents, _read_json(args.record_build), **profile)
                print(json.dumps(updated, sort_keys=True, separators=(",", ":")))
                return 0
            result = graph.balance(args.agents, **profile)
            if args.packet is not None:
                if not 1 <= args.packet <= len(result["packets"]):
                    raise ValueError("Select an existing packet, numbered from 1")
                packet = result["packets"][args.packet - 1]
                if args.inline:
                    from plume._graph_inline import inline

                    print(inline(packet), end="")
                    return 0
                if args.handoff:
                    from plume._graph_balance import handoff

                    print(handoff(packet), end="")
                    return 0
                result = {"packet": packet}
            print(json.dumps(dict(version=1, ok=True, **result), sort_keys=True, separators=(",", ":")))
            return 0
        if args.mount is not None and not args.trust_host:
            raise ValueError("--mount requires --trust-host")
        if args.emit_tests and not args.draft:
            raise ValueError("--emit-tests requires --draft")
        if args.draft and args.compare:
            raise ValueError("Use --compare with application source")
        if args.draft:
            graph = _read_draft(args.draft)
        else:
            source = load_host(args.trust_host) if args.trust_host else args.path or Path(".")
            graph = build(source, mount=args.mount)
        result = graph.report(args.focus, brief=not args.json)
        if args.task:
            result["plan"] = graph.plan(args.task)
        elif args.plan_findings:
            tasks = [f["id"] for f in result["findings"]]
            if tasks:
                result["plan"] = graph.plan(tasks)
        if args.compare:
            proposed = _read_draft(args.compare)
            result["comparison"] = graph.compare(proposed)
            if proposed.behaviors:
                result["pending_acceptance"] = [case.summary() for case in proposed.behaviors]
        if args.emit_tests:
            from plume._graph_behavior import emit
            result["generated_tests"] = emit(graph, args.emit_tests, args.focus)
    except (OSError, ValueError, ImportError, SyntaxError, RecursionError) as exc:
        result = {"version": 1, "ok": False, "error": str(exc)}
    if args.json or args.brief or "error" in result:
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    else:
        for case in result.get("behaviors", result.get("pending_acceptance", ())):
            print("Acceptance test (not run)", case["test"])
        if "generated_tests" in result:
            print("Generated", result["generated_tests"])
        if "plan" in result:
            for i, wave in enumerate(result["plan"]["waves"], 1):
                print("Group", i, ", ".join(wave))
            print(result["plan"]["advisory"])
        if "comparison" in result:
            print("Draft comparison", json.dumps(result["comparison"], sort_keys=True))
        for route in result["routes"]:
            print(route)
        for path, lines in result["files"].items():
            print(path, ", ".join(map(str, lines)))
        for column in result.get("columns", ()):
            print("Column", column)
        for fragment in result.get("fragments", ()):
            print("Fragment", fragment)
        for read in result["reads"]:
            print(read)
        for sub in result["live"]:
            print(sub["topic"], sub["block"], sub.get("updates", sub.get("delivery", "")))
        for binding in result["bindings"]:
            where = binding.get("file") or binding.get("external")
            print(binding["kind"], binding["name"], f"{where}:{binding['line']}" if where and binding.get("line") else where or "")
        for ref in result.get("references", ()):
            print(ref["source"], ref["relation"], ref["target"])
        for test in result.get("test_candidates", ()):
            print("Candidate test", test)
        for finding in result["findings"]:
            where = ", ".join(f"{s['file']}:{s['line']}" for s in finding["sites"])
            print(finding["id"], ", ".join(finding["symbols"]), where, finding["message"])
        for gap in result["gaps"]:
            print(gap["node"], gap["reason"])
        for d in result["diagnostics"]:
            print(d["file"], d["line"], d["code"], d["severity"])
    return 0 if result["ok"] else 1

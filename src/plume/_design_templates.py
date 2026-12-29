"""Source locations, signatures and possible consumers of Plume and Kida components."""

import posixpath
import re
from collections import defaultdict
from pathlib import PurePosixPath

import tinycss2
from kida import TemplateError, nodes
from kida.lexer import tokenize
from kida.parser import Parser

from plume._design_css import EmbeddedStyles
from plume.diagnostics import Report
from plume.graph import ApplicationGraph, _reach
from plume.model import InputSource
from plume.ownership import _Markers, selector_groups
from plume.parser import parse
from plume.types import render_type


def _params(node):
    required = len(node.params) - len(node.defaults)
    result = [
        {"name": p.name, "type": p.annotation, "required": i < required} for i, p in enumerate(node.params)
    ]
    for prefix, param in (("*", node.vararg), ("**", node.kwarg)):
        if param:
            result.append({"name": prefix + param, "type": None, "required": False})
    return result


class Templates:
    def __init__(self, root):
        self.graph = ApplicationGraph(root, "design")
        self.files = {}
        self.components = {}
        self.defs = {}
        self.shared = {}
        self.imports = defaultdict(dict)
        self.calls = []
        self.includes = []
        self.errors = []

    def read(self, file, source, styles):
        path = PurePosixPath(file)
        offset = 0
        unit = self.files[file] = self.graph.node("template", file, file=file)
        if file.endswith(".plume"):
            report = Report()
            doc = parse(source, report)
            for error in report.errors:
                self.errors.append({"file": file, "line": error.line, "message": error.message})
            if not doc:
                return
            source, offset = doc.layout.source, doc.layout.first_line - 1
            if path.parent.name != "_components":
                inputs = [
                    {"name": d.name, "type": render_type(d.type), "required": not d.source.has_default}
                    for d in doc.data
                    if isinstance(d.source, InputSource)
                ]
                if inputs or path.name not in ("page.plume", "_layout.plume"):
                    self.components[unit] = {
                        "kind": "view",
                        "name": path.stem,
                        "params": inputs,
                        "file": file,
                        "line": offset + 1,
                    }
            if doc.meta.route:
                self.graph.edge(unit, "renders", self.graph.endpoint("GET", doc.meta.route))
        try:
            tree = Parser(tokenize(source), name=file, source=source).parse()
        except (TemplateError, ValueError, RecursionError) as error:
            self.errors.append(
                {
                    "file": file,
                    "line": offset + (getattr(error, "lineno", 0) or 1),
                    "message": "Cannot parse Kida template",
                }
            )
            return

        def visit(node, owner):
            line = offset + node.lineno
            if isinstance(node, nodes.Def):
                owner = self.graph.node("def", node.name, scope=file, file=file, line=line)
                self.defs[file, node.name] = owner
                self.components[owner] = {
                    "kind": "def",
                    "name": node.name,
                    "params": _params(node),
                    "file": file,
                    "line": line,
                }
                if path.parent.name == "_components" and path.suffix == ".plume":
                    self.shared[path.parent.parent, node.name] = owner
            elif isinstance(node, (nodes.Include, nodes.Extends, nodes.FromImport, nodes.Import)):
                if isinstance(node.template, nodes.Const) and isinstance(node.template.value, str):
                    ref = node.template.value
                    if isinstance(node, nodes.FromImport):
                        for name, alias in node.names:
                            self.imports[file][alias or name] = ref, name
                    elif isinstance(node, nodes.Import):
                        self.imports[file][node.target] = ref, None
                    else:
                        self.includes.append((file, ref, owner, line))
            elif isinstance(node, nodes.Data) and "<" in node.value:
                for marker in _Markers(node.value).names:
                    self.graph.edge(self.graph.node("marker", marker), "appears_in", owner, line)
            elif isinstance(node, nodes.FuncCall):
                fn = node.func
                if isinstance(fn, nodes.Name):
                    self.calls.append((file, fn.name, None, owner, line))
                elif isinstance(fn, nodes.Getattr) and isinstance(fn.obj, nodes.Name):
                    self.calls.append((file, fn.obj.name, fn.attr, owner, line))
            for child in node.iter_child_nodes():
                visit(child, owner)

        visit(tree, unit)
        embedded = EmbeddedStyles(styles, file, offset)
        # Ignore template comments while preserving physical source positions.
        embedded.feed(re.sub(r"\{#.*?#\}", lambda m: "\n" * m[0].count("\n"), source, flags=re.DOTALL))
        embedded.close()

    def resolve(self, file, ref):
        # Resolve against the inventory only. Never open a path from a template.
        if ref.startswith(("./", "../")):
            return posixpath.normpath(posixpath.join(posixpath.dirname(file), ref))
        for parent in PurePosixPath(file).parents:
            name = str(parent / ref)
            if name in self.files:
                return name
        return None

    def pages(self, seeds):
        consumers = (self.graph.nodes[n] for n in _reach(seeds, self.graph.forward))
        return sorted(n["name"] for n in consumers if n["kind"] in {"page", "route"})

    def connect_styles(self, report):
        """Possible impact only. A literal marker does not prove a selector matches."""
        graph = self.graph
        selectors = {}

        def markers(selector):
            if selector not in selectors:
                groups = selector_groups(tinycss2.parse_component_value_list(selector), set())
                selectors[selector] = {graph.node("marker", m) for group in groups for m in group}
            return selectors[selector]

        for token in report["tokens"]:
            source = graph.node("token", token["name"])
            for use in token["references"]:
                if use["property"].startswith("--"):
                    graph.edge(source, "aliases", graph.node("token", use["property"]))
                else:
                    for marker in markers(use["selector"]):
                        graph.edge(source, "styles", marker)
        for token in report["tokens"]:
            token["candidate_pages"] = self.pages([graph.node("token", token["name"])])
        for finding in (*report["findings"], *report["reviews"]):
            seeds = markers(finding["selector"])
            if related := finding.get("related"):
                seeds = seeds | markers(related["selector"])
            finding["candidate_pages"] = self.pages(seeds)

    def report(self):
        graph = self.graph
        examples = defaultdict(list)
        for file, unit in self.files.items():
            path = PurePosixPath(file)
            if path.name in ("page.plume", "page.html", "page.kida"):
                page = graph.node("page", file, file=file)
                graph.edge(unit, "renders", page)
                for parent in path.parents:
                    layout = str(parent / ("_layout" + path.suffix))
                    if layout in self.files:
                        graph.edge(self.files[layout], "wraps", unit)
        for file, ref, owner, line in self.includes:
            target = self.files.get(self.resolve(file, ref))
            if target:
                graph.edge(target, "included_by", owner, line, "kida")
        for file, name, attr, owner, line in self.calls:
            if binding := self.imports[file].get(name):
                ref, imported = binding
                target = self.defs.get((self.resolve(file, ref), imported or attr))
            elif attr is None:
                target = self.defs.get((file, name))
                if not target and file.endswith(".plume"):
                    for parent in PurePosixPath(file).parents:
                        if target := self.shared.get((parent, name)):
                            break
            else:
                continue
            if target:
                graph.edge(target, "called_by", owner, line, "kida")
                examples[target].append({"file": file, "line": line})

        rows = []
        for key, component in self.components.items():
            rows.append(dict(**component, examples=examples[key], pages=self.pages([key])))
        return rows

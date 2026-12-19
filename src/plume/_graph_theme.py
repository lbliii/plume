"""Source-only discovery for hosted Plume layouts and layered Kida loaders.

Read the existing host.toml contract. Never execute the builder or the app.
Only inventoried files participate in lookup, including inline host snippets.
"""

import ast
import json
import re
import tomllib
from collections import defaultdict
from pathlib import PurePosixPath

from plume._graph_kida import safe_name
from plume._graph_python import _arg, _calls, _kw, _literal, _name
from plume.graph import _standalone, key
from plume.layout import make_environment
from plume.page import analyze

_BLOCK = re.compile(r"{% block host_([a-z_]+) %}{% end %}")


def _placeholder(*args, **kwargs):
    raise RuntimeError("Host bindings are not callable during discovery")


def _registrations(module):
    """Only explicit env.globals/filters assignments in literal registration loops."""
    if module is None:
        return
    constants = {
        stmt.targets[0].id: stmt.value
        for stmt in module.body
        if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)
    }
    for fn in module.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name != "hosted_layout":
            continue
        for stmt in fn.body:
            scope = None
            if isinstance(stmt, ast.If):
                test = stmt.test
                if not (
                    isinstance(test, ast.Compare)
                    and len(test.ops) == 1
                    and isinstance(test.ops[0], ast.Eq)
                    and isinstance(test.left, ast.Name)
                    and test.left.id == "name"
                    and (scope := _literal(test.comparators[0]))
                ):
                    continue
            for loop in stmt.body if scope else [stmt]:
                if not isinstance(loop, ast.For) or not isinstance(
                    loop.target, ast.Name
                ):
                    continue
                values = (
                    constants.get(loop.iter.id)
                    if isinstance(loop.iter, ast.Name)
                    else loop.iter
                )
                if not isinstance(values, (ast.Tuple, ast.List)):
                    continue
                for assignment in loop.body:
                    if not isinstance(assignment, ast.Assign):
                        continue
                    target = assignment.targets[0]
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Name)
                        and target.slice.id == loop.target.id
                        and isinstance(target.value, ast.Attribute)
                        and isinstance(target.value.value, ast.Name)
                        and target.value.value.id == "env"
                        and target.value.attr in {"globals", "filters"}
                    ):
                        for item in values.elts:
                            if (name := _literal(item)) and name.isidentifier():
                                yield scope, target.value.attr, name


def _settings(text):
    """Recognize only literal, flat entries in the relevant docs.yaml sections."""
    result = defaultdict(dict)
    section = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            section = line.rstrip().removesuffix(":")
        elif section in {"views", "overrides", "presentation", "theme"}:
            match = re.fullmatch(
                r"  ([\w/-]+): +([\w./-]+|\[[\w, -]*\]) *(?:#.*)?", line
            )
            if match:
                result[section][match[1]] = match[2]
            elif (
                section in {"views", "overrides"}
                or re.match(r"  (layout|templates|overrides):", line)
                and section == "presentation"
                or section == "theme"
                and line.startswith("  templates:")
            ):
                return None
    return result


def _valid(bindings):
    return (
        all(
            isinstance(bindings.get(k), dict)
            for k in ("parents", "slots", "imports", "aliases")
        )
        and all(
            safe_name(path)
            for section in ("parents", "slots", "aliases")
            for path in bindings[section].values()
        )
        and all(
            isinstance(table, dict)
            and all(
                safe_name(path)
                and isinstance(symbols, str)
                and all(s.strip().isidentifier() for s in symbols.split(","))
                for path, symbols in table.items()
            )
            for table in bindings["imports"].values()
        )
    )


def discover(graph, inventory, sources, read):
    files = set(inventory)
    hosts = [
        p
        for p in inventory
        if p.endswith("/site_templates/host.toml") or p == "site_templates/host.toml"
    ]
    if not hosts:
        return None
    if len(hosts) != 1:
        graph.gap(
            graph.node("file", hosts[0], file=hosts[0]),
            "scan one hosted project at a time",
        )
        return None
    host = hosts[0]
    directory = PurePosixPath(host).parent
    config = str(directory.parent / "docs.yaml")
    if config not in files:
        return None
    owner = graph.node("file", host, file=host)
    try:
        bindings = tomllib.loads(read(host) or "")
        if not _valid(bindings):
            graph.gap(owner, "unrecognized host manifest")
            return None
        settings = _settings(read(config) or "")
        if settings is None:
            graph.gap(owner, "nonliteral theme configuration requires host review")
            return None
        layout = settings["presentation"].get("layout")
        packs = [
            p
            for p in inventory
            if layout and p.endswith(f"/themes/{layout}/presentation-pack.json")
        ]
        if len(packs) != 1:
            graph.gap(owner, "layout pack unresolved")
            return None
        pack = PurePosixPath(packs[0]).parent
        metadata = json.loads(read(packs[0]) or "{}")
        if (
            not isinstance(metadata, dict)
            or metadata.get("id") != layout
            or metadata.get("type") != "layout"
        ):
            graph.gap(owner, "invalid layout pack")
            return None
        site = directory.parent
        roots = [site / "templates"]

        def add_pack(root):
            if any(n.startswith(str(root / "templates") + "/") for n in files):
                roots.append(root / "templates")
            roots.append(root)

        overrides = settings["presentation"].get("overrides", "[]")
        for item in overrides.strip("[]").split(","):
            if item.strip():
                root = site / "presentation" / item.strip()
                path = str(root / "presentation-pack.json")
                spec = json.loads(read(path) or "{}") if path in files else None
                if not isinstance(spec, dict) or spec.get("type") != "override":
                    graph.gap(owner, "presentation override unresolved")
                    return None
                if spec.get("templates"):
                    add_pack(root)
        if shadow := settings["theme"].get("templates"):
            if not safe_name(shadow + "/index.html"):
                graph.gap(owner, "invalid template root")
                return None
            roots.append(site / shadow)
        roots.append(site / "theme")
        add_pack(pack)
        roots.append(pack.parents[1] / "catalog" / "_templates")
    except tomllib.TOMLDecodeError, json.JSONDecodeError, RecursionError:
        graph.gap(owner, "invalid host or presentation manifest")
        return None
    theme = Theme(
        graph,
        owner,
        bindings,
        directory,
        read,
        files,
        roots,
        pack,
        sources.get(str(directory / "build.py")),
    )
    theme.registrations = list(_registrations(sources.get(str(directory / "build.py"))))
    views = metadata.get("templates", {})
    if isinstance(views, dict):
        for name, path in (views | settings["views"]).items():
            theme.select(
                "view", name, path, config if name in settings["views"] else packs[0]
            )
    for slug, path in settings["overrides"].items():
        theme.select("override", slug, path, config)
    return theme


class Theme:
    def __init__(
        self, graph, owner, bindings, directory, read, files, roots, pack, builder
    ):
        self.graph, self.owner, self.bindings = graph, owner, bindings
        self.directory, self.read, self.files = directory, read, files
        self.base = str(directory / "pages") + "/"
        self.candidates = defaultdict(list)
        self.pack = pack
        self.inline = set()
        self.special = {}
        # Explicit exceptional destinations are data in the builder, never executable.
        for stmt in builder.body if builder else ():
            if (
                not isinstance(stmt, ast.Assign)
                or _name(stmt.targets[0]) != "SPECIAL"
                or not isinstance(stmt.value, ast.Dict)
            ):
                continue
            for k, v in zip(stmt.value.keys, stmt.value.values, strict=True):
                if (
                    isinstance(v, ast.BinOp)
                    and isinstance(v.op, ast.Div)
                    and (path := _literal(v.right))
                    and safe_name(path)
                ):
                    base = {"ROOT": PurePosixPath("."), "SOURCE": directory}.get(
                        _name(v.left)
                    )
                    if base is not None:
                        self.special[_literal(k)] = str(base / path)
        self.pages = {}
        self.imports = []
        self.views = {}
        html = sorted(n for n in files if n.endswith(".html"))
        for root in roots:
            prefix = str(root) + "/"
            for rel in html:
                if rel.startswith(prefix) and safe_name(name := rel[len(prefix) :]):
                    self.candidates[name].append(rel)
        self.active = {name: paths[0] for name, paths in self.candidates.items()}
        graph.theme_roots = list(map(str, roots))
        graph.theme_candidates = dict(self.candidates)
        self.members = {rel for paths in self.candidates.values() for rel in paths}
        for alias, target in self.bindings["aliases"].items():
            self.link_output(owner, alias, '{% extends "' + target + '" %}\n')

    def resolve(self, name):
        if name in self.active:
            rel = self.active[name]
            return self.graph.node("template", rel, file=rel)
        return None

    def select(self, kind, name, path, file):
        if not safe_name(path):
            self.graph.gap(self.owner, "invalid view declaration")
            return
        node = self.graph.node(kind, name, file=file, template=path)
        if source := self.resolve(path):
            self.graph.edge(source, "selected_by", node, evidence="inferred")
            if kind == "view":
                self.views[name] = path
        else:
            self.graph.gap(node, "unresolved configured template")

    def link_output(self, page, name, body):
        # A matching name alone cannot establish provenance. In particular, never
        # replace a project override with the source of the shadowed default.
        site = self.directory.parent
        if name.startswith("catalog/"):
            targets = [
                self.pack.parents[1]
                / "catalog"
                / "_templates"
                / (name.removeprefix("catalog/") + ".html")
            ]
        elif name.startswith("project/"):
            targets = [site / "templates" / (name.removeprefix("project/") + ".html")]
        elif name in self.special:
            targets = [self.special[name]]
        else:
            targets = [root / (name + ".html") for root in (site / "theme", self.pack)]
        for target in targets:
            output = str(target)
            if output not in self.files or self.read(output) != body:
                self.graph.gap(page, f"missing or changed generated template {output}")
                continue
            node = self.graph.node(
                "template",
                output,
                file=output,
                generated_from=self.graph.nodes[page]["file"],
            )
            self.graph.edge(page, "generates", node, evidence="inferred")
            self.pages[output] = page

    def compile(self, rel, source):
        name = rel[len(self.base) : -len(".plume")]
        graph = self.graph
        page = graph.node("page", rel, file=rel)
        graph.edge(self.owner, "configures", page, evidence="inferred")
        env = make_environment()
        for scope, kind, helper in self.registrations:
            if scope is None or scope == name:
                getattr(env, kind)[helper] = _placeholder
        prefix = []
        if parent := self.bindings["parents"].get(name):
            prefix.append('{% extends "' + parent + '" %}')
            if template := self.resolve(parent):
                graph.edge(template, "parent", page, evidence="inferred")
            else:
                graph.gap(page, "unresolved host parent")
        for path, symbols in self.bindings["imports"].get(name, {}).items():
            prefix.append('{% from "' + path + '" import ' + symbols + " %}")
            for symbol in map(str.strip, symbols.split(",")):
                self.imports.append((page, path, symbol))
                env.globals[symbol] = _placeholder
        result = analyze(source, graph.root / rel, env=env)
        _standalone(graph, rel, result)
        if not result.document or result.layout_source is None:
            return
        body = result.layout_source
        offset = result.document.layout.first_line

        def bind(match):
            slot = match[1]
            line = offset + body.count("\n", 0, match.start())
            if slot == "preamble" and prefix:
                return "\n".join(prefix)
            if path := self.bindings["slots"].get(slot):
                if template := self.resolve(path):
                    graph.edge(template, "fills", page, line, "inferred")
                else:
                    graph.gap(page, f"unresolved slot at line {line}")
                return '{% include "' + path + '" %}'
            path = str(self.directory / "host" / (slot + ".html"))
            if path in self.files:
                graph.edge(
                    graph.node("template", path, file=path),
                    "inlines",
                    page,
                    line,
                    "inferred",
                )
                text = self.read(path) or ""
                if path not in self.inline:
                    graph._links.append((key("template", path), text, 0, ""))
                    self.inline.add(path)
                return text.rstrip()
            graph.gap(page, f"unbound slot at line {line}")
            return match[0]

        linked = _BLOCK.sub(bind, body)
        if prefix and "{% block host_preamble %}{% end %}" not in body:
            linked = "\n".join(prefix) + "\n\n" + linked
        self.link_output(page, name, linked.rstrip("\n") + "\n")

    def bind_handler(self, source, fn, deco, handler):
        """Attach literal view lookups in the enclosing registrar. Do not guess slugs."""
        expr = _kw(deco, "template")
        if isinstance(expr, ast.Name):
            for parent in ast.walk(source):
                if (
                    not isinstance(
                        parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)
                    )
                    or fn not in parent.body
                ):
                    continue
                assignments = [
                    s
                    for s in parent.body
                    if isinstance(s, ast.Assign)
                    and s.lineno < fn.lineno
                    and any(
                        isinstance(t, ast.Name) and t.id == expr.id for t in s.targets
                    )
                ]
                if not assignments:
                    break
                value = assignments[-1].value
                if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
                    value = value.values[0]
                if (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Attribute)
                    and value.func.attr == "get"
                    and _name(value.func.value) == "views"
                    and (name := _literal(_arg(value, 0))) in self.views
                ):
                    self.graph.edge(
                        key("view", name), "renders", handler, deco.lineno, "inferred"
                    )
                    return True
        if _literal(_arg(deco, 0, "path")) == "/" and "home" in self.views:
            calls = list(_calls(fn))
            if any(_name(c.func) == "_render_negotiated_node" for c in calls) and any(
                isinstance(c.func, ast.Attribute)
                and c.func.attr == "get"
                and _name(c.func.value) == "catalog"
                and _literal(_arg(c, 0)) == "/"
                for c in calls
            ):
                self.graph.edge(
                    key("view", "home"), "may_render", handler, deco.lineno, "inferred"
                )
                self.graph.gap(
                    handler, "content metadata and negotiation select the response"
                )
        return False

    def finish(self):
        graph = self.graph
        for page, path, symbol in self.imports:
            rel = self.active.get(path)
            definition = key("def", symbol, rel)
            if rel is None or definition not in graph.nodes:
                graph.gap(page, f"unresolved host import {symbol}")
                continue
            source = graph.nodes[self.pages[rel]]["file"] if rel in self.pages else rel
            origin = key("def", symbol, source)
            if origin not in graph.nodes:
                origin = definition
                source = rel
            component = graph.node(
                "component",
                symbol,
                scope=rel,
                module=rel,
                file=source,
                line=graph.nodes[origin].get("line"),
            )
            graph.edge(origin, "defines", component, evidence="kida")
            graph.edge(component, "imports_component", page, evidence="inferred")

"""Read Kida syntax and literal navigation without rendering application data."""

import re
from html.parser import HTMLParser

from kida import TemplateError, nodes
from kida.lexer import tokenize
from kida.parser import Parser

SUFFIXES = (".html", ".htm", ".kida", ".j2", ".jinja", ".txt", ".md")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_EXPR = re.compile(r"{{[^{}\n]+}}")
_NAMED = re.compile(r"""{{\s*url_for\(\s*['"]([\w.-]+)['"]""")


def safe_name(name):
    return (
        isinstance(name, str)
        and name.endswith(SUFFIXES)
        and all(
            re.fullmatch(r"[\w-][\w.-]*|\{\w+(?::\w+)?\}", part)
            for part in name.split("/")
        )
    )


def _path(expr, scope):
    if isinstance(expr, nodes.Name):
        return scope.get(expr.name, expr.name)
    if isinstance(expr, (nodes.Getattr, nodes.Getitem)):
        parent = _path(expr.obj, scope)
        if not parent:
            return None
        if isinstance(expr, nodes.Getattr):
            return f"{parent}.{expr.attr}"
        if isinstance(expr.key, nodes.Const):
            value = expr.key.value
            if type(value) is int:
                return parent + "[]"
            if isinstance(value, str) and _IDENT.fullmatch(value):
                return f"{parent}.{value}"
    return None


def template(graph, rel, source, resolve):
    """Resolve names against an inventory only. A template never chooses files to open."""
    root = graph.node("template", rel, file=rel)
    try:
        tree = Parser(tokenize(source), name=rel, source=source).parse()
    except (TemplateError, ValueError, RecursionError) as exc:
        graph.gap(root, "Kida syntax unavailable")
        graph.diagnostics.append(
            dict(
                file=rel,
                code="kida",
                severity="error",
                line=getattr(exc, "lineno", None),
            )
        )
        return

    syntax(graph, rel, tree, resolve)
    # The authored layout and its inline host snippets already supply markup
    # with original line numbers. Avoid reporting every generated link twice.
    if not graph.nodes[root].get("generated_from", "").endswith(".plume"):
        graph._links.append((root, source, 0, ""))


def syntax(graph, rel, tree, resolve):
    root = graph.node("template", rel, file=rel)

    def visit(node, owner, scope):
        if isinstance(node, (nodes.Def, nodes.Block)):
            child = graph.node(
                "def" if isinstance(node, nodes.Def) else "block",
                node.name,
                scope=rel,
                file=rel,
                line=node.lineno,
            )
            graph.edge(child, "declared_in", owner, evidence="kida")
            owner = child
            if isinstance(node, nodes.Def):
                scope = {**scope, **{p.name: None for p in node.params}}
        if isinstance(
            node, (nodes.Extends, nodes.Import, nodes.FromImport, nodes.Include)
        ):
            expr = node.template
            ref = resolve(expr.value) if isinstance(expr, nodes.Const) else None
            if ref:
                relation = (
                    "extends"
                    if isinstance(node, nodes.Extends)
                    else ("includes" if isinstance(node, nodes.Include) else "imports")
                )
                graph.edge(
                    graph.node("template", ref, file=ref),
                    relation,
                    owner,
                    node.lineno,
                    "kida",
                )
            else:
                graph.gap(
                    owner, f"dynamic or unresolved template at line {node.lineno}"
                )
            return
        if isinstance(node, nodes.For) and isinstance(node.target, nodes.Name):
            visit(node.iter, owner, scope)
            seq = _path(node.iter, scope)
            inner = {**scope, node.target.name: seq + "[]" if seq else None}
            for child in node.body:
                visit(child, owner, inner)
            for child in node.empty:
                visit(child, owner, scope)
            if node.test:
                visit(node.test, owner, inner)
            return
        if isinstance(node, nodes.Filter):
            for app_scope in graph.scopes(owner) or ("",):
                graph.edge(
                    graph.node("filter", node.name, scope=app_scope),
                    "filters",
                    owner,
                    node.lineno,
                    "kida",
                )
        if isinstance(node, nodes.FuncCall) and isinstance(node.func, nodes.Name):
            if (
                node.func.name == "url_for"
                and node.args
                and isinstance(node.args[0], nodes.Const)
            ):
                named_link(graph, owner, node.args[0].value, node.lineno)
            for child in node.iter_child_nodes():
                if child is not node.func:
                    visit(child, owner, scope)
            return
        if isinstance(node, (nodes.Name, nodes.Getattr, nodes.Getitem)):
            name = _path(node, scope)
            if name:
                data = graph.node("context", name, scope=rel, file=rel)
                graph.edge(data, "reads", owner, node.lineno, "kida")
                if "." in name or "[" in name:
                    base = re.split(r"[.\[]", name)[0]
                    graph.edge(
                        graph.node("context", base, scope=rel, file=rel),
                        "contains",
                        data,
                        evidence="inferred",
                    )
                return
            if isinstance(node, nodes.Getitem):
                graph.gap(owner, f"dynamic item at line {node.lineno}")
        for child in node.iter_child_nodes():
            visit(child, owner, scope)

    visit(tree, root, {})


def named_link(graph, owner, name, line):
    if isinstance(name, str):
        graph._named_links.append((owner, name, line))


class _Links(HTMLParser):
    def __init__(self, graph, owner, offset, prefix):
        super().__init__()
        self.graph = graph
        self.owner = owner
        self.source_offset = offset
        self.prefix = prefix

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        line = self.getpos()[0] + self.source_offset
        for attr, value in attrs:
            if not value:
                continue
            if tag == "a" and attr == "href":
                method = "GET"
            elif tag == "form" and attr == "action":
                method = (fields.get("method") or "get").upper()
            elif attr in ("hx-get", "hx-post", "hx-patch", "hx-put", "hx-delete"):
                method = attr[3:].upper()
            elif attr in ("src", "href"):
                path = value.split("?", 1)[0]
                assets = {
                    asset
                    for scope in self.graph.scopes(self.owner) or ("",)
                    for asset in self.graph.served_assets.get((scope, path), ())
                }
                if path in self.graph.assets:
                    assets.add(self.graph.assets[path])
                for asset in assets:
                    self.graph.edge(asset, "used_by", self.owner, line, "inferred")
                continue
            else:
                continue
            if _NAMED.match(value):
                continue  # resolved by Kida's expression visitor
            path = _EXPR.sub("{}", value).split("?", 1)[0].split("#", 1)[0]
            if not path.startswith("/") or path.startswith("//"):
                continue
            path = self.prefix + path if path != "/" else self.prefix or "/"
            matches = self.graph.targets(method, path, self.graph.scopes(self.owner))
            for key in matches:
                self.graph.edge(
                    self.owner,
                    "links_to" if attr == "href" else "submits_to",
                    key,
                    line,
                    "inferred",
                    reference=True,
                )
            if not matches and "{" not in path:
                if (
                    tag == "form"
                    and attr == "action"
                    and method in {"GET", "POST"}
                    and (
                        alternate := self.graph.targets(
                            "GET" if method == "POST" else "POST",
                            path,
                            self.graph.scopes(self.owner),
                        )
                    )
                ):
                    self.graph._method_mismatches[self.owner, line].update(alternate)
                self.graph.gap(
                    self.owner, f"unresolved local {method} target at line {line}"
                )


def markup(graph, owner, source, offset=0, prefix=""):
    parser = _Links(graph, owner, offset, prefix)
    try:
        parser.feed(source)
        parser.close()
    except AssertionError, ValueError:
        graph.gap(owner, "incomplete HTML link analysis")

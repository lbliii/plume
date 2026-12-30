"""Infer file ownership from independent source, rendered and selector evidence."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

import esprima
import tinycss2

from plume import validate
from plume.modules import component_graph, route_components
from plume.roundtrip import digest, separate_output, snapshot, write
from plume.routes import RouteTree
from plume.site import PUBLIC, SITE

LIMIT = 2 * 1024 * 1024
_LITERAL = re.compile(r"^[a-zA-Z_][\w-]*$")


class _Markers(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.names = set()
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "class" and value:
                self.names.update("." + v for v in value.split() if _LITERAL.fullmatch(v))
            elif name == "id" and value and _LITERAL.fullmatch(value):
                self.names.add("#" + value)
            elif name.startswith("data-") and _LITERAL.fullmatch(name):
                self.names.add("[" + name + "]")


def selector_groups(tokens, reasons):
    # A comma is a disjunction. Each branch needs a positive, exclusive
    # marker. Never take anchors from :not(), :has(), :is() or strings.
    group = set()
    for i, token in enumerate(tokens):
        if token.type == "literal" and token.value == ",":
            yield group
            group = set()
        elif (
            token.type == "literal"
            and token.value == "."
            and i + 1 < len(tokens)
            and tokens[i + 1].type == "ident"
        ):
            group.add("." + tokens[i + 1].value)
        elif token.type == "hash" and token.is_identifier:
            group.add("#" + token.value)
        elif token.type == "[] block":
            parts = [t for t in token.content if t.type not in ("whitespace", "comment")]
            if parts and parts[0].type == "ident" and parts[0].value.startswith("data-"):
                group.add("[" + parts[0].value + "]")
        elif token.type == "error":
            reasons.add("invalid-selector")
    yield group


class _Evidence:
    def __init__(self, tree, urls):
        deps = component_graph(tree)
        self.routes = defaultdict(set)
        self.sources = defaultdict(set)
        self.observed = defaultdict(set)
        self.markup_references = set()
        self.url_count = len(urls)
        names = set(tree.site.styles + tree.site.scripts)
        for url in urls:
            for f in route_components(tree, url, deps):
                self.routes[f].add(url)
            body = tree.render(url, document=False)
            self.markup_references.update(n for n in names if n in body)
            for name in _Markers(body).names:
                self.observed[name].add(url)
        modules = {c.file: c.module for c in tree.catalog.components.values()}
        for group in [*deps, *tree._pages]:
            if group in deps:
                text = tree.catalog.sources[modules[group]]
            else:
                text = tree.page(group).document.layout.source
            # Drop template expressions, retaining literal markup in conditional branches.
            text = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", "?", text, flags=re.DOTALL)
            for name in _Markers(text).names:
                self.sources[name].add(group)

    def match(self, anchors):
        candidates = {}
        for a in anchors:
            if len(self.sources[a]) != 1:
                continue
            owner = next(iter(self.sources[a]))
            routes = self.routes.get(owner)
            if routes and len(routes) < self.url_count and self.observed[a] and self.observed[a] <= routes:
                candidates[a] = owner
        return candidates


@dataclass
class _Unit:
    line: int
    end: int
    column: int
    owners: set = field(default_factory=set)
    anchors: set = field(default_factory=set)
    reasons: set = field(default_factory=set)
    calls: set = field(default_factory=set)
    name: str | None = None
    guards: int = 0

    def selector(self, tokens, evidence):
        for group in selector_groups(tokens, self.reasons):
            self.branch(group, evidence)

    def branch(self, group, evidence):
        choices = evidence.match(group)
        if not choices:
            self.reasons.add("no-exclusive-marker")
        elif len(set(choices.values())) > 1:
            self.reasons.add("multiple-components")
        else:
            self.owners.update(choices.values())
            self.anchors.update(choices)

    def row(self):
        return {
            "line": self.line,
            "end": self.end,
            "column": self.column,
            "components": sorted(self.owners),
            "markers": sorted(self.anchors),
            "reasons": sorted(self.reasons),
            "guards": self.guards,
        }


def _css(text, evidence):
    def walk(rules, depth):
        if depth > 32:
            raise ValueError("deep CSS nesting")
        for rule in rules:
            if (
                rule.type == "at-rule"
                and rule.lower_at_keyword in ("media", "supports", "container")
                and rule.content is not None
            ):
                yield from walk(
                    tinycss2.parse_rule_list(rule.content, skip_comments=True, skip_whitespace=True),
                    depth + 1,
                )
                continue
            unit = _Unit(rule.source_line, rule.source_line, rule.source_column)
            if rule.type == "qualified-rule":
                unit.selector(rule.prelude, evidence)
                if rule.content:
                    unit.end = rule.content[-1].source_line
                props = tinycss2.parse_declaration_list(
                    rule.content, skip_comments=True, skip_whitespace=True
                )
                if not props or any(
                    d.type != "declaration" or any(t.type in ("{} block", "error") for t in d.value)
                    for d in props
                ):
                    unit.reasons.add("unsupported-rule")
            else:
                unit.reasons.add("global-or-opaque-rule")
            yield unit

    return list(walk(tinycss2.parse_stylesheet(text, skip_comments=True, skip_whitespace=True), 0))


def _nodes(ast):
    stack = [ast]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
        elif isinstance(node, dict) and "type" in node:
            yield node
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))


def _method(node):
    if node.get("type") == "MemberExpression" and not node.get("computed"):
        return node["property"].get("name")
    return None


def _aliases(ast):
    # Only simple constant query wrappers, e.g. const all=(s,e=document)=>[...e.querySelectorAll(s)].
    for stmt in ast:
        if stmt["type"] != "VariableDeclaration" or stmt["kind"] != "const":
            continue
        for decl in stmt["declarations"]:
            fn = decl.get("init") or {}
            if (
                fn.get("type") != "ArrowFunctionExpression"
                or not fn["params"]
                or decl["id"]["type"] != "Identifier"
            ):
                continue
            body = fn["body"]
            if (
                body["type"] == "ArrayExpression"
                and len(body["elements"]) == 1
                and (body["elements"][0] or {}).get("type") == "SpreadElement"
            ):
                body = body["elements"][0]["argument"]
            if (
                body["type"] == "CallExpression"
                and _method(body["callee"]) in ("querySelector", "querySelectorAll")
                and len(body["arguments"]) == 1
                and fn["params"][0].get("name")
                and body["arguments"][0].get("name") == fn["params"][0]["name"]
            ):
                yield decl["id"]["name"]


def _negative_tests(stmt):
    # Only a direct negated query inside the conjunctive test of an if.
    # It supplies no positive evidence, and cannot qualify a unit by itself.
    for node in _nodes(stmt):
        if node["type"] != "IfStatement":
            continue
        stack = [node["test"]]
        while stack:
            part = stack.pop()
            if part["type"] == "LogicalExpression" and part["operator"] == "&&":
                stack.extend((part["left"], part["right"]))
            elif part["type"] == "UnaryExpression" and part["operator"] == "!":
                yield id(part["argument"])


def _js(ast, evidence, aliases):
    units = []
    functions = {s["id"]["name"] for s in ast if s["type"] == "FunctionDeclaration"}
    for stmt in ast:
        loc = stmt["loc"]
        unit = _Unit(loc["start"]["line"], loc["end"]["line"], loc["start"]["column"] + 1)
        units.append(unit)
        if stmt["type"] == "FunctionDeclaration":
            unit.name = stmt["id"]["name"]
        guards = set(_negative_tests(stmt))
        for node in _nodes(stmt):
            kind = node["type"]
            if kind in (
                "NewExpression",
                "ImportExpression",
                "WithStatement",
                "UpdateExpression",
                "AwaitExpression",
            ):
                unit.reasons.add("effect-or-dynamic-code")
            if kind == "AssignmentExpression" and _method(node["left"]) not in (
                "onclick",
                "onfocus",
                "oninput",
                "onchange",
            ):
                unit.reasons.add("write-outside-handler-binding")
            if kind != "CallExpression":
                continue
            callee = node["callee"]
            name = callee.get("name")
            method = _method(callee)
            if name in functions:
                unit.calls.add(name)
            elif name in aliases or method in (
                "closest",
                "matches",
                "querySelector",
                "querySelectorAll",
                "getElementById",
            ):
                arg = node["arguments"][0] if node["arguments"] else {}
                literal = arg.get("value")
                if arg.get("type") != "Literal" or not isinstance(literal, str):
                    unit.reasons.add("dynamic-selector")
                elif id(node) in guards:
                    unit.guards += 1
                else:
                    value = ("#" if method == "getElementById" else "") + literal
                    unit.selector(tinycss2.parse_component_value_list(value), evidence)
            elif method not in (
                "addEventListener",
                "removeEventListener",
                "toggle",
                "contains",
                "add",
                "remove",
                "setAttribute",
                "getAttribute",
                "focus",
                "preventDefault",
                "stopPropagation",
            ):
                unit.reasons.add("unknown-call")
    by_name = {u.name: u for u in units if u.name}
    for u in units:
        work = list(u.calls)
        seen = set()
        while work:
            key = work.pop()
            if key in seen:
                continue
            seen.add(key)
            called = by_name[key]
            u.owners.update(called.owners)
            u.anchors.update(called.anchors)
            u.reasons.update(called.reasons)
            work.extend(called.calls)
        if not u.owners:
            u.reasons.add("no-local-query")
    return units


def _scripts(site):
    for name in dict.fromkeys(site.scripts):
        src = site.assets[PUBLIC + name]
        if len(src) <= LIMIT:
            try:
                body = esprima.parseScript(src.decode(), {"loc": True}).toDict()["body"]
                yield name, body
            except esprima.Error, ValueError, RecursionError, IndexError, OverflowError:
                pass


def _runtime_markers(ast):
    """A literal added by client code is not exclusive to the template declaring it."""
    for node in _nodes(ast):
        values = []
        key = None
        if node["type"] == "CallExpression":
            callee = node["callee"]
            args = node["arguments"]
            if _method(callee) == "setAttribute" and len(args) == 2:
                key = args[0].get("value")
                values = args[1:]
            elif _method(callee) in ("add", "toggle", "replace") and _method(callee["object"]) == "classList":
                key = "class"
                values = args
        if node["type"] == "AssignmentExpression":
            key = _method(node["left"])
            values = [node["right"]]
        if isinstance(key, str) and key.startswith("data-"):
            yield "[" + key + "]"
        for arg in values:
            value = arg.get("value")
            if not isinstance(value, str):
                continue
            if key in ("class", "className"):
                for part in value.split():
                    yield "." + part
            elif key == "id":
                yield "#" + value


def _classify(tree, evidence):
    site = tree.site
    scripts = dict(_scripts(site))
    for ast in scripts.values():
        for marker in _runtime_markers(ast):
            evidence.sources[marker].add("runtime")
    aliases = set()
    declared = site.delivery.get("owners", {})
    for name in dict.fromkeys(site.styles + site.scripts):
        raw = site.assets[PUBLIC + name]
        units = []
        if len(raw) <= LIMIT:
            try:
                if name.endswith(".css"):
                    units = _css(raw.decode(), evidence)
                elif name in scripts:
                    aliases.update(_aliases(scripts[name]))
                    units = _js(scripts[name], evidence, aliases)
            except ValueError, RecursionError:
                units = []
        rows = [u.row() for u in units]
        reasons = {reason for u in units for reason in u.reasons}
        if name.endswith(".js"):
            # A declaration used by a sibling script has a broader contract.
            globals_used = {u.name for u in units if u.name}
            for stmt in scripts.get(name, ()):
                if stmt["type"] == "VariableDeclaration":
                    globals_used.update(
                        d["id"]["name"] for d in stmt["declarations"] if d["id"]["type"] == "Identifier"
                    )
            if any(
                f.encode() in site.assets[PUBLIC + n] for f in globals_used for n in site.scripts if n != name
            ):
                reasons.add("cross-script-reference")
        if not units:
            reasons.add("opaque-or-empty")
        if name.endswith(".js") and len(scripts) != len(set(site.scripts)):
            reasons.add("incomplete-script-graph")
        if name in evidence.markup_references:
            reasons.add("markup-reference")
        if any(name.encode() in v for k, v in site.assets.items() if k != PUBLIC + name):
            reasons.add("other-public-reference")
        owners = sorted({owner for u in units for owner in u.owners})
        if len(owners) > 1:
            reasons.add("multiple-components")
        eligible = len(owners) == 1 and not reasons
        status = "script-review" if eligible and name.endswith(".js") else "suggest" if eligible else "shared"
        if name in declared:
            status = "declared"
        assigned = declared.get(name, owners if eligible else [])
        reached = set().union(*(evidence.routes.get(owner, set()) for owner in assigned))
        yield {
            "asset": name,
            "sha256": digest(raw),
            "status": status,
            "owners": owners if eligible else [],
            "declared": declared.get(name, []),
            "reasons": sorted(reasons),
            "units": rows,
            "routes": sorted(reached),
        }


@validate.json_snapshot()
def infer(root, *, out=None, include_scripts=False):
    root = Path(root)
    before = snapshot(root)
    tree = RouteTree.load(root)
    if not tree.site.document or any(r.params for r in tree.routes) or tree.has_live or tree.has_posts:
        raise ValueError("Ownership inference requires a fixed-route public document app")
    if any(i.severity == "error" for i in tree.check()):
        raise ValueError("Resolve plume check errors before inferring owners")
    urls = sorted(tree.urls()[0])
    evidence = _Evidence(tree, urls)
    assets = list(_classify(tree, evidence))
    inferred = {
        a["asset"]: a["owners"]
        for a in assets
        if a["status"] == "suggest" or (include_scripts and a["status"] == "script-review")
    }
    if snapshot(root) != before:
        raise ValueError("Source changed during inference")
    if out is not None:
        _stage(root, Path(out), before, inferred)
    return {
        "version": 1,
        "ok": True,
        "routes": urls,
        "assets": assets,
        "owners": inferred,
        "components": {k: sorted(v) for k, v in sorted(evidence.routes.items())},
        "source_digest": digest(json.dumps({k: digest(v) for k, v in before.items()}).encode()),
        "staged": out is not None,
    }


def _stage(root, out, before, inferred):
    from plume.delivery import plan_tree

    separate_output(root, out)
    if out.exists() or out.is_symlink():
        raise ValueError("Expected a fresh output directory")
    data = before.copy()
    if inferred:
        config = json.loads(data[SITE])
        config.setdefault("delivery", {}).setdefault("owners", {}).update(inferred)
        data[SITE] = (json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "app"
        write(stage, data)
        tree = RouteTree.load(stage)
        if any(i.severity == "error" for i in tree.check()):
            raise ValueError("Inferred projection failed validation")
        plan = plan_tree(tree)
        if any(d["action"] == "omit" and d["owner"].removeprefix(PUBLIC) in inferred for d in plan.decisions):
            raise ValueError("A proposed owner unexpectedly has no reachable route")
        if snapshot(root) != before or out.exists() or out.is_symlink():
            raise ValueError("Source or destination changed")
        stage.rename(out)


def html_report(report):
    data = (
        json.dumps(report, ensure_ascii=True, sort_keys=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return (
        files("plume").joinpath("ownership.html").read_text(encoding="utf-8").replace("__PLUME_DATA__", data)
    )


def summary(report):
    if not report["ok"]:
        return report["error"]
    lines = [f"{len(report['routes'])} routes, {len(report['assets'])} assets"]
    for a in report["assets"]:
        match = ", ".join(a["declared"] or a["owners"]) or "shared"
        lines.append(f"{a['asset']} → {match} ({a['status']})")
        if a["status"] == "shared":
            groups = defaultdict(int)
            for unit in a["units"]:
                if not unit["reasons"] and len(unit["components"]) == 1:
                    groups[unit["components"][0]] += 1
            for component, count in sorted(groups.items()):
                lines.append(f"  {component} · {count} local candidates")
        elif a["routes"]:
            lines.append("  " + ", ".join(a["routes"]))
    if report["staged"]:
        lines.append("Staged a separate editable app. Review before using --optimize.")
    if any(a["status"] == "script-review" and a["asset"] not in report["owners"] for a in report["assets"]):
        lines.append("Script candidates require review. Use --include-scripts to include them.")
    return "\n".join(lines)

"""Read authored CSS without resolving URLs, evaluating selectors or running a browser."""

import re
from collections import defaultdict
from html.parser import HTMLParser

import tinycss2

from plume._design_literals import family, literals
from plume._design_review import Review, branches

_HEX = re.compile(r"(?:[a-f0-9]{3,4}|[a-f0-9]{6}|[a-f0-9]{8})", re.IGNORECASE)
_COLORS = {"rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch", "color"}
_SKIP = {"skip_comments": True, "skip_whitespace": True}


def _values(tokens):
    for token in tokens:
        if token.type == "function":
            if token.lower_name == "var":
                args = [a for a in token.arguments if a.type not in {"whitespace", "comment"}]
                if args and args[0].type == "ident" and args[0].value.startswith("--"):
                    fallback = len(args) > 1 and args[1] == ","
                    yield "reference", args[0].value, token, fallback
                    # A literal fallback is deliberate. Nested var() still has a dependency.
                    for item in _values(args[2:]):
                        if item[0] == "reference":
                            yield item
            elif token.lower_name != "url":
                nested = list(_values(token.arguments))
                if token.lower_name in _COLORS and not nested:
                    yield "color", token.serialize(), token, False
                yield from nested
        elif token.type == "hash" and _HEX.fullmatch(token.value):
            yield "color", token.serialize(), token, False
        elif token.type == "() block":
            yield from _values(token.content)


class Styles:
    def __init__(self):
        self.review = Review()
        self.tokens = defaultdict(list)
        self.references = defaultdict(list)
        self.queries = []
        self.findings = []
        self.errors = []

    def read(self, file, text, offset=0, inline=False):
        def location(token):
            return {"file": file, "line": offset + token.source_line, "column": token.source_column}

        def walk(rules, selector="", conditions=(), targets=()):
            if targets:
                self.review.block(targets, conditions, rules, location)
            for rule in rules:
                if rule.type == "error":
                    self.errors.append(dict(**location(rule), message=rule.message))
                elif rule.type == "declaration":
                    prop = rule.name
                    context = {"selector": selector, "conditions": list(conditions)}
                    custom = prop.startswith("--")
                    if custom:
                        self.tokens[prop].append(
                            dict(
                                **location(rule),
                                **context,
                                value=tinycss2.serialize(rule.value).strip(),
                                important=rule.important,
                            )
                        )
                    descriptor = any(
                        c.startswith(("@font-face", "@property ", "@counter-style ")) for c in conditions
                    )
                    if not custom and not descriptor:
                        if stack := family(rule.lower_name, rule.value):
                            first, last = stack
                            value = tinycss2.serialize(
                                rule.value[rule.value.index(first) : rule.value.index(last) + 1]
                            )
                            self.findings.append(
                                dict(
                                    **location(first),
                                    **context,
                                    property=prop,
                                    code="literal-family",
                                    value=value,
                                )
                            )
                        for kind, token in literals(rule.lower_name, rule.value):
                            self.findings.append(
                                dict(
                                    **location(token),
                                    **context,
                                    property=prop,
                                    code="literal-" + kind,
                                    value=token.serialize(),
                                )
                            )
                    for kind, value, token, fallback in _values(rule.value):
                        data = dict(**location(token), **context, property=prop)
                        if kind == "reference":
                            self.references[value].append(dict(**data, fallback=fallback))
                            if custom and prop == value:
                                self.findings.append(dict(**data, code="self-reference", value=value))
                        elif not custom and not descriptor:
                            self.findings.append(dict(**data, code="literal-color", value=value))
                elif rule.type in {"qualified-rule", "at-rule"} and rule.content is not None:
                    label = tinycss2.serialize(rule.prelude).strip()
                    if rule.type == "at-rule":
                        name = rule.lower_at_keyword
                        clause = f"@{name} {label}".strip()
                        if name in {"media", "container"}:
                            self.queries.append(dict(**location(rule), query=clause))
                        child, scopes = selector, (*conditions, clause)
                        names = targets
                    else:
                        child, scopes = f"{selector} {label}".strip(), conditions
                        names = tuple(branches(rule.prelude))
                        # Do not expand the Cartesian product of nested selector lists.
                        if selector:
                            names = (
                                tuple(targets[0] + (s[1:] if s.startswith("&") else " " + s) for s in names)
                                if len(targets) == 1
                                else ()
                            )
                        if any("keyframes " in c for c in conditions):
                            names = ()
                    walk(tinycss2.parse_blocks_contents(rule.content, **_SKIP), child, scopes, names)

        if inline:
            walk(tinycss2.parse_blocks_contents(text, **_SKIP), "[style]")
        else:
            walk(tinycss2.parse_stylesheet(text, **_SKIP))

    def report(self):
        findings = list(self.findings)
        for name, uses in self.references.items():
            if name not in self.tokens:
                for use in uses:
                    if not use["fallback"]:
                        findings.append(dict(**use, code="unresolved-token", value=name))
        return {
            "tokens": [
                {
                    "name": name,
                    "definitions": self.tokens.get(name, []),
                    "references": self.references.get(name, []),
                }
                for name in sorted(self.tokens.keys() | self.references.keys())
            ],
            "queries": self.queries,
            "reviews": sorted(
                self.review.issues(self.tokens, self.references),
                key=lambda r: (r["file"], r["line"], r["column"]),
            ),
            "findings": sorted(findings, key=lambda f: (f["file"], f["line"], f["column"])),
        }


class EmbeddedStyles(HTMLParser):
    """Keep source lines for static style attributes and style elements."""

    def __init__(self, styles, file, offset):
        super().__init__(convert_charrefs=False)
        self.styles = styles
        self.file = file
        self.line_offset = offset
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        self.in_style = tag == "style"
        line, col = self.getpos()
        self.styles.review.control(
            tag, dict(attrs), dict(file=self.file, line=self.line_offset + line, column=col + 1)
        )
        for name, value in attrs:
            if name == "style" and value and ":" in value and "{%" not in value:
                raw = self.get_starttag_text()
                before = raw.partition(value)[0]
                self.styles.read(
                    self.file,
                    re.sub(
                        r"\{\{.*?\}\}",
                        lambda m: "plume-dynamic" + "\n" * m[0].count("\n"),
                        value,
                        flags=re.DOTALL,
                    ),
                    self.line_offset + self.getpos()[0] - 1 + before.count("\n"),
                    inline=True,
                )

    def handle_data(self, data):
        if self.in_style and "{{" not in data and "{%" not in data:
            self.styles.read(self.file, data, self.line_offset + self.getpos()[0] - 1)

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

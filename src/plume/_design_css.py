"""Read authored CSS without resolving URLs, evaluating selectors or running a browser."""

import re
from collections import defaultdict
from html.parser import HTMLParser

import tinycss2

from plume._css_syntax import values, walk
from plume._design_literals import family, literals
from plume._design_review import Review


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

        def review(targets, conditions, rules):
            self.review.block(targets, conditions, rules, location)

        for rule, scope, _ in walk(text, inline=inline, block=review):
            conditions = scope.conditions
            selector = " ".join(scope.selectors)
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
                for kind, value, token, fallback in values(rule.value):
                    data = dict(**location(token), **context, property=prop)
                    if kind == "reference":
                        self.references[value].append(dict(**data, fallback=fallback))
                        if custom and prop == value:
                            self.findings.append(dict(**data, code="self-reference", value=value))
                    elif not custom and not descriptor:
                        self.findings.append(dict(**data, code="literal-color", value=value))
            elif (
                rule.type == "at-rule"
                and rule.content is not None
                and rule.lower_at_keyword in {"media", "container"}
            ):
                self.queries.append(dict(**location(rule), query=conditions[-1]))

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
        if review := getattr(self.styles, "review", None):
            review.control(
                tag, dict(attrs), {"file": self.file, "line": self.line_offset + line, "column": col + 1}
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

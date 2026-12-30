"""One CSS syntax walk for design review and the editable source graph."""

import re
from dataclasses import dataclass

import tinycss2

from plume._design_review import branches

_SKIP = {"skip_comments": True, "skip_whitespace": True}


@dataclass(frozen=True)
class Scope:
    selectors: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()

    def child(self, rule):
        label = tinycss2.serialize(rule.prelude).strip()
        if rule.type == "at-rule":
            clause = f"@{rule.lower_at_keyword} {label}".strip()
            return Scope(self.selectors, (*self.conditions, clause), self.targets)
        names = tuple(branches(rule.prelude))
        # Never expand the Cartesian product of nested selector lists.
        if self.selectors:
            names = (
                tuple(self.targets[0] + (s[1:] if s.startswith("&") else " " + s) for s in names)
                if len(self.targets) == 1
                else ()
            )
        if any("keyframes " in c for c in self.conditions):
            names = ()
        return Scope((*self.selectors, label), self.conditions, names)


def walk(tokens, *, inline=False, block=None):
    """Visit rules and declarations in source order, including nested at-rules."""

    def visit(items, scope, parent):
        if block and scope.targets:
            block(scope.targets, scope.conditions, items)
        for item in items:
            if item.type in {"qualified-rule", "at-rule"}:
                child = scope.child(item)
                yield item, child, parent
                if item.content is not None:
                    yield from visit(tinycss2.parse_blocks_contents(item.content, **_SKIP), child, item)
            else:
                yield item, scope, parent

    if inline:
        yield from visit(tinycss2.parse_blocks_contents(tokens, **_SKIP), Scope(("[style]",)), None)
    else:
        yield from visit(tinycss2.parse_stylesheet(tokens, **_SKIP), Scope(), None)


_HEX = re.compile(r"(?:[a-f0-9]{3,4}|[a-f0-9]{6}|[a-f0-9]{8})", re.IGNORECASE)
_COLORS = {"rgb", "rgba", "hsl", "hsla", "hwb", "lab", "lch", "oklab", "oklch", "color"}


def values(tokens):
    for token in tokens:
        if token.type == "function":
            if token.lower_name == "var":
                args = [a for a in token.arguments if a.type not in {"whitespace", "comment"}]
                if args and args[0].type == "ident" and args[0].value.startswith("--"):
                    fallback = len(args) > 1 and args[1] == ","
                    yield "reference", args[0].value, token, fallback
                    # A literal fallback is deliberate. Nested var() still has a dependency.
                    for item in values(args[2:]):
                        if item[0] == "reference":
                            yield item
            elif token.lower_name != "url":
                nested = list(values(token.arguments))
                if token.lower_name in _COLORS and not nested:
                    yield "color", token.serialize(), token, False
                yield from nested
        elif token.type == "hash" and _HEX.fullmatch(token.value):
            yield "color", token.serialize(), token, False
        elif token.type in {"() block", "[] block", "{} block"}:
            yield from values(token.content)

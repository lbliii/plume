"""Classify authored design values by CSS grammar, independent of the app's palette."""

import re

from tinycss2.color3 import parse_color

_SPACE = re.compile(
    r"(?:(?:scroll-)?(?:margin|padding)|inset)(?:-[a-z-]+)?|(?:column-|row-)?gap|border-spacing|text-indent"
)
_STROKE = re.compile(
    r"(?:border(?:-[a-z-]+)?|outline(?:-width|-offset)?|stroke-width|text-decoration(?:-thickness)?|text-underline-offset|column-rule(?:-width)?)"
)
_TYPE = {
    "font-size": "type-size",
    "line-height": "leading",
    "letter-spacing": "tracking",
    "word-spacing": "tracking",
    "font-weight": "weight",
}
_TIME = {
    "animation",
    "transition",
    "transition-delay",
    "transition-duration",
    "animation-delay",
    "animation-duration",
}
_PAINT = {
    "background",
    "background-image",
    "color",
    "fill",
    "stroke",
    "box-shadow",
    "text-shadow",
    "filter",
    "caret-color",
    "accent-color",
    "scrollbar-color",
    "text-decoration",
    "outline",
    "column-rule",
}
_CSS_WIDE = {"initial", "inherit", "unset", "revert", "revert-layer", "normal", "none", "auto"}
_EASINGS = {"ease", "ease-in", "ease-out", "ease-in-out", "linear"}


def _kind(prop):
    if _SPACE.fullmatch(prop):
        return "space"
    if prop.endswith("radius") and prop.startswith("border"):
        return "radius"
    if _STROKE.fullmatch(prop):
        return "stroke"
    if prop in ("box-shadow", "text-shadow"):
        return "shadow"
    if prop in _TYPE:
        return _TYPE[prop]
    if prop in ("font", "font-family"):
        return "font"
    if prop in _TIME or prop in ("transition-timing-function", "animation-timing-function"):
        return "motion"
    if prop in ("opacity", "fill-opacity", "stroke-opacity"):
        return "opacity"
    if prop == "z-index":
        return "layer"
    if prop in ("min-height", "min-width", "min-block-size", "min-inline-size"):
        return "minimum"
    return None


def literals(prop, tokens):
    """Report percentage radii, skipping layout percentages, resets and var() fallbacks."""
    if prop in {"width", "height", "inline-size", "block-size"}:
        items = [t for t in tokens if t.type not in {"comment", "whitespace"}]
        if (
            len(items) == 1
            and items[0].type == "dimension"
            and items[0].value
            and items[0].lower_unit in {"px", "em", "rem"}
        ):
            yield "size", items[0]
        return
    kind = _kind(prop)
    paint = prop in _PAINT or prop.endswith("-color") or prop.startswith("border")
    if not paint and not kind:
        return
    leading = False
    for token in tokens:
        if token.type == "literal" and token.value == "/" and prop == "font":
            leading = True
        elif token.type == "ident":
            ident = token.lower_value
            if ident in _CSS_WIDE:
                continue
            if paint and ident not in {"transparent", "currentcolor"} and parse_color(ident) is not None:
                yield "color", token
            elif kind == "motion" and ident in _EASINGS:
                yield "easing", token
            elif kind in {"weight", "font"} and ident in {"bold", "bolder", "lighter"}:
                yield "weight", token
        elif token.type == "function":
            if token.lower_name in {"var", "url", "env", "attr"}:
                continue
            if kind == "motion" and token.lower_name in {"cubic-bezier", "linear", "steps"}:
                yield "easing", token
            elif token.lower_name in {"calc", "clamp", "max", "min", "round", "abs"}:
                yield from literals("line-height" if leading else prop, token.arguments)
            elif paint and (
                token.lower_name in {"light-dark", "color-mix", "drop-shadow"}
                or token.lower_name.endswith("gradient")
            ):
                yield from literals("color", token.arguments)
        elif token.type == "() block":
            yield from literals(prop, token.content)
        elif token.type == "percentage" and token.value and kind == "radius":
            yield "radius", token
        elif token.type == "dimension" and token.value and kind:
            unit = token.lower_unit
            if kind == "motion":
                if unit in ("s", "ms"):
                    yield "duration", token
            elif unit in {"px", "pt", "pc", "em", "rem", "ex", "ch", "lh", "rlh", "cm", "mm", "in"}:
                yield ("leading" if leading else "type-size" if kind == "font" else kind), token
        elif token.type == "number" and token.value:
            if kind == "font":
                if leading and token.value != 1:
                    yield "leading", token
                elif not leading and 1 <= token.value <= 1000:
                    yield "weight", token
            elif kind in {"weight", "layer"} or kind in {"leading", "opacity"} and token.value != 1:
                yield kind, token


def family(prop, tokens):
    """Return the start of a literal family list, retaining quoted multiword names."""
    if prop not in {"font", "font-family"}:
        return None
    items = [t for t in tokens if t.type not in {"comment", "whitespace"}]
    if prop == "font":
        for i, t in enumerate(items):
            if t.type in {"percentage", "dimension"} or (
                t.type == "function" and t.lower_name in {"var", "clamp", "min", "max", "calc"}
            ):
                start = i + 1
                if start < len(items) and items[start] == "/":
                    start += 2
                items = items[start:]
                break
        else:
            return None
    if not items or any(t.type == "function" for t in items):
        return None
    if (
        len(items) == 1
        and items[0].type == "ident"
        and items[0].lower_value
        in _CSS_WIDE
        | {
            "system-ui",
            "monospace",
            "sans-serif",
            "serif",
            "ui-monospace",
            "ui-sans-serif",
        }
    ):
        return None
    if items[0].type in {"ident", "string"}:
        return items[0], items[-1]
    return None

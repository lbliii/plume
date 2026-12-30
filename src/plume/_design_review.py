"""Source evidence for design review. No attempt to decide the browser cascade."""

import re
from collections import defaultdict

import tinycss2

_SPACE = re.compile(r"(?:margin|padding)(?:-[a-z-]+)?|(?:column-|row-)?gap")
_APPEARANCE = {
    "background",
    "background-color",
    "border",
    "border-color",
    "border-radius",
    "box-shadow",
    "color",
    "font",
    "font-family",
    "font-weight",
    "font-size",
    "line-height",
    "letter-spacing",
}
_VARIANT = re.compile(r"""(\.[\w-]+?)(?:--([\w-]+)|\[data-variant=["']?([\w-]+)["']?\])$""")
_LEVEL = re.compile(r"(.*?)(?<![\w.#-])(h[1-6]|p)$")
_ALIAS = re.compile(r"var\(\s*(--[\w-]+)\s*\)")
_STATE = re.compile(r"(.+?)(:hover|:active)$")
_FOCUS = re.compile(r"^(.*?):focus(?:-visible)?(?=$|[ .:>#])")
_RESET = {"none", "0", "0px"}
_CONTROLS = {"a", "button", "input", "select", "textarea", "summary"}
_ATTRIBUTES = {
    "disabled": (":disabled", "[disabled]", "[aria-disabled"),
    "aria-disabled": (":disabled", "[disabled]", "[aria-disabled"),
    "aria-invalid": (":invalid", ":user-invalid", "[aria-invalid"),
    "aria-pressed": ("[aria-pressed", "[data-active", "[data-pressed"),
    "aria-selected": ("[aria-selected",),
    "aria-busy": ("[aria-busy",),
    "aria-expanded": ("[aria-expanded",),
}


def branches(tokens):
    """Split only selector-list commas, never those inside a function or attribute."""
    start = 0
    for index, item in enumerate(tokens):
        if item == ",":
            yield tinycss2.serialize(tokens[start:index]).strip()
            start = index + 1
    yield tinycss2.serialize(tokens[start:]).strip()


def _resolve(value, aliases):
    seen = set()
    while (match := _ALIAS.fullmatch(value)) and (key := match[1]) in aliases and key not in seen:
        seen.add(key)
        value = aliases[key]
    return value


def _issue(code, source, reason, related=None):
    row = dict(source, code=code, reason=reason)
    if related:
        row["related"] = related
    return row


class Review:
    def __init__(self):
        self.blocks = []
        self.controls = []

    def control(self, tag, attrs, location):
        if tag not in _CONTROLS and attrs.get("role") not in {"button", "link", "tab", "switch"}:
            return
        classes = (attrs.get("class") or "").split()
        keys = [tag, *("." + c for c in classes if re.fullmatch(r"[\w-]+", c))]
        states = tuple(k for k in _ATTRIBUTES if k in attrs and (k == "disabled" or attrs[k] != "false"))
        self.controls.append((keys, states, location))

    def block(self, selectors, conditions, rules, location):
        # Retain the last declaration in a block. Adjacent fallbacks are deliberate.
        props = {}
        for rule in rules:
            if rule.type == "declaration" and not rule.name.startswith("--"):
                name = rule.lower_name
                value = tinycss2.serialize(rule.value).strip()
                props[name] = dict(
                    **location(rule), conditions=list(conditions), property=name, value=value
                )
        if props:
            for selector in selectors:
                self.blocks.append((selector, conditions, props, len(selectors) > 1))

    def issues(self, tokens, references):
        aliases = {}
        for key, definitions in tokens.items():
            values = {d["value"] for d in definitions}
            if len(values) == 1:
                aliases[key] = values.pop()
        previous = {}
        levels = defaultdict(dict)
        variants = defaultdict(dict)
        styles = defaultdict(dict)
        defaults = defaultdict(dict)
        for selector, conditions, props, grouped in self.blocks:
            if not selector or "&" in selector:
                continue
            variant = _VARIANT.search(selector)
            identity = selector
            if variant:
                identity = selector[: variant.start()] + variant[1] + "--" + (variant[2] or variant[3])
            for prop, data in props.items():
                row = dict(data, selector=selector)
                styles[selector][prop] = row
                scope = (data["file"], conditions)
                if prop == "font-size" and (level := _LEVEL.fullmatch(selector)):
                    levels[scope, level[1]][level[2]] = row
                # A grouped default followed by a narrower rule is a common specialization.
                if grouped:
                    continue
                if not conditions and not variant:
                    defaults[selector][prop] = row
                if variant:
                    family = selector[: variant.start()] + variant[1]
                    variants[scope, family, identity][prop] = row
                spacing = _SPACE.fullmatch(prop)
                if not spacing and not (prop in _APPEARANCE and "." in selector):
                    continue
                key = scope, identity, prop
                other = previous.get(key)
                previous[key] = row
                if other and _resolve(other["value"], aliases) != _resolve(row["value"], aliases):
                    if spacing:
                        yield _issue(
                            "inconsistent-spacing", row, "Two spacing values in the same scope", other
                        )
                    else:
                        yield _issue(
                            "competing-variant", row, "Conflicting treatments of the same component", other
                        )
        signatures = {}
        for (scope, family, _), props in variants.items():
            if len(props.keys() & _APPEARANCE) < 2:
                continue
            signature = tuple((k, _resolve(props[k]["value"], aliases)) for k in sorted(props))
            key = scope, family, signature
            first = min(props.keys() & _APPEARANCE)
            if other := signatures.get(key):
                yield _issue(
                    "competing-variant",
                    props[first],
                    "Two named variants have matching declarations",
                    other,
                )
            else:
                signatures[key] = props[first]
        yield from _scale_issues(tokens, references)
        yield from _overrides(defaults, aliases)
        yield from _hierarchy(levels, aliases)
        yield from self._states(styles)

    def _states(self, styles):
        # A shared class can supply focus for every variant seen in the templates.
        treatments = defaultdict(set)
        for selector in styles:
            # Recognize a simple tag/class state, including one under a parent scope.
            for target in {selector, selector.rsplit(" ", 1)[-1]}:
                for name, suffixes in _ATTRIBUTES.items():
                    for suffix in suffixes:
                        base, marker, _ = target.partition(suffix)
                        if marker:
                            treatments[name].add(base)
        shared = defaultdict(list)
        for keys, states, location in self.controls:
            for key in keys:
                shared[key].append(keys)
            if not states or not any(k in styles for k in keys):
                continue
            for attr in states:
                if treatments[attr].intersection((*keys, "", "*")):
                    continue
                row = dict(**location, selector=keys[-1], conditions=[], property=attr, value="present")
                yield _issue("missing-state", row, f"No matching {attr} treatment found for this control")

        focus = set()
        removed = {}
        for selector, props in styles.items():
            match = _FOCUS.match(selector)
            if not match:
                continue
            outline = props.get("outline") or props.get("outline-width")
            if (
                outline
                and outline["value"] in _RESET
                and not props.keys() - {"outline", "outline-width", "outline-offset"}
            ):
                removed[match[1]] = outline
            else:
                focus.add(match[1])

        def covered(key):
            if key in focus or "" in focus or "*" in focus:
                return True
            # An ancestor can supply a focus ring for all its descendants.
            parts = key.split()
            if not parts:
                return False
            if parts[-1] in focus or any(key.startswith(s) for s in focus if s.endswith(" ")):
                return True
            return key in shared and all(focus.intersection(group) for group in shared[key])

        for key, outline in removed.items():
            if key not in focus and key.rsplit(" ", 1)[-1] not in focus - {"", "*"}:
                yield _issue("missing-state", outline, "Focus outline removed without a replacement here")
        seen = set(removed)
        for selector, props in styles.items():
            match = _STATE.fullmatch(selector)
            if not match:
                continue
            key = match[1].strip()
            if key in seen or covered(key) or key.endswith((")", "]")):
                continue
            if key not in _CONTROLS and key not in shared and not re.search(r"\b(button|btn|link)\b", key):
                continue
            seen.add(key)
            yield _issue(
                "missing-state",
                next(iter(props.values())),
                "Pointer styling without a matching keyboard focus rule",
            )


def _hierarchy(levels, aliases):
    for group in levels.values():
        previous = None
        for tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p"):
            if tag not in group:
                continue
            row = group[tag]
            size = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem)", _resolve(row["value"], aliases))
            if size and previous and size[2] == previous[0][2] and float(size[1]) > float(previous[0][1]):
                yield _issue(
                    "inverted-hierarchy", row, "Text is larger than its higher-ranked heading", previous[1]
                )
            previous = (size, row) if size else None


def _scale_issues(tokens, references):
    """Compare an isolated choice only with reused decisions of the same kind."""
    scales = defaultdict(list)
    for name, definitions in tokens.items():
        uses = references.get(name)
        if not uses or len(definitions) != 1:
            continue
        definition = definitions[0]
        if definition["selector"] not in {":root", "html"}:
            continue
        number = re.fullmatch(r"([0-9]*\.?[0-9]+)(px|rem|em|ms|s)?", definition["value"])
        if not number or not (value := float(number[1])):
            continue
        unit = number[2]
        if unit == "s":
            unit, value = "ms", value * 1000
        properties = {use["property"] for use in uses}
        if unit == "ms" and properties <= {
            "transition",
            "animation",
            "transition-duration",
            "animation-duration",
        }:
            role = "motion timing"
        elif all(_SPACE.fullmatch(p) for p in properties):
            role = "spacing"
        elif len(properties) == 1:
            role = next(iter(properties))
        else:
            continue
        if role not in {
            "spacing",
            "font-size",
            "line-height",
            "border-radius",
            "motion timing",
        }:
            continue
        scope = (
            definition["file"],
            definition["selector"],
            tuple(definition["conditions"]),
        )
        scales[scope, role, unit].append((value, name))

    for (_, role, unit), members in scales.items():
        shared = [(v, k) for v, k in members if len(references[k]) >= 2]
        for value, name in members:
            if not shared or len(references[name]) != 1:
                continue
            closest, other = min(shared, key=lambda item: (abs(item[0] - value), item[1]))
            # Bound both the absolute distance and the proportional change. A
            # 1px difference is meaningful for a tiny inset, less so for a title.
            limit = {"px": 1, "rem": 0.0625, "em": 0.0625, "ms": 20, None: 0.05}[unit]
            if abs(value - closest) > min(limit, closest * 0.1) + 1e-9:
                continue
            use = references[name][0]
            source = dict(use, value=f"{name} ({tokens[name][0]['value']})")
            related = dict(tokens[other][0], property=other)
            yield _issue(
                "one-off-token",
                source,
                f"Compare this single {role} use with {other}",
                related,
            )


def _overrides(styles, aliases):
    """Look for repeated restyling of a base class by unrelated container classes."""
    families = defaultdict(dict)
    for selector, props in styles.items():
        match = re.fullmatch(r"(\.[\w-]+) (\.[\w-]+)", selector)
        if not match or match[2] not in styles:
            continue
        container, base = match.groups()
        if "--" in container or container.startswith((".is-", ".has-")):
            continue
        for prop, row in props.items():
            if prop not in _APPEARANCE and not _SPACE.fullmatch(prop):
                continue
            original = styles[base].get(prop)
            if not original:
                continue
            if _resolve(original["value"], aliases) != _resolve(row["value"], aliases):
                families[base, prop][container] = row
    for (base, prop), overrides in families.items():
        if len(overrides) >= 2:
            for row in overrides.values():
                yield _issue(
                    "component-override",
                    row,
                    f"{len(overrides)} containers change {base} {prop}. Review the shared component",
                    styles[base][prop],
                )

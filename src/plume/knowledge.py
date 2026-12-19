"""Experimental links between Markdown statements and application evidence.

Patitas is imported only on use. Prose outside the supported patterns stays
in review. No source imports, URL access, command execution or model calls.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re

_ROUTE = r"(?:GET|POST|PUT|DELETE|PATCH) /[^\s`]*"
_PATH = re.compile(r"\[[^]]+\]\((/[^()\s]*)\)")
_CODE = re.compile(r"`(" + _ROUTE + r")`")
_COLUMN = re.compile(r"`(\w+\.\w+)`")


@dataclass(frozen=True)
class PageEvidence:
    source: str
    dependencies: tuple
    claims: tuple
    html: str


@dataclass(frozen=True)
class Documentation:
    pages: dict[str, PageEvidence]
    rebuilt: tuple[str, ...]
    removed: tuple[str, ...]

    def report(self):
        return {name: page.claims for name, page in self.pages.items()}


def _facts(graph, observations):
    routes = {n["name"]: {} for n in graph.nodes.values() if n["kind"] == "route"}
    if not isinstance(observations, dict):
        raise ValueError("Expected route observations")
    for route, values in observations.items():
        if route not in routes or not isinstance(values, dict):
            raise ValueError(f"Unknown or invalid observed route {route}")
        if {"reads", "writes", "exists"} & values.keys():
            raise ValueError("Reserved graph evidence")
        routes[route].update(values)
    for route, values in routes.items():
        values["exists"] = True
        handlers = graph.reverse.get("route:" + route, ())
        ops = [
            op
            for handler in handlers
            for op in graph.database_operations.get(handler, ())
        ]
        if (
            len(handlers) == 1
            and ops
            and all(not o.incomplete and o.status == "resolved" for o in ops)
        ):
            values["reads"] = sorted({c for op in ops for c in op.read_columns})
            values["writes"] = sorted({c for op in ops for c in op.write_columns})
    return routes


def _rule(text):
    """Return (property, expected value) for a single bounded assertion."""
    s = text.rstrip(".")
    if m := re.fullmatch(r"Open \[[^]]+\]\((https?://[^/\s]+/)\)", s):
        return "address", m[1]
    if m := re.fullmatch(r"Changes persist in `([^`]+)`", s):
        return "persistent", m[1]
    if m := re.fullmatch(
        r"Set `(\w+)` for a different file or `(\w+)` to change the port", s
    ):
        return "overrides", [m[1], m[2]]
    if m := re.fullmatch(r"Skip `(--[\w-]+)` for an empty \w+", s):
        return "empty:" + m[1], True
    if re.fullmatch(
        r"Sample data is (?:inserted|loaded|added) only (?:into|in) (?:a completely|an) empty database",
        s,
    ):
        return "seed_empty", True

    if m := re.fullmatch(
        r"`" + _ROUTE + r"` (reads|writes) (`\w+\.\w+`(?:(?:, | and )`\w+\.\w+`)*)", s
    ):
        return m[1], _COLUMN.findall(m[2])
    if m := re.fullmatch(r"`" + _ROUTE + r"` returns (\d{3})( for an unknown ID)?", s):
        return ("missing" if m[2] else "status"), int(m[1])
    if m := re.fullmatch(r"An empty form sent to `" + _ROUTE + r"` returns (\d{3})", s):
        return "empty", int(m[1])
    if m := re.fullmatch(r"`" + _ROUTE + r"` redirects to `(/\S*)` on success", s):
        return "redirect", m[1]
    if m := re.fullmatch(r"`" + _ROUTE + r"` toggles the (\w+) flag", s):
        return "toggle:" + m[1], True
    if m := re.fullmatch(
        r"The \w+ lists (?:pending |available )?(\w+) in (ascending|descending) (\w+) order",
        s,
        re.I,
    ):
        return "sort:" + m[1].lower(), m[2].lower() + " " + m[3].lower()
    if m := re.fullmatch(r"([\w-]+) (\w+) disappears? from the \w+", s, re.I):
        return "hide:" + m[1].lower() + ":" + m[2].lower(), True
    if m := re.fullmatch(r"The (\w+) field ranges from (\d+) to (\d+)", s, re.I):
        return "range:" + m[1].lower(), [int(m[2]), int(m[3])]
    if m := re.fullmatch(r"The (\w+) field allows up to (\d+) characters", s, re.I):
        return "length:" + m[1].lower(), int(m[2])
    if m := re.fullmatch(r"\w+ (\w+)s can be up to (\d+) characters long", s, re.I):
        return "length:" + m[1].lower(), int(m[2])
    if m := re.fullmatch(r"The (\w+) choices are ([\w ,'-]+)", s, re.I):
        return "choices:" + m[1].lower(), re.split(r", | and ", m[2])
    if m := re.fullmatch(
        r"(?:The page heading is \*\*(.+?)\*\*|Look for the \*\*(.+?)\*\* heading)", s
    ):
        return "heading", m[1] or m[2]
    if m := re.fullmatch(r"(?:Press|Choose|Select|Use) \*\*([^*]+)\*\*", s):
        return "labels", [m[1]]
    if re.fullmatch(r"Open \[[^]]+\]\(/[^()\s]*\)", s):
        return "exists", True
    return None, None


def _index(routes):
    aliases = {}
    values = {}
    for name, props in routes.items():
        if alias := props.get("alias"):
            if not isinstance(alias, str):
                raise ValueError("Invalid alias")
            aliases.setdefault(alias.casefold(), []).append(name)
        for key, value in props.items():
            if key in ("labels", "reads", "writes") and value is not None:
                if not isinstance(value, list) or any(
                    not isinstance(x, str) for x in value
                ):
                    raise ValueError(f"Invalid list for {key}")
                values[name, key] = True
                for item in value:
                    values[name, (key, item)] = True
            else:
                values[name, key] = json.dumps(value, sort_keys=True, allow_nan=False)
    for word, names in aliases.items():
        values["", word] = tuple(sorted(names))
    return aliases, values


def _compile(source, routes, aliases, index):
    import patitas

    doc = patitas.parse(source)
    claims = []
    used = set()
    context = None
    for block in doc.children:
        if isinstance(block, patitas.Heading):
            context = None
        if not isinstance(block, patitas.Paragraph):
            continue
        start = block.location.offset
        raw = source[start : block.location.end_offset].strip()
        if re.fullmatch(r"!\[[^]]*\]\([^)]+\)", raw):
            continue
        for part in re.finditer(r"\S.*?(?:[.!?](?=\s|$)|\Z)", raw, re.S):
            text = " ".join(part[0].split())
            links = {"GET " + s for s in _PATH.findall(text)}
            explicit = set(_CODE.findall(text)) | links
            if links:
                context = next(iter(links)) if len(links) == 1 else None
            candidates = explicit
            if not candidates:
                mentions = re.findall(r"\bthe ([\w-]+)", text.casefold())
                if mentions:
                    used.update(("", word) for word in mentions)
                    candidates = {r for word in mentions for r in aliases.get(word, ())}
                if not candidates and context:
                    candidates = {context}
            route = next(iter(candidates)) if len(candidates) == 1 else None
            key, want = _rule(text)
            state = "review"
            value = None
            if key in ("address", "persistent", "overrides", "seed_empty") or (
                key and key.startswith("empty:")
            ):
                route = "GET /"
            if route:
                used.add((route, "exists"))
                if key:
                    used.add((route, key))
                    if key in ("labels", "reads", "writes"):
                        used.update((route, (key, item)) for item in want)
                    value = routes.get(route, {}).get(key)
                    if value is not None:
                        if key in ("labels", "reads", "writes"):
                            match = set(want).issubset(value)
                            value = sorted(set(want).intersection(value))
                        else:
                            match = type(value) is type(want) and value == want
                        # A positive column reference is evidence. Missing columns
                        # can also indicate an unknown schema or an opaque helper.
                        if match:
                            state = "supported"
                        elif key not in ("reads", "writes"):
                            state = "contradicted"
            claims.append(
                dict(
                    line=block.location.lineno + raw.count("\n", 0, part.start()),
                    statement=text,
                    route=route,
                    property=key,
                    expected=want,
                    observed=value,
                    status=state,
                )
            )
    deps = tuple((r, k, index.get((r, k))) for r, k in sorted(used, key=repr))
    return PageEvidence(source, deps, tuple(claims), patitas.render(doc, source=source))


def build_documentation(graph, sources, *, observations=None, previous=None):
    """Reuse pages only if text and every observed dependency are identical.

    sources maps document identifiers to Markdown. Only reuse an in-process
    result from this version. Review entries stay unresolved across builds.
    """
    routes = _facts(graph, {} if observations is None else observations)
    aliases, index = _index(routes)
    old = {} if previous is None else previous.pages
    pages = {}
    rebuilt = []
    for name, source in sources.items():
        prior = old.get(name)
        if (
            prior
            and prior.source == source
            and all(index.get((r, k)) == v for r, k, v in prior.dependencies)
        ):
            pages[name] = prior
        else:
            pages[name] = _compile(source, routes, aliases, index)
            rebuilt.append(name)
    return Documentation(
        pages, tuple(sorted(rebuilt)), tuple(sorted(old.keys() - pages.keys()))
    )

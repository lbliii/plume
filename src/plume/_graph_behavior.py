"""Compile proposed browser-visible transitions into standalone AnyIO tests.

Input stays data. No expressions, source imports, network requests or database
operations are needed to produce the pytest module.
"""

import re
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_PARAM = re.compile(r"\{([A-Za-z_]\w*)\}")
_SEGMENT = re.compile(r"[A-Za-z0-9_~.-]+")


@dataclass(frozen=True)
class _Post:
    route: str
    path: str
    status: int
    form: tuple
    location: str | None
    from_form: str | None


@dataclass(frozen=True)
class _View:
    route: str
    before: tuple
    after: tuple
    always: tuple
    never: tuple


@dataclass(frozen=True)
class Behavior:
    name: str
    setup: tuple[_Post, ...]
    action: _Post
    views: tuple[_View, ...]
    repeat: str | int | None

    @property
    def routes(self):
        return sorted({s.route for s in (*self.setup, self.action, *self.views)})

    def summary(self):
        return dict(name=self.name, test="test_" + self.name, routes=self.routes)


def _fields(data, allowed):
    if type(data) is not dict or set(data) - set(allowed.split()):
        raise ValueError("Expected a behavior object with fields from " + allowed)


def _segment(value):
    return type(value) is str and value not in (".", "..") and _SEGMENT.fullmatch(value)


def _route(graph, label, method):
    if (
        type(label) is not str
        or not label.startswith(method + " ")
        or "route:" + label not in graph.nodes
    ):
        raise ValueError(f"Behaviors must reference a declared {method} route")
    path = label.split(" ", 1)[1]
    if path != "/" and not all(
        _segment(s) or (method == "POST" and _PARAM.fullmatch(s))
        for s in path[1:].split("/")
    ):
        raise ValueError(
            "Expected a local path with simple segments or POST parameters"
        )
    return path


def _status(value):
    if type(value) is not int or not 100 <= value <= 599:
        raise ValueError("Expected a numeric HTTP status")
    return value


def _post(graph, row, views=()):
    _fields(row, "route status form location params from_form")
    label = row.get("route")
    path = _route(graph, label, "POST")
    status = _status(row.get("status"))
    form = row.get("form", {})
    if type(form) is not dict or not all(
        type(k) is str and k and type(v) is str for k, v in form.items()
    ):
        raise ValueError("Form fields must map names to string values")
    location = row.get("location")
    if location is not None:
        if type(location) is not str or not 300 <= status < 400:
            raise ValueError("Location requires a redirect status")
        _route(graph, "GET " + location, "GET")
    via = row.get("from_form")
    names = set(_PARAM.findall(path))
    if via is not None:
        if via not in views or not names or "params" in row:
            raise ValueError(
                "from_form requires an observed GET and a parameterized action without params"
            )
    else:
        params = row.get("params", {})
        if (
            type(params) is not dict
            or set(params) != names
            or not all(map(_segment, params.values()))
        ):
            raise ValueError("Supply one safe path segment per route parameter")
        path = _PARAM.sub(lambda match: params[match[1]], path)
    return _Post(label, path, status, tuple(sorted(form.items())), location, via)


def _view(graph, row):
    _fields(row, "route before after always never")
    label = row.get("route")
    _route(graph, label, "GET")
    seen = set()
    checks = []
    for key in ("before", "after", "always", "never"):
        markers = row.get(key, [])
        if type(markers) is not list or not all(
            type(m) is str and m.strip() for m in markers
        ):
            raise ValueError("Use lists of nonempty response text markers")
        if len(set(markers)) != len(markers) or seen.intersection(markers):
            raise ValueError("A response marker must have one meaning per view")
        seen.update(markers)
        checks.append(tuple(markers))
    if not seen:
        raise ValueError("An observation needs a response assertion")
    return _View(label, *checks)


def behaviors(graph, rows):
    if type(rows) is not list:
        raise ValueError("Draft behaviors must be a list")
    result = {}
    for row in rows:
        _fields(row, "name setup action observe repeat")
        name = row.get("name")
        if type(name) is not str or not _NAME.fullmatch(name) or name in result:
            raise ValueError(
                "Use unique lowercase behavior names with letters, digits and underscores"
            )
        setup = row.get("setup", [])
        views = row.get("observe")
        if type(setup) is not list or type(views) is not list or not views:
            raise ValueError("Use a setup list and a nonempty observe list")
        checks = tuple(_view(graph, v) for v in views)
        labels = [v.route for v in checks]
        if len(set(labels)) != len(labels):
            raise ValueError("Combine observations for each GET route")
        repeat = row.get("repeat")
        if repeat == "restore":
            if not any(v.before or v.after for v in checks):
                raise ValueError("A reversible action must specify a change")
        elif repeat is not None:
            _status(repeat)
        result[name] = Behavior(
            name,
            tuple(_post(graph, p) for p in setup),
            _post(graph, row.get("action"), labels),
            checks,
            repeat,
        )
    return tuple(result[k] for k in sorted(result))


# Match only the declared local path, even if the page contains external forms.
_FORM_HELPER = """import re
from html.parser import HTMLParser

import pytest


class _Actions(HTMLParser):
    def __init__(self, pattern):
        super().__init__()
        self.pattern = pattern
        self.matches = []

    def handle_starttag(self, tag, attrs):
        if tag != "form":
            return
        fields = dict(attrs)
        path = fields.get("action") or ""
        if (fields.get("method") or "").lower() == "post" and re.fullmatch(self.pattern, path):
            if not any(part in (".", "..") for part in path.split("/")):
                self.matches.append(path)


def _action(html, pattern):
    forms = _Actions(pattern)
    forms.feed(html)
    forms.close()
    assert len(forms.matches) == 1, "Expected one matching POST form in an isolated fixture"
    return forms.matches[0]


"""


def _send(lines, post, status=None):
    path = "action" if post.from_form else ascii(post.path)
    data = ", data=" + ascii(dict(post.form)) if post.form else ""
    lines.append(f"    response = await client.post({path}{data})")
    lines.append(f"    assert response.status == {status or post.status}")
    if post.location and (status is None or status == post.status):
        lines.append(
            f"    assert response.header('Location') == {ascii(post.location)}"
        )


def _observe(lines, case, phase):
    changed = phase == "after"
    lines.append(f"    # {phase}")
    for view in case.views:
        positive, negative = (
            (view.after, view.before) if changed else (view.before, view.after)
        )
        path = view.route.split(" ", 1)[1]
        lines.extend(
            [
                f"    response = await client.get({ascii(path)})",
                "    assert response.status == 200",
            ]
        )
        for op, markers in (
            ("in", positive + view.always),
            ("not in", negative + view.never),
        ):
            for marker in markers:
                lines.append(f"    assert {ascii(marker)} {op} response.text")
        if phase == "before" and view.route == case.action.from_form:
            pattern = "/".join(
                r"[A-Za-z0-9_~.-]+" if _PARAM.fullmatch(s) else re.escape(s)
                for s in case.action.path.split("/")
            )
            lines.append(f"    action = _action(response.text, {ascii(pattern)})")


def generate(cases):
    if not cases:
        raise ValueError("No behavioral contracts selected in this draft")
    lines = [
        '"""Generated by Plume. Provide a fresh, isolated async client per test."""',
        "",
    ]
    if any(c.action.from_form for c in cases):
        lines.append(_FORM_HELPER.rstrip() + "\n")
    else:
        lines.extend(["import pytest", ""])
    lines.append("pytestmark = pytest.mark.anyio")
    for case in cases:
        lines.extend(["", "", f"async def test_{case.name}(client):"])
        for post in case.setup:
            _send(lines, post)
        _observe(lines, case, "before")
        _send(lines, case.action)
        _observe(lines, case, "after")
        if case.repeat == "restore":
            _send(lines, case.action)
            _observe(lines, case, "restored")
        elif case.repeat is not None:
            _send(lines, case.action, case.repeat)
    return "\n".join(lines) + "\n"


def emit(graph, path, focus):
    path = Path(path)
    if path.suffix != ".py" or path.is_symlink():
        raise ValueError("Choose a regular .py destination")
    content = graph.acceptance_tests(focus)
    if path.exists():
        if not path.is_file() or path.read_bytes() != content.encode():
            raise ValueError(
                "Destination differs. Choose a new file and review the diff"
            )
    else:
        with path.open("x", encoding="utf-8", newline="\n") as out:
            out.write(content)
    return str(path)

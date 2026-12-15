"""Map potential navigation without loading actions, executing scripts or making requests."""

from collections import deque
from dataclasses import asdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from plume.page import Page
from plume.routes import Route, RouteIssue, RouteNotFound, RouteTree
from plume.validate import json_snapshot

_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())


class _Controls(HTMLParser):
    """Collect controls in document order. Submitters inherit their form's destination."""

    def __init__(self):
        super().__init__()
        self.controls = []
        self.forms = {}
        self.stack = []
        self.hidden = 0
        self.form = None
        self.label = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag not in _VOID:
            self.stack.append((tag, self.hidden, self.form, self.label))
        if (
            self.hidden
            or "hidden" in a
            or tag in {"template", "script", "style", "noscript"}
            or "disabled" in a
        ):
            if tag not in _VOID:
                self.hidden += 1
            return
        if tag == "form":
            self.form = a
            if a.get("id"):
                self.forms[a["id"]] = a
            # Keep implicit keyboard submission when the form has no submit button.
            self.controls.append(("form", a, [], a, True))
            return
        if tag == "img" and self.label is not None:
            self.label.append(a.get("alt", ""))
        kind = a.get("type", "submit" if tag == "button" else "").lower()
        submit = tag in {"button", "input"} and kind in {"submit", "image"}
        if tag == "input" and kind == "hidden":
            return
        if (
            (tag in {"a", "area"} and "href" in a)
            or tag in {"button", "summary"}
            or submit
            or (tag == "input" and kind in {"reset", "button"})
            or any(
                k in a for k in ("hx-get", "hx-post", "onclick", "@click", "x-on:click", "data-plume-on")
            )
            or a.get("role") == "button"
        ):
            label = []
            if tag not in _VOID:
                self.label = label
            self.controls.append((tag, a, label, self.form if submit else None, submit))

    def handle_data(self, data):
        if not self.hidden and self.label is not None:
            self.label.append(data)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                _, self.hidden, self.form, self.label = self.stack[i]
                del self.stack[i:]
                return

    def actions(self, url):
        bound = [
            (tag, a, text, self.forms.get(a["form"]) if submit and "form" in a else form)
            for tag, a, text, form, submit in self.controls
        ]
        explicit = {id(f) for tag, _, _, f in bound if f is not None and tag != "form"}
        for tag, a, text, form in bound:
            if tag == "form" and id(form) in explicit:
                continue
            owner = form if form is not None else {}
            label = (
                a.get("aria-label")
                or " ".join(" ".join(text).split())
                or a.get("alt")
                or (a.get("value") if tag == "input" else None)
                or a.get("title")
                or a.get("id")
                or tag
            )
            trigger = a if "data-plume-on" in a else owner
            if "data-plume-path" not in trigger and "hx-get" not in a and "hx-post" not in a:
                trigger = owner if form is not None else a
            event = trigger.get("data-plume-on") or ("submit" if form is not None else "click")
            method, target, effect = None, None, "client"
            if "data-plume-path" in trigger:
                method, target, effect = "POST", trigger["data-plume-path"], "handler"
            elif "hx-post" in a or "hx-get" in a:
                method = "POST" if "hx-post" in a else "GET"
                target, effect = a.get("hx-post", a.get("hx-get")), "fragment"
            elif form is not None and ("hx-post" in owner or "hx-get" in owner):
                method = "POST" if "hx-post" in owner else "GET"
                target, effect = owner.get("hx-post", owner.get("hx-get")), "fragment"
            elif form is not None:
                method = a.get("formmethod", owner.get("method", "get")).upper()
                target, effect = a.get("formaction", owner.get("action", url)), "form"
            elif tag in {"a", "area"} and "href" in a:
                method, target, effect = "GET", a["href"], "download" if "download" in a else "link"
            yield {
                "label": label,
                "element": a.get("id") or trigger.get("id"),
                "owner": trigger.get("id"),
                "event": event,
                "method": method,
                "target": target,
                "effect": effect,
                "replace": trigger.get("data-plume-target"),
                "automatic": "hx-trigger" in a
                and any(t in a["hx-trigger"].split() for t in ("load", "every", "revealed")),
            }


def _destination(tree, source, action, known):
    target = action["target"]
    if target is None:
        return "runtime", None
    try:
        split = urlsplit(target)
    except ValueError:
        return "invalid", None
    if split.scheme.lower() in {"javascript", "data", "vbscript"}:
        return "invalid", None
    if split.scheme or split.netloc or target.startswith("//"):
        return "external", None
    if action["effect"] != "link":
        return "runtime", None
    if split.fragment.startswith(("/", "!/")):
        return "runtime", None
    if target.startswith("#"):
        return "anchor", source
    path = urlsplit(urljoin(source, target)).path or "/"
    path = path.rstrip("/") or "/"
    if path in tree.site.assets:
        return "asset", None
    if path in known:
        return ("query" if split.query else "page"), path
    try:
        tree.match(path)
    except RouteNotFound:
        return "unmatched", None
    return "unrendered", path


@json_snapshot()
def journeys(
    tree: RouteTree | Path,
    start: str = "/",
    goal: str | None = None,
    limit: int = 500,
    samples: tuple[str, ...] | list[str] = (),
    max_clicks: int | None = None,
    *,
    inputs: dict[str, object] | None = None,
) -> dict:
    """Breadth-first distance counts manual page links in this rendered snapshot."""
    if max_clicks is not None and (goal is None or max_clicks < 0):
        raise ValueError("--max-clicks requires --to and a non-negative number")
    if limit < 1:
        raise ValueError("limit must be positive")
    standalone = None
    if isinstance(tree, Path) and tree.is_file():
        path = tree
        standalone = Page.load(path)
        route = Route("/", (), path.name, ())
        tree = RouteTree(path.parent, routes=[route], _pages={path.name: standalone})
        for d in standalone.report.diagnostics:
            tree.issues.append(RouteIssue(d.severity, d.code, path.name, d.message, d.hint, d.line))
    else:
        if inputs is not None:
            raise ValueError("--inputs requires a standalone .plume file")
        if isinstance(tree, Path):
            tree = RouteTree.load(tree)
    urls, issues = tree.urls() if tree.ok else ([], [])
    urls = list(dict.fromkeys(urls))
    start = start.rstrip("/") or "/"
    if goal is not None:
        goal = goal.rstrip("/") or "/"
    seeds = []
    for path in samples:
        if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path:
            raise ValueError(f"expected a local sample path, got {path!r}")
        path = path.rstrip("/") or "/"
        try:
            tree.match(path)
        except RouteNotFound as exc:
            raise ValueError(f"no route matches sample {path!r}") from exc
        seeds.append(path)
    urls = list(dict.fromkeys(seeds + urls))
    selected = list(dict.fromkeys([p for p in (start, goal) if p in urls] + urls))[:limit]
    nodes = {}
    controls = []
    failures = []
    for url in selected:
        route, _ = tree.match(url)
        try:
            markup = standalone.render(inputs, path=url) if standalone else tree.render(url)
            parser = _Controls()
            parser.feed(markup)
            parser.close()
        except Exception as exc:
            failures.append({"url": url, "error": str(exc)})
            continue
        node = {
            "page": route.page,
            "pattern": route.pattern,
            "layouts": list(route.layouts),
            "in": [],
            "out": [],
            "distance": None,
        }
        nodes[url] = node
        bindings = {
            (it.element, it.on): {"file": rel, "line": it.line, "name": it.name}
            for rel in (*route.layouts, route.page)
            for it in tree.page(rel).document.interactions
        }
        for action in parser.actions(url):
            action["declaration"] = bindings.get((action["owner"], action["event"]))
            action.update(id=len(controls), source=url)
            node["out"].append(action["id"])
            controls.append(action)
    for action in controls:
        url = action["source"]
        status, dest = _destination(tree, url, action, nodes)
        action.update(status=status, destination=dest)
        if status == "page" and dest in nodes and dest != url:
            nodes[dest]["in"].append(action["id"])
    parent = {}
    queue = deque()
    if start in nodes:
        nodes[start]["distance"] = 0
        queue.append(start)
    while queue:
        url = queue.popleft()
        for index in nodes[url]["out"]:
            action = controls[index]
            dest = action["destination"]
            if action["automatic"] or action["status"] != "page" or nodes[dest]["distance"] is not None:
                continue
            parent[dest] = index
            nodes[dest]["distance"] = nodes[url]["distance"] + 1
            queue.append(dest)
    steps = None
    if goal in nodes and nodes[goal]["distance"] is not None:
        steps = []
        cursor = goal
        while cursor != start:
            index = parent[cursor]
            steps.append(index)
            cursor = controls[index]["source"]
        steps.reverse()
    diagnostics = [asdict(i) for i in [*tree.issues, *issues]]
    clicks = len(steps) if steps is not None else None
    exceeds = max_clicks is not None and clicks is not None and clicks > max_clicks
    errors = exceeds or failures or any(i["severity"] == "error" for i in diagnostics)
    return {
        "version": 1,
        "ok": not errors and start in nodes and (goal is None or steps is not None),
        "scope": "rendered HTML, manual page links only for distances",
        "from": start,
        "to": goal,
        "steps": steps,
        "clicks": clicks,
        "max_clicks": max_clicks,
        "exceeds_limit": exceeds,
        "pages": nodes,
        "actions": controls,
        "no_incoming": [url for url, node in nodes.items() if not node["in"]],
        "no_page_exit": [
            url
            for url, node in nodes.items()
            if not any(
                controls[i]["status"] == "page" and controls[i]["destination"] != url for i in node["out"]
            )
        ],
        "no_controls": [url for url, node in nodes.items() if not node["out"]],
        "unreached": [url for url, node in nodes.items() if node["distance"] is None],
        "external_exits": [a["id"] for a in controls if a["status"] == "external"],
        "unresolved": [
            a["id"]
            for a in controls
            if a["status"] in {"runtime", "query", "unmatched", "invalid", "unrendered"}
        ],
        "omitted": len(urls) - len(selected),
        "render_failures": failures,
        "diagnostics": diagnostics,
    }


def summary(report: dict) -> str:
    lines = [f"Manual page links from {report['from']}"]
    for path, page in report["pages"].items():
        distance = page["distance"]
        lines.append(
            f"{path}  {distance if distance is not None else 'unreached'}  ({len(page['in'])} in, {len(page['out'])} actions)"
        )
        for i in page["out"]:
            a = report["actions"][i]
            lines.append(f"  {a['label']} -> {a['target'] or '?'} [{a['status']}]")
    if report["to"] is not None:
        steps = report["steps"]
        lines.append(
            "No proven link path"
            if steps is None
            else f"{len(steps)} clicks: " + " → ".join(report["actions"][i]["label"] for i in steps)
        )
    if report["exceeds_limit"]:
        lines.append(f"Path exceeds the requested limit of {report['max_clicks']} clicks.")
    if report["from"] not in report["pages"]:
        lines.append("Entry page unavailable. Choose --from or supply a concrete --sample path.")
    if report["omitted"]:
        lines.append(f"{report['omitted']} routes omitted by limit")
    lines.extend(f"{d['code']} {d['message']}" for d in report["diagnostics"])
    lines.extend(f"{d['url']} {d['error']}" for d in report["render_failures"])
    return "\n".join(lines)


def html_report(report: dict) -> str:
    """Write no live URLs, executable page source or external dependencies."""
    import json
    from importlib.resources import files

    template = files("plume").joinpath("journeys.html").read_text(encoding="utf-8")
    payload = json.dumps(report).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.replace("__PLUME_REPORT__", payload)

"""Compile a hash-view prototype into a native, independently renderable route tree."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from plume.boundaries import Elements, _lines, _scan
from plume.diagnostics import Report
from plume.model import FileSource
from plume.parser import parse
from plume.roundtrip import extract, inspect_page, metadata, wrapper, write
from plume.routes import RouteTree
from plume.site import PUBLIC, SITE, asset_name, read
from plume.types import render_type

SLUG = r"[a-z][a-z0-9-]*"
PATH = re.compile(rf"/(?:{SLUG}(?:/{SLUG})*)?")
ATTR = re.compile(r"""\s([\w:-]+)\s*=\s*(["'])(.*?)\2""", re.DOTALL)
KEY = re.compile(r"\{\{\s*(\w+(?:\.\w+)*)\s*\}\}")


class Index(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.roots = {}
        self.links = []
        self.ids = []
        self.anchors = set()
        self.resources = set()
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-page" in a:
            if a["data-page"] in self.roots:
                raise ValueError("Duplicate view root")
            self.roots[a["data-page"]] = a
        if "id" in a:
            self.ids.append(a["id"])
        for name in ("id", "data-place", "data-anchor"):
            if a.get(name):
                self.anchors.add(a[name])
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        for k in ("src", "href"):
            if a.get(k) and not a[k].startswith(("/", "#", "?")) and not urlsplit(a[k]).scheme:
                self.resources.add(a[k])


def slug(value):
    return re.sub("[^a-z0-9]+", "-", value.lower()).strip("-")


def plan(page, rendered, items, policy):
    if not isinstance(policy, dict):
        raise TypeError("Expected an object for the migration policy")
    for key in ("tabs", "paths", "prefixes"):
        value = policy.get(key, {})
        if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
            raise ValueError(f"Expected a string map for {key}")
    for key in ("files", "scripts", "styles"):
        if not isinstance(policy.get(key, []), list):
            raise TypeError(f"Expected a filename list for {key}")
        for filename in policy.get(key, []):
            asset_name(filename)
    if set(policy) - {"paths", "prefixes", "tabs", "files", "scripts", "styles"}:
        raise ValueError("Unknown migration policy option")
    roots = Index(rendered)
    visible = [k for k, a in roots.roots.items() if "hidden" not in a]
    if len(visible) != 1:
        raise ValueError("Expected exactly one initially visible view")
    if set(roots.roots) & set(roots.ids):
        raise ValueError("Ambiguous view key and element id")
    paths = {}
    prefixes = policy.get("prefixes", {})
    overrides = policy.get("paths", {})
    context = page.context()
    owners = {}
    reasons = {}
    collections = set()
    for item in items:
        if not item["views"]:
            continue
        if item["parent"] is not None:
            raise ValueError("Views must be siblings in the layout")
        collection = None
        if item["kind"] == "collection":
            collection = item["name"].removeprefix("views_")
            collections.add(collection)
        for i, key in enumerate(item["views"]):
            if not re.fullmatch(SLUG, key):
                raise ValueError(f"Unsafe view key {key!r}")
            owners[key] = item["name"]
            path, reason = "/" + key, "view key"
            if key == visible[0]:
                path, reason = "/", "initially visible"
            elif collection:
                group = context[collection][i].get("group")
                if collection in prefixes:
                    prefix, reason = prefixes[collection], "collection policy"
                elif isinstance(group, str) and slug(group):
                    prefix, reason = slug(group), "record group"
                else:
                    prefix, reason = collection.replace("_", "-"), "collection name"
                if prefix and prefix != key:
                    path = "/" + prefix + path
            if key in overrides:
                path, reason = overrides[key], "path policy"
            if not PATH.fullmatch(path) or path in paths.values():
                raise ValueError(f"Invalid or duplicate route {path!r}")
            paths[key] = path
            reasons[key] = reason
    if "/" not in paths.values() or set(overrides) - set(paths) or set(prefixes) - collections:
        raise ValueError("Missing root or unknown policy target")
    targets = {e.key: Index(rendered[e.start : e.end]).anchors for e in Elements(rendered).items if e.key}
    unresolved = set()
    for link in roots.links:
        if link.startswith("#") and "/" in link:
            key, spot = link[1:].split("/", 1)
            if spot not in targets.get(key, ()):
                unresolved.add(link[1:])
    tabs = policy.get("tabs", {})
    if set(tabs) - unresolved or any(not re.fullmatch(SLUG + "/" + SLUG, t) for t in tabs):
        raise ValueError("Tab policy must name an unresolved view/fragment")
    missing = sorted(roots.resources - set(policy.get("files", [])))
    return {
        "version": 1,
        "ok": True,
        "paths": paths,
        "owners": owners,
        "reasons": reasons,
        "unresolved": sorted(unresolved - set(tabs)),
        "missing_assets": missing,
        "titles": {k: a.get("data-title") or k for k, a in roots.roots.items()},
    }


def link(value, paths):
    """Rewrite the view part while preserving a Kida conditional fragment."""
    if not value.startswith("#"):
        return value
    key, sep, spot = value[1:].partition("/")
    if key in paths:
        return paths[key] + ("#" + spot if sep else "")
    if match := KEY.match(value, 1):
        tail = value[match.end() :]
        if tail and not re.fullmatch(r"(?:\{%\s*if [^%]+%\})?/[^/]+", tail):
            raise ValueError(f"Unsupported dynamic link {value}")
        return "{{ route_path(" + match[1] + ") }}" + tail.replace("/", "#", 1)
    if "{{" in value or "{%" in value:
        raise ValueError(f"Unsupported link {value}")
    return value


class Rewrite(HTMLParser):
    """Edit only start-tag spans. Kida strings, code samples and script text are opaque."""

    def __init__(self, text, paths, assets, *, rendered=False):
        super().__init__(convert_charrefs=False)
        self.text, self.paths, self.assets = text, paths, assets
        self.lines = _lines(text)
        self.edits = []
        self.feed(text if rendered else _scan(text)[0])
        self.close()

    def handle_starttag(self, tag, attrs):
        line, col = self.getpos()
        start = self.lines[line - 1] + col
        masked = self.get_starttag_text()
        original = self.text[start : start + len(masked)]
        keys = dict(attrs)
        if "data-page" in keys and "hidden" in keys:
            hidden = re.search(r"""\s+hidden(?=\s|>)""", masked)
            if not hidden:
                raise ValueError("Expected a boolean hidden attribute on inactive views")
            self.edits.append((start + hidden.start(), start + hidden.end(), ""))
        for m in ATTR.finditer(masked):
            name = m[1].lower()
            a, b = m.span(3)
            value = original[a:b]
            if name in ("href", "src"):
                new = (
                    PUBLIC + value
                    if value in self.assets
                    else link(value, self.paths)
                    if name == "href"
                    else value
                )
                if value != new:
                    self.edits.append((start + a, start + b, new))
            if name in ("data-anchor", "data-place") and "id" not in keys:
                self.edits.append((start + m.start(), start + m.start(), f' id="{value}"'))

    def result(self):
        text = self.text
        for a, b, replacement in sorted(self.edits, reverse=True):
            text = text[:a] + replacement + text[b:]
        return text


def declarations(doc, names):
    if not names:
        return ""
    entries = []
    for name in sorted(set(names)):
        d = doc.data_by_name()[name]
        entries.append(f'[{name}]\ntype = "{render_type(d.type)}"\nshared = "{name}"')
    records = []
    for t in doc.types:
        fields = [f'{k} = "{render_type(v)}"' for k, v in t.fields]
        records.append("\n".join([f"[types.{t.name}]", *fields]))
    return "@data\n" + "\n\n".join(records + entries) + "\n\n"


def template(title, body, data="", lang="en", description=None):
    desc = f"description = {json.dumps(description, ensure_ascii=False)}\n" if description else ""
    return (
        f"@plume 1\ntitle = {json.dumps(title, ensure_ascii=False)}\nlang = {json.dumps(lang)}\n{desc}\n"
        + data
        + "@layout\n"
        + body
        + "\n"
    ).encode()


def bind_tabs(body, keys, policy):
    for target, label in policy.get("tabs", {}).items():
        key, spot = target.split("/")
        if key in keys:
            token = f"<button>{label}</button>"
            if len(keys) != 1 or body.count(token) != 1 or re.search(r"[<>]", label):
                raise ValueError("Expected one literal tab button in a static view")
            body = body.replace(token, f'<button id="{spot}" data-route-tab>{label}</button>')
    return body


def project(raw, data, doc, items, report, policy):
    paths = report["paths"]
    assets = policy.get("files", [])
    components = extract(raw, items)
    shell = parse(components.pop("page.plume").decode(), Report())
    if shell is None:
        raise ValueError("Could not parse the extracted shell")
    layout = shell.layout.source
    files = {}
    for d in doc.data:
        if not isinstance(d.source, FileSource) or d.source.pick or d.state or d.doc:
            raise ValueError("Migration requires plain file-backed data")
        files["_data/" + d.name + ".json"] = data[d.source.path]
    names = set()
    calls = []
    for item in items:
        name = item["name"]
        owner = "_components/" + name + ".plume"
        head, tail, call = wrapper(item)
        body = components[owner][len(head) : -len(tail)].decode().replace("\r\n", "\n")
        if item["views"]:
            calls.append(call.decode())
            args = item["props"].copy()
            if item["kind"] == "collection":
                loop = next(b for b in _scan(body)[1] if b.start == 0 and b.words[0] == "for")
                element = next(e for e in Elements(body, _scan(body)[0]).items if e.key)
                key = KEY.fullmatch(element.key)[1]
                args.append("route_key")
                body = (
                    body[: loop.body]
                    + "{% if "
                    + key
                    + " == route_key %}"
                    + body[loop.body : loop.close]
                    + "{% end %}"
                    + body[loop.close :]
                )
            for key in item["views"]:
                args_in = item["props"].copy()
                if item["kind"] == "collection":
                    args_in.append(json.dumps(key))
                page = "{{ " + name + "(" + ", ".join(args_in) + ") }}"
                path = (paths[key].strip("/") + "/page.plume").lstrip("/")
                files[path] = template(
                    report["titles"][key],
                    page,
                    declarations(doc, item["props"]),
                    doc.meta.lang,
                    doc.meta.description,
                )
            body = bind_tabs(body, item["views"], policy)
            body = "{% def " + name + "(" + ", ".join(args) + ") %}" + body + "{% end %}"
        elif item["kind"] == "landmark":
            names.update(item["props"])
            body = "{% def " + name + "(" + ", ".join(item["props"]) + ") %}" + body + "{% end %}"
        else:
            layout = layout.replace(call.decode(), "")
        files[owner] = template(name, Rewrite(body, paths, assets).result())
    pattern = r"\s*".join(map(re.escape, calls))
    layout, n = re.subn(pattern, "{% block content %}{% end %}", layout)
    if n != 1:
        raise ValueError("Views must be contiguous siblings with a shared shell")
    layout = Rewrite(layout, paths, assets).result()
    names.update(d.name for d in doc.data if re.search(r"\b" + re.escape(d.name) + r"\b", layout))
    files["_layout.plume"] = template(doc.meta.title, layout, declarations(doc, names), doc.meta.lang)
    if "_components/route_path.plume" in files:
        raise ValueError("Reserved component route_path")
    cases = "".join(
        ("{% if " if i == 0 else "{% elif ") + f'key == "{key}" %}}' + path
        for i, (key, path) in enumerate(paths.items())
    )
    files["_components/route_path.plume"] = template(
        "Routes", "{% def route_path(key: str) %}" + cases + "{% else %}/_missing{% end %}{% end %}"
    )
    return files


def validate(tree, paths, rendered, policy):
    """Compare every article after applying only the approved navigation changes."""
    expected = {}
    for el in Elements(rendered).items:
        if el.key:
            body = bind_tabs(rendered[el.start : el.end], [el.key], policy)
            expected[el.key] = Rewrite(body, paths, policy.get("files", []), rendered=True).result()
    issues = tree.check()
    if issues:
        raise ValueError("\n".join(i.format() for i in issues[:5]))
    for key, url in paths.items():
        result = tree.render(url)
        element = next(e for e in Elements(result).items if e.key == key)
        if result[element.start : element.end] != expected[key]:
            raise ValueError(f"Content drifted during migration of {key}")


def check_documents(paths: dict[str, str], pages: dict[str, str]):
    """Check the frozen URL contract after migration and after subsequent native edits."""
    if set(pages) != set(paths.values()) or len(pages) != len(paths):
        raise ValueError("Generated route set drifted")
    indexes = {}
    for key, url in paths.items():
        index = Index(pages[url])
        if list(index.roots) != [key] or "hidden" in index.roots[key]:
            raise ValueError(f"Expected one active {key} at {url}")
        if len(index.ids) != len(set(index.ids)):
            raise ValueError(f"Duplicate id at {url}")
        indexes[url] = index
    for url, index in indexes.items():
        for href in index.links:
            dest = urlsplit(href)
            if not dest.netloc and not dest.scheme and dest.fragment:
                target = indexes.get((dest.path.rstrip("/") or "/") if dest.path else url)
                if target and dest.fragment not in target.ids:
                    raise ValueError(f"{url} links to missing anchor {href}")


def migrate(path: Path, out: Path | None = None, policy=None):
    policy = {} if policy is None else policy
    source = inspect_page(path)
    page, rendered, items = source.page, source.rendered, source.items
    if page.blocks:
        raise ValueError("Migration cannot preserve standalone page blocks: " + ", ".join(page.blocks))
    doc = page.document
    if doc.interactions or doc.live or doc.keeps or doc.meta.regions or doc.meta.route not in (None, "/"):
        raise ValueError("Map host effects, regions and non-root mounts explicitly before migration")
    report = plan(page, rendered, items, policy)
    if out is None:
        return report
    if report["unresolved"] or report["missing_assets"]:
        raise ValueError(
            f"Review fragment and asset mappings: {report['unresolved'] + report['missing_assets']}"
        )
    files = project(source.raw, source.data, doc, items, report, policy)
    assets = policy.get("files", [])
    for name in assets:
        if name == "routes.js":
            raise ValueError("Reserved asset routes.js")
        files[".public/" + asset_name(name)] = read(path.parent, name)
    paths = report["paths"]
    files[".public/routes.js"] = (
        "window.plumeRoutes = Object.freeze(" + json.dumps(paths) + ");\n" + LEGACY
    ).encode()
    files[SITE] = metadata(
        {
            "version": 1,
            "routes": paths,
            "files": ["routes.js", *assets],
            "styles": policy.get("styles", []),
            "scripts": ["routes.js", *policy.get("scripts", [])],
        }
    )
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "app"
        write(root, files)
        validate(RouteTree.load(root), paths, rendered, policy)
    write(out, files)
    return report


LEGACY = """(() => {
  const redirect = () => {
    const [key, ...rest] = location.hash.slice(1).split('/');
    if (location.pathname !== '/' || !Object.hasOwn(plumeRoutes, key)) return;
    const dest = plumeRoutes[key] + location.search + (rest.length ? '#' + rest.join('/') : '');
    location.replace(dest);
  };
  redirect();
  addEventListener('hashchange', redirect);
})();
"""

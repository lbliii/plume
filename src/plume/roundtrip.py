"""Plume source projections. No host imports and no writes to an existing app."""

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from plume.boundaries import boundaries, views
from plume.diagnostics import PlumeError, PlumeInputError, Report
from plume.model import FileSource, SharedSource
from plume.page import Page
from plume.parser import parse
from plume.routes import RouteTree
from plume.site import SITE, Site, read


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def files(root: Path, name: str, raw: bytes) -> dict[str, bytes]:
    doc = parse(raw.decode(), Report())
    if doc is None:
        raise ValueError(f"Cannot parse {name}")
    result = {}
    for d in doc.data:
        if isinstance(d.source, FileSource):
            rel = (Path(name).parent / d.source.path).as_posix()
        elif isinstance(d.source, SharedSource):
            rel = "_data/" + d.source.name + ".json"
            if not (root / rel).exists():
                rel = "_data/" + d.source.name + ".toml"
        else:
            continue
        if not rel.endswith(".json") and not (isinstance(d.source, SharedSource) and rel.endswith(".toml")):
            raise ValueError("Only JSON data sources are supported")
        result[rel] = read(root, rel)
    return result


def write(root: Path, data: dict[str, bytes]):
    for key in data:
        if not key or "\\" in key or any(p in ("", ".", "..") for p in key.split("/")):
            raise ValueError("Unsafe project path")
    root.mkdir()
    for name, raw in data.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(raw)


def wrapper(item):
    name = item["name"]
    header = f'@plume 1\ntitle = "{name}"\n\n@layout\n'
    if item["kind"] == "definition":
        return header.encode(), b"\n", ("{# plume:def " + name + " #}").encode()
    call = name + "(" + ", ".join(item["props"]) + ")"
    return (header + "{% def " + call + " %}").encode(), b"{% end %}\n", ("{{ " + call + " }}").encode()


def extract(raw: bytes, items: list[dict]) -> dict[str, bytes]:
    result = {}

    def body(parent, start, end):
        pieces = []
        for item in items:
            if item["parent"] != parent:
                continue
            head, tail, call = wrapper(item)
            name = item["name"]
            result["_components/" + name + ".plume"] = head + body(name, item["start"], item["end"]) + tail
            pieces.extend([raw[start : item["start"]], call])
            start = item["end"]
        return b"".join(pieces) + raw[start:end]

    result["page.plume"] = body(None, 0, len(raw))
    return result


@dataclass
class Inspection:
    raw: bytes
    data: dict[str, bytes]
    page: Page
    rendered: str
    items: list[dict]
    suggestions: list[dict]
    skipped: list[str]


def inspect_page(path: Path, *, filename: str | None = None) -> Inspection:
    raw = read(path.parent, path.name)
    data = files(path.parent, path.name, raw)
    page = Page.from_string(raw.decode(), path)
    rendered = page.render()
    items, suggestions, skipped = boundaries(raw, page.document, page.context(), rendered)
    warnings = [issue.format(filename or path.name) for issue in skipped]
    return Inspection(raw, data, page, rendered, items, suggestions, warnings)


def split(path: Path, out: Path | None = None, assets=()):
    source = inspect_page(path)
    raw, data, items = source.raw, source.data, source.items
    extras = {".assets/" + n: _asset(path.parent, n) for n in assets}
    report = {
        "suggestions": source.suggestions,
        "diagnostics": source.skipped,
        "assets": sorted(assets),
        "version": 1,
        "ok": True,
        "file": path.name,
        "sha256": digest(raw),
        "components": items,
        "data": sorted(data),
        "views": list(views(source.rendered)),
    }
    if out is not None:
        if not re.fullmatch(r"[\w.-]+\.plume", path.name):
            raise ValueError("Expected a standalone .plume filename")
        if MAP in data or any(n.startswith(".assets/") for n in data):
            raise ValueError("Data filename reserved by the project")
        if not items and not source.skipped:
            raise ValueError("No supported component boundaries found")
        owners = extract(raw, items)
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            write(root, owners | data)
            report["diagnostics"] = verify_render(root, source)
        project = owners | data | extras | {MAP: metadata(report)}
        if flatten(project)["page.plume"] != raw:
            raise ValueError("Generated source could not be folded losslessly")
        write(out, project)
    return report


MAP = ".plume-map.json"


def _asset(root, name):
    if not name.endswith((".js", ".css")):
        raise ValueError("Expected an explicit .js or .css asset")
    return read(root, name)


def snapshot(root: Path, assets=()):
    """Only Plume route sources, their declared data and named styles/scripts."""
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Expected a local Plume app directory")
    data = {}
    for folder, dirs, names in root.walk():
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "_data"))
        for name in sorted(names):
            path = folder / name
            if path.is_symlink() and not name.startswith("."):
                raise ValueError("Symlink in project: " + name)
            if name.endswith(".plume"):
                key = path.relative_to(root).as_posix()
                data[key] = read(root, key)
                data.update(files(root, key, data[key]))
    if (root / SITE).exists():
        data[SITE] = read(root, SITE)
        for url, raw in Site.load(root).assets.items():
            data[".public/" + Path(url).name] = raw
    if (root / MAP).exists():
        if assets:
            raise ValueError("Include assets at split time for mapped projects")
        data[MAP] = read(root, MAP)
        for name in json.loads(data[MAP])["assets"]:
            data[".assets/" + name] = _asset(root, ".assets/" + name)
    for name in assets:
        data[name] = _asset(root, name)
    if not data or not any(n.endswith(".plume") for n in data):
        raise ValueError("Expected a Plume app")
    return dict(sorted(data.items()))


def _contract(item):
    return tuple(item[k] for k in ("name", "parent", "kind", "props", "views"))


def flatten(base):
    """Rebuild the one-page source. Only consume names discovered in the trusted app."""
    if MAP not in base:
        return base
    meta = json.loads(base[MAP])
    if meta["version"] != 1:
        raise ValueError("Unsupported map version")
    page = base["page.plume"]
    remaining = dict(base)
    del remaining[MAP]

    def restore(parent, text):
        pieces = []
        for item in meta["components"]:
            if item["parent"] != parent:
                continue
            head, tail, call = wrapper(item)
            owner = "_components/" + item["name"] + ".plume"
            component = remaining.pop(owner)
            if not component.startswith(head) or not component.endswith(tail) or text.count(call) != 1:
                raise ValueError("Component contract changed: " + owner)
            before, _, text = text.partition(call)
            pieces.extend([before, restore(item["name"], component[len(head) : -len(tail)])])
        return b"".join(pieces) + text

    page = restore(None, page)
    if any(name.endswith(".plume") and name != "page.plume" for name in remaining):
        raise ValueError("Unmapped source in split project")
    return {
        "page.plume": page,
        **{name.removeprefix(".assets/"): raw for name, raw in remaining.items() if name != "page.plume"},
    }


def separate_output(root: Path, out: Path):
    if out.resolve().is_relative_to(root.resolve()):
        raise ValueError("Keep the output outside the original app")


def fold(root: Path, out: Path):
    separate_output(root, out)
    base = snapshot(root)
    if MAP not in base:
        raise ValueError("Only split projects have a standalone page")
    source = checked_source(base)
    name = json.loads(base[MAP])["file"]
    if not re.fullmatch(r"[\w.-]+\.plume", name):
        raise ValueError("Invalid standalone filename")
    source[name] = source.pop("page.plume")
    write(out, source)
    return {"ok": True, "version": 1, "file": name, "sha256": digest(source[name])}


def checked_source(base):
    """Reject lossy older mappings even if an edit would remove the affected block."""
    source = flatten(base)
    if expand(base, source) != base:
        raise ValueError("Source does not round-trip")
    return source


def expand(base, source):
    if MAP not in base:
        return source
    meta = json.loads(base[MAP])
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / "prototype"
        write(folder, source)
        inspected = inspect_page(folder / "page.plume", filename=meta["file"])
        raw, data, items = inspected.raw, inspected.data, inspected.items
        if list(map(_contract, items)) != list(map(_contract, meta["components"])):
            message = "Component boundaries, bindings or view identities changed"
            if inspected.skipped:
                message += ". " + "\n".join(inspected.skipped) + ". Split the standalone source again"
            raise ValueError(message)
        result = extract(raw, items) | data
        for name in meta["assets"]:
            result[".assets/" + name] = source[name]
        if set(result) != set(base) - {MAP}:
            raise ValueError("Project owner set changed")
        app = Path(tmp) / "app"
        write(app, result)
        diagnostics = verify_render(app, inspected)
    if source == flatten(base):
        result[MAP] = base[MAP]
    else:
        meta.update(
            diagnostics=diagnostics, components=items, suggestions=inspected.suggestions, sha256=digest(raw)
        )
        result[MAP] = metadata(meta)
    return result


def metadata(meta):
    return (json.dumps(meta, indent=2) + "\n").encode()


def verify_render(root: Path, source: Inspection):
    tree = RouteTree.load(root)
    if not tree.ok:
        raise ValueError(tree.issues[0].format())
    projected = tree.page("page.plume")
    if projected.render() != source.rendered:
        raise ValueError("Extracted components changed the rendered page")
    if projected.blocks != source.page.blocks:
        raise ValueError("Extracted components changed the page's named blocks")
    for name in source.page.blocks:
        try:
            original = source.page.render_block(name)
            actual = projected.render_block(name)
        except (PlumeError, PlumeInputError, KeyError) as exc:
            raise ValueError(f"Cannot independently render named block {name!r}") from exc
        if actual != original:
            raise ValueError(f"Extracted components changed the rendered block {name!r}")
    return source.skipped + [i.format() for i in tree.check()]

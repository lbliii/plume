"""Read-only design inventory and regression checks for Plume and Kida sources."""

import json
import tomllib
from collections import Counter
from pathlib import Path

from plume._design_css import Styles
from plume._design_templates import Templates
from plume._graph_project import _IGNORE
from plume.site import PUBLIC, Site, read

_SUFFIXES = (".css", ".plume", ".html", ".htm", ".kida")


def _sources(root, paths):
    sources = {}
    for name in paths:
        start = root / name
        if (
            name.is_absolute()
            or ".." in name.parts
            or any((root / part).is_symlink() for part in (name, *name.parents))
        ):
            raise ValueError(f"Expected an in-project source without symlinks: {name}")
        if start.is_file() and start.suffix in _SUFFIXES:
            sources[name.as_posix()] = None
            continue
        if not start.is_dir():
            raise ValueError(f"No source directory or supported file at {name}")
        site = Site.load(start)
        for style in site.styles:
            rel = (name / ".public" / style).as_posix()
            sources[rel] = site.assets[PUBLIC + style].decode()
        for folder, dirs, files in start.walk(on_error=_raise):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and d not in _IGNORE and not (folder / d).is_symlink()
            )
            for file in sorted(files):
                if file.startswith(".") or not file.endswith(_SUFFIXES):
                    continue
                if site.document and not file.endswith(".plume"):
                    continue
                path = folder / file
                if path.is_symlink():
                    raise ValueError(f"Symlinked source: {path.relative_to(root)}")
                if path.is_file():
                    sources[path.relative_to(root).as_posix()] = None
    if not sources:
        raise ValueError("No Plume, Kida or CSS sources found")
    for file, text in sorted(sources.items()):
        yield file, read(root, file).decode() if text is None else text


def _raise(error):
    raise error


def _identity(finding):
    def key(row):
        return (row["file"], row["selector"], row["property"], row["value"], tuple(row["conditions"]))

    return finding["code"], key(finding), key(finding["related"]) if "related" in finding else None


def _previous(baseline, scope):
    if baseline is None:
        return Counter()
    try:
        if (
            baseline["format"] != "plume.design/1"
            or baseline["scope"] != scope
            or baseline["errors"] != []
            or not isinstance(baseline["findings"], list)
        ):
            raise ValueError
        return Counter(_identity(f) for f in baseline["findings"] + baseline.get("reviews", []))
    except ValueError, TypeError, KeyError:
        raise ValueError("Expected a complete plume design report with the same source selection") from None


def _configured_sources(root):
    project = root / "pyproject.toml"
    if not project.is_file():
        return ()
    return design_sources(tomllib.loads(read(root, project.name).decode()))


def design_sources(data):
    for name in ("tool", "plume", "design"):
        if name not in data:
            return ()
        data = data[name]
        if not isinstance(data, dict):
            raise ValueError("Expected a [tool.plume.design] table")
    entries = data.get("include")
    if (
        set(data) != {"include"}
        or not isinstance(entries, list)
        or not entries
        or not all(isinstance(item, str) and item.strip() for item in entries)
    ):
        raise ValueError("Expected [tool.plume.design] with a nonempty include list")
    return entries


def inventory(root, *, include=(), baseline=None):
    """Inspect authored files only. A prior inventory discounts matching occurrences."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a regular project directory")
    paths = sorted(set(map(Path, include or _configured_sources(root)))) or [Path(".")]
    scope = [path.as_posix() for path in paths]
    prior = _previous(baseline, scope)
    styles, templates = Styles(), Templates(root)
    files = []
    for file, text in _sources(root, paths):
        files.append(file)
        if file.endswith(".css"):
            styles.read(file, text)
        else:
            templates.read(file, text, styles)
    report = styles.report()
    for finding in (*report["findings"], *report["reviews"]):
        key = _identity(finding)
        finding["new"] = prior[key] == 0
        if prior[key]:
            prior[key] -= 1
    components = templates.report()
    templates.connect_styles(report)
    errors = templates.errors + styles.errors
    return dict(
        format="plume.design/1", scope=scope, files=files, components=components, errors=errors, **report
    )


def lookup(report, name):
    components = [c for c in report["components"] if c["name"] == name]
    tokens = [t for t in report["tokens"] if t["name"] == name]
    if not (components or tokens):
        raise ValueError(f"No component or token named {name!r} found in selected sources")
    return {
        "format": "plume.design.lookup/1",
        "components": components,
        "tokens": tokens,
        "errors": report["errors"],
    }


def describe(report):
    for error in report["errors"]:
        yield f"{error['file']}:{error['line']}  {error['message']}"
    for c in report["components"]:
        params = []
        for p in c["params"]:
            label = p["name"]
            if p["type"]:
                label += ": " + p["type"]
            if not p["required"] and not label.startswith("*"):
                label += " = …"
            params.append(label)
        yield f"{c['file']}:{c['line']}  {c['name']}({', '.join(params)})"
        for site in c["examples"]:
            yield f"  called at {site['file']}:{site['line']}"
        for page in c["pages"]:
            yield f"  used by {page}"
    for token in report["tokens"]:
        for d in token["definitions"]:
            yield f"{d['file']}:{d['line']}  {d['selector']}  {token['name']} = {d['value']}"
        for use in token["references"]:
            yield f"  {use['file']}:{use['line']}  {use['selector']}  {use['property']}"
        for page in token["candidate_pages"]:
            yield f"  possible match in {page}"


def summary(report, review=False):
    new = [f for f in report["findings"] if f["new"]]
    yield (
        f"{len(report['components'])} components, {len(report['tokens'])} token names, "
        f"{len(report['queries'])} queries, {len(new)} new findings"
    )
    for error in report["errors"]:
        yield f"{error['file']}:{error['line']}  {error['message']}"
    for f in new:
        yield (f"{f['file']}:{f['line']}  {f['code']}  {f['selector']}  {f['property']} = {f['value']}")

    reviews = [r for r in report["reviews"] if r["new"]]
    if reviews:
        yield f"{len(reviews)} new design review candidates" + ("" if review else " (use --review)")
    if review:
        for r in reviews:
            detail = (
                f"{r['file']}:{r['line']}  {r['code']}  {r['selector']}  {r['property']} = {r['value']}"
            )
            if other := r.get("related"):
                target = other["property"] if other["property"].startswith("--") else other["selector"]
                detail += f" vs {target} = {other['value']} at {other['file']}:{other['line']}"
            yield " ".join(detail.split()) + "  " + r["reason"]


def run(args):
    try:
        if args.review and args.focus is not None:
            raise ValueError("Choose --review or --focus")
        baseline = None
        if args.baseline:
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            if not isinstance(baseline, dict):
                raise ValueError("Expected a plume design JSON object")
        report = inventory(args.path, include=args.include, baseline=baseline)
        if args.focus is not None:
            report = lookup(report, args.focus)
    except (ValueError, OSError, RecursionError) as error:
        print(json.dumps({"error": str(error)}) if args.json else str(error))
        return 2
    render = describe(report) if args.focus is not None else summary(report, args.review)
    print(json.dumps(report, sort_keys=True) if args.json else "\n".join(render))
    if report["errors"]:
        return 2
    if args.check_literals:
        return int(any(f["new"] and f["code"].startswith("literal-") for f in report["findings"]))
    return int(
        args.check
        and (
            any(f["new"] for f in report["findings"])
            or args.review
            and any(r["new"] for r in report["reviews"])
        )
    )

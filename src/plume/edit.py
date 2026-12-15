"""One editable projection. Validate edits against a fresh snapshot before staging."""

import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from plume.boundaries import views
from plume.describe import describe
from plume.diagnostics import Report
from plume.parser import parse
from plume.roundtrip import (
    MAP,
    checked_source,
    digest,
    expand,
    separate_output,
    snapshot,
    write,
)
from plume.routes import RouteTree

MARK = b"@@plume-"
END = b"\n@@plume-end\n"


def _header(base):
    hashes = {k: digest(v) for k, v in sorted(base.items())}
    return b"Plume edit v1 " + digest(json.dumps(hashes).encode()).encode() + b"\n"


def _marker(name):
    return MARK + b"source " + json.dumps(name).encode() + b"\n"


def _candidate(raw, base):
    header = _header(base)
    if not raw.startswith(header):
        raise ValueError("Stale project or unsupported edit file. Reassemble and rebase edits.")
    pos = len(header)
    result = {}
    originals = checked_source(base)
    for name, original in originals.items():
        marker = _marker(name)
        if not raw.startswith(marker, pos):
            raise ValueError("Missing or altered boundary: " + name)
        start = pos + len(marker)
        end = raw.find(END, start)
        if end < 0 or MARK in raw[start:end]:
            raise ValueError("Invalid boundary: " + name)
        content = raw[start:end]
        content.decode()
        if content != original and (name == ".plume-site.json" or name == ".public/routes.js"):
            raise ValueError("Generated routing metadata changed")
        # Check bindings before validation can read a newly named file.
        if (
            name.endswith(".plume")
            and content != original
            and _declarations(content) != _declarations(original)
        ):
            raise ValueError("Declarations changed: " + name)
        result[name] = content
        pos = end + len(END)
    if pos != len(raw):
        raise ValueError("Unexpected trailing source")
    return base if result == originals else expand(base, result)


def _declarations(raw):
    report = Report()
    doc = parse(raw.decode(), report)
    if not doc or not report.ok:
        raise ValueError("Invalid Plume declarations")
    # Includes file, shared and pick identities, state, defaults and all effects.

    def strip(items):
        return tuple(replace(item, line=None) for item in items)

    return (
        doc.version,
        doc.meta,
        strip(doc.types),
        strip(doc.data),
        strip(doc.interactions),
        strip(doc.live),
        strip(doc.keeps),
    )


def _render(project):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "app"
        write(root, project)
        tree = RouteTree.load(root)
        if not tree.ok:
            raise ValueError(tree.issues[0].format())
        diagnostics = [i.format() for i in tree.check()]
        urls, issues = tree.urls()
        if issues:
            raise ValueError(issues[0].format())
        if MAP in project:
            page = tree.page("page.plume")
            # A standalone block is callable independently of the active hash view.
            blocks = {name: page.render_block(name) for name in page.blocks}
            pages = {key: (html, blocks) for key, html in views(page.render()).items()}
        else:
            pages = {}
            for url in urls:
                route, params = tree.match(url)
                blocks = {
                    (rel, name): tree.render_region(rel, name, params, url=url)
                    for rel in (*route.layouts, route.page)
                    for name in tree.page(rel).blocks
                }
                pages[url] = tree.render(url), blocks
        info = describe(root)

        def clean(val):
            if isinstance(val, dict):
                return {k: clean(v) for k, v in val.items() if k != "line"}
            if isinstance(val, (tuple, list)):
                return [clean(v) for v in val]
            return val

        contract = clean({k: info[k] for k in ("files", "routes", "components")})
        return pages, contract, diagnostics


def assemble(root: Path, out: Path, assets=()):
    separate_output(root, out)
    base = snapshot(root, assets)
    source = checked_source(base)
    pages, _, diagnostics = _render(base)
    chunks = [_header(base)]
    for name, raw in source.items():
        if MARK in raw:
            raise ValueError("Reserved edit marker in " + name)
        chunks.extend([_marker(name), raw, END])
    with out.open("xb") as f:
        f.write(b"".join(chunks))
    return {
        "ok": True,
        "version": 1,
        "sources": list(source),
        "views": list(pages),
        "diagnostics": diagnostics,
    }


def review(root: Path, edit: Path, out: Path | None = None, owners=(), allowed=(), assets=()):
    base = snapshot(root, assets)
    candidate = _candidate(edit.read_bytes(), base)
    before, contract, diagnostics = _render(base)
    after, new_contract, new_diagnostics = _render(candidate)
    if contract != new_contract or set(before) != set(after):
        raise ValueError("Route, component or data contract changed")
    for issue in new_diagnostics:
        if issue not in diagnostics:
            raise ValueError(issue)
    changed = sorted(n for n in base if n != MAP and candidate[n] != base[n])
    global_assets = any(n.startswith(".public/") or n.endswith((".css", ".js")) for n in changed)
    affected = sorted(k for k in before if global_assets or before[k] != after[k])
    if out is not None:
        separate_output(root, out)
        if not set(changed) <= set(owners):
            raise ValueError("Unapproved owners: " + ", ".join(sorted(set(changed) - set(owners))))
        if not set(affected) <= set(allowed):
            raise ValueError("Unapproved views: " + ", ".join(sorted(set(affected) - set(allowed))))
        if snapshot(root, assets) != base:
            raise ValueError("Project changed during review")
        write(out, candidate)
    return {
        "ok": True,
        "version": 1,
        "owners": changed,
        "views": affected,
        "global_assets": global_assets,
        "diagnostics": new_diagnostics,
        "staged": out is not None,
    }


def run(args):
    from plume.roundtrip import fold, split

    if args.cmd == "migrate":
        from plume.migrate import migrate
        policy = json.loads(args.policy.read_text(encoding="utf-8")) if args.policy else {}
        return migrate(args.file, args.out, policy)
    if args.cmd == "map":
        return split(args.file)
    if args.cmd == "split":
        return split(args.file, args.out, args.asset)
    if args.cmd == "fold":
        return fold(args.app, args.out)
    if args.cmd == "assemble":
        return assemble(args.app, args.out, args.asset)
    return review(args.app, args.edit, args.out, args.owner, args.view, args.asset)

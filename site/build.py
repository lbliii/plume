"""Build the offline Plume gallery from trusted, public example sources only."""

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from urllib.parse import urlsplit

from plume import Page, __version__, analyze, local, motion
from plume.enhance import runtime_source
from plume.analysis import analyze_app, html_report
from plume.delivery import build_optimized
from plume.edit import assemble, review
from plume.ownership import html_report as ownership_html
from plume.ownership import infer
from plume.roundtrip import split
from plume.routes import RouteTree

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parent / "examples"
DOCS = "https://lbliii.github.io/plume/docs/"


class Pick(NamedTuple):
    title: str
    goal: str
    description: str
    route: str
    guide: str


# The same ordered catalog powers the homepage and the gallery.
PICKS = {
    "fieldnotes": Pick(
        "Field notes", "Review an edit before staging",
        "Rename an entry, then rename the journal. See why only one edit changes the home page.",
        "/field", DOCS + "review/",
    ),
    "routes/docs": Pick(
        "Documentation", "Build a site with shared layouts",
        "Follow a handbook link into an article. Find the layout that keeps the section navigation in view.",
        "/", DOCS + "routes/",
    ),
    "gilded": Pick(
        "Gilded", "Give a prototype real URLs",
        "Follow links from the product pages into the docs. They all began as views in a single prototype.",
        "/", "how.html#case",
    ),
    "stress/dashboard": Pick(
        "Atlas analytics", "Prototype an internal dashboard",
        "Change a date range or audience segment. The gallery has nine saved reports to choose from.",
        "/", DOCS + "hosting/",
    ),
    "live/runs": Pick(
        "Live collaboration", "Design a live feed",
        "Send a status update and watch the second reader’s screen. Both readers run locally in this preview.",
        "/runs/r1", DOCS + "live/",
    ),
    "desktop/chat": Pick(
        "Messages", "Prototype a desktop workspace",
        "Search a thread, then send a reply. Messages in this preview stay in the browser.",
        "/", DOCS + "hosting/",
    ),
    "choreography": Pick(
        "Motion scenes", "Coordinate motion across elements",
        "Open a magazine, edit a print or take a lens apart on one reversible timeline.",
        "/", DOCS + "motion/",
    ),
    "motion": Pick(
        "Form Studies", "Carry an object between views",
        "Open a print, follow the artwork and reverse the inspector.",
        "/", DOCS + "motion/",
    ),
    "motion-study": Pick(
        "Bloom", "Add a browser-only gesture",
        "Drag a rosette and release its rings on a spring, or use the keyboard.",
        "/", DOCS + "interactions/",
    ),
}

def inventory():
    for path in sorted(EXAMPLES.rglob("*.plume")):
        rel = path.relative_to(EXAMPLES)
        if len(rel.parts) == 1 or rel.parts[0] in ("desktop", "stress"):
            yield rel.with_suffix("").as_posix(), path
        elif path.name == "_layout.plume" and not any(
            (p / "_layout.plume").exists() for p in path.parent.parents if p.is_relative_to(EXAMPLES)
        ):
            yield rel.parent.as_posix(), path.parent


def assignment(app, before, after, draft):
    assemble(app, draft)
    source = draft.read_bytes()
    if source.count(before.encode()) != 1:
        raise ValueError(f"Expected a unique edit for {before!r}")
    draft.write_bytes(source.replace(before.encode(), after.encode()))
    return review(app, draft)


def journal_reviews(src, out):
    """Publish the exact inputs behind the two homepage reports."""
    with TemporaryDirectory() as folder:
        kit = Path(folder) / "try-plume"
        app = kit / "fieldnotes"
        shutil.copytree(src, app)
        reports = []
        for name, before, after in (
            ("entry", "First light.", "Daybreak."),
            ("header", ">Ridge journal<", ">Trail journal<"),
        ):
            draft = kit / f"{name}.plume-edit"
            report = assignment(app, before, after, draft)
            # Keep the scratch copy outside the ZIP. The links show this draft,
            # while the download lets readers review it against the original.
            candidate = Path(folder) / name
            review(app, draft, candidate, report["owners"], report["views"])
            root = out / "preview" / f"draft-{name}"
            files = page_files(RouteTree.load(candidate).build(root))
            for file in files.values():
                preview(root / file, root, files, "fieldnotes", {})
            reports.append({
                **report,
                "before": before.strip("><"),
                "after": after.strip("><"),
                "pages": {url: (root / file).relative_to(out).as_posix() for url, file in files.items()},
            })
        shutil.copyfile(HERE / "try-plume.txt", kit / "README.txt")
        shutil.make_archive(str(out / "try-plume"), "zip", folder, kit.name)
        return reports


def page_files(urls):
    return {url: (url.strip("/") + "/" if url != "/" else "") + "index.html" for url in urls}


def preview(path, root, sites, key, table):
    """Relocate links for file:// browsing without changing measured build files."""
    html = path.read_text()
    prefix = os.path.relpath(root, path.parent) + "/"

    def relative(m):
        raw = m[2]
        dest = urlsplit(raw)
        if dest.netloc:
            return m[0]
        if dest.path.startswith("/_site/"):
            return m[1] + prefix + raw[1:]
        route = dest.path.rstrip("/") or "/"
        if route not in sites:
            if key in ("desktop/files", "desktop/player") and m[1].startswith("href"):
                return (
                    'aria-disabled="true" title="Host navigation unavailable in this study" data-host-path="'
                    + raw
                )
            return m[0]
        return m[1] + prefix + sites[route] + raw[len(dest.path) :]

    html = re.sub(r"""(\b(?:href|src)=["'])(/[^"']*)""", relative, html)
    if key == "choreography":
        html = html.replace("https://lbliii.github.io/plume/motion.html", prefix + "../../motion.html")
        html = html.replace(
            "https://github.com/lbliii/plume/tree/master/examples/choreography",
            prefix + "../../gallery.html#choreography/source",
        )
    # Offline examples have no POST backend. Keep the example endpoint
    # inspectable and block native submission even if JavaScript is off.
    if "<form" in html or key == "live/runs":
        html = re.sub(r'(<form\b[^>]*?\s)action="(/[^"]*)"', r'\1data-host-action="\2"', html)
        html = html.replace(
            "<head>",
            """<head><meta http-equiv="Content-Security-Policy" content="form-action 'none'">""",
            1,
        )
    if key == "gilded":
        routes = root / "_site/routes.js"
        if routes.exists():
            mapped = {k: prefix + sites[v] for k, v in table.items()}
            html = html.replace(
                f'<script defer src="{prefix}_site/routes.js"></script>',
                "<script>window.plumeRoutes = Object.freeze(" + json.dumps(mapped) + ");</script>",
            )
    if key in ("desktop/chat", "live/runs"):
        adapter = "chat" if key == "desktop/chat" else "runs"
        html = html.replace("</body>", f'<script src="{prefix}../../{adapter}.js"></script></body>')
    elif "<form" in html and key != "stress/feed":
        html = html.replace(
            "</body>",
            """<script>
document.addEventListener('submit', e => {
  e.preventDefault();
  let message = e.target.querySelector('output');
  if (!message) message = e.target.appendChild(document.createElement('output'));
  message.textContent = 'This action needs a registered host handler. No data was sent.';
}, true);
</script></body>""",
        )
    url = next(u for u, file in sites.items() if root / file == path)
    notice = json.dumps({"gallery": key.replace("/", "-"), "route": url}).replace("<", r"\u003c")
    path.write_text(
        html.replace(
            "</body>", "<script>if(parent!==window) parent.postMessage(" + notice + ", '*')</script></body>"
        )
    )


def entry(key, src, out):
    slug = key.replace("/", "-")
    root = out / "preview" / slug
    reports = {}
    sources = {}
    edits = []
    if src.is_file():
        root.mkdir(parents=True)
        checked = analyze(src.read_text(), src)
        if checked.report.diagnostics:
            raise ValueError(checked.report.format(src.name))
        page = Page.load(src)
        html = page.render_document()
        (root / "index.html").write_text(html)
        urls = ["/"]
        title = page.title
        sources[src.name] = src.read_text()
        mapping = split(src)
        parts = [c["name"] + " · line " + str(c["line"]) for c in mapping["components"]]
        ownership = parts or [src.name + " · single page"]
        size = len(html.encode())
        reports["Page map"] = mapping
        mode = "Standalone HTML"
        if 'do = "post"' in src.read_text():
            mode = "Host handles forms"
    else:
        tree = RouteTree.load(src)
        if tree.check():
            raise ValueError(str(tree.check()))
        base = analyze_app(src)
        size = base["totals"]["build_bytes"]
        reports["Delivery"] = html_report(base)
        mode = "Host handles forms" if tree.has_posts else "Static routes"
        if tree.has_live:
            mode = "Live host required"
        title = key.replace("/", " · ").replace("_", " ").title()
        if tree.site.document:
            # Start with an owner-free input for the two dedicated benchmarks.
            with TemporaryDirectory() as tmp:
                staged = Path(tmp) / "reviewed"
                findings = infer(src, out=staged, include_scripts=key == "gilded")
                reports["Ownership"] = ownership_html(findings)
                reports["Delivery"] = html_report(analyze_app(staged))
                urls = build_optimized(RouteTree.load(staged), root)
                ownership = [
                    a["asset"] + " → " + (", ".join(a["owners"]) or "shared") for a in findings["assets"]
                ]
                mode = "Optimized documents"
                if key == "fieldnotes":
                    edits = journal_reviews(src, out)
                elif key == "gilded":
                    edits = [
                        assignment(staged, "Publish one guide.", "Publish one page.", Path(tmp) / "guide.plume-edit"),
                        assignment(staged, 'aria-label="Site"', 'aria-label="Main navigation"', Path(tmp) / "nav.plume-edit"),
                    ]
        else:
            urls = tree.build(root)
            ownership = [" → ".join(tree.chain(url)) for url in dict.fromkeys(urls)]
            ownership = list(dict.fromkeys(ownership))
        for path in sorted(src.rglob("*")):
            if path.is_file() and (
                path.suffix in (".plume", ".css", ".js") or path.name == ".plume-site.json"
            ):
                sources[path.relative_to(src).as_posix()] = path.read_text()
    files = page_files(urls)
    measured = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    table = tree.site.routes if key == "gilded" else {}
    for file in files.values():
        preview(root / file, root, files, key, table)
    if key == "gilded":
        nav = root / "_site/navigation.js"
        nav.write_text(
            nav.read_text()
            .replace(
                "a.pathname === plumeRoutes[current.dataset.page]",
                "a.pathname === new URL(plumeRoutes[current.dataset.page], location.href).pathname",
            )
            .replace(
                "a.pathname === plumeRoutes.installation",
                "a.pathname === new URL(plumeRoutes.installation, location.href).pathname",
            )
        )
    links = {}
    for label, report in reports.items():
        target = slug + "-" + label.lower().replace(" ", "-")
        if isinstance(report, str):
            target += ".html"
        else:
            target += ".json"
            report = json.dumps(report, indent=2)
        (out / target).write_text(report)
        links[label] = target
    pick = PICKS.get(key)
    name, desc, start = (pick.title, pick.description, pick.route) if pick else (
        title, key, "/" if "/" in files else urls[0]
    )
    if pick and start not in files:
        raise ValueError(f"Featured preview {key} has no route {start}")
    if key in ("desktop/files", "desktop/player", "desktop/editor", "desktop/settings"):
        mode = "Layout study · host actions unavailable"
    if key == "desktop/chat":
        mode = "Local chat adapter"
        sources["preview/chat.js"] = (HERE / "chat.js").read_text()
    if key == "live/runs":
        mode = "Local event adapter"
        sources["preview/runs.js"] = (HERE / "runs.js").read_text()
    row = {
        "id": slug,
        "title": name,
        "desc": desc,
        "mode": mode,
        "goal": pick.goal if pick else None,
        "guide": pick.guide if pick else None,
        "files": files,
        "start": start,
        "size": size,
        "measured": measured,
        "ownership": ownership,
        "links": links,
        "edits": edits,
    }
    (out / (slug + ".js")).write_text("window.sourceFiles = " + json.dumps(sources) + ";")
    return row


def studio(out):
    """Ship the same controller, local bindings and region swaps as real Plume apps."""
    folder = HERE / "motion"
    page = Page.load(folder / "studio.plume")
    for asset in ("studio.css", "studio.js"):
        shutil.copyfile(folder / asset, out / asset)
    (out / "plume.js").write_text(runtime_source())
    return (
        '<link rel="stylesheet" href="studio.css">'
        + local.wrap(page.render(), page.local_config)
        + motion.inline()
        + local.runtime_tag()
        + '<script src="plume.js"></script><script src="studio.js"></script>'
    )


def main(out, gilded=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty output directory")
    out.mkdir(parents=True, exist_ok=True)
    # GitHub Pages must serve _site assets and other literal paths.
    (out / ".nojekyll").touch()
    shutil.copyfile(HERE.parent / "LICENSE", out / "LICENSE")
    inputs = dict(inventory())
    inputs["motion-study"] = EXAMPLES / "motion-study/page.plume"
    inputs["fieldnotes"] = HERE / "fieldnotes"
    if gilded:
        for license_file in HERE.glob("*-OFL.txt"):
            shutil.copyfile(license_file, out / license_file.name)
        inputs["gilded"] = gilded
    order = [key for key in PICKS if key in inputs]
    rows = [entry(key, inputs[key], out) for key in dict.fromkeys(order + list(inputs))]
    (out / "catalog.js").write_text(
        "window.examples = " + json.dumps(rows) + ";\nwindow.featured = " + str(len(order)) + ";"
    )
    page = Page.load(HERE / "page.plume")
    for screen, label in {
        "index": "Build a website with Python",
        "gallery": "Python website examples with source code",
        "motion": "Motion Studio for interactive transition demos",
        "how": "How Plume traces an edit to its source files",
        "docs": "Try two edits in a sample Python site",
    }.items():
        rendered = page.render_document({"screen": screen, "release": __version__})
        if screen == "index":
            rendered = rendered.replace("<!-- review motion -->", motion.inline(timeline=True))
        if screen == "motion":
            rendered = rendered.replace("<!-- motion studio -->", studio(out))
        (out / (screen + ".html")).write_text(
            rendered.replace("<title>" + page.title + "</title>", "<title>" + label + " · Plume</title>")
        )
    for item in ("site.css", "site.js", "chat.js", "runs.js", "mark.svg"):
        shutil.copyfile(HERE / item, out / item)
    shutil.copytree(HERE / "fieldnotes", out / "fieldnotes")
    shutil.make_archive(str(out / "fieldnotes"), "zip", HERE, "fieldnotes")
    shutil.copytree(HERE.parent / "docs", out / "guides")
    print(f"Built {len(rows)} examples in {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--gilded", type=Path, help="Trusted, converted public Gilded app with ownership removed"
    )
    args = parser.parse_args()
    main(args.out, args.gilded)

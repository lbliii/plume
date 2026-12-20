"""Verify Furatena's Pages artifact and keep old bookmarks usable."""

import json
import os
import re
import shutil
from pathlib import Path

site = Path(__file__).resolve().parent
output = Path(os.environ.get("FURA_OUTPUT_ROOT", site)).resolve()
public = output / "pages"
prefix = "/plume/"
origin = "https://lbliii.github.io" + prefix


# Pages uses the standalone gallery at /plume/ in place of Furatena's home.
# The gallery has no #page-root for the docs shell to swap into #main.
_anchor = re.compile(r'<a\s[^>]*>')
_home = re.compile(r'\shref="' + re.escape(prefix) + r'(?:index\.html)?(?:[?#][^"]*)?"')
_shell_attrs = re.compile(r'\shx-(?:boost|target|swap|select|sync|preload)="[^"]*"')


def home_navigation(html: str) -> str:
    """Opt out of the inherited docs boost on all generated home links."""

    def replace(match: re.Match[str]) -> str:
        tag = match.group()
        if not _home.search(tag):
            return tag
        return _shell_attrs.sub("", tag[:-1]) + ' hx-boost="false">'

    return _anchor.sub(replace, html)


def stage() -> None:
    """Package only browser assets and portable metadata for GitHub Pages."""
    # Keep the original export (including its build manifest) intact for inspection.
    shutil.copytree(
        output / "public",
        public,
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.py", "*.pyc", "AGENTS.md", "export.manifest.json"
        ),
    )
    for path in public.rglob("*.html"):
        html = path.read_text()
        updated = home_navigation(html)
        if updated != html:
            path.write_text(updated)
    root = site.parent.as_posix() + "/"
    for metadata in public.rglob("*.json"):
        text = metadata.read_text()
        if root in text:
            portable = text.replace(root, "")
            json.loads(portable)
            metadata.write_text(portable)


def verify() -> None:
    catalog = json.loads((public / "catalog.json").read_text())
    if not catalog["pages"] or not (public / "search.json").stat().st_size:
        raise ValueError("Empty documentation export")
    for page in catalog["pages"]:
        url = page["url"]
        if not url.startswith(prefix):
            raise ValueError(f"Unexpected project URL {url}")
        folder = public / url.removeprefix(prefix)
        if not (folder / "index.html").is_file():
            raise ValueError(f"Missing HTML for {url}")
    search = json.loads((public / "search.json").read_text())
    indexed = {entry["url"] for entry in search["entries"]}
    guides = {"docs/", "docs/get-started/", "docs/review/", "docs/routes/", "docs/format/",
              "docs/interactions/", "docs/hosting/", "docs/live/", "docs/delivery/", "docs/cli/", "docs/preview/",
              "docs/pressroom/", "docs/replay/", "docs/optimization/", "docs/graph/", "docs/motion/", "docs/research/", "docs/pages/", "docs/sites/",
              "docs/running/", "docs/publishing/"}
    for route in sorted(guides | {""}):
        if route and origin + route not in indexed:
            raise ValueError(f"Missing search entry for {route}")
        index = public / route / "index.html"
        canonical = f'rel="canonical" href="{origin}{route}"'
        if (
            canonical not in index.read_text()
            or not (index.parent / "index.md").is_file()
        ):
            raise ValueError(f"Check canonical URL and Markdown for {index}")
    kit = public / "docs-theme/kit"
    if (site / "mark.svg").read_bytes() not in {icon.read_bytes() for icon in kit.glob("*.svg")}:
        raise ValueError("The published Brand Kit must include the Plume gallery feather")
    for name in ("llms.txt", "sitemap.xml"):
        if not (public / name).stat().st_size:
            raise ValueError(f"Empty {name}")


if __name__ == "__main__":
    stage()
    verify()

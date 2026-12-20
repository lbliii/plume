"""Public document policies are explicit. Defaults never promote content to a new URL."""

import base64
import hashlib
import json
import random
import shutil
from pathlib import Path

import pytest

from plume.analysis import analyze_app
from plume.cli import main
from plume.delivery import build_optimized, plan
from plume.migrate import migrate
from plume.modules import reviewed_svg
from plume.routes import RouteTree
from plume.site import SITE, Site


def _site(tmp_path):
    root = tmp_path / "app"
    src = tmp_path / "prototype"
    shutil.copytree(Path(__file__).parent / "fixtures/gilded", src)
    prototype = src / "website.plume"
    prototype.write_text(
        prototype.read_text().replace("@interactions", (src / "search.kida").read_text() + "\n@interactions")
    )
    config = json.loads((src / "policy.json").read_text())
    for name in config["files"]:
        if not (src / name).exists():
            (src / name).write_text("/* fixture */")
    migrate(prototype, root, config)
    (root / "_components" / "retired.plume").write_text(
        '@plume 1\ntitle = "Retired"\n@layout\n{% def retired() %}<i></i>{% end %}'
    )
    m = json.loads((root / SITE).read_text())
    for name in ("guide.css", "guide.js", "old.css"):
        m["files"].append(name)
        m["scripts" if name.endswith(".js") else "styles"].append(name)
        (root / ".public" / name).write_text("/* module */")
    m["delivery"] = {
        "public_search": True,
        "prefetch": ["/docs/quickstart"],
        "owners": {
            "old.css": ["_components/retired.plume"],
            "guide.css": ["_components/views_guides.plume"],
            "guide.js": ["_components/views_guides.plume"],
        },
    }
    (root / SITE).write_text(json.dumps(m))
    return root


def test_component_modules_and_search(tmp_path):
    root = _site(tmp_path)
    report = analyze_app(root)
    assert "/_site/old.css" in report["resources"]
    assert "/_site/old.css" not in report["candidate"]["resources"]
    reasons = {d["reason"]: d for d in report["decisions"]}
    assert "unused-component-asset" in reasons
    assert reasons["public-intent"]["routes"] == ["/docs/quickstart"]
    assert "repeated-template" not in reasons
    out = tmp_path / "opt"
    build_optimized(RouteTree.load(root), out)
    js = reasons["public-search"]["output"]
    for path, row in report["routes"].items():
        assert js in row["candidate_direct"]
        for name in ["/_site/guide.js", "/_site/guide.css"]:
            assert name in row["direct"]
            assert (name in row["candidate_direct"]) == path.startswith("/docs/")
        html = (out / path.strip("/") / "index.html").read_text()
        assert '<template id="search-index"></template>' in html
        assert html.index(js) < html.index("navigation.js")
    assert not (out / "_site/old.css").exists()
    assert (root / ".public/old.css").exists()
    assert "textContent" in (out / js.lstrip("/")).read_text()


@pytest.mark.parametrize("value", ["https://example.com", "/docs/check?secret", "//bad", "/not-a-route"])
def test_prefetch_does_not_accept_arbitrary_targets(tmp_path, value):
    root = tmp_path / "app"
    root.mkdir()
    (root / "page.plume").write_text(
        '@plume 1\ntitle = "Home"\n@layout\n<section data-page="home">Home</section>'
    )
    (root / SITE).write_text(
        json.dumps(
            {
                "version": 1,
                "files": [],
                "styles": [],
                "scripts": [],
                "routes": {"home": "/"},
                "delivery": {"prefetch": [value]},
            }
        )
    )
    with pytest.raises(ValueError, match="Prefetch"):
        analyze_app(root)


def test_rejects_untrusted_search_and_unknown_owner(tmp_path):
    root = _site(tmp_path)
    m = json.loads((root / SITE).read_text())
    m["delivery"]["owners"]["old.css"] = ["_components/typo.plume"]
    (root / SITE).write_text(json.dumps(m))
    with pytest.raises(ValueError, match="Unknown component"):
        analyze_app(root)
    layout = root / "_layout.plume"
    layout.write_text(
        layout.read_text().replace(
            '<template id="search-index">', '<template id="search-index"><strong>Unexpected</strong>'
        )
    )
    with pytest.raises(ValueError, match="search spans"):
        analyze_app(root)


def test_svg_requires_both_review_and_valid_structure():
    data = " ".join(str(random.Random(n).randrange(1000000)) for n in range(7000))
    svg = f'<svg xmlns="http://www.w3.org/2000/svg"><path d="M {data}"/></svg>'.encode()
    assert reviewed_svg(svg)

    def test(raw, approved):
        key = hashlib.sha256(raw).hexdigest()
        css = b'.x{background:url("data:image/svg+xml;base64,' + base64.b64encode(raw) + b'")}'
        site = Site(
            assets={"/_site/theme.css": css * 2},
            styles=("theme.css",),
            delivery={"reviewed_svg": [key] if approved else []},
        )
        return plan(site)

    assert test(svg, False).decisions[0]["action"] == "keep"
    candidate = test(svg, True)
    assert candidate.decisions[0]["reason"] == "reviewed-svg"
    assert candidate.site.assets[candidate.decisions[0]["output"]] == svg
    for payload in (
        b"<script/>",
        b'<use href="https://example.com"/>',
        b'<use href="#missing"/>',
        b'<path fill="url(https://example.com)"/>',
        b'<g onclick="foo"/>',
        b"<foreignObject/>",
        b'<?xml-stylesheet href="x"?>',
    ):
        assert not reviewed_svg(svg.replace(b"</svg>", payload + b"</svg>"))
    assert test(svg.replace(b"<path", b'<path onload="x"'), True).decisions[0]["reason"] == "unsupported-svg"


def test_analyze_browser_opt_in(tmp_path, capsys):
    assert main(["analyze", str(tmp_path), "--mobile", "--json"]) == 1
    assert "--browser" in json.loads(capsys.readouterr().out)["error"]


def test_analyze_browser_reports_wide_breaks_with_timing_evidence(tmp_path, capsys):
    pytest.importorskip("playwright.sync_api")
    (tmp_path / "page.plume").write_text(
        '@plume 1\ntitle = "Home"\n@layout\n'
        '<h1 style="font:32px monospace;width:8.5ch;overflow-wrap:anywhere">Markdown,</h1>'
    )
    assert main(["analyze", str(tmp_path), "--browser", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["ok"]
    for variant in ("current", "optimized"):
        assert any(
            message.startswith(f"{variant} / at 1440px") and "stranded punctuation" in message
            for message in report["diagnostics"]
        )
        assert report["browser"]["routes"]["/"][variant]["median"]["requests"] == 1


def test_cold_browser_sample(tmp_path):
    pytest.importorskip("playwright.sync_api")
    src = tmp_path / "app"
    src.mkdir()
    for path in (src, src / "about"):
        path.mkdir(exist_ok=True)
        (path / "page.plume").write_text('@plume 1\ntitle = "Home"\n@layout\n<h1>Hello</h1>')
    report = analyze_app(src, "/", browser=True, mobile=True)
    browser = report["browser"]
    assert browser["viewport"] == [390, 844] and list(browser["routes"]) == ["/"]
    for build in browser["routes"]["/"].values():
        assert build["median"]["encoded_bytes"] == report["routes"]["/"]["html_encoded"]
        assert build["median"]["requests"] == 1

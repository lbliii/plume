"""The CLI report, static writer and Chirp must agree on the same build."""

import asyncio
import base64
import gzip
import hashlib
import json
import random
import shutil
import struct
from pathlib import Path

import pytest

from plume.analysis import analyze_app, html_report
from plume.cli import main
from plume.delivery import build_optimized, plan
from plume.migrate import migrate
from plume.roundtrip import snapshot
from plume.routes import RouteTree
from plume.site import Site


def font(size=42000):
    # A synthetic envelope, not a real typeface. Large enough to exceed the deflate window.
    header = struct.pack(">4s4sIHHII", b"wOF2", b"OTTO", size, 1, 0, 100000, size - 64)
    return header + random.Random(3).randbytes(size - len(header))


def uri(payload):
    return "data:font/woff2;base64," + base64.b64encode(payload).decode()


def stylesheet(raw):
    return "\n".join(
        f"@font-face {{font-family:Demo;font-weight:{weight};src:url({q}{uri(raw)}{q}) format('woff2')}}"
        for weight, q in [(400, ""), (600, "'"), (700, '"')]
    )


def fixture(tmp_path):
    src = tmp_path / "demo.plume"
    src.write_text("""@plume 1
title = "Demo"
@layout
<nav><a href="#one">One</a><a href="#two">Two</a><template>private-marker</template></nav>
<main>
<section data-page="one" data-title="One">One</section>
<section hidden data-page="two" data-title="Two">Two</section>
</main>
""")
    (tmp_path / "demo.css").write_text(stylesheet(font()))
    app = tmp_path / "app"
    migrate(src, app, {"files": ["demo.css"], "styles": ["demo.css"]})
    (app / "actions.py").write_text("raise AssertionError('never import me')")
    return app


def assert_sizes(path, report):
    files = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    assert sum(map(len, files.values())) == report["totals"]["build_bytes"]
    assert (
        sum(len(v) if p.suffix == ".woff2" else len(gzip.compress(v, 6, mtime=0)) for p, v in files.items())
        == report["totals"]["build_encoded"]
    )
    for name, asset in report["resources"].items():
        assert hashlib.sha256(files[path / name.lstrip("/")]).hexdigest() == asset["sha256"]


def test_gilded(tmp_path):
    src = tmp_path / "prototype"
    shutil.copytree(Path(__file__).parent / "fixtures/gilded", src)
    prototype = src / "website.plume"
    prototype.write_text(
        prototype.read_text().replace("@interactions", (src / "search.kida").read_text() + "\n@interactions")
    )
    policy = json.loads((src / "policy.json").read_text())
    for name in policy["files"]:
        if not (src / name).exists():
            (src / name).write_text("/* fixture */")
    (src / "theme.css").write_text(
        stylesheet(font()) + "\n.a{background:url(data:image/svg+xml;base64,PHN2Zy8+)}" * 2
    )
    app = tmp_path / "gilded"
    migrate(src / "website.plume", app, policy)
    before = snapshot(app)
    path = "/docs/installation"
    report = analyze_app(app, path, "_components/shell_links.plume")
    assert len(report["routes"]) == 15
    assert [e["to"] for e in report["selection"]["paths"][path]] == [
        "_layout.plume",
        "_components/shell_header.plume",
        "_components/shell_links.plume",
    ]
    assert "_data/guides.json" in report["routes"][path]["owners"]
    assert "_components/views_guides.plume" not in report["routes"]["/"]["owners"]
    assert report["coverage"]["browser"] == "unmeasured"
    assert {d["reason"] for d in report["decisions"]} == {
        "identical-woff2",
        "svg-delivery-review",
        "repeated-template",
    }
    current = tmp_path / "plain"
    built = tmp_path / "out"
    tree = RouteTree.load(app)
    tree.build(current)
    assert build_optimized(tree, built) == tree.urls()[0]
    assert_sizes(current, report)
    assert_sizes(built, report["candidate"])
    assert snapshot(app) == before
    assert Site.load(app) == tree.site
    original = (current / "_site/theme.css").read_text()
    compiled = next((built / "_site").glob("*.css")).read_text()
    woff = next((built / "_site").glob("*.woff2"))
    assert woff.read_bytes() == font()
    assert original.replace(uri(font()), woff.name) == compiled
    assert report["candidate"]["totals"]["build_encoded"] < report["totals"]["build_encoded"]
    assert compiled.count("data:image/svg+xml") == 2


def test_cli_limits_and_projection(tmp_path, capsys):
    app = fixture(tmp_path)
    args = ["analyze", str(app), "--json", "--route", "/two", "--why", "/_site/demo.css"]
    assert main(args) == 0
    raw = capsys.readouterr().out
    assert "private-marker" not in raw and "base64" not in raw and str(tmp_path) not in raw
    assert main(args) == 0 and raw == capsys.readouterr().out
    report = json.loads(raw)
    assert report["selection"]["paths"]["/two"]
    baseline = tmp_path / "base.json"
    baseline.write_text(raw)
    budget = tmp_path / "budget.toml"
    budget.write_text("[candidate]\nstyle_encoded=100\n")
    assert main(args + ["--compare", str(baseline), "--budget", str(budget)]) == 1
    failed = json.loads(capsys.readouterr().out)
    assert not any(failed["delta"].values()) and failed["diagnostics"]
    budget.write_text("[totals]\nmax_html_encoded=999999")
    assert main(args + ["--budget", str(budget)]) == 0
    capsys.readouterr()
    for opts in [["--route", "/missing"], ["--why", "ghost"], ["--compare", str(budget)]]:
        assert main(args + opts) == 1
        assert json.loads(capsys.readouterr().out)["error"]
    assert main(["analyze", str(app), "--html"]) == 0
    assert "Delivery cost" in capsys.readouterr().out
    assert "</script><script>" not in html_report({"error": "</script><script>"})
    out = tmp_path / "output"
    assert main(["build", str(app), str(out), "--optimize"]) == 0
    assert main(["build", str(app), str(out), "--optimize"]) == 1
    assert main(["build", str(app), str(app / "oops"), "--optimize"]) == 1
    assert not (app / "oops").exists()


def test_conservative_rewrites():
    css = stylesheet(font())

    def build(text):
        site = Site(assets={"/_site/a.css": text.encode()}, styles=("a.css",))
        result = plan(site)
        assert result.site == site
        return [d["reason"] for d in result.decisions]

    assert build("/*" + css + "*/ .x{content:'" + uri(font()) + "'}") == []
    assert build(css.replace("src:", "other:")) == ["unsupported-font-context"]
    assert build(css.replace("url(", r"u\72 l(")) == ["unsupported-font-context"]
    assert build(css.replace("\n", "\r\n")) == ["unsupported-font-context"]
    assert build(stylesheet(b"oops")) == ["invalid-woff2"]
    assert build(stylesheet(font(90))) == ["no-encoded-gain"]
    assert build(css + "/*# sourceMappingURL=example.map */") == ["stylesheet-reference"]
    assert build(css + "}") == ["opaque-css"]
    assert build("a{background:url(data:font/woff2;base64,!!!)}") == ["invalid-base64"]


def test_plain_app_and_unsafe_sources(tmp_path):
    app = tmp_path / "example"
    app.mkdir()
    (app / "page.plume").write_text('@plume 1\ntitle = "Hello"\n@layout\n<p>Hey</p>')
    report = analyze_app(app)
    assert report["totals"] == report["candidate"]["totals"]
    with pytest.raises(ValueError, match="document"):
        build_optimized(RouteTree.load(app), tmp_path / "out")
    (app / "other.plume").symlink_to(app / "page.plume")
    with pytest.raises(ValueError, match="Symlink"):
        analyze_app(app)


def test_chirp_parity(tmp_path):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app

    app = fixture(tmp_path)
    server = route_app(app, optimize=True)
    server.freeze()
    out = tmp_path / "site"
    build_optimized(RouteTree.load(app), out)

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server), base_url="http://test"
        ) as client:
            for file in (out / "_site").iterdir():
                response = await client.get("/_site/" + file.name)
                assert response.content == file.read_bytes()
                if file.suffix in (".css", ".woff2"):
                    assert "immutable" in response.headers["cache-control"]
                    assert response.headers["x-content-type-options"] == "nosniff"
                if file.suffix == ".woff2":
                    assert response.headers["content-type"].startswith("font/woff2")
            assert (await client.get("/_site/private.woff2")).status_code == 404
            assert next((out / "_site").glob("*.css")).name in (await client.get("/two")).text

    asyncio.run(exercise())


def test_extra_markup_reference_preserves_stylesheet(tmp_path):
    app = fixture(tmp_path)
    layout = app / "_layout.plume"
    layout.write_text(layout.read_text().replace("<main>", '<main><a href="/_site/demo.css">Source</a>'))
    report = analyze_app(app)
    assert report["totals"] == report["candidate"]["totals"]
    assert "markup-reference" in {d["reason"] for d in report["decisions"]}
    assert not report["candidate"]["styles"]


def test_public_file_collision_keeps_original(tmp_path):
    app = fixture(tmp_path)
    site = Site.load(app)
    path = next(iter(plan(site).styles.values()))
    site.assets[path] = b"/* existing */"
    assert plan(site).site == site
    assert plan(site).decisions[0]["reason"] == "public-name-conflict"

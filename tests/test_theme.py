"""Exercise disposable previews, offline reports and baseline protection through the CLI."""

import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from plume.cli import main
from plume.theme import _origin

api = pytest.importorskip("playwright.sync_api")
pytest.importorskip("PIL")


@pytest.fixture
def app(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    public = tmp_path / "public"
    public.mkdir()
    (public / "index.html").write_text("""
        <!doctype html><style>
        :root { --ink:#234; --width:20px }
        body { margin:0 }
        div { width:var(--width); height:10px; background:var(--ink) }
        </style><div></div>
    """)
    Path("pyproject.toml").write_text("""
        [project]
        name = "Sample"
        [tool.plume.theme]
        widths = [320]
        height = 240
        [tool.plume.theme.pages]
        example = { path = "/", ready = "div" }
        [tool.plume.theme.preview]
        "--ink" = "#abc"
    """)
    handler = partial(SimpleHTTPRequestHandler, directory=public)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:

            def cli(action, *args, expected=0):
                url = f"http://127.0.0.1:{server.server_port}"
                code = main(["theme", action, "--url", url, "--json", *args])
                report = json.loads(capsys.readouterr().out)
                assert code == expected, report
                return report

            yield cli
        finally:
            server.shutdown()
            thread.join()


def test_preview_experiments_and_report_are_disposable(app):
    report = app("preview")
    assert report["screens"][0]["changed"] == 200
    assert not Path(".plume-theme/baseline").exists()
    assert "--ink:#234" in Path("public/index.html").read_text()
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 700})
        page.goto(Path(report["report"]).resolve().as_uri())
        assert page.locator("img").count() == 2
        page.get_by_role("button", name="Difference").click()
        assert page.locator("img").count() == 1
        assert page.locator("img").evaluate("img => img.complete && img.naturalWidth === 320")
        assert page.evaluate("document.body.scrollWidth === innerWidth")
        browser.close()
    assert "Unknown" in app("preview", "--set=--typo=red", expected=2)["error"]
    assert "plain CSS" in app("preview", "--set=--ink=red;color:blue", expected=2)["error"]


def test_change_fails_until_explicitly_replaced(app):
    app("record")
    baseline = Path(".plume-theme/baseline/baseline.json")
    original = baseline.read_bytes()
    assert app("check")["screens"][0]["changed"] == 0
    Path("trial.toml").write_text('"--ink" = "#abcdef"')
    assert app("check", "--theme", "trial.toml", expected=1)["screens"][0]["changed"] == 200
    assert app("check", "--set=--ink=red", "--max-pixels", "200")["ok"]
    app("record", "--replace", "--set=--ink=red", expected=2)
    public = Path("public/index.html")
    source = public.read_text()
    public.write_text(source.replace("20px", "400px"))
    assert app("record", "--replace", expected=1)["screens"][0]["overflow"] == 80
    assert baseline.read_bytes() == original
    public.write_text(source.replace("#234", "blue"))
    app("check", expected=1)
    app("record", expected=2)
    assert baseline.read_bytes() == original
    app("record", "--replace")
    assert baseline.read_bytes() != original
    app("check")


def test_matrix_and_missing_baseline_fail_closed(app):
    app("check", expected=2)
    app("record")
    config = Path("pyproject.toml")
    config.write_text(config.read_text().replace("320", "360"))
    assert "incompatible" in app("check", expected=2)["error"]
    config.write_text(config.read_text().replace('"/"', '"//other.test"'))
    app("preview", expected=2)


def test_scoped_frame_mask_and_channel_tolerance(app):
    config = Path("pyproject.toml")
    config.write_text(
        config.read_text()
        .replace("height = 240", "height = 240\nchannel_tolerance = 1")
        .replace('ready = "div"', 'ready = "div", frame = "iframe", scope = "body", mask = "span"')
    )
    Path("public/index.html").write_text('<iframe src="/frame.html"></iframe>')
    Path("public/frame.html").write_text("""
        <style>body {--ink:#111} div {width:20px;height:10px;background:var(--ink)}
        span {display:block;width:10px;height:10px}</style>
        <div><span></span></div>
    """)
    assert app("preview", "--set=--ink=#121111")["screens"][0]["changed"] == 0
    assert app("preview", "--set=--ink=#131111")["screens"][0]["changed"] == 100


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org",
        "file:///etc",
        "http://localhost@other.com",
        "http://127.0.0.1:9000/path",
        "http://localhost?x",
    ],
)
def test_local_origins_only(url):
    with pytest.raises(ValueError):
        _origin(url)


def test_review_surface_uses_shared_styles():
    from importlib.resources import files
    from plume.design import inventory

    path = Path(str(files("plume").joinpath("theme.html")))
    result = inventory(path.parent, include=[Path("theme.html")])
    assert not result["errors"] and not result["findings"] and not result["reviews"]


def test_source_impact_in_preview_and_baseline_comparison(app):
    with Path("pyproject.toml").open("a") as config:
        config.write('\n[tool.plume.design]\ninclude = ["public"]\n')
    preview = app("preview")
    change, = preview["css"]["impact"]
    assert change["name"] == "--ink" and change["consumers"] == 1
    assert change["examples"][0]["property"] == "background"
    app("record")
    assert app("check")["css"]["impact"] == []
    page = Path("public/index.html")
    page.write_text(page.read_text().replace("#234", "#987"))
    result = app("check", expected=1)
    assert result["css"]["impact"] == [change]
    assert result["screens"][0]["changed"] > 0


def _stress_fixture():
    with Path("pyproject.toml").open("a") as config:
        config.write("""
        [tool.plume.stress]
        font = ["--face"]
        spacing = ["--space"]
        corners = ["--round"]
        accent = ["--accent"]
        """)
    Path("public/index.html").write_text("""<!doctype html>
        <style>
        :root { --face: sans-serif; --space: 10px; --round: 5px; --accent: #00456a }
        body { background: #fff; color: black; font-family: var(--face) }
        button { border-radius: var(--round); color: var(--accent); background:white; padding:var(--space) }
        @layer motion { button { transition: color 10s !important } }
        button:focus-visible { outline: 3px solid blue }
        </style><div><button>Check now</button></div>""")


def test_stress_disposable_report_and_inactive_controls(app):
    _stress_fixture()
    app("record")
    baseline = Path(".plume-theme/baseline/baseline.json")
    saved = baseline.read_bytes()
    result = app("stress")
    assert [r["profile"] for r in result["screens"]] == ["current", "compact", "roomy"]
    assert all(s["controls"] == 1 for s in result["screens"])
    assert result["ok"] and baseline.read_bytes() == saved
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 700})
        page.goto(Path(result["report"]).resolve().as_uri())
        assert page.locator("img").count() == 3
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()
    config = Path("pyproject.toml")
    config.write_text(config.read_text().replace("--accent", "--missing"))
    failed = app("stress", expected=1)
    assert failed["missing"] == ["--missing"] and "accent" in failed["ineffective"]
    assert baseline.read_bytes() == saved


def test_stress_catches_regressions_in_the_selected_frame(app):
    _stress_fixture()
    config = Path("pyproject.toml")
    config.write_text(config.read_text().replace('ready = "div"', 'ready = "div", frame = "iframe"'))
    index = Path("public/index.html")
    Path("public/frame.html").write_text(index.read_text() + """
        <style>
        h1 { font: 12px sans-serif; width: 20px; white-space: nowrap; overflow: hidden }
        p { color:#aaa; font-size:16px }
        button:focus-visible { outline:none }
        </style>
        <h1>Title</h1><p>This line of body text has low contrast.</p>
        <div style="width: 500px">Wide content</div>
    """)
    index.write_text('<iframe src="/frame.html" width="270"></iframe>')
    report = app("stress", expected=1)
    for screen in report["screens"]:
        assert {issue["kind"] for issue in screen["issues"]} >= {
            "contrast", "focus", "hierarchy", "overflow", "clipping"
        }
    assert app("stress", "--set=--x=red", expected=2)["error"]


def test_rosettes_wordmark_and_code_corners_under_stress(app):
    """Reduced Rosettes example, including the fixes from its landing page."""
    _stress_fixture()
    index = Path("public/index.html")
    broken = index.read_text() + """
        <style>
        body { background: #231d21; color: #fff5df }
        h1 { width: 4.04em; font: 64px/.98 var(--face);
             letter-spacing: -.068em; overflow-wrap: anywhere }
        .sample { background: #eef3ef }
        pre { margin: 0; padding: 12px; background: #2e282b;
              border: 1px solid #544; border-radius: var(--round) }
        </style>
        <h1>Rosettes</h1>
        <div class="sample"><pre><code>def greet():</code></pre></div>
    """
    index.write_text(broken)
    report = app("stress", expected=1)
    current, compact, roomy = report["screens"]
    assert not current["issues"]
    assert [(i["kind"], i["element"]) for i in compact["issues"]] == [("typography", "h1")]
    assert "Rosettes" in compact["issues"][0]["detail"]
    assert [(i["kind"], i["element"]) for i in roomy["issues"]] == [("surface", "pre")]
    assert ".sample" in roomy["issues"][0]["detail"]
    index.write_text(broken + """
        <style>
        h1 { font-size-adjust: ch-width .5 }
        .sample { background: transparent }
        </style>
    """)
    assert app("stress")["ok"]


def test_stress_distinguishes_designed_line_breaks_and_nested_surfaces(app):
    _stress_fixture()
    index = Path("public/index.html")
    index.write_text(index.read_text() + """
        <style>
        h2 { width: 5.5ch; font: 20px/1.2 monospace; overflow-wrap: anywhere }
        section { background:#fc8; }
        article { height:60px; border-radius:20px; background:#213 }
        </style>
        <h2>Short words</h2><h2>Rose<br>ttes</h2><h2>Rose<wbr>ttes</h2>
        <h2>Rose&shy;ttes</h2><h2>書体の組み合わせ</h2>
        <h2>OK<span hidden>Invisible</span></h2>
        <section style="padding:8px"><article></article></section>
        <section style="background:white"><article></article></section>
        <section style="border-radius:20px"><article></article></section>
        <section style="background:#213"><article></article></section>
        <section style="background:linear-gradient(red,blue)"><article></article></section>
        <section style="border:2px solid"><article></article></section>
        <section style="border-radius:50%"><article></article></section>
    """)
    assert app("stress")["ok"]
    index.write_text(index.read_text() + """
        <h2>Rose<em>ttes</em></h2>
        <section><article></article></section>
    """)
    for screen in app("stress", expected=1)["screens"]:
        assert {i["kind"] for i in screen["issues"]} == {"typography", "surface"}

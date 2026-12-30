"""Check isolated inspection, preview fidelity and review before local source writes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from http.server import (
    BaseHTTPRequestHandler,
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from importlib.resources import files
from pathlib import Path
from threading import Thread

import pytest

from plume.css import Stylesheet
from plume.design import inventory
from plume.studio import Studio, handler, resolve


def test_studio_surface_uses_shared_styles():
    asset = Path(str(files("plume").joinpath("studio.html")))
    report = inventory(asset.parent, include=[asset.name])
    assert not report["errors"] and not report["findings"] and not report["reviews"]


def test_duplicate_sources_and_multi_edit_offsets():
    source = ":root{--a:#aaa; --b:var(--a)}"
    sheet = Stylesheet({"a.css": source, "b.css": source})
    item = {
        "name": "--a",
        "selector": ":root",
        "value": "#aaa",
        "priority": "",
        "path": "http://localhost/bundle.css",
        "conditions": [],
    }
    assert resolve(sheet, item) is None
    a = resolve(sheet, {**item, "path": "http://localhost/css/a.css?v=2"})
    b = sheet.definitions["--b"][0]
    trial = sheet.edit({a: "light-dark(red,blue)", b: "tomato"})
    assert trial.compile() == {
        "a.css": ":root{--a:light-dark(red,blue); --b:tomato}",
        "b.css": source,
    }
    with pytest.raises(ValueError, match="cycle"):
        sheet.edit({b: "var(--a)", a: "var(--b)"})
    with pytest.raises(ValueError):
        sheet.edit({-1: "blue"})
    assert sheet.compile()["a.css"] == source


@pytest.fixture
def studio(tmp_path, monkeypatch):
    api = pytest.importorskip("playwright.sync_api")
    pytest.importorskip("PIL")
    monkeypatch.chdir(tmp_path)
    public = tmp_path / "public"
    public.mkdir()
    (public / "index.html").write_text('<link rel="stylesheet" href="/a.css"><button>Read</button>')
    (public / "a.css").write_bytes(
        b":root{--ink:#112233;--space:10px}\r\n"
        b"body{margin:0} button{--ink:#335577;background:var(--ink);padding:var(--space)}"
    )
    config = Path("pyproject.toml")
    config.write_text("""
[tool.plume.design]
include=["public"]
[tool.plume.theme]
widths=[360]
height=300
[tool.plume.theme.pages]
home={path="/",ready="button"}
[tool.plume.theme.preview]
"--space"="18px"
""")

    def listen(server):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(thread.join)
        stack.callback(server.shutdown)
        return f"127.0.0.1:{server.server_port}"

    with ExitStack() as stack:
        app = stack.enter_context(
            ThreadingHTTPServer(
                ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=public)
            )
        )
        origin = "http://" + listen(app)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        worker = ExitStack()

        def start():
            pw = worker.enter_context(api.sync_playwright())
            browser = worker.enter_context(pw.chromium.launch())
            return Studio(worker, browser, origin, config)

        stack.callback(lambda: pool.submit(worker.close).result())
        session = pool.submit(start).result()
        server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler))
        host = f"127.0.0.1:{server.server_port}"
        server.RequestHandlerClass = handler(session, pool, host, "/test")
        listen(server)
        with api.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1100, "height": 800})
            page.set_default_timeout(7000)
            page.goto("http://" + host + "/test")
            page.locator("#surface").wait_for(timeout=10000)
            yield page, public / "a.css", lambda data: pool.submit(session.request, data).result()
            browser.close()


def test_inspect_compare_and_apply_only_the_reviewed_declaration(studio):
    page, source, request = studio
    original = source.read_bytes()
    assert page.request.post(page.url, data={"action": "catalog"}).status == 403
    page.locator("#surface").click(position={"x": 10, "y": 10})
    page.locator('[data-tab="inspect"][aria-pressed="true"]').wait_for()
    page.locator("#element").get_by_text("button", exact=True).wait_for(timeout=5000)
    ink = page.locator("#list button").filter(has_text="--ink")
    assert ink.count() == 1, page.locator("aside").inner_text()
    ink.click()
    assert page.locator("#value").input_value() == "#335577"
    page.locator("#value").fill("#bb2233")
    page.locator("#value").press("Enter")
    page.get_by_text("Preview only", exact=False).wait_for()
    assert source.read_bytes() == original
    page.get_by_text("Pin view", exact=True).click()
    assert page.locator("#original").get_attribute("src") == page.locator("#image").get_attribute(
        "src"
    )
    page.get_by_text("Unpin", exact=True).click()
    page.get_by_text("Split", exact=True).click()
    assert page.locator("#split").is_visible()
    page.locator("#undo").click()
    page.locator("#review:disabled").wait_for()
    page.get_by_text("Tokens", exact=True).click()
    page.locator("#preset").select_option("sample")
    page.locator("#review").click()
    page.locator("#apply:enabled").wait_for()
    assert "1 of 1 screens changed" in page.locator("#reviewBody").inner_text()
    with pytest.raises(ValueError, match="exact"):
        request({"action": "apply", "edits": {}})
    page.locator("#close").click()
    page.get_by_text("After", exact=True).first.click()
    page.locator("#surface").click(position={"x": 10, "y": 10})
    page.locator('[data-tab="inspect"][aria-pressed="true"]').wait_for()
    ink.click()
    page.locator("#value").fill("#bb2233")
    page.locator("#value").press("Enter")
    page.locator("#review").click()
    page.locator("#apply:enabled").wait_for()
    assert source.read_bytes() == original
    page.on("dialog", lambda dialog: dialog.accept())
    page.locator("#apply").click()
    page.get_by_text("Applied locally", exact=False).wait_for()
    assert source.read_bytes() == original.replace(b"#335577", b"#bb2233").replace(b"10px", b"18px")


def test_reject_overflow_and_stale_review(studio):
    _page, source, request = studio
    space = next(t for t in request({"action": "catalog"})["tokens"] if t["name"] == "--space")
    args = {"edits": {space["id"]: "600px"}}
    assert not request({"action": "review", **args})["ok"]
    with pytest.raises(ValueError, match="exact"):
        request({"action": "apply", **args})
    args = {"edits": {space["id"]: "3px"}}
    assert request({"action": "review", **args})["ok"]
    source.write_text("/* someone else's edits */")
    with pytest.raises(ValueError, match="changed on disk"):
        request({"action": "apply", **args})
    assert source.read_text() == "/* someone else's edits */"


def test_brief_uses_current_draft_and_switches_without_stacking(studio):
    import json

    page, source, _request = studio
    original = source.read_bytes()
    page.select_option("#preset", "sample")
    page.locator("#explore").click()
    page.fill("#brief", "Precise and quiet")
    page.click("#prepare")
    page.locator("#prompt").wait_for()
    text = page.input_value("#prompt")
    assert "Precise and quiet" in text
    assert json.loads(text.split("Palette: ")[1]) == {"--ink": "#112233", "--space": "18px"}
    page.fill("#reply", "invalid")
    page.click("#generate")
    page.locator("#briefError").wait_for()
    page.fill("#reply", json.dumps([
        {"name": "Ocean", "tokens": {"--ink": "#123456"}},
        {"name": "Compact", "tokens": {"--space": "5px"}},
        {"name": "Air", "tokens": {"--space": "12px"}},
    ]))
    page.click("#generate")
    page.locator("#briefDialog").wait_for(state="hidden")
    page.locator("#review:enabled").wait_for()
    assert page.evaluate("Object.values(edits).sort()") == ["#123456", "18px"]
    page.select_option("#preset", "brief-1")
    page.locator("#review:enabled").wait_for()
    assert page.evaluate("Object.values(edits)") == ["5px"]
    page.click("#undo")
    page.locator("#review:enabled").wait_for()
    assert page.input_value("#preset") == "brief-0"
    page.click("#review")
    page.locator("#apply:enabled").wait_for()
    assert source.read_bytes() == original

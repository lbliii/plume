"""Freeze a route tree into a desktop .app with Perch and PyInstaller, then serve it with the network off.

Slow (a build takes about a minute) and macOS only, so it runs when PLUME_FREEZE=1:

    PLUME_FREEZE=1 pytest tests/test_frozen_bundle.py

It builds one app at a time. The Sunwell V2 prototype is copied into a scratch folder and never edited in
place; set PLUME_V2_APP to its app folder (default ~/roadmap-exec/sunwell-plume-proto/app). The prototype
loads Alpine from a CDN, which cannot work offline, so the copy drops that tag and the app asks Chirp
for its own pinned Alpine instead.
"""

import http.client
import json
import os
import re
import select
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("PLUME_FREEZE") != "1", reason="set PLUME_FREEZE=1 to build and run a frozen app")

if os.environ.get("PLUME_FREEZE") == "1":
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        pytest.skip("needs macOS and sandbox-exec", allow_module_level=True)
    pytest.importorskip("chirp_desktop.build")
    pytest.importorskip("PyInstaller")
    pytest.importorskip("itsdangerous")

from plume.bundle import plan  # noqa: E402
from plume.routes import RouteTree  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
V2 = Path(os.environ.get("PLUME_V2_APP", "~/roadmap-exec/sunwell-plume-proto/app")).expanduser()
NO_NETWORK = "(version 1)\n(allow default)\n(deny network-outbound (remote ip \"*:*\"))\n(allow network-outbound (remote ip \"localhost:*\"))\n"
CDN_TAG = re.compile(r"^.*<script[^>]*src=\"https://cdn\.[^\"]*\"[^>]*><\/script>\n", re.M)
HREF = re.compile(r'href="(/[^"#?]*)')
APP_PY = """from pathlib import Path

from plume.chirp_plugin import route_app

HERE = Path(__file__).parent
app = route_app(HERE / "tree", alpine=True)
"""
PYPROJECT = """[project]
name = "plume-freeze-test"
version = "0.0.0"

[tool.perch]
app = "desktop_app:app"
name = "Plume Freeze Test"
bundle-id = "dev.lbeezr.plume-freeze-test-{slug}"
"""


class Running:
    """A frozen app started under the no-network profile, with the launch cookie already taken."""

    def __init__(self, exe: Path, profile: Path, *, wait: bool = True, claim: bool = True) -> None:
        self.proc = subprocess.Popen(["sandbox-exec", "-f", str(profile), str(exe), "--service"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd="/")
        self.line = ""
        if wait:
            ready, _, _ = select.select([self.proc.stdout], [], [], 90)
            self.line = self.proc.stdout.readline() if ready else ""
            if not self.line:
                raise AssertionError("the frozen app did not start: " + self.stop()[-3000:])
            if not claim:  # leave the one-time launch link for a browser to use
                return
            url = urllib.parse.urlsplit(json.loads(self.line)["url"])
            self.conn = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
            self.conn.request("GET", url.path)
            first = self.conn.getresponse()
            first.read()
            self.cookie = first.getheader("set-cookie").split(";")[0]

    def get(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, str, str]:
        self.conn.request("GET", path, headers={"cookie": self.cookie, **(headers or {})})
        r = self.conn.getresponse()
        return r.status, r.getheader("content-type") or "", r.read().decode("utf-8", "replace")

    def stop(self) -> str:
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        return self.proc.stderr.read() if self.proc.stderr else ""


@pytest.fixture(scope="module")
def profile(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("sandbox") / "no-network.sb"
    path.write_text(NO_NETWORK)
    return path


def build(tree: Path, scratch: Path, slug: str) -> tuple[Path, Path]:
    """Copy the tree into a Perch project and build it. Returns (the .app, the tree copy that went in)."""
    project = scratch / "project"
    shutil.copytree(tree, project / "tree", ignore=shutil.ignore_patterns("__pycache__"))
    (project / "desktop_app.py").write_text(APP_PY)
    (project / "pyproject.toml").write_text(PYPROJECT.format(slug=slug))  # one bundle id each, so one app's lock never blocks the next
    run = subprocess.run(
        [sys.executable, "-c", "from chirp_desktop.cli import main; main()", "build", "--project", str(project)],
        capture_output=True, text=True, timeout=900, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert run.returncode == 0, (run.stdout + run.stderr)[-4000:]
    app = project / "dist" / "Plume Freeze Test.app"
    assert app.is_dir()
    return app, project / "tree"


def executable(app: Path) -> Path:
    return app / "Contents" / "MacOS" / "Plume Freeze Test"


def bundled_tree(app: Path) -> Path:
    found = sorted(p.parent for p in app.rglob("_layout.plume") if "tree" == p.parent.name)
    assert found, "the app folder is not in the bundle"
    return found[0]


# The prototype's newest folder, and the snapshot taken before it moved on (it loads on today's master).
SOURCES = {"store": ROOT / "examples" / "routes" / "store", "sunwell-v2": V2, "sunwell-v2-snapshot": V2.parent / "app-v2-pre-arrows"}


@pytest.fixture(scope="module", params=sorted(SOURCES))
def frozen(request, tmp_path_factory):
    source = SOURCES[request.param]
    if not source.is_dir():
        pytest.skip(f"{source} is not here")
    scratch = tmp_path_factory.mktemp(request.param)
    tree = scratch / "src-tree"
    shutil.copytree(source, tree, ignore=shutil.ignore_patterns("__pycache__"))
    if not RouteTree.load(tree).ok:  # the prototype moves ahead of master (it adopts the shared data folder first)
        pytest.skip(f"{request.param} needs a Plume feature that is not on this branch yet")
    layout = tree / "_layout.plume"
    if request.param.startswith("sunwell-v2"):
        before = plan(tree).external
        assert [r.tag for r in before] == ["script"] and "alpinejs" in before[0].url  # the prototype's one network asset
        layout.write_text(CDN_TAG.sub("", layout.read_text()))
    assert plan(tree).external == ()
    app, tree_copy = build(tree, scratch, request.param)
    yield request.param, app, tree
    shutil.rmtree(scratch, ignore_errors=True)  # a built app is tens of megabytes


@pytest.fixture
def running(frozen, profile):
    _, app, _ = frozen
    proc = Running(executable(app), profile)
    yield proc
    proc.stop()


def test_the_sandbox_really_blocks_the_network(profile):
    out = subprocess.run(["sandbox-exec", "-f", str(profile), "/usr/bin/curl", "-sS", "-m", "5", "-o", "/dev/null", "https://example.com"], capture_output=True, text=True)
    assert out.returncode != 0


def test_the_bundle_carries_exactly_what_the_plan_listed(frozen):
    _, app, tree = frozen
    inside = bundled_tree(app)
    carried = {p.relative_to(inside).as_posix() for p in inside.rglob("*") if p.is_file()}
    assert {f.path for f in plan(tree).files} <= carried


def test_every_route_and_every_link_serves_with_the_network_off(frozen, running):
    name, _, tree = frozen
    urls, _ = RouteTree.load(tree).urls()
    assert urls
    failures, links = [], set()
    for url in urls:
        status, kind, body = running.get(url)
        if status != 200 or "<!doctype html>" not in body.lower():
            failures.append((url, status))
        links.update(HREF.findall(body))
    for href in sorted(links):
        if running.get(href)[0] != 200:
            failures.append(("link " + href, running.get(href)[0]))
    assert failures == []
    assert running.get("/no-such-route")[0] == 404


def test_every_script_and_stylesheet_comes_from_the_app(frozen, running):
    name, _, _ = frozen
    status, _, home = running.get("/")
    sources = re.findall(r'<script[^>]+src="([^"]+)"', home) + re.findall(r'<link[^>]+href="([^"]+)"', home)
    assert sources, "htmx and Alpine are served by the app"
    assert all(s.startswith("/") and not s.startswith("//") for s in sources), sources
    for source in sources:
        status, kind, body = running.get(source)
        assert status == 200 and body, source
    assert any("alpine" in s for s in sources) and any("htmx" in s for s in sources), sources
    assert not re.findall(r'(?:src|href)="(?:https?:)?//', home)


def test_a_click_inside_the_layout_swaps_only_the_slot(frozen, running):
    home = running.get("/")[2]
    links = [l for l in sorted(set(HREF.findall(home))) if l != "/"]
    assert links
    status, _, body = running.get(links[0], {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0", "HX-Current-URL": "http://localhost/"})
    assert status == 200 and "<!doctype" not in body.lower()


def test_plumes_own_files_are_readable_inside_the_bundle(frozen):
    _, app, _ = frozen
    assert list(app.rglob("plume/py.typed")), "package data reaches the bundle through the hook"


def test_a_missing_data_file_stops_start_up_and_names_it(frozen, profile, tmp_path):
    _, app, tree = frozen
    broken = tmp_path / "broken.app"
    shutil.copytree(app, broken, symlinks=True)
    inside = bundled_tree(broken)
    victim = next(p for p in sorted(inside.rglob("*.json")) if p.name != "package.json")
    rel = victim.relative_to(inside).as_posix()
    victim.unlink()
    proc = Running(executable(broken), profile, wait=False)
    try:
        code = proc.proc.wait(60)
    except subprocess.TimeoutExpired:
        proc.stop()
        raise AssertionError("the app kept running with a data file missing")
    err = proc.proc.stderr.read()
    assert code != 0
    # a data file the page names itself reads "not in the bundle"; a shared _data file reads "no shared file 'name'"
    assert Path(rel).stem in err and ("not in the bundle" in err or "no shared file" in err), err[-1500:]
    assert proc.proc.stdout.read().strip() == ""  # it never announced a URL, so no blank window opens


def test_a_missing_app_folder_stops_start_up_and_names_the_fix(frozen, profile, tmp_path):
    _, app, _ = frozen
    broken = tmp_path / "gone.app"
    shutil.copytree(app, broken, symlinks=True)
    for folder in {p for p in broken.rglob("tree") if p.is_dir() or p.is_symlink()}:
        shutil.rmtree(folder) if folder.is_dir() and not folder.is_symlink() else folder.unlink()
    proc = Running(executable(broken), profile, wait=False)
    code = proc.proc.wait(60)
    err = proc.proc.stderr.read()
    assert code != 0 and "not in this bundle" in err, err[-1500:]


def test_alpine_and_htmx_run_in_a_real_browser_from_the_bundle(frozen, profile):
    """The scripts answer 200 above. Here a browser runs them with every non-local request blocked."""
    sync_api = pytest.importorskip("playwright.sync_api")
    name, app, _ = frozen
    fresh = Running(executable(app), profile, claim=False)
    url = json.loads(fresh.line)["url"]
    external, errors = [], []
    try:
        _drive_browser(sync_api, name, url, external, errors)
    finally:
        fresh.stop()
    assert external == [] and errors == []


def _drive_browser(sync_api, name, url, external, errors):
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})

        def gate(route):
            host = urllib.parse.urlsplit(route.request.url).hostname
            if host in ("127.0.0.1", "localhost"):
                route.continue_()
            else:
                external.append(route.request.url)
                route.abort()

        page.route("**/*", gate)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)  # the one-time launch link sets the cookie, as the window does
        try:
            page.wait_for_function("window.Alpine !== undefined && window.htmx !== undefined", timeout=15000)
        except sync_api.TimeoutError:
            raise AssertionError(f"scripts did not load: external={external} errors={errors} body={page.content()[:600]!r}") from None
        page.wait_for_timeout(500)
        uninitialised = page.evaluate("[...document.querySelectorAll('[x-data]')].filter(e => !e._x_dataStack).length")
        if name.startswith("sunwell-v2"):
            page.keyboard.press("Control+k")
            page.wait_for_function("document.getElementById('quick-open').matches(':popover-open')", timeout=5000)
            page.fill("#quick-open input", "zzzz-no-such-chat")
            page.wait_for_timeout(300)
            shown_after = page.evaluate("[...document.querySelectorAll('#quick-open .mi')].filter(e => e.offsetParent !== null).length")
            assert shown_after == 0, "x-show filtering did not run from the bundled Alpine"
        browser.close()
    assert uninitialised == 0, "an x-data element did not start"

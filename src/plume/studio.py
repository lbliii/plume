"""Local theme inspector. Only a reviewed server-generated patch can reach the checkout."""

import difflib
import json
import re
import secrets
import subprocess
import sys
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import unquote, urlsplit

from plume import _directions
from plume.css import Stylesheet, validate_value
from plume.design import _sources
from plume.site import read
from plume.theme import AssetLoadError, _config, _diff, _encode, _origin, scene

_AGENT = files("plume").joinpath("studio.js").read_text(encoding="utf-8")


def _selector(text):
    # CSSOM normalizes selector punctuation, including quoting attribute values.
    return re.sub(r"\s*([,:>+~()=])\s*", r"\1", " ".join(text.split()))


def resolve(sheet, token):
    """Match a live CSSOM declaration to one source location or leave it read-only."""
    rows = [sheet.nodes[i] for i in sheet.definitions.get(token["name"], ())]
    rows = [
        r
        for r in rows
        if r["selectors"]
        and _selector(r["selectors"][-1]) == _selector(token["selector"])
        and r["value"].strip() == token["value"].strip()
        and r["important"] == bool(token["priority"])
    ]
    path = unquote(urlsplit(token["path"]).path)
    if path:
        same = [r for r in rows if Path(r["file"]).name == Path(path).name]
        exact = [r for r in same if path.endswith("/" + r["file"].removeprefix("@preview/"))]
        rows = exact or same or rows
    if len(rows) > 1:
        rows = [
            r
            for r in rows
            if [
                _selector(c.partition(" ")[2])
                for c in r["conditions"]
                if c.startswith(("@media ", "@supports ", "@container "))
            ]
            == [_selector(c) for c in token["conditions"]]
        ]
    if len(rows) == 1 and "span" in rows[0]:
        return rows[0]["id"]
    return None


class StudioSheet(Stylesheet):
    """Index authored declarations and optional read-only CSS from a built site."""

    def __init__(self, root, sources, references):
        if not sources and not references:
            raise ValueError("Configure [tool.plume.design].include for Studio")
        files = dict(_sources(root, sorted(set(map(Path, sources))))) if sources else {}
        self.owned = set(files)
        if references and any(file.startswith("@preview/") for file in files):
            raise ValueError("The @preview namespace is reserved for reference CSS")
        for folder in references:
            if folder.is_symlink() or not folder.is_dir():
                raise ValueError(f"Expected a regular reference directory: {folder}")
            for name, text in _sources(folder, [Path(".")]):
                if not name.endswith(".css"):
                    continue
                key = f"@preview/{folder.name}/{name}"
                if key in files:
                    raise ValueError(f"Duplicate preview source {key}")
                files[key] = text
        super().__init__(files)
        self.check()
        self.rules = {}
        for row in self.nodes:
            if row["kind"] == "declaration" and row["selectors"]:
                key = (_selector(row["selectors"][-1]), row["property"])
                self.rules.setdefault(key, []).append(row)

    def location(self, match):
        key = (_selector(match["selector"]), match["key"])
        rows = self.rules.get(key, ())
        path = unquote(urlsplit(match["path"]).path)
        same = [r for r in rows if Path(r["file"]).name == Path(path).name]
        rows = [
            r for r in same or rows
            if _selector(r["value"]) == _selector(match["value"])
            and r["important"] == bool(match["priority"])
        ]
        return rows[0]["at"] if len(rows) == 1 else path or match["path"]


class Frame:
    def __init__(self, frame, sheet, scope):
        self.frame = frame
        self.sheet = sheet
        self.handle = frame.evaluate_handle(_AGENT)
        self.bindings = {}
        self.active = set()
        for i, token in enumerate(self.handle.evaluate("agent => agent.catalog")):
            index = resolve(sheet, token)
            if index is not None:
                self.bindings[i] = index
                if token["active"]:
                    self.active.add(index)

        preferred = self.handle.evaluate("(agent, scope) => agent.preferred(scope)", scope)
        self.preferred = {self.bindings[i] for i in preferred if i in self.bindings}

    def edit(self, edits):
        values = {str(i): edits[k] for i, k in self.bindings.items() if k in edits}
        self.handle.evaluate("(agent, values) => agent.edit(values)", values)

    def inspect(self, point):
        info = self.handle.evaluate("(agent, point) => agent.inspect(point)", point)
        if info:
            for row in info["matches"]:
                row["at"] = self.sheet.location(row)
                row["linked"] = [
                    self.bindings[i] for i in row["linked"] if i in self.bindings
                ]
        return info


class Screen:
    def __init__(self, stack, browser, origin, sheet, matrix, cell):
        name, width, scheme = cell
        self.size = (width, matrix["height"])
        self.spec = matrix["pages"][name]
        self.page, frames, self.masks, self.shot = stack.enter_context(
            scene(browser, origin, self.spec, self.size, scheme)
        )
        self.before, _ = self.shot()
        self.frames = [Frame(frame, sheet, self.spec.get("scope", "html")) for frame in frames]
        self.ids = {i for f in self.frames for i in f.bindings.values()}
        self.selection = None

    def edit(self, edits):
        for frame in self.frames:
            frame.edit(edits)

    def inspect(self, point):
        if point is not None:
            self.selection = self.frames[0]
        dx = dy = 0
        if len(self.frames) > 1:
            box = self.page.locator(self.spec["frame"]).first.evaluate(
                """el=>{const b=el.getBoundingClientRect();
                    return [b.x+el.clientLeft,b.y+el.clientTop,el.clientWidth,el.clientHeight]}"""
            )
            x, y, w, h = box
            if point and x <= point[0] < x + w and y <= point[1] < y + h:
                self.selection = self.frames[-1]
            if self.selection == self.frames[-1]:
                dx, dy = x, y
        if self.selection:
            result = self.selection.inspect([point[0] - dx, point[1] - dy] if point else None)
            if result:
                result["linked"] = [
                    self.selection.bindings[i]
                    for i in result["linked"]
                    if i in self.selection.bindings
                ]
                result["rect"][0] += dx
                result["rect"][1] += dy
            return result

    def image(self):
        return self.page.screenshot(animations="disabled", caret="hide", mask=self.masks)


def patch_text(original, changed):
    lines = []
    for file, new in changed.items():
        if new == original[file]:
            continue
        if not re.fullmatch(r"[\w./@ -]+", file):
            raise ValueError(f"Unsupported patch path {file!r}")
        for line in difflib.unified_diff(
            original[file].splitlines(True), new.splitlines(True), "a/" + file, "b/" + file
        ):
            lines.append(line)
            if not line.endswith("\n"):
                lines.append("\n\\ No newline at end of file\n")
    return "".join(lines)


class Studio:
    def __init__(self, stack, browser, origin, config, generator=None, references=()):
        self.generator = generator
        self.matrix, self.samples, sources = _config(config)
        self.root = Path.cwd()
        self.sheet = StudioSheet(self.root, sources, references)
        self.comparison = stack.enter_context(ExitStack())
        self.peer = self.peer_cell = None
        self.browser, self.origin = browser, _origin(origin)
        self.screens = stack.enter_context(ExitStack())
        self.screen = self.cell = self.reviewed = None
        self.available = set()
        self.applied = False

    def catalog(self):
        rows = []
        for name, ids in self.sheet.definitions.items():
            for index in ids:
                d = self.sheet.nodes[index]
                if "span" in d:
                    rows.append(
                        {
                            "id": index,
                            "preview": d["file"] not in self.sheet.owned,
                            "name": name,
                            "value": d["value"],
                            "at": d["at"],
                            "scope": " ".join((*d["conditions"], *d["selectors"])),
                        }
                    )
        return {
            "matrix": self.matrix, "samples": self.samples, "tokens": rows,
            "generator": bool(self.generator),
        }

    def _screen(self, stack, cell):
        # A burst of @imports can outpace the local fixture server. Only retry a
        # transport interruption, never an HTTP error, an unstable page or a diff.
        for attempt in range(2):
            with ExitStack() as trial:
                try:
                    screen = Screen(trial, self.browser, self.origin, self.sheet, self.matrix, cell)
                except AssetLoadError:
                    if attempt:
                        raise
                    continue
                stack.enter_context(trial.pop_all())
                return screen

    def _validate_cell(self, cell):
        if (
            len(cell) != 3
            or cell[0] not in self.matrix["pages"]
            or cell[1] not in self.matrix["widths"]
            or cell[2] not in self.matrix["schemes"]
        ):
            raise ValueError("Unknown preview")

    def compare(self, cell, edits):
        # One extra context at most, independent of selection, scrolling and review.
        if cell != self.peer_cell:
            self.comparison.close()
            self.peer = self.peer_cell = None
            if cell is not None:
                self._validate_cell(cell)
                self.peer = self._screen(self.comparison, cell)
                self.peer_cell = cell
        if self.peer is None:
            return {}
        self.peer.edit(edits)
        image = self.peer.image() if edits else self.peer.before
        return {"image": _encode(image), "changed": image != self.peer.before}

    def render(self, cell, edits, point=None, scroll=0):
        self._validate_cell(cell)
        fresh = self.cell != cell
        if fresh:
            self.screens.close()
            self.cell = None
            self.screen = self._screen(self.screens, cell)
            self.cell = cell
            self.available.update(self.screen.ids)
        screen = self.screen
        if scroll:
            screen.edit({})
            screen.frames[-1].frame.evaluate(
                "y=>window.scrollBy({top:y,behavior:'instant'})", int(scroll)
            )
            screen.before = screen.image()
        screen.edit(edits)
        info = screen.inspect(point)
        image = screen.image() if edits else screen.before
        return {
            "image": _encode(image),
            "changed": image != screen.before,
            "original": _encode(screen.before) if fresh or scroll else None,
            "bound": sorted(screen.ids),
            "preferred": sorted(screen.frames[-1].preferred),
            "active": sorted(set().union(*(f.active for f in screen.frames))),
            "selected": info,
        }

    def review(self, edits):
        self.reviewed = None
        if not edits:
            raise ValueError("Edit a token first")
        trial = self.sheet.edit(edits)
        patch = patch_text(self.sheet.compile(), trial.compile())
        if not patch:
            raise ValueError("No changes to review")
        self._fresh()
        rows = []
        seen = set()
        for name in self.matrix["pages"]:
            for width in self.matrix["widths"]:
                for scheme in self.matrix["schemes"]:
                    cell = [name, width, scheme]
                    with ExitStack() as stack:
                        screen = self._screen(stack, cell)
                        seen.update(screen.ids)
                        screen.edit(edits)
                        after, overflow = screen.shot()
                        changed, diff = _diff(
                            screen.before, after, screen.size, self.matrix["channel_tolerance"]
                        )
                        rows.append(
                            {
                                "cell": cell,
                                "changed": changed,
                                "overflow": overflow,
                                "diff": _encode(diff),
                                "before": _encode(screen.before),
                                "after": _encode(after),
                            }
                        )
        if edits.keys() - seen:
            raise ValueError(
                "A declaration is no longer loaded. Restart Studio to refresh sources."
            )
        ok = not any(row["overflow"] > 1 for row in rows)
        preview = any(self.sheet.nodes[i]["file"] not in self.sheet.owned for i in edits)
        if ok and not preview:
            self.reviewed = (edits.copy(), patch)
        return {"screens": rows, "ok": ok, "patch": patch, "preview": preview}

    def _fresh(self):
        for file, text in self.sheet.compile().items():
            if file in self.sheet.owned and read(self.root, file) != text.encode():
                raise ValueError(f"{file} changed on disk. Restart Studio before applying.")

    def apply(self, edits):
        if not self.reviewed or self.reviewed[0] != edits:
            raise ValueError("Review these exact changes before applying")
        self._fresh()
        patch = self.reviewed[1].encode()
        for flags in [["--check"], []]:
            result = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", *flags, "-"],
                input=patch,
                capture_output=True,
                cwd=self.root,
                check=False,
            )
            if result.returncode:
                raise ValueError(result.stderr.decode(errors="replace"))
        for file, text in self.sheet.edit(edits).compile().items():
            if file in self.sheet.owned and read(self.root, file) != text.encode():
                raise ValueError(
                    f"Could not verify {file}. Check the working tree before continuing."
                )
        self.applied = True
        return {"applied": True}

    def request(self, data):
        if self.applied:
            raise ValueError("Edits applied. Restart Studio to load the updated sources.")
        action = data["action"]
        if action == "catalog":
            return self.catalog()
        if action == "impact":
            return self.sheet.summary([data["name"]])["impact"][0]
        edits = {int(i): value for i, value in data.get("edits", {}).items()}
        for i, value in edits.items():
            if i not in self.available:
                raise ValueError("Choose a declaration loaded by a preview")
            validate_value(self.sheet.nodes[i]["property"], value)
        if action in ("prompt", "directions"):
            if not self.screen or data["cell"] != self.cell:
                raise ValueError("Wait for the selected screen to render")
            frames = self.screen.frames
            tokens = _directions.palette(
                self.sheet, set().union(*(f.active for f in frames)), frames[-1].preferred, edits
            )
            if action == "prompt":
                return {"prompt": _directions.prompt(data["brief"], tokens)}
            if self.generator:
                text = _directions.prompt(data["brief"], tokens)
                response = _directions.generate(self.generator, text)
            else:
                response = data["response"]
            return _directions.directions(self.sheet, tokens, edits, response)
        if action == "compare":
            return self.compare(data["cell"], edits)
        if action == "render":
            return self.render(data["cell"], edits, data.get("point"), data.get("scroll", 0))
        if action == "review":
            return self.review(edits)
        if action == "apply":
            return self.apply(edits)
        raise ValueError("Unknown studio action")


def handler(session, pool, host, path):
    from playwright.sync_api import Error as PlaywrightError

    html = files("plume").joinpath("studio.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, mime="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError, ConnectionResetError:
                return

        def allowed(self):
            return self.path == path and self.headers.get("Host") == host

        def do_GET(self):
            if self.allowed():
                self.reply(html, "text/html")
            else:
                self.send_error(404)

        def do_POST(self):
            if (
                not self.allowed()
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("Content-Type") != "application/json"
            ):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 131072:
                    raise ValueError("Invalid request size")
                data = json.loads(self.rfile.read(length))
                result = pool.submit(session.request, data).result()
                payload = json.dumps(result).encode()
            except (
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                AttributeError,
                OSError,
                OverflowError,
                RuntimeError,
                PlaywrightError,
            ) as exc:
                self.reply(json.dumps({"error": str(exc)}).encode(), status=400)
                return
            self.reply(payload)

    return Handler


def serve(args):
    from playwright.sync_api import Error, sync_playwright

    def start(stack):
        pw = stack.enter_context(sync_playwright())
        browser = stack.enter_context(pw.chromium.launch())
        return Studio(stack, browser, args.url, args.config, generator, args.reference_css)

    try:
        if (
            args.changes
            or args.theme
            or args.output
            or args.replace
            or args.max_pixels
            or args.json
        ):
            raise ValueError("Use Studio controls for edits and review")
        generator = args.generator.resolve(strict=True) if args.generator else None
        with ThreadPoolExecutor(max_workers=1) as pool:
            stack = ExitStack()
            try:
                session = pool.submit(start, stack).result()
                with ThreadingHTTPServer(
                    ("127.0.0.1", args.port), BaseHTTPRequestHandler
                ) as server:
                    host = f"127.0.0.1:{server.server_port}"
                    path = "/" + secrets.token_urlsafe(24)
                    server.RequestHandlerClass = handler(session, pool, host, path)
                    print(f"Plume Studio · http://{host}{path}", flush=True)
                    if not args.no_open:
                        webbrowser.open(f"http://{host}{path}")
                    server.serve_forever()
            finally:
                pool.submit(stack.close).result()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, Error, OverflowError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

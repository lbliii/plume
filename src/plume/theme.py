"""Local, disposable Chromium theme experiments and explicit visual baselines."""

import base64
import json
import platform
import sys
import tomllib
from contextlib import contextmanager
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from plume.css import load, validate_value
from plume.design import design_sources

_FORMAT = "plume.theme/1"


def _config(path):
    with path.open("rb") as stream:
        project = tomllib.load(stream)
    try:
        cfg = project["tool"]["plume"]["theme"]
    except KeyError, TypeError:
        raise ValueError(f"Configure [tool.plume.theme.pages] in {path}") from None
    if not isinstance(cfg, dict) or set(cfg) - {
        "widths",
        "height",
        "schemes",
        "pages",
        "preview",
        "channel_tolerance",
    }:
        raise ValueError(
            "Unexpected theme configuration. Check widths, height, schemes, pages, preview and channel_tolerance"
        )
    tolerance = cfg.get("channel_tolerance", 0)
    if type(tolerance) is not int or not 0 <= tolerance <= 10:
        raise ValueError("channel_tolerance must be an integer between 0 and 10")
    widths = cfg.get("widths", [390, 1280])
    height = cfg.get("height", 844)
    schemes = cfg.get("schemes", ["light"])
    pages = cfg.get("pages")
    if (
        not isinstance(widths, list)
        or not widths
        or not all(type(n) is int and 200 <= n <= 4096 for n in [height, *widths])
    ):
        raise ValueError("Set viewport sizes between 200 and 4096 CSS pixels")
    if (
        not isinstance(schemes, list)
        or not schemes
        or any(s not in ("light", "dark") for s in schemes)
    ):
        raise ValueError("Choose light or dark color schemes")
    if len(set(widths)) != len(widths) or len(set(schemes)) != len(schemes):
        raise ValueError("Duplicate widths or schemes")
    if not isinstance(pages, dict) or not pages:
        raise ValueError("Configure at least one page in [tool.plume.theme.pages]")
    for name, page in pages.items():
        if not isinstance(page, dict) or set(page) - {"path", "ready", "scope", "frame", "mask"}:
            raise ValueError(
                f"{name} needs a path and optional ready, scope, frame or mask selectors"
            )
        for key, value in page.items():
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Expected a nonempty string for {name}.{key}")
        route = page.get("path", "")
        if not route.startswith("/") or route.startswith("//") or "\\" in route:
            raise ValueError(f"{name} needs a root-relative path")
    return dict(
        channel_tolerance=tolerance,
        widths=widths,
        height=height,
        schemes=schemes,
        pages=pages,
        project=project.get("project", {}).get("name", path.resolve().parent.name),
    ), cfg.get("preview", {}), design_sources(project)


def _tokens(args, defaults):
    changes = {}
    if args.theme:
        with args.theme.open("rb") as stream:
            changes = tomllib.load(stream)
    elif args.action == "preview" and not args.changes:
        changes = defaults
    if not isinstance(changes, dict):
        raise ValueError("Expected a table of CSS custom properties")
    for pair in args.changes:
        name, _, value = pair.partition("=")
        changes[name.strip()] = value.strip()
    if args.action == "preview" and not changes:
        raise ValueError(
            "Pass --set=--token=value, --theme FILE or configure [tool.plume.theme.preview]"
        )
    for name, value in changes.items():
        validate_value(name, value)
    return changes


def _diff(before, after, size, tolerance):
    from PIL import Image, ImageChops, ImageOps

    def read(raw):
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            if image.size != size:
                raise ValueError(f"Expected a {size[0]} × {size[1]} screenshot")
            return image.convert("RGB")

    left, right = read(before), read(after)
    r, g, b = ImageChops.difference(left, right).split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = mask.point(lambda v: 255 if v > tolerance else 0)
    count = size[0] * size[1] - mask.histogram()[0]
    if not count:
        return 0, None
    result = ImageOps.grayscale(right).point(lambda v: 200 + v // 5).convert("RGB")
    result.paste("#bd1649", mask=mask)
    out = BytesIO()
    result.save(out, "PNG")
    return count, out.getvalue()


def _origin(value):
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname not in ("localhost", "127.0.0.1", "::1")
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Use a local HTTP origin such as http://127.0.0.1:8000")
    return f"http://{url.netloc}"


class AssetLoadError(ValueError):
    """The browser lost an asset request before receiving a response."""


@contextmanager
def scene(browser, origin, spec, size, scheme):
    """One isolated page per cell. Before and after use exactly the same content."""
    context = browser.new_context(
        viewport={"width": size[0], "height": size[1]},
        color_scheme=scheme,
        device_scale_factor=1,
        locale="en-US",
        timezone_id="UTC",
        reduced_motion="reduce",
        service_workers="block",
    )
    try:
        errors = []
        page = context.new_page()
        page.set_default_timeout(10000)
        page.on("pageerror", lambda e: errors.append(ValueError(str(e))))
        context.route_web_socket("**/*", lambda ws: ws.close())

        def restrict(route):
            req = route.request
            if req.url.startswith(origin + "/") and req.method in ("GET", "HEAD"):
                route.continue_()
            else:
                route.abort()

        context.route("**/*", restrict)
        page.on(
            "requestfailed",
            lambda r: (
                errors.append(AssetLoadError(f"Failed to load {urlsplit(r.url).path} ({r.failure})"))
                if r.url.startswith(origin + "/")
                and r.resource_type in ("stylesheet", "font", "image", "script")
                else None
            ),
        )
        page.on(
            "response",
            lambda r: (
                errors.append(ValueError(f"HTTP {r.status} {urlsplit(r.url).path}")) if r.status >= 400 else None
            ),
        )
        page.goto(origin + spec["path"], wait_until="load")
        if errors:
            raise errors[0]
        target = page
        if "frame" in spec:
            handle = page.locator(spec["frame"]).first.element_handle()
            target = handle.content_frame()
            if not target:
                raise ValueError("Expected a mounted frame")
        if "ready" in spec:
            target.locator(spec["ready"]).first.wait_for(state="attached")
        frames = [page] if target is page else [page, target]
        masks = []
        if "mask" in spec:
            mask = target.locator(spec["mask"])
            mask.first.wait_for(state="attached")
            masks.append(mask)

        def shot():
            for frame in frames:
                frame.evaluate("async () => { await document.fonts.ready }")
            last = None
            for _ in range(6):
                current = page.screenshot(animations="disabled", caret="hide", mask=masks)
                if current == last:
                    if errors:
                        raise errors[0]
                    overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                    return current, max(0, overflow)
                last = current
                page.wait_for_timeout(80)
            raise ValueError("Unstable page. Set ready or mask for changing content")

        yield page, frames, masks, shot
    finally:
        context.close()


def _capture(browser, origin, spec, size, scheme, tokens, preview):
    with scene(browser, origin, spec, size, scheme) as (_, frames, _, shot):
        before = shot() if preview else None
        applied = set()
        if tokens:
            for frame in frames:
                found = frame.locator(spec.get("scope", "html")).evaluate_all(
                    """(nodes, tokens) => {
                    const found = new Set()
                    for (const node of nodes) {
                        const style = getComputedStyle(node)
                        for (const [key, value] of Object.entries(tokens)) {
                            if (!style.getPropertyValue(key).trim()) continue
                            node.style.setProperty(key, value, 'important')
                            if (!node.style.getPropertyValue(key)) throw Error('Invalid value for ' + key)
                            found.add(key)
                        }
                    }
                    return [...found]
                }""",
                    tokens,
                )
                applied.update(found)
        return before, shot(), applied


def _atomic(path, text, *, replace=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / "report"
        temp.write_text(text, encoding="utf-8")
        if replace:
            temp.replace(path)
        else:
            path.hardlink_to(temp)


def _encode(data):
    return base64.b64encode(data).decode("ascii") if data else None


def _run(args, pw):
    origin = _origin(args.url)
    matrix, defaults, sources = _config(args.config)
    tokens = _tokens(args, defaults)
    action = args.action
    baseline = args.baseline / "baseline.json"
    output = args.output or Path(".plume-theme") / action
    if args.replace and action != "record":
        raise ValueError("--replace only applies to record")
    if args.max_pixels < 0 or (args.max_pixels and action != "check"):
        raise ValueError("Use a nonnegative --max-pixels budget with check")
    if action == "record":
        if tokens:
            raise ValueError("Record the real app after adopting a change, without overrides")
        if baseline.exists() and not args.replace:
            raise ValueError(
                f"{baseline} already exists. Review changes before using record --replace"
            )
    cells = [
        (name, width, scheme)
        for name in matrix["pages"]
        for width in matrix["widths"]
        for scheme in matrix["schemes"]
    ]
    # During adoption the base checkout borrows the candidate's configuration,
    # but always reads the base checkout's own CSS.
    css = load(Path.cwd(), include=sources) if sources else None
    if css is not None:
        css.check()
    with pw.chromium.launch() as browser:
        if action == "stress":
            from plume.stress import audit

            if args.theme or args.changes:
                raise ValueError("Configure [tool.plume.stress] instead of overrides")
            return audit(browser, origin, args.config, matrix, cells, css, output)
        return _compare(browser, args, origin, matrix, tokens, baseline, output, cells, css)


def _compare(browser, args, origin, matrix, tokens, baseline, output, cells, css):
    from playwright.sync_api import Error as PlaywrightError

    action = args.action
    signature = dict(
        format=_FORMAT,
        matrix=matrix,
        browser=browser.version,
        system=platform.system(),
        architecture=platform.machine(),
    )
    if action == "check":
        with baseline.open(encoding="utf-8") as stream:
            saved = json.load(stream)
        if not isinstance(saved, dict) or saved.get("signature") != signature:
            raise ValueError(
                "Baseline incompatible. Check pages, viewport, system and Chromium version"
            )
        shots = saved.get("shots")
        if not isinstance(shots, dict) or set(shots) != {json.dumps(cell) for cell in cells}:
            raise ValueError("Incomplete baseline. Review the recording")
    else:
        shots = {}

    snapshot = css.snapshot() if css else {}
    previous = saved.get("css", {}) if action == "check" else {}
    if not isinstance(previous, dict):
        raise ValueError("Invalid CSS snapshot in baseline")
    changes = set(tokens)
    if action == "check" and "css" in saved:
        changes.update(name for name in snapshot.keys() | previous.keys()
                       if snapshot.get(name) != previous.get(name))
    results, images, seen = [], [], set()
    for cell in cells:
        name, width, scheme = cell
        size = width, matrix["height"]
        spec = matrix["pages"][name]
        key = json.dumps(cell)
        try:
            before, (after, overflow), used = _capture(
                browser, origin, spec, size, scheme, tokens, action == "preview"
            )
            seen.update(used)
            if action == "check":
                before = (base64.b64decode(shots[key], validate=True), 0)
            elif action == "record":
                shots[key] = _encode(after)
            count, diff = (
                _diff(before[0], after, size, matrix["channel_tolerance"]) if before else (0, None)
            )
        except (ValueError, OSError, TypeError, PlaywrightError) as exc:
            raise ValueError(f"{name} at {width}px ({scheme}): {exc}") from exc

        failed = overflow > 1 or (action == "check" and count > args.max_pixels)
        results.append(
            dict(
                name=name,
                path=spec["path"],
                width=width,
                height=size[1],
                scheme=scheme,
                changed=count,
                overflow=overflow,
                failed=failed,
                applied=sorted(used),
            )
        )
        images.append(
            dict(
                before=_encode(before[0]) if before else None,
                after=_encode(after),
                diff=_encode(diff),
            )
        )
    if missing := tokens.keys() - seen:
        raise ValueError("Unknown or out-of-scope tokens: " + ", ".join(sorted(missing)))

    ok = not any(row["failed"] for row in results)
    summary = dict(
        format=_FORMAT,
        channel_tolerance=matrix["channel_tolerance"],
        project=matrix["project"],
        action=action,
        ok=ok,
        tokens=tokens,
        css=css.summary(changes) if css else None,
        max_pixels=args.max_pixels,
        report=str(output / "index.html"),
        screens=results,
    )
    write_report(output, summary, images)
    if action == "record" and ok:
        _atomic(baseline, json.dumps(dict(signature=signature, shots=shots, css=snapshot)), replace=args.replace)
    return summary


def write_report(output, summary, images):
    template = files("plume").joinpath("theme.html").read_text(encoding="utf-8")
    data = json.dumps(dict(summary, images=images)).replace("<", "\\u003c")
    _atomic(output / "index.html", template.replace("__PLUME_DATA__", data))
    _atomic(output / "report.json", json.dumps(summary, indent=2) + "\n")


def run(args):
    try:
        from importlib.util import find_spec

        from playwright.sync_api import Error, sync_playwright

        if find_spec("PIL") is None:
            raise ImportError
    except ImportError:
        print("Install plume-pages[visual] and run playwright install chromium", file=sys.stderr)
        return 2
    if args.action == "studio":
        from plume.studio import serve

        return serve(args)
    if args.reference_css:
        print("--reference-css is only available in Studio", file=sys.stderr)
        return 2
    if args.generator:
        print("--generator is only available in Studio", file=sys.stderr)
        return 2
    try:
        with sync_playwright() as pw:
            report = _run(args, pw)
    except (Error, ValueError, OSError) as exc:
        if args.json:
            print(json.dumps({"format": _FORMAT, "ok": False, "error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report))
    else:
        for row in report["screens"]:
            if args.action == "stress":
                label = f"{row['name']} · {row['width']}px · {row['scheme']} · {row['profile']}"
                print(label, "FAIL" if row["failed"] else "OK")
                for issue in row["issues"]:
                    print(" ", issue["kind"], issue["element"], issue["detail"])
                continue
            status = (
                "FAIL"
                if row["failed"]
                else "recorded"
                if args.action == "record"
                else f"{row['changed']:,} pixels changed"
            )
            print(f"{row['name']} · {row['width']}px · {row['scheme']} · {status}")
        if report.get("missing"):
            print("Missing stress tokens", *report["missing"])
        if report.get("ineffective"):
            print("No rendered effect for", *report["ineffective"])
        print(report["report"])
    return 0 if report["ok"] else 1

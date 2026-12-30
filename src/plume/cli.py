"""plume check FILE|DIR...  |  plume render FILE ...  |  plume routes DIR  |  plume build DIR OUT  |  plume serve DIR  (folders are route trees, draft)"""

import argparse
import json
import sys
from pathlib import Path

from plume import __version__
from plume.diagnostics import Diagnostic, PlumeError, PlumeInputError
from plume.loaders import PlumeLoaderError, load_app_module
from plume.page import Page, analyze
from plume.routes import PlumeRenderError, RouteIssue, RouteTree


def _check_path(path: Path, component_types: str, trusted: bool) -> list[RouteIssue | Diagnostic]:
    try:
        if path.is_dir():
            if trusted:
                module = load_app_module(path)
                if module.error:
                    return [Diagnostic(module.error[0], "error", module.error[1])]
                tree = RouteTree.load(path, component_types=component_types, loaders=module.loaders, services=module.services)
            else:
                tree = RouteTree.load(path, component_types=component_types)
            return list(tree.check())
        report = analyze(path.read_text(encoding="utf-8"), path).report
    except (OSError, UnicodeDecodeError) as exc:
        source = exc.filename if isinstance(exc, OSError) and exc.filename else path
        return [Diagnostic("BNG-109", "error", f"cannot read {source}: {exc}", hint="check the path, permissions and UTF-8 encoding")]
    return sorted(report.diagnostics, key=lambda d: (d.line is None, d.line or 0))


def _check(args: argparse.Namespace) -> int:
    results = []
    success = True
    for path in args.files:
        issues = _check_path(path, args.component_types, args.trust_loaders)
        ok = not issues if args.strict else not any(i.severity == "error" for i in issues)
        success = success and ok
        if args.json:
            diagnostics = [
                {
                    "path": str(path / i.file) if isinstance(i, RouteIssue) and i.file else str(path),
                    "line": i.line,
                    "severity": i.severity,
                    "code": i.code,
                    "message": i.message,
                    "hint": i.hint,
                }
                for i in issues
            ]
            results.append({"path": str(path), "ok": ok, "diagnostics": diagnostics})
        else:
            for i in issues:
                print(f"{path}/{i.format()}" if isinstance(i, RouteIssue) else i.format(str(path)))
            if ok:
                print(f"{path}: ok")
    if args.json:
        print(json.dumps({"version": 1, "ok": success, "strict": args.strict, "results": results}))
    return 0 if success else 1


def _tree(app: Path, *, trusted: bool, component_types="error") -> RouteTree | None:
    """Load an app folder with the loaders and services its root loaders.py defines."""
    if not trusted:
        return RouteTree.load(app, component_types=component_types)
    mod = load_app_module(app)
    if mod.error:
        print(f"{app}/loaders.py: error {mod.error[0]}: {mod.error[1]}", file=sys.stderr)
        return None
    return RouteTree.load(app, component_types=component_types, loaders=mod.loaders, services=mod.services)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="plume")
    ap.add_argument("--version", action="version", version=f"plume {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("analyze", help="explain delivery cost and preview optimizations")
    an.add_argument("app", type=Path)
    output = an.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--html", action="store_true")
    an.add_argument("--route", help="focus the report on a concrete URL")
    an.add_argument("--why", help="explain a source path or published URL")
    an.add_argument("--browser", action="store_true", help="measure trusted pages in Chromium and check wide desktop layouts")
    an.add_argument("--mobile", action="store_true", help="use a phone viewport with --browser")
    an.add_argument("--samples", type=int, default=1, help="cold samples per build with --browser (1 to 9)")
    an.add_argument("--compare", type=Path, help="prior analysis JSON")
    an.add_argument("--budget", type=Path, help="TOML byte limits")
    css = sub.add_parser("css", help="inspect CSS dependencies and compile a source-preserving experiment")
    css.add_argument("path", nargs="?", type=Path, default=Path("."))
    css.add_argument("--include", action="append", default=[], type=Path, help="project-relative source (repeatable)")
    css.add_argument("--json", action="store_true", help="emit rules, declarations and token edges")
    css.add_argument("--sprawl", action="store_true", help="review duplicate, unused and single-use tokens")
    css.add_argument("--impact", metavar="TOKEN", help="show possible consumers, e.g. --impact=--ink")
    css.add_argument("--set", dest="change", metavar="TOKEN=VALUE", help="edit one source definition in memory")
    css.add_argument("--at", help="definition location from --impact, FILE:LINE:COLUMN")
    css.add_argument("--output", type=Path, help="compile CSS into a new directory")
    theme = sub.add_parser("theme", help="preview CSS tokens and check rendered pages against approved screenshots")
    theme.add_argument("action", choices=("preview", "record", "check", "studio", "stress"))
    theme.add_argument("--port", type=int, default=0, help="loopback port for Studio (default automatic)")
    theme.add_argument("--no-open", action="store_true", help="print the Studio URL without opening it")
    theme.add_argument("--generator", type=Path, help="trusted Studio executable reading a prompt on stdin and returning JSON")
    theme.add_argument("--reference-css", type=Path, action="append", default=[], metavar="DIR", help="additional preview-only stylesheets for Studio (repeatable)")
    theme.add_argument("--url", required=True, help="local HTTP origin of a trusted app")
    theme.add_argument("--config", type=Path, default=Path("pyproject.toml"))
    theme.add_argument("--set", dest="changes", action="append", default=[], metavar="NAME=VALUE", help="override a CSS custom property (repeatable)")
    theme.add_argument("--theme", type=Path, help="TOML file mapping custom properties to experimental values")
    theme.add_argument("--baseline", type=Path, default=Path(".plume-theme/baseline"), help="approved snapshot directory")
    theme.add_argument("--output", type=Path, help="report directory (default .plume-theme/ACTION)")
    theme.add_argument("--replace", action="store_true", help="explicitly replace an existing recording")
    theme.add_argument("--max-pixels", type=int, default=0, help="allowed changed pixels per screen for check")
    theme.add_argument("--json", action="store_true", help="emit a machine-readable summary")
    design = sub.add_parser("design", help="inventory components, CSS tokens and possible design drift")
    design.add_argument("path", nargs="?", type=Path, default=Path("."))
    design.add_argument("--include", action="append", default=[], type=Path, help="source file or folder relative to the project (repeatable)")
    design.add_argument("--json", action="store_true", help="emit the full inventory, including definitions and consumers")
    design.add_argument("--baseline", type=Path, help="compare with an earlier design JSON report")
    design.add_argument("--review", action="store_true", help="show design review candidates and include them in --check")
    mode = design.add_mutually_exclusive_group()
    mode.add_argument("--focus", help="look up a component or CSS token by exact name")
    mode.add_argument("--check", action="store_true", help="exit 1 for new findings")
    mode.add_argument("--check-literals", action="store_true", help="exit 1 for new hardcoded style values only")
    own = sub.add_parser("owners", help="infer CSS and script owners for a public document app")
    own.add_argument("app", type=Path)
    own.add_argument("--out", type=Path, help="stage an editable projection with inferred owners in a fresh directory")
    own.add_argument("--include-scripts", action="store_true", help="include script suggestions in the staged policy")
    view = own.add_mutually_exclusive_group()
    view.add_argument("--json", action="store_true")
    view.add_argument("--html", action="store_true")
    mapping = sub.add_parser("map", help="identify component boundaries and keyed views in a standalone page")
    mapping.add_argument("file", type=Path)
    migrate = sub.add_parser("migrate", help="plan a multi-page app or generate it in a fresh directory")
    migrate.add_argument("file", type=Path)
    migrate.add_argument("--policy", type=Path, help="JSON route overrides, tab bindings and public asset list")
    migrate.add_argument("--out", type=Path, help="new native app directory (default is a dry run)")
    split = sub.add_parser("split", help="extract a standalone page into native Plume components")
    split.add_argument("file", type=Path)
    split.add_argument("out", type=Path, help="new app directory")
    fold = sub.add_parser("fold", help="restore the editable standalone page and data from a split app")
    fold.add_argument("app", type=Path)
    fold.add_argument("out", type=Path, help="new source directory")
    assemble = sub.add_parser("assemble", help="collect editable sources into one .plume-edit file")
    assemble.add_argument("app", type=Path)
    assemble.add_argument("out", type=Path, help="new edit file")
    review = sub.add_parser("review", help="preview edit impact or stage approved changes in a new directory")
    review.add_argument("app", type=Path)
    review.add_argument("edit", type=Path)
    review.add_argument("--out", type=Path, help="new directory for validated sources")
    review.add_argument("--owner", action="append", default=[], help="approved source path (repeatable)")
    review.add_argument("--view", action="append", default=[], help="approved view key or URL (repeatable)")
    for cmd in (split, assemble, review):
        cmd.add_argument("--asset", action="append", default=[], help="relative CSS or JS file to include (repeatable)")
    for cmd in (mapping, migrate, split, fold, assemble, review):
        cmd.add_argument("--json", action="store_true", help="emit JSON (default)")
    contracts = sub.add_parser("contracts", help="derive form validation cases from a Plume snapshot")
    contracts.add_argument("snapshot", type=Path, help="version 1 application snapshot")
    contracts.add_argument("--cross-field", action="store_true", help="isolate early rejection comparisons between fields")
    contracts.add_argument("--pytest", action="store_true", help="emit a standalone pytest module")
    snapshot = sub.add_parser("snapshot", help="export structure, behavior, presentation and consistency checks as JSON")
    snapshot.add_argument("--portable", action="store_true", help="include reviewable Next.js flow, model and public label hints")
    snapshot.add_argument("path", type=Path, help="application root for static discovery")
    graph = sub.add_parser("graph", help="trace an app, page or template from source (default: current folder)")
    source = graph.add_mutually_exclusive_group()
    source.add_argument("path", nargs="?", type=Path, help="Plume, Chirp, Kida, Express or Next.js App Router sources, without importing app code")
    source.add_argument("--trust-host", metavar="FILE.py:APP", help="execute trusted Python for mounted Chirp registrations")
    source.add_argument("--draft", type=Path, help="inspect a proposed app from a JSON route contract")
    graph.add_argument("--claims", type=Path, action="append", metavar="GUIDE.md", help="link Markdown statements to the graph (repeatable, requires Patitas)")
    graph.add_argument("--claim-evidence", type=Path, help="observed facts by route for --claims")
    graph.add_argument("--visual", type=Path, help="validate a visual contract for --draft and emit JSON")
    graph.add_argument("--design", type=Path, help="check design pages and palette for --visual")
    graph.add_argument("--observations", type=Path, help="compare measured landmarks with --visual")
    graph.add_argument("--emit-tests", type=Path, metavar="FILE.py", help="generate standalone pytest scenarios from --draft")
    graph.add_argument("--compare", type=Path, help="compare application evidence with a JSON draft")
    planning = graph.add_mutually_exclusive_group()
    planning.add_argument("--plan-findings", action="store_true", help="group review findings by potential edit conflicts")
    planning.add_argument("--task", action="append", help="group planned edits by focus or finding ID (repeatable)")
    planning.add_argument("--agents", type=int, help="balance a whole draft and emit scoped worker packets as JSON")
    graph.add_argument("--packet", type=int, help="emit just one assignment from --agents (numbered from 1)")
    graph.add_argument("--build-history", type=Path, help="rebalance using local measurements from prior builds")
    graph.add_argument("--record-build", type=Path, help="validate completed worker measurements and print updated history")
    graph.add_argument("--work-profile", type=Path, help="JSON costs, support files, notes and frozen tables for --agents")
    graph.add_argument("--mount", help="select one Plume mount by URL prefix in a trusted host")
    graph.add_argument("--focus", help="symbol, qualified node ID, route pattern or source file")
    format_group = graph.add_mutually_exclusive_group()
    format_group.add_argument("--inline", action="store_true", help="render --packet as compact text for inline dispatch")
    format_group.add_argument("--handoff", action="store_true", help="render --packet as a worker brief instead of JSON")
    format_group.add_argument("--json", action="store_true", help="full versioned graph with edge evidence")
    format_group.add_argument("--brief", action="store_true", help="compact JSON for a change, with source locations")
    desc = sub.add_parser("describe", help="show the language or a page/app contract as JSON")
    desc.add_argument("path", type=Path, nargs="?")
    desc.add_argument("--json", action="store_true", help="emit JSON (default)")
    journey = sub.add_parser("journeys", help="map rendered controls and count navigation clicks")
    journey.add_argument("app", type=Path, help="a standalone .plume file or a route folder")
    journey.add_argument("--inputs", type=Path, help="JSON object of input values for a standalone file")
    journey.add_argument("--from", dest="start", default="/", help="entry URL path")
    journey.add_argument("--to", dest="goal", help="find a shortest page-link path")
    journey.add_argument("--sample", action="append", default=[], help="also render this concrete dynamic path (repeatable)")
    journey.add_argument("--max-clicks", type=int, help="fail if --to needs more manual page links")
    journey.add_argument("--limit", type=int, default=500, help="maximum pages to render")
    output = journey.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument("--html", action="store_true", help="emit a standalone offline report")
    c = sub.add_parser("check", help="validate .plume files")
    c.add_argument("files", nargs="+", type=Path, help="a .plume file, or an app folder to check as a route tree")
    c.add_argument("--component-types", choices=("error", "warn", "off"), default="error", help="how hard to check the values passed to shared components (route trees)")
    c.add_argument("--json", action="store_true", help="emit a single versioned diagnostic report")
    c.add_argument("--strict", action="store_true", help="fail on warnings as well as errors")
    rt = sub.add_parser("routes", help="list the route tree of an app folder")
    rt.add_argument("app", type=Path)
    b = sub.add_parser("build", help="render every route of an app folder to OUT/<route>/index.html")
    b.add_argument("app", type=Path)
    b.add_argument("out", type=Path)
    for command in (c, rt, b):
        command.add_argument("--trust-loaders", action="store_true", help="import and run the app's trusted Python loaders")
    sv = sub.add_parser("serve", help="serve an app folder through Chirp, with partial swaps (needs bengal-chirp)")
    sv.add_argument("app", type=Path)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    r = sub.add_parser("render", help="render one .plume file to stdout")
    r.add_argument("file", type=Path)
    r.add_argument("--block", help="render only this named block")
    r.add_argument("--document", action="store_true", help="wrap in a minimal HTML document")
    r.add_argument("--input", action="append", default=[], metavar="NAME=VALUE", help="string input for an input = true entry")
    for parser in (b, sv):
        parser.add_argument("--optimize", action="store_true", help="apply asset sharing and declared document delivery rules")
    args = ap.parse_args(argv)

    if args.cmd == "contracts":
        from plume.contracts import contracts as plan, pytest_source

        try:
            with args.snapshot.open("rb") as stream:
                data = stream.read(16_777_217)
            if len(data) > 16_777_216:
                raise ValueError("Snapshot exceeds 16 MiB")
            snapshot_data = json.loads(data)
            if args.pytest:
                output = pytest_source(snapshot_data, cross_field=args.cross_field)
            else:
                cases = plan(snapshot_data, cross_field=args.cross_field)
                output = json.dumps(cases, indent=2, sort_keys=True)
        except (ValueError, OSError, RecursionError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(output.rstrip("\n"))
        return 0

    if args.cmd == "snapshot":
        from plume.graph import build

        try:
            if args.portable:
                from plume._graph_portable import export
                result = export(args.path)
            else:
                result = build(args.path).snapshot()
        except (ValueError, OSError, PlumeError) as exc:
            print(json.dumps({"error": str(exc)}))
            return 1
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0

    if args.cmd == "graph":
        from plume.graph import run

        return run(args)

    if args.cmd == "css":
        from plume.css import run

        return run(args)

    if args.cmd == "theme":
        from plume.theme import run

        return run(args)

    if args.cmd == "design":
        from plume.design import run

        return run(args)

    if args.cmd == "owners":
        from plume.ownership import html_report, infer, summary

        try:
            result = infer(args.app, out=args.out, include_scripts=args.include_scripts)
        except (ValueError, OSError, PlumeError, PlumeRenderError, PlumeLoaderError) as exc:
            result = {"version": 1, "ok": False, "error": str(exc)}
        print(json.dumps(result, sort_keys=True) if args.json else html_report(result) if args.html else summary(result))
        return 0 if result["ok"] else 1

    if args.cmd == "analyze":
        from plume.analysis import run

        return run(args)

    if args.cmd in ("map", "migrate", "split", "fold", "assemble", "review"):
        from kida.lexer import LexerError

        from plume.edit import run

        try:
            result = run(args)
        except (OSError, ValueError, PlumeError, PlumeRenderError, LexerError, KeyError, TypeError) as exc:
            result = {"version": 1, "ok": False, "error": str(exc)}
        print(json.dumps(result))
        return 0 if result["ok"] else 1

    if args.cmd in ("describe", "journeys"):
        from plume.describe import describe
        from plume.journeys import html_report, journeys, summary

        try:
            if args.cmd == "describe":
                result = describe(args.path)
            else:
                inputs = None
                if args.inputs is not None:
                    inputs = json.loads(args.inputs.read_text(encoding="utf-8"))
                    if not isinstance(inputs, dict):
                        raise ValueError("--inputs requires a JSON object of input names and values")
                result = journeys(
                    args.app, args.start, args.goal, args.limit, args.sample, args.max_clicks,
                    inputs=inputs,
                )
        except (OSError, ValueError, PlumeError) as exc:
            result = {"version": 1, "ok": False, "error": str(exc)}
        if args.cmd == "describe" or args.json:
            print(json.dumps(result))
        elif args.html and "error" not in result:
            print(html_report(result))
        else:
            print(result["error"] if "error" in result else summary(result))
        return 0 if result["ok"] else 1

    if args.cmd == "check":
        return _check(args)

    if args.cmd == "serve":
        tree = _tree(args.app, trusted=True)
        if tree is None:
            return 1
        if not tree.ok:
            for i in tree.issues:
                print(f"{args.app}/{i.format()}", file=sys.stderr)
            return 1
        try:
            from plume.chirp_plugin import route_app

            app = route_app(args.app, loaders=tree.loaders, services=tree.services, actions=_load_actions(args.app), optimize=args.optimize)
        except (ValueError, OSError, PlumeError, PlumeRenderError, PlumeLoaderError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except ImportError as e:
            print(f"plume serve needs Chirp: pip install bengal-chirp ({e})", file=sys.stderr)
            return 1
        app.run(host=args.host, port=args.port)
        return 0

    if args.cmd in ("routes", "build"):
        tree = _tree(args.app, trusted=args.trust_loaders)
        if tree is None:
            return 1
        if not tree.ok:
            for i in tree.issues:
                print(f"{args.app}/{i.format()}", file=sys.stderr)
            return 1
        if args.cmd == "routes":
            for r in tree.routes:
                print(f"{r.pattern:32} {r.page}" + (f"   in {' > '.join(r.layouts)}" if r.layouts else ""))
            return 0
        try:
            if args.optimize:
                from plume.delivery import build_optimized

                urls = build_optimized(tree, args.out)
            else:
                urls = tree.build(args.out)
        except (ValueError, OSError, PlumeError, PlumeRenderError, PlumeLoaderError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        for url in urls:
            print(url)
        return 0

    try:
        page = Page.load(args.file)
        inputs = dict(item.split("=", 1) for item in args.input)
        if args.block:
            out = page.render_block(args.block, inputs)
        elif args.document:
            out = page.render_document(inputs)
        else:
            out = page.render(inputs)
    except PlumeError as e:
        print(e, file=sys.stderr)
        return 1
    except (PlumeInputError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    sys.stdout.write(out)
    return 0


def _load_actions(app_dir: Path):
    """DIR/actions.py, if present, must define actions = plume.actions.Actions(). The folder is trusted code."""
    path = app_dir / "actions.py"
    if not path.is_file():
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location("plume_app_actions", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "actions", None)


if __name__ == "__main__":
    raise SystemExit(main())

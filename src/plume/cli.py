"""plume check FILE|DIR...  |  plume render FILE ...  |  plume routes DIR  |  plume build DIR OUT  |  plume serve DIR  |  plume bundle DIR  (folders are route trees, draft)"""

import argparse
import sys
from pathlib import Path

from plume.diagnostics import PlumeError, PlumeInputError
from plume.page import Page, analyze
from plume.routes import RouteTree


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="plume")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate .plume files")
    c.add_argument("files", nargs="+", type=Path, help="a .plume file, or an app folder to check as a route tree")
    rt = sub.add_parser("routes", help="list the route tree of an app folder")
    rt.add_argument("app", type=Path)
    b = sub.add_parser("build", help="render every route of an app folder to OUT/<route>/index.html")
    b.add_argument("app", type=Path)
    b.add_argument("out", type=Path)
    sv = sub.add_parser("serve", help="serve an app folder through Chirp, with partial swaps (needs bengal-chirp)")
    sv.add_argument("app", type=Path)
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    bd = sub.add_parser("bundle", help="list what a frozen desktop app must carry for an app folder (files, loader imports, network assets)")
    bd.add_argument("app", type=Path)
    bd.add_argument("--dest", help="folder name inside the bundle (default: the app folder's name)")
    bd.add_argument("--args", action="store_true", help="print the PyInstaller flags, one per line")
    bd.add_argument("--allow-external", action="store_true", help="do not fail when a page loads an http(s) asset")
    r = sub.add_parser("render", help="render one .plume file to stdout")
    r.add_argument("file", type=Path)
    r.add_argument("--block", help="render only this named block")
    r.add_argument("--document", action="store_true", help="wrap in a minimal HTML document")
    r.add_argument("--input", action="append", default=[], metavar="NAME=VALUE", help="string input for an input = true entry")
    args = ap.parse_args(argv)

    if args.cmd == "check":
        failed = False
        for f in args.files:
            if f.is_dir():
                issues = RouteTree.load(f).check()
                for i in issues:
                    print(f"{f}/{i.format()}")
                if any(i.severity == "error" for i in issues):
                    failed = True
                else:
                    print(f"{f}: ok")
                continue
            result = analyze(f.read_text(encoding="utf-8"), f)
            if result.report.diagnostics:
                print(result.report.format(str(f)))
            if not result.report.ok:
                failed = True
            else:
                print(f"{f}: ok")
        return 1 if failed else 0

    if args.cmd == "bundle":
        from plume.bundle import PlumeBundleError, plan

        try:
            result = plan(args.app, dest=args.dest)
        except PlumeBundleError as e:
            print(e, file=sys.stderr)
            return 1
        print("\n".join(result.pyinstaller_args()) if args.args else result.format())
        if result.missing_modules:
            print("not installed, so not bundled: " + ", ".join(result.missing_modules), file=sys.stderr)
            return 1
        if result.external and not args.allow_external:
            print("a desktop app has no network: serve these from the app (Chirp's managed assets) or pass --allow-external", file=sys.stderr)
            return 1
        return 0

    if args.cmd == "serve":
        tree = RouteTree.load(args.app)
        if not tree.ok:
            for i in tree.issues:
                print(f"{args.app}/{i.format()}", file=sys.stderr)
            return 1
        try:
            from plume.chirp_plugin import route_app

            app = route_app(args.app)
        except ImportError as e:
            print(f"plume serve needs Chirp: pip install bengal-chirp ({e})", file=sys.stderr)
            return 1
        app.run(host=args.host, port=args.port)
        return 0

    if args.cmd in ("routes", "build"):
        tree = RouteTree.load(args.app)
        if not tree.ok:
            for i in tree.issues:
                print(f"{args.app}/{i.format()}", file=sys.stderr)
            return 1
        if args.cmd == "routes":
            for r in tree.routes:
                print(f"{r.pattern:32} {r.page}" + (f"   in {' > '.join(r.layouts)}" if r.layouts else ""))
            return 0
        for url in tree.build(args.out):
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


if __name__ == "__main__":
    raise SystemExit(main())

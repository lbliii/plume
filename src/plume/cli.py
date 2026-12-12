"""plume check FILE...   |   plume render FILE [--block NAME] [--document] [--input NAME=VALUE]"""

import argparse
import sys
from pathlib import Path

from plume.diagnostics import PlumeError, PlumeInputError
from plume.page import Page, analyze


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="plume")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate .plume files")
    c.add_argument("files", nargs="+", type=Path)
    r = sub.add_parser("render", help="render one .plume file to stdout")
    r.add_argument("file", type=Path)
    r.add_argument("--block", help="render only this named block")
    r.add_argument("--document", action="store_true", help="wrap in a minimal HTML document")
    r.add_argument("--theme", choices=["opal"], help="with --document, add a packaged theme stylesheet")
    r.add_argument("--input", action="append", default=[], metavar="NAME=VALUE", help="string input for an input = true entry")
    args = ap.parse_args(argv)

    if args.cmd == "check":
        failed = False
        for f in args.files:
            result = analyze(f.read_text(encoding="utf-8"), f)
            if result.report.diagnostics:
                print(result.report.format(str(f)))
            if not result.report.ok:
                failed = True
            else:
                print(f"{f}: ok")
        return 1 if failed else 0

    try:
        page = Page.load(args.file)
        inputs = dict(item.split("=", 1) for item in args.input)
        if args.block:
            out = page.render_block(args.block, inputs)
        elif args.document:
            out = page.render_document(inputs, theme=args.theme)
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

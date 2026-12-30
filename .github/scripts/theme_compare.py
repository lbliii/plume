"""Compare two local checkouts without reading or updating developer baselines."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

LAUNCHER = Path("scripts/theme_preview.py")


def capture(root, action, baseline, output, config):
    python = root / ".venv/bin/python"
    command = [
        str(python),
        str(LAUNCHER),
        action,
        "--config",
        str(config),
        "--baseline",
        str(baseline),
        "--output",
        str(output),
    ]
    env = os.environ.copy()
    if env.get("APP_PYTHON", "").endswith("t"):
        env["PYTHON_GIL"] = "0"
    env.pop("FURA_THEME_EXPORT", None)
    env.pop("GITHUB_OUTPUT", None)
    env.pop("GITHUB_STEP_SUMMARY", None)
    return subprocess.run(command, cwd=root, env=env, check=False).returncode


def compare(base, candidate, output):
    config = base / "pyproject.toml"
    theme = tomllib.loads(config.read_text()).get("tool", {}).get("plume", {}).get("theme")
    bootstrap = theme is None and not (base / LAUNCHER).exists()
    if bootstrap:
        # On adoption only, both versions get the same test harness. Keep the
        # base application's templates, dependencies and token definitions intact.
        config = candidate / "pyproject.toml"
        shutil.copyfile(candidate / LAUNCHER, base / LAUNCHER)
    try:
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            baseline = tmp / "reference"
            if capture(base, "record", baseline, tmp / "record", config):
                raise ValueError("Base capture failed. Fix the fixture before comparing.")
            reference = json.loads((tmp / "record/report.json").read_text())
            rc = capture(candidate, "check", baseline, output, candidate / "pyproject.toml")
            if rc not in (0, 1):
                raise ValueError("Candidate capture failed. Check the logs and matrix.")
            result = json.loads((output / "report.json").read_text())
            return validate(reference, result, rc)
    finally:
        if bootstrap:
            (base / LAUNCHER).unlink(missing_ok=True)


def validate(reference, result, rc):
    """Only a pixel difference is eligible for approval."""
    if not reference["ok"] or reference["action"] != "record" or result["action"] != "check":
        raise ValueError("Expected a successful reference recording and a comparison")
    if result["tokens"] or result["max_pixels"] != 0:
        raise ValueError("The comparison must use real styles and no pixel budget")
    keys = ("name", "width", "height", "scheme", "path")
    rows = result["screens"]

    def screens(report):
        return sorted(tuple(r[k] for k in keys) for r in report["screens"])

    if not rows or screens(reference) != screens(result):
        raise ValueError("Different or incomplete screen sets")
    if any(row["overflow"] > 1 for row in rows):
        raise ValueError("Horizontal overflow must be fixed before approval")
    if any(row["failed"] != (row["changed"] > 0) for row in rows):
        raise ValueError("Inconsistent visual result")
    changed = any(row["failed"] for row in rows)
    if changed != bool(rc) or result["ok"] == changed:
        raise ValueError("Comparison status does not match the captured screens")
    return rows


def main():
    base, candidate, output = (Path(x).resolve() for x in sys.argv[1:])
    if output.exists() or base == candidate:
        raise ValueError("Use separate checkouts and a fresh report directory")
    rows = compare(base, candidate, output)
    css = json.loads((output / "report.json").read_text()).get("css")
    changed = [r for r in rows if r["changed"]]
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("## Visual comparison", file=summary)
        print(f"{len(changed)} of {len(rows)} screens changed.\n", file=summary)
        if css:
            print(f"CSS sources · {int(css['files'])} stylesheets · {int(css['tokens'])} tokens", file=summary)
            for item in css["impact"][:20]:
                name = re.sub(r"[^a-zA-Z0-9_-]", "", item["name"])
                print(f"- `{name}` · {int(item['consumers'])} possible consumers", file=summary)
            print(file=summary)
        if changed:
            print("| Screen | Width | Mode | Changed pixels |\n|---|---:|---|---:|", file=summary)
            for row in changed:
                name = re.sub(r"[^a-zA-Z0-9 _-]", "", row["name"])
                print(
                    f"| {name} | {row['width']} | {row['scheme']} | {row['changed']:,} |",
                    file=summary,
                )
    with open(os.environ["GITHUB_OUTPUT"], "a") as outputs:
        print("verdict=" + ("changed" if changed else "matched"), file=outputs)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError) as exc:
        sys.exit(f"Visual comparison failed. {exc}")

"""Read-only Plume verification for local agent hooks and manual/CI runs."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

CONFIG = ".plume-verify.json"
CONFIG_LIMIT = 16_384
STEP_TIMEOUT = 20
OUTPUT_LIMIT = 3_000


class VerificationError(Exception):
    pass


def find_config(cwd):
    # Respect worktree/submodule .git files as well as regular .git directories.
    root = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)
    for directory in (cwd, *cwd.parents):
        candidate = directory / CONFIG
        if candidate.is_symlink() or candidate.exists():
            return candidate
        if directory == root:
            break
    return None


def safe_path(root, value, key):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise VerificationError(f"{key} must be a nonempty project-relative path.")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise VerificationError(f"{key} must stay within the configured project.")
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise VerificationError(f"{key} resolves outside the configured project.")
    return target


def config_for(cwd):
    path = find_config(cwd)
    if path is None:
        return None
    if path.is_symlink() or not path.is_file():
        raise VerificationError(f"{CONFIG} must be a regular file, not a symlink.")
    with path.open("rb") as handle:
        raw = handle.read(CONFIG_LIMIT + 1)
    if len(raw) > CONFIG_LIMIT:
        raise VerificationError(f"{CONFIG} exceeds {CONFIG_LIMIT} bytes.")
    try:
        config = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise VerificationError(f"Invalid {CONFIG}: {exc}") from exc
    if not isinstance(config, dict) or config.keys() - {"target", "draft"} or "target" not in config:
        raise VerificationError(f"{CONFIG} accepts target and optional draft only.")
    root = path.parent
    target = safe_path(root, config["target"], "target")
    if not (target.is_dir() or target.is_file() and target.suffix == ".plume"):
        raise VerificationError("target must be an existing Plume file or route directory.")
    draft = None
    if "draft" in config:
        draft = safe_path(root, config["draft"], "draft")
        if not (target.is_dir() and draft.is_file() and draft.suffix == ".plume-edit"):
            raise VerificationError("draft requires a route directory and an existing .plume-edit file.")
    return root, target, draft


def run_plume(binary, args, root, label):
    # No shell, UV auto-sync, loader imports, or project-configured commands.
    with tempfile.TemporaryFile() as out:
        try:
            result = subprocess.run(
                [binary, *map(str, args)],
                cwd=root, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, timeout=STEP_TIMEOUT,
                env={key: value for key, value in os.environ.items() if not key.startswith("PYTHON")},
            )
        except subprocess.TimeoutExpired as exc:
            raise VerificationError(f"{label} timed out after {STEP_TIMEOUT}s.") from exc
        if result.returncode:
            out.seek(max(0, out.tell() - OUTPUT_LIMIT))
            detail = out.read(OUTPUT_LIMIT).decode(errors="replace").strip()
            raise VerificationError(f"{label} failed (exit {result.returncode}).\n{detail}")
        if label == "plume review":
            if out.tell() > 1_048_576:
                raise VerificationError("plume review returned more than 1 MiB of output.")
            out.seek(0)
            try:
                result = json.load(out)
                owners, views = result["owners"], result["views"]
                if result["ok"] is not True or result["staged"] is not False or not all(
                    isinstance(items, list) and all(isinstance(v, str) for v in items)
                    for items in (owners, views)
                ):
                    raise ValueError("unexpected review fields")
            except (KeyError, TypeError, ValueError, RecursionError) as exc:
                raise VerificationError("Unexpected plume review output. Use Plume 0.3.2 or newer.") from exc
            return owners, views
    return None


def verify(config):
    root, target, draft = config
    # Ignore relative or empty entries: these could resolve in the project.
    search = os.pathsep.join(p for p in os.get_exec_path() if Path(p).is_absolute())
    binary = shutil.which("plume", path=search)
    if binary is None:
        raise VerificationError("Plume was not found on the hook's PATH. Install plume-pages and restart the client.")
    run_plume(binary, ["check", "--strict", target], root, "plume check --strict")
    if draft is None:
        return "Plume strict checks passed."
    owners, views = run_plume(binary, ["review", target, draft], root, "plume review")
    return (
        f"Plume strict checks and draft preview passed. Changed owners ({len(owners)}): "
        f"{json.dumps(owners[:10])}. Affected views ({len(views)}): {json.dumps(views[:10])}. "
        "Showing up to 10 of each. Nothing was staged."
    )


def hook():
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict) or payload.get("hook_event_name") != "Stop":
            return 0
        retry = payload.get("stop_hook_active")
        if not isinstance(retry, bool):
            return 0
        cwd = Path(payload["cwd"])
        if not cwd.is_absolute() or not cwd.is_dir():
            return 0
        cwd = cwd.resolve()
    except (KeyError, TypeError, ValueError, OSError, RuntimeError):
        return 0
    try:
        config = config_for(cwd)
        if config is not None:
            note = verify(config)
            if config[2] is not None:
                print(json.dumps({"systemMessage": note[:OUTPUT_LIMIT]}))
    except (VerificationError, OSError, ValueError, RuntimeError) as exc:
        note = str(exc)[:OUTPUT_LIMIT]
        if retry:
            print(json.dumps({"systemMessage": f"Plume still did not pass after one retry. {note}"}))
            return 0
        # Both clients treat 2 on Stop as a request for one continuation.
        print(f"Plume verification did not pass. Fix or report this check; do not stage a draft.\n{note}", file=sys.stderr)
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hook", action="store_true", help="Read Stop event from stdin")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project directory for a manual check")
    args = parser.parse_args()
    if args.hook:
        return hook()
    try:
        if not args.root.is_dir():
            raise VerificationError("--root must name an existing directory.")
        config = config_for(args.root.resolve())
        if config is None:
            raise VerificationError(f"No {CONFIG} found. Configure a Plume target first.")
        print(verify(config))
    except (VerificationError, OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

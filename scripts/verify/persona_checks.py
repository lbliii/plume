#!/usr/bin/env python3
"""Deterministic persona checks for the verify-plume skill.

Usage (from the plume repo root, after uv sync --extra dev --extra stack-test --python 3.14t):

    PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py author
    PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py reviewer
    PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py security
    PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py integrator
    PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py downstream \
        --furatena /Users/lbeezr/Developer/furatena

Each run writes evidence to .verify-artifacts/<persona>/<run-id>/ (report.json,
report.md, command output, pytest logs) and exits non-zero if any check fails.
Checks use the plume CLI and Python API in temporary directories; no server is
started and no port is used. Temporary fixture directories and downstream
worktrees are removed in finally blocks; evidence stays.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv" / "bin" / "python"
PLUME = REPO / ".venv" / "bin" / "plume"
UV = shutil.which("uv") or "/opt/homebrew/bin/uv"
JOURNAL = REPO / "site" / "fieldnotes"
BUDGET_S = 10.0

RIDGE = """@plume 1
title = "Field log"

@data
[altitude]
type = "int"
value = 3240

@layout
<main>
  <h1>{{ page.title }}</h1>
  <p>Elevation {{ altitude }} m</p>
</main>
"""

XSS = (
    "@plume 1\n"
    'title = "<script>alert(1)</script>"\n\n'
    "@data\n"
    "[note]\n"
    'type = "str"\n'
    'value = "<img src=x onerror=alert(2)> & \\"q\\""\n\n'
    "[link]\n"
    'type = "str"\n'
    'value = "\\"><script>alert(3)</script>"\n\n'
    "@layout\n"
    "<main>\n"
    "  <h1>{{ page.title }}</h1>\n"
    "  <p>{{ note }}</p>\n"
    '  <p>{{ "<b>x</b>" }}</p>\n'
    '  <a href="{{ link }}">l</a>\n'
    "</main>\n"
)
XSS_LINK = XSS


class Report:
    def __init__(self, persona: str, out: Path) -> None:
        self.persona = persona
        self.out = out
        self.checks: list[dict] = []
        self.notes: list[str] = []
        out.mkdir(parents=True, exist_ok=True)

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
        return bool(ok)

    def save(self, name: str, text: str) -> None:
        (self.out / name).write_text(text)

    def finish(self, sha: str) -> int:
        failed = [c for c in self.checks if not c["ok"]]
        data = {
            "persona": self.persona,
            "commit": sha,
            "generated_at": dt.datetime.now()
            .astimezone()
            .isoformat(timespec="seconds"),
            "passed": len(self.checks) - len(failed),
            "failed": len(failed),
            "checks": self.checks,
            "notes": self.notes,
        }
        (self.out / "report.json").write_text(json.dumps(data, indent=2) + "\n")
        lines = [
            f"# verify-plume: {self.persona}",
            "",
            f"- commit: {sha}",
            f"- result: {'PASS' if not failed else 'FAIL'} "
            f"({data['passed']} passed, {data['failed']} failed)",
            "",
            "| Check | Result | Detail |",
            "|---|---|---|",
        ]
        for c in self.checks:
            detail = c["detail"].replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {c['name']} | {'PASS' if c['ok'] else 'FAIL'} | {detail} |"
            )
        if self.notes:
            lines += ["", "## Notes", ""] + [f"- {n}" for n in self.notes]
        (self.out / "report.md").write_text("\n".join(lines) + "\n")
        print(f"evidence: {self.out}")
        return 1 if failed else 0


def git_sha() -> str:
    return subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout.strip()


def env_base() -> dict[str, str]:
    env = dict(os.environ, PYTHON_GIL="0", NO_COLOR="1", PYTHONPATH=str(REPO / "src"))
    env.pop("VIRTUAL_ENV", None)
    ts = Path("/tmp/plumedp/parser/node_modules/typescript/lib/typescript.js")
    if "PLUME_TYPESCRIPT" not in env and ts.exists():
        env["PLUME_TYPESCRIPT"] = str(ts)
    return env


def cli(args: list[str], cwd: Path, timeout: int = 300) -> tuple[int, str, str]:
    p = subprocess.run(
        [str(PLUME), *args],
        cwd=cwd,
        env=env_base(),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return p.returncode, p.stdout, p.stderr


def snippet(text: str, n: int = 220) -> str:
    return " ".join(text.split())[:n]


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def pytest_summary(stdout: str, rc: int) -> str:
    for line in reversed(stdout.splitlines()):
        if re.search(r"\d+ (passed|failed|error)", line):
            return line.strip("= ")
    dots = "".join(
        line.split()[0]
        for line in stdout.splitlines()
        if re.match(r"^[.sFxXE]+ +\[ *\d+%\]$", line.strip())
    )
    if dots:
        return (
            f"exit {rc}, {dots.count('.')} passed, {dots.count('s')} skipped, "
            f"{dots.count('F') + dots.count('E')} failed (counted from progress)"
        )
    return f"exit {rc}"


def pytest_run(
    paths: list[str], log: Path, extra: list[str] | None = None
) -> tuple[int, str]:
    p = subprocess.run(
        [
            str(PYTHON),
            "-m",
            "pytest",
            "-q",
            "-rsx",
            "-p",
            "no:cacheprovider",
            *(extra or []),
            *paths,
        ],
        cwd=REPO,
        env=env_base(),
        capture_output=True,
        text=True,
        timeout=1800,
    )
    log.write_text(p.stdout + p.stderr)
    return p.returncode, pytest_summary(p.stdout, p.returncode)


def driver(rep: Report, code: str, name: str) -> dict:
    p = subprocess.run(
        [str(PYTHON), "-c", code],
        cwd=rep.out,
        env=env_base(),
        capture_output=True,
        text=True,
        timeout=600,
    )
    rep.save(name + ".txt", p.stdout + "\n--- stderr ---\n" + p.stderr)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        return {"_error": snippet(p.stderr or p.stdout, 400)}


class TempDir:
    """Temporary directory removed on exit, including on errors."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.path = Path(".")

    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix=self.prefix))
        return self.path

    def __exit__(self, *exc: object) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


# ---------------------------------------------------------------- page author
def persona_author(rep: Report) -> None:
    rc, out, err = 0, "", ""
    p = subprocess.run(
        [
            str(PYTHON),
            "-c",
            "import plume, sys; print(plume.__file__, plume.__version__, "
            "sys._is_gil_enabled())",
        ],
        cwd=REPO,
        env=env_base(),
        capture_output=True,
        text=True,
    )
    rep.check(
        "plume imports from this checkout with the GIL off",
        str(REPO / "src") in p.stdout and p.stdout.strip().endswith("False"),
        p.stdout.strip() or snippet(p.stderr),
    )
    with TempDir("verify-plume-author-") as tmp:
        ridge = tmp / "ridge.plume"
        ridge.write_text(RIDGE)
        rc, out, err = cli(["render", "--document", str(ridge)], tmp)
        rep.save("author-render.html", out + err)
        rep.check(
            "plume render --document renders the README page",
            rc == 0
            and "<title>Field log</title>" in out
            and "<h1>Field log</h1>" in out
            and "Elevation 3240 m" in out,
            f"exit {rc}; {snippet(err)}",
        )
        rc, out, err = cli(["check", str(ridge)], tmp)
        rep.check(
            "plume check accepts the valid page",
            rc == 0 and "ok" in out,
            f"exit {rc}; {snippet(out + err)}",
        )
        bad = tmp / "ridge-bad.plume"
        bad.write_text(RIDGE.replace("value = 3240", 'value = "3240"'))
        rc, out, err = cli(["check", str(bad)], tmp)
        rep.save("author-check-bad.txt", out + err)
        rep.check(
            "plume check rejects a quoted int with a typed-data diagnostic",
            rc != 0 and "expected int, got str" in out + err,
            f"exit {rc}; {snippet(out + err)}",
        )
        rc, out, err = cli(["render", str(REPO / "examples" / "hello.plume")], tmp)
        rep.check(
            "plume render renders examples/hello.plume with its components",
            rc == 0 and "<h1>Studio notes</h1>" in out and "Why one file?" in out,
            f"exit {rc}; {snippet(err)}",
        )
        journal = tmp / "journal"
        shutil.copytree(JOURNAL, journal)
        before = tree_hash(journal)
        out_dir = tmp / "built"
        rc, out, err = cli(["build", str(journal), str(out_dir)], tmp)
        pages = {
            r: (out_dir / r / "index.html").read_text()
            if (out_dir / r / "index.html").exists()
            else ""
            for r in ("", "field")
        }
        rep.check(
            "plume build renders every journal route",
            rc == 0 and all(pages.values()),
            f"exit {rc}; routes={[r or '/' for r, v in pages.items() if v]} {snippet(err)}",
        )
        rep.check(
            "built journal pages include the shared masthead",
            all("Ridge journal" in v for v in pages.values()),
            "",
        )
        rc, out, err = cli(["routes", str(journal)], tmp)
        rep.check(
            "plume routes lists the journal routes",
            rc == 0 and "/field" in out,
            snippet(out + err),
        )
        rep.check(
            "build and routes leave the journal sources unchanged",
            tree_hash(journal) == before,
            "",
        )
    rep.check("author fixture directory cleaned up", not tmp.exists(), str(tmp))
    rc, summary = pytest_run(
        [
            "tests/test_check_cli.py",
            "tests/test_author_checks.py",
            "tests/test_types.py",
            "tests/test_routes.py",
            "tests/test_fieldnotes.py",
            "tests/test_samples.py",
            "tests/test_diagnostics.py",
            "tests/test_components.py",
        ],
        rep.out / "author-pytest.txt",
    )
    rep.check(
        "author-facing suites pass "
        "(check CLI, author checks, types, routes, fieldnotes, samples, diagnostics, components)",
        rc == 0,
        summary,
    )


# ------------------------------------------------------------------- reviewer
def persona_reviewer(rep: Report) -> None:
    with TempDir("verify-plume-reviewer-") as tmp:
        journal = tmp / "journal"
        shutil.copytree(JOURNAL, journal)
        before = tree_hash(journal)
        edit = tmp / "study.plume-edit"
        rc, out, err = cli(["assemble", str(journal), str(edit)], tmp)
        rep.check(
            "plume assemble collects the journal into one .plume-edit file",
            rc == 0 and edit.exists(),
            f"exit {rc}; {snippet(out + err)}",
        )
        original = edit.read_text() if edit.exists() else ""

        def review() -> dict:
            rc, out, err = cli(["review", str(journal), str(edit)], tmp)
            try:
                data = json.loads(out)
            except Exception:
                data = {"_error": snippet(out + err), "rc": rc}
            return data

        d = review()
        rep.check(
            "an unchanged draft reports no changed views",
            d.get("ok") is True and d.get("views") == [] and d.get("owners") == [],
            snippet(json.dumps(d)),
        )
        edit.write_text(original.replace("First light.", "Daybreak."))
        d = review()
        rep.check(
            "editing the entry text reports only /field and field/page.plume",
            d.get("views") == ["/field"] and d.get("owners") == ["field/page.plume"],
            snippet(json.dumps(d)),
        )
        edit.write_text(original.replace(">Ridge journal<", ">Trail journal<"))
        d = review()
        rep.check(
            "renaming the shared masthead link reports / and /field (README example)",
            d.get("views") == ["/", "/field"]
            and d.get("owners") == ["_components/masthead.plume"],
            snippet(json.dumps(d)),
        )
        staged = tmp / "staged"
        rc, out, err = cli(
            [
                "review",
                str(journal),
                str(edit),
                "--out",
                str(staged),
                "--owner",
                "_components/masthead.plume",
                "--view",
                "/",
                "--view",
                "/field",
            ],
            tmp,
        )
        rep.save("reviewer-stage.txt", out + err)
        rep.check(
            "approved owners and views stage the edit in a new directory",
            rc == 0
            and staged.is_dir()
            and "Trail journal"
            in (
                (staged / "_components" / "masthead.plume").read_text()
                if (staged / "_components" / "masthead.plume").exists()
                else ""
            ),
            f"exit {rc}; {snippet(out + err)}",
        )
        rep.check(
            "review leaves the journal sources unchanged",
            tree_hash(journal) == before,
            "",
        )
        rc, out, err = cli(["owners", "--help"], tmp)
        rep.check("plume owners is available", rc == 0, f"exit {rc}")
    rep.check("reviewer fixture directory cleaned up", not tmp.exists(), str(tmp))
    rc, summary = pytest_run(
        [
            "tests/test_fieldnotes.py",
            "tests/test_roundtrip.py",
            "tests/test_ownership.py",
            "tests/test_candidate.py",
            "tests/test_analysis.py",
        ],
        rep.out / "reviewer-pytest.txt",
    )
    rep.check(
        "reviewer suites pass (fieldnotes, roundtrip, ownership, candidate, analysis)",
        rc == 0,
        summary,
    )


# ---------------------------------------------------------- security reviewer
def persona_security(rep: Report) -> None:
    with TempDir("verify-plume-security-") as tmp:
        page = tmp / "xss.plume"
        page.write_text(XSS_LINK)
        rc, out, err = cli(["render", "--document", str(page)], tmp)
        rep.save("security-render.html", out + err)
        rep.check(
            "page title and data values are escaped in rendered HTML",
            rc == 0
            and "<script>" not in out
            and "<img" not in out
            and "&lt;script&gt;alert(1)&lt;/script&gt;" in out
            and "&lt;img src=x onerror=alert(2)&gt;" in out,
            f"exit {rc}; {snippet(err)}",
        )
        rep.check(
            "a value interpolated into an attribute cannot break out of it",
            rc == 0 and '"><script>' not in out and "<script>alert(3)" not in out,
            snippet(out[out.find("<a ") : out.find("<a ") + 160])
            if "<a " in out
            else "",
        )
    rep.check("security fixture directory cleaned up", not tmp.exists(), str(tmp))

    timings: dict[str, float] = {}
    statuses: dict[str, str] = {}
    cases = {
        "deep_nested_elements": '@plume 1\ntitle = "t"\n\n@layout\n'
        + "<div>" * 300
        + "x"
        + "</div>" * 300
        + "\n",
        "many_expressions": '@plume 1\ntitle = "t"\n\n@layout\n<p>'
        + "{{ page.title }}" * 3000
        + "</p>\n",
        "long_text": '@plume 1\ntitle = "t"\n\n@layout\n<p>' + "a" * 300000 + "</p>\n",
        "unclosed_braces": '@plume 1\ntitle = "t"\n\n@layout\n<p>'
        + "{{ " * 2000
        + "</p>\n",
        "many_data_fields": '@plume 1\ntitle = "t"\n\n@data\n'
        + "".join(f'[f{i}]\ntype = "int"\nvalue = {i}\n\n' for i in range(500))
        + "@layout\n<p>{{ f1 }}</p>\n",
    }
    with TempDir("verify-plume-security-perf-") as tmp:
        for label, src in cases.items():
            f = tmp / f"{label}.plume"
            f.write_text(src)
            t0 = time.perf_counter()
            try:
                rc, out, err = cli(["render", "--document", str(f)], tmp, timeout=120)
                statuses[label] = f"exit {rc}"
            except subprocess.TimeoutExpired:
                statuses[label] = "timeout"
            timings[label] = time.perf_counter() - t0
    rep.check(
        "security timing fixture directory cleaned up", not tmp.exists(), str(tmp)
    )
    for label in cases:
        rep.check(
            f"pathological input {label} finishes within {BUDGET_S:.0f}s "
            "(success or a diagnostic)",
            timings[label] < BUDGET_S and statuses[label] != "timeout",
            f"{timings[label]:.2f}s {statuses[label]}",
        )
    rep.notes.append(
        "Timings (s): " + json.dumps({k: round(v, 3) for k, v in timings.items()})
    )
    rc, summary = pytest_run(
        ["tests/test_limits_fuzz.py", "tests/test_fuzz.py", "tests/test_keep.py"],
        rep.out / "security-pytest.txt",
    )
    rep.check("security suites pass (limits fuzz, fuzz, keep)", rc == 0, summary)


# ------------------------------------------------------ framework integrator
INTEGRATOR_DRIVER = r"""
import json, sys, threading
import plume
from plume import Page, analyze

r = {"plume_file": plume.__file__, "version": plume.__version__,
     "gil_enabled": sys._is_gil_enabled()}
src = open(sys.argv[1]).read() if len(sys.argv) > 1 else ""
"""

INTEGRATOR_BODY = r"""
page = Page.from_string(RIDGE)
r["loads"] = "Field log" in page.render_document()
r["analyze_ok"] = analyze(RIDGE).report.ok if hasattr(analyze(RIDGE), "report") else None
bad = RIDGE.replace("value = 3240", 'value = "3240"')
try:
    Page.from_string(bad)
    a = analyze(bad)
    r["bad_rejected"] = not a.report.ok
except Exception as e:
    r["bad_rejected"] = True
    r["bad_error"] = type(e).__name__
expected = Page.from_string(RIDGE).render_document()
errors, mismatches = [], [0]
barrier = threading.Barrier(8)

def work(i):
    try:
        barrier.wait(timeout=30)
        for _ in range(60):
            if Page.from_string(RIDGE).render_document() != expected:
                mismatches[0] += 1
    except Exception as e:
        errors.append(f"{type(e).__name__}: {e}")

threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
r["thread_errors"] = errors
r["thread_mismatches"] = mismatches[0]
r["deterministic"] = Page.from_string(RIDGE).render_document() == expected
print(json.dumps(r, default=str))
"""


def persona_integrator(rep: Report) -> None:
    code = (
        "import json, sys, threading\nimport plume\nfrom plume import Page, analyze\n"
        "r = {'plume_file': plume.__file__, 'version': plume.__version__, "
        "'gil_enabled': sys._is_gil_enabled()}\n"
        "RIDGE = " + repr(RIDGE) + "\n" + INTEGRATOR_BODY
    )
    r = driver(rep, code, "integrator-api")
    rep.check(
        "plume imports from this checkout with the GIL off",
        str(REPO / "src") in str(r.get("plume_file")) and r.get("gil_enabled") is False,
        f"{r.get('plume_file')} {r.get('version')} gil_enabled={r.get('gil_enabled')} "
        f"{r.get('_error', '')}",
    )
    rep.check("Page.from_string renders a document", r.get("loads") is True, "")
    rep.check(
        "analyze() reports the page as ok",
        r.get("analyze_ok") is True,
        str(r.get("analyze_ok")),
    )
    rep.check(
        "a quoted int is rejected by Page.from_string or analyze()",
        r.get("bad_rejected") is True,
        str(r.get("bad_error", "")),
    )
    rep.check("rendering is deterministic", r.get("deterministic") is True, "")
    rep.check(
        "8 threads x 60 renders are consistent",
        r.get("thread_errors") == [] and r.get("thread_mismatches") == 0,
        f"errors={r.get('thread_errors')} mismatches={r.get('thread_mismatches')}",
    )
    rc, summary = pytest_run(
        [
            "tests/test_snapshot.py",
            "tests/test_snapshot_contracts.py",
            "tests/test_snapshot_isolation.py",
            "tests/test_contracts.py"
            if (REPO / "tests" / "test_contracts.py").exists()
            else "tests/test_snapshot_consistency.py",
            "tests/test_chirp_plugin.py",
            "tests/test_delivery.py",
        ],
        rep.out / "integrator-pytest.txt",
    )
    rep.check(
        "integrator suites pass (snapshot, contracts, isolation, Chirp plugin, delivery)",
        rc == 0,
        summary,
    )
    log = (rep.out / "integrator-pytest.txt").read_text()
    if "Node and TypeScript required" in log and "PLUME_TYPESCRIPT" not in os.environ:
        rep.notes.append(
            "Some snapshot tests skip without Node and a trusted TypeScript compiler "
            "(PLUME_TYPESCRIPT)."
        )


# --------------------------------------------------------------- downstream
def furatena_ci_fast_tests(furatena: Path) -> list[str]:
    text = (furatena / "Makefile").read_text()
    m = re.search(r"^ci-fast:.*?(?=^[^\s\t#]|\Z)", text, re.S | re.M)
    block = m.group(0) if m else ""
    paths = [
        tok if (tok.endswith(".py") or tok == "tests/stewards") else tok + ".py"
        for tok in re.findall(r"tests/[A-Za-z0-9_/]+", block)
    ]
    return sorted(set(paths))


def default_ref(repo: Path) -> str:
    for ref in ("upstream/main", "origin/main", "origin/master"):
        p = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "--short", ref],
            capture_output=True,
            text=True,
        )
        if p.returncode == 0:
            return ref
    raise SystemExit(f"no upstream/main, origin/main, or origin/master in {repo}")


def downstream_run(rep: Report, name: str, repo: Path) -> None:
    tmp = Path(tempfile.mkdtemp(prefix=f"verify-plume-{name}-"))
    wt = tmp / name
    added = False
    try:
        ref = default_ref(repo)
        sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", ref],
            capture_output=True,
            text=True,
        ).stdout.strip()
        p = subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "--detach", str(wt), ref],
            capture_output=True,
            text=True,
        )
        added = p.returncode == 0
        if not rep.check(
            f"{name}: temporary worktree of {ref} created",
            added,
            p.stderr.strip().splitlines()[-1][-200:] if not added else "",
        ):
            return
        env = env_base()
        p = subprocess.run(
            [UV, "sync", "--group", "dev", "--python", "3.14t"],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if p.returncode != 0:
            rep.check(f"{name}: uv sync --group dev", False, snippet(p.stderr, 300))
            return
        p = subprocess.run(
            [
                UV,
                "pip",
                "install",
                "--python",
                ".venv/bin/python",
                "--no-deps",
                "-e",
                str(REPO),
            ],
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        if p.returncode != 0:
            rep.check(
                f"{name}: install this plume checkout", False, snippet(p.stderr, 300)
            )
            return
        env2 = env_base()
        env2.pop("PYTHONPATH", None)
        p = subprocess.run(
            [
                ".venv/bin/python",
                "-c",
                "import plume, sys; print(plume.__file__, plume.__version__, sys._is_gil_enabled())",
            ],
            cwd=wt,
            env=env2,
            capture_output=True,
            text=True,
        )
        rep.check(
            f"{name}: environment imports plume from this checkout",
            str(REPO) in p.stdout,
            p.stdout.strip() or snippet(p.stderr),
        )
        mk = (wt / "Makefile").read_text() if (wt / "Makefile").exists() else ""
        if re.search(r"^plume-check:", mk, re.M):
            t0 = time.time()
            p = subprocess.run(
                ["make", "plume-check"],
                cwd=wt,
                env=env2,
                capture_output=True,
                text=True,
                timeout=1200,
            )
            rep.save(f"{name}-plume-check.txt", p.stdout + p.stderr)
            rep.check(
                f"{name} make plume-check passes against this plume",
                p.returncode == 0,
                f"exit {p.returncode}, {time.time() - t0:.0f}s; "
                f"{snippet((p.stdout + p.stderr)[-400:])}",
            )
        tests = furatena_ci_fast_tests(wt)
        cmd = [
            "uv",
            "run",
            "--no-sync",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-m",
            "not browser",
            *tests,
        ]
        t0 = time.time()
        p = subprocess.run(
            cmd, cwd=wt, env=env2, capture_output=True, text=True, timeout=2400
        )
        rep.save(f"{name}-tests.txt", p.stdout + p.stderr)
        rep.check(
            f"{name} ci-fast pytest ({len(tests)} paths) passes against this plume",
            p.returncode == 0,
            f"{name} {ref} {sha}: {pytest_summary(p.stdout, p.returncode)}, {time.time() - t0:.0f}s",
        )
    finally:
        if added:
            subprocess.run(
                ["git", "-C", str(repo), "worktree", "remove", "--force", str(wt)],
                capture_output=True,
            )
        shutil.rmtree(tmp, ignore_errors=True)
        rep.check(f"{name}: temporary worktree cleaned up", not tmp.exists(), str(tmp))


def persona_downstream(rep: Report, furatena: Path | None) -> None:
    rc, summary = pytest_run(
        [
            "tests/test_fieldnotes.py",
            "tests/test_roundtrip.py",
            "tests/test_snapshot_contracts.py",
        ],
        rep.out / "plume-contract-tests.txt",
    )
    rep.check(
        "plume review, roundtrip, and snapshot contract suites pass", rc == 0, summary
    )
    if furatena is None:
        rep.notes.append("Furatena downstream run skipped (no --furatena path given).")
    else:
        downstream_run(rep, "furatena", furatena)
    rep.notes.append(
        "Patitas, Chirp, Kida, and Rosettes do not depend on plume-pages (checked in their "
        "pyproject.toml on 2026-12-24)."
    )


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "persona",
        choices=["author", "reviewer", "security", "integrator", "downstream"],
    )
    ap.add_argument(
        "--furatena",
        type=Path,
        default=None,
        help="path to a Furatena checkout (downstream only)",
    )
    ap.add_argument("--run-id", default=dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    out = a.out or REPO / ".verify-artifacts" / a.persona / a.run_id
    rep = Report(a.persona, out)
    if a.persona == "author":
        persona_author(rep)
    elif a.persona == "reviewer":
        persona_reviewer(rep)
    elif a.persona == "security":
        persona_security(rep)
    elif a.persona == "integrator":
        persona_integrator(rep)
    else:
        persona_downstream(rep, a.furatena)
    return rep.finish(git_sha())


if __name__ == "__main__":
    sys.exit(main())

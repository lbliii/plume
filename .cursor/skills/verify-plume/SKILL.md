---
name: verify-plume
description: End-to-end verification of Plume (plume-pages, typed single-file pages with edit review) across five personas - page author, edit reviewer, security reviewer, framework integrator, and downstream consumer (Furatena ci-fast and plume-check). Use before merging changes to parsing, rendering, checking, routes, builds, assemble/review, escaping, snapshots, or the public API.
---

# Verify Plume

Project-local verification skill for Plume, organized by persona. Each persona has two layers:

1. **Deterministic pass/fail checks:** real plume CLI commands and Python API calls against this checkout's src/plume, the repo's own pytest suites, and Furatena's checks run against this checkout. All driven by one helper script.
2. **Advisory critique rubric:** what that persona would find confusing, slow, unsafe, or broken. Reported as commentary, never a silent merge blocker.

The personas come from the README and the code: page authors who render and check .plume files (cli.py, page.py, validate.py); reviewers who assemble drafts and review which files and routes an edit changes (edit.py, ownership.py); security reviewers of escaping and pathological inputs (tests/test_limits_fuzz.py); integrators who embed Page and analyze (plume.__all__, snapshot.py, chirp_plugin.py); and Furatena, which uses plume-pages in make plume-check.

The separate plugins/plume-verify plugin checks pages in other projects and is unrelated.

## Persona skills (nested)

- **Page author (render, check, typed data diagnostics, builds, routes):** [author/SKILL.md](author/SKILL.md)
- **Edit reviewer (assemble, review owners and views, staging):** [reviewer/SKILL.md](reviewer/SKILL.md)
- **Security reviewer (escaping, pathological inputs):** [security/SKILL.md](security/SKILL.md)
- **Framework integrator (Python API, analyze, threads with the GIL off, snapshots):** [integrator/SKILL.md](integrator/SKILL.md)
- **Downstream consumer (Furatena plume-check and ci-fast):** [downstream/SKILL.md](downstream/SKILL.md)

Feature map index: [features/README.md](features/README.md).

## Merge bar

- **BLOCKER (holds merge):** any deterministic check fails; render, check, or build output changes unexpectedly; review reports wrong owners or views, or modifies the project; staged edits are wrong; escaping regressions; threaded rendering differs; downstream (Furatena) failures caused by the change.
- **FOLLOW-UP (do not hold merge):** advisory critique findings, and failures already present on origin/master. Compare downstream failures with the same Furatena checks run against the published plume-pages before blaming the branch.

## Launch

- **Environment:** Python 3.14t. In a fresh worktree run uv sync --extra dev --extra stack-test --python 3.14t, then .venv/bin/python -m playwright install chromium for browser tests. The helper sets PYTHON_GIL=0 for every subprocess.
- **TypeScript:** snapshot and graph tests that need Node and a trusted TypeScript compiler skip unless PLUME_TYPESCRIPT points at typescript/lib/typescript.js. CI installs typescript@5.9.3. The helper uses /tmp/plumedp/parser/node_modules/typescript/lib/typescript.js when it exists.
- **No server:** persona checks start no server and use no port. plume serve is not part of the deterministic checks. Never touch port 8140 or processes you did not start.
- **Fixtures:** pages and journals are written or copied into temporary directories created by the helper; tracked files are never edited.

## Doctor

~~~sh
PYTHON_GIL=0 uv run --no-sync python -c "import sys, plume; print(plume.__file__, plume.__version__, sys._is_gil_enabled())"   # this checkout's src/plume, 0.4.x, False
.venv/bin/plume --version
git rev-parse --short HEAD
~~~

## Drive

~~~sh
make verify-personas                         # author, reviewer, security, integrator, downstream (plume contract suites only)
make verify-personas FURATENA=/Users/lbeezr/Developer/furatena
# or one persona:
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py author
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py reviewer
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py security
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py integrator
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py downstream --furatena <furatena checkout>
~~~

Exit code 0 means every deterministic check passed. Then apply the persona's critique rubric to the evidence.

## Evidence

- .verify-artifacts/<persona>/<run-id>/ (gitignored): report.md, report.json, command output, and pytest logs.
- Proof standards: drive the CLI and public Python API, capture inputs and resulting HTML or JSON, check side effects (sources unchanged, escaping, timings), and keep evidence after cleanup.

## Cleanup

- The helper removes its temporary fixture directories and downstream worktrees in finally blocks (git worktree remove --force on the temporary path only) and asserts they are gone. Evidence stays.
- Never kill by process name. Never modify the Furatena checkout.
- Never delete or modify the branch backup/2026-12-24-plume-elbysodic-checkpoints-wip; it is the only copy of prototype commits.

## Helpers

- scripts/verify/persona_checks.py - executable; --help lists personas and options. --run-id names the evidence directory; --out overrides it.

## Gotchas

- Plume's default branch is master, not main.
- uv sync creates an untracked uv.lock; Plume does not track a lockfile. Do not commit it.
- The @data section may appear only once per file; a second @data fails with BNG-104.
- Browser tests can be timing-sensitive; tests/test_wiring.py::test_browser_keys_and_flush_on_close failed on master pushes and passed on rerun (see docs/maintenance/BASELINE.md).

## Maintenance loop

Run /maintain-verification-skill periodically to keep the feature map aligned with new CLI commands, review fields, and downstream consumers.

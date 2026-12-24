---
name: verify-plume-downstream
description: Verify Plume from the downstream consumer persona - Plume review, roundtrip, and snapshot contracts, and Furatena's plume-check and ci-fast pytest run against this Plume checkout in a temporary worktree.
---

# Verify Plume - Downstream Consumer Persona

Furatena uses plume-pages (dev dependency plume-pages[browser]>=0.4.0,<0.5 on origin/main, 2026-12-24) through make plume-check, which ci-fast runs. Patitas, Chirp, Kida, and Rosettes do not depend on plume-pages.

## Deterministic check (pass/fail gate)

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py downstream --furatena /Users/lbeezr/Developer/furatena --run-id <run-id>
~~~

1. Plume review, roundtrip, and snapshot contract suites pass.
2. Create a detached temporary worktree of Furatena origin/main, run uv sync --group dev --python 3.14t, install this Plume checkout editable with uv pip install --no-deps -e, and confirm the environment imports plume from this checkout.
3. Run make plume-check, then the ci-fast pytest paths read from Furatena's Makefile with -m "not browser".
4. Remove the temporary worktree and assert it is gone.

Without --furatena, the downstream run is skipped and the report notes the skip.

Evidence: .verify-artifacts/downstream/<run-id>/.

## Advisory critique rubric (report only, not a gate)

- **Upgrade clarity:** does the changelog explain behavior changes for Furatena maintainers?
- **Template contracts:** do changes affect Furatena site templates checked by plume-check?
- **Pin ranges:** does the change require Furatena to move its plume-pages pin?

See [../features/downstream.md](../features/downstream.md).

---
name: verify-plume-reviewer
description: Verify Plume from the edit reviewer persona - assembling a journal into a draft, reviewing which owners and views an edit changes, and staging approved edits without touching the project.
---

# Verify Plume - Edit Reviewer Persona

A reviewer edits a draft and asks Plume which files own the change and which pages a reader will see differently.

## Deterministic check (pass/fail gate)

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py reviewer --run-id <run-id>
~~~

Checks: plume assemble collects a copy of the journal into one .plume-edit file; an unchanged draft reports no changed views; editing the entry text reports only /field and field/page.plume; renaming the shared masthead link reports / and /field with owner _components/masthead.plume (README example); approved owners and views stage the edit in a new directory; review leaves the journal sources unchanged; plume owners is available; the temporary directory is cleaned up; reviewer suites pass (fieldnotes, roundtrip, ownership, candidate, analysis).

Evidence: .verify-artifacts/reviewer/<run-id>/.

## Advisory critique rubric (report only, not a gate)

- **Report clarity:** do owners and views match what actually changed?
- **Partial approval:** can a reviewer decline a shared change and keep an entry edit?
- **Recovery:** does an untouched draft survive a round trip byte for byte?

See [../features/reviewer.md](../features/reviewer.md).

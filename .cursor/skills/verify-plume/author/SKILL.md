---
name: verify-plume-author
description: Verify Plume from the page author persona - rendering .plume files, plume check and typed-data diagnostics, example pages with components, and building the journal site.
---

# Verify Plume - Page Author Persona

A page author writes .plume files, renders them, runs plume check, and builds a small site.

## Deterministic check (pass/fail gate)

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py author --run-id <run-id>
~~~

Checks: plume imports from this checkout with the GIL off; plume render --document renders the README page; plume check accepts the valid page and rejects a quoted int with "expected int, got str"; examples/hello.plume renders with its components; plume build renders every journal route in a copy of site/fieldnotes and the pages include the shared masthead; plume routes lists the routes; build and routes leave the sources unchanged; the temporary directory is cleaned up; author-facing suites pass (check CLI, author checks, types, routes, fieldnotes, samples, diagnostics, components).

Evidence: .verify-artifacts/author/<run-id>/.

## Advisory critique rubric (report only, not a gate)

- **Diagnostics:** do check errors name the file, line, field, and fix?
- **Format clarity:** can an author tell which sections and typed data rules apply?
- **Rendered HTML:** is the document structure stable for themes?

See [../features/author.md](../features/author.md).

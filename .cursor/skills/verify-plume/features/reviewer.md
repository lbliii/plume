# Edit reviewer

A maintainer who reviews a draft and needs to know which files and pages an edit changes.

## Sub-features

- plume assemble and .plume-edit drafts.
- plume review owners and views.
- Staging approved edits with --out.
- Round trips and ownership.

## How to get to it (user POV)

The reviewer assembles the project, edits the draft, runs plume review, and stages approved changes in a new directory.

## Driving it with persona_checks.py

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py reviewer
~~~

Runs the README review workflow on a temporary copy of site/fieldnotes, then the reviewer pytest suites.

## Gotchas

- Review reports are JSON by default.

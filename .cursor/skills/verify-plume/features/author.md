# Page author

A writer or developer who writes .plume pages, checks them, and builds a site.

## Sub-features

- plume render and plume render --document.
- plume check and typed data diagnostics.
- Components, layouts, and routes.
- plume build for app folders.

## How to get to it (user POV)

The author saves a .plume file, runs plume render and plume check, and builds the app with plume build.

## Driving it with persona_checks.py

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py author
~~~

Runs CLI commands in a temporary directory, then the author-facing pytest suites.

## Gotchas

- examples/hello.plume renders a fragment without the document wrapper; --document renders a full document.

# Framework integrator

A host author who embeds Plume through its Python API and renders concurrently.

## Sub-features

- Page.load, Page.from_string, render_document.
- analyze and diagnostics.
- Snapshots and the Chirp plugin.
- Thread safety on free-threaded Python.

## How to get to it (user POV)

The integrator installs plume-pages, loads pages in the host process, and renders them per request.

## Driving it with persona_checks.py

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py integrator
~~~

Runs an API driver (Page, analyze, 8-thread rendering), then the integrator pytest suites.

## Gotchas

- Some snapshot tests skip without Node and PLUME_TYPESCRIPT.

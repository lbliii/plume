# Security reviewer

A reviewer who checks output safety for untrusted page data and resistance to pathological pages.

## Sub-features

- Escaping in text, attributes, scripts, and URLs.
- Loader trust.
- Pathological pages.

## How to get to it (user POV)

The reviewer renders pages with hostile values and inspects the HTML, then times pathological pages.

## Driving it with persona_checks.py

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py security
~~~

Renders hostile and pathological pages through the CLI, then the security pytest suites.

## Gotchas

- @data may appear only once per file.

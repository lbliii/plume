# Downstream consumer

A package that uses plume-pages, most importantly Furatena.

## Sub-features

- Plume review, roundtrip, and snapshot contracts.
- Furatena make plume-check and ci-fast.

## How to get to it (user POV)

A downstream maintainer upgrades plume-pages and runs their own checks; a Plume maintainer checks contracts before release.

## Driving it with persona_checks.py

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py downstream --furatena /Users/lbeezr/Developer/furatena
~~~

Runs Plume contract suites, then builds a temporary detached Furatena worktree, swaps in this Plume checkout, and runs plume-check and ci-fast pytest.

## Gotchas

- Furatena origin/main installs plume-pages 0.4.0 from PyPI; the editable install replaces it with --no-deps.
- Furatena's ci-fast list is read from its Makefile.

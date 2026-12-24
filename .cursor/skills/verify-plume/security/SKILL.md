---
name: verify-plume-security
description: Verify Plume from the security reviewer persona - escaping of titles, data values, text, and attributes in rendered HTML, and pathological pages that could make rendering slow.
---

# Verify Plume - Security Reviewer Persona

A security reviewer checks that untrusted values in pages cannot inject markup, and that crafted pages do not make rendering slow.

## Deterministic check (pass/fail gate)

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py security --run-id <run-id>
~~~

Checks: page title and data values containing script and image markup are escaped; a value interpolated into an href cannot break out of the attribute; five pathological pages (deeply nested elements, many expressions, long text, unclosed braces, many data fields) finish within 10 seconds with success or a diagnostic; the temporary directories are cleaned up; security suites pass (limits fuzz, fuzz, keep).

Evidence: .verify-artifacts/security/<run-id>/.

## Advisory critique rubric (report only, not a gate)

- **Context coverage:** are script, URL, and live-update contexts escaped as well as text and attributes?
- **Loader trust:** do changes keep --trust-loaders limited to trusted apps?
- **Performance cliffs:** do timings for pathological pages regress against earlier runs?

See [../features/security.md](../features/security.md).

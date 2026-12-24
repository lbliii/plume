---
name: verify-plume-integrator
description: Verify Plume from the framework integrator persona - the public Python API, analyze(), deterministic rendering, thread safety with the GIL off, and snapshot contracts.
---

# Verify Plume - Framework Integrator Persona

A framework integrator embeds Plume in a host such as Chirp or Furatena, loads pages through the Python API, and renders from several threads.

## Deterministic check (pass/fail gate)

~~~sh
PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py integrator --run-id <run-id>
~~~

Checks: plume imports from this checkout with the GIL off; Page.from_string renders a document; analyze() reports the page as ok; a quoted int is rejected by Page.from_string or analyze(); rendering is deterministic; 8 threads x 60 renders are consistent; integrator suites pass (snapshot, snapshot contracts, isolation, consistency, Chirp plugin, delivery).

Evidence: .verify-artifacts/integrator/<run-id>/.

## Advisory critique rubric (report only, not a gate)

- **API stability:** does the change touch names in plume.__all__?
- **Host contracts:** do snapshot and Chirp plugin contracts stay compatible?
- **Free-threading:** is new state per-page or guarded?

See [../features/integrator.md](../features/integrator.md).

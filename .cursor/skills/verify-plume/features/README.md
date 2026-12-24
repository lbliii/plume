# verify-plume feature map

Maintained verification source for Plume, organized by persona. Each persona has a deterministic pass/fail check (scripts/verify/persona_checks.py <persona>) and an advisory critique rubric that never blocks on its own.

## Isolation and safety

- Persona checks start no server and use no port. Never touch port 8140.
- Store proof artifacts in .verify-artifacts/<persona>/<run-id>/ (gitignored).
- Downstream runs use detached temporary worktrees; never modify the Furatena checkout.
- Never delete or modify backup/2026-12-24-plume-elbysodic-checkpoints-wip.

## Driving conventions

- Run with PYTHON_GIL=0 so free-threading behavior is exercised.
- Drive the plume CLI and the public Python API (plume.__all__).
- Temporary fixture directories are removed by the helper.

## Proof and skip reporting

- Record persona, commit SHA, command, and artifact path with every proof.
- Report skipped or unproven surfaces explicitly, including tests skipped without TypeScript.

## Feature entry contract

Each persona feature file starts with an H1 title and one-paragraph summary, followed by exactly four H2 sections: Sub-features, How to get to it (user POV), Driving it with persona_checks.py, Gotchas.

## Personas

- [Page author](./author.md) - render, check, builds, routes.
- [Edit reviewer](./reviewer.md) - assemble, review, staging.
- [Security reviewer](./security.md) - escaping, pathological inputs.
- [Framework integrator](./integrator.md) - Python API, snapshots, threads.
- [Downstream consumer](./downstream.md) - Furatena plume-check and ci-fast.

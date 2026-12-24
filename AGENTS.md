# Plume Agent Guide

Plume (plume-pages) builds web pages from typed single-file .plume sources and reviews which files and routes an edit changes. Start with [README.md](README.md) and [SPEC.md](SPEC.md).

- Setup: `uv sync --extra dev --extra stack-test --python 3.14t`. Tests: `PYTHON_GIL=0 uv run pytest`. The default branch is master.
- Principles: `docs/PRODUCT.md`, `docs/DESIGN.md`, `SECURITY.md`.
- Verify skill: `.cursor/skills/verify-plume/SKILL.md` (Codex symlink at `.agents/skills/verify-plume`); run `make verify-personas FURATENA=<furatena checkout>`.
- CI baseline: `docs/maintenance/BASELINE.md`.
- `uv sync` writes an untracked `uv.lock`; do not commit it.
- Never delete or modify `backup/2026-12-24-plume-elbysodic-checkpoints-wip`; it is the only copy of prototype commits.

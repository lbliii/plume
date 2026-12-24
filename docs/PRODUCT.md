# Plume Product Principles

What "good" means for Plume, so contributors and coding agents share the same bar. Grounded in README.md, docs/mission.md, SPEC.md, and the test suites.

## What Plume is

"Plume builds web pages with Python. It also shows you which pages an edit changes before you publish." (README.md). The PyPI package is plume-pages (0.4.0), described as "Typed single-file pages for Python, with reviews that show which files and rendered routes an edit changes." A .plume file holds a page's metadata, typed data, and layout, and Plume uses Kida to turn templates into HTML (README.md). The plume CLI renders, checks, builds, assembles, reviews, and traces pages, routes, and application graphs. docs/mission.md asks of a change: "Can the reviewer tell which files changed and which pages a reader will see differently?" Chirp serves live pages. Furatena uses plume-pages (dev dependency plume-pages[browser]>=0.4.0,<0.5 on origin/main, 2026-12-24) in its plume-check target, which ci-fast runs.

## Core priorities (in order)

1. **Correct rendered pages.** Rendering and builds produce the HTML the sources describe, and typed data errors are reported by plume check.
2. **Trustworthy edit review.** plume review reports the owning files and the views an edit changes, leaves the project untouched, and stages approved edits in a new directory (docs/mission.md).
3. **Safe output.** Values interpolated into text, attributes, and scripts are escaped.
4. **Round trips.** An untouched draft survives assemble and review byte for byte (docs/mission.md).
5. **Compatibility.** Plume supports Kida 0.14, 0.15, and 0.16.1 in CI (README.md, verify.yml).

## Merge bar

- **BLOCKER:** any deterministic check in .cursor/skills/verify-plume/SKILL.md fails; render, check, build, or review regressions; escaping regressions; round-trip failures; downstream (Furatena) failures caused by the change.
- **FOLLOW-UP:** advisory critique findings and issues already present on origin/master.

## Open product questions

- TODO(lawrence): Confirm acceptable time budgets for pathological pages before they gate merges.
- TODO(lawrence): Confirm which review report fields (owners, views, assets) are stable contracts for tooling.

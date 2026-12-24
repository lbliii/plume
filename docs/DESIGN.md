# Plume Design Principles

Plume is a page language, a CLI, and a Python library, so "design" means the .plume format, the rendered HTML, review reports, diagnostics, and the API integrators use. Grounded in README.md, SPEC.md, and docs/mission.md.

## Pages and data

- A .plume file starts with @plume 1; metadata such as title is TOML, typed data lives in @data, and markup lives in @layout (README.md example, SPEC.md).
- Typed data is checked: a quoted integer fails plume check with "error BNG-227: altitude: expected int, got str" (observed on 7ab79d43).
- Sites use route folders, shared layouts, and _components (site/fieldnotes).

## Output

- plume render --document writes a full HTML document with doctype, head, and title.
- Values in text and attributes are escaped (&lt;, &gt;, &amp;, &quot;); an attribute value cannot close its attribute (observed on 7ab79d43).

## Review

- plume assemble collects sources into one .plume-edit file; plume review reports owners and views as JSON.
- README example: renaming the masthead link reports owners ["_components/masthead.plume"] and views ["/", "/field"]; editing the entry reports only /field.
- plume review --out stages approved owners and views in a new directory and leaves the project untouched.

## API design

- The public Python API is plume.__all__: Page, analyze, PlumeDocument, diagnostics, and reports. Page.from_string() and Page.load() load pages; render_document() renders them.
- The CLI entry point is plume = plume.cli:main.

## Verification requirement

Run the persona checks in .cursor/skills/verify-plume/SKILL.md for changes to parsing, rendering, checking, routing, builds, review, escaping, or the public API.

## Open design questions

- TODO(lawrence): Confirm the intended HTML structure for rendered documents that downstream themes rely on.
- TODO(lawrence): Confirm whether diagnostic codes such as BNG-227 are stable for tooling.

---
title: CLI and diagnostics
description: Check pages in CI, inspect a route tree and trace a two-click journey.
weight: 90
---

Use `plume --help` for the installed commands. Run these examples from a Plume 0.3 checkout.

## Validate inputs

```sh
plume check --strict --json examples/hello.plume examples/routes/chat
```

The JSON object includes `version`, `ok`, `strict` and `results` in argument order. Each diagnostic includes its code, severity, path, line, message and a recovery hint when available. Branch on the code in automation.

The check exits with 0 on success and 1 on validation failure. Strict mode also fails on warnings and preserves their original severity.

| Code | Recovery |
| --- | --- |
| BNG-109 | Check the path, read permissions and UTF-8 encoding |
| BNG-422 | Add the missing local binding in the same template |
| BNG-520 | Supply a concrete sample for a dynamic route |
| BNG-525 | Edit the overlapping named block in its page |

## Trace a field change

```sh
plume graph examples/live/runs --focus Run.status --brief
plume graph examples/routes/store --focus 'field:page.plume#Product.price' --json
```

The first query locates the `Run.status` declaration, its read in the Kida `status` block, the file supplying initial data, the live topic and `GET /runs/{run_id}`. The terminal stream on that page stays out of the result. The second query selects only the shop index's local record. An unqualified `Product.price` includes both declarations.

Use `--brief` for a small JSON change summary with source anchors, reads, affected routes, bindings and unanswered questions. Use `--json` for graph nodes, directed edges and evidence. Omit both flags for text. Omit `--focus` to inspect the whole app.

A path loads Plume declarations and Kida syntax without importing application Python. To inspect an existing Chirp host, `plume graph --trust-host app.py:app --focus Note.body --brief` **executes that Python file**. Use this only with trusted code. For multiple mounts, select one with `--mount /prefix`.

A recognized Burrow watch adds its inferred columns, tenant and partition column names, and row update eligibility. The report never tests a viewer's permissions. Treat dynamic behavior and unknown effects as reasons to inspect the relevant host code. Always validate the edit.

## Trace a journey

```sh
plume describe examples/routes/dashboard --json
plume journeys examples/routes/dashboard --to /settings/team --max-clicks 2
plume journeys examples/routes/dashboard --html > journeys.html
```

The shortest path follows **Settings** and then **Team**. Lower the limit to one click to see the check fail. Open the HTML report offline to inspect each control.

Use `--sample` with a concrete URL for routes without enumerable data. Journey checks inspect rendered links. They do not submit forms or prove authorization, visibility or JavaScript behavior. Keep reports containing sensitive labels and URLs private.

## Find the next command

- [Assemble, review and stage an edit](/docs/review/)
- [Inspect owners, analyze delivery and build HTML](/docs/delivery/)
- [Serve a trusted application](/docs/hosting/)

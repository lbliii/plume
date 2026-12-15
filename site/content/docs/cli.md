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

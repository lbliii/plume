---
title: Delivery and builds
description: Trace the chart stylesheet, compare delivery estimates and export static files.
weight: 50
---

Already [built the two-route journal](/docs/routes/#build-and-open-the-site)? The full Field Notes example adds a chart on just one route. Start in the Plume checkout to see which styles can stay with the chart.

## Find the owner

```sh
plume owners site/fieldnotes --html > owners.html
plume owners site/fieldnotes --out suggested
plume analyze suggested --html > delivery.html
```

Open `owners.html`. The elevation selector belongs to the chart in `_components/elevation.plume`. Only `/field` calls it. The shared paper styles stay on both pages. The suggested folder holds a new manifest and editable sources. The original stays in place.

Look for ambiguous selectors and client-side class changes before accepting a suggestion. Script ownership requires an explicit `--include-scripts` review.

## Compare two builds

```sh
plume build suggested plain
plume build suggested optimized --optimize
python -m http.server 8000 --bind 127.0.0.1 --directory optimized
```

Open the local server at port 8000. Visit both pages directly and use the journal links. Check that the chart appears, the button works and the home page loads without the chart stylesheet. Stop the server with Ctrl+C.

## Measure delivery

```sh
plume analyze suggested --json > before.json
plume analyze suggested --compare before.json --json
```

Repeat the second command after an edit using the same toolchain. Build bytes count generated files. Encoded totals estimate compressed sizes. Use the browser network panel for real transfers and cache hits.

[Delivery budgets](https://github.com/lbliii/plume/blob/master/docs/analysis.md) explain how to enforce a limit. For server-side actions, use [Chirp hosting](/docs/hosting/).

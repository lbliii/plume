---
title: Plume documentation
description: Write a typed page, trace an edit across routes and ship a static site or a Chirp app.
---

One checked file for each page. One edit, and every affected page, before anything is written back.

Plume keeps a page’s data, layout and interactions in a single `.plume` file, and `plume check` tells you exactly what is wrong, with a line number. As you add pages, move repeated pieces into shared components. A review then shows which files and rendered routes a change to the page text touches, and stages a separate candidate for you to compare.

## Make your first edit

1. [Render a page](/docs/get-started/) and catch a type error.
2. [Create a route tree](/docs/routes/) with a shared masthead.
3. [Review two edits](/docs/review/) and stage only the changes you approve.

## Choose how the page runs

| Goal | Guide |
| --- | --- |
| Toggle an elevation profile in the browser | [Local interactions](/docs/interactions/) |
| Measure CSS and publish static HTML | [Delivery and builds](/docs/delivery/) |
| Process a form or package a desktop app | [Chirp hosting](/docs/hosting/) |
| Keep a feed current across reconnects | [Live updates](/docs/live/) |

## Look up a detail

Use the [page format](/docs/format/) for section order and data sources, or the [CLI reference](/docs/cli/) for diagnostics and journey checks. The [gallery](https://lbliii.github.io/plume/gallery.html) pairs rendered examples with source files.

## Motion, loaders and islands

Try [Motion, Python loaders and islands](/docs/preview/) in the 0.3 checkout.

## Case study

[What survives an app rewrite?](/docs/pressroom/) follows a print queue from its original implementation through three independent rebuilds. See which claims in the manual still held up.

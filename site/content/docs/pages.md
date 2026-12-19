---
title: Pages
description: Declare what a page reads and shows, check it, and render HTML.
weight: 5
---

A page is one `.plume` file. Its header names the page, `@data` declares the values its layout can read, and `@layout` renders HTML with Kida. A file can declare interactions too, but a plain heading or link does not need a browser runtime or a Python server.

## Render one page

[Write and render a Field log](/docs/get-started/) with the installed package. Then give the integer field a string and run the check again. This shows what the checker catches before you render.

## Look up a page rule

- [Page format](/docs/format/): section order, data sources, and named blocks.
- [Checks and diagnostics](/docs/cli/#validate-inputs): strict mode, JSON reports, exit status, and recovery hints.

A structural check does not prove that a browser action or a hosted form works. See [Running pages](/docs/running/) when you add behavior. When more than one page needs the same layout, go to [Sites and routes](/docs/sites/).

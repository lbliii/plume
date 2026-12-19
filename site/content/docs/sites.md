---
title: Sites and routes
description: Give pages URLs and share components, layouts, and data without duplicating them.
weight: 15
---

A route tree gives each page a URL. Layouts wrap the routes below them, and components let several pages use the same source. In Field notes, `page.plume` serves the index, `field/page.plume` serves the entry, and one masthead appears on both.

## Build or migrate a site

- [Build the two-route journal](/docs/routes/). Start with the checked Field log, share a masthead, review an edit, and open the static build.
- [Map a large Plume page before splitting it](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md). A split can be folded back; migrating named views to real URLs is a separate operation.
- [See the Gilded migration](https://lbliii.github.io/plume/how.html#case) for a worked example with a reviewed route policy and adapter. It is not a converter for arbitrary projects.

## Inspect the result

Use [route journeys](/docs/cli/#trace-a-journey) to see whether a concrete URL can be reached through rendered links. This does not exercise forms, client-side behavior, or authorization. To see what happens when a shared component changes, go to [Reviewing changes](/docs/review/).

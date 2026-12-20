---
title: Sites and routes
description: Decide where a page, shared layout or component belongs in a site with more than one URL.
weight: 15
---

A field journal has two kinds of titles. The title of an entry belongs on one page. The name of the journal appears above every entry. If you put both in the same file, renaming the journal eventually means editing every page.

In [Field notes](https://lbliii.github.io/plume/fieldnotes.zip), the files tell you how far a change can reach.

```text
page.plume                   Home page at /
field/page.plume             Journal entry at /field
_layout.plume                Wrapper around both pages
_components/masthead.plume   Navigation called by the wrapper
```

A layout wraps the routes below its folder. A component appears wherever a template calls it. Moving the masthead into a component gives you one place to edit the journal name. Calling it in the root layout puts that name on both pages.

## Build or migrate a site

[Build the two-route journal](/docs/routes/) if you have a single entry and want to add the rest of the site.

If you already have a large prototype, [map its views and components](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md) before moving anything. You can split a page into pieces and fold it back together while keeping its existing navigation. Giving each view a URL also requires decisions about paths and links. The [Gilded migration](https://lbliii.github.io/plume/how.html#case) shows the route choices and custom adapter for one real example.

## Inspect the result

A route can exist even if no link leads to it. [Trace a journey](/docs/cli/#trace-a-journey) to see whether a reader can reach a particular URL through rendered links. For the reverse question, “Where will this change appear?”, [review an edit](/docs/review/) to the masthead.

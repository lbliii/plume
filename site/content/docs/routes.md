---
title: Routes and components
description: Share a masthead across two pages and inspect the URLs a folder produces.
weight: 20
---

In a route tree each `page.plume` gets its URL from its folder. A layout wraps the pages below it. Components hold reusable markup.

## Explore Field notes

Run the following from a [Plume checkout](https://github.com/lbliii/plume). The example is included in the repository. Use `uv run plume` in place of `plume` if you have not activated the environment.

```text
site/fieldnotes/
  _components/
    masthead.plume
    elevation.plume
  _layout.plume
  page.plume
  field/
    page.plume
```

```sh
plume check site/fieldnotes
plume routes site/fieldnotes
```

The root page serves `/`. The journal entry lives at `/field`. Both use the same `_layout.plume`.

```text
@plume 1
title = "Field notes"

@layout
{{ masthead() }}
{% block content %}{% end %}
```

Plume exposes definitions in `_components/` to the layout. The page fills the content block. The entry calls `{{ elevation(altitude=altitude) }}`, so its chart appears only on the field page.

## Add a route parameter

In the [store example](https://github.com/lbliii/plume/tree/master/examples/routes/store), `products/{id}/page.plume` accepts a product ID. The page declares `id` as an input and uses `pick = "id"` to select the matching record from a JSON collection.

```sh
plume routes examples/routes/store
plume check examples/routes/store
plume journeys examples/routes/store --to /products/glass-tumbler
```

The route list shows the pattern. The journey follows a real link to `/products/glass-tumbler`. If a route has no enumerable values, supply a concrete URL to [journeys](/docs/cli/) before relying on the route report.

Next, [change the shared masthead](/docs/review/) and compare the result with an edit to the entry.

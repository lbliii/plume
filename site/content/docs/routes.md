---
title: Routes and components
description: Turn the Field log into a two-page static site and review a shared edit before you build it.
weight: 20
---

You'll turn the checked [Field log](/docs/get-started/) into a small version of Field Notes. The journal home will live at `/` and the field entry at `/field`. One masthead will appear on both. You'll change that masthead, see which routes the edit affects, and build the reviewed version.

## Explore Field notes

Start in the directory containing the corrected `ridge.plume` you made in [Render a page](/docs/get-started/), with Plume available on your PATH. Use fresh directory names for this exercise. The [full Field Notes example](https://lbliii.github.io/plume/fieldnotes.zip) adds styling, a chart, and a browser interaction; none are needed here.

### Give the entry a URL

```sh
mkdir -p journal/field journal/_components
cp ridge.plume journal/field/page.plume
plume check --strict journal/field/page.plume
```

A file named `ridge.plume` can render on its own. In a route tree, Plume looks for `page.plume`. Its containing folder determines the URL, so the same Field log is now the `/field` page when you build `journal`.

Save this as `journal/page.plume`. It supplies the home page and links to the entry.

```text
@plume 1
title = "Ridge journal"

@layout
<main data-page="home">
  <small>Andes &nbsp; / &nbsp; 01</small>
  <h1>Above the clouds.</h1>
  <p>A notebook from the eastern slopes. Follow the trail from the tree line to the ridge.</p>
  <a href="/field">Read the entry →</a>
</main>
```

### Share one masthead

Save the navigation as `journal/_components/masthead.plume`. Plume makes components in `_components/` available to layouts.

```text
@plume 1
title = "Masthead"

@layout
{% def masthead() %}<header><a href="/">Ridge journal</a><a href="/field">Field log ↗</a></header>{% end %}
```

Save this wrapper as `journal/_layout.plume`. Putting it at the root makes it wrap both routes. Each page supplies its own content to the layout's `content` block.

```text
@plume 1
title = "Field notes"

@layout
{{ masthead() }}
{% block content %}{% end %}
```

```sh
plume check --strict journal
plume routes journal
plume journeys journal --from / --to /field --max-clicks 1
```

The route list shows `/` and `/field`. The journey checks that a rendered link reaches the entry in one click; it does not run browser interactions.

### Review before you build

```sh
plume assemble journal masthead.plume-edit
```

In `masthead.plume-edit`, replace `>Ridge journal<` with `>Trail journal<`. Leave the title and source markers alone.

```sh
plume review journal masthead.plume-edit
```

The report names one source owner, `_components/masthead.plume`, and two affected views, `/` and `/field`. Both pages render the changed component. The preview does not change either source page.

If that matches what you intended, approve that owner and both views. Stage the result in a fresh directory, then check the candidate:

```sh
plume review journal masthead.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out reviewed
plume check --strict reviewed
```

The original journal still says **Ridge journal**. See [Reviewing changes](/docs/review/#approve-the-affected-routes) for what happens if you approve only one route.

### Build and open the site

Build from `reviewed`, not from the original journal. Serve only the output folder so the preview does not expose your draft or source files.

```sh
plume build reviewed public
python -m http.server 8000 --bind 127.0.0.1 --directory public
```

Open `http://127.0.0.1:8000/` and follow **Read the entry**. The home page shows **Above the clouds.** The entry shows **Field log** and **Elevation 3240 m**. Both show **Trail journal**. Open `/field/` directly too: the build wrote `public/index.html` and `public/field/index.html`. Stop the preview server with Ctrl+C.

You now have static HTML that a file server can serve at the root of a site. No Python app is running behind it. For the full Field Notes example, [follow the chart stylesheet through a build](/docs/delivery/). For requests that write data or check access, see [Running pages](/docs/running/).

## Add a route parameter

In the [store example](https://github.com/lbliii/plume/tree/master/examples/routes/store), `products/{id}/page.plume` accepts a product ID. The page declares `id` as an input and uses `pick = "id"` to select the matching record from a JSON collection.

```sh
plume routes examples/routes/store
plume check examples/routes/store
plume journeys examples/routes/store --to /products/glass-tumbler
```

The route list shows the pattern. The journey follows a real link to `/products/glass-tumbler`. If a route has no enumerable values, supply a concrete URL to [journeys](/docs/cli/) before relying on the route report.

To compare a shared edit with an edit to just one entry, [review two edits in the full Field Notes example](/docs/review/).

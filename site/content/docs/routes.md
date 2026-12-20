---
title: Routes and components
description: Give your entry a URL and put the same two links at the top of both pages.
weight: 20
---

Your journal needs a home page. A reader needs a way to get from there to the entry and back. You’ll write the links once and use them on both pages.

## Explore Field notes

Start in the folder where you [made the field log](/docs/get-started/). Keep `ridge.plume` handy. If you want to see a working site before building one, [open the journal](https://lbliii.github.io/plume/gallery.html#fieldnotes).

### Give the entry a URL

```sh
mkdir -p journal/field journal/_components
cp ridge.plume journal/field/page.plume
plume check --strict journal/field/page.plume
```

When Plume builds a site, it looks for files named `page.plume`. The folder supplies the address. Your entry now lives at `/field`.

Save the home page as `journal/page.plume`. It lives at `/`. Look for the link to `/field`.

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

A masthead is the header at the top of a site. Save these two links in `journal/_components/masthead.plume`.

```text
@plume 1
title = "Masthead"

@layout
{% def masthead() %}<header><a href="/">Ridge journal</a><a href="/field">Field log ↗</a></header>{% end %}
```

Now save the layout as `journal/_layout.plume`. It calls `masthead()` to put the links above each page. The `content` block is where the page itself goes.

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

The second command lists your two routes, `/` and `/field`. The last command answers a different question. Can a reader reach the entry in one click from home?

### Review before you build

Change the link back home to “Trail journal”. Keep “Ridge journal” in the browser tab. A draft lets you see where the edit will appear before you save a copy.

```sh
plume assemble journal masthead.plume-edit
```

Open `masthead.plume-edit`. Replace `>Ridge journal<` with `>Trail journal<`. The angle brackets pick out the link text. Leave the markers around each file alone and save the draft.

```sh
plume review journal masthead.plume-edit
```

One file changed, `_components/masthead.plume`. Both pages use it. To accept the change, name that file and both pages. Use a fresh folder called `reviewed` for the copy.

```sh
plume review journal masthead.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out reviewed
plume check --strict reviewed
```

Compare the two masthead files. The original still says **Ridge journal**. The copy says **Trail journal**. If you expected only one page to change, see [what happens when you approve only one route](/docs/review/#approve-the-affected-routes).

### Build and open the site

Build from `reviewed` to include the new link. Use a fresh `public` folder. Only the contents of that folder will be visible through the local server.

```sh
plume build reviewed public
python -m http.server 8000 --bind 127.0.0.1 --directory public
```

Open `http://127.0.0.1:8000/` and follow **Read the entry**. Look for **Elevation 3240 m**. Use **Trail journal** to go home. Now open `http://127.0.0.1:8000/field/` directly, as a reader with a bookmark would. Stop the server with Ctrl+C.

You can serve the contents of `public` at the root of a static site. The two pages are `public/index.html` and `public/field/index.html`. In the full example, the entry also has a chart. [Follow the chart stylesheet through a build](/docs/delivery/) to see which files each page needs.

## Add a route parameter

If you have hundreds of products, you can use one file for all the product pages. In the [store example](https://github.com/lbliii/plume/tree/master/examples/routes/store), the folder `products/{id}/` supplies an `id`. The page uses `pick = "id"` to find the matching record.

Run these commands from a Plume checkout.

```sh
plume routes examples/routes/store
plume check examples/routes/store
plume journeys examples/routes/store --to /products/glass-tumbler
```

Compare the pattern in the route list with the address of the glass tumbler. Plume can follow the link because the data includes that product. If Plume can’t list the possible values, [supply a sample URL](/docs/cli/#trace-a-journey).

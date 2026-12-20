---
title: Routes and components
description: Give the Field log a URL, share a masthead with the home page and publish a reviewed copy of the journal.
weight: 20
---

When you [rendered the field log](/docs/get-started/), you opened a file named `ridge.html`. A reader coming to the journal needs a way to find that entry. In this exercise you’ll give it the URL `/field`, link to it from `/` and add navigation that appears on both pages.

## Explore Field notes

Start in the directory where you saved `ridge.plume`. Check that you’ve removed the quotes around `3240`. You’ll create three directories as you work. Keep them separate so you can compare your changes later.

| Directory | What goes in it |
| --- | --- |
| `journal/` | Your original source files |
| `reviewed/` | A copy of the sources with the edit you approve |
| `public/` | The HTML and assets you’ll serve to readers |

Use new directory names for the exercise. If you want to see where the project is heading, the [full Field notes download](https://lbliii.github.io/plume/fieldnotes.zip) also includes a chart and a button that shows the elevation profile.

### Give the entry a URL

```sh
mkdir -p journal/field journal/_components
cp ridge.plume journal/field/page.plume
plume check --strict journal/field/page.plume
```

Plume looks for files named `page.plume` when it reads a directory as a site. The folders between the site root and each page supply the URL. Here, `field/page.plume` becomes `/field`. The copy still works on its own, as the check above demonstrates.

Save the home page as `journal/page.plume`. Its link uses the entry’s URL, so moving the source tree to another directory later won’t break the link.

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

The home page needs a link to the entry. The entry also needs a way back. Put both links in a component called `masthead` and save it as `journal/_components/masthead.plume`.

```text
@plume 1
title = "Masthead"

@layout
{% def masthead() %}<header><a href="/">Ridge journal</a><a href="/field">Field log ↗</a></header>{% end %}
```

Components in `_components/` are available to the layout. To put the navigation on both pages, call `masthead()` in `journal/_layout.plume`. The `content` block marks the spot where each page’s own layout will appear.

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

You should see two routes, `/` and `/field`. The last command looks for a link from home to the entry and allows one click. If the route exists but the journey fails, check the rendered link’s `href`. A route list alone won’t tell you that a reader can get there.

### Review before you build

Suppose you’ve decided to rename the journal. You want to change the label in the navigation and leave the home page title alone. Assemble the sources into an editable draft.

```sh
plume assemble journal masthead.plume-edit
```

Open `masthead.plume-edit`. Search for `>Ridge journal<` including the angle brackets. Replace it with `>Trail journal<` and save the draft. The brackets help you find the visible link text. Leave the source markers and the title in the header intact.

```sh
plume review journal masthead.plume-edit
```

Review reports one owner, `_components/masthead.plume`, and two views, `/` and `/field`. That’s the expected result. You edited one component and the root layout calls it on both pages.

The next command gives Plume permission to write that particular change to `reviewed/`. It names both views because both pages will look different to readers.

```sh
plume review journal masthead.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out reviewed
plume check --strict reviewed
```

Open the masthead file under each directory. The original still says **Ridge journal**. The reviewed copy says **Trail journal**. Try [approving only one route](/docs/review/#approve-the-affected-routes) to see how Plume handles a difference you weren’t expecting.

### Build and open the site

Build from `reviewed/` so the new name appears in the output. Point the server at `public/` to keep the draft and both sets of sources out of the preview.

```sh
plume build reviewed public
python -m http.server 8000 --bind 127.0.0.1 --directory public
```

Open `http://127.0.0.1:8000/` and follow **Read the entry**. Check the two pages against the files on disk.

| File | Heading | What else to look for |
| --- | --- | --- |
| `public/index.html` | Above the clouds. | The link to the entry |
| `public/field/index.html` | Field log | Elevation 3240 m |

Both pages should say **Trail journal** in the navigation. Open `http://127.0.0.1:8000/field/` in a new tab to check that a reader can bookmark the entry. Stop the preview with Ctrl+C.

You can now serve the contents of `public/` at the root of a static site. To see how a larger build handles a chart that appears on only one page, [follow the chart stylesheet through a build](/docs/delivery/).

## Add a route parameter

A journal with a single entry needs just one folder. In a shop with hundreds of products, you can use one file for all the product pages. In the [store example](https://github.com/lbliii/plume/tree/master/examples/routes/store), the folder `products/{id}/` supplies an `id` input. The page uses `pick = "id"` to find the record with that ID.

Run these commands from a Plume checkout.

```sh
plume routes examples/routes/store
plume check examples/routes/store
plume journeys examples/routes/store --to /products/glass-tumbler
```

Compare the pattern in the route list with the actual URL in the journey. Plume can follow the link to the glass tumbler because that record is present. When Plume can’t enumerate the values for a route, [supply a sample URL](/docs/cli/#trace-a-journey).

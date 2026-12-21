---
title: "Render a page with Plume and Python"
description: "Create a field log in a single .plume file, open the HTML in a browser and catch a data type error before publishing."
weight: 10
nav_title: "Render a page"
---

You’ll make a journal entry that displays **Elevation 3240 m**. Start in an empty folder with Python 3.14 or later. In a virtual environment, install Plume.

```sh
python -m pip install plume-pages
```

## Write a field log

Save this as `ridge.plume`.

```text
@plume 1
title = "Field log"

@data
[altitude]
type = "int"
value = 3240

@layout
<main>
  <h1>{{ page.title }}</h1>
  <p>Elevation {{ altitude }} m</p>
</main>
```

## Check and render the entry

```sh
plume render --document ridge.plume > ridge.html
```

Open `ridge.html` in a browser. You’ll see **Field log** above the elevation. The file contains the whole page, so you don’t need a server.

Look back at `ridge.plume`. The number comes from `@data`. The unit comes from `@layout`. Change the number, run the command again and reload the page. The unit stays put.

## Catch a mistake

Set `value = "3240"` in the source. The digits look right. Why would a chart have trouble plotting them?

```sh
plume check --strict ridge.plume
```

The error points to `altitude`. The quotes make the value text. You asked for an integer with `type = "int"`. Remove the quotes and run the check again.

**Next, [give the entry a URL](/docs/routes/).** You’ll reuse `ridge.plume`. If you’d like to see the finished journal first, [review two edits in Field notes](/docs/review/).

## Render from Python

If you already have a Python program, you can use the same file. Run this in the directory that contains `ridge.plume`.

```python
from plume import Page

page = Page.load("ridge.plume")
print(page.render())
```

`render()` returns just the part inside your layout.

```html
<main>
  <h1>Field log</h1>
  <p>Elevation 3240 m</p>
</main>
```

Use `page.render_document()` for a complete HTML document. The [page format](/docs/format/) explains the other sections you can add as your page grows.

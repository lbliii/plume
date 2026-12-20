---
title: Render a page
description: Write a field journal entry, open it in a browser and find a type error before it reaches the page.
weight: 10
---

You’ve recorded an elevation of 3,240 metres. You want the page to display the reading with its unit, and you want to know if someone later supplies text where you expect a number.

Use Python 3.14 or later. In an activated virtual environment, install Plume and check which version you have.

```sh
python -m pip install plume-pages
plume --version
```

## Write a field log

Save this file as `ridge.plume` in an empty working directory. You’ll use it again when you add a home page.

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

The first line identifies the file format. The header gives the entry a title. In `@data`, the name in brackets introduces a field. Its `type` tells Plume what to accept, and `value` supplies this entry’s reading. Everything below `@layout` in this example is a Kida template.

## Check and render the entry

Run these commands from the directory containing `ridge.plume`.

```sh
plume check --strict ridge.plume
plume render ridge.plume
plume render --document ridge.plume > ridge.html
```

The first command checks the page. The second prints the part you wrote in the layout, with both expressions filled in.

```html
<main>
  <h1>Field log</h1>
  <p>Elevation 3240 m</p>
</main>
```

The last command wraps that fragment in a complete HTML document and saves it as `ridge.html`. Open the file in your browser. You can read the entry without starting a server.

## Catch a mistake

In `ridge.plume`, change `value = 3240` to `value = "3240"`. Both would look like four digits on a page. Run `plume check --strict ridge.plume` again and read the error next to the field name. The quotes made the value a string, so it no longer satisfies `type = "int"`.

Remove the quotes and repeat the check. If the browser still shows an older version after an edit, rerun the document command and reload the file. The HTML you opened is a saved copy.

## Render from Python

If you already have a Python program, load the same file from the same working directory.

```python
from plume import Page

page = Page.load("ridge.plume")
print(page.render())
```

`page.render()` returns the HTML fragment. You can pass it to the part of your program that builds the surrounding document.

To keep working with this file, [build the two-route journal](/docs/routes/). To try editing an existing project instead, [review two edits in Field notes](/docs/review/).

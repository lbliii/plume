---
title: Render a page
description: Turn a typed Plume file into HTML and check a deliberate type error.
weight: 10
---

Use Python 3.14 or later. In an activated virtual environment, install the published package. You do not need a source checkout to make this page.

```sh
python -m pip install plume-pages
plume --version
```

## Write a field log

Save this as `ridge.plume`. The header sets the title, the data section declares an integer and the layout reads both values.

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

```sh
plume check --strict ridge.plume
plume render ridge.plume
plume render --document ridge.plume > ridge.html
```

Open `ridge.html`. Look for **Field log** and **Elevation 3240 m**. The plain render command prints just the layout. The document option adds the HTML shell.

## Catch a mistake

Change `3240` to `"3240"` and run the check again. The quotes create a string. The type declaration still requires an integer, so the check exits with an error. Remove the quotes and verify the page again.

## Render from Python

```python
from plume import Page

page = Page.load("ridge.plume")
print(page.render())
```

Next, [review two edits in Field notes](/docs/review/) to see how the same idea works across a shared layout. To turn the page you just made into a site, [build the two-route journal](/docs/routes/).

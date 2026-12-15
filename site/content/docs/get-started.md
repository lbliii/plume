---
title: Render a page
description: Turn a typed Plume file into HTML and check a deliberate type error.
weight: 10
---

Use Python 3.14 or later. From a [Plume checkout](https://github.com/lbliii/plume), install the local 0.3 package in a virtual environment. This also gives you the examples used throughout the guide.

```sh
python -m pip install .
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

Next, [share a layout between routes](/docs/routes/) or [add a button](/docs/interactions/).

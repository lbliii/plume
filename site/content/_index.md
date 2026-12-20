---
title: Plume | Build Python pages and review edits by route
description: Render a typed page with Python and follow an edit from its source file to the pages your readers see.
layout: home
---

With Python 3.14 or later, install the package in your project’s virtual environment.

```bash
pip install plume-pages
```

Save a page as `welcome.plume`. Its title is available to the layout as `page.title`.

```text
@plume 1
title = "Welcome"
route = "/"

@layout
<main><h1>{{ page.title }}</h1></main>
```

Run `plume check --strict welcome.plume`, then `plume render welcome.plume`. Look for `<h1>Welcome</h1>` in the terminal. Try changing the title and rendering again. You can do this part entirely on your own machine.

## Continue

- [Render a field journal entry](/docs/get-started/) and catch a mistake that would be invisible in the HTML.
- [Review two edits](/docs/review/) to see why changing one link can affect an entire site.
- [Look up the page format](/docs/format/) or [find a guide for your project](/docs/#use-cases).
- [Follow a page through the Python implementation](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md).

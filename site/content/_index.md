---
title: Plume | Build Python pages and review edits by route
description: Build a typed page, then see which files and routes an edit changes before staging.
layout: home
---

**Python 3.14+**

```bash
pip install plume-pages
```

Save the following as `welcome.plume`.

```text
@plume 1
title = "Welcome"
route = "/"

@layout
<main><h1>{{ page.title }}</h1></main>
```

Run `plume check --strict welcome.plume` and then `plume render welcome.plume`.
The output contains a Welcome heading. A standalone file needs no server.

## Continue

- [Render a page](/docs/get-started/)
- [Read the format](/docs/format/)
- [Review two edits](/docs/review/)
- [Find your use case](/docs/#use-cases)
- [How Plume works](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md)

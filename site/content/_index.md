---
title: Plume | Single-file pages
description: Keep the data, layout and interactions together. Validate the file before connecting a handler or starting a server.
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
- [Browse the documentation](/docs/)
- [How Plume works](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md)

---
title: Check and render a page
description: Install Plume and turn one file into HTML without a web application.
weight: 10
---

Install the released reader on Python 3.14 or later.

```sh
pip install plume-pages==0.1.0
```

Save the following file as `welcome.plume`.

```text
@plume 1
title = "Welcome"
route = "/"

@layout
<main><h1>{{ page.title }}</h1></main>
```

```sh
plume check --json --strict welcome.plume
plume render welcome.plume
```

Look for a successful JSON check and a heading containing **Welcome**. Rename
the input to a missing file to see diagnostic `BNG-109` and a failing exit status.

## What runs

Standalone pages support validation and rendering. Route trees are a draft
integration. Forms and live updates need a trusted Chirp host. The host owns
authorization, handlers and storage. The reader warns about `set` and `toggle`
because these effects do not run yet.

Read the [format specification](https://github.com/lbliii/plume/blob/master/SPEC.md)
before adding interactions.

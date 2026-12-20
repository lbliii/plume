---
title: Chirp hosting
description: Serve a store locally, follow a submission into a Python handler and decide what belongs in a desktop bundle.
weight: 60
---

When a reader follows a product link, the browser can display HTML you built yesterday. When they add the product to a cart, your application needs to know whose cart it is. Chirp gives your Plume pages a Python host for that work.

## Serve a route tree

Use Python 3.14 or later and a trusted [Plume checkout](https://github.com/lbliii/plume). Run these commands from its root. Serving a directory can execute application code from it.

```sh
uv sync --extra stack-test
uv run --extra stack-test plume serve examples/routes/store
```

Open `http://127.0.0.1:8000/`. Follow a product link and then open the cart. Watch the shared layout as you move between pages. With partial navigation the host can replace the changing content while the shared layout stays mounted. Stop the server with Ctrl+C before you start the next example.

## Connect a form

The [example application](https://github.com/lbliii/plume/tree/master/tests/form_app) has several handlers in `actions.py`. Start it and submit a message containing only spaces. You’ll see “Write something first”. Now send a short message. The handler trims the input and adds the message to a list in memory. Restarting the process clears that list.

```sh
uv run --extra stack-test plume serve tests/form_app
```

For a smaller example, follow the reply form in the same project. Its `post` interaction supplies the address and names the block to replace. Here’s the corresponding Python handler with its registration.

```python
from plume.actions import Actions, Render

actions = Actions()

@actions.post("/c/{thread}/send")
def reply(form, ctx):
    return Render(sent=form.get("text", ""))
```

The URL identifies the thread. The form supplies the field named `text`. The handler gives the template a value called `sent` to display in its response. This particular handler echoes the reply. If you need to keep replies, add a database write after checking that the current user may post to this thread and that the submission is valid.

For state-changing forms, enable CSRF protection. When constructing `route_app` directly, pass `csrf=True` and a stable, private `secret_key` shared by the workers. Keep that key outside the pages directory.

## Package a desktop app

A desktop build needs the templates and data files you had on disk during development. Start with a mount that bundles the managed assets.

```python
from plume.chirp_plugin import route_app

app = route_app("examples/routes/store", managed_assets="bundle")
```

The loader in the development checkout tells Perch which folder is mounted. Use a Chirp version that collects loader resources. Review the entire folder for files you intend to distribute. A useful offline check is to open a product detail page in the installed app. That one visit exercises the route, the layout and the product JSON.

If a change made by one person should appear on someone else’s open page, [connect a live subscription](/docs/live/).

---
title: Chirp hosting
description: Serve a route tree, connect a form to a Python handler and prepare a desktop bundle.
weight: 60
---

A trusted Python host can process forms and serve partial navigation. Install the test stack from the repository to run the examples.

```sh
uv sync --extra stack-test
uv run --extra stack-test plume serve examples/routes/store
```

Open the local server at port 8000. Follow a product, then open the cart. The common layout stays mounted during partial navigation. Stop the server with Ctrl+C.

## Connect a form

Try the [form example](https://github.com/lbliii/plume/tree/master/tests/form_app) in a local checkout.

```sh
uv run --extra stack-test plume serve tests/form_app
```

The server loads `actions.py` from the trusted application folder. A `post` interaction names the handler path and the block to replace. The handler returns named inputs for that block. For example, this handler echoes a reply without saving it.

```python
from plume.actions import Actions, Render

actions = Actions()

@actions.post("/c/{thread}/send")
def reply(form, ctx):
    return Render(sent=form.get("text", ""))
```

Check access in the host, validate submissions and enable CSRF protection for state-changing forms. When configuring `route_app` directly, use `csrf=True` and pass a stable private `secret_key` shared by the workers. Keep secrets outside the pages directory.

## Package a desktop app

```python
from plume.chirp_plugin import route_app

app = route_app("examples/routes/store", managed_assets="bundle")
```

In the current source tree, the loader identifies the mounted folder for Perch. Use a Chirp version with loader resource collection. Keep only distributable files under that folder. Check the packaged app offline, including a detail page that reads JSON.

Use [live updates](/docs/live/) when a server event needs to reach an open page.

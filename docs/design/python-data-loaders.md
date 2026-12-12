# Python data loaders

Status: draft for Lawrence's review, built on branch `plume/python-data-loaders`. Desktop blocker 1 of 7 (the top one) for turning the Sunwell V2 prototype into a working Chirp desktop app.

## Why

Plume pages read data from three places today: a literal in the file (`value`), a JSON file next to the page (`file`), or a value the host passes in (`input = true`). The shared data folder branch adds a fourth, `_data/`, which is also a snapshot frozen at load. None of these can ask Python for a live value: run status, a transcript, the list of projects in a database. A route tree served by `route_app` has no hand-written handler where a host could pass inputs, so in practice every page of a route tree only shows frozen JSON.

This gap adds the **read side**: a page names a Python loader, and the route tree calls it on every GET render.

| Concern | Owner |
|---|---|
| Reading values for a GET render | **this gap (loaders)** |
| Writes (POST handlers) | form submissions (`Actions` registry, `actions.py`) |
| Pushing updates to an open page | live data subscriptions (re-runs loaders, see below) |
| Reference data frozen at start | shared data folder (`_data/`) |
| Which block can refresh on its own | partial refresh regions |

## Interface

### In the .plume file

A new source key, `load`, sits beside `value`, `file`, `input` (and `shared` once that branch lands). An entry still has exactly one source (BNG-208).

    [types.Run]
    id = "str"
    title = "str"
    status = "str"

    [run]                 # the {run} route parameter, an ordinary input
    type = "str"
    input = true

    [detail]
    type = "Run"
    load = "run"          # a loader the app registers under this name
    args = ["run"]        # inputs of this file, passed as keyword arguments

* `load` is a loader name: lower_snake_case words, optionally joined by dots (`runs`, `chat.messages`).
* `args` is optional and lists **inputs of the same file**. Their values are whatever already fills that input: a route parameter, a default, and once the shared-data branch lands, a typed query input (`query = true`). Loaders get no new way to read the URL; they reuse the typed inputs, so a bad query value is still a 400 before any loader runs.
* An input used only as a loader arg counts as used (no BNG-313 warning).
* The declared `type` is the contract. The loader's return value is checked against it on every render.
* A `load` entry cannot be page state (BNG-224), cannot be passed in by a host (`PlumeInputError`), and takes no `pick` or `default`.

### In Python

    # loaders.py at the app root
    from plume.diagnostics import PlumeNotFound
    from plume.loaders import Loaders

    loaders = Loaders()
    services = RunStore()          # optional: handed to every loader as ctx.services

    @loaders.get("run")
    def run(run: str, ctx):        # sync or async; ctx is optional
        found = ctx.services.get(run)
        if found is None:
            raise PlumeNotFound(run)   # the route answers 404
        return found               # dataclasses and tuples are converted to dicts and lists

    @loaders.get("summary")
    async def summary(ctx): ...

    @loaders.keys("run")           # optional: lists every {run}, for plume check and plume build
    def run_ids(ctx):
        return ctx.services.ids()

Hosts pass the registry in:

    app = route_app("myapp", loaders=loaders, services=db)
    tree = RouteTree.load("myapp", loaders=loaders, services=db)

* **Signature:** each name in the page's `args` becomes a keyword argument. A parameter named `ctx` receives a `LoadContext`. Every other parameter without a default must be listed in `args`. Positional-only parameters are rejected at registration.
* **`LoadContext`:** `path` (the concrete URL), `params` (route parameters), `services` (what the app passed), `request` (the Chirp request, or None under `plume check`, `plume build` and tests).
* **App services or a DB handle** reach loaders only through `services`. Plume never inspects it.
* **Sync and async:** both are allowed. Under the Chirp host (`RouteTree.arender`) async loaders are awaited and sync loaders run in a worker thread, so a slow query never blocks the event loop. All loaders of one render run concurrently. `RouteTree.render` (sync) runs async loaders to completion itself, and refuses with a clear error if it is called inside a running event loop.

### Discovery and security

* **Plume never imports Python it finds in a route tree by itself.** `RouteTree.load` and `route_app` only use a registry the host passes.
* Only serve trusted apps. For `check`, `build` and `routes`, opt in with `--trust-loaders` to load `loaders.py` at the app root, if it exists. That is the same trust rule the forms branch uses for `actions.py`: the app root is the app's code. It reads the module's `loaders` (required) and `services` (optional).
* A `loaders.py` anywhere below the root is never run, and is a warning (BNG-574). A symlinked root `loaders.py` is refused (BNG-575).
* Content in `.plume` files can only name a loader the app registered. It cannot reach arbitrary Python.
* Loader output reaches templates as ordinary context, autoescaped by Kida as everything else is.
* A loader failure never echoes a traceback to the browser.

## When it runs

* **At request time, on every GET render**, including partial swaps (the slot content and the out-of-band nav blocks both see fresh values). Nothing runs at startup except the checks.
* **One call per render per (loader, args):** when a layout and its page load the same loader with the same args, it runs once.
* **No cache across requests** in this version. Loaders own their caching (`functools.lru_cache`, the database's own cache). Routes whose chain calls a loader answer with `Cache-Control: no-store`, so a browser or proxy never shows stale live values. Routes with no loaders keep today's headers.
* **Invalidation** is therefore trivial: the next render reads fresh values.
* **Live data hook:** `RouteTree.resolve(path)` / `await RouteTree.aresolve(path)` return `{file: {data name: value}}` for a URL, and every render path (full page, slot swap, nav, regions once merged) goes through the same resolver. The live data branch refreshes a region by re-rendering it, which re-runs exactly the loaders that region's file declares. No push mechanism lives here.
* `plume check --trust-loaders` and `plume build --trust-loaders` call loaders too (with `request=None`), because they render every listed URL. A loader that needs a live request can check `ctx.request is None` and return fixture values.

## Compile and load-time checks

At page analysis (no registry needed):

* `load` is a valid name (BNG-250); `args` is a list of distinct strings (BNG-251); each arg is an input of this file (BNG-252); `args` only goes with `load` (BNG-253).

At `RouteTree.load` (with the registry):

* A page loads something but the tree has no loaders (BNG-570).
* The loader name is not registered, with a did-you-mean or the list of names (BNG-571).
* The page's `args` and the function's parameters disagree, in either direction (BNG-572).
* A registered loader no page loads (BNG-573, warning).

Route enumeration: a parameter route whose values come only from loaders is listed when the app registers `@loaders.keys(param)`. Then `plume check --trust-loaders` checks links into it against real keys and `plume build --trust-loaders` writes every page. Without a key lister the route keeps today's BNG-520 warning ("links are only checked for shape").

## Failure modes

| Code / status | Where | When |
|---|---|---|
| BNG-208 | page | `load` together with another source |
| BNG-224 | page | `state = true` on a `load` entry |
| BNG-250 | page | `load` is not a valid loader name |
| BNG-251 | page | `args` is not a list of distinct strings |
| BNG-252 | page | an arg is not an input of this file |
| BNG-253 | page | `args` without `load` |
| BNG-570 | tree | page loads, but no registry |
| BNG-571 | tree | unknown loader name |
| BNG-572 | tree | args and function signature disagree |
| BNG-573 (warning) | tree | registered loader no page uses |
| BNG-574 (warning) | tree | `loaders.py` below the app root (never run) |
| BNG-575 | CLI | root `loaders.py` fails to import, or is a symlink |
| BNG-576 | CLI | root `loaders.py` defines no `loaders = Loaders()` |
| `ValueError` | registration | bad name, name registered twice, positional-only parameter |
| 404 | render | the loader raises `PlumeNotFound` (a missing record) |
| 500 | render | the loader raises anything else (`PlumeLoaderError`, logged with the traceback on the server, a short message in the browser) |
| 500 | render | the returned value does not fit the declared type (`PlumeLoaderError` names the entry and the first mismatch) |
| BNG-522 | check | any of the render failures above, during `plume check` |

Codes were chosen from free ranges: BNG-250..253 (after the shared-data codes 240..248) and BNG-570..576 (after the shared-data 550..560 block). They avoid BNG-360..365 and BNG-560.

## Tests

`tests/test_python_loaders.py`:

* **Interface:** parsing, an input used only as an arg is "used", standalone `Page` refuses to render a load entry without values and accepts `loaded=`.
* **Registry:** bad names, duplicates, positional-only parameters.
* **Tree checks:** BNG-570..574, did-you-mean, both directions of signature mismatch.
* **Rendering:** values change between renders with no reload; one call per render when a layout and page share a loader; args from route parameters; `PlumeNotFound` is a 404; the out-of-band nav in a slot swap sees fresh values; failures and wrong types raise `PlumeLoaderError`; dataclasses and tuples convert; async loaders under sync and async render; sync loaders under `arender` run off the loop thread; `ctx` carries path, params, services and request; `resolve`/`aresolve` for live refresh.
* **Enumeration:** key listers make loader-backed routes listed and link-checked; a bad key is BNG-521.
* **CLI:** BNG-575 and BNG-576; the monitor sample checks and builds with `plume`.
* **HTTP (Chirp test client):** values change per request, `no-store` header, 404 for a missing record, 500 with no traceback for a failing loader.
* **Sample:** `examples/routes/monitor` (runs list, run detail by `{run}`, a layout nav fed by an async loader) checks clean, builds, and serves.
* **Regression:** the full suite, and `plume check` clean on all six samples.

## Not done here

* The single-page `PlumePlugin` host (pages with `route = ...` served through Chirp's own Kida environment) does not call loaders yet; a load entry there fails with a clear `PlumeInputError`.
* No per-loader timeout, and no cross-request cache.
* No file watching or reload of `loaders.py`; restart the app, as with `.plume` files.
* No Sunwell or Furatena migration.

## Decisions to confirm

1. A page names a loader with a new `load = "name"` key, and loaders are registered in Python (`Loaders`), not discovered as `_data.py` files beside each page.
2. Loaders get their inputs only through `args` that name the file's own typed inputs (route params, defaults, and query inputs from the shared-data branch), plus an optional `ctx`.
3. Only `serve` automatically loads the app root's `loaders.py`, matching the forms branch's `actions.py`; nothing below the root ever runs, and the library itself never imports app code.
4. App services and DB handles reach loaders only through one `services` object passed to `route_app`.
5. Loaders run on every GET render with no cross-request cache, and loader-backed routes are sent with `no-store`.
6. `plume check --trust-loaders` and `plume build --trust-loaders` run loaders (with no request), so a static build bakes in the values at build time.
7. A loader raising `PlumeNotFound` means 404; any other failure or a wrong-shaped value means 500 with no traceback shown.
8. Optional `@loaders.keys(param)` lets loader-backed parameter routes be listed for link checking and static builds.
9. Dataclasses and tuples returned by loaders are converted automatically; other objects must already be plain dicts, lists and scalars.
10. A registered loader that no page uses is a warning, not an error.

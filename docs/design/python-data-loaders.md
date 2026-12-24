# Load fresh data for a request

A monitor can read the names of its services from a shared file. Their
current status may have changed since the tree loaded. Declare a loader
for that value and let the application fetch it when the page renders.

A page names the loader and the typed inputs it needs, including path
parameters and query values. The host registers the Python function
and decides who can read which records. Plume checks the returned value
against the declared type.

Try the [monitor](../../demos/monitor) from a trusted checkout.
`--trust-loaders` allows these commands to import application Python.

```sh
plume check --trust-loaders demos/monitor
plume build --trust-loaders demos/monitor output
plume serve demos/monitor
```

The offline commands execute the root module only with explicit permission.
Keep private data out of build inputs. Static exports include the results.
The offline gallery and edit bundles do not load Python applications.

## Interface

### In the .plume file

A new source key, `load`, sits beside `value`, `file`, `input` and `shared`. An entry still has exactly one source (BNG-208).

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
* `args` is optional and lists **inputs of the same file**. Their values are whatever already fills that input: a route parameter, a default, a typed query input (`query = true`), or an explicit input from the host or a form action. Explicit inputs take precedence. Loaders get no new way to read the URL; they reuse the typed inputs, so a bad query value is still a 400 before any loader runs.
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
* Only serve trusted apps. For `check`, `build` and `routes`, opt in with `--trust-loaders` to load `loaders.py` at the app root, if it exists. It reads the module's `loaders` (required) and `services` (optional).
* A `loaders.py` anywhere below the root is never run, and is a warning (BNG-764). A symlinked root `loaders.py` is refused (BNG-765).
* Content in `.plume` files can only name a loader the app registered. It cannot reach arbitrary Python.
* Loader output reaches templates as ordinary context, autoescaped by Kida as everything else is.
* A loader failure never echoes a traceback to the browser.

## Rendering

The sync and async renderers resolve each loader and argument combination
once per render. The host passes request context and optional services.
Synchronous loaders can run in worker threads. Use concurrency-safe services
and register all functions before serving. No results are cached across
requests. Dynamic document, slot and region responses use `no-store`.

Invalid typed query inputs return 400 before loaders run. Raise
`PlumeNotFound` for an absent record. Other failures produce a generic
server error. For live pages, authorization precedes subscription validation.
Live blocks can reload values when an event arrives.

## Compile and load-time checks

At page analysis (no registry needed):

* `load` is a valid name (BNG-250); `args` is a list of distinct strings (BNG-251); each arg is an input of this file (BNG-252); `args` only goes with `load` (BNG-253).

At `RouteTree.load` (with the registry):

* A page loads something but the tree has no loaders (BNG-760).
* The loader name is not registered, with a did-you-mean or the list of names (BNG-761).
* The page's `args` and the function's parameters disagree, in either direction (BNG-762).
* A registered loader no page loads (BNG-763, warning).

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
| BNG-760 | tree | page loads, but no registry |
| BNG-761 | tree | unknown loader name |
| BNG-762 | tree | args and function signature disagree |
| BNG-763 (warning) | tree | registered loader no page uses |
| BNG-764 (warning) | tree | `loaders.py` below the app root (never run) |
| BNG-765 | CLI | root `loaders.py` fails to import, or is a symlink |
| BNG-766 | CLI | root `loaders.py` defines no `loaders = Loaders()` |
| BNG-767 | check | a registered route key function failed |
| `ValueError` | registration | bad name, name registered twice, positional-only parameter |
| 404 | render | the loader raises `PlumeNotFound` (a missing record) |
| 500 | render | the loader raises anything else (`PlumeLoaderError`, logged with the traceback on the server, a short message in the browser) |
| 500 | render | the returned value does not fit the declared type (`PlumeLoaderError` names the entry and the first mismatch) |
| BNG-522 | check | any of the render failures above, during `plume check` |

## Related design notes

- [Agent-selected views from existing contracts](agent-selected-views.md) explores using these loaders to select and render an existing view without adding a query language.

# Plume

**Check and render one page from one file**

Keep the data, layout and interactions together. Validate the file before connecting a handler or starting a server.

[Guide](site/content/docs/get-started/_index.md) · [Format](SPEC.md) · [Architecture](docs/architecture-guide.md)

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

Plume is a Python page format and toolkit for people and coding agents working on
server-rendered applications. Start with a single `.plume` file containing typed
data, Kida templates and interactions. As the project grows, give pages real URLs
and move common pieces into components. Assemble that project into one editable
document whenever you need the full context again.

**0.2.0rc2 is a release candidate.** [Website](https://lbliii.github.io/plume/) · [Gallery](https://lbliii.github.io/plume/gallery.html)

Install the candidate with `python -m pip install plume-pages==0.2.0rc2`.  From a checkout with Python 3.14 and uv, try
a two-route example. Use a fresh path for each output.

```sh
uv sync
uv run plume assemble site/fieldnotes draft.plume-edit
# In draft.plume-edit replace First light. with Daybreak.
uv run plume review site/fieldnotes draft.plume-edit
```

The review identifies `field/page.plume` and `/field`. Change the shared masthead
instead and both routes change. Review compares rendered HTML for known inputs.
Verify behavior and appearance in a browser. The original project stays in place
when you stage a candidate.

[Two-edit tutorial](docs/first-edits.md) · [Mission](docs/mission.md) ·
[Build the website and gallery](site/README.md) · [Format reference](SPEC.md)

The earlier 0.1 package supports page rendering and validation. Route trees
provide partial navigation, kept state, live updates and registered form handlers
with a compatible host. [Local state](docs/local.md) supports explicitly bound `set` and `toggle` effects without a host.

### Plume 0.2 release candidate

RC2 checks each named block independently when splitting a page. Automatic
landmarks that contain blocks stay in page scope. See [named blocks](docs/roundtrip.md#named-blocks)
for ownership changes and recovery from an affected RC1 split.

[Round-trip editing](docs/roundtrip.md) maps a standalone Plume page to shared
components, assembles one editable file, and checks which sources and rendered
views an edit affects. Try `plume map tests/fixtures/gilded/website.plume` in
this checkout. [Multi-page migration](docs/migration.md) converts hash views to standalone URLs for Chirp and static builds. The page format stays at `@plume 1`.

[Component ownership](docs/ownership.md) infers which routes need a stylesheet
or script. Run `plume owners app --html > owners.html` to inspect evidence,
then stage a separate projection with `plume owners app --out suggested`.

[Delivery analysis](docs/analysis.md) explains what ships on each route and
checks byte budgets. Try `plume analyze app --html > delivery.html`.
Use `--browser` to compare cold loads of trusted pages in local Chromium.
Migrated sites can opt into shared fonts, reviewed artwork, public search,
component-owned CSS and JavaScript, and navigation hints with `plume build app dist-opt --optimize`
or `plume serve app --optimize`.

### Compatibility

Use Kida 0.15 for new projects. Kida 0.14 remains installable for compatibility.
On 0.14 a filtered top-level `let` can fail when rendering an individual block
or a layout with a content slot. Move the computation into typed data or upgrade.
CI exercises both versions from an installed Plume wheel.

Route trees use a trusted Chirp host. The application owns authorization,
form handlers, live subscriptions and persistence. Keep host actions out
of static validation. Check declared effects with `plume describe`, validate
the app with `plume check --strict --json`, and use `plume journeys` to
inspect reachable paths. Test stateful outcomes in a browser.

## File shape

The core sections appear in this order. Route trees can also use
`@live` and `@keep` after `@interactions` (see SPEC sections 16 and 17).

```
@plume 1
title = "Join the newsletter"
route = "/signup"

@data
[message]
type = "str?"
input = true

@layout
<main>
  <form id="signup-form" method="post" action="/subscribe">
    <input name="email" type="email" required>
    <button type="submit">Subscribe</button>
  </form>
  {% block status %}<p id="status">{% if message %}{{ message }}{% end %}</p>{% end %}
</main>

@interactions
[subscribe]
on = "submit"
element = "signup-form"
do = "post"
path = "/subscribe"
replace = "status"
```

* `@plume 1`: the header, with the title and optional route.
* `@data`: typed data, from a value, a JSON file, or the host.
* `@layout`: plain Kida, compiled in a sandboxed environment.
* `@interactions`: what a click or submit should do.

SPEC.md describes the format in full.

## Install

For a source checkout, use Python 3.14 or newer and run `uv sync` in this checkout. Prefix the CLI examples below with `uv run` or activate the virtual environment.

To reproduce the earlier 0.1 package in a separate environment, run the following commands. Use the candidate for the 0.2 commands.

```sh
uv venv --python 3.14t
uv pip install "plume-pages==0.1.0"
source .venv/bin/activate
plume --version
```

## Command line

```
plume check examples/*.plume                 # validate, with the file line and a hint for each problem
plume render examples/tasks.plume            # render the layout
plume render examples/signup.plume --block status --input message=Thanks
```

### Checks for editors and CI

Run `plume check --json --strict examples/hello.plume examples/routes/chat`.
The command prints one JSON object on stdout. The exit status is zero when
`ok` is true and one for failed checks. By default warnings are allowed.
With `--strict` any warning fails the check and keeps its original severity.

The version 1 object contains `version`, `ok`, `strict` and `results` in
argument order. Each result has `path`, `ok` and `diagnostics`. Each
diagnostic gives `code`, `severity`, `path`, `line` (one-based or null),
`message` and `hint` (string or null). Use the code for automation. A
missing or unreadable input produces BNG-109 and later inputs still run.

A standalone check analyzes the page. Folder checks also render enumerable
routes and check their links. A dynamic route with unknown values can only
be checked for shape (BNG-520). A successful check does not verify a running
server, registered actions or browser behavior.

## From Python

```python
from plume import Page
page = Page.load("examples/tasks.plume")
html = page.render()
```

In Chirp:

```python
from plume.chirp_plugin import PlumePlugin
app.mount("/", PlumePlugin("pages"))
```

## Samples

Run `uv run python site/build.py build/gallery` with a new output folder and open
`build/gallery/index.html`. Each gallery entry links to its preview, source,
ownership evidence and delivery measurements. The [site guide](site/README.md)
explains the Gilded case study and the local browser adapters.

| Start here | Explore |
| --- | --- |
| [Field notes](site/fieldnotes) | Two edits, CSS ownership, optimized delivery |
| [Starters](examples) | Hello, typed lists and sign-up forms |
| [Visual studies](examples/stress) | Charts, local feed interactions, a store, a blog and a newspaper |
| [Desktop](examples/desktop) | Messages, files, editor, settings and media layouts |
| [Routes](examples/routes) | Components, nested docs, chat, storefront, analytics and a blog |
| [Live runs](examples/live/runs) | Registered topics, status replacement and appended logs |
| [Workspace](examples/nested) and [dynamic layouts](examples/dynamic) | Nested layouts and role-dependent views |
| [Community](examples/tenancy), [social](examples/social), [media](examples/media) and [productivity](examples/gaps) | Tenant layouts, feeds, forums, video, calendar, mail and wiki |

## Serving live pages

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")
```

Publish from a handler on the same event loop as the hub.

```python
hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
```

Use **one worker per in-memory hub**. A reconnect replays retained events in
publication order. When the worker restarts, the browser refreshes the live
elements from a new page render. Keep durable data in the application and
include it in that render. A fresh hub cannot recover the old worker's memory.

### Multiple Pounce workers on one host

Use `SQLiteLiveHub` with the same persistent local file in every worker. The
file holds recent events and a shared cursor. A browser can reconnect to any
worker after a restart. No additional package or server is required.

```python
from pathlib import Path

from plume.chirp_plugin import route_app
from plume.live_sqlite import SQLiteLiveHub

# Use a private app data directory outside the served pages.
hub = SQLiteLiveHub(Path("runs-live.sqlite3").resolve())
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")

async def publish_status(run_id: str, status: str) -> int:
    return await hub.publish_async(
        f"runs/{run_id}/status", {"id": run_id, "status": status}
    )
```

Both hubs support `await hub.publish_async(...)`, so handlers can use the
same call in development and production. Run with Pounce's async workers. Use a dedicated file per app and environment.
The default replay window holds 64 events per topic. Save the underlying
application state separately so a fresh page can recover older data.
Multiple hosts and network file shares are outside this backend's scope.

Protect the page URL with the same Chirp middleware for requests and streams.
Use `live_authorize` for additional topic checks and `state_namespace` to
separate browser drafts by account. See the [live protocol](docs/design/live-data-subscriptions.md).

## Tests

The reader suite runs with `.[dev]`. For the full stack, run these commands in
a fresh virtual environment on Python 3.14 or 3.14t.

```sh
uv pip install '.[dev,stack-test]'
uv pip check
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q tests/test_stack.py tests/test_live_workers.py
.venv/bin/python -m pytest -q --ignore=tests/test_stack.py --ignore=tests/test_live_workers.py
```

The stack tests serve a Plume page through Chirp and Pounce, check Kida block
rendering alongside Patitas Markdown with Rosettes highlighting, and exercise
reconnection and partial navigation in Chromium. The worker tests pin requests to
separate Pounce listeners and verify fanout, worker handoff and restart replay. To check a release candidate,
include its wheel path in the same install command. The resolver checks the
declared version range before the tests run.

## License

MIT. See LICENSE.

## Inspect a page and map user journeys

```sh
plume describe --json
plume describe examples/routes/dashboard --json
plume journeys examples/routes/dashboard --from / --to /settings/team --max-clicks 2
plume journeys examples/routes/dashboard --html > journeys.html
plume journeys tests/form_app --sample /c/fern --json
```

Describe the language or inspect a file or folder for data types, local and
shared components, routes, layouts, blocks, actions and live subscriptions.
These commands never import the host's Python action module. Use trusted page
sources. Reports can contain rendered labels, URLs and diagnostic text.

For a standalone file, use `plume journeys page.plume --inputs example.json`.
The JSON object supplies typed inputs, for example `{"items": ["A", "B"]}`.
The page is mounted at `/`. Use a different fixture for each state or role.
Hash routes such as `#/inbox` remain runtime actions until a browser verifies
the destination. Normal fragments such as `#details` stay on the same page.

A journey is a snapshot of potential navigation. Each page lists incoming and
outgoing action IDs. Each control has its own action, even when two controls
lead to the same URL. Declared posts carry their handler path, target block
and source declaration. Supply concrete paths with repeated `--sample` for
routes without enumerable data. `--limit` caps rendered pages (default 500).
The report identifies omitted pages, render failures and unresolved actions.

The dashboard route to Team takes two link activations, Settings then Team.
The shortest path counts ordinary internal links between rendered pages.
Forms, queries, script-driven controls, fragments, downloads and external
destinations are recorded separately. The mapper cannot prove permissions,
CSS visibility, handler outcomes or runtime redirects. No action is submitted.
An unreached page can be a valid deep link or a page reached after login.
When a requested destination has no proven link path the command exits
nonzero. Check `steps`, `unresolved`, `omitted` and `diagnostics` together.

Use `--to` with `--max-clicks` in CI to catch a detour or a missing link.
The limit applies to the requested shortest manual page-link path. A figure
of zero means the entry and destination coincide. Null means no path was
found in the rendered set. Re-run the same command with `--html` to inspect
individual actions offline. Batch commands read each picked JSON file once
per invocation. The next invocation observes edits.

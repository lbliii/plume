# Plume

Plume is the declarative single-file page format in Lawrence's stack. One
`.plume` file holds a page's typed data, a sandboxed Kida layout, and its
declared interactions. Kida renders the page, and Chirp serves it.

Plume 0.1.0rc1 is a source candidate for pilot testing. Standalone pages support rendering and
validation. Draft route trees also support form posts with registered
handlers, partial navigation, live updates and kept state. The checker
warns about `set` and `toggle` effects because they do not run yet.

### Candidate scope

For pilot apps, use the [tested Kida revision](https://github.com/lbliii/kida/commit/af0cbf82f1cbb406793e1e88ba1ed7b9c2c35d78).
Kida 0.14.0 remains installable for compatibility. On that version a filtered
top-level `let` can fail when rendering an individual block or a layout with
a content slot. Move the computation into typed data or use the candidate.
CI exercises both versions from an installed Plume wheel. The candidate lane
requires the entire Plume suite to run without skips or expected failures.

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

Needs Python 3.14. The package is not on PyPI yet, so install from this repository:

```
git clone https://github.com/lbliii/plume
cd plume
uv venv --python 3.14t
uv pip install -e ".[dev]" "kida-templates @ git+https://github.com/lbliii/kida.git@af0cbf82f1cbb406793e1e88ba1ed7b9c2c35d78"
.venv/bin/plume --version
source .venv/bin/activate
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

`examples/` holds the sample pages:

* `hello.plume`, `tasks.plume`, `signup.plume`: a static page, a data-driven list, and a form.
* `stress/`: five web pages that push styling and layout (store, feed, blog, news, dashboard).
* `desktop/`: five desktop-style apps (file manager, code editor, chat, settings, media player).
* `routes/`: five multi-route apps on the draft route tree (store, blog, dashboard, chat, docs). Try `plume routes examples/routes/docs`, `plume check examples/routes/docs` and `plume build examples/routes/docs out/`. See SPEC section 16.

## Tests

```
.venv/bin/python -m pytest
```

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

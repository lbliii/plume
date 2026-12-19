# [![Plume — Python page format](https://raw.githubusercontent.com/lbliii/plume/master/site/brand/assets/readme.webp)](https://lbliii.github.io/plume/)

**Build pages in Python. See what an edit changes before you stage it.**

Plume is a single-file page format for Python. Put typed data, a
[Kida](https://github.com/lbliii/kida) layout and interactions in a
`.plume` file. Render it to HTML, then extract shared components as the
site grows. Plume can assemble those pieces into one editable draft and
trace each edit back to its source and affected routes.

**Try it:** change a heading and only one route changes. Edit the shared
masthead and both routes change. The [interactive demo](https://lbliii.github.io/plume/)
replays the two real reviews and shows the source file for each.

[Start with the docs](https://lbliii.github.io/plume/docs/) · [Browse use cases](https://lbliii.github.io/plume/gallery.html) · [Take the offline workshop](https://lbliii.github.io/plume/docs.html#start) · [File format](SPEC.md) · [PyPI](https://pypi.org/project/plume-pages/)

## Render your first page

Install on Python 3.14 or later.

```sh
python -m pip install plume-pages
```

Save this as `ridge.plume`.

```text
@plume 1
title = "Field log"

@data
[altitude]
type = "int"
value = 3240

@layout
<main>
  <h1>{{ page.title }}</h1>
  <p>Elevation {{ altitude }} m</p>
</main>
```

```sh
plume check --strict ridge.plume
plume render ridge.plume
plume render --document ridge.plume > ridge.html
```

Open `ridge.html` to see **Field log** and **Elevation 3240 m**. Now change
`3240` to `"3240"` and run the check again. Plume flags the string where the
page expects an integer.

## Trace a field before editing

```sh
plume graph examples/live/runs --focus Run.status --brief
```

Run `plume graph` at an app root to trace [application dependencies](docs/design/application-graph.md) without importing Python or running a server. It discovers Plume pages, Chirp decorators and file-based routes, Kida templates, [hosted theme overrides](docs/design/application-graph.md#hosted-themes-in-furatena), forms, data access and candidate tests. Burrow is optional. Loaded pages and route trees expose a lazy `.graph` and `plume describe` includes a graph summary.

## When to use Plume

| You’re building | Start with |
| --- | --- |
| A page with typed inputs, local interactions or a reviewable set of edits | Plume. Render to static HTML or serve it with Chirp. |
| An application that already owns the data model and templates | [Kida](https://github.com/lbliii/kida) directly. Keep your existing Python routes. |
| A form that writes to a database or a live dashboard | [Chirp](https://github.com/lbliii/chirp) for the Python handlers. Plume can describe what the page displays. |

With a plain HTML file or a Jinja template, you can review the lines that
changed. Plume also renders the affected routes with known inputs and shows
which pages a reader will see change.

## Review a change across a site

From a [source checkout](https://github.com/lbliii/plume), assemble the
[Field notes example](site/fieldnotes) into one editable draft.

```sh
uv run plume assemble site/fieldnotes draft.plume-edit
```

Open `draft.plume-edit` and replace **First light.** with **Daybreak.**
Keep the source markers intact. Run `uv run plume review site/fieldnotes draft.plume-edit`
to see which file owns the text and which routes change.

| Edit | Source | Affected routes |
| --- | --- | --- |
| Change **First light.** to **Daybreak.** | `field/page.plume` | `/field` |
| Rename the **Ridge journal** link in the masthead | `_components/masthead.plume` | `/` and `/field` |

For the first edit, allow exactly one file and one route. Plume writes a separate candidate and leaves the original in place.

```sh
uv run plume review site/fieldnotes draft.plume-edit --owner field/page.plume --view /field --out candidate
uv run plume check candidate
```

Review compares rendered HTML and named blocks for known inputs. Test other states, visual changes and interactions in a browser. Drafts contain real data, so share them only with trusted reviewers.

[Walk through both edits](https://lbliii.github.io/plume/docs/review/) · [Try the interactive demo](https://lbliii.github.io/plume/)

## Find your use case

| I want to… | Start here |
| --- | --- |
| Build a static site with shared layouts | [Routes and components](https://lbliii.github.io/plume/docs/routes/) |
| Turn a prototype into real URLs | [Gilded migration walkthrough](https://lbliii.github.io/plume/how.html#case) |
| See the impact of my edit or a coding agent’s | [Review two edits](https://lbliii.github.io/plume/docs/review/) |
| Connect forms, dashboards or a live feed | [Chirp hosting](https://lbliii.github.io/plume/docs/hosting/) and [live updates](https://lbliii.github.io/plume/docs/live/) |
| Add motion that can reverse mid-transition | [Motion Studio](https://lbliii.github.io/plume/motion.html) |
| Trace CSS, check links or inspect delivery | [Delivery and builds](https://lbliii.github.io/plume/docs/delivery/) and [journey checks](https://lbliii.github.io/plume/docs/cli/) |

Host code owns authorization, writes and persistent state. Gallery previews
use static builds or browser adapters; they do not connect to a production host.

**Research:** [The screenshots matched. The app was still wrong.](https://lbliii.github.io/plume/docs/pressroom/)
Pressroom tests whether selected documentation claims hold after a rebuild.
The case study uses custom checks. It is not a feature of the Plume package.

### Serve live pages with Chirp

Install `python -m pip install "bengal-chirp[forms,sessions]>=0.15,<0.16"`.
From the project root, connect the [runs dashboard](examples/live/runs) to a live event hub.

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")
```

Use a single worker with `LiveHub`. For multiple workers on one machine, configure [SQLite replay](https://lbliii.github.io/plume/docs/live/). The host owns authorization, handlers and persistent state.

For SQLite lists, [bind an existing live block to Burrow](site/content/docs/live.md#watch-a-sqlite-list-with-burrow). Plume can share changed-row renders across authorized viewers without a publish call.

[Python loaders](docs/design/python-data-loaders.md) run application code.
Use `plume check --trust-loaders demos/monitor` only in a trusted checkout.
See [interactive islands](docs/design/alpine-islands.md) for client-side behavior.

## Contributing

Use Kida 0.16 for new projects; Plume is tested against 0.14, 0.15 and 0.16. On 0.14 a filtered top-level `let` can fail in a block or layout slot. Move the computation into typed data or upgrade.

```sh
uv sync --extra dev --extra stack-test
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

[Architecture](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md) · [Build the site](https://github.com/lbliii/plume/blob/master/site/README.md) · [MIT license](https://github.com/lbliii/plume/blob/master/LICENSE)

## Check a rendered page

Install the browser extra from this checkout with `python -m pip install '.[browser]'`
and install Chromium with `python -m playwright install chromium`. Use the sync
Playwright API on the fully rendered page, including any site styles.

```python
from plume.browser import check_contrast, check_in_view, check_viewport, click_stable
from playwright.sync_api import expect

def open_guide(page):
    check_viewport(page)
    link = page.get_by_role("link", name="Guide")
    check_in_view(link)
    check_contrast(link)
    click_stable(link)
    expect(page.get_by_role("heading", name="Guide")).to_be_visible()
```

Use `check_stacked(path, title, section)` when labels need separate rows.
`check_in_view` checks the element box without scrolling. `click_stable` checks
that the same top-level control receives the pointer after focus changes.
Check the destination independently. `check_contrast` measures solid text and
background colors, raising `BrowserCheckError` for unverified cases such as
gradients. Call it on the element that paints the text.

## Verify changes with a coding agent

[Plume Verify](plugins/plume-verify/) adds an opt-in check to Claude Code and
Codex. It checks page contracts and, when you provide a draft, previews
which source files and routes the edit affects. It does not stage changes.

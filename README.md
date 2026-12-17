# [![Plume — Python page format](https://raw.githubusercontent.com/lbliii/plume/master/site/brand/assets/readme.webp)](https://lbliii.github.io/plume/)

**One checked file for each page. One edit, and every affected page, before anything is written back.**

Plume is a page format for Python. Each `.plume` file declares its typed
data, a [Kida](https://github.com/lbliii/kida) layout and its interactions,
and `plume check` tells you exactly what is wrong, with a line number.
When a site grows into shared components and routes, `plume assemble`
gathers it into one editable draft. After an edit, `plume review` names
the file that owns the changed text and the routes whose rendered pages
change, and writes a separate candidate for you to compare.

A headline edit can stay on one page. Edit the shared navigation and every
page that uses it changes. The [Plume homepage](https://lbliii.github.io/plume/)
replays both reviews, and the [gallery](https://lbliii.github.io/plume/gallery.html)
runs on [Plume’s own page template](site/page.plume).

[Documentation](https://lbliii.github.io/plume/docs/) · [File format](SPEC.md) · [PyPI](https://pypi.org/project/plume-pages/)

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

## When to use Plume

| You’re building | Start with |
| --- | --- |
| A Plume site or app, including pages with forms or live updates, when you want each page checked and want to see which files and routes an edit to the page text touches | Plume. Render to static HTML or serve it with Chirp. |
| An application that already owns the data model and templates | [Kida](https://github.com/lbliii/kida) directly. Keep your existing Python routes. |
| The server side of a Plume app: Python handlers, stored data and authorization | [Chirp](https://github.com/lbliii/chirp), as the host that runs them. Plume pages declare the forms and live sections. |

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

## Build a static or live page

| Goal | Start here |
| --- | --- |
| Add a button that works offline | [Local state](https://lbliii.github.io/plume/docs/interactions/) |
| Build a multi-page site | [Routes and components](https://lbliii.github.io/plume/docs/routes/) |
| Find a broken path or check a build | [CLI and diagnostics](https://lbliii.github.io/plume/docs/cli/) |
| Track stylesheets and measure delivery | [Static builds](https://lbliii.github.io/plume/docs/delivery/) |
| Connect forms and live feeds | [Chirp hosting](https://lbliii.github.io/plume/docs/hosting/) |

For animation, explore the [print gallery](examples/motion) and
[Plume Motion](docs/motion.md). The [choreography examples](examples/choreography)
coordinate multiple elements on one reversible timeline.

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

[Python loaders](docs/design/python-data-loaders.md) run application code.
Use `plume check --trust-loaders demos/monitor` only in a trusted checkout.
See [interactive islands](docs/design/alpine-islands.md) for client-side behavior.

## Contributing

Use Kida 0.15 for new projects. On 0.14 a filtered top-level `let` can fail in a block or layout slot. Move the computation into typed data or upgrade.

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

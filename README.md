<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/lbliii/plume/master/site/brand/assets/feather-light.svg">
    <img src="https://raw.githubusercontent.com/lbliii/plume/master/site/mark.svg" width="76" height="76" alt="">
  </picture>
</p>

<h1 align="center">Plume</h1>

<p align="center"><strong>One edit. Every affected page.</strong></p>

<p align="center">
  <a href="https://lbliii.github.io/plume/docs/">Documentation</a> ·
  <a href="https://lbliii.github.io/plume/gallery.html">Gallery</a> ·
  <a href="https://github.com/lbliii/plume/blob/master/SPEC.md">Format</a> ·
  <a href="https://pypi.org/project/plume-pages/">PyPI</a>
</p>

Plume is a page format and toolkit for Python. Write typed data, a Kida template and interactions in one `.plume` file. When the project grows, split it into pages and shared components. You can still edit it as one document and see which routes change before accepting a diff.

## Render your first page

Use Python 3.14 or later. Install the latest stable reader with `python -m pip install plume-pages`. For the 0.2 workflow below, run the examples from a checkout.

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
```

The result includes `<p>Elevation 3240 m</p>`. Put quotes around `3240` and the checker catches the type mismatch before a browser opens.

## See where a change lands

From a [source checkout](https://github.com/lbliii/plume), assemble the two-page Field notes example. Open `draft.plume-edit` and change one phrase. Keep the source markers intact.

```sh
uv run plume assemble site/fieldnotes draft.plume-edit
# Replace First light. with Daybreak. in the draft.
uv run plume review site/fieldnotes draft.plume-edit
```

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

## Choose a starting point

[Plume Motion](docs/motion.md) covers panels, cascades and shared artwork in the [print gallery](examples/motion).
[Choreography](docs/motion.md#choreograph-a-scene) coordinates a whole layout on one reversible timeline. Combine [automatic shared layouts](docs/motion.md#automatic-shared-layouts) with [nested clips and sequences](docs/motion.md#compose-clips) in the [magazine, workspace and lens](examples/choreography).

| Goal | Start here |
| --- | --- |
| Add a button that works offline | [Local state](https://lbliii.github.io/plume/docs/interactions/) |
| Build a multi-page site | [Routes and components](https://lbliii.github.io/plume/docs/routes/) |
| Find a broken path or check a build | [CLI and diagnostics](https://lbliii.github.io/plume/docs/cli/) |
| Track stylesheets and measure delivery | [Static builds](https://lbliii.github.io/plume/docs/delivery/) |
| Connect forms and live feeds | [Chirp hosting](https://lbliii.github.io/plume/docs/hosting/) |

## Serving live pages

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")
```

Use a single worker with `LiveHub`. For multiple workers on one machine, configure [SQLite replay](https://lbliii.github.io/plume/docs/live/). The host owns authorization, handlers and persistent state.

## 0.3 development preview

Try [Python loaders](docs/design/python-data-loaders.md) with `plume check --trust-loaders demos/monitor` in a trusted checkout. The flag executes application code. Check [interactive islands](docs/design/alpine-islands.md) with `plume check demos/islands`. Hosting them requires the [companion Chirp extension](https://github.com/lbliii/chirp/pull/1146).

## Contributing

Use Kida 0.15 for new projects. On 0.14 a filtered top-level `let` can fail in a block or layout slot. Move the computation into typed data or upgrade.

```sh
uv sync --extra dev --extra stack-test
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

[Architecture](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md) · [Build the site](https://github.com/lbliii/plume/blob/master/site/README.md) · [MIT license](https://github.com/lbliii/plume/blob/master/LICENSE)

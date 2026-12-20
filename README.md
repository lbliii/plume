# [![Plume — Python pages](https://raw.githubusercontent.com/lbliii/plume/master/site/brand/assets/readme.webp)](https://lbliii.github.io/plume/)

Plume is a Python library and command-line tool for building web pages. A `.plume` file describes the data a page needs, the [Kida](https://github.com/lbliii/kida) template that turns it into HTML and any interactions the reader can use.

One of the most useful questions you can ask Plume is **“If I change this line, which pages will my readers see change?”** In a small journal, renaming an entry changes one page. Renaming the link at the top of that same entry changes the entire site. Plume renders the before and after versions and traces the difference back to the shared header.

[Try both edits in the browser](https://lbliii.github.io/plume/#study) or [browse the examples](https://lbliii.github.io/plume/gallery.html). The [guide](https://lbliii.github.io/plume/docs/) takes you from the entry below to a working site.

## Render your first page

Install [plume-pages](https://pypi.org/project/plume-pages/) in a Python 3.14 or later environment.

```sh
python -m pip install plume-pages
```

Save the following as `ridge.plume`. The entry records a reading in metres. You can change the reading without touching the markup that displays its unit.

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

Open `ridge.html`. You’ll see **Field log** and **Elevation 3240 m**. The plain render command prints the HTML fragment. The `--document` option gives you a complete page you can open locally.

Try putting quotes around `3240` in the source and run the check again. A reader would see the same four digits, but your code would receive a string where it expects an integer. Plume flags the mistake before you build the page. Remove the quotes before [adding a home page](https://lbliii.github.io/plume/docs/routes/).

## Review a change across a site

The [Field notes project](https://github.com/lbliii/plume/tree/master/site/fieldnotes) has an entry, a home page and a shared masthead. From the root of a [source checkout](https://github.com/lbliii/plume), collect the editable parts into one draft.

```sh
uv run plume assemble site/fieldnotes draft.plume-edit
```

Open `draft.plume-edit`. Change **First light.** to **Daybreak.** and leave the source markers in place. Save the file, then run `uv run plume review site/fieldnotes draft.plume-edit`.

The report tells you which file owns the change and where it appears. Compare that result with the second edit in the [walkthrough](https://lbliii.github.io/plume/docs/review/).

| Edit | Source file | Affected routes |
| --- | --- | --- |
| Rename the entry | `field/page.plume` | `/field` |
| Rename the **Ridge journal** link | `_components/masthead.plume` | `/` and `/field` |

For the entry edit, approve one file and one route. Plume writes the result into a fresh directory called `candidate`. If the edit also changes the home page, this command refuses to stage it.

```sh
uv run plume review site/fieldnotes draft.plume-edit --owner field/page.plume --view /field --out candidate
uv run plume check candidate
```

Compare the candidate with the original before applying its changes. Review covers HTML and independently rendered blocks for the inputs you supplied. Check conditional states, appearance and actions in a browser too. Keep drafts private when they contain real project data.

## What can you build?

| If you want to… | Try |
| --- | --- |
| Publish pages with shared layouts and data | [Build the two-route journal](https://lbliii.github.io/plume/docs/routes/) |
| Give an existing prototype real URLs | [Follow the Gilded migration](https://lbliii.github.io/plume/how.html#case) |
| Show a panel that reverses direction on a second click | [Motion Studio](https://lbliii.github.io/plume/motion.html) |
| Find out why a page loads a stylesheet | [Trace a chart through a build](https://lbliii.github.io/plume/docs/delivery/) |
| Check how many clicks it takes to reach a page | [Trace a journey](https://lbliii.github.io/plume/docs/cli/#trace-a-journey) |

Plume can export a static site. When a request needs a permission check, a database write or a live connection, use a Python host such as [Chirp](https://github.com/lbliii/chirp). If your application already handles its routes and data and you only need a template engine, you can use Kida directly.

### Serve live pages with Chirp

Install `python -m pip install "bengal-chirp[forms,sessions]>=0.15,<0.16"`. From the repository root, try connecting the [runs dashboard](https://github.com/lbliii/plume/tree/master/examples/live/runs) to an in-memory event hub.

```python
from plume.chirp_plugin import route_app
from plume.live import LiveHub

hub = LiveHub()
app = route_app("examples/live/runs", live=hub, managed_assets="bundle")
```

Use one worker with this hub. For multiple workers on one machine, see [SQLite replay](https://lbliii.github.io/plume/docs/live/#use-several-workers-on-one-machine). The host decides who can see a run and keeps the durable record. [Python loaders](https://lbliii.github.io/plume/docs/preview/) execute application code, so use `plume check --trust-loaders demos/monitor` only in a checkout you trust.

## Trace a field before editing

**Development checkout required.** The graph commands and the experimental Burrow adapter were added after the 0.3.2 release. From the repository root, install the checkout with `python -m pip install -e .` and run this query.

```sh
plume graph examples/live/runs --focus Run.status --brief
```

The [application graph](https://github.com/lbliii/plume/blob/master/docs/design/application-graph.md) follows the status field to the block that displays it, the event that can update it and the route that serves it. A directory scan reads source without importing application Python. Loaded pages and route trees also expose `.graph` on demand.

For a SQLite list, [Burrow](https://lbliii.github.io/plume/docs/live/#watch-a-sqlite-list-with-burrow) can share the work of rendering a changed row across viewers authorized for the same data. The graph works without Burrow.

## Check a rendered page

Install `python -m pip install '.[browser]'` from the checkout and run `python -m playwright install chromium`. The following helper expects a Playwright page with the site styles loaded and a visible link named **Guide**.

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

The position check looks at the element before scrolling. The click check verifies that the same control receives the pointer after focus changes. The final assertion checks that you actually reached the guide.

Use `check_stacked(path, title, section)` for labels that need separate rows. Call `check_contrast` on the element that paints the text. It measures solid colors and raises `BrowserCheckError` when it can’t verify the result, for example over a gradient.

## Contributing

Use Kida 0.16 for new projects. Plume also tests 0.14 and 0.15. On 0.14, a filtered top-level `let` can fail inside a block or layout slot. Move the computation into typed data or upgrade.

```sh
uv sync --extra dev --extra stack-test
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

Read [how Plume works](https://github.com/lbliii/plume/blob/master/docs/architecture-guide.md), [look up a format rule](https://github.com/lbliii/plume/blob/master/SPEC.md) or [build the website](https://github.com/lbliii/plume/blob/master/site/README.md). [Plume Verify](https://github.com/lbliii/plume/tree/master/plugins/plume-verify) can check a page or preview a draft in Claude Code and Codex. It leaves staging to you.

The [research notes](https://lbliii.github.io/plume/docs/research/) include the source material and measurements behind our experiments with application rewrites and automated optimization.

[MIT license](https://github.com/lbliii/plume/blob/master/LICENSE)

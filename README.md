# [![Plume — Python pages](https://raw.githubusercontent.com/lbliii/plume/master/site/brand/assets/readme.webp)](https://lbliii.github.io/plume/)

Plume builds web pages with Python. It also shows you **which pages an edit changes** before you publish.

Suppose you rename the link at the top of a journal entry. The same link appears on the home page. Would you remember to check both? Plume renders the pages before and after your edit and lists the ones that changed.

[Compare the two edits in your browser](https://lbliii.github.io/plume/#study) · [Read the guide](https://lbliii.github.io/plume/docs/)

## Review a change across a site

[Download the journal and both drafts](https://lbliii.github.io/plume/try-plume.zip). Unzip it and open a terminal beside `README.txt`. Use a virtual environment with Python 3.14 or later.

```sh
python -m pip install plume-pages
plume review fieldnotes header.plume-edit
```

Look for these two fields in the report.

```json
{
  "owners": ["_components/masthead.plume"],
  "views": ["/", "/field"]
}
```

One file supplies the header. Both pages use it. Run `plume review fieldnotes entry.plume-edit` instead and only `/field` appears under `views`.

The journal is still untouched. [Try your own edit or save a reviewed copy](https://lbliii.github.io/plume/docs/review/).

[Move a Jinja heading into a Plume page](https://lbliii.github.io/plume/docs/sites/#move-one-jinja-heading) and check the HTML.
If [a screenshot misses a changed link name](https://lbliii.github.io/plume/docs/review/#why-a-screenshot-misses-an-accessible-name-change), compare what a screen reader receives.
[Trace problems in the served page](https://lbliii.github.io/lbliii/python-web-troubleshooting/).

[Compare accessible names](https://lbliii.github.io/lbliii/accessible-name-comparison/) · [Download the Python example](https://lbliii.github.io/lbliii/assets/labs/plume.zip)

## Render your first page

You can start a new site with one file. Save this as `ridge.plume`.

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
plume render --document ridge.plume > ridge.html
```

Open `ridge.html`. You’ll see **Field log** and **Elevation 3240 m**. Now put quotes around `3240` in the source and run `plume check ridge.plume`. The digits look the same. The quotes turn the number into text, and Plume catches the mistake.

[Give the entry a URL and add a home page](https://lbliii.github.io/plume/docs/routes/).

## What can you build?

| You want to | Start here |
| --- | --- |
| Publish a static site | [Build the journal](https://lbliii.github.io/plume/docs/publishing/) |
| Move a prototype to separate URLs | [See how Gilded moved](https://lbliii.github.io/plume/how.html#case) |
| Add a control to a page | [Show and hide a chart](https://lbliii.github.io/plume/docs/interactions/) |
| Find out why a page loads a stylesheet | [Trace an asset](https://lbliii.github.io/plume/docs/delivery/) |

Plume uses [Kida](https://github.com/lbliii/kida) to turn templates into HTML. If your app already handles its own pages and you only need templates, you can use Kida directly.

### Serve live pages with Chirp

Use [Chirp](https://lbliii.github.io/plume/docs/hosting/) for form submissions, private data and [live updates](https://lbliii.github.io/plume/docs/live/). Your app decides who can see each update.

## Trace a field before editing

The [application graph](https://lbliii.github.io/plume/docs/graph/) follows a field from its declaration to the pages and live updates that use it. The graph command ships with Plume 0.4.0 and later.

## Find a component before writing one

From a source checkout, try `plume design site/fieldnotes --focus elevation`.
It shows the component signature, an example call and the page that uses it.
[Inspect CSS tokens and flag hardcoded styles](https://lbliii.github.io/plume/docs/cli/#find-a-component-or-style-token).

## Try a theme on two screens

Install the visual tools in a development environment with Python 3.14 or later.

```sh
python -m pip install 'plume-pages[visual]>=0.5.0'
python -m playwright install chromium
```

Open [Plume Studio](https://lbliii.github.io/plume/docs/cli/#edit-a-theme-in-plume-studio) with `plume theme studio --url http://127.0.0.1:8000` to [explore three designs from a brief](https://lbliii.github.io/plume/docs/cli/#design-from-a-brief), inspect styles and review a local patch. Use **Compare live** to watch the same edit on two pages, widths or color schemes. Nothing is written until you approve a reviewed patch.

Use [`plume css`](https://lbliii.github.io/plume/docs/cli/#trace-and-edit-css) to trace token dependencies, inspect responsive rules and compile an isolated CSS edit.

Use [`plume theme stress`](https://lbliii.github.io/plume/docs/cli/#stress-test-a-theme) to exercise alternate type, color, spacing and shape settings. Review redundant tokens with `plume css --sprawl`.

Use [`plume theme preview`](https://lbliii.github.io/plume/docs/cli/#preview-a-theme) to compare token changes on local pages. Record reviewed screenshots and run `plume theme check` to catch visual regressions.

Use [`plume design --review`](https://lbliii.github.io/plume/docs/cli/#review-design-consistency) to spot near-duplicate tokens, repeated component overrides, inconsistent spacing, competing variants, missing interaction states and heading size inversions.

## Check a rendered page

[Trace a reader’s path through the site](https://lbliii.github.io/plume/docs/cli/#trace-a-journey) or [check what a visitor can see and click in a browser](https://github.com/lbliii/plume/blob/master/docs/browser.md).

## Contributing

Use Kida 0.17.0 for new projects. Plume also tests 0.14, 0.15 and 0.16. On 0.14, a filtered top-level `let` can fail inside a block or layout slot. Move the computation into typed data or upgrade.

```sh
uv sync --extra dev --extra stack-test
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

[Contributor guides](https://github.com/lbliii/plume/tree/master/docs) · [Format reference](https://github.com/lbliii/plume/blob/master/SPEC.md) · [Plume Verify](https://github.com/lbliii/plume/tree/master/plugins/plume-verify) · [Research](https://lbliii.github.io/plume/docs/research/) · [MIT license](https://github.com/lbliii/plume/blob/master/LICENSE)

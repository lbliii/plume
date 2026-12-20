# Which pages will this edit change?

Open the [Field notes journal](../site/fieldnotes). The headline “First
light.” belongs to one entry. The link “Ridge journal” appears above
both pages. Try changing each in a separate draft and compare what
Plume asks you to review.

From the repository root, use Python 3.14 and uv. Choose unused names for
the drafts and output directories.

```sh
uv sync
uv run plume check site/fieldnotes
uv run plume assemble site/fieldnotes local.plume-edit
uv run plume assemble site/fieldnotes shared.plume-edit
```

Each draft contains the same sources. Keep the file markers intact.
For this exercise, edit the words in the markup. To change a declaration
such as the altitude, edit the source and assemble a fresh draft.

## Rename the entry

In `local.plume-edit`, change `First light.` to `Daybreak.` and save.

```sh
uv run plume review site/fieldnotes local.plume-edit
```

Look for `field/page.plume` under `owners` and `/field` under `views`.
The first is the file you'd commit. The second is the URL you'd visit
to see the change. The home page still links to the entry as “Field log”.

## Rename the link back home

In `shared.plume-edit`, change `>Ridge journal<` to `>Trail journal<`.
The angle brackets help you pick the link and leave the page title alone.

```sh
uv run plume review site/fieldnotes shared.plume-edit
```

One owner, `_components/masthead.plume`, now has two affected views,
`/` and `/field`. If you intended to change just the entry, stop here.
To accept the change on both pages, name the owner and both URLs.

```sh
uv run plume review site/fieldnotes shared.plume-edit --owner _components/masthead.plume --view / --view /field --out candidate
uv run plume check candidate
```

Compare `candidate` with `site/fieldnotes`. The new masthead appears
on both pages. The entry still says “First light.” because you started
each draft from the original. Bring the reviewed diff into your project.
A staged directory contains only the sources Plume included in the edit.

## Does the home page need the elevation chart?

```sh
uv run plume owners candidate --out suggested
uv run plume analyze suggested --html > report.html
uv run plume build suggested public --optimize
```

Open `report.html`. Follow `elevation.css` to `_components/elevation.plume`.
Only `/field` uses it. Compare the stylesheet links in `public/index.html`
and `public/field/index.html`. Both pages keep their paper styling and only
the entry requests the chart stylesheet.

Try the [same exercise with a larger prototype](roundtrip.md), or see
[how Plume finds the owner of a stylesheet](ownership.md).

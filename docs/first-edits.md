# Two edits, two different outcomes

Use a clean Plume 0.2 checkout, Python 3.14 and uv. Run commands from the repository root and choose unused output names. This tutorial uses [Field notes](../site/fieldnotes), a two-route journal with a shared masthead.

## Assemble two independent drafts

```sh
uv sync
uv run plume check site/fieldnotes
uv run plume assemble site/fieldnotes local.plume-edit
uv run plume assemble site/fieldnotes shared.plume-edit
```

Keep the markers intact. Edit template text only. Changing a typed declaration such as the altitude value requires a source edit followed by a fresh assembly.

## Change one page

Replace `First light.` with `Daybreak.` in `local.plume-edit`.

```sh
uv run plume review site/fieldnotes local.plume-edit
```

The review reports `field/page.plume` and just one route, `/field`.

## Change the shared navigation

In the other draft, change only `>Ridge journal<` to `>Trail journal<`. Keep the page title unchanged.

```sh
uv run plume review site/fieldnotes shared.plume-edit
```

Now the source is `_components/masthead.plume`. Both `/` and `/field` change. To accept that exact scope, stage a new candidate.

```sh
uv run plume review site/fieldnotes shared.plume-edit --owner _components/masthead.plume --view / --view /field --out candidate
uv run plume check candidate
```

Compare the candidate against the original. A projection includes the editable public sources. Protect the surrounding application and any host files when integrating the diff.

## Trace an asset

```sh
uv run plume owners candidate --out suggested
uv run plume analyze suggested --html > report.html
uv run plume build suggested public --optimize
```

Open the report. The elevation chart stylesheet is associated with `_components/elevation.plume` and needed only on `/field`. The base paper stylesheet stays shared. Verify both pages on a static server. For a larger exercise, try [Gilded](roundtrip.md).

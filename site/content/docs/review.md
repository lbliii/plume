---
title: Review two edits
description: Compare a page edit with a shared navigation change and stage a separate candidate.
weight: 30
---

A headline belongs to one entry. A masthead appears on every page. Use the [Field notes sources](https://github.com/lbliii/plume/tree/master/site/fieldnotes) to see that difference before writing files.

## Create two drafts

From the repository root, use fresh output names. Drafts include actual data values. Keep them private and edit only the source between markers.

```sh
plume assemble site/fieldnotes local.plume-edit
plume assemble site/fieldnotes shared.plume-edit
```

## Change the entry

Replace `First light.` with `Daybreak.` in `local.plume-edit`.

```sh
plume review site/fieldnotes local.plume-edit
```

The report lists `field/page.plume` under `owners` and `/field` under `views`. The home page stays the same.

## Change the masthead

In `shared.plume-edit` replace only `>Ridge journal<` with `>Trail journal<`. Leave the title untouched.

```sh
plume review site/fieldnotes shared.plume-edit
```

The owner becomes `_components/masthead.plume`. Both `/` and `/field` change. Omit the home route from the approval below to see Plume refuse the write. Then include both.

```sh
plume review site/fieldnotes shared.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out candidate
plume check candidate
```

## Inspect the candidate

Compare the staged sources with the original. Keep host code and private files in place. If the originals changed since assembly, create a fresh draft and reapply your edit.

Review compares HTML and independently rendered blocks for the current inputs. Exercise conditional branches, CSS and browser actions separately. Changes to shared assets require approval for all views.

For a single large source, [map, split and fold it](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md). For this project, [trace the chart stylesheet](/docs/delivery/).

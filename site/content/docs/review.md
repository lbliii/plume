---
title: Review two edits
description: Compare a page edit with a shared navigation change and stage a separate candidate.
weight: 30
---

A heading belongs to one page. A shared masthead can appear across the site. Plume’s review compares rendered routes and tells you which source file changed before it writes anything. [Replay the two edits](https://lbliii.github.io/plume/#study) in the browser first, or run them yourself below.

## Create two drafts

With [Plume installed](/docs/get-started/), [download Field notes](https://lbliii.github.io/plume/fieldnotes.zip) and unpack it into the current directory. If you have a [source checkout](https://github.com/lbliii/plume), substitute `site/fieldnotes` for `fieldnotes` below and run from the repo root. Use fresh output names. Drafts include actual data values; keep them private and edit only the source between markers.

```sh
plume assemble fieldnotes local.plume-edit
plume assemble fieldnotes shared.plume-edit
```

## Change the entry

Replace `First light.` with `Daybreak.` in `local.plume-edit`.

```sh
plume review fieldnotes local.plume-edit
```

The report lists `field/page.plume` under `owners` and `/field` under `views`. The home page stays the same.

## Change the masthead

In `shared.plume-edit` replace only `>Ridge journal<` with `>Trail journal<`. Leave the title untouched.

```sh
plume review fieldnotes shared.plume-edit
```

The owner becomes `_components/masthead.plume`. Both `/` and `/field` change. With no `--out`, review only reports the difference.

### Approve the affected routes

First try approving only `/field`:

```sh
plume review fieldnotes shared.plume-edit \
  --owner _components/masthead.plume --view /field --out candidate
```

Plume refuses with `Unapproved views: /`. The `candidate` directory is not created. Approve both routes and use a new candidate directory:

```sh
plume review fieldnotes shared.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out candidate
plume check candidate
```

## Inspect the candidate

Compare the staged sources with the original. Keep host code and private files in place. If the originals changed since assembly, create a fresh draft and reapply your edit.

## What review can tell you

The shared navigation is rendered on both routes, so the markup changes on both. Review compares HTML and independently rendered blocks for known inputs. A change to a declaration such as an input type or an interaction belongs in the source, not in the editable draft. Changes to shared assets require approval for all views. Exercise conditional branches, CSS and actual browser or host actions separately.

## Review options

| Flag | What it does |
| --- | --- |
| `--out` | Stage validated sources in a new directory. Omit it to report only. |
| `--owner` | Approve a source path. Repeat for multiple files. |
| `--view` | Approve a rendered view key or URL. Repeat for all affected views. |
| `--asset` | Include a relative CSS or JavaScript file in the review. Repeat as needed. |
| `--json` | Emit the JSON report (the default); look at `owners`, `views` and `staged`. |

Run `plume review --help` for the options available in your installed version. [See the Research notes](/docs/research/) for experiments that go beyond this shipped workflow.

For a single large source, [map, split and fold it](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md). For this project, [trace the chart stylesheet](/docs/delivery/).

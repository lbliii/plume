---
title: Review two edits
description: Edit a journal heading and a navigation link, then see why the second change needs approval for two URLs.
weight: 30
---

A copy editor sends you two requests. Rename the entry “First light.” to “Daybreak.” and change the name at the top of the journal to “Trail journal”. Both look like one-line edits. Only one of them belongs on every page.

[Replay the two edits](https://lbliii.github.io/plume/#study) or follow along locally. You’ll use two drafts of the same journal so you can see which change caused each difference.

## Create two drafts

[Install Plume](/docs/get-started/), [download Field notes](https://lbliii.github.io/plume/fieldnotes.zip) and unpack it. Run the commands from the directory that contains `fieldnotes/`. If you’re using the [source checkout](https://github.com/lbliii/plume), start at the repository root and substitute `site/fieldnotes` for `fieldnotes`.

```sh
plume assemble fieldnotes local.plume-edit
plume assemble fieldnotes shared.plume-edit
```

Open either draft. The markers around each section tell Plume which source file supplied it. Leave the markers intact. Drafts can include actual data from the project, so treat them as private working files.

## Change the entry

In `local.plume-edit`, replace `First light.` with `Daybreak.` and save the file.

```sh
plume review fieldnotes local.plume-edit
```

Find `owners`, `views` and `staged` in the JSON. An **owner** is the file you would have to edit in the source tree. A **view** is an output that changed when Plume rendered the draft. Here the owner is `field/page.plume` and the only affected view is `/field`. The home page still looks the same.

## Change the masthead

Open the untouched draft, `shared.plume-edit`. Replace `>Ridge journal<` with `>Trail journal<`. Include the angle brackets so you change the link text and leave the page title alone.

```sh
plume review fieldnotes shared.plume-edit
```

Compare the reports.

| Draft | Owner | Affected views |
| --- | --- | --- |
| Entry heading | `field/page.plume` | `/field` |
| Masthead link | `_components/masthead.plume` | `/` and `/field` |

The root layout calls the masthead on both pages. If the home page surprised you, this is the moment to look at `_layout.plume`. Both reports still say `"staged": false`. You can revise the draft or discard it without touching the journal.

### Approve the affected routes

Try to stage the shared change while approving only the entry.

```sh
plume review fieldnotes shared.plume-edit \
  --owner _components/masthead.plume --view /field --out candidate
```

Plume refuses with `Unapproved views: /` and leaves the `candidate` directory uncreated. The missing slash is the home page. If you wanted a different label only on the entry, you’d need to change how that page renders the navigation.

For a journal-wide rename, approve the home page as well. Choose a fresh output directory.

```sh
plume review fieldnotes shared.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out candidate
plume check candidate
```

## Inspect the candidate

Compare `candidate/_components/masthead.plume` with `fieldnotes/_components/masthead.plume`. The new name appears only in the candidate. The entry still says “First light.” because you staged the shared draft alone.

When you bring the change back to your project, apply the reviewed differences to the original tree. Keep the host code and private files that live outside the draft. If the original changed while you worked, assemble a fresh draft and repeat the edit against the new source.

## What review can tell you

Plume compares HTML for known inputs, including named blocks that can render independently. It can pick up a changed accessible label even when the page looks the same. It can also miss a conditional message if none of the inputs make that message appear.

Edit declarations such as an input type or an interaction directly in the source. For shared asset changes, expect to approve every view. Check the styling in a browser and exercise any actions that depend on the host.

## Review options

| Flag | When to use it |
| --- | --- |
| `--out` | Write the approved sources to a new directory. Omit it for a preview. |
| `--owner` | Name a file you intended to change. Repeat for each owner. |
| `--view` | Approve a rendered view key or URL. Repeat for each affected view. |
| `--asset` | Include a relative CSS or JavaScript file. Repeat for additional files. |
| `--json` | Request the default report explicitly. Inspect `owners`, `views` and `staged`. |

For a single large page, [map, split and fold the source](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md). To see why the journal only loads its chart styles on the entry page, [trace the chart stylesheet](/docs/delivery/).

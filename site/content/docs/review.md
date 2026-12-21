---
title: "See which pages change after a template edit with Plume"
nav_title: "Review two edits"
description: "Trace a shared header edit to the pages it changes. See how to catch an accessible link name change that a screenshot misses."
weight: 30
---

You’ve changed a link at the top of a journal entry. Before you publish, do you need to check the home page too?

[Compare the edits in your browser](https://lbliii.github.io/plume/#study), or run the same reviews yourself.

## Which pages need review?

Suppose you have permission to change just the entry at `/field`.
A text diff shows one line changed in each draft. Which one can you ship?

| What you check | Edit the shared header | Edit the entry heading |
|---|---|---|
| File touched | `_components/masthead.plume` | `field/page.plume` |
| Pages in the Plume review | `/` and `/field` | `/field` |
| Approve only `/field` and the correct owner | Stops before writing | Can stage the copy |

[Switch between the two reviews](https://lbliii.github.io/lbliii/accessible-name-comparison/#compare)
and check the pages each edit affects. The home page never
mentions the new words in its source. It gets them from the shared header.

That is where `plume review` earns its place alongside a file diff.
You can make “only this page may change” a condition for writing a copy.
For a single self-contained page, reading the diff may already tell you
everything you need. Neither check tells you how a screen reader will
announce the link. [Check its name separately](#why-a-screenshot-misses-an-accessible-name-change).

## Get the journal

[Download the journal and drafts (ZIP)](https://lbliii.github.io/plume/try-plume.zip), unzip the file and open a terminal in the folder with `README.txt`. You’ll see the original `fieldnotes` folder and two files ending in `.plume-edit`.

If you need Plume, install it in a virtual environment with Python 3.14 or later.

```sh
python -m pip install plume-pages
```

## Change the masthead

The masthead is the header at the top of the site. The first draft changes its link from “Ridge journal” to “Trail journal”.

```sh
plume review fieldnotes header.plume-edit
```

Find these two entries in the report.

```json
{
  "owners": ["_components/masthead.plume"],
  "views": ["/", "/field"]
}
```

**Check both pages.** The file under `owners` supplies the link. The pages under `views` use it. Here, `/` is the home page and `/field` is the journal entry.

## Change the entry

The other draft changes the heading “First light.” to “Daybreak.”

```sh
plume review fieldnotes entry.plume-edit
```

This time the owner is `field/page.plume` and the only view is `/field`. Open `entry.plume-edit` and change “Daybreak.” to “Sunrise.” Save the draft and run the command again. Which pages changed?

Both reports say `"staged": false`. You’ve edited a draft. The journal is intact.

## Approve the affected routes

Return to the header draft. Suppose you expected only the entry to change. Name that page with `--view` and ask Plume to save a copy in a new folder called `candidate`.

```sh
plume review fieldnotes header.plume-edit \
  --owner _components/masthead.plume --view /field --out candidate
```

`Unapproved views: /` means the home page would change too. Plume stops before writing any files.

If you meant to change the link everywhere, include `--view /`.

```sh
plume review fieldnotes header.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out candidate
plume check candidate
```

## Inspect the candidate

Compare `candidate/_components/masthead.plume` with `fieldnotes/_components/masthead.plume`. Only the copy says “Trail journal”. Its entry still says “First light.” because you approved only the header draft.

Bring the changes you want back to your project. A candidate contains the sources Plume reviewed. Keep the host code and private files that live outside the draft.

## Create two drafts

To compare two edits of your own, start each one from the original journal.

```sh
plume assemble fieldnotes my.plume-edit
plume assemble fieldnotes second.plume-edit
```

Open `my.plume-edit` and change a sentence in the entry. Leave the markers around each file intact. They tell Plume where to put the words back.

```sh
plume review fieldnotes my.plume-edit
```

Now open `second.plume-edit`. Your first edit is missing. That’s what you want. Change the link text in this draft and run `plume review fieldnotes second.plume-edit`. Compare the two lists of pages.

If the original changes while you work, assemble a fresh draft and transfer the edit. Keep drafts private when they contain real project data.

## What review can tell you

Plume compares the HTML it can render, including blocks a host can
request separately. A message that appears only after sign-in can still
escape a review run with public data. For a smaller example of what the
report can tell you, go back to the journal link.

### Why a screenshot misses an accessible name change

This time, keep the visible words “Ridge journal”. Give the link a name
that tells someone using a screen reader where it goes. Start a fresh
draft from the original journal.

```sh
plume assemble fieldnotes name.plume-edit
```

In `name.plume-edit`, find the first link inside `masthead()`.
Replace only `<a href="/">Ridge journal</a>` with this link.

```html
<a href="/" aria-label="Ridge journal home">Ridge journal</a>
```

Run `plume review fieldnotes name.plume-edit`. Why does the report
still list two pages when the link looks exactly the same?

```text
_components/masthead.plume
    ├── /       → Ridge journal home
    └── /field  → Ridge journal home
```

Both pages render the changed attribute. Plume tells you **where to
look**. To see what changed for a reader, compare the browser’s
accessible name for that link in the two builds.

```sh
plume review fieldnotes name.plume-edit \
  --owner _components/masthead.plume --view / --view /field --out named
plume build fieldnotes original-html
plume build named named-html
```

Open `index.html` from each output folder in Chrome. Inspect the
**Ridge journal** link and look for **Name** in the **Accessibility**
pane. Repeat with `field/index.html` in each folder.

| What you compare | Original | Edited |
| --- | --- | --- |
| Visible link text | Ridge journal | Ridge journal |
| Accessible name | Ridge journal | Ridge journal home |
| Destination | `/` | `/` |

In Chromium the two screenshots of the link matched on both pages.
The [accessible name](https://www.w3.org/WAI/WCAG22/Techniques/aria/ARIA8)
changed because `aria-label` supplies it. Keep the visible words in
that name so readers who use voice input can still say what they see.

If you already test with Playwright, an [ARIA snapshot](https://playwright.dev/docs/aria-snapshots)
can check the name alongside your screenshot. Use the two routes in
the review report to decide where to run that check.

[Compare two versions of a button](https://lbliii.github.io/lbliii/accessible-name-comparison/) with identical visible text. Edit just the `aria-label` and check which name changes. The Python download renders both versions with Plume.

## Fix a Playwright strict mode violation when two links match

Now add the journal link to the footer. A reader can go home from either
end of the page. Your test for the masthead suddenly finds **two** links
named “Ridge journal”. Which one did the editor rename?

```text
Before the edit                         After the edit
banner → Ridge journal                  banner → Ridge journal home
footer → Ridge journal                  footer → Ridge journal
```

A page-wide check for the old name can even pass after the edit, because
the footer still matches. Scope the check to the banner first. Save this
small reproduction as `review.py` in a fresh Python 3.14 environment.

```python
from plume import Page
from playwright.sync_api import expect, sync_playwright

source = """@plume 1
title = "Journal"

@layout
<header><a href="/">Ridge journal</a></header>
<footer><a href="/">Ridge journal</a></footer>"""
edited = source.replace('<a ', '<a aria-label="Ridge journal home" ', 1)

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page()
    for draft, name in [(source, "Ridge journal"), (edited, "Ridge journal home")]:
        page.set_content(Page.from_string(draft).render())
        old = page.get_by_role("link", name="Ridge journal", exact=True)
        banner = page.get_by_role("banner")
        expect(banner.get_by_role("link")).to_have_accessible_name(name)
        print(old.count(), name)
    browser.close()
```

```sh
python -m pip install plume-pages playwright
python -m playwright install chromium
python review.py
```

Expect `2 Ridge journal`, then `1 Ridge journal home`. To reproduce the
error, insert `old.click()` before the print. Playwright stops on the
first draft because a click needs [one matching element](https://playwright.dev/python/docs/locators#strictness).
Choosing `.first` hides the ambiguity and couples the test to document
order. If the banner itself matches twice, check the page landmarks.
Run the scoped assertion on each approved route before publishing.

## Review options

| Flag | When to use it |
| --- | --- |
| `--out` | Write the approved sources to a new directory. Omit it for a preview. |
| `--owner` | Name a file you intended to change. Repeat for each file. |
| `--view` | Approve a rendered page or view. Repeat for each one. |
| `--asset` | Include a relative CSS or JavaScript file. Repeat for additional files. |
| `--json` | Request the default JSON report explicitly. |

For a large single page, [map, split and fold the source](https://github.com/lbliii/plume/blob/master/docs/roundtrip.md). To see why only the entry needs the chart styles, [trace the chart stylesheet](/docs/delivery/).

---
title: Pages
description: See how the title, data and layout of a Plume page fit together, and decide what to check before you share it.
weight: 5
---

In a field journal, an elevation belongs to a particular entry. The word “Elevation” and the choice to show metres belong to the layout. Keeping those decisions separate lets you change the reading without hunting through the HTML.

## Render one page

[Write and render a Field log](/docs/get-started/) to see the three parts of a `.plume` file at work.

| Part | In the field log | Where it appears |
| --- | --- | --- |
| Header | `title = "Field log"` | The layout reads `page.title` for its heading. |
| Data | `altitude` is an integer with the value `3240`. | Plume checks the value against the declared type. |
| Layout | `Elevation {{ altitude }} m` | Kida fills in the number when it renders HTML. |

The checker can tell you that `"3240"` is a string where the page expects an integer. It will happily accept `324`. You still need to compare the rendered reading with your notes.

## Look up a page rule

The [page format](/docs/format/) explains how to supply a value from a JSON file, a URL or a Python function. The [command guide](/docs/cli/#validate-inputs) explains the errors you’ll see if a value is missing or has the wrong type.

When you find yourself copying navigation into a second file, [give the pages a shared layout](/docs/sites/). If you want readers to show and hide the elevation profile, [add a local interaction](/docs/interactions/).

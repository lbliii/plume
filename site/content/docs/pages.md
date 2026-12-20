---
title: Pages
description: See how a journal entry gets its heading, its elevation and its unit of measure.
weight: 5
---

A field log says **Elevation 3240 m**. Where do you change the number? Where would you change the unit?

## Render one page

[Write and render a Field log](/docs/get-started/) or use this table to find the part you need.

| To change | Look in | Example |
| --- | --- | --- |
| The title | `@plume` | `title = "Field log"` |
| The reading | `@data` | `value = 3240` |
| The words around the reading | `@layout` | `Elevation {{ altitude }} m` |

Plume can tell you that `"3240"` is text where you asked for a number. It will happily accept `324`. You still need your field notes to catch that mistake.

## Look up a page rule

[Find a data source](/docs/format/) or [read an error report](/docs/cli/#validate-inputs).

When you find yourself copying the same links into a second page, [share the layout](/docs/sites/). To let readers open the elevation chart, [add a button](/docs/interactions/).

---
title: "How Plume pages separate data from layout"
description: "Find the field or template line to edit when the value, title or unit on a rendered page is wrong."
weight: 5
nav_title: "Pages"
---

A field log says **Elevation 3240 m**. Change the reading in `@data` and the unit in `@layout`. If you switch from meters to feet, convert the value too. Plume can check the type, but only you know what you measured.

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

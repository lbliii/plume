---
title: Page format
description: Read a Plume file from top to bottom and choose how each field gets its value.
weight: 80
---

A Plume page needs a title and a layout. Save this as `notes.plume`.

```text
@plume 1
title = "Field notes"

@layout
<h1>Morning walk</h1>
```

```sh
plume render --document notes.plume > notes.html
```

Open `notes.html`. The browser tab says **Field notes** and the page
says **Morning walk**. To change what readers see on the page, edit the
heading under `@layout` and render again.

Start a version 1 file with `@plume 1`. Put each section heading on its own
line. Write declarations in TOML and the layout in Kida. Add the optional
sections in the order below.

| Section | What belongs here |
| --- | --- |
| `@plume 1` | The required title, plus an optional route or description |
| `@data` | Field names and types, where their values come from and which ones can change in the browser |
| `@layout` | HTML, template expressions, components and named blocks |
| `@interactions` | The controls that trigger actions and the state or host endpoint they use |
| `@islands` | [Interactive regions](/docs/preview/#add-a-bounded-counter) with their own fields and handlers |
| `@live` | [Subscriptions](/docs/live/) that update a block while the page is open |
| `@keep` | Fields or elements to retain across partial navigation |

## Pick one data source

Start with the question “Who knows this value?” If the answer is the author, you can put it in the page. If it’s the person following a link, declare an input. Each field takes one source.

| Declaration | When it fits |
| --- | --- |
| `value = 3240` | The reading belongs to [one entry](/docs/get-started/). |
| `file = "products.json"` | The page has a collection in a nearby JSON file. |
| `input = true` | A host or [route parameter](/docs/routes/#add-a-route-parameter) supplies the value. |
| `load = "run"` | A trusted [Python loader](/docs/preview/#read-fresh-data) fetches it at render time. |
| `shared = "authors"` | Several routes read `_data/authors.json` under the same route root. |

The type describes the value after Plume obtains it. Use `str?` for optional text. Give a record a name such as `[types.Product]` and use `type = "list[Product]"` for a collection of those records. For [local state](/docs/interactions/), set `state = true` and supply an initial value.

## Render only a block

After a signup, you may want to replace a status message while leaving the form in place. The [signup example](https://github.com/lbliii/plume/blob/master/examples/signup.plume) gives that message a block called `status`. Run this command from a source checkout.

```sh
plume render examples/signup.plume --block status --input message=Thanks
```

Look for the status paragraph in the output. The rest of the form lives outside the block. A [review](/docs/review/) checks these independently rendered fragments too. If you mark parts of the page for extraction, keep those boundaries clear of named blocks.

See the [format specification](https://github.com/lbliii/plume/blob/master/SPEC.md) for the complete rules.
